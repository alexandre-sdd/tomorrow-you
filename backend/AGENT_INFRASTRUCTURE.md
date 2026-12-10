# Agent Infrastructure

High-level map of backend components and provider boundaries.

## Runtime Layers
- **Routers**: HTTP/WebSocket entrypoints
- **Engines**: orchestration + generation + context logic
- **Storage**: session state, transcripts, memory nodes/branches
- **Providers**: Mistral (LLM), ElevenLabs (voice), optional Gemini (avatar)

## Request Paths
- Onboarding: interview routes → extraction/current-self generation → session update
- Exploration: pipeline start → future generation → memory tree update
- Branching: conversation + transcript insights → child future generation

## Integration Notes
- Provider calls are isolated in engine/client wrappers
- Router responses use shared schema conventions
- Tree/transcript writes are append-oriented and session-scoped

## Text provider and prompt map

FastAPI coordinates the workflow. ElevenLabs transcribes a recorded turn and
speaks the reply. The text provider conducts the interview and extracts profile
data. Completing the interview generates the current self, then the exploration
pipeline creates future selves. Follow-up conversations use the selected self
and its ancestor context. Branching extracts transcript insights before
generating children from that path.

| Stage | Mistral configuration in the original repository | OpenAI configuration | Prompt source |
| --- | --- | --- | --- |
| Interview replies | `mistral-small-latest` | `OPENAI_MODEL` defaults to `gpt-5.4-mini` | [Interview](../prompts/interview_agent.md) |
| Profile and interview signals | Studio profile extraction agent ID | `OPENAI_MODEL` | [Extraction system prompt](../prompts/profile_extraction.md) and [runtime input and schema](engines/profile_extractor.py) |
| Current self | Studio current-self agent ID | `OPENAI_PERSONA_MODEL` defaults to `gpt-5.4` | [Current-self prompt and schema](engines/current_self_auto_generator.py) |
| Root and child future selves | Studio future-self agent ID | `OPENAI_PERSONA_MODEL` | [Future-self system prompt](../prompts/future_self_generation.md) and [depth-aware input and schema](engines/future_self_generator.py) |
| Future-self replies | `mistral-large-latest` | `OPENAI_PERSONA_MODEL` | [Conversation prompt composer](engines/prompt_composer.py) |
| Branch transcript insights | `mistral-small-latest` | `OPENAI_MODEL` | [Branch memory extraction prompt](engines/conversation_memory.py) |

The repository stores Studio agent IDs but does not pin the Studio models.
Model choices are by task. Compare output quality and latency in a controlled
session when credentials are available. OpenAI's profile extraction returns
interview signals in the same request and uses them to guide the next turn.

See the [onboarding flow](ONBOARDING_SYSTEM.md) and
[branching behavior](../MULTI_LEVEL_BRANCHING.md) for entry points and state.
