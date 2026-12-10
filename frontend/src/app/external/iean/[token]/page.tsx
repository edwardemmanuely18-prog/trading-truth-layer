import { redirect } from "next/navigation";

export default function LegacyIEANInvitationRoute(): never {
  redirect("/external/iean/legacy");
}
