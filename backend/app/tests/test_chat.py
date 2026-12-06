from types import SimpleNamespace
from uuid import UUID, uuid4

from app.rag.generation import GenerationChunk
from app.schemas.search import SearchResult


def _token(client, email, org):
    response = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "correct horse battery staple",
        "full_name": email.split("@", 1)[0],
        "organization_name": org,
    })
    assert response.status_code == 201
    return response.json()["access_token"]


def _organization_id(client, token):
    return client.get("/api/v1/organizations", headers={"Authorization": f"Bearer {token}"}).json()[0]["id"]


class FakeLLM:
    provider_name = "openrouter"
    model = "qwen/test-instruct"

    def stream_answer(self, _messages):
        yield GenerationChunk(text="Your policy says to report incidents promptly.")
        yield GenerationChunk(prompt_tokens=100, completion_tokens=12)


def test_chat_streams_grounded_answer_and_persists_verified_citations(auth_client, monkeypatch):
    import app.api.v1.chat as chat_api
    import app.services.chat_service as chat_service

    token = _token(auth_client, "chat-owner@example.com", "Chat Org")
    source = SearchResult(
        document_id=uuid4(), document_name="Incident policy", chunk_id=uuid4(),
        content="Report security incidents promptly to the assigned team.",
        page_number=3, similarity_score=0.82,
    )
    monkeypatch.setattr(chat_api, "get_embedding_provider", lambda: object())
    monkeypatch.setattr(chat_api, "get_llm_provider", FakeLLM)
    monkeypatch.setattr(chat_service, "search_documents", lambda *_args, **_kwargs: [source])
    monkeypatch.setattr(chat_service, "reserve_chat_tokens", lambda *_args: None)

    response = auth_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "How do I report an incident?", "organization_id": _organization_id(auth_client, token)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: delta" in response.text
    assert "event: done" in response.text
    assert "Incident policy" in response.text

    with auth_client.app.state.test_session() as db:
        from app.models import Conversation, ConversationMessage
        conversation = db.query(Conversation).one()
        messages = db.query(ConversationMessage).filter_by(conversation_id=conversation.id).order_by(ConversationMessage.created_at).all()
        assert [message.role for message in messages] == ["user", "assistant"]
        assert messages[1].citations[0]["document_name"] == "Incident policy"
        assert messages[1].citations[0]["chunk_id"] == str(source.chunk_id)
        assert messages[1].prompt_tokens == 100
        assert messages[1].model == FakeLLM.model

    outsider = _token(auth_client, "chat-outsider@example.com", "Another Org")
    conversation_id = response.text.split('"conversation_id": "')[1].split('"')[0]
    forbidden = auth_client.get(
        f"/api/v1/chat/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {outsider}"},
    )
    assert forbidden.status_code == 404


def test_chat_returns_no_context_without_calling_llm(auth_client, monkeypatch):
    import app.api.v1.chat as chat_api
    import app.services.chat_service as chat_service

    token = _token(auth_client, "chat-empty@example.com", "Empty Sources Org")
    monkeypatch.setattr(chat_api, "get_embedding_provider", lambda: object())
    monkeypatch.setattr(chat_api, "get_llm_provider", lambda: (_ for _ in ()).throw(AssertionError("LLM must not run without sources")))
    monkeypatch.setattr(chat_service, "search_documents", lambda *_args, **_kwargs: [])

    response = auth_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "What is the unknown policy?", "organization_id": _organization_id(auth_client, token)},
    )
    assert response.status_code == 200
    assert "event: sources\ndata: {\"citations\": [], \"no_relevant_sources\": true}" in response.text
    assert "I couldn't find relevant information" in response.text


def test_chat_requires_authentication(client):
    assert client.post("/api/v1/chat", json={"question": "What does our policy say?"}).status_code == 401


