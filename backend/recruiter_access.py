"""Server-side browser invites for the public demo gateway."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import wave
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from anyio import CancelScope
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

PREFIX = "/_recruiter"
COOKIE = "__Secure-ty_recruiter"
CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
MAX_AUDIO_SECONDS = 30
MAX_AUDIO_BODY = 1_300_000
MAX_JSON_BODY = 32_000
INTERVIEW_REPLY = "/interview/reply"
CONVERSATION_REPLY = "/conversation/reply"
MAX_CONVERSATION_HISTORY_MESSAGES = 10
INTERVIEW_REGULAR_REPLIES = 8
INTERVIEW_REPLY_RESERVE = 3
INTERVIEW_RETRY_LIMIT = 3
TURN_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,80}")

_LIMIT_DETAILS = {
    INTERVIEW_REPLY: "This session has used all its interview replies.",
}

POST_LIMITS = {
    "/interview/start": 2,
    INTERVIEW_REPLY: INTERVIEW_REGULAR_REPLIES + INTERVIEW_REPLY_RESERVE,
    "/interview/complete": 2,
    "/pipeline/start-exploration": 2,
    "/pipeline/branch-conversation": 1,
}
# Chat and voice still use the session lease and per-request validation.
POST_ROUTES_WITHOUT_SESSION_LIMIT = {
    CONVERSATION_REPLY,
    "/interview/transcribe",
    "/interview/tts",
    "/conversation/transcribe",
    "/conversation/tts",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS recruiter_claims (
    token TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    session TEXT NOT NULL UNIQUE,
    lease TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS recruiter_claims_code ON recruiter_claims(code);
CREATE TABLE IF NOT EXISTS recruiter_usage (
    token TEXT NOT NULL,
    action TEXT NOT NULL,
    used INTEGER NOT NULL,
    PRIMARY KEY (token, action)
);
CREATE TABLE IF NOT EXISTS recruiter_interview_turns (
    token TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    completed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (token, turn_id)
);
"""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _integer_env(name: str, minimum: int, maximum: int) -> int:
    value = os.getenv(name, "")
    if not value.isascii() or not value.isdecimal() or len(value) > 12:
        return 0
    number = int(value)
    return number if minimum <= number <= maximum else 0


def _text(payload: dict, field: str, max_length: int, *, required: bool = True) -> None:
    value = payload.get(field)
    if value is None and not required:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise HTTPException(400, f"{field} must be between 1 and {max_length} characters.")


def _canonical_wav(payload: dict) -> None:
    """Send only bounded PCM to STT. The browser supplies a short downsampled clip."""
    try:
        encoded = payload["audioBase64"]
        if not isinstance(encoded, str):
            raise ValueError
        with wave.open(io.BytesIO(base64.b64decode(encoded, validate=True)), "rb") as audio:
            frame_count = audio.getnframes()
            if (
                audio.getnchannels() != 1
                or audio.getsampwidth() != 2
                or audio.getframerate() != 16000
                or not 0 < frame_count <= 16000 * MAX_AUDIO_SECONDS
            ):
                raise ValueError
            samples = audio.readframes(frame_count)
            if len(samples) != frame_count * 2:
                raise ValueError
    except (KeyError, EOFError, ValueError, binascii.Error, wave.Error) as exc:
        raise HTTPException(400, "Record up to 30 seconds of audio and try again.") from exc

    canonical = io.BytesIO()
    with wave.open(canonical, "wb") as audio:
        audio.setparams((1, 2, 16000, frame_count, "NONE", "not compressed"))
        audio.writeframes(samples)
    payload["audioBase64"] = base64.b64encode(canonical.getvalue()).decode()
    payload["mimeType"] = "audio/wav"


@dataclass(frozen=True)
class Reservation:
    lease: str
    focused_reply: bool


def _limit_error(name: str) -> HTTPException:
    return HTTPException(
        429,
        _LIMIT_DETAILS.get(name, "This session has reached its limit for this action."),
        headers={"x-demo-limit": name},
    )


