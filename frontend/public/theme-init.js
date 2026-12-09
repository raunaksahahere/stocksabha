// Applies the saved theme before first paint (a file, not inline, so the CSP can forbid inline scripts).
try {
  var t = localStorage.getItem("sitn-theme");
  if (t === "dark" || t === "light") document.documentElement.dataset.theme = t;
} catch (e) {
  /* storage blocked: keep the default theme */
}
