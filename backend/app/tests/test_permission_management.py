from uuid import UUID
from app.core.security import create_access_token, hash_password
from app.models import Document, OrganizationMember, User


def _register(client, email, name):
    response = client.post("/api/v1/auth/register", json={"email": email, "password": "correct horse battery staple", "full_name": email, "organization_name": name})
    assert response.status_code == 201
    token = response.json()["access_token"]
    org = client.get("/api/v1/organizations", headers={"Authorization": f"Bearer {token}"}).json()[0]
    return token, org["id"]


def test_only_document_manager_can_grant_and_list_permissions(auth_client):
    owner_token, organization_id = _register(auth_client, "share-owner@example.com", "Share Org")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    created = auth_client.post(f"/api/v1/documents?organization_id={organization_id}", headers=owner_headers, json={"name": "Shared record"})
    assert created.status_code == 201
    doc_id = created.json()["id"]
    with auth_client.app.state.test_session() as db:
        owner = db.query(OrganizationMember).filter_by(organization_id=UUID(organization_id)).one()
        member = User(email="share-member@example.com", password_hash=hash_password("correct horse battery staple"), full_name="Member")
        db.add(member); db.flush()
        db.add(OrganizationMember(organization_id=owner.organization_id, user_id=member.id, role="member")); db.commit()
        member_token = create_access_token(member.id)
        member_id = member.id
    member_headers = {"Authorization": f"Bearer {member_token}"}
    scoped_url = f"/api/v1/documents/{doc_id}/permissions?organization_id={organization_id}"
    denied = auth_client.post(scoped_url, headers=member_headers, json={"user_id": str(member_id), "permission": "read"})
    assert denied.status_code == 403
    assert auth_client.get(scoped_url, headers=owner_headers).status_code == 200
