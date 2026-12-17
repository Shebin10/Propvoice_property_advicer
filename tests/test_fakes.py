import pytest

from skyline.providers.fakes import FakeEmbedder, FakeLanguageModel, FakeSmsSender


@pytest.mark.asyncio
async def test_fake_embedder_is_deterministic() -> None:
    assert await FakeEmbedder().embed(["abc", "x"]) == [[3.0, 0.0, 0.0], [1.0, 0.0, 0.0]]


@pytest.mark.asyncio
async def test_fake_language_model_streams_text() -> None:
    tokens = [part async for part in FakeLanguageModel().stream("hello")]
    assert len(tokens) == 1
    assert "Skyline" in tokens[0]


@pytest.mark.asyncio
async def test_fake_sms_returns_mock_id() -> None:
    assert await FakeSmsSender().send("+971500000000", "Hello") == "mock-message-id"