class RecruiterStore:
    def __init__(self, path: Path, *, enforce_session_limits: bool = False) -> None:
        self.path = path
        self.enforce_session_limits = enforce_session_limits

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            connection.executescript(SCHEMA)
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    def session(self, token: str, code: str) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT session FROM recruiter_claims WHERE token = ? AND code = ?",
                (token, code),
            ).fetchone()
        return row[0] if row else None

    def claim(self, token: str, code: str, session: str, limit: int) -> None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT count(*) FROM recruiter_claims WHERE code = ?", (code,)).fetchone()[0]
            if count >= limit:
                if code.startswith("public:"):
                    raise HTTPException(
                        429, "Today's live interview slots are full.",
                        headers={"x-demo-limit": "public_sessions"},
                    )
                raise HTTPException(429, "This invite has reached its session limit.")
            db.execute("INSERT INTO recruiter_claims (token, code, session) VALUES (?, ?, ?)", (token, code, session))

    def interview_budget(self, token: str) -> dict[str, int]:
        with closing(self._connect()) as db:
            used = dict(db.execute("SELECT action, used FROM recruiter_usage WHERE token = ?", (token,)))
        replies = used.get(INTERVIEW_REPLY, 0)
        return {
            "regularReplies": max(0, INTERVIEW_REGULAR_REPLIES - replies),
            "replies": max(0, POST_LIMITS[INTERVIEW_REPLY] - replies),
        }

    def reserve(
        self, token: str, action: str, turn_id: str | None = None, fingerprint: str = "",
    ) -> Reservation:
        lease = secrets.token_hex(16)
        now = int(time.time())
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            busy_until = db.execute(
                "SELECT lease_until FROM recruiter_claims WHERE token = ?", (token,)
            ).fetchone()[0]
            if busy_until > now:
                raise HTTPException(409, "Wait for the previous request to finish.")
            used = {}
            limits = {}
            if self.enforce_session_limits:
                used = dict(db.execute("SELECT action, used FROM recruiter_usage WHERE token = ?", (token,)))
                if action in POST_LIMITS:
                    limits[action] = POST_LIMITS[action]

            if turn_id:
                row = db.execute(
                    """SELECT fingerprint, attempts, completed FROM recruiter_interview_turns
                       WHERE token = ? AND turn_id = ?""",
                    (token, turn_id),
                ).fetchone()
                if row is None:
                    db.execute(
                        "INSERT INTO recruiter_interview_turns (token, turn_id, fingerprint) VALUES (?, ?, ?)",
                        (token, turn_id, fingerprint),
                    )
                else:
                    saved_fingerprint, attempts, completed = row
                    if saved_fingerprint != fingerprint:
                        raise HTTPException(409, "This message ID already belongs to a different answer.")
                    limits = {}
                    if self.enforce_session_limits and not completed:
                        if attempts >= 2:
                            raise HTTPException(
                                429, "This message has used its retry. You can still send a new answer if replies remain.",
                                headers={"x-demo-limit": "interview_retry"},
                            )
                        limits["interview_retries"] = INTERVIEW_RETRY_LIMIT
                        db.execute(
                            """UPDATE recruiter_interview_turns SET attempts = attempts + 1
                               WHERE token = ? AND turn_id = ?""",
                            (token, turn_id),
                        )

            for name, limit in limits.items():
                if used.get(name, 0) >= limit:
                    raise _limit_error(name)
                db.execute(
                    """INSERT INTO recruiter_usage (token, action, used) VALUES (?, ?, ?)
                       ON CONFLICT(token, action) DO UPDATE SET used = used + excluded.used""",
                    (token, name, 1),
                )
                used[name] = used.get(name, 0) + 1
            db.execute(
                "UPDATE recruiter_claims SET lease = ?, lease_until = ? WHERE token = ?",
                (lease, now + 180, token),
            )
        return Reservation(lease, action == INTERVIEW_REPLY and used.get(action, 0) > INTERVIEW_REGULAR_REPLIES)

    def release(self, token: str, lease: str, completed_turn: str | None = None) -> None:
        with closing(self._connect()) as db, db:
            if completed_turn:
                db.execute(
                    "UPDATE recruiter_interview_turns SET completed = 1 WHERE token = ? AND turn_id = ?",
                    (token, completed_turn),
                )
            db.execute(
                "UPDATE recruiter_claims SET lease = NULL, lease_until = 0 WHERE token = ? AND lease = ?",
                (token, lease),
            )


