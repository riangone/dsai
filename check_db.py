import asyncio
from sqlalchemy import select, func
from app.database import AsyncSessionLocal
from app.models import Vehicle, Store, Session, Appointment

async def check_db():
    async with AsyncSessionLocal() as db:
        v_count = await db.execute(select(func.count()).select_from(Vehicle))
        s_count = await db.execute(select(func.count()).select_from(Store))
        sess_count = await db.execute(select(func.count()).select_from(Session))
        appt_count = await db.execute(select(func.count()).select_from(Appointment))
        
        print(f"Vehicles: {v_count.scalar_one()}")
        print(f"Stores: {s_count.scalar_one()}")
        print(f"Sessions: {sess_count.scalar_one()}")
        print(f"Appointments: {appt_count.scalar_one()}")
        
        vehicles = await db.execute(select(Vehicle).limit(5))
        for v in vehicles.scalars():
            print(f"Vehicle: {v.id} - {v.make} {v.model}")
            
        stores = await db.execute(select(Store))
        for s in stores.scalars():
            print(f"Store: {s.id} - {s.name}")

if __name__ == "__main__":
    asyncio.run(check_db())
