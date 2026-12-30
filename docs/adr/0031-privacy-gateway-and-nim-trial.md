# ADR 0031 — Deterministic privacy gateway and bounded NIM trial

- Status: Accepted
- Date: 17 December 2026

## Context

The owner supplied an NVIDIA API Catalog key for the free prototyping trial. The
existing NIM adapter was disabled by default and had no deterministic privacy
boundary for external calls. Client notices, bank statements and identity
documents can contain PAN, GSTIN, Aadhaar and bank details. Sending them to an
external model to ask whether they are confidential would itself leak them.

## Decision

1. Add a deterministic, local, fail-closed privacy gateway inside the BlackCoat
   Guard boundary. It separates public legal material, synthetic evaluation data,
   authorized anonymized evaluation data, confidential client information and
   restricted financial/identity information.
2. Detect and replace PAN, GSTIN, Aadhaar, bank accounts, phone numbers, emails,
   addresses, financial identifiers and related identifiers with stable
   matter-scoped placeholders. Mappings are encrypted locally with Fernet and
   stored in `privacy_placeholder_mappings`; the key is local and domain
   separated from the provider credential.
3. Apply the gateway to every external operation: inference, JSON, vision and
   embeddings. In the current trial, public and synthetic are allowed;
   confidential and restricted are denied for all external AI calls;
   authorized anonymized requires explicit approval.
4. Pseudonymization is not treated as proof of anonymity. Unusual combinations,
   amounts, dates and images remain a re-identification risk. Image/vision calls
   require public or synthetic classification, and image content is not assumed
   safe merely because text extraction is clean.
5. Treat the free tier as trial/evaluation capacity only. Do not incur paid
   usage without owner approval. Bounded retries and token budgets remain in the
   provider adapter; no raw reasoning transcript is stored or logged.

## Consequences

- Confidential matters cannot use external AI in this trial and receive an
  explicit refusal.
- The privacy mapping table is an additional authoritative local store; it is
  included in migration `20261217_0023`.
- Existing `matters` rows receive the fail-closed default classification
  `confidential_client`.
- No alternate provider may bypass the gateway.
