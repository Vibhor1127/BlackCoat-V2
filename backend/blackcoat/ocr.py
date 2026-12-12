"""Bounded page-level OCR with Tesseract.

Only pages with too little embedded text are rendered and passed to Tesseract.
Every page keeps its extraction method, engine and confidence. OCR output is
always marked unverified: it is machine transcription, not a legal fact.
"""

import io
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import pdfplumber

from .config import Settings, get_settings

OCR_ENGINE = "tesseract"
MAX_IMAGE_PIXELS = 25_000_000


class OcrUnavailableError(RuntimeError):
    """No usable OCR engine is configured; the file must stay quarantined."""


@dataclass(frozen=True)
class OcrPage:
    page_number: int
    text: str
    confidence: float | None
    uncertain: bool
    engine: str
    duration_ms: int
    error: str | None = None


class PageOcr(Protocol):
    def ocr_pdf(self, data: bytes, page_numbers: list[int]) -> list[OcrPage]: ...


class TesseractOcr:
    """Run Tesseract once per page with a hard timeout and bounded output."""

    name = OCR_ENGINE

    def __init__(
        self,
        command: str,
        languages: str,
        timeout_seconds: float,
        max_chars: int,
        dpi: int,
        confidence_threshold: float,
    ) -> None:
        self._command = command
        self._languages = languages
        self._timeout = timeout_seconds
        self._max_chars = max_chars
        self._dpi = dpi
        self._confidence_threshold = confidence_threshold

    def _resolve_command(self) -> str:
        command = shutil.which(self._command) or self._command
        if not os.path.isfile(command):
            raise OcrUnavailableError("Tesseract is not installed or not on PATH")
        return command

    def available_languages(self) -> set[str]:
        command = self._resolve_command()
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [command, "--list-langs"],
                capture_output=True,
                timeout=10,
                check=False,
                text=True,
                **_no_window(),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrUnavailableError("Tesseract could not list its languages") from exc
        lines = (result.stdout or "").splitlines() + (result.stderr or "").splitlines()
        return {line.strip() for line in lines if line.strip() and " " not in line.strip()}

    def check_languages(self) -> None:
        requested = set(self._languages.split("+"))
        missing = requested - self.available_languages()
        if missing:
            raise OcrUnavailableError(
                f"Tesseract language data is missing: {', '.join(sorted(missing))}"
            )

    def ocr_pdf(self, data: bytes, page_numbers: list[int]) -> list[OcrPage]:
        self.check_languages()
        if not page_numbers:
            return []
        command = self._resolve_command()
        results: list[OcrPage] = []
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for number in page_numbers:
                    if number < 1 or number > len(pdf.pages):
                        continue
                    results.append(self._ocr_page(command, pdf.pages[number - 1], number))
        except OcrUnavailableError:
            raise
        except Exception as exc:
            raise OcrUnavailableError("PDF page rendering failed") from exc
        return results

    def _ocr_page(self, command: str, page: object, number: int) -> OcrPage:
        started = time.monotonic()
        try:
            rendered = page.to_image(resolution=self._dpi).original  # type: ignore[attr-defined]
            image = rendered.convert("RGB")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError("Rendered page is above the pixel limit")
        except Exception as exc:
            return OcrPage(
                page_number=number,
                text="",
                confidence=None,
                uncertain=True,
                engine=self.name,
                duration_ms=int((time.monotonic() - started) * 1000),
                error=f"render failed: {type(exc).__name__}",
            )

        with tempfile.TemporaryDirectory(prefix="blackcoat-ocr-") as folder:
            image_path = os.path.join(folder, "page.png")
            image.save(image_path, format="PNG")
            try:
                result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                    [
                        command,
                        image_path,
                        "stdout",
                        "-l",
                        self._languages,
                        "--psm",
                        "6",
                        "tsv",
                    ],
                    capture_output=True,
                    timeout=self._timeout,
                    check=False,
                    text=True,
                    **_no_window(),
                )
            except subprocess.TimeoutExpired:
                return OcrPage(
                    page_number=number,
                    text="",
                    confidence=None,
                    uncertain=True,
                    engine=self.name,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    error="timeout",
                )
            except OSError as exc:
                raise OcrUnavailableError("Tesseract could not be started") from exc

        if result.returncode != 0:
            return OcrPage(
                page_number=number,
                text="",
                confidence=None,
                uncertain=True,
                engine=self.name,
                duration_ms=int((time.monotonic() - started) * 1000),
                error=f"tesseract exit {result.returncode}",
            )
        text, confidence = _parse_tsv(result.stdout, self._max_chars)
        uncertain = confidence is None or confidence < self._confidence_threshold
        return OcrPage(
            page_number=number,
            text=text,
            confidence=confidence,
            uncertain=uncertain,
            engine=self.name,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=None if text else "no text recognised",
        )


def _parse_tsv(payload: str, max_chars: int) -> tuple[str, float | None]:
    """Read Tesseract TSV output into page text and a mean word confidence."""
    words: list[str] = []
    confidences: list[float] = []
    lines: dict[tuple[str, str, str], list[str]] = {}
    for row in payload.splitlines()[1:]:
        columns = row.split("\t")
        if len(columns) < 12:
            continue
        text = columns[11].strip()
        if not text:
            continue
        try:
            confidence = float(columns[10])
        except ValueError:
            confidence = -1.0
        if confidence >= 0:
            confidences.append(confidence)
        key = (columns[2], columns[3], columns[4])
        lines.setdefault(key, []).append(text)
    for key in sorted(lines):
        words.append(" ".join(lines[key]))
    text = "\n".join(words)[:max_chars]
    mean = round(sum(confidences) / len(confidences), 2) if confidences else None
    return text, mean


def _no_window() -> dict[str, int]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def build_ocr(settings: Settings) -> TesseractOcr | None:
    if not settings.ocr_enabled:
        return None
    return TesseractOcr(
        command=settings.ocr_command,
        languages=settings.ocr_languages,
        timeout_seconds=settings.ocr_timeout_seconds,
        max_chars=settings.max_extract_chars_per_page,
        dpi=settings.ocr_image_dpi,
        confidence_threshold=settings.ocr_confidence_threshold,
    )


@lru_cache
def get_ocr() -> TesseractOcr | None:
    return build_ocr(get_settings())
