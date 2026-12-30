"""Loopback smoke test. Only use against a disposable development stack."""

import os
import time
from uuid import uuid4

import httpx
import pymupdf


def scan():
    with pymupdf.open() as source, pymupdf.open() as scanned:
        page = source.new_page()
        page.insert_text(
            (40, 100), "USD in millions\nRevenue 1200\nNet income 150", fontsize=24
        )
        target = scanned.new_page()
        target.insert_image(target.rect, stream=page.get_pixmap(dpi=150).tobytes("png"))
        return scanned.tobytes()


def wait(client, url):
    for _ in range(40):
        job = client.get(url).raise_for_status().json()
        if job["state"] == "succeeded":
            return
        if job["state"] not in ("running", "queued", "retry"):
            raise RuntimeError(job["state"])
        time.sleep(2)
    raise TimeoutError("Ingestion did not finish")


if __name__ == "__main__":
    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={"Authorization": "Bearer " + os.environ["TOKEN"]},
        trust_env=False,
    ) as client:
        result = (
            client.post(
                "/api/upload",
                files={"file": ("2025_Scan.pdf", scan(), "application/pdf")},
            )
            .raise_for_status()
            .json()
        )
        url = result["status_url"]
        wait(client, url)
        page = client.get(url + "/pages/1").raise_for_status().json()
        assert page["method"] == "ocr" and "Revenue" in page["text"]
        items = (
            client.get(url + "/extraction").raise_for_status().json()["observations"]
        )
        index = next(
            i
            for i, item in enumerate(items)
            if item["field"] == "revenue" and item["value"] == "1200000000"
        )
        client.post(
            "/api/v1/reviews/" + result["job_id"],
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "reason": "Verified generated fixture",
                "selected": [{"index": index}],
                "expected_revision": 0,
            },
        ).raise_for_status()
        assert any(
            row["source_job"] == result["job_id"] and row["revenue"] == "USD 1200000000"
            for row in client.get("/api/metrics").raise_for_status().json()
        )
        print("Image-only PDF, OCR, evidence and approved dashboard amount verified")
        for mode in ["keyword", "vector", "hybrid", "reranked"]:
            answer = (
                client.post(
                    "/api/v1/chat",
                    json={
                        "question": "What was revenue?",
                        "document_id": result["document_id"],
                        "mode": mode,
                    },
                    timeout=45,
                )
                .raise_for_status()
                .json()
            )
            assert "1,200,000,000" in answer["answer"]
            assert answer["citations"][0]["version_id"] == result["job_id"]
        print("All four retrieval modes verified against approved OCR evidence")
