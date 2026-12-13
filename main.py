#!/usr/bin/env python3
"""A tiny, dependency-free ChatGPT-style web app.

Backend for the "AI Chat" coursework project. Standard library only.
Reads config.json (or environment variables) to choose the backend:
a keyless OpenAI-compatible API by default, a local/remote Ollama
server, or any OpenAI-compatible provider with an API key.

Run:   python main.py
Open:  http://127.0.0.1:8000
"""

from __future__ import annotations

import errno
import json
import os
import re
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = Path(os.environ.get("CHAT_CONFIG") or (BASE_DIR / "config.json"))
DB_PATH = Path(os.environ.get("CHAT_DB") or (BASE_DIR / "chatbot.db"))


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


CONFIG = load_config()


def setting(env_names, key, default=None):
    """Environment variables win over config.json, which wins over defaults."""
    for name in env_names:
        value = os.environ.get(name)
        if value not in (None, ""):
            return value
    value = CONFIG.get(key)
    if value not in (None, ""):
        return value
    return default


HOST = str(setting(("HOST",), "host", "127.0.0.1"))
PORT = int(setting(("PORT",), "port", 8000))

OLLAMA_URL = str(
    setting(("OLLAMA_URL",), "ollama_url", "http://127.0.0.1:11434")
).rstrip("/")
OLLAMA_API_KEY = str(setting(("OLLAMA_API_KEY",), "ollama_api_key", ""))
MODEL = str(setting(("CHAT_MODEL", "OLLAMA_MODEL"), "model", "llama3.2:1b"))
SYSTEM_PROMPT = str(
    setting(
        ("SYSTEM_PROMPT",),
        "system_prompt",
        "You are a helpful, friendly AI assistant. Answer clearly and concisely. "
        "Use Markdown formatting (code blocks, lists, bold) when it helps.",
    )
)
HISTORY_LIMIT = max(2, int(setting(("HISTORY_LIMIT",), "history_limit", 40)))
MAX_MESSAGE_CHARS = 8000

OPENAI_BASE_URL = str(
    setting(("OPENAI_BASE_URL",), "openai_base_url", "")
).rstrip("/")
OPENAI_API_KEY = str(setting(("OPENAI_API_KEY",), "api_key", ""))

REQUESTED_PROVIDER = str(
    setting(("CHAT_PROVIDER",), "provider", "")
).strip().lower()
if REQUESTED_PROVIDER in ("openai", "ollama"):
    PROVIDER = REQUESTED_PROVIDER
elif OPENAI_BASE_URL:
    PROVIDER = "openai"
else:
    PROVIDER = "ollama"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

DB_LOCK = threading.Lock()

ADDRESS_IN_USE = {
    getattr(errno, "EADDRINUSE", 98),
    48,     # macOS
    98,     # Linux
    100,    # some Windows Python builds
    10048,  # Windows WSAEADDRINUSE
}


class ProviderError(Exception):
    """Raised when the model backend cannot produce a reply."""


# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------

def connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    with DB_LOCK:
        conn = connect_db()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session
                    ON messages(session_id, id);
                """
            )
            conn.commit()
        finally:
            conn.close()


def session_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "updated_at": row["updated_at"],
    }


def list_sessions() -> list[dict]:
    with DB_LOCK:
        conn = connect_db()
        try:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        finally:
            conn.close()
    return [session_to_dict(row) for row in rows]


def create_session(title: str = "New chat") -> dict:
    session_id = uuid.uuid4().hex
    now = time.time()
    with DB_LOCK:
        conn = connect_db()
        try:
            conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, title, now, now),
            )
            conn.commit()
        finally:
            conn.close()
    return {"id": session_id, "title": title, "updated_at": now}


def get_session(session_id: str) -> dict | None:
    with DB_LOCK:
        conn = connect_db()
        try:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        finally:
            conn.close()
    return session_to_dict(row) if row else None


def rename_session(session_id: str, title: str) -> dict | None:
    with DB_LOCK:
        conn = connect_db()
        try:
            conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title, time.time(), session_id),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        finally:
            conn.close()
    return session_to_dict(row) if row else None


def delete_session(session_id: str) -> bool:
    with DB_LOCK:
        conn = connect_db()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def get_messages(session_id: str) -> list[dict]:
    with DB_LOCK:
        conn = connect_db()
        try:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
    return [
        {
            "id": row["id"],
            "role": row["role"],
            "content": row["content"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def add_message(session_id: str, role: str, content: str) -> dict:
    now = time.time()
    with DB_LOCK:
        conn = connect_db()
        try:
            cur = conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, now),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id)
            )
            conn.commit()
            message_id = cur.lastrowid
        finally:
            conn.close()
    return {
        "id": message_id,
        "role": role,
        "content": content,
        "created_at": now,
    }


def add_user_message(session_id: str, text: str) -> tuple[int, str | None]:
    """Insert the user message and auto-title the session on the first turn."""
    now = time.time()
    new_title = None
    with DB_LOCK:
        conn = connect_db()
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
            ).fetchone()[0]
            cur = conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, 'user', ?, ?)",
                (session_id, text, now),
            )
            message_id = cur.lastrowid
            if count == 0:
                clean = re.sub(r"\s+", " ", text).strip()
                new_title = clean[:60] + ("…" if len(clean) > 60 else "")
                conn.execute(
                    "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                    (new_title or "New chat", now, session_id),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET updated_at = ? WHERE id = ?",
                    (now, session_id),
                )
            conn.commit()
        finally:
            conn.close()
    return message_id, new_title


# --------------------------------------------------------------------------
# Model providers
# --------------------------------------------------------------------------

def stream_reply(messages: list[dict]):
    if PROVIDER == "openai":
        yield from stream_openai(messages)
    else:
        yield from stream_ollama(messages)


def stream_ollama(messages: list[dict]):
    payload = {"model": MODEL, "messages": messages, "stream": True}
    headers = {"Content-Type": "application/json"}
    if OLLAMA_API_KEY:
        headers["Authorization"] = f"Bearer {OLLAMA_API_KEY}"
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=600)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        if exc.code == 404 and "model" in detail.lower():
            raise ProviderError(
                f"Model '{MODEL}' is not installed. Run:  ollama pull {MODEL}"
            ) from exc
        raise ProviderError(
            f"Ollama returned HTTP {exc.code}. {detail[:300]}"
        ) from exc
    except urllib.error.URLError as exc:
        raise ProviderError(
            f"Could not reach Ollama at {OLLAMA_URL}. "
            f"Is Ollama installed and running?  ({exc.reason})"
        ) from exc

    with response:
        for raw_line in response:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("error"):
                raise ProviderError(str(event["error"]))
            delta = (event.get("message") or {}).get("content") or ""
            if delta:
                yield delta
            if event.get("done"):
                break


def stream_openai(messages: list[dict]):
    payload = {"model": MODEL, "messages": messages, "stream": True}
    headers = {"Content-Type": "application/json"}
    if OPENAI_API_KEY:
        headers["Authorization"] = f"Bearer {OPENAI_API_KEY}"
    request = urllib.request.Request(
        f"{OPENAI_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=600)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        raise ProviderError(
            f"API returned HTTP {exc.code}. {detail[:300]}"
        ) from exc
    except urllib.error.URLError as exc:
        raise ProviderError(
            f"Could not reach the model API at {OPENAI_BASE_URL}. ({exc.reason})"
        ) from exc

    with response:
        for raw_line in response:
            line = raw_line.decode("utf-8", "replace").strip()
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            if data == "[done]":
                break
            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue
            if event.get("error"):
                error = event["error"]
                raise ProviderError(
                    error.get("message") if isinstance(error, dict) else str(error)
                )
            choices = event.get("choices") or []
            if choices:
                delta = (choices[0].get("delta") or {}).get("content") or ""
                if delta:
                    yield delta


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

SESSION_PATH_RE = re.compile(r"^/api/sessions/([0-9a-f]{32})$")
MESSAGES_PATH_RE = re.compile(r"^/api/sessions/([0-9a-f]{32})/messages$")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AIChat/1.0"

    def log_message(self, fmt, *args):  # keep the console readable
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # -- low level helpers --------------------------------------------------

    def send_bytes(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def send_json(self, status: int, payload: dict):
        self.send_bytes(
            status,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def error_json(self, status: int, message: str):
        self.send_json(status, {"error": message})

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length <= 0 or length > 1_000_000:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            return None

    def serve_static(self, relative_path: str):
        relative_path = unquote(relative_path)
        root = STATIC_DIR.resolve()
        target = (root / relative_path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return self.error_json(404, "Not found")
        if not target.is_file():
            return self.error_json(404, "Not found")
        self.send_bytes(
            200,
            target.read_bytes(),
            MIME_TYPES.get(target.suffix.lower(), "application/octet-stream"),
        )

    # -- routing ------------------------------------------------------------

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path in ("/", "/index.html"):
                return self.serve_static("index.html")
            if path.startswith("/static/"):
                return self.serve_static(path[len("/static/"):])
            if path == "/api/config":
                return self.send_json(
                    200,
                    {
                        "model": MODEL,
                        "provider": PROVIDER,
                        "max_message_chars": MAX_MESSAGE_CHARS,
                    },
                )
            if path == "/api/sessions":
                return self.send_json(200, {"sessions": list_sessions()})
            match = MESSAGES_PATH_RE.match(path)
            if match:
                session_id = match.group(1)
                if get_session(session_id) is None:
                    return self.error_json(404, "Session not found")
                return self.send_json(
                    200, {"messages": get_messages(session_id)}
                )
            if path == "/favicon.ico":
                return self.send_bytes(204, b"", "image/x-icon")
            return self.error_json(404, "Not found")
        except Exception as exc:  # noqa: BLE001
            self.log_message("GET error: %s", exc)
            return self.error_json(500, "Internal server error")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/sessions":
                body = self.read_json() or {}
                title = str(body.get("title") or "New chat").strip()[:80] or "New chat"
                return self.send_json(201, {"session": create_session(title)})
            if path == "/api/chat":
                return self.handle_chat()
            return self.error_json(404, "Not found")
        except Exception as exc:  # noqa: BLE001
            self.log_message("POST error: %s", exc)
            return self.error_json(500, "Internal server error")

    def do_PATCH(self):
        path = urlparse(self.path).path
        try:
            match = SESSION_PATH_RE.match(path)
            if not match:
                return self.error_json(404, "Not found")
            body = self.read_json() or {}
            title = str(body.get("title") or "").strip()[:80]
            if not title:
                return self.error_json(400, "Title is required")
            session = rename_session(match.group(1), title)
            if session is None:
                return self.error_json(404, "Session not found")
            return self.send_json(200, {"session": session})
        except Exception as exc:  # noqa: BLE001
            self.log_message("PATCH error: %s", exc)
            return self.error_json(500, "Internal server error")

    def do_DELETE(self):
        path = urlparse(self.path).path
        try:
            match = SESSION_PATH_RE.match(path)
            if not match:
                return self.error_json(404, "Not found")
            if not delete_session(match.group(1)):
                return self.error_json(404, "Session not found")
            return self.send_bytes(204, b"", "text/plain")
        except Exception as exc:  # noqa: BLE001
            self.log_message("DELETE error: %s", exc)
            return self.error_json(500, "Internal server error")

    # -- chat streaming -----------------------------------------------------

    def handle_chat(self):
        body = self.read_json()
        if not body:
            return self.error_json(400, "Invalid JSON body")

        text = body.get("message")
        if not isinstance(text, str) or not text.strip():
            return self.error_json(400, "Message is required")
        text = text.strip()
        if len(text) > MAX_MESSAGE_CHARS:
            return self.error_json(
                400, f"Message is too long (limit {MAX_MESSAGE_CHARS} characters)"
            )

        session_id = body.get("session_id")
        session = get_session(session_id) if isinstance(session_id, str) else None
        if session is None:
            session = create_session("New chat")
        session_id = session["id"]

        _, new_title = add_user_message(session_id, text)
        history = get_messages(session_id)[-HISTORY_LIMIT:]
        model_messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        model_messages += [
            {"role": message["role"], "content": message["content"]}
            for message in history
            if message["role"] in ("user", "assistant")
        ]

        # Everything from here on is negotiated as a Server-Sent Events stream.
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        def send_event(payload: dict) -> None:
            data = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            self.wfile.write(data.encode("utf-8"))
            self.wfile.flush()

        send_event({"type": "session", "session": get_session(session_id)})

        parts: list[str] = []
        error: str | None = None
        try:
            for delta in stream_reply(model_messages):
                parts.append(delta)
                send_event({"type": "delta", "delta": delta})
        except ProviderError as exc:
            error = str(exc)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            error = None  # client pressed "stop"; keep the partial answer
        except Exception as exc:  # noqa: BLE001
            error = f"Unexpected error: {exc}"

        content = "".join(parts).strip()
        assistant_message = None
        if content:
            assistant_message = add_message(session_id, "assistant", content)

        updated_session = get_session(session_id)
        try:
            if error:
                send_event(
                    {
                        "type": "error",
                        "error": error,
                        "message": assistant_message,
                        "session": updated_session,
                    }
                )
            else:
                send_event(
                    {
                        "type": "done",
                        "message": assistant_message,
                        "session": updated_session,
                    }
                )
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

        if new_title:
            self.log_message("Session %s titled %r", session_id[:8], new_title)


def is_address_in_use(exc: OSError) -> bool:
    return (
        exc.errno in ADDRESS_IN_USE
        or getattr(exc, "winerror", None) in ADDRESS_IN_USE
    )


def port_is_free(host: str, port: int) -> bool:
    """True when nothing is accepting connections on this address."""
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    try:
        with socket.create_connection((probe_host, port), timeout=0.2):
            return False
    except OSError:
        return True


def maybe_open_browser(url: str) -> None:
    """Open the chat UI once, unless disabled or clearly running headless."""
    if os.environ.get("CHAT_NO_BROWSER"):
        return
    if sys.platform not in ("win32", "darwin") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return

    def _open():
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass

    timer = threading.Timer(1.0, _open)
    timer.daemon = True
    timer.start()


def main() -> None:
    global PORT
    if sys.version_info < (3, 8):
        print("Python 3.8 or newer is required.")
        print("Download it from https://www.python.org/downloads/")
        sys.exit(1)

    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        PORT = int(sys.argv[1])

    if PROVIDER == "openai" and not OPENAI_BASE_URL:
        print("The 'openai' provider needs an endpoint.")
        print("Set openai_base_url in config.json (or OPENAI_BASE_URL).")
        sys.exit(1)

    init_db()

    server = None
    for candidate in range(PORT, PORT + 10):
        if not port_is_free(HOST, candidate):
            continue
        try:
            server = ThreadingHTTPServer((HOST, candidate), Handler)
            if candidate != PORT:
                print(f"Port {PORT} is busy; using {candidate} instead.")
            PORT = candidate
            break
        except OSError as exc:
            if is_address_in_use(exc):
                continue
            print(f"Could not start the server on {HOST}:{candidate}: {exc}")
            sys.exit(1)
    if server is None:
        print(f"Could not find a free port between {PORT} and {PORT + 9}.")
        print("Close the other program, or run: python main.py 9000")
        sys.exit(1)

    if PROVIDER == "openai":
        backend = f"OpenAI-compatible API at {OPENAI_BASE_URL}"
        if not OPENAI_API_KEY:
            backend += " (no key)"
    else:
        backend = f"Ollama at {OLLAMA_URL}"

    browse_host = "127.0.0.1" if HOST in ("0.0.0.0", "::") else HOST
    url = f"http://{browse_host}:{PORT}"

    print()
    print(f"  AI Chat is running  ->  {url}")
    print(f"  Model: {MODEL}")
    print(f"  Backend: {backend}")
    if CONFIG:
        print(f"  Config: {CONFIG_PATH}")
    if PROVIDER == "ollama":
        print(f"  Missing model?  ollama pull {MODEL}")
    print("  Press Ctrl+C to stop this window when you are done.")
    print()

    maybe_open_browser(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
