import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { apiFetch, onUnauthorized } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";

export interface AuthUser {
  id: number;
  username: string;
  isAdmin: boolean;
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  loggingOut: boolean;
  login: (username: string, password: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
  refreshAuth: () => Promise<AuthUser | null>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function parseAuthUser(payload: unknown): AuthUser | null {
  if (!payload || typeof payload !== "object") return null;
  const candidate = payload as Partial<AuthUser>;
  if (typeof candidate.username !== "string" || !candidate.username.trim()) {
    return null;
  }
  return {
    id: typeof candidate.id === "number" ? candidate.id : 0,
    username: candidate.username.trim(),
    isAdmin: Boolean(candidate.isAdmin),
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loggingOut, setLoggingOut] = useState<boolean>(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const refreshAuth = useCallback(async (): Promise<AuthUser | null> => {
    try {
      const res = await apiFetch("/api/auth/me");
      if (!res.ok) {
        if (mountedRef.current) {
          setUser(null);
        }
        return null;
      }
      const data: unknown = await res.json();
      const parsed = parseAuthUser(data);
      if (mountedRef.current) {
        setUser(parsed);
      }
      return parsed;
    } catch {
      if (mountedRef.current) {
        setUser(null);
      }
      return null;
    } finally {
      if (mountedRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    let active = true;
    apiFetch("/api/auth/me")
      .then(async (res) => {
        if (!res.ok) return null;
        const data: unknown = await res.json();
        return parseAuthUser(data);
      })
      .then((parsed) => {
        if (active && mountedRef.current) {
          setUser(parsed);
        }
      })
      .catch(() => {
        if (active && mountedRef.current) {
          setUser(null);
        }
      })
      .finally(() => {
        if (active && mountedRef.current) {
          setLoading(false);
        }
      });
    const unsubscribe = onUnauthorized(() => {
      if (mountedRef.current) {
        setUser(null);
        setLoading(false);
      }
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const login = useCallback(async (username: string, password: string): Promise<AuthUser> => {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!res.ok) {
      throw await extractApiError(res, `Sign in failed (${res.status})`);
    }
    const data: unknown = await res.json();
    const parsed = parseAuthUser(data);
    if (!parsed) {
      throw new Error("Invalid user response from server");
    }
    if (mountedRef.current) {
      setUser(parsed);
      setLoading(false);
    }
    return parsed;
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    setLoggingOut(true);
    try {
      await apiFetch("/api/auth/logout", {
        method: "POST",
      });
    } catch {
      // Always clear local auth state even if the network/session request fails
    } finally {
      if (mountedRef.current) {
        setUser(null);
        setLoggingOut(false);
      }
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      loggingOut,
      login,
      logout,
      refreshAuth,
    }),
    [user, loading, loggingOut, login, logout, refreshAuth]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}

export function useOptionalAuth(): AuthContextValue | null {
  return useContext(AuthContext);
}
