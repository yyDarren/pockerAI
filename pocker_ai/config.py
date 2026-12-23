from __future__ import annotations

import configparser
import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from .paths import BUNDLE_ROOT, DATA_ROOT, portable_model_path, resolve_model_path

ROOT = DATA_ROOT
CONFIG_PATH = BUNDLE_ROOT / "configs" / "config.ini"
DEFAULT_WINDOW_TITLE = "本地智能助手 · PockerAI"
# MODEL_NAME = "Qwen3-4B-Instruct-2507.Q4_K_M.gguf"
MODEL_NAME = "Qwen3-14B-Q4_K_M.gguf"
SKILLS = {"ship": "船舶Skill", "engine": "发动机Skill"}


def valid_skill(value):
    return isinstance(value, str) and 1 <= len(value) <= 40 and value == value.strip() and value.isprintable()


def atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def default_model() -> str:
    current = resolve_model_path(Path("weights") / MODEL_NAME)
    legacy = resolve_model_path(Path("weithgs") / MODEL_NAME)
    return str(legacy if not current.is_file() and legacy.is_file() else current)


def normalize_base_url(value):
    parsed = urlsplit(value.strip().rstrip("/"))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("API 地址必须是有效的 http:// 或 https:// 地址。")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("API 地址不要包含账号、密码、查询参数或片段，请通过 API Key 认证。")
    try:
        parsed.port
    except ValueError as exc:
        raise ValueError("API 地址中的端口无效。") from exc
    path = parsed.path.rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return urlunsplit((parsed.scheme, parsed.netloc, path or "/v1", "", ""))


@dataclass
class RemoteLLM:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = "远程服务"
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    models: list[str] = field(default_factory=list)
    context_window: int = 32768
    image_upload_mode: str = "auto"

    def validate(self):
        if not self.id or self.id == "local" or not self.name.strip():
            raise ValueError("请输入远程服务名称。")
        normalize_base_url(self.base_url)
        if "\r" in self.api_key or "\n" in self.api_key:
            raise ValueError("API Key 不能包含换行。")
        if not isinstance(self.models, list) or any(not isinstance(m, str) or not m.strip() for m in self.models):
            raise ValueError("模型列表必须包含有效的模型名称。")
        if not 2048 <= self.context_window <= 1048576:
            raise ValueError("远程上下文长度应在 2048 到 1048576 之间。")
        if self.image_upload_mode not in ("auto", "compat", "normal"):
            raise ValueError("图片上传模式应为 auto、compat 或 normal。")


@dataclass
class LicenseSettings:
    validity_months: int = 3
    warning_days: int = 7
    token: str = field(default="", repr=False)

    def validate(self):
        if not 1 <= self.validity_months <= 120:
            raise ValueError("授权有效期应在 1 到 120 个月之间。")
        if not 1 <= self.warning_days <= 365:
            raise ValueError("授权到期提醒应在 1 到 365 天之间。")


