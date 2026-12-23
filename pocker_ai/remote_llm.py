"""OpenAI-compatible model discovery and cancellable streaming chat."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import sys
from urllib.parse import quote, urlsplit, urlunsplit
import httpx

from .backend import fit_messages
from .config import normalize_base_url
from .image_files import chat_message


class RemoteError(RuntimeError):
    pass


class ImageRequestError(RemoteError):
    pass


class VisionUnsupported(ImageRequestError):
    pass


VISION_UNSUPPORTED = "所选模型或接口不支持图片理解，请选择支持 VL 的远程模型；也可移除图片或关闭含图片的上下文。"


def vision_capability(metadata):
    """Return True/False only for explicit metadata, never model-name guesses."""
    if not isinstance(metadata, dict):
        return None
    architecture = metadata.get("architecture", {})
    sources = [metadata, architecture] if isinstance(architecture, dict) else [metadata]
    for source in sources:
        modalities = source.get("input_modalities")
        if isinstance(modalities, list) and modalities:
            return any(str(m).lower() in {"image", "images", "vision"} for m in modalities)
    capabilities = metadata.get("capabilities", {})
    if isinstance(capabilities, dict):
        sources.append(capabilities)
    if isinstance(metadata.get("modalities"), dict):
        sources.append(metadata["modalities"])
    for source in sources:
        for key in ("vision", "supports_vision", "supports_images", "image_input", "supports_image_input"):
            value = source.get(key)
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.lower() in {"true", "false"}:
                return value.lower() == "true"
    if isinstance(capabilities, list) and any(str(c).lower() in {"vision", "image", "image_input"} for c in capabilities):
        return True
    return None


async def inspect_vision_support(remote, model):
    """Query current metadata at question time; bare OpenAI model IDs mean unknown."""
    base = normalize_base_url(remote.base_url)
    async with client(remote) as connection:
        for index, url in enumerate((base + "/models", base + "/models/" + quote(model, safe=""))):
            try:
                response = await connection.get(url, timeout=8)
                if response.status_code in (401, 403):
                    raise response_error(response, remote)
                if response.status_code != 200:
                    continue
                payload = response.json()
                if index == 0:
                    records = payload.get("data", []) if isinstance(payload, dict) else []
                    metadata = next((r for r in records if isinstance(r, dict) and r.get("id") == model), {})
                else:
                    metadata = payload
                supported = vision_capability(metadata)
                if supported is not None:
                    return supported
                if index == 0 and ("llama.cpp" in response.headers.get("server", "").lower()
                                   or str(metadata.get("owned_by", "")).lower() == "llamacpp"):
                    # llama.cpp exposes vision under /props.modalities, while its
                    # OpenAI /models entry has only IDs and its model-detail route
                    # may not exist. In router mode the query selects the model.
                    parsed = urlsplit(base)
                    path = parsed.path.rstrip("/")
                    if path.endswith("/v1"):
                        path = path[:-3]
                    props_url = urlunsplit((parsed.scheme, parsed.netloc, path + "/props", "", ""))
                    props_response = await connection.get(props_url, params={"model": model}, timeout=8)
                    if props_response.status_code == 200:
                        props = props_response.json()
                        if isinstance(props, dict) and props.get("model_alias", model) == model:
                            supported = vision_capability(props)
                            if supported is not None:
                                return supported
            except (httpx.RequestError, ValueError, TypeError):
                continue
    return None


def rejects_vision(message):
    value = message.lower()
    if any(term in value for term in ("image format", "image size", "invalid image", "decode image", "图片格式", "图片大小")):
        return False
    if any(code in value for code in ("vision_not_supported", "model_not_multimodal", "unsupported_image_input")):
        return True
    if re.search(r"text.only|only supports? text|仅支持文本", value):
        return True
    image = any(term in value for term in ("image", "vision", "multimodal", "图片", "图像", "视觉", "多模态"))
    negative = bool(re.search(r"not support|doesn't support|unsupported|cannot accept|cannot process|can't process|does not have|不支持|无法处理|不能处理|仅支持文本", value))
    return image and negative


def compatible_image_upload(remote):
    if remote.image_upload_mode != "auto":
        return remote.image_upload_mode == "compat"
    if sys.platform != "win32":
        return False
    hostname = urlsplit(normalize_base_url(remote.base_url)).hostname or ""
    try:
        address = ipaddress.ip_address(hostname)
        return address.is_private or address.is_loopback or address.is_link_local
    except ValueError:
        return hostname == "localhost" or hostname.endswith((".local", ".lan", ".internal"))


def client(remote, image_upload=False):
    headers = {"Authorization": "Bearer " + remote.api_key.strip()} if remote.api_key.strip() else {}
    transport = None
    if image_upload and compatible_image_upload(remote):
        # On affected Windows/LAN links a large WSASend is reset before response
        # headers. Bounded writes plus send-buffer backpressure work without
        # sleeps, image recompression, or replaying an inference request.
        transport = httpx.AsyncHTTPTransport(trust_env=False, socket_options=[
            (socket.SOL_SOCKET, socket.SO_SNDBUF, 1024),
            (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1),
        ])
    return httpx.AsyncClient(headers=headers, transport=transport,
                             timeout=httpx.Timeout(60, connect=8, write=30, pool=8), trust_env=False)


async def payload_chunks(data, chunk_size):
    for offset in range(0, len(data), chunk_size):
        yield data[offset:offset + chunk_size]
        await asyncio.sleep(0)


def response_error(response, remote):
    defaults = {401: "认证失败，请检查 API Key。", 403: "没有访问权限，请检查 API Key 和服务权限。",
                404: "接口不存在，请检查 OpenAI 兼容 API 地址。", 429: "请求过于频繁或额度不足，请稍后重试。"}
    detail = ""
    try:
        error = response.json().get("error", {})
        detail = str(error.get("message", "")) if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError):
        pass
    if remote.api_key:
        detail = detail.replace(remote.api_key, "[已隐藏]")
    return RemoteError(f"远程服务 HTTP {response.status_code}：" + defaults.get(response.status_code, "请求失败。") +
                       (" " + detail[:400] if detail else ""))


async def discover_models(remote):
    remote.validate()
    try:
        async with client(remote) as connection:
            response = await connection.get(normalize_base_url(remote.base_url) + "/models")
            if response.is_error:
                raise response_error(response, remote)
            payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise RemoteError("模型列表格式无效，接口应返回 OpenAI 格式的 data 数组。")
        models = list(dict.fromkeys(item["id"].strip() for item in data if isinstance(item, dict)
                                   and isinstance(item.get("id"), str) and item["id"].strip()))
        if not models:
            raise RemoteError("服务没有返回可用的模型名称。")
        return models
    except httpx.TimeoutException as exc:
        raise RemoteError("获取模型超时，请检查地址和网络连接。") from exc
    except httpx.RequestError as exc:
        raise RemoteError("无法连接远程服务，请检查 API 地址、端口和网络。") from exc
    except ValueError as exc:
        raise RemoteError("模型接口没有返回有效的 JSON。") from exc


class ByteBudget:
    """Conservative UTF-8 byte budget; no local model is required."""
    def __init__(self, context_window):
        self.context_window = context_window

    def n_ctx(self):
        return self.context_window

    def tokenize(self, value, add_bos=False):
        return list(value)

    def detokenize(self, tokens):
        return bytes(tokens)


def prepare_messages(remote, messages, max_tokens, notice, references=lambda entries: None):
    messages = fit_messages(ByteBudget(remote.context_window), messages, max_tokens)
    if any(m.get("_attachments_shortened") for m in messages):
        notice("附件较长，已根据当前问题选取相关片段；本次回答基于节选内容。")
    if messages and messages[-1].get("_knowledge_notice"):
        notice(messages[-1]["_knowledge_notice"])
    if messages and messages[-1].get("_knowledge_references"):
        references(messages[-1]["_knowledge_references"])
    try:
        return [chat_message(message) for message in messages]
    except ValueError as exc:
        raise ImageRequestError(str(exc)) from exc


def content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(item.get("text", "") for item in content if isinstance(item, dict)
                       and isinstance(item.get("text"), str))
    return ""


async def chat_completion(remote, model, messages, options, delta, notice, phase=lambda text: None,
                          references=lambda entries: None):
    remote.validate()
    if model not in remote.models:
        raise RemoteError("所选远程模型不在已获取的列表中，请重新获取模型。")
    messages = prepare_messages(remote, messages, options["max_tokens"], notice, references)
    contains_images = any(isinstance(m["content"], list) for m in messages)
    if contains_images:
        phase("正在检查所选模型的图片理解能力…")
        supported = await inspect_vision_support(remote, model)
        if supported is False:
            raise VisionUnsupported(VISION_UNSUPPORTED)
        if supported is None:
            notice("接口未声明视觉能力，将通过本次图片请求确认。")
        phase("正在请求远程模型分析图片…")
    payload = {"model": model, "messages": messages, "stream": True,
               "temperature": options["temperature"], "max_tokens": options["max_tokens"]}
    request_options = {"json": payload, "headers": {"Accept": "text/event-stream"}}
    if contains_images:
        # Keep Content-Length explicit: this is a standard JSON POST, not HTTP
        # chunked transfer. UTF-8 byte length must include non-ASCII questions.
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        chunk_size = 1024 if compatible_image_upload(remote) else 65536
        request_options = {"content": payload_chunks(encoded, chunk_size), "headers": {
            "Accept": "text/event-stream", "Content-Type": "application/json", "Content-Length": str(len(encoded)),
        }}
    parts, finish_reason, terminal = [], None, False

    def process(data):
        nonlocal finish_reason, terminal
        if data.strip() == "[DONE]":
            terminal = True
            return
        try:
            event = json.loads(data)
        except ValueError as exc:
            raise RemoteError("远程流式响应包含无效 JSON。") from exc
        if not isinstance(event, dict):
            raise RemoteError("远程响应格式无效。")
        if event.get("error"):
            error = event["error"]
            message = str(error.get("message", "远程生成失败")) if isinstance(error, dict) else str(error)
            message = message.replace(remote.api_key, "[已隐藏]") if remote.api_key else message
            if contains_images and rejects_vision(message):
                raise VisionUnsupported(VISION_UNSUPPORTED)
            raise RemoteError(message)
        choices = event.get("choices", [])
        if not choices:
            return
        choice = choices[0]
        text = content_text(choice.get("delta", {}).get("content"))
        if not text and "message" in choice:
            text = content_text(choice["message"].get("content"))
        if text:
            parts.append(text)
            delta(text)
        if choice.get("finish_reason"):
            finish_reason = choice["finish_reason"]

    try:
        async with client(remote, image_upload=contains_images) as connection:
            async with connection.stream("POST", normalize_base_url(remote.base_url) + "/chat/completions",
                                         **request_options) as response:
                if response.is_error:
                    await response.aread()
                    error = response_error(response, remote)
                    if contains_images and response.status_code in (400, 415, 422):
                        if rejects_vision(str(error)):
                            raise VisionUnsupported(VISION_UNSUPPORTED) from error
                        raise ImageRequestError(str(error)) from error
                    raise error
                if "application/json" in response.headers.get("content-type", ""):
                    await response.aread()
                    process(response.text)
                    terminal = True
                else:
                    event_data = []
                    async for line in response.aiter_lines():
                        if not line:
                            if event_data:
                                process("\n".join(event_data))
                                event_data = []
                                if terminal:
                                    break
                        elif line.startswith("data:"):
                            event_data.append(line[5:].lstrip())
                    if event_data and not terminal:
                        process("\n".join(event_data))
        if not terminal and finish_reason is None:
            raise RemoteError("远程响应提前中断，请重试。")
        if finish_reason == "content_filter":
            raise RemoteError("远程服务过滤了本次回答。")
        if not "".join(parts).strip():
            raise RemoteError("远程服务没有返回文本回答，请确认所选模型支持对话。")
        return "".join(parts), finish_reason or "stop"
    except httpx.TimeoutException as exc:
        raise RemoteError("远程模型响应超时，请稍后重试。") from exc
    except httpx.RequestError as exc:
        raise RemoteError("远程连接中断，请检查网络后重试。") from exc
