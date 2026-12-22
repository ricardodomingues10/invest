export const $ = (q, el = document) => el.querySelector(q);
export const $$ = (q, el = document) => [...el.querySelectorAll(q)];
export const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
export const ui = { hidden: false };
const n = d => new Intl.NumberFormat("pt-PT", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" });
const f2 = n(2), f0 = n(0), f1 = n(1);
export const eur = (v, d = 2) => v == null ? "–" : ui.hidden ? "••• €" : (d ? f2 : f0).format(Math.abs(v) < .005 ? 0 : v) + " €";
export const sgn = (v, d = 2) => v == null ? "–" : (v > .004 && !ui.hidden ? "+" : "") + eur(v, d);
export const pct = (v, plus) => v == null ? "–" : (plus && v > 0 ? "+" : "") + f1.format(v * 100) + "%";
export const num = v => ui.hidden ? "•••" : new Intl.NumberFormat("pt-PT", { maximumFractionDigits: 4 }).format(v);
export const cls = v => v > .004 ? "pos" : v < -.004 ? "neg" : "";
export const day = s => s ? s.slice(8, 10) + "/" + s.slice(5, 7) + "/" + s.slice(0, 4) : "–";
export const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
export const parseNum = s => { s = String(s).trim().replace(/\s|€/g, ""); return Number(s.includes(",") ? s.replace(/\./g, "").replace(",", ".") : s); };

export async function api(path, opt = {}) {
  const headers = { "X-Invest": "1" };
  if (opt.json) { headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(opt.json); }
  let r;
  try { r = await fetch(path, { method: opt.method || "GET", body: opt.body, headers }); }
  catch { throw new Error("O servidor local não responde. Confirma se o «python -m invest» continua a correr."); }
  if (!r.ok) {
    const t = await r.text(); let m = t;
    try { const d = JSON.parse(t).detail; m = typeof d === "string" ? d : "Pedido inválido."; } catch {}
    throw new Error(m || "Erro " + r.status);
  }
  return (r.headers.get("content-type") || "").includes("json") ? r.json() : r.text();
}
let timer;
export function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(timer); timer = setTimeout(() => t.classList.remove("on"), 3800); }

const charts = new Set();
export function clearCharts() { charts.forEach(c => c.dispose()); charts.clear(); }
export function chart(el, option) {
  if (!el) return;
  const c = echarts.init(el), ink = css("--muted"), line = css("--line");
  const axis = a => ({ axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: line } }, ...a, axisLabel: { color: ink, fontSize: 12, hideOverlap: true, ...a.axisLabel } });
  const many = a => Array.isArray(a) ? a.map(axis) : axis(a);
  c.setOption({
    animation: false, textStyle: { fontFamily: "Public Sans, system-ui, sans-serif" }, grid: { left: 14, right: 14, top: 34, bottom: 4, containLabel: true },
    ...option, xAxis: many({ splitLine: { show: false }, ...option.xAxis }), yAxis: many({ ...option.yAxis }),
    legend: option.legend === false ? undefined : { left: 0, top: 0, itemWidth: 12, itemHeight: 8, itemGap: 18, icon: "roundRect", textStyle: { color: css("--ink") }, ...option.legend },
    tooltip: { trigger: "axis", confine: true, backgroundColor: css("--surface"), borderColor: line, textStyle: { color: css("--ink"), fontSize: 13 }, axisPointer: { lineStyle: { color: ink }, shadowStyle: { color: "rgba(125,145,140,.12)" } }, ...option.tooltip },
  });
  charts.add(c);
  return c;
}
addEventListener("resize", () => charts.forEach(c => c.resize()));
export const axisEur = v => ui.hidden ? "•••" : f0.format(v) + " €";

const ICON = {
  critical: '<path d="M8 1 15.5 15H.5Z" fill="var(--critical)"/><path d="M8 6v4M8 12v.8" stroke="#fff" stroke-width="1.7"/>',
  serious: '<path d="M8 1 15.5 15H.5Z" fill="var(--serious)"/><path d="M8 6v4M8 12v.8" stroke="#222" stroke-width="1.7"/>',
  warning: '<circle cx="8" cy="8" r="7" fill="var(--warning)"/><path d="M8 4v5M8 11v1" stroke="#222" stroke-width="1.7"/>',
  good: '<circle cx="8" cy="8" r="7" fill="var(--good)"/><path d="m4.8 8.2 2.2 2.3 4.2-4.6" fill="none" stroke="#fff" stroke-width="1.7"/>',
  info: '<circle cx="8" cy="8" r="7" fill="var(--info)"/><path d="M8 7v5M8 4v1.2" stroke="#fff" stroke-width="1.7"/>',
};
const LABEL = { critical: "Crítico", serious: "Importante", warning: "Atenção", good: "Positivo", info: "Informação" };
export const icon = l => `<svg width="16" height="16" viewBox="0 0 16 16" role="img" aria-label="${LABEL[l]}">${ICON[l]}</svg>`;

export const hbars = (rows, total) => {
  const max = Math.max(...rows.map(r => r.value), 1e-9);
  return `<div class="hbars">${rows.map(r => `<div class="row"><span title="${esc(r.name)}">${r.isin ? `<button class="link" data-isin="${esc(r.isin)}">${esc(r.name)}</button>` : esc(r.name)}</span><span class="t"><i style="width:${r.value / max * 100}%"></i></span><span>${eur(r.value, 0)} <span class="muted">${pct(r.value / total)}</span></span></div>`).join("")}</div>`;
};
const sorts = {};
/** Tabela ordenável. cols: [chave, rótulo, render(r), valor(r)] */
export function table(id, cols, rows, opt = {}) {
  const s = sorts[id] ||= { key: opt.sort, dir: -1 };
  const col = cols.find(c => c[0] === s.key);
  if (col) { const v = col[3] || (r => r[col[0]]); rows = [...rows].sort((a, b) => { const x = v(a), y = v(b); return (x == null) - (y == null) || (typeof x === "string" ? x.localeCompare(y, "pt") : x - y) * s.dir; }); }
  return `<div class="scroll"><table data-table="${id}"><thead><tr>${cols.map(c => `<th scope="col" class="${c[4] || ""}" ${s.key === c[0] ? `aria-sort="${s.dir > 0 ? "ascending" : "descending"}"` : ""}><button data-sort="${c[0]}">${c[1]}</button></th>`).join("")}</tr></thead>
  <tbody>${rows.map(r => `<tr>${cols.map(c => `<td class="${c[4] || ""}">${c[2](r)}</td>`).join("")}</tr>`).join("")}</tbody>${opt.foot || ""}</table></div>`;
}
export function resort(id, key) { const s = sorts[id]; s.dir = s.key === key ? -s.dir : -1; s.key = key; }
