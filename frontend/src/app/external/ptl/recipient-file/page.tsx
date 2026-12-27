import PTLRecipientFileDownloadClient from "@/components/public-trust-layer/PTLRecipientFileDownloadClient";

export const metadata = {
  title: "Secure PTL Recipient Download",
  description: "Retrieve a private PTL report authorized for a registered recipient.",
  robots: { index: false, follow: false, noarchive: true },
};

export const dynamic = "force-dynamic";

export default function PTLRecipientFileDownloadPage() {
  return <PTLRecipientFileDownloadClient />;
}
