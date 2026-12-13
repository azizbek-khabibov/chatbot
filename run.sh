#!/usr/bin/env bash
# Install Ollama (if needed), download the model, and start the AI Chat app.
set -euo pipefail
cd "$(dirname "$0")"

MODEL="${CHAT_MODEL:-llama3.2:1b}"

if ! command -v ollama >/dev/null 2>&1; then
    echo "Ollama not found. Installing it (this may ask for sudo)..."
    curl -fsSL https://ollama.com/install.sh | sh
fi

if ! curl -fsS http://127.0.0.1:11434 >/dev/null 2>&1; then
    echo "Starting the Ollama server..."
    (ollama serve >/dev/null 2>&1 &) || true
    for _ in $(seq 1 60); do
        sleep 0.5
        curl -fsS http://127.0.0.1:11434 >/dev/null 2>&1 && break
    done
fi

if ! ollama list 2>/dev/null | grep -q "$MODEL"; then
    echo "Downloading model '$MODEL' (first run only, this can take a few minutes)..."
    ollama pull "$MODEL"
fi

if command -v python3 >/dev/null 2>&1; then
    PYTHON=python3
elif command -v python >/dev/null 2>&1; then
    PYTHON=python
else
    echo "Python 3 was not found. Install it first." >&2
    exit 1
fi

echo ""
echo "Starting AI Chat at http://127.0.0.1:8000"
echo "Press Ctrl+C to stop."
echo ""
# Use the local Ollama model even if config.json points at a hosted API.
export CHAT_PROVIDER=ollama
exec "$PYTHON" main.py
