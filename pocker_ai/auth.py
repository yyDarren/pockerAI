"""Monthly authorization codes and a Windows-protected license in config.ini."""
from __future__ import annotations

import base64
import calendar
import hmac
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import CONFIG_PATH, ConfigStore, LicenseSettings


def computer_now():
    return datetime.now().astimezone()


def authorization_code(current):
    return f"{(int(current.strftime('%Y%m')) * 333) % 10000:04d}"


def add_months(current, months):
    year, month = divmod(current.year * 12 + current.month - 1 + months, 12)
    month += 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    return current.replace(year=year, month=month, day=day)


def protect(data):
    import win32crypt
    return win32crypt.CryptProtectData(data, "PockerAI Authorization", None, None, None, 1)


def unprotect(data):
    import win32crypt
    return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]


@dataclass(frozen=True)
class LicenseSession:
    issued_at: float
    expires_at: float
    validity_months: int


class AuthStore:
    def __init__(self, path=CONFIG_PATH, clock=computer_now, encrypt=protect, decrypt=unprotect):
        self.config_store = ConfigStore(path)
        self.path = self.config_store.path
        self.clock = clock
        self.encrypt, self.decrypt = encrypt, decrypt

    def settings(self):
        return self.config_store.load_license()

    def license_record(self):
        try:
            token = self.settings().token
            if not token:
                return None
            record = json.loads(self.decrypt(base64.b64decode(token, validate=True)).decode("utf-8"))
            if record.get("version") != 2:
                return None
            months = record["validity_months"]
            if type(months) is not int or not 1 <= months <= 120:
                return None
            issued, expires = float(record["issued_at"]), float(record["expires_at"])
            if not all(math.isfinite(value) for value in (issued, expires)):
                return None
            local = datetime.fromisoformat(record["issued_local"])
            if local.tzinfo is None or abs(local.timestamp() - issued) > 0.01:
                return None
            if abs(add_months(local, months).timestamp() - expires) > 0.01:
                return None
            return LicenseSession(issued, expires, months)
        except Exception:
            return None

    def valid_session(self):
        session = self.license_record()
        if session and session.issued_at <= self.clock().timestamp() < session.expires_at:
            return session
        return None

    def prepare_activation(self, code, validity_months=None):
        current = self.clock()
        code = code.strip()
        if len(code) != 4 or not code.isascii() or not code.isdigit() or not hmac.compare_digest(
            code, authorization_code(current)
        ):
            raise ValueError("授权码不正确，请重新输入有效的授权码。")
        settings = self.settings()
        months = settings.validity_months if validity_months is None else validity_months
        LicenseSettings(months, settings.warning_days).validate()
        issued, expires = current.timestamp(), add_months(current, months).timestamp()
        record = {"version": 2, "issued_at": issued, "expires_at": expires,
                  "issued_local": current.isoformat(), "validity_months": months}
        token = base64.b64encode(self.encrypt(json.dumps(record, separators=(",", ":")).encode("utf-8"))).decode("ascii")
        return LicenseSession(issued, expires, months), token

    def authenticate(self, code):
        session, token = self.prepare_activation(code)
        settings = self.settings()
        settings.token = token
        self.config_store.save_license(settings)
        return session

    def expiry_text(self, session=None):
        session = session or self.license_record()
        if session is None:
            return "未授权"
        return datetime.fromtimestamp(session.expires_at, self.clock().tzinfo).strftime("%Y-%m-%d %H:%M:%S")

    def warning_message(self):
        session = self.valid_session()
        if session is None:
            return ""
        if session.expires_at - self.clock().timestamp() <= timedelta(days=self.settings().warning_days).total_seconds():
            return f"授权将于 {self.expiry_text(session)} 到期，请在设置中输入授权码更新授权。"
        return ""
