from uuid import UUID

from sqlalchemy import exists, or_, select

from app.models import Document, DocumentPermission, OrganizationMember


def readable_document_clause(user_id: UUID):
    """Return the shared document read-ACL predicate for SQL queries.

    Organization members can read ordinary organization documents. If a
    document has explicit user grants, only its owner, organization owners or
    admins, and users with a read/edit/manage grant can read it.
    """
    has_explicit_grants = exists(
        select(DocumentPermission.id).where(
            DocumentPermission.document_id == Document.id
        )
    )
    has_user_grant = exists(
        select(DocumentPermission.id).where(
            DocumentPermission.document_id == Document.id,
            DocumentPermission.user_id == user_id,
            DocumentPermission.permission.in_(["read", "edit", "manage"]),
        )
    )
    is_org_admin = exists(
        select(OrganizationMember.id).where(
            OrganizationMember.organization_id == Document.organization_id,
            OrganizationMember.user_id == user_id,
            OrganizationMember.role.in_(["owner", "admin"]),
        )
    )
    return or_(
        ~has_explicit_grants,
        Document.owner_id == user_id,
        is_org_admin,
        has_user_grant,
    )
