"use client";

import { useAuth } from "./AuthProvider";

type Props = {
  label?: string;
  className: string;
};

export default function LogoutButton({ label = "Logout", className }: Props) {
  const { logout, logoutStatus, logoutError } = useAuth();
  const pending = logoutStatus === "pending";

  return (
    <div className="inline-flex max-w-full flex-col items-start gap-1">
      <button
        type="button"
        onClick={() => void logout()}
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
