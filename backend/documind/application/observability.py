"""Privacy-conscious measurements and bounded, version-isolated reuse caches."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("documind.metrics")


@dataclass
class RequestMetrics:
    stages_ms: dict[str, float] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    embedding_tokens: int = 0
    estimated_cost_usd: float | None = None
    cost_estimate_complete: bool = True

    def add_stage(self, name: str, duration_ms: float) -> None:
        self.stages_ms[name] = self.stages_ms.get(name, 0.0) + duration_ms


_CURRENT_METRICS: ContextVar[RequestMetrics | None] = ContextVar("documind_metrics", default=None)


@contextmanager
def collect_request_metrics() -> Iterator[RequestMetrics]:
    metrics = RequestMetrics()
    token = _CURRENT_METRICS.set(metrics)
    try:
        yield metrics
    finally:
        _CURRENT_METRICS.reset(token)


def record_usage(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    embedding_tokens: int = 0,
    estimated_cost_usd: float | None = None,
) -> None:
    metrics = _CURRENT_METRICS.get()
    if metrics is None:
        return
    metrics.input_tokens += input_tokens
    metrics.output_tokens += output_tokens
    metrics.embedding_tokens += embedding_tokens
    if estimated_cost_usd is not None:
        metrics.estimated_cost_usd = (metrics.estimated_cost_usd or 0.0) + estimated_cost_usd
    else:
        metrics.cost_estimate_complete = False


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class BoundedTTLCache[T]:
    """Small process-local LRU/TTL cache. Keys must include every authorization/version scope."""

    def __init__(self, *, capacity: int = 2048, ttl_seconds: float = 300):
        if capacity < 1 or ttl_seconds <= 0:
            raise ValueError("invalid_cache_configuration")
        self.capacity, self.ttl_seconds = capacity, ttl_seconds
        self._values: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str) -> T | None:
        entry = self._values.get(key)
        if entry is None:
            return None
        expires, value = entry
        if expires <= time.monotonic():
            del self._values[key]
            return None
        self._values.move_to_end(key)
        return value

    def put(self, key: str, value: T) -> None:
        self._values[key] = (time.monotonic() + self.ttl_seconds, value)
        self._values.move_to_end(key)
        while len(self._values) > self.capacity:
            self._values.popitem(last=False)

    def clear(self) -> None:
        self._values.clear()


@dataclass
class StageMeasurement:
    name: str
    started: float = field(default_factory=time.perf_counter)
    attributes: dict[str, int | float | str | bool] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        return (time.perf_counter() - self.started) * 1000


@contextmanager
def measure_stage(
    name: str, attributes: Mapping[str, int | float | str | bool] | None = None
) -> Iterator[StageMeasurement]:
    """Log stage name, duration and safe scalar metadata; never log prompts or source text."""
    measurement = StageMeasurement(name, attributes=dict(attributes or {}))
    observation: Any = None
    langfuse_context: Any = None
    if os.getenv("LANGFUSE_ENABLED", "false").lower() == "true":
        try:
            from langfuse import get_client  # type: ignore[import-not-found]

            langfuse_context = get_client()
            observation = langfuse_context.start_as_current_observation(
                as_type="span", name=name, input=measurement.attributes
            )
            observation.__enter__()
        except Exception:
            logger.warning('{"event":"langfuse_unavailable","stage":"%s"}', name)
            observation = None
    try:
        yield measurement
    finally:
        measurement.attributes["duration_ms"] = round(measurement.duration_ms, 3)
        current = _CURRENT_METRICS.get()
        if current is not None:
            current.add_stage(name, float(measurement.attributes["duration_ms"]))
        logger.info(json.dumps({"event": "rag_stage", "stage": name, **measurement.attributes}))
        if observation is not None:
            try:
                observation.update(output={"duration_ms": measurement.attributes["duration_ms"]})
                observation.__exit__(None, None, None)
                langfuse_context.flush()
            except Exception:
                logger.warning('{"event":"langfuse_export_failed","stage":"%s"}', name)


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile, deterministic and dependency-free."""
    if not values or not 0 <= p <= 100:
        raise ValueError("invalid_percentile_input")
    ordered = sorted(values)
    rank = max(1, int((p / 100) * len(ordered) + 0.999999))
    return ordered[rank - 1]


def latency_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0}
    return {
        "count": float(len(values)),
        "p50_ms": round(percentile(values, 50), 3),
        "p95_ms": round(percentile(values, 95), 3),
        "p99_ms": round(percentile(values, 99), 3),
    }
