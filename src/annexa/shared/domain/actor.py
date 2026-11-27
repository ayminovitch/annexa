from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class Actor:
    kind: str
    id: str


SYSTEM_ACTOR = Actor(kind="system", id="annexa")
