// Apply the website-only preference before styles paint; no product-app storage is touched.
document.documentElement.classList.add('js');
try {
  const saved = localStorage.getItem('dap-website-theme');
  document.documentElement.dataset.theme = saved === 'dark' ? 'dark' : 'light';
} catch { /* A deterministic light theme also works when storage is blocked. */ }
