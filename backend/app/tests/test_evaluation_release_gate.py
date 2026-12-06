"""Deterministic retrieval gate: no network or paid provider calls."""
from uuid import uuid4

from app.services.search_service import _reciprocal_rank_fusion


def _candidate(name: str):
    return {
        "document_id": uuid4(), "document_name": name, "chunk_id": uuid4(),
        "content": f"Known evidence from {name}", "page_number": 1,
        "similarity_score": 0.7,
    }


def test_mocked_vector_and_lexical_candidates_meet_release_recall_and_mrr_gate():
    cases = ["passwords.txt", "incident.pdf", "retention.txt", "access.docx"]
    reciprocal_ranks = []
    for expected in cases:
        relevant = _candidate(expected)
        near_match = _candidate("near-match.txt")
        vector = [near_match, relevant]
        lexical = [relevant, near_match]
        ranked = _reciprocal_rank_fusion(vector, lexical, top_k=5)
        relevant_rank = next((index for index, item in enumerate(ranked, 1) if item.document_name == expected), None)
        reciprocal_ranks.append(1 / relevant_rank if relevant_rank else 0)
    recall_at_5 = sum(rank > 0 for rank in reciprocal_ranks) / len(cases)
    mrr = sum(reciprocal_ranks) / len(cases)
    assert recall_at_5 >= 0.80
    assert mrr >= 0.70


def test_mocked_ranking_never_admits_foreign_candidates():
    # The service's SQL scope is exercised separately in test_embeddings; this
    # fixture confirms the fusion stage cannot manufacture non-input results.
    vector = [_candidate("authorized.txt")]
    lexical = [_candidate("authorized.txt")]
    ranked = _reciprocal_rank_fusion(vector, lexical, top_k=5)
    assert {row.document_name for row in ranked} <= {"authorized.txt"}
