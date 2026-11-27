"""Vercel serverless entry — ASGI FastAPI app."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# GEO QA isolation: Preview without a database connection uses disposable local SQLite.
# Production remains configured to use its existing DATABASE_URL and session secret.
if (
    os.environ.get("VERCEL_ENV") == "preview"
    and not os.environ.get("DATABASE_URL")
    and not os.environ.get("CYPLUS_DATABASE_URL")
    and not os.environ.get("CYPLUS_DATABASE")
):
    import secrets
    os.environ["CYPLUS_DATABASE"] = "/tmp/chungyang-geo-preview.db"
    os.environ["CYPLUS_SESSION_SECRET"] = secrets.token_hex(32)
    os.environ["CYPLUS_GEO_PREVIEW_READONLY"] = "1"

from app.main import app  # noqa: E402

if os.environ.get("CYPLUS_GEO_PREVIEW_READONLY") == "1":
    from fastapi.responses import PlainTextResponse

    @app.middleware("http")
    async def geo_preview_read_only(request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return PlainTextResponse(
                "Preview uses an ephemeral database. All writes are disabled.",
                status_code=405,
                headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
            )
        response = await call_next(request)
        response.headers["X-GEO-Preview-Mode"] = "isolated-read-only"
        response.headers["X-Robots-Tag"] = "noindex"
        return response

