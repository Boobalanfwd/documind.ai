from uuid import uuid4

from fastapi import HTTPException

from documind.main import create_app
from documind.presentation import advanced_rag


def test_openapi_lists_phase_eight_routes_and_http_bearer_security():
    schema = create_app().openapi()
    assert "/api/v1/auth/register" in schema["paths"]
    assert "/api/v1/workspaces" in schema["paths"]
    assert "/api/v1/conversations/{conversation_id}/messages" in schema["paths"]
    assert "/api/v1/rag/answer/stream" in schema["paths"]
    assert "/api/v1/rag/citations/{citation_id}" in schema["paths"]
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
