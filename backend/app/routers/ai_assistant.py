"""Advanced assistant endpoints (voice, photos, streaming, export, preferences) on top of the chatbot conversation store.
All data access is scoped to the signed-in farmer in SQL. The model only ever sees facts that the tool registry read for that farmer."""
from __future__ import annotations

import json
import logging
from typing import Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ..ai import image_analyzer, llm_service, orchestrator, speech_to_text
from ..ai.llm_service import LLMError
from ..ai.speech_to_text import STTError
from ..audit import audit
from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one
from ..deps import current_user, rate_limit
from .chatbot import MAX_CONVERSATIONS, MAX_MESSAGES

log = logging.getLogger("agriagent.assistant_ai")
router = APIRouter(prefix="/api/chatbot", tags=["assistant-ai"])
MAX_Q = 800

FOLLOW = {
    "irrigation": (("Will it rain tomorrow?", "ನಾಳೆ ಮಳೆ ಬರುತ್ತದೆಯೇ?"), ("When should I check my field again?", "ಹೊಲವನ್ನು ಮತ್ತೆ ಯಾವಾಗ ನೋಡಬೇಕು?")),
    "weather": (("Do I need to irrigate?", "ನೀರು ಹಾಕಬೇಕೇ?"), ("What should I do today?", "ಇಂದು ಏನು ಮಾಡಬೇಕು?")),
    "tomorrow": (("Do I need to irrigate?", "ನೀರು ಹಾಕಬೇಕೇ?"),),
    "advisor": (("Why is this important?", "ಇದು ಏಕೆ ಮುಖ್ಯ?"), ("Do I need to irrigate?", "ನೀರು ಹಾಕಬೇಕೇ?")),
    "status": (("What should I do today?", "ಇಂದು ಏನು ಮಾಡಬೇಕು?"), ("Why is my crop stressed?", "ನನ್ನ ಬೆಳೆ ಏಕೆ ಒತ್ತಡದಲ್ಲಿದೆ?")),
    "yield": (("What should I do today?", "ಇಂದು ಏನು ಮಾಡಬೇಕು?"),),
    "soil": (("Do I need to irrigate?", "ನೀರು ಹಾಕಬೇಕೇ?"),),
}


