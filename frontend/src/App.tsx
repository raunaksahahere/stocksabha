import { useEffect, useState } from "react";
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { API_BASE, USE_MOCK } from "./api";
import { useApp } from "./context";
import { MockBadge } from "./components/bits";
import { CitationProvider } from "./components/Citations";
import Desk from "./pages/Desk";
import Company from "./pages/Company";
import Flagged from "./pages/Flagged";
import PortfolioPage from "./pages/Portfolio";
import Judge from "./pages/Judge";
import Method from "./pages/Method";

const NAV = [
  { to: "/", label: "Desk", hi: "डेस्क", end: true },
  { to: "/flagged", label: "Flagged", hi: "फ़्लैग" },
  { to: "/portfolio", label: "Portfolio", hi: "पोर्टफोलियो" },
  { to: "/method", label: "Method & trust", hi: "तरीका" },
];

function Header() {
  const { lang, setLang, theme, toggleTheme } = useApp();
  return (
    <header className="masthead">
      <div className="masthead-inner">
        <Link to="/" className="brand" aria-label="Signal in the Noise, home">
          <svg viewBox="0 0 40 24" width="34" height="20" aria-hidden="true">
            <path d="M1 13h7l3-8 4 15 4-19 4 13 3-4h12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            <circle cx="27" cy="12" r="2.6" className="brand-dot" />
          </svg>
          <span className="brand-name">
            Signal <em>in the</em> Noise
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
          <strong>SYNTHETIC DATASET.</strong> The backend is running on a synthetic development fixture, not the real competition data.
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
  const [open, setOpen] = useState(() => localStorage.getItem("sitn-first-visit") !== "1");
  const nav = useNavigate();
  if (!open) return null;
  const accept = (learn: boolean) => {
    localStorage.setItem("sitn-first-visit", "1");
    setOpen(false);
    if (learn) nav("/method");
  };
  return (
    <div className="modal-layer">
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="fv-title">
        <div className="kicker">Read this once</div>
        <h2 id="fv-title">Before you start</h2>
        <ul className="fv-list">
          <li>This is a learning tool. It is not SEBI-registered investment advice.</li>
          <li>Everything is paper trading with virtual money.</li>
          <li>Companies are anonymised (e.g. “Company A17”).</li>
          <li>Forecasts can be wrong; we show how often they have been.</li>
          <li>Don’t make real investment decisions from this.</li>
        </ul>
        <div className="modal-actions">
          <button className="btn btn-primary" autoFocus onClick={() => accept(false)}>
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
          Not SEBI-registered advice. Companies are anonymised dataset codes. Probabilities describe past patterns, not promises.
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
          <Routes>
            <Route path="/" element={<Desk />} />
            <Route path="/company/:id" element={<Company />} />
            <Route path="/flagged" element={<Flagged />} />
            <Route path="/portfolio" element={<PortfolioPage />} />
            <Route path="/judge" element={<Judge />} />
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
        </CitationProvider>
      </main>
      <Footer />
      <FirstVisitModal />
    </BrowserRouter>
  );
}
