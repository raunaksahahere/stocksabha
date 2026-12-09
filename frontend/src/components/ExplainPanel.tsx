import { useEffect, useRef, useState } from "react";
import { getExplain } from "../api";
import { useApp, type Lang } from "../context";

const END_LINE: Record<Lang, string> = {
  en: "This explains the research; it does not tell you what to do with your money.",
  hi: "यह सिर्फ़ रिसर्च को समझाता है; यह नहीं बताता कि आप अपने पैसे के साथ क्या करें।",
};
const SPOKEN_DISCLAIMER: Record<Lang, string> = {
  en: "Educational research, not investment advice. Paper trading only.",
  hi: "यह सिर्फ़ शैक्षणिक जानकारी है, निवेश की सलाह नहीं। यहाँ सिर्फ़ पेपर ट्रेडिंग होती है।",
};

/** Split for TTS: sentence enders incl. Devanagari danda; replace symbols TTS reads badly. */
export function speechChunks(text: string, lang: Lang): string[] {
  let t = text.replace(/\s+/g, " ").trim();
  if (lang === "hi") t = t.replace(/(\d+(?:\.\d+)?)\s*%/g, "$1 प्रतिशत");
  else t = t.replace(/(\d+(?:\.\d+)?)\s*%/g, "$1 percent");
  t = t.replace(/\[\d+\]/g, "").replace(/\//g, " ");
  return t
    .split(/(?<=[.!?।])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function pickVoice(lang: Lang): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis?.getVoices() ?? [];
  const want = lang === "hi" ? "hi" : "en";
  return (
    voices.find((v) => v.lang.toLowerCase() === (lang === "hi" ? "hi-in" : "en-in")) ??
    voices.find((v) => v.lang.toLowerCase().replace("_", "-").startsWith(want)) ??
    null
  );
}

export function ExplainPanel({ company }: { company: string }) {
  const app = useApp();
  const [lang, setLang] = useState<Lang>(app.lang);
  const [text, setText] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const spokeDisclaimer = useRef(false);
  const cache = useRef<Record<string, string>>({});

  useEffect(() => { setLang(app.lang); }, [app.lang]);

  useEffect(() => {
    const k = `${company}|${lang}`;
    stop();
    setVoiceNote(null);
    if (cache.current[k]) {
      setText(cache.current[k]);
      return;
    }
    let cancel = false;
    setLoading(true);
    setErr(null);
    getExplain(company, lang)
      .then((t) => {
        if (cancel) return;
        cache.current[k] = t;
        setText(t);
      })
      .catch((e: unknown) => !cancel && setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancel && setLoading(false));
    return () => {
      cancel = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [company, lang]);

  useEffect(() => () => stop(), []);

  function stop() {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setSpeaking(false);
  }

  function speak() {
    if (!("speechSynthesis" in window)) {
      setVoiceNote("Voice unavailable in this browser. The text above is the full explanation.");
      return;
    }
    if (speaking) return stop();
    const go = () => {
      const voice = pickVoice(lang);
      if (!voice) {
        setVoiceNote(
          lang === "hi"
            ? "इस डिवाइस पर हिंदी आवाज़ उपलब्ध नहीं है। ऊपर लिखा टेक्स्ट पढ़ें। (Hindi voice unavailable on this device.)"
            : "English (India) voice unavailable on this device. Please read the text above.",
        );
        return;
      }
      const parts = [...(spokeDisclaimer.current ? [] : [SPOKEN_DISCLAIMER[lang]]), ...speechChunks(text, lang)];
      spokeDisclaimer.current = true;
      window.speechSynthesis.cancel();
      parts.forEach((p, i) => {
        const u = new SpeechSynthesisUtterance(p);
        u.voice = voice;
        u.lang = lang === "hi" ? "hi-IN" : "en-IN";
        u.rate = lang === "hi" ? 0.92 : 0.98;
        if (i === parts.length - 1) u.onend = () => setSpeaking(false);
        u.onerror = () => setSpeaking(false);
        window.speechSynthesis.speak(u);
      });
      setSpeaking(true);
      setVoiceNote(null);
    };
    if (window.speechSynthesis.getVoices().length) go();
    else {
      // voices load asynchronously in Chrome
      const t = setTimeout(go, 700);
      window.speechSynthesis.onvoiceschanged = () => {
        clearTimeout(t);
        window.speechSynthesis.onvoiceschanged = null;
        go();
      };
    }
  }

  return (
    <section className={`card explain ${lang === "hi" ? "lang-hi" : ""}`} aria-labelledby="explain-h">
      <div className="card-head">
        <h2 id="explain-h">{lang === "hi" ? "आसान भाषा में समझें" : "Explain it to me"}</h2>
        <div className="seg" role="group" aria-label="Explanation language">
          <button className={lang === "en" ? "on" : ""} aria-pressed={lang === "en"} onClick={() => setLang("en")}>
            EN
          </button>
          <button className={lang === "hi" ? "on" : ""} aria-pressed={lang === "hi"} onClick={() => setLang("hi")} lang="hi">
            हिंदी
          </button>
        </div>
      </div>
      {loading && <div className="skeleton" style={{ height: 90 }} />}
      {err && <p className="t-bad small">Explanation unavailable: {err}</p>}
      {!loading && !err && text && (
        <>
          <div className="explain-text" lang={lang === "hi" ? "hi" : "en"}>
            {text.split(/\n{2,}/).map((para, i) => (
              <p key={i}>{para}</p>
            ))}
          </div>
          <div className="explain-actions">
            <button className="btn" onClick={speak} aria-pressed={speaking}>
              <span aria-hidden="true">{speaking ? "■" : "🔊"}</span> {speaking ? "Stop" : lang === "hi" ? "सुनें" : "Listen"}
            </button>
            {voiceNote && (
              <span className="small t-warn" role="status">
                {voiceNote}
              </span>
            )}
          </div>
        </>
      )}
      {!loading && !err && !text && <p className="muted small">No explanation returned.</p>}
      <p className="explain-end small">{END_LINE[lang]}</p>
    </section>
  );
}
