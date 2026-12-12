import {readFile} from 'node:fs/promises';
import {documentationLinks} from './document-components.mjs';
import {demoLink, homeDemoPaths} from './demo-links.mjs';
const repo = 'https://github.com/0verme/data-asset-portal-community';
const source = `${repo}/blob/main/`;
const heroSVGs = await Promise.all(['desktop','mobile'].map(size=>readFile(new URL(`./hero-background/${size}.svg`,import.meta.url),'utf8')));
const heroBackground = `<div class="hero-background hero-background--a" aria-hidden="true">${heroSVGs.join('')}</div>`;
const esc = (s = '') => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lines = s => esc(s).replaceAll('\n', '<br>');
const icon = (name, size = 20) => {
  const paths = {
    ask: '<path d="M18 12v4a3 3 0 0 1-3 3H9l-5 3v-3a2 2 0 0 1-2-2V8a3 3 0 0 1 3-3h5M6 11h5m-5 4h3M17 1c0 4-2 6-6 6 4 0 6 2 6 6 0-4 2-6 6-6-4 0-6-2-6-6Z"/>',
    formula: '<path d="M3 20h1a4 4 0 0 0 4-3l3-11a4 4 0 0 1 4-3h1M5 10h9m0 3 7 7m0-7-7 7"/>',
    branch: '<rect x="2" y="9" width="6" height="6" rx="1.5"/><rect x="16" y="3" width="6" height="6" rx="1.5"/><rect x="16" y="15" width="6" height="6" rx="1.5"/><path d="M8 12h2c4 0 1-6 6-6m-6 6c4 0 1 6 6 6"/>',
    arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
    external: '<path d="M7 17 17 7M7 7h10v10"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    theme: '<path d="M20 14.1A8 8 0 0 1 9.9 4a8 8 0 1 0 10.2 10.1Z"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    catalog: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M4 10h16M10 10v10"/>',
    indicator: '<path d="M5 4v16h15M9 15l4-5 3 2 4-7"/>',
    mapping: '<rect x="3" y="4" width="6" height="6" rx="2"/><rect x="15" y="14" width="6" height="6" rx="2"/><path d="M6 10v7h9m0-10H9m6 0 3 3m-3-3 3-3"/>',
    shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
    git: '<path d="M8 4v12a4 4 0 0 0 8 0V8M8 8a8 8 0 0 0 8 8"/><circle cx="8" cy="4" r="2"/><circle cx="16" cy="6" r="2"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    book: '<path d="M12 5v15M3 4h5c2 0 4 1 4 3 0-2 2-3 4-3h5v15h-5c-2 0-4 1-4 2 0-1-2-2-4-2H3Z"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
    server: '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.01M7 17.5h.01M11 6.5h6M11 17.5h6"/>'
  };
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.arrow}</svg>`;
};
const idText = value => esc(value).replaceAll('.', '.<wbr>');
const a = (href, text, cls = '', ext = false) => `<a href="${esc(href)}" class="${cls}"${ext ? ' target="_blank" rel="noopener noreferrer"' : ''}>${esc(text)}${icon(ext ? 'external' : 'arrow', 17)}</a>`;
const table = (headers, rows, label, hint) => `<div class="table-wrap"><p class="table-hint" hidden>${esc(hint)}</p><div class="table-scroll" role="region" aria-label="${esc(label)}" tabindex="0"><table><thead><tr>${headers.map(x=>`<th scope="col">${esc(x)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map((x,i)=>i ? `<td>${esc(x)}</td>` : `<th scope="row">${esc(x)}</th>`).join('')}</tr>`).join('')}</tbody></table></div></div>`;
const evidence = (c, name, summary) => `<details class="evidence-note"><summary>${esc(c.evidence)}</summary><p>${esc(summary)} ${a(`/evidence/${name}.json`,c.rawEvidence,'text-link')}</p></details>`;
const sectionHead = (k,t,b) => `<div class="section-heading"><p class="eyebrow">${esc(k)}</p><h2>${lines(t)}</h2>${b ? `<p class="lede">${esc(b)}</p>` : ''}</div>`;

export function header(c, home, docs, isDocs, languageSwitcher = '') {
  return `<a class="skip" href="#main">${esc(c.skip)}</a><header class="site-header" id="top"><div class="header-inner"><a class="brand" href="${home}" aria-label="DAP · ${esc(c.brand)}"><img src="/assets/brand/logo-512.png" width="36" height="36" alt="DAP"><span><strong>${esc(c.brand)}</strong><small>${esc(c.brandSub)}</small></span><span class="wordmark">DAP</span></a><nav class="desktop-nav" aria-label="${esc(c.menu)}">${[`${home}#product`,`${home}#rag`,`${home}#deployment`,docs].map((h,i)=>`<a href="${h}"${isDocs && i===3?' aria-current="page"':''}>${esc(c.nav[i])}</a>`).join('')}</nav><div class="header-actions">${languageSwitcher}<a class="demo-nav" href="${esc(c.demoUrl)}">${esc(c.demoNav)}</a><button class="icon-button" data-theme aria-label="${esc(c.theme)}" title="${esc(c.theme)}">${icon('theme')}</button><a class="github-nav" href="${repo}" target="_blank" rel="noopener noreferrer">GitHub ${icon('external',16)}</a><button class="icon-button menu-trigger" data-toggle="mobile-nav" aria-expanded="false" aria-controls="mobile-nav" aria-label="${esc(c.menu)}">${icon('menu')}</button></div></div><nav id="mobile-nav" class="mobile-nav" aria-label="${esc(c.menu)}" hidden>${[`${home}#product`,`${home}#rag`,`${home}#deployment`,docs,repo].map((h,i)=>`<a href="${h}">${esc(c.nav[i] || 'GitHub')}${icon('arrow',16)}</a>`).join('')}</nav></header>`;
}
export function footer(c, home, docs) {
 return `<footer class="site-footer"><div class="container footer-grid"><div class="footer-brand"><a class="brand" href="${home}"><img src="/assets/brand/logo-512.png" width="32" height="32" alt="DAP"><strong>${esc(c.brand)}</strong></a><p>${esc(c.footerLine)}</p><span class="mono">Data Asset Portal</span></div><div><h3>${c.footerGroups[0]}</h3><a href="${home}#product">${c.nav[0]}</a><a href="${home}#rag">${c.nav[1]}</a><a href="${c.demoUrl}" target="_blank" rel="noopener noreferrer">${c.demo} ↗</a></div><div><h3>${c.footerGroups[1]}</h3><a href="${docs}">${c.docsTitle}</a><a href="${docs}#deployment">${c.docNavItems[2]}</a><a href="${docs}#references">${c.docNavItems[3]}</a><a href="${home}data-catalog/">${esc(c.catalogGuide)}</a><a href="${home}metadata-ingestion/">${esc(c.ingestionGuide)}</a></div><div><h3>${c.footerGroups[2]}</h3><a href="${repo}" target="_blank" rel="noopener noreferrer">GitHub ↗</a><a href="${repo}/releases" target="_blank" rel="noopener noreferrer">${c.communityLinks[2]} ↗</a><a href="${source}LICENSE" target="_blank" rel="noopener noreferrer">Apache-2.0 ↗</a></div></div><div class="container footer-bottom"><span>${esc(c.footerNote)}</span><span>${esc(c.buildNotice)}</span></div></footer>`;
}
function gallery(c) {
 const tabs = c.galleryTabs.map((x,i)=>`<button role="tab" id="tab-${x.id}" aria-controls="panel-${x.id}" aria-selected="${i===0}" tabindex="${i===0?'0':'-1'}"><span class="tab-number">0${i+1}</span><span>${esc(x.tab)}</span></button>`).join('');
 const panels = c.galleryTabs.map((x,i)=>`<div class="task-panel" role="tabpanel" id="panel-${x.id}" aria-labelledby="tab-${x.id}" tabindex="0"${i?' hidden':''}>
   <div class="task-story"><p class="eyebrow">${esc(x.tab)}</p><h3>${esc(x.title)}</h3><p>${esc(x.body)}</p><dl>${x.facts.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${idText(v)}</dd></div>`).join('')}</dl><p class="task-note">${icon('shield',16)}${esc(x.note)}</p></div>
   <figure class="task-visual"><div class="screenshot-frame"><img src="/assets/media/${x.detail}" alt="${esc(x.alt)}" width="${x.dimensions[0]}" height="${x.dimensions[1]}" ${i?'loading="lazy"':'fetchpriority="high"'}></div>
     <figcaption><span>${esc(c.galleryDetail)}<br>${esc(x.source ?? c.gallerySource)}</span><div class="screenshot-actions"><button class="text-link" data-image="/assets/media/${x.image}" data-alt="${esc(x.alt)}" aria-label="${esc(c.viewFull)} — ${esc(x.tab)}">${esc(c.viewFull)}${icon('external',14)}</button>${evidence(c,'catalog',c.catalogEvidence)}</div></figcaption>
   </figure>
 </div>`).join('');
 return `<div class="product-showcase"><div class="task-tabs" role="tablist" aria-label="${esc(c.galleryLabel)}">${tabs}</div><div class="workbench"><div class="workbench-bar"><span class="window-dots" aria-hidden="true"><i></i><i></i><i></i></span><span>DAP / ${esc(c.galleryLabel)}</span><span class="archive-dot">${esc(c.galleryBadge)}</span></div>${panels}</div></div>`;
}

