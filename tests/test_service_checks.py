import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, mock

from app import workspace


class ServiceChecks(IsolatedAsyncioTestCase):
    async def check(self, kind):
        request = SimpleNamespace(json=mock.AsyncMock(return_value={"kind": kind}))
        settings = {"local_only": False, "resolved_api_key": "fake-key", "text_model": "selected"}
        with mock.patch.object(workspace.storage, "get_settings_raw", return_value=settings):
            response = await workspace.test_model(request)
        return json.loads(response.body)["message"]

    async def test_text_checks_keep_client_open_in_worker(self):
        for kind, model in (("key", workspace.gemini.FAST_MODEL), ("text", "selected")):
            with self.subTest(kind=kind), mock.patch.object(workspace.genai, "Client") as factory:
                owner = factory.return_value
                client = owner.__enter__.return_value

                def respond(**kwargs):
                    owner.__exit__.assert_not_called()
                    self.assertEqual(kwargs["model"], model)
                    self.assertFalse(kwargs["store"])
                    return SimpleNamespace(output_text="OK")

                client.interactions.create.side_effect = respond
                self.assertEqual(await self.check(kind), "Text received.")
                owner.__exit__.assert_called_once()

    async def test_live_connection_closes_before_clients(self):
        with mock.patch.object(workspace.genai, "Client") as factory:
            owner = factory.return_value
            aio = owner.__enter__.return_value.aio
            aio.__aenter__.return_value = mock.MagicMock()
            connection = aio.__aenter__.return_value.live.connect
            events = []
            connection.return_value.__aexit__.side_effect = lambda *_: events.append("live")
            aio.__aexit__.side_effect = lambda *_: events.append("async")
            owner.__exit__.side_effect = lambda *_: events.append("owner")
            self.assertEqual(await self.check("live"), "Live connection opened.")
            self.assertEqual(events, ["live", "async", "owner"])
