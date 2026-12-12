from __future__ import annotations

import base64
import hashlib
import io
import json
import time
import wave
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.models.schemas import SelfCard, UserProfile
from backend.recruiter_access import RecruiterAccess
from backend.routers import onboarding, pipeline


class InterviewProgressTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(
            onboarding, "_get_session_path", side_effect=lambda sid: directory / sid / "session.json",
        ))
        self.enterContext(patch.object(onboarding, "_INTERVIEW_HISTORIES", {}))
        self.enterContext(patch.object(
            onboarding, "get_settings", return_value=SimpleNamespace(text_generation_provider="openai", storage_root=str(directory)),
        ))
        self.chat = Mock()
        self.stream_chat = Mock()
        self.enterContext(patch.object(
            onboarding, "create_text_chat_client",
            return_value=SimpleNamespace(chat=self.chat, stream_chat=self.stream_chat),
        ))
        self.extract = AsyncMock()
        self.enterContext(patch.object(
            onboarding, "ProfileExtractorEngine", return_value=SimpleNamespace(extract=self.extract),
        ))

        app = self.app = FastAPI()
        app.include_router(onboarding.router)
        app.include_router(pipeline.router)
        app.dependency_overrides[pipeline.get_settings] = lambda: SimpleNamespace(storage_root=str(directory))
        self.client = self.enterContext(TestClient(app))
        self.session = {"sessionId": "interview-progress"}
        self.assertEqual(self.client.post("/interview/start", json=self.session).status_code, 200)
        self.profile = UserProfile(
            id="interview-progress",
            core_values=["freedom"],
            fears=["losing the chance to travel"],
            hidden_tensions=["travel flexibility and starting a career"],
            decision_style="compares commitments",
            self_narrative="I am graduating and about to start full-time work.",
            current_dilemma="Whether to travel to Puerto Rico before starting work",
            career={"job_title": "student", "career_goal": "start my career"},
            life_situation={"life_stage": "graduating"},
        )

    def public_browser(self) -> TestClient:
        code = "A" * 43
        config = {
            "PUBLIC_DEMO_DAILY_SESSIONS": "5",
            "DEMO_ENFORCE_SESSION_LIMITS": "true",
            "RECRUITER_INVITE_SHA256": hashlib.sha256(code.encode()).hexdigest(),
            "RECRUITER_INVITE_EXPIRES_AT": str(int(time.time()) + 600),
            "RECRUITER_INVITE_MAX_SESSIONS": "3",
        }
        with patch.dict("os.environ", config, clear=True):
            gateway = RecruiterAccess(self.app, str(self.directory))

        async def rewrite(scope, receive, send):
            if scope["type"] == "http" and scope["path"].startswith("/recruiter-api/"):
                scope = {**scope, "path": scope["path"].replace("/recruiter-api", "/_recruiter", 1)}
            await gateway(scope, receive, send)

        return self.enterContext(TestClient(rewrite, base_url="https://testserver"))

    @staticmethod
    def browser_budget(response) -> dict[str, int]:
        return json.loads(response.headers["x-interview-budget"])

    def extract_profile(self, profile: UserProfile, **signals: object) -> None:
        self.extract.side_effect = None
        self.extract.return_value = SimpleNamespace(
            extracted_profile=profile, interview_signals=signals,
        )

    def reply(self, text: str) -> dict:
        response = self.client.post("/interview/reply", json={**self.session, "userMessage": text})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_new_interview_uses_the_agreed_greeting_and_restores_it(self) -> None:
        expected = (
            "Hello, Alex. I’m here to help you see your choices more clearly. "
            "I’ll ask a few questions to understand the decision you’re facing, how you think it through, "
            "and what matters to you. We’ll use that to explore a few possible futures. "
            "What’s happening in your life right now that brought you to Tomorrow You?"
        )
        session = {"sessionId": "greeting-preview"}
        started = self.client.post("/interview/start", json={**session, "userName": "Alex"})
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["agent_message"], expected)

        resumed = self.client.post("/interview/start", json={**session, "userName": "Guest"})
        self.assertEqual(resumed.status_code, 200)
        self.assertEqual(resumed.json()["agent_message"], expected)
        self.chat.assert_not_called()

    def test_latest_answer_and_gap_guide_reply_without_stock_opening(self) -> None:
        question = "Is there a specific job offer or start date the trip could conflict with?"
        self.extract_profile(self.profile, priority_question=question)
        self.chat.return_value = f"It sounds like starting work makes this feel urgent. {question}"
        user_message = "I'm graduating and worried the trip could hurt my career."
        result = self.reply(user_message)

        self.assertEqual(result["agentMessage"], question)
        self.assertEqual(result["profileCompleteness"], 0.45)
        self.assertEqual(self.extract.await_args.args[0].transcript_history[-1]["content"], user_message)
        messages = self.chat.call_args.args[0]
        notes = json.loads(messages[-2]["content"].split("\n", 1)[1])
        self.assertEqual(notes["priority_question"], question)
        self.assertEqual(notes["profile_completeness_percent"], 45)
        self.assertIn("life_stage", notes["filled_profile_fields"])
        self.assertIn("money_mindset", notes["missing_scored_fields"])

    def test_completion_threshold_applies_to_reply_status_and_complete(self) -> None:
        handoff = "I've got what I need. You can select Complete and generate futures."
        self.chat.return_value = handoff
        self.extract_profile(self.profile)
        self.reply("I want to visit Puerto Rico before I start work.")
        result = self.reply("What information do you lack to start?")
        self.assertEqual(result["profileCompleteness"], 0.45)
        self.assertNotEqual(result["agentMessage"], handoff)
        self.assertEqual(self.client.post("/interview/complete", json=self.session).status_code, 400)

        self.profile.financial.money_mindset = "Can travel if it does not use emergency savings."
        result = self.reply("I could cover the trip without touching my emergency savings.")
        self.assertEqual(result["profileCompleteness"], 0.5)
        self.assertEqual(result["agentMessage"], handoff)
        status = self.client.get("/interview/status", params={"session_id": self.session["sessionId"]})
        self.assertEqual(status.json()["profileCompleteness"], 0.5)
        with patch.object(onboarding, "CurrentSelfAutoGeneratorEngine") as generator:
            generator.return_value.generate = AsyncMock(side_effect=RuntimeError("stop at generation"))
            self.client.post("/interview/complete", json=self.session)
            generator.return_value.generate.assert_awaited_once()

    def test_extraction_failure_keeps_reply_and_restores_history(self) -> None:
        self.extract_profile(self.profile)
        first_question = "Is there a start date?"
        self.chat.return_value = first_question
        self.reply("I'm graduating this year.")
        onboarding._INTERVIEW_HISTORIES.clear()

        self.extract.side_effect = ValueError("mock extraction failure")
        self.chat.return_value = "What flexibility do you have about the travel dates?"
        result = self.reply("I'll start in July.")
        self.assertEqual(result["agentMessage"], self.chat.return_value)
        self.assertEqual(result["profileCompleteness"], 0.45)
        messages = self.chat.call_args.args[0]
        self.assertIn({"role": "assistant", "content": first_question}, messages)

    def test_stream_uses_same_progress_when_a_turn_crosses_fifty_percent(self) -> None:
        self.extract_profile(self.profile)
        self.chat.return_value = "How much does cost affect your decision?"
        self.reply("I want to visit Puerto Rico before I start work.")
        self.profile.financial.money_mindset = "The trip fits my budget."
        reply = self.client.post("/interview/reply-stream", json={
            **self.session,
            "userMessage": "The trip fits my budget.",
        })

        events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(events[-2]["data"]["profile_completeness"], 0.5)
        self.assertEqual(events[-1]["type"], "done")
        self.stream_chat.assert_not_called()

        self.stream_chat.return_value = (chunk for chunk in ["You're ready. ", "You can generate futures."])
        reply = self.client.post("/interview/reply-stream", json={
            **self.session,
            "userMessage": "Can we start now?",
        })
        events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(
            [event["data"] for event in events if event["type"] == "chunk"],
            ["You're ready. ", "You can generate futures."],
        )
        self.assertEqual(events[-2]["data"]["profile_completeness"], 0.5)
        self.assertEqual(events[-1]["type"], "done")

    def test_public_and_invite_interview_replay_reaches_the_reserve(self) -> None:
        base = "/recruiter-api"
        clip = io.BytesIO()
        with wave.open(clip, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0" * 32000)
        audio = base64.b64encode(clip.getvalue()).decode()
        voice_answers = [
            "I'm deciding whether to go to Puerto Rico.",
            "I may lose the chance to go before work begins.",
            "I'm about to graduate and start a full-time job.",
            "No job offer or fixed start date yet.",
            "I want to fit in one trip before starting my career.",
            "I am worried the timing could hurt my career.",
        ]

        for access in ({}, {"code": "A" * 43}):
            with self.subTest(invite=bool(access)):
                browser = self.public_browser()
                session = browser.post(base + "/access", json=access).json()
                self.assertEqual(
                    browser.post(base + "/interview/start", json={**session, "userName": "Traveler"}).status_code,
                    200,
                )

                def submit(number: int, text: str):
                    return browser.post(
                        base + "/interview/reply",
                        json={**session, "turnId": f"turn_{number}", "userMessage": text},
                    )

                profile = self.profile.model_copy(deep=True)
                self.extract_profile(profile, answered_topics=["timing"])
                self.chat.side_effect = [
                    "What would taking the trip change for you?",
                    "When do you graduate?",
                    "Is there a specific job offer or start date the trip could conflict with?",
                    "What kind of work would you most like to start?",
                    "What would make the experience worthwhile?",
                    "Would waiting until next year be possible?",
                    "What else would you like to add?",
                ]
                with patch.object(
                    onboarding, "ElevenLabsInterviewVoiceService",
                    return_value=SimpleNamespace(transcribe_bytes=Mock(side_effect=voice_answers)),
                ):
                    for i, expected in enumerate(voice_answers):
                        transcribed = browser.post(
                            base + "/interview/transcribe",
                            json={**session, "audioBase64": audio, "mimeType": "audio/wav"},
                        )
                        self.assertEqual(transcribed.status_code, 200)
                        self.assertEqual(transcribed.json()["transcriptText"], expected)
                        self.assertEqual(submit(i, expected).status_code, 200)

                missing = submit(6, "What information do you lack to start?")
                self.assertIn("The next detail", missing.json()["agentMessage"])
                self.assertNotIn("deadline", missing.json()["agentMessage"])
                eighth = submit(7, "test")
                self.assertEqual(eighth.status_code, 200)
                self.assertEqual(eighth.json()["profileCompleteness"], 0.45)
                self.assertFalse(eighth.json()["isReadyForGeneration"])
                self.assertEqual(self.browser_budget(eighth)["regularReplies"], 0)
                self.assertEqual(self.browser_budget(eighth)["replies"], 3)

                restored = self.public_browser()
                restored.cookies.update(browser.cookies)
                onboarding._INTERVIEW_HISTORIES.clear()
                status = restored.get(base + "/interview/status", params={"session_id": session["sessionId"]})
                self.assertEqual(self.browser_budget(status)["replies"], 3)
                self.assertEqual(len(status.json()["messages"]), 17)
                self.assertEqual(browser.post(base + "/interview/complete", json=session).status_code, 400)

                profile.financial.money_mindset = "Can afford the trip with savings."
                self.extract_profile(profile, answer_kind="declined", declined_topics=["money_mindset"])
                decline = submit(8, "I would rather not discuss money.")
                self.assertEqual(decline.json()["profileCompleteness"], 0.45)
                self.assertNotIn("cost", decline.json()["agentMessage"])

                self.extract_profile(profile, answered_topics=["money_mindset"])
                ready = submit(9, "I already have enough savings to pay for travel.")
                self.assertEqual(ready.json()["profileCompleteness"], 0.5)
                self.assertTrue(ready.json()["isReadyForGeneration"])
                self.assertIn("Complete and generate futures", ready.json()["agentMessage"])

                last = submit(10, "Can we start now?")
                self.assertEqual(self.browser_budget(last)["replies"], 0)
                exhausted = submit(11, "A new answer")
                self.assertEqual(exhausted.status_code, 429)
                self.assertEqual(exhausted.headers["x-demo-limit"], "/interview/reply")
                self.assertIn("x-request-id", exhausted.headers)
                self.assertEqual(submit(9, "I already have enough savings to pay for travel.").json(), ready.json())

                card = SelfCard(
                    id="current", type="current", name="Current self", optimization_goal="Time",
                    tone_of_voice="Calm", worldview="Curious", core_belief="Consider options", trade_off="Time",
                    visual_style={"primary_color": "#ffffff", "accent_color": "#000000", "mood": "calm", "glow_intensity": 0},
                )
                with patch.object(onboarding, "CurrentSelfAutoGeneratorEngine") as generator, patch.object(
                    onboarding, "AvatarGenerator",
                ) as avatars:
                    generator.return_value.generate = AsyncMock(return_value=SimpleNamespace(current_self=card))
                    avatars.return_value.generate_all = AsyncMock(return_value=[card])
                    completed = browser.post(base + "/interview/complete", json=session)
                    self.assertEqual(completed.status_code, 200, completed.text)

    def test_ambiguous_and_failed_retries_do_not_charge_twice(self) -> None:
        base = "/recruiter-api"
        browser = self.public_browser()
        session = browser.post(base + "/access", json={}).json()
        browser.post(base + "/interview/start", json={**session, "userName": "Traveler"})
        self.extract_profile(self.profile)
        body = {**session, "turnId": "retry_1", "userMessage": "The trip conflicts with an interview."}
        self.chat.side_effect = [ValueError("mock failure"), "Is the interview date flexible?"]
        failed = browser.post(base + "/interview/reply", json=body)
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(self.browser_budget(failed)["regularReplies"], 7)

        retry = browser.post(base + "/interview/reply", json=body)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(self.browser_budget(retry)["regularReplies"], 7)
        onboarding._INTERVIEW_HISTORIES.clear()
        replay = browser.post(base + "/interview/reply", json=body)
        self.assertEqual(replay.json(), retry.json())
        self.assertEqual(self.browser_budget(replay)["regularReplies"], 7)
        self.assertEqual(self.chat.call_count, 2)
        reused = browser.post(base + "/interview/reply", json={**body, "userMessage": "Different text"})
        self.assertEqual(reused.status_code, 409)
        status = browser.get(base + "/interview/status", params={"session_id": session["sessionId"]})
        self.assertEqual(len(status.json()["messages"]), 3)

    def test_saved_exploration_can_be_reopened_after_write_budget_is_used(self) -> None:
        base = "/recruiter-api"
        browser = self.public_browser()
        session = browser.post(base + "/access", json={}).json()
        session_id = session["sessionId"]
        self.assertEqual(browser.post(base + "/interview/start", json={**session, "userName": "Traveler"}).status_code, 200)

        current = SelfCard(
            id="current", type="current", name="Current self", optimization_goal="Time",
            tone_of_voice="Calm", worldview="Curious", core_belief="Consider options", trade_off="Time",
            visual_style={"primary_color": "#ffffff", "accent_color": "#000000", "mood": "calm", "glow_intensity": 0},
        )
        root = current.model_copy(update={"id": "root", "type": "future", "depth_level": 1, "children_ids": ["child"]})
        child = root.model_copy(update={"id": "child", "depth_level": 2, "parent_self_id": root.id, "children_ids": []})
        directory = self.directory / session_id
        session_file = directory / "session.json"
        saved = json.loads(session_file.read_text())
        saved.update(
            status="selection",
            userProfile=self.profile.model_dump(mode="json"),
            currentSelf=current.model_dump(mode="json"),
            futureSelvesFull={card.id: card.model_dump(by_alias=True) for card in (root, child)},
        )
        session_file.write_text(json.dumps(saved))
        (directory / "transcript.json").write_text(json.dumps([
            {"phase": "conversation", "selfId": child.id, "role": "user", "content": "How did it go?"},
            {"phase": "conversation", "selfId": child.id, "role": "assistant", "content": "I found a mentor."},
            {"phase": "conversation", "selfId": child.id, "role": "memory", "content": "Private branch note"},
        ]))

        with patch.object(onboarding, "CurrentSelfAutoGeneratorEngine") as generator, patch(
            "backend.engines.pipeline_orchestrator.generate_future_selves", new_callable=AsyncMock,
        ) as generate_futures:
            for _ in range(2):
                completed = browser.post(base + "/interview/complete", json=session)
                self.assertEqual(completed.json()["currentSelf"]["id"], current.id)
                explored = browser.post(base + "/pipeline/start-exploration", json=session)
                self.assertEqual([card["id"] for card in explored.json()["futureSelves"]], [root.id])
            self.assertEqual(browser.post(base + "/interview/complete", json=session).status_code, 429)
            self.assertEqual(browser.post(base + "/pipeline/start-exploration", json=session).status_code, 429)
            generator.assert_not_called()
            generate_futures.assert_not_called()

        restored = browser.get(base + f"/pipeline/status/{session_id}")
        self.assertEqual(restored.status_code, 200, restored.text)
        data = restored.json()
        self.assertEqual(data["phase"], "selection")
        self.assertEqual(data["userProfile"]["currentDilemma"], self.profile.current_dilemma)
        self.assertEqual([card["id"] for card in data["futureSelves"]], [root.id, child.id])
        self.assertEqual(data["conversationHistories"][child.id], [
            {"role": "user", "content": "How did it go?"},
            {"role": "assistant", "content": "I found a mentor."},
        ])
        self.assertEqual(json.loads(session_file.read_text()), saved)


    def test_reply_limit_below_fifty_leaves_progress_available(self) -> None:
        base = "/recruiter-api"
        browser = self.public_browser()
        session = browser.post(base + "/access", json={}).json()
        browser.post(base + "/interview/start", json={**session, "userName": "Traveler"})
        self.extract_profile(self.profile)
        self.chat.return_value = "When are you hoping to travel?"
        for i in range(11):
            response = browser.post(
                base + "/interview/reply",
                json={**session, "turnId": f"limited_{i}", "userMessage": f"I am graduating this year. {i}"},
            )
            self.assertEqual(response.status_code, 200)
        beyond_limit = browser.post(
            base + "/interview/reply",
            json={**session, "turnId": "over_limit", "userMessage": "One more answer"},
        )
        self.assertEqual(beyond_limit.status_code, 429)
        saved = browser.get(base + "/interview/status", params={"session_id": session["sessionId"]})
        self.assertEqual(self.browser_budget(saved)["replies"], 0)
        self.assertEqual(saved.json()["profileCompleteness"], 0.45)
        self.assertFalse(saved.json()["isReadyForGeneration"])
        self.assertEqual(len(saved.json()["messages"]), 23)
        self.assertEqual(browser.post(base + "/interview/complete", json=session).status_code, 400)

    def test_fallback_does_not_repeat_a_question_after_relevant_topics_are_spent(self) -> None:
        session = {"interviewTopics": dict.fromkeys(onboarding._FOLLOWUPS, "declined")}
        prior = [{"role": "assistant", "content": "What practical detail about either option have we missed?"}]
        reply = onboarding._build_deepening_followup(session, prior, prioritize_scored=True)
        self.assertEqual(reply, "What would you do if your first choice fell through?")

    def test_live_token_is_session_bound_and_does_not_use_a_reply(self) -> None:
        browser = self.public_browser()
        path = "/recruiter-api/interview/transcribe"
        self.assertEqual(browser.post(path, json={"sessionId": "unknown", "live": True}).status_code, 403)
        session = browser.post("/recruiter-api/access", json={}).json()
        browser.post("/recruiter-api/interview/start", json={**session, "userName": "Traveler"})

        with patch.dict("os.environ", {"RAILWAY_ENVIRONMENT_ID": "production"}), patch.object(
            onboarding.ElevenLabsInterviewVoiceService, "create_realtime_token", return_value="single-use-test-token",
        ) as issue:
            live = {**session, "live": True}
            self.assertEqual(self.client.post("/interview/transcribe", json=live).status_code, 403)
            self.assertEqual(browser.post(path, json={"sessionId": "another", "live": True}).status_code, 403)
            self.assertEqual(browser.post(path, json={**live, "audioBase64": "unexpected"}).status_code, 400)
            accepted = browser.post(path, json=live)
            self.assertEqual(accepted.status_code, 200)
            self.assertEqual(accepted.json(), {"token": "single-use-test-token"})
            self.assertEqual(accepted.headers["cache-control"], "no-store")
            self.assertEqual(self.browser_budget(accepted)["replies"], 11)
            issue.assert_called_once()

        with patch.object(
            onboarding.ElevenLabsInterviewVoiceService, "create_realtime_token",
            side_effect=onboarding.ElevenLabsVoiceError("unavailable"),
        ):
            self.assertEqual(browser.post(path, json={**session, "live": True}).status_code, 503)
