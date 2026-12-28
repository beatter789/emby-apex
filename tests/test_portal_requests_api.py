import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch


_temp_dir = tempfile.TemporaryDirectory(prefix="emby-apex-portal-api-")
os.environ["APEX_DATA"] = str(Path(_temp_dir.name) / "data")
os.environ["APEX_IMAGE"] = str(Path(_temp_dir.name) / "image")

from fastapi.testclient import TestClient  # noqa: E402

from app import services  # noqa: E402
from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.models import ManagedUser, MediaRequest, MediaRequestSummary, Server, utcnow  # noqa: E402
from sqlalchemy import select  # noqa: E402
from app.portal_main import app  # noqa: E402
from app.security import hash_password  # noqa: E402


@asynccontextmanager
async def _test_lifespan(_app):
    yield


class PortalRequestsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        asyncio.run(init_db())
        cls.original_lifespan = app.router.lifespan_context
        app.router.lifespan_context = _test_lifespan

    @classmethod
    def tearDownClass(cls):
        app.router.lifespan_context = cls.original_lifespan
        asyncio.run(engine.dispose())
        # app.db.engine is process-global and later unittest modules may have
        # imported it already.  Do not remove its database path here; doing so
        # leaves the shared engine pointing at a deleted directory and causes
        # unrelated tests to fail with "unable to open database file".

    def setUp(self):
        self.user_id, self.other_user_id = asyncio.run(self._reset_data())
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)

    async def _reset_data(self) -> tuple[int, int]:
        async with engine.begin() as conn:
            for table in reversed(list(Server.metadata.sorted_tables)):
                await conn.execute(table.delete())
        async with SessionLocal() as db:
            server = Server(
                name="api-server",
                base_url="http://api-server",
                api_key_encrypted="test",
                enabled=True,
            )
            other_server = Server(
                name="other-server",
                base_url="http://other-server",
                api_key_encrypted="test",
                enabled=True,
            )
            db.add_all([server, other_server])
            await db.flush()
            user = ManagedUser(
                server_id=server.id,
                emby_user_id="user-1",
                username="portal-user",
                portal_enabled=True,
                portal_password_hash=hash_password("password"),
                activated_at=utcnow(),
            )
            same_server_user = ManagedUser(
                server_id=server.id,
                emby_user_id="user-1b",
                username="same-server-user",
                portal_enabled=True,
                portal_password_hash=hash_password("password"),
                activated_at=utcnow(),
            )
            other_user = ManagedUser(
                server_id=other_server.id,
                emby_user_id="user-2",
                username="other-user",
                portal_enabled=True,
                portal_password_hash=hash_password("password"),
                activated_at=utcnow(),
            )
            db.add_all([user, same_server_user, other_user])
            await db.flush()
            db.add_all(
                [
                    MediaRequest(
                        server_id=server.id,
                        managed_user_id=user.id,
                        tmdb_id=101,
                        media_type="movie",
                        title="自己的待处理",
                        status="pending",
                    ),
                    MediaRequest(
                        server_id=server.id,
                        managed_user_id=user.id,
                        tmdb_id=102,
                        media_type="movie",
                        title="本服已入库",
                        status="in_library",
                        confirmed_at=utcnow(),
                    ),
                    MediaRequest(
                        server_id=server.id,
                        managed_user_id=same_server_user.id,
                        tmdb_id=103,
                        media_type="movie",
                        title="同服他人已入库",
                        status="in_library",
                        note="这是其他用户的私密备注",
                        created_at=utcnow(),
                        confirmed_at=utcnow(),
                    ),
                    MediaRequest(
                        server_id=other_server.id,
                        managed_user_id=other_user.id,
                        tmdb_id=201,
                        media_type="tv",
                        title="其他服务器记录",
                        status="pending",
                    ),
                ]
            )
            await db.commit()
            return user.id, other_user.id

    def _login_session(self, *, username: str = "portal-user") -> str:
        csrf_token = self.client.get("/api/v1/auth/csrf").json()["data"]["csrf_token"]
        login = self.client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": "password", "csrf_token": csrf_token},
        )
        self.assertEqual(login.status_code, 200)
        account = self.client.get("/api/v1/account")
        self.assertEqual(account.status_code, 200)
        return account.json()["data"]["csrf_token"]

    def test_unauthenticated_api_returns_json_401(self):
        response = self.client.get("/api/v1/requests", follow_redirects=False)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json(),
            {"ok": False, "data": None, "error": "未登录或登录已失效"},
        )
        self.assertNotIn("location", response.headers)

    def test_request_lists_are_scoped_to_current_user_and_server(self):
        self._login_session()
        response = self.client.get("/api/v1/requests")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["error"])
        self.assertEqual(
            [item["title"] for item in payload["data"]["pending"]],
            ["自己的待处理"],
        )
        self.assertEqual(
            {item["title"] for item in payload["data"]["in_library"]},
            {"同服他人已入库", "本服已入库"},
        )
        shared = next(
            item
            for item in payload["data"]["in_library"]
            if item["title"] == "同服他人已入库"
        )
        self.assertNotIn("note", shared)
        self.assertNotIn("created_at", shared)
        self.assertNotIn("rejection_reason", shared)
        self.assertNotIn("这是其他用户的私密备注", response.text)
        self.assertEqual(payload["data"]["rejected"], [])
        self.assertNotIn("其他服务器记录", response.text)

    def test_create_request_rejects_missing_or_wrong_csrf(self):
        self._login_session()
        for payload, headers in (
            ({"tmdb_id": 103, "media_type": "movie", "note": "test"}, {}),
            (
                {
                    "tmdb_id": 103,
                    "media_type": "movie",
                    "note": "test",
                    "csrf_token": "wrong",
                },
                {},
            ),
        ):
            response = self.client.post(
                "/api/v1/requests",
                json=payload,
                headers=headers,
            )
            self.assertEqual(response.status_code, 400)
            self.assertFalse(response.json()["ok"])
            self.assertIn("CSRF", response.json()["error"])

    def test_search_success_and_error_use_common_envelope(self):
        original_search = services.search_tmdb

        async def fake_search(mode: str, query: str, year: str = ""):
            if query == "error":
                raise services.RegistrationError("连接 TMDB 失败，请检查网络或代理设置")
            return [
                {
                    "tmdb_id": 616037,
                    "media_type": "movie",
                    "title": "雷神4",
                    "original_title": "Thor: Love and Thunder",
                    "year": 2022,
                    "overview": "简介",
                    "poster_url": "https://image.tmdb.org/t/p/w342/test.jpg",
                }
            ]

        services.search_tmdb = fake_search
        try:
            self._login_session()
            response = self.client.get(
                "/api/v1/requests/search",
                params={"mode": "movie", "query": "雷神", "year": "2022"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["ok"])
            self.assertEqual(response.json()["data"]["results"][0]["tmdb_id"], 616037)
            self.assertIsNone(response.json()["error"])

            response = self.client.get(
                "/api/v1/requests/search",
                params={"mode": "movie", "query": "error"},
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(
                response.json(),
                {
                    "ok": False,
                    "data": None,
                    "error": "连接 TMDB 失败，请检查网络或代理设置",
                },
            )
        finally:
            services.search_tmdb = original_search

    def test_requests_route_is_static_vue_shell(self):
        self._login_session()
        html_response = self.client.get("/requests")
        self.assertEqual(html_response.status_code, 200)
        self.assertIn("text/html", html_response.headers["content-type"])
        self.assertIn("/portal.js", html_response.text)
        json_response = self.client.get("/requests?tab=pending", headers={"accept": "application/json"})
        self.assertEqual(json_response.status_code, 200)
        self.assertIn("/portal.js", json_response.text)

    def test_portal_tmdb_details_api_returns_full_payload_and_requires_login(self):
        response = self.client.get("/api/v1/requests/tmdb/movie/7")
        self.assertEqual(response.status_code, 401)
        self._login_session()
        detail = {
            "tmdb_id": 7,
            "media_type": "movie",
            "title": "详情",
            "original_title": "Detail",
            "year": 2025,
            "release_date": "2025-01-02",
            "tagline": "宣传语",
            "status": "Released",
            "overview": "简介",
            "poster_url": "https://image.tmdb.org/t/p/w342/poster.jpg",
            "backdrop_url": "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
            "genres": ["剧情"],
            "rating": 8.0,
            "runtime_minutes": 100,
            "directors": [],
            "cast": [],
            "seasons": None,
            "episodes": None,
        }
        with patch("app.api.portal_requests.services.tmdb_details", new=AsyncMock(return_value=detail)):
            response = self.client.get("/api/v1/requests/tmdb/movie/7")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "data": detail, "error": None})

    def test_live_library_check_is_uncached_scoped_and_does_not_mutate_history(self):
        self.assertEqual(self.client.get("/api/v1/requests/tmdb/movie/7/library").status_code, 401)
        self._login_session()
        live = {
            "library_state": "not_in_library",
            "library_checked_at": "2026-12-27T19:00:00+00:00",
            "library_check_error": None,
        }
        with patch("app.api.portal_requests.services.check_media_library", new=AsyncMock(return_value=live)) as check:
            response = self.client.get(
                "/api/v1/requests/tmdb/movie/7/library",
                params={"media_source": "themoviedb", "title": "作品", "year": 2026},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"], live)
        self.assertEqual(response.headers["cache-control"], "no-store")
        check.assert_awaited_once_with("movie", "themoviedb", "7", "作品", 2026)

        async def find_request_id():
            async with SessionLocal() as db:
                return await db.scalar(select(MediaRequest.id).where(MediaRequest.tmdb_id == 101))

        request_id = asyncio.run(find_request_id())
        with patch("app.api.portal_requests.services.check_media_library", new=AsyncMock(return_value=live)) as check:
            response = self.client.get(f"/api/v1/requests/{request_id}/library")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        check.assert_awaited_once()
        self.assertEqual(check.await_args.args[:3], ("movie", "tmdb", "101"))
        self.assertEqual(self.client.get("/api/v1/requests/99999/library").status_code, 404)
        lists = self.client.get("/api/v1/requests?compact=true").json()["data"]
        self.assertEqual(lists["pending"][0]["status"], "pending")
        self.assertEqual(lists["pending"][0]["library_state"], "unknown")
        self._login_session(username="same-server-user")
        self.assertEqual(self.client.get(f"/api/v1/requests/{request_id}/library").status_code, 404)

    def test_live_library_distinguishes_absence_from_upstream_failure(self):
        self._login_session()
        url = "/api/v1/requests/tmdb/tv/7/library"
        with patch.object(services, "moviepilot_enabled", return_value=True), patch.object(
            services, "MoviePilotClient"
        ) as factory, patch.object(services, "_search_library_state", new=AsyncMock()) as cached:
            mp = factory.return_value.__aenter__.return_value
            mp.existing_episodes.side_effect = [{1: {3, 1}}, {}, None, services.MoviePilotError("private upstream error")]
            for state, numbers in [("in_library", {"1": [1, 3]}), ("not_in_library", {}), ("unknown", None), ("unknown", None)]:
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("private upstream error", response.text)
                data = response.json()["data"]
                self.assertEqual(data["library_state"], state)
                self.assertEqual(data["library_episode_numbers"], numbers)
                if state == "unknown":
                    self.assertIsNone(data["library_checked_at"])
                    self.assertEqual(data["library_check_error"], "unavailable")
                else:
                    self.assertTrue(data["library_checked_at"].endswith("+00:00"))
                    self.assertIsNone(data["library_check_error"])
            self.assertEqual(mp.existing_episodes.await_count, 4)
            mp.exists.assert_not_awaited()
            cached.assert_not_awaited()
        with patch.object(services, "moviepilot_enabled", return_value=False):
            data = self.client.get(url).json()["data"]
            self.assertEqual((data["library_state"], data["library_check_error"], data["library_checked_at"]), ("unknown", "disabled", None))

    def test_create_request_persists_detail_snapshot_from_search_result(self):
        self._login_session()
        detail = {
            "tmdb_id": 616037,
            "media_source": "themoviedb",
            "media_id": "616037",
            "media_type": "movie",
            "title": "雷神4",
            "original_title": "Thor: Love and Thunder",
            "year": 2022,
            "overview": "快照简介",
            "poster_url": "https://image.tmdb.org/t/p/w342/poster.jpg",
            "backdrop_url": "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
            "rating": 7.1,
            "genres": ["动作"],
            "directors": [{"name": "导演"}],
            "cast": [{"name": "演员", "character": "角色"}],
        }
        with patch(
            "app.api.portal_requests.services.tmdb_details",
            new=AsyncMock(return_value={"tmdb_id": 616037, "media_type": "movie", "title": "616037"}),
        ):
            response = self.client.post(
                "/api/v1/requests",
                json={
                    "tmdb_id": 616037,
                    "media_id": "616037",
                    "media_source": "themoviedb",
                    "media_type": "movie",
                    "detail": detail,
                    "csrf_token": self._login_session(),
                },
            )
        self.assertEqual(response.status_code, 201, response.text)
        created_id = response.json()["data"]["id"]
        self.assertEqual(response.json()["data"]["title"], "雷神4")
        async def read_row():
            async with SessionLocal() as db:
                return await db.get(MediaRequest, created_id)
        row = asyncio.run(read_row())
        self.assertIsNotNone(row)
        snapshot = json.loads(row.detail_snapshot)
        self.assertEqual(snapshot["title"], "雷神4")
        self.assertEqual(snapshot["poster_url"], detail["poster_url"])

    def test_snapshot_reads_do_not_call_moviepilot(self):
        self._login_session()
        async def set_snapshot():
            async with SessionLocal() as db:
                row = await db.scalar(
                    select(MediaRequest).where(MediaRequest.title == "自己的待处理")
                )
                row.detail_snapshot = json.dumps({
                    "tmdb_id": 101,
                    "media_type": "movie",
                    "title": "数据库电影",
                    "poster_url": "https://example.test/poster.jpg",
                    "overview": "本地快照",
                }, ensure_ascii=False)
                await db.commit()
        asyncio.run(set_snapshot())
        with patch("app.api.portal_requests.services.moviepilot_details", new=AsyncMock(side_effect=AssertionError("unexpected upstream call"))) as upstream:
            lists = self.client.get("/api/v1/requests")
            self.assertEqual(lists.status_code, 200)
            self.assertEqual(lists.json()["data"]["pending"][0]["title"], "数据库电影")
            request_id = lists.json()["data"]["pending"][0]["id"]
            detail = self.client.get(f"/api/v1/requests/{request_id}")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.json()["data"]["poster_url"], "https://example.test/poster.jpg")
            upstream.assert_not_awaited()

    def test_legacy_detail_is_hydrated_once_then_read_from_database(self):
        self._login_session()
        async def request_id():
            async with SessionLocal() as db:
                row = await db.scalar(
                    select(MediaRequest).where(MediaRequest.title == "自己的待处理")
                )
                return row.id
        row_id = asyncio.run(request_id())
        detail = {
            "tmdb_id": 101,
            "media_type": "movie",
            "title": "旧记录电影",
            "poster_url": "https://example.test/legacy.jpg",
            "overview": "回填简介",
        }
        with patch("app.api.portal_requests.services.moviepilot_enabled", return_value=True), patch(
            "app.api.portal_requests.services.moviepilot_details", new=AsyncMock(return_value=detail)
        ) as upstream:
            first = self.client.get(f"/api/v1/requests/{row_id}")
            second = self.client.get(f"/api/v1/requests/{row_id}")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["data"]["title"], "旧记录电影")
        self.assertEqual(second.json()["data"]["title"], "旧记录电影")
        self.assertEqual(upstream.await_count, 1)

    def test_compact_cards_keep_history_ids_and_lazy_seasons_survive_retry(self):
        self._login_session()
        special = {"season_number": 0, "episode_number": 1, "name": "特别篇"}
        snapshot = {
            "title": "快照剧名",
            "episodes_info": [special, {"season_number": 1, "episode_number": 2}],
            "season_info": [{"season_number": 0}, {"season_number": 1}],
            "episode_group": "original",
        }

        async def make_summary():
            async with SessionLocal() as db:
                user = await db.get(ManagedUser, self.user_id)
                row = MediaRequestSummary(
                    server_id=user.server_id, tmdb_id=999, media_type="tv", title="旧剧名",
                    status="in_library", processed_at=utcnow(), detail_snapshot=json.dumps(snapshot),
                )
                db.add(row)
                await db.commit()
                return -row.id

        row_id = asyncio.run(make_summary())
        cards = self.client.get("/api/v1/requests?compact=true")
        self.assertNotIn("这是其他用户的私密备注", cards.text)
        self.assertNotIn("其他服务器记录", cards.text)
        card = next(item for item in cards.json()["data"]["in_library"] if item["id"] == row_id)
        self.assertEqual(card["title"], snapshot["title"])
        self.assertNotIn("episodes_info", card)
        self.assertNotIn("season_info", card)
        url = f"/api/v1/requests/{row_id}"
        rows = [{"episode_number": 2, "name": "第二集"}]
        with patch.object(services, "moviepilot_enabled", return_value=True), patch.object(
            services, "MoviePilotClient"
        ) as client:
            episodes = client.return_value.__aenter__.return_value.season_episodes
            existing = client.return_value.__aenter__.return_value.existing_episodes
            existing.side_effect = [{1: {2}}, {1: {2}}, {1: set()}, {0: {1}}]
            episodes.side_effect = [RuntimeError("private upstream error"), rows]
            failed = self.client.get(f"{url}/season/1")
            self.assertEqual(failed.status_code, 502)
            self.assertFalse(failed.json()["ok"])
            self.assertNotIn("private upstream error", failed.text)
            detail = self.client.get(url).json()["data"]
            self.assertEqual(detail["episodes_info"], snapshot["episodes_info"])
            self.assertEqual(detail["library_episode_numbers"], {"1": [2]})
            for season, row, state in [(1, rows[0], "in_library"), (1, rows[0], "not_in_library"), (0, special, "in_library")]:
                self.assertEqual(self.client.get(f"{url}/season/{season}").json()["data"], [{**row, "library_state": state}])
            self.assertEqual(existing.await_count, 4)
            self.assertEqual(existing.await_args.kwargs["media_id"], "999")
            self.assertEqual(episodes.await_count, 2)
            episodes.assert_awaited_with(999, 1, episode_group="original")

    def test_season_refresh_merges_a_concurrent_snapshot_write(self):
        self._login_session()
        first = [{"episode_number": 1, "name": "第一季"}]
        second = [{"episode_number": 1, "name": "第二季"}]

        async def make_tv():
            async with SessionLocal() as db:
                row = await db.scalar(select(MediaRequest).where(MediaRequest.tmdb_id == 101))
                row.media_type = "tv"
                row.detail_snapshot = json.dumps({"episodes_info": {}})
                await db.commit()
                return row.id

        row_id = asyncio.run(make_tv())

        async def fetch_with_interleaved_write(*args):
            async with SessionLocal() as db:
                row = await db.get(MediaRequest, row_id)
                row.detail_snapshot = json.dumps({"episodes_info": {"2": second}})
                await db.commit()
            return first

        url = f"/api/v1/requests/{row_id}"
        with patch("app.api.portal_requests._season_episodes", side_effect=fetch_with_interleaved_write) as fetch:
            self.assertEqual(self.client.get(f"{url}/season/1").json()["data"], [{**first[0], "library_state": "unknown"}])
            self.assertEqual(self.client.get(f"{url}/season/2").json()["data"], [{**second[0], "library_state": "unknown"}])
            fetch.assert_awaited_once()
        self.assertEqual(self.client.get(url).json()["data"]["episodes_info"], {"1": first, "2": second})

    def test_remote_states_match_actual_numbers_not_positions(self):
        self._login_session()
        url = "/api/v1/requests/tmdb/tv/7/season/1"
        rows = [{"number": 3, "air_date": "2020-01-01"}, {"episode": 6},
                {"episode_number": 8, "air_date": "2099-01-01"}, {},
                {"episode_number": True}, {"episode_number": 6, "season_number": 2}]
        with patch.object(services, "moviepilot_enabled", return_value=True), patch.object(services, "MoviePilotClient") as factory:
            mp = factory.return_value.__aenter__.return_value
            mp.season_episodes.return_value = rows
            for result, first, second in [({1: {1, 6}}, "not_in_library", "in_library"),
                                          ({}, "not_in_library", "not_in_library"),
                                          (None, "unknown", "unknown"),
                                          (services.MoviePilotError("offline"), "unknown", "unknown")]:
                mp.existing_episodes.side_effect = [result]
                data = self.client.get(url).json()["data"]
                self.assertEqual([r["library_state"] for r in data], [first, second, "not_aired", "unknown", "unknown", "unknown"])

    def test_tv_history_requires_verified_aired_gaps_before_subscribing(self):
        token = self._login_session()
        async def history():
            async with SessionLocal() as db:
                user = await db.get(ManagedUser, self.user_id)
                db.add(MediaRequestSummary(server_id=user.server_id, tmdb_id=999, media_type="tv",
                                           title="剧集", status="in_library", processed_at=utcnow()))
                await db.commit()
        asyncio.run(history())
        detail = {"tmdb_id": 999, "media_type": "tv", "title": "剧集", "library_episode_numbers": {"1": [1, 3]}}
        def submit(seasons):
            return self.client.post("/api/v1/requests", json={"csrf_token": token, "media_type": "tv", "tmdb_id": 999,
                                                              "seasons": seasons, "detail": {"library_episode_numbers": {}}})
        with patch.object(services, "moviepilot_enabled", return_value=True), patch.object(services, "MoviePilotClient") as factory, patch.object(
            services, "moviepilot_details", new=AsyncMock(return_value=detail)
        ), patch.object(services, "_safe_notify", new=AsyncMock()):
            mp = factory.return_value.__aenter__.return_value
            mp.subscribe.return_value = 123
            mp.season_episodes.return_value = [{"episode_number": 1}, {"episode_number": 3}, {"episode_number": 4, "air_date": "2099-01-01"}]
            for seasons in [[], [False], [-1], [1.5], [1]]:
                self.assertEqual(submit(seasons).status_code, 400)
            mp.subscribe.assert_not_awaited()
            mp.season_episodes.return_value.append({"episode_number": 2, "air_date": "2020-02-02"})
            result = submit([1, 1])
            self.assertEqual(result.status_code, 201, result.text)
            self.assertEqual(result.json()["data"]["season_numbers"], [1])
            self.assertEqual(submit([1]).status_code, 400)
            mp.subscribe.assert_awaited_once()
            self.assertEqual(mp.subscribe.await_args.kwargs["season"], 1)

    def test_search_seasons_require_login_and_distinguish_empty_from_failure(self):
        url = "/api/v1/requests/tmdb/tv/7/season/1"
        self.assertEqual(self.client.get(url).status_code, 401)
        self._login_session()
        with patch.object(services, "moviepilot_enabled", return_value=False), patch.object(
            services, "TmdbClient"
        ) as client:
            episodes = client.return_value.__aenter__.return_value.season_episodes
            episodes.side_effect = [TimeoutError(), []]
            self.assertEqual(self.client.get(url).status_code, 502)
            self.assertEqual(self.client.get(url).json(), {"ok": True, "data": [], "error": None})
            episodes.assert_awaited_with(7, 1)

    def test_add_request_season_requires_csrf_and_delegates_to_service(self):
        self._login_session()

        async def make_tv_request():
            async with SessionLocal() as db:
                user = await db.get(ManagedUser, self.user_id)
                row = MediaRequest(
                    server_id=user.server_id,
                    managed_user_id=self.user_id,
                    tmdb_id=9001,
                    media_type="tv",
                    title="测试剧",
                    status="pending",
                    season_numbers="[]",
                )
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        row = asyncio.run(make_tv_request())
        csrf_token = self.client.get("/api/v1/account").json()["data"]["csrf_token"]
        with patch(
            "app.api.portal_requests.services.add_media_request_season",
            new=AsyncMock(return_value=row),
        ) as add_season:
            response = self.client.post(
                f"/api/v1/requests/{row.id}/season/2",
                json={"csrf_token": csrf_token},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        add_season.assert_awaited_once()
        self.assertEqual(add_season.await_args.args[2:], (row.id, 2))


if __name__ == "__main__":
    unittest.main()
