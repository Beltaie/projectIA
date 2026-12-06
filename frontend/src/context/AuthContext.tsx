"use client";

import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { AUTH_EXPIRED_EVENT, getMe, loginUser, User } from "@/lib/api";

interface AuthContextValue {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<{ user: User; token: string }>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(() => {
    localStorage.removeItem("smartcampus_token");
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    const handleExpired = () => logout();
    window.addEventListener(AUTH_EXPIRED_EVENT, handleExpired);

    let active = true;
    async function restoreSession() {
      const storedToken = localStorage.getItem("smartcampus_token");
      if (!storedToken) {
        await Promise.resolve();
        if (active) setLoading(false);
        return;
      }
      try {
        const authenticatedUser = await getMe(storedToken);
        if (active) {
          setToken(storedToken);
          setUser(authenticatedUser);
        }
      } catch {
        // A 401 is handled by the global expiration event; transient failures keep the token.
      } finally {
        if (active) setLoading(false);
      }
    }
    void restoreSession();

    return () => {
      active = false;
      window.removeEventListener(AUTH_EXPIRED_EVENT, handleExpired);
    };
  }, [logout]);

  const login = useCallback(async (email: string, password: string) => {
    const { access_token } = await loginUser(email, password);
    const authenticatedUser = await getMe(access_token);
    localStorage.setItem("smartcampus_token", access_token);
    setToken(access_token);
    setUser(authenticatedUser);
    return { user: authenticatedUser, token: access_token };
  }, []);

  const value = useMemo(
    () => ({ user, token, loading, login, logout }),
    [user, token, loading, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth doit être utilisé dans un AuthProvider");
  }
  return context;
}
