import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  getCurrentUser,
  login as loginRequest,
  register as registerRequest,
  type AuthResponse,
  type AuthUser,
  type RegisterPayload,
  getOrganizations,
  type OrganizationMembership,
} from "../api/auth";

type AuthState = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  user: AuthUser | null;
  state: AuthState;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: () => void;
  organizations: OrganizationMembership[];
  activeOrganizationId: string | null;
  setActiveOrganizationId: (id: string) => void;
  refreshOrganizations: (preferredId?: string) => Promise<void>;
}

const TOKEN_KEY = "securedocs.accessToken";
const ORG_KEY = "securedocs.organizationId";
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [state, setState] = useState<AuthState>(() =>
    window.sessionStorage.getItem(TOKEN_KEY) ? "loading" : "anonymous",
  );
  const [organizations, setOrganizations] = useState<OrganizationMembership[]>([]);
  const [activeOrganizationId, setActiveOrganizationIdState] = useState<string | null>(() => window.sessionStorage.getItem(ORG_KEY));

  const setActiveOrganizationId = useCallback((id: string) => {
    if (!organizations.some((org) => org.id === id)) return;
    window.sessionStorage.setItem(ORG_KEY, id);
    setActiveOrganizationIdState(id);
  }, [organizations]);

  const refreshOrganizations = useCallback(async (preferredId?: string) => {
    const items = await getOrganizations();
    setOrganizations(items);
    const saved = preferredId ?? window.sessionStorage.getItem(ORG_KEY);
    const selected = items.some((org) => org.id === saved) ? saved : items[0]?.id ?? null;
    if (selected) window.sessionStorage.setItem(ORG_KEY, selected);
    else window.sessionStorage.removeItem(ORG_KEY);
    setActiveOrganizationIdState(selected);
  }, []);

  useEffect(() => {
    if (state !== "authenticated") { setOrganizations([]); setActiveOrganizationIdState(null); return; }
    let active = true;
    void refreshOrganizations().catch(() => { if (active) setOrganizations([]); });
    return () => { active = false; };
  }, [state, refreshOrganizations]);

  useEffect(() => {
    if (!window.sessionStorage.getItem(TOKEN_KEY)) {
      setState("anonymous");
      return;
    }

    let active = true;
    void getCurrentUser()
      .then((currentUser) => {
        if (active) {
          setUser(currentUser);
          setState("authenticated");
        }
      })
      .catch(() => {
        if (active) {
          window.sessionStorage.removeItem(TOKEN_KEY);
          setUser(null);
          setState("anonymous");
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const acceptAuth = useCallback((result: AuthResponse) => {
    window.sessionStorage.setItem(TOKEN_KEY, result.access_token);
    setUser(result.user);
    setState("authenticated");
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      acceptAuth(await loginRequest(email, password));
    },
    [acceptAuth],
  );

  const register = useCallback(
    async (payload: RegisterPayload) => {
      acceptAuth(await registerRequest(payload));
    },
    [acceptAuth],
  );

  const logout = useCallback(() => {
    window.sessionStorage.removeItem(TOKEN_KEY);
    window.sessionStorage.removeItem(ORG_KEY);
    setUser(null);
    setActiveOrganizationIdState(null);
    setState("anonymous");
  }, []);

  const value = useMemo(
    () => ({ user, state, login, register, logout, organizations, activeOrganizationId, setActiveOrganizationId, refreshOrganizations }),
    [user, state, login, register, logout, organizations, activeOrganizationId, setActiveOrganizationId, refreshOrganizations],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
