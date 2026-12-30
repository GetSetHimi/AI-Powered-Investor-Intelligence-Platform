"""Child process entry point. No application configuration or network clients."""

import base64
import json
import re
import resource
import subprocess
import sys
from pathlib import Path

import pymupdf


def read_page(page, vision):
    text = page.get_text("text", sort=True).replace("\x00", "").strip()
    method = "text"
    tables = []
    if text:
        for table in page.find_tables().tables:
            tables.append(dict(box=list(table.bbox), rows=table.extract()))
        if (
            not tables
            and len(re.findall(r"(?m)\d[\d,]*\s{2,}[$ ]*\d[\d,]* *$", text)) >= 3
        ):
            for table in page.find_tables(strategy="text").tables:
                tables.append(dict(box=list(table.bbox), rows=table.extract()))
    image = None
    if len(text) < 40 and (page.get_images() or not text):
        if page.rect.get_area() > 2500000:
            raise ValueError("oversized page")
        png = page.get_pixmap(dpi=180, colorspace=pymupdf.csGRAY).tobytes("png")
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng"],
            input=png,
            capture_output=True,
            timeout=25,
            check=True,
        )
        ocr = result.stdout.decode().strip()
        if len(ocr) > len(text):
            text = ocr
            method = "ocr"
        if vision and len(text) < 40:
            image = base64.b64encode(png).decode()
    elif (
        vision
        and not tables
        and sum(line.count("  ") > 2 for line in text.splitlines()) >= 6
    ):
        if page.rect.get_area() <= 2500000:
            image = base64.b64encode(page.get_pixmap(dpi=120).tobytes("png")).decode()
    return dict(
        page=page.number + 1,
        label=page.get_label(),
        method=method,
        text=text,
        tables=tables,
        image=image,
    )


def main():
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1200 << 20, 1200 << 20))
    pymupdf.TOOLS.mupdf_display_errors(False)
    with pymupdf.open(stream=sys.stdin.buffer.read(), filetype="pdf") as doc:
        if (
            not doc.is_pdf
            or doc.needs_pass
            or doc.is_repaired
            or not 1 <= len(doc) <= int(sys.argv[1])
        ):
            return 2
        with Path("pages.jsonl").open("w") as output:
            for page in doc:
                print(json.dumps(read_page(page, sys.argv[2] == "yes")), file=output)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (pymupdf.FileDataError, ValueError, RuntimeError):
        sys.exit(2)
