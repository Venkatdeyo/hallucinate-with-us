"""Customer portal API + static front end.  uvicorn portal.server:app --port 8000"""
import secrets
import threading
from pathlib import Path

from fastapi import BackgroundTasks, Cookie, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

import auth
import config
import portal_store
from portal import chatbot, data

app = FastAPI(title="Utilico Customer Portal")
SESSIONS: dict[str, dict] = {}
STATIC = Path(__file__).parent / "static"
portal_store.init()


def _start_case(dispute: dict):
    """Customer ticket -> agents run immediately; case waits for CSR validation."""
    try:
        import workflow
        workflow.start_case(dispute["customer_id"], "customer_portal", dispute_id=dispute["dispute_id"])
    except Exception as e:   # dispute stays SUBMITTED; CSR can start it from the inbox
        print("auto-start failed:", e)


def _user(sid) -> dict:
    s = SESSIONS.get(sid or "")
    if not s:
        raise HTTPException(401, "Please sign in")
    if not auth.customer_is_active(s["customer_id"]):      # login/ID link removed or account gone -> kill the session now
        SESSIONS.pop(sid, None)
        raise HTTPException(401, "Your online account is no longer active. Please contact customer care.")
    return s


class Login(BaseModel): login: str; password: str
class Ticket(BaseModel): category: str; description: str; channel: str = "web_form"
class Chat(BaseModel): message: str = ""
class Callback(BaseModel): phone: str; preferred_time: str; note: str = ""


@app.get("/")
def index(): return FileResponse(STATIC / "index.html")


@app.post("/api/login")
def login(body: Login, response: Response):
    c = auth.verify_customer(body.login, body.password)
    if not c:
        raise HTTPException(401, "Wrong account number or password, or the account is not active")
    sid = secrets.token_urlsafe(24)
    SESSIONS[sid] = dict(customer_id=c["customer_id"], name=c["name"], chat=chatbot.new_session())
    response.set_cookie("sid", sid, httponly=True, samesite="lax")
    return dict(name=c["name"], account_id=c["account_id"])


@app.post("/api/logout")
def logout(response: Response, sid: str | None = Cookie(None)):
    SESSIONS.pop(sid or "", None); response.delete_cookie("sid"); return {}


@app.get("/api/me")
def me(sid: str | None = Cookie(None)):
    s = _user(sid); return dict(name=s["name"], customer_id=s["customer_id"])


@app.get("/api/bill")
def bill(sid: str | None = Cookie(None)): return data.bill(_user(sid)["customer_id"])


@app.get("/api/consumption")
def consumption(sid: str | None = Cookie(None)): return data.consumption(_user(sid)["customer_id"])


@app.get("/api/care")
def care(): return dict(phone=config.CARE_PHONE, hours="Mon–Fri 8am–8pm, Sat 9am–1pm")


@app.get("/api/disputes")
def disputes(sid: str | None = Cookie(None)):
    cid = _user(sid)["customer_id"]
    return [dict(d, status_label=portal_store.STATUS_LABEL[d["status"]], events=portal_store.events(d["dispute_id"]))
            for d in portal_store.disputes(cid)]


@app.post("/api/disputes")
def create_ticket(body: Ticket, bg: BackgroundTasks, sid: str | None = Cookie(None)):
    cid = _user(sid)["customer_id"]
    if len(body.description.strip()) < 5:
        raise HTTPException(422, "Please describe the problem")
    d = portal_store.create_dispute(cid, body.channel, body.category, body.description.strip())
    bg.add_task(_start_case, d)
    return d


@app.post("/api/callback")
def callback(body: Callback, bg: BackgroundTasks, sid: str | None = Cookie(None)):
    cid = _user(sid)["customer_id"]
    d = portal_store.create_dispute(cid, "callback", "Call back request",
                                    f"Customer asked for a call back on {body.phone} ({body.preferred_time}). {body.note}".strip())
    cb = portal_store.create_callback(cid, d["dispute_id"], body.phone, body.preferred_time)
    bg.add_task(_start_case, d)   # agents prepare the evidence before the call
    return dict(callback_id=cb, dispute=d)


@app.post("/api/chat")
def chat(body: Chat, bg: BackgroundTasks, sid: str | None = Cookie(None)):
    s = _user(sid)
    return chatbot.reply(s["customer_id"], s["chat"], body.message, on_created=lambda d: bg.add_task(_start_case, d))
