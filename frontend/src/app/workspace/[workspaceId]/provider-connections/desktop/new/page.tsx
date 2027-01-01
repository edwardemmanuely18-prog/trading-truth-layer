"use client";

import { useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import CTraderEnrollmentDesktopPanel from "@/components/provider-connections/CTraderEnrollmentDesktopPanel";
import MT5EnrollmentDesktopPanel from "@/components/provider-connections/MT5EnrollmentDesktopPanel";
import MT4EnrollmentDesktopPanel from "@/components/provider-connections/MT4EnrollmentDesktopPanel";
import ProviderSetupHeader from "@/components/provider-connections/ProviderSetupHeader";
import ProviderSetupUnavailable from "@/components/provider-connections/ProviderSetupUnavailable";
import { evaluateProviderRuntimeReadiness } from "@/lib/providerRuntimeCapability";

type Environment = "demo" | "live";
type SynchronizationProfile =
  | "complete_verification"
  | "performance_analytics"
  | "risk_monitoring"
  | "custom";
type EvidenceCategory =
  | "trades"
  | "orders"
  | "deals"
  | "positions"
  | "account"
  | "balance"
  | "equity"
  | "margin"
  | "buying_power"
  | "broker"
  | "server"
  | "terminal"
  | "user"
  | "symbols"
  | "prices"
  | "activity"
  | "history";

const EVIDENCE_OPTIONS: { label: string; value: EvidenceCategory }[] = [
  { label: "Trades", value: "trades" },
  { label: "Orders", value: "orders" },
  { label: "Deals", value: "deals" },
  { label: "Positions", value: "positions" },
  { label: "Account", value: "account" },
  { label: "Balance", value: "balance" },
  { label: "Equity", value: "equity" },
  { label: "Margin", value: "margin" },
  { label: "Buying power", value: "buying_power" },
  { label: "Broker", value: "broker" },
  { label: "Server", value: "server" },
  { label: "Terminal", value: "terminal" },
  { label: "User", value: "user" },
  { label: "Symbols", value: "symbols" },
  { label: "Prices", value: "prices" },
  { label: "Activity", value: "activity" },
  { label: "History", value: "history" },
];

const COMPLETE_VERIFICATION: EvidenceCategory[] = EVIDENCE_OPTIONS.map((item) => item.value);
const PERFORMANCE_ANALYTICS: EvidenceCategory[] = [
  "trades", "orders", "deals", "positions", "account", "balance",
  "equity", "symbols", "prices", "activity", "history",
];
const RISK_MONITORING: EvidenceCategory[] = [
  "trades", "orders", "positions", "account", "balance", "equity",
  "margin", "buying_power", "broker", "server",
];

export default function DesktopProviderConnectionPage() {
  const params = useParams<{ workspaceId: string }>();
  const searchParams = useSearchParams();
  const workspaceId = Number(params.workspaceId);
  const provider = searchParams.get("provider")?.trim() ?? "";
  const providerKey = provider.toLowerCase().replace(/[\s_-]+/g, "");
  const isCTrader = providerKey === "ctrader";
  const isMT5 = providerKey === "metatrader5" || providerKey === "mt5";
  const isMT4 = providerKey === "metatrader4" || providerKey === "mt4";
  const providerReadiness = evaluateProviderRuntimeReadiness(provider, "desktop_trading");
  const providerAvailable =
    (isCTrader || isMT5 || isMT4) && providerReadiness.new_connection_eligible;

  const [connectionName, setConnectionName] = useState(isMT4 ? "MT4 Demo" : isMT5 ? "MT5 Demo" : "");
  const [environment, setEnvironment] = useState<Environment>("demo");
  const [synchronizationProfile, setSynchronizationProfile] =
    useState<SynchronizationProfile>("complete_verification");
  const [evidenceCategories, setEvidenceCategories] =
    useState<EvidenceCategory[]>(COMPLETE_VERIFICATION.filter(
      (category) => !isMT5 || (category !== "user" && category !== "activity"),
    ));

  const backHref = "/workspace/" + encodeURIComponent(String(workspaceId)) + "/provider-connections";

  function changeEnvironment(value: Environment) {
    if (isMT4 || isMT5) {
      const currentName = connectionName.trim().toLowerCase();
      const prefix = isMT5 ? "mt5" : "mt4";
      if (currentName === `${prefix} demo` || currentName === `${prefix} live`) {
        const label = isMT5 ? "MT5" : "MT4";
        setConnectionName(value === "demo" ? `${label} Demo` : `${label} Live`);
      }
    }
    setEnvironment(value);
  }

  function changeProfile(value: SynchronizationProfile) {
    setSynchronizationProfile(value);
    if (value === "complete_verification") setEvidenceCategories(COMPLETE_VERIFICATION.filter(
      (category) => !isMT5 || (category !== "user" && category !== "activity"),
    ));
    if (value === "performance_analytics") setEvidenceCategories(PERFORMANCE_ANALYTICS.filter(
      (category) => !isMT5 || (category !== "user" && category !== "activity"),
    ));
    if (value === "risk_monitoring") setEvidenceCategories([...RISK_MONITORING]);
  }

  function toggleEvidence(value: EvidenceCategory) {
    if (isMT5 && (value === "user" || value === "activity")) return;
    setEvidenceCategories((previous) => {
      const next = previous.includes(value)
        ? previous.filter((item) => item !== value)
        : [...previous, value];
      return next;
    });
    setSynchronizationProfile("custom");
  }

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !providerAvailable) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
          <ProviderSetupUnavailable
            engineLabel="Desktop Trading Engine"
            provider={provider}
            backHref={backHref}
          />
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar />
      <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
        <ProviderSetupHeader
          workspaceId={workspaceId}
          engineLabel="Desktop Trading Engine"
          provider={isCTrader ? "cTrader" : isMT5 ? "MetaTrader 5" : "MetaTrader 4"}
          title={isCTrader ? "Create cTrader connection" : isMT5 ? "Create MetaTrader 5 connection" : "Create MetaTrader 4 connection"}
          description={isCTrader
            ? "Connect directly through Spotware OAuth. No local desktop runtime or terminal bridge is required."
            : isMT5
              ? "Connect your already-authenticated MT5 terminal using a personalized, read-only MQL5 Expert Advisor. Broker credentials remain inside MT5."
              : "Connect your already-authenticated MT4 terminal using a personalized, read-only MQL4 Expert Advisor. Broker credentials remain inside MT4."}
          backHref={backHref}
          steps={isCTrader ? [
            { title: "Connection details", instruction: "Name the connection and choose Demo or Live." },
            { title: "Spotware authorization", instruction: "Authorize TTL through the official read-only cTrader OAuth flow." },
            { title: "Account discovery", instruction: "TTL retrieves the trading accounts explicitly granted by Spotware." },
            { title: "Select and finalize", instruction: "Choose the exact account before TTL creates the canonical Provider Connection." },
          ] : isMT5 ? [
            { title: "Create connection", instruction: "TTL generates a unique encrypted pairing credential for this MT5 connection." },
            { title: "Install native EA", instruction: "Download and attach the personalized MQL5 Expert Advisor to the authenticated terminal." },
            { title: "Verify terminal", instruction: "Confirm HTTPS heartbeat, account identity and actual Demo/Live environment." },
            { title: "Acquire evidence", instruction: "Synchronize through the canonical Desktop/UEA registry and inspect its receipt." },
          ] : [
            { title: "Connection details", instruction: "Name the connection and select its Demo or Live environment." },
            { title: "Create pairing", instruction: "TTL creates a unique, connection-scoped Expert Advisor credential." },
            { title: "Install MT4 EA", instruction: "Compile and attach the personalized TTLBridge.mq4 to the already-authenticated terminal." },
            { title: "Verify and acquire", instruction: "Confirm terminal pairing, verify account identity, then request evidence synchronization." },
          ]}
        />

        <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Connection identity</p>
          <h2 className="mt-1 text-base font-semibold text-slate-950">Name and environment</h2>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <div>
              <label className="mb-2 block text-xs font-semibold text-slate-700" htmlFor={isCTrader ? "ctrader-connection-name" : isMT5 ? "mt5-connection-name" : "mt4-connection-name"}>
                Connection name
              </label>
              <input
                id={isCTrader ? "ctrader-connection-name" : isMT5 ? "mt5-connection-name" : "mt4-connection-name"}
                type="text"
                value={connectionName}
                onChange={(event) => setConnectionName(event.target.value)}
                placeholder={isCTrader ? "Example: cTrader Primary Demo" : isMT5 ? (environment === "demo" ? "MT5 Demo" : "MT5 Live") : environment === "demo" ? "MT4 Demo" : "MT4 Live"}
                maxLength={160}
                className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
              />
            </div>
            <fieldset>
              <legend className="mb-2 block text-xs font-semibold text-slate-700">Provider environment</legend>
              <div className="grid grid-cols-2 gap-2">
                <label className={"cursor-pointer rounded-lg border p-3 text-xs " + (environment === "demo" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white")}>
                  <input type="radio" name={isCTrader ? "ctrader-environment" : isMT5 ? "mt5-environment" : "mt4-environment"} checked={environment === "demo"} onChange={() => changeEnvironment("demo")} className="mr-2" />
                  <span className="font-semibold text-slate-900">Demo</span>
                  <span className="mt-1 block pl-5 text-[10px] text-slate-500">Test account</span>
                </label>
                <label className={"cursor-pointer rounded-lg border p-3 text-xs " + (environment === "live" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white")}>
                  <input type="radio" name={isCTrader ? "ctrader-environment" : isMT5 ? "mt5-environment" : "mt4-environment"} checked={environment === "live"} onChange={() => changeEnvironment("live")} className="mr-2" />
                  <span className="font-semibold text-slate-900">Live</span>
                  <span className="mt-1 block pl-5 text-[10px] text-slate-500">Production account</span>
                </label>
              </div>
            </fieldset>
          </div>
        </section>

        <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_280px] sm:items-end">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Evidence acquisition scope</p>
              <h2 className="mt-1 text-base font-semibold text-slate-950">Synchronization preset</h2>
              <p className="mt-1 text-xs leading-5 text-slate-500">Choose the evidence scope TTL should request after account authorization.</p>
            </div>
            <select
              value={synchronizationProfile}
              onChange={(event) => changeProfile(event.target.value as SynchronizationProfile)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm"
            >
              <option value="complete_verification">Complete Verification</option>
              <option value="performance_analytics">Performance Analytics</option>
              <option value="risk_monitoring">Risk Monitoring</option>
              <option value="custom">Custom</option>
            </select>
          </div>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {EVIDENCE_OPTIONS.filter((item) => !isMT5 || (item.value !== "user" && item.value !== "activity")).map((item) => (
              <label key={item.value} className="flex items-center gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={evidenceCategories.includes(item.value)}
                  onChange={() => toggleEvidence(item.value)}
                  className="h-4 w-4"
                />
                {item.label}
              </label>
            ))}
          </div>
          <p className="mt-3 text-[10px] text-slate-500">{evidenceCategories.length} evidence categories selected.</p>
        </section>

        <div className="mt-5">
          {isCTrader ? (
            <CTraderEnrollmentDesktopPanel
              workspaceId={workspaceId}
              connectionName={connectionName}
              environment={environment}
              synchronizationProfile={synchronizationProfile}
              evidenceCategories={evidenceCategories}
            />
          ) : isMT5 ? (
            <MT5EnrollmentDesktopPanel
              workspaceId={workspaceId}
              connectionName={connectionName}
              environment={environment}
              synchronizationProfile={synchronizationProfile}
              evidenceCategories={evidenceCategories}
            />
          ) : (
            <MT4EnrollmentDesktopPanel
              workspaceId={workspaceId}
              connectionName={connectionName}
              environment={environment}
              synchronizationProfile={synchronizationProfile}
              evidenceCategories={evidenceCategories}
            />
          )}
        </div>
      </main>
    </div>
  );
}
