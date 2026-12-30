"""Tests for the independent deterministic legal verifier."""

from decimal import Decimal

from blackcoat.verifier import (
    EvidenceFact,
    ProposedClaim,
    VerifiedPassage,
    verify_answer,
)

SHA = "a" * 64


def passage(**overrides: object) -> VerifiedPassage:
    base = {
        "passage_id": "p1",
        "citation": "Synthetic Act 2017 s. 16",
        "exact_text": "Input tax credit is available subject to synthetic conditions.",
        "version_sha256": SHA,
        "version_status": "current",
        "jurisdiction": "Synthetic Union",
        "kind": "section",
        "professional_reviewed": True,
    }
    base.update(overrides)
    return VerifiedPassage(**base)


def law_claim(**overrides: object) -> ProposedClaim:
    base = {
        "claim_id": "c-law",
        "kind": "law",
        "text": "Synthetic conditions govern input credit.",
        "citation": "Synthetic Act 2017 s. 16",
        "passage_id": "p1",
        "quoted_text": "Input tax credit is available subject to synthetic conditions.",
        "version_sha256": SHA,
    }
    base.update(overrides)
    return ProposedClaim(**base)


def facts() -> list[EvidenceFact]:
    return [
        EvidenceFact("f1", "Synthetic invoice is available.", ("ev-1",), True),
        EvidenceFact("f2", "Receipt of service is denied by the synthetic buyer.", ("ev-2",), True),
    ]


def status_map(result: object) -> dict[str, str]:
    return {item.claim_id: item.status for item in result.claims}  # type: ignore[attr-defined]


def test_valid_chain_is_approved_with_all_layers_checked() -> None:
    result = verify_answer(
        [
            ProposedClaim("c-fact", "fact", "Synthetic invoice is recorded.", ("f1",)),
            law_claim(),
            ProposedClaim(
                "c-calc",
                "calculation",
                "The excess credit is INR 100.",
                stated_amount=Decimal("100"),
                computed_amount=Decimal("100"),
            ),
            ProposedClaim(
                "c-remedy",
                "remedy",
                "A refund application follows from the verified demand.",
                predicate_claim_ids=("c-law", "c-calc"),
            ),
        ],
        passages=[passage()],
        evidence_facts=facts(),
        required_jurisdiction="Synthetic Union",
    )
    assert status_map(result) == {
        "c-fact": "approved",
        "c-law": "approved",
        "c-calc": "approved",
        "c-remedy": "approved",
    }
    law_result = next(item for item in result.claims if item.claim_id == "c-law")
    assert {"citation_identity", "exact_passage_support", "professional_review"} <= set(
        law_result.checks
    )
    assert result.professional_review_required is True


def test_fabricated_citation_quote_mismatch_and_bad_version_are_withheld() -> None:
    result = verify_answer(
        [
            law_claim(claim_id="missing", passage_id="does-not-exist"),
            law_claim(claim_id="wrong-citation", citation="Synthetic Act 2017 s. 17"),
            law_claim(claim_id="wrong-quote", quoted_text="Credit is always denied."),
            law_claim(claim_id="wrong-hash", version_sha256="b" * 64),
        ],
        passages=[passage()],
        evidence_facts=facts(),
    )
    assert set(status_map(result).values()) == {"withheld"}
    codes = {issue.code for item in result.claims for issue in item.issues}
    assert {
        "citation_not_found",
        "citation_identity_mismatch",
        "quote_not_in_passage",
        "version_hash_mismatch",
    } <= codes


def test_temporal_jurisdiction_review_and_exception_checks() -> None:
    result = verify_answer(
        [law_claim(claim_id="c1")],
        passages=[passage(version_status="superseded")],
        evidence_facts=facts(),
        required_jurisdiction="Synthetic State",
    )
    codes = {issue.code for issue in result.claims[0].issues}
    assert "version_inapplicable" in codes
    assert "jurisdiction_mismatch" in codes

    pending = verify_answer(
        [law_claim(claim_id="c2")],
        passages=[passage(professional_reviewed=False)],
        evidence_facts=facts(),
    )
    assert {issue.code for issue in pending.claims[0].issues} == {"professional_review_pending"}

    without_proviso = verify_answer(
        [law_claim(claim_id="c3", text="General rule applies.")],
        passages=[passage(kind="proviso")],
        evidence_facts=facts(),
    )
    assert "exception_not_addressed" in {issue.code for issue in without_proviso.claims[0].issues}
    with_proviso = verify_answer(
        [law_claim(claim_id="c4", text="The proviso limits the general rule.")],
        passages=[passage(kind="proviso")],
        evidence_facts=facts(),
    )
    assert status_map(with_proviso) == {"c4": "approved"}


def test_unsupported_fact_contradiction_wrong_amount_and_remedy_are_withheld() -> None:
    result = verify_answer(
        [
            ProposedClaim("no-evidence", "fact", "Synthetic fact.", ()),
            ProposedClaim("unverified", "fact", "Synthetic fact.", ("missing",)),
            ProposedClaim(
                "contradicted",
                "fact",
                "Receipt is admitted and denied.",
                ("f1",),
                contradicted_fact_ids=("f2",),
            ),
            ProposedClaim(
                "admission",
                "fact",
                "The buyer admits receipt of service.",
                ("f2",),
            ),
            ProposedClaim(
                "bad-calc",
                "calculation",
                "Excess credit is INR 200.",
                stated_amount=Decimal("200"),
                computed_amount=Decimal("100"),
            ),
            ProposedClaim(
                "bad-remedy",
                "remedy",
                "Refund is automatic.",
                predicate_claim_ids=("bad-calc",),
            ),
            ProposedClaim("orphan-remedy", "remedy", "Stay follows."),
        ],
        passages=[passage()],
        evidence_facts=facts(),
    )
    assert set(status_map(result).values()) == {"withheld"}
    codes = {issue.code for item in result.claims for issue in item.issues}
    assert {
        "fact_without_evidence",
        "fact_unverified",
        "contradictory_evidence",
        "inappropriate_admission",
        "amount_mismatch",
        "remedy_predicate_unresolved",
        "remedy_predicate_missing",
    } <= codes


def test_adverse_authorities_are_preserved_not_suppressed() -> None:
    result = verify_answer(
        [law_claim()],
        passages=[passage()],
        evidence_facts=facts(),
        adverse_authority_ids=("adverse-p1",),
    )
    assert result.adverse_authorities_preserved == ("adverse-p1",)
