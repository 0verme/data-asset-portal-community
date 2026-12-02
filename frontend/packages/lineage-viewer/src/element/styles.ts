// Resolve public properties on the surface that consumes them. A :host default
// would mask tokens inherited from an embedding application's theme container.
export const lineageViewerStyles = `:host { position:relative; display:block; width:100%; height:100%; min-width:0; min-height:0; overflow:hidden; }
.root { position:relative; width:100%; height:100%; min-width:0; min-height:0; }
svg,.state,.root,.touch-label {
  color-scheme:var(--lineage-color-scheme,light);
  --canvas:var(--lineage-background,light-dark(#f7f8f8,#171c20));
  --paper:var(--lineage-node-background,light-dark(#fff,#242b30));
  --line:var(--lineage-node-border,light-dark(#c8d0d3,#4a555c));
  --ink:var(--lineage-node-text,light-dark(#202b31,#ecf1f3));
  --secondary:var(--lineage-node-subtitle,light-dark(#53646d,#b4c1c8));
  --icon:var(--lineage-node-icon,var(--secondary));
  --rule:var(--lineage-field-border,light-dark(#e0e5e6,#39454c));
  --selected:var(--lineage-node-selected-border,light-dark(#156956,#80cdb7));
  --related:var(--lineage-edge-highlight-color,light-dark(#347f70,#80cdb7));
  --match:var(--lineage-node-search-border,light-dark(#a96610,#e7b55e));
  --wire:var(--lineage-edge-color,light-dark(#95a2aa,#82929c));
  --flow:var(--lineage-flow-color,light-dark(#cf772d,#ffc18a));
  --tint:var(--lineage-field-highlight-background,color-mix(in srgb,var(--related) 10%,var(--paper)));
  --font:var(--lineage-font-family,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif);
  --mono:var(--lineage-mono-font-family,ui-monospace,SFMono-Regular,Menlo,Consolas,monospace);
}
.root { background:var(--canvas); }
svg { position:absolute; inset:0; display:block; width:100%; height:100%; background-color:var(--canvas);
  background-image:var(--lineage-canvas-pattern,none); background-size:16px 16px;
  font-family:var(--font); text-align:start; cursor:grab; touch-action:none; }
svg[data-panning] { cursor:grabbing; }
.edge-hit-area { fill:none; stroke:transparent; stroke-width:12; pointer-events:stroke; cursor:pointer; }
.edge { fill:none; stroke:var(--wire); stroke-width:1.25; pointer-events:stroke; cursor:pointer; }
.column-edge { stroke-width:1.4; }
.arrow { fill:var(--lineage-arrow-color,var(--wire)); }
@supports (fill:context-stroke) { .arrow { fill:var(--lineage-arrow-color,context-stroke); } }
.edge-label { pointer-events:none; fill:var(--secondary); font:10.5px var(--mono); paint-order:stroke; stroke:var(--canvas); stroke-width:3px; stroke-linejoin:round; }
.edge[data-dimmed],.edge[data-search-dimmed],.edge-label[data-dimmed],.edge-label[data-search-dimmed] { opacity:var(--lineage-dimmed-opacity,.38); }
.edge[data-highlighted] { stroke:var(--related); stroke-width:1.8; opacity:1; }
.edge:hover,.edge[data-hovered],.edge[data-inspected] { stroke:var(--selected); stroke-width:2.4; opacity:1; }
.edge-label[data-highlighted],.edge-label[data-inspected] { fill:var(--selected); opacity:1; }
.edge[data-flowing] { stroke:var(--flow); stroke-width:2; stroke-dasharray:5 4; }
.edge[data-flight-pending] { stroke:color-mix(in srgb,var(--related) 58%,var(--canvas)); }
.edge[data-flowing="flight"] { stroke:color-mix(in srgb,var(--related) 55%,var(--flow)); stroke-dasharray:none; }
.flow-flier { fill:var(--lineage-flight-carrier,var(--ink)); }
.flight-belly { fill:var(--paper); }
.flight-bar { fill:none; stroke:var(--paper); stroke-width:1.3; stroke-linecap:round; }
.flight-wing.far { opacity:.48; }
.flight-packet,.flow-particle { fill:var(--lineage-particle-color,var(--flow)); stroke:var(--canvas); stroke-width:1; }
.flow-particles,.flow-particle { pointer-events:none; }
@media (prefers-reduced-motion: no-preference) {
  .flight-wing { transform-box:fill-box; transform-origin:50% 100%; animation:lineage-wingbeat 430ms cubic-bezier(.45,0,.3,1) 4; }
  .flight-wing.far { animation-delay:-30ms; }
}
@keyframes lineage-wingbeat {
  0%,100% { transform:scaleY(1); }
  55% { transform:scaleY(-.55) skewX(-8deg); }
}

.node { cursor:pointer; }
.node > .node-surface { fill:var(--paper); stroke:var(--line); rx:var(--lineage-node-radius,9px); filter:var(--lineage-node-shadow,drop-shadow(0 1px 1px rgb(16 26 31 / .07))); }
.node:hover > .node-surface { stroke:var(--secondary); }
.node[data-highlighted] > .node-surface { stroke:color-mix(in srgb,var(--related) 58%,var(--line)); }
.node[data-search-match] > .node-surface { stroke:var(--match); stroke-width:1.5; }
.node[data-selected] > .node-surface { stroke:var(--selected); stroke-width:2; filter:var(--lineage-node-shadow,drop-shadow(0 1px 1px var(--lineage-node-selected-shadow,transparent))); }
.node:is([data-dimmed],[data-search-dimmed]):not([data-highlighted],[data-selected],[data-search-match]) { opacity:var(--lineage-dimmed-opacity,.76); }
.node-heading { box-sizing:border-box; height:100%; min-width:0; padding:0 12px; display:flex; flex-direction:column; justify-content:center; color:var(--ink); }
.node-heading > div,.node-heading::before,.field-name,.field-data-type { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.node-heading[data-context]::before { content:attr(data-context); font:550 9.5px/16px var(--mono); letter-spacing:.045em; text-transform:uppercase; color:var(--secondary); padding-left:20px; }
.node-title { font:620 14px/20px var(--font); letter-spacing:-.018em; }
.node-subtitle { font:400 11.5px/16px var(--font); color:var(--secondary); }
.inline-icon .node-title { padding-left:21px; }
.node[data-node-status]:not([data-node-status="default"]) .node-heading[data-context]::before,.node[data-node-status]:not([data-node-status="default"]) .inline-icon .node-title { padding-right:18px; }
.asset-icon,.status-mark { fill:none; stroke:var(--icon); stroke-width:1.5; stroke-linecap:round; stroke-linejoin:round; pointer-events:none; }
.status-mark { stroke:var(--status-ink); stroke-width:1.9; }
.status-disc { fill:var(--status-paper); pointer-events:none; }
.node[data-node-status="success"] { --status-ink:var(--lineage-node-success-border,light-dark(#27764b,#99d8ad)); --status-paper:var(--lineage-node-success-background,light-dark(#e7f3eb,#31493c)); }
.node[data-node-status="warning"] { --status-ink:var(--lineage-node-warning-border,var(--match)); --status-paper:var(--lineage-node-warning-background,light-dark(#faf0db,#483f2e)); }
.node[data-node-status="error"] { --status-ink:var(--lineage-node-error-border,light-dark(#b34a3d,#ffa59b)); --status-paper:var(--lineage-node-error-background,light-dark(#fbece9,#513734)); }
.node[data-node-status="muted"] { --status-ink:var(--lineage-node-muted-border,var(--secondary)); --status-paper:var(--lineage-node-muted-background,light-dark(#edf0f1,#364047)); }

.field-separator { stroke:var(--rule); pointer-events:none; }
.field-columns { box-sizing:border-box; display:flex; align-items:center; gap:8px; height:calc(100% - 4px); margin:2px 4px; border-radius:4px; padding:0 8px; }
.field-name { flex:1 1 auto; min-width:0; font:400 12px/18px var(--font); color:var(--lineage-field-text,var(--ink)); }
.field-data-type { flex:0 0 auto; max-width:52%; font:400 10.5px/16px var(--mono); color:var(--lineage-field-type,var(--secondary)); text-align:right; }
.field-row:is([data-dimmed],[data-search-dimmed]) .field-name { color:var(--secondary); }
.field-row:hover .field-columns { background:color-mix(in srgb,var(--secondary) 7%,var(--paper)); }
.field-row[data-highlighted] .field-columns { background:var(--tint); }
.field-row[data-search-match] .field-columns { background:var(--lineage-field-search-background,color-mix(in srgb,var(--match) 13%,var(--paper))); }
.field-row[data-search-match] .field-name { text-decoration:underline var(--match); text-underline-offset:2px; }
.field-row[data-selected] .field-columns { background:var(--tint); box-shadow:inset 2px 0 var(--selected); }
.field-row[data-selected] .field-name { color:var(--selected); font-weight:650; }
.field-anchor { fill:var(--paper); stroke:var(--lineage-field-anchor,var(--wire)); stroke-width:1; }
.field-row:is([data-selected],[data-highlighted]) .field-anchor { stroke:var(--related); fill:var(--related); }
.state { position:absolute; inset:0; display:grid; place-content:center; gap:8px; padding:24px; text-align:center; color:var(--secondary); font-family:var(--font); }
.state[data-kind="invalid"] { color:var(--lineage-node-error-border,light-dark(#b34a3d,#ffa59b)); }
.state p { margin:0; }
.touch-label { position:absolute; bottom:6px; left:6px; right:6px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; background:var(--paper); color:var(--ink); font:12px/1.45 var(--font); white-space:pre-line; overflow-wrap:anywhere; pointer-events:none; }
`;
