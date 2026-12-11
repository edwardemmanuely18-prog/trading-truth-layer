import Link from "next/link";
import publicPricingContent from "@/data/public-pricing-content.json";

type PricingContent = typeof publicPricingContent;
type DomainGroup = { domain: string; rows: PricingContent["page_access"] };

function groupAccessRows(rows: PricingContent["page_access"]): DomainGroup[] {
  const grouped = new Map<string, PricingContent["page_access"]>();
  for (const row of rows) {
    const current = grouped.get(row.domain) ?? [];
    current.push(row);
    grouped.set(row.domain, current);
  }
  return [...grouped.entries()].map(([domain, items]) => ({ domain, rows: items }));
}

function AccessLabel({ value }: { value: string }) {
  const tone = value === "Full access"
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : value === "Limited access"
      ? "border-blue-200 bg-blue-50 text-blue-800"
      : value === "Preview only"
        ? "border-amber-200 bg-amber-50 text-amber-800"
        : "border-slate-200 bg-slate-100 text-slate-600";
  return <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-semibold ${tone}`}>{value}</span>;
}

function AvailabilityLabel({ value }: { value: string }) {
  const tone = value === "Available"
    ? "text-emerald-700"
    : value === "Reserved / not yet operational"
      ? "text-amber-800"
      : value === "Not included"
        ? "text-slate-500"
        : "text-blue-800";
  return <span className={`text-xs font-semibold ${tone}`}>{value}</span>;
}

const domainGroups = groupAccessRows(publicPricingContent.page_access);

export default function PlanComparison() {
  return (
    <div className="space-y-10" aria-label="Detailed plan comparison">
      <section className="space-y-4" aria-labelledby="domain-access-heading">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-800">Platform coverage</p>
          <h2 id="domain-access-heading" className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Domain and page access</h2>
          <p className="mt-2 max-w-4xl text-sm leading-7 text-slate-600">Compare the customer-facing access scope across every domain and page. Page access does not mean unlimited records, unrestricted source access or permission to perform every action.</p>
          <div className="mt-3 flex flex-wrap gap-2"><AccessLabel value="Full access" /><AccessLabel value="Limited access" /><AccessLabel value="Preview only" /><AccessLabel value="Not included" /></div>
        </div>
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="min-w-[1040px] w-full border-collapse text-left text-sm">
              <thead className="bg-slate-950 text-white">
                <tr>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Domain</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Page / capability</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Sandbox</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Professional</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Firm</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Institutional</th>
                  <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide">Operational status and scope</th>
                </tr>
              </thead>
              {domainGroups.map((group) => (
                <tbody key={group.domain} className="divide-y divide-slate-100">
                  <tr className="bg-slate-50"><th colSpan={7} scope="colgroup" className="px-4 py-3 text-sm font-semibold text-slate-900">{group.domain}</th></tr>
                  {group.rows.map((row) => (
                    <tr key={`${row.domain}:${row.section}`} className="align-top">
                      <td className="px-4 py-3 text-xs text-slate-500">{row.domain}</td>
                      <th scope="row" className="px-4 py-3 font-semibold text-slate-800">{row.section}<div className="mt-1 text-[11px] font-normal text-slate-400">{row.node_type}</div></th>
                      <td className="px-4 py-3"><AccessLabel value={row.access.Sandbox} /></td>
                      <td className="px-4 py-3"><AccessLabel value={row.access.Professional} /></td>
                      <td className="px-4 py-3"><AccessLabel value={row.access.Firm} /></td>
                      <td className="px-4 py-3"><AccessLabel value={row.access.Institutional} /></td>
                      <td className="max-w-[320px] px-4 py-3"><AvailabilityLabel value={row.availability} /><p className="mt-1 text-xs leading-5 text-slate-500">{row.scope_summary}</p><p className="mt-1 text-xs leading-5 text-slate-400">{row.availability_detail}</p></td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
        </div>
      </section>

      <section className="space-y-4" aria-labelledby="engines-heading">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-800">Service availability</p>
          <h2 id="engines-heading" className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Services and acquisition engines</h2>
          <p className="mt-2 text-sm leading-7 text-slate-600">Commercial inclusion and current operational availability are shown separately. Individual connections remain subject to provider support, adapter validation, permissions and source rights.</p>
        </div>
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="overflow-x-auto">
          <table className="min-w-[900px] w-full border-collapse text-left text-sm">
            <thead className="bg-slate-50 text-slate-700"><tr><th className="px-4 py-3">Service / engine</th><th className="px-4 py-3">Sandbox</th><th className="px-4 py-3">Professional</th><th className="px-4 py-3">Firm</th><th className="px-4 py-3">Institutional</th><th className="px-4 py-3">Availability</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{publicPricingContent.engines.map((engine) => <tr key={engine.name} className="align-top"><th scope="row" className="px-4 py-3 font-semibold text-slate-800">{engine.name}<p className="mt-1 max-w-sm text-xs font-normal leading-5 text-slate-500">{engine.provider_scope}</p></th><td className="px-4 py-3 text-slate-600">{engine.included_by_plan.Sandbox}</td><td className="px-4 py-3 text-slate-600">{engine.included_by_plan.Professional}</td><td className="px-4 py-3 text-slate-600">{engine.included_by_plan.Firm}</td><td className="px-4 py-3 text-slate-600">{engine.included_by_plan.Institutional}</td><td className="px-4 py-3"><AvailabilityLabel value={engine.availability} /><p className="mt-1 max-w-xs text-xs leading-5 text-slate-500">{engine.availability_detail}</p></td></tr>)}</tbody>
          </table>
        </div></div>
      </section>

      <section className="space-y-4" aria-labelledby="ptl-heading">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-800">External trust and disclosure</p>
          <h2 id="ptl-heading" className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Public Trust Layer access</h2>
          <p className="mt-2 max-w-4xl text-sm leading-7 text-slate-600">The following scope distinguishes profile reading from profile publication. Publication remains subject to actor authority, subject rights, approval, consent, audience, purpose, field scope and recipient controls.</p>
        </div>
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="overflow-x-auto">
          <table className="min-w-[920px] w-full border-collapse text-left text-sm">
            <thead className="bg-slate-950 text-white"><tr><th className="px-4 py-3">Subdomain</th><th className="px-4 py-3">Sandbox</th><th className="px-4 py-3">Professional</th><th className="px-4 py-3">Firm</th><th className="px-4 py-3">Institutional</th><th className="px-4 py-3">Scope</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{publicPricingContent.ptl_subdomains.map((row) => <tr key={row.section} className="align-top"><th scope="row" className="px-4 py-3 font-semibold text-slate-800">{row.section}</th><td className="px-4 py-3"><AccessLabel value={row.access.Sandbox} /></td><td className="px-4 py-3"><AccessLabel value={row.access.Professional} /></td><td className="px-4 py-3"><AccessLabel value={row.access.Firm} /></td><td className="px-4 py-3"><AccessLabel value={row.access.Institutional} /></td><td className="px-4 py-3 text-xs leading-5 text-slate-600">{row.scope_summary}</td></tr>)}</tbody>
          </table>
        </div></div>
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 px-5 py-4"><h3 className="font-semibold text-slate-900">Profile reading and publication authority</h3><p className="mt-1 text-xs leading-5 text-slate-500">Reading a profile never grants permission to create, approve or publish it.</p></div>
          <div className="overflow-x-auto"><table className="min-w-[920px] w-full border-collapse text-left text-sm">
            <thead className="bg-slate-50 text-slate-700"><tr><th className="px-4 py-3">Plan</th><th className="px-4 py-3">Profile reading</th><th className="px-4 py-3">Profile publication</th><th className="px-4 py-3">Restrictions</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{publicPricingContent.profile_read_publish.map((row) => <tr key={row.plan} className="align-top"><th scope="row" className="px-4 py-3 font-semibold text-slate-800">{row.plan}<p className="mt-1 text-xs font-normal text-slate-500">{row.read_capability}</p></th><td className="px-4 py-3"><AccessLabel value={row.read_mode} /><p className="mt-2 max-w-sm text-xs leading-5 text-slate-600">{row.read_scope}</p><p className="mt-1 max-w-sm text-xs leading-5 text-slate-400">Audience: {row.read_audience}</p></td><td className="px-4 py-3"><AccessLabel value={row.publication_mode} /><p className="mt-2 max-w-sm text-xs leading-5 text-slate-600">{row.publication_scope}</p></td><td className="px-4 py-3 text-xs leading-5 text-slate-500">Actor permissions, approvals and publication lifecycle rules apply independently.</td></tr>)}</tbody>
          </table></div>
        </div>
      </section>

      <section className="space-y-3" aria-labelledby="claims-heading">
        <div><h2 id="claims-heading" className="text-xl font-semibold tracking-tight text-slate-950">Claim coverage</h2><p className="mt-1 text-sm leading-6 text-slate-600">Paid plans support all twelve claim pillars. Sandbox claim activity is restricted to isolated Trading and Risk workflows.</p></div>
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white"><div className="overflow-x-auto"><table className="min-w-[720px] w-full border-collapse text-left text-sm"><thead className="bg-slate-50 text-slate-700"><tr><th className="px-4 py-3">Claim pillar</th><th className="px-4 py-3">Sandbox</th><th className="px-4 py-3">Professional</th><th className="px-4 py-3">Firm</th><th className="px-4 py-3">Institutional</th></tr></thead><tbody className="divide-y divide-slate-100">{publicPricingContent.claim_pillars.map((row) => <tr key={row.name}><th scope="row" className="px-4 py-3 font-semibold text-slate-800">{row.name}</th><td className="px-4 py-3 text-slate-600">{row.sandbox_scope}</td><td className="px-4 py-3 text-slate-600">{row.professional_scope}</td><td className="px-4 py-3 text-slate-600">{row.firm_scope}</td><td className="px-4 py-3 text-slate-600">{row.institutional_scope}</td></tr>)}</tbody></table></div></div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Important service and access notes</h2>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-xs leading-5 text-slate-600">{publicPricingContent.public_disclosures.map((item, index) => <li key={`disclosure:${index}`}>{item}</li>)}</ul>
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-5 text-sm">
        <Link href="/pricing" className="font-semibold text-blue-800 underline underline-offset-4">Back to plans and pricing</Link>
        <a href="mailto:support@tradingtruthlayer.com?subject=TTL%20institutional%20commercial%20enquiry" className="font-semibold text-blue-800 underline underline-offset-4">Institutional enquiries</a>
      </div>
    </div>
  );
}
