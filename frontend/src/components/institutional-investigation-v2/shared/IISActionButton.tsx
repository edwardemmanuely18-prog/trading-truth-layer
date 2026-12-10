"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";

type IISActionButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  pending?: boolean;
  pendingLabel?: string;
  children: ReactNode;
};

/**
 * Shared IIS button for asynchronous operations. Local-only controls should
 * continue to use a native button; this component is for requests that can
 * take time and must prevent duplicate submissions.
 */
export default function IISActionButton({
  pending = false,
  pendingLabel = "Processing…",
  disabled = false,
  children,
  className = "",
  ...props
}: IISActionButtonProps) {
  return (
    <button
      {...props}
      type={props.type || "button"}
      disabled={disabled || pending}
      aria-busy={pending || undefined}
      className={className}
    >
      {pending ? (
        <>
          <span
            aria-hidden="true"
            className="mr-2 inline-block h-3.5 w-3.5 shrink-0 animate-spin rounded-full border-2 border-current/30 border-t-current align-[-2px]"
          />
          <span aria-live="polite">{pendingLabel}</span>
        </>
      ) : children}
    </button>
  );
}
