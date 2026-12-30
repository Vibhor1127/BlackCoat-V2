"""CGST Rules layout regressions: annexures, wrapped titles, explicit hints."""

import pytest
from blackcoat.legal_ingest import LegalIngestError
from blackcoat.rules_parser import parse_rule_pages

LABEL = "CGST Rules, 2017"


def anchors(result) -> list[str]:  # noqa: ANN001
    return [passage.anchor for passage in result.passages]


def test_annexure_items_are_not_mistaken_for_rules() -> None:
    pages = [
        (
            1,
            [
                "1. Short title and Commencement.-(1) These rules may be called.",
                "(2) They shall come into force on 22nd June, 2017.",
                "ANNEXURE",
                "2. 0702 Tomatoes, fresh or chilled.",
                "3. 0703 Onions, shallots, garlic, leeks.",
                "2. Definitions.-In these rules, unless the context otherwise requires,-",
                "(a) Act means the Central Goods and Services Tax Act, 2017.",
            ],
        )
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=2)
    assert anchors(result) == ["rule:1", "rule:2"]
    assert "Tomatoes" not in "\n".join(passage.text for passage in result.passages)


def test_wrapped_title_with_separator_on_a_later_line_is_accepted() -> None:
    pages = [
        (
            5,
            [
                "1. Short title.-(1) These rules may be called the CGST Rules.",
                "2. Certification of copies of the advance rulings pronounced by the",
                "Appellate Authority for Advance Rulings.-(1) On an application.",
            ],
        )
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=2)
    assert anchors(result) == ["rule:1", "rule:2"]
    assert result.passages[-1].text.startswith("Certification of copies")


def test_explicit_heading_hint_accepts_a_title_without_a_separator() -> None:
    pages = [
        (
            9,
            [
                "1. Short title.-(1) These rules may be called the CGST Rules.",
                "2. Payment of tax, interest, penalty and other amounts",
                "The amount shall be paid in the manner specified.",
            ],
        )
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=2, explicit_rules=(2,))
    assert anchors(result) == ["rule:1", "rule:2"]


def test_heading_without_a_separator_fails_closed_instead_of_guessing() -> None:
    pages = [
        (
            4,
            [
                "1. Short title.-(1) These rules may be called the CGST Rules.",
                "2. Payment of tax and other amounts",
                "No separator is visible on this heading.",
            ],
        )
    ]
    with pytest.raises(LegalIngestError, match="missing rules: 2"):
        parse_rule_pages(pages, rules_label=LABEL, expected_rules=2)


def test_omitted_rule_is_allowed_once_and_only_once() -> None:
    pages = [(7, ["1. Short title.-(1) Text.", "3. Third rule.-(1) Text of rule three."])]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=3, omitted_rules=(2,))
    assert anchors(result) == ["rule:1", "rule:3"]

    with pytest.raises(LegalIngestError, match="declared omitted were extracted"):
        parse_rule_pages(
            [(7, ["1. Short title.-(1) Text.", "2. Second rule.-(1) Text of rule two."])],
            rules_label=LABEL,
            expected_rules=2,
            omitted_rules=(2,),
        )


def test_page_numbers_and_rule_numbers_are_preserved() -> None:
    pages = [
        (4, ["1. Short title and Commencement.-(1) These rules may be called."]),
        (5, ["2. Definitions.-In these rules, unless the context otherwise requires,-"]),
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=2)
    assert [(passage.page_number, passage.section_number) for passage in result.passages] == [
        (4, "1"),
        (5, "2"),
    ]
    assert result.passages[0].citation == "CGST Rules, 2017, r. 1"


def test_inserted_rule_suffix_has_its_own_anchor() -> None:
    pages = [
        (
            30,
            [
                "1. Short title.-(1) Text.",
                "2. Value of supply.-(1) Text.",
                "2A. Value in case of lottery.-(1) Text of the inserted rule.",
            ],
        )
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=2)
    assert "rule:2A" in anchors(result)


def test_proviso_and_explanation_keep_their_kind_and_rule_anchor() -> None:
    pages = [
        (10, ["1. Composition levy.-(1) A registered person may opt to pay tax."]),
        (11, ["Provided that the option shall lapse from the date of cancellation."]),
        (12, ["Explanation.-For the purposes of this rule, turnover means aggregate turnover."]),
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=1)
    kinds = {(passage.anchor, passage.kind) for passage in result.passages}
    assert ("rule:1", "proviso") in kinds
    assert ("rule:1", "explanation") in kinds


def test_cover_matter_and_page_footers_are_not_rules() -> None:
    pages = [
        (
            1,
            [
                "Central Goods and Services Tax (CGST) Rules, 2017",
                "Part - A (Rules)",
                "Page 1 of 171",
            ],
        ),
        (4, ["1. Short title.-(1) Text.", "Page 1 of 171"]),
    ]
    result = parse_rule_pages(pages, rules_label=LABEL, expected_rules=1)
    assert anchors(result) == ["rule:1"]
    assert "Page 1 of 171" not in result.passages[0].text