def _ev(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


def _own_farm(user: dict, farm_id: Optional[str]) -> None:
    if farm_id and not q_one("SELECT 1 AS x FROM farms WHERE id=%s AND user_id=%s", (farm_id, user["id"])):
        raise HTTPException(404, "Farm not found")


def _conversation(user: dict, cid: Optional[str], first: str, farm_id: Optional[str]) -> dict:
    if cid:
        c = q_one("SELECT * FROM chat_conversations WHERE id=%s AND user_id=%s", (cid, user["id"]))
        if not c:
            raise HTTPException(404, "Conversation not found")
    else:
        if q_one("SELECT count(*) AS n FROM chat_conversations WHERE user_id=%s", (user["id"],))["n"] >= MAX_CONVERSATIONS:
            raise HTTPException(409, "Conversation limit reached. Delete an old conversation first.")
        c = q_one("INSERT INTO chat_conversations (user_id, title, farm_id) VALUES (%s,%s,%s) RETURNING *", (user["id"], first.strip()[:60] or "New conversation", farm_id))
    if q_one("SELECT count(*) AS n FROM chat_messages WHERE conversation_id=%s", (str(c["id"]),))["n"] >= MAX_MESSAGES:
        raise HTTPException(409, "This conversation is full. Start a new one.")
    return c


def _turn(user: dict, c: dict, p: orchestrator.Prepared, message: str, history: list, source: str, regenerate: bool) -> Iterator[tuple[str, dict]]:
    cid = str(c["id"])
    lg = p.lang
    user_mid = None
    if not regenerate:
        um = q_one("INSERT INTO chat_messages (conversation_id, role, content, meta) VALUES (%s,'user',%s,%s) RETURNING id",
                   (cid, message[:6000], jsonb({"input": source, "images": len(p.images), "lang": lg})))
        user_mid = str(um["id"])
        for im in p.images:
            q_exec("INSERT INTO chat_attachments (message_id, kind, mime, size_bytes, sha256, analysis) VALUES (%s,%s,%s,%s,%s,%s)",
                   (user_mid, (im.get("analysis") or {}).get("kind", "crop"), im["mime"], im["size"], im["sha256"], jsonb(im.get("analysis") or {})))
    yield "meta", {"conversation_id": cid, "user_message_id": user_mid, "language": lg, "grounded": p.grounded, "intent": p.intent, "used": p.used,
                   "llm": llm_service.status()["configured"]}
    text, mode, note, stopped = "", p.mode, None, True
    use_llm = llm_service.configured() and not p.clarify
    if use_llm:
        mode = "farm_records_ai" if p.grounded else "general_ai"         # also correct for an answer the farmer stops half-way
    try:
        if use_llm:
            try:
                for d in llm_service.stream(orchestrator.system_prompt(p), orchestrator.llm_messages(p, history, message)):
                    text += d
                    yield "delta", {"text": d}
                mode = "farm_records_ai" if p.grounded else "general_ai"
            except LLMError as e:
                log.warning("assistant LLM failed (%s)", e.code)
                note = e.code
                if text:                                           # failed mid-answer: keep what really arrived, say it is cut short
                    mode = "farm_records_ai" if p.grounded else "general_ai"
                else:
                    fb = orchestrator.fallback_text(p)
                    if not p.draft and not p.image_notes:
                        fb = {"en": "The language model is not responding right now, so I cannot answer this general question. Please try again in a moment.",
                              "kn": "ಭಾಷಾ ಮಾದರಿ ಈಗ ಪ್ರತಿಕ್ರಿಯಿಸುತ್ತಿಲ್ಲ, ಆದ್ದರಿಂದ ಈ ಸಾಮಾನ್ಯ ಪ್ರಶ್ನೆಗೆ ಉತ್ತರಿಸಲಾಗದು. ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ."}[lg]
                        mode = "error"
                    else:
                        mode = "rule_based"
                    text = fb
                    yield "delta", {"text": fb}
        else:
            text = orchestrator.fallback_text(p)
            mode = "rule_based" if (p.draft or p.image_notes) else "no_model"
            yield "delta", {"text": text}
        stopped = False
    finally:                                                          # also runs when the client stops/aborts: keep what was shown
        if text:
            meta = {"mode": mode, "intent": p.intent, "grounded": p.grounded, "farm_id": p.farm_id, "lang": lg, "used": p.used,
                    "stopped": stopped, "llm_error": note, "model": settings_model() if mode.endswith("_ai") else None,
                    "images": [{"sha256": i["sha256"][:12], "analysis": i.get("analysis")} for i in p.images]}
            m = q_one("INSERT INTO chat_messages (conversation_id, role, content, meta) VALUES (%s,'assistant',%s,%s) RETURNING id, created_at",
                      (cid, text[:6000], jsonb(meta)))
            q_exec("UPDATE chat_conversations SET updated_at=now(), farm_id=COALESCE(%s, farm_id) WHERE id=%s", (p.farm_id, cid))
            state = {"id": str(m["id"]), "mode": mode, "meta": meta}
        else:
            state = {"id": None, "mode": mode, "meta": {}}
    if stopped:
        return
    fol = list(p.ask) + [x[1 if lg == "kn" else 0] for x in FOLLOW.get(p.intent or "", ())]
    yield "done", {"message_id": state["id"], "mode": mode, "language": lg, "used": p.used, "grounded": p.grounded,
                   "suggestions": fol[:3], "llm_error": note, "stopped": False}


def settings_model() -> Optional[str]:
    return llm_service.status()["model"]


def _read_images(files: list[UploadFile]) -> list[dict]:
    raw = []
    for f in files or []:
        if not f.filename and not f.size:
            continue
        data = f.file.read(image_analyzer.MAX_BYTES + 1)
        raw.append((f.filename or "photo", data))
    try:
        return image_analyzer.prepare(raw)
    except image_analyzer.ImageError as e:
        raise HTTPException(400, str(e))


def _setup(user, message, conversation_id, farm_id, lang, kind, files, regenerate):
    farm_id = farm_id or None
    conversation_id = conversation_id or None
    _own_farm(user, farm_id)
    imgs = _read_images(files)
    if kind not in image_analyzer.KINDS:
        kind = "crop"
    c = _conversation(user, conversation_id, message, farm_id)
    cid = str(c["id"])
    if regenerate:
        last = q_one("SELECT id FROM chat_messages WHERE conversation_id=%s AND role='assistant' ORDER BY created_at DESC LIMIT 1", (cid,))
        lu = q_one("SELECT content FROM chat_messages WHERE conversation_id=%s AND role='user' ORDER BY created_at DESC LIMIT 1", (cid,))
        if not lu:
            raise HTTPException(400, "Nothing to regenerate")
        if last:
            q_exec("DELETE FROM chat_messages WHERE id=%s", (str(last["id"]),))
        message = lu["content"]
    hist = orchestrator.history_for(cid)
    if regenerate and hist and hist[-1]["role"] == "user":        # the user turn is passed separately
        hist = hist[:-1]
    prior = q_one("SELECT meta FROM chat_messages WHERE conversation_id=%s AND role='assistant' ORDER BY created_at DESC LIMIT 1", (cid,))
    pg = bool(prior and (prior["meta"] or {}).get("grounded"))
    p = orchestrator.prepare(user, message, farm_id or (str(c["farm_id"]) if c.get("farm_id") else None), lang, imgs, kind, prior_grounded=pg)
    return c, p, message, hist


@router.get("/ai/status")
def ai_status(user: dict = Depends(current_user)):
    """What is really available. Never includes keys or URLs."""
    return {"llm": llm_service.status(), "stt": speech_to_text.status(),
            "tts": {"configured": False, "mode": "browser", "note": "Replies are read aloud by the browser's own voices. Kannada works only if the device has a Kannada voice installed."},
            "images": {"max": image_analyzer.MAX_IMAGES, "max_mb": image_analyzer.MAX_BYTES // (1024 * 1024), "types": ["image/jpeg", "image/png", "image/webp"],
                       "vision": llm_service.status()["vision"],
                       "note": "Without a vision-enabled model, photos get a colour measurement only, never a diagnosis."}}


@router.post("/message")
def message(message: str = Form(..., min_length=1, max_length=MAX_Q), conversation_id: Optional[str] = Form(None), farm_id: Optional[str] = Form(None),
            lang: Literal["en", "kn"] = Form("en"), source: Literal["text", "voice"] = Form("text"), kind: str = Form("crop"), regenerate: bool = Form(False),
            images: list[UploadFile] = File(default=[]), user: dict = Depends(rate_limit("chat_msg", 20))):
    """Non-streaming turn (used by tests and clients without SSE). Same pipeline as /message/stream."""
    c, p, msg, hist = _setup(user, message.strip(), conversation_id, farm_id, lang, kind, images, regenerate)
    text, meta, done = "", {}, {}
    for ev, d in _turn(user, c, p, msg, hist, source, regenerate):
        if ev == "meta":
            meta = d
        elif ev == "delta":
            text += d["text"]
        elif ev == "done":
            done = d
    return {**meta, **done, "answer": text}


@router.post("/message/stream")
def message_stream(message: str = Form(..., min_length=1, max_length=MAX_Q), conversation_id: Optional[str] = Form(None), farm_id: Optional[str] = Form(None),
                   lang: Literal["en", "kn"] = Form("en"), source: Literal["text", "voice"] = Form("text"), kind: str = Form("crop"), regenerate: bool = Form(False),
                   images: list[UploadFile] = File(default=[]), user: dict = Depends(rate_limit("chat_msg", 20))):
    """Server-sent events: meta, delta*, done | error. Deltas are real provider tokens when a model is configured."""
    c, p, msg, hist = _setup(user, message.strip(), conversation_id, farm_id, lang, kind, images, regenerate)

    def gen():
        try:
            for ev, d in _turn(user, c, p, msg, hist, source, regenerate):
                yield _ev(ev, d)
        except Exception as e:                                   # never leave the browser hanging on a half-open stream
            log.exception("assistant stream failed")
            yield _ev("error", {"message": "Something went wrong. Please try again.", "type": type(e).__name__})
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/voice/transcribe")
def transcribe(audio: UploadFile = File(...), lang: Literal["en", "kn"] = Form("en"), user: dict = Depends(rate_limit("stt", 20))):
    cap = settings.stt_max_mb * 1024 * 1024
    data = audio.file.read(cap + 1)
    try:
        out = speech_to_text.transcribe(data, audio.content_type or "", lang)
    except STTError as e:
        code = {"not_configured": 501, "bad_type": 415, "too_large": 413, "too_short": 422, "no_speech": 422, "timeout": 504}.get(e.code, 502)
        raise HTTPException(code, detail={"code": e.code, "message": str(e)})
    return out


class PrefsIn(BaseModel):
    speak_replies: Optional[bool] = None
    voice_name: Optional[str] = Field(None, max_length=120)
    language: Optional[Literal["en", "kn"]] = None


@router.get("/prefs")
def get_prefs(user: dict = Depends(current_user)):
    r = q_one("SELECT speak_replies, voice_name FROM assistant_prefs WHERE user_id=%s", (user["id"],)) or {"speak_replies": False, "voice_name": None}
    lang = (q_one("SELECT preferred_language FROM users WHERE id=%s", (user["id"],)) or {}).get("preferred_language", "en")
    return {**r, "language": lang}


@router.put("/prefs")
def put_prefs(body: PrefsIn, user: dict = Depends(current_user)):
    cur = q_one("SELECT speak_replies, voice_name FROM assistant_prefs WHERE user_id=%s", (user["id"],)) or {"speak_replies": False, "voice_name": None}
    sp = cur["speak_replies"] if body.speak_replies is None else body.speak_replies
    vn = cur["voice_name"] if body.voice_name is None else (body.voice_name or None)
    q_exec("""INSERT INTO assistant_prefs (user_id, speak_replies, voice_name) VALUES (%s,%s,%s)
              ON CONFLICT (user_id) DO UPDATE SET speak_replies=EXCLUDED.speak_replies, voice_name=EXCLUDED.voice_name, updated_at=now()""", (user["id"], sp, vn))
    if body.language:
        q_exec("UPDATE users SET preferred_language=%s WHERE id=%s", (body.language, user["id"]))
    return get_prefs(user)


@router.get("/conversations/{cid}/export")
def export(cid: UUID, format: Literal["md", "json"] = "md", user: dict = Depends(current_user)):
    c = q_one("SELECT * FROM chat_conversations WHERE id=%s AND user_id=%s", (str(cid), user["id"]))
    if not c:
        raise HTTPException(404, "Conversation not found")
    ms = q_all("SELECT id, role, content, meta, feedback, created_at FROM chat_messages WHERE conversation_id=%s ORDER BY created_at", (str(cid),))
    audit("chat.export", user["id"], conversation=str(cid), format=format)
    if format == "json":
        body = json.dumps({"title": c["title"], "messages": ms}, default=str, ensure_ascii=False, indent=2)
        return Response(body, media_type="application/json; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="agriagent-chat.json"'})
    lines = [f"# {c['title']}", ""]
    for m in ms:
        who = "You" if m["role"] == "user" else "AgriAgent"
        lines += [f"**{who}** · {m['created_at']:%Y-%m-%d %H:%M}", "", m["content"], ""]
        used = (m["meta"] or {}).get("used") or []
        if used:
            lines += ["_Information used: " + "; ".join(f"{u['label']['en']} ({u['kind']}{', missing' if u.get('missing') else ''})" for u in used) + "_", ""]
        md = (m["meta"] or {}).get("mode")
        if md:
            lines += [f"_Answer type: {md}_", ""]
    return Response("\n".join(lines), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="agriagent-chat.md"'})
