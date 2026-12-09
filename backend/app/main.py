import asyncio
import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram.types import Update
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.routes import auth, drivers, misc, rides, users
from app.bot.runtime import WEBHOOK_PATH, BotRuntime
from app.container import Container, build_container
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.notifications.telegram import TelegramSender
from app.realtime import ws
from app.workers.sweeper import run_sweeper

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, telegram: TelegramSender | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    container = build_container(settings, telegram)
    bot_runtime = BotRuntime(container)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        sweeper = asyncio.create_task(run_sweeper(container, stop)) if settings.sweeper_enabled else None
        await bot_runtime.start()
        logger.info("application started", extra={"env": settings.app_env})
        try:
            yield
        finally:
            stop.set()
            if sweeper is not None:
                await sweeper
            await bot_runtime.stop()
            await container.engine.dispose()

    app = FastAPI(
        title="Telegram Taxi Platform",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.app_env != "production" else None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )
    app.state.container = container
    app.state.bot_runtime = bot_runtime

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    _register_error_handlers(app)
    for module in (auth, users, drivers, rides, misc):
        app.include_router(module.router, prefix="/api")
    app.include_router(ws.router, prefix="/api")
    _register_webhook(app, container, bot_runtime)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    if settings.frontend_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="frontend")
    return app


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.to_dict()})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        problems = []
        for error in exc.errors():
            message = str(error.get("msg", "")).removeprefix("Value error, ")
            problems.append({"field": ".".join(str(p) for p in error.get("loc", ())[1:]), "message": message})
        first = problems[0]["message"] if problems else "Kiritilgan ma'lumotlar noto'g'ri."
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "message": first, "details": {"fields": problems}}},
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", extra={"path": request.url.path})
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Kutilmagan xatolik. Birozdan so'ng urinib ko'ring."}},
        )


def _register_webhook(app: FastAPI, container: Container, runtime: BotRuntime) -> None:
    settings = container.settings
    if settings.bot_mode != "webhook" or container.bot is None:
        return

    @app.post(WEBHOOK_PATH, include_in_schema=False)
    async def telegram_webhook(request: Request) -> Response:
        received = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(received, settings.webhook_secret.get_secret_value()):
            return Response(status_code=403)
        update = Update.model_validate(await request.json(), context={"bot": container.bot})
        await runtime.dispatcher.feed_update(container.bot, update)
        return Response(status_code=200)
