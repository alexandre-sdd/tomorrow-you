"""Exercise high-risk invite behavior with an in-process downstream and no providers."""
import base64
import hashlib
import io
import sqlite3
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.recruiter_access import RecruiterAccess, RecruiterStore


class RecruiterAccessTest(unittest.TestCase):
    code = "A" * 43

    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.path = storage.name
        self.config = {
            "RECRUITER_INVITE_SHA256": hashlib.sha256(self.code.encode()).hexdigest(),
            "RECRUITER_INVITE_EXPIRES_AT": str(int(time.time()) + 600),
            "RECRUITER_INVITE_MAX_SESSIONS": "2",
        }
        self.downstream = FastAPI()

        @self.downstream.api_route("/{path:path}", methods=["GET", "POST"])
        async def downstream(request: Request, path: str):
            return {"path": path, "data": await request.json() if request.method == "POST" else {}}

    def browser(self, **override):
        config = self.config | override
        with patch.dict("os.environ", config, clear=True):
            app = RecruiterAccess(self.downstream, self.path)

        async def rewrite(scope, receive, send):
            if scope["type"] == "http" and scope["path"].startswith("/recruiter-api/"):
                scope = {**scope, "path": scope["path"].replace("/recruiter-api", "/_recruiter", 1)}
            await app(scope, receive, send)

        return TestClient(rewrite, base_url="https://testserver")

    def redeem(self, browser):
        response = browser.post("/recruiter-api/access", json={"code": self.code})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()["sessionId"]

    def test_auth_is_required_and_bound_to_one_session(self):
        browser = self.browser()
        base = "/recruiter-api"
        self.assertEqual(browser.get(base + "/access").status_code, 403)
        self.assertEqual(browser.post(base + "/access", json={"code": "B" * 43}).status_code, 403)
        self.assertEqual(browser.post(base + "/interview/reply", json={}).status_code, 403)
        self.assertEqual(browser.post(base + "/access", json={"code": self.code},
                                     headers={"sec-fetch-site": "cross-site"}).status_code, 403)
        session = self.redeem(browser)
        other_session = self.redeem(self.browser())
        self.assertNotEqual(session, other_session)
        self.assertEqual(browser.get(base + "/access").json(), {"sessionId": session})
        self.assertEqual(browser.post(base + "/access", json={"code": self.code}).json(), {"sessionId": session})
        self.assertEqual(self.browser().post(base + "/access", json={"code": self.code}).status_code, 429)
        self.assertEqual(browser.get(base + f"/pipeline/status/{other_session}").status_code, 404)
        self.assertEqual(browser.get(base + "/interview/status", params={"session_id": other_session}).status_code, 403)
        self.assertEqual(browser.post(base + "/interview/reply", json={"sessionId": other_session}).status_code, 403)
        self.assertEqual(browser.post(base + "/interview/reply-stream", json={"sessionId": session}).status_code, 404)
        self.assertEqual(browser.post(base + f"/pipeline/upload-photo/{session}", json={}).status_code, 404)

    def test_public_sessions_need_no_code_and_use_a_separate_daily_cap(self):
        route = "/recruiter-api/access"
        self.assertEqual(self.browser().post(route, json={}).status_code, 403)
        public = self.browser(PUBLIC_DEMO_DAILY_SESSIONS="1")
        first = public.post(route, json={})
        self.assertEqual(first.status_code, 200)
        session = first.json()["sessionId"]
        self.assertEqual(public.post(route, json={}).json()["sessionId"], session)
        restarted = self.browser(PUBLIC_DEMO_DAILY_SESSIONS="1")
        full = restarted.post(route, json={})
        self.assertEqual(full.status_code, 429)
        self.assertEqual(full.headers["x-demo-limit"], "public_sessions")
        self.assertNotEqual(session, self.redeem(restarted))
        response = public.post("/recruiter-api/interview/start", json={
            "sessionId": session,
            "userName": "Guest",
        })
        self.assertEqual(response.status_code, 200)

    def test_new_public_session_does_not_reuse_the_previous_interview(self):
        browser = self.browser(PUBLIC_DEMO_DAILY_SESSIONS="2")
        access = "/recruiter-api/access"
        first = browser.post(access, json={}).json()["sessionId"]
        self.assertEqual(browser.get(access).json()["sessionId"], first)

        created = browser.post(access, json={"newSession": True})
        self.assertEqual(created.status_code, 200, created.text)
        second = created.json()["sessionId"]
        self.assertNotEqual(second, first)
        self.assertEqual(browser.get(access).json()["sessionId"], second)
        self.assertEqual(browser.get("/recruiter-api/interview/status", params={"session_id": first}).status_code, 403)
        self.assertEqual(browser.get("/recruiter-api/interview/status", params={"session_id": second}).status_code, 200)

        rejected = browser.post(access, json={"newSession": True})
        self.assertEqual(rejected.status_code, 429)
        self.assertEqual(browser.get(access).json()["sessionId"], second)

    def test_invite_can_open_live_session_in_browser_with_a_public_session(self):
        browser = self.browser(PUBLIC_DEMO_DAILY_SESSIONS="1")
        access = "/recruiter-api/access"
        public = browser.post(access, json={}).json()["sessionId"]
        self.assertEqual(browser.post(access, json={"newSession": True}).status_code, 429)
        self.assertEqual(browser.get(access, params={"invite": "1"}).status_code, 403)

        invite = self.redeem(browser)
        self.assertNotEqual(invite, public)
        self.assertEqual(browser.get(access, params={"invite": "1"}).json()["sessionId"], invite)
        self.assertEqual(browser.post(access, json={"code": self.code}).json()["sessionId"], invite)

    def test_budget_survives_restarts_and_counts_attempts_when_enabled(self):
        browser = self.browser(DEMO_ENFORCE_SESSION_LIMITS="true")
        session = self.redeem(browser)
        data = {"sessionId": session, "branchDecision": "I take the job and stay in town."}
        route = "/recruiter-api/pipeline/branch-conversation"
        result = browser.post(route, json=data)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["path"], "pipeline/branch-conversation")
        self.assertEqual(result.json()["data"], data)
        restarted = self.browser(DEMO_ENFORCE_SESSION_LIMITS="true")
        restarted.cookies.update(browser.cookies)
        self.assertEqual(restarted.post(route, json=data).status_code, 429)

        uncapped = self.browser()
        uncapped.cookies.update(browser.cookies)
        self.assertEqual(uncapped.post(route, json=data).status_code, 200)
        expired = self.browser(RECRUITER_INVITE_EXPIRES_AT="1")
        expired.cookies.update(browser.cookies)
        self.assertEqual(expired.get("/recruiter-api/access").status_code, 403)
        unmounted = self.browser(RAILWAY_ENVIRONMENT_ID="production")
        unmounted.cookies.update(browser.cookies)
        self.assertEqual(unmounted.get("/recruiter-api/access").status_code, 403)

    def test_public_sessions_can_repeat_exploration_and_interview_actions(self):
        browser = self.browser(PUBLIC_DEMO_DAILY_SESSIONS="1")
        access = browser.post("/recruiter-api/access", json={})
        self.assertEqual(access.status_code, 200)
        session = {"sessionId": access.json()["sessionId"]}

        for parent in ("first-future", "earlier-future", "first-future"):
            response = browser.post("/recruiter-api/pipeline/branch-conversation", json={
                **session, "parentSelfId": parent, "branchDecision": f"Explore a choice from {parent}",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["data"]["parentSelfId"], parent)

        for path, extra_fields in (
            ("/interview/start", {"userName": "Guest"}),
            ("/interview/complete", {}),
            ("/pipeline/start-exploration", {}),
        ):
            for _ in range(3):
                response = browser.post("/recruiter-api" + path, json={**session, **extra_fields})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertNotIn("x-interview-budget", response.headers)

        for index in range(12):
            response = browser.post("/recruiter-api/interview/reply", json={
                **session, "turnId": f"turn-{index}", "userMessage": f"Answer {index}",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn("x-interview-budget", response.headers)

    def test_voice_has_no_session_quota_and_keeps_per_request_limits(self):
        browser = self.browser()
        session = self.redeem(browser)
        token = hashlib.sha256(browser.cookies.get("__Secure-ty_recruiter").encode()).hexdigest()
        with sqlite3.connect(Path(self.path) / ".recruiter-invites.sqlite3") as db:
            db.executemany(
                "INSERT INTO recruiter_usage (token, action, used) VALUES (?, ?, ?)",
                [
                    (token, "/interview/transcribe", 8),
                    (token, "/conversation/transcribe", 4),
                    (token, "/interview/tts", 11),
                    (token, "/conversation/tts", 7),
                    (token, "stt_seconds", 120),
                    (token, "tts_characters", 5500),
                ],
            )

        clip = self.make_audio(11)
        too_long = self.make_audio(30.1)
        spoken = {"sessionId": session, "text": "a" * 1600, "voiceId": "outside-pool", "voice_id": "outside-pool"}
        for path in ("interview", "conversation"):
            base = f"/recruiter-api/{path}"
            self.assertEqual(browser.post(base + "/transcribe", json={
                "sessionId": session, "audioBase64": too_long,
            }).status_code, 400)
            self.assertEqual(browser.post(base + "/tts", json={**spoken, "text": "a" * 1601}).status_code, 400)
            for _ in range(12):
                recorded = browser.post(base + "/transcribe", json={"sessionId": session, "audioBase64": clip})
                self.assertEqual(recorded.status_code, 200)
                self.assertEqual(recorded.json()["data"]["mimeType"], "audio/wav")
                synthesized = browser.post(base + "/tts", json=spoken)
                self.assertEqual(synthesized.status_code, 200)
                self.assertNotIn("voiceId", synthesized.json()["data"])
                self.assertNotIn("voice_id", synthesized.json()["data"])

        at_clip_limit = browser.post("/recruiter-api/interview/transcribe", json={
            "sessionId": session, "audioBase64": self.make_audio(30),
        })
        self.assertEqual(at_clip_limit.status_code, 200)
        self.assertNotIn("x-interview-budget", at_clip_limit.headers)

    def test_conversation_voice_turns_continue_past_five_replies(self):
        browser = self.browser()
        session = self.redeem(browser)
        fields = {"sessionId": session, "selfId": "future-self"}
        clip = self.make_audio(0.5)
        history = []

        for index in range(12):
            with self.subTest(turn=index + 1):
                batch = browser.post("/recruiter-api/conversation/transcribe", json={
                    **fields, "audioBase64": clip,
                })
                self.assertEqual(batch.status_code, 200, batch.text)

                message = f"Voice message {index + 1}"
                reply = browser.post("/recruiter-api/conversation/reply", json={
                    **fields, "message": message, "history": history[-10:],
                })
                self.assertEqual(reply.status_code, 200, reply.text)

                spoken = f"Spoken reply {index + 1}"
                tts = browser.post("/recruiter-api/conversation/tts", json={**fields, "text": spoken})
                self.assertEqual(tts.status_code, 200, tts.text)
                history.extend((
                    {"role": "user", "content": message},
                    {"role": "assistant", "content": spoken},
                ))

    def test_one_mutation_at_a_time(self):
        browser = self.browser()
        session = self.redeem(browser)
        store = RecruiterStore(Path(self.path) / ".recruiter-invites.sqlite3")
        token = hashlib.sha256(browser.cookies.get("__Secure-ty_recruiter").encode()).hexdigest()
        lease = store.reserve(token, "/interview/reply")
        route = "/recruiter-api/interview/reply"
        body = {"sessionId": session, "userMessage": "I need to decide whether to relocate."}
        self.assertEqual(browser.post(route, json=body).status_code, 409)
        store.release(token, lease.lease)
        self.assertEqual(browser.post(route, json=body).status_code, 200)

    @staticmethod
    def make_audio(seconds):
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\x00" * (int(seconds * 16000) * 2))
        return base64.b64encode(output.getvalue()).decode()


if __name__ == "__main__":
    unittest.main()
