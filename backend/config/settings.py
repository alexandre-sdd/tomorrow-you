from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings

from .runtime import get_runtime_config

_runtime = get_runtime_config()
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _resolve_storage_path(path_value: str) -> str:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return str(path.resolve())
    if os.getenv("VERCEL"):
        return str((Path("/tmp") / path).resolve())
    return str((_PROJECT_ROOT / path).resolve())


class Settings(BaseSettings):
    # ------------------------------------------------------------------
    # Text generation
    # ------------------------------------------------------------------
    text_generation_provider: Literal["mistral", "openai"] = "mistral"
    openai_api_key: str = ""
    openai_model: str = "gpt-5.4-mini"
    openai_persona_model: str = "gpt-5.4"
    mistral_api_key: str = ""
    mistral_model: str = _runtime.app.mistral_model

    # Mistral Agent IDs — one per agent created on la Plateforme
    # Create agents at https://console.mistral.ai/agents
    # Paste system prompts from prompts/<agent_name>.md into agent builder
    mistral_agent_id_future_self: str = ""  # e.g. ag:xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
    mistral_agent_id_interview: str = ""  # Optional: for interview agent (can use base model)
    mistral_agent_id_profile_extraction: str = ""  # For incremental profile extraction
    mistral_agent_id_current_self_generation: str = ""  # For CurrentSelf auto-generation

    # ------------------------------------------------------------------
    # ElevenLabs
    # ------------------------------------------------------------------
    elevenlabs_api_key: str
    # Neutral fallback voice used by the interview agent and as last-resort
    elevenlabs_default_voice_id: str
    # Optional gendered defaults for conversation TTS when persona voice_id is unset/placeholder.
    elevenlabs_chat_default_male_voice_id: str = ""
    elevenlabs_chat_default_female_voice_id: str = ""

    # Voice pool — JSON string in .env mapping mood → ElevenLabs voice ID.
    # Example .env value:
    # ELEVENLABS_VOICE_POOL_JSON={"elevated":"21m00Tcm4TlvDq8ikWAM","warm":"AZnzlk1XvdvUeBnXmlld","sharp":"EXAVITQu4vr4xnSDxMaL","grounded":"ErXwobaYiN019PkySvjV","calm":"MF3mGyEYCl7XYWbV9V6O","intense":"VR6AewLTigWG4xSOukaG","ethereal":"pNInz6obpgDQGcFmaJgB"}
    elevenlabs_voice_pool_json: str = Field(default="{}")

    @property
    def elevenlabs_voice_pool(self) -> dict[str, str]:
        """Returns mood → voice_id mapping parsed from the JSON env var."""
        return json.loads(self.elevenlabs_voice_pool_json)

    # ------------------------------------------------------------------
    # Avatar generation
    # ------------------------------------------------------------------
    enable_generated_avatars: bool = False
    avatar_provider: str = _runtime.app.avatar_provider  # "mistral" | "gemini"
    gemini_api_key: str | None = None
    # Mistral model used for the image generation agent
    mistral_image_model: str = "mistral-medium-2505"

    # ------------------------------------------------------------------
    # Server
    # ------------------------------------------------------------------
    host: str = _runtime.server.host
    port: int = _runtime.server.port
    cors_origins: list[str] = Field(default_factory=lambda: list(_runtime.server.cors_origins))

    # ------------------------------------------------------------------
    # Storage
    # ------------------------------------------------------------------
    storage_path: str = _runtime.storage.path

    @property
    def storage_root(self) -> str:
        """Backward-compatible alias used by onboarding/session code."""
        return self.storage_path

    @storage_root.setter
    def storage_root(self, value: str) -> None:
        self.storage_path = _resolve_storage_path(value)

    def model_post_init(self, __context: object) -> None:
        self.storage_path = _resolve_storage_path(self.storage_path)

    @model_validator(mode="after")
    def validate_provider_configuration(self) -> Settings:
        if self.text_generation_provider == "openai":
            if not self.openai_api_key.strip():
                raise ValueError("OPENAI_API_KEY is required for OpenAI text generation")
        elif not self.mistral_api_key.strip() or not self.mistral_agent_id_future_self.strip():
            raise ValueError(
                "MISTRAL_API_KEY and MISTRAL_AGENT_ID_FUTURE_SELF are required for Mistral text generation"
            )
        if self.enable_generated_avatars and not self.mistral_api_key.strip():
            raise ValueError("MISTRAL_API_KEY is required for generated avatars")
        return self

    model_config = {
        "env_file": str(_PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
        "hide_input_in_errors": True,
    }


# Singleton — imported by engines and routers via get_settings()
_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
