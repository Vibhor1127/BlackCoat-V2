"""Build the synthetic dev/held-out retrieval benchmark v2 fixture.

Synthetic only. No real statute or judgment is represented.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "data/evaluation/semantic_retrieval_benchmark.json"
d = json.loads(src.read_text(encoding="utf-8"))
for c in d["cases"]:
    c["split"] = "dev"
central = next(s for s in d["sources"] if s["key"] == "in:synthetic:central-tax-code:2026")
cur = next(v for v in central["versions"] if v["id"] == "syn-central-current")
cur["passages"].extend(
    [
        {
            "id": "syn-ct-28",
            "anchor": "section:28",
            "citation": "Synthetic Central Tax Code, 2026, s. 28",
            "text": "A supplier amendment to a tax invoice must be reported in the return for the tax period in which the amendment is made, and the recipient must reconcile any change before claiming input credit.",
        },
        {
            "id": "syn-ct-29",
            "anchor": "section:29",
            "citation": "Synthetic Central Tax Code, 2026, s. 29",
            "text": "An e-way bill must be generated before movement of goods exceeding the notified value and may be cancelled electronically within twenty-four hours if the goods are not transported.",
        },
        {
            "id": "syn-ct-30",
            "anchor": "section:30",
            "citation": "Synthetic Central Tax Code, 2026, s. 30",
            "text": "An adjudicating authority must give a reasonable opportunity of hearing before passing an order, and an ex parte order passed without such opportunity must be set aside and remitted for fresh consideration.",
        },
        {
            "id": "syn-ct-31",
            "anchor": "section:31",
            "citation": "Synthetic Central Tax Code, 2026, s. 31",
            "text": "A notice issued by an officer who has no jurisdiction over the person or subject matter is void and consent of the taxpayer cannot cure the defect.",
        },
        {
            "id": "syn-ct-32",
            "anchor": "section:32",
            "citation": "Synthetic Central Tax Code, 2026, s. 32",
            "text": "A clerical discrepancy in the annual return that does not affect the tax payable may be explained in the annual return response, but a discrepancy that changes tax liability requires a revised payment.",
        },
        {
            "id": "syn-ct-33",
            "anchor": "section:33",
            "citation": "Synthetic Central Tax Code, 2026, s. 33",
            "text": "Where an invoice is amended by the supplier after the recipient has claimed input credit, the recipient must adjust the credit in the return for the period in which the amendment is communicated.",
        },
        {
            "id": "syn-ct-34",
            "anchor": "section:34",
            "citation": "Synthetic Central Tax Code, 2026, s. 34",
            "text": "A deduction credit mismatch requires the taxpayer to reconcile the certificate, the counterparty return and its own return before credit is allowed.",
        },
    ]
)
hist = next(v for v in central["versions"] if v["id"] == "syn-central-historical")
hist["passages"].append(
    {
        "id": "syn-ct-23-old",
        "anchor": "section:23",
        "citation": "Synthetic Central Tax Code, 2026, s. 23 (historical text)",
        "text": "An appeal must be filed within forty-five days of service of the order under the earlier version of this synthetic provision.",
    }
)
d["sources"].append(
    {
        "key": "in:synthetic:tribunal-digest:2026",
        "title": "Synthetic Appellate Digest, 2026 (evaluation fixture)",
        "short_title": "Synthetic Appellate Digest",
        "source_type": "synthetic_evaluation",
        "jurisdiction": "Synthetic Union",
        "versions": [
            {
                "id": "syn-digest-current",
                "label": "Synthetic evaluation appellate digest",
                "sha256": "4" * 64,
                "effective_from": "2026-04-01T00:00:00Z",
                "effective_to": None,
                "version_status": "current",
                "passages": [
                    {
                        "id": "syn-dig-1",
                        "anchor": "holding:1",
                        "citation": "Synthetic Appellate Digest, 2026, holding:1",
                        "text": "Where the supplier failed to upload an invoice but the recipient proves receipt of goods and payment of tax, input credit is not automatically disallowed.",
                    },
                    {
                        "id": "syn-dig-2",
                        "anchor": "holding:2",
                        "citation": "Synthetic Appellate Digest, 2026, holding:2",
                        "text": "Where the recipient cannot prove receipt of goods or payment of tax, input credit is denied even if the invoice appears on the portal.",
                    },
                    {
                        "id": "syn-dig-3",
                        "anchor": "holding:3",
                        "citation": "Synthetic Appellate Digest, 2026, holding:3",
                        "text": "A minor clerical mismatch in an e-way bill does not justify detention where the goods and transport documents correspond.",
                    },
                    {
                        "id": "syn-dig-4",
                        "anchor": "holding:4",
                        "citation": "Synthetic Appellate Digest, 2026, holding:4",
                        "text": "An ex parte order passed without an opportunity of hearing violates natural justice and is set aside and remitted for fresh decision.",
                    },
                ],
            }
        ],
    }
)
heldout = [
    {
        "query": "e-way bill cancellation when goods are not transported",
        "expected": ["Synthetic Central Tax Code|section:29"],
        "misleading": ["Synthetic Central Tax Code|section:16"],
        "category": "procedural_lookup",
        "split": "heldout",
    },
    {
        "query": "ex parte order passed without opportunity of hearing",
        "expected": [
            "Synthetic Central Tax Code|section:30",
            "Synthetic Appellate Digest|holding:4",
        ],
        "misleading": ["Synthetic Central Tax Code|section:22"],
        "category": "natural_justice",
        "split": "heldout",
    },
    {
        "query": "notice issued by officer lacking jurisdiction is void",
        "expected": ["Synthetic Central Tax Code|section:31"],
        "misleading": ["Synthetic Central Tax Code|section:19"],
        "category": "jurisdiction_relevance",
        "split": "heldout",
    },
    {
        "query": "GSTR-9 clerical discrepancy in annual return that does not change tax payable",
        "expected": ["Synthetic Central Tax Code|section:32"],
        "misleading": ["Synthetic Central Tax Code|section:22"],
        "category": "annual_return_discrepancy",
        "split": "heldout",
    },
    {
        "query": "supplier amends invoice after recipient claimed input credit",
        "expected": [
            "Synthetic Central Tax Code|section:33",
            "Synthetic Central Tax Code|section:28",
        ],
        "misleading": ["Synthetic Central Tax Code|section:14"],
        "category": "supplier_amendment",
        "split": "heldout",
    },
    {
        "query": "recipient cannot prove receipt of goods or payment of tax but invoice appears on portal",
        "expected": ["Synthetic Appellate Digest|holding:2"],
        "misleading": ["Synthetic Appellate Digest|holding:1"],
        "category": "adverse_authority",
        "split": "heldout",
    },
    {
        "query": "supplier did not upload invoice but recipient proves receipt and tax payment",
        "expected": ["Synthetic Appellate Digest|holding:1"],
        "misleading": ["Synthetic Appellate Digest|holding:2"],
        "category": "favourable_authority",
        "split": "heldout",
    },
    {
        "query": "minor clerical mismatch in e-way bill during detention of goods",
        "expected": ["Synthetic Appellate Digest|holding:3"],
        "misleading": ["Synthetic Central Tax Code|section:29"],
        "category": "misleading_authority",
        "split": "heldout",
    },
    {
        "query": "conditions for claiming state input credit and state invoice particulars",
        "expected": [
            "Synthetic State Tax Code|section:10",
            "Synthetic State Tax Code|section:11",
        ],
        "misleading": ["Synthetic Central Tax Code|section:10"],
        "category": "jurisdiction_relevance",
        "split": "heldout",
    },
    {
        "query": "time allowed to respond to assessment notice and submit documents electronically",
        "expected": [
            "Synthetic Central Tax Code|section:19",
            "Synthetic Central Tax Code|section:21",
        ],
        "category": "multi_relevant",
        "split": "heldout",
    },
    {
        "query": "deduction credit mismatch reconciliation with certificate and counterparty return",
        "expected": [
            "Synthetic Central Tax Code|section:34",
            "Synthetic Central Tax Code|section:25",
        ],
        "category": "multi_relevant",
        "split": "heldout",
    },
    {
        "query": "patent infringement damages for a pharmaceutical composition",
        "expected": [],
        "unanswerable": True,
        "category": "unanswerable_abstention",
        "split": "heldout",
    },
]
d["cases"].extend(heldout)
d["name"] = "GST statutory, rules, judicial-digest and procedural retrieval benchmark v2"
d["version"] = "2026-12-17"
d["description"] = (
    "Synthetic governed evaluation corpus with dev and held-out cases, historical/current versions, "
    "jurisdiction filters, misleading authorities, favourable and adverse synthetic appellate holdings, "
    "multi-relevant questions and unanswerable questions. All passages are synthetic and carry no "
    "legal authority. Relevance is fixed here and never derived from scores."
)
d["temporal_checks"] = {
    "source_key": "in:synthetic:central-tax-code:2026",
    "anchor": "section:10",
    "current_expected_passage_id": "syn-ct-10",
    "historical_date": "2025-01-01",
    "historical_expected_passage_id": "syn-ct-10-old",
    "jurisdiction": "Synthetic Union",
    "historical_version_checks": [
        {
            "query": "tax invoice invoice date",
            "historical_date": "2025-01-01",
            "expected_passage_id": "syn-ct-10-old",
            "current_expected_passage_id": "syn-ct-10",
        },
        {
            "query": "appeal filed within days of service of order",
            "historical_date": "2025-01-01",
            "expected_passage_id": "syn-ct-23-old",
            "current_expected_passage_id": "syn-it-23",
        },
    ],
}
path = ROOT / "data/evaluation/semantic_retrieval_benchmark_v2.json"
path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
print("cases", len(d["cases"]), "dev", sum(c["split"] == "dev" for c in d["cases"]), "heldout", sum(c["split"] == "heldout" for c in d["cases"]))
print("passages", sum(len(v["passages"]) for s in d["sources"] for v in s["versions"]))
