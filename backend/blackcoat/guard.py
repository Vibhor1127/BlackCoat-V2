"""Deterministic BlackCoat Guard policy boundary.

Default deny. Models and callers cannot weaken these policies. External AI data
classes are separated so a confidential or restricted document never goes to an
external provider merely because a gateway could pseudonymize it.
"""

from dataclasses import dataclass
from enum import StrEnum


class DataCategory(StrEnum):
    SYNTHETIC = "synthetic"
    PUBLIC_LEGAL = "public_legal"
    AUTHORIZED_ANONYMIZED = "authorized_anonymized"
    CONFIDENTIAL_CLIENT = "confidential_client"
    RESTRICTED_FINANCIAL_IDENTITY = "restricted_financial_identity"


class Operation(StrEnum):
    LOCAL_RESEARCH = "local_research"
    EXTERNAL_INFERENCE = "external_inference"
    EXTERNAL_EMBEDDING = "external_embedding"
    EXTERNAL_RERANKING = "external_reranking"
    EXTERNAL_VISION = "external_vision"
    EXTERNAL_TRANSLATION = "external_translation"
    EXTERNAL_COMMUNICATION = "external_communication"
    PROFESSIONAL_APPROVAL = "professional_approval"


EXTERNAL_OPERATIONS = frozenset(
    {
        Operation.EXTERNAL_INFERENCE,
        Operation.EXTERNAL_EMBEDDING,
        Operation.EXTERNAL_RERANKING,
        Operation.EXTERNAL_VISION,
        Operation.EXTERNAL_TRANSLATION,
    }
)


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    code: str
    reason: str


class BlackCoatGuard:
    """Default-deny policies that models cannot modify or bypass."""

    def decide(
        self,
        operation: Operation,
        data_category: DataCategory,
        *,
        approved_anonymized_external: bool = False,
    ) -> GuardDecision:
        if operation in {
            Operation.EXTERNAL_COMMUNICATION,
            Operation.PROFESSIONAL_APPROVAL,
        }:
            return GuardDecision(
                False,
                "HUMAN_AUTHORITY_REQUIRED",
                "A human professional must authorise this operation.",
            )
        if operation is Operation.LOCAL_RESEARCH:
            return GuardDecision(
                True,
                "LOCAL_RESEARCH_ALLOWED",
                "Local research is permitted within the authorised matter boundary.",
            )
        if operation in EXTERNAL_OPERATIONS:
            if data_category in {
                DataCategory.CONFIDENTIAL_CLIENT,
                DataCategory.RESTRICTED_FINANCIAL_IDENTITY,
            }:
                return GuardDecision(
                    False,
                    "CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED",
                    "Confidential or restricted data is denied for external AI by default, "
                    "including inference, embeddings, reranking, vision and translation.",
                )
            if data_category is DataCategory.AUTHORIZED_ANONYMIZED:
                if approved_anonymized_external:
                    return GuardDecision(
                        True,
                        "AUTHORIZED_ANONYMIZED_EXTERNAL_APPROVED",
                        "Approved anonymized evaluation data may use an approved external model.",
                    )
                return GuardDecision(
                    False,
                    "ANONYMIZED_EXTERNAL_APPROVAL_REQUIRED",
                    "Anonymized data needs separate written approval and verified provider terms.",
                )
            if data_category in {
                DataCategory.SYNTHETIC,
                DataCategory.PUBLIC_LEGAL,
            }:
                return GuardDecision(
                    True,
                    "APPROVED_DATA_CATEGORY",
                    "Public or synthetic data is permitted for approved external providers "
                    "within the development trial policy.",
                )
        return GuardDecision(
            False,
            "DEFAULT_DENY",
            "No explicit policy allows this operation.",
        )
