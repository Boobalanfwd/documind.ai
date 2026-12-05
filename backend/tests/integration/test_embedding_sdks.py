import asyncio
import json

import httpx
import openai

from documind.infrastructure.embeddings import OpenAIEmbeddingProvider
from documind.infrastructure.settings import EmbeddingSettings


def test_openai_embedding_batch_uses_configured_dimensions_and_restores_input_order():
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": "text-embedding-3-small",
                "data": [
                    {"object": "embedding", "index": 1, "embedding": [0.2, 0.3]},
                    {"object": "embedding", "index": 0, "embedding": [0.1, 0.2]},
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
                settings = EmbeddingSettings(embedding_dimensions=2, openai_api_key="test-key")
                provider = OpenAIEmbeddingProvider(client, settings)
                embeddings = await provider.embed(["first text", "second text"])
                assert [embedding.values for embedding in embeddings] == [[0.1, 0.2], [0.2, 0.3]]
                assert all(embedding.model == "text-embedding-3-small" for embedding in embeddings)
                assert all(
                    embedding.version == "text-embedding-3-small:v1" for embedding in embeddings
                )

    asyncio.run(run())
    assert requests == [
        {
            "input": ["first text", "second text"],
            "model": "text-embedding-3-small",
            "dimensions": 2,
            "encoding_format": "float",
        }
    ]
