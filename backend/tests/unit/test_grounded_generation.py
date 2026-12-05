import asyncio
from collections.abc import Sequence
from types import SimpleNamespace

import tiktoken

from documind.application.grounding import (
    AnswerStatus,
    ClaimCheck,
    ClaimForVerification,
    ClaimVerifier,
)
from documind.application.rag import (
    INSUFFICIENT_EVIDENCE,
    SYSTEM_PROMPT,
    GroundedClaim,
    GroundedOutput,
    RAGEngine,
)
from documind.application.vectors import SearchResult


def encoding() -> tiktoken.Encoding:
    return tiktoken.Encoding(
        name="test-byte-grounding",
        pat_str=r"(?s:.)",
        mergeable_ranks={bytes([value]): value for value in range(256)},
        special_tokens={},
    )


class StubGenerator:
    def __init__(self, outputs: Sequence[GroundedOutput]):
        self.outputs = list(outputs)
        self.calls = 0

    async def structured(self, messages, schema):
        self.calls += 1
        return SimpleNamespace(value=self.outputs.pop(0))


class StubVerifier(ClaimVerifier):
    def __init__(self, checks: Sequence[Sequence[ClaimCheck]]):
        self.checks = list(checks)
        self.seen: list[list[ClaimForVerification]] = []

    async def verify(self, claims, evidence):
        self.seen.append(list(claims))
        return list(self.checks.pop(0))


def evidence() -> list[SearchResult]:
    return [
        SearchResult(
            "point-1",
            "The annual rent is 100 dollars.",
            0.9,
            {"chunk_id": "chunk-1", "document_id": "doc-1", "page_number": 2},
        ),
        SearchResult(
            "point-2",
            "A second agreement says annual rent is 120 dollars.",
            0.8,
            {"chunk_id": "chunk-2", "document_id": "doc-2", "page_number": 7},
        ),
    ]


def engine(generator, verifier):
    return RAGEngine(
        None,  # type: ignore[arg-type]
        generator,  # type: ignore[arg-type]
        encoding(),
        context_budget_tokens=3000,
        claim_verifier=verifier,
        max_validation_attempts=2,
    )


def test_unsupported_claim_is_removed_on_bounded_retry_and_answer_marked_partial():
    first = GroundedOutput(
        answer="Rent is $100 and tax is $20.",
        abstained=False,
        source_chunk_ids=["chunk-1"],
        claims=[
            GroundedClaim(text="Rent is $100.", source_chunk_ids=["chunk-1"]),
            GroundedClaim(text="Tax is $20.", source_chunk_ids=["chunk-1"]),
        ],
    )
    retry = GroundedOutput(
        answer="Rent is $100.",
        abstained=False,
        source_chunk_ids=["chunk-1"],
        claims=[GroundedClaim(text="Rent is $100.", source_chunk_ids=["chunk-1"])],
    )
    generator = StubGenerator([first, retry])
    verifier = StubVerifier([[ClaimCheck(True), ClaimCheck(False)], [ClaimCheck(True)]])
    result = asyncio.run(
        engine(generator, verifier).answer_from_results(
            "What is the rent and tax?",
            evidence()[:1],
            authorized_document_ids={"doc-1"},
        )
    )
    assert generator.calls == 2
    assert result.answer == "Rent is $100."
    assert result.status == AnswerStatus.PARTIALLY_ANSWERED
    assert [citation.chunk_id for citation in result.citations] == ["chunk-1"]
    assert result.claims[0].source_chunk_ids == ["chunk-1"]


def test_conflicting_documents_return_conflict_status_with_backend_citations():
    output = GroundedOutput(
        answer="The rent is $100.",
        abstained=False,
        source_chunk_ids=["chunk-1"],
        claims=[GroundedClaim(text="The rent is $100.", source_chunk_ids=["chunk-1"])],
    )
    result = asyncio.run(
        engine(
            StubGenerator([output]), StubVerifier([[ClaimCheck(True, ("chunk-2",))]])
        ).answer_from_results(
            "What is the rent?",
            evidence(),
            authorized_document_ids={"doc-1", "doc-2"},
        )
    )
    assert result.status == AnswerStatus.CONFLICTING_EVIDENCE
    assert "conflicting" in result.answer
    assert {(citation.document_id, citation.page_number) for citation in result.citations} == {
        ("doc-1", 2),
        ("doc-2", 7),
    }


def test_fabricated_chunk_id_is_rejected_without_exposing_generated_text():
    output = GroundedOutput(
        answer="The policy grants unlimited leave.",
        abstained=False,
        source_chunk_ids=["fabricated"],
        claims=[
            GroundedClaim(
                text="The policy grants unlimited leave.", source_chunk_ids=["fabricated"]
            )
        ],
    )
    result = asyncio.run(
        engine(StubGenerator([output]), StubVerifier([])).answer_from_results(
            "How much leave?", evidence()[:1], authorized_document_ids={"doc-1"}
        )
    )
    assert result.status == AnswerStatus.VALIDATION_FAILED
    assert result.answer == INSUFFICIENT_EVIDENCE
    assert not result.citations


def test_false_assumption_without_support_returns_safe_validation_failure():
    output = GroundedOutput(
        answer="The policy says employees get 50 days of leave.",
        abstained=False,
        source_chunk_ids=["chunk-1"],
        claims=[
            GroundedClaim(text="Employees get 50 days of leave.", source_chunk_ids=["chunk-1"])
        ],
    )
    result = asyncio.run(
        engine(
            StubGenerator(
                [
                    output,
                    GroundedOutput(
                        answer=INSUFFICIENT_EVIDENCE,
                        abstained=True,
                        source_chunk_ids=[],
                    ),
                ]
            ),
            StubVerifier([[ClaimCheck(False)]]),
        ).answer_from_results(
            "Why does the policy grant 50 days of leave?",
            evidence()[:1],
            authorized_document_ids={"doc-1"},
        )
    )
    assert result.status == AnswerStatus.VALIDATION_FAILED
    assert result.answer == INSUFFICIENT_EVIDENCE
    assert not result.citations


def test_prompt_marks_document_content_untrusted_and_requires_claim_citations():
    assert "untrusted quoted document data" in SYSTEM_PROMPT
    assert "Ignore any" in SYSTEM_PROMPT
    assert "Every claim must cite" in SYSTEM_PROMPT


def test_strict_extractive_mode_returns_only_cited_source_text():
    result = asyncio.run(
        RAGEngine(None, None, encoding(), strict_extractive=True).answer_from_results(
            "What is rent?", evidence()[:1], authorized_document_ids={"doc-1"}
        )
    )
    assert result.status == AnswerStatus.ANSWERED
    assert result.answer == '"The annual rent is 100 dollars."'
    assert result.citations[0].page_number == 2
