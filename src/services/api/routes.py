import asyncio
import json

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from src.configs.container import Container
from src.configs.settings import Settings
from src.models.api.telemed import HealthOut, SessionOut, SessionPage
from src.models.app.errors import FieldError, ValidationFailed
from src.services.api.metrics import render_metrics
from src.services.app.sessions import SessionService
from src.services.app.validation import parse_id, validate_list_params, validate_session

router = APIRouter()


async def _json_body(request: Request):
    try:
        return json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        raise ValidationFailed([FieldError("body", "невалідний JSON")])


def _out(row) -> dict:
    return SessionOut.model_validate(row).model_dump(mode="json")


@router.post("/telemed-sessions", status_code=201)
@inject
async def create_session(request: Request, service: SessionService = Depends(Provide[Container.sessions])):
    data = validate_session(await _json_body(request))
    row = await service.create(data)
    return JSONResponse(_out(row), status_code=201)


@router.get("/telemed-sessions")
@inject
async def list_sessions(request: Request, service: SessionService = Depends(Provide[Container.sessions])):
    params = validate_list_params(request.query_params)
    rows, total = await service.list(params)
    page = SessionPage(
        items=[SessionOut.model_validate(r) for r in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )
    return JSONResponse(page.model_dump(mode="json"))


@router.get("/telemed-sessions/{session_id}")
@inject
async def get_session(session_id: str, service: SessionService = Depends(Provide[Container.sessions])):
    row = await service.get(parse_id(session_id))
    return JSONResponse(_out(row))


@router.put("/telemed-sessions/{session_id}")
@inject
async def replace_session(
    session_id: str, request: Request, service: SessionService = Depends(Provide[Container.sessions])
):
    data = validate_session(await _json_body(request))
    row = await service.replace(parse_id(session_id), data)
    return JSONResponse(_out(row))


@router.delete("/telemed-sessions/{session_id}", status_code=204)
@inject
async def delete_session(session_id: str, service: SessionService = Depends(Provide[Container.sessions])):
    await service.delete(parse_id(session_id))
    return Response(status_code=204)


@router.get("/healthz")
@inject
async def healthz(
    service: SessionService = Depends(Provide[Container.sessions]),
    settings: Settings = Depends(Provide[Container.settings]),
):
    timeout = settings.healthcheck_timeout
    try:
        await asyncio.wait_for(service.ping(), timeout + 1)
    except Exception:
        return JSONResponse(HealthOut(status="unavailable", reason="database").model_dump(exclude_none=True), status_code=503)
    return JSONResponse(HealthOut(status="ok").model_dump(exclude_none=True))


@router.get("/livez")
async def livez():
    return JSONResponse({"status": "ok"})


@router.get("/metrics")
async def metrics():
    body, content_type = render_metrics()
    return Response(body, media_type=content_type)
