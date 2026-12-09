import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { API_BASE, USE_MOCK } from "./api";
import { useApp } from "./context";
import { Loading, MockBadge } from "./components/bits";
import { CitationProvider } from "./components/Citations";
import Desk from "./pages/Desk";

// The landing page ships in the main bundle; every other page is fetched on first visit.
const Company = lazy(() => import("./pages/Company"));
const Flagged = lazy(() => import("./pages/Flagged"));
const PortfolioPage = lazy(() => import("./pages/Portfolio"));
const Judge = lazy(() => import("./pages/Judge"));
const Method = lazy(() => import("./pages/Method"));
const SabhaPage = lazy(() => import("./pages/Sabha"));

const NAV = [
  { to: "/", label: "Desk", hi: "डेस्क", end: true },
  { to: "/sabha", label: "Sabha", hi: "सभा" },
  { to: "/flagged", label: "Flagged", hi: "फ़्लैग" },
  { to: "/portfolio", label: "Portfolio", hi: "पोर्टफोलियो" },
  { to: "/method", label: "Method & trust", hi: "तरीका" },
];

function Header() {
  const { lang, setLang, theme, toggleTheme } = useApp();
  return (
    <header className="masthead">
      <div className="masthead-inner">
        <Link to="/" className="brand" aria-label="StockSabha, home">
          <svg viewBox="0 0 32 32" width="28" height="28" aria-hidden="true" className="brand-mark">
            <polygon points="16,3 28,10 16,17 4,10" fill="#c6f135" />
            <polygon points="4,10 16,17 16,29 4,22" fill="#0a0e0c" />
            <polygon points="28,10 16,17 16,29 28,22" fill="#2b332e" />
            <rect x="8" y="19" width="2.4" height="2.4" fill="#c6f135" transform="skewY(30) translate(0,-11)" />
            <rect x="11.2" y="19" width="2.4" height="2.4" fill="#c6f135" transform="skewY(30) translate(0,-11)" />
          </svg>
          <span className="brand-name">
            Stock<b>Sabha</b>
          </span>
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {lang === "hi" ? n.hi : n.label}
            </NavLink>
          ))}
          <NavLink to="/judge" className={({ isActive }) => `nav-judge ${isActive ? "active" : ""}`}>
            Judge console <span className="live">LIVE</span>
          </NavLink>
        </nav>
        <div className="masthead-tools">
          {USE_MOCK && <MockBadge />}
          <div className="seg seg-sm" role="group" aria-label="Language">
            <button className={lang === "en" ? "on" : ""} aria-pressed={lang === "en"} onClick={() => setLang("en")}>
              EN
            </button>
            <button className={lang === "hi" ? "on" : ""} aria-pressed={lang === "hi"} onClick={() => setLang("hi")} lang="hi">
              हिं
            </button>
          </div>
          <button className="icon-btn" onClick={toggleTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>
            {theme === "light" ? "☾" : "☀"}
          </button>
        </div>
      </div>
    </header>
  );
}

function BackendBanner() {
  const { backend, attempt, maxAttempts, retryBackend, meta } = useApp();
  return (
    <>
      {USE_MOCK && (
        <div className="banner banner-mock" role="status">
          <strong>MOCK DATA.</strong> Development mode (VITE_USE_MOCK=true). Every number on screen is fabricated locally for UI testing.
        </div>
      )}
      {meta?.synthetic && (
        <div className="banner banner-synthetic" role="status">
          <strong>SYNTHETIC DATASET.</strong> The backend is running on a synthetic development fixture, not real market data.
        </div>
      )}
      {(backend === "checking" || backend === "waking") && (
        <div className="banner banner-wake" role="status" aria-live="polite">
          <span className="spinner" aria-hidden="true" />
          {backend === "checking" ? (
            "Connecting to the research desk…"
          ) : (
            <>
              Warming up the desk (free server waking from sleep, usually ~30–60 s). Attempt {attempt} of {maxAttempts}.
            </>
          )}
        </div>
      )}
      {backend === "down" && (
        <div className="banner banner-down" role="alert">
          <span>
            <strong>Research desk unreachable.</strong> Could not reach <span className="mono">{API_BASE}</span>. Nothing is shown rather than
            made-up numbers.
          </span>
          <button className="btn btn-sm" onClick={retryBackend}>
            Retry
          </button>
        </div>
      )}
    </>
  );
}

function FirstVisitModal() {
  const [open, setOpen] = useState(() => localStorage.getItem("stocksabha-first-visit") !== "1");
  const nav = useNavigate();
  const primary = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (open) primary.current?.focus(); // move focus into the dialog without the autoFocus attribute
  }, [open]);
  if (!open) return null;
  const accept = (learn: boolean) => {
    localStorage.setItem("stocksabha-first-visit", "1");
    setOpen(false);
    if (learn) nav("/method");
  };
  return (
    <div className="modal-layer">
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="fv-title">
        <div className="kicker mono-label">Read this once</div>
        <h2 id="fv-title">Before you start</h2>
        <ul className="fv-list">
          <li>This is a learning tool. It is not SEBI-registered investment advice.</li>
          <li>Everything is paper trading with virtual money.</li>
          <li>A council of nine AI advisors debates each stock; every claim links to its source.</li>
          <li>Forecasts can be wrong; we show how often they have been.</li>
          <li>Don’t make real investment decisions from this.</li>
        </ul>
        <div className="modal-actions">
          <button ref={primary} className="btn btn-primary" onClick={() => accept(false)}>
            I understand
          </button>
          <button className="btn btn-ghost" onClick={() => accept(true)}>
            Learn how it works
          </button>
        </div>
      </div>
    </div>
  );
}

function Footer() {
  const [more, setMore] = useState(false);
  const { meta } = useApp();
  return (
    <footer className="footer" role="contentinfo">
      <div className="footer-inner">
        <span>
          <strong>Educational research, not investment advice. Paper trading only.</strong> No real money is used or recommended.
        </span>
        <button className="link-btn small" onClick={() => setMore((m) => !m)} aria-expanded={more}>
          {more ? "Less" : "Details"}
        </button>
      </div>
      {more && (
        <div className="footer-more small">
          Not SEBI-registered advice. Probabilities describe past patterns, not promises.
          {typeof meta?.raw?.data_source === "string" && <> Data: {meta.raw.data_source as string}.</>}
          {meta?.as_of && <> Data as of {meta.as_of}.</>} <Link to="/method">How this works</Link>
        </div>
      )}
    </footer>
  );
}

function ScrollTop() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
}

export default function App() {
  return (
    <BrowserRouter>
      <ScrollTop />
      <a className="skip" href="#main">
        Skip to content
      </a>
      <Header />
      <BackendBanner />
      <main id="main" className="main">
        <CitationProvider>
          <Suspense fallback={<Loading />}>
          <Routes>
            <Route path="/" element={<Desk />} />
            <Route path="/company/:id" element={<Company />} />
            <Route path="/flagged" element={<Flagged />} />
            <Route path="/portfolio" element={<PortfolioPage />} />
            <Route path="/judge" element={<Judge />} />
            <Route path="/sabha" element={<SabhaPage />} />
            <Route path="/sabha/:id" element={<SabhaPage />} />
            <Route path="/method" element={<Method />} />
            <Route
              path="*"
              element={
                <div className="state">
                  <h2>Page not found</h2>
                  <Link to="/">Back to the desk</Link>
                </div>
              }
            />
          </Routes>
          </Suspense>
        </CitationProvider>
      </main>
      <Footer />
      <FirstVisitModal />
    </BrowserRouter>
  );
}
