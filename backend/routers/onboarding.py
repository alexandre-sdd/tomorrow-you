"""
Onboarding Router

Endpoints for interview-driven onboarding with incremental profile extraction
and auto-generation of CurrentSelf when ready.

Flow:
1. POST /interview/start -> Initialize interview session
2. POST /interview/reply -> User message -> Interview agent response + Extract profile
3. POST /interview/reply-stream -> User message -> Stream agent response + Extract in parallel
4. POST /interview/transcribe -> Transcribe recorded voice turn (ElevenLabs STT)
5. POST /interview/tts -> Synthesize interview reply audio (ElevenLabs TTS)
6. GET /interview/status -> Check profile completeness
7. POST /interview/complete -> Generate CurrentSelf + return ready for future-self gen
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, AsyncGenerator, Iterator
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from mistralai.client import Mistral
from starlette.concurrency import iterate_in_threadpool

from backend.config.runtime import get_runtime_config
from backend.config.settings import get_settings
from backend.engines.avatar_generator import AvatarGenerator
from backend.engines.mistral_client import MistralChatConfig
from backend.engines.text_generation import create_text_chat_client
from backend.engines.current_self_auto_generator import (
    CurrentSelfAutoGeneratorEngine,
    CurrentSelfGenerationContext,
)
from backend.engines.elevenlabs_voice import (
    ElevenLabsInterviewVoiceService,
    ElevenLabsVoiceError,
)
from backend.engines.profile_extractor import (
    INTERVIEW_COMPLETION_THRESHOLD,
    ExtractionContext,
    ProfileExtractorEngine,
    interview_profile_progress,
)
from backend.models.schemas import (
    InterviewCompleteRequest,
    InterviewCompleteResponse,
    InterviewReplyRequest,
    InterviewReplyResponse,
    InterviewStartRequest,
    InterviewLiveTranscriptionRequest,
    InterviewTranscribeRequest,
    InterviewTranscribeResponse,
    InterviewTtsRequest,
    InterviewTranscriptMessage,
    InterviewStatusResponse,
    SelfCard,
    UserProfile,
)


# ---------------------------------------------------------------------------
# Session storage helpers
# ---------------------------------------------------------------------------

def _get_session_path(session_id: str) -> Path:
    """Get path to session.json file."""
    return Path(get_settings().storage_root) / session_id / "session.json"


def _load_session(session_id: str) -> dict[str, Any]:
    """Load session from disk."""
    path = _get_session_path(session_id)
    if not path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found"
        )
    with open(path) as f:
        return json.load(f)


def _save_session(session_id: str, session_data: dict[str, Any]) -> None:
    """Save session to disk, updating timestamp."""
    session_data["updatedAt"] = time.time()
    path = _get_session_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temporary_path = Path(f.name)
        try:
            json.dump(session_data, f, indent=2)
            f.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def _initialize_memory_tree(session_id: str, current_self: SelfCard) -> None:
    """
    Initialize memory tree structure with root node.
    
    Creates memory/nodes/ directory and root node with currentSelf.
    This is called when onboarding completes.
    """
    settings = get_settings()
    session_dir = Path(settings.storage_root) / session_id
    nodes_dir = session_dir / "memory" / "nodes"
    nodes_dir.mkdir(parents=True, exist_ok=True)
    
    # Create root node with currentSelf
    now = time.time()
    root_node_id = "root_node"
    
    root_node = {
        "id": root_node_id,
        "parentId": None,  # Root has no parent
        "branchLabel": "root",
        "facts": [
            {
                "id": f"fact_{root_node_id}_0",
                "fact": f"Current self: {current_self.name}",
                "source": "onboarding",
                "extractedAt": now,
            },
            {
                "id": f"fact_{root_node_id}_1",
                "fact": f"Optimization goal: {current_self.optimization_goal}",
                "source": "onboarding",
                "extractedAt": now,
            }
        ],
        "notes": ["Root node created during onboarding"],
        "selfCard": current_self.model_dump(by_alias=True),
        "createdAt": now,
    }
    
    # Write root node
    root_node_file = nodes_dir / f"{root_node_id}.json"
    root_node_file.write_text(json.dumps(root_node, indent=2), encoding="utf-8")
    
    # Initialize branches.json with root branch
    branches_file = session_dir / "memory" / "branches.json"
    branches = [
        {
            "name": "root",
            "headNodeId": root_node_id,
            "parentBranchName": None,
        }
    ]
    branches_file.write_text(json.dumps(branches, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Interview session cache (in-memory)
# ---------------------------------------------------------------------------

_INTERVIEW_HISTORIES: dict[str, list[dict[str, str]]] = {}
_INTERVIEW_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
logger = logging.getLogger(__name__)

_FOLLOWUPS = {
    "current_dilemma": ("the decision you are weighing", "What decision are you weighing right now?"),
    "timing": ("the timing", "Is there a specific deadline or existing commitment that affects when you can act?"),
    "core_values": ("your priorities", "What matters most to you when you choose between these options?"),
    "money_mindset": ("the cost", "How much does cost affect what you can realistically choose?"),
    "relationships": ("who else is affected", "Who else would be affected by this decision?"),
    "career_goal": ("your work plans", "What are you aiming for in your next step at work or school?"),
    "decision_style": ("how you decide", "When you're torn between options, what usually helps you decide?"),
    "life_stage": ("what is changing", "What's changing in your life that makes this decision important now?"),
    "personal_values": ("what you want to make time for", "What would you want to make time for in either future?"),
    "current_location": ("where this decision would take place", "Where would you be based while making this choice?"),
    "hobbies": ("what you want to keep doing", "What do you spend time on that you would want to keep in either future?"),
}
_COMPLETION_REPLY = "You can select Complete and generate futures whenever you're ready."
_FILLER_ANSWERS = {"test", "testing", "hello", "hi", "ok", "okay", "thanks"}



def _load_interview_system_prompt() -> str:
    """Load interview agent system prompt from prompts/interview_agent.md."""
    prompt_path = Path(__file__).resolve().parent.parent.parent / "prompts" / "interview_agent.md"
    return prompt_path.read_text() if prompt_path.exists() else ""


def _initialize_interview_session(
    session_id: str,
    user_name: str,
    existing_profile: UserProfile | None = None,
    transcript: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Restore prior interview turns or seed a new interview."""
    history = [
        {
            "role": turn["role"], "content": turn["content"],
            **({"id": turn["id"]} if isinstance(turn.get("id"), str) else {}),
        }
        for turn in transcript or []
        if turn.get("phase", "interview") == "interview"
        and turn.get("role") in {"user", "assistant"}
        and isinstance(turn.get("content"), str)
    ]
    if not history and not existing_profile:
        greeting = (
            f"Hello, {user_name}. I’m here to help you see your choices more clearly. "
            "I’ll ask a few questions to understand the decision you’re facing, how you think it through, "
            "and what matters to you. We’ll use that to explore a few possible futures. "
            "What’s happening in your life right now that brought you to Tomorrow You?"
        )
        history.append({"role": "assistant", "content": greeting})

    _INTERVIEW_HISTORIES[session_id] = history
    return history


