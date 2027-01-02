import { css } from "lit";

export const styles = css`
  :host {
    display: block;
    height: 100%;
    background: var(--primary-background-color);
    color: var(--primary-text-color);
    font-family: var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, sans-serif));
    --sm-radius: var(--ha-card-border-radius, 12px);
    --sm-gap: 16px;
    --sm-c1: var(--primary-color, #03a9f4);
    --sm-c2: #7e57c2;
    --sm-c3: #26a69a;
    --sm-c4: #ffa726;
    --sm-c5: #ec407a;
    --sm-c6: #8d6e63;
    --sm-c7: #78909c;
    --sm-free: var(--divider-color, rgba(127, 127, 127, 0.2));
    /* a light box behind buttons: lighter than the divider, so text keeps its contrast */
    --sm-box: color-mix(in srgb, var(--sm-free) 45%, transparent);
    /* the theme's primary colour is often below 4.5:1 as text on cards;
       mixed toward the text colour it passes in light and dark themes */
    --sm-accent-text: color-mix(in srgb, var(--primary-color, #03a9f4) 65%, var(--primary-text-color, #212121));
    /* white text on the fill: 72 % keeps 4.5:1 even for the light default #03a9f4 */
    --sm-accent-fill: color-mix(in srgb, var(--primary-color, #03a9f4) 72%, #000);
  }
  /* the components draw only their content: no box of their own, so an empty
     one adds no gap in a grid and the layout stays as it was without them */
  sm-dialog,
  sm-detail-sheet,
  sm-facets,
  sm-folder-explorer {
    display: contents;
  }
  header {
    position: sticky;
    top: 0;
    z-index: 4;
    background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, var(--text-primary-color, #fff));
    border-bottom: var(--app-header-border-bottom, none);
  }
  .toolbar {
    display: flex;
    align-items: center;
    height: var(--header-height, 56px);
    padding: 0 12px;
    gap: 8px;
  }
  .toolbar .title {
    flex: 1;
    font-size: 20px;
    font-weight: 400;
    margin-left: 4px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .icon-btn {
    background: none;
    border: none;
    color: inherit;
    width: 44px;
    height: 44px;
    border-radius: 50%;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .icon-btn:hover { background: rgba(127, 127, 127, 0.15); }
  .icon-btn[disabled] { opacity: 0.4; cursor: default; }
  nav.tabs {
    display: flex;
    gap: 4px;
    padding: 0 8px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  nav.tabs button {
    background: none;
    border: none;
    color: inherit;
    padding: 12px 16px;
    font: inherit;
    font-size: 14px;
    font-weight: 500;
    letter-spacing: 0.02em;
    border-bottom: 2px solid transparent;
    cursor: pointer;
    white-space: nowrap;
  }
  nav.tabs button[aria-current="page"] {
    border-bottom-color: currentColor;
  }
  /* more tabs beyond the edge: the row fades out there, so it is clearly scrollable */
  nav.tabs[data-more="right"] { mask-image: linear-gradient(to right, #000 calc(100% - 40px), transparent); }
  nav.tabs[data-more="left"] { mask-image: linear-gradient(to left, #000 calc(100% - 40px), transparent); }
  nav.tabs[data-more="both"] {
    mask-image: linear-gradient(to right, transparent, #000 40px, #000 calc(100% - 40px), transparent);
  }
  @media (max-width: 560px) {
    nav.tabs button { padding: 12px 12px; }
  }
  /* 2.0: the status line on every page, on the page's own surface */
  .statusline {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0 12px;
    padding: 0 12px;
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3));
    font-size: 13px;
  }
  .statusline .status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 36px;
    background: none;
    border: none;
    padding: 0;
    font: inherit;
    color: inherit;
    cursor: pointer;
  }
  .statusline span.status { cursor: default; }
  .statusline .status.bad { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); font-weight: 500; }
  .statusline .status.warn { color: var(--primary-text-color); font-weight: 500; }
  .statusline .status.muted { color: var(--secondary-text-color); }
  .statusline .status .btn { min-height: 28px; padding: 0 10px; }
  .statusline .dot.ok { background: var(--success-color, #43a047); }
  .statusline .dot.hidden { background: var(--secondary-text-color, #727272); }
  .statusline .dot.warning { background: var(--warning-color, #ffa600); }
  .statusline .dot.error { background: var(--error-color, #db4437); }
  .page-title { margin: 0 0 4px; font-size: 22px; font-weight: 400; }
  main {
    max-width: 1400px;
    margin: 0;
    padding: var(--sm-gap);
    /* the last button stays above the draft bar, however tall it wraps on a phone */
    padding-bottom: max(96px, calc(var(--sm-draftbar-h, 0px) + 40px));
    display: grid;
    gap: var(--sm-gap);
  }
  .card {
    background: var(--card-background-color, var(--ha-card-background, #fff));
    border-radius: var(--sm-radius);
    border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
    box-shadow: var(--ha-card-box-shadow, none);
    padding: 16px;
    min-width: 0;
  }
  .card h2 {
    margin: 0 0 12px;
    font-size: 16px;
    font-weight: 500;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .card h2 .spacer, .graf-bar .spacer { flex: 1; }
  .muted { color: var(--secondary-text-color); }
  .small { font-size: 12px; }
  .hero {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 20px;
    align-items: center;
  }
  @media (max-width: 560px) {
    .hero { grid-template-columns: 1fr; }
  }
  .hero .big {
    display: block;
    font-size: 40px;
    font-weight: 300;
    line-height: 1.1;
  }
  /* 2.0 overview */
  .card.first-run { border: 1px solid var(--primary-color, #03a9f4); display: flex; flex-direction: column; gap: 8px; align-items: flex-start; margin-bottom: 16px; }
  .card.first-run h2, .card.first-run p { margin: 0; }
  .card.first-run .progress-row { width: 100%; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
  .ov-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 16px; align-items: stretch; }
  .ov-grid.one { grid-template-columns: minmax(0, 1fr); }
  .ov-grid sm-folder-explorer { display: grid; min-width: 0; }
  .card.free, .card.dbcard, .card.apps, .card.latest { display: flex; flex-direction: column; align-items: stretch; }
  .card.free h2, .card.free p, .card.dbcard h2, .card.apps h2, .card.apps p, .card.latest h2, .card.latest p { margin: 0; }
  .card.free > .linklike, .card.apps > .linklike { align-self: flex-start; }
  .card.free .free-head { display: flex; align-items: center; gap: 8px 16px; flex-wrap: wrap; }
  .card.free .free-head > div { flex: 1 1 240px; }
  .card.free .free-head p { margin-top: 4px; }
  .free-bar { display: flex; gap: 3px; height: 26px; margin: 12px 0 4px; }
  .free-bar i { border-radius: 6px; min-width: 12px; flex: 0 1 0; }
  .free-bar i.good, .free-parts i.good, .free-bar i.dbgood, .free-parts i.dbgood { background: var(--error-color, #db4437); }
  .free-bar i.back, .free-parts i.back { background: var(--info-color, #039be5); }
  .free-bar i.plain, .free-parts i.plain { background: var(--sm-c7); }
  .free-bar i.plan, .free-parts i.plan { background: repeating-linear-gradient(45deg, var(--success-color, #43a047) 0 4px, color-mix(in srgb, var(--success-color, #43a047) 45%, transparent) 4px 8px); }
  ul.free-parts { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 250px), 1fr)); gap: 0 24px; }
  ul.free-parts li { display: flex; align-items: flex-start; gap: 10px; padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .free-parts i.key { width: 12px; height: 12px; border-radius: 3px; flex: none; margin-top: 4px; }
  .free-parts .txt { flex: 1; min-width: 0; }
  .free-parts .t { display: flex; justify-content: space-between; gap: 8px; font-weight: 500; }
  .free-parts .t b { font-weight: 500; white-space: nowrap; }
  .free-ok { display: flex; gap: 12px; align-items: center; padding: 14px; border-radius: 12px; background: color-mix(in srgb, var(--success-color, #43a047) 14%, transparent); }
  .free-ok > ha-icon { color: var(--success-color, #43a047); flex: none; }
  .free-ok .muted { color: var(--primary-text-color); }
  .ov-row { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 8px 0; border: 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); background: none; color: var(--primary-text-color); font: inherit; text-align: start; cursor: pointer; }
  .ov-row:first-of-type { margin-top: 8px; }
  .card.latest .ov-row:first-of-type { margin-top: 0; }
  .ov-row:hover .t { text-decoration: underline; }
  .ov-row ha-icon { flex: none; color: var(--secondary-text-color); }
  .ov-row .txt { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .ov-row .txt > span { display: block; }
  .ov-row .num { font-weight: 500; white-space: nowrap; }
  .ov-row .go { color: var(--secondary-text-color); }
  .ov-row.warn ha-icon { color: var(--warning-color, #ffa600); }
  .ov-row.warn .t { color: color-mix(in srgb, var(--warning-color, #ffa600) 55%, var(--primary-text-color)); }
  .card.disk { display: flex; flex-direction: column; align-items: stretch; gap: 14px; }
  .card.disk > .row { justify-content: flex-start; }
  .card.disk .disk-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .card.disk .big { font-size: 40px; font-weight: 300; line-height: 1.1; }
  .card.disk .used { font-size: 14px; }
  .card.disk .used.low { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); font-weight: 500; }
  .diskbar { display: flex; gap: 2px; height: 28px; }
  .diskbar > div { border-radius: 4px; min-width: 3px; }
  .diskbar > div.free { background: transparent; border: 1px dashed var(--secondary-text-color); box-sizing: border-box; flex: 1 1 auto; }
  ul.disk-legend { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 0 24px; font-size: 13px; }
  ul.disk-legend li { display: flex; align-items: center; gap: 8px; min-height: 36px; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  ul.disk-legend .dot { border-radius: 3px; }
  ul.disk-legend .spacer { flex: 1; }
  ul.disk-legend .num { white-space: nowrap; }
  ul.disk-legend .dot.free { background: transparent; border: 1px dashed var(--secondary-text-color); box-sizing: border-box; }
  .card.disk p, .card.forecast p { margin: 0; }
  .card.forecast { display: flex; flex-direction: column; gap: 10px; }
  svg.fc-chart { width: 100%; height: auto; display: block; color: var(--primary-text-color); }
  svg.fc-chart .grid { stroke: currentColor; opacity: 0.15; }
  svg.fc-chart .ax { fill: var(--secondary-text-color); font-size: 12px; }
  svg.fc-chart .band { fill: var(--sm-c4); opacity: 0.18; }
  svg.fc-chart .today { stroke: var(--sm-c4); stroke-width: 3; stroke-linecap: round; }
  svg.fc-chart .after { stroke: var(--sm-c1); stroke-width: 3; stroke-dasharray: 8 5; stroke-linecap: round; }
  ul.fc-legend { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; font-size: 14px; }
  ul.fc-legend .key { display: inline-block; width: 18px; height: 0; vertical-align: middle; margin-right: 8px; }
  ul.fc-legend .key.today { border-top: 3px solid var(--sm-c4); }
  ul.fc-legend .key.after { border-top: 3px dashed var(--sm-c1); }
  .card.latest .row { margin-bottom: 4px; }
  .card.latest > p { margin-top: 8px; }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 14px;
    font-size: 12px;
    color: var(--secondary-text-color);
  }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .chart-legend { margin-top: 4px; }
  .chart-legend .key { width: 16px; height: 0; display: inline-block; }
  svg.chart text.short { display: none; }
  @media (max-width: 560px) {
    svg.chart text.long { display: none; }
    svg.chart text.short { display: inline; }
    svg.chart text.ax { font-size: 12px; }
  }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex: none; }
  .rec {
    display: grid;
    grid-template-columns: 40px 1fr auto;
    gap: 12px;
    align-items: center;
    padding: 12px 0;
    border-top: 1px solid var(--divider-color);
  }
  .rec:first-of-type { border-top: none; }
  .rec .t { font-weight: 500; }
  .rec .amount { font-weight: 500; white-space: nowrap; }
  @media (max-width: 560px) {
    .rec { grid-template-columns: 40px 1fr; }
    .rec .act { grid-column: 2; justify-self: start; flex-wrap: nowrap; gap: 6px; }
    .rec .act .btn { padding: 0 12px; }
  }
  .btn {
    font: inherit;
    font-size: 14px;
    font-weight: 500;
    border-radius: 18px;
    padding: 0 16px;
    height: 36px;
    border: 1px solid var(--divider-color);
    background: transparent;
    color: var(--sm-accent-text);
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  .btn.primary {
    background: var(--sm-accent-fill);
    border-color: var(--sm-accent-fill);
    color: #fff;
  }
  /* the theme's red alone has 4.3:1 on white; mixed toward the text colour it
     passes 4.5:1 in light and dark themes, and white text on the darker red too */
  .btn.danger { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); }
  .btn.primary.danger {
    background: color-mix(in srgb, var(--error-color, #db4437) 82%, #000);
    border-color: color-mix(in srgb, var(--error-color, #db4437) 82%, #000);
    color: #fff;
  }
  .btn[disabled], .btn[aria-disabled="true"] { opacity: 0.45; cursor: default; }
  .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .row .spacer { flex: 1; }
  .kpis {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
  }
  .kpi .v { font-size: 22px; font-weight: 400; }
  button.kpi {
    font: inherit;
    color: inherit;
    text-align: left;
    background: none;
    border: none;
    border-radius: 8px;
    padding: 4px 6px;
    margin: -4px -6px;
    cursor: pointer;
  }
  button.kpi:hover { background: rgba(127, 127, 127, 0.1); }
  button.kpi:hover .v { color: var(--sm-accent-text); }
  @keyframes landed {
    from { box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 55%, transparent); }
    to { box-shadow: 0 0 0 3px transparent; }
  }
  section.card.landed { animation: landed 1.6s ease-out; }
  button.kpi .go { margin-left: 6px; color: var(--sm-accent-text); font-weight: 500; }
  section.card { scroll-margin-top: calc(var(--header-height, 56px) + 72px); }
  section.card:focus, #reclaim:focus { outline: none; }
  #reclaim { scroll-margin-top: calc(var(--header-height, 56px) + 72px); }
  #reclaim:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  section.card:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  #run-title:focus { outline: none; }
  #run-title:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 4px; }
  .fold-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .fold-head .spacer { flex: 1; }
  h2.fold-title { margin: 0; }
  .fold-toggle {
    font: inherit;
    color: inherit;
    background: none;
    border: none;
    padding: 4px 0;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    text-align: left;
  }
  .fold-toggle .chev { width: 1em; color: var(--secondary-text-color); }
  .fold-toggle:hover { color: var(--sm-accent-text); }
  section.card > .fold-head:last-child { margin-bottom: 0; }
  /* fingers need bigger targets than a mouse pointer */
  @media (pointer: coarse) {
    .btn, .chip, select, input[type="search"] { min-height: 44px; }
    .chip { border-radius: 22px; }
    .fold-toggle, .group-toggle, .dead-actions .linklike, ul.group-members .linklike, nav.tabs button,
    .segmented button, .window-form input, .statusline .status { min-height: 44px; }
    /* links inside text and tables keep their line; their hit area grows invisibly */
    .linklike { position: relative; }
    .linklike::after { content: ""; position: absolute; inset: -14px -6px; }
    input[type="checkbox"] { width: 22px; height: 22px; }
    .copy-part summary.line { padding: 11px 0; }
    .check-line { min-height: 44px; align-items: center; }
    button.wi-row { min-height: 44px; }
    /* clickable tags (suggestions, what-if chips): a finger-sized area around the small label */
    .tagbtn { position: relative; }
    .tagbtn::after { content: ""; position: absolute; inset: -14px -4px; }
  }
  .kpi .l { font-size: 12px; color: var(--secondary-text-color); }
  .banner {
    display: flex;
    gap: 12px;
    align-items: center;
    padding: 12px 16px;
    border-radius: var(--sm-radius);
    background: color-mix(in srgb, var(--warning-color, #ffa600) 14%, var(--card-background-color, #fff));
    border: 1px solid color-mix(in srgb, var(--warning-color, #ffa600) 40%, transparent);
  }
  .banner.error {
    background: color-mix(in srgb, var(--error-color, #db4437) 12%, var(--card-background-color, #fff));
    border: 2px solid var(--error-color, #db4437);
  }
  /* 2.0 a cleanup run, step by step */
  .card.run { display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px; border: 1px solid var(--primary-color); }
  .card.run.done { border-color: color-mix(in srgb, var(--success-color, #43a047) 60%, transparent); }
  .card.run.blocked, .card.run.failed { border-color: color-mix(in srgb, var(--warning-color, #ffa600) 70%, transparent); }
  ol.run-steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  ol.run-steps li { display: flex; gap: 10px; align-items: baseline; }
  ol.run-steps .mark { width: 18px; text-align: center; color: var(--secondary-text-color); }
  ol.run-steps li.done .mark { color: var(--success-color, #43a047); }
  ol.run-steps li.now { font-weight: 500; }
  ol.run-steps li.now .mark { color: var(--primary-color); }
  ol.run-steps li.wait, ol.run-steps li.not { color: var(--secondary-text-color); }
  ol.run-steps li.stopped .mark { color: var(--error-color, #db4437); }
  ol.run-steps li.unknown .mark { color: var(--secondary-text-color); font-weight: 600; }
  /* 2.0 backups */
  .card.bk-protect { border-width: 2px; padding: 0; }
  .card.bk-protect.ok, .card.bk-protect.info { border-color: color-mix(in srgb, var(--success-color, #43a047) 60%, transparent); }
  .card.bk-protect.warning { border-color: color-mix(in srgb, var(--warning-color, #ffa600) 70%, transparent); }
  .card.bk-protect.error { border-color: var(--error-color, #db4437); }
  .bk-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 16px; }
  .bk-head .txt { flex: 1 1 240px; }
  .bk-head h2 { margin: 0; font-size: 18px; }
  .bk-dot { width: 14px; height: 14px; border-radius: 50%; flex: none; background: var(--secondary-text-color); }
  .bk-protect.ok .bk-dot, .bk-protect.info .bk-dot { background: var(--success-color, #43a047); }
  .bk-protect.warning .bk-dot { background: var(--warning-color, #ffa600); }
  .bk-protect.error .bk-dot { background: var(--error-color, #db4437); }
  .bk-checks { padding: 0 16px 12px; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .card.bk-space { display: flex; flex-direction: column; gap: 10px; align-items: flex-start; }
  .card.bk-space h2 { margin: 0; }
  .card.bk-space .kpis { width: 100%; }
  .card.bk-space p { margin: 0; }
  .card.bk-list h2 { margin: 0 0 8px; }
  .card.bk-list ul { list-style: none; margin: 0; padding: 0; }
  .card.bk-list li { display: flex; gap: 6px 16px; align-items: center; flex-wrap: wrap; padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); font-size: 14px; }
  .card.bk-list .name { flex: 1 1 220px; min-width: 0; overflow-wrap: anywhere; }
  .card.bk-list .num { width: 80px; text-align: right; }
  .card.bk-list .where { flex: 0 1 200px; display: flex; gap: 4px; flex-wrap: wrap; }
  .card.bk-list .plan { flex: 0 1 200px; }
  .card.bk-list .act { flex: 0 0 auto; margin-left: auto; }
  .card.bk-list .act .check-line { margin: 0; align-items: center; }
  .card.bk-list .act input { margin: 0; flex: none; }
  /* the same width in every row, also without a box: the columns stay in line */
  @media (min-width: 561px) { .card.bk-list ul.acts .act { flex: 0 0 110px; } }
  .card.bk-list .bk-keep-hint { margin: 0 0 8px; }
  .card.bk-timeline h2 { margin: 0 0 8px; }
  .bk-timeline svg { width: 100%; height: auto; display: block; color: var(--primary-text-color); }
  .bk-timeline svg:has(.dot:focus-visible) .dot-top { display: none; }
  .bk-timeline .lane { fill: var(--secondary-text-color, #727272); font-size: 12px; }
  .bk-timeline .ax { fill: var(--secondary-text-color, #727272); font-size: 12px; }
  .bk-timeline .axis, .bk-timeline .tick { stroke: currentColor; opacity: 0.15; }
  .bk-timeline .dot, .bk-timeline .dot-area { cursor: pointer; }
  .bk-timeline .dot-area { fill: transparent; }
  .bk-timeline .dot:focus-visible { outline: none; stroke: var(--primary-text-color); stroke-width: 3; }
  ul.bk-legend { list-style: none; margin: 8px 0 0; padding: 0; display: flex; gap: 6px 16px; flex-wrap: wrap; color: var(--secondary-text-color, #727272); }
  ul.bk-legend li { display: inline-flex; align-items: center; gap: 6px; }
  ul.bk-legend .key { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
  ul.bk-legend .key.filled { background: var(--secondary-text-color, #727272); }
  ul.bk-legend .key.hollow { border: 2px solid var(--secondary-text-color, #727272); box-sizing: border-box; }
  .card.bk-list li.picked { box-shadow: inset 3px 0 0 var(--primary-color); padding-left: 8px; }
  svg.folder-map { width: 100%; height: auto; display: block; margin: 8px 0 12px; color: var(--secondary-text-color); }
  svg.folder-map .tm[role="button"] { cursor: pointer; }
  svg.folder-map .tm-text { pointer-events: none; }
  svg.folder-map .tm-label { font-size: 14px; font-weight: 600; }
  svg.folder-map .tm-sub { font-size: 13px; }
  /* 2.0 rules */
  .card.ladder h2 { margin: 0 0 4px; }
  .outlook { margin: 14px 0 0; }
  .outlook h3 { margin: 0 0 8px; font-size: 14px; font-weight: 500; }
  .outlook-bars { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 6px 10px; align-items: center; }
  .outlook-bars b { font-weight: 500; text-align: end; white-space: nowrap; }
  .outlook-bars .bar { margin: 0; height: 12px; border-radius: 6px; }
  .outlook-bars .bar > div { height: 100%; border-radius: 6px; background: var(--primary-color); }
  .outlook-bars .bar > .now { background: var(--secondary-text-color, #727272); }
  .outlook-bars .bar > .with { background: var(--success-color, #43a047); }
  /* the settings as one list: a line each, its body below */
  .all-settings > h2 { margin: 0 0 8px; }
  section.setting { border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  section.setting:focus { outline: none; }
  section.setting:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  section.setting.landed { animation: landed 1.6s ease-out; }
  section.setting > div { padding: 0 0 16px; }
  .setting h3.fold-title { margin: 0; font-size: inherit; font-weight: inherit; }
  .setting .fold-toggle { display: flex; width: 100%; gap: 12px; padding: 12px 0; }
  .setting .fold-toggle > ha-icon { flex: none; color: var(--secondary-text-color); }
  .setting .fold-toggle .txt, .set-row .txt { flex: 1 1 0; min-width: 0; overflow-wrap: anywhere; }
  .setting .fold-toggle .txt > span, .set-row .txt > span { display: block; }
  .setting .name { font-weight: 500; }
  .setting .fold-toggle .chev { width: auto; font-size: 20px; }
  .setting .warn-text ha-icon, .setting ha-icon.lock { --mdc-icon-size: 16px; margin-inline-end: 4px; vertical-align: -3px; }
  .set-row { display: flex; align-items: center; gap: 12px; padding: 12px 0; margin: 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .set-row.field { flex-direction: row; gap: 12px; }
  .set-row.field .name { font-size: 16px; }
  .set-row.switch-line { font-weight: inherit; }
  .set-row > ha-icon { flex: none; color: var(--secondary-text-color); }
  .set-row .btn { flex: none; }
  .ov-row.set-link { margin: 0; padding: 12px 0; }
  .set-link .name { font-weight: 500; }
  .set-link .warn-text ha-icon, .set-row .warn-text ha-icon { --mdc-icon-size: 16px; margin-inline-end: 4px; vertical-align: -3px; }
  .set-link .go { font-size: 20px; }
  @media (max-width: 480px) {
    .set-row.obsolete { flex-wrap: wrap; }
    .set-row.obsolete .txt { flex-basis: calc(100% - 36px); }
    .set-row.obsolete .btn { margin-inline-start: 36px; }
  }
  .set-row .set-value { font-size: 20px; font-weight: 500; white-space: nowrap; }
  .set-row .set-input { display: flex; align-items: center; gap: 8px; }
  .set-row .set-input input { width: 84px; }
  .set-list { flex-wrap: wrap; }
  .set-list .set-new { flex: 1 1 100%; }
  .set-group { display: flex; align-items: center; gap: 6px; margin: 16px 0 6px; font-size: 13px; font-weight: 500; color: var(--secondary-text-color); }
  .set-group ha-icon { --mdc-icon-size: 16px; }
  .set-note { margin: 0 0 6px; }
  .set-save { margin-top: 12px; }
  .whatif { padding-bottom: 8px; }
  .wi-row { display: grid; grid-template-columns: 5em 1fr 1fr 6em; align-items: center; width: 100%; min-height: 24px; padding: 4px 0; font: inherit; font-size: 13px; color: inherit; background: none; border: none; text-align: start; }
  button.wi-row { cursor: pointer; }
  button.wi-row .days { color: var(--sm-accent-text); font-weight: 500; }
  button.wi-row:focus-visible { outline: 2px solid var(--primary-color); }
  .wi-row i { display: block; height: 12px; }
  .wi-row .less { display: flex; justify-content: flex-end; }
  .wi-row .less i { background: var(--success-color, #43a047); border-radius: 6px 0 0 6px; }
  .wi-row .more i { background: var(--warning-color, #ffa600); border-radius: 0 6px 6px 0; }
  .wi-row .num { text-align: end; font-variant-numeric: tabular-nums; }
  .kind-rule { border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); padding: 12px 0 4px; }
  .kind-head { display: flex; gap: 12px; align-items: flex-start; }
  .kind-head .txt { flex: 1 1 0; min-width: 0; }
  .kind-head select { max-width: 50%; }
  .kind-head .linklike { font-size: 13px; }
  @media (max-width: 480px) {
    /* the choice on a line of its own: the text beside it would break into single words */
    .kind-head { flex-wrap: wrap; }
    .kind-head .txt { flex-basis: 100%; }
    .kind-head select { max-width: 100%; }
    .kind-rule .kind-head + .kind-auto { margin-top: 10px; }
  }
  .switch-line.kind-auto { font-weight: 400; margin: 0; }
  .kinds-absent { padding-top: 8px; }
  .inbox-all { margin: 0 0 12px; gap: 12px; }
  .inbox-more { margin-top: 8px; }
  .rec.tip { display: flex; align-items: flex-start; }
  .rec.tip > ha-icon { flex: none; color: var(--secondary-text-color); }
  .rec.tip.conflict > ha-icon { color: var(--warning-color, #ffa600); }
  .rec.tip .txt { flex: 1; min-width: 0; }
  .tip-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  .tip-head .linklike { text-align: start; overflow-wrap: anywhere; }
  .tip-change { margin-top: 2px; }
  .tip-change b { font-weight: 500; }
  .tip-act { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .stats-forever { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; }
  .ladder-rows { display: flex; flex-direction: column; gap: 6px; }
  .ladder-row, .ladder-axis { display: grid; grid-template-columns: minmax(120px, 220px) minmax(0, 1fr) minmax(90px, 140px); gap: 12px; align-items: center; }
  .ladder-row .name { text-align: left; font-size: 14px; min-height: 24px; }
  .ladder-row .track { height: 14px; border-radius: 7px; background: var(--sm-free); overflow: hidden; }
  .ladder-row .fill { height: 100%; border-radius: 7px; background: var(--primary-color); }
  .ladder-row.short .fill { background: var(--sm-c3); }
  .ladder-row.long .fill { background: var(--sm-c5); }
  .ladder-row .fill.forever { background-image: linear-gradient(90deg, transparent 85%, var(--card-background-color, #fff) 100%); }
  .ladder-row .value { font-size: 13px; text-align: right; }
  .ladder-axis .ticks { position: relative; height: 16px; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .ladder-axis .ticks span { position: absolute; top: 2px; transform: translateX(-50%); font-size: 11px; color: var(--secondary-text-color); white-space: nowrap; }
  @media (max-width: 560px) {
    .ladder-row, .ladder-axis { grid-template-columns: minmax(0, 1fr) auto; }
    .ladder-row .track { grid-column: 1 / -1; order: 3; }
    .ladder-axis { display: none; }
  }
  label.group-rule { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 4px 0 8px; }
  label.group-rule span { color: var(--secondary-text-color); }
  .page-about { margin: 0; }
  .page-head p { margin: 4px 0 0; }
  ul.exc-list { list-style: none; margin: 0; padding: 0; }
  ul.exc-list li { display: flex; gap: 8px 12px; align-items: center; flex-wrap: wrap; padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  ul.exc-list .exc-name { flex: 1 1 130px; min-width: 0; overflow-wrap: anywhere; }
  ul.exc-list .exc-value { min-width: 180px; }
  /* keep longer or shorter: one list, each entry opens in place */
  .keep-intro { margin: 0 0 12px; }
  .keep-search { display: flex; align-items: center; gap: 10px; padding: 0 12px; border: 1px solid var(--secondary-text-color); border-radius: 8px; }
  .keep-search:focus-within { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  .keep-search ha-icon { flex: none; color: var(--secondary-text-color); }
  .keep-search input[type="search"] { border: none; background: none; outline: none; padding: 0; min-width: 0; min-height: 44px; }
  .keep-kinds, .keep-chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
  .keep-heads { display: flex; justify-content: space-between; padding: 4px 34px 6px 4px; }
  ul.keep-list { list-style: none; margin: 0 0 12px; padding: 0; }
  ul.keep-list > li { border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .keep-row { display: flex; align-items: center; gap: 14px; width: 100%; min-height: 56px; padding: 8px 4px; font: inherit; color: inherit; background: none; border: none; text-align: start; box-sizing: border-box; }
  button.keep-row { cursor: pointer; }
  button.keep-row:hover { background: color-mix(in srgb, var(--primary-text-color) 5%, transparent); }
  button.keep-row:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .keep-row > ha-icon { flex: none; }
  .keep-row .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow-wrap: anywhere; }
  .keep-row .name { font-size: 15px; }
  .keep-row .value { flex: none; max-width: 45%; text-align: end; }
  .keep-row .value.own { font-weight: 500; }
  .keep-row .warn-text ha-icon { --mdc-icon-size: 16px; vertical-align: text-bottom; margin-right: 4px; }
  .keep-row .chev { flex: none; width: 16px; text-align: center; color: var(--sm-accent-text); }
  .keep-edit { padding: 4px 4px 16px; }
  .keep-edit.in-sheet { padding: 0; }
  .keep-days { display: flex; align-items: center; gap: 14px; }
  .keep-days input[type="number"] { width: 118px; height: 56px; box-sizing: border-box; font-size: 28px; text-align: center; border: 2px solid var(--primary-color); border-radius: 8px; padding: 0 4px; background: var(--card-background-color, #fff); color: var(--primary-text-color); appearance: textfield; -moz-appearance: textfield; }
  .keep-days input[type="number"]::-webkit-inner-spin-button { display: none; }
  .keep-days input[aria-invalid="true"] { border-color: var(--error-color, #db4437); }
  .keep-days > span { display: flex; flex-direction: column; min-width: 0; overflow-wrap: anywhere; }
  .keep-days .unit { font-size: 17px; }
  .keep-short > summary, .keep-two > summary { cursor: pointer; color: var(--sm-accent-text); font-size: 14px; padding: 6px 0; min-height: 24px; }
  .keep-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 14px; }
  .keep-why { margin: 4px 0 0; }
  ul.keep-lines { list-style: none; margin: 0; padding: 0; }
  ul.keep-lines > li { display: flex; gap: 12px; padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  ul.keep-lines > li > ha-icon { flex: none; }
  ul.keep-lines > li > div { min-width: 0; overflow-wrap: anywhere; }
  .keep-right { margin-top: 14px; }
  .keep-size { margin-top: 12px; }
  .keep-size .bar { display: flex; height: 12px; border-radius: 6px; overflow: hidden; background: var(--sm-free); }
  .keep-size .bar i { background: var(--primary-color); }
  .keep-size .bar i.more { background: var(--sm-c3); }
  .keep-size > .small { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 16px; margin-top: 6px; }
  .keep-size b { font-weight: 500; }
  .keep-note .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .keep-two ol { margin: 4px 0 0; padding-left: 22px; }
  .keep-two li { padding: 6px 0; }
  @media (min-width: 900px) {
    .keep-edit.in-list { display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: auto 1fr; column-gap: 32px; }
    .keep-edit.in-list .keep-right { grid-area: 1 / 2 / 3 / 3; margin-top: 0; }
  }
  /* 2.0 cleanup: groups on the left, the sum beside them */
  .cl-layout { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; }
  .cl-main { flex: 999 1 560px; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
  .card.cl-summary { flex: 1 1 320px; position: sticky; top: 16px; display: flex; flex-direction: column; gap: 14px; }
  .card.cl-summary h2 { margin: 0; }
  .cl-summary p { margin: 0; }
  .cl-big { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
  .cl-big b, .cl-big span { display: block; }
  .cl-big b { font-size: 22px; font-weight: 400; white-space: nowrap; }
  .cl-big span { color: var(--secondary-text-color); }
  .cl-big .to b { font-weight: 500; color: color-mix(in srgb, var(--success-color, #43a047) 60%, var(--primary-text-color)); }
  .cl-diskbar { display: flex; height: 16px; border-radius: 8px; overflow: hidden; gap: 2px; }
  .cl-diskbar .used { background: var(--sm-c7); }
  .cl-diskbar .gain { background: var(--success-color, #43a047); }
  .cl-diskbar .free { background: var(--sm-free); flex: 1 1 auto; }
  .cl-bar-fixed { position: sticky; bottom: 12px; z-index: 6; display: flex; align-items: center; gap: 12px; margin-top: 16px;
    padding: 10px 12px 10px 20px; border-radius: 28px; background: var(--card-background-color, #fff); box-shadow: 0 4px 18px rgba(0, 0, 0, 0.25); }
  .cl-bar-fixed .txt { flex: 1; }
  .cl-bar-fixed b { white-space: nowrap; }
  .cl-safety { padding: 12px; border-radius: 8px; font-size: 13px; display: flex; flex-direction: column; gap: 4px;
    background: color-mix(in srgb, var(--success-color, #43a047) 10%, var(--card-background-color, #fff));
    border: 1px solid color-mix(in srgb, var(--success-color, #43a047) 45%, transparent); }
  .cl-safety.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 14%, var(--card-background-color, #fff));
    border-color: color-mix(in srgb, var(--warning-color, #ffa600) 45%, transparent); }
  .cl-summary .btn.primary { min-height: 48px; font-size: 15px; justify-content: center; text-align: center; }
  .card.cl-group { border-inline-start: 5px solid var(--secondary-text-color, #727272); }
  .card.cl-group.good, .card.cl-group.gone { border-inline-start-color: var(--error-color, #db4437); }
  .card.cl-group.back:not(.gone) { border-inline-start-color: var(--info-color, #039be5); }
  .cl-head { display: flex; align-items: center; gap: 10px; }
  .cl-head h2 { margin: 0; flex: 1; }
  .cl-head > ha-icon { flex: none; color: var(--secondary-text-color); }
  .good .cl-head > ha-icon, .gone .cl-head > ha-icon { color: var(--error-color, #db4437); }
  .back:not(.gone) .cl-head > ha-icon { color: var(--info-color, #039be5); }
  .cl-head .num, .cl-item .num { font-weight: 500; white-space: nowrap; }
  .card.cl-group > p { margin: 2px 0 8px; }
  .card.cl-group ul, ul.act-list { list-style: none; margin: 0; padding: 0; }
  li.cl-item { display: flex; gap: 12px; align-items: flex-start; padding: 12px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  li.cl-item input[type="checkbox"] { width: 22px; height: 22px; margin: 1px 0 0; accent-color: var(--primary-color); flex: none; }
  li.cl-item .txt { flex: 1 1 0; min-width: 0; overflow-wrap: anywhere; }
  li.cl-item label { display: flex; flex-direction: column; gap: 2px; cursor: pointer; }
  li.cl-item.locked label { cursor: default; }
  li.cl-item.locked label > :not(.lock) { opacity: 0.75; }
  li.cl-item .lock { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); }
  li.cl-item .open { flex: none; align-self: center; width: 44px; height: 44px; margin: -10px -12px -10px -8px; border: 0; border-radius: 8px; background: none; color: var(--secondary-text-color); font: inherit; font-size: 20px; cursor: pointer; }
  li.cl-item .open:hover { background: var(--secondary-background-color, rgba(127, 127, 127, 0.12)); }
  .cl-two { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 16px; }
  .cl-two:has(.fold-toggle[aria-expanded="true"]) { align-items: start; }
  .cl-two .card { margin: 0; min-width: 0; }
  .cl-two h2 { margin: 0 0 4px; }
  .cl-two h2 + p { margin: 0 0 8px; }
  .setting .num { font-weight: 500; white-space: nowrap; }
  /* the activity: a list per day */
  .act-total { display: flex; align-items: center; gap: 12px; padding: 12px; border-radius: 12px; background: color-mix(in srgb, var(--success-color, #43a047) 12%, transparent); }
  .act-total b, .act-total span { display: block; }
  .act-total b { font-size: 20px; font-weight: 500; }
  .ds-top h3:focus { outline: none; }
  .ds-top h3:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 4px; border-radius: 4px; }
  h2.act-day { margin: 18px 0 6px; font-size: 13px; font-weight: 500; color: var(--secondary-text-color); }
  li.history-row { box-sizing: border-box; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; min-height: 48px; padding: 8px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .history-row > ha-icon { flex: none; color: var(--secondary-text-color); }
  .history-row.warn > ha-icon { color: var(--warning-color, #ffa600); }
  .history-row .txt { flex: 1 1 0; min-width: 0; overflow-wrap: anywhere; }
  .history-row .undone { margin: -6px 0; display: flex; align-items: center; gap: 4px; min-height: 44px; padding: 0; border: 0; background: none; color: var(--secondary-text-color); font-family: inherit; cursor: pointer; }
  .history-row .undone ha-icon { --mdc-icon-size: 16px; }
  .history-row .again { flex: 1 1 100%; display: flex; align-items: center; gap: 12px; padding-inline-start: 36px; }
  .history-row .again p { flex: 1; margin: 0; }
  .banner.info {
    background: color-mix(in srgb, var(--info-color, #039be5) 12%, var(--card-background-color, #fff));
    border-color: color-mix(in srgb, var(--info-color, #039be5) 35%, transparent);
  }
  .banner .txt { flex: 1; }
  /* on the warm warning colour a plain button keeps the card's background: enough contrast */
  .banner:not(.info):not(.error) .btn:not(.primary) { background: var(--card-background-color, #fff); }
  /* on a phone the button goes under the text, so the text keeps the width */
  @media (max-width: 560px) { .banner { flex-wrap: wrap; } .banner .txt { flex: 1 1 calc(100% - 48px); } }
  .filters {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    align-items: center;
    margin-bottom: 8px;
  }
  input[type="search"], select {
    font: inherit;
    font-size: 14px;
    height: 36px;
    padding: 0 10px;
    border-radius: 8px;
    border: 1px solid var(--divider-color);
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
  }
  input[type="search"] { flex: 1; min-width: 160px; }
  .chip {
    font: inherit;
    font-size: 13px;
    height: 32px;
    padding: 0 12px;
    border-radius: 16px;
    border: 1px solid var(--divider-color);
    background: transparent;
    color: var(--primary-text-color);
    cursor: pointer;
  }
  .chip[aria-pressed="true"] {
    background: color-mix(in srgb, var(--primary-color) 16%, transparent);
    border-color: var(--primary-color);
    color: var(--sm-accent-text);
  }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th {
    text-align: left;
    font-weight: 500;
    font-size: 12px;
    color: var(--secondary-text-color);
    padding: 8px 6px;
    border-bottom: 1px solid var(--divider-color);
    white-space: nowrap;
  }
  td { padding: 8px 6px; border-bottom: 1px solid var(--divider-color); vertical-align: middle; }
  tr.changed td { background: color-mix(in srgb, var(--primary-color) 7%, transparent); }
  td.num, th.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .ent .n { font-weight: 500; overflow-wrap: anywhere; }
  .ent .i { font-size: 12px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
  .sizebar { height: 4px; border-radius: 2px; background: var(--sm-c1); margin: 4px 0 0 auto; opacity: 0.7; }
  .tag {
    display: inline-block;
    font-size: 12px;
    padding: 1px 8px;
    border-radius: 10px;
    background: var(--sm-free);
    color: var(--primary-text-color);
    margin-left: 4px;
    white-space: nowrap;
  }
  .tag.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 22%, transparent); color: var(--primary-text-color); }
  .tag.ok { background: color-mix(in srgb, var(--success-color, #43a047) 22%, transparent); color: var(--primary-text-color); }
  .tag.live { background: color-mix(in srgb, var(--info-color, #039be5) 18%, transparent); color: var(--primary-text-color); }
  .source-line { margin: 6px 0 16px; }
  section.card.emergency {
    border: 2px solid color-mix(in srgb, var(--error-color, #db4437) 70%, transparent);
  }
  section.card.emergency h2 ha-icon { color: var(--error-color, #db4437); }
  ol.emergency-steps { padding-left: 0; list-style: none; display: grid; gap: 16px; margin: 12px 0; }
  ol.emergency-steps > li { display: grid; gap: 6px; justify-items: start; }
  ol.emergency-steps .t { font-weight: 500; }
  .window-form { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: end; margin-top: 8px; }
  .window-form label { display: grid; gap: 4px; font-size: 12px; color: var(--secondary-text-color); }
  .window-form input {
    font: inherit;
    font-size: 14px;
    height: 36px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--divider-color);
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
  }
  svg.treemap g.tm:focus { outline: none; }
  svg.treemap g.tm:focus-visible rect { stroke: var(--primary-text-color); stroke-width: 3; }
  .tag.bad { background: color-mix(in srgb, var(--error-color, #db4437) 20%, transparent); color: var(--primary-text-color); }
  @media (max-width: 700px) {
    table.responsive thead { display: none; }
    table.responsive tr {
      display: grid;
      grid-template-columns: 28px 1fr auto;
      gap: 4px 8px;
      padding: 10px 0;
      border-bottom: 1px solid var(--divider-color);
    }
    table.responsive td { border: none; padding: 0; }
    table.responsive td.c-check { grid-row: span 3; }
    table.responsive td.c-ent { grid-column: 2 / 4; }
    table.responsive td.c-size { grid-column: 2 / 4; text-align: left; }
    table.responsive .sizebar { margin-left: 0; }
    table.responsive td.c-rate { display: none; }
    table.responsive td.c-tier { grid-column: 2 / 4; }
    table.responsive td.c-tier select { width: 100%; }
    table.responsive.noselect tr { grid-template-columns: 1fr auto; }
    table.responsive.noselect td.c-ent, table.responsive.noselect td.c-tier { grid-column: 1 / 3; }
    table.responsive.noselect td.c-size { grid-column: 1 / 3; }
  }
  /* centred without a transform: a shrink-to-fit box with left 50% gets only half the screen */
  /* a button that names an option: its label wraps on a phone */
  .btn.wrap { white-space: normal; text-align: start; max-width: 100%; height: auto; }
  .scroll-list { max-height: 40vh; overflow: auto; padding-left: 20px; }
  .draftbar {
    position: fixed;
    left: 16px;
    right: 16px;
    margin-inline: auto;
    width: max-content;
    bottom: 16px;
    z-index: 6;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 12px 10px 20px;
    border-radius: 28px;
    background: var(--card-background-color, #fff);
    box-shadow: 0 4px 18px rgba(0, 0, 0, 0.25);
    border: 1px solid var(--divider-color);
    max-width: calc(100vw - 32px);
    /* padding and border inside the width: no overflow on a phone */
    box-sizing: border-box;
    flex-wrap: wrap;
  }
  .draftbar .txt { font-weight: 500; }
  /* with a draft bar on a phone the message stays above it */
  .toast.over-draft { bottom: calc(16px + var(--sm-draftbar-h, 64px) + 12px); }
  .toast {
    overflow-wrap: anywhere;
    position: fixed;
    left: 24px;
    right: 24px;
    margin-inline: auto;
    width: max-content;
    bottom: 84px;
    z-index: 7;
    background: var(--primary-text-color);
    color: var(--card-background-color, #fff);
    padding: 10px 18px;
    border-radius: 8px;
    font-size: 14px;
    max-width: calc(100vw - 48px);
    box-sizing: border-box;
  }
  .toast:has(button) { display: flex; align-items: center; gap: 8px; }
  .toast button { flex: none; min-height: 44px; margin: -10px -12px -10px auto; padding: 0 12px; border: 0; background: none; color: inherit; font: inherit; font-weight: 700; text-decoration: underline; cursor: pointer; }
  .scrim {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.45);
    z-index: 10;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  /* focusable, so that a click on their text keeps the focus (and Escape) inside */
  .dialog:focus, .sheet:focus { outline: none; }
  .dialog {
    scroll-padding-bottom: 130px; /* the fixed buttons do not cover what has the focus */
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    border-radius: 24px;
    padding: 24px;
    width: min(520px, 100%);
    max-height: 80vh;
    overflow: auto;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
  }
  @media (min-width: 900px) { .dialog.wide { width: 860px; } }
  .dialog #dialog-title { margin: 0 0 12px; font-size: 20px; font-weight: 400; }
  .dialog ul { padding-left: 18px; margin: 8px 0; }
  .dialog li { margin: 4px 0; overflow-wrap: anywhere; }
  /* the buttons stay in view while a long body scrolls (a phone, many items) */
  /* the field to type in may be above the fold on a phone: why the button waits */
  .dialog .actions .typed-wait { flex-basis: 100%; margin: 0; text-align: end; }
  .dialog .actions {
    display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px;
    position: sticky; bottom: -24px; margin-bottom: -24px; padding: 12px 0 24px; flex-wrap: wrap;
    background: var(--card-background-color, #fff);
  }
  .list-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    gap: 12px;
    align-items: center;
    padding: 10px 0;
    border-top: 1px solid var(--divider-color);
  }
  .list-row:first-of-type { border-top: none; }
  /* a long word (Dutch compounds) or entity id breaks instead of running under the button */
  .hog-actions { flex-wrap: wrap; justify-content: flex-end; }
  .bar {
    height: 6px;
    border-radius: 3px;
    background: var(--sm-free);
    overflow: hidden;
    margin-top: 6px;
  }
  .bar > div { height: 100%; }
  .rule-fc { margin: 8px 0 12px; }
  .copy-intro { margin: 0 0 12px; font-size: 14px; }
  .copy-running { display: flex; align-items: center; gap: 8px; }
  .copy-buttons { display: flex; flex-wrap: wrap; gap: 8px; }
  .copy-buttons .btn ha-icon { --mdc-icon-size: 18px; margin-inline-end: 6px; }
  .copy-buttons .small { align-self: center; }
  ul.copy-states li { flex-wrap: nowrap; }
  ul.copy-states .exc-name { flex: 1 1 0; }
  .copy-chips { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin-top: 4px; }
  .copy-chips .tag { display: inline-flex; align-items: center; gap: 4px; }
  .copy-chips .tag ha-icon { --mdc-icon-size: 14px; }
  /* the earlier states as a line back in time */
  ul.copy-states li { position: relative; padding-inline-start: 26px; }
  ul.copy-states li::before { content: ""; position: absolute; inset-inline-start: 6px; top: 0; bottom: 0; width: 2px; background: var(--divider-color, rgba(127, 127, 127, 0.3)); }
  ul.copy-states li:first-child::before { top: 20px; }
  ul.copy-states li:last-child::before { bottom: calc(100% - 20px); }
  ul.copy-states li:only-child::before { display: none; }
  ul.copy-states li::after { content: ""; position: absolute; inset-inline-start: 1px; top: 14px; width: 12px; height: 12px; border-radius: 50%; background: var(--primary-color, #009ac7); }
  ul.copy-states li { border-top: none; }
  .hs-intro { margin: 8px 0 0; }
  .hs-tiles { flex-wrap: wrap; }
  .hs-tiles .copy-tile { flex-basis: 120px; background: color-mix(in srgb, var(--secondary-text-color, #727272) 12%, transparent); }
  .hs-tiles .copy-tile ha-icon { color: var(--secondary-text-color); }
  .hs-tiles .copy-tile.bad { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); }
  .hs-tiles .copy-tile.bad ha-icon { color: var(--error-color, #db4437); }
  .hs-tiles .copy-tile.look { background: color-mix(in srgb, var(--warning-color, #ffa600) 20%, transparent); }
  .hs-tiles .copy-tile.look ha-icon { color: var(--sm-warn-text, #b26a00); }
  .hs-tiles .copy-tile.fine { background: color-mix(in srgb, var(--success-color, #43a047) 14%, transparent); }
  .hs-tiles .copy-tile.fine ha-icon { color: var(--success-color, #43a047); }
  .hs-part { margin: 12px 0; padding: 12px 14px; border-radius: 12px; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .hs-part.warning { border-color: var(--warning-color, #ffa600); }
  .hs-part.error { border-color: var(--error-color, #db4437); }
  .hs-part h3 { display: flex; gap: 8px; align-items: center; margin: 0 0 2px; font-size: 15px; font-weight: 500; }
  .hs-part h3 span { min-width: 0; overflow-wrap: anywhere; }
  .hs-part h3 ha-icon { flex: none; }
  .hs-part.warning h3 ha-icon { color: var(--warning-color, #ffa600); }
  .hs-part.error h3 ha-icon { color: var(--error-color, #db4437); }
  .hs-part > p { margin: 0 0 8px; }
  .hs-part > .check { padding: 0; align-items: flex-start; }
  .hs-part > .check > .txt > div:first-child { font-size: 15px; font-weight: 500; }
  .hs-part ul.stat-issues, .hs-part ul.hs-rows { list-style: none; margin: 0; padding: 0; }
  .hs-part ul.stat-issues > li, .hs-part ul.hs-rows > li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 10px 0; border-top: 1px solid var(--divider-color); }
  .hs-part ul.stat-issues > li:last-child, .hs-part ul.hs-rows > li:last-child { padding-bottom: 0; }
  .hs-part li > .txt { flex: 1 1 150px; min-width: 0; overflow-wrap: anywhere; }
  .hs-part li > details { flex: 1 1 100%; }
  .hs-days { display: flex; gap: 2px; margin: 8px 0 4px; }
  .jump-bars { display: flex; align-items: flex-end; gap: 3px; height: 72px; border-bottom: 1px solid var(--secondary-text-color, #727272); margin: 4px 0 8px; }
  .jump-bars i { flex: 1; background: var(--primary-color, #03a9f4); border-radius: 2px 2px 0 0; }
  .jump-bars i.off { background: var(--error-color, #db4437); }
  .jump-label { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .hs-days i { flex: 1; height: 18px; border-radius: 2px; background: color-mix(in srgb, var(--success-color, #43a047) 40%, transparent); }
  .hs-days i.gap { background: repeating-linear-gradient(45deg, var(--warning-color, #ffa600) 0 3px, transparent 3px 6px); outline: 1px solid var(--warning-color, #ffa600); }
  .hs-axis { display: flex; justify-content: space-between; margin-bottom: 8px; }
  .hs-bars { display: grid; grid-template-columns: auto 1fr auto; gap: 6px 10px; align-items: center; margin: 8px 0; }
  .hs-bars b { font-weight: 500; white-space: nowrap; }
  .hs-bars .track > div { height: 12px; border-radius: 6px; background: var(--success-color, #43a047); }
  .hs-bars .track > .real { background: repeating-linear-gradient(45deg, var(--warning-color, #ffa600) 0 6px, color-mix(in srgb, var(--warning-color, #ffa600) 45%, transparent) 6px 12px); }
  .hs-part.info .track > .real { background: var(--secondary-text-color, #727272); }
  .hs-again { margin-top: 12px; }
  .copy-tiles { display: flex; gap: 10px; margin: 12px 0; }
  .copy-tile { flex: 1 1 0; min-width: 0; display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 12px; background: color-mix(in srgb, var(--info-color, #039be5) 14%, transparent); }
  .copy-tile.gone { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); }
  .copy-tile ha-icon { flex: none; color: var(--info-color, #039be5); }
  .copy-tile.gone ha-icon { color: var(--error-color, #db4437); }
  .copy-tile b { display: block; font-size: 20px; line-height: 1.2; font-weight: 500; }
  .copy-tile span { font-size: 13px; }
  .copy-part .line > ha-icon { --mdc-icon-size: 18px; flex: none; align-self: center; color: var(--secondary-text-color); }
  .copy-part .warn-text .line > ha-icon { color: inherit; }
  .copy-days { display: flex; align-items: center; gap: 8px; margin: 2px 0 8px; }
  .copy-days .bar { flex: 1; display: flex; height: 22px; border-radius: 6px; overflow: hidden; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .copy-days .stays { background: color-mix(in srgb, var(--success-color, #43a047) 30%, transparent); font-size: 12px; line-height: 22px; padding-inline-start: 8px; box-sizing: border-box; white-space: nowrap; }
  .copy-days .goes { flex: 1; background: repeating-linear-gradient(45deg, color-mix(in srgb, var(--error-color, #db4437) 45%, transparent) 0 6px, transparent 6px 12px); }
  .copy-part { margin: 12px 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .copy-part.gone { border-color: var(--error-color, #db4437); background: color-mix(in srgb, var(--error-color, #db4437) 8%, transparent); }
  .copy-part h3 { display: flex; align-items: center; gap: 8px; margin: 0 0 4px; font-size: 15px; font-weight: 500; }
  .copy-part h3 ha-icon, .copy-safe ha-icon { --mdc-icon-size: 20px; flex: none; }
  .copy-part.gone h3 ha-icon { color: var(--error-color, #db4437); }
  .copy-part > ul, .copy-left ul { list-style: none; margin: 0; padding: 0; }
  .copy-part .line { display: flex; gap: 10px; align-items: baseline; padding: 4px 0; }
  .copy-part .line .what { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .copy-part .line .value { font-weight: 500; white-space: nowrap; }
  .copy-part summary.line .what::after { content: " ▾"; color: var(--secondary-text-color); }
  .copy-part details[open] > summary.line .what::after { content: " ▴"; }
  .copy-part summary.line::-webkit-details-marker { display: none; }
  .copy-safe { display: flex; align-items: center; gap: 8px; }
  .copy-more > summary { cursor: pointer; padding: 4px 0; }
  .copy-checks > summary, .copy-left > summary { font-size: 13px; color: var(--secondary-text-color); }
  .copy-left li { overflow-wrap: anywhere; margin: 4px 0; }
  .copy-names { padding: 4px 0; }
  .why-change { gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  label.group-rule select { max-width: 100%; }
  .rule-fc-bars { display: grid; grid-template-columns: auto 1fr auto; gap: 4px 10px; align-items: center; margin: 6px 0 4px; }
  .rule-fc-bars .bar { margin-top: 0; height: 10px; border-radius: 5px; }
  .rule-fc-bars .bar .was { background: var(--secondary-text-color, #727272); }
  .rule-fc-bars .bar .will { background: var(--sm-c1); }
  .rule-fc-bars .num { font-variant-numeric: tabular-nums; text-align: right; }
  .center { text-align: center; padding: 48px 16px; }
  .spinner {
    width: 28px;
    height: 28px;
    border: 3px solid var(--divider-color);
    border-top-color: var(--primary-color);
    border-radius: 50%;
    animation: spin 0.9s linear infinite;
    display: inline-block;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  ha-icon { --mdc-icon-size: 22px; }

  .linklike {
    background: none;
    border: none;
    padding: 0;
    font: inherit;
    /* actions look like links: touch screens have no hover to give them away */
    color: var(--sm-accent-text);
    text-align: left;
    cursor: pointer;
  }
  .linklike:hover { text-decoration: underline; }
  .status.activity-link { display: inline-flex; align-items: center; gap: 4px; }
  .status.activity-link ha-icon { --mdc-icon-size: 16px; }
  .status.activity-link[aria-current="page"] { color: var(--sm-accent-text); font-weight: 500; }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
  .chips .tag { margin-left: 0; }
  .tagbtn { border: none; cursor: pointer; font: inherit; font-size: 12px; }
  svg.chart.window { cursor: crosshair; touch-action: pan-y; user-select: none; }
  .list-row code { overflow-wrap: anywhere; }
  .facet-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 4px 0 8px; }
  .facet-bar .spacer { flex: 1; }
  details.more-hint { margin: -4px 0 8px; }
  details.hog-names { margin: 2px 0 0; }
  details.more-hint > summary, details.hog-names > summary {
    cursor: pointer;
    color: var(--sm-accent-text);
    width: fit-content;
  }
  details.more-hint p { margin: 6px 0 0; }
  .table-scroll { overflow-x: auto; }
  .window-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  .window-bar .spacer { flex: 1; }
  .raw-list { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
  .raw-row { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; padding: 4px 0; border-bottom: 1px solid var(--divider-color); }
  .raw-row details { grid-column: 1 / -1; }
  .raw-row pre { max-height: 240px; overflow: auto; font-size: 12px; background: var(--secondary-background-color); padding: 8px; border-radius: 6px; margin: 4px 0; }
  .raw-table { width: 100%; border-collapse: collapse; font-size: 13px; margin: 8px 0; }
  .raw-table th, .raw-table td { padding: 3px 6px; border-bottom: 1px solid var(--divider-color); text-align: left; }
  .raw-table .num { text-align: right; font-variant-numeric: tabular-nums; }
  .facets { margin-top: -4px; }
  .facets select { max-width: 180px; }
  svg.treemap { width: 100%; height: auto; display: block; margin-bottom: 4px; }
  /* the Database tab: a finding on top, the size with its map, two charts beside each other */
  .card.db-look { border-color: var(--warning-color, #ffa600); padding-block: 0; }
  .card.db-look.bad { border-color: var(--error-color, #db4437); }
  .db-look > :first-child { border-top: 0; }
  .db-look section.setting .fold-toggle > ha-icon, .db-look .set-row > ha-icon, .db-look .set-link > ha-icon { color: var(--warning-color, #ffa600); }
  .db-look.bad #sec-health .fold-toggle > ha-icon { color: var(--error-color, #db4437); }
  .setting .warn-text.bad { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); }
  .db-kpis { display: flex; align-items: center; gap: 24px; }
  .db-kpis .kpis { flex: 1; min-width: 0; }
  .db-again { display: inline-flex; align-items: center; gap: 8px; flex: none; text-align: start; }
  .db-again ha-icon { --mdc-icon-size: 20px; flex: none; }
  .db-again .spinner { width: 18px; height: 18px; border-width: 2px; }
  .db-again .when { display: block; font-size: 12px; font-weight: 400; }
  .db-head .more-hint { margin: 8px 0 0; }
  .fill > .db-head { margin-bottom: 20px; }
  @media (max-width: 600px) {
    .db-kpis { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 12px; align-items: end; }
    .db-kpis .kpis { display: contents; }
    .db-kpis .kpi:first-child .v { font-size: 28px; line-height: 30px; }
    .db-again { justify-self: start; }
  }
  .db-charts, .long-two { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: var(--sm-gap); }
  .long-two { align-items: start; }
  .db-charts .fold-head { align-items: baseline; }
  .db-charts p { margin: 8px 0 0; }
  .db-charts b.chart-value { font-size: 20px; font-weight: 500; }
  .chart-more { display: flex; align-items: center; gap: 4px; width: fit-content; min-height: 44px; margin-top: 4px; }
  .fill-dot { flex: none; align-self: center; width: 12px; height: 12px; border-radius: 3px; background: var(--sm-free); }
  .big-row .tag { margin-inline-start: 0; }
  .big-bar { display: block; height: 4px; margin-top: 6px; border-radius: 2px; background: var(--sm-free); overflow: hidden; }
  .big-bar i { display: block; height: 100%; background: var(--sm-c1, var(--primary-color)); }
  .big-all { width: 100%; margin-top: 12px; }
  .page-back { display: inline-flex; align-items: center; gap: 6px; min-height: 44px; align-self: flex-start; }
  .page-title:focus { outline: none; }
  div#sec-influx { display: grid; gap: var(--sm-gap); }
  #sec-influx:focus { outline: none; }
  .long-state .long-open { margin-top: 16px; }
  .long-state .influx-spans { margin-block: 16px; }
  .setting details.more-hint { margin-top: 8px; }
  .setting > div > .influx-block:first-child { border-top: 0; margin-top: 0; padding-top: 0; }
  /* 2.0: what fills the database, the map beside the device it shows */
  section.card.fill .crumbs { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 13px; margin: 0 0 10px; }
  .fill-grid { display: grid; grid-template-columns: minmax(0, 3fr) minmax(260px, 2fr); gap: 16px; align-items: start; }
  @media (max-width: 860px) { .fill-grid { grid-template-columns: minmax(0, 1fr); } }
  svg.treemap.big .tm-label { font-size: 15px; font-weight: 600; }
  svg.treemap.big .tm-sub { font-size: 14px; }
  svg.treemap.big g.tm.more rect { fill: var(--sm-free); }
  svg.treemap.big g.tm-text { pointer-events: none; color: var(--secondary-text-color); }
  svg.treemap.big g.tm.on rect { stroke: var(--primary-text-color); stroke-width: 3; }
  svg.treemap.big g.tm:focus-visible { outline: none; }
  /* the text colour: a ring in the accent colour vanishes on the blue tile */
  svg.treemap.big g.tm:focus-visible rect { stroke: var(--primary-text-color); stroke-width: 4; stroke-dasharray: 6 3; }
  .fill-sheet { border-radius: var(--sm-radius); background: var(--secondary-background-color, rgba(127, 127, 127, 0.06)); padding: 16px; min-width: 0; }
  .fill-sheet h3 { margin: 0 0 10px; font-size: 16px; font-weight: 500; }
  .fill-sheet .sheet-title { margin: 2px 0 12px; font-size: 20px; font-weight: 400; overflow-wrap: anywhere; }
  .fill-sheet .kpis.small { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px; }
  .fill-sheet .kpis.small .v { font-size: 18px; }
  .fill-sheet .btn.primary { margin: 4px 0 8px; }
  ol.fill-top, ul.fill-ents { list-style: none; margin: 0; padding: 0; }
  ol.fill-top li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; padding: 8px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  ol.fill-top li .bar { flex-basis: 100%; height: 6px; border-radius: 3px; background: var(--sm-free); overflow: hidden; }
  ol.fill-top li .bar div { height: 100%; background: var(--sm-c1, var(--primary-color)); }
  @media (max-width: 600px) {
    ol.fill-top li .bar { display: none; }
    ol.fill-top li { flex-wrap: nowrap; align-items: center; min-height: 44px; padding: 0; }
    ol.fill-top li > .linklike, ol.fill-top li > span:not(.small, .spacer) { min-width: 0; overflow-wrap: anywhere; text-align: start; }
    ol.fill-top li > .spacer { flex: 1; }
    ol.fill-top li > .small, ol.fill-top li > b { white-space: nowrap; }
  }
  ul.fill-ents li { padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); display: flex; flex-direction: column; gap: 6px; }
  ul.fill-ents li.changed { box-shadow: inset 3px 0 0 var(--primary-color); padding-left: 8px; }
  ul.fill-ents li .row { gap: 8px; align-items: center; }
  ul.fill-ents li .chips:empty { display: none; }
  svg.treemap .tm { cursor: pointer; }
  svg.treemap .tm:hover rect { opacity: 0.85; }
  svg.treemap .tm-label { font-size: 12px; font-weight: 600; pointer-events: none; }
  svg.treemap .tm-sub { font-size: 12px; pointer-events: none; }
  ul.changes { max-height: 220px; overflow: auto; margin: 4px 0 8px; padding-left: 18px; font-size: 14px; }
  .segmented {
    display: inline-flex;
    border: 1px solid var(--divider-color);
    border-radius: 18px;
    overflow: hidden;
  }
  .segmented button {
    font: inherit;
    font-size: 13px;
    background: transparent;
    color: var(--primary-text-color);
    border: none;
    padding: 0 14px;
    height: 32px;
    cursor: pointer;
  }
  .segmented button + button { border-left: 1px solid var(--divider-color); }
  .segmented button[aria-selected="true"], .segmented button[aria-pressed="true"] {
    background: color-mix(in srgb, var(--primary-color) 16%, transparent);
    color: var(--sm-accent-text);
    font-weight: 500;
  }
  .restline {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 12px;
    margin-top: 8px;
    border-radius: 8px;
    background: var(--sm-box);
    font-size: 13px;
    color: var(--secondary-text-color);
  }
  .restline span { flex: 1; }
  .group { padding: 10px 0; border-top: 1px solid var(--divider-color); }
  .group:first-of-type { border-top: none; }
  .group-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .group-toggle { display: inline-flex; gap: 6px; align-items: baseline; }
  .chev { width: 12px; display: inline-block; color: var(--secondary-text-color); }
  .chart { width: 100%; height: auto; display: block; }
  .sheet-scrim { justify-content: flex-end; align-items: stretch; padding: 0; }
  .sheet {
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    width: min(480px, 100%);
    height: 100%;
    overflow: auto;
    padding: 20px 24px 32px;
    box-shadow: -8px 0 32px rgba(0, 0, 0, 0.25);
    box-sizing: border-box;
  }
  @media (max-width: 600px) {
    .sheet-scrim { align-items: flex-end; }
    .sheet { height: 88vh; border-radius: 20px 20px 0 0; padding: 16px 16px 32px; }
  }
  /* always there: the way out must not be a long scroll away */
  .sheet-head { display: flex; align-items: flex-start; gap: 12px; margin: -20px -24px 16px; padding: 20px 24px 16px; position: sticky; top: -20px; z-index: 2; background: var(--card-background-color, #fff); }
  @media (max-width: 600px) { .sheet-head { margin: -16px -16px 16px; padding: 16px; top: -16px; } }
  .card.bk-list .plan .tag { white-space: normal; }
  .sheet-head > div { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .sheet-head h2 { margin: 0; font-size: 20px; font-weight: 400; }
  .sheet h3 { margin: 0 0 8px; font-size: 16px; font-weight: 500; }
  .sheet section { margin-top: 12px; padding: 14px; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); border-radius: 14px; }
  .sheet section p { margin: 8px 0 0; }
  .sheet section > details { margin-top: 8px; }
  .ds-top h3 { display: flex; align-items: center; gap: 10px; margin: 0; font-size: 18px; overflow-wrap: anywhere; }
  .ds-top h3 ha-icon { flex: none; }
  .sheet section.ds-top.advise { border-color: var(--info-color, #039be5); background: color-mix(in srgb, var(--info-color, #039be5) 8%, transparent); }
  .sheet section.ds-top.good { border-color: var(--success-color, #43a047); background: color-mix(in srgb, var(--success-color, #43a047) 10%, transparent); }
  .sheet section.ds-top.planned, .sheet section.ds-top.conflict { border-color: var(--warning-color, #ffa600); background: color-mix(in srgb, var(--warning-color, #ffa600) 10%, transparent); }
  .ds-top .btn { margin-top: 12px; }
  .ds-top.advise .muted, .ds-top.conflict .muted { color: var(--primary-text-color); }
  .ds-sizes { display: grid; grid-template-columns: auto 1fr auto; gap: 8px 10px; align-items: center; margin-top: 12px; font-size: 14px; }
  .ds-sizes i { display: block; height: 16px; border-radius: 5px; background: var(--sm-c7); }
  .ds-sizes i.after { background: var(--success-color, #43a047); }
  .sheet .kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .sheet .kpi .v { font-size: 18px; overflow-wrap: anywhere; }
  .ds-more > summary { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 6px 0; cursor: pointer; list-style: none; }
  .ds-more > summary::-webkit-details-marker { display: none; }
  .ds-more > summary ha-icon { flex: none; color: var(--secondary-text-color); }
  .ds-more > summary .txt { flex: 1; min-width: 0; }
  .ds-more > summary .txt > span { display: block; }
  .ds-more > summary .val { text-align: end; overflow-wrap: anywhere; max-width: 40%; }
  .ds-more > summary .go { color: var(--secondary-text-color); }
  .ds-more[open] > summary .go { transform: rotate(90deg); }
  .sheet section > details.ds-more { margin: 0; }
  .sheet section > details.ds-more + details.ds-more { border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); }
  .ds-body { padding: 0 0 14px; }
  .ds-body > .btn { margin-top: 10px; }
  .ds-body > :first-child { margin-top: 0; }
  .spark { display: flex; align-items: flex-end; gap: 3px; height: 64px; }
  .spark > div { flex: 1; background: var(--sm-c1); opacity: 0.55; border-radius: 2px 2px 0 0; min-height: 0; }
  .spark > div.today { opacity: 1; }
  .spark.hours { height: 48px; gap: 2px; }
  .hours-axis { display: flex; justify-content: space-between; margin-top: 2px; }
  .attr { display: flex; align-items: center; gap: 8px; padding: 4px 0; border-bottom: 1px solid var(--divider-color); }
  .usage { list-style: none; padding: 0; margin: 0; }
  .usage li { display: flex; align-items: flex-start; gap: 12px; margin: 8px 0; }
  .usage li > span { min-width: 0; overflow-wrap: anywhere; }
  .usage li ha-icon { flex: none; color: var(--secondary-text-color); }
  table.noselect td.c-ent { padding-left: 0; }
  .sheet select { width: 100%; }
  .attr .spacer { flex: 1; }
  h3.sub { margin: 16px 0 8px; font-size: 13px; font-weight: 500; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: 0.04em; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 14px; }
  .field.toggle { flex-direction: row; align-items: flex-start; gap: 10px; }
  .field input[type="number"], .field input[type="text"], .field input[type="password"] {
    font: inherit; font-size: 14px; height: 36px; padding: 0 10px; border-radius: 8px;
    border: 1px solid var(--divider-color); background: var(--card-background-color, #fff);
    color: var(--primary-text-color); width: 100%; box-sizing: border-box;
  }
  .field input[type="number"] { width: 110px; }
  .field input[type="checkbox"] { width: 18px; height: 18px; margin-top: 2px; }
  .field input:disabled { opacity: 0.55; }
  .group-head .spacer { flex: 1; }
  .tagx {
    border: none; background: none; cursor: pointer; color: inherit; font-size: 12px;
    /* a finger-sized target around a small cross */
    min-width: 24px; min-height: 24px; padding: 0 0 0 4px; margin: -4px -6px -4px 0;
  }
  @media (pointer: coarse) { .tagx { min-width: 44px; min-height: 44px; margin: -14px -16px -14px -6px; } }
  .check { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--divider-color); }
  .check:last-child { border-bottom: none; }
  .check .txt { flex: 1; min-width: 0; }
  .check ha-icon { flex: none; --mdc-icon-size: 22px; }
  .check.ok ha-icon { color: var(--success-color, #43a047); }
  .check.warning ha-icon { color: var(--warning-color, #ffa600); }
  .check.error ha-icon { color: var(--error-color, #db4437); }
  .check.info ha-icon, .check.unknown ha-icon { color: var(--secondary-text-color); }
  .check .btn, .check .hide-check { flex: none; }
  .check .hide-check { min-height: 40px; padding: 0 8px; }
  .check.hidden-note ha-icon { color: var(--secondary-text-color); }
  /* on a phone the action goes under the text, which keeps its width */
  @media (max-width: 600px) {
    .check { flex-wrap: wrap; }
    .check .txt { flex-basis: calc(100% - 34px); }
    .check > .btn { margin-left: 34px; }
    .check > .hide-check:first-of-type { margin-left: 34px; }
    .check > .btn + .hide-check { margin-left: 0; }
  }
  ul.writers li { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: center; justify-content: space-between; }
  .progress-row { display: flex; align-items: center; gap: 12px; margin-top: 12px; flex-wrap: wrap; }
  .progress { flex: 1; min-width: 120px; height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
  .progress > div { height: 100%; background: var(--primary-color); transition: width 0.4s ease; }
  ul.safety { margin: 4px 0 8px; padding-left: 20px; }
  ul.safety li.bad { color: color-mix(in srgb, var(--error-color, #db4437) 78%, var(--primary-text-color, #212121)); }
  .check-line { display: flex; gap: 10px; align-items: flex-start; margin-top: 12px; cursor: pointer; }
  .check-line input { width: 18px; height: 18px; margin-top: 2px; }
  .btn:disabled { opacity: 0.5; cursor: default; }
  .hint { color: var(--secondary-text-color); margin-top: 2px; }
  .hint::before { content: "💡 "; }
  h2.wrap { flex-wrap: wrap; row-gap: 2px; }
  @media (max-width: 600px) {
    h2.wrap .spacer { flex-basis: 100%; height: 0; }
  }
  @media (max-width: 600px) {
    .list-row.kind-row { grid-template-columns: 1fr; gap: 6px; }
    .list-row.kind-row select { width: 100%; }
    /* switched-off left-overs: name and size side by side, the button below */
    .list-row.so-row { grid-template-columns: minmax(0, 1fr) auto; row-gap: 4px; }
    .list-row.so-row > div:last-child { grid-column: 1 / -1; }
  }
  .dead-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0; }
  ul.dead-list { list-style: none; margin: 0; padding: 0; max-height: 360px; overflow: auto; }
  ul.dead-list .check-line { margin-top: 8px; }
  .tpl-attrs { margin: 4px 0 10px; }
  .tpl-attrs .check-line { margin-top: 6px; }
  .include-notes { padding-left: 18px; margin: 4px 0 8px; }
  .include-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 7.5em; gap: 8px; align-items: baseline; padding: 4px 0; border-bottom: 1px solid var(--divider-color, #e0e0e0); }
  .include-row .linklike { text-align: left; overflow-wrap: anywhere; }
  .include-row code { overflow-wrap: anywhere; }
  .include-row .num { text-align: right; }
  @media (max-width: 600px) { .include-row { grid-template-columns: minmax(0, 1fr) 7.5em; } .include-row code { grid-column: 1 / -1; grid-row: 2; } }
  .include-notes li { margin: 3px 0; }
  .hand-step p { margin: 0 0 8px; }
  .hand-step p:last-child { margin-bottom: 0; }
  .hand-step pre { overflow: auto; background: var(--secondary-background-color, #f5f5f5); padding: 8px; border-radius: 6px; font-size: 13px; margin: 0 0 8px; user-select: all; }
  .include-yaml pre { max-height: 240px; overflow: auto; background: var(--secondary-background-color, #f5f5f5); padding: 8px; border-radius: 6px; font-size: 12px; }
  .tpl-direct { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--divider-color, #e0e0e0); }
  .tpl-out pre {
    background: var(--secondary-background-color, #f5f5f5); padding: 10px; border-radius: 8px;
    overflow: auto; font-size: 12px; line-height: 1.4; max-height: 320px; white-space: pre;
  }
  .tpl-steps { padding-left: 20px; }
  .tpl-steps li { margin: 4px 0; }
  .warn-text { color: color-mix(in srgb, var(--warning-color, #c77700) 55%, var(--primary-text-color, #212121)); }
  .explorer-roots { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
  .crumbs { margin: 8px 0 2px; overflow-wrap: anywhere; }
  .explorer { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; }
  .explorer-list { flex: 1; min-width: 240px; }
  .explorer-row { display: grid; grid-template-columns: 10px minmax(0, 1fr) 30% 80px; gap: 8px; align-items: center; padding: 3px 0; }
  .explorer-row .linklike { text-align: left; overflow-wrap: anywhere; }
  .explorer-row .bar { height: 6px; background: var(--divider-color, #e0e0e0); border-radius: 3px; overflow: hidden; }
  .explorer-row .bar span { display: block; height: 100%; background: var(--primary-color, #03a9f4); }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
  .scan-progress { gap: 12px; flex-wrap: wrap; margin: 8px 0; }
  .addon-row { padding: 8px 0; border-top: 1px solid var(--divider-color, #e0e0e0); }
  .card.apps > h2 + p { margin: 4px 0 8px; }
  .addon-row .t { display: flex; align-items: center; gap: 8px; overflow-wrap: anywhere; }
  .addon-row .t .spacer { flex: 1; }
  .addon-row .num { font-weight: 500; white-space: nowrap; }
  .addon-row .bar { display: block; height: 8px; margin-top: 4px; background: color-mix(in srgb, var(--secondary-text-color, #727272) 22%, transparent); border-radius: 4px; overflow: hidden; }
  .addon-row .bar span { display: block; height: 100%; border-radius: 4px; background: var(--sm-c2, var(--primary-color, #03a9f4)); }
  .addon-row.left { display: flex; gap: 12px; align-items: center; margin-top: 8px; }
  .addon-row.left ha-icon { color: var(--warning-color, #ffa600); flex: none; }
  .addon-row.left .txt { flex: 1; min-width: 0; }
  label.typed { display: block; margin: 12px 0 4px; }
  label.typed input { display: block; box-sizing: border-box; min-height: 44px; margin-top: 6px; padding: 8px; font-size: 16px; width: 8em;
    border: 1px solid var(--divider-color, #ccc); border-radius: 6px; background: var(--card-background-color); color: var(--primary-text-color); }
  ul.group-members { margin: 6px 0 0; padding-left: 18px; max-height: 220px; overflow: auto; font-size: 13px; }
  /* the statistics problems are few (at most a handful, then "More"): never cut off */
  ul.group-members.copy-places { max-height: none; overflow: visible; }
  ul.group-members.copy-places .old { font-weight: 500; }
  svg.heatmap { width: 100%; height: auto; display: block; margin: 8px 0; }
  svg.heatmap .heat-cell { fill: var(--primary-color, #03a9f4); cursor: pointer; }
  svg.heatmap .heat-cell:hover { stroke: var(--primary-text-color); stroke-width: 1; }
  svg.heatmap .heat-cell.peak { stroke: var(--primary-text-color); stroke-width: 2; }
  /* no data: an outline only, so it never reads as "little" in either theme */
  svg.heatmap .heat-none { fill: none; stroke: var(--secondary-text-color, #727272); stroke-width: 1; stroke-dasharray: 2 2; opacity: 0.6; }
  svg.heatmap .heat-cursor { fill: none; stroke: var(--primary-text-color); stroke-width: 2; pointer-events: none; }
  svg.heatmap:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
  .heat-scale { display: inline-flex; align-items: center; gap: 4px; color: var(--secondary-text-color, #727272); flex-wrap: wrap; }
  .heat-scale .sw { display: inline-block; width: 14px; height: 14px; border-radius: 2px; background: var(--primary-color, #03a9f4); }
  .heat-scale .sw.none { background: none; border: 1px dashed var(--secondary-text-color, #727272); opacity: 0.8; margin-left: 10px; }
  svg.heatmap text { font-size: 11px; fill: var(--secondary-text-color); }
  .heat-foot { margin-top: 4px; gap: 8px; flex-wrap: wrap; }
  fieldset.move-pick { border: none; padding: 0; margin: 8px 0; display: flex; flex-direction: column; gap: 6px; max-height: 40vh; overflow: auto; }
  fieldset.move-pick legend { padding: 0; margin-bottom: 4px; }
  fieldset.move-pick label { display: flex; gap: 8px; align-items: flex-start; cursor: pointer; }
  fieldset.move-pick input { margin-top: 3px; }
  .card.bk-plan h2 { margin: 0 0 8px; }
  .card.bk-plan p { margin: 0 0 4px; }
  .bk-plan ul, .dialog ul.places { list-style: none; margin: 0; padding: 0; }
  .bk-plan ul.reach { margin-bottom: 12px; }
  .bk-plan ul.reach li { margin: 2px 0; font-weight: 500; }
  .bk-plan .rows > li, .dialog ul.places > li { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .bk-plan .rows .txt, .dialog ul.places .txt { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .bk-plan .rows .btn, .dialog ul.places .btn { flex: none; }
  .bk-plan ha-icon { flex: none; align-self: flex-start; color: var(--secondary-text-color, #727272); }
  .dialog-links { display: flex; flex-wrap: wrap; gap: 4px 8px; margin: 8px 0 0 -12px; }
  .thin-preview { min-height: 48px; }
  .thin-title { font-weight: 500; margin: 8px 0 6px; }
  .thin-numbers { display: flex; gap: 10px; }
  .thin-numbers label { flex: 1 1 0; min-width: 0; text-align: center; }
  .thin-numbers label span { display: block; margin-bottom: 4px; }
  .thin-numbers input[type="number"] { width: 100%; height: 44px; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.5)); border-radius: 8px; background: transparent; color: inherit; box-sizing: border-box; text-align: center; font-size: 18px; }
  .switch-line { display: flex; align-items: center; gap: 12px; min-height: 44px; margin: 4px 0 8px; font-weight: 500; cursor: pointer; }
  .switch-line span { flex: 1; }
  .switch-line input[type="checkbox"] { appearance: none; flex: none; margin: 0; width: 44px; height: 24px; border-radius: 12px; background: #757575; position: relative; cursor: pointer; }
  .switch-line input[type="checkbox"]::after { content: ""; position: absolute; top: 3px; inset-inline-start: 3px; width: 18px; height: 18px; border-radius: 50%; background: #fff; }
  .switch-line input[type="checkbox"]:checked { background: var(--sm-accent-text, #00708f); }
  .switch-line input[type="checkbox"]:checked::after { inset-inline-start: 23px; }
  .small-field input[type="number"] { width: 90px; min-height: 40px; box-sizing: border-box; }
  .small-apps { margin: 8px 0; }
  .small-apps summary { cursor: pointer; padding: 6px 0; }
  .small-field { display: flex; gap: 8px 16px; align-items: center; justify-content: space-between; flex-wrap: wrap; margin: 8px 0; }
  .influx-row { gap: 8px 12px; margin: 8px 0; }
  .influx-row .txt { flex: 1 1 260px; min-width: 0; }
  .influx-kpis .kpi { align-self: start; }
  .influx-flow { display: flex; align-items: center; gap: 12px; margin: 8px 0 16px; }
  .influx-flow .end { flex: 0 0 88px; display: flex; flex-direction: column; align-items: center; gap: 4px; text-align: center; font-size: 13px; }
  .influx-flow .end ha-icon { --mdc-icon-size: 32px; color: var(--sm-accent-text); }
  .influx-flow .link { flex: 1; min-width: 0; text-align: center; }
  .influx-flow .pipe { height: 8px; border-radius: 4px; background: var(--sm-free); overflow: hidden; }
  .influx-flow .pipe i { display: block; height: 100%; background: var(--sm-c1); transition: width 0.4s ease; }
  .influx-flow.ok .pipe i { background: var(--success-color, #43a047); }
  .influx-flow.bad .pipe { background: repeating-linear-gradient(90deg, var(--warning-color, #ffa600) 0 8px, transparent 8px 16px); }
  .influx-flow.off .pipe { background: repeating-linear-gradient(90deg, var(--sm-free) 0 8px, transparent 8px 16px); }
  .influx-flow .state { display: inline-flex; align-items: center; justify-content: center; gap: 4px; margin-top: 6px; font-size: 13px; font-weight: 500; }
  .influx-flow .state ha-icon { --mdc-icon-size: 18px; }
  .influx-again { margin: 0 0 16px; }
  .graf-flow { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; max-width: 480px; margin: 8px auto 16px; }
  .graf-flow .end { flex: 0 0 76px; display: flex; flex-direction: column; align-items: center; gap: 4px; text-align: center; font-size: 13px; }
  .graf-flow .end ha-icon { --mdc-icon-size: 32px; color: var(--sm-accent-text); }
  .graf-flow .end.off b { font-weight: 400; color: var(--secondary-text-color); }
  .graf-flow .end.off ha-icon { color: var(--secondary-text-color); }
  .graf-flow > i { flex: 1; height: 4px; margin-top: 14px; border-radius: 2px; background: repeating-linear-gradient(90deg, var(--secondary-text-color) 0 6px, transparent 6px 12px); }
  .graf-flow > i.on { background: var(--success-color, #43a047); }
  .graf-chart { display: block; width: 100%; height: 320px; margin: 0 0 16px; border: 1px solid var(--divider-color); border-radius: 8px; box-sizing: border-box; }
  .graf-rights { margin: 12px 0; }
  .graf-entity ha-icon { --mdc-icon-size: 20px; }
  dialog.graf-view { width: 100vw; height: 100vh; height: 100dvh; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; box-sizing: border-box; background: var(--card-background-color, #fff); color: var(--primary-text-color); }
  dialog.graf-view[open] { display: flex; flex-direction: column; }
  .graf-bar { display: flex; align-items: center; gap: 12px; padding: 8px 16px; padding-top: calc(8px + env(safe-area-inset-top, 0px)); }
  dialog.graf-view iframe { flex: 1; width: 100%; border: 0; }
  .setup-found { align-items: flex-start; }
  .influx-head.plain ha-icon { color: var(--secondary-text-color); }
  .setup-found span { overflow-wrap: anywhere; }
  .setup-way { border: 1px solid var(--divider-color); border-radius: 12px; padding: 12px 16px 16px; margin: 0 0 16px; }
  .setup-way h3 { display: flex; align-items: center; gap: 12px; margin: 0; font-size: 16px; font-weight: 500; }
  .setup-way h3 .small { margin-inline-start: auto; font-weight: 400; }
  .setup-way h3 ha-icon.good { color: var(--success-color, #43a047); }
  .setup-form { max-width: 640px; }
  .more-hint > summary.small { min-height: 24px; line-height: 24px; }
  .setup-form .setup-main { width: 100%; justify-content: center; min-height: 48px; margin: 8px 0; }
  .setup-option { display: flex; align-items: center; gap: 12px; min-height: 48px; padding: 4px 0; cursor: pointer; }
  .setup-option input[type="radio"] { appearance: none; flex: none; box-sizing: border-box; width: 20px; height: 20px; margin: 0 2px; border: 2px solid var(--secondary-text-color); border-radius: 50%; cursor: pointer; }
  .setup-option input[type="radio"]:checked { border: 6px solid var(--sm-accent-text, #00708f); }
  .setup-form .spinner { width: 16px; height: 16px; border-width: 2px; vertical-align: text-bottom; }
  .setup-option > span { min-width: 0; overflow-wrap: anywhere; }
  .setup-option .small { display: block; }
  .setup-only { margin: 8px 0; overflow-wrap: anywhere; }
  .setup-only .small { display: block; }
  .setup-agree p { margin: 8px 0; }
  .setup-full ha-icon { --mdc-icon-size: 20px; vertical-align: text-bottom; }
  .setup-search[aria-disabled="true"] { opacity: 0.6; cursor: default; }
  .setup-address.inset { margin-inline-start: 36px; }
  .setup-address .influx-field { margin-top: 4px; }
  .setup-search { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; }
  .setup-search ha-icon { --mdc-icon-size: 20px; }
  .setup-run .setup-choose.linklike { margin-inline-start: 16px; }
  .setup-run h3 { margin: 16px 0 0; font-size: 16px; font-weight: 500; }
  .setup-list, .setup-run ol { list-style: none; margin: 0; padding: 0; font-size: 14px; }
  .setup-list li, .setup-copy { display: flex; align-items: center; gap: 12px; min-height: 48px; padding: 8px 0; border-top: 1px solid var(--divider-color); font-size: 14px; }
  .setup-list .what, .setup-copy .what { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .setup-list .what .small, .setup-copy .what .small { display: block; }
  .setup-copy { margin: 0; font-weight: 400; }
  .setup-list ha-icon, .setup-copy ha-icon { flex: none; color: var(--secondary-text-color); }
  .setup-run { margin: 0 0 16px; }
  .setup-run .banner { margin: 12px 0; }
  .setup-run li { display: flex; align-items: center; gap: 12px; min-height: 44px; }
  .setup-run li.open { color: var(--secondary-text-color); }
  .setup-run li.now { font-weight: 500; }
  .setup-run li.done ha-icon { color: var(--success-color, #43a047); }
  .setup-run li.now ha-icon { color: var(--sm-accent-text); }
  .setup-run li.bad ha-icon { color: var(--warning-color, #ffa600); }
  .influx-made { display: flex; gap: 10px; align-items: flex-start; margin: 8px 0; font-size: 14px; }
  .influx-made ha-icon { --mdc-icon-size: 20px; flex: none; color: var(--sm-accent-text); }
  .influx-size .v { font-size: 24px; }
  .influx-block { border-top: 1px solid var(--divider-color); margin-top: 16px; padding-top: 12px; }
  .influx-block .cap, .influx-sparse .switch-line { font-size: 16px; font-weight: 500; }
  .influx-sparse .switch-line { margin: 0; }
  .influx-block > p { margin: 4px 0 8px; }
  .influx-bars { display: grid; grid-template-columns: auto minmax(60px, 1fr) auto; gap: 8px 12px; align-items: center; margin: 12px 0; font-size: 14px; }
  .influx-bars .track { height: 14px; border-radius: 4px; background: var(--sm-free); overflow: hidden; }
  .influx-bars i { display: block; height: 100%; }
  .influx-bars i.now { background: var(--sm-c1); }
  .influx-bars i.less { background: var(--success-color, #43a047); }
  #detail-influx:focus, #detail-retention:focus { outline: none; }
  /* below the title of the sheet, which stays in place */
  #detail-influx, #detail-retention { scroll-margin-top: 90px; }
  .refused-note { margin-top: 16px; }
  .influx-filters { scroll-margin-top: calc(var(--header-height, 56px) + 72px); }
  .refused-box { align-items: flex-start; margin: 8px 0; }
  .refused-box .txt, .refused-ok .txt { min-width: 0; overflow-wrap: anywhere; }
  .refused-box p, .refused-ok p { margin: 4px 0 8px; }
  .refused-ok { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; margin: 8px 0; border-radius: var(--sm-radius); background: color-mix(in srgb, var(--success-color, #43a047) 12%, var(--card-background-color, #fff)); border: 1px solid color-mix(in srgb, var(--success-color, #43a047) 50%, transparent); }
  .refused-ok > ha-icon { flex: none; color: var(--success-color, #43a047); }
  .refused-line { height: 12px; margin: 12px 0 4px; border-radius: 6px; overflow: hidden; background: repeating-linear-gradient(45deg, var(--warning-color, #c77700) 0 4px, transparent 4px 8px); }
  .refused-line i { display: block; height: 100%; background: var(--success-color, #43a047); }
  .refused-axis { display: flex; flex-wrap: wrap; justify-content: space-between; column-gap: 8px; }
  .refused-axis span { white-space: nowrap; }
  /* what the missing part is: a line of its own, a phone has no room between the two days */
  .refused-axis .gap { order: 1; flex-basis: 100%; white-space: normal; text-align: end; }
  .banner .refused-axis { color: inherit; }
  .refused-do { display: flex; flex-wrap: wrap; gap: 8px; }
  .influx-pick li.refused { padding: 12px 0; overflow-wrap: anywhere; }
  .influx-pick li.refused p { margin: 0 0 8px; }
  .influx-pick li.refused .name { font-size: 16px; font-weight: 500; text-align: start; }
  .refused-box .refused-do { margin: 8px 0; }
  .influx-pick li.refused:last-child { border-bottom: none; }
  .refused-ok .linklike { display: block; }
  .refused-look .linklike, .refused-ok .linklike, .refused-out .linklike, li.refused .linklike { min-height: 44px; }
  .refused-out ul { list-style: none; margin: 0; padding: 0; }
  .refused-out li { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 44px; }
  .influx-search { display: block; width: 100%; box-sizing: border-box; min-height: 44px; font-size: 16px; margin: 12px 0; }
  .influx-filters { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
  .influx-pick, .influx-pick ul { list-style: none; margin: 0; padding: 0; }
  .influx-pick { margin: 8px 0 12px; border-bottom: 1px solid var(--divider-color); }
  .influx-pick li { border-top: 1px solid var(--divider-color); margin: 0; }
  .influx-pick .dev > .btn { margin: 4px 0 12px 24px; }
  .dev-head { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 6px 0; border: 0; background: none; color: inherit; font: inherit; text-align: start; cursor: pointer; }
  .dev-head b { flex: 1; min-width: 0; overflow-wrap: anywhere; font-weight: 500; }
  .dev-head .tri { flex: none; width: 12px; color: var(--sm-accent-text); }
  .dev-head ha-icon { --mdc-icon-size: 24px; flex: none; color: var(--secondary-text-color); }
  .influx-pick ul .switch-line { padding-inline-start: 24px; }
  .influx-pick .switch-line, .influx-one.switch-line { min-height: 56px; padding-block: 6px; font-weight: 400; cursor: default; }
  .influx-pick .what, .influx-one .what { min-width: 0; overflow-wrap: anywhere; }
  .switch-line .what .name, .switch-line .what .why { display: block; }
  .switch-line .what .why { color: var(--secondary-text-color); }
  .switch-line .what .why.mine { color: var(--sm-accent-text); }
  .switch-line .why ha-icon { --mdc-icon-size: 16px; vertical-align: text-bottom; margin-inline-end: 4px; }
  .switch-line input[type="checkbox"]:disabled { opacity: 0.5; cursor: default; }
  .switch-line label.name { cursor: pointer; }
  .switch-line:has(input:disabled) label.name { cursor: default; }
  .influx-head { display: flex; gap: 12px; align-items: center; margin: 4px 0 16px; }
  .influx-head ha-icon { --mdc-icon-size: 28px; flex: none; color: var(--success-color, #43a047); }
  .influx-head.bad ha-icon { color: var(--warning-color, #ffa600); }
  .influx-head b { display: block; font-size: 16px; }
  .influx-sent { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 2px 12px; margin: 16px 0; }
  .influx-sent .big { font-size: 28px; font-weight: 400; }
  .influx-sent .track { flex: 1 0 100%; height: 14px; border-radius: 4px; background: var(--sm-free); overflow: hidden; margin-top: 4px; }
  .influx-sent i { display: block; height: 100%; background: var(--sm-c1); }
  .influx-facts { margin: 8px 0 16px; font-size: 14px; }
  .influx-facts > div { display: flex; justify-content: space-between; gap: 16px; padding: 8px 0; border-top: 1px solid var(--divider-color); }
  .influx-facts dt { color: var(--secondary-text-color); flex: none; }
  .influx-facts dd { margin: 0; text-align: end; min-width: 0; overflow-wrap: anywhere; }
  .influx-cap { display: block; margin: 16px 0 8px; font-size: 14px; }
  .influx-notes { list-style: none; margin: 0 0 16px; padding: 0; font-size: 14px; }
  .influx-notes li { display: flex; gap: 10px; padding: 4px 0; }
  .influx-notes span { min-width: 0; overflow-wrap: anywhere; }
  .influx-notes ha-icon { --mdc-icon-size: 20px; flex: none; color: var(--sm-accent-text); }
  .influx-spans { display: grid; grid-template-columns: auto minmax(60px, 1fr) auto; gap: 8px 12px; align-items: center; margin: 12px 0 16px; font-size: 13px; }
  .influx-spans .track { height: 14px; border-radius: 4px; background: var(--sm-free); overflow: hidden; display: flex; justify-content: flex-end; }
  .influx-spans i { display: block; height: 100%; background: var(--sm-c1); transition: width 0.4s ease; }
  .influx-spans i.influx { background: var(--sm-c3); }
  .influx-kpis { margin: 12px 0; }
  .arch-running .track { height: 8px; border-radius: 4px; background: var(--sm-free); overflow: hidden; margin: 8px 0; }
  .arch-running .track i { display: block; height: 100%; background: var(--sm-c1); transition: width 0.4s ease; }
  .arch-running, .arch-next { margin: 12px 0 16px; }
  .arch-running .spinner { width: 16px; height: 16px; border-width: 2px; vertical-align: text-bottom; }
  #sec-influx-archive .banner .txt { min-width: 0; }
  #sec-influx-archive .banner pre { color: inherit; background: none; border: 1px solid currentColor; white-space: pre-wrap; overflow-wrap: anywhere; }
  .arch-next p { margin: 0 0 8px; }
  .arch-all { margin: 0 0 12px; }
  .influx-step { display: flex; align-items: center; gap: 6px; }
  .influx-step i { width: 32px; height: 4px; border-radius: 2px; background: var(--sm-free); }
  .influx-step i.on { background: var(--sm-c1); }
  .influx-chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0; }
  .influx-chips > div { flex-basis: 100%; }
  .influx-share { margin: 12px 0; min-height: 30px; }
  .influx-share .bar { height: 10px; border-radius: 5px; margin: 0 0 6px; }
  .influx-share .bar > div { background: var(--sm-c3); transition: width 0.3s ease; }
  .field.influx-field { margin: 12px 0; }
  .field.influx-field input { font-size: 16px; }
  .dialog ul.influx-list { list-style: none; margin: 8px 0; padding: 0; }
  .influx-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; border-top: 1px solid var(--divider-color); padding: 4px 0; overflow-wrap: anywhere; }
  .influx-list .btn { flex: none; }
  .setup-daily { display: flex; gap: 8px; align-items: flex-start; cursor: pointer; margin: 8px 0; }
  /* easy to miss under a long warning: a frame of its own */
  .setup-daily.counted-yes {
    margin: 12px 0; padding: 12px; font-weight: 500; border-radius: 8px;
    border: 2px solid var(--warning-color, #ffa600);
    background: color-mix(in srgb, var(--warning-color, #ffa600) 12%, var(--card-background-color, #fff));
  }
  .dialog details > summary { cursor: pointer; }
  .dialog ul.rescue-list { max-height: 40vh; overflow: auto; margin: 0 0 8px; }
  .rescue-line { display: flex; align-items: flex-start; gap: 10px; margin: 10px 0; }
  .rescue-line ha-icon { flex: none; --mdc-icon-size: 20px; color: var(--secondary-text-color, #727272); }
  .rescue-line.ok ha-icon { color: var(--success-color, #43a047); }
  .rescue-line.warn-text ha-icon { color: inherit; }
  .rescue-line.small { gap: 6px; margin: 2px 0 0; }
  .rescue-line.small ha-icon { --mdc-icon-size: 16px; }
  .rescue-line b { margin-inline-start: 6px; }
  .rescue-progress { height: 8px; border-radius: 4px; margin: 8px 0 12px; }
  .rescue-strip { display: flex; gap: 2px; height: 24px; border-radius: 6px; overflow: hidden; margin: 14px 0 8px; }
  .rescue-strip i { flex: 1 1 0; min-width: 8px; }
  .rescue-strip .back, .rescue-legend .back { background: #1b7f75; }
  .rescue-strip .now, .rescue-legend .now { background: #0277a8; }
  .rescue-strip .gap, .rescue-legend .gap {
    background: repeating-linear-gradient(45deg, transparent 0 4px, var(--secondary-text-color, #727272) 4px 6px);
  }
  ul.rescue-legend { list-style: none; margin: 0 0 12px; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 16px; }
  .rescue-legend li { display: flex; align-items: center; gap: 6px; }
  .rescue-legend i { flex: none; width: 12px; height: 12px; border-radius: 3px; }
  .copy-tile.rescue-tile { background: color-mix(in srgb, var(--success-color, #43a047) 14%, transparent); }
  .copy-tile.rescue-tile ha-icon { color: var(--success-color, #43a047); }
  details.rescue-fold { border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  details.rescue-fold > summary { display: flex; align-items: center; gap: 10px; min-height: 44px; list-style: none; }
  details.rescue-fold > summary::-webkit-details-marker { display: none; }
  details.rescue-fold > summary::before { content: "▸"; width: 12px; }
  details.rescue-fold[open] > summary::before { content: "▾"; }
  details.rescue-fold > summary ha-icon { flex: none; --mdc-icon-size: 20px; color: var(--secondary-text-color, #727272); }
  details.rescue-fold > summary b { margin-inline-start: auto; }
  .rescue-source { display: flex; align-items: flex-start; gap: 12px; padding: 10px 0; }
  .rescue-source > span { min-width: 0; overflow-wrap: anywhere; }
  .rescue-source > span > span { display: block; }
  .rescue-source > span > .rescue-line { display: flex; }
  .rescue-source > ha-icon { flex: none; color: var(--secondary-text-color, #727272); }
  .dialog fieldset.rescue-sources { max-height: none; }
  .dialog fieldset.rescue-sources label.rescue-source { align-items: flex-start; }
  .rescue-more { padding-inline-start: 36px; }
  .dialog .rescue-more label { display: block; min-height: 0; margin-top: 8px; color: var(--secondary-text-color, #727272); }
  .rescue-more select, .rescue-more input {
    display: block; box-sizing: border-box; width: 100%; height: 44px; margin-top: 4px; padding: 0 12px; font: inherit; font-size: 14px; border-radius: 8px;
    border: 1px solid var(--secondary-text-color, #727272); color: var(--primary-text-color); background: var(--card-background-color, #fff);
  }
  .rescue-more input[aria-invalid] { border-color: var(--error-color, #db4437); }
  .rescue-ask { display: flex; align-items: flex-start; gap: 10px; padding: 12px 0; border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .rescue-ask > ha-icon { flex: none; margin-inline-start: 12px; --mdc-icon-size: 20px; color: var(--secondary-text-color, #727272); }
  .rescue-ask .btn { margin-top: 10px; }
  .dialog ul.rescue-olds { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(360px, 100%), 1fr)); gap: 0 32px; }
  .dialog ul.rescue-olds > li { margin: 0; padding: 12px 0; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .rescue-olds li > b { font-weight: 500; }
  .rescue-olds li > span, .rescue-to > span > span, .rescue-pick label > span > span { display: block; }
  .rescue-olds li > .btn { margin-top: 8px; }
  .rescue-olds li > .rescue-line { display: flex; margin-top: 6px; }
  .rescue-to { display: flex; align-items: center; gap: 10px; margin-top: 4px; }
  .rescue-to > ha-icon { flex: none; --mdc-icon-size: 20px; }
  .rescue-to > span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .rescue-to .linklike { min-height: 44px; flex: none; }
  .dialog fieldset.rescue-pick { max-height: none; }
  .rescue-pick label > span { min-width: 0; overflow-wrap: anywhere; }
  .rescue-back { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0 12px; }
  @media (pointer: coarse) {
    .dialog fieldset.move-pick label { min-height: 44px; }
    .dialog input[type="radio"] { width: 24px; height: 24px; margin: 0; flex: none; }
    .setup-option input[type="radio"] { width: 24px; height: 24px; }
    .setup-option input[type="radio"]:checked { border-width: 7px; }
  }
  @media (pointer: coarse) { fieldset.move-pick label, .setup-daily, .small-apps label { min-height: 40px; align-items: center; } }
  .dialog ul.setup-places { list-style: none; margin: 12px 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 8px; }
  .setup-places .btn { width: 100%; justify-content: flex-start; gap: 8px; border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3)); }
  .setup-places ha-icon { flex: none; --mdc-icon-size: 20px; }
  .setup-steps { margin: 8px 0 12px; padding-inline-start: 22px; }
  .setup-steps li { margin: 6px 0; }
  /* on a phone the actions go below the text: three columns leave the text a word wide */
  @media (max-width: 600px) {
    .list-row.orphan-line { grid-template-columns: minmax(0, 1fr) auto; }
    .list-row.orphan-line > .row { grid-column: 1 / -1; justify-content: flex-end; flex-wrap: wrap; }
    .list-row.hog-line { grid-template-columns: minmax(0, 1fr) auto; }
    .list-row.hog-line > .hog-actions { grid-column: 1 / -1; justify-content: flex-start; }
  }
  /* fingers: boxes to tick 24 px, their lines and the fields 44 px (after the rules above, which set the mouse sizes) */
  @media (pointer: coarse) {
    input[type="checkbox"], input[type="radio"], .check-line input, li.cl-item input[type="checkbox"],
    .field input[type="checkbox"], fieldset.move-pick input { width: 24px; height: 24px; margin: 0; flex: none; }
    .field input[type="number"], .field input[type="text"], .field input[type="password"], .small-field input[type="number"] { height: 44px; min-height: 44px; }
    fieldset.move-pick label, .setup-daily, .field.toggle, .stats-forever, .check .hide-check { min-height: 44px; align-items: center; }
    /* every folded line; .ds-more and .line are rows with a height of their own */
    :host details:not(.ds-more, .rescue-fold) > summary:not(.line) { padding-block: 15px; min-height: 14px; }
  }
`;
