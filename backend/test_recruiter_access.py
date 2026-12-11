"""Exercise high-risk invite behavior with an in-process downstream and no providers."""
import base64
import hashlib
import io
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
        self.assertEqual(restarted.post(route, json={}).status_code, 429)
        self.assertNotEqual(session, self.redeem(restarted))
        response = public.post("/recruiter-api/interview/start", json={
            "sessionId": session,
            "userName": "Guest",
        })
        self.assertEqual(response.status_code, 200)

    def test_budget_survives_restarts_and_counts_attempts(self):
        browser = self.browser()
        session = self.redeem(browser)
        data = {"sessionId": session, "branchDecision": "I take the job and stay in town."}
        route = "/recruiter-api/pipeline/branch-conversation"
        result = browser.post(route, json=data)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["path"], "pipeline/branch-conversation")
        self.assertEqual(result.json()["data"], data)
        restarted = self.browser()
        restarted.cookies.update(browser.cookies)
        self.assertEqual(restarted.post(route, json=data).status_code, 429)
        expired = self.browser(RECRUITER_INVITE_EXPIRES_AT="1")
        expired.cookies.update(browser.cookies)
        self.assertEqual(expired.get("/recruiter-api/access").status_code, 403)
        unmounted = self.browser(RAILWAY_ENVIRONMENT_ID="production")
        unmounted.cookies.update(browser.cookies)
        self.assertEqual(unmounted.get("/recruiter-api/access").status_code, 403)

    def test_limits_duration_voice_override_and_shared_voice_budget(self):
        browser = self.browser()
        session = self.redeem(browser)
        route = "/recruiter-api/interview/tts"
        payload = {"sessionId": session, "text": "a" * 1600, "voiceId": "outside-pool", "voice_id": "outside-pool"}
        for _ in range(3):
            result = browser.post(route, json=payload)
            self.assertEqual(result.status_code, 200)
            self.assertNotIn("voiceId", result.json()["data"])
            self.assertNotIn("voice_id", result.json()["data"])
        self.assertEqual(browser.post("/recruiter-api/conversation/tts", json=payload).status_code, 429)
        audio = self.make_audio(30.1)
        transcript_route = "/recruiter-api/interview/transcribe"
        self.assertEqual(browser.post(transcript_route, json={"sessionId": session, "audioBase64": audio}).status_code, 400)
        audio = self.make_audio(30)
        for _ in range(4):
            result = browser.post(transcript_route, json={"sessionId": session, "audioBase64": audio})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["data"]["mimeType"], "audio/wav")
        self.assertEqual(browser.post(transcript_route, json={"sessionId": session, "audioBase64": audio}).status_code, 429)

    def test_one_mutation_at_a_time(self):
        browser = self.browser()
        session = self.redeem(browser)
        store = RecruiterStore(Path(self.path) / ".recruiter-invites.sqlite3")
        token = hashlib.sha256(browser.cookies.get("__Secure-ty_recruiter").encode()).hexdigest()
        lease = store.reserve(token, "/interview/reply", {})
        route = "/recruiter-api/interview/reply"
        body = {"sessionId": session, "userMessage": "I need to decide whether to relocate."}
        self.assertEqual(browser.post(route, json=body).status_code, 409)
        store.release(token, lease)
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
