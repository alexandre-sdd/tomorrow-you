from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Literal
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.engines import conversation_memory
from backend.engines.context_resolver import ContextResolver
from backend.engines.mistral_client import MistralChatConfig
from backend.engines.prompt_composer import ChatMessage, PromptComposer
from backend.engines.text_generation import create_text_chat_client
from backend.models.schemas import SelfCard, UserProfile
from backend.routers import conversation, future_self


class ConversationPromptTests(unittest.TestCase):
    def test_openai_persona_reply_has_room_to_finish(self) -> None:
        settings = SimpleNamespace(
            text_generation_provider="openai", openai_api_key="test-key",
            openai_model="test-interview", openai_persona_model="test-persona",
        )
        config = MistralChatConfig(max_tokens=220)
        persona = create_text_chat_client(settings, config, persona=True)
        interview = create_text_chat_client(settings, config)
        self.assertEqual(persona.config.max_tokens, 480)
        self.assertEqual(interview.config.max_tokens, 220)

    def test_prompt_preserves_branch_history_and_reads_both_profile_formats(self) -> None:
        profile = UserProfile(
            id="fictional-user",
            core_values=["community"],
            fears=[],
            hidden_tensions=[],
            decision_style="Deliberate",
            self_narrative="",
            current_dilemma="Consulting or local work",
            personal={"key_relationships": ["Elisa, a friend from university"]},
            life_situation={"current_location": "Paris"},
        )
        history: list[ChatMessage] = [
            {"role": "user", "content": "Where did you end up?"},
            {"role": "assistant", "content": "I moved to Bologna."},
        ]
        with TemporaryDirectory() as directory:
            session_dir = Path(directory) / "fictional-session"
            session_dir.mkdir()
            for by_alias in (False, True):
                with self.subTest(by_alias=by_alias):
                    (session_dir / "session.json").write_text(json.dumps({
                        "userProfile": profile.model_dump(by_alias=by_alias),
                        "memoryBranches": [{"name": "local-work", "headNodeId": "future-node"}],
                        "memoryNodes": [{
                            "id": "future-node",
                            "selfCard": {"name": "Andrea", "branchDecision": "Decline the consulting offer"},
                            "facts": [{"fact": "I turned down the offer.", "source": "interview"}],
                        }],
                    }), encoding="utf-8")
                    context = ContextResolver(directory).resolve("fictional-session", "local-work")
                    messages = PromptComposer().compose_messages(context, "What about Elisa?", history)

                    prompt = messages[0]["content"]
                    self.assertIn("Current dilemma: Consulting or local work", prompt)
                    self.assertIn("Current location: Paris", prompt)
                    self.assertIn("Key people: Elisa, a friend from university", prompt)
                    self.assertIn("Decision that led to this future: Decline the consulting offer", prompt)
                    self.assertIn("I turned down the offer.", prompt)
                    self.assertIn("Take creative initiative within this possible future.", prompt)
                    self.assertEqual(messages[1:], [
                        *history, {"role": "user", "content": "What about Elisa?"},
                    ])


class BranchStoryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        storage = Path(self.enterContext(TemporaryDirectory()))
        self.session = storage / "story"
        self.session.mkdir()
        root = self.card("present", "current")
        italy = self.card("italy")
        consulting = self.card("consulting")
        nodes = [
            {"id": "root-node", "branchLabel": "root", "selfCard": root.model_dump(by_alias=True)},
            {
                "id": "italy-node", "parentId": "root-node", "branchLabel": "italy",
                "selfCard": italy.model_dump(by_alias=True), "createdAt": 2,
            },
            {
                "id": "consulting-node", "parentId": "root-node", "branchLabel": "consulting",
                "selfCard": consulting.model_dump(by_alias=True), "createdAt": 2,
            },
        ]
        branches = [{"name": node["branchLabel"], "headNodeId": node["id"]} for node in nodes]
        (self.session / "session.json").write_text(json.dumps({
            "userProfile": {
                "id": "story", "core_values": ["community"], "fears": ["burnout"],
                "hidden_tensions": [], "decision_style": "deliberate", "self_narrative": "",
                "current_dilemma": "Accept a consulting offer or turn it down",
            },
            "currentSelf": root.model_dump(by_alias=True),
            "futureSelvesFull": {card.id: card.model_dump(by_alias=True) for card in (italy, consulting)},
            "memoryNodes": nodes,
            "memoryBranches": branches,
        }), encoding="utf-8")
        nodes_dir = self.session / "memory" / "nodes"
        nodes_dir.mkdir(parents=True)
        for node in nodes:
            (nodes_dir / f"{node['id']}.json").write_text(json.dumps(node), encoding="utf-8")
        (nodes_dir.parent / "branches.json").write_text(json.dumps(branches), encoding="utf-8")

        app = FastAPI()
        app.include_router(conversation.router)
        app.include_router(future_self.router)
        app.dependency_overrides[conversation.get_settings] = lambda: SimpleNamespace(
            mistral_model="test-model", storage_path=str(storage),
        )
        self.client = self.enterContext(TestClient(app))
        self.provider = self.enterContext(patch.object(conversation, "create_text_chat_client")).return_value
        self.enterContext(patch.object(future_self, "analyze_and_persist_transcript_insights"))
        self.generator = self.enterContext(patch.object(future_self, "_get_generator")).return_value
        self.generator.generate = AsyncMock()
        avatar_service = self.enterContext(patch.object(future_self, "AvatarGenerator")).return_value
        avatar_service.generate_all = AsyncMock(side_effect=lambda cards, session_id: cards)

    @staticmethod
    def card(self_id: str, kind: Literal["current", "future"] = "future") -> SelfCard:
        return SelfCard(
            id=self_id, type=kind, name="A possible future",
            optimization_goal="meaningful work", tone_of_voice="conversational",
            worldview="grounded", core_belief="small choices matter", trade_off="slower promotions",
            depth_level=0 if kind == "current" else 1,
            visual_style={
                "primary_color": "#000000", "accent_color": "#ffffff", "mood": "calm", "glow_intensity": 0.5,
            },
        )

    def reply(self, self_id: str, question: str, answer: str, *, stream: bool = False) -> str:
        self.provider.chat.return_value = answer
        self.provider.stream_chat.return_value = iter([answer])
        path = "/conversation/reply-stream" if stream else "/conversation/reply"
        result = self.client.post(path, json={"sessionId": "story", "selfId": self_id, "message": question})
        self.assertEqual(result.status_code, 200, result.text)
        if stream:
            self.assertIn('"type": "done"', result.text)
            return self.provider.stream_chat.call_args.args[0][0]["content"]
        return self.provider.chat.call_args.args[0][0]["content"]

    def fork(self, self_id: str, decision: str, child_id: str):
        self.generator.generate.return_value = [self.card(child_id)]
        result = self.client.post("/future-self/generate", json={
            "sessionId": "story", "parentSelfId": self_id, "branchDecision": decision,
            "timeHorizon": "7 years",
        })
        self.assertEqual(result.status_code, 200, result.text)
        return self.generator.generate.call_args.args[0]

    def test_returning_chat_retrieves_old_job_and_relationship(self) -> None:
        with patch.object(
            conversation_memory, "_memory_cfg",
            SimpleNamespace(enabled=True, max_transcript_entries=4),
        ):
            self.reply("italy", "What job did you take?", "I manage housing retrofits.")
            self.reply("italy", "Are you married?", "I married Elisa.", stream=True)
            for index in range(12):
                self.reply("italy", f"What did you have for lunch on day {index}?", f"Soup number {index}.")

            display_transcript = (self.session / "transcript.json").read_text(encoding="utf-8")
            self.assertNotIn("Elisa", display_transcript)
            prompt = self.reply(
                "italy", "Do you still have that job, and who is your spouse?", "I still work there.",
            )
        self.assertIn("I manage housing retrofits.", prompt)
        self.assertIn("I married Elisa.", prompt)

    def test_fork_inherits_only_its_ancestry_and_stops_at_the_split(self) -> None:
        self.reply("italy", "Where do you live?", "I live in Bologna.")

        async def change_parent_during_generation(context):
            conversation_memory.append_conversation_turn(
                session_id="story", storage_root=self.session.parent, branch_name="italy",
                self_id="italy", self_name="A possible future",
                user_text="Where do you live after Bologna?", assistant_text="I moved to Naples.",
            )
            return [self.card("turin")]

        self.generator.generate.side_effect = change_parent_during_generation
        moved = self.fork("italy", "Move to Turin", "turin")
        self.generator.generate.side_effect = None
        self.assertTrue(any("Bologna" in excerpt for excerpt in moved.conversation_excerpts))

        parent_node_path = self.session / "memory" / "nodes" / "italy-node.json"
        parent_node = json.loads(parent_node_path.read_text(encoding="utf-8"))
        parent_node["facts"] = [
            {"fact": "I live in Bologna.", "source": "interview"},
            {"fact": "I moved to Naples.", "source": "transcript_analysis", "extractedAt": time.time()},
        ]
        parent_node["notes"] = ["Transcript insight [location]: I moved to Naples."]
        parent_node_path.write_text(json.dumps(parent_node), encoding="utf-8")
        inherited = self.reply("turin", "Where do you live now?", "I live in Turin now.")
        self.assertIn("[ancestor / interview] I live in Bologna.", inherited)
        self.assertIn("Decision that led to this future: Move to Turin", inherited)
        self.assertNotIn("Naples", inherited)
        self.assertIn("Time since the preceding point on this path: 7 years", inherited)

        consulting = self.fork("consulting", "Take a consulting promotion", "partner")
        self.assertFalse(consulting.conversation_excerpts)
        isolated = self.reply("partner", "Where do you live?", "I live in London.")
        for city in ("Bologna", "Naples", "Turin"):
            self.assertNotIn(city, isolated)
        continuity = self.reply("turin", "Where did you live before?", "I lived in Bologna before Turin.")
        self.assertIn("I live in Bologna.", continuity)
        self.assertIn("I live in Turin now.", continuity)
        self.assertNotIn("London", continuity)
