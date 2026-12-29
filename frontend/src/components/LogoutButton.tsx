"use client";

import { useRouter } from "next/navigation";
import { useAuth } from "./AuthProvider";

type Props = {
  label?: string;
  className: string;
};

export default function LogoutButton({ label = "Logout", className }: Props) {
  const router = useRouter();
  const { logout, logoutStatus, logoutError } = useAuth();
  const pending = logoutStatus === "pending";

  function handleLogout() {
    // AuthProvider revokes the server session and clears authenticated state
    // first; only then do we replace the page without a full document reload.
    void logout(undefined, (destination) => router.replace(destination));
  }

  return (
    <div className="inline-flex max-w-full flex-col items-start gap-1">
      <button
        type="button"
        onClick={handleLogout}
        disabled={pending || logoutStatus === "success"}
        aria-busy={pending}
        className={`${className} disabled:cursor-wait disabled:opacity-60`}
      >
        {pending ? "Signing out…" : label}
      </button>
      {logoutError ? (
        <span role="alert" className="max-w-[280px] text-xs leading-5 text-red-700">
          {logoutError}
        </span>
      ) : null}
    </div>
  );
}
