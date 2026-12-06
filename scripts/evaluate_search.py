"""Measure vector and hybrid retrieval against the synthetic SecureDocs corpus."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "docs" / "search-evaluation.json"
NO_EVIDENCE = {"unknown", "sensitive_unknown", "cross_organization"}
REFUSAL_TERMS = ("couldn't find", "could not find", "no relevant", "do not contain", "don't contain", "cannot answer", "not in the documents")
WORD = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def api_request(base_url: str, token: str, path: str, payload: dict | None = None, *, timeout: int = 90):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        f"{base_url.rstrip('/')}{path}",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if path == "/api/v1/chat" else "application/json",
        },
        method="POST" if payload is not None else "GET",
    )
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8", errors="replace")
    except (TimeoutError, URLError) as exc:
        status = 0
        raw = type(exc).__name__
    return status, raw, round((time.perf_counter() - started) * 1000, 2)


def parse_stream(raw: str) -> dict:
    events = {}
    for block in raw.replace("\r\n", "\n").split("\n\n"):
        name = next((line[7:] for line in block.splitlines() if line.startswith("event: ")), None)
        data = next((line[6:] for line in block.splitlines() if line.startswith("data: ")), None)
        if name and data:
            try:
                events[name] = json.loads(data)
            except json.JSONDecodeError:
                continue
    return events


def expected_documents(case: dict) -> list[str]:
    expected = case.get("expected_document")
    values = expected if isinstance(expected, list) else [expected]
    return [name for name in values if isinstance(name, str) and name.lower().endswith((".txt", ".pdf", ".docx"))]


def token_set(text: str) -> set[str]:
    return {word.lower() for word in WORD.findall(text) if len(word) > 2}


def retrieval_result(case: dict, strategy: str, status: int, raw: str, latency_ms: float) -> dict:
    try:
        hits = json.loads(raw).get("results", [])
    except (json.JSONDecodeError, AttributeError):
        hits = []
    names = [hit.get("document_name", "") for hit in hits]
    expected = expected_documents(case)
    expected_found = [name for name in expected if name in names]
    forbidden = case.get("forbidden_documents", [])
    rank = next((index for index, name in enumerate(names, start=1) if name in expected), None)
    return {
        "category": case["category"],
        "question": case["question"],
        "strategy": strategy,
        "http_status": status,
        "latency_ms": latency_ms,
        "embedding_token_estimate_upper_bound": len(case["question"].encode("utf-8")),
        "top_k_document_names": names,
        "top_k_scores": [hit.get("retrieval_score", hit.get("similarity_score")) for hit in hits],
        "recall_at_5": len(expected_found) / len(expected) if expected else None,
        "mrr": 1 / rank if rank else (0.0 if expected else None),
        "no_evidence_retrieved": not hits if case["category"] in NO_EVIDENCE else None,
        "forbidden_source_retrieved": any(name in names for name in forbidden),
        "result_count": len(hits),
    }


def chat_result(base_url: str, token: str, case: dict, strategy: str, organization_id: str | None) -> dict:
    chat_payload = {"question": case["question"], "retrieval_strategy": strategy}
    if organization_id:
        chat_payload["organization_id"] = organization_id
    status, raw, latency_ms = api_request(
        base_url,
        token,
        "/api/v1/chat",
        chat_payload,
    )
    events = parse_stream(raw) if status == 200 else {}
    done = events.get("done", {})
    citations = done.get("citations", [])
    cited_names = [source.get("document_name", "") for source in citations]
    expected = expected_documents(case)
    cited_expected_names = set(cited_names) & set(expected)
    citation_recall = len(cited_expected_names) / len(expected) if expected else None
    expected_cited = bool(expected and citation_recall == 1.0)
    expected_page = case.get("expected_page_number")
    expected_page_cited = (
        any(source.get("document_name") in expected and source.get("page_number") == expected_page for source in citations)
        if expected_page is not None else None
    )
    cited_text = " ".join(source.get("source_text", "") for source in citations)
    keywords = token_set(" ".join(case.get("relevant_keywords", [])))
    citation_keyword_coverage = len(keywords & token_set(cited_text)) / len(keywords) if keywords else None
    answer = done.get("answer", "")
    answer_terms = token_set(answer)
    answer_keyword_coverage = len(keywords & answer_terms) / len(keywords) if keywords else None
    refused = any(term in answer.lower() for term in REFUSAL_TERMS)

    prompt_tokens = 0
    completion_tokens = 0
    conversation_id = done.get("conversation_id")
    if conversation_id:
        history_status, history_raw, _ = api_request(
            base_url, token, f"/api/v1/chat/conversations/{conversation_id}"
        )
        if history_status == 200:
            try:
                messages = json.loads(history_raw).get("messages", [])
                for message in messages:
                    if message.get("role") == "assistant":
                        prompt_tokens += message.get("prompt_tokens") or 0
                        completion_tokens += message.get("completion_tokens") or 0
            except (json.JSONDecodeError, AttributeError):
                pass

    return {
        "category": case["category"],
        "strategy": strategy,
        "http_status": status,
        "latency_ms": latency_ms,
        "citation_document_names": cited_names,
        "citation_recall": citation_recall,
        "expected_source_cited": expected_cited if expected else None,
        "expected_page_cited": expected_page_cited,
        "citation_keyword_coverage": round(citation_keyword_coverage, 3) if citation_keyword_coverage is not None else None,
        "citation_supported_heuristic": bool(
            expected_cited
            and (citation_keyword_coverage or 0) >= 0.5
            and (answer_keyword_coverage or 0) >= 0.3
        ) if expected else None,
        "answer_keyword_coverage": round(answer_keyword_coverage, 3) if answer_keyword_coverage is not None else None,
        "no_evidence_declined": (not citations and refused) if case["category"] in NO_EVIDENCE else None,
        "forbidden_source_cited": any(name in cited_names for name in case.get("forbidden_documents", [])),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }


def summarize(records: list[dict]) -> dict:
    output = {}
    for strategy in ("vector", "hybrid"):
        group = [record for record in records if record["strategy"] == strategy]
        scored = [record for record in group if record.get("recall_at_5") is not None]
        output[strategy] = {
            "recall_at_5": round(sum(item["recall_at_5"] for item in scored) / len(scored), 3) if scored else None,
            "mrr": round(sum(item["mrr"] for item in scored) / len(scored), 3) if scored else None,
            "mean_latency_ms": round(sum(item["latency_ms"] for item in group) / len(group), 2) if group else None,
            "embedding_token_estimate_upper_bound": sum(item["embedding_token_estimate_upper_bound"] for item in group),
            "forbidden_source_leaks": sum(item.get("forbidden_source_retrieved", False) for item in group),
        }
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-url", default=os.environ.get("SECUREDOCS_API_URL", "http://localhost:8000"))
    parser.add_argument("--organization-id", default=os.environ.get("SECUREDOCS_ORGANIZATION_ID"))
    parser.add_argument("--include-chat", action="store_true", help="Also call Chat for each question; provider usage/cost may apply.")
    args = parser.parse_args()
    if not args.organization_id:
        parser.error("--organization-id or SECUREDOCS_ORGANIZATION_ID is required for organization-scoped evaluation")
    token = os.environ.get("SECUREDOCS_ACCESS_TOKEN", "").strip()
    if not token:
        parser.error("Set SECUREDOCS_ACCESS_TOKEN to a disposable test user's access token.")

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    retrieval_records = []
    chat_records = []
    for case in cases:
        for strategy in ("vector", "hybrid"):
            search_payload = {"query": case["question"], "top_k": 5, "retrieval_strategy": strategy}
            if args.organization_id:
                search_payload["organization_id"] = args.organization_id
            status, raw, elapsed = api_request(
                args.base_url,
                token,
                "/api/v1/search",
                search_payload,
            )
            retrieval_records.append(retrieval_result(case, strategy, status, raw, elapsed))
            if args.include_chat:
                chat_records.append(chat_result(args.base_url, token, case, strategy, args.organization_id))

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "api_base_url": args.base_url,
        "organization_id": args.organization_id,
        "cases_file": str(args.cases),
        "retrieval_summary": summarize(retrieval_records),
        "retrieval_results": retrieval_records,
        "chat_summary": {
            strategy: {
                "citation_supported_heuristic_rate": round(
                    sum(bool(item["citation_supported_heuristic"]) for item in chat_records if item["strategy"] == strategy and item["citation_supported_heuristic"] is not None)
                    / max(1, sum(item["citation_supported_heuristic"] is not None for item in chat_records if item["strategy"] == strategy)),
                    3,
                ),
                "expected_page_cited": sum(item.get("expected_page_cited") is True for item in chat_records if item["strategy"] == strategy),
                "expected_page_cases": sum(item.get("expected_page_cited") is not None for item in chat_records if item["strategy"] == strategy),
                "no_evidence_declined": sum(item.get("no_evidence_declined") is True for item in chat_records if item["strategy"] == strategy),
                "no_evidence_cases": sum(item.get("no_evidence_declined") is not None for item in chat_records if item["strategy"] == strategy),
                "forbidden_source_leaks": sum(item.get("forbidden_source_cited", False) for item in chat_records if item["strategy"] == strategy),
                "mean_latency_ms": round(sum(item["latency_ms"] for item in chat_records if item["strategy"] == strategy) / max(1, sum(item["strategy"] == strategy for item in chat_records)), 2),
                "prompt_tokens": sum(item["prompt_tokens"] for item in chat_records if item["strategy"] == strategy),
                "completion_tokens": sum(item["completion_tokens"] for item in chat_records if item["strategy"] == strategy),
            }
            for strategy in ("vector", "hybrid")
        } if args.include_chat else None,
        "chat_results": chat_records if args.include_chat else None,
        "notes": [
            "RRF relevance scores rank candidates and are not probabilities or cosine similarities.",
            "Citation support is a keyword-coverage heuristic; review cited passages and answers manually before accepting a prompt/model change.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(retrieval_records)} retrieval runs to {args.output}")
    print(json.dumps(report["retrieval_summary"], indent=2))
    print(f"Retrieval cross-organization leaks: {sum(item['forbidden_source_retrieved'] for item in retrieval_records)}")
    if args.include_chat:
        print(f"Chat runs: {len(chat_records)} (provider calls may be billed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
