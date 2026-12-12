"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api, ApiError, type Me, type Org } from "@/lib/api";
import { useAction, useQueryParam } from "@/lib/hooks";

export default function AcceptInvitation() {
  const router = useRouter();
  const token = useQueryParam("token");
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const { busy, error, run } = useAction();

  useEffect(() => {
    api<Me>("/api/users/me").then(setMe).catch((e: ApiError) => setMe(e.status === 401 ? null : undefined));
  }, []);

  const here = token ? `/invitations/accept?token=${encodeURIComponent(token)}` : "/app";
  async function accept() {
    const org = await run(() => api<Org>("/api/invitations/accept", { method: "POST", json: { token } }));
    if (org) router.replace(`/app/${org.id}`);
  }

  if (token === null) return <AuthCard title="Invitation link missing"><p>Open the link from your invitation email.</p></AuthCard>;
  if (me === null)
    return (
      <AuthCard title="You have been invited">
        <p>Sign in, or create an account with the email address the invitation was sent to, then come back to this link.</p>
        <div className="row">
          <Link className="button primary" href={`/login?next=${encodeURIComponent(here)}`}>Sign in</Link>
          <Link className="button" href="/register">Create account</Link>
        </div>
      </AuthCard>
    );
  return (
    <AuthCard title="Join organisation">
      {me && <p>You are signed in as <strong>{me.email}</strong>. The invitation must have been sent to this address.</p>}
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={busy || !me} onClick={accept}>Accept invitation</button>
    </AuthCard>
  );
}
