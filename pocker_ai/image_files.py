"""Validated image assets for previews, persistent history and vision requests."""
from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import re
import tempfile
from pathlib import Path

from .config import ROOT

IMAGE_DIR = ROOT / "data" / "images"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
FORMATS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"),
           "WEBP": ("webp", "image/webp"), "GIF": ("gif", "image/gif")}
ASSET_PATTERN = re.compile(r"[0-9a-f]{64}\.(png|jpg|webp|gif)\Z")
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40000000


def is_image(attachment):
    return attachment.get("kind") == "image"


def message_has_images(message):
    return any(is_image(a) for a in message.get("attachments", []))


def has_images(messages):
    return any(message_has_images(m) for m in messages)


def valid_image_record(attachment):
    return (isinstance(attachment.get("asset"), str) and ASSET_PATTERN.fullmatch(attachment["asset"]) is not None
            and all(type(attachment.get(key)) is int and attachment[key] > 0 for key in ("width", "height")))


def asset_path(attachment):
    if not valid_image_record(attachment):
        raise ValueError("图片缓存记录无效，请重新上传图片。")
    return IMAGE_DIR / attachment["asset"]


def thumbnail_path(attachment):
    path = asset_path(attachment)
    return path.with_name(path.stem + ".thumb.png")


def write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix="image-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_image(path):
    from PIL import Image, ImageOps
    raw = Path(path).read_bytes()
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("图片为空或超过 20 MB，请选择较小的图片。")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in FORMATS:
                raise ValueError("支持 PNG、JPEG、WebP 和静态 GIF 图片。")
            if getattr(image, "is_animated", False):
                raise ValueError("暂不支持动图，请先导出一张静态图片。")
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError("图片像素过大，请缩小至 4000 万像素以内。")
            suffix, mime = FORMATS[image.format]
            image.load()
            image.thumbnail((240, 180))
            preview = ImageOps.exif_transpose(image).convert("RGBA")
            buffer = io.BytesIO()
            preview.save(buffer, format="PNG")
    except (OSError, SyntaxError) as exc:
        raise ValueError("无法识别图片或图片已损坏，请重新选择。") from exc
    asset = hashlib.sha256(raw).hexdigest() + "." + suffix
    result = {"kind": "image", "name": Path(path).name, "size": len(raw), "text": "", "warnings": [],
              "truncated": False, "status": "ready", "asset": asset, "mime_type": mime,
              "width": width, "height": height}
    write_bytes(asset_path(result), raw)
    write_bytes(thumbnail_path(result), buffer.getvalue())
    return result


def image_data_url(attachment, *, local=False):
    path = asset_path(attachment)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_IMAGE_BYTES:
        raise ValueError(f"图片缓存不存在或无效，请重新上传：{attachment.get('name', '图片')}")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != path.stem:
        raise ValueError("图片缓存已损坏，请重新上传图片。")
    mime = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}[path.suffix[1:]]
    if local and mime in ("image/webp", "image/gif"):
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(raw)) as image:
            buffer = io.BytesIO()
            ImageOps.exif_transpose(image).convert("RGB").save(buffer, format="PNG")
            raw, mime = buffer.getvalue(), "image/png"
    return "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")


def chat_message(message, *, local=False):
    content = message["content"]
    images = [attachment for attachment in message.get("attachments", []) if is_image(attachment)]
    if images:
        content = [{"type": "text", "text": content}]
        for image in images:
            content.extend([
                {"type": "text", "text": "图片：" + image["name"]},
                {"type": "image_url", "image_url": {"url": image_data_url(image, local=local), "detail": "auto"}},
            ])
    return {"role": message["role"], "content": content}


def image_token_reserve(message):
    # Generic reserve only; actual visual token accounting belongs to the service.
    return sum(min(4096, 256 + math.ceil(a.get("width", 512) / 512) *
                   math.ceil(a.get("height", 512) / 512) * 256)
               for a in message.get("attachments", []) if is_image(a))
