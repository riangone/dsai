from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Vehicle

logger = logging.getLogger(__name__)


async def recommend(profile: dict[str, Any], db: AsyncSession) -> list[Vehicle]:
    """Score vehicles based on user profile and return top 3."""
    result = await db.execute(select(Vehicle))
    vehicles: list[Vehicle] = list(result.scalars().all())

    if not vehicles:
        return []

    use_case: str = profile.get("use_case", "") or ""
    priority: str = profile.get("priority", "") or ""
    budget_max: int | None = profile.get("budget_max")  # 万円

    # Filter by budget first
    if budget_max is not None:
        budget_yen = budget_max * 10000
        vehicles = [v for v in vehicles if v.price <= budget_yen]

    if not vehicles:
        # Relax budget filter if no vehicles found
        result = await db.execute(select(Vehicle))
        vehicles = list(result.scalars().all())

    scored: list[tuple[float, Vehicle]] = []

    for vehicle in vehicles:
        score: float = 0.0

        # --- use_case scoring ---
        if use_case in ("キャンプ", "アウトドア", "登山", "釣り"):
            if vehicle.drive_type == "4WD":
                score += 30
            if vehicle.cargo_volume > 400:
                score += 20
            if vehicle.cargo_volume > 550:
                score += 10
            if vehicle.body_type == "SUV":
                score += 10

        elif use_case in ("ファミリー", "家族", "子育て"):
            if vehicle.body_type == "ミニバン":
                score += 30
            if vehicle.cargo_volume > 500:
                score += 20
            if vehicle.cargo_volume > 700:
                score += 10
            if vehicle.body_type in ("SUV", "ミニバン"):
                score += 10

        elif use_case in ("通勤", "仕事", "毎日", "日常"):
            if vehicle.fuel_efficiency > 15:
                score += 20
            if vehicle.fuel_efficiency > 25:
                score += 15
            if vehicle.price < 3_000_000:
                score += 20
            if vehicle.body_type in ("コンパクト", "ハッチバック", "セダン"):
                score += 10

        elif use_case in ("長距離", "旅行", "ドライブ"):
            if vehicle.fuel_efficiency > 15:
                score += 20
            if vehicle.cargo_volume > 400:
                score += 15
            if vehicle.drive_type == "4WD":
                score += 10

        # --- priority scoring ---
        if priority in ("荷室", "積載", "広さ"):
            if vehicle.cargo_volume > 400:
                score += 20
            if vehicle.cargo_volume > 600:
                score += 20

        if priority in ("燃費", "エコ", "省エネ"):
            if vehicle.fuel_efficiency > 15:
                score += 20
            if vehicle.fuel_efficiency > 25:
                score += 20

        if priority in ("4WD", "AWD", "悪路"):
            if vehicle.drive_type == "4WD":
                score += 40

        if priority in ("価格", "安さ", "コスパ"):
            if vehicle.price < 2_500_000:
                score += 30
            elif vehicle.price < 3_500_000:
                score += 15

        if priority in ("安全", "安全性能"):
            # Toyota/Honda/Subaru known for safety tech — give a bonus
            if vehicle.make in ("Toyota", "Honda", "Subaru"):
                score += 20

        if priority in ("デザイン", "見た目", "スタイル"):
            if vehicle.make in ("Mazda",):
                score += 25

        # Small base score so non-matching vehicles still surface
        score += 1.0

        # Budget proximity bonus (closer to budget = slight preference)
        if budget_max is not None:
            budget_yen = budget_max * 10000
            if vehicle.price <= budget_yen:
                ratio = vehicle.price / budget_yen
                score += ratio * 5  # Up to 5 extra points for budget fit

        scored.append((score, vehicle))

    scored.sort(key=lambda x: x[0], reverse=True)
    top3 = [v for _, v in scored[:3]]
    return top3
