import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app import scheduler, services
from app.main import app
from app.models import ActionLog, Base, ManagedUser, PlaybackRecord, Server
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.webhook import emby_webhook
from starlette.requests import Request


class _PlaybackDb:
    def __init__(self):
        self.rows = []
        self.commits = 0
        self.new = []

    def add(self, value):
        self.rows.append(value)

    async def scalar(self, _statement):
        return None

    async def commit(self):
        self.commits += 1


class _ScalarRows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _PollDb(_PlaybackDb):
    def __init__(self, server):
        super().__init__()
        self.server = server
        self.dirty = []
        self.deleted = []

    async def scalars(self, statement):
        return _ScalarRows([self.server] if statement.column_descriptions[0]["entity"] is Server else [])


class _FakeEmbyClient:
    def __init__(self, sessions):
        self.sessions = sessions

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def list_sessions(self):
        return self.sessions.pop(0)


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        services._playback_cache.clear()
        services._deleted_playback_users.clear()
        scheduler.live_cache = []

    async def asyncTearDown(self):
        services._playback_cache.clear()
        services._deleted_playback_users.clear()
        scheduler.live_cache = []

    def test_route_is_admin_only(self):
        from app.portal_main import app as portal_app

        admin_paths = {route.path for route in app.routes}
        portal_paths = {route.path for route in portal_app.routes}
        self.assertIn("/webhook", admin_paths)
        self.assertNotIn("/webhook", portal_paths)

    def test_dockerfile_does_not_run_periodic_health_probe(self):
        dockerfile = Path(__file__).resolve().parents[1] / "Dockerfile"
        self.assertNotIn("HEALTHCHECK", dockerfile.read_text(encoding="utf-8"))

    def test_scheduler_has_no_stale_playback_job(self):
        scheduler_source = Path(__file__).resolve().parents[1] / "app/scheduler.py"
        source = scheduler_source.read_text(encoding="utf-8")
        self.assertNotIn("stale_playback", source)
        self.assertNotIn("_stale_playback_job", source)

    async def test_invalid_token_is_rejected_before_payload_or_database_access(self):
        body = b'{"Event":"PlaybackStart"}'

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "path": "/webhook",
                "raw_path": b"/webhook",
                "query_string": b"token=wrong",
                "headers": [],
                "client": ("127.0.0.1", 1),
                "server": ("test", 8000),
                "scheme": "http",
            },
            receive,
        )
        response = await emby_webhook(request, None)
        self.assertEqual(response.status_code, 401)

    async def test_valid_test_event_is_visible_at_info_without_payload_logging(self):
        body = b'{"Event":"Test","secret":"raw-secret"}'

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "path": "/webhook",
                "raw_path": b"/webhook",
                "query_string": b"token=embyapex",
                "headers": [],
                "client": ("127.0.0.1", 1),
                "server": ("test", 8000),
                "scheme": "http",
            },
            receive,
        )
        with self.assertLogs("app.webhook", level="INFO") as captured:
            response = await emby_webhook(request, None)
        self.assertEqual(response.status_code, 200)
        self.assertIn("事件已忽略", "\n".join(captured.output))
        self.assertNotIn("raw-secret", "\n".join(captured.output))

    async def test_playback_event_is_acknowledged_without_processing(self):
        body = b'{"Event":"PlaybackStart","Session":{"Id":"s1"}}'

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "path": "/webhook",
                "raw_path": b"/webhook",
                "query_string": b"token=embyapex",
                "headers": [],
                "client": ("127.0.0.1", 1),
                "server": ("test", 8000),
                "scheme": "http",
            },
            receive,
        )
        server = Server(id=1, name="main", base_url="http://emby.local", api_key_encrypted="x")
        with patch("app.webhook._resolve_server", new=AsyncMock(return_value=server)):
            with patch("app.webhook.services.process_webhook_event", new=AsyncMock()) as process:
                response = await emby_webhook(request, None)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.body)["data"], {"event": "start", "active": False, "ended": 0})
        process.assert_not_awaited()
        self.assertEqual(scheduler.live_cache, [])

    async def test_active_poll_ends_missing_sessions_and_flushes_history(self):
        server = Server(
            id=1,
            name="main",
            base_url="http://emby.local",
            api_key_encrypted="x",
            enabled=True,
        )
        session = {
            "Id": "s1",
            "UserId": "u1",
            "UserName": "alice",
            "Client": "Web",
            "DeviceName": "Browser",
            "NowPlayingItem": {
                "Id": "m1",
                "Name": "Movie",
                "Type": "Movie",
                "RunTimeTicks": 10000000,
            },
            "PlayState": {"PositionTicks": 0, "IsPaused": False},
        }
        db = _PollDb(server)
        fake = _FakeEmbyClient([[session], []])
        with patch("app.services.client_for", return_value=fake):
            first = await services.poll_sessions_by_server(db)
            second = await services.poll_sessions(db)
        self.assertEqual(len(first.live), 1)
        self.assertEqual(first.successful_server_ids, {1})
        self.assertEqual(second, [])
        self.assertEqual(len(db.rows), 1)
        self.assertEqual(db.rows[0].username, "alice")
        self.assertEqual(db.commits, 1)

    def test_event_classifier_and_payload_normalization(self):
        payload = {
            "Event": "PlaybackStart",
            "User": {"Id": "u1", "Name": "alice"},
            "Session": {
                "Id": "s1",
                "Client": "iOS",
                "DeviceName": "Phone",
                "DeviceId": "d1",
            },
            "Item": {"Id": "m1", "Name": "Movie", "Type": "Movie", "RunTimeTicks": 100},
            "PlaybackInfo": {"PositionTicks": 10, "PlayMethod": "DirectPlay"},
        }
        self.assertEqual(services.webhook_event_kind(payload), "start")
        normalized = services.normalize_webhook_session(payload, kind="start")
        self.assertEqual(normalized["Id"], "s1")
        self.assertEqual(normalized["UserId"], "u1")
        self.assertEqual(normalized["NowPlayingItem"]["Id"], "m1")
        self.assertEqual(normalized["PlayState"]["PositionTicks"], 10)
        self.assertEqual(services.webhook_event_kind({"Event": "PlaybackPause"}), "pause")
        self.assertEqual(services.webhook_event_kind({"Event": "PlaybackUnpause"}), "resume")
        self.assertEqual(services.webhook_event_kind({"Event": "PlaybackStop"}), "stop")

    async def test_start_progress_and_stop_flush_once(self):
        db = _PlaybackDb()
        server = Server(id=1, name="main", base_url="http://emby.local", api_key_encrypted="x")
        start = {
            "Event": "playback.start",
            "User": {"Id": "u1", "Name": "alice"},
            "Session": {"Id": "s1", "Client": "Web", "DeviceName": "Browser"},
            "Item": {"Id": "m1", "Name": "Movie", "Type": "Movie", "RunTimeTicks": 10000000},
            "PlaybackInfo": {"PositionTicks": 0, "PlayMethod": "DirectPlay"},
        }
        result = await services.process_webhook_event(db, server, start)
        self.assertEqual(result["kind"], "start")
        self.assertEqual(len(db.rows), 0)
        progress = dict(start)
        progress["Event"] = "PlaybackProgress"
        progress["PlaybackInfo"] = {"PositionTicks": 5000000, "PlayMethod": "DirectPlay"}
        await services.process_webhook_event(db, server, progress)
        self.assertEqual(len(db.rows), 0)
        pause = dict(progress)
        pause["Event"] = "PlaybackPause"
        await services.process_webhook_event(db, server, pause)
        resume = dict(progress)
        resume["Event"] = "PlaybackUnpause"
        await services.process_webhook_event(db, server, resume)
        self.assertEqual(len(db.rows), 0)
        self.assertEqual(db.commits, 0)
        stop = dict(start)
        stop["Event"] = "PlaybackStop"
        result = await services.process_webhook_event(db, server, stop)
        self.assertEqual(result["kind"], "stop")
        self.assertEqual(len(db.rows), 1)
        self.assertEqual(db.commits, 1)


class PlaybackPollTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(services, "_playback_cache", {}))
        self.enterContext(patch.object(services, "_pending_playback", {}))
        self.enterContext(patch.object(services, "_deleted_playback_users", set()))
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.db = await self.enterAsyncContext(async_sessionmaker(engine, expire_on_commit=False)())
        self.server = Server(id=1, name="main", base_url="http://emby.local", api_key_encrypted="x")
        self.user = ManagedUser(server_id=1, emby_user_id="u", username="alice")
        self.db.add_all([self.server, self.user])
        await self.db.commit()

    @staticmethod
    def session(item="episode-1", sid="s"):
        return {"Id": sid, "UserId": "u", "Client": "Web", "NowPlayingItem": {"Id": item, "Name": item}}

    async def test_switch_and_replay_get_distinct_history_keys_after_retry(self):
        client = _FakeEmbyClient([[self.session()], [self.session("episode-2")],
                                  [self.session("episode-2")], [self.session()], []])
        with patch.object(services, "client_for", return_value=client):
            await services.poll_sessions(self.db)
            first = services._playback_cache[(1, "s", "episode-1")]
            first.watched_seconds = 7
            with patch.object(self.db, "commit", side_effect=RuntimeError("write failed")):
                with self.assertRaisesRegex(RuntimeError, "write failed"):
                    await services.poll_sessions(self.db)
            self.assertIs(services._playback_cache[(1, "s", "episode-1")], first)
            for _ in range(3):
                await services.poll_sessions(self.db)
        rows = (await self.db.scalars(select(PlaybackRecord).order_by(PlaybackRecord.id))).all()
        self.assertEqual([row.item_id for row in rows], ["episode-1", "episode-2", "episode-1"])
        self.assertEqual(len({row.session_key for row in rows}), 3)
        self.assertEqual(await self.db.scalar(select(ManagedUser.total_playback_seconds)), 7)
        self.assertFalse(services._playback_cache)

    async def test_immediate_replay_does_not_reopen_uncommitted_history(self):
        client = _FakeEmbyClient([[self.session()], [], [self.session()], []])
        with patch.object(services, "client_for", return_value=client):
            await services.poll_sessions(self.db)
            first = services._playback_cache[(1, "s", "episode-1")]
            with patch.object(self.db, "commit", side_effect=RuntimeError("write failed")):
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError, "write failed"):
                        await services.poll_sessions(self.db)
            replay = services._playback_cache[(1, "s", "episode-1")]
            self.assertNotEqual(first.session_key, replay.session_key)
            self.assertLessEqual(first.ended_at, replay.started_at)
            await services.poll_sessions(self.db)
        rows = (await self.db.scalars(select(PlaybackRecord).order_by(PlaybackRecord.id))).all()
        self.assertEqual([row.session_key for row in rows], [first.session_key, replay.session_key])
        self.assertEqual(services.as_utc(rows[0].ended_at), first.ended_at)
        self.assertEqual(await services.flush_playback_cache(self.db), 0)

    async def test_shutdown_and_webhook_retain_entries_on_write_failure(self):
        await services._record_playback(self.db, self.server, self.session())
        stop = {"Event": "PlaybackStop", "Session": {"Id": "s"}}
        with patch.object(self.db, "commit", side_effect=RuntimeError("write failed")):
            with self.assertRaises(RuntimeError):
                await services.process_webhook_event(self.db, self.server, stop)
            with self.assertRaises(RuntimeError):
                await services.flush_playback_cache(self.db)
        self.assertEqual(await services.flush_playback_cache(self.db), 1)
        self.assertEqual(await services.flush_playback_cache(self.db), 0)

    async def test_bounded_poll_isolates_errors_and_batches_policy_queries(self):
        self.db.add_all([Server(id=i, name=str(i), base_url="http://emby.local", api_key_encrypted="x")
                         for i in range(2, 7)])
        self.user.client_policy_mode = "block"
        self.user.client_policy_list = "Web"
        await self.db.commit()
        failed = await self.db.get(Server, 2)
        await services._record_playback(self.db, failed, self.session())
        active = peak = 0
        lock_states = []

        async def fetch(server):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            lock_states.append(services._playback_lock.locked())
            await asyncio.sleep(0)
            active -= 1
            if server.id == 2:
                raise services.EmbyError("offline")
            if server.id == 3:
                return [{"NowPlayingItem": "invalid"}]
            if server.id == 4:
                async with services._playback_lock:
                    services._deleted_playback_users.add((4, "u"))
            return [self.session(), self.session(sid="other")]

        stop = AsyncMock()

        def client_for(server):
            client = _FakeEmbyClient([])
            client.list_sessions = lambda: fetch(server)
            client.send_message = AsyncMock()
            client.stop_playback = stop
            return client

        with patch.object(services, "client_for", client_for), patch.object(services, "_safe_notify"), \
             patch.object(self.db, "scalars", wraps=self.db.scalars) as queries, self.assertLogs("app.services"):
            result = await asyncio.wait_for(services.poll_sessions_by_server(self.db), timeout=3)
        self.assertEqual(peak, 4)
        self.assertFalse(any(lock_states))
        self.assertEqual(queries.await_count, 2)  # 服务器列表 + 全部会话策略
        self.assertEqual(result.enabled_server_ids, set(range(1, 7)))
        self.assertEqual(result.successful_server_ids, {1, 4, 5, 6})
        self.assertEqual({entry.server_id for entry in result.live}, {1, 5, 6})
        self.assertIn((2, "s", "episode-1"), services._playback_cache)
        self.assertNotIn((4, "s", "episode-1"), services._playback_cache)
        self.assertEqual([entry.server_id for entry in result.live if entry.blocked_reason], [1, 1])
        self.assertEqual(stop.await_count, 2)
        self.assertEqual(len((await self.db.scalars(select(ActionLog))).all()), 2)


if __name__ == "__main__":
    unittest.main()
