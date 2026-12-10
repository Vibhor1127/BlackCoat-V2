"""Deterministic proof-of-capability function for Milestone 0.

Standard library only. No I/O, no network, no randomness, no secrets.
"""

from __future__ import annotations


def normalise_section_reference(raw: str) -> str:
    """Return a canonical statutory section reference string.

    Rules (deliberately simple and fully deterministic):

    * Leading and trailing whitespace is removed.
    * Internal runs of whitespace collapse to a single space.
    * The prefix is case-insensitive and normalised to ``"Section"``.
      Accepted prefixes: ``section``, ``sec``, ``sec.``, ``s``, ``s.``.
    * The section number must consist of digits, optionally followed by one or
      more alphabetic sub-clause letters (e.g. ``16``, ``16A``, ``74(1)`` is not
      accepted here; parentheses are out of scope for this fixture).

    Examples::

        >>> normalise_section_reference("  sec. 16  ")
        'Section 16'
        >>> normalise_section_reference("S 74a")
        'Section 74A'

    Raises:
        TypeError: if ``raw`` is not a string.
        ValueError: if ``raw`` is empty or does not match the accepted pattern.
    """
    if not isinstance(raw, str):
        raise TypeError(f"expected str, got {type(raw).__name__}")

    text = " ".join(raw.split())
    if not text:
        raise ValueError("section reference is empty")

    parts = text.split(" ")
    if len(parts) != 2:
        raise ValueError(f"expected '<prefix> <number>', got {raw!r}")

    prefix, number = parts
    prefix_key = prefix.lower().rstrip(".")
    if prefix_key not in {"section", "sec", "s"}:
        raise ValueError(f"unrecognised prefix {prefix!r}")

    digits = number.rstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    suffix = number[len(digits):]
    if not digits.isdigit():
        raise ValueError(f"invalid section number {number!r}")
    if int(digits) == 0:
        raise ValueError("section number must be positive")

    # CONTROLLED FAILURE (M0 Phase 6): leading zeros are deliberately not stripped.
    return f"Section {digits}{suffix.upper()}"
