import asyncio
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from documind.application.observability import record_usage

logger = logging.getLogger("documind.usage")


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


class Usage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class Completion:
    usage: Usage
    complete: bool = True
    refused: bool = False


class GenerationError(Exception):
    def __init__(self, code: str, *, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def events(
        self, messages: Sequence[Message], schema: type[BaseModel] | None
    ) -> AsyncGenerator[str | Completion]: ...


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: str


class Generation[T](BaseModel):
    value: T
    usage: Usage


class Generator:
    def __init__(self, provider: LLMProvider, deadline_seconds: float, retries: int):
        self.provider = provider
        self.deadline_seconds = deadline_seconds
        self.retries = retries

    async def stream(
        self, messages: Sequence[Message], schema: type[BaseModel] | None = None
    ) -> AsyncGenerator[str | Completion]:
        deadline = asyncio.get_running_loop().time() + self.deadline_seconds
        emitted = False
        for attempt in range(self.retries + 1):
            try:
                async with aclosing(self.provider.events(messages, schema)) as events:
                    while True:
                        async with asyncio.timeout_at(deadline):
                            event = await anext(events, None)
                        if event is None:
                            raise GenerationError("incomplete_response")
                        if isinstance(event, Completion):
                            reported_input_tokens = event.usage.input_tokens
                            reported_output_tokens = event.usage.output_tokens
                            input_tokens = reported_input_tokens or 0
                            output_tokens = reported_output_tokens or 0
                            input_rate = getattr(
                                self.provider, "input_cost_per_million_tokens", None
                            )
                            output_rate = getattr(
                                self.provider, "output_cost_per_million_tokens", None
                            )
                            estimated_cost = (
                                input_tokens * float(input_rate) / 1_000_000
                                + output_tokens * float(output_rate) / 1_000_000
                                if (
                                    reported_input_tokens is not None
                                    and reported_output_tokens is not None
                                    and input_rate is not None
                                    and output_rate is not None
                                )
                                else None
                            )
                            record_usage(
                                input_tokens=input_tokens,
                                output_tokens=output_tokens,
                                estimated_cost_usd=estimated_cost,
                            )
                            logger.info(
                                json.dumps(
                                    {
                                        "event": "llm_usage",
                                        "provider": self.provider.name,
                                        "model": self.provider.model,
                                        "estimated_cost_usd": (
                                            round(estimated_cost, 9)
                                            if estimated_cost is not None
                                            else None
                                        ),
                                        **event.usage.model_dump(),
                                    }
                                )
                            )
                            if event.refused:
                                raise GenerationError("provider_refusal")
                            if not event.complete:
                                raise GenerationError("incomplete_response")
                            yield event
                            return
                        if event:
                            emitted = True
                            yield event
            except TimeoutError:
                raise GenerationError("provider_timeout") from None
            except GenerationError as exc:
                if emitted or not exc.retryable or attempt == self.retries:
                    raise
                delay = 0.25 * 2**attempt
                if asyncio.get_running_loop().time() + delay >= deadline:
                    raise GenerationError("provider_timeout") from None
                await asyncio.sleep(delay)

    async def generate(
        self, messages: Sequence[Message], schema: type[BaseModel] | None = None
    ) -> Generation[str]:
        parts: list[str] = []
        async with aclosing(self.stream(messages, schema)) as events:
            async for event in events:
                if isinstance(event, Completion):
                    return Generation(value="".join(parts), usage=event.usage)
                parts.append(event)
        raise GenerationError("incomplete_response")

    async def structured[T: BaseModel](
        self, messages: Sequence[Message], schema: type[T]
    ) -> Generation[T]:
        result = await self.generate(messages, schema)
        try:
            value = schema.model_validate_json(result.value, strict=True)
        except ValidationError:
            raise GenerationError("invalid_model_output") from None
        return Generation(value=value, usage=result.usage)
