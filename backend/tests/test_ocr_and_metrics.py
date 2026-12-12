"""OCR parsing, bounded execution and worker metric tests."""

import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
from blackcoat.config import Settings
from blackcoat.metrics import METRICS, Metrics, start_metrics_server
from blackcoat.ocr import (
    OcrUnavailableError,
    TesseractOcr,
    _parse_tsv,
    build_ocr,
)
from pdf_fixture import build_image_pdf

TSV = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
    "width\theight\tconf\ttext\n"
    "5\t1\t1\t1\t1\t1\t10\t10\t20\t20\t92.5\tSCANNED\n"
    "5\t1\t1\t1\t1\t2\t40\t10\t20\t20\t88.0\tNOTICE\n"
    "5\t1\t1\t1\t2\t1\t10\t40\t20\t20\t-1\t\n"
)


def completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def test_tsv_parser_builds_lines_and_mean_confidence() -> None:
    text, confidence = _parse_tsv(TSV, 1000)
    assert text == "SCANNED NOTICE"
    assert confidence == 90.25
    assert _parse_tsv("", 100) == ("", None)


def test_build_ocr_respects_the_enabled_flag(tmp_path: Path) -> None:
    disabled = Settings(environment="test", ocr_enabled=False)
    assert build_ocr(disabled) is None
    enabled = Settings(environment="test", ocr_enabled=True, ocr_command="tesseract")
    engine = build_ocr(enabled)
    assert engine is not None


def test_missing_tesseract_fails_closed(tmp_path: Path) -> None:
    engine = TesseractOcr(
        command=str(tmp_path / "missing-tesseract"),
        languages="eng",
        timeout_seconds=1,
        max_chars=100,
        dpi=100,
        confidence_threshold=60,
    )
    with pytest.raises(OcrUnavailableError):
        engine.check_languages()


def test_missing_language_data_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = TesseractOcr(
        command=sys.executable,
        languages="eng+hin",
        timeout_seconds=1,
        max_chars=100,
        dpi=100,
        confidence_threshold=60,
    )
    monkeypatch.setattr(engine, "available_languages", lambda: {"eng"})
    with pytest.raises(OcrUnavailableError, match="hin"):
        engine.check_languages()


def test_ocr_pdf_uses_bounded_tsv_output(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = TesseractOcr(
        command=sys.executable,
        languages="eng+hin",
        timeout_seconds=2,
        max_chars=100,
        dpi=100,
        confidence_threshold=60,
    )

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--list-langs" in args:
            return completed("eng\nhin\n")
        return completed(TSV)

    monkeypatch.setattr("blackcoat.ocr.subprocess.run", fake_run)
    pages = engine.ocr_pdf(build_image_pdf(["scanned"]), [1])
    assert len(pages) == 1
    assert pages[0].text == "SCANNED NOTICE"
    assert pages[0].confidence == 90.25
    assert pages[0].uncertain is False


def test_ocr_timeout_is_uncertain_not_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = TesseractOcr(
        command=sys.executable,
        languages="eng",
        timeout_seconds=0.01,
        max_chars=100,
        dpi=100,
        confidence_threshold=60,
    )

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--list-langs" in args:
            return completed("eng\n")
        raise subprocess.TimeoutExpired(args, 0.01)

    monkeypatch.setattr("blackcoat.ocr.subprocess.run", fake_run)
    pages = engine.ocr_pdf(build_image_pdf(["slow"]), [1])
    assert pages[0].text == ""
    assert pages[0].uncertain is True
    assert pages[0].error == "timeout"


def test_metrics_render_and_server() -> None:
    metrics = Metrics()
    metrics.inc("jobs_claimed", 2)
    metrics.observe("job_duration", 1.5)
    metrics.observe("job_duration", 0.5)
    metrics.mark_run()
    payload = metrics.render({"queue_pending": 3})
    assert "blackcoat_jobs_claimed 2" in payload
    assert "blackcoat_queue_pending 3" in payload
    assert "quantile" in payload

    server = start_metrics_server(0, lambda: {"queue_pending": 4})
    try:
        port = server.server_address[1]
        with urllib.request.urlopen(  # noqa: S310 - loopback test server
            f"http://127.0.0.1:{port}/metrics", timeout=5
        ) as response:
            body = response.read().decode()
        assert response.status == 200
        assert "blackcoat_queue_pending 4" in body
        with urllib.request.urlopen(  # noqa: S310 - loopback test server
            f"http://127.0.0.1:{port}/healthz", timeout=5
        ) as health:
            assert health.read() == b"ok\n"
    finally:
        server.shutdown()
        server.server_close()

    assert METRICS.render() != ""