def test_message_feedback_is_owned_upserted_and_assistant_only(auth_client):
    from app.models import Conversation, ConversationMessage, OrganizationMember, User, MessageFeedback
    token = _token(auth_client, "feedback-owner@example.com", "Feedback Org")
    owner_id = UUID(auth_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["id"])
    with auth_client.app.state.test_session() as db:
        member = db.query(OrganizationMember).filter_by(user_id=owner_id).one()
        conversation = Conversation(organization_id=member.organization_id, user_id=owner_id, title="Feedback test")
        db.add(conversation); db.flush()
        user_message = ConversationMessage(conversation_id=conversation.id, organization_id=member.organization_id, user_id=owner_id, role="user", content="Question", citations=[])
        assistant_message = ConversationMessage(conversation_id=conversation.id, organization_id=member.organization_id, user_id=owner_id, role="assistant", content="Answer", citations=[])
        db.add_all([user_message, assistant_message]); db.commit()
        user_message_id, assistant_message_id = user_message.id, assistant_message.id
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/api/v1/chat/messages/{assistant_message_id}/feedback"
    assert auth_client.put(url, headers=headers, json={"rating": "positive"}).status_code == 200
    assert auth_client.put(url, headers=headers, json={"rating": "negative"}).status_code == 200
    with auth_client.app.state.test_session() as db:
        rows = db.query(MessageFeedback).filter_by(message_id=assistant_message_id, user_id=owner_id).all()
        assert len(rows) == 1 and rows[0].rating == "negative"
    assert auth_client.put(f"/api/v1/chat/messages/{user_message_id}/feedback", headers=headers, json={"rating": "positive"}).status_code == 404
    outsider = _token(auth_client, "feedback-outsider@example.com", "Elsewhere")
    assert auth_client.put(url, headers={"Authorization": f"Bearer {outsider}"}, json={"rating": "positive"}).status_code == 404


def test_conversation_history_is_hidden_after_cited_document_access_is_revoked(auth_client):
    from app.core.security import create_access_token, hash_password
    from app.models import (
        Conversation,
        ConversationMessage,
        Document,
        DocumentPermission,
        DocumentVersion,
        OrganizationMember,
        User,
    )

    owner_token = _token(auth_client, "citation-owner@example.com", "Citation ACL Org")
    owner_user_id = auth_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {owner_token}"}
    ).json()["id"]
    with auth_client.app.state.test_session() as db:
        owner = db.get(User, UUID(owner_user_id))
        owner_membership = db.query(OrganizationMember).filter_by(user_id=owner.id).one()
        member = User(email="citation-member@example.com", password_hash=hash_password("correct horse battery staple"), full_name="Member")
        alternate = User(email="citation-alternate@example.com", password_hash=hash_password("correct horse battery staple"), full_name="Alternate")
        db.add_all([member, alternate])
        db.flush()
        db.add_all([
            OrganizationMember(organization_id=owner_membership.organization_id, user_id=member.id, role="member"),
            OrganizationMember(organization_id=owner_membership.organization_id, user_id=alternate.id, role="member"),
        ])
        document = Document(
            organization_id=owner_membership.organization_id,
            owner_id=owner.id,
            name="Restricted source",
            status="ready",
        )
        db.add(document)
        db.flush()
        db.add_all([
            DocumentVersion(document_id=document.id, version_number=1, name=document.name, created_by=owner.id),
            DocumentPermission(document_id=document.id, user_id=member.id, permission="read"),
        ])
        db.flush()
        conversation = Conversation(
            organization_id=owner_membership.organization_id,
            user_id=member.id,
            title="Question about restricted source",
        )
        db.add(conversation)
        db.flush()
        db.add(ConversationMessage(
            conversation_id=conversation.id,
            organization_id=conversation.organization_id,
            user_id=member.id,
            role="assistant",
            content="Previously authorized answer.",
            citations=[{"document_id": str(document.id)}],
        ))
        db.query(DocumentPermission).filter_by(document_id=document.id, user_id=member.id).delete()
        db.add(DocumentPermission(document_id=document.id, user_id=alternate.id, permission="read"))
        db.commit()
        member_token = create_access_token(member.id)
        conversation_id = conversation.id

    response = auth_client.get(
        f"/api/v1/chat/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert response.status_code == 404
