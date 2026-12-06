from uuid import uuid4

from fastapi import HTTPException

from documind.main import create_app
from documind.presentation import advanced_rag, documents, usage


def test_openapi_lists_phase_eight_routes_and_http_bearer_security():
    schema = create_app().openapi()
    assert "/api/v1/auth/register" in schema["paths"]
    assert "/api/v1/workspaces" in schema["paths"]
    assert "/api/v1/conversations/{conversation_id}/messages" in schema["paths"]
    assert "/api/v1/rag/answer/stream" in schema["paths"]
    assert "/api/v1/rag/citations/{citation_id}" in schema["paths"]
    assert "/api/v1/usage" in schema["paths"]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]


def test_rag_rejects_document_outside_selected_workspace_before_search(monkeypatch):
    class FakeDocuments:
        async def selected_documents(self, ids, workspace_id):
            return []

    monkeypatch.setattr(advanced_rag, "repository", lambda: FakeDocuments())
    try:
        import asyncio

        asyncio.run(
            advanced_rag.answer_in_workspace(
                "What does this document say?",
                [uuid4()],
                user_id="user-a",
                workspace_id="workspace-a",
            )
        )
    except HTTPException as exc:
        assert exc.status_code == 404
        assert exc.detail == "document_not_found"
    else:
        raise AssertionError("unauthorized document was accepted")


def test_document_object_lookup_is_scoped_to_workspace(monkeypatch):
    document_id = uuid4()

    class ScopedDocuments:
        async def get(self, document_id, workspace_id):
            assert document_id == expected_document_id
            assert workspace_id == "workspace-attacker"
            return None

    expected_document_id = document_id
    monkeypatch.setattr(documents, "repository", lambda: ScopedDocuments())
    try:
        import asyncio

        asyncio.run(documents.get_document(document_id, "workspace-attacker"))
    except HTTPException as exc:
        assert exc.status_code == 404
        assert exc.detail == "document_not_found"
    else:
        raise AssertionError("cross-workspace document lookup returned a record")


def test_usage_aggregates_require_workspace_membership(monkeypatch):
    class FakeRepository:
        async def workspace_usage(self, user_id, workspace_id):
            assert (user_id, workspace_id) == ("user-a", "workspace-a")
            return {
                "request_count": 1,
                "input_tokens": 20,
                "output_tokens": 10,
                "embedding_tokens": 5,
                "estimated_cost_usd": None,
                "p50_latency_ms": 100,
                "p95_latency_ms": 100,
                "p99_latency_ms": 100,
            }

    monkeypatch.setattr(usage, "application_repository", lambda: FakeRepository())
    import asyncio

    payload = asyncio.run(usage.get_usage({"id": "user-a"}, "workspace-a"))
    assert payload["embedding_tokens"] == 5
    assert payload["estimated_cost_usd"] is None

    class NonMemberRepository:
        async def workspace_usage(self, user_id, workspace_id):
            return None

    monkeypatch.setattr(usage, "application_repository", lambda: NonMemberRepository())
    try:
        asyncio.run(usage.get_usage({"id": "user-b"}, "workspace-a"))
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("workspace usage escaped membership checks")
