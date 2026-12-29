"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, clearBrowserCsrfTokenCache, isApiError, primeBrowserCsrfToken, type AuthUser, type AuthWorkspace } from "../lib/api";
import { clearIISAccessPurposeRecords, IIS_ACCESS_PURPOSE_LOGOUT_EVENT } from "../lib/iis-access-purpose-session";

export type LogoutStatus = "idle" | "pending" | "error" | "success";

type AuthContextValue = {
  user: AuthUser | null;
  workspaces: AuthWorkspace[];
  loading: boolean;
  sessionRevision: number;
  sessionRevalidating: boolean;
  sessionRevalidationRequired: boolean;
  sessionRevalidationError: boolean;
  retrySessionRevalidation: () => Promise<void>;
  isAuthenticated: boolean;
  logoutStatus: LogoutStatus;
  logoutError: string | null;
  refresh: () => Promise<void>;
  logout: (redirectTo?: string, onComplete?: (destination: string) => void) => Promise<void>;
  getWorkspaceRole: (workspaceId: number) => string | null;
  hasWorkspaceRole: (workspaceId: number, roles: string[]) => boolean;
  updateWorkspaceName: (workspaceId: number, workspaceName: string) => void;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

const LOGOUT_FAILURE_MESSAGE =
  "Unable to complete sign out. Your server session may still be active. Please try again.";

// Cross-tab signal contains only a nonce, never an identity, cookie, token or purpose.
// The storage event is delivered to other same-origin tabs, not the tab that writes it.
const AUTH_SESSION_CHANGE_STORAGE_KEY = "ttl:auth:principal-changed";

function publishAuthSessionChange() {
  if (typeof window === "undefined") return;
  try {
    const nonce = `${Date.now()}:${Math.random().toString(36).slice(2)}`;
    window.localStorage.setItem(AUTH_SESSION_CHANGE_STORAGE_KEY, nonce);
  } catch {
    // The current tab remains correct; server authorization still protects every request.
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [workspaces, setWorkspaces] = useState<AuthWorkspace[]>([]);
  const [loading, setLoading] = useState(true);
  // Increments only when the authenticated principal changes. Actor-bound IIS projections use it to invalidate stale UI state.
  const [sessionRevision, setSessionRevision] = useState(0);
  const [sessionRevalidating, setSessionRevalidating] = useState(false);
  const [sessionRevalidationRequired, setSessionRevalidationRequired] = useState(false);
  const [sessionRevalidationError, setSessionRevalidationError] = useState(false);
  const [logoutStatus, setLogoutStatus] = useState<LogoutStatus>("idle");
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const logoutPromiseRef = useRef<Promise<void> | null>(null);
  const sessionSyncPromiseRef = useRef<Promise<boolean> | null>(null);
  const sessionRevalidationPromiseRef = useRef<Promise<void> | null>(null);
  const lastKnownUserIdRef = useRef<number | null>(null);
  const hasResolvedSessionRef = useRef(false);
  const pendingExternalSessionChangeRef = useRef(false);
  const externalSessionSignalRevisionRef = useRef(0);

  const applySessionSnapshot = useCallback((
    result: Awaited<ReturnType<typeof api.getMe>>,
    announcePrincipalChange = true,
  ) => {
    const nextUser = result.user ?? null;
    const nextUserId = nextUser?.id ?? null;
    const previousUserId = lastKnownUserIdRef.current;
    const principalChanged = hasResolvedSessionRef.current && previousUserId !== nextUserId;

    // CSRF tokens are bound to the HttpOnly browser session. Discard the
    // previous token when the authenticated principal changes.
    if (previousUserId !== nextUserId) clearBrowserCsrfTokenCache();
    lastKnownUserIdRef.current = nextUserId;
    hasResolvedSessionRef.current = true;

    setUser(nextUser);
    setWorkspaces(Array.isArray(result.workspaces) ? result.workspaces : []);
    // Revalidating the same principal is not an actor transition. Only a real
    // authenticated-principal change invalidates actor-bound IIS projections.
    if (principalChanged) {
      // Applied IIS purpose is actor-bound context, not an authorization grant.
      // Clear both tab-local and same-origin shared records on principal change.
      if (typeof window !== "undefined") {
        try { clearIISAccessPurposeRecords(window.sessionStorage); } catch { /* optional storage */ }
        try { clearIISAccessPurposeRecords(window.localStorage); } catch { /* optional storage */ }
        try { window.dispatchEvent(new Event(IIS_ACCESS_PURPOSE_LOGOUT_EVENT)); } catch { /* optional event */ }
      }
      setSessionRevision((current) => current + 1);
      if (announcePrincipalChange) publishAuthSessionChange();
    }
    setLogoutStatus("idle");
    setLogoutError(null);

    if (nextUser) void primeBrowserCsrfToken();
  }, []);

  const clearAuthenticatedSnapshot = useCallback((clearIISPurpose: boolean, announcePrincipalChange = true) => {
    const previousUserId = lastKnownUserIdRef.current;
    const principalChanged = hasResolvedSessionRef.current && previousUserId !== null;
    lastKnownUserIdRef.current = null;
    hasResolvedSessionRef.current = true;
    clearBrowserCsrfTokenCache();
    setUser(null);
    setWorkspaces([]);
    if (principalChanged) {
      setSessionRevision((current) => current + 1);
      if (announcePrincipalChange) publishAuthSessionChange();
    }

    if (clearIISPurpose && typeof window !== "undefined") {
      try {
        clearIISAccessPurposeRecords(window.sessionStorage);
      } catch {
        // Session storage is optional; authorization remains server-enforced.
      }
      try {
        clearIISAccessPurposeRecords(window.localStorage);
      } catch {
        // Shared storage is optional; authorization remains server-enforced.
      }
      try {
        window.dispatchEvent(new Event(IIS_ACCESS_PURPOSE_LOGOUT_EVENT));
      } catch {
        // Continue even if browser event dispatch is unavailable.
      }
    }
  }, []);

  const syncAuthenticatedSession = useCallback((
    showInitialLoading: boolean,
    announcePrincipalChange = true,
  ): Promise<boolean> => {
    if (sessionSyncPromiseRef.current) return sessionSyncPromiseRef.current;

    const operation = (async () => {
      if (showInitialLoading) setLoading(true);
      try {
        const result = await api.getMe();
        applySessionSnapshot(result, announcePrincipalChange);
        return true;
      } catch (error) {
        // Preserve the last known identity in memory during transient failures,
        // but the IIS shell remains gated until a later revalidation succeeds.
        // A confirmed 401 invalidates the session snapshot immediately.
        const confirmedUnauthorized = isApiError(error) && error.status === 401;
        if (showInitialLoading || confirmedUnauthorized) {
          clearAuthenticatedSnapshot(!showInitialLoading, announcePrincipalChange);
          return true;
        }
        return false;
      } finally {
        if (showInitialLoading) setLoading(false);
      }
    })();

    sessionSyncPromiseRef.current = operation;
    void operation.finally(() => {
      if (sessionSyncPromiseRef.current === operation) {
        sessionSyncPromiseRef.current = null;
      }
    }).catch(() => {
      // The original operation is awaited by its caller; keep cleanup rejection-safe.
    });
    return operation;
  }, [applySessionSnapshot, clearAuthenticatedSnapshot]);

  const refresh = useCallback(async () => {
    // Do not let a login/MFA refresh reuse an /auth/me request that began
    // before the new authentication response updated the browser session.
    const activeSync = sessionSyncPromiseRef.current;
    if (activeSync) {
      await activeSync;
      if (sessionSyncPromiseRef.current === activeSync) sessionSyncPromiseRef.current = null;
    }
    await syncAuthenticatedSession(true, true);
  }, [syncAuthenticatedSession]);

  const revalidateSession = useCallback((): Promise<void> => {
    if (typeof window === "undefined" || document.visibilityState !== "visible") return Promise.resolve();
    if (logoutPromiseRef.current) return Promise.resolve();
    if (sessionRevalidationPromiseRef.current) return sessionRevalidationPromiseRef.current;

    const operation = (async () => {
      setSessionRevalidationRequired(true);
      setSessionRevalidationError(false);
      setSessionRevalidating(true);

      try {
        // Wait for an already-running bootstrap/explicit refresh, then issue a
        // fresh /auth/me request so this check observes the current cookie.
        const activeSync = sessionSyncPromiseRef.current;
        if (activeSync) {
          await activeSync;
          if (sessionSyncPromiseRef.current === activeSync) sessionSyncPromiseRef.current = null;
        }

        let identityConfirmed = false;
        while (true) {
          const observedSignalRevision = externalSessionSignalRevisionRef.current;
          identityConfirmed = await syncAuthenticatedSession(false, false);
          if (!identityConfirmed) break;
          // If another tab changed sessions again while this check was in
          // flight, verify once more before reopening protected IIS content.
          if (observedSignalRevision === externalSessionSignalRevisionRef.current) break;
        }

        if (identityConfirmed) {
          setSessionRevalidationRequired(false);
          setSessionRevalidationError(false);
        } else {
          // Keep protected content gated, but stop the endless spinner. The
          // shell presents an explicit retry action rather than a false load.
          setSessionRevalidationError(true);
        }
      } catch {
        setSessionRevalidationError(true);
      } finally {
        setSessionRevalidating(false);
      }
    })();

    sessionRevalidationPromiseRef.current = operation;
    void operation.finally(() => {
      if (sessionRevalidationPromiseRef.current === operation) {
        sessionRevalidationPromiseRef.current = null;
      }
    }).catch(() => {
      // The operation is awaited by the initiating event or retry action.
    });
    return operation;
  }, [syncAuthenticatedSession]);

  const logout = useCallback((redirectTo?: string, onComplete?: (destination: string) => void): Promise<void> => {
    if (logoutPromiseRef.current) return logoutPromiseRef.current;

    const attempt = (async () => {
      setLogoutStatus("pending");
      setLogoutError(null);

      // Clear IIS purpose context synchronously before the server request.
      if (typeof window !== "undefined") {
        try {
          clearIISAccessPurposeRecords(window.sessionStorage);
        } catch {
          // Continue logout even when browser session storage is unavailable.
        }
        try {
          clearIISAccessPurposeRecords(window.localStorage);
        } catch {
          // Continue logout even when shared browser storage is unavailable.
        }
        try {
          window.dispatchEvent(new Event(IIS_ACCESS_PURPOSE_LOGOUT_EVENT));
        } catch {
          // Continue logout even if the browser event system is unavailable.
        }
      }

      try {
        await api.logout();
      } catch {
        // Keep the authenticated UI intact. The user can retry; the server
        // session must not be represented as revoked until the API confirms it.
        setLogoutStatus("error");
        setLogoutError(LOGOUT_FAILURE_MESSAGE);
        return;
      }

      clearAuthenticatedSnapshot(false);
      setLogoutStatus("success");
      const destination = redirectTo || "/login?logout=success";
      if (onComplete) {
        // The Navbar can complete logout with a client-side route replacement,
        // avoiding a full document reload and duplicate login-page paint.
        try {
          onComplete(destination);
        } catch {
          // Preserve the established hard-navigation fallback if client routing
          // cannot be started. The server session has already been revoked.
          if (typeof window !== "undefined") window.location.href = destination;
        }
      } else if (typeof window !== "undefined") {
        window.location.href = destination;
      }
    })();

    logoutPromiseRef.current = attempt;
    void attempt.then(
      () => {
        if (logoutPromiseRef.current === attempt) logoutPromiseRef.current = null;
      },
      () => {
        if (logoutPromiseRef.current === attempt) logoutPromiseRef.current = null;
      }
    );
    return attempt;
  }, [clearAuthenticatedSnapshot]);

  const getWorkspaceRole = useCallback(
    (workspaceId: number) => {
      const row = workspaces.find((w) => w.workspace_id === workspaceId);
      return row?.workspace_role || null;
    },
    [workspaces]
  );

  const hasWorkspaceRole = useCallback(
    (workspaceId: number, roles: string[]) => {
      const role = getWorkspaceRole(workspaceId);
      if (!role) return false;
      return roles.includes(role);
    },
    [getWorkspaceRole]
  );

  // Update the shared workspace selector only after the server has confirmed
  // a persisted identity change. This avoids a full auth refresh/loading cycle.
  const updateWorkspaceName = useCallback(
    (workspaceId: number, workspaceName: string) => {
      const normalizedName = String(workspaceName || "").trim();
      if (!Number.isInteger(workspaceId) || workspaceId < 1 || !normalizedName) return;
      setWorkspaces((current) =>
        current.map((workspace) =>
          workspace.workspace_id === workspaceId
            ? { ...workspace, workspace_name: normalizedName }
            : workspace
        )
      );
    },
    []
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const beginExternalSessionVerification = () => {
      externalSessionSignalRevisionRef.current += 1;
      pendingExternalSessionChangeRef.current = true;
      setSessionRevalidationRequired(true);
      setSessionRevalidationError(false);

      if (document.visibilityState === "visible") {
        pendingExternalSessionChangeRef.current = false;
        void revalidateSession();
      }
    };

    const handleAuthSessionStorageChange = (event: StorageEvent) => {
      if (event.key !== AUTH_SESSION_CHANGE_STORAGE_KEY || !event.newValue) return;
      beginExternalSessionVerification();
    };

    const handleVisibilityChange = () => {
      // Visibility alone is not an authentication signal. It only resumes a
      // verification already requested by another tab's principal-change event.
      if (document.visibilityState !== "visible") return;
      if (!pendingExternalSessionChangeRef.current) return;
      pendingExternalSessionChangeRef.current = false;
      void revalidateSession();
    };

    window.addEventListener("storage", handleAuthSessionStorageChange);
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      window.removeEventListener("storage", handleAuthSessionStorageChange);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [revalidateSession]);

  const value = useMemo(
    () => ({
      user,
      workspaces,
      loading,
      sessionRevision,
      sessionRevalidating,
      sessionRevalidationRequired,
      sessionRevalidationError,
      retrySessionRevalidation: revalidateSession,
      isAuthenticated: Boolean(user),
      logoutStatus,
      logoutError,
      refresh,
      logout,
      getWorkspaceRole,
      hasWorkspaceRole,
      updateWorkspaceName,
    }),
    [user, workspaces, loading, sessionRevision, sessionRevalidating, sessionRevalidationRequired, sessionRevalidationError, revalidateSession, logoutStatus, logoutError, refresh, logout, getWorkspaceRole, hasWorkspaceRole, updateWorkspaceName]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
