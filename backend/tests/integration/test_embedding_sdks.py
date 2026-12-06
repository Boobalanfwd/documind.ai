import asyncio
import json

import httpx
import openai
import pytest

from documind.infrastructure.embeddings import OpenAIEmbeddingProvider
from documind.infrastructure.settings import EmbeddingSettings


@pytest.mark.parametrize(
    "provider_name,model",
    [
        ("openai", "text-embedding-3-small"),
        ("gemini", "gemini-embedding-001"),
    ],
)
def test_embedding_batch_uses_configured_dimensions_and_restores_input_order(provider_name, model):
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": model,
                "data": [
                    {"object": "embedding", "index": 1, "embedding": [0.2, 0.3]},
                    {
                        "object": "embedding",
                        **({} if provider_name == "gemini" else {"index": 0}),
                        "embedding": [0.1, 0.2],
                    },
                ],
                "usage": {"prompt_tokens": 4, "total_tokens": 4},
            },
        )

    async def run():
        transport = httpx.MockTransport(respond)
        async with httpx.AsyncClient(transport=transport) as http:
            async with openai.AsyncOpenAI(
                api_key="test-key", base_url="http://mock.invalid/v1", http_client=http
            ) as client:
                settings = EmbeddingSettings(
                    embedding_dimensions=2,
                    openai_api_key="test-key",
                    embedding_provider=provider_name,
                    embedding_model=model,
                )
                provider = OpenAIEmbeddingProvider(client, settings)
                embeddings = await provider.embed(["first text", "second text"])
                assert [embedding.values for embedding in embeddings] == [[0.1, 0.2], [0.2, 0.3]]
                assert all(embedding.model == model for embedding in embeddings)
                assert all(embedding.version == f"{model}:v1" for embedding in embeddings)

    asyncio.run(run())
    assert requests == [
        {
            "input": ["first text", "second text"],
            "model": model,
            "dimensions": 2,
            "encoding_format": "float",
        }
    ]


@pytest.mark.parametrize("indices", [[None, None], [1, 1], [0, 2]])
def test_gemini_rejects_ambiguous_embedding_indices(indices):
    from documind.application.embeddings import EmbeddingError

    def respond(request):
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": "gemini-embedding-001",
                "data": [
                    {"object": "embedding", "index": index, "embedding": [0.1, 0.2]}
                    for index in indices
                ],
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            async with openai.AsyncOpenAI(
                api_key="test",
                base_url="http://mock.invalid/v1",
                http_client=http,
            ) as client:
                provider = OpenAIEmbeddingProvider(
                    client,
                    EmbeddingSettings(
                        embedding_provider="gemini",
                        embedding_model="gemini-embedding-001",
                        embedding_dimensions=2,
                    ),
                )
                with pytest.raises(EmbeddingError, match="invalid_provider_response"):
                    await provider.embed(["first", "second"])

    asyncio.run(run())
