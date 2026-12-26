import os, re, json, sqlite3, secrets, asyncio, time, urllib.request, urllib.parse
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import qrcode
from io import BytesIO

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB = DATA_DIR / "karaoke.sqlite3"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
app = FastAPI(title="Thai Karaoke Party")

def db():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS rooms (
            code TEXT PRIMARY KEY, name TEXT NOT NULL, host_key TEXT NOT NULL,
            created REAL NOT NULL, closed INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS songs (
            id TEXT PRIMARY KEY, room TEXT NOT NULL, video_id TEXT NOT NULL,
            url TEXT NOT NULL, title TEXT NOT NULL, nickname TEXT NOT NULL,
            added REAL NOT NULL, status TEXT NOT NULL DEFAULT 'waiting',
            FOREIGN KEY(room) REFERENCES rooms(code))""")
init_db()

# In-process event fanout; run one application instance as documented.
subscribers: dict[str, set[asyncio.Queue]] = {}
def snapshot(code):
    with db() as c:
        room = c.execute("SELECT code,name,closed FROM rooms WHERE code=?", (code,)).fetchone()
        if not room: return None
        songs = c.execute("""SELECT id,video_id,url,title,nickname,added,status
            FROM songs WHERE room=? AND status IN ('waiting','playing')
            ORDER BY CASE status WHEN 'playing' THEN 0 ELSE 1 END, added""", (code,)).fetchall()
    return {"room": dict(room), "songs": [dict(x) for x in songs]}

async def publish(code):
    data = snapshot(code)
    if data is None: return
    for q in list(subscribers.get(code, set())):
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            try: q.get_nowait()
            except asyncio.QueueEmpty: pass
            try: q.put_nowait(data)
            except asyncio.QueueFull: pass

def get_room(code):
    with db() as c:
        r = c.execute("SELECT * FROM rooms WHERE code=?", (code,)).fetchone()
    if not r or r["closed"]: raise HTTPException(404, "ไม่พบห้องหรือห้องถูกปิดแล้ว")
    return r

def video_id(url):
    s = (url or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s): return s
    patterns = [
        r"(?:youtube\.com/watch\?.*v=)([A-Za-z0-9_-]{11})",
        r"(?:youtu\.be/)([A-Za-z0-9_-]{11})",
        r"(?:youtube\.com/embed/)([A-Za-z0-9_-]{11})",
        r"(?:youtube\.com/shorts/)([A-Za-z0-9_-]{11})",
        r"(?:youtube-nocookie\.com/embed/)([A-Za-z0-9_-]{11})"
    ]
    for p in patterns:
        m = re.search(p, s)
        if m: return m.group(1)
    return None

class CreateRoom(BaseModel):
    name: str = Field(min_length=1, max_length=48)
class JoinSong(BaseModel):
    url: str = Field(min_length=5, max_length=500)
    nickname: str = Field(min_length=1, max_length=24)
class HostAction(BaseModel):
    host_key: str
class SongAction(BaseModel):
    host_key: str
    song_id: str

def host_auth(code, key):
    r = get_room(code)
    if not secrets.compare_digest(r["host_key"], key or ""):
        raise HTTPException(403, "ไม่มีสิทธิ์ควบคุมห้อง")

@app.get("/health")
def health(): return {"ok": True}

@app.get("/", response_class=HTMLResponse)
def home():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")

@app.get("/room/{code}", response_class=HTMLResponse)
def host_page(code: str):
    get_room(code)
    return (Path(__file__).parent / "static" / "host.html").read_text(encoding="utf-8")

@app.get("/join/{code}", response_class=HTMLResponse)
def guest_page(code: str):
    get_room(code)
    return (Path(__file__).parent / "static" / "guest.html").read_text(encoding="utf-8")

@app.post("/api/rooms")
async def create_room(body: CreateRoom, request: Request):
    code = secrets.token_urlsafe(5).replace("-", "").replace("_", "")[:7].upper()
    key = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO rooms(code,name,host_key,created) VALUES(?,?,?,?)",
                  (code, body.name.strip(), key, time.time()))
    base = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    await publish(code)
    return {"code": code, "host_key": key, "host_url": f"{base}/room/{code}",
            "join_url": f"{base}/join/{code}"}

@app.get("/api/rooms/{code}")
def room_state(code: str):
    data = snapshot(code)
    if not data or data["room"]["closed"]: raise HTTPException(404, "ไม่พบห้อง")
    return data

@app.get("/api/rooms/{code}/qr")
def room_qr(code: str, request: Request):
    get_room(code)
    base = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    url = f"{base}/join/{code}"
    img = qrcode.make(url)
    b = BytesIO(); img.save(b, format="PNG")
    return Response(b.getvalue(), media_type="image/png", headers={"Cache-Control":"no-store"})

@app.post("/api/rooms/{code}/songs")
async def add_song(code: str, body: JoinSong):
    get_room(code)
    vid = video_id(body.url)
    if not vid: raise HTTPException(400, "ลิงก์ไม่ถูกต้อง กรุณาใช้ลิงก์ YouTube")
    with db() as c:
        count = c.execute("SELECT COUNT(*) FROM songs WHERE room=? AND status IN ('waiting','playing')", (code,)).fetchone()[0]
        if count >= 300: raise HTTPException(409, "คิวเต็มแล้ว ลองเพิ่มอีกครั้งภายหลัง")
        dup = c.execute("SELECT 1 FROM songs WHERE room=? AND video_id=? AND status IN ('waiting','playing')", (code,vid)).fetchone()
        if dup: raise HTTPException(409, "เพลงนี้อยู่ในคิวแล้ว")
        sid = secrets.token_urlsafe(9)
        title = "YouTube • " + vid
        # Public oEmbed metadata endpoint; this is not YouTube Data API.
        try:
            oembed = "https://www.youtube.com/oembed?url=" + urllib.parse.quote("https://www.youtube.com/watch?v=" + vid, safe="")
            req = urllib.request.Request(oembed, headers={"User-Agent": "ThaiKaraokeParty/1.0"})
            with urllib.request.urlopen(req, timeout=2.5) as response:
                meta = json.loads(response.read(256_000).decode("utf-8"))
                title = str(meta.get("title") or title)[:180]
        except Exception:
            pass
        c.execute("""INSERT INTO songs(id,room,video_id,url,title,nickname,added,status)
                     VALUES(?,?,?,?,?,?,?,'waiting')""",
                  (sid,code,vid,body.url.strip(),title,body.nickname.strip(),time.time()))
    await publish(code)
    return {"ok": True, "id": sid}

@app.get("/api/rooms/{code}/events")
async def events(code: str):
    get_room(code)
    q = asyncio.Queue(maxsize=2)
    subscribers.setdefault(code,set()).add(q)
    async def stream():
        try:
            initial = snapshot(code)
            yield "data: " + json.dumps(initial, ensure_ascii=False) + "\n\n"
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=20)
                    yield "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            subscribers.get(code,set()).discard(q)
    return StreamingResponse(stream(), media_type="text/event-stream",
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.post("/api/rooms/{code}/start")
async def start_song(code: str, body: HostAction):
    host_auth(code, body.host_key)
    with db() as c:
        c.execute("UPDATE songs SET status='waiting' WHERE room=? AND status='playing'",(code,))
        nxt = c.execute("SELECT id FROM songs WHERE room=? AND status='waiting' ORDER BY added LIMIT 1",(code,)).fetchone()
        if nxt: c.execute("UPDATE songs SET status='playing' WHERE id=?",(nxt["id"],))
    await publish(code)
    return {"ok":True}

@app.post("/api/rooms/{code}/ended")
async def song_ended(code: str, body: HostAction):
    host_auth(code, body.host_key)
    with db() as c:
        c.execute("UPDATE songs SET status='done' WHERE room=? AND status='playing'",(code,))
        nxt = c.execute("SELECT id FROM songs WHERE room=? AND status='waiting' ORDER BY added LIMIT 1",(code,)).fetchone()
        if nxt: c.execute("UPDATE songs SET status='playing' WHERE id=?",(nxt["id"],))
    await publish(code)
    return {"ok":True}

@app.post("/api/rooms/{code}/skip")
async def skip_song(code: str, body: HostAction):
    return await song_ended(code, body)

@app.post("/api/rooms/{code}/remove")
async def remove_song(code: str, body: SongAction):
    host_auth(code, body.host_key)
    with db() as c:
        c.execute("DELETE FROM songs WHERE room=? AND id=?",(code,body.song_id))
    await publish(code)
    return {"ok":True}

@app.post("/api/rooms/{code}/clear")
async def clear_queue(code: str, body: HostAction):
    host_auth(code, body.host_key)
    with db() as c:
        c.execute("DELETE FROM songs WHERE room=?",(code,))
    await publish(code)
    return {"ok":True}

@app.post("/api/rooms/{code}/close")
async def close_room(code: str, body: HostAction):
    host_auth(code, body.host_key)
    with db() as c:
        c.execute("UPDATE rooms SET closed=1 WHERE code=?",(code,))
        c.execute("DELETE FROM songs WHERE room=?",(code,))
    await publish(code)
    return {"ok":True}

app.mount("/static", StaticFiles(directory=Path(__file__).parent/"static"), name="static")
