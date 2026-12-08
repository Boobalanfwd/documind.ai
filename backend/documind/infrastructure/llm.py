from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import asynccontextmanager

import httpx
import ollama
import openai
from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.completion_create_params import CompletionCreateParamsBase, ResponseFormat
from pydantic import BaseModel

from documind.application.llm import (
    Completion,
    GenerationError,
    Generator,
    LLMProvider,
    Message,
    Usage,
)
from documind.infrastructure.settings import LLMSettings


def status_error(status: int) -> GenerationError:
    if status in (401, 403):
        return GenerationError("provider_authentication")
    if status == 429:
        return GenerationError("provider_rate_limited", retryable=True)
    if status in (408, 504):
        return GenerationError("provider_timeout", retryable=True)
    if status >= 500:
        return GenerationError("provider_unavailable", retryable=True)
    return GenerationError("provider_rejected_request")


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, client: openai.AsyncOpenAI, settings: LLMSettings):
        self.client = client
        self.settings = settings
        self.name = settings.llm_provider
        self.model = (
            settings.gemini_model if settings.llm_provider == "gemini" else settings.openai_model
        )
        self.input_cost_per_million_tokens = settings.llm_input_cost_per_million_tokens
        self.output_cost_per_million_tokens = settings.llm_output_cost_per_million_tokens

    async def events(
        self, messages: Sequence[Message], schema: type[BaseModel] | None
    ) -> AsyncGenerator[str | Completion]:
        history: list[ChatCompletionMessageParam] = []
        for msg in messages:
            if msg.role == "system":
                history.append({"role": "system", "content": msg.content})
            elif msg.role == "assistant":
                history.append({"role": "assistant", "content": msg.content})
            else:
                history.append({"role": "user", "content": msg.content})
        fmt: ResponseFormat = {"type": "text"}
        if schema:
            fmt = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "schema": schema.model_json_schema(),
                    "strict": True,
                },
            }
        try:
            params = CompletionCreateParamsBase(
                model=self.model,
                messages=history,
                max_completion_tokens=self.settings.llm_max_output_tokens,
                response_format=fmt,
            )
            if self.settings.llm_temperature is not None:
                params["temperature"] = self.settings.llm_temperature
            if self.name == "openai":
                params["store"] = False
            if schema and self.name == "gemini":
                # The compatibility stream can omit finish_reason for structured output.
                if self.model == "gemini-2.5-flash":
                    params["reasoning_effort"] = "none"
                result = await self.client.chat.completions.create(**params, stream=False)
                usage = Usage(
                    input_tokens=result.usage.prompt_tokens if result.usage else None,
                    output_tokens=result.usage.completion_tokens if result.usage else None,
                )
                if not result.choices:
                    yield Completion(usage, False)
                    return
                final_choice = result.choices[0]
                refused = (
                    bool(final_choice.message.refusal)
                    or final_choice.finish_reason == "content_filter"
                )
                if final_choice.message.content and not refused:
                    yield final_choice.message.content
                yield Completion(usage, final_choice.finish_reason == "stop", refused)
                return
            params["stream_options"] = {"include_usage": True}
            stream = await self.client.chat.completions.create(**params, stream=True)
            usage = Usage()
            finished = False
            refused = False
            async with stream:
                async for chunk in stream:
                    if chunk.usage:
                        usage = Usage(
                            input_tokens=chunk.usage.prompt_tokens,
                            output_tokens=chunk.usage.completion_tokens,
                        )
                    for choice in chunk.choices:
                        if choice.delta.refusal:
                            refused = True
                        if choice.delta.content and not refused:
                            yield choice.delta.content
                        if choice.finish_reason:
                            finished = choice.finish_reason == "stop"
            yield Completion(usage, finished, refused)
        except openai.APITimeoutError:
            raise GenerationError("provider_timeout", retryable=True) from None
        except openai.APIConnectionError:
            raise GenerationError("provider_unavailable", retryable=True) from None
        except openai.APIStatusError as exc:
            raise status_error(exc.status_code) from None
        except GenerationError:
            raise
        except Exception:
            # Includes malformed SDK payloads and mid-stream transport failures.
            raise GenerationError("provider_stream_error") from None


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, client: ollama.AsyncClient, settings: LLMSettings):
        self.client = client
        self.settings = settings
        self.model = settings.ollama_model
        self.input_cost_per_million_tokens = settings.llm_input_cost_per_million_tokens
        self.output_cost_per_million_tokens = settings.llm_output_cost_per_million_tokens

    async def events(
        self, messages: Sequence[Message], schema: type[BaseModel] | None
    ) -> AsyncGenerator[str | Completion]:
        options = ollama.Options(
            num_predict=self.settings.llm_max_output_tokens,
            temperature=self.settings.llm_temperature,
        )
        try:
            packets = await self.client.chat(
                model=self.model,
                messages=[ollama.Message(role=m.role, content=m.content) for m in messages],
                options=options,
                format=schema.model_json_schema() if schema else None,
                stream=True,
            )
            try:
                async for packet in packets:
                    if packet.message.content:
                        yield packet.message.content
                    if packet.done:
                        yield Completion(
                            Usage(
                                input_tokens=packet.prompt_eval_count,
                                output_tokens=packet.eval_count,
                            ),
                            packet.done_reason in (None, "stop"),
                        )
                        return
            finally:
                if isinstance(packets, AsyncGenerator):
                    await packets.aclose()
        except ollama.ResponseError as exc:
            raise status_error(exc.status_code) from None
        except httpx.TimeoutException:
            raise GenerationError("provider_timeout", retryable=True) from None
        except (ConnectionError, httpx.TransportError):
            raise GenerationError("provider_unavailable", retryable=True) from None
        except Exception:
            raise GenerationError("provider_stream_error") from None


@asynccontextmanager
async def open_generator(settings: LLMSettings) -> AsyncIterator[Generator]:
    provider: LLMProvider
    if settings.llm_provider == "ollama":
        async with ollama.AsyncClient(
            host=str(settings.ollama_host), timeout=settings.llm_timeout_seconds
        ) as local:
            provider = OllamaProvider(local, settings)
            yield Generator(provider, settings.llm_timeout_seconds, settings.llm_retries)
    else:
        key = (
            settings.gemini_api_key
            if settings.llm_provider == "gemini"
            else settings.openai_api_key
        )
        if not key or not key.get_secret_value().strip():
            raise GenerationError("provider_key_missing")
        async with openai.AsyncOpenAI(
            api_key=key.get_secret_value(),
            base_url=(
                "https://generativelanguage.googleapis.com/v1beta/openai/"
                if settings.llm_provider == "gemini"
                else None
            ),
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        ) as cloud:
            provider = OpenAIProvider(cloud, settings)
            yield Generator(provider, settings.llm_timeout_seconds, settings.llm_retries)
