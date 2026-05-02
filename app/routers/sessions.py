from __future__ import annotations

import uuid

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Session as SessionModel

router = APIRouter()


@router.get("/api/session/init")
async def init_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> JSONResponse:
    """Create a new session or validate existing one."""
    existing: SessionModel | None = None

    if session_id:
        try:
            uuid.UUID(session_id)  # validate format
            existing = await db.get(SessionModel, session_id)
        except (ValueError, Exception):
            existing = None

    if existing is not None:
        return JSONResponse(
            content={"session_id": str(existing.session_id), "new": False}
        )

    # Create new session
    new_session = SessionModel(
        session_id=str(uuid.uuid4()),
        profile={},
        conversation_history=[],
    )
    db.add(new_session)
    await db.flush()

    resp = JSONResponse(
        content={"session_id": str(new_session.session_id), "new": True}
    )
    resp.set_cookie(
        key="session_id",
        value=str(new_session.session_id),
        httponly=True,
        samesite="lax",
        path="/",
        max_age=60 * 60 * 24 * 30,  # 30 days
    )
    return resp


@router.get("/")
async def index(
    request: Request,
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> Response:
    """Render main page, creating a new session inline if none exists."""
    import os
    from fastapi.templating import Jinja2Templates
    from app.config import settings

    templates_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
    tmpl = Jinja2Templates(directory=templates_dir)
    tmpl.env.globals["base_path"] = settings.APP_BASE_PATH

    existing: SessionModel | None = None
    if session_id:
        try:
            uuid.UUID(session_id)
            existing = await db.get(SessionModel, session_id)
        except (ValueError, Exception):
            existing = None

    new_cookie: str | None = None
    if existing is None:
        existing = SessionModel(
            session_id=str(uuid.uuid4()),
            profile={},
            conversation_history=[],
        )
        db.add(existing)
        await db.flush()
        new_cookie = existing.session_id

    response = tmpl.TemplateResponse(
        "index.html",
        {"request": request, "session_id": existing.session_id},
    )
    if new_cookie:
        response.set_cookie(
            key="session_id",
            value=new_cookie,
            httponly=True,
            samesite="lax",
            path="/",
            max_age=60 * 60 * 24 * 30,
        )
    return response
