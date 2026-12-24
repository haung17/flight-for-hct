"""Small standard-library helpers for configuration, HTTP, and durable local state."""
import datetime as dt
import gzip
import json
import os
import socket
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path


SITE = 'https://flight-for-hct.pages.dev/'


class ServiceError(RuntimeError):
    pass


def load_env(path):
    if not path.exists():
        return
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key not in {"TRAVELPAYOUTS_TOKEN", "DISCORD_WEBHOOK_URL", "SERPAPI_KEY", "SEARCHAPI_KEY"}:
            raise ServiceError(f".env 第 {number} 行格式或變數名稱不支援")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not os.environ.get(key):
            os.environ[key] = value


def load_json(path, default):
    if not path.exists():
        return default
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(value, type(default)):
            raise ValueError("Unexpected state type")
        return value
    except (ValueError, OSError) as exc:
        raise ServiceError(f"狀態檔無法讀取，已保留原檔：{path.name}") from exc


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def request_json(url, *, headers=None, body=None, raw_body=None, timeout=30, attempts=3):
    """Do not include request URLs, tokens, or response bodies in exceptions."""
    if raw_body is not None and (body is not None or not isinstance(raw_body,bytes)):
        raise ServiceError('HTTP 本文格式錯誤')
    method = "POST" if body is not None or raw_body is not None else "GET"
    request_headers = {"User-Agent": "Taiwan-Flight-Watch/1.0", "Accept-Encoding": "gzip"}
    request_headers.update(headers or {})
    data = raw_body
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, headers=request_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            if (exc.code not in (429, 500, 502, 503, 504) or attempt + 1 == attempts
                    or (method == "POST" and exc.code != 429)):
                raise ServiceError(f"{method} HTTP {exc.code}") from None
            retry = exc.headers.get("Retry-After", "")
            if exc.code == 429:
                try:
                    retry = json.loads(exc.read()).get("retry_after", retry)
                except (ValueError, OSError):
                    pass
            try:
                delay = float(retry)
            except (ValueError, TypeError):
                delay = 2 ** attempt
            # A long rate limit should be retried on the next scheduled run.
            if not 0 <= delay <= 30:
                raise ServiceError(f"{method} HTTP {exc.code}，請稍後再試") from None
            time.sleep(delay)
        except (TimeoutError, socket.timeout, urllib.error.URLError, ConnectionError):
            # POST may have arrived despite a lost response. Never blindly retry it.
            if method == "POST" or attempt + 1 == attempts:
                detail = "；送達狀態可能不確定" if method == "POST" else ""
                raise ServiceError(f"{method} 網路連線失敗或逾時{detail}") from None
            time.sleep(2 ** attempt)
        except (ValueError, OSError, EOFError):
            raise ServiceError(f"{method} 回傳內容不是可解析的 JSON") from None
    raise ServiceError("無法取得資料")


@contextmanager
def run_lock(path):
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ServiceError("已有執行鎖；確認沒有程式執行後，才可手動移除 .run.lock") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "at": dt.datetime.now(dt.timezone.utc).isoformat()}, handle)
        yield
    finally:
        path.unlink(missing_ok=True)
