import argparse
import asyncio
import sys
from contextlib import aclosing

from documind.application.llm import Answer, Completion, GenerationError, Generator, Message
from documind.infrastructure.llm import open_generator
from documind.infrastructure.settings import LLMSettings
from documind.presentation.http import configure_usage_logging


async def chat(generator: Generator, json_mode: bool) -> None:
    system = Message("system", "You are a concise learning assistant.")
    history: list[Message] = []
    print("DocuMind chat · /exit to quit, /reset to clear history")
    while True:
        try:
            prompt = input("you> ").strip()  # noqa: ASYNC250 - CLI waits between completed turns.
        except EOFError:
            return
        if prompt == "/exit":
            return
        if prompt == "/reset":
            history.clear()
            continue
        if not prompt or len(prompt) > 8000:
            print("Enter between 1 and 8000 characters.")
            continue
        user = Message("user", prompt)
        messages = [system, *history, user]
        print("assistant> ", end="", flush=True)
        try:
            if json_mode:
                result = await generator.structured(messages, Answer)
                reply = result.value.model_dump_json()
                print(reply)
            else:
                parts: list[str] = []
                async with aclosing(generator.stream(messages)) as events:
                    async for event in events:
                        if isinstance(event, Completion):
                            break
                        print(event, end="", flush=True)
                        parts.append(event)
                reply = "".join(parts)
                print()
        except GenerationError as exc:
            print(f"\nGeneration failed ({exc.code}).", file=sys.stderr)
            continue
        history.extend([user, Message("assistant", reply)])
        history = history[-12:]


async def main(json_mode: bool) -> None:
    configure_usage_logging()
    async with open_generator(LLMSettings()) as generator:
        await chat(generator, json_mode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DocuMind development chatbot")
    parser.add_argument("--json", action="store_true", help="validate each answer against a schema")
    try:
        asyncio.run(main(parser.parse_args().json))
    except GenerationError as exc:
        sys.exit(exc.code)
    except KeyboardInterrupt:
        print()
