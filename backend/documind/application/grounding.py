"""Types and seams for answer verification, separate from retrieval scores."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from documind.application.vectors import SearchResult


class AnswerStatus(StrEnum):
    ANSWERED = "ANSWERED"
    PARTIALLY_ANSWERED = "PARTIALLY_ANSWERED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    VALIDATION_FAILED = "VALIDATION_FAILED"


@dataclass(frozen=True)
class ClaimForVerification:
    text: str
    source_chunk_ids: Sequence[str]


@dataclass(frozen=True)
class ClaimCheck:
    supported: bool
    conflicting_source_chunk_ids: tuple[str, ...] = ()


class ClaimVerifier(ABC):
    @abstractmethod
    async def verify(
        self,
        claims: Sequence[ClaimForVerification],
        evidence: Sequence[SearchResult],
    ) -> list[ClaimCheck]: ...
