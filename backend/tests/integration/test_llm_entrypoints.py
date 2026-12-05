import asyncio

import httpx
import pytest

from documind.application.llm import Completion, GenerationError, Generator, Message, Usage
from documind.cli import chat
from documind.main import create_app
from documind.presentation.generation import generator_dependency


class Fake:
    name = model = "fake"

    def __init__(self, *, fail=False, slow=False):
        self.calls = []
        self.fail = fail
        self.slow = slow
        self.closed = 0

    async def events(self, messages, schema):
        self.calls.append(list(messages))
        try:
            if self.slow:
                await asyncio.sleep(1)
            yield '{"answer":"hello"}' if schema else "hel"
            if self.fail:
                raise GenerationError("provider_unavailable", retryable=True)
            if not schema:
                yield "lo"
            yield Completion(Usage(input_tokens=5, output_tokens=1))
        finally:
            self.closed += 1


def test_stream_failure_and_deadline():
    async def run():
        for fake, code in [
            (Fake(fail=True), "provider_unavailable"),
            (Fake(slow=True), "provider_timeout"),
        ]:
            pieces = []
            with pytest.raises(GenerationError, match=code):
                async for piece in Generator(fake, 0.05, 2).stream([Message("user", "hi")]):
                    pieces.append(piece)
            assert pieces == ([] if fake.slow else ["hel"])
            assert len(fake.calls) == fake.closed == 1

    asyncio.run(run())


@pytest.mark.parametrize("json_mode", [True, False])
def test_chat_history_and_reset(json_mode, monkeypatch, capsys):
    prompts = iter(["first", "second", "/reset", "third", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(prompts))
    fake = Fake()
    asyncio.run(chat(Generator(fake, 1, 0), json_mode))
    assert "hello" in capsys.readouterr().out
    assert [m.role for m in fake.calls[1]] == ["system", "user", "assistant", "user"]
    assert fake.calls[2] == [fake.calls[0][0], Message("user", "third")]


@pytest.mark.parametrize(
    ("env", "enabled", "expected"),
    [("production", "true", 404), ("development", "false", 404), ("development", "true", 200)],
)
def test_dev_route(env, enabled, expected, monkeypatch):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.setenv("DEV_GENERATION_ENABLED", enabled)

    async def run():
        app = create_app()
        fake = Fake()
        app.dependency_overrides[generator_dependency] = lambda: Generator(fake, 1, 0)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            url = "/api/v1/dev/generate"
            response = await http.post(url, json={"prompt": "hello", "mode": "json"})
            assert response.status_code == expected
            if expected == 200:
                assert response.json() == {
                    "value": {"answer": "hello"},
                    "usage": {"input_tokens": 5, "output_tokens": 1},
                }
                assert (await http.post(url, json={"prompt": " "})).status_code == 422
                fake.fail = True
                error = await http.post(url, json={"prompt": "hello"})
                assert error.status_code == 503
                assert error.json()["error"] == {
                    "code": "provider_unavailable",
                    "request_id": error.headers["x-request-id"],
                }
            else:
                assert url not in app.openapi()["paths"]

    asyncio.run(run())
