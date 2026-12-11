from sqlalchemy.engine import Row

from src.models.api.telemed import SessionIn
from src.models.app.errors import NotFound
from src.models.app.telemed import ListParams
from src.services.persistence.repository import SessionRepository


class SessionService:
    def __init__(self, repository: SessionRepository):
        self._repository = repository

    async def create(self, data: SessionIn) -> Row:
        return await self._repository.create(data)

    async def get(self, session_id: int) -> Row:
        row = await self._repository.get(session_id)
        if row is None:
            raise NotFound(str(session_id))
        return row

    async def list(self, params: ListParams) -> tuple[list[Row], int]:
        return await self._repository.list(params)

    async def replace(self, session_id: int, data: SessionIn) -> Row:
        row = await self._repository.replace(session_id, data)
        if row is None:
            raise NotFound(str(session_id))
        return row

    async def delete(self, session_id: int) -> None:
        if not await self._repository.delete(session_id):
            raise NotFound(str(session_id))

    async def ping(self) -> None:
        await self._repository.ping()