@dataclass
class AppConfig:
    model_path: str = field(default_factory=default_model)
    mmproj_path: str = ""
    device: str = "auto"
    n_ctx: int = 8192
    max_tokens: int = 1024
    temperature: float = 0.7
    n_threads: int = 0
    use_context: bool = True
    remotes: list[RemoteLLM] = field(default_factory=list)
    selected_provider: str = "local"
    selected_model: str = ""
    selected_skills: list[str] = field(default_factory=list)
    license_months: int = 3
    license_warning_days: int = 7
    license_token: str = field(default="", repr=False)
    system_prompt: str = "你是一个友好、严谨的中文助手。请直接回答用户的问题，不要编造事实。默认使用简体中文。"

    def validate(self):
        LicenseSettings(self.license_months, self.license_warning_days, self.license_token).validate()
        if self.device not in ("auto", "cpu"):
            raise ValueError("运行设备只能为 auto 或 cpu。")
        if not 512 <= self.n_ctx <= 131072:
            raise ValueError("上下文长度应在 512 到 131072 之间。")
        if not 16 <= self.max_tokens <= min(8192, self.n_ctx // 2):
            raise ValueError("最大输出应不超过上下文长度的一半，且在 16 到 8192 之间。")
        if not 0 <= self.temperature <= 2 or not 0 <= self.n_threads <= 256:
            raise ValueError("温度或 CPU 线程数超出范围。")
        if not isinstance(self.selected_skills, list) or any(
                not valid_skill(skill) for skill in self.selected_skills):
            raise ValueError("知识库技能配置无效。")
        identifiers = set()
        for remote in self.remotes:
            remote.validate()
            if remote.id in identifiers:
                raise ValueError("远程服务标识不能重复。")
            identifiers.add(remote.id)

    def model_options(self):
        return {key: getattr(self, key) for key in ("model_path", "mmproj_path", "device", "n_ctx", "n_threads")}


class ConfigStore:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = Path(path)

    def _read_path(self):
        if self.path == CONFIG_PATH and not self.path.is_file():
            for path in (BUNDLE_ROOT / "weights" / "config.ini", self.path.with_name("default_config.ini")):
                if path.is_file():
                    return path
        return self.path

    def _read_parser(self):
        parser = configparser.ConfigParser(interpolation=None)
        source = self._read_path()
        if source.is_file():
            parser.read(source, encoding="utf-8-sig")
        return parser

    def load_title(self):
        try:
            title = self._read_parser().get("ui", "title", fallback=DEFAULT_WINDOW_TITLE)
        except (OSError, UnicodeError, configparser.Error):
            return DEFAULT_WINDOW_TITLE
        return " ".join(title.splitlines()).strip() or DEFAULT_WINDOW_TITLE

    @staticmethod
    def _read_license(parser):
        section = parser["license"] if parser.has_section("license") else {}
        settings = LicenseSettings(int(section.get("validity_months", 3)),
                                   int(section.get("warning_days", 7)), section.get("token", ""))
        settings.validate()
        return settings

    def load_license(self):
        return self._read_license(self._read_parser())

    def save_license(self, settings):
        import io
        settings.validate()
        parser = self._read_parser()
        parser["license"] = {"validity_months": str(settings.validity_months),
                             "warning_days": str(settings.warning_days), "token": settings.token}
        output = io.StringIO()
        parser.write(output)
        atomic_write(self.path, output.getvalue())

    def load(self) -> AppConfig:
        config = AppConfig()
        read_path = self._read_path()
        if not read_path.is_file():
            self.save(config)
            return config
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(read_path, encoding="utf-8-sig")
        license_settings = self._read_license(parser)
        config.license_months = license_settings.validity_months
        config.license_warning_days = license_settings.warning_days
        config.license_token = license_settings.token
        if parser.has_section("model"):
            section = parser["model"]
            config.model_path = str(resolve_model_path(section.get("path", config.model_path)))
            projector = section.get("mmproj_path", "").strip()
            if projector:
                config.mmproj_path = str(resolve_model_path(projector))
            config.device = section.get("device", "auto")
            config.n_ctx = section.getint("n_ctx", 8192)
            config.n_threads = section.getint("n_threads", 0)
        if parser.has_section("chat"):
            section = parser["chat"]
            config.max_tokens = section.getint("max_tokens", 1024)
            config.temperature = section.getfloat("temperature", 0.7)
            config.use_context = section.getboolean("use_context", True)
            config.system_prompt = section.get("system_prompt", config.system_prompt)
            config.selected_provider = section.get("selected_provider", "local")
            config.selected_model = section.get("selected_model", "")
            config.selected_skills = json.loads(section.get("selected_skills", "[]"))
        for name in parser.sections():
            if name.startswith("remote:"):
                section = parser[name]
                config.remotes.append(RemoteLLM(
                    id=name[7:], name=section.get("name", "远程服务"),
                    base_url=normalize_base_url(section.get("base_url", "")),
                    api_key=section.get("api_key", ""), models=json.loads(section.get("models", "[]")),
                    context_window=section.getint("context_window", 32768),
                    image_upload_mode=section.get("image_upload_mode", "auto"),
                ))
        config.validate()
        if read_path != self.path:
            atomic_write(self.path, read_path.read_text(encoding="utf-8-sig"))
        return config

    def save(self, config: AppConfig):
        import io
        config.validate()
        parser = configparser.ConfigParser(interpolation=None)
        parser["ui"] = {"title": self.load_title()}
        stored_path = portable_model_path(config.model_path)
        parser["model"] = {"path": stored_path, "device": config.device,
                           "n_ctx": str(config.n_ctx), "n_threads": str(config.n_threads)}
        if config.mmproj_path:
            parser["model"]["mmproj_path"] = portable_model_path(config.mmproj_path)
        parser["chat"] = {"max_tokens": str(config.max_tokens), "temperature": str(config.temperature),
                          "use_context": str(config.use_context), "system_prompt": config.system_prompt,
                          "selected_provider": config.selected_provider, "selected_model": config.selected_model,
                          "selected_skills": json.dumps(config.selected_skills)}
        parser["license"] = {"validity_months": str(config.license_months),
                             "warning_days": str(config.license_warning_days), "token": config.license_token}
        for remote in config.remotes:
            parser[f"remote:{remote.id}"] = {"name": remote.name, "base_url": normalize_base_url(remote.base_url),
                "api_key": remote.api_key, "models": json.dumps(remote.models, ensure_ascii=False),
                "context_window": str(remote.context_window), "image_upload_mode": remote.image_upload_mode}
        output = io.StringIO()
        parser.write(output)
        atomic_write(self.path, output.getvalue())
