import { apiRequest } from "./client";
export type OrganizationMember = { user_id: string; email: string; full_name: string; role: string };
export type Invitation = { invitation_id: string; email: string; role: string; token: string; expires_at: string };
export function listMembers(organizationId: string) { return apiRequest<OrganizationMember[]>(`/organizations/${encodeURIComponent(organizationId)}/members`); }
export function inviteMember(organizationId: string, email: string, role: string) { return apiRequest<Invitation>(`/organizations/${encodeURIComponent(organizationId)}/invitations`, { method: "POST", body: JSON.stringify({ email, role }) }); }
export function updateMemberRole(organizationId: string, userId: string, role: string) { return apiRequest<OrganizationMember>(`/organizations/${encodeURIComponent(organizationId)}/members/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify({ role }) }); }
export function removeMember(organizationId: string, userId: string) { return apiRequest<void>(`/organizations/${encodeURIComponent(organizationId)}/members/${encodeURIComponent(userId)}`, { method: "DELETE" }); }
export function acceptInvitation(token: string) { return apiRequest<{ organization_id: string; role: string }>("/organizations/invitations/accept", { method: "POST", body: JSON.stringify({ token }) }); }
