from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.rag.embeddings import EmbeddingConfigurationError
from app.rag.providers.openrouter import OpenRouterEmbeddingProvider
from app.schemas.search import SearchRequest
from app.services.search_service import search_documents


def test_openrouter_provider_batches_and_checks_dimensions():
    vectors = [[0.25] * 4096, [0.5] * 4096]
    captured = {}

    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(data=[
            SimpleNamespace(index=1, embedding=vectors[1]),
            SimpleNamespace(index=0, embedding=vectors[0]),
        ])

    fake_client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    provider = OpenRouterEmbeddingProvider(client=fake_client)
    assert provider.embed_batch(["first", "second"]) == vectors
    assert captured["model"] == "qwen/qwen3-embedding-8b"
    assert captured["input"] == ["first", "second"]

    bad = SimpleNamespace(embeddings=SimpleNamespace(create=lambda **_: SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1.0])])))
    with pytest.raises(EmbeddingConfigurationError, match="exactly 4096"):
        OpenRouterEmbeddingProvider(client=bad).embed_text("bad")


def test_search_sql_filters_organization_membership_before_vector_results(monkeypatch):
    import app.services.search_service as service

    captured = {}

    class FakeDb:
        def scalar(self, statement):
            return uuid4()

        def execute(self, statement):
            captured["sql"] = str(statement.compile(dialect=postgresql.dialect()))
            row = SimpleNamespace(_mapping={
                "document_id": uuid4(), "document_name": "Policy", "chunk_id": uuid4(),
                "content": "Relevant policy text", "page_number": 2, "similarity_score": 0.91,
            })
            return SimpleNamespace(all=lambda: [row])

    monkeypatch.setattr(service, "reserve_embedding_tokens", lambda *_: None)
    user = SimpleNamespace(id=uuid4())
    result = search_documents(FakeDb(), user, SearchRequest(query="policy rules", organization_id=uuid4()),
        SimpleNamespace(embed_text=lambda _: [0.1] * 4096), object())
    assert result[0].document_name == "Policy"
    sql = captured["sql"].lower()
    assert "organization_members.user_id" in sql
    assert "documents.status =" in sql
    assert "embedding_model" in sql
    assert "<=>" in sql


def test_search_requires_authentication(client):
    response = client.post("/api/v1/search", json={"query": "private policies"})
    assert response.status_code == 401


def test_hybrid_search_fuses_vector_and_full_text_candidates_with_scope_in_both(monkeypatch):
    import app.services.search_service as service

    statements = []
    organization_id = uuid4()
    user = SimpleNamespace(id=uuid4())

    def row(name, *, score=None):
        return SimpleNamespace(_mapping={
            "document_id": uuid4(),
            "document_name": name,
            "chunk_id": uuid4(),
            "content": f"Synthetic content for {name}",
            "page_number": 1,
            **({"similarity_score": score} if score is not None else {"text_rank": 0.5}),
        })

    shared = row("shared.txt", score=0.9)
    vector_only = row("vector-only.txt", score=0.8)
    lexical_only = row("lexical-only.txt")

    class FakeDb:
        def scalar(self, _statement):
            return uuid4()

        def execute(self, statement):
            sql = str(statement.compile(dialect=postgresql.dialect()))
            statements.append(sql)
            if "websearch_to_tsquery" in sql:
                rows = [lexical_only, shared]
            else:
                rows = [shared, vector_only]
            return SimpleNamespace(all=lambda: rows)

    monkeypatch.setattr(service, "reserve_embedding_tokens", lambda *_: None)
    results = search_documents(
        FakeDb(),
        user,
        SearchRequest(query="contractor temporary access", top_k=3, organization_id=organization_id, retrieval_strategy="hybrid"),
        SimpleNamespace(embed_text=lambda _query: [0.1] * 4096),
        object(),
    )

    assert [result.document_name for result in results] == ["shared.txt", "lexical-only.txt", "vector-only.txt"]
    assert results[0].similarity_score == 0.9
    assert results[1].similarity_score is None
    assert all(result.retrieval_score is not None for result in results)
    assert len(statements) == 2
    for sql in statements:
        normalized = sql.lower()
        assert "organization_members.user_id" in normalized
        assert str(organization_id) not in normalized  # bound as a parameter, never interpolated
        assert "documents.organization_id in" in normalized
        assert "documents.status =" in normalized
        assert "document_permissions" in normalized
    assert "<=>" in statements[0]
    assert "websearch_to_tsquery" in statements[1]
    assert "@@" in statements[1]
