const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

export function documentationLinks(c, home, docs, active) {
  return `<p class="eyebrow">${esc(c.docsLabel)}</p>${[['docs',docs,c.docsTitle],['data-catalog',`${home}data-catalog/`,c.catalogGuide],['metadata-ingestion',`${home}metadata-ingestion/`,c.ingestionGuide]].map(([id,url,label])=>`<a href="${url}"${id===active?' class="selected" aria-current="page"':''}>${esc(label)}</a>`).join('')}`;
}

export function documentationFrame(c, home, docs, body, active) {
  const content=body.replace(/^\s*<main\b[^>]*>/,'').replace(/<\/main>\s*$/,'');
  const headings=[...content.matchAll(/<h2\b[^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/h2>/g)];
  const toc=`<nav aria-label="${esc(c.toc)}">${headings.map(([,id,label])=>`<a href="#${id}" data-toc="${id}">${label}</a>`).join('')}</nav>`;
  return `<div class="docs-mobile-tools"><button data-toggle="docs-sidebar" aria-expanded="false" aria-controls="docs-sidebar">${esc(c.docsNav)} ▾</button><button data-toggle="mobile-toc" aria-expanded="false" aria-controls="mobile-toc">${esc(c.toc)} ▾</button></div><div id="mobile-toc" class="mobile-toc" hidden>${toc}</div><div class="docs-layout"><aside id="docs-sidebar" class="docs-sidebar" aria-label="${esc(c.docsNav)}">${documentationLinks(c,home,docs,active)}<div class="sidebar-rule"></div><p class="sidebar-note">${esc(c.buildNotice)}</p></aside><main id="main" class="docs-main"><article class="legacy-doc">${content}</article></main><aside class="docs-toc"><p>${esc(c.toc)}</p>${toc}</aside></div>`;
}

export function uiExtras(c) {
 return `<dialog id="image-dialog" aria-label="${esc(c.viewFull)}"><div class="dialog-bar"><span>${esc(c.viewFull)}</span><button class="icon-button" data-close-image aria-label="${esc(c.close)}"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button></div><div class="dialog-scroll" role="region" aria-label="${esc(c.viewFull)}" tabindex="0"><img alt="${esc(c.viewFull)}"></div></dialog><div id="status-message" class="sr-only" role="status" aria-live="polite"></div><noscript><p class="noscript">${esc(c.noScript)}</p></noscript>`;
}

// Keep published fragment URLs useful without adding visual sections or changing layout.
const aliases = {
  product: ['cases','cases-title'],
  assets: ['features','features-title','api-title'],
  rag: ['ask','ask-title','evidence-title'],
  governance: ['readiness','readiness-title','ready-table','ready-root','ready-lineage','ready-mapping','ready-metric','ready-code','ready-report','ready-apiAsset','ready-push','ready-system','ready-field','philosophy','philosophy-title','current-title','current','boundaries','boundary-title'],
  deployment: ['onboarding','onboarding-title','contract-sample','deployment-title','demo-run-title'],
  community: ['opensource','opensource-title','faq','faq-title'],
};
export function preserveHomeAnchors(html) {
 for(const [section,ids] of Object.entries(aliases)) html=html.replace(new RegExp(`(<section id="${section}"[^>]*>)`),`$1${ids.map(id=>`<span id="${id}" class="legacy-anchor" aria-hidden="true"></span>`).join('')}`);
 return html.replace('<h1>','<h1 id="hero-title">');
}
