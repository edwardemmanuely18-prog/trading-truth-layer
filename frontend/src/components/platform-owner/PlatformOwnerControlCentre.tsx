"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { Children, cloneElement, FormEvent, isValidElement, useCallback, useEffect, useMemo, useState } from "react";
import {
  getPlatformOwnerOverview,
  getPlatformOwnerUser,
  listPlatformOwnerSubscriptions,
  listPlatformOwnerAuditEvents,
  listPlatformOwnerUsers,
  listPlatformOwnerWorkspaces,
  type PlatformOwnerSubscriptionRow,
  type PlatformOwnerAuditEventRow,
  type PlatformOwnerUserRow,
  type PlatformOwnerWorkspaceRow,
} from "@/lib/platform-owner-control-api";
import {
  AlertTriangle, ArrowLeft, ArrowRight, Building2, CalendarClock,
  CreditCard, RefreshCw, Search, ShieldCheck, Users,
} from "lucide-react";

const BASE = "/internal/owner";

function dateTime(value: string | null | undefined) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC", day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(parsed) + " UTC";
}

function displayLabel(value: string | null | undefined, fallback = "—") {
  const normalized = String(value || "")
    .replace(/\\bV2\\b/gi, "")
    .replace(/\\s{2,}/g, " ")
    .trim();
  return normalized || fallback;
}

function amount(amountMinor: number | null | undefined, currency: string | null | undefined) {
  if (amountMinor === null || amountMinor === undefined || !currency) return "—";
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 2 }).format(amountMinor / 100);
  } catch {
    return (amountMinor / 100).toFixed(2) + " " + currency;
  }
}

function tone(value: string | null | undefined) {
  const v = String(value || "").toLowerCase();
  if (["active", "trialing", "verified"].includes(v)) return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (["past_due", "suspended", "unverified", "pending"].includes(v)) return "border-amber-200 bg-amber-50 text-amber-800";
  if (["canceled", "cancelled", "expired", "revoked"].includes(v)) return "border-slate-200 bg-slate-100 text-slate-600";
  return "border-slate-200 bg-slate-50 text-slate-600";
}

function Pill({ value, fallback = "Not available" }: { value: string | null | undefined; fallback?: string }) {
  const label = value ? value.replace(/_/g, " ") : fallback;
  return <span className={"inline-flex whitespace-nowrap rounded-full border px-2.5 py-1 text-[10px] font-semibold capitalize " + tone(value)}>{label}</span>;
}

function Metric({ label, value, note, icon: Icon }: { label: string; value: number | undefined; note: string; icon: typeof Users }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{label}</div>
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100 text-slate-600"><Icon size={16} /></div>
      </div>
      <div className="mt-3 text-2xl font-semibold tabular-nums text-slate-950">{value ?? "—"}</div>
      <p className="mt-1 text-[11px] leading-4 text-slate-500">{note}</p>
    </section>
  );
}

