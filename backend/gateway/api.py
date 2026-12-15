"""Applicazione FastAPI: API compatibile OpenAI/Anthropic e pagina web."""

import asyncio
import json
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import Config
from .engines import GENERATION_TIMEOUT, Engines, GatewayError
from .loading import Loader

WEB = Path(__file__).resolve().parent.parent / "web" / "browser"
MAX_BODY = 50 * 1024 * 1024
FORWARDED_PATHS = (
    "/v1/chat/completions",
    "/v1/completions",
    "/v1/responses",
    "/v1/messages",
    "/v1/embeddings",
)
PAGE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; manifest-src 'self'; base-uri 'self'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
}


# su Windows il registro può associare .js a text/plain e il browser lo rifiuterebbe
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")


class WebApp(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.update(PAGE_HEADERS)
        return response


async def read_json(request: Request) -> dict:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            raise GatewayError(413, "Richiesta troppo grande (massimo 50 MB).")
    try:
        body = json.loads(raw)
    except ValueError:
        raise GatewayError(400, "Il corpo della richiesta non è un JSON valido.")
    if not isinstance(body, dict):
        raise GatewayError(400, "Il corpo della richiesta deve essere un oggetto JSON.")
    return body


async def wait_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def send_unless_disconnected(request: Request, sending):
    """Attende il motore; se il client se ne va (tasto Ferma) annulla la generazione."""
    send = asyncio.ensure_future(sending)
    gone = asyncio.ensure_future(wait_disconnect(request))
    try:
        await asyncio.wait({send, gone}, return_when=asyncio.FIRST_COMPLETED)
        return await send if send.done() else None
    finally:
        gone.cancel()
        if not send.done():
            send.cancel()


def create_app(config: Config) -> FastAPI:
    engines = Engines(config)
    loader = Loader(engines)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await loader.close()
        await engines.client.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(GatewayError)
    async def on_gateway_error(_request, exc: GatewayError):
        return JSONResponse(
            {"error": {"message": exc.message, "type": "gateway_error"}}, status_code=exc.status
        )

    def require_key(request: Request) -> None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        key = token.strip() if scheme.lower() == "bearer" else ""
        key = key or request.headers.get("x-api-key", "").strip()
        if not key or not config.is_valid_key(key):
            raise GatewayError(401, "Chiave di accesso mancante o errata.")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/engines", dependencies=[Depends(require_key)])
    async def engine_status():
        return {
            "default_engine": config.get().get("default_engine"),
            "engines": await engines.status(),
        }

    @app.get("/api/load", dependencies=[Depends(require_key)])
    async def load_state():
        return loader.state

    @app.post("/api/load", status_code=202, dependencies=[Depends(require_key)])
    async def load_model(request: Request):
        """Risponde subito: l'avanzamento si legge con GET /api/load."""
        body = await read_json(request)
        return loader.request(body.get("engine"), body.get("model"))

    @app.get("/v1/models", dependencies=[Depends(require_key)])
    async def models():
        return {"object": "list", "data": [
            {"id": f"{e['id']}:{m}", "object": "model", "created": 0, "owned_by": e["id"]}
            for e in await engines.status() for m in e["models"]
        ]}

    async def forward(request: Request):
        body = await read_json(request)
        engine_id, body["model"] = await engines.resolve(body.get("model"))
        engine = config.get()["engines"][engine_id]
        name = engine.get("name", engine_id)
        headers = {
            h: request.headers[h]
            for h in ("accept", "anthropic-version", "anthropic-beta") if h in request.headers
        }
        outgoing = engines.build(
            engine, "POST", request.url.path, GENERATION_TIMEOUT, json=body, headers=headers
        )
        try:
            upstream = await send_unless_disconnected(
                request, engines.client.send(outgoing, stream=True)
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise GatewayError(502, f"{name} è spento o non raggiungibile.")
        except httpx.HTTPError:
            raise GatewayError(502, f"{name} ha interrotto la connessione senza rispondere.")
        if upstream is None:
            return JSONResponse({}, status_code=499)  # nessuno la riceverà

        if upstream.status_code in (401, 403):
            await upstream.aclose()
            # non 401: il client penserebbe che sia sbagliata la chiave del gateway
            raise GatewayError(
                502, f"{name} rifiuta la sua API key. Sul computer del gateway esegui il "
                     f"comando: chiave-motore {engine_id}")

        async def relay():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(
            relay(),
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    for path in FORWARDED_PATHS:
        app.add_api_route(path, forward, methods=["POST"], dependencies=[Depends(require_key)],
                          response_model=None)

    if WEB.is_dir():
        app.mount("/", WebApp(directory=WEB, html=True))
    return app
