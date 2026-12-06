from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Document, DocumentChunk, OrganizationMember, User
from app.rag.budget import reserve_embedding_tokens
from app.rag.embeddings import EmbeddingProvider
from app.schemas.search import SearchRequest, SearchResult
from app.services.document_access import readable_document_clause

RRF_K = 60
VECTOR_WEIGHT = 0.5
LEXICAL_WEIGHT = 0.5


def search_documents(
    db: Session,
    user: User,
    payload: SearchRequest,
    provider: EmbeddingProvider,
    budget_client,
) -> list[SearchResult]:
    membership_query = select(OrganizationMember.id).where(
        OrganizationMember.user_id == user.id
    )
    if payload.organization_id is not None:
        membership_query = membership_query.where(
            OrganizationMember.organization_id == payload.organization_id
        )
    if db.scalar(membership_query.limit(1)) is None:
        raise PermissionError("You do not have access to that organization")

    from app.rag.token_count import count_tokens

    token_count = count_tokens(payload.query)
    if token_count > settings.embedding_max_query_tokens:
        raise ValueError("Search query exceeds the configured token limit")
    reserve_embedding_tokens(budget_client, token_count)
    query_vector = provider.embed_text(payload.query)
    candidate_limit = min(max(payload.top_k * 4, payload.top_k), 80)

    vector_distance = DocumentChunk.embedding.cosine_distance(query_vector)
    vector_rows = db.execute(
        select(
            Document.id.label("document_id"),
            Document.name.label("document_name"),
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.content,
            DocumentChunk.page_number,
            (1 - vector_distance).label("similarity_score"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            _authorized_document_scope(user, payload),
            readable_document_clause(user.id),
            Document.status == "ready",
            DocumentChunk.embedding_model == settings.embedding_model,
            DocumentChunk.embedding.is_not(None),
        )
        .order_by(vector_distance)
        .limit(candidate_limit)
    ).all()
    vector_candidates = [row._mapping for row in vector_rows]

    if payload.retrieval_strategy == "vector":
        return [
            SearchResult(
                **dict(row),
                retrieval_score=max(0.0, min(1.0, float(row["similarity_score"]))),
            )
            for row in vector_candidates[: payload.top_k]
        ]

    tsvector = func.to_tsvector("english", DocumentChunk.content)
    tsquery = func.websearch_to_tsquery("english", payload.query)
    text_rank = func.ts_rank_cd(tsvector, tsquery)
    lexical_rows = db.execute(
        select(
            Document.id.label("document_id"),
            Document.name.label("document_name"),
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.content,
            DocumentChunk.page_number,
            text_rank.label("text_rank"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            _authorized_document_scope(user, payload),
            readable_document_clause(user.id),
            Document.status == "ready",
            tsvector.op("@@")(tsquery),
        )
        .order_by(text_rank.desc(), DocumentChunk.id)
        .limit(candidate_limit)
    ).all()
    lexical_candidates = [row._mapping for row in lexical_rows]

    return _reciprocal_rank_fusion(
        vector_candidates,
        lexical_candidates,
        top_k=payload.top_k,
    )


def _authorized_document_scope(user: User, payload: SearchRequest):
    # Scope to membership in SQL, even when the user belongs to several orgs.
    memberships = select(OrganizationMember.organization_id).where(
        OrganizationMember.user_id == user.id
    )
    if payload.organization_id is not None:
        memberships = memberships.where(
            OrganizationMember.organization_id == payload.organization_id
        )
    return Document.organization_id.in_(memberships)


def _reciprocal_rank_fusion(vector_rows, lexical_rows, *, top_k: int) -> list[SearchResult]:
    combined: dict[object, dict] = {}
    scores: defaultdict[object, float] = defaultdict(float)
    vector_scores: dict[object, float] = {}

    for weight, rows, is_vector in (
        (VECTOR_WEIGHT, vector_rows, True),
        (LEXICAL_WEIGHT, lexical_rows, False),
    ):
        for rank, row in enumerate(rows, start=1):
            chunk_id = row["chunk_id"]
            scores[chunk_id] += weight / (RRF_K + rank)
            if chunk_id not in combined:
                combined[chunk_id] = {
                    key: row[key]
                    for key in (
                        "document_id",
                        "document_name",
                        "chunk_id",
                        "content",
                        "page_number",
                    )
                }
            if is_vector:
                vector_scores[chunk_id] = float(row["similarity_score"])

    # Scale the weighted RRF score to a stable, human-readable 0..1 ranking
    # score. It is not a probability or a cosine similarity.
    results = [
        SearchResult(
            **combined[chunk_id],
            similarity_score=vector_scores.get(chunk_id),
            retrieval_score=min(1.0, scores[chunk_id] * (RRF_K + 1)),
        )
        for chunk_id in combined
    ]
    results.sort(key=lambda result: (-result.retrieval_score, str(result.chunk_id)))
    return results[:top_k]
