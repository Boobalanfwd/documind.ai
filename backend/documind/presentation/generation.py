from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from documind.application.llm import Answer, Generation, Generator, Message


class Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=8000)
    mode: Literal["text", "json"] = "text"


async def generator_dependency(request: Request) -> AsyncIterator[Generator]:
    async with request.app.state.open_generator() as generator:
        yield generator


router = APIRouter(prefix="/api/v1/dev", tags=["development"])


@router.post("/generate")
async def generate(
    body: Prompt, generator: Annotated[Generator, Depends(generator_dependency)]
) -> Generation[Answer] | Generation[str]:
    messages = [Message("user", body.prompt)]
    if body.mode == "json":
        return await generator.structured(messages, Answer)
    return await generator.generate(messages)
