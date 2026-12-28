"""Portal JSON API for TMDB search and media requests.

The Vue portal is the only client of these handlers.  Responses use a stable
``{ok, data, error}`` contract without exposing server credentials or another
user's private request notes.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import services
from ..config import get_settings
from ..db import get_session
from ..models import ManagedUser, MediaRequest, MediaRequestSummary
from ..portal_routes import (
    _ensure_latest_runtime_settings,
    _json_object,
    _media_request_json,
    _media_request_lists_json,
)
from ..security import csrf_ok, portal_user_id
from ..services import RegistrationError

router = APIRouter(tags=["portal-api"])
DbSession = Annotated[AsyncSession, Depends(get_session)]


def _ok(data: Any, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"ok": True, "data": data, "error": None}, status_code=status_code
    )


def _error(message: str, *, status_code: int) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "data": None, "error": message}, status_code=status_code
    )


async def _portal_api_user(request: Request, db: AsyncSession) -> ManagedUser | None:
    """Return the current portal user without redirecting API callers.

    API clients need a status response instead of a browser redirect, so this
    helper reports auth failure to each handler, which returns the common API
    envelope.
    """

    user_id = portal_user_id(request)
    if user_id is None:
        return None
    user = await db.get(ManagedUser, user_id)
    if user is None or not user.can_portal_login:
        request.session.clear()
        return None
    return user


async def _read_post_payload(request: Request) -> tuple[dict[str, Any], str]:
    """Read either JSON or a regular form request body."""

    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        try:
            payload = await request.json()
        except ValueError:
            return {}, ""
        return (payload if isinstance(payload, dict) else {}), ""

    form = await request.form()
    return dict(form), str(form.get("csrf_token") or "")


# The portal uses all identities for search badges, but fetches metadata only
# when a card opens. Keep the original serializer for scope and snapshot titles.
_CARD_FIELDS = (
    "id", "tmdb_id", "media_source", "media_id", "media_type", "title", "year",
    "poster_url", "poster_local_url", "status", "library_state", "season_numbers",
    "moviepilot_subscribe_state", "note", "rejection_reason",
)


def _request_card(item: MediaRequest, viewer_user_id: int) -> dict[str, object]:
    payload = _media_request_json(item, viewer_user_id=viewer_user_id)
    return {key: payload[key] for key in _CARD_FIELDS if key in payload}


@router.get("/requests")
async def requests_api(request: Request, db: DbSession, compact: bool = False) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)

    records = await services.portal_media_requests(db, user)
    if compact:
        lists = {
            name: [_request_card(item, user.id) for item in items]
            for name, items in records.items()
        }
    else:
        lists = _media_request_lists_json(records, viewer_user_id=user.id)
    return _ok(
        {
            "pending": lists["pending"],
            "in_library": lists["library"],
            "rejected": lists["rejected"],
        }
    )


@router.get("/requests/search")
async def request_search_api(
    request: Request,
    db: DbSession,
    mode: str = "multi",
    query: str = "",
    year: str = "",
) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)

    await _ensure_latest_runtime_settings(db)
    try:
        results = await services.search_tmdb(mode, query, year)
    except RegistrationError as exc:
        return _error(str(exc), status_code=400)
    return _ok({"results": results})


@router.get("/requests/tmdb/{media_type}/{tmdb_id}")
async def request_tmdb_details_api(
    request: Request,
    media_type: str,
    tmdb_id: str,
    db: DbSession,
    media_source: str = "themoviedb",
) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)

    try:
        parsed_tmdb_id = int(tmdb_id)
    except (TypeError, ValueError):
        if services.moviepilot_enabled():
            parsed_tmdb_id = 0
        else:
            return _error("TMDB ID 必须是正整数", status_code=400)

    await _ensure_latest_runtime_settings(db)
    try:
        detail = await services.tmdb_details(media_type, parsed_tmdb_id) if (parsed_tmdb_id and media_source in {"tmdb", "themoviedb"} and not services.moviepilot_enabled()) else await services.moviepilot_details(media_source, tmdb_id, media_type)
    except RegistrationError as exc:
        return _error(str(exc), status_code=400)
    return _ok(detail)


@router.get("/requests/tmdb/{media_type}/{media_id}/library")
async def search_library_api(
    request: Request, db: DbSession, media_type: str, media_id: str,
    media_source: str = "themoviedb", title: str = "", year: int | None = None,
) -> JSONResponse:
    if await _portal_api_user(request, db) is None:
        return _error("未登录或登录已失效", status_code=401)
    if media_type not in services.MEDIA_TYPES or not media_id.strip() or len(media_id) > 128:
        return _error("作品标识无效", status_code=400)
    await _ensure_latest_runtime_settings(db)
    return _library_response(await services.check_media_library(media_type, media_source, media_id, title, year))


def _library_response(data: dict[str, Any]) -> JSONResponse:
    response = _ok(data)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/requests/{request_id}/library")
async def request_library_api(request: Request, db: DbSession, request_id: int) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)
    model = MediaRequest if request_id > 0 else MediaRequestSummary
    item = await db.get(model, abs(request_id))
    if item is None or item.server_id != user.server_id or (
        isinstance(item, MediaRequest) and item.managed_user_id != user.id and item.status != "in_library"
    ):
        return _error("求片记录不存在", status_code=404)
    await _ensure_latest_runtime_settings(db)
    return _library_response(await _check_request_library(item))


async def _check_request_library(item: MediaRequest | MediaRequestSummary) -> dict[str, Any]:
    return await services.check_media_library(
        item.media_type, getattr(item, "media_source", None) or "themoviedb",
        getattr(item, "media_id", None) or str(item.tmdb_id), item.title or "", item.year,
    )


@router.get("/requests/{request_id}")
async def request_detail_api(
    request_id: int, request: Request, db: DbSession
) -> JSONResponse:
    """Read a persisted request snapshot, hydrating legacy rows once."""
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)
    item = await db.get(MediaRequest, request_id) if request_id > 0 else None
    summary_row = None
    if item is None and request_id < 0:
        summary = await db.get(MediaRequestSummary, abs(request_id))
        summary_row = summary
        if summary is not None:
            # Terminal summaries are intentionally exposed through the same
            # snapshot serializer as live requests.  They carry no private
            # note or user ownership and remain visible only on their server.
            item = MediaRequest(
                id=-summary.id,
                server_id=summary.server_id,
                managed_user_id=user.id,
                tmdb_id=summary.tmdb_id,
                media_type=summary.media_type,
                title=summary.title,
                original_title=summary.original_title,
                year=summary.year,
                overview=summary.overview,
                poster_url=summary.poster_url,
                poster_local_path=summary.poster_local_path,
                note="",
                status=summary.status,
                confirmed_at=summary.processed_at if summary.status == "in_library" else None,
                confirmed_by=summary.processed_by if summary.status == "in_library" else None,
                rejection_reason=summary.rejection_reason,
                poster_error="",
                media_source="themoviedb",
                media_id=str(summary.tmdb_id),
                detail_snapshot=summary.detail_snapshot or "{}",
            )
    if item is None or item.server_id != user.server_id:
        return _error("求片记录不存在", status_code=404)
    if item.managed_user_id != user.id and item.status != "in_library":
        return _error("无权查看该求片记录", status_code=404)
    snapshot = _json_object(item.detail_snapshot)
    if not snapshot:
        # Rows created before snapshot support are repaired lazily.  The
        # marker prevents a permanently unavailable upstream from being
        # queried on every click.
        await _ensure_latest_runtime_settings(db)
        try:
            if services.moviepilot_enabled():
                detail = await services.moviepilot_details(
                    item.media_source,
                    item.media_id or str(item.tmdb_id),
                    item.media_type,
                )
            else:
                detail = await services.tmdb_details(item.media_type, item.tmdb_id)
        except RegistrationError:
            detail = {}
        if detail:
            snapshot = {key: value for key, value in detail.items() if not key.startswith("library_")}
            item.title = str(detail.get("title") or item.title or item.tmdb_id)
            item.original_title = str(detail.get("original_title") or item.original_title or "")
            item.year = detail.get("year") or item.year
            item.overview = str(detail.get("overview") or item.overview or "")
            item.poster_url = str(detail.get("poster_url") or item.poster_url or "")
            item.detail_snapshot = json.dumps(snapshot, ensure_ascii=False)
            if summary_row is not None:
                summary_row.detail_snapshot = item.detail_snapshot
                summary_row.title = item.title
                summary_row.original_title = item.original_title
                summary_row.year = item.year
                summary_row.overview = item.overview
                summary_row.poster_url = item.poster_url
        else:
            item.detail_snapshot = json.dumps({"_hydration_attempted": True}, ensure_ascii=False)
        await db.commit()
    payload = _media_request_json(item, viewer_user_id=user.id)
    if item.media_type == "tv":
        await _ensure_latest_runtime_settings(db)
        payload.update(await _check_request_library(item))
    return _ok(payload)


async def _season_episodes(
    db: AsyncSession, tmdb_id: int, season_number: int, episode_group: str | None = None
) -> list[dict[str, Any]]:
    await _ensure_latest_runtime_settings(db)
    if services.moviepilot_enabled():
        async with services.MoviePilotClient() as client:
            return await client.season_episodes(tmdb_id, season_number, episode_group=episode_group)
    async with services.TmdbClient() as client:
        return await client.season_episodes(tmdb_id, season_number)


async def _with_library_states(
    db: AsyncSession,
    rows: list[dict[str, Any]],
    *,
    season_number: int,
    media_source: str,
    media_id: str,
    title: str = "",
    year: int | None = None,
) -> list[dict[str, Any]]:
    if not rows:
        return []
    await _ensure_latest_runtime_settings(db)
    present = None
    if services.moviepilot_enabled() and media_id:
        try:
            async with services.MoviePilotClient() as client:
                existing = await client.existing_episodes(
                    media_source=media_source, media_id=media_id, title=title, year=year, season=season_number,
                )
            if existing is not None:
                present = existing.get(season_number, set())
        except services.MoviePilotError:
            pass
    result: list[dict[str, Any]] = []
    today = date.today()
    for row in rows:
        number = services.episode_number(row, season_number)
        try:
            air_date = date.fromisoformat(str(row.get("air_date") or "")[:10])
        except ValueError:
            air_date = None
        state = "unknown"
        if number is not None:
            if present is not None and number in present:
                state = "in_library"
            elif air_date and air_date > today:
                state = "not_aired"
            elif present is not None:
                state = "not_in_library"
        result.append({**row, "library_state": state})
    return result


@router.get("/requests/tmdb/tv/{tmdb_id}/season/{season_number}")
async def search_season_api(
    tmdb_id: int, season_number: int, request: Request, db: DbSession,
    media_source: str = "themoviedb", media_id: str = "", title: str = "", year: int | None = None,
    episode_group: str | None = None,
) -> JSONResponse:
    """Search results have no local request id until the user subscribes."""
    if await _portal_api_user(request, db) is None:
        return _error("未登录或登录已失效", status_code=401)
    if tmdb_id <= 0 or season_number < 0:
        return _error("季集信息无效", status_code=400)
    try:
        rows = await _season_episodes(db, tmdb_id, season_number, episode_group)
        rows = await _with_library_states(
            db, rows, season_number=season_number, media_source=media_source,
            media_id=media_id or str(tmdb_id), title=title, year=year,
        )
        return _ok(rows)
    except Exception:
        return _error("剧集加载失败，请重试。", status_code=502)


def _episode_groups(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Index legacy flat episode rows without discarding other seasons."""
    episodes = snapshot.get("episodes_info")
    if isinstance(episodes, dict):
        return episodes
    groups: dict[str, list[Any]] = {}
    if isinstance(episodes, list):
        for row in episodes:
            season = row.get("season_number", row.get("season", 1)) if isinstance(row, dict) else 1
            groups.setdefault(str(season), []).append(row)
    return groups


