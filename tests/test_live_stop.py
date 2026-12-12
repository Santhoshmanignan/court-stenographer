import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, mock

from app import gemini_service


class LiveStopTests(IsolatedAsyncioTestCase):
    async def test_stop_delivers_delayed_final_before_completion(self):
        end_of_audio = asyncio.Event()
        session = mock.Mock()

        async def send_audio(**frame):
            if frame.get("audio_stream_end"):
                end_of_audio.set()

        async def receive():
            await end_of_audio.wait()
            await asyncio.sleep(0.02)
            yield SimpleNamespace(server_content=SimpleNamespace(
                input_transcription=SimpleNamespace(text="Test dictation."),
                turn_complete=True,
            ))
            await asyncio.Event().wait()

        session.send_realtime_input = mock.AsyncMock(side_effect=send_audio)
        session.receive = receive
        socket = mock.Mock()
        socket.receive = mock.AsyncMock(side_effect=[
            {"type": "websocket.receive", "bytes": b"\x00\x01"},
            {"type": "websocket.receive", "text": '{"type":"stop"}'},
        ])
        socket.send_json = mock.AsyncMock()
        with mock.patch.object(gemini_service.genai, "Client") as client:
            client.return_value.aio.live.connect.return_value.__aenter__.return_value = session
            await asyncio.wait_for(gemini_service.run_live_transcribe_bridge(socket, "test"), 2)
        messages = [call.args[0] for call in socket.send_json.await_args_list]
        self.assertEqual([message["type"] for message in messages], ["ready", "final", "done"])
        self.assertEqual(messages[1]["text"], "Test dictation.")
