from fastapi import APIRouter, Cookie, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import logging

from app.database import get_db
from app.models import Session as SessionModel, Vehicle
from app.services.ai_agent import process_chat
from app.services import opencode_client

import os
import uuid

logger = logging.getLogger(__name__)

router = APIRouter()

_templates_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
templates = Jinja2Templates(directory=_templates_dir)
from app.config import settings as _settings
templates.env.globals["base_path"] = _settings.APP_BASE_PATH


@router.post("/api/simulation/start")
async def start_simulation(
    request: Request,
    response: Response,
    theme: str = Form(...),
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> Response:
    """Initialize a simulation based on a theme and trigger AI recommendation."""
    sess: SessionModel | None = None
    new_session_id: str | None = None

    if session_id:
        try:
            uuid.UUID(session_id)
            sess = await db.get(SessionModel, session_id)
        except Exception:
            sess = None

    if not sess:
        new_session_id = str(uuid.uuid4())
        sess = SessionModel(
            session_id=new_session_id,
            profile={},
            conversation_history=[],
        )
        db.add(sess)
        await db.flush()

    # 1. Set the theme in profile
    profile = dict(sess.profile or {})
    if theme == "outdoor":
        profile["use_case"] = "キャンプ"
        profile["priority"] = "荷室"
        reasoning = "アウトドア・キャンプ向けに、荷室の広さと走破性を重視した3台をご提案します。"
    elif theme == "urban":
        profile["use_case"] = "通勤"
        profile["priority"] = "燃費"
        reasoning = "都市部での街乗り・通勤向けに、燃費と取り回しの良い3台をご提案します。"
    elif theme == "eco":
        profile["use_case"] = "通勤"
        profile["priority"] = "燃費"
        reasoning = "エコドライブ・環境重視の方向けに、燃費性能に優れた3台をご提案します。"
    else:
        reasoning = "ご希望に合わせたおすすめの3台をご提案します。"
    sess.profile = profile

    # 2. AI-powered vehicle recommendation
    result = await db.execute(select(Vehicle))
    vehicles = list(result.scalars().all())

    if not vehicles:
        return HTMLResponse("<p>車両データが見つかりません</p>", status_code=404)

    # Budget filter
    budget_max = profile.get("budget_max")
    if budget_max is not None:
        budget_yen = budget_max * 10000
        filtered = [v for v in vehicles if v.price <= budget_yen]
        if filtered:
            vehicles = filtered

    # Build vehicle list for AI
    vehicle_list_text = "\n".join(
        f"ID:{v.id} | {v.make} {v.model} ({v.year}) | 価格:{v.price}円 | "
        f"タイプ:{v.body_type} | 駆動:{v.drive_type} | "
        f"荷室:{v.cargo_volume}L | 燃費:{v.fuel_efficiency}km/L | "
        f"タグ:{','.join(v.tags or [])} | {v.ai_description}"
        for v in vehicles
    )

    # Build prompt for AI
    analysis_prompt = f"""あなたは自動車アドバイザーです。以下の車両リストから、ユーザーのプロフィールに最も合致する3台を選んでください。

ユーザープロフィール:
- 用途: {profile.get('use_case', '未設定')}
- 重視する点: {profile.get('priority', '未設定')}
- 予算上限: {budget_max or '未設定'}万円
- 推薦の理由: {reasoning}

車両リスト:
{vehicle_list_text}

指示:
1. プロフィールに基づいて最適な3台を選んでください
2. 各車両について、なぜ選んだかの理由を日本語で簡潔に説明してください
3. 以下のJSON形式で出力してください:
{{"recommendations": [{{"vehicle_id": "ID", "reason": "選んだ理由"}}, ...], "summary": "全体の総評"}}

JSONのみを出力してください。"""

    try:
        ai_response = await opencode_client.call(analysis_prompt)
        ai_text = ai_response.get("text", "")

        import re
        json_match = re.search(r'\{.*\}', ai_text, re.DOTALL)
        if json_match:
            ai_data = json.loads(json_match.group())
            recommendations = ai_data.get("recommendations", [])
        else:
            ai_data = json.loads(ai_text.strip())
            recommendations = ai_data.get("recommendations", [])

    except Exception as exc:
        logger.error("AI recommendation error in simulation: %s", exc)
        recommendations = [{"vehicle_id": str(v.id), "reason": "デフォルト推薦"} for v in vehicles[:3]]

    # Validate and build vehicle list
    vehicle_map = {str(v.id): v for v in vehicles}
    selected_vehicles = []
    for rec in recommendations[:3]:
        vid = rec.get("vehicle_id", "")
        if vid in vehicle_map:
            selected_vehicles.append((vehicle_map[vid], rec.get("reason", "")))

    if not selected_vehicles:
        selected_vehicles = [(vehicles[0], "デフォルト推薦"), (vehicles[1], "デフォルト推薦"), (vehicles[2], "デフォルト推薦")]

    vehicles = [v for v, _ in selected_vehicles]
    vehicle_ids = [str(v.id) for v in vehicles]

    profile["recommended_vehicle_ids"] = vehicle_ids
    profile["recommendation_reasoning"] = reasoning
    sess.profile = profile

    # Add a user-facing message to conversation history
    history = list(sess.conversation_history or [])
    history.append({"role": "user", "content": f"「{theme}」カテゴリーに興味があります。"})
    history.append({"role": "assistant", "content": reasoning})
    sess.conversation_history = history

    await db.commit()

    resp = templates.TemplateResponse(
        "partials/vehicle_cards.html",
        {
            "request": request,
            "vehicles": vehicles,
            "reasoning": reasoning,
        },
    )
    if new_session_id:
        resp.set_cookie(
            key="session_id",
            value=new_session_id,
            httponly=True,
            samesite="lax",
            path="/",
            max_age=60 * 60 * 24 * 30,
        )
    return resp


@router.post("/api/simulate")
async def simulate(
    request: Request,
    vehicle_id: str = Form(...),
    down_payment: int = Form(default=0),
    trade_in_value: int = Form(default=0),
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> Response:
    """Calculate loan simulation and return HTML partial."""
    try:
        uuid.UUID(vehicle_id)
    except (ValueError, TypeError):
        return HTMLResponse("<p class='text-error'>無効な車両IDです</p>", status_code=400)

    vehicle = await db.get(Vehicle, vehicle_id)
    if vehicle is None:
        return HTMLResponse("<p class='text-error'>車両が見つかりません</p>", status_code=404)

    effective_price = vehicle.price - trade_in_value * 10000 - down_payment * 10000
    effective_price = max(effective_price, 0)

    r = 0.03 / 12  # monthly interest rate 3% annual
    n = 60  # 5 years

    if effective_price > 0 and r > 0:
        monthly = effective_price * r * (1 + r) ** n / ((1 + r) ** n - 1)
    else:
        monthly = 0

    simulation = {
        "vehicle_id": str(vehicle.id),
        "vehicle_name": f"{vehicle.make} {vehicle.model}",
        "vehicle_price": vehicle.price,
        "down_payment": down_payment,
        "trade_in_value": trade_in_value,
        "effective_price": effective_price,
        "monthly_payment": round(monthly),
        "months": n,
    }

    # Persist in session profile
    if session_id:
        try:
            uuid.UUID(session_id)
            sess = await db.get(SessionModel, session_id)
            if sess:
                profile = dict(sess.profile or {})
                profile["simulation"] = simulation
                sess.profile = profile
                await db.commit()
        except Exception:
            pass

    return templates.TemplateResponse(
        "partials/simulation.html",
        {"request": request, "simulation": simulation},
    )

