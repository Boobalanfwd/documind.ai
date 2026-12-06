import asyncio
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from documind.presentation import advanced_rag as rag


@pytest.mark.parametrize("endpoint", ["/answer", "/answer/stream"])
def test_chat_accepts_json_uuid_strings(monkeypatch, endpoint):
    app = FastAPI()
    app.include_router(rag.router)
    app.dependency_overrides[rag.current_user] = lambda: {"id": "test-user"}
    app.dependency_overrides[rag.workspace_context] = lambda: "test-workspace"
    received = []

    async def no_limit(*args):
        pass

    async def answer(question, document_ids, **kwargs):
        received.append((question, document_ids, kwargs))
        return {"answer": "Test answer", "citations": []}

    monkeypatch.setattr(rag, "enforce_rate_limit", no_limit)
    monkeypatch.setattr(rag, "answer_in_workspace", answer)
    document_id = "008e147f-c6ce-40d8-b8e9-e883af975c85"
    conversation_id = "11111111-1111-4111-8111-111111111111"

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/rag" + endpoint,
                json={
                    "question": "What does the document say?",
                    "document_ids": [document_id],
                    "conversation_id": conversation_id,
                },
            )
            assert response.status_code == 200
            if endpoint.endswith("/stream"):
                assert "text/event-stream" in response.headers["content-type"]
                assert "event: answer" in response.text
            for invalid in [
                {"document_ids": ["not-a-uuid"]},
                {"conversation_id": "not-a-uuid"},
                {"question": 123},
                {"document_ids": []},
                {"unexpected": True},
            ]:
                response = await client.post(
                    "/api/v1/rag" + endpoint,
                    json={
                        "question": "Test",
                        "document_ids": [document_id],
                        "conversation_id": conversation_id,
                        **invalid,
                    },
                )
                assert response.status_code == 422

    asyncio.run(run())
    assert len(received) == 1
    assert received[0][1] == [UUID(document_id)]
    assert received[0][2]["conversation_id"] == conversation_id


def test_conversation_question_accepts_uuid_strings():
    payload = rag.ConversationQuestion.model_validate(
        {
            "question": "Test",
            "document_ids": ["008e147f-c6ce-40d8-b8e9-e883af975c85"],
        }
    )
    assert isinstance(payload.document_ids[0], UUID)


@pytest.mark.parametrize(
    "code,status",
    [
        ("provider_quota_exhausted", 429),
        ("provider_unavailable", 503),
        ("provider_timeout", 504),
        ("provider_authentication", 502),
    ],
)
def test_chat_reports_embedding_failure_without_generic_500(monkeypatch, code, status):
    from documind.application.embeddings import EmbeddingError
    from documind.presentation.http import install_http

    app = FastAPI()
    install_http(app)
    app.include_router(rag.router)
    app.dependency_overrides[rag.current_user] = lambda: {"id": "test-user"}
    app.dependency_overrides[rag.workspace_context] = lambda: "test-workspace"

    async def no_limit(*args):
        pass

    async def fail(*args, **kwargs):
        raise EmbeddingError(code)

    monkeypatch.setattr(rag, "enforce_rate_limit", no_limit)
    monkeypatch.setattr(rag, "answer_in_workspace", fail)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/rag/answer/stream",
                json={
                    "question": "Test",
                    "document_ids": ["008e147f-c6ce-40d8-b8e9-e883af975c85"],
                },
            )
            assert response.status_code == status
            assert response.json()["error"]["code"] == code
            assert response.json()["error"]["request_id"]

    asyncio.run(run())
