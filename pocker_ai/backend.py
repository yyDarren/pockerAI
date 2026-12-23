"""llama.cpp runs in an isolated process so native backend errors cannot kill Qt."""
from __future__ import annotations

import gc
import multiprocessing as mp
import os
import queue
import re
import sys
import time
import traceback
from pathlib import Path

from .config import CONFIG_PATH, ROOT, SKILLS
from .attachments import AttachmentError, expand_document_messages
from .image_files import chat_message, has_images, image_token_reserve


class ModelError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def validate_model(path, option="path"):
    path = Path(path)
    if not path.is_file():
        raise ModelError(f"模型文件不存在：\n{path}\n请检查 {CONFIG_PATH} 中 [model] 的 {option} 配置。")
    if path.suffix.lower() != ".gguf":
        raise ModelError("请选择 .gguf 格式的模型文件。")
    with path.open("rb") as stream:
        if stream.read(4) != b"GGUF":
            raise ModelError("无法识别模型：文件不是有效的 GGUF 文件，可能已损坏。")
    return path


def load_vision_handler(model, options):
    if model.metadata.get("general.architecture") != "qwen3vl":
        return None
    projector = options.get("mmproj_path")
    model_path = Path(options["model_path"])
    if not projector and model_path.name.lower().startswith("qwen3vl-4b-instruct-"):
        companion = model_path.with_name("mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf")
        if companion.is_file():
            projector = companion
    if not projector:
        return None
    projector = validate_model(projector, "mmproj_path")
    if projector.resolve() == model_path.resolve():
        raise ModelError("mmproj_path 请指定视觉投影文件，不能与模型权重相同。")
    from llama_cpp.llama_chat_format import MTMDChatHandler
    # Projector warmup can exhaust VRAM even when the text model fits on the GPU.
    return MTMDChatHandler(clip_model_path=str(projector), verbose=True, use_gpu=False)


