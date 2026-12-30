"""Submit local PDF batches through the authenticated durable ingestion API."""

import os
import re
from pathlib import Path

import httpx


def parse_company_year(pdf_file: Path) -> tuple[str, str]:
    stem = pdf_file.stem
    match = re.fullmatch(r"([12][0-9]{3})_(?:AnnualReport_)?(.+)", stem)
    if match:
        return match[2], match[1]
    company, _, year = stem.rpartition("_")
    if not company or not re.fullmatch(r"[12][0-9]{3}", year):
        raise ValueError("Expected YYYY_Company.pdf")
    return company, year


def ingest_directory(folder: Path):
    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={"Authorization": "Bearer " + os.environ["TOKEN"]},
        trust_env=False,
        timeout=60,
    ) as client:
        for path in sorted(folder.glob("*.pdf")):
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as source:
                result = client.post(
                    "/api/v1/documents",
                    files={"file": (path.name, source, "application/pdf")},
                )
            result.raise_for_status()
            print(result.json()["status_url"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    ingest_directory(parser.parse_args().directory)
