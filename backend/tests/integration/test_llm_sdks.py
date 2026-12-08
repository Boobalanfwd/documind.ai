import asyncio
import json
from contextlib import asynccontextmanager
from secrets import token_hex

import httpx
import httpx2
import ollama
import openai
import pytest

from documind.application.llm import Answer, GenerationError, Generator, Message
from documind.infrastructure.llm import OllamaProvider, OpenAIProvider, open_generator
from documind.infrastructure.settings import LLMSettings


@asynccontextmanager
async def mock_provider(name, chunks, *, statuses=(), retries=0):
    requests = []
    responses = iter(statuses)
    transport_module = httpx2 if name != "ollama" else httpx

    def handle(request):
        requests.append(json.loads(request.content))
        status = next(responses, 200)
        if status >= 400:
            return transport_module.Response(status, json={"error": "private provider diagnostic"})
        if name == "gemini" and requests[-1]["stream"] is False:
            return transport_module.Response(
                200,
                json={
                    "id": "example",
                    "model": "example",
                    "created": 1,
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": chunks[0]["choices"][0]["delta"]["content"],
                            },
                            "finish_reason": chunks[1]["choices"][0]["finish_reason"],
                        }
                    ],
                },
            )
        if name != "ollama":
            data = "".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks)
            return httpx2.Response(
                200, text=data + "data: [DONE]\n\n", headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(200, text="\n".join(map(json.dumps, chunks)) + "\n")

    settings = LLMSettings(llm_provider=name, llm_temperature=0.3, llm_max_output_tokens=31)
    transport = transport_module.MockTransport(handle)
    if name != "ollama":
        async with openai.AsyncOpenAI(
            api_key=token_hex(16),
            base_url="http://mock.invalid/v1",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=transport),
        ) as client:
            yield Generator(OpenAIProvider(client, settings), 10, retries), requests
    else:
        async with ollama.AsyncClient(host="http://mock.invalid", transport=transport) as client:
            yield Generator(OllamaProvider(client, settings), 10, retries), requests


def chunks(name, text, reason="stop", usage=True):
    if name == "ollama":
        return [
            {"message": {"role": "assistant", "content": text}, "done": False},
            {
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": reason,
                **({"prompt_eval_count": 7, "eval_count": 3} if usage else {}),
            },
        ]
    base = {"id": "example", "model": "example", "created": 1, "object": "chat.completion.chunk"}
    events = [
        {**base, "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]},
    ]
    if usage:
        events.append(
            {
                **base,
                "choices": [],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            }
        )
    return events


@pytest.mark.parametrize("name", ["openai", "ollama"])
def test_sdk_schema_usage_and_retry(name):
    async def run():
        async with mock_provider(
            name, chunks(name, '{"answer":"Paris"}'), statuses=[429, 200], retries=1
        ) as (service, requests):
            result = await service.structured([Message("user", "Capital of France?")], Answer)
            assert result.value.answer == "Paris"
            assert result.usage.model_dump() == {"input_tokens": 7, "output_tokens": 3}
            assert len(requests) == 2
            body = requests[-1]
            schema = (
                body["response_format"]["json_schema"]["schema"]
                if name == "openai"
                else body["format"]
            )
            assert schema == Answer.model_json_schema()
            assert body["messages"][0]["role"] == "user" and body["stream"] is True
            assert (body.get("max_completion_tokens") or body["options"]["num_predict"]) == 31

    asyncio.run(run())


@pytest.mark.parametrize("name", ["openai", "ollama"])
@pytest.mark.parametrize(
    ("status", "code", "attempts"),
    [(401, "provider_authentication", 1), (503, "provider_unavailable", 2)],
)
def test_sdk_errors_safe_and_bounded(name, status, code, attempts):
    async def run():
        async with mock_provider(name, [], statuses=[status, status], retries=1) as (
            service,
            requests,
        ):
            with pytest.raises(GenerationError, match=code) as err:
                await service.generate([Message("user", "private")])
            assert "private" not in str(err.value)
            assert len(requests) == attempts

    asyncio.run(run())


@pytest.mark.parametrize("name", ["openai", "ollama"])
@pytest.mark.parametrize(
    ("text", "reason", "expected"),
    [('{"answer":1}', "stop", "invalid_model_output"), ("part", "length", "incomplete_response")],
)
def test_bad_outputs(name, text, reason, expected):
    async def run():
        async with mock_provider(name, chunks(name, text, reason)) as (service, _):
            with pytest.raises(GenerationError, match=expected):
                await service.structured([Message("user", "question")], Answer)

    asyncio.run(run())


def test_gemini_flash_structured_output_leaves_token_budget_for_json():
    assert LLMSettings(llm_provider="gemini", _env_file=None).llm_max_output_tokens == 2048

    async def run():
        async with mock_provider("gemini", chunks("gemini", '{"answer":"Paris"}')) as (
            service,
            requests,
        ):
            result = await service.structured([Message("user", "Capital of France?")], Answer)
            assert result.value.answer == "Paris"
            assert requests[0]["stream"] is False
            assert requests[0]["reasoning_effort"] == "none"
            assert requests[0]["max_completion_tokens"] == 31

    asyncio.run(run())


@pytest.mark.parametrize("name", ["openai", "ollama"])
def test_config_and_optional_usage(name, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", name)
    monkeypatch.setenv("OPENAI_API_KEY", token_hex(16))

    async def run():
        async with open_generator(LLMSettings()) as service:
            assert service.provider.name == name
        async with mock_provider(name, chunks(name, "hello", usage=False)) as (service, _):
            result = await service.generate([Message("user", "hi")])
            assert result.value == "hello"
            assert result.usage.input_tokens is result.usage.output_tokens is None

    asyncio.run(run())


def test_refusal_records_usage_and_hides_content(monkeypatch):
    records = []
    monkeypatch.setattr("documind.application.llm.logger.info", records.append)
    packets = chunks("openai", "")
    packets[0]["choices"][0]["delta"] = {"refusal": "private refusal"}

    async def run():
        async with mock_provider("openai", packets, retries=1) as (service, requests):
            with pytest.raises(GenerationError, match="provider_refusal"):
                await service.generate([Message("user", "private message")])
            assert len(requests) == 1

    asyncio.run(run())
    assert json.loads(records[0])["output_tokens"] == 3
    assert "private" not in records[0]
