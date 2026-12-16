// Apply the saved theme before first paint to avoid a flash. An external file, so the
// Content-Security-Policy can forbid inline scripts.
try {
  const t = localStorage.getItem('r2p-theme')
  if (t) document.documentElement.dataset.theme = t
} catch {}
