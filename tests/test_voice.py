import struct

from fastapi.testclient import TestClient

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
