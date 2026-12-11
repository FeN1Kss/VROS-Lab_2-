from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from src.configs.container import Container
from src.models.api.telemed import FieldErrorOut, HealthOut, NotFoundOut, ValidationErrorOut
from src.models.app.errors import FieldError, NotFound, ValidationFailed
from src.services.api.metrics import MetricsAndPodMiddleware
from src.services.api.routes import router


container = Container()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await container.init_resources()
    try:
        yield
    finally:
        await container.shutdown_resources()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.container = container
app.include_router(router)
app.add_middleware(MetricsAndPodMiddleware, pod_name=container.settings().pod_name)


def _validation_response(details: list[FieldError]) -> JSONResponse:
    body = ValidationErrorOut(details=[FieldErrorOut(field=d.field, message=d.message) for d in details])
    return JSONResponse(body.model_dump(), status_code=400)


@app.exception_handler(ValidationFailed)
async def on_validation_failed(request: Request, exc: ValidationFailed):
    return _validation_response(exc.details)


@app.exception_handler(RequestValidationError)
async def on_request_validation(request: Request, exc: RequestValidationError):
    return _validation_response([FieldError("body", "невалідний запит")])


@app.exception_handler(NotFound)
async def on_not_found(request: Request, exc: NotFound):
    body = NotFoundOut(message=f"запис {exc.session_id} не знайдено")
    return JSONResponse(body.model_dump(), status_code=404)


@app.exception_handler(OperationalError)
@app.exception_handler(InterfaceError)
@app.exception_handler(PoolTimeoutError)
async def on_database_unavailable(request: Request, exc: Exception):
    body = HealthOut(status="unavailable", reason="database")
    return JSONResponse(body.model_dump(exclude_none=True), status_code=503)