@router.get("/requests/{request_id}/season/{season_number}")
async def request_season_api(
    request_id: int, season_number: int, request: Request, db: DbSession
) -> JSONResponse:
    """Return cached episode metadata, hydrating a legacy snapshot once."""
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)
    model = MediaRequest if request_id > 0 else MediaRequestSummary
    item = await db.get(model, abs(request_id))
    if item is None or item.server_id != user.server_id:
        return _error("求片记录不存在", status_code=404)
    if isinstance(item, MediaRequest) and item.managed_user_id != user.id and item.status != "in_library":
        return _error("无权查看该求片记录", status_code=404)
    if item.media_type != "tv" or season_number < 0:
        return _error("季集信息无效", status_code=400)
    snapshot = _json_object(item.detail_snapshot)
    cached = _episode_groups(snapshot).get(str(season_number))
    if isinstance(cached, list) and cached and all(
        isinstance(row, dict) and str(row.get("name") or row.get("title") or "").strip()
        for row in cached
    ):
        rows = await _with_library_states(
            db, cached, season_number=season_number,
            media_source=getattr(item, "media_source", None) or "themoviedb",
            media_id=getattr(item, "media_id", None) or str(item.tmdb_id), title=item.title or "", year=item.year,
        )
        return _ok(rows)
    if not item.tmdb_id:
        return _ok([])
    try:
        rows = await _season_episodes(
            db, item.tmdb_id, season_number, str(snapshot.get("episode_group") or "").strip() or None
        )
    except Exception:
        # A transient upstream failure is not an empty season. Keep the old
        # snapshot and let just this season be retried.
        return _error("剧集加载失败，请重试。", status_code=502)
    if not rows:
        return _ok([])

    # Expanding several seasons concurrently must not overwrite a newer
    # snapshot. On contention merge again, without another upstream request.
    for _ in range(3):
        groups = _episode_groups(snapshot)
        groups[str(season_number)] = rows
        snapshot["episodes_info"] = groups
        result = await db.execute(
            update(model)
            .where(model.id == item.id, model.detail_snapshot == item.detail_snapshot)
            .values(detail_snapshot=json.dumps(snapshot, ensure_ascii=False))
        )
        await db.commit()
        if result.rowcount:
            break
        await db.refresh(item, ["detail_snapshot"])
        snapshot = _json_object(item.detail_snapshot)
    rows = await _with_library_states(
        db, rows, season_number=season_number,
        media_source=getattr(item, "media_source", None) or "themoviedb",
        media_id=getattr(item, "media_id", None) or str(item.tmdb_id),
        title=item.title or "", year=item.year,
    )
    return _ok(rows)


