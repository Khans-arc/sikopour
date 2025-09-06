import os
import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, Optional, Set, List

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    Form,
    Query,
    Depends,
    Header,
)
from fastapi.responses import HTMLResponse, PlainTextResponse, JSONResponse
from jose import jwt, JWTError
from sqlmodel import select

from db import init_db, get_session, Message, User

app = FastAPI()

# ============== JWT CONFIG (env-driven) ==============
SECRET_KEY = os.getenv("SECRET_KEY", "supersecretjwtkey_change_me")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

def create_access_token(
    data: dict, expires_delta: timedelta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
):
    to_encode = data.copy()
    expire = datetime.utcnow() + expires_delta
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_token(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("sub")
    except JWTError:
        return None

# ---- REST auth dependency (Authorization: Bearer <token>) ----
def get_current_user(authorization: Optional[str] = Header(None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise PlainTextResponse("Unauthorized", status_code=401)
    token = authorization.split(" ", 1)[1]
    username = verify_token(token)
    if not username:
        raise PlainTextResponse("Unauthorized", status_code=401)
    return username

# ============== HTML UI ==============
html = """
<!DOCTYPE html>
<html>
  <head>
    <meta charset="utf-8">
    <title>Sikopour Chat</title>
    <style>
      body{font-family:system-ui;margin:2rem;max-width:1000px}
      input,select{padding:.5rem;margin:.2rem}
      button{padding:.5rem .9rem}
      #layout{display:grid;grid-template-columns:2fr 1fr;gap:12px;align-items:start}
      #messages{list-style:none;padding:0;max-height:360px;overflow:auto;border:1px solid #eee;border-radius:8px;padding:.5rem;background:#fff}
      #users{list-style:none;padding:.5rem;border:1px solid #eee;border-radius:8px;max-height:360px;overflow:auto;background:#fff}
      #users li{padding:.2rem 0;border-bottom:1px dashed #f0f0f0}
      #users .me{font-weight:700}
      #messages li{padding:.2rem 0}
      .muted{opacity:.7;font-style:italic}
      .sys{color:#666}
      code{background:#f5f5f5;padding:0 .25rem;border-radius:4px}
      #typing{height:22px;color:#6b7280;margin:.25rem 0 .5rem}
    </style>
  </head>
  <body>
    <h1>💬 Sikopour Chat</h1>

    <div id="auth">
      <h2>Login / Signup</h2>
      <form id="signupForm" onsubmit="signup(event)">
        <input id="su_user" type="text" placeholder="New username" required>
        <input id="su_pass" type="password" placeholder="New password" required>
        <button>Sign Up</button>
      </form>
      <form id="loginForm" onsubmit="login(event)">
        <input id="li_user" type="text" placeholder="Username" required>
        <input id="li_pass" type="password" placeholder="Password" required>
        <button>Login</button>
      </form>
      <p id="authMsg"></p>
    </div>

    <div id="chat" style="display:none;">
      <div class="muted">Logged in as: <b id="userLabel"></b> — Token: <code id="tokenPreview"></code></div>

      <form id="joinForm" onsubmit="joinChat(event)">
        <select id="mode">
          <option value="group">Group</option>
          <option value="dm">Direct (1:1)</option>
        </select>
        <input id="target" type="text" placeholder="Group or Friend name" required>
        <button>Join</button>
      </form>

      <div id="layout">
        <div>
          <div id="typing"></div>
          <form onsubmit="sendMessage(event)">
            <input id="messageText" type="text" autocomplete="off" placeholder="Type a message" />
            <button>Send</button>
          </form>
          <ul id="messages"></ul>
          <button onclick="leave()">Leave</button>
        </div>

        <div>
          <h3>Online users</h3>
          <ul id="users"></ul>
        </div>
      </div>
    </div>

    <script>
      let ws, user, roomKey, token;

      async function signup(e){
        e.preventDefault();
        const u=document.getElementById("su_user").value.trim();
        const p=document.getElementById("su_pass").value;
        const r=await fetch("/signup",{method:"POST",body:new URLSearchParams({username:u,password:p})});
        document.getElementById("authMsg").innerText=await r.text();
      }

      async function login(e){
        e.preventDefault();
        const u=document.getElementById("li_user").value.trim();
        const p=document.getElementById("li_pass").value;
        const r=await fetch("/login",{method:"POST",body:new URLSearchParams({username:u,password:p})});
        if(r.ok){
          token = await r.text();
          user = u;
          document.getElementById("auth").style.display="none";
          document.getElementById("chat").style.display="block";
          document.getElementById("userLabel").innerText=user;
          document.getElementById("tokenPreview").innerText=token.slice(0,20)+"...";
        }else{
          document.getElementById("authMsg").innerText="❌ Invalid login";
        }
      }

      function renderUsers(list){
        const ul = document.getElementById("users");
        ul.innerHTML = "";
        list.forEach(name=>{
          const li = document.createElement("li");
          if(name === user) li.className = "me";
          li.textContent = name;
          ul.appendChild(li);
        });
      }

      // --- Typing UI state ---
      const typingDiv = document.getElementById("typing");
      const typingMap = new Map(); // name -> timeout id
      function showTyping(name, on){
        if(on){
          // refresh timer for this name
          if(typingMap.has(name)){
            clearTimeout(typingMap.get(name));
          }
          typingMap.set(name, setTimeout(()=>{ typingMap.delete(name); renderTyping(); }, 2000));
        }else{
          if(typingMap.has(name)){
            clearTimeout(typingMap.get(name));
            typingMap.delete(name);
          }
        }
        renderTyping();
      }
      function renderTyping(){
        const names = Array.from(typingMap.keys()).filter(n => n !== user);
        if(names.length === 0){
          typingDiv.textContent = "";
          return;
        }
        if(names.length === 1){
          typingDiv.textContent = names[0] + " is typing…";
        }else if(names.length === 2){
          typingDiv.textContent = names[0] + " and " + names[1] + " are typing…";
        }else{
          typingDiv.textContent = names.slice(0,2).join(", ") + " and others are typing…";
        }
      }

      let typingSent = false;
      let typingStopTimer = null;
      function hookTyping(){
        const input = document.getElementById("messageText");
        input.addEventListener("input", ()=>{
          if(ws && ws.readyState===WebSocket.OPEN){
            if(!typingSent){
              ws.send("__TYPING__:" + JSON.stringify({ on: true }));
              typingSent = true;
            }
            if(typingStopTimer) clearTimeout(typingStopTimer);
            typingStopTimer = setTimeout(()=>{
              ws.send("__TYPING__:" + JSON.stringify({ on: false }));
              typingSent = false;
            }, 1200);
          }
        });
        input.addEventListener("blur", ()=>{
          if(ws && ws.readyState===WebSocket.OPEN && typingSent){
            ws.send("__TYPING__:" + JSON.stringify({ on: false }));
            typingSent = false;
          }
        });
      }

      function joinChat(e){
        e.preventDefault();
        const mode=document.getElementById("mode").value;
        const target=document.getElementById("target").value.trim();
        if(!target){ alert("Enter a name"); return; }

        if(mode==="group"){
          roomKey="group:"+target;
        }else{
          const pair=[user,target].sort((a,b)=>a.localeCompare(b));
          roomKey="dm:"+pair[0]+"__"+pair[1];
        }

        ws = new WebSocket("ws://localhost:8000/ws/"+encodeURIComponent(roomKey)+"/"+encodeURIComponent(user)+"?token="+encodeURIComponent(token));

        ws.onopen = ()=>{
          ws.send("__HISTORY__REQUEST__");
          hookTyping();
        };

        ws.onmessage = (ev)=>{
          // presence payload
          if(ev.data.startsWith("__USERS__:")){
            const arr = JSON.parse(ev.data.replace("__USERS__:",""));
            renderUsers(arr);
            return;
          }
          // typing payload
          if(ev.data.startsWith("__TYPING__:")){
            const obj = JSON.parse(ev.data.replace("__TYPING__:",""));
            // obj = {user: "Alex", on: true/false}
            showTyping(obj.user, obj.on);
            return;
          }

          const li=document.createElement("li");
          li.textContent=ev.data;
          if(ev.data.startsWith("🔵")||ev.data.startsWith("🔴")) li.className="sys";
          document.getElementById("messages").appendChild(li);
          li.scrollIntoView({behavior:"smooth",block:"end"});
        };

        ws.onclose = ()=>{
          const li=document.createElement("li");
          li.textContent="⚠️ Disconnected.";
          li.className="muted";
          document.getElementById("messages").appendChild(li);
          renderUsers([]);
          typingMap.clear(); renderTyping();
        };
      }

      function sendMessage(e){
        e.preventDefault();
        const input=document.getElementById("messageText");
        const text=input.value.trim();
        if(!text) return;
        if(ws && ws.readyState===WebSocket.OPEN){
          // stop typing immediately on send
          if(typingSent){
            ws.send("__TYPING__:{\\"on\\":false}");
            typingSent = false;
          }
          ws.send(text);
          input.value="";
          input.focus();
        }
      }

      function leave(){
        if(ws){ ws.close(); }
        document.getElementById("messages").innerHTML="";
        renderUsers([]);
        typingMap.clear(); renderTyping();
      }
    </script>
  </body>
</html>
"""

# ============== Startup & Auth Routes ==============
@app.on_event("startup")
def on_startup():
    init_db()

@app.get("/")
async def home():
    return HTMLResponse(html)

@app.post("/signup")
async def signup(username: str = Form(...), password: str = Form(...)):
    with get_session() as session:
        exists = session.exec(select(User).where(User.username == username)).first()
        if exists:
            return PlainTextResponse("Username already exists", status_code=400)
        user = User.create(username, password)
        session.add(user)
        session.commit()
    return PlainTextResponse("✅ User created")

@app.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    with get_session() as session:
        user = session.exec(select(User).where(User.username == username)).first()
        if not user or not user.verify_password(password):
            return PlainTextResponse("Invalid credentials", status_code=401)
        token = create_access_token({"sub": username})
        return PlainTextResponse(token)

# ============== Presence-aware Room Manager ==============
class RoomManager:
    def __init__(self):
        # room_key -> {username: websocket}
        self.rooms_users: Dict[str, Dict[str, WebSocket]] = defaultdict(dict)

    def list_usernames(self, room_key: str) -> List[str]:
        return sorted(self.rooms_users.get(room_key, {}).keys(), key=str.lower)

    async def broadcast_users(self, room_key: str):
        users = self.list_usernames(room_key)
        payload = "__USERS__:" + json.dumps(users)
        for ws in list(self.rooms_users.get(room_key, {}).values()):
            try:
                await ws.send_text(payload)
            except Exception:
                pass  # ignore broken sockets

    async def connect(self, room_key: str, websocket: WebSocket, username: str):
        await websocket.accept()
        self.rooms_users[room_key][username] = websocket
        # announce join
        for ws in list(self.rooms_users[room_key].values()):
            try:
                await ws.send_text(f"🔵 {username} joined")
            except Exception:
                pass
        await self.broadcast_users(room_key)

    def disconnect(self, room_key: str, websocket: WebSocket, username: str):
        users = self.rooms_users.get(room_key)
        if users and users.get(username) is websocket:
            users.pop(username, None)

    async def broadcast(self, room_key: str, message: str):
        for ws in list(self.rooms_users.get(room_key, {}).values()):
            try:
                await ws.send_text(message)
            except Exception:
                pass

    async def broadcast_except(self, room_key: str, exclude_username: str, message: str):
        for name, ws in list(self.rooms_users.get(room_key, {}).items()):
            if name == exclude_username:
                continue
            try:
                await ws.send_text(message)
            except Exception:
                pass

manager = RoomManager()

# ============== WebSocket (JWT-protected) ==============
@app.websocket("/ws/{room_key}/{username}")
async def ws_handler(websocket: WebSocket, room_key: str, username: str, token: str = Query(...)):
    real_user = verify_token(token)
    if not real_user or real_user != username:
        await websocket.close(code=1008)
        return

    await manager.connect(room_key, websocket, username)

    with get_session() as session:
        try:
            while True:
                data = await websocket.receive_text()

                # send last 20 messages as history
                if data == "__HISTORY__REQUEST__":
                    stmt = (
                        select(Message)
                        .where(Message.room_key == room_key)
                        .order_by(Message.id.desc())
                        .limit(20)
                    )
                    rows = list(session.exec(stmt))
                    for m in reversed(rows):
                        ts = m.ts.strftime("%H:%M")
                        await websocket.send_text(f"[{ts}] {m.username}: {m.text}")
                    continue

                # typing control messages (do not save to DB)
                if data.startswith("__TYPING__:"):
                    try:
                        obj = json.loads(data.replace("__TYPING__:", ""))
                        on = bool(obj.get("on"))
                    except Exception:
                        on = False
                    payload = "__TYPING__:" + json.dumps({"user": username, "on": on})
                    await manager.broadcast_except(room_key, username, payload)
                    continue

                # normal chat message -> save and broadcast
                msg = Message(
                    room_key=room_key, username=username, text=data, ts=datetime.utcnow()
                )
                session.add(msg)
                session.commit()
                await manager.broadcast(room_key, f"{username}: {data}")

        except WebSocketDisconnect:
            manager.disconnect(room_key, websocket, username)
            await manager.broadcast(room_key, f"🔴 {username} left")
            await manager.broadcast_users(room_key)

# ============== REST API (JWT-protected) ==============
@app.get("/api/messages/{room_key}")
async def api_messages(room_key: str, limit: int = 50, current_user: str = Depends(get_current_user)):
    limit = max(1, min(limit, 200))
    with get_session() as session:
        stmt = (
            select(Message)
            .where(Message.room_key == room_key)
            .order_by(Message.id.desc())
            .limit(limit)
        )
        rows = list(session.exec(stmt))
        items = [
            {
                "id": m.id,
                "room_key": m.room_key,
                "username": m.username,
                "text": m.text,
                "ts": m.ts.isoformat(),
            }
            for m in rows
        ]
        items.reverse()
        return {"room_key": room_key, "count": len(items), "items": items}

@app.get("/api/rooms")
async def api_rooms(current_user: str = Depends(get_current_user)):
    # active rooms = rooms that currently have at least one connected user
    active = sorted([rk for rk, users in manager.rooms_users.items() if len(users) > 0])

    # known rooms from DB (any room that has ever had a message)
    with get_session() as session:
        room_rows = session.exec(select(Message.room_key).distinct()).all()
        known = sorted(set(room_rows))

    return {"active": active, "known": known}

@app.get("/api/users/{username}")
async def api_user_profile(username: str, current_user: str = Depends(get_current_user)):
    with get_session() as session:
        user = session.exec(select(User).where(User.username == username)).first()
        if not user:
            return JSONResponse({"error": "not found"}, status_code=404)
        # total messages by this user
        count = session.exec(select(Message).where(Message.username == username)).count()
        return {"username": username, "messages": count}
