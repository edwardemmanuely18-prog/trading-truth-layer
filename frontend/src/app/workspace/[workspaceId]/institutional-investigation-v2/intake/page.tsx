"use client";

import { useCallback, useState } from "react";
import { useParams } from "next/navigation";
import InvestigationIntakeForm from "@/components/institutional-investigation-v2/intake/InvestigationIntakeForm";
import IntakeRegister from "@/components/institutional-investigation-v2/intake/IntakeRegister";
import type { IISIntakeRecord } from "@/lib/institutional-investigation-v2-api";

export default function InstitutionalInvestigationV2IntakePage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [refreshKey, setRefreshKey] = useState(0);
  const [createdIntake, setCreatedIntake] = useState<IISIntakeRecord | null>(null);

  const handleCreated = useCallback((intake: IISIntakeRecord) => {
    setCreatedIntake(intake);
    setRefreshKey((value) => value + 1);
  }, []);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) return <p className="text-sm text-rose-700">Invalid workspace identifier.</p>;

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">IIS-01 · Intake & Triage</div>
        <h2 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">New matter assessment</h2>
        <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Register a matter, retain its source context and known limitations, then route it through governed triage. Intake creation does not itself create an investigation case; an authorized acceptance decision does.</p>
      </section>
      {createdIntake ? (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          Intake <strong>{String(createdIntake.intake_id || "created")}</strong> recorded in the intake register. Its current state is <strong>{String(createdIntake.intake_status || "UNDER_TRIAGE")}</strong>.
        </div>
      ) : null}
      <InvestigationIntakeForm workspaceId={workspaceId} onCreated={handleCreated} />
      <IntakeRegister workspaceId={workspaceId} refreshKey={refreshKey} />
    </div>
  );
}