@router.post("/requests")
async def create_request_api(request: Request, db: DbSession) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)

    payload, form_token = await _read_post_payload(request)
    csrf_token = str(
        payload.get("csrf_token")
        or form_token
        or request.headers.get("x-csrf-token")
        or ""
    )
    if not csrf_ok(request, csrf_token):
        return _error("CSRF 校验失败，请刷新页面重试", status_code=400)

    tmdb_id_raw = payload.get("tmdb_id") or payload.get("media_id")
    if isinstance(tmdb_id_raw, bool):
        return _error("作品信息无效", status_code=400)
    try:
        tmdb_id = int(str(tmdb_id_raw).strip())
    except (TypeError, ValueError):
        if services.moviepilot_enabled() and payload.get("media_id"):
            tmdb_id = 0
        else:
            return _error("作品信息无效", status_code=400)

    media_type = str(payload.get("media_type") or "").strip()
    note = str(payload.get("note") or "")
    media_source = str(payload.get("media_source") or "themoviedb").strip()
    media_id = str(payload.get("media_id") or tmdb_id).strip()
    seasons = None
    if "seasons" in payload:
        raw_seasons = payload["seasons"]
        if not isinstance(raw_seasons, list) or not all(str(x).isdecimal() and len(str(x)) <= 9 for x in raw_seasons):
            return _error("季信息无效", status_code=400)
        seasons = [int(x) for x in raw_seasons]
    detail_payload = payload.get("detail")
    if not isinstance(detail_payload, dict):
        detail_payload = None
    await _ensure_latest_runtime_settings(db)
    try:
        item = await services.create_media_request(
            db,
            user,
            tmdb_id=tmdb_id,
            media_type=media_type,
            note=note,
            media_source=media_source,
            media_id=media_id,
            seasons=seasons,
            detail_override=detail_payload,
        )
    except RegistrationError as exc:
        return _error(str(exc), status_code=400)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("MoviePilot 订阅提交失败")
        return _error("MoviePilot 订阅提交失败，请检查配置和权限", status_code=400)
    return _ok(_media_request_json(item), status_code=201)


