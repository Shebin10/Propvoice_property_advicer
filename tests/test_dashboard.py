from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from skyline.main import app


def test_dashboard_uses_application_api(monkeypatch: Any) -> None:
    with TestClient(app) as client:

        def request(method: str, url: str, **kwargs: Any) -> httpx.Response:
            kwargs.pop("timeout", None)
            return client.request(method, url, **kwargs)

        monkeypatch.setattr(httpx, "request", request)
        path = Path(__file__).resolve().parents[1] / "src/skyline/dashboard.py"
        dashboard = AppTest.from_file(path).run(timeout=30)
        assert not dashboard.exception
        assert dashboard.title[0].value == "Skyline Properties Dubai"
        next(button for button in dashboard.button if button.label == "Search").click().run(
            timeout=30
        )
        assert not dashboard.exception
        assert any("SKY-" in caption.value for caption in dashboard.caption)
        start = next(button for button in dashboard.button if button.label == "Start voice session")
        start.click().run(timeout=30)
        assert not dashboard.exception
        next(field for field in dashboard.text_input if field.label == "Caller message").set_value(
            "Two bedroom apartment in JVC for rent"
        )
        next(button for button in dashboard.button if button.label == "Send message").click().run(
            timeout=30
        )
        assert not dashboard.exception
        end = next(button for button in dashboard.button if button.label == "End voice session")
        end.click().run(timeout=30)
        assert not dashboard.exception
        assert any("Session ended" in message.value for message in dashboard.success)