class RecruiterAccess:
    def __init__(self, app: ASGIApp, storage_path: str) -> None:
        self.app = app
        storage = Path(storage_path).resolve()
        mount = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
        self.has_persistent_storage = not os.getenv("RAILWAY_ENVIRONMENT_ID") or bool(
            mount and storage.is_relative_to(Path(mount).resolve())
        )
        enforce_session_limits = os.getenv("DEMO_ENFORCE_SESSION_LIMITS", "").strip().lower() == "true"
        self.store = RecruiterStore(
            storage / ".recruiter-invites.sqlite3", enforce_session_limits=enforce_session_limits,
        )
        configured_hash = os.getenv("RECRUITER_INVITE_SHA256", "").lower()
        self.code = configured_hash if re.fullmatch(r"[a-f0-9]{64}", configured_hash) else ""
        self.expires_at = _integer_env("RECRUITER_INVITE_EXPIRES_AT", 1, 253402300799)
        self.session_limit = _integer_env("RECRUITER_INVITE_MAX_SESSIONS", 1, 10)
        self.public_limit = _integer_env("PUBLIC_DEMO_DAILY_SESSIONS", 1, 50)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(PREFIX + "/"):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        route = scope["path"][len(PREFIX):]
        request_id = secrets.token_hex(8)
        started = time.monotonic()
        session = None
        hashed_token = ""

        async def no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                headers.extend([(b"cache-control", b"no-store"), (b"x-request-id", request_id.encode())])
                if self.store.enforce_session_limits and session and route.startswith("/interview/"):
                    try:
                        budget = await run_in_threadpool(self.store.interview_budget, hashed_token)
                        headers.append((b"x-interview-budget", json.dumps(budget, separators=(",", ":")).encode()))
                    except sqlite3.Error:
                        logger.warning("Could not read interview budget request_id=%s", request_id)
                message["headers"] = headers
                if message["status"] >= 400 and route.startswith(("/interview/", "/conversation/")):
                    limit = next((v.decode() for k, v in headers if k == b"x-demo-limit"), "")
                    logger.warning(
                        "Demo request failed request_id=%s route=%s status=%d limit=%s elapsed_ms=%d",
                        request_id, route, message["status"], limit, (time.monotonic() - started) * 1000,
                    )
            await send(message)

        try:
            now = int(time.time())
            invite_open = bool(self.code and self.session_limit and now < self.expires_at)
            public_day = now // 86400
            public_key = f"public:{public_day}"
            if not self.has_persistent_storage or not (invite_open or self.public_limit):
                raise HTTPException(403, "The online demo is currently unavailable.")
            token = request.cookies.get(COOKIE, "")
            hashed_token = _digest(token) if CODE_PATTERN.fullmatch(token) else ""
            invite_session = (
                await run_in_threadpool(self.store.session, hashed_token, self.code)
                if hashed_token and invite_open else None
            )
            session = invite_session
            if hashed_token and self.public_limit and not session:
                session = await run_in_threadpool(self.store.session, hashed_token, public_key)
            if route == "/access":
                response = await self.access(
                    request, session, invite_session, invite_open, public_key, (public_day + 1) * 86400,
                )
                await response(scope, receive, no_store)
            elif not session:
                raise HTTPException(403, "Start a session from the Tomorrow You homepage.")
            else:
                await self.dispatch(request, route, session, hashed_token, request_id, no_store)
        except HTTPException as exc:
            await JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)(scope, receive, no_store)
        except sqlite3.Error:
            await JSONResponse({"detail": "Recruiter access is temporarily unavailable."}, 503)(scope, receive, no_store)

    async def access(
        self, request: Request, session: str | None, invite_session: str | None, invite_open: bool,
        public_key: str, public_expires_at: int,
    ) -> JSONResponse:
        if request.method == "GET":
            requested_session = invite_session if request.query_params.get("invite") == "1" else session
            if requested_session:
                return JSONResponse({"sessionId": requested_session})
        if request.method != "POST":
            raise HTTPException(403, "Enter a recruiter invite code to continue.")
        payload = await self.json_body(request, 512)
        if "code" in payload:
            code = payload["code"]
            if (
                not invite_open
                or not isinstance(code, str)
                or not CODE_PATTERN.fullmatch(code)
                or not hmac.compare_digest(_digest(code), self.code)
            ):
                raise HTTPException(403, "That invite code is invalid or has expired.")
            if invite_session:
                return JSONResponse({"sessionId": invite_session})
            budget_key, limit, expiry = self.code, self.session_limit, self.expires_at
        else:
            if not self.public_limit:
                raise HTTPException(403, "Public sessions are currently unavailable.")
            if session and payload.get("newSession") is not True:
                return JSONResponse({"sessionId": session})
            budget_key, limit, expiry = public_key, self.public_limit, public_expires_at
        token = secrets.token_urlsafe(32)
        session = f"recruiter_{secrets.token_hex(16)}"
        await run_in_threadpool(self.store.claim, _digest(token), budget_key, session, limit)
        response = JSONResponse({"sessionId": session})
        response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="strict",
                            path="/recruiter-api", max_age=max(0, expiry - int(time.time())))
        return response

    async def dispatch(
        self, request: Request, route: str, session: str, token: str, request_id: str, send: Send,
    ) -> None:
        scope = {**request.scope, "path": route, "raw_path": route.encode()}
        if request.method == "GET":
            if route == "/interview/status":
                if request.query_params.getlist("session_id") != [session]:
                    raise HTTPException(403, "This invite can only access its own session.")
            elif route != f"/pipeline/status/{session}":
                raise HTTPException(404, "This action is unavailable for recruiter access.")
            await self.app(scope, request.receive, send)
            return

        if request.method != "POST" or (route not in POST_LIMITS and route not in POST_ROUTES_WITHOUT_SESSION_LIMIT):
            raise HTTPException(404, "This action is unavailable for recruiter access.")
        is_audio = route.endswith("/transcribe")
        payload = await self.json_body(request, MAX_AUDIO_BODY if is_audio else MAX_JSON_BODY)
        if payload.get("sessionId") != session or "session_id" in payload:
            raise HTTPException(403, "This invite can only access its own session.")
        if route == "/interview/transcribe" and payload.get("live") is True:
            if payload.keys() != {"sessionId", "live"}:
                raise HTTPException(400, "Live transcription requests only need the session ID.")
        elif is_audio:
            _canonical_wav(payload)
        elif route.endswith("/tts"):
            _text(payload, "text", 1600)
        if route == "/interview/start":
            _text(payload, "userName", 60)
        turn_id = None
        fingerprint = ""
        if route == INTERVIEW_REPLY:
            _text(payload, "userMessage", 2400)
            turn_id = payload.get("turnId")
            if turn_id is not None and (
                not isinstance(turn_id, str) or not TURN_ID_PATTERN.fullmatch(turn_id)
            ):
                raise HTTPException(400, "Invalid interview message ID.")
            fingerprint = _digest(payload["userMessage"].strip())
        if route == "/interview/complete":
            _text(payload, "userConfirmedDilemma", 500, required=False)
        if route == CONVERSATION_REPLY:
            _text(payload, "message", 2400)
            history = payload.get("history", [])
            if not isinstance(history, list) or len(history) > MAX_CONVERSATION_HISTORY_MESSAGES:
                raise HTTPException(400, "Send only the most recent ten conversation messages as history.")
            for turn in history:
                if not isinstance(turn, dict) or turn.get("role") not in ("user", "assistant"):
                    raise HTTPException(400, "Invalid conversation history.")
                _text(turn, "content", 2800)
        if route == "/pipeline/branch-conversation":
            _text(payload, "branchDecision", 500)

        # The public client sends camelCase. Remove all provider overrides and aliases.
        payload = {key: value for key, value in payload.items() if "_" not in key and key not in {"voiceId", "voiceGender"}}
        body = json.dumps(payload).encode()
        scope["headers"] = [
            *[(k, v) for k, v in scope["headers"] if k not in (b"content-length", b"transfer-encoding")],
            (b"content-length", str(len(body)).encode()),
        ]
        scope["query_string"] = b""
        consumed = False

        async def forwarded_receive() -> Message:
            nonlocal consumed
            if consumed:
                return await request.receive()
            consumed = True
            return {"type": "http.request", "body": body, "more_body": False}

        reservation = await run_in_threadpool(self.store.reserve, token, route, turn_id, fingerprint)
        scope["state"] = {
            **scope.get("state", {}),
            "focused_interview_reply": reservation.focused_reply,
            "recruiter_session": session,
            "request_id": request_id,
        }
        response_status = 0
        released = False

        async def release(completed_turn: str | None = None) -> None:
            nonlocal released
            if not released:
                try:
                    await run_in_threadpool(self.store.release, token, reservation.lease, completed_turn)
                    released = True
                except sqlite3.Error:
                    logger.exception("Could not release recruiter request lease.")

        async def forward_response(message: Message) -> None:
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = message["status"]
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                await release(turn_id if 200 <= response_status < 300 else None)
            await send(message)

        try:
            await self.app(scope, forwarded_receive, forward_response)
        finally:
            with CancelScope(shield=True):
                await release()

    async def json_body(self, request: Request, limit: int) -> dict:
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            raise HTTPException(415, "Use an application/json request.")
        if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            raise HTTPException(403, "Open the invite on the Tomorrow You site.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, "This request exceeds the recruiter demo size limit.")
            data.extend(chunk)
        try:
            payload = json.loads(data)
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, "Invalid JSON request.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Invalid JSON request.")
        return payload