const steps = [
  {key: 'field', id: 'ask-field', symbol: 'ask'},
  {key: 'metric', id: 'build-metric', symbol: 'formula'},
  {key: 'lineage', id: 'trace-lineage', symbol: 'branch'},
];

function stepLinks(copy) {
  const links = steps.map(({key, id, symbol}) =>
    `<a href="#${id}">${icon(symbol, 21)}${esc(copy[key].name)}</a>`);
  return `<nav class="step-links" aria-label="${esc(copy.label)}">${links.join(icon('arrow', 19))}</nav>`;
}

// A simplified two-hop branch of the demo graph. All links work without JavaScript.
function orderBranch() {
  const node = (x, y) => `<g transform="translate(${x} ${y})">
    <rect width="45" height="30" rx="5" fill="var(--card)" stroke="currentColor"/>
    <path d="M7 8h12m4 0h9" stroke-width="2.5"/>
    <path d="M7 15h30M7 21h23" opacity=".48" stroke-width="1.5"/>
  </g>`;
  return `<svg class="order-branch" viewBox="0 0 260 84" aria-hidden="true" focusable="false" stroke="currentColor" fill="none" stroke-linecap="round">
    <path d="M46 42H98M143 42C178 42 180 66 214 66" opacity=".48" stroke-width="1.5"/>
    <path d="M143 42C178 42 180 18 214 18" stroke-width="1.5"/>
    ${node(1,27)}${node(98,27)}${node(214,3)}${node(214,51)}
    <g class="route-bird" fill="currentColor" stroke="none">
      <path d="M-5 0Q-7-9 4-15L2-1" opacity=".45"/>
      <path d="M-6 0L-23-4L-15 2L-22 8L-5 4Q6 9 12 0L16-1L12-3Q9-9 3-4Z"/>
      <path class="route-wing" d="M-5 3Q-17-5-14-20L1-4L3 0Z"/>
      <circle cx="9" cy="-3" r="1" fill="var(--card)"/>
      <circle cx="18" cy="-1" r="3" fill="#edab46" stroke="var(--card)" stroke-width="1.5"/>
    </g>
  </svg>`;
}

