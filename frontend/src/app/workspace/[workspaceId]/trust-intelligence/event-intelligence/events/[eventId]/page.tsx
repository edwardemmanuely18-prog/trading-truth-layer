"use client";
import { useParams } from "next/navigation";
import EventIntelligenceDetail from "@/components/trust-intelligence-v2/EventIntelligenceDetail";
export default function EventIntelligenceEventDetailPage() {
 const params=useParams<{workspaceId:string;eventId:string}>();
 const workspaceId=Number(params.workspaceId);
 const eventId=String(params.eventId||"");
 if(!Number.isSafeInteger(workspaceId)||workspaceId<1||!eventId)return <p className="rounded-xl border border-rose-200 bg-white p-5 text-sm text-rose-800">A valid workspace and event identifier are required.</p>;
 return <EventIntelligenceDetail workspaceId={workspaceId} eventId={eventId}/>;
}
