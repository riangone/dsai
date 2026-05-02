from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Cookie, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Appointment, Session as SessionModel, Store, Vehicle

import os

router = APIRouter()

_templates_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
templates = Jinja2Templates(directory=_templates_dir)
from app.config import settings as _settings
templates.env.globals["base_path"] = _settings.APP_BASE_PATH


@router.post("/api/appointment")
async def create_appointment(
    request: Request,
    response: Response,
    vehicle_id: str = Form(...),
    store_id: int = Form(...),
    preferred_date: str = Form(...),
    name: str = Form(...),
    phone: str = Form(...),
    db: AsyncSession = Depends(get_db),
    session_id: str | None = Cookie(default=None),
) -> Response:
    """Create an appointment and return confirmation HTML."""
    try:
        uuid.UUID(vehicle_id)  # validate format
    except (ValueError, TypeError):
        return HTMLResponse("<p class='text-error'>無効な車両IDです</p>", status_code=400)

    try:
        appt_date = date.fromisoformat(preferred_date)
    except (ValueError, TypeError):
        return HTMLResponse(
            "<p class='text-error'>日付の形式が正しくありません</p>", status_code=400
        )

    vehicle = await db.get(Vehicle, vehicle_id)
    if vehicle is None:
        return HTMLResponse("<p class='text-error'>車両が見つかりません</p>", status_code=404)

    store = await db.get(Store, store_id)
    store_name = store.name if store else f"店舗 {store_id}"

    # Resolve session
    sess: SessionModel | None = None
    new_session_id: str | None = None
    if session_id:
        try:
            uuid.UUID(session_id)  # validate format
            sess = await db.get(SessionModel, session_id)
        except Exception:
            pass

    if sess is None:
        new_session_id = str(uuid.uuid4())
        sess = SessionModel(session_id=new_session_id, profile={}, conversation_history=[])
        db.add(sess)
        await db.flush()

    context_summary = " | ".join(
        f"{m.get('role','')}: {str(m.get('content',''))[:80]}"
        for m in (sess.conversation_history or [])[-6:]
        if m.get("role") in ("user", "assistant")
    )

    appointment = Appointment(
        session_id=sess.session_id,
        name=name,
        phone=phone,
        store_id=store_id,
        preferred_date=appt_date,
        context_summary=context_summary,
    )
    db.add(appointment)
    await db.commit()

    resp = templates.TemplateResponse(
        "partials/appointment_form.html",
        {
            "request": request,
            "appointment": appointment,
            "vehicle": vehicle,
            "store_name": store_name,
            "confirmed": True,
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


@router.get("/api/appointment/form")
async def appointment_form(
    request: Request,
    vehicle_id: str,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Return the appointment booking form HTML."""
    try:
        uuid.UUID(vehicle_id)  # validate format
    except (ValueError, TypeError):
        return HTMLResponse("<p class='text-error'>無効な車両IDです</p>", status_code=400)

    vehicle = await db.get(Vehicle, vehicle_id)
    if vehicle is None:
        return HTMLResponse("<p class='text-error'>車両が見つかりません</p>", status_code=404)

    result = await db.execute(select(Store))
    stores = list(result.scalars().all())

    # Get today's date for the form
    from datetime import date
    now_date = date.today().isoformat()

    html = templates.TemplateResponse(
        "partials/appointment_form.html",
        {
            "request": request,
            "vehicle": vehicle,
            "stores": stores,
            "confirmed": False,
            "now_date": now_date,
        },
    )
    return HTMLResponse(content=html.body)


@router.get("/staff")
async def staff_view(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Simple staff view of all appointments."""
    result = await db.execute(
        select(Appointment).order_by(Appointment.created_at.desc())
    )
    appointments = list(result.scalars().all())

    # Eager-load related data
    enriched = []
    for appt in appointments:
        vehicle_id_str = (appt.context_summary or "")
        store = await db.get(Store, appt.store_id)
        enriched.append(
            {
                "id": str(appt.id),
                "name": appt.name,
                "phone": appt.phone,
                "preferred_date": appt.preferred_date.isoformat(),
                "store_name": store.name if store else f"店舗 {appt.store_id}",
                "context_summary": appt.context_summary,
                "created_at": appt.created_at.strftime("%Y-%m-%d %H:%M"),
            }
        )

    html_content = _render_staff_page(enriched)
    return HTMLResponse(content=html_content)


def _render_staff_page(appointments: list[dict]) -> str:
    rows = ""
    for a in appointments:
        rows += f"""
        <tr>
          <td class="px-4 py-2 text-sm">{a['name']}</td>
          <td class="px-4 py-2 text-sm">{a['phone']}</td>
          <td class="px-4 py-2 text-sm">{a['preferred_date']}</td>
          <td class="px-4 py-2 text-sm">{a['store_name']}</td>
          <td class="px-4 py-2 text-sm text-xs text-gray-500 max-w-xs truncate">{a['context_summary'][:100]}</td>
          <td class="px-4 py-2 text-sm text-gray-400">{a['created_at']}</td>
        </tr>
        """

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <title>CARiA スタッフビュー</title>
  <link href="https://cdn.jsdelivr.net/npm/daisyui@4.12.10/dist/full.min.css" rel="stylesheet">
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-base-200 min-h-screen p-8">
  <div class="max-w-6xl mx-auto">
    <h1 class="text-3xl font-bold mb-6">CARiA スタッフビュー — 試乗予約一覧</h1>
    <div class="badge badge-primary mb-4">全 {len(appointments)} 件</div>
    <div class="overflow-x-auto bg-base-100 rounded-xl shadow">
      <table class="table table-zebra w-full">
        <thead>
          <tr>
            <th>お名前</th>
            <th>電話番号</th>
            <th>希望日</th>
            <th>店舗</th>
            <th>会話サマリー</th>
            <th>予約日時</th>
          </tr>
        </thead>
        <tbody>
          {rows if rows else '<tr><td colspan="6" class="text-center py-8 text-gray-400">予約がありません</td></tr>'}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>"""
