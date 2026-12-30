from blackcoat.guard import BlackCoatGuard, DataCategory, Operation


def test_guard_blocks_professional_approval() -> None:
    decision = BlackCoatGuard().decide(
        Operation.PROFESSIONAL_APPROVAL,
        DataCategory.SYNTHETIC,
    )
    assert decision.allowed is False
    assert decision.code == "HUMAN_AUTHORITY_REQUIRED"


def test_guard_blocks_external_communication() -> None:
    decision = BlackCoatGuard().decide(
        Operation.EXTERNAL_COMMUNICATION,
        DataCategory.PUBLIC_LEGAL,
    )
    assert decision.allowed is False


def test_guard_blocks_confidential_external_inference() -> None:
    decision = BlackCoatGuard().decide(
        Operation.EXTERNAL_INFERENCE,
        DataCategory.CONFIDENTIAL_CLIENT,
    )
    assert decision.allowed is False


def test_guard_allows_local_research() -> None:
    decision = BlackCoatGuard().decide(
        Operation.LOCAL_RESEARCH,
        DataCategory.CONFIDENTIAL_CLIENT,
    )
    assert decision.allowed


def test_guard_allows_approved_external_data_category() -> None:
    decision = BlackCoatGuard().decide(
        Operation.EXTERNAL_INFERENCE,
        DataCategory.PUBLIC_LEGAL,
    )
    assert decision.allowed
    assert decision.code == "APPROVED_DATA_CATEGORY"
