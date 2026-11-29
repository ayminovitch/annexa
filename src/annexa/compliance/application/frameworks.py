from collections.abc import Awaitable, Callable

from annexa.compliance.domain.due_diligence import OrgFacts
from annexa.compliance.domain.frameworks import (
    Framework,
    FrameworkReport,
    Signal,
    SignalResult,
    evaluate,
    evaluate_signals,
)
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.shared.domain.exceptions import NotFoundError


class FrameworkService:
    def __init__(
        self,
        frameworks: tuple[Framework, ...],
        facts: Callable[[Principal], Awaitable[OrgFacts]],
    ) -> None:
        self._frameworks = {f.key: f for f in frameworks}
        self._facts = facts

    @property
    def frameworks(self) -> list[Framework]:
        return list(self._frameworks.values())

    async def signals(self, actor: Principal) -> dict[Signal, SignalResult]:
        require(actor, Permission.SYSTEMS_READ)
        return evaluate_signals(await self._facts(actor))

    async def overview(self, actor: Principal) -> list[FrameworkReport]:
        signals = await self.signals(actor)
        return [evaluate(f, signals) for f in self._frameworks.values()]

    async def report(self, actor: Principal, key: str) -> FrameworkReport:
        framework = self._frameworks.get(key)
        if framework is None:
            raise NotFoundError(
                f"Unknown framework. Use one of: {', '.join(sorted(self._frameworks))}."
            )
        return evaluate(framework, await self.signals(actor))
