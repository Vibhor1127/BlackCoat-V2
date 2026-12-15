"""GST reconciliation edge-case regressions: payments, amendments, reversals and notes."""

from blackcoat.gst_reconciliation import GstRecord, reconcile_gst


def test_rounding_difference_and_partial_payments_do_not_create_exposure() -> None:
    records = [
        GstRecord(
            record_id="sr-r",
            source_type="sales_register",
            tax_period="2024-07",
            invoice_no="INV-R",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            rate="18",
            cgst="180.00",
            sgst="0.02",
            source_reference="sales register rounding row",
        ),
        GstRecord(
            record_id="pay-1",
            source_type="payment_record",
            tax_period="2024-07",
            invoice_no="INV-R",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="400.00",
            source_reference="bank statement row 1",
        ),
        GstRecord(
            record_id="pay-2",
            source_type="payment_record",
            tax_period="2024-07",
            invoice_no="INV-R",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="300.00",
            source_reference="bank statement row 2",
        ),
        GstRecord(
            record_id="pay-unlinked",
            source_type="payment_record",
            tax_period="2024-07",
            invoice_no="INV-MISSING",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="50.00",
            source_reference="bank statement row 3",
        ),
    ]
    result = reconcile_gst(records, tax_period="2024-07")
    rounding = next(row for row in result["discrepancies"] if row["kind"] == "rounding_difference")
    assert rounding["clerical_candidate"] is True
    assert rounding["potential_revenue_impact"] == "0.00"
    assert rounding["differences"]["total_tax"] == "0.02"
    assert result["summary"]["gross_potential_revenue_impact"] == "0.00"
    assert result["summary"]["clerical_candidate_total"] == "180.02"

    payment = next(
        row
        for row in result["payments"]
        if row["invoice"] is not None and row["invoice"]["invoice_no"] == "INV-R"
    )
    assert payment["status"] == "partially_paid"
    assert payment["payment_amount"] == "700.00"
    assert payment["remaining_amount"] == "300.00"
    assert payment["payment_record_ids"] == ["pay-1", "pay-2"]
    unlinked = next(row for row in result["payments"] if row["status"] == "unlinked_payment")
    assert unlinked["invoice"] is None
    assert any(row["kind"] == "payment_without_invoice" for row in result["discrepancies"])


def test_multiple_amendments_keep_lineage_and_count_one_exposure_plus_partial_itc_reversal() -> (
    None
):
    records = [
        GstRecord(
            record_id="si-a",
            source_type="supplier_invoice",
            tax_period="2024-07",
            invoice_no="INV-A",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="180.00",
            source_reference="supplier invoice PDF p1",
        ),
        GstRecord(
            record_id="pr-a",
            source_type="purchase_register",
            tax_period="2024-07",
            invoice_no="INV-A",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="180.00",
            source_reference="ITC register row A",
        ),
        GstRecord(
            record_id="2b-a",
            source_type="gstr2b",
            tax_period="2024-07",
            invoice_no="INV-A",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="180.00",
            source_reference="GSTR-2B row A",
        ),
        GstRecord(
            record_id="am-1",
            source_type="supplier_amendment",
            tax_period="2024-08",
            invoice_no="INV-A-A1",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-A",
            taxable_value="1000.00",
            igst="150.00",
            source_reference="amendment portal row 1",
        ),
        GstRecord(
            record_id="am-2",
            source_type="supplier_amendment",
            tax_period="2024-09",
            invoice_no="INV-A-A2",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-A",
            taxable_value="1000.00",
            igst="100.00",
            source_reference="amendment portal row 2",
        ),
        GstRecord(
            record_id="rev-1",
            source_type="electronic_ledger",
            tax_period="2024-09",
            invoice_no="ITC-REV-1",
            supplier_gstin="09AAAAA0000A1Z5",
            reversal_of="INV-A",
            taxable_value="500.00",
            igst="90.00",
            source_reference="electronic credit ledger reversal row",
        ),
    ]
    result = reconcile_gst(records, tax_period="2024-07")
    history = result["amendments"]
    assert len(history) == 1
    assert history[0]["lineage_complete"] is True
    assert history[0]["original"]["record_id"] == "si-a"
    assert [row["record"]["record_id"] for row in history[0]["amendments"]] == ["am-1", "am-2"]
    assert history[0]["amendment_count"] == 2
    entries = [
        row for row in result["discrepancies"] if row["kind"] == "supplier_amendment_difference"
    ]
    assert sorted(row["potential_revenue_impact"] for row in entries) == ["30.00", "80.00"]
    assert result["summary"]["gross_potential_revenue_impact"] == "80.00"
    assert result["summary"]["overlap_adjusted_total"] == "30.00"

    reversal = result["itc_reversals"][0]
    assert reversal["status"] == "partial_reversal"
    assert reversal["gross_itc"] == "180.00"
    assert reversal["partial_reversal"] == "90.00"
    assert reversal["net_itc"] == "90.00"
    assert result["summary"]["legal_entitlement_determined"] is False
    assert result["summary"]["liability_admitted"] is False