@router.post("/requests/{request_id}/season/{season_number}")
async def add_request_season_api(
    request_id: int, season_number: int, request: Request, db: DbSession
) -> JSONResponse:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)
    payload, form_token = await _read_post_payload(request)
    csrf_token = str(
        payload.get("csrf_token")
        or form_token
        or request.headers.get("x-csrf-token")
        or ""
    )
    if not csrf_ok(request, csrf_token):
        return _error("CSRF 校验失败，请刷新页面重试", status_code=400)
    try:
        item = await services.add_media_request_season(
            db, user, request_id, season_number
        )
    except RegistrationError as exc:
        return _error(str(exc), status_code=400)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("MoviePilot 单季订阅失败")
        return _error("MoviePilot 订阅失败，请检查配置和权限", status_code=400)
    return _ok(_media_request_json(item, viewer_user_id=user.id))


@router.get("/requests/{request_id}/poster")
async def media_request_poster(request_id: int, request: Request, db: DbSession) -> Response:
    user = await _portal_api_user(request, db)
    if user is None:
        return _error("未登录或登录已失效", status_code=401)
    item = await db.get(MediaRequest, request_id)
    if item is None or item.server_id != user.server_id:
        return Response(status_code=404)
    if item.managed_user_id != user.id and item.status != "in_library":
        return Response(status_code=404)
    if not item.poster_local_path:
        return Response(status_code=404)
    root = get_settings().image_dir.resolve()
    path = (root / item.poster_local_path).resolve()
    if root not in path.parents or not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
