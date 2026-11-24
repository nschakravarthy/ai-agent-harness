import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import * as authApi from "../api/auth";
import { setTokenProvider } from "../api/client";
import { sessionStore } from "../storage";
import type { AuthSession, UserResponse } from "../types";

interface AuthContextValue {
  session: AuthSession | null;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function toSession(email: string, r: UserResponse): AuthSession {
  return {
    userId: r.user_id,
    email,
    accessToken: r.access_token,
    refreshToken: r.refresh_token,
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(() => sessionStore.load());

  // The API client reads tokens through this ref, so a refresh mid-request
  // sees the latest values without re-registering the provider.
  const sessionRef = useRef(session);
  sessionRef.current = session;

  const update = useCallback((next: AuthSession | null) => {
    sessionRef.current = next;
    setSession(next);
    if (next) sessionStore.save(next);
    else sessionStore.clear();
  }, []);

  useEffect(() => {
    setTokenProvider({
      getAccessToken: () => sessionRef.current?.accessToken ?? null,
      getRefreshToken: () => sessionRef.current?.refreshToken ?? null,
      onTokensRefreshed: (t) => {
        const cur = sessionRef.current;
        if (cur) update({ ...cur, accessToken: t.access_token, refreshToken: t.refresh_token });
      },
      onAuthFailure: () => update(null),
    });
    return () => setTokenProvider(null);
  }, [update]);

  const login = useCallback(
    async (email: string, password: string) => {
      update(toSession(email, await authApi.login({ email, password })));
    },
    [update],
  );

  const register = useCallback(
    async (email: string, password: string) => {
      update(toSession(email, await authApi.register({ email, password })));
    },
    [update],
  );

  const logout = useCallback(() => update(null), [update]);

  const value = useMemo(
    () => ({ session, login, register, logout }),
    [session, login, register, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