function Panel({ title, description, children, action }: { title: string; description?: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-4 sm:px-5">
        <div><h2 className="text-sm font-semibold text-slate-950">{title}</h2>{description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}</div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="px-5 py-12 text-center text-sm text-slate-500">{children}</div>;
}

function Failure({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-5 shadow-sm">
      <div className="flex items-center gap-2 text-sm font-semibold text-rose-800"><AlertTriangle size={16} /> Platform data could not be loaded</div>
      <p className="mt-2 text-xs leading-5 text-slate-600">{message}</p>
      <button onClick={retry} className="mt-3 rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white">Retry</button>
    </div>
  );
}

function Pager({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (value: number) => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
      <span>{total === 0 ? 0 : offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
      <div className="flex gap-2">
        <button type="button" disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 font-semibold text-slate-700 disabled:opacity-40"><ArrowLeft size={13} /> Previous</button>
        <button type="button" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 font-semibold text-slate-700 disabled:opacity-40">Next <ArrowRight size={13} /></button>
      </div>
    </div>
  );
}

function Table({ headers, children }: { headers: string[]; children: React.ReactNode }) {
  const rows = Children.map(children, (row) => {
    if (!isValidElement<{ className?: string; children?: React.ReactNode }>(row)) return row;

    const cells = Children.map(row.props.children, (cell, index) => {
      if (!isValidElement<{ className?: string; children?: React.ReactNode }>(cell)) return cell;
      const originalClassName = (cell.props.className || "")
        .replace(/\\bpx-\\d+\\b/g, "")
        .replace(/\\bpy-\\d+\\b/g, "")
        .replace(/\\bwhitespace-nowrap\\b/g, "");
      const label = headers[index] || "Action";

      return cloneElement(cell, {
        className: originalClassName + " block min-w-0 whitespace-normal break-words px-0 py-1 xl:table-cell xl:align-top xl:px-4 xl:py-3",
        children: (
          <>
            <span className="mb-1 block text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400 xl:hidden">{label}</span>
            <div className="min-w-0 break-words">{cell.props.children}</div>
          </>
        ),
      });
    });

    return cloneElement(row, {
      className: (row.props.className || "") + " grid min-w-0 grid-cols-1 gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-sm sm:grid-cols-2 xl:table-row xl:rounded-none xl:border-0 xl:bg-transparent xl:p-0 xl:shadow-none",
      children: cells,
    });
  });

  return (
    <div className="w-full min-w-0">
      <table className="block w-full table-fixed text-left text-xs xl:table">
        <thead className="hidden xl:table-header-group">
          <tr>
            {headers.map((header, index) => (
              <th key={header || "action-" + index} className="border-b border-slate-100 bg-slate-50 px-3 py-3 text-left text-[10px] font-bold uppercase tracking-[0.08em] text-slate-500 whitespace-normal break-words xl:px-4">
                {header || "Action"}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="block space-y-3 xl:table-row-group xl:space-y-0 xl:divide-y xl:divide-slate-100">
          {rows}
        </tbody>
      </table>
    </div>
  );
}

function FilterInput({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block"><span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</span>{children}</label>;
}

export default function PlatformOwnerControlCentre() {
  const pathname = usePathname() || BASE;
  const router = useRouter();
  const params = useParams<{ userId?: string }>();
  const userId = Number(params?.userId);
  const section = pathname.startsWith(BASE + "/users/") && Number.isInteger(userId) && userId > 0
    ? "user-detail"
    : pathname.startsWith(BASE + "/users") ? "users"
    : pathname.startsWith(BASE + "/workspaces") ? "workspaces"
    : pathname.startsWith(BASE + "/subscriptions") ? "subscriptions"
    : pathname.startsWith(BASE + "/audit") ? "audit"
    : "overview";

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<Awaited<ReturnType<typeof getPlatformOwnerOverview>> | null>(null);
  const [users, setUsers] = useState<PlatformOwnerUserRow[]>([]);
  const [workspaces, setWorkspaces] = useState<PlatformOwnerWorkspaceRow[]>([]);
  const [subscriptions, setSubscriptions] = useState<PlatformOwnerSubscriptionRow[]>([]);
  const [auditEvents, setAuditEvents] = useState<PlatformOwnerAuditEventRow[]>([]);
  const [auditResourceFilter, setAuditResourceFilter] = useState("");
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof getPlatformOwnerUser>> | null>(null);
  const [pagination, setPagination] = useState({ total: 0, limit: 25, offset: 0 });
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [verifiedFilter, setVerifiedFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [planFilter, setPlanFilter] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (section === "overview") {
        setOverview(await getPlatformOwnerOverview());
      } else if (section === "users") {
        const result = await listPlatformOwnerUsers({
          q: appliedSearch || undefined,
          email_verified: verifiedFilter === "" ? null : verifiedFilter === "verified",
          membership_status: statusFilter || undefined,
          plan_key: planFilter || undefined,
          limit: 25,
          offset: pagination.offset,
        });
        setUsers(result.users);
        setPagination(result.pagination);
      } else if (section === "user-detail") {
        setDetail(await getPlatformOwnerUser(userId));
      } else if (section === "audit") {
        const result = await listPlatformOwnerAuditEvents({
          resource: auditResourceFilter || undefined,
          limit: 25,
          offset: pagination.offset,
        });
        setAuditEvents(result.events);
        setPagination(result.pagination);
      } else if (section === "workspaces") {
        const result = await listPlatformOwnerWorkspaces({ q: appliedSearch || undefined, plan_key: planFilter || undefined, limit: 25, offset: pagination.offset });
        setWorkspaces(result.workspaces);
        setPagination(result.pagination);
      } else {
        const result = await listPlatformOwnerSubscriptions({
          q: appliedSearch || undefined,
          plan_key: planFilter || undefined,
          subscription_status: statusFilter || undefined,
          billing_interval: verifiedFilter || undefined,
          limit: 25,
          offset: pagination.offset,
        });
        setSubscriptions(result.subscriptions);
        setPagination(result.pagination);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The owner data request failed.");
    } finally {
      setLoading(false);
    }
  }, [section, userId, appliedSearch, verifiedFilter, statusFilter, planFilter, auditResourceFilter, pagination.offset]);

  useEffect(() => { void load(); }, [load]);

  const title = useMemo(() => ({
    overview: "Platform overview",
    users: "User directory",
    "user-detail": "User account profile",
    workspaces: "Workspace directory",
    subscriptions: "Subscription register",
    audit: "Access & audit",
  }[section]), [section]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setPagination((current) => ({ ...current, offset: 0 }));
    setAppliedSearch(search.trim());
  };

  const resetFilters = () => {
    setSearch("");
    setAppliedSearch("");
    setVerifiedFilter("");
    setStatusFilter("");
    setPlanFilter("");
    setPagination((current) => ({ ...current, offset: 0 }));
  };

  if (loading) return <div className="rounded-2xl border border-slate-200 bg-white px-5 py-14 text-center text-sm text-slate-500">Loading {title.toLowerCase()}…</div>;
  if (error) return <Failure message={error} retry={() => void load()} />;

  if (section === "overview") {
    const m = overview?.metrics || {};
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Live production records</div><p className="mt-1 text-xs text-slate-500">Latest subscription per billing account. Workspace plan baselines are not counted as subscriptions.</p></div>
          <button onClick={() => void load()} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"><RefreshCw size={14} /> Refresh</button>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Registered users" value={m.users_total} note={m.users_verified + " verified · " + m.users_unverified + " unverified"} icon={Users} />
          <Metric label="Workspaces" value={m.workspaces_total} note={m.internal_workspaces + " internal platform workspace(s)"} icon={Building2} />
          <Metric label="Active subscriptions" value={m.subscriptions_active} note={m.subscriptions_total + " latest subscription records"} icon={CreditCard} />
          <Metric label="Active memberships" value={m.memberships_active} note={m.memberships_total + " total membership records"} icon={ShieldCheck} />
          <Metric label="Past-due subscriptions" value={m.subscriptions_past_due} note="Latest billing state per account" icon={AlertTriangle} />
          <Metric label="Renewals in 30 days" value={m.renewals_next_30_days} note="Active or trialing; not scheduled to cancel" icon={CalendarClock} />
          <Metric label="Billing mappings" value={m.active_billing_mappings} note="Effective active workspace-to-account mappings" icon={CreditCard} />
          <Metric label="Unverified accounts" value={m.users_unverified} note="Email verification has not completed" icon={Users} />
        </div>
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.7fr)]">
          <Panel title="Recent registrations" description="Most recently created TTL identities." action={<Link href={BASE + "/users"} className="text-xs font-semibold text-slate-700 hover:text-slate-950">Open user directory →</Link>}>
            {overview?.recent_users.length ? (
              <Table headers={["User", "Verification", "Registered (UTC)"]}>
                {overview.recent_users.map((u) => <tr key={u.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3"><Link href={BASE + "/users/" + u.id} className="font-semibold text-slate-900 hover:underline">{u.name}</Link><div className="mt-1 text-[11px] text-slate-500">{u.email}</div></td>
                  <td className="px-4 py-3"><Pill value={u.email_verified ? "verified" : "unverified"} /></td>
                  <td className="px-4 py-3 tabular-nums">{dateTime(u.created_at_utc)}</td>
                </tr>)}
              </Table>
            ) : <Empty>No registrations are available.</Empty>}
          </Panel>
          <Panel title="Subscription mix" description="Latest subscription per billing account.">
            <div className="divide-y divide-slate-100">
              {overview?.subscription_mix.length ? overview.subscription_mix.map((p) => <div key={p.plan_key + p.subscription_status} className="flex items-center justify-between gap-3 px-4 py-3"><div><div className="text-xs font-semibold text-slate-900">{displayLabel(p.plan_label)}</div><div className="mt-0.5 text-[10px] capitalize text-slate-500">{p.subscription_status.replace(/_/g, " ")}</div></div><div className="text-lg font-semibold tabular-nums">{p.subscription_count}</div></div>) : <Empty>No subscription records yet.</Empty>}
            </div>
          </Panel>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">Plan context is shown separately from a paid subscription. Workspaces without a subscription use their configured workspace baseline; the dashboard never presents that baseline as a paid renewal.</div>
      </div>
    );
  }

  if (section === "users") {
    return (
      <div className="space-y-4">
        <Panel title="Search and filter users" description="Search identity and workspace names; filters are applied server-side.">
          <form onSubmit={submitSearch} className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-[minmax(220px,1fr)_180px_180px_180px_auto]">
            <FilterInput label="Search"><span className="flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3"><Search size={15} className="text-slate-400"/><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name, email or workspace" className="min-w-0 flex-1 py-2.5 text-xs outline-none"/></span></FilterInput>
            <FilterInput label="Email verification"><select value={verifiedFilter} onChange={(e) => setVerifiedFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All</option><option value="verified">Verified</option><option value="unverified">Unverified</option></select></FilterInput>
            <FilterInput label="Membership"><select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All statuses</option><option value="active">Active</option><option value="suspended">Suspended</option><option value="revoked">Revoked</option></select></FilterInput>
            <FilterInput label="Plan context"><select value={planFilter} onChange={(e) => setPlanFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All plans</option><option value="internal">Internal</option><option value="sandbox">Sandbox</option><option value="professional">Professional</option><option value="firm">Firm</option><option value="institutional">Institutional</option></select></FilterInput>
            <div className="flex items-end gap-2"><button type="submit" className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800">Apply</button><button type="button" onClick={resetFilters} className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs font-semibold text-slate-700">Reset</button></div>
          </form>
        </Panel>
        <Panel title="All registered users" description="One row per global TTL identity; workspace memberships and plan contexts are shown beneath each user.">
          {users.length ? <Table headers={["User", "Verified", "Registered (UTC)", "Workspaces", "Plan contexts", "Memberships", "Actions"]}>
            {users.map((u) => <tr key={u.user_id} className="hover:bg-slate-50">
              <td className="px-4 py-3"><Link href={BASE + "/users/" + u.user_id} className="font-semibold text-slate-900 hover:underline">{u.name}</Link><div className="mt-1 text-[11px] text-slate-500">{u.email} · ID {u.user_id}</div></td>
              <td className="px-4 py-3"><Pill value={u.email_verified ? "verified" : "unverified"} /></td>
              <td className="px-4 py-3 tabular-nums">{dateTime(u.created_at_utc)}</td>
              <td className="px-4 py-3 font-semibold tabular-nums">{u.workspace_count}</td>
              <td className="px-4 py-3"><div className="flex max-w-[300px] flex-wrap gap-1">{u.workspaces.slice(0,3).map((w) => <span key={w.workspace_id} className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] text-slate-700">{displayLabel(w.plan_label)}</span>)}{u.workspaces.length > 3 ? <span className="text-[10px] text-slate-500">+{u.workspaces.length-3} more</span> : null}{!u.workspaces.length ? "—" : null}</div></td>
              <td className="px-4 py-3"><div>{u.active_membership_count} active</div><div className="mt-0.5 text-[10px] text-slate-500">{u.workspace_count} total</div></td>
              <td className="px-4 py-3"><Link href={BASE + "/users/" + u.user_id} className="whitespace-nowrap text-xs font-semibold text-slate-700 hover:text-slate-950">View profile →</Link></td>
            </tr>)}
          </Table> : <Empty>No users match these filters.</Empty>}
          <Pager total={pagination.total} limit={pagination.limit} offset={pagination.offset} onChange={(n) => setPagination((p) => ({...p,offset:n}))}/>
        </Panel>
      </div>
    );
  }

  if (section === "user-detail" && detail) {
    const u = detail.user;
    return (
      <div className="space-y-5">
        <button onClick={() => router.push(BASE + "/users")} className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 hover:text-slate-950"><ArrowLeft size={14}/> Back to users</button>
        <Panel title="Account identity" description="Global TTL user record; credentials and authentication secrets are never exposed.">
          <div className="grid gap-4 p-5 sm:grid-cols-2 xl:grid-cols-4">
            <div><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Full name</div><div className="mt-1 text-sm font-semibold">{u.name}</div></div>
            <div><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Email address</div><div className="mt-1 break-all text-sm font-semibold">{u.email}</div></div>
            <div><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Email verification</div><div className="mt-1"><Pill value={u.email_verified ? "verified" : "unverified"}/></div></div>
            <div><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Registered (UTC)</div><div className="mt-1 text-sm font-semibold tabular-nums">{dateTime(u.created_at_utc)}</div></div>
          </div>
        </Panel>
        <Panel title="Workspace memberships" description="Each workspace is a separate membership and commercial context. Legacy membership role labels are not treated as effective authorization.">
          {detail.memberships.length ? <div className="divide-y divide-slate-100">{detail.memberships.map((m) => <div key={m.membership_id} className="grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_repeat(3,minmax(120px,0.7fr))] sm:items-center">
            <div><div className="text-sm font-semibold text-slate-900">{m.workspace_name}</div><div className="mt-1 text-[10px] text-slate-500">Workspace #{m.workspace_id}{m.is_internal ? " · Internal workspace" : ""}</div></div>
            <div><div className="text-[10px] uppercase tracking-[0.1em] text-slate-400">Membership</div><div className="mt-1"><Pill value={m.membership_status}/></div></div>
            <div><div className="text-[10px] uppercase tracking-[0.1em] text-slate-400">Access profile</div><div className="mt-1 text-xs font-semibold">{displayLabel(m.access_profile, "No active access profile assignment")}</div></div>
            <div><div className="text-[10px] uppercase tracking-[0.1em] text-slate-400">Plan context</div><div className="mt-1 text-xs font-semibold">{m.plan_label}</div><div className="mt-1 text-[10px] text-slate-500">{m.plan_source === "subscription" ? "Billing subscription" : "Workspace baseline"}</div></div>
            <div className="sm:col-span-4"><div className="grid gap-2 rounded-xl bg-slate-50 p-3 sm:grid-cols-3">
              <div><div className="text-[10px] text-slate-500">Subscription status</div><div className="mt-1 text-xs font-semibold capitalize">{m.subscription_status?.replace(/_/g," ") || "No subscription record"}</div></div>
              <div><div className="text-[10px] text-slate-500">Current period starts</div><div className="mt-1 text-xs font-semibold tabular-nums">{dateTime(m.current_period_start_utc)}</div></div>
              <div><div className="text-[10px] text-slate-500">Current period ends</div><div className="mt-1 text-xs font-semibold tabular-nums">{dateTime(m.current_period_end_utc)}</div></div>
            </div></div>
          </div>)}</div> : <Empty>This account has no workspace memberships.</Empty>}
        </Panel>
      </div>
    );
  }

  if (section === "audit") {
    const resourceLabel = (resource: unknown) => {
      const value = String(resource || "unknown");
      return ({
        access_handshake: "Access verification",
        overview: "Platform overview",
        users: "Users directory",
        user_detail: "Individual user profile",
        workspaces: "Workspaces directory",
        subscriptions: "Subscriptions register",
        audit_log: "Access audit register",
      } as Record<string, string>)[value] || value.replace(/_/g, " ");
    };
    return (
      <div className="space-y-4">
        <Panel title="Access audit register" description="Successful reads of platform-wide owner-console resources. Search terms, customer emails, IP addresses and device details are not stored in these events.">
          <div className="grid gap-3 p-4 sm:grid-cols-[minmax(220px,340px)_auto] sm:items-end">
            <FilterInput label="Resource">
              <select
                value={auditResourceFilter}
                onChange={(event) => {
                  setAuditResourceFilter(event.target.value);
                  setPagination((current) => ({ ...current, offset: 0 }));
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"
              >
                <option value="">All owner-console resources</option>
                <option value="access_handshake">Access verification</option>
                <option value="overview">Platform overview</option>
                <option value="users">Users directory</option>
                <option value="user_detail">Individual user profile</option>
                <option value="workspaces">Workspaces directory</option>
                <option value="subscriptions">Subscriptions register</option>
                <option value="audit_log">Access audit register</option>
              </select>
            </FilterInput>
            <div className="flex items-end">
              <button type="button" onClick={() => void load()} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"><RefreshCw size={14} /> Refresh</button>
            </div>
          </div>
        </Panel>
        <Panel title="Owner-console access events" description="Platform-provenance events restricted to the TTL Platform Owner Control Centre. All timestamps are UTC.">
          {auditEvents.length ? (
            <Table headers={["Time (UTC)", "Resource", "Actor", "Reference", "Event"]}>
              {auditEvents.map((event) => (
                <tr key={event.id} className="hover:bg-slate-50">
                  <td className="whitespace-nowrap px-4 py-3 tabular-nums">{dateTime(event.created_at_utc)}</td>
                  <td className="px-4 py-3 font-semibold text-slate-900">{resourceLabel(event.metadata?.resource)}</td>
                  <td className="px-4 py-3">{event.actor_id ? "Platform owner #" + event.actor_id : "Unknown actor"}</td>
                  <td className="px-4 py-3 font-mono text-[11px] text-slate-600">{event.entity_id === "owner-console" ? "Owner console" : "Directory"}</td>
                  <td className="px-4 py-3"><Pill value="read recorded" /></td>
                </tr>
              ))}
            </Table>
          ) : <Empty>No platform-owner directory access events match this filter.</Empty>}
          <Pager total={pagination.total} limit={pagination.limit} offset={pagination.offset} onChange={(nextOffset) => setPagination((current) => ({ ...current, offset: nextOffset }))} />
        </Panel>
      </div>
    );
  }

  if (section === "workspaces") {
    return (
      <div className="space-y-4">
        <Panel title="Find workspaces" description="Filter by workspace name, founder identity or configured plan.">
          <form onSubmit={submitSearch} className="grid gap-3 p-4 sm:grid-cols-[minmax(200px,1fr)_220px_auto]">
            <FilterInput label="Search"><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Workspace or founder" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-xs"/></FilterInput>
            <FilterInput label="Plan context"><select value={planFilter} onChange={(e) => setPlanFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All plans</option><option value="internal">Internal</option><option value="sandbox">Sandbox</option><option value="professional">Professional</option><option value="firm">Firm</option><option value="institutional">Institutional</option></select></FilterInput>
            <div className="flex items-end gap-2"><button type="submit" className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white">Apply</button><button type="button" onClick={resetFilters} className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs font-semibold">Reset</button></div>
          </form>
        </Panel>
        <Panel title="All workspaces" description="Founder attribution and billing account context are separate from live subscription status.">
          {workspaces.length ? <Table headers={["Workspace", "Founder account", "Members", "Plan", "Commercial source", "Subscription", "Period end (UTC)"]}>
            {workspaces.map((w) => <tr key={w.workspace_id} className="hover:bg-slate-50">
              <td className="px-4 py-3"><div className="font-semibold text-slate-900">{w.workspace_name}</div><div className="mt-1 text-[10px] text-slate-500">#{w.workspace_id}{w.is_internal ? " · Internal" : ""}</div></td>
              <td className="px-4 py-3">{w.founder_name || "—"}<div className="mt-1 text-[10px] text-slate-500">{w.founder_email || "No founder record"}</div></td>
              <td className="px-4 py-3">{w.active_member_count} active<div className="mt-1 text-[10px] text-slate-500">{w.member_count} total</div></td>
              <td className="px-4 py-3"><div className="font-semibold">{w.plan_label}</div>{w.amount_minor !== null ? <div className="mt-1 text-[10px] text-slate-500">{amount(w.amount_minor,w.currency)} / {w.billing_interval}</div> : null}</td>
              <td className="px-4 py-3"><span>{w.plan_source === "subscription" ? "Billing subscription" : "Workspace baseline"}</span><div className="mt-1 text-[10px] text-slate-500">Account {w.billing_account_status || "not mapped"}</div></td>
              <td className="px-4 py-3"><Pill value={w.subscription_status}/>{w.cancel_at_period_end ? <div className="mt-1 text-[10px] text-amber-700">Cancel at period end</div> : null}</td>
              <td className="px-4 py-3 tabular-nums">{dateTime(w.current_period_end_utc)}</td>
            </tr>)}
          </Table> : <Empty>No workspaces match these filters.</Empty>}
          <Pager total={pagination.total} limit={pagination.limit} offset={pagination.offset} onChange={(n) => setPagination((p) => ({...p,offset:n}))}/>
        </Panel>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Panel title="Filter subscriptions" description="One latest subscription per Billing subscription account; a billing account may be associated with multiple workspaces.">
        <form onSubmit={submitSearch} className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-[minmax(200px,1fr)_170px_170px_170px_auto]">
          <FilterInput label="Search"><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Billing account or workspace" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-xs"/></FilterInput>
          <FilterInput label="Plan"><select value={planFilter} onChange={(e) => setPlanFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All plans</option><option value="sandbox">Sandbox</option><option value="professional">Professional</option><option value="firm">Firm</option><option value="institutional">Institutional</option></select></FilterInput>
          <FilterInput label="Status"><select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All states</option>{["pending","trialing","active","past_due","paused","canceled","expired","unknown"].map((x) => <option key={x} value={x}>{x.replace(/_/g," ")}</option>)}</select></FilterInput>
          <FilterInput label="Billing interval"><select value={verifiedFilter} onChange={(e) => setVerifiedFilter(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs"><option value="">All</option><option value="month">Monthly</option><option value="year">Annual</option></select></FilterInput>
          <div className="flex items-end gap-2"><button type="submit" className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white">Apply</button><button type="button" onClick={resetFilters} className="rounded-xl border border-slate-300 px-3 py-2.5 text-xs font-semibold">Reset</button></div>
        </form>
      </Panel>
      <Panel title="Current subscriptions" description="Authoritative current subscription record per active Billing subscription account. No processor credentials or provider subscription IDs are exposed.">
        {subscriptions.length ? <Table headers={["Billing account", "Plan", "Status", "Interval", "Price", "Period starts (UTC)", "Period ends (UTC)", "Workspaces"]}>
          {subscriptions.map((s) => <tr key={s.subscription_id} className="hover:bg-slate-50">
            <td className="px-4 py-3"><div className="font-semibold text-slate-900">{s.account_label}</div><div className="mt-1 text-[10px] capitalize text-slate-500">{s.account_type} account · {s.account_status}</div></td>
            <td className="px-4 py-3"><div className="font-semibold">{displayLabel(s.plan_label)}</div><div className="mt-1 text-[10px] text-slate-500">Version {s.plan_version}</div></td>
            <td className="px-4 py-3"><Pill value={s.subscription_status}/>{s.cancel_at_period_end ? <div className="mt-1 text-[10px] text-amber-700">Cancellation scheduled</div> : null}</td>
            <td className="px-4 py-3 capitalize">{s.billing_interval || "—"}</td>
            <td className="px-4 py-3 font-semibold tabular-nums">{amount(s.amount_minor,s.currency)}</td>
            <td className="px-4 py-3 tabular-nums">{dateTime(s.current_period_start_utc)}</td>
            <td className="px-4 py-3 tabular-nums">{dateTime(s.current_period_end_utc)}</td>
            <td className="px-4 py-3"><div className="font-semibold">{s.workspace_count}</div><div className="mt-1 max-w-[180px] text-[10px] text-slate-500">{s.workspaces.map((w) => w.workspace_name).join(", ") || "No active workspace mapping"}</div></td>
          </tr>)}
        </Table> : <Empty>No Billing subscription records match these filters.</Empty>}
        <Pager total={pagination.total} limit={pagination.limit} offset={pagination.offset} onChange={(n) => setPagination((p) => ({...p,offset:n}))}/>
      </Panel>
    </div>
  );
}