function walkthrough(c, docs) {
  const {field, metric, label, note, more} = c.walkthrough;
  const examples = {
    field: `<dl class="order-fields">
      <div><dt>${esc(field.gross)}</dt><dd>gross_sales_amount</dd></div>
      <div><dt>${esc(field.net)}</dt><dd>sales_amount</dd></div>
    </dl>`,
    metric: `<div class="order-formula"><strong>${esc(metric.average)}</strong> = <span>${esc(metric.net)}<span class="sr-only"> ÷ </span><span class="denominator">${esc(metric.orders)}</span></span></div>`,
    lineage: orderBranch(),
  };
  return `<section class="walkthrough container" aria-label="${esc(label)}">
    <div class="order-steps">${steps.map(({key, id}) => {
      const step = c.walkthrough[key];
      return `<article class="order-step" id="${id}" tabindex="-1" aria-labelledby="${id}-title">
        <h2 id="${id}-title">${esc(step.title)}</h2>
        <div class="order-example">${examples[key]}</div>
        <p>${esc(step.body)}</p>
        <a href="${esc(demoLink(c.lang, homeDemoPaths[key]))}" data-demo="${key}" class="text-link" target="_blank" rel="noopener noreferrer">${esc(step.link)}${icon('external', 16)}</a>
      </article>`;
    }).join('')}</div>
    <p class="order-note">${esc(note)} <a href="${docs}#ai">${esc(more)}${icon('arrow', 15)}</a></p>
  </section>`;
}