def test_excess_and_unlinked_itc_reversals_are_flagged_without_liability() -> None:
    records = [
        GstRecord(
            record_id="pr-e",
            source_type="purchase_register",
            tax_period="2024-07",
            invoice_no="INV-E",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="100.00",
            source_reference="ITC register row E",
        ),
        GstRecord(
            record_id="rev-e",
            source_type="electronic_ledger",
            tax_period="2024-08",
            invoice_no="ITC-REV-E",
            supplier_gstin="09AAAAA0000A1Z5",
            reversal_of="INV-E",
            igst="120.00",
            source_reference="ledger reversal row E",
        ),
        GstRecord(
            record_id="rev-u",
            source_type="electronic_ledger",
            tax_period="2024-08",
            invoice_no="ITC-REV-U",
            supplier_gstin="09AAAAA0000A1Z5",
            reversal_of="INV-NOPE",
            igst="10.00",
            source_reference="ledger reversal row U",
        ),
    ]
    result = reconcile_gst(records, tax_period="2024-07")
    excess = next(row for row in result["itc_reversals"] if row["status"] == "excess_reversal")
    assert excess["excess_reversal"] == "20.00"
    assert excess["net_itc"] == "0.00"
    unlinked = next(row for row in result["itc_reversals"] if row["status"] == "unlinked_reversal")
    assert unlinked["invoice"] is None
    kinds = {row["kind"] for row in result["discrepancies"]}
    assert "itc_reversal_excess" in kinds
    assert "itc_reversal_without_invoice" in kinds
    assert result["summary"]["gross_potential_revenue_impact"] == "0.00"
    assert result["summary"]["liability_admitted"] is False


def test_duplicate_notes_and_incomplete_records_are_reported_without_inflation() -> None:
    records = [
        GstRecord(
            record_id="si-n",
            source_type="supplier_invoice",
            tax_period="2024-07",
            invoice_no="INV-N",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="100.00",
            source_reference="supplier invoice PDF p2",
        ),
        GstRecord(
            record_id="cn-1",
            source_type="credit_note",
            tax_period="2024-08",
            invoice_no="CN-1",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-N",
            taxable_value="100.00",
            igst="10.00",
            source_reference="credit note PDF p1",
        ),
        GstRecord(
            record_id="cn-2",
            source_type="credit_note",
            tax_period="2024-08",
            invoice_no="CN-1",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-N",
            taxable_value="100.00",
            igst="10.00",
            source_reference="credit note PDF p1 duplicate row",
        ),
    ]
    result = reconcile_gst(records, tax_period="2024-07")
    assert len(result["notes"]) == 1
    duplicate = next(row for row in result["discrepancies"] if row["kind"] == "duplicate_record")
    assert duplicate["differences"]["total_tax"] == "10.00"
    assert result["summary"]["duplicate_record_total"] == "10.00"
    assert result["summary"]["gross_potential_revenue_impact"] == "0.00"
    assert not any(row["kind"] == "credit_note_without_original" for row in result["discrepancies"])

    incomplete = reconcile_gst(
        [
            GstRecord(
                record_id="only-sales",
                source_type="sales_register",
                tax_period="2024-07",
                invoice_no="INV-ONLY",
                supplier_gstin="09AAAAA0000A1Z5",
                igst="18.00",
                source_reference="sales register p1",
            ),
            GstRecord(
                record_id="no-ref",
                source_type="sales_register",
                tax_period="2024-07",
                invoice_no="INV-NOREF",
                supplier_gstin="09AAAAA0000A1Z5",
                igst="18.00",
            ),
        ],
        tax_period="2024-07",
    )
    assert incomplete["coverage"]["complete"] is False
    assert "no gstr1 records" in " ".join(incomplete["coverage"]["gaps"]).lower()
    assert "no-ref" in incomplete["coverage"]["missing_source_references"]
    assert incomplete["discrepancies"] == []
    assert incomplete["summary"]["gross_potential_revenue_impact"] == "0.00"
