from uuid import UUID
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.v1.dependencies import get_current_user
from app.api.v1.organizations import explicit_organization_id, require_membership
from app.core.database import get_db
from app.models import Document, DocumentPermission, OrganizationMember, User

router = APIRouter(prefix="/documents/{document_id}/permissions", tags=["document permissions"])

class PermissionInput(BaseModel):
    user_id: UUID
    permission: Literal["read", "edit", "manage"]

class PermissionResponse(BaseModel):
    id: UUID
    document_id: UUID
    user_id: UUID
    permission: str
    model_config = ConfigDict(from_attributes=True)

def _authorized(db: Session, user: User, document_id: UUID, organization_id: UUID):
    membership = require_membership(db, user, organization_id)
    document = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == organization_id))
    if document is None: raise HTTPException(404, "Document not found")
    manager = membership.role in ("owner", "admin") or document.owner_id == user.id or db.scalar(select(DocumentPermission.id).where(DocumentPermission.document_id == document_id, DocumentPermission.user_id == user.id, DocumentPermission.permission == "manage")) is not None
    if not manager: raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot manage permissions for this document")
    return document

@router.get("", response_model=list[PermissionResponse])
def list_permissions(document_id: UUID, organization_id: UUID = Depends(explicit_organization_id), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _authorized(db, user, document_id, organization_id)
    return list(db.scalars(select(DocumentPermission).where(DocumentPermission.document_id == document_id)))

@router.post("", response_model=PermissionResponse, status_code=201)
def grant_permission(document_id: UUID, payload: PermissionInput, organization_id: UUID = Depends(explicit_organization_id), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _authorized(db, user, document_id, organization_id)
    if db.scalar(select(OrganizationMember.id).where(OrganizationMember.organization_id == organization_id, OrganizationMember.user_id == payload.user_id)) is None:
        raise HTTPException(404, "Organization member not found")
    row = db.scalar(select(DocumentPermission).where(DocumentPermission.document_id == document_id, DocumentPermission.user_id == payload.user_id))
    if row is None: row = DocumentPermission(document_id=document_id, user_id=payload.user_id, permission=payload.permission); db.add(row)
    else: row.permission = payload.permission
    db.commit(); db.refresh(row)
    return row

@router.patch("/{permission_id}", response_model=PermissionResponse)
def update_permission(document_id: UUID, permission_id: UUID, payload: PermissionInput, organization_id: UUID = Depends(explicit_organization_id), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _authorized(db, user, document_id, organization_id)
    row = db.scalar(select(DocumentPermission).where(DocumentPermission.id == permission_id, DocumentPermission.document_id == document_id))
    if row is None: raise HTTPException(404, "Document permission not found")
    if row.user_id != payload.user_id and db.scalar(select(OrganizationMember.id).where(OrganizationMember.organization_id == organization_id, OrganizationMember.user_id == payload.user_id)) is None: raise HTTPException(404, "Organization member not found")
    row.user_id = payload.user_id; row.permission = payload.permission; db.commit(); db.refresh(row); return row

@router.delete("/{permission_id}", status_code=204)
def revoke_permission(document_id: UUID, permission_id: UUID, organization_id: UUID = Depends(explicit_organization_id), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _authorized(db, user, document_id, organization_id)
    row = db.scalar(select(DocumentPermission).where(DocumentPermission.id == permission_id, DocumentPermission.document_id == document_id))
    if row is None: raise HTTPException(404, "Document permission not found")
    db.delete(row); db.commit()
