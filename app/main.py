from __future__ import annotations

import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.database import Base, AsyncSessionLocal, engine
from app.routers import appointments, chat, sessions, simulation, vehicles

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
SEEDS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "seeds")

templates = Jinja2Templates(directory=TEMPLATES_DIR)
from app.config import settings as _settings
templates.env.globals["base_path"] = _settings.APP_BASE_PATH


async def _seed_vehicles() -> None:
    """Load vehicle data from JSON if the table is empty."""
    from app.models import Vehicle
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as db:
        count_result = await db.execute(select(func.count()).select_from(Vehicle))
        count = count_result.scalar_one()

        if count == 0:
            seed_file = os.path.join(SEEDS_DIR, "vehicles.json")
            if os.path.exists(seed_file):
                with open(seed_file, encoding="utf-8") as f:
                    data = json.load(f)
                for item in data:
                    vehicle = Vehicle(
                        id=str(uuid.uuid4()),
                        make=item["make"],
                        model=item["model"],
                        year=item["year"],
                        price=item["price"],
                        body_type=item["body_type"],
                        drive_type=item["drive_type"],
                        cargo_volume=item["cargo_volume"],
                        fuel_efficiency=item["fuel_efficiency"],
                        tags=item.get("tags", []),
                        ai_description=item.get("ai_description", ""),
                        image_url=item.get("image_url", ""),
                        images=item.get("images", []),
                    )
                    db.add(vehicle)
                await db.commit()
                logger.info("Seeded %d vehicles", len(data))
            else:
                logger.warning("Seed file not found: %s", seed_file)
        else:
            logger.info("Vehicles table already has %d records — skipping seed", count)


async def _seed_stores() -> None:
    """Seed store data if table is empty."""
    from app.models import Store
    from sqlalchemy import select, func

    stores_data = [
        {"id": 1, "name": "CARiA 東京ショールーム", "address": "東京都港区六本木1-1-1"},
        {"id": 2, "name": "CARiA 渋谷店", "address": "東京都渋谷区道玄坂2-2-2"},
        {"id": 3, "name": "CARiA 横浜みなとみらい店", "address": "神奈川県横浜市西区みなとみらい3-3-3"},
    ]

    async with AsyncSessionLocal() as db:
        count_result = await db.execute(select(func.count()).select_from(Store))
        count = count_result.scalar_one()

        if count == 0:
            for s in stores_data:
                store = Store(id=s["id"], name=s["name"], address=s["address"])
                db.add(store)
            await db.commit()
            logger.info("Seeded %d stores", len(stores_data))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: create tables and seed data on startup."""
    logger.info("Starting CARiA application...")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables created/verified")

    await _seed_stores()
    await _seed_vehicles()

    yield

    logger.info("Shutting down CARiA application...")
    await engine.dispose()


app = FastAPI(
    title="CARiA - AI Car Concierge",
    description="Agent-Driven UI for car purchase assistance",
    version="1.0.0",
    lifespan=lifespan,
)

# Mount static files (for local vehicle images)
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Include routers
app.include_router(sessions.router, tags=["sessions"])
app.include_router(chat.router, tags=["chat"])
app.include_router(vehicles.router, tags=["vehicles"])
app.include_router(simulation.router, tags=["simulation"])
app.include_router(appointments.router, tags=["appointments"])


@app.get("/health")
async def health_check() -> dict:
    return {"status": "ok", "service": "CARiA"}
