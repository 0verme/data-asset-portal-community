import test from 'node:test';
import {runInNewContext} from 'node:vm';
import assert from 'node:assert/strict';
import {readFile,stat,readdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=fileURLToPath(new URL('../../',import.meta.url));
const read=p=>readFile(path.join(root,p),'utf8');
const json=async p=>JSON.parse(await read(p));
const registry=await json('scripts/website/routes.json');
const copies=await Promise.all(['zh-CN','en'].map(lang=>json(`website/locales/${lang}.v2.json`)));
function structure(value) {
 if(Array.isArray(value)) return value.map(structure);
 if(value&&typeof value==='object') return Object.fromEntries(Object.entries(value).sort().map(([k,v])=>[k,structure(v)]));
 return typeof value;
}
test('V2 translations have identical keys, component structure and task identities',()=>{
 assert.deepEqual(structure(copies[0]),structure(copies[1]));
 assert.deepEqual(copies[0].galleryTabs.map(t=>t.id),copies[1].galleryTabs.map(t=>t.id));
 assert.doesNotMatch(JSON.stringify(copies[1]),/[\u3400-\u9fff]/);
});
test('Published pages have no prototype paths, debug controls or unresolved locale tokens',async()=>{
 for(const config of Object.values(registry.locales)) for(const page of registry.pages) {
  const html=await read(`website/${config.prefix}${page.slug}index.html`);
  assert.doesNotMatch(html,/\/Users\/|\/home\/overme|:4173|hero-preview-switch|\/preview\/backgrounds|dap-v2-preview|\{\{[^}]+\}\}|Static documentation sample|Local design preview/);
  assert.equal((html.match(/<h1\b/g)||[]).length,1);
  assert.match(html,/name="description"/);assert.match(html,/rel="canonical"/);
  if(page.id==='home') {
   assert.match(html,/hero-background--a/);assert.doesNotMatch(html,/<video\b|\.mp4|data-video/);
   assert.equal((html.match(/role="tab"/g)||[]).length,3);
   assert.match(html,/id="tab-indicator"[^>]*aria-selected="true"/);
   const sources=[...html.matchAll(/class="screenshot-frame"><img src="([^\"]+)"/g)].map(m=>m[1]);
   assert.equal(new Set(sources).size,3);
  } else {
   assert.match(html,/class="docs-layout"/);assert.match(html,/id="docs-sidebar"/);assert.match(html,/id="mobile-toc"/);
  }
 }
});
test('Registry preloads match the image rendered in each locale',async()=>{
 for(const [locale,{prefix}] of Object.entries(registry.locales)) for(const page of registry.pages) {
  const route=prefix+page.slug;
  const html=await read(`website/${route}index.html`);
  const resolve=href=>new URL(href,`https://example.test/${route}`).pathname;
  const paths=[...html.matchAll(/rel="preload" as="image" href="([^"]+)"/g)].map(([,href])=>resolve(href));
  const preload=page.preload?.[locale];
  assert.deepEqual(paths,preload?[`/${preload}`]:[]);
  const priorityImages=[...html.matchAll(/<img\b[^>]*>/g)].map(([tag])=>tag)
   .filter(tag=>/\sfetchpriority="high"/.test(tag))
   .map(tag=>resolve(tag.match(/\ssrc="([^"]+)"/)[1]));
  assert.deepEqual(paths,priorityImages);
 }
});
test('Product archive facts remain consistent with the current public seed, without claiming current screenshots',async()=>{
 const metric=(await json('demo/datasets/indicators.json')).find(x=>x.code==='ORD00001');
 assert.equal(metric.caliberFormula,'SUM(gross_sales_amount)');assert.equal(metric.table,'DWS_TRADE_SALES_STAT_1D');
 const fields=(await json('demo/datasets/fields.json')).find(x=>x.table===metric.table).fields;
 assert.equal(fields.find(x=>x.id===180).name,'gross_sales_amount');assert.equal(fields.find(x=>x.id===179).name,'sales_amount');
 const mapping=(await json('demo/datasets/mappings.json')).find(x=>x.sourceTable==='PACKAGE_INFO');
 assert.equal(mapping.targetTable,'DWD_FULFILLMENT_PACKAGE');
 assert.equal(mapping.fields.find(x=>x.source==='PACKAGE_STATUS').target,'package_status');
 assert.equal(mapping.fields.find(x=>x.source==='PACKAGE_STATUS').rule,'状态字典转换');
 assert.match(copies[0].gallerySource,/v0\.2\.8.*2026-12-02/);
 assert.match(copies[1].gallerySource,/v1\.0\.1.*60520582/);
 for(const c of copies) {
  assert.match(c.catalogEvidence,/v0\.2\.8/);
  assert.match(c.ragCaption,/v0\.2\.7/);assert.match(c.docAI,/Hybrid/);
  assert.match(c.docAI,/AI 管理|AI management/);assert.match(c.docAI,/API Key/);
  assert.match(c.docAI,/Token/);assert.match(c.docAI,/加密|encrypt/);
  assert.doesNotMatch(c.docAI,/AI_LLM_API_KEY|RAG_SEARCH_SERVICE_TOKEN/);
  assert.match(c.galleryTabs[0].facts[0][1],/SUM\(gross_sales_amount\)/);
 }
});
test('Shipped media are page references or explicitly retained historical share URLs',async()=>{
 const files=await readdir(path.join(root,'website/assets/media'));
 const html=(await Promise.all(Object.values(registry.locales).flatMap(({prefix})=>registry.pages.map(({slug})=>read(`website/${prefix}${slug}index.html`))))).join('\n');
 const legacy=(await json('scripts/website/fixtures/seo-baseline.json')).legacyShareImages;
 for(const file of files) assert.ok(html.includes('/'+file)||legacy.includes('/assets/media/'+file),`Unused media: ${file}`);
 for(const c of copies) for(const task of c.galleryTabs) {
  assert.ok((await stat(path.join(root,'website/assets/media',task.image))).isFile());
  const png=await readFile(path.join(root,'website/assets/media',task.detail));
  assert.equal(png.subarray(1,4).toString(),'PNG');
 }
});
test('Every demo link carries the page locale without changing its destination or asset selectors',async()=>{
 // Public walkthrough contract, pinned independently of the link generator.
 const catalogDemoPaths = {
  warehouse: '/data-warehouse',
  search: '/?q=%E9%94%80%E5%94%AE%E9%A2%9D',
  metric: '/indicator-maintenance/ORD00001',
  field: '/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22&fieldId=180',
  package: '/data-warehouse/DWD_FULFILLMENT_PACKAGE?assetId=8&fieldId=69',
  mapping: '/field-mapping?sourceSystemId=7&sourceTable=PACKAGE_INFO&tablePk=7&tab=field',
  report: '/report-assets/RPT_RETAIL_DAILY',
  lineage: '/lineage',
 };
 const homeDemoPaths = {
  field: catalogDemoPaths.field,
  metric: '/indicator-maintenance/ORD00004',
  lineage: '/lineage?rootId=DWD_TRADE_ORDER&direction=downstream&depth=2',
 };
 const pathWithoutLocale = href => {
  const url=new URL(href.replaceAll('&amp;','&'));
  url.searchParams.delete('lang');
  return url.pathname+url.search;
 };
 for(const [locale,{prefix}] of Object.entries(registry.locales)) for(const {slug,id} of registry.pages) {
  const html=await read(`website/${prefix}${slug}index.html`);
  const hrefs=[...html.matchAll(/href="(https:\/\/data\.overme\.cn\/[^"\s]*)"/g)].map(([,href])=>new URL(href.replaceAll('&amp;','&')));
  const named=[...html.matchAll(/href="(https:\/\/data\.overme\.cn\/[^"\s]*)" data-demo="([^"]+)"/g)];
  const expected=id==='data-catalog'?catalogDemoPaths:id==='home'?homeDemoPaths:{};
  assert.equal(named.length,Object.keys(expected).length);
  assert.deepEqual(Object.fromEntries(named.map(([,href,key])=>[key,pathWithoutLocale(href)])),expected);
  const nav=html.match(/<a class="demo-nav" href="(https:\/\/data\.overme\.cn\/[^"\s]*)"/);
  assert.ok(nav);
  assert.equal(pathWithoutLocale(nav[1]),'/');
  for(const url of hrefs) {
   assert.deepEqual(url.searchParams.getAll('lang'),[locale==='en'?'en-US':'zh-CN']);
   url.searchParams.delete('lang');
  }
  assert.deepEqual(new Set(hrefs.map(url=>url.pathname+url.search)),new Set(['/',...Object.values(expected)]));
 }
});
test('Homepage examples connect each shortcut to its matching read-only demo and retail metadata',async()=>{
 const metrics=await json('demo/datasets/indicators.json');
 const average=metrics.find(m=>m.code==='ORD00004');
 assert.equal(average.field,'paid_amount');
 assert.match(average.caliber,/sales_amount.*ORD00003/);
 assert.equal(metrics.find(m=>m.code==='ORD00003').field,'order_count');
 const edges=await json('demo/datasets/lineage.json');
 for(const [source,target] of [['DWD_TRADE_ORDER','DWM_TRADE_ORDER_DETAIL_DI'],['DWM_TRADE_ORDER_DETAIL_DI','DWS_TRADE_SALES_STAT_1D']]) {
  assert.ok(edges.some(edge=>edge.source===source && edge.target===target));
 }
 const steps=[['ask-field','field'],['build-metric','metric'],['trace-lineage','lineage']];
 for(const c of copies) {
  const html=await read('website/'+registry.locales[c.lang].prefix+'index.html');
  const nav=html.match(/<nav class="step-links"[^>]*>(.*?)<\/nav>/s)[1];
  assert.deepEqual([...nav.matchAll(/href="#([^"]+)"/g)].map(m=>m[1]),steps.map(([id])=>id));
  for(const [id,key] of steps) {
   const article=html.split('id="'+id+'"')[1].split('</article>')[0];
   assert.ok(nav.includes(c.walkthrough[key].name));
   assert.ok(article.includes('data-demo="'+key+'"'));
   assert.match(article,/target="_blank" rel="noopener noreferrer"/);
   if(key==='field') assert.match(article,/>gross_sales_amount<.*>sales_amount</s);
   if(key==='metric') assert.ok(article.includes(c.walkthrough.metric.orders) && article.includes('÷'));
  }
 }
});
test('The retained catalog video pauses on collapse and never auto-resumes on expansion',async()=>{
 let toggle,pauseCalls=0;
 const video={paused:false,pause(){this.paused=true;pauseCalls++;}};
 const disclosure={open:true,querySelector:s=>s==='video'?video:null,addEventListener:(event,listener)=>{assert.equal(event,'toggle');toggle=listener;}};
 const document={querySelector:()=>null,querySelectorAll:s=>s==='details'?[disclosure]:[],addEventListener:()=>{}};
 runInNewContext(await read('website/app.js'),{document,window:{addEventListener:()=>{}},matchMedia:()=>({addEventListener:()=>{}})});
 toggle();assert.equal(pauseCalls,0);
 disclosure.open=false;toggle();assert.equal(video.paused,true);assert.equal(pauseCalls,1);
 disclosure.open=true;toggle();assert.equal(video.paused,true);assert.equal(pauseCalls,1);
});
test('Legacy documentation constrains grid tracks and keeps long code locally scrollable',async()=>{
 const css=await read('website/catalog.css');
 assert.match(css,/grid-template-columns:minmax\(0,1fr\)/);
 assert.match(css,/\.code-panel \{ min-width:0/);
 assert.match(css,/\.legacy-doc pre \{[^}]*overflow:auto/);
});
test('Hero is static, theme-aware and decorative; default UI contains no exploration variants',async()=>{
 const css=await read('website/hero-background.css');
 assert.match(css,/data-theme="dark"/);assert.match(css,/max-width: 767px/);assert.match(css,/prefers-reduced-motion/);
 assert.doesNotMatch(css,/hero-preview|hero-background--[bc]|@keyframes|backdrop-filter/);
 for(const size of ['desktop','mobile']) {
  const svg=await read(`scripts/website/hero-background/${size}.svg`);
  assert.match(svg,/aria-hidden="true" focusable="false"/);assert.doesNotMatch(svg,/<(?:script|image|filter|animate|foreignObject)\b/);
 }
 const js=await read('website/app.js');assert.doesNotMatch(js,/fetch\(|setInterval|data-video|Math\.random/);
 assert.match(js,/ArrowRight/);assert.match(js,/Home/);assert.match(js,/End/);
 assert.match(await read('website/styles.css'),/html:not\(\.js\) \.task-panel\[hidden\]/);
});
