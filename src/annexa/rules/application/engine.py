from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError

from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.rules.domain.models import Obligation, RulePack


class RulePackValidationError(Exception):
    pass


def load_rulepack(path: Path) -> RulePack:
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return RulePack.model_validate(data)
    except FileNotFoundError as e:
        raise RulePackValidationError(f"Rule pack not found at {path}") from e
    except (ValidationError, yaml.YAMLError) as e:
        raise RulePackValidationError(f"Rule pack at {path} is invalid: {e}") from e


def evaluate_obligations(
    role: ProviderRole,
    tier: RiskTier,
    rulepack: RulePack,
    *,
    article_6_3_exempt: bool = False,
) -> list[Obligation]:
    applicable: list[Obligation] = []
    for obligation in rulepack.obligations:
        cond = obligation.conditions
        if cond.roles is not None and role not in cond.roles:
            continue
        if cond.risk_tiers is not None and tier not in cond.risk_tiers:
            continue
        if cond.article_6_3_exempt is not None and cond.article_6_3_exempt != article_6_3_exempt:
            continue
        applicable.append(obligation)
    return sorted(applicable, key=lambda o: (o.applies_from, o.id))


def upcoming(obligations: list[Obligation], today: date) -> list[Obligation]:
    return [o for o in obligations if o.applies_from > today]