def _build_interview_messages(
    history: list[dict[str, str]],
    user_message: str,
    system_prompt: str = "",
    interview_signals: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    clipped_history = history[-16:]
    for msg in clipped_history:
        role = msg.get("role", "")
        content = msg.get("content", "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})

    if interview_signals:
        messages.append({
            "role": "user",
            "content": (
                "Interview progress and extraction notes. Use them privately to select the next question.\n"
                + json.dumps(interview_signals, ensure_ascii=False)
            ),
        })
    messages.append({"role": "user", "content": user_message.strip()})
    return messages


def _normalize_agent_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts).strip()
    return ""


def _interview_progress(session_data: dict[str, Any]) -> tuple[float, dict[str, bool]]:
    profile = session_data.get("userProfile")
    return interview_profile_progress(UserProfile(**profile) if profile else None)


def _interview_notes(session_data: dict[str, Any]) -> dict[str, Any]:
    completeness, fields = _interview_progress(session_data)
    topics = session_data.get("interviewTopics", {})
    signals = session_data.get("interviewSignals") or {}
    return {
        **signals,
        "profile_completeness_percent": round(completeness * 100),
        "filled_profile_fields": [name for name, present in fields.items() if present],
        "missing_scored_fields": [name for name, present in fields.items() if not present and name != "industry"],
        "answered_topics": [name for name, result in topics.items() if result == "answered"],
        "declined_topics": [name for name, result in topics.items() if result == "declined"],
    }


def _build_deepening_followup(
    session_data: dict[str, Any],
    history: list[dict[str, str]],
    *,
    explain_gap: bool = False,
    prioritize_scored: bool = False,
) -> str:
    _, fields = _interview_progress(session_data)
    topics = session_data.get("interviewTopics", {})
    asked = [turn["content"].casefold() for turn in history if turn["role"] == "assistant"]
    for topic, (label, question) in _FOLLOWUPS.items():
        if prioritize_scored and fields and topic not in fields:
            continue
        if not fields.get(topic) and topic not in topics and all(question.casefold() not in text for text in asked):
            return f"The next detail that would help is {label}. {question}" if explain_gap else question
    fallback_questions = (
        ("a practical constraint we haven't discussed", "What practical detail about either option have we missed?"),
        ("an alternative plan", "What would you do if your first choice fell through?"),
        ("what would rule out one option", "What would make either option a clear no for you?"),
    )
    for label, question in fallback_questions:
        if all(question.casefold() not in text for text in asked):
            return f"One useful detail would be {label}. {question}" if explain_gap else question
    return "Share another detail that would affect your choice. You can skip anything you'd rather keep private."


def _asks_what_is_missing(message: str) -> bool:
    text = re.sub(r"[^a-z0-9 ]+", "", message.casefold())
    return bool(re.fullmatch(
        r"(what (information|details?) (do you (still )?(lack|need)|(is|are) missing)"
        r"|what (else )?do you (still )?need|what(s| is) (still )?missing"
        r"|can (we|i) (start|finish|generate (the )?futures?)|are we ready)"
        r"( (from me|to start|now))*", text.strip(),
    ))


def _finish_interview_reply(
    agent_message: str, session_data: dict[str, Any], history: list[dict[str, str]]
) -> str:
    completeness, _ = _interview_progress(session_data)
    text = agent_message.casefold().replace("’", "'")
    handoff_markers = (
        "i'm handing this off",
        "im handing this off",
        "i'll pass this along",
        "ill pass this along",
        "i've got a solid picture",
        "ive got a solid picture",
        "i've got what i need",
        "we have enough to start",
        "build out your future scenarios",
        "system is going to build out scenarios",
        "complete and generate futures",
    )
    if completeness < INTERVIEW_COMPLETION_THRESHOLD and any(
        marker in text for marker in handoff_markers
    ):
        return _build_deepening_followup(session_data, history[:-1])

    # Discard a stock reflection when the question can stand on its own.
    match = re.match(r"^it sounds like\b[^!?]*?[.!]\s+(.+\?)", agent_message, re.IGNORECASE | re.DOTALL)
    cleaned = agent_message[match.start(1):].strip() if match else agent_message
    question = re.split(r"[.!]\s+", cleaned)[-1].strip().casefold()
    if question.endswith("?") and any(
        question in turn["content"].casefold()
        for turn in history[:-1] if turn["role"] == "assistant"
    ):
        if completeness >= INTERVIEW_COMPLETION_THRESHOLD:
            return _COMPLETION_REPLY
        return _build_deepening_followup(session_data, history[:-1])
    return cleaned


def _require_voice_enabled() -> None:
    if not get_runtime_config().interview_voice.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Interview voice is disabled in runtime config.",
        )


