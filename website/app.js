// Preserve the catalog guide's historical recording behavior; home pages contain no video.
for (const disclosure of document.querySelectorAll('details')) {
  const video = disclosure.querySelector('video');
  if (video) disclosure.addEventListener('toggle', () => {
    if (!disclosure.open) video.pause();
  });
}
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const status = $('#status-message');
const themeButton = $('button[data-theme]');
function syncTheme() {
  themeButton?.setAttribute('aria-pressed', String(document.documentElement.dataset.theme === 'dark'));
}
syncTheme();
themeButton?.addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('dap-website-theme', next); } catch { /* Private mode. */ }
  syncTheme();
});
// Preserve a shared section anchor when switching language; never copy query strings.
const language = $('[data-language]');
function syncLanguage() { if (language) language.href = language.getAttribute('href').split('#')[0] + location.hash; }
if (!$('.error-page')) {
  syncLanguage();
  window.addEventListener('hashchange', syncLanguage);
}

const tableRegions = $$('.table-scroll');
if (tableRegions.length) {
  const updateTableHint = region => {
    const hint = region.previousElementSibling;
    const overflows = region.scrollWidth > region.clientWidth;
    hint.hidden = !overflows;
    if (overflows) region.setAttribute('aria-describedby', hint.id);
    else region.removeAttribute('aria-describedby');
  };
  const observer = new ResizeObserver(entries => entries.forEach(({ target }) => updateTableHint(target)));
  tableRegions.forEach((region, index) => {
    region.previousElementSibling.id = `table-scroll-hint-${index + 1}`;
    updateTableHint(region);
    observer.observe(region);
  });
}

const toggles = $$('[data-toggle]');
function setPanel(button, open) {
  const panel = document.getElementById(button.dataset.toggle);
  button.setAttribute('aria-expanded', String(open));
  if (panel.id === 'docs-sidebar') panel.classList.toggle('is-open', open);
  else panel.hidden = !open;
}
function closePanels(except, focus = false) {
  for (const b of toggles) {
    if (b !== except && b.getAttribute('aria-expanded') === 'true') {
      setPanel(b, false);
      if (focus) b.focus();
    }
  }
}
for (const button of toggles) {
  button.addEventListener('click', () => {
    const open = button.getAttribute('aria-expanded') !== 'true';
    closePanels(button);
    setPanel(button, open);
  });
  const panel = document.getElementById(button.dataset.toggle);
  panel?.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (link && button.getAttribute('aria-expanded') === 'true') {
      setPanel(button, false);
      if (link.hash && link.origin === location.origin && link.pathname === location.pathname) {
        const target = document.getElementById(decodeURIComponent(link.hash.slice(1)));
        target?.setAttribute('tabindex', '-1');
        target?.focus({ preventScroll: true });
      }
    }
  });
}
document.addEventListener('keydown', event => { if (event.key === 'Escape') closePanels(null, true); });
document.addEventListener('click', event => {
  if (!event.target.closest('[data-toggle],#mobile-nav,#mobile-toc,#docs-sidebar')) closePanels();
});
matchMedia('(min-width: 768px)').addEventListener('change', () => closePanels());

const tabs = $$('[role="tab"]');
function selectTab(tab, focus = false) {
  tabs.forEach(t => {
    const active = t === tab;
    t.setAttribute('aria-selected', String(active));
    t.tabIndex = active ? 0 : -1;
    const panel = document.getElementById(t.getAttribute('aria-controls'));
    const entering = active && panel.hidden;
    panel.hidden = !active;
    panel.classList.toggle('is-entering', entering);
  });
  if (focus) tab.focus();
}
tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => selectTab(tab));
  tab.addEventListener('keydown', event => {
    const targets = { ArrowRight: (index+1)%tabs.length, ArrowLeft: (index+tabs.length-1)%tabs.length, Home: 0, End: tabs.length-1 };
    if (event.key in targets) { event.preventDefault(); selectTab(tabs[targets[event.key]], true); }
  });
});

const dialog = $('#image-dialog');
let imageOpener;
$$('[data-image]').forEach(button => button.addEventListener('click', () => {
  imageOpener = button;
  const img = $('img', dialog);
  img.src = button.dataset.image;
  img.alt = button.dataset.alt;
  const viewport = $('.dialog-scroll', dialog);
  viewport.scrollTop = viewport.scrollLeft = 0;
  dialog.showModal();
}));
$('[data-close-image]')?.addEventListener('click', () => dialog.close());
dialog?.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
dialog?.addEventListener('close', () => imageOpener?.focus({ preventScroll: true }));

$$('[data-copy]').forEach(button => button.addEventListener('click', async () => {
  const text = document.getElementById(button.dataset.copy).textContent;
  try {
    await navigator.clipboard.writeText(text);
    $('span', button).textContent = document.body.dataset.copiedLabel;
    status.textContent = document.body.dataset.copiedLabel;
    setTimeout(() => { $('span', button).textContent = document.body.dataset.copyLabel; }, 2500);
  } catch {
    $('span', button).textContent = document.body.dataset.copyError;
    status.textContent = document.body.dataset.copyError;
  }
}));
// Track the last heading above the reading line; deterministic for long articles.
const headings = $$('.docs-main h2[id]');
if (headings.length) {
  let queued = false;
  const update = () => {
    const active = headings.filter(h => h.getBoundingClientRect().top < 190).at(-1) || headings[0];
    $$('[data-toc]').forEach(a => {
      const current = a.dataset.toc === active.id;
      a.classList.toggle('active', current);
      if (current) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current');
    });
    queued = false;
  };
  window.addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(update); } }, { passive: true });
  update();
}
