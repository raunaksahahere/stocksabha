import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getMeta, USE_MOCK, wakeServer } from "./api";
import type { Meta } from "./types";

export type Lang = "en" | "hi";
export type BackendStatus = "checking" | "waking" | "ready" | "down";

interface AppState {
  lang: Lang;
  setLang: (l: Lang) => void;
  theme: "light" | "dark";
  toggleTheme: () => void;
  backend: BackendStatus;
  attempt: number;
  maxAttempts: number;
  retryBackend: () => void;
  meta: Meta | null;
}

const Ctx = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => (localStorage.getItem("sitn-lang") === "hi" ? "hi" : "en"));
  const [theme, setTheme] = useState<"light" | "dark">(() => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"));
  const [backend, setBackend] = useState<BackendStatus>(USE_MOCK ? "ready" : "checking");
  const [attempt, setAttempt] = useState(0);
  const [maxAttempts, setMax] = useState(0);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [nonce, setNonce] = useState(0);

  const setLang = (l: Lang) => {
    setLangState(l);
    localStorage.setItem("sitn-lang", l);
  };
  const toggleTheme = () => {
    const t = theme === "light" ? "dark" : "light";
    setTheme(t);
    document.documentElement.dataset.theme = t;
    localStorage.setItem("sitn-theme", t);
  };

  useEffect(() => {
    document.documentElement.lang = lang === "hi" ? "hi-IN" : "en-IN";
  }, [lang]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!USE_MOCK) {
        setBackend("checking");
        const ok = await wakeServer((i, max) => {
          if (cancelled) return;
          setAttempt(i);
          setMax(max);
          if (i > 1) setBackend("waking");
        });
        if (cancelled) return;
        if (!ok) {
          setBackend("down");
          return;
        }
      }
      setBackend("ready");
      try {
        const m = await getMeta();
        if (!cancelled) setMeta(m);
      } catch {
        /* meta is optional for rendering */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [nonce]);

  const retryBackend = useCallback(() => setNonce((n) => n + 1), []);

  return (
    <Ctx.Provider value={{ lang, setLang, theme, toggleTheme, backend, attempt, maxAttempts, retryBackend, meta }}>
      {children}
    </Ctx.Provider>
  );
}

export function useApp(): AppState {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside provider");
  return c;
}

/** Fetch helper that waits for the backend to be awake. */
export function useResource<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const { backend } = useApp();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [n, setN] = useState(0);
  // The latest loader is read through a ref, so callers can pass an inline arrow without re-fetching on every render;
  // `deps` (serialised) decides when to fetch again.
  const loaderRef = useRef(loader);
  useEffect(() => {
    loaderRef.current = loader;
  });
  const depsKey = JSON.stringify(deps);
  useEffect(() => {
    if (backend !== "ready") return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    loaderRef
      .current()
      .then((d) => !cancelled && setData(d))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [backend, n, depsKey]);
  return { data, error, loading: loading || backend !== "ready", reload: () => setN((x) => x + 1) };
}
