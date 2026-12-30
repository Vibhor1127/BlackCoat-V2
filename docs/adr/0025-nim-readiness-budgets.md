# ADR 0025 — NVIDIA NIM readiness and request budgets

Status: Accepted (2026-12-15)

## Context

The NIM provider had a disabled state and a mock contract, but no readiness
view, bounded retries, rate-limit handling or token/cost budgets. No approved
model or authorized key exists yet.

## Decision

1. `Provider.health()` reports whether the key, model, catalog entry, approved
   status and revision are present. It makes no network call. No model in the
   catalog is approved, so `ready_for_live_inference` stays false.
2. Settings add the model revision, timeout, bounded retries, retry backoff,
   prompt token budget, output token budget, per-request cost budget and input
   and output cost rates. Secrets stay environment-backed.
3. `generate` enforces the character and token budgets before a call. It retries
   only timeouts, transport errors, HTTP 429 and 5xx responses, up to the
   configured limit. It honours a bounded `Retry-After`.
4. Responses must contain a non-empty text choice and a valid model. Usage
   fields must be non-negative integers. The output token and input token
   budgets are checked again after the response. Estimated cost is returned.
5. Arbitrary model names are refused outside a test mock transport. Mock
   contracts do not make a model approved, and semantic/hybrid retrieval stays
   unverified.

## Consequences

- Authorized credentials alone do not activate inference; a model must also be
  approved and its revision recorded.
- Live inference, embeddings and hybrid retrieval remain disabled and
  unverified until a real evaluation is run.