def fit_messages(model, messages, max_tokens):
    """Reserve output room and drop oldest complete turns, retaining the question."""
    messages = [dict(message) for message in messages]
    budget = model.n_ctx() - max_tokens - 128
    passages = messages[-1].get("knowledge", []) if messages else []
    reserve = min(3072, max(0, budget // 2)) if passages else 0
    if any(message.get("attachments") for message in messages):
        try:
            messages = expand_document_messages(model, messages, budget - reserve)
        except AttachmentError:
            if not reserve:
                raise
            messages = expand_document_messages(model, messages, budget)

    def count():
        return sum(len(model.tokenize(m["content"].encode("utf-8"), add_bos=False)) + 40 + image_token_reserve(m) for m in messages)

    while count() > budget - reserve and len(messages) > 2:
        # A conversation starts with system and then user/assistant pairs.
        del messages[1:min(3, len(messages) - 1)]
    if count() > budget:
        raise ModelError("输入内容超出当前上下文容量。请缩短问题，或在设置中增大上下文长度。")
    if passages:
        add_knowledge_context(model, messages[-1], passages, min(reserve, budget - count()))
    return messages


def add_knowledge_context(model, message, passages, budget):
    original = message["content"]
    references = []

    def tokens(text):
        return model.tokenize(text.encode("utf-8"), add_bos=False)

    for position, passage in enumerate(passages):
        index = len(references) + 1
        skill = passage["skill"]
        source = f'{SKILLS.get(skill, skill)} / {passage["name"]} · 片段 {passage["position"]}'
        heading = f"\n\n[知识 {index}｜{source}]\n"
        ending = "\n[知识片段结束]"
        used = len(tokens(message["content"])) - len(tokens(original))
        room = (budget - used) // (len(passages) - position)
        limit = room - len(tokens(heading + ending)) - 4
        if limit < 12:
            continue
        body = tokens(passage["text"])
        excerpt = passage["text"] if len(body) <= limit else model.detokenize(body[:limit]).decode("utf-8", "ignore")
        candidate = message["content"] + heading + excerpt + ending
        if len(tokens(candidate)) - len(tokens(original)) <= budget:
            message["content"] = candidate
            references.append({"number": index, "source": source, "text": excerpt})
    message["_knowledge_references"] = references
    message["_knowledge_notice"] = (
        f"知识库参考（{len(references)} 段）\n" + "\n".join(ref["source"] for ref in references) if references
        else "本轮上下文空间不足，未加入知识库片段。"
    )


def _read_diagnostics(logfile, offset):
    logfile.flush()
    with open(logfile.name, "rb") as diagnostics:
        diagnostics.seek(offset)
        return diagnostics.read().decode("utf-8", "replace")


def _engine_main(commands, events, cancel, log_path):
    # Capture Python and C/C++ diagnostics without cluttering the GUI console.
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    logfile = open(log_path, "a", encoding="utf-8", buffering=1)
    # On Windows, the Python console wrappers retain their original handles;
    # redirecting CRT descriptors alone does not redirect WindowsConsoleIO.
    # llama-cpp-python prints diagnostics through sys.stderr while loading.
    # Bind Python streams to the file too, including for pythonw/no-console use.
    sys.stdout = sys.stderr = logfile
    os.dup2(logfile.fileno(), 1)
    os.dup2(logfile.fileno(), 2)
    model = None
    vision_handler = None
    while True:
        command = commands.get()
        kind = command["kind"]
        if kind == "shutdown":
            if model is not None:
                model.close()
            return
        try:
            if kind == "load":
                options = command["options"]
                validate_model(options["model_path"])
                events.put(("progress", "正在检测 llama.cpp 显卡后端…"))
                import llama_cpp
                # Device enumeration requires backend initialization on recent
                # llama.cpp builds. Querying earlier can access a null registry.
                note = ""
                wants_gpu = False
                if options["device"] == "auto":
                    try:
                        llama_cpp.llama_backend_init()
                        wants_gpu = bool(llama_cpp.llama_supports_gpu_offload())
                    except OSError as exc:
                        note = f"显卡检测失败，已自动使用 CPU：{exc}"
                        events.put(("progress", note))
                layers = -1 if wants_gpu else 0
                kwargs = dict(model_path=options["model_path"], n_ctx=options["n_ctx"],
                              n_threads=options["n_threads"] or max(1, (os.cpu_count() or 4) // 2),
                              n_batch=256, n_ubatch=128, verbose=True, use_mmap=True)
                events.put(("progress", "正在加载模型到显卡…" if wants_gpu else "正在使用 CPU 加载模型…"))
                layer_step = 0
                while True:
                    log_start = Path(log_path).stat().st_size
                    candidate = None
                    try:
                        candidate = llama_cpp.Llama(n_gpu_layers=layers, **kwargs)
                        vision_handler = load_vision_handler(candidate, options)
                        model = candidate
                        break
                    except Exception as exc:
                        if candidate is not None:
                            candidate.close()
                        if layers == 0 or isinstance(exc, ModelError):
                            raise
                        diagnostics = _read_diagnostics(logfile, log_start)
                        count = re.search(r"\.block_count\s+u\d+\s*=\s*(\d+)", diagnostics)
                        if re.search(r"allocat|out of (?:device )?memory", diagnostics + str(exc), re.I):
                            if layers == -1 and count:
                                total_layers = int(count[1])
                                layer_step = max(1, total_layers // 8)
                                layers = total_layers - 2 * layer_step
                            else:
                                layers = layers - layer_step if layers > 0 else 0
                            layers = max(0, layers)
                        else:
                            layers = 0
                        if layers:
                            events.put(("progress", f"显存分配失败，正在尝试将 {layers} 层加载到 GPU…"))
                        else:
                            note = f"显卡加载失败，已自动回退 CPU：{exc}"
                            events.put(("progress", note))
                    gc.collect()
                tail = _read_diagnostics(logfile, log_start)
                matches = re.findall(r"offloaded\s+(\d+)/(\d+)\s+layers", tail)
                # A GPU-capable build alone is insufficient: check actual offload.
                offloaded, total = map(int, matches[-1]) if matches else (0, 0)
                gpu = layers != 0 and offloaded > 0
                device = "CPU"
                if gpu:
                    backend = "Vulkan" if "Vulkan" in tail else "CUDA" if re.search("CUDA|cuda", tail) else "GPU"
                    device = "GPU" if offloaded == total else "GPU + CPU"
                    if backend != "GPU":
                        device = f"{device} · {backend}"
                    if offloaded < total:
                        note = f"GPU 已加载 {offloaded}/{total} 层，其余层使用 CPU。"
                elif layers != 0:
                    note = "当前后端未实际卸载模型层，正在使用 CPU。"
                elif options["device"] == "auto" and not note:
                    note = "未检测到可用的 llama.cpp 显卡后端，已自动使用 CPU。"
                if model.metadata.get("general.architecture") == "qwen3vl" and vision_handler is None:
                    note = (note + " " if note else "") + "未找到视觉投影文件，当前仅支持文本。"
                events.put(("loaded", {"device": device, "gpu": gpu, "note": note,
                                      "vision": vision_handler is not None,
                                      "name": Path(options["model_path"]).name,
                                      "n_ctx": model.n_ctx(), "version": llama_cpp.__version__}))
            elif kind == "generate":
                if model is None:
                    raise ModelError(f"本地模型尚未加载，请检查 {CONFIG_PATH} 后重新加载。")
                if vision_handler is None and has_images(command["messages"]):
                    raise ModelError("当前本地模型未启用图片输入，请加载带视觉投影的 Qwen3-VL 或选择支持图片的远程模型。")
                options = command["options"]
                messages = fit_messages(model, command["messages"], options["max_tokens"])
                shortened = any(message.get("_attachments_shortened") for message in messages)
                knowledge_notice = messages[-1].get("_knowledge_notice")
                references = messages[-1].get("_knowledge_references")
                model.chat_handler = vision_handler if has_images(messages) else None
                messages = [chat_message(message, local=True) for message in messages]
                if shortened:
                    events.put(("notice", "附件较长，已根据当前问题选取相关片段；本次回答基于节选内容。"))
                if knowledge_notice:
                    events.put(("notice", knowledge_notice))
                if references:
                    events.put(("references", references))
                if cancel.is_set():
                    events.put(("cancelled", None))
                    continue
                arguments = dict(messages=messages, max_tokens=options["max_tokens"],
                                 temperature=options.get("temperature", 0.7), top_p=0.8,
                                 repeat_penalty=1.05, stream=True)
                if options.get("response_format"):
                    arguments["response_format"] = options["response_format"]
                chunks = model.create_chat_completion(**arguments)
                finish_reason = "stop"
                try:
                    for chunk in chunks:
                        if cancel.is_set():
                            break
                        choice = chunk["choices"][0]
                        delta = choice.get("delta", {}).get("content")
                        if delta:
                            events.put(("delta", delta))
                        if choice.get("finish_reason"):
                            finish_reason = choice["finish_reason"]
                finally:
                    if hasattr(chunks, "close"):
                        chunks.close()
                events.put(("cancelled" if cancel.is_set() else "done", finish_reason))
        except Exception as exc:
            traceback.print_exc(file=logfile)
            logfile.flush()
            events.put(("error", f"{type(exc).__name__}: {exc}"))


class ModelEngine:
    def __init__(self, log_path=ROOT / "logs" / "model.log"):
        self.context = mp.get_context("spawn")
        self.process = None
        self.commands = None
        self.events = None
        self.cancel_event = self.context.Event()
        self.log_path = str(log_path)
        self.info = None
        self.closing = False

    @property
    def supports_vision(self):
        return bool(self.info and self.info.get("vision"))

    def _start(self):
        self.commands = self.context.Queue()
        self.events = self.context.Queue()
        self.cancel_event.clear()
        self.process = self.context.Process(target=_engine_main,
            args=(self.commands, self.events, self.cancel_event, self.log_path), daemon=True)
        self.process.start()

    def _receive(self, idle_timeout=180):
        started = time.monotonic()
        while True:
            if self.closing:
                raise Cancelled()
            try:
                return self.events.get(timeout=0.1)
            except queue.Empty:
                if self.process is None or not self.process.is_alive():
                    code = self.process.exitcode if self.process else "closed"
                    raise ModelError(f"模型进程异常退出（{code}）。请重新加载模型，详细信息见 logs/model.log。")
                if time.monotonic() - started > idle_timeout:
                    self.shutdown()
                    raise ModelError("模型响应超时，进程已释放。请重新加载模型后重试。")

    def load(self, options, progress=lambda text: None):
        self.shutdown()
        validate_model(options["model_path"])
        fallback_note = ""
        for cpu_retry in range(2 if options["device"] == "auto" else 1):
            attempt = dict(options)
            if cpu_retry:
                attempt["device"] = "cpu"
                fallback_note = "显卡加载进程异常，已自动使用 CPU。"
                progress(fallback_note)
            self._start()
            self.commands.put({"kind": "load", "options": attempt})
            try:
                while True:
                    kind, payload = self._receive()
                    if kind == "progress":
                        progress(payload)
                    elif kind == "loaded":
                        if fallback_note:
                            payload["note"] = fallback_note
                        self.info = payload
                        return payload
                    elif kind == "error":
                        raise ModelError("模型加载失败：" + payload + "\n请检查文件是否完整、格式是否受支持及可用内存。")
            except ModelError:
                dead = self.process is None or not self.process.is_alive()
                self.shutdown()
                # Only native process failures need a new CPU process; Python failures
                # already receive an in-process GPU -> CPU retry above.
                if cpu_retry == 0 and options["device"] == "auto" and dead:
                    continue
                raise

    def begin_turn(self):
        self.cancel_event.clear()

    def generate(self, messages, options, on_delta=lambda text: None, on_notice=lambda text: None,
                 on_references=lambda references: None):
        if self.process is None or not self.process.is_alive() or self.info is None:
            raise ModelError(f"本地模型未就绪，请检查 {CONFIG_PATH} 后点击重新加载。")
        if self.cancel_event.is_set():
            raise Cancelled()
        self.commands.put({"kind": "generate", "messages": messages, "options": options})
        result = []
        while True:
            kind, payload = self._receive()
            if kind == "delta":
                result.append(payload)
                on_delta(payload)
            elif kind == "notice":
                on_notice(payload)
            elif kind == "references":
                on_references(payload)
            elif kind == "done":
                return "".join(result), payload
            elif kind == "cancelled":
                raise Cancelled()
            elif kind == "error":
                raise ModelError(payload)

    def cancel(self):
        self.cancel_event.set()

    def shutdown(self):
        self.info = None
        if self.process is not None:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(timeout=2)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(timeout=1)
            self.process.close()
            self.process = None
        for channel in (self.commands, self.events):
            if channel is not None:
                channel.cancel_join_thread()
                channel.close()
        self.commands = self.events = None
