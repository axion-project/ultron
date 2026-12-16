# ~/.ultron/server.py
import os, json, uuid, sqlite3, asyncio, httpx
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv

ROOT = Path(__file__).parent
DB = ROOT / "ultron.db"
STATIC = ROOT / "static"

load_dotenv(ROOT / "secrets.env")

OPENROUTER_KEY = os.getenv("OPENROUTER_KEY")
NVIDIA_KEY = os.getenv("NVIDIA_KEY")
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "nvidia/nemotron-3.5-super-vl:free")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

# ─── DB Helpers ──────────────────────────────────────────
def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            model TEXT,
            tokens_in INTEGER,
            tokens_out INTEGER,
            latency_ms INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            title TEXT,
            model TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS memory (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            category TEXT,
            confidence REAL DEFAULT 1.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_memory_category ON memory(category);
        """)

def get_session(session_id: str):
    with db() as con:
        return con.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()

def create_session(model: str) -> str:
    sid = str(uuid.uuid4())[:8]
    with db() as con:
        con.execute("INSERT INTO sessions (id, model) VALUES (?, ?)", (sid, model))
    return sid

def add_message(session_id: str, role: str, content: str, model: str = None, **meta):
    with db() as con:
        con.execute("""
            INSERT INTO messages (session_id, role, content, model, tokens_in, tokens_out, latency_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (session_id, role, content, model, meta.get("tokens_in"), meta.get("tokens_out"), meta.get("latency_ms")))
        con.execute("UPDATE sessions SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (session_id,))

def get_history(session_id: str, limit: int = 30):
    with db() as con:
        rows = con.execute("""
            SELECT role, content FROM messages WHERE session_id=? ORDER BY created_at DESC LIMIT ?
        """, (session_id, limit)).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

# ─── Models ──────────────────────────────────────────────
class ChatReq(BaseModel):
    message: str
    session_id: str | None = None
    model: str | None = None
    stream: bool = True
    reasoning: bool | None = None

class SessionReq(BaseModel):
    title: str | None = None
    model: str | None = None

class MemoryExtractReq(BaseModel):
    session_id: str

# ─── LLM Call ────────────────────────────────────────────
# Map OpenRouter model IDs to NVIDIA direct API model IDs
NVIDIA_MODEL_MAP = {
    "nvidia/nemotron-3.5-super-vl:free": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-ultra": "nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/nemotron-3-ultra-550b-a55b:free": "nvidia/nemotron-3-ultra-550b-a55b",
}

def resolve_nvidia_model(model: str) -> str:
    """Convert OpenRouter model ID to NVIDIA direct API model ID."""
    return NVIDIA_MODEL_MAP.get(model, model)

async def call_llm_stream(messages: list[dict], model: str, reasoning: bool = True):
    # Use NVIDIA direct API for nvidia/* models, OpenRouter for others
    use_nvidia_direct = model.startswith("nvidia/")
    url = NVIDIA_URL if use_nvidia_direct else OPENROUTER_URL
    headers = {
        "Authorization": f"Bearer {NVIDIA_KEY if use_nvidia_direct else OPENROUTER_KEY}",
        "Content-Type": "application/json",
    }
    # Use correct model name for NVIDIA direct API
    api_model = resolve_nvidia_model(model) if use_nvidia_direct else model
    payload = {"model": api_model, "messages": messages, "stream": True}
    if reasoning is not None:
        payload["reasoning"] = {"exclude": not reasoning}
    
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code != 200:
                error_text = await resp.aread()
                yield f'{{"error": "API error {resp.status_code}", "detail": {error_text.decode()!r}}}'
                return
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    data = line[6:]
                    if data != "[DONE]":
                        yield data

async def call_llm_sync(messages: list[dict], model: str):
    # Use NVIDIA direct API for nvidia/* models, OpenRouter for others
    use_nvidia_direct = model.startswith("nvidia/")
    url = NVIDIA_URL if use_nvidia_direct else OPENROUTER_URL
    headers = {
        "Authorization": f"Bearer {NVIDIA_KEY if use_nvidia_direct else OPENROUTER_KEY}",
        "Content-Type": "application/json",
    }
    # Use correct model name for NVIDIA direct API
    api_model = resolve_nvidia_model(model) if use_nvidia_direct else model
    payload = {"model": api_model, "messages": messages, "stream": False}
    
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(url, headers=headers, json=payload)
        text = resp.text.strip()
        # Debug logging
        print(f"DEBUG: Response status={resp.status_code}, text[:200]={text[:200]}")
        # NVIDIA sometimes returns SSE even with stream=false, or multiple JSON objects
        if text.startswith("data: "):
            # Parse SSE format
            for line in text.split('\n'):
                line = line.strip()
                if line.startswith("data: ") and line[6:] != "[DONE]":
                    try:
                        return json.loads(line[6:])
                    except:
                        continue
            return {"choices": [{"message": {"content": ""}}]}
        # Try parsing as JSON
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            # Try to extract first valid JSON object from concatenated response
            for i, ch in enumerate(text):
                if ch == '{':
                    try:
                        return json.loads(text[i:])
                    except:
                        continue
            # Log the raw response for debugging
            print(f"DEBUG: Failed to parse response: {text[:500]}")
            raise

# ─── FastAPI ─────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")

@app.post("/api/chat")
async def chat(req: ChatReq):
    session_id = req.session_id or create_session(req.model or DEFAULT_MODEL)
    model = req.model or DEFAULT_MODEL
    
    add_message(session_id, "user", req.message, model)
    
    with db() as con:
        mem = [row["value"] for row in con.execute("SELECT value FROM memory WHERE category IN ('fact','preference','context')")]
    system = "You are Ultron. " + " ".join(mem) if mem else "You are Ultron."
    
    messages = [{"role": "system", "content": system}] + get_history(session_id) + [{"role": "user", "content": req.message}]
    
    if req.stream:
        async def gen():
            full = []
            async for chunk in call_llm_stream(messages, model, req.reasoning):
                full.append(chunk)
                yield f"data: {chunk}\n\n"
            try:
                import json as _json
                content = "".join(_json.loads(c)["choices"][0]["delta"].get("content", "") for c in full if c.strip() != "[DONE]")
                add_message(session_id, "assistant", content, model)
            except:
                pass
        return StreamingResponse(gen(), media_type="text/event-stream")
    else:
        resp = await call_llm_sync(messages, model)
        content = resp["choices"][0]["message"]["content"]
        add_message(session_id, "assistant", content, model)
        return {"content": content, "session_id": session_id}

@app.get("/api/config")
async def get_config():
    return {"default_model": DEFAULT_MODEL}

@app.get("/api/sessions")
async def list_sessions():
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 50")]

@app.get("/api/session/{session_id}")
async def get_session_msgs(session_id: str):
    return {"messages": get_history(session_id), "session": get_session(session_id)}

@app.post("/api/memory")
async def save_memory(req: Request):
    data = await req.json()
    with db() as con:
        con.execute("INSERT OR REPLACE INTO memory (key, value, category) VALUES (?, ?, ?)", 
                    (data["key"], data["value"], data.get("category", "context")))
    return {"ok": True}

@app.get("/api/memory")
async def get_memory(category: str = None):
    with db() as con:
        q = "SELECT * FROM memory" + (" WHERE category=?" if category else "")
        args = (category,) if category else ()
        return [dict(r) for r in con.execute(q, args)]

# ─── Session Management ─────────────────────────────────
@app.post("/api/sessions")
async def create_new_session(req: SessionReq):
    model = req.model or DEFAULT_MODEL
    sid = create_session(model)
    if req.title:
        with db() as con:
            con.execute("UPDATE sessions SET title=? WHERE id=?", (req.title, sid))
    return {"id": sid, "model": model, "title": req.title}

@app.patch("/api/session/{session_id}")
async def update_session(session_id: str, req: SessionReq):
    with db() as con:
        if req.title:
            con.execute("UPDATE sessions SET title=? WHERE id=?", (req.title, session_id))
        if req.model:
            con.execute("UPDATE sessions SET model=? WHERE id=?", (req.model, session_id))
    return {"ok": True}

@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    with db() as con:
        con.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        con.execute("DELETE FROM sessions WHERE id=?", (session_id,))
    return {"ok": True}

# ─── Memory Extraction Job ──────────────────────────────
async def extract_memory_from_session(session_id: str):
    """Extract facts, preferences, and context from a session using LLM."""
    messages = get_history(session_id, limit=50)
    if len(messages) < 2:
        print(f"DEBUG: Session {session_id} has only {len(messages)} messages, skipping")
        return
    
    extract_prompt = """Extract key facts, preferences, and context from this conversation. 
Return a JSON array of objects with: {"key": "unique_key", "value": "extracted_info", "category": "fact|preference|context"}
Only extract durable, reusable information. Ignore transient conversation content.
Example: {"key": "user_name", "value": "User's name is Alex", "category": "fact"}"""
    
    extraction_messages = [
        {"role": "system", "content": extract_prompt},
        *messages,
        {"role": "user", "content": "Extract memory from above conversation. Return ONLY valid JSON array."}
    ]
    
    try:
        print(f"DEBUG: Starting extraction for session {session_id}")
        resp = await call_llm_sync(extraction_messages, DEFAULT_MODEL)
        print(f"DEBUG: Got response: {resp.keys()}")
        content = resp["choices"][0]["message"]["content"]
        print(f"DEBUG extract: session={session_id}, content={content[:500]}")
        import json as _json
        try:
            extracted = _json.loads(content)
            print(f"DEBUG: Parsed JSON, type={type(extracted)}, len={len(extracted) if isinstance(extracted, list) else 'N/A'}")
            if isinstance(extracted, list):
                with db() as con:
                    for item in extracted:
                        if all(k in item for k in ("key", "value", "category")):
                            con.execute("""
                                INSERT OR REPLACE INTO memory (key, value, category, confidence)
                                VALUES (?, ?, ?, ?)
                            """, (item["key"], item["value"], item["category"], 0.8))
                print(f"DEBUG: Extracted {len(extracted)} memories from session {session_id}")
            else:
                print(f"DEBUG: Not a list: {type(extracted)}")
        except _json.JSONDecodeError as e:
            print(f"DEBUG: JSON parse failed: {e}, content={content[:500]}")
    except Exception as e:
        import traceback
        print(f"Memory extraction failed: {e}")
        traceback.print_exc()

@app.post("/api/memory/extract")
async def extract_memory(req: MemoryExtractReq):
    await extract_memory_from_session(req.session_id)
    return {"ok": True}

@app.post("/api/memory/extract-all")
async def extract_all_memory():
    with db() as con:
        sessions = [r["id"] for r in con.execute("SELECT id FROM sessions")]
    # Run in background to avoid blocking
    import asyncio
    asyncio.create_task(run_extract_all(sessions))
    return {"ok": True, "sessions_queued": len(sessions)}

async def run_extract_all(sessions):
    for sid in sessions:
        await extract_memory_from_session(sid)

# ─── Model Config ───────────────────────────────────────
# NVIDIA models use NVIDIA direct API (integrate.api.nvidia.com)
# Other models use OpenRouter
AVAILABLE_MODELS = [
    {"id": "nvidia/nemotron-3.5-super-vl:free", "name": "Nemotron 3.5 Super VL (NVIDIA Direct)", "vision": True},
    {"id": "nvidia/nemotron-3-ultra", "name": "Nemotron 3 Ultra (NVIDIA Direct)", "vision": False},
    {"id": "google/gemma-2-9b-it:free", "name": "Gemma 2 9B (OpenRouter Free)", "vision": False},
    {"id": "meta-llama/llama-3.1-8b-instruct:free", "name": "Llama 3.1 8B (OpenRouter Free)", "vision": False},
    {"id": "mistralai/mistral-7b-instruct:free", "name": "Mistral 7B (OpenRouter Free)", "vision": False},
]

@app.get("/api/models")
async def list_models():
    return {"models": AVAILABLE_MODELS, "default": DEFAULT_MODEL}

@app.post("/api/config/model")
async def set_default_model(req: Request):
    global DEFAULT_MODEL
    data = await req.json()
    model = data.get("model")
    if model and any(m["id"] == model for m in AVAILABLE_MODELS):
        DEFAULT_MODEL = model
        # Update .env file
        env_path = ROOT / "secrets.env"
        content = env_path.read_text()
        lines = content.split('\n')
        for i, line in enumerate(lines):
            if line.startswith("DEFAULT_MODEL="):
                lines[i] = f"DEFAULT_MODEL={model}"
                break
        else:
            lines.append(f"DEFAULT_MODEL={model}")
        env_path.write_text('\n'.join(lines))
        return {"ok": True, "model": model}
    return {"ok": False, "error": "Invalid model"}

# ─── WebSocket for real-time HUD ────────────────────────
@app.websocket("/ws")
async def ws(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            msg = await ws.receive_json()
            if msg["type"] == "chat":
                session_id = msg.get("session_id") or create_session(DEFAULT_MODEL)
                model = msg.get("model", DEFAULT_MODEL)
                add_message(session_id, "user", msg["content"], model)
                
                with db() as con:
                    mem = [row["value"] for row in con.execute("SELECT value FROM memory WHERE category IN ('fact','preference','context')")]
                system = "You are Ultron. " + " ".join(mem) if mem else "You are Ultron."
                messages = [{"role": "system", "content": system}] + get_history(session_id) + [{"role": "user", "content": msg["content"]}]
                
                async for chunk in call_llm_stream(messages, model):
                    await ws.send_text(json.dumps({"type": "chunk", "data": chunk}))
                await ws.send_text(json.dumps({"type": "done", "session_id": session_id}))
    except WebSocketDisconnect:
        pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8250, log_level="warning")