from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from backend.config.settings import get_settings
from backend.recruiter_access import RecruiterAccess
from backend.routers.conversation import router as conversation_router
from backend.routers.future_self import router as future_self_router
from backend.routers.onboarding import router as onboarding_router
from backend.routers.pipeline import router as pipeline_router

settings = get_settings()

app = FastAPI(
    title="Tomorrow You API",
    description="Future self persona generation and conversation backend.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(RecruiterAccess, storage_path=settings.storage_path)

app.include_router(onboarding_router)
app.include_router(future_self_router)
app.include_router(conversation_router)
app.include_router(pipeline_router)

# Serve generated avatar images as static files.
# URL pattern: /avatars/{session_id}/avatars/{self_id}.png
avatar_storage_dir = Path(settings.storage_root)
avatar_storage_dir.mkdir(parents=True, exist_ok=True)
if settings.enable_generated_avatars:
    @app.get("/avatars/{session_id}/avatars/{filename}", include_in_schema=False)
    async def avatar(session_id: str, filename: str) -> FileResponse:
        path = (avatar_storage_dir / session_id / "avatars" / filename).resolve()
        if (
            not path.is_relative_to(avatar_storage_dir.resolve())
            or path.parent.name != "avatars"
            or path.suffix != ".png"
            or not path.is_file()
        ):
            raise HTTPException(status_code=404, detail="Avatar not found")
        return FileResponse(path, media_type="image/png")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
