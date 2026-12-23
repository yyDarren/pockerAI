from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from .config import ROOT, atomic_write
from .image_files import is_image, valid_image_record
from .reasoning import ThinkStream


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


class HistoryStore:
    def __init__(self, path: Path = ROOT / "data" / "conversations.json"):
        self.path = Path(path)
        self.conversations = []
        self.warning = ""
        if self.path.exists():
            try:
                content = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(content, list):
                    raise ValueError("历史记录格式无效")
                for item in content:
                    if not isinstance(item, dict) or not all(k in item for k in ("id", "title", "updated", "messages")):
                        raise ValueError("历史记录格式无效")
                    if not isinstance(item["messages"], list):
                        raise ValueError("消息列表格式无效")
                    for message in item["messages"]:
                        if message.get("role") not in ("user", "assistant") or not isinstance(message.get("content"), str):
                            raise ValueError("消息格式无效")
                        attachments = message.get("attachments", [])
                        if not isinstance(attachments, list) or any(
                            not isinstance(a, dict) or not isinstance(a.get("name"), str) or
                            not isinstance(a.get("text"), str) for a in attachments
                        ):
                            raise ValueError("附件格式无效")
                        if any(is_image(a) and not valid_image_record(a) for a in attachments):
                            raise ValueError("图片附件记录无效")
                        if (message["role"] == "assistant" and message.get("model") == "本地模型"
                                and "reasoning" not in message
                                and message["content"].lstrip().startswith(ThinkStream.OPEN)):
                            stream = ThinkStream()
                            reasoning, answer = stream.feed(message["content"])
                            remaining_reasoning, remaining_answer = stream.finish()
                            message["reasoning"] = reasoning + remaining_reasoning
                            message["content"] = answer + remaining_answer
                self.conversations = content
            except (ValueError, TypeError, AttributeError) as exc:
                backup = self.path.with_name(f"conversations.corrupt-{uuid.uuid4().hex[:8]}.json")
                self.path.replace(backup)
                self.warning = f"历史记录无法读取，原文件已保留为 {backup.name}。{exc}"

    def save(self):
        atomic_write(self.path, json.dumps(self.conversations, ensure_ascii=False, indent=2))

    def create(self):
        conversation = {"id": uuid.uuid4().hex, "title": "新会话", "updated": now(), "messages": []}
        self.conversations.insert(0, conversation)
        self.save()
        return conversation

    def delete(self, conversation_id):
        self.conversations = [c for c in self.conversations if c["id"] != conversation_id]
        self.save()

    def clear(self):
        self.conversations = []
        self.save()

    def touch(self, conversation):
        conversation["updated"] = now()
        self.conversations.sort(key=lambda c: c["updated"], reverse=True)
        self.save()

    def messages_for_model(self, conversation, use_context=True, include_images=True):
        messages = conversation["messages"]

        def model_message(message):
            result = {"role": message["role"], "content": message["content"]}
            attachments = [item for item in message.get("attachments", []) if include_images or not is_image(item)]
            if attachments:
                result["attachments"] = attachments
            return result

        if not use_context:
            return [model_message(m) for m in messages if m["role"] == "user"][-1:]
        # Keep complete turns only; interrupted/failed assistant output is never replayed.
        result = []
        pending = None
        for message in messages:
            if message["role"] == "user":
                pending = message
            elif pending is not None and message.get("status", "done") == "done":
                if message.get("reasoning") and not message["content"].strip():
                    continue
                result.extend((model_message(pending), model_message(message)))
                pending = None
        if pending is not None:
            result.append(model_message(pending))
        return result
