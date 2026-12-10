from uuid import UUID
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_current_user
from app.core.database import get_db
from app.models import Organization, OrganizationInvitation, OrganizationMember, User

router = APIRouter(prefix="/organizations", tags=["organizations"])


class OrganizationMembershipResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    role: str


@router.get("", response_model=list[OrganizationMembershipResponse])
def list_organizations(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = db.execute(
        select(Organization, OrganizationMember.role)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == current_user.id)
        .order_by(Organization.name, Organization.id)
    )
    return [OrganizationMembershipResponse(id=org.id, name=org.name, slug=org.slug, role=role) for org, role in rows]


def require_membership(db: Session, user: User, organization_id: UUID) -> OrganizationMember:
    membership = db.scalar(select(OrganizationMember).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.user_id == user.id,
    ))
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to that organization")
    return membership


def explicit_organization_id(
    current_user: User = Depends(get_current_user),
    organization_id: UUID | None = Query(default=None),
    header_organization_id: UUID | None = Header(default=None, alias="X-Organization-ID"),
) -> UUID:
    """Require the caller to explicitly select exactly one organization context."""
    if organization_id is not None and header_organization_id is not None and organization_id != header_organization_id:
        raise HTTPException(status_code=422, detail="Organization IDs do not match")
    selected = organization_id or header_organization_id
    if selected is None:
        raise HTTPException(status_code=422, detail="An explicit organization ID is required")
    return selected


class MemberResponse(BaseModel):
    user_id: UUID
    email: str
    full_name: str
    role: str
    model_config = ConfigDict(from_attributes=True)


class RoleUpdate(BaseModel):
    role: str = Field(pattern="^(admin|member|viewer)$")


class InviteRequest(BaseModel):
    email: EmailStr
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=32, max_length=128)


@router.post("/{organization_id}/invitations", status_code=201)
def invite_member(organization_id: UUID, payload: InviteRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    actor = require_membership(db, current_user, organization_id)
    if actor.role not in ("owner", "admin"): raise HTTPException(403, "Only organization administrators can invite members")
    email = str(payload.email).strip().lower()
    if db.scalar(select(OrganizationMember.id).join(User, User.id == OrganizationMember.user_id).where(OrganizationMember.organization_id == organization_id, User.email == email)):
        raise HTTPException(409, "This user is already a member")
    raw_token = secrets.token_urlsafe(36)
    invitation = OrganizationInvitation(organization_id=organization_id, email=email, role=payload.role, token_hash=hashlib.sha256(raw_token.encode()).hexdigest(), created_by=current_user.id, expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(invitation); db.commit()
    # Mail delivery is not configured: return this one-time token to the authorized inviter.
    return {"invitation_id": invitation.id, "email": email, "role": payload.role, "token": raw_token, "expires_at": invitation.expires_at}


@router.post("/invitations/accept")
def accept_invitation(payload: AcceptInvitationRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    invitation = db.scalar(select(OrganizationInvitation).where(OrganizationInvitation.token_hash == token_hash, OrganizationInvitation.accepted_at.is_(None)))
    expiry = invitation.expires_at if invitation is not None else None
    if expiry is not None and expiry.tzinfo is None: expiry = expiry.replace(tzinfo=timezone.utc)
    if invitation is None or expiry <= datetime.now(timezone.utc): raise HTTPException(404, "Invitation is invalid or expired")
    if invitation.email.lower() != current_user.email.lower(): raise HTTPException(403, "Invitation was issued to a different email address")
    membership = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == invitation.organization_id, OrganizationMember.user_id == current_user.id))
    if membership is None: db.add(OrganizationMember(organization_id=invitation.organization_id, user_id=current_user.id, role=invitation.role))
    invitation.accepted_at = datetime.now(timezone.utc); db.commit()
    return {"organization_id": invitation.organization_id, "role": invitation.role}


@router.delete("/{organization_id}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(organization_id: UUID, invitation_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    actor = require_membership(db, current_user, organization_id)
    if actor.role not in ("owner", "admin"): raise HTTPException(403, "Only organization administrators can revoke invitations")
    invitation = db.scalar(select(OrganizationInvitation).where(OrganizationInvitation.id == invitation_id, OrganizationInvitation.organization_id == organization_id))
    if invitation is None: raise HTTPException(404, "Invitation not found")
    db.delete(invitation); db.commit()


@router.get("/{organization_id}/members", response_model=list[MemberResponse])
def list_members(organization_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_membership(db, current_user, organization_id)
    rows = db.execute(select(OrganizationMember, User).join(User, User.id == OrganizationMember.user_id).where(OrganizationMember.organization_id == organization_id).order_by(User.email))
    return [MemberResponse(user_id=user.id, email=user.email, full_name=user.full_name, role=member.role) for member, user in rows]


@router.patch("/{organization_id}/members/{user_id}", response_model=MemberResponse)
def change_member_role(organization_id: UUID, user_id: UUID, payload: RoleUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    actor = require_membership(db, current_user, organization_id)
    if actor.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only organization owners can change member roles")
    member = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == organization_id, OrganizationMember.user_id == user_id))
    if member is None: raise HTTPException(404, "Organization member not found")
    if member.role == "owner": raise HTTPException(409, "An organization owner cannot be demoted")
    member.role = payload.role
    db.commit()
    target = db.get(User, user_id)
    return MemberResponse(user_id=target.id, email=target.email, full_name=target.full_name, role=member.role)


@router.delete("/{organization_id}/members/{user_id}", status_code=204)
def remove_member(organization_id: UUID, user_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    actor = require_membership(db, current_user, organization_id)
    if actor.role != "owner": raise HTTPException(status.HTTP_403_FORBIDDEN, "Only organization owners can remove members")
    member = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == organization_id, OrganizationMember.user_id == user_id))
    if member is None: raise HTTPException(404, "Organization member not found")
    if member.role == "owner": raise HTTPException(409, "Organization owners cannot be removed through this endpoint")
    db.delete(member); db.commit()
