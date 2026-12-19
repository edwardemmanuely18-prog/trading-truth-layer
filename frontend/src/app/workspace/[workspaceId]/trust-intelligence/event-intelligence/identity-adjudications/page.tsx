"use client";
import { useParams } from "next/navigation";
import EventIdentityAdjudications from "@/components/trust-intelligence-v2/EventIdentityAdjudications";
export default function EventIdentityAdjudicationsPage() {
 const params=useParams<{workspaceId:string}>();
 const workspaceId=Number(params.workspaceId);
 if(!Number.isSafeInteger(workspaceId)||workspaceId<1)return <p className="rounded-xl border border-rose-200 bg-white p-5 text-sm text-rose-800">A valid workspace identifier is required.</p>;
 return <EventIdentityAdjudications workspaceId={workspaceId}/>;
}
