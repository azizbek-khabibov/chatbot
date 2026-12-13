# AI Chat — a ChatGPT-style web app

A small course project: a modern chat website with saved sessions, streamed
replies, Markdown rendering, and a pluggable AI backend.

- **No pip packages, no Node build step.** The whole backend is Python's
  standard library (`http.server`, `sqlite3`, `urllib`).
- **Works immediately** with a free, keyless hosted API (configured in
  `config.json`, no signup, no model download).
- **Can run fully offline** with [Ollama](https://ollama.com) and a small open
  model, or use any OpenAI-compatible API / remote Ollama server.
- **ChatGPT-like UI**: sidebar with sessions, new chat, rename, delete,
  streaming answers, code blocks, copy button, mobile layout.
- **Sessions persist** in a local SQLite database (`chatbot.db`).

```
chatbot/
├── main.py            # HTTP server + API + SQLite storage + model streaming
├── config.json        # which AI backend to use (edit this)
├── static/
│   ├── index.html     # page structure
│   ├── style.css      # ChatGPT-style dark theme, responsive
│   └── app.js         # UI logic, session handling, SSE client, Markdown
├── run.ps1            # one-command start with local Ollama (Windows)
├── run.sh             # one-command start with local Ollama (Linux/WSL/macOS)
└── README.md
```

## Quick start

Requirements: **Python 3.8 or newer** (tested with 3.12 and 3.14) and an
internet connection for the default hosted model. No `pip install`, no API key,
no local model.

```bash
git clone https://github.com/azizbek-khabibov/chatbot.git
cd chatbot
python3 main.py
```

On Windows use `python main.py` instead of `python3 main.py`.

That's it. The server prints the address, opens your browser automatically, and
runs until you press Ctrl+C in that terminal. If the browser does not open,
visit **http://127.0.0.1:8000** manually. If port 8000 is taken, the app picks
the next free port and tells you which one.

By default the app uses a free, keyless hosted endpoint
(`https://text.pollinations.ai/openai`) configured in `config.json`, so you do
not need an API key, an account, or a local model.

> Hosted chats are sent to that third-party service. For private or offline use,
> switch to Ollama below.

## Use a local model (offline)

The helper scripts install Ollama, download a small model once, and run the app
against it (they override `config.json` with `CHAT_PROVIDER=ollama`).

### Windows (PowerShell)

```powershell
.\run.ps1
```

If PowerShell blocks the script:

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

### Linux / WSL / macOS

```bash
chmod +x run.sh
./run.sh
```

### Manual local start

If Ollama is already installed and running:

```bash
ollama pull llama3.2:1b
CHAT_PROVIDER=ollama python main.py       # PowerShell: $env:CHAT_PROVIDER="ollama"
```

> Keep the app and Ollama in the same environment. If `main.py` runs in WSL,
> Ollama must run in WSL too (or point `ollama_url` at a reachable server).

## Use your own Ollama server

Any running Ollama instance works — local, another PC, or a hosted one. Edit
`config.json`:

```json
{
  "provider": "ollama",
  "ollama_url": "http://192.168.1.50:11434",
  "model": "llama3.2:1b"
}
```

If the server requires authentication (for example an Ollama cloud endpoint),
add `"ollama_api_key": "your-token"`.

## Use another hosted API

Any OpenAI-compatible service works (Groq, OpenRouter, Google AI Studio, …).
Edit `config.json` and add your key:

```json
{
  "provider": "openai",
  "openai_base_url": "https://api.groq.com/openai/v1",
  "api_key": "your-key",
  "model": "llama-3.1-8b-instant"
}
```

The API key is optional: it is only sent when set, so keyless endpoints work
too. Prefer environment variables if you do not want the key in a file:

```powershell
$env:OPENAI_BASE_URL = "https://api.groq.com/openai/v1"
$env:OPENAI_API_KEY  = "your-key"
$env:CHAT_MODEL      = "llama-3.1-8b-instant"
python main.py
```

Never commit a real API key.

## Choosing a local model

Smaller models are quicker to download and run on a weak laptop:

| Model              | Size    | Notes                              |
| ------------------ | ------- | ---------------------------------- |
| `qwen2.5:0.5b`     | ~0.4 GB | fastest, lowest quality            |
| `llama3.2:1b`      | ~1.3 GB | **default**, good balance          |
| `qwen2.5:1.5b`     | ~1 GB   | a bit more capable                 |
| `llama3.2:3b`      | ~2 GB   | better answers, slower on CPU      |
| `gemma2:2b`        | ~1.6 GB | good quality, needs a bit more RAM |

Pull it once, then tell the app to use it:

```powershell
ollama pull qwen2.5:0.5b
$env:CHAT_MODEL = "qwen2.5:0.5b"
$env:CHAT_PROVIDER = "ollama"
python main.py
```

Or set `CHAT_MODEL` before running `run.ps1` / `run.sh`, which downloads it for
you.

## Configuration

Settings come from (in order of precedence): environment variables,
`config.json`, then built-in defaults. `config.json` lives next to `main.py`;
point `CHAT_CONFIG` elsewhere if you want a different file.

| Environment variable | `config.json` key | Default                  | Meaning                            |
| -------------------- | ----------------- | ------------------------ | ---------------------------------- |
| `PORT`               | `port`            | `8000`                   | HTTP port (or `python main.py 8001`) |
| `HOST`               | `host`            | `127.0.0.1`              | Bind address                       |
| `CHAT_PROVIDER`      | `provider`        | auto                     | `openai` or `ollama`               |
| `CHAT_MODEL`         | `model`           | `llama3.2:1b`            | Model name for either backend      |
| `OPENAI_BASE_URL`    | `openai_base_url` | *(empty)*                | OpenAI-compatible endpoint         |
| `OPENAI_API_KEY`     | `api_key`         | *(empty)*                | Optional API key                   |
| `OLLAMA_URL`         | `ollama_url`      | `http://127.0.0.1:11434` | Ollama server address              |
| `OLLAMA_API_KEY`     | `ollama_api_key`  | *(empty)*                | Optional Ollama auth token         |
| `SYSTEM_PROMPT`      | `system_prompt`   | helpful assistant text   | System prompt sent with every chat |
| `HISTORY_LIMIT`      | `history_limit`   | `40`                     | Max previous messages as context   |
| `CHAT_DB`            | —                 | `chatbot.db`             | SQLite database path               |
| `CHAT_CONFIG`        | —                 | `config.json`            | Config file path                   |

Without `config.json`, the app defaults to a local Ollama model.

## How it works (for the report)

**Frontend.** A single page app in plain HTML/CSS/JS. The sidebar lists
sessions from `GET /api/sessions`. Sending a message calls `fetch("/api/chat")`
and reads the response as a stream, appending tokens to the assistant bubble as
they arrive. A small hand-written Markdown renderer formats code blocks, lists,
bold/italic and links (HTML is escaped first, so model output cannot inject
markup).

**Backend.** `ThreadingHTTPServer` serves the static files and a JSON API:

| Method & path                    | Purpose                          |
| -------------------------------- | -------------------------------- |
| `GET /api/config`                | Model name and backend type      |
| `GET /api/sessions`              | List sessions (newest first)     |
| `POST /api/sessions`             | Create a session                 |
| `PATCH /api/sessions/{id}`       | Rename a session                 |
| `DELETE /api/sessions/{id}`      | Delete a session and its messages |
| `GET /api/sessions/{id}/messages`| Load a conversation              |
| `POST /api/chat`                 | Send a message, stream the reply |

**Streaming.** `POST /api/chat` saves the user message, builds the context
(system prompt + recent history), then responds with
`Content-Type: text/event-stream`. Each model token becomes
`data: {"type":"delta","delta":"…"}`; the stream ends with a `done` event (or
an `error` event with a readable message). The browser parses these frames and
renders them incrementally.

**Storage.** SQLite with two tables:

```sql
sessions(id TEXT PRIMARY KEY, title TEXT, created_at REAL, updated_at REAL)
messages(id INTEGER PRIMARY KEY, session_id TEXT REFERENCES sessions(id)
         ON DELETE CASCADE, role TEXT, content TEXT, created_at REAL)
```

The first user message automatically becomes the session title. Deleting a
session cascades to its messages.

**Providers.** `stream_ollama()` reads Ollama's newline-delimited JSON stream;
`stream_openai()` reads OpenAI-style SSE. Both yield text chunks to the same
code path, so the rest of the app is provider-agnostic. The provider is chosen
from `config.json` / environment variables at startup.

## Troubleshooting

- **Hosted API error (401, 429, 5xx)** — the free endpoint may be rate-limited
  or down. Wait a moment, add your own key in `config.json`, or switch to a
  local Ollama model.
- **"Could not reach Ollama"** — Ollama isn't running. Run `ollama serve`, or
  start the Ollama app, then make sure it listens on `http://127.0.0.1:11434`.
- **"Model ... is not installed"** — run `ollama pull llama3.2:1b` (or the
  model named in the error).
- **Port already in use** — no action needed: the app automatically uses the
  next free port (e.g. `8001`) and prints the URL.
- **Slow responses** — normal for CPU inference with 1–3B local models. The
  hosted default is usually faster. Use a smaller model (`qwen2.5:0.5b`) or the
  hosted-API mode.
- **Reset all chats** — stop the server and delete `chatbot.db`.
- **WSL vs Windows** — install/run Ollama in the same OS as `main.py`.
  Windows Ollama is not automatically visible inside WSL without extra config.
- **Browser does not open automatically** — visit the URL printed in the
  terminal. Set `CHAT_NO_BROWSER=1` to turn auto-open off.

## Publishing to GitHub

Make the **contents of this folder the repository root**, so that cloning gives
people `main.py` directly:

```bash
cd chatbot
git init -b main
git add .
git commit -m "AI chat web app"
git remote add origin https://github.com/azizbek-khabibov/chatbot.git
git push -u origin main
```

- Do commit `config.json` (it contains no secret) — it is what makes the app
  work with no setup.
- Do not commit `chatbot.db` (your chat history); it is already in
  `.gitignore`.
- If you add a real API key to `config.json`, remove it before committing and
  use environment variables instead.
- An optional `LICENSE` file (e.g. MIT) makes reuse explicit.

## Notes

- The app binds to `127.0.0.1` only, so it is not exposed to the network.
- It opens the browser automatically and falls back to the next free port when
  another app is using 8000.
- The default hosted backend sends conversations to a third-party service.
  Use Ollama for offline/private use; the app itself stores chats locally in
  SQLite.
- Tested with Python 3.12 and 3.14 on Windows and WSL.
