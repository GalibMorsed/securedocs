"""Run the synthetic retrieval evaluation against a SecureDocs API."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "docs" / "search-evaluation.json"


def post_search(base_url: str, token: str, question: str) -> tuple[int, dict, float]:
    body = json.dumps({"query": question, "top_k": 5}).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/api/v1/search",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=60) as response:
            status = response.status
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        status = exc.code
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = {"detail": "Non-JSON error response"}
    except (TimeoutError, URLError) as exc:
        status = 0
        payload = {"detail": type(exc).__name__}
    elapsed_ms = (time.perf_counter() - started) * 1000
    return status, payload, round(elapsed_ms, 2)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("SECUREDOCS_API_URL", "http://localhost:8000"),
    )
    args = parser.parse_args()
    token = os.environ.get("SECUREDOCS_ACCESS_TOKEN", "").strip()
    if not token:
        parser.error("Set SECUREDOCS_ACCESS_TOKEN to a disposable test user's access token.")

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        status, payload, latency_ms = post_search(args.base_url, token, case["question"])
        hits = payload.get("results", []) if isinstance(payload, dict) else []
        document_names = [hit.get("document_name", "") for hit in hits]
        expected = case.get("expected_document")
        expected_names = expected if isinstance(expected, list) else [expected]
        expected_names = [
            name
            for name in expected_names
            if isinstance(name, str) and name.lower().endswith((".txt", ".pdf", ".docx"))
        ]
        forbidden_names = case.get("forbidden_documents", [])
        results.append(
            {
                "category": case["category"],
                "question": case["question"],
                "http_status": status,
                "latency_ms": latency_ms,
                "top_k_document_names": document_names,
                "top_k_scores": [hit.get("similarity_score") for hit in hits],
                "expected_source_retrieved": (
                    any(name in document_names for name in expected_names)
                    if expected_names
                    else None
                ),
                "forbidden_source_retrieved": any(
                    name in document_names for name in forbidden_names
                ),
                "result_count": len(hits),
            }
        )

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "api_base_url": args.base_url,
        "cases_file": str(args.cases),
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(results)} retrieval results to {args.output}")
    print(f"HTTP errors: {sum(result['http_status'] != 200 for result in results)}")
    print(f"Cross-organization leaks: {sum(result['forbidden_source_retrieved'] for result in results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
