# ADR 0013: Professional practice layer, separate from statutory law

Status: accepted, data collection open, fine-tuning closed

Date: 2026-12-13

## Context

The project owner is preparing domain knowledge from real taxation practice:
workflows, frequently used provisions, notice handling, litigation strategy and
drafting practice. That knowledge is valuable, but it is not statute. It must
not enter retrieval as authority, must not be cited as law, and must not train a
model until enough reviewed data and an evaluation baseline exist.

## Decision

1. Practice knowledge lives in `data/professional/practice_catalog.json` and is
   loaded by `backend/blackcoat/professional.py`. The catalogue must declare
   `authority: "professional_experience"`; any other value is rejected.
2. Five kinds are recorded: workflows, issue categories, drafting guidelines,
   reference examples and feedback channels. Every item carries an id, title,
   points, optional statute references, jurisdiction, review status and author.
3. Statute references in practice items are pointers for a reviewer, not
   verified citations. They are never resolved automatically into an answer.
4. The practice layer is not stored in the legal tables. `search_passages`
   reads only `legal_passages`, so practice text cannot appear in statutory
   results. Tests assert that practice items are never citable as law.
5. Issue classification is keyword-based and may return nothing. A match only
   selects a workflow for a human; it adds no legal support.
6. Feedback is accepted only with an accepted reviewer role, explicit consent,
   a de-identified summary and no client data. Validation fails closed.
7. The fine-tuning gate stays closed until all of these hold: at least 200
   approved practice items, at least 50 controlled feedback entries, retrieval
   Recall@10 of at least 0.90 on the fixture benchmark, and a reviewed workflow
   for every issue category. `GET /api/v1/practice/training-gate` reports the
   reasons. No training or tuning code runs.

## Current state

- Catalogue version 2026-12-14: 5 workflows, 8 issue categories,
  6 drafting guidelines, 3 reference examples, 3 feedback channels.
- Every item is `draft` and waits for the owner's review. Nothing is approved.
- The gate is closed: 0 approved items, 0 feedback entries.

## Consequences

- The owner's knowledge has a defined place and a review path.
- A reviewer can compare practice text with statute without confusing them.
- Model fine-tuning is explicitly blocked, and the block is visible in the API
  and in tests rather than in prose only.
