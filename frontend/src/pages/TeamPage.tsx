import { useCallback, useEffect, useState, type FormEvent } from "react";
import { acceptInvitation, inviteMember, listMembers, removeMember, updateMemberRole, type OrganizationMember } from "../api/organizations";
import { useAuth } from "../auth/AuthProvider";

export function TeamPage() {
  const { activeOrganizationId, organizations, setActiveOrganizationId, refreshOrganizations } = useAuth();
  const activeRole = organizations.find((org) => org.id === activeOrganizationId)?.role;
  const [members, setMembers] = useState<OrganizationMember[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [inviteToken, setInviteToken] = useState("");
  const [acceptToken, setAcceptToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => { if (activeOrganizationId) setMembers(await listMembers(activeOrganizationId)); }, [activeOrganizationId]);
  useEffect(() => { void refresh().catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load members.")); }, [refresh]);
  async function invite(event: FormEvent) {
    event.preventDefault(); if (!activeOrganizationId) return;
    setBusy(true); setError(""); setInviteToken("");
    try { const result = await inviteMember(activeOrganizationId, email, role); setInviteToken(result.token); setEmail(""); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not invite this user."); }
    finally { setBusy(false); }
  }
  async function changeRole(member: OrganizationMember, nextRole: string) {
    if (!activeOrganizationId) return; setBusy(true);
    try { await updateMemberRole(activeOrganizationId, member.user_id, nextRole); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not update member."); }
    finally { setBusy(false); }
  }
  async function remove(member: OrganizationMember) {
    if (!activeOrganizationId) return; setBusy(true);
    try { await removeMember(activeOrganizationId, member.user_id); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not remove member."); }
    finally { setBusy(false); }
  }
  async function accept(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try { const result = await acceptInvitation(acceptToken.trim()); await refreshOrganizations(result.organization_id); setActiveOrganizationId(result.organization_id); setAcceptToken(""); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not accept invitation."); }
    finally { setBusy(false); }
  }
  return <main className="mx-auto max-w-5xl px-5 py-10 sm:px-8"><h1 className="text-3xl font-semibold">Team access</h1><p className="mt-2 text-muted">Manage organization membership and roles.</p>{error && <p role="alert" className="mt-5 rounded border border-red-200 bg-red-50 p-3 text-sm text-fail">{error}</p>}
    {(activeRole === "owner" || activeRole === "admin") && <form onSubmit={(e) => void invite(e)} className="mt-7 flex flex-wrap items-end gap-3 rounded-xl border border-line bg-white p-5"><div className="min-w-56 flex-1"><label htmlFor="invite-email" className="mb-1 block text-sm font-medium">Work email</label><input id="invite-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="w-full rounded border border-line px-3 py-2" /></div><div><label htmlFor="invite-role" className="mb-1 block text-sm font-medium">Role</label><select id="invite-role" value={role} onChange={(e) => setRole(e.target.value)} className="rounded border border-line px-3 py-2"><option value="member">Member</option><option value="viewer">Viewer</option><option value="admin">Admin</option></select></div><button disabled={busy} className="rounded bg-accent px-4 py-2 font-semibold text-white">Create invite</button></form>}
    {inviteToken && <p className="mt-3 break-all rounded border border-blue-200 bg-blue-50 p-3 text-sm">Share this invite token with the invited user: <code>{inviteToken}</code></p>}
    <form onSubmit={(e) => void accept(e)} className="mt-4 flex flex-wrap gap-2"><label htmlFor="accept-invite" className="sr-only">Invitation token</label><input id="accept-invite" value={acceptToken} onChange={(e) => setAcceptToken(e.target.value)} placeholder="Paste an invitation token" className="min-w-64 flex-1 rounded border border-line px-3 py-2 text-sm" /><button disabled={busy || !acceptToken.trim()} className="rounded border border-line px-4 py-2 text-sm font-medium">Accept invite</button></form>
    <ul className="mt-6 divide-y divide-line rounded-xl border border-line bg-white">{members.map((member) => <li key={member.user_id} className="flex flex-wrap items-center justify-between gap-3 p-4"><div><p className="font-medium">{member.full_name}</p><p className="text-sm text-muted">{member.email}</p></div><div className="flex items-center gap-2">{activeRole === "owner" && member.role !== "owner" ? <><select aria-label={`Role for ${member.email}`} value={member.role} disabled={busy} onChange={(e) => void changeRole(member, e.target.value)} className="rounded border border-line px-2 py-1"><option value="admin">Admin</option><option value="member">Member</option><option value="viewer">Viewer</option></select><button type="button" disabled={busy} onClick={() => void remove(member)} className="rounded border border-line px-3 py-1 text-sm text-fail">Remove</button></> : <span className="text-sm capitalize">{member.role}</span>}</div></li>)}</ul>
  </main>;
}
