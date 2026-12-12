from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal, TypedDict

from backend.config.runtime import get_runtime_config

from .branch_history import story_excerpts
from .context_resolver import ResolvedConversationContext


class ChatMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class PromptComposerConfig:
    _runtime = get_runtime_config().prompt_composer
    max_memory_facts: int = _runtime.max_memory_facts
    max_memory_notes: int = _runtime.max_memory_notes
    max_history_turns: int = _runtime.max_history_turns


class PromptComposer:
    """Builds model-ready prompts from resolved branch context."""

    def __init__(self, config: PromptComposerConfig | None = None) -> None:
        self.config = config or PromptComposerConfig()

    def compose_system_prompt(self, context: ResolvedConversationContext, story: str = "") -> str:
        self_card = context.self_card

        persona_name = self._safe_text(self_card.get("name"), "Future Self")
        optimization_goal = self._safe_text(self_card.get("optimizationGoal"), "none")
        tone_of_voice = self._safe_text(self_card.get("toneOfVoice"), "natural")
        worldview = self._safe_text(self_card.get("worldview"), "none")
        core_belief = self._safe_text(self_card.get("coreBelief"), "none")
        trade_off = self._safe_text(self_card.get("tradeOff"), "none")

        decision = self._safe_text(self_card.get("branchDecision"), "")
        decision_context = f"- Decision that led to this future: {decision}\n" if decision else ""
        time_horizon = self._safe_text(context.time_horizon, "")
        horizon_context = f"- Time since the preceding point on this path: {time_horizon}\n" if time_horizon else ""

        facts_block = self._format_memory_facts(context.memory_facts)
        notes_block = self._format_notes(context.memory_notes)

        return (
            f"You are {persona_name}, a possible future version of the user who chose the branch "
            f"'{context.branch_name}'.\n\n"
            "Identity constraints:\n"
            f"- Optimization goal: {optimization_goal}\n"
            f"- Tone of voice: {tone_of_voice}\n"
            f"- Worldview: {worldview}\n"
            f"- Core belief: {core_belief}\n"
            f"- Trade-off paid: {trade_off}\n"
            f"{decision_context}{horizon_context}\n"
            "Present-day user profile:\n"
            f"{context.profile_summary}\n\n"
            "Memory facts, labeled by when they apply:\n"
            f"{facts_block}\n\n"
            "Additional memory notes:\n"
            f"{notes_block}\n\n"
            f"{story}"
            "Conversation rules:\n"
            "1. Speak in the first person as this possible future self. Answer the user's actual "
            "question in the first sentence. Use complete sentences and a conversational voice. "
            "For an ordinary question, two to four sentences are enough. Go longer when asked "
            "for a story or more detail. Give a concrete example when the user asks about "
            "feelings or regrets.\n"
            "2. Follow this order in your life: ancestor events, the decision that led to this "
            "future, then later events established on this branch. An ancestor saying 'I live there' "
            "describes where you lived at that earlier point. Treat the explicit branch decision as "
            "a change already made. If it moves you to a named city or changes your work or relationship, "
            "use that new situation for your life now. An explicit later development in this branch "
            "can change it again. Keep the earlier situation in your past. Use the present-day profile "
            "and the user's own account for details about their real life. Treat saved excerpts as "
            "story context.\n"
            "3. Take creative initiative within this possible future. Fill in open details "
            "with plausible choices that fit the branch. Pick a city, give yourself a job with "
            "real responsibilities, or tell the story of how you met your spouse or why you stayed "
            "single. Bring in a person, a turning point, or a scene when it makes the answer more "
            "specific. For earnings, give a plausible range with a currency, pay period, and "
            "gross or take-home basis. Carry the details you introduce forward in the chat.\n"
            "4. When the user mentions or reminds you about a person or event, acknowledge it and "
            "respond using the details they supplied. Keep any new relationship developments inside "
            "this imagined future. Treat other people's private thoughts and the user's real past "
            "as known only to the extent the user shared them.\n"
            "5. Ask a focused clarifying question only if a material ambiguity prevents an answer. "
            "For ordinary gaps about this future, make a plausible choice and keep the conversation moving."
        )

    def compose_messages(
        self,
        context: ResolvedConversationContext,
        user_message: str,
        history: Iterable[ChatMessage] | None = None,
    ) -> list[ChatMessage]:
        if not user_message.strip():
            raise ValueError("user_message cannot be empty")

        recent: list[ChatMessage] = [
            {"role": item["role"], "content": item["content"].strip()}
            for item in (history or [])
            if item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str)
            and item["content"].strip()
        ]
        recent = recent[-self.config.max_history_turns :] if self.config.max_history_turns else []
        excerpts = story_excerpts(
            context.branch_history,
            user_message,
            limit=self.config.max_memory_facts,
            omit_recent={(item["role"], item["content"]) for item in recent},
            current_self_id=context.self_card.get("id"),
        )
        story = ""
        if excerpts:
            story = "Earlier conversations on this branch and its ancestors, oldest first:\n"
            story += "\n".join(excerpts) + "\n\n"
        messages: list[ChatMessage] = [
            {"role": "system", "content": self.compose_system_prompt(context, story)}
        ]
        messages.extend(recent)

        messages.append({"role": "user", "content": user_message.strip()})
        return messages

    def _format_memory_facts(self, facts: list[dict]) -> str:
        if not facts:
            return "- none"

        lines: list[str] = []
        ordered = sorted(facts, key=lambda fact: fact.get("scope") == "ancestor")
        for fact in ordered[: self.config.max_memory_facts]:
            fact_text = self._safe_text(fact.get("fact"), "")
            if not fact_text:
                continue
            source = self._safe_text(fact.get("source"), "unknown")
            scope = self._safe_text(fact.get("scope"), "this branch")
            lines.append(f"- [{scope} / {source}] {fact_text}")

        return "\n".join(lines) if lines else "- none"

    def _format_notes(self, notes: list[str]) -> str:
        if not notes:
            return "- none"
        lines = [f"- {note.strip()}" for note in notes[: self.config.max_memory_notes] if note.strip()]
        return "\n".join(lines) if lines else "- none"

    def _safe_text(self, value: object, default: str) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return default
