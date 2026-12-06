"""Official OpenAI and opt-in Model2Vec embedding adapters."""

import asyncio
import json
import logging
from collections.abc import Sequence
from typing import Any

import openai

from documind.application.embeddings import Embedding, EmbeddingError, EmbeddingProvider
from documind.application.observability import record_usage
from documind.infrastructure.settings import EmbeddingSettings

logger = logging.getLogger("documind.usage")


class OpenAIEmbeddingProvider(EmbeddingProvider):
    name = "openai"

    def __init__(self, client: openai.AsyncOpenAI, settings: EmbeddingSettings):
        self.name = settings.embedding_provider
        self.client = client
        self.settings = settings
        self.model = settings.embedding_model
        self.version = f"{self.model}:v1"
        self.dimensions = settings.embedding_dimensions

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        if not texts or any(not text.strip() for text in texts):
            raise EmbeddingError("invalid_embedding_input")
        try:
            response = await self.client.embeddings.create(
                model=self.model,
                input=list(texts),
                dimensions=self.dimensions,
                encoding_format="float",
            )
            usage_known = response.usage is not None
            input_tokens = int(response.usage.prompt_tokens) if response.usage else 0
            estimated_cost = (
                input_tokens * self.settings.embedding_cost_per_million_tokens / 1_000_000
                if usage_known and self.settings.embedding_cost_per_million_tokens is not None
                else None
            )
            record_usage(embedding_tokens=input_tokens, estimated_cost_usd=estimated_cost)
            logger.info(
                json.dumps(
                    {
                        "event": "embedding_usage",
                        "provider": self.name,
                        "model": response.model,
                        "input_tokens": input_tokens,
                        "estimated_cost_usd": round(estimated_cost, 9)
                        if estimated_cost is not None
                        else None,
                    }
                )
            )
            if len(response.data) != len(texts):
                raise EmbeddingError("invalid_provider_response")
            # Gemini's compatibility API omits the protobuf default index (zero).
            # Validate a complete index set before restoring input order.
            indexed = [
                (
                    0 if self.name == "gemini" and item.index is None else item.index,
                    item,
                )
                for item in response.data
            ]
            if {index for index, _ in indexed} != set(range(len(texts))):
                raise EmbeddingError("invalid_provider_response")
            return [
                Embedding(values=item.embedding, model=response.model, version=self.version)
                for _, item in sorted(indexed, key=lambda pair: pair[0])
            ]
        except EmbeddingError:
            raise
        except openai.APIStatusError as exc:
            code = (
                "provider_quota_exhausted"
                if exc.code in {"insufficient_quota", "credit_balance_exhausted"}
                else "provider_authentication"
                if exc.status_code in (401, 403)
                else "provider_rejected_request"
            )
            raise EmbeddingError(code) from None
        except openai.APITimeoutError:
            raise EmbeddingError("provider_timeout") from None
        except openai.APIConnectionError:
            raise EmbeddingError("provider_unavailable") from None
        except Exception:
            raise EmbeddingError("provider_error") from None


class Model2VecEmbeddingProvider(EmbeddingProvider):
    name = "model2vec"

    def __init__(self, model_name: str):
        try:
            from model2vec import StaticModel  # type: ignore[import-not-found]

            self.local_model: Any = StaticModel.from_pretrained(model_name)
        except Exception:
            raise EmbeddingError("local_model_unavailable") from None
        self.model = model_name
        self.version = model_name
        self.dimensions = int(self.local_model.embedding.shape[1])

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        if not texts or any(not text.strip() for text in texts):
            raise EmbeddingError("invalid_embedding_input")
        try:
            vectors: Any = await asyncio.to_thread(self.local_model.encode, list(texts))
            return [
                Embedding(values=vector.tolist(), model=self.version, version=self.version)
                for vector in vectors
            ]
        except Exception:
            raise EmbeddingError("provider_error") from None