def _validate_audio_mime(mime_type: str) -> str:
    normalized = (mime_type or "").strip().lower()
    if not normalized.startswith("audio/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="mimeType must be an audio/* content type.",
        )
    return normalized


def _decode_audio_base64(audio_base64: str) -> bytes:
    payload = (audio_base64 or "").strip()
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="audioBase64 is required.",
        )

    if payload.startswith("data:"):
        try:
            payload = payload.split(",", 1)[1]
        except IndexError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Malformed data URL for audioBase64.",
            ) from exc

    try:
        return base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 payload in audioBase64.",
        ) from exc


async def _generate_interview_reply(
    history: list[dict[str, str]],
    user_message: str,
    interview_signals: dict[str, Any] | None = None,
) -> str:
    settings = get_settings()
    system_prompt = _load_interview_system_prompt()
    messages = _build_interview_messages(history, user_message, system_prompt, interview_signals)
    if settings.text_generation_provider == "openai":
        client = create_text_chat_client(settings, MistralChatConfig(max_tokens=500))
        assistant_text = await asyncio.to_thread(client.chat, messages)
    else:
        mistral = Mistral(api_key=settings.mistral_api_key)
        response = await mistral.chat.complete_async(
            model="mistral-small-latest",
            messages=messages,  # pyright: ignore
            temperature=0.7,
            max_tokens=500,
        )
        assistant_text = _normalize_agent_content(response.choices[0].message.content)
    if not assistant_text:
        raise RuntimeError("Received empty interview response")

    history.append({"role": "user", "content": user_message.strip()})
    history.append({"role": "assistant", "content": assistant_text})
    return assistant_text


async def _stream_interview_reply_with_chat_api(
    history: list[dict[str, str]],
    user_message: str,
    interview_signals: dict[str, Any] | None = None,
) -> AsyncGenerator[str, None]:
    """
    Stream interview text from the configured provider.
    Falls back to chunked response if needed.
    
    Yields text chunks as they arrive from the API.
    """
    
    settings = get_settings()

    system_prompt = _load_interview_system_prompt()
    # Build messages for chat API
    messages = _build_interview_messages(history, user_message, system_prompt, interview_signals)

    # Add user to history first
    history.append({"role": "user", "content": user_message.strip()})
    
    # Create chat client - use chat API instead of agent API for streaming
    try:
        chat_client = create_text_chat_client(
            settings,
            MistralChatConfig(
                model="mistral-small-latest",
                temperature=0.7,
                top_p=0.95,
                max_tokens=500,
            )
        )
        
        # Stream response from chat API
        full_response = ""
        stream = chat_client.stream_chat(messages)  # pyright: ignore
        try:
            async for chunk in iterate_in_threadpool(stream):
                full_response += chunk
                yield chunk
        finally:
            stream.close()
        
        # Add complete response to history
        if full_response:
            history.append({"role": "assistant", "content": full_response})
        elif settings.text_generation_provider == "openai":
            raise RuntimeError("OpenAI returned an empty interview response")
    except Exception as exc:
        if settings.text_generation_provider == "openai":
            history.pop()
            raise
        # Legacy Mistral fallback: use the optional interview agent.
        print(f"Streaming fallback: {exc}")
        if not settings.mistral_agent_id_interview.strip():
            raise RuntimeError(
                "MISTRAL_AGENT_ID_INTERVIEW is not configured. "
                "Set it in .env to use the preconfigured interview agent prompt."
            )
        
        client = Mistral(api_key=settings.mistral_api_key)
        response = await client.agents.complete_async(
            agent_id=settings.mistral_agent_id_interview,
            messages=messages,  # pyright: ignore  # pyright: ignore
        )
        
        assistant_text = _normalize_agent_content(response.choices[0].message.content)
        if not assistant_text:
            raise RuntimeError("Received empty interview response")
        
        # Simulate streaming by yielding text in chunks
        chunk_size = 15
        for i in range(0, len(assistant_text), chunk_size):
            chunk = assistant_text[i:i + chunk_size]
            yield chunk
            await asyncio.sleep(0.05)
        
        # Add to history
        history.append({"role": "user", "content": user_message.strip()})
        history.append({"role": "assistant", "content": assistant_text})


def _build_interview_transcript(history: list[dict[str, str]]) -> list[dict[str, Any]]:
    return [
        {
            "id": msg.get("id", f"te_{i:03d}"),
            "turn": i + 1,
            "phase": "interview",
            "role": msg.get("role", "assistant"),
            "content": msg.get("content", ""),
            "timestamp": time.time(),
        }
        for i, msg in enumerate(history)
    ]


async def _update_interview_profile(
    session_id: str,
    history: list[dict[str, str]],
    user_message: str,
    session_data: dict[str, Any],
    request_id: str | None = None,
) -> None:
    """Extract from the latest answer and preserve previous progress on failure."""
    normalized = user_message.strip().casefold().rstrip(".!?")
    if normalized in _FILLER_ANSWERS or _asks_what_is_missing(user_message):
        return
    profile_dict = session_data.get("userProfile")
    ctx = ExtractionContext(
        session_id=session_id,
        transcript_history=[*history, {"role": "user", "content": user_message.strip()}],
        current_profile=UserProfile(**profile_dict) if profile_dict else None,
        interview_topics=tuple(_FOLLOWUPS),
    )
    try:
        result = await asyncio.wait_for(ProfileExtractorEngine().extract(ctx), timeout=30.0)
    except Exception as exc:
        logger.warning("Interview extraction failed request_id=%s reason=%s", request_id, type(exc).__name__)
        return

    signals = result.interview_signals
    topics = dict(session_data.get("interviewTopics", {}))
    for field, outcome in (("answered_topics", "answered"), ("declined_topics", "declined")):
        for topic in signals.get(field) or ():
            if topic in _FOLLOWUPS:
                topics[topic] = outcome
    session_data["interviewTopics"] = topics
    session_data["interviewSignals"] = signals
    if signals.get("answer_kind") not in {"declined", "question", "filler"}:
        session_data["userProfile"] = result.extracted_profile.model_dump(mode="json")


async def _process_interview_turn(
    session_id: str,
    history: list[dict[str, str]],
    user_message: str,
    session_data: dict[str, Any],
    *,
    turn_id: str | None = None,
    focused_reply: bool = False,
    request_id: str | None = None,
) -> str:
    await _update_interview_profile(session_id, history, user_message, session_data, request_id)
    updated_history = history.copy()
    completeness, _ = _interview_progress(session_data)
    explain_gap = _asks_what_is_missing(user_message)
    if focused_reply or explain_gap:
        agent_message = (
            _COMPLETION_REPLY if completeness >= INTERVIEW_COMPLETION_THRESHOLD
            else _build_deepening_followup(
                session_data, history, explain_gap=explain_gap, prioritize_scored=focused_reply,
            )
        )
        updated_history.extend([
            {"role": "user", "content": user_message.strip()},
            {"role": "assistant", "content": agent_message},
        ])
    else:
        agent_message = await asyncio.wait_for(
            _generate_interview_reply(updated_history, user_message, _interview_notes(session_data)),
            timeout=30.0,
        )
        agent_message = _finish_interview_reply(agent_message, session_data, updated_history)
        updated_history[-1]["content"] = agent_message

    if turn_id:
        updated_history[-2]["id"] = f"user_{turn_id}"
        updated_history[-1]["id"] = f"assistant_{turn_id}"
        session_data.setdefault("interviewReplies", {})[turn_id] = {
            "fingerprint": hashlib.sha256(user_message.strip().encode()).hexdigest(),
            "reply": agent_message,
        }
    session_data["transcript"] = _build_interview_transcript(updated_history)
    _save_session(session_id, session_data)
    history[:] = updated_history
    return agent_message


def _get_interview_history(session_id: str, session_data: dict[str, Any]) -> list[dict[str, str]]:
    if session_id in _INTERVIEW_HISTORIES:
        return _INTERVIEW_HISTORIES[session_id]
    profile_dict = session_data.get("userProfile")
    return _initialize_interview_session(
        session_id,
        user_name="User",
        existing_profile=UserProfile(**profile_dict) if profile_dict else None,
        transcript=session_data.get("transcript"),
    )


# ---------------------------------------------------------------------------
# Router setup
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/interview", tags=["onboarding"])


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/start", response_model=dict[str, Any])
async def start_interview(request: InterviewStartRequest) -> dict[str, Any]:
    """
    Initialize interview session.
    
    Creates in-memory conversation session and initializes session.json
    if it doesn't exist.
    """
    session_path = _get_session_path(request.session_id)
    
    # Load or create session document
    if session_path.exists():
        session_data = _load_session(request.session_id)
        existing_profile = UserProfile(**session_data.get("userProfile", {})) if session_data.get("userProfile") else None
    else:
        # Create new session
        session_data = {
            "id": request.session_id,
            "status": "onboarding",
            "transcript": [],
            "userProfile": None,
            "currentSelf": None,
            "createdAt": time.time(),
            "updatedAt": time.time(),
        }
        existing_profile = None
    
    # Initialize interview session in memory
    interview_history = _initialize_interview_session(
        session_id=request.session_id,
        user_name=request.user_name,
        existing_profile=existing_profile,
        transcript=session_data.get("transcript"),
    )
    
    session_data["transcript"] = _build_interview_transcript(interview_history)
    _save_session(request.session_id, session_data)
    
    # Return greeting
    greeting = interview_history[-1]["content"] if interview_history else "Hello!"
    
    completeness, fields = interview_profile_progress(existing_profile)
    return {
        "session_id": request.session_id,
        "agent_message": greeting,
        "profile_completeness": completeness,
        "extracted_fields": fields,
        "is_ready_for_generation": completeness >= INTERVIEW_COMPLETION_THRESHOLD,
    }


@router.post("/reply", response_model=InterviewReplyResponse)
async def interview_reply(request: InterviewReplyRequest, http: Request) -> InterviewReplyResponse:
    """Update progress and persist each accepted turn once, including a retried response."""
    session_id = request.session_id
    lock = _INTERVIEW_LOCKS.setdefault(session_id, asyncio.Lock())
    async with lock:
        session_data = _load_session(session_id)
        saved = session_data.get("interviewReplies", {}).get(request.turn_id)
        if saved:
            fingerprint = hashlib.sha256(request.user_message.strip().encode()).hexdigest()
            if saved["fingerprint"] != fingerprint:
                raise HTTPException(409, "This message ID already belongs to a different answer.")
            agent_message = saved["reply"]
        else:
            history = _get_interview_history(session_id, session_data)
            try:
                agent_message = await _process_interview_turn(
                    session_id, history, request.user_message, session_data,
                    turn_id=request.turn_id,
                    focused_reply=getattr(http.state, "focused_interview_reply", False),
                    request_id=getattr(http.state, "request_id", None),
                )
            except TimeoutError as exc:
                raise HTTPException(504, "The interviewer took too long. Retry this message.") from exc
            except Exception as exc:
                logger.warning(
                    "Interview reply failed request_id=%s reason=%s",
                    getattr(http.state, "request_id", None), type(exc).__name__,
                )
                raise HTTPException(502, "The interviewer could not answer. Retry this message.") from exc

        completeness, fields = _interview_progress(session_data)
        return InterviewReplyResponse(
            session_id=session_id,
            agent_message=agent_message,
            profile_completeness=completeness,
            extracted_fields=fields,
            is_ready_for_generation=completeness >= INTERVIEW_COMPLETION_THRESHOLD,
        )


@router.post("/reply-stream")
async def interview_reply_stream(request: InterviewReplyRequest) -> StreamingResponse:
    """
    Process user message with STREAMING response (Server-Sent Events).
    
    Below 50%, profile extraction runs before drafting the follow-up.
    At 50% or above, replies stream while extraction runs in parallel.
    
    Request:
        InterviewReplyRequest with session_id and user_message
    
    Response (Server-Sent Events):
        Streams JSON objects with types:
        - "chunk": Agent response text chunk
        - "extraction": Profile extraction results
        - "error": Error message
        - "done": Stream complete
    
    Example client code:
    ```javascript
    const response = await fetch('/interview/reply-stream', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({session_id, user_message})
    });
    
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    
    while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        
        const text = decoder.decode(value, {stream: true});
        const lines = text.split('\\n');
        
        for (const line of lines) {
            if (line.startsWith('data: ')) {
                const json = JSON.parse(line.slice(6));
                if (json.type === 'chunk') {
                    // Append to display
                    display.append(json.data);
                } else if (json.type === 'extraction') {
                    // Update profile bar
                    updateProfile(json.data);
                }
            }
        }
    }
    ```
    """
    session_data = _load_session(request.session_id)
    interview_history = _get_interview_history(request.session_id, session_data)

    # Return streaming response with agent message and background extraction
    return StreamingResponse(
        _stream_response_with_extraction_v2(
            session_id=request.session_id,
            interview_history=interview_history,
            session_data=session_data,
            user_message=request.user_message,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


async def create_interview_live_transcription_token(
    request: InterviewLiveTranscriptionRequest, http: Request,
) -> JSONResponse:
    """Issue a single-use browser token without exposing the ElevenLabs API key."""
    if os.getenv("RAILWAY_ENVIRONMENT_ID") and getattr(http.state, "recruiter_session", None) != request.session_id:
        raise HTTPException(403, "Start a session from the Tomorrow You homepage.")
    _require_voice_enabled()
    _load_session(request.session_id)
    try:
        token = await asyncio.wait_for(
            asyncio.to_thread(ElevenLabsInterviewVoiceService().create_realtime_token), timeout=3.0,
        )
    except (ElevenLabsVoiceError, TimeoutError) as exc:
        logger.warning(
            "Live transcription token unavailable request_id=%s reason=%s",
            getattr(http.state, "request_id", None), type(exc).__name__,
        )
        raise HTTPException(503, "Live transcription is unavailable.") from exc
    return JSONResponse({"token": token}, headers={"Cache-Control": "no-store"})


@router.post("/transcribe", response_model=InterviewTranscribeResponse)
async def interview_transcribe(
    request: InterviewTranscribeRequest | InterviewLiveTranscriptionRequest, http: Request,
) -> InterviewTranscribeResponse | JSONResponse:
    """Start live transcription or transcribe one saved recording."""
    if isinstance(request, InterviewLiveTranscriptionRequest):
        return await create_interview_live_transcription_token(request, http)

    _require_voice_enabled()
    runtime_voice = get_runtime_config().interview_voice

    mime_type = _validate_audio_mime(request.mime_type)
    audio_bytes = _decode_audio_base64(request.audio_base64)

    if len(audio_bytes) > runtime_voice.stt_max_audio_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"Audio payload too large ({len(audio_bytes)} bytes). "
                f"Limit is {runtime_voice.stt_max_audio_bytes} bytes."
            ),
        )

    voice_service = ElevenLabsInterviewVoiceService()
    try:
        transcript = await asyncio.wait_for(
            asyncio.to_thread(
                voice_service.transcribe_bytes, audio_bytes, mime_type, request.language_code,
            ),
            timeout=30.0,
        )
    except TimeoutError as exc:
        raise HTTPException(504, "Transcription took too long. Retry or type your answer.") from exc
    except ElevenLabsVoiceError as exc:
        raise HTTPException(502, "The voice service could not transcribe this clip.") from exc

    return InterviewTranscribeResponse(
        session_id=request.session_id,
        transcript_text=transcript,
    )


@router.post("/tts")
async def interview_tts(request: InterviewTtsRequest) -> StreamingResponse:
    """
    Synthesize one interview agent reply to speech and stream MP3 audio bytes.
    """
    _require_voice_enabled()

    text = request.text.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="text must not be empty.",
        )

    voice_service = ElevenLabsInterviewVoiceService()
    try:
        chunk_stream = voice_service.synthesize_stream(text=text, voice_id=request.voice_id)
        first_chunk = await asyncio.wait_for(asyncio.to_thread(next, chunk_stream, b""), timeout=30.0)
    except TimeoutError as exc:
        raise HTTPException(504, "The spoken reply took too long.") from exc
    except ElevenLabsVoiceError as exc:
        raise HTTPException(502, "The voice service could not prepare a spoken reply.") from exc
    if not first_chunk:
        raise HTTPException(502, "The voice service returned no audio.")

    def _audio_stream() -> Iterator[bytes]:
        yield first_chunk
        try:
            for chunk in chunk_stream:
                if chunk:
                    yield chunk
        except ElevenLabsVoiceError:
            # Stream is best effort once started; terminate silently on upstream failures.
            return

    return StreamingResponse(
        _audio_stream(),
        media_type=voice_service.tts_media_type(),
        headers={"Cache-Control": "no-store"},
    )


async def _stream_response_with_extraction_v2(
    session_id: str,
    interview_history: list[dict[str, str]],
    session_data: dict[str, Any],
    user_message: str,
) -> AsyncGenerator[str, None]:
    """
    Send the interview reply in chunks, followed by the updated progress.
    
    Sends:
    - {"type": "chunk", "data": "text chunk"} for agent message chunks
    - {"type": "extraction", "data": {...}} for extraction results
    """
    profile_dict = session_data.get("userProfile")
    profile = UserProfile(**profile_dict) if profile_dict else None
    completeness_before, _ = interview_profile_progress(profile)

    if completeness_before >= INTERVIEW_COMPLETION_THRESHOLD:
        interview_notes = _interview_notes(session_data)
        extraction_task = asyncio.create_task(
            _update_interview_profile(session_id, interview_history.copy(), user_message, session_data)
        )
        try:
            async for chunk in _stream_interview_reply_with_chat_api(
                interview_history, user_message, interview_notes
            ):
                yield f"data: {json.dumps({'type': 'chunk', 'data': chunk})}\n\n"
            await extraction_task
            session_data["transcript"] = _build_interview_transcript(interview_history)
            _save_session(session_id, session_data)
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'data': str(exc)})}\n\n"
            return
        finally:
            if not extraction_task.done():
                extraction_task.cancel()
                await asyncio.gather(extraction_task, return_exceptions=True)
    else:
        try:
            agent_message = await _process_interview_turn(
                session_id, interview_history, user_message, session_data
            )
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'data': str(exc)})}\n\n"
            return

        chunk_size = 24
        for i in range(0, len(agent_message), chunk_size):
            chunk = agent_message[i:i + chunk_size]
            yield f"data: {json.dumps({'type': 'chunk', 'data': chunk})}\n\n"

    profile_dict = session_data.get("userProfile")
    profile = UserProfile(**profile_dict) if profile_dict else None
    completeness, fields = interview_profile_progress(profile)
    extraction = {"profile_completeness": completeness, "extracted_fields": fields}
    yield f"data: {json.dumps({'type': 'extraction', 'data': extraction})}\n\n"
    yield 'data: {"type": "done"}\n\n'


@router.get("/status", response_model=InterviewStatusResponse)
async def interview_status(session_id: str) -> InterviewStatusResponse:
    """Get progress and saved interview messages so an existing session can resume."""
    session_data = _load_session(session_id)
    completeness, fields = _interview_progress(session_data)
    profile = session_data.get("userProfile")
    messages = [
        InterviewTranscriptMessage(
            id=turn.get("id") or f"te_{i:03d}", role=turn["role"], content=turn["content"]
        )
        for i, turn in enumerate(session_data.get("transcript") or [])
        if turn.get("phase", "interview") == "interview"
        and turn.get("role") in {"user", "assistant"}
        and isinstance(turn.get("content"), str)
    ]
    return InterviewStatusResponse(
        session_id=session_id,
        profile_completeness=completeness,
        extracted_fields=fields,
        current_dilemma=UserProfile(**profile).current_dilemma if profile else None,
        is_ready_for_generation=completeness >= INTERVIEW_COMPLETION_THRESHOLD,
        messages=messages,
    )


@router.post("/complete", response_model=InterviewCompleteResponse)
async def complete_interview(request: InterviewCompleteRequest) -> InterviewCompleteResponse:
    """
    Complete interview and generate CurrentSelf.
    
    Confirms dilemma (or uses extracted), generates CurrentSelf,
    then triggers future-self generation readiness.
    """
    session_data = _load_session(request.session_id)
    
    profile_dict = session_data.get("userProfile", {})
    if not profile_dict:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user profile found. Complete interview first."
        )
    
    profile = UserProfile(**profile_dict)

    if saved_self := session_data.get("currentSelf"):
        return InterviewCompleteResponse(
            session_id=request.session_id,
            user_profile=profile,
            current_self=SelfCard.model_validate(saved_self),
            ready_for_future_generation=True,
            message="Onboarding complete! Ready to explore your future selves.",
        )

    completeness, _ = interview_profile_progress(profile)
    if completeness < INTERVIEW_COMPLETION_THRESHOLD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Profile completeness is below 50%. Continue onboarding with at least one "
                "more high-value answer before completing."
            ),
        )
    
    # Confirm or override dilemma
    if request.user_confirmed_dilemma:
        profile.current_dilemma = request.user_confirmed_dilemma
    
    # Generate CurrentSelf
    current_self_gen = CurrentSelfAutoGeneratorEngine()
    gen_ctx = CurrentSelfGenerationContext(
        session_id=request.session_id,
        user_profile=profile,
    )
    
    try:
        gen_result = await current_self_gen.generate(gen_ctx)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"CurrentSelf generation error: {str(exc)}"
        )
    
    # Generate avatar for currentSelf
    avatar_gen = AvatarGenerator()
    updated_selves = await avatar_gen.generate_all([gen_result.current_self], request.session_id)
    
    # Use the updated self with avatar URL
    if updated_selves:
        gen_result.current_self = updated_selves[0]
    
    # Save to session
    session_data["userProfile"] = profile.model_dump(mode="json")
    session_data["currentSelf"] = gen_result.current_self.model_dump(mode="json")
    session_data["status"] = "ready_for_future_self_generation"
    
    # Initialize memory tree structure with root node
    _initialize_memory_tree(request.session_id, gen_result.current_self)
    
    _save_session(request.session_id, session_data)
    
    # Clear interview session from cache
    if request.session_id in _INTERVIEW_HISTORIES:
        del _INTERVIEW_HISTORIES[request.session_id]
    
    return InterviewCompleteResponse(
        session_id=request.session_id,
        user_profile=profile,
        current_self=gen_result.current_self,
        ready_for_future_generation=True,
        message="Onboarding complete! Ready to explore your future selves.",
    )
