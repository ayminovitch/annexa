from enum import StrEnum


class SystemState(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    STALE = "stale"
    RETIRED = "retired"


class ProviderRole(StrEnum):
    PROVIDER = "provider"
    DEPLOYER = "deployer"
    IMPORTER = "importer"
    DISTRIBUTOR = "distributor"
    NOT_APPLICABLE = "not_applicable"


class RiskTier(StrEnum):
    UNCLASSIFIED = "unclassified"
    MINIMAL_RISK = "minimal_risk"
    TRANSPARENCY_RISK = "transparency_risk"
    HIGH_RISK = "high_risk"
    HIGH_RISK_PRODUCT = "high_risk_product"
    PROHIBITED_PRACTICE = "prohibited_practice"
    GPAI_MODEL = "gpai_model"
