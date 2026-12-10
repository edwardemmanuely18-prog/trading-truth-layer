export default function LegacyIEANInvitationNotice() {
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 text-slate-950">
      <section className="mx-auto max-w-3xl rounded-2xl border border-amber-200 bg-white p-8 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-widest text-amber-700">
          IEAN secure invitation
        </p>
        <h1 className="mt-3 text-2xl font-semibold">Invitation link replaced</h1>
        <p className="mt-3 text-sm leading-6 text-slate-700">
          This invitation uses a retired link format. The issuer must issue a new
          secure invitation link. The previous link cannot be used to access the
          evidence request.
        </p>
      </section>
    </main>
  );
}
