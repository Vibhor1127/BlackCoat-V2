"""Deterministic BlackCoat Guard policy boundary."""

from dataclasses import dataclass
from enum import StrEnum


class DataCategory(StrEnum):
    SYNTHETIC = "synthetic"
    PUBLIC_LEGAL = "public_legal"
    CONFIDENTIAL_CLIENT = "confidential_client"


class Operation(StrEnum):
    LOCAL_RESEARCH = "local_research"
    EXTERNAL_INFERENCE = "external_inference"
    EXTERNAL_COMMUNICATION = "external_communication"
    PROFESSIONAL_APPROVAL = "professional_approval"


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
        if (
            operation is Operation.EXTERNAL_INFERENCE
            and data_category is DataCategory.CONFIDENTIAL_CLIENT
        ):
            return GuardDecision(
                False,
                "CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED",
                "Confidential client data is denied for external inference by default.",
            )
        if operation is Operation.LOCAL_RESEARCH:
            return GuardDecision(
                True,
                "LOCAL_RESEARCH_ALLOWED",
                "Local research is permitted within the authorised matter boundary.",
            )
        if operation is Operation.EXTERNAL_INFERENCE and data_category in {
            DataCategory.SYNTHETIC,
            DataCategory.PUBLIC_LEGAL,
        }:
            return GuardDecision(
                True,
                "APPROVED_DATA_CATEGORY",
                "The data category is permitted for approved external inference providers.",
            )
        return GuardDecision(
            False,
            "DEFAULT_DENY",
            "No explicit policy allows this operation.",
        )
