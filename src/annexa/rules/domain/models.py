from datetime import date

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from annexa.inventory.domain.value_objects import ProviderRole, RiskTier


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    roles: list[ProviderRole] | None = None
    risk_tiers: list[RiskTier] | None = None
    article_6_3_exempt: bool | None = None


class Obligation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^OBL-[A-Z0-9-]+$")
    title: str = Field(min_length=3, max_length=200)
    article: str
    applies_from: date
    conditions: Condition
    source: HttpUrl
    note: str | None = None


class RulePack(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    description: str
    regulation: str
    reviewed_on: date
    sources: list[HttpUrl]
    obligations: list[Obligation]

    @model_validator(mode="after")
    def _unique_ids(self) -> "RulePack":
        ids = [o.id for o in self.obligations]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"Duplicate obligation ids: {sorted(duplicates)}")
        return self
