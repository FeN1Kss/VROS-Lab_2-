from sqlalchemy import bindparam, delete, func, insert, select, text, update
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncEngine

from src.models.api.telemed import SessionIn
from src.models.app.telemed import ListParams
from src.models.persistence.telemed import TelemedSession

TABLE = TelemedSession.__table__
GET_BY_ID = select(*TABLE.c).where(TABLE.c.id == bindparam("session_id"))
PING = text("SELECT 1")


class SessionRepository:
    def __init__(self, engine: AsyncEngine):
        self._engine = engine

    async def create(self, data: SessionIn) -> Row:
        statement = insert(TABLE).values(**data.model_dump()).returning(*TABLE.c)
        async with self._engine.begin() as conn:
            return (await conn.execute(statement)).one()

    async def get(self, session_id: int) -> Row | None:
        async with self._engine.connect() as conn:
            return (await conn.execute(GET_BY_ID, {"session_id": session_id})).first()

    async def list(self, params: ListParams) -> tuple[list[Row], int]:
        items = select(*TABLE.c).order_by(TABLE.c.id).limit(params.limit).offset(params.offset)
        count = select(func.count()).select_from(TABLE)
        if params.channel is not None:
            items = items.where(TABLE.c.channel == params.channel)
            count = count.where(TABLE.c.channel == params.channel)
        async with self._engine.connect() as conn:
            total = (await conn.execute(count)).scalar_one()
            rows = (await conn.execute(items)).all()
            return list(rows), total

    async def replace(self, session_id: int, data: SessionIn) -> Row | None:
        statement = update(TABLE).where(TABLE.c.id == session_id).values(**data.model_dump()).returning(*TABLE.c)
        async with self._engine.begin() as conn:
            return (await conn.execute(statement)).first()

    async def delete(self, session_id: int) -> bool:
        statement = delete(TABLE).where(TABLE.c.id == session_id).returning(TABLE.c.id)
        async with self._engine.begin() as conn:
            return (await conn.execute(statement)).first() is not None

    async def ping(self) -> None:
        async with self._engine.connect() as conn:
            await conn.execute(PING)
