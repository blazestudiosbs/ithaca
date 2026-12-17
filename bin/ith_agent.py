"""Ithaca's agent: OpenCode on your home models, reached through its background service's API.

Every agent window runs OpenCode's screen attached to the background service (`opencode service`), so the same
session can also be read and answered here: whether it is working, a permission it waits on, a question (a
form), its last reply. The service listens on 127.0.0.1 with a password kept in its own file
(~/.config/opencode/service.json); it is read from there and sent as a header, never printed or put on a command line.

Each window's session id is kept in $ITH_STATE/agent__<key>.session (key = project, or project~task-<id>).
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "ithaca")

def load_env(path: str = "/run/ithaca/env") -> None:
    """SSH commands (ith-answer) and helpers start without the container's settings: read the same file ith-lib does.
    Anything already set wins."""
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("export ") and "=" in line:
                    key, value = line[7:].strip().split("=", 1)
                    if re.match(r"^(ITHACA_[A-Z0-9_]+|TZ)$", key):
                        os.environ.setdefault(key, value.strip("'\""))
    except OSError:
        pass


load_env()

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "opencode")
SESSION_ID = re.compile(r"^ses_[A-Za-z0-9]{8,64}$")
URL = re.compile(r"https?://127\.0\.0\.1:\d{2,5}")
OPENCODE = os.environ.get("ITHACA_OPENCODE") or "opencode"


class AgentError(Exception):
    """The background service couldn't be reached or refused the request."""


def key_name(key: str) -> str:
    return key.replace("/", "_").replace(":", "_")


def state_path(key: str, ext: str) -> str:
    return os.path.join(STATE_DIR, f"agent__{key_name(key)}.{ext}")


def read_state(key: str, ext: str, default: str = "") -> str:
    try:
        with open(state_path(key, ext), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return default


def write_state(key: str, ext: str, value: str) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    path = state_path(key, ext)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(value + "\n")
    os.replace(tmp, path)


def drop_state(key: str) -> None:
    for ext in ("session", "state", "turn", "started", "seen"):
        try:
            os.remove(state_path(key, ext))
        except OSError:
            pass


def session_of(key: str) -> str:
    sid = read_state(key, "session")
    return sid if SESSION_ID.match(sid) else ""


def known_keys() -> list[str]:
    """Every window key that has a session (from the state files)."""
    try:
        names = os.listdir(STATE_DIR)
    except OSError:
        return []
    return sorted(n[len("agent__"):-len(".session")] for n in names if n.startswith("agent__") and n.endswith(".session"))


# ---------------------------------------------------------------- the background service
_cache: dict = {}


def _password() -> str:
    try:
        with open(os.path.join(CONFIG_DIR, "service.json"), encoding="utf-8") as fh:
            return str(json.load(fh).get("password") or "")
    except (OSError, ValueError):
        return ""


def _service_url(start: bool) -> str:
    if _cache.get("url") and time.time() - _cache.get("at", 0) < 60:
        return _cache["url"]
    if start:
        subprocess.run([OPENCODE, "service", "start"], capture_output=True, timeout=60)
    out = subprocess.run([OPENCODE, "service", "status"], capture_output=True, text=True, timeout=30).stdout
    found = URL.search(out)
    if not found:
        raise AgentError("OpenCode's background service isn't running.")
    _cache.update(url=found.group(0), at=time.time())
    return _cache["url"]


def api(method: str, path: str, body=None, *, start: bool = False, timeout: float = 15):
    """One request to the service; the parsed JSON (None for an empty answer)."""
    url = _service_url(start)
    auth = base64.b64encode(f"opencode:{_password()}".encode()).decode()
    request = urllib.request.Request(url + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise AgentError(f"OpenCode said {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        _cache.clear()
        raise AgentError(f"OpenCode's background service didn't answer ({exc}).") from exc
    return json.loads(raw) if raw else None


def up() -> bool:
    try:
        api("GET", "/api/session/active")
        return True
    except (AgentError, subprocess.SubprocessError, OSError):
        return False


# ---------------------------------------------------------------- sessions
def create_session(directory: str, model: dict | None = None) -> str:
    body = {"location": {"directory": directory}}
    if model:
        body["model"] = model
    return api("POST", "/api/session", body, start=True)["data"]["id"]


def session(sid: str) -> dict | None:
    try:
        return api("GET", f"/api/session/{sid}")["data"]
    except AgentError:
        return None


def running() -> set[str]:
    return set((api("GET", "/api/session/active") or {}).get("data") or {})


def prompt(sid: str, text: str, queue: bool = True) -> None:
    api("POST", f"/api/session/{sid}/prompt", {"text": text, "delivery": "queue" if queue else "steer"})


def interrupt(sid: str) -> None:
    api("POST", f"/api/session/{sid}/interrupt")


def permissions(sid: str) -> list[dict]:
    return (api("GET", f"/api/session/{sid}/permission") or {}).get("data") or []


def forms(sid: str) -> list[dict]:
    return (api("GET", f"/api/session/{sid}/form") or {}).get("data") or []


def reply_permission(sid: str, request_id: str, allow: bool, message: str = "") -> None:
    body = {"decision": "once" if allow else "reject"}
    if message:
        body["message"] = message
    api("POST", f"/api/session/{sid}/permission/{request_id}/reply", body)


def reply_form(sid: str, form_id: str, answer: dict) -> None:
    api("POST", f"/api/session/{sid}/form/{form_id}/reply", {"answer": answer})


def cancel_form(sid: str, form_id: str) -> None:
    api("DELETE", f"/api/session/{sid}/form/{form_id}")


def last_reply(sid: str, limit: int = 1500) -> str:
    """The text of the session's last assistant message."""
    try:
        messages = (api("GET", f"/api/session/{sid}/message") or {}).get("data") or []
    except AgentError:
        return ""
    messages = sorted((m for m in messages if isinstance(m, dict)), key=lambda m: (m.get("time") or {}).get("created") or 0)
    for message in reversed(messages):
        if (message.get("role") or message.get("type")) not in ("assistant",):
            continue
        parts = message.get("parts") or message.get("content") or []
        text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text").strip()
        if text:
            return text[-limit:]
    return ""


# ---------------------------------------------------------------- what a window is doing
def status(key: str, live: set[str] | None = None) -> dict:
    """{state: working|waiting|asking|idle|closed, session, permission, form} for one window key."""
    sid = session_of(key)
    if not sid:
        return {"state": "closed", "session": ""}
    try:
        live = running() if live is None else live
        asks = permissions(sid)
        questions = forms(sid)
    except AgentError:
        return {"state": read_state(key, "state", "idle"), "session": sid}
    if asks:
        return {"state": "asking", "session": sid, "permission": asks[0]}
    if questions:
        return {"state": "asking", "session": sid, "form": questions[0]}
    return {"state": "working" if sid in live else "idle", "session": sid}


def describe_permission(request: dict) -> str:
    action = str(request.get("action", "")) or "do something"
    what = ", ".join(str(r) for r in (request.get("resources") or [])[:3])
    verb = {"shell": "run", "edit": "change", "read": "read", "external_directory": "reach outside the project:",
            "webfetch": "fetch"}.get(action, action)
    return f"OpenCode wants to {verb} {what}".strip()[:300]