export function homePage(c, home, docs) {
 const arch=c.architecture;
 return `<main id="main"><section class="hero">${heroBackground}<div class="container hero-content"><a class="release-pill" href="${repo}" target="_blank" rel="noopener noreferrer"><span class="status-dot"></span>${esc(c.eyebrow)}${icon('external',14)}</a><h1>${esc(c.hero[0])}<br><span>${esc(c.hero[1])}</span></h1>${stepLinks(c.walkthrough)}<p class="hero-description">${lines(c.heroBody)}</p><div class="cta-row">${a(c.demoUrl,c.demo,'button primary',true)}${a(docs,c.guide,'button secondary')}</div><p class="hero-foot">${icon('shield',15)}${esc(c.heroFoot)}</p></div></section>
 ${walkthrough(c, docs)}
 <section id="product" class="product-section container">${sectionHead(c.productKicker,c.productTitle,c.productBody)}${gallery(c)}</section>
 <section id="assets" class="section rail"><div class="container">${sectionHead(c.assetsKicker,c.assetsTitle,c.assetsBody)}<div class="asset-cards">${c.assetCards.map(([title,body,ico],i)=>`<article class="asset-card"><div class="card-icon">${icon(ico,24)}</div><span class="card-index">0${i+1}</span><h3>${esc(title)}</h3><p>${esc(body)}</p>${a(`${docs}#${i===0?'find':'verify'}`,c.assetLink,'text-link')}</article>`).join('')}</div></div></section>
 <section id="rag" class="section"><div class="container"><div class="split-head">${sectionHead(c.ragKicker,c.ragTitle,c.ragBody)}<span class="badge">${esc(c.optional)}</span></div><div class="rag-layout"><div class="rag-flow"><h3>${esc(c.ragFlowTitle)}</h3>${c.ragFlow.map(([n,t,b])=>`<div class="flow-step"><span>${n}</span><div><h4>${esc(t)}</h4><p>${esc(b)}</p></div></div>`).join('')}${a(`${docs}#ai`,c.ragLink,'text-link')}</div><figure class="rag-evidence"><p class="eyebrow">${esc(c.ragArchive)}</p><blockquote>${esc(c.ragQuestion)}</blockquote><button class="image-open" data-image="/assets/media/ask-field.webp" data-alt="${esc(c.ragAlt)}" aria-label="${esc(c.viewFull)} — AI"><img src="/assets/media/ask-field-detail.png" width="720" height="338" alt="${esc(c.ragAlt)}" loading="lazy"><span class="expand-label">${icon('external',14)} ${esc(c.viewFull)}</span></button><p class="citation-summary">${icon('check',16)}${esc(c.ragAnswer)}</p><figcaption>${esc(c.ragCaption)}${evidence(c,'ask-field',c.askEvidence)}</figcaption></figure></div><h3 class="table-title">${esc(c.capTableTitle)}</h3>${table(c.capHeaders,c.capRows,c.capTableTitle,c.tableHint)}</div></section>
 <section id="governance" class="section rail"><div class="container">${sectionHead(c.trustKicker,c.trustTitle,c.trustBody)}<div class="trust-layout"><figure class="lineage-figure"><button class="image-open" data-image="/assets/media/${c.lineageImage}" data-alt="${esc(c.lineageAlt)}" aria-label="${esc(c.viewFull)} — ${esc(c.trustTitle.replace('\n',' '))}"><img src="/assets/media/${c.lineageImage}" alt="${esc(c.lineageAlt)}" width="${c.lineageSize[0]}" height="${c.lineageSize[1]}" loading="lazy"><span class="expand-label">${esc(c.viewFull)} ↗</span></button><figcaption>${esc(c.lineageCaption)}</figcaption></figure><div class="trust-list">${c.trustCards.map(([t,b],i)=>`<article><span class="trust-number">0${i+1}</span><div><h3>${esc(t)}</h3><p>${esc(b)}</p></div></article>`).join('')}</div></div></div></section>
 <section id="deployment" class="section"><div class="container">${sectionHead(c.deployKicker,c.deployTitle,c.deployBody)}<div class="architecture" aria-label="${esc(c.deployTitle.replace('\n',' '))}"><div class="arch-node">${icon('catalog',24)}<strong>${esc(arch[0])}</strong><small>${esc(arch[1])}</small></div><span class="arch-arrow" aria-hidden="true">→</span><div class="arch-node arch-core">${icon('shield',24)}<strong>${esc(arch[2])}</strong><small>${esc(arch[3])}</small></div><span class="arch-arrow" aria-hidden="true">→</span><div class="arch-outputs"><div class="arch-node">${icon('server',23)}<strong>${esc(arch[4])}</strong><small>${esc(arch[5])}</small></div><div class="arch-node arch-optional"><strong>${esc(arch[6])}</strong><small>${esc(arch[7])}</small></div></div></div><div class="deploy-cards">${c.deployCards.map(([k,t,b],i)=>`<article><p class="eyebrow">${esc(k)}</p><h3>${esc(t)}</h3><p>${esc(b)}</p>${a(i===0?c.demoUrl:i===1?`${docs}#deployment`:`${source}DEPLOYMENT.md`,i===0?c.demo:c.deployLink,'text-link',i!==1)}</article>`).join('')}</div></div></section>
 <section id="community" class="community-section"><div class="container community-inner"><div>${sectionHead(c.communityKicker,c.communityTitle,c.communityBody)}</div><div class="community-links">${[repo,`${source}CONTRIBUTING.md`,`${repo}/releases`].map((h,i)=>a(h,c.communityLinks[i],i===0?'button primary':'community-link',true)).join('')}<span class="mono">Apache-2.0 / ${esc(c.releaseTag)}</span></div></div></section></main>`;
}
const sectionIds=['before','find','verify','ai','deployment','references'];
export function docsPage(c,home,docs) {
 const toc = `<nav aria-label="${esc(c.toc)}">${sectionIds.map((id,i)=>`<a href="#${id}" data-toc="${id}">${esc(c.docSections[i])}</a>`).join('')}</nav>`;
 const side = `${documentationLinks(c,home,docs,'docs')}<div class="sidebar-rule"></div><p class="eyebrow">${esc(c.docGroup)}</p>${['before','ai','deployment','references'].map((id,i)=>`<a href="#${id}"${i===0?' class="selected"':''}>${i===0?icon('book',17):icon('arrow',15)}${esc(c.docNavItems[i])}</a>`).join('')}<div class="sidebar-rule"></div><p class="eyebrow">DAP / OPEN SOURCE</p>${a(c.demoUrl,c.demo,'sidebar-link',true)}${a(repo,'GitHub','sidebar-link',true)}<p class="sidebar-note">${esc(c.buildNotice)}</p>`;
 const h=(i)=>`<h2 id="${sectionIds[i]}"><a href="#${sectionIds[i]}" class="heading-anchor">${esc(c.docSections[i])}<span aria-hidden="true">#</span></a></h2>`;
 return `<div class="docs-mobile-tools"><button data-toggle="docs-sidebar" aria-expanded="false" aria-controls="docs-sidebar">${icon('book',17)}${esc(c.docsNav)}${icon('chevron',15)}</button><button data-toggle="mobile-toc" aria-expanded="false" aria-controls="mobile-toc">${esc(c.toc)}${icon('chevron',15)}</button></div><div id="mobile-toc" class="mobile-toc" hidden>${toc}</div><div class="docs-layout"><aside id="docs-sidebar" class="docs-sidebar" aria-label="${esc(c.docsNav)}">${side}</aside><main id="main" class="docs-main"><article><div class="breadcrumb"><a href="${home}">DAP</a><span>/</span>${esc(c.docsLabel)}<span>/</span>${esc(c.docGroup)}</div><p class="doc-meta mono">${esc(c.docMeta)}</p><h1>${esc(c.docsTitle)}</h1><p class="doc-description">${esc(c.docsDescription)}</p><div class="doc-actions">${a(`${source}docs/modules.md`,c.docRefLinks[0],'text-link',true)}<a class="text-link" href="#references">${icon('book',16)}${esc(c.docNavItems[3])}</a></div><div class="doc-divider"></div><p>${esc(c.docLead)}</p>${h(0)}<p>${esc(c.docBefore)}</p><aside class="callout">${icon('shield',22)}<p>${esc(c.docCallout)}</p></aside>${h(1)}<ol class="doc-steps">${c.docFind.map(s=>`<li>${esc(s)}</li>`).join('')}</ol><figure class="doc-figure"><button class="image-open" data-image="/assets/media/${c.galleryTabs[1].image}" data-alt="${esc(c.galleryTabs[1].alt)}" aria-label="${esc(c.viewFull)}"><img src="/assets/media/${c.galleryTabs[1].image}" width="${c.galleryTabs[1].originalSize[0]}" height="${c.galleryTabs[1].originalSize[1]}" loading="lazy" alt="${esc(c.galleryTabs[1].alt)}"></button><figcaption>${esc(c.gallerySource)}</figcaption></figure><p class="expected">${esc(c.docExpected)}</p>${h(2)}<p>${esc(c.docVerify)}</p>${table(c.docTableHeaders,c.docTableRows,c.docSections[2],c.tableHint)}<p class="caption">${esc(c.docArchive)}</p>${h(3)}<p>${esc(c.docAI)}</p>${table(c.capHeaders,c.capRows,c.capTableTitle,c.tableHint)}<aside class="callout"><span>${icon('shield',22)}</span><p>${esc(c.docAIWarn)}</p></aside>${h(4)}<p>${esc(c.docDeploy)}</p><div class="code-block"><div><span>shell · Community Demo</span><button data-copy="demo-command">${icon('copy',15)}<span>${esc(c.copy)}</span></button></div><pre><code id="demo-command">git clone https://github.com/0verme/data-asset-portal-community.git
cd data-asset-portal-community
./scripts/demo.sh</code></pre></div><p>${esc(c.docDeployAfter)}</p>${a(`${source}DEPLOYMENT.md`,c.deployLink,'text-link',true)}${h(5)}<p>${esc(c.docRefs)}</p><ul class="reference-list">${['modules.md','configuration.md','community-demo.md','ai-ask-mvp.md','ai-indicator-development.md','screenshots.md'].map((f,i)=>`<li>${a(`${source}docs/${f}`,c.docRefLinks[i],'text-link',true)}</li>`).join('')}<li>${esc(c.catalogEvidence)} ${a('/evidence/catalog.json',c.rawEvidence,'text-link')}</li><li>${esc(c.askEvidence)} ${a('/evidence/ask-field.json',c.rawEvidence,'text-link')}</li></ul><div class="doc-bottom">${a(home,c.backHome,'button secondary')}<span class="mono">${esc(c.releaseTag)}</span></div></article></main><aside class="docs-toc"><p>${esc(c.toc)}</p>${toc}<div class="toc-note"><span class="status-dot"></span>${esc(c.buildNotice)}</div></aside></div>`;
}
