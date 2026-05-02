from __future__ import annotations

import uuid

from fastapi import APIRouter, Cookie, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Session as SessionModel, Vehicle

import os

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


@router.get("/api/vehicles")
async def get_vehicles(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Return all vehicles as HTML cards."""
    result = await db.execute(select(Vehicle))
    vehicles = list(result.scalars().all())
    html = templates.TemplateResponse(
        "partials/vehicle_cards.html",
        {"request": request, "vehicles": vehicles},
    )
    return HTMLResponse(content=html.body)


@router.get("/api/render/canvas")
async def render_canvas(
    request: Request,
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> HTMLResponse:
    """Return canvas HTML based on session state."""
    session_data = await _get_session(session_id, db)

    if session_data is None:
        html = templates.TemplateResponse(
            "partials/welcome.html", {"request": request}
        )
        return HTMLResponse(content=html.body)

    profile = session_data.profile or {}

    # If simulation data is present, show simulation view
    if profile.get("simulation"):
        simulation = profile["simulation"]
        html = templates.TemplateResponse(
            "partials/simulation.html",
            {"request": request, "simulation": simulation},
        )
        return HTMLResponse(content=html.body)

    # If recommendations exist, show vehicle cards
    recommended_ids = profile.get("recommended_vehicle_ids", [])
    if recommended_ids:
        vehicles: list[Vehicle] = []
        for vid in recommended_ids:
            try:
                uuid.UUID(str(vid))
                v = await db.get(Vehicle, str(vid))
                if v:
                    vehicles.append(v)
            except (ValueError, TypeError):
                pass

        html = templates.TemplateResponse(
            "partials/vehicle_cards.html",
            {
                "request": request,
                "vehicles": vehicles,
                "reasoning": profile.get("recommendation_reasoning", ""),
            },
        )
        return HTMLResponse(content=html.body)

    # Default: show welcome
    html = templates.TemplateResponse("partials/welcome.html", {"request": request})
    return HTMLResponse(content=html.body)
