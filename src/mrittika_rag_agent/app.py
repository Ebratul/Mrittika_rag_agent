import asyncio
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .catalog import CatalogSource, CatalogUnavailable
from .graph import Assistant
from .models import chat_model, classify, embeddings
from .schemas import ChatRequest, ChatResponse, CheckRequest, CheckResponse, Problem
from .settings import Settings, get_settings

bearer = HTTPBearer(auto_error=False)


def require_backend(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    expected: str = request.app.state.settings.agent_token.get_secret_value()
    given = credentials.credentials if credentials else ""
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown caller")


def create_app(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level.upper())
    # httpx logs every URL it calls at info level.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        base_url = settings.backend_api_url.rstrip("/") + "/"
        async with httpx.AsyncClient(base_url=base_url, timeout=10, transport=transport) as client:
            app.state.source = CatalogSource(client, settings.catalog_ttl_seconds)
            app.state.assistant = Assistant()
            yield

    app = FastAPI(title="Mrittika RAG agent", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings = settings

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        # The default handler echoes the input, and the input holds API keys.
        fields = [".".join(str(part) for part in e["loc"]) for e in error.errors()]
        return JSONResponse({"detail": "Invalid request", "fields": fields}, status_code=422)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat", dependencies=[Depends(require_backend)])
    async def chat(body: ChatRequest, request: Request) -> ChatResponse:
        try:
            catalog = await request.app.state.source.get()
        except CatalogUnavailable as error:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
        reply: ChatResponse = await request.app.state.assistant.reply(body, catalog)
        return reply

    @app.post("/check", dependencies=[Depends(require_backend)])
    async def check(body: CheckRequest) -> CheckResponse:
        async def model() -> Problem | None:
            try:
                await chat_model(body.llm).ainvoke("Reply with OK.")
            except Exception as error:
                return classify(error)
            return None

        async def vectors() -> Problem | None:
            try:
                if embedder := embeddings(body.llm):
                    await embedder.aembed_query("khabar")
            except Exception as error:
                return classify(error)
            return None

        answers, found = await asyncio.gather(model(), vectors())
        return CheckResponse(model=answers, embeddings=found)

    return app
