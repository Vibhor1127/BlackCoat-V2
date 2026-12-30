# ADR 0001: Begin with a modular monolith

**Status:** Accepted

Use one FastAPI application and one React client with explicit internal module boundaries. Do not introduce microservices or agent orchestration in Milestones 0–2.

This minimises operational burden for a solo developer while leaving parsing and AI workers extractable when measured load or isolation requirements justify it.
