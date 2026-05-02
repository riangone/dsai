from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Cookie, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Session as SessionModel
from app.services import ai_agent

import os

logger = logging.getLogger(__name__)

router = APIRouter()

_templates_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
templates = Jinja2Templates(directory=_templates_dir)
from app.config import settings as _settings
templates.env.globals["base_path"] = _settings.APP_BASE_PATH


async def _get_session(session_id: str | None, db: AsyncSession) -> SessionModel | None:
    if not session_id:
        return None
    try:
        uuid.UUID(session_id)  # validate format
    except ValueError:
        return None
    return await db.get(SessionModel, session_id)


@router.post("/api/chat")
async def chat(
    request: Request,
    message: str = Form(...),
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> Response:
    """Process a chat message and return HTML fragment."""
    session_data = await _get_session(session_id, db)

    if session_data is None:
        # Auto-create session if cookie is missing
        new_session = SessionModel(
            session_id=str(uuid.uuid4()),
            profile={},
            conversation_history=[],
        )
        db.add(new_session)
        await db.flush()
        session_data = new_session

    try:
        final_text, canvas_update_needed = await ai_agent.process_chat(
            session_data=session_data,
            message=message,
            db=db,
        )
    except Exception as exc:
        logger.error("Chat processing error: %s", exc, exc_info=True)
        final_text = "申し訳ありません。エラーが発生しました。もう一度お試しください。"
        canvas_update_needed = False

    # Render both the user bubble and the AI response bubble
    html = templates.TemplateResponse(
        "partials/chat_message.html",
        {
            "request": request,
            "user_message": message,
            "ai_message": final_text,
        },
    )

    response = HTMLResponse(content=html.body, status_code=200)

    if canvas_update_needed:
        response.headers["HX-Trigger"] = "refreshCanvas"

    # Ensure session cookie is present
    if session_id is None:
        response.set_cookie(
            key="session_id",
            value=str(session_data.session_id),
            httponly=True,
            samesite="lax",
            path="/",
            max_age=60 * 60 * 24 * 30,
        )

    return response
