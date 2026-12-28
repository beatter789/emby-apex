import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.moviepilot import MoviePilotClient, MoviePilotError, _TOKEN_CACHE


class MoviePilotLoginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(_TOKEN_CACHE, clear=True))
        self.client = MoviePilotClient(url="https://mp.test", username="tester", password="sample-secret")
        self.client._client = AsyncMock(spec=httpx.AsyncClient)

    async def test_http_errors_use_safe_specific_messages(self):
        for status, headers, hint in [
            (401, {}, "用户名和密码"),
            (401, {"X-MFA-Required": "true"}, "二次验证"),
            (429, {"Retry-After": "45"}, "45 秒后重试"),
            (429, {"Retry-After": "sample-secret"}, "稍后重试"),
            (302, {}, "重定向"),
            (403, {}, "拒绝"),
            (404, {}, "登录接口"),
            (422, {}, "HTTP 422"),
            (502, {}, "反向代理"),
        ]:
            with self.subTest(status=status, hint=hint):
                self.client._client.post.return_value = httpx.Response(
                    status, headers=headers, json={"detail": "sample-secret"}
                )
                with self.assertRaisesRegex(MoviePilotError, hint) as caught:
                    await self.client.test_connection()
                self.assertIn(f"HTTP {status}", str(caught.exception))
                self.assertNotIn("sample-secret", str(caught.exception))
        self.assertFalse(_TOKEN_CACHE)

    async def test_bad_responses_and_transport_failures(self):
        for result, hint in [
            (httpx.Response(200, text="<html>proxy</html>"), "JSON"),
            (httpx.Response(200, json={"access_token": " "}), "access_token"),
            (httpx.Response(200, json={"access_token": [1]}), "access_token"),
            (httpx.ReadTimeout("timeout"), "超时"),
            (httpx.ConnectError("offline"), "无法连接"),
        ]:
            with self.subTest(hint=hint):
                self.client._client.post.side_effect = [result]
                with self.assertRaisesRegex(MoviePilotError, hint):
                    await self.client.test_connection()

    async def test_late_unauthorized_response_preserves_refreshed_token(self):
        self.client._token = "expired"
        self.client._client.post.return_value = httpx.Response(200, json={"access_token": "fresh"})
        refreshed = asyncio.Event()

        async def respond(method, url, *, headers, params):
            if headers["Authorization"] == "Bearer expired":
                if params["title"] == "slow":
                    await refreshed.wait()
                return httpx.Response(401, request=httpx.Request(method, url))
            refreshed.set()
            return httpx.Response(200, request=httpx.Request(method, url), json=[])

        self.client._client.request.side_effect = respond
        async with asyncio.timeout(2):
            await asyncio.gather(self.client.search_media("slow"), self.client.search_media("fast"))
        self.assertEqual(self.client._client.request.await_count, 4)
        self.client._client.post.assert_awaited_once()
        self.assertEqual(_TOKEN_CACHE[(self.client.base, "tester")][0], "fresh")

    async def test_normal_requests_still_cache_the_token(self):
        self.client._client.post.return_value = httpx.Response(200, json={"access_token": "portal-token"})
        self.client._client.request.return_value = httpx.Response(
            200, json=[], request=httpx.Request("GET", "https://mp.test/api/v1/media/search")
        )
        await self.client.search_media("title")
        await self.client.search_media("title")
        self.client._client.post.assert_awaited_once()
        self.assertEqual(self.client._client.request.await_args.kwargs["headers"]["Authorization"], "Bearer portal-token")
        self.assertEqual(_TOKEN_CACHE[(self.client.base, "tester")][0], "portal-token")


class MoviePilotEpisodeApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_episode_groups_accepts_native_list_and_wrapped_payload(self):
        client = object.__new__(MoviePilotClient)
        request = AsyncMock(side_effect=[
            [{"id": "group-1", "name": "Aired Order"}],
            {"results": [{"id": "group-2"}]},
        ])
        client._request = request

        self.assertEqual(await client.episode_groups(325709), [{"id": "group-1", "name": "Aired Order"}])
        self.assertEqual(await client.episode_groups("325709"), [{"id": "group-2"}])
        self.assertEqual(request.await_args_list[0].args, ("GET", "media/groups/325709"))
        self.assertEqual(request.await_args_list[1].args, ("GET", "media/groups/325709"))

    async def test_search_hit_is_not_a_library_hit(self):
        client = MoviePilotClient(url="https://mp.test", username="tester", password="test")
        client._token = "test"
        client._client = AsyncMock(spec=httpx.AsyncClient)
        movie = {"title": "沙丘3", "media_id": "1170608", "media_source": "themoviedb", "year": 2026}
        client._client.request.side_effect = [
            httpx.Response(200, request=httpx.Request("GET", client.base + path), json={"success": True, "data": data})
            for path, data in [("/media/search", [movie]), ("/mediaserver/exists", {"item": {}})]
        ]
        result, = await client.search_media("沙丘3")
        self.assertIs(await client.exists(mtype="电影", **result), False)
        call = client._client.request.await_args
        self.assertEqual(call.args, ("GET", client.base + "/mediaserver/exists"))
        self.assertEqual(call.kwargs["params"], {"mtype": "电影", **movie})

    async def test_remote_episode_numbers_require_a_valid_mapping(self):
        client = object.__new__(MoviePilotClient)
        for data, expected in [
            ({}, {}), ({"0": []}, {0: set()}),
            ({"1": [1, "3", 3, 6]}, {1: {1, 3, 6}}),
            ({"error": "unavailable"}, None), ({"1": {}}, None),
            ({"1": [False]}, None), ({"1": [1.5]}, None),
            ({"1": [0]}, None), ({"-1": [1]}, None), (None, None),
        ]:
            with self.subTest(data=data):
                client._request = AsyncMock(return_value=data)
                result = await client.existing_episodes(media_source="tmdb", media_id="1396", season=0)
                self.assertEqual(result, expected)
                self.assertEqual(client._request.await_args.kwargs["json"]["season"], 0)

    async def test_exists_requires_a_library_item_id(self):
        client = object.__new__(MoviePilotClient)
        for data, expected in [
            ({"item": {"id": "emby-item-1", "server": "library"}}, True),
            ({"item": {"id": 42}}, True),
            ({"item": None}, False),
            ({"item": {"name": "missing id"}}, None),
            ({"item": {"id": "  "}}, None),
            ({"item": {"id": True}}, None),
            ({"item": []}, None),
            ({}, None),
        ]:
            with self.subTest(data=data):
                client._request = AsyncMock(return_value=data)
                result = await client.exists(mtype="电影", media_source="themoviedb", media_id="123")
                self.assertIs(result, expected)

    async def test_detail_qualifies_bare_provider_ids(self):
        client = object.__new__(MoviePilotClient)
        request = AsyncMock(return_value={"title": "剧集"})
        client._request = request

        self.assertEqual(await client.detail("tmdb", "325709", "电视剧"), {"title": "剧集"})
        self.assertEqual(request.await_args.kwargs, {"params": {"media_source": "themoviedb", "type_name": "电视剧"}})
        self.assertEqual(request.await_args.args, ("GET", "media/tmdb%3A325709"))

    async def test_group_seasons_and_season_episodes_use_v3_paths(self):
        client = object.__new__(MoviePilotClient)
        request = AsyncMock(side_effect=[
            [{"season_number": 1, "episode_count": 8}],
            {"episodes": [{"episode_number": 1, "name": "Pilot"}]},
        ])
        client._request = request

        self.assertEqual(await client.group_seasons("group/1"), [{"season_number": 1, "episode_count": 8}])
        self.assertEqual(
            await client.season_episodes(325709, 1, episode_group="group-1"),
            [{"episode_number": 1, "name": "Pilot"}],
        )
        self.assertEqual(request.await_args_list[0].args, ("GET", "media/group/seasons/group%2F1"))
        self.assertEqual(request.await_args_list[1].args, ("GET", "tmdb/325709/1"))
        self.assertEqual(request.await_args_list[1].kwargs, {"params": {"episode_group": "group-1"}})

    async def test_delete_subscription_uses_v3_delete_endpoint(self):
        client = object.__new__(MoviePilotClient)
        request = AsyncMock(return_value=None)
        client._request = request

        await client.delete_subscription("42")

        request.assert_awaited_once_with("DELETE", "subscribe/42")

    async def test_delete_subscription_rejects_invalid_ids(self):
        client = object.__new__(MoviePilotClient)
        client._request = AsyncMock()

        with self.assertRaisesRegex(Exception, "订阅 ID 无效"):
            await client.delete_subscription(0)
        with self.assertRaisesRegex(Exception, "订阅 ID 无效"):
            await client.delete_subscription("not-an-id")
        client._request.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
