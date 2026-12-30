"""Verify a real Tesseract installation against a synthetic scanned page.

Usage:
    BLACKCOAT_OCR_COMMAND=C:/tmp/Tesseract-OCR/tesseract.exe \
        python scripts/verify_ocr.py --languages eng+hin

The script creates no legal data and writes only to a temporary folder.
"""

import argparse
import io
import os
import sys

from PIL import Image, ImageDraw, ImageFont

from blackcoat.ocr import TesseractOcr


def build_image_pdf(text: str) -> bytes:
    image = Image.new("RGB", (1600, 600), "white")
    draw = ImageDraw.Draw(image)
    draw.text((60, 100), text, fill="black", font=ImageFont.load_default(size=56))
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--command",
        default=os.environ.get("BLACKCOAT_OCR_COMMAND", "tesseract"),
    )
    parser.add_argument("--languages", default="eng+hin")
    parser.add_argument("--text", default="SCANNED GST DEMAND NOTICE 2026")
    args = parser.parse_args()

    engine = TesseractOcr(
        command=args.command,
        languages=args.languages,
        timeout_seconds=30,
        max_chars=10_000,
        dpi=200,
        confidence_threshold=60,
    )
    available = engine.available_languages()
    print(f"available languages: {', '.join(sorted(available))}")
    missing = set(args.languages.split("+")) - available
    if missing:
        print(f"FAIL: missing language data: {sorted(missing)}")
        return 1
    pages = engine.ocr_pdf(build_image_pdf(args.text), [1])
    if not pages or not pages[0].text:
        print(f"FAIL: no text recognised: {pages}")
        return 1
    page = pages[0]
    print(f"recognised: {page.text!r}")
    print(f"confidence: {page.confidence} uncertain={page.uncertain} ms={page.duration_ms}")
    if "GST" not in page.text.upper():
        print("FAIL: expected token was not recognised")
        return 1
    print("OCR VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
