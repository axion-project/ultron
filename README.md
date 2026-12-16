# Ultron — Termux-Native Voice Assistant

A personal AI assistant running entirely in Termux on Android. Built with FastAPI + vanilla JavaScript (Three.js), featuring push-to-talk, streaming chat, neural orb HUD, and persistent memory.

![Ultron HUD](https://img.shields.io/badge/Platform-Termux%20%2F%20Android-green)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## Features

| Feature | Description |
|---------|-------------|
| **Push-to-Talk** | Hold 🎙 button, speak, release → streams to LLM via Web Speech API |
| **Streaming Chat** | Server-sent events (SSE) for real-time token-by-token responses |
| **Neural Orb HUD** | Three.js particle sphere reacting to listening/thinking/speaking states |
| **Session Management** | Sidebar (☰) with session list, rename, delete, new chat |
| **Model Selector** | Dropdown (🤖) with NVIDIA direct API + OpenRouter free models |
| **Settings Modal** | (⚙) Toggle reasoning tokens, TTS, auto-memory-extraction |
| **Long-term Memory** | Auto-extracts facts/preferences/context from conversations via LLM |
| **Text Input Fallback** | Tap chat area to type when voice isn't available |
| **TTS Responses** | Click assistant messages to hear them spoken |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Chrome on Android                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │  Three.js   │  │ SpeechReco  │  │  speechSynthesis    │  │
│  │  Neural Orb │  │  (PTT)      │  │  (TTS)              │  │
│  └──────┬──────┘  └──────┬──────┘  └──────────┬──────────┘  │
│         │                │                    │             │
│         └────────────────┼────────────────────┘             │
│                          ▼                                   │
│              ┌─────────────────────┐                         │
│              │   HTTP / SSE        │                         │
│              │   (port 8250)       │                         │
│              └──────────┬──────────┘                         │
└─────────────────────────┼────────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                    Termux (Linux on Android)                  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │  FastAPI    │  │  SQLite     │  │  httpx (async)      │  │
│  │  Server     │  │  (messages, │  │  → NVIDIA Direct    │  │
│  │  :8250      │  │   sessions, │  │  → OpenRouter       │  │
│  └─────────────┘  │   memory)   │  └─────────────────────┘  │
│                   └─────────────┘                            │
└─────────────────────────────────────────────────────────────┘
```

---

## Quick Start

### Prerequisites
- **Termux** (F-Droid version recommended)
- **Chrome on Android** (Firefox lacks `SpeechRecognition`)
- **API Keys**: NVIDIA and/or OpenRouter

### Install

```bash
# In Termux
pkg update && pkg install python git
git clone https://github.com/YOUR_USERNAME/ultron.git
cd ultron
pip install -r requirements.txt  # or: pip install fastapi uvicorn httpx python-dotenv

# Add API keys
cp secrets.env.example secrets.env
# Edit secrets.env with your keys
```

### Run

```bash
# Start server (background)
python server.py &

# Or use CLI wrapper
ultron start
ultron status
ultron logs
ultron stop
```

### Access

Open in **Chrome on Android**:
```
http://<termux-ip>:8250
```

Find your Termux IP:
```bash
ifconfig | grep "inet.*broadcast"
```

---

## Configuration

### `secrets.env`
```env
OPENROUTER_KEY=sk-or-v1-xxxxx
NVIDIA_KEY=nvapi-xxxxx
DEFAULT_MODEL=nvidia/nemotron-3.5-super-vl:free
```

### Available Models

| Model | Provider | Vision |
|-------|----------|--------|
| `nvidia/nemotron-3.5-super-vl:free` | NVIDIA Direct | ✅ |
| `nvidia/nemotron-3-ultra` | NVIDIA Direct | ❌ |
| `google/gemma-2-9b-it:free` | OpenRouter | ❌ |
| `meta-llama/llama-3.1-8b-instruct:free` | OpenRouter | ❌ |
| `mistralai/mistral-7b-instruct:free` | OpenRouter | ❌ |

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/` | Serves HUD |
| `POST` | `/api/chat` | Streaming/non-streaming chat |
| `GET` | `/api/models` | List available models |
| `POST` | `/api/config/model` | Set default model |
| `GET` | `/api/sessions` | List sessions |
| `GET` | `/api/session/{id}` | Get session messages |
| `POST` | `/api/sessions` | Create new session |
| `PATCH` | `/api/session/{id}` | Update session |
| `DELETE` | `/api/session/{id}` | Delete session |
| `GET` | `/api/memory` | List memories |
| `POST` | `/api/memory/extract` | Extract memory from session |
| `POST` | `/api/memory/extract-all` | Extract from all sessions |
| `WS` | `/ws` | WebSocket (optional real-time) |

---

## Project Structure

```
.ultron/
├── server.py          # FastAPI server (~400 lines)
├── static/
│   └── index.html     # Single-file HUD (~750 lines)
├── cli.py             # CLI wrapper (ultron start|stop|status|logs)
├── install.sh         # One-shot installer
├── secrets.env        # API keys (gitignored)
├── ultron.db          # SQLite database (gitignored)
├── requirements.txt   # Python deps
└── README.md
```

---

## Development

### Add a Model
Edit `server.py` → `AVAILABLE_MODELS` list:
```python
AVAILABLE_MODELS = [
    {"id": "provider/model", "name": "Display Name", "vision": False},
]
```
- `nvidia/*` → routes to NVIDIA Direct API
- Others → routes to OpenRouter

### Memory Extraction
Runs automatically after each response (toggle in settings). Uses LLM to extract:
- **Facts**: "User lives in Tokyo"
- **Preferences**: "User prefers concise answers"
- **Context**: "User is building a Rust project"

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| PTT button disabled | Use Chrome (not Firefox); grant microphone permission |
| "Connecting…" stuck | WebSocket timeout → falls back to HTTP automatically |
| Orb not rendering | WebGL unavailable → chat still works |
| Can't reach from phone | Same Wi-Fi required; or use `ssh -R 8250:localhost:8250` tunnel |
| CORS errors | Server has no CORS middleware; use same-origin or add middleware |

---

## License

MIT — do whatever you want.

---

*Built for Termux. No native Android code. Pure web stack.*