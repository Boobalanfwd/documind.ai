from dataclasses import dataclass


@dataclass(frozen=True)
class ServiceHealth:
    name: str
    available: bool
