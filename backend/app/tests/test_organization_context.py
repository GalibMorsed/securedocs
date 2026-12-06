def _register(client, email, organization):
    response = client.post("/api/v1/auth/register", json={
        "email": email, "password": "correct horse battery staple",
        "full_name": email.split("@", 1)[0], "organization_name": organization,
    })
    assert response.status_code == 201
    return response.json()["access_token"]


def test_organizations_list_only_memberships_and_explicit_document_scope(auth_client):
    token = _register(auth_client, "org-context@example.com", "Primary Workspace")
    headers = {"Authorization": f"Bearer {token}"}
    memberships = auth_client.get("/api/v1/organizations", headers=headers)
    assert memberships.status_code == 200
    assert len(memberships.json()) == 1
    organization_id = memberships.json()[0]["id"]
    assert memberships.json()[0]["role"] == "owner"

    assert auth_client.get("/api/v1/documents", headers=headers).status_code == 422
    assert auth_client.get(f"/api/v1/documents?organization_id={organization_id}", headers=headers).status_code == 200


def test_user_cannot_select_another_organizations_id(auth_client):
    first = _register(auth_client, "first-org@example.com", "First Workspace")
    second = _register(auth_client, "second-org@example.com", "Second Workspace")
    first_headers = {"Authorization": f"Bearer {first}"}
    second_org = auth_client.get("/api/v1/organizations", headers={"Authorization": f"Bearer {second}"}).json()[0]["id"]
    assert auth_client.get(f"/api/v1/documents?organization_id={second_org}", headers=first_headers).status_code == 403
    assert auth_client.post("/api/v1/search", headers=first_headers, json={"query": "policy question", "organization_id": second_org}).status_code == 403


def test_invitation_requires_matching_email_and_adds_membership(auth_client):
    owner = _register(auth_client, "invite-owner@example.com", "Invite Workspace")
    invited = _register(auth_client, "invitee@example.com", "Personal Workspace")
    organization_id = auth_client.get("/api/v1/organizations", headers={"Authorization": f"Bearer {owner}"}).json()[0]["id"]
    created = auth_client.post(f"/api/v1/organizations/{organization_id}/invitations", headers={"Authorization": f"Bearer {owner}"}, json={"email": "invitee@example.com", "role": "member"})
    assert created.status_code == 201
    token = created.json()["token"]
    assert auth_client.post("/api/v1/organizations/invitations/accept", headers={"Authorization": f"Bearer {owner}"}, json={"token": token}).status_code == 403
    accepted = auth_client.post("/api/v1/organizations/invitations/accept", headers={"Authorization": f"Bearer {invited}"}, json={"token": token})
    assert accepted.status_code == 200
    assert accepted.json() == {"organization_id": organization_id, "role": "member"}
    assert organization_id in {row["id"] for row in auth_client.get("/api/v1/organizations", headers={"Authorization": f"Bearer {invited}"}).json()}
