import asyncio
import json
import os
import secrets
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.services import build_live_snapshot, generate_gex_plot_png, get_available_expirations

app = FastAPI(title="Live Gamma Exposure Dashboard")

secret_key = os.getenv("APP_SECRET_KEY", "change-this-secret-key")
app.add_middleware(SessionMiddleware, secret_key=secret_key)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


class AuthError(Exception):
    pass


def _credentials() -> tuple[str, str]:
    username = os.getenv("APP_USERNAME", "admin")
    password = os.getenv("APP_PASSWORD", "change-me")
    return username, password


def _is_logged_in(request: Request) -> bool:
    return bool(request.session.get("user"))


def _require_auth(request: Request) -> None:
    if not _is_logged_in(request):
        raise AuthError("Not authenticated")


def _normalize_expiration(expiration: str | None) -> str | None:
    if expiration is None:
        return None
    trimmed = expiration.strip()
    return trimmed or None


def _normalize_reference_date(reference_date: str | None) -> str | None:
    if reference_date is None:
        return None
    trimmed = reference_date.strip()
    if not trimmed:
        return None
    parsed = datetime.strptime(trimmed, "%Y-%m-%d")
    return parsed.date().isoformat()


def _normalize_multiplier(multiplier: str | None) -> float:
    allowed = {0.1, 0.2, 0.25, 0.5}
    if multiplier is None or not multiplier.strip():
        return 0.25
    value = float(multiplier)
    if value not in allowed:
        raise ValueError("Multiplier must be one of: 0.1, 0.2, 0.25, 0.5")
    return value


def _validate_login(username: str, password: str) -> bool:
    expected_user, expected_pass = _credentials()
    return secrets.compare_digest(username, expected_user) and secrets.compare_digest(password, expected_pass)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> HTMLResponse:
    if _is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)) -> HTMLResponse:
    if _validate_login(username, password):
        request.session["user"] = username
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"}, status_code=401)


@app.post("/logout")
def logout(request: Request) -> RedirectResponse:
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    try:
        _require_auth(request)
    except AuthError:
        return RedirectResponse(url="/login", status_code=303)

    symbol = request.query_params.get("symbol", "SPY").upper()
    expirations: list[str] = []
    try:
        expirations = get_available_expirations(symbol)
    except Exception:
        expirations = []

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "symbol": symbol,
            "expirations": expirations,
            "default_expiration": expirations[0] if expirations else "",
            "default_reference_date": (datetime.now().date() - timedelta(days=1)).isoformat(),
            "user": request.session.get("user", ""),
        },
    )


@app.get("/api/snapshot")
def api_snapshot(
    request: Request,
    symbol: str = "SPY",
    expiration: str | None = None,
    reference_date: str | None = None,
    multiplier: str | None = None,
) -> dict[str, Any]:
    try:
        _require_auth(request)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    try:
        normalized_reference_date = _normalize_reference_date(reference_date)
        normalized_multiplier = _normalize_multiplier(multiplier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return build_live_snapshot(
        symbol.upper(),
        expiration_date=_normalize_expiration(expiration),
        strike_sigma=normalized_multiplier,
        reference_date=normalized_reference_date,
    )


@app.get("/api/stream")
async def api_stream(
    request: Request,
    symbol: str = "SPY",
    expiration: str | None = None,
    reference_date: str | None = None,
    multiplier: str | None = None,
) -> StreamingResponse:
    try:
        _require_auth(request)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    normalized_expiration = _normalize_expiration(expiration)
    try:
        normalized_reference_date = _normalize_reference_date(reference_date)
        normalized_multiplier = _normalize_multiplier(multiplier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def generator():
        while True:
            if await request.is_disconnected():
                break

            try:
                snapshot = build_live_snapshot(
                    symbol.upper(),
                    expiration_date=normalized_expiration,
                    strike_sigma=normalized_multiplier,
                    reference_date=normalized_reference_date,
                )
                payload = json.dumps({"ok": True, "data": snapshot})
            except Exception as exc:
                payload = json.dumps({"ok": False, "error": str(exc)})

            yield f"data: {payload}\n\n"
            await asyncio.sleep(120)

    return StreamingResponse(generator(), media_type="text/event-stream")


@app.get("/api/plot")
def api_plot(
    request: Request,
    symbol: str = "SPY",
    expiration: str | None = None,
    reference_date: str | None = None,
    multiplier: str | None = None,
) -> Response:
    try:
        _require_auth(request)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    try:
        normalized_reference_date = _normalize_reference_date(reference_date)
        normalized_multiplier = _normalize_multiplier(multiplier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    snapshot = build_live_snapshot(
        symbol.upper(),
        expiration_date=_normalize_expiration(expiration),
        strike_sigma=normalized_multiplier,
        reference_date=normalized_reference_date,
    )
    image = generate_gex_plot_png(snapshot)
    return Response(content=image, media_type="image/png")
