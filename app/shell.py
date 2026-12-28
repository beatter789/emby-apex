"""Static Vue entry points for the admin and portal applications.

The two ASGI applications intentionally receive different routers.  Keeping
the shell boundary separate means a portal listener never exposes an admin
page (and vice versa), even when both listeners share one process.
"""

import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

_STATIC = Path(__file__).parent / "static"
_FRONTEND = _STATIC / "frontend"
_THEME_COLOR = "#0b0f19"
_ICONS = (("logoicon.png", 192), ("icon-512.png", 512))
_APP_INFO = {
    "admin": ("Emby Apex", "Emby Apex", "/dashboard"),
    "portal": ("Emby Apex 用户中心", "Apex 用户中心", "/account"),
}


class _EntryAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.paths: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if tag == "script":
            reference = fields.get("src")
        elif tag == "link" and (fields.get("rel") or "").lower() in {
            "stylesheet", "modulepreload", "icon", "apple-touch-icon",
        }:
            reference = fields.get("href")
        else:
            return
        if reference and reference.startswith("/static/"):
            self.paths.add(reference)


def _build_assets(scope: str) -> set[str]:
    """Follow only this entry's Vite graph, including cyclic dynamic imports."""
    manifest = json.loads((_FRONTEND / "build-manifest.json").read_text(encoding="utf-8"))
    pending = [f"{scope}.html"]
    seen: set[str] = set()
    paths: set[str] = set()
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        chunk = manifest[key]
        pending.extend(chunk.get("imports", []))
        pending.extend(chunk.get("dynamicImports", []))
        for file in (chunk["file"], *chunk.get("css", [])):
            if not file.endswith((".js", ".css")) or not (_FRONTEND / file).resolve().is_relative_to(_FRONTEND.resolve()):
                raise ValueError("invalid build asset")
            paths.add(f"/static/frontend/{file}")
    return paths


def _worker(scope: str) -> Response:
    # Read the deployed HTML rather than relying on build-time chunk names in Python.
    # Sync route: hashing and reading the small set of local assets run off the event loop.
    try:
        parser = _EntryAssets()
        parser.feed((_FRONTEND / f"{scope}.html").read_text(encoding="utf-8"))
        parser.close()
        paths = sorted(parser.paths | {"/static/brand-logo.png", "/static/logoicon.png"})
        lazy_paths = sorted(_build_assets(scope).difference(paths))
        source = (_STATIC / "sw.js").read_bytes()
        version = hashlib.sha256(source)
        for path in paths + lazy_paths:
            asset = (_STATIC / urlsplit(path).path.removeprefix("/static/")).resolve()
            if not asset.is_relative_to(_STATIC.resolve()):
                raise ValueError("invalid build asset path")
            version.update(path.encode())
            version.update(hashlib.sha256(asset.read_bytes()).digest())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=503, detail="PWA assets unavailable") from exc
    config = json.dumps({
        "scope": scope, "version": version.hexdigest()[:16], "assets": paths, "lazyAssets": lazy_paths,
    })
    return Response(
        b"const APEX_PWA = " + config.encode() + b";\n" + source,
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )


def _entry(name: str) -> FileResponse:
    path = _FRONTEND / f"{name}.html"
    return FileResponse(path, media_type="text/html", headers={"Cache-Control": "no-store"})


def create_shell_router(scope: str) -> APIRouter:
    """Return the static-page router for one listener scope."""
    router = APIRouter()

    @router.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest() -> JSONResponse:
        name, short_name, start_url = _APP_INFO[scope]
        return JSONResponse({
            "name": name,
            "short_name": short_name,
            "start_url": start_url,
            "scope": "/",
            "display": "standalone",
            "lang": "zh-CN",
            "background_color": _THEME_COLOR,
            "theme_color": _THEME_COLOR,
            "icons": [
                {"src": f"/static/{file}", "sizes": f"{size}x{size}", "type": "image/png"}
                for file, size in _ICONS
            ],
        }, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

    @router.get("/sw.js", include_in_schema=False)
    def service_worker() -> Response:
        return _worker(scope)

    async def portal_shell() -> FileResponse:
        return _entry("portal")

    async def admin_shell() -> FileResponse:
        return _entry("admin")

    if scope == "portal":
        for path in ("/login", "/register", "/account", "/requests"):
            router.add_api_route(
                path,
                portal_shell,
                methods=["GET"],
                include_in_schema=False,
                response_class=FileResponse,
            )
    elif scope == "admin":
        for path in (
            "/login",
            "/dashboard",
            "/users",
            "/servers",
            "/requests",
            "/history",
            "/logs",
            "/codes",
            "/settings",
        ):
            router.add_api_route(
                path,
                admin_shell,
                methods=["GET"],
                include_in_schema=False,
                response_class=FileResponse,
            )
    else:
        raise ValueError(f"unknown shell scope: {scope}")
    return router


# Backwards-compatible import for small external integrations.  Applications
# should use an explicit scope so the listener boundary remains obvious.
router = create_shell_router("admin")
admin_shell_router = router
portal_shell_router = create_shell_router("portal")


__all__ = ["router", "admin_shell_router", "portal_shell_router", "create_shell_router"]
