from blackcoat.guard import BlackCoatGuard, DataCategory, Operation


def test_guard_blocks_professional_approval() -> None:
    decision = BlackCoatGuard().decide(Operation.PROFESSIONAL_APPROVAL, DataCategory.SYNTHETIC)
    assert decision.allowed is False
    assert decision.code == "HUMAN_AUTHORITY_REQUIRED"


def test_guard_blocks_confidential_external_inference() -> None:
    decision = BlackCoatGuard().decide(Operation.EXTERNAL_INFERENCE, DataCategory.CONFIDENTIAL_CLIENT)
    assert decision.allowed is False


def test_guard_allows_local_research() -> None:
    assert BlackCoatGuard().decide(Operation.LOCAL_RESEARCH, DataCategory.CONFIDENTIAL_CLIENT).allowed
