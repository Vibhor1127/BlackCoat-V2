# Governed legal knowledge acquisition programme

Status: queued manual acquisition programme. No authentic judgment corpus and no professional review records exist yet.

The machine-readable programme is `data/legal_sources/acquisition_programme.json`. It builds on the existing inventory (`data/legal_sources/corpus_inventory.json`), statutory acquisition queue and judgment research queue without overwriting them.

## Prioritized sources

1. Current CGST Act consolidation and amendments (India Code, CBIC).
2. Current CGST Rules and amendments (CBIC, India Code).
3. IGST Act and Rules (India Code, CBIC).
4. Uttar Pradesh SGST Act, Rules, notifications and circulars (official state portal and Gazette).
5. CBIC notifications, circulars and instructions (rates, due dates, extensions, procedure).
6. GST Council official releases and minutes (interpretive context only, never a substitute for the enacted instrument).
7. Income Tax Act, Rules, Finance Acts and CBDT circulars (Income Tax Department, CBDT, India Code).
8. Supreme Court of India judgments on priority GST and Income Tax issues.
9. Allahabad High Court and other relevant High Court judgments.
10. Official tribunal decisions (GST Appellate Tribunal, ITAT).

Official portal domains are listed for verification; the exact source URL and download endpoint must be validated before any ingestion. Prefer case-relevant authoritative quality over corpus size.

## Provenance requirements

Each item stores source identity, original document and SHA-256, statutory version and effective period, court or tribunal and jurisdiction, decision date, exact relevant paragraphs, verified subsequent judicial treatment, acquisition method and licence status, and reviewer status.

## Professional review queue for Papa

Queue states: `queued_acquisition` → `imported_pending_review` → `extraction_check` → `professional_review` → `accepted` / `rejected` / `needs_source_recheck`.

A compact reviewer task shows: source and exact passage with hash, period and jurisdiction metadata, extraction warnings, subsequent-treatment status, prior review history and a single decision plus reason/correction action. A reviewer must check exact text against the original document and the applicable period. Only an authorized professional reviewer can approve a legal interpretation. Automatic approval is prohibited and no judgment or holding may be fabricated.

## Current safety position

Automated lawful acquisition is not yet verified. Until it is, work stays a manual authorized-download queue. Respect portal terms, robots directives and licensing. Do not scrape portals that do not authorize it.
