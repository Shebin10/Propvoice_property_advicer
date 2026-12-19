import struct
from typing import Any

from fastapi.testclient import TestClient
from pydantic import SecretStr

import skyline.voice as voice
from skyline.core.config import Settings
from skyline.main import app
from skyline.providers.live import Pcm24ToMulaw8, mulaw_to_pcm, pcm_to_mulaw


def test_audio_conversion_and_resampling() -> None:
    pcm = struct.pack("<6h", 0, 1000, -1000, 2000, -2000, 0)
    encoded = pcm_to_mulaw(pcm)
    decoded = struct.unpack("<6h", mulaw_to_pcm(encoded))
    assert all(abs(a - b) < 150 for a, b in zip(struct.unpack("<6h", pcm), decoded, strict=True))
    converter = Pcm24ToMulaw8()
    assert converter.feed(pcm[:5]) == b""
    assert len(converter.feed(pcm[5:])) == 2


def test_simulated_media_stream() -> None:
    with TestClient(app) as client, client.websocket_connect("/ws/media") as socket:
        socket.send_json({"event": "connected"})
        socket.send_json(
            {"event": "start", "start": {"streamSid": "stream-1", "callSid": "call-1"}}
        )
        socket.send_json({"event": "text", "text": "Find 2 bedroom apartments in JVC for rent"})
        events = []
        for _ in range(250):
            event = socket.receive_json()
            events.append(event["event"])
            if event["event"] == "mark":
                socket.send_json({"event": "mark", "mark": event["mark"]})
                break
        socket.send_json({"event": "stop"})
    assert "transcript" in events
    assert "clear" in events


def test_live_phone_webhook_returns_stream(monkeypatch: Any) -> None:
    settings = Settings(provider_mode="live", public_host="example.test")
    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    with TestClient(app) as client:
        response = client.post("/voice/incoming")
    assert response.status_code == 200
    assert "wss://example.test/ws/media" in response.text


def test_browser_recording_transcription(monkeypatch: Any) -> None:
    settings = Settings(
        provider_mode="live",
        openai_api_key=SecretStr("example"),
        deepgram_api_key=SecretStr(""),
    )
    monkeypatch.setattr(voice, "get_settings", lambda: settings)

    async def transcribe(key: str, audio: bytes) -> str:
        assert key == "example"
        assert audio[8:12] == b"WAVE"
        return "Find a home"

    monkeypatch.setattr(voice, "transcribe_wav", transcribe)
    with TestClient(app) as client:
        response = client.post("/api/voice/transcribe", content=b"RIFF0000WAVEdata")
        assert response.json() == {"text": "Find a home"}
        assert client.post("/api/voice/transcribe", content=b"invalid").status_code == 400
