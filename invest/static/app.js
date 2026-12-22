import { $, $$, esc, css, ui, eur, sgn, pct, num, cls, day, MONTHS, parseNum, api, toast, clearCharts, chart, axisEur, icon, hbars, table, resort } from "./util.js";

let S, view = "painel";
const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const opt = { range: "all", mode: "valor", positions: "open", dim: "position", irs: null, divYear: "all" };
const seg = (name, items) => `<div class="seg" role="group">${items.map(([v, l]) => `<button data-opt="${name}" data-val="${v}" aria-pressed="${String(opt[name]) === String(v)}">${l}</button>`).join("")}</div>`;
const facts = rows => `<dl class="facts">${rows.map(([t, v, s]) => `<div><dt>${t}</dt><dd>${v}${s ? ` <small>${s}</small>` : ""}</dd></div>`).join("")}</dl>`;
const title = p => `<button class="link" data-isin="${esc(p.isin)}">${esc(p.ticker)}</button><small>${esc(p.name)}</small>`;
const open = () => S.positions.filter(p => p.open);
const shift = (iso, d) => { const x = new Date(iso + "T12:00:00Z"); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10); };

function money(m) {
  const row = (t, v, note, b) => `<tr><td class="l wrap">${b ? `<b>${t}</b>` : t}${note ? `<small style="white-space:normal;max-width:none">${note}</small>` : ""}</td><td>${b ? `<b>${eur(v)}</b>` : sgn(v)}</td></tr>`;
  const opt = (t, v, note) => Math.abs(v) > .004 ? row(t, v, note) : "";
  const total = m.cost + m.cash;
  return `<details style="margin-top:14px"><summary>Como os depósitos se transformam no custo das posições</summary><table style="max-width:680px;margin-top:10px"><tbody>
    ${row("Depósitos", m.deposits, "Inclui o que voltou da conta CFD")}${row("Levantamentos", m.withdrawals, "Inclui o que foi para a conta CFD")}
    ${row("Ganho das vendas", m.realised, `Só o ganho. Vendeste ${eur(m.sold)}, mas o resto desse valor é o custo do que vendeste`)}
    ${row("Dividendos líquidos", m.dividends)}${row("Juros e empréstimo de ações", m.interest)}${opt("Taxas, cartão e acertos", m.other)}
    ${opt("Vendas sem compra conhecida", m.unknown, "O dinheiro entrou, mas falta o custo para calcular o ganho")}
    ${row("Total a justificar", total, "", 1)}${row("Custo das posições abertas", m.cost, "", 1)}${row("Dinheiro por investir", m.cash, "", 1)}</tbody></table>
    ${m.cash < -1 ? `<p class="alert critical">O dinheiro por investir dá negativo, o que não é possível: faltam depósitos ou vendas nos ficheiros importados. Vê «Estado dos dados» em Documentos.</p>` : ""}
    ${m.check ? `<p class="small">${icon(m.check.ok ? "good" : "critical")} Em ${day(m.check.day)}, o extrato indica ${eur(m.check.pdf)} (valor da conta menos a valorização) e os teus movimentos dão ${eur(m.check.calc)}.</p>` : ""}</details>`;
}

const views = {
  painel() {
    const s = S.summary;
    const parts = [["Valorização por realizar", s.unreal, "--s1"], ["Vendas", s.realised, "--s2"], ["Dividendos líquidos", s.dividends, "--s3"], ["Juros", s.interest, "--s4"]];
    const sum = parts.reduce((a, p) => a + Math.abs(p[1]), 0) || 1;
    const sig = S.signals.slice(0, 6);
    if (!S.positions.some(p => p.bought)) return `<h1>Painel</h1>
    <p class="alert warning">Ainda não há compras importadas, por isso não dá para calcular o valor nem o ganho da carteira. O extrato anual só traz vendas, dividendos, juros e posições no fim do ano. Importa o extrato de atividade ou o CSV do histórico em <a href="#documentos">Documentos</a>.</p>
    ${facts([["Dividendos líquidos", eur(s.dividends)], ["Juros", eur(s.interest)]])}
    <section><h2>Dividendos por mês</h2><div class="chart s" id="c-div"></div></section>
    <section><h2>Ano a ano</h2>${table("years", [["year", "Ano", r => r.year, , "l"], ["dividends", "Dividendos líquidos", r => eur(r.dividends)], ["wht", "Imposto retido", r => eur(r.wht)], ["interest", "Juros", r => eur(r.interest)]], S.yearly, { sort: "year" })}</section>`;
    return `<h1>Painel</h1>
    <p class="lead">${s.positions} posições abertas, com movimentos de ${day(s.first)} a ${day(s.until)}. ${s.price_date ? `Cotações de ${day(s.price_date)}.` : "Sem cotações de mercado: os valores usam o preço da tua última transação."}</p>
    <div class="hero"><div><div class="muted">Valor da carteira</div><div class="value">${eur(s.value)}</div></div>
      <div class="origin"><div>Ganho total de <b class="${cls(s.gain)}">${sgn(s.gain)}</b>, e de onde veio</div>
        <div class="track" aria-hidden="true">${parts.map(p => Math.abs(p[1]) > .004 ? `<i style="flex:${Math.abs(p[1]) / sum};background:var(${p[2]})${p[1] < 0 ? ";opacity:.45" : ""}"></i>` : "").join("")}</div>
        <div class="keys">${parts.map(p => `<span><i class="dot" style="background:var(${p[2]})"></i>${p[0]} <b class="${p[1] < 0 ? "neg" : ""}">${sgn(p[1])}</b></span>`).join("")}</div>${s.cfd ? `<p class="small muted" style="margin:8px 0 0">Não inclui os CFD, com um resultado de <b class="${cls(s.cfd)}">${sgn(s.cfd)}</b> depois dos juros a um dia.</p>` : ""}</div></div>
    ${facts([["Custo das posições", eur(s.cost)], ["Retorno anual do teu dinheiro", pct(s.xirr, 1), "XIRR"], ["Retorno anual da carteira", pct(s.twr?.annual, 1), "TWR"],
      ["Dividendos em 12 meses", eur(s.div12), `${eur(s.div12 / 12)}/mês`], ["Custos pagos", eur(s.fees), pct(S.costs.share) + " do volume"]])}
    ${s.why ? `<p class="alert warning" style="margin-top:14px"><b>Retorno anual por calcular.</b> ${esc(s.why)}</p>` : ""}
    ${money(s.money)}
    <section><div class="bar"><h2>Como estão a crescer</h2><div class="form" style="margin:0">${seg("mode", [["valor", "Valor e custo"], ["ganho", "Ganho"], ["indice", "Contra o índice"]])}${seg("range", [["182", "6 meses"], ["365", "1 ano"], ["1095", "3 anos"], ["all", "Tudo"]])}</div></div>
      <div class="chart l" id="c-growth"></div><p class="small muted" id="growth-note"></p></section>
    <div class="cols wide"><section><h2>Em que estás a investir</h2>${hbars(open().slice(0, 10).map(p => ({ name: p.ticker, value: p.value, isin: p.isin })), s.value)}
        ${open().length > 10 ? `<p class="small muted" style="margin-top:10px">E mais ${open().length - 10} posições. <a href="#carteira">Ver todas</a></p>` : ""}</section>
      <section><h2>A precisar da tua atenção</h2>${sig.length ? signals(sig) : `<p class="muted">Nada a assinalar.</p>`}${S.signals.length > 6 ? `<p style="margin-top:10px"><a href="#analise">Ver os ${S.signals.length} sinais</a></p>` : ""}</section></div>
    <section><h2>Dividendos por mês</h2><div class="chart s" id="c-div"></div></section>
    <section><h2>Ano a ano</h2>${table("years", [["year", "Ano", r => r.year, , "l"], ["deposit", "Depósitos", r => eur(r.deposit)], ["buy", "Compras", r => eur(r.buy)], ["sell", "Vendas", r => eur(r.sell)],
      ["realised", "Ganho realizado", r => `<span class="${cls(r.realised)}">${sgn(r.realised)}</span>`], ["dividends", "Dividendos líquidos", r => eur(r.dividends)], ["wht", "Imposto retido", r => eur(r.wht)], ["interest", "Juros", r => eur(r.interest)]], S.yearly, { sort: "year" })}</section>`;
  },
  carteira() {
    const rows = S.positions.filter(p => opt.positions === "all" || p.open === (opt.positions === "open"));
    return `<div class="bar"><div><h1>Carteira</h1><p class="muted" style="margin:0">Carrega num título para ver lotes, dividendos e dados fiscais.</p></div>${seg("positions", [["open", "Abertas"], ["closed", "Fechadas"], ["all", "Todas"]])}</div>
    ${rows.length ? table("pos", [["ticker", "Título", title, , "l"], ["qty", "Quantidade", p => num(p.qty)], ["avg", "Preço médio", p => eur(p.avg)], ["price", "Preço atual", p => eur(p.price) + (p.live ? "" : `<small>última transação</small>`)],
      ["value", "Valor", p => eur(p.value)], ["weight", "Peso", p => pct(p.weight)], ["unreal", "Valorização", p => p.open ? `<span class="${cls(p.unreal)}">${sgn(p.unreal)}</span><small>${pct(p.unreal_pct, 1)}</small>` : "–"],
      ["realised", "Realizado", p => `<span class="${cls(p.realised)}">${sgn(p.realised)}</span>`], ["dividends", "Dividendos", p => eur(p.dividends)], ["total", "Retorno total", p => `<b class="${cls(p.total)}">${sgn(p.total)}</b><small>${pct(p.total_pct, 1)}</small>`],
      ["xirr", "XIRR", p => pct(p.xirr, 1)]], rows, { sort: "value" }) : `<p>Sem posições nesta vista.</p>`}
    <p class="small muted" style="margin-top:14px">Os valores estão em euros. O retorno total junta valorização, vendas e dividendos líquidos. O XIRR anualiza o retorno tendo em conta a data de cada compra e só aparece ao fim de 3 meses.</p>`;
  },
  dividendos() {
    const d = S.dividends, proj = d.projection.reduce((a, p) => a + p.net, 0), years = [...new Set(d.entries.map(e => e.d.slice(0, 4)))].sort().reverse();
    if (!d.entries.length) return `<h1>Dividendos</h1><p>Ainda não há dividendos importados.</p>`;
    const m = {}; d.entries.forEach(e => { if (!e.approx) { const [y, k] = [e.d.slice(0, 4), +e.d.slice(5, 7) - 1]; (m[y] ||= Array(12).fill(0))[k] += e.net; } });
    const max = Math.max(...Object.values(m).flat());
    const by = {}; d.entries.filter(e => opt.divYear === "all" || e.d.startsWith(opt.divYear)).forEach(e => { const r = by[e.isin] ||= { isin: e.isin, net: 0, wht: 0, n: 0 }; r.net += e.net; r.wht += e.wht; r.n++; });
    const tot = Object.values(by).reduce((a, r) => a + r.net, 0) || 1, pos = Object.fromEntries(S.positions.map(p => [p.isin, p]));
    const next = d.projection.filter(p => p.d > S.today).slice(0, 12);
    return `<h1>Dividendos</h1><p class="lead">Valores líquidos da retenção no estrangeiro. O IRS português ainda não está descontado.</p>
    ${facts([["Recebido em 12 meses", eur(S.summary.div12)], ["Média mensal", eur(S.summary.div12 / 12)], ["Projeção a 12 meses", eur(proj), "com as ações que tens hoje"], ["Rendimento sobre o custo", pct(S.summary.cost ? proj / S.summary.cost : null)], ["Desde sempre", eur(S.summary.dividends)]])}
    <section><h2>Recebido e projetado</h2><div class="chart" id="c-divproj"></div><p class="small muted">A projeção repete os dividendos por ação dos últimos 12 meses com a quantidade atual. Não prevê aumentos, cortes nem câmbio.</p></section>
    <section><h2>Mapa mensal</h2><div class="scroll"><table class="heat"><thead><tr><th>Ano</th>${MONTHS.map(x => `<th>${x}</th>`).join("")}<th>Total</th></tr></thead><tbody>${Object.keys(m).sort().reverse().map(y => `<tr><td>${y}</td>${m[y].map(v => `<td class="c" style="background:${v ? `color-mix(in srgb,var(--s3) ${Math.round(10 + v / max * 45)}%,var(--surface))` : "transparent"}">${v ? eur(v) : "–"}</td>`).join("")}<td><b>${eur(m[y].reduce((a, b) => a + b, 0))}</b></td></tr>`).join("")}</tbody></table></div></section>
    <div class="cols wide"><section><div class="bar"><h2>Quem te paga</h2>${seg("divYear", [["all", "Tudo"], ...years.map(y => [y, y])])}</div>
      ${table("divs", [["ticker", "Título", r => title(pos[r.isin]), r => pos[r.isin].ticker, "l"], ["net", "Líquido", r => eur(r.net)], ["share", "Parte", r => pct(r.net / tot), r => r.net], ["wht", "Retido", r => eur(r.wht)], ["yoc", "S/ custo", r => pct(pos[r.isin].yoc), r => pos[r.isin].yoc], ["dy", "S/ valor", r => pct(pos[r.isin].dy), r => pos[r.isin].dy]], Object.values(by), { sort: "net" })}</section>
      <section><h2>Próximos pagamentos estimados</h2>${next.length ? `<table><thead><tr><th>Data</th><th class="l">Título</th><th>Líquido</th></tr></thead><tbody>${next.map(p => `<tr><td>${day(p.d)}</td><td class="l">${esc(p.ticker)}</td><td>${eur(p.net)}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">Sem histórico suficiente.</p>`}</section></div>
    <div class="cols"><section><h2>Os dividendos estão a crescer?</h2><p class="small muted">Dividendo por ação, em euros: últimos 12 meses contra os 12 anteriores.</p>
      ${d.growth.length ? table("growth", [["ticker", "Título", r => esc(r.ticker), , "l"], ["before", "Antes", r => eur(r.before)], ["now", "Agora", r => eur(r.now)], ["pct", "Variação", r => `<span class="${cls(r.pct)}">${pct(r.pct, 1)}</span>`]], d.growth, { sort: "pct" }) : `<p class="muted">Precisa de 24 meses de histórico com o mesmo número de pagamentos.</p>`}</section>
      <section><h2>Imposto retido lá fora</h2><p class="small muted">A parte acima da taxa do tratado não dá crédito no IRS. As taxas do tratado são uma tabela editável: confirma as que te interessam.</p>${table("wht", [["country", "País", r => esc(r.country), , "l"], ["gross", "Bruto", r => eur(r.gross)], ["wht", "Retido", r => eur(r.wht)], ["rate", "Taxa", r => pct(r.rate)], ["treaty", "Tratado", r => pct(r.treaty)], ["excess", "Perdido", r => `<span class="${r.excess > .004 ? "neg" : ""}">${eur(r.excess)}</span>`]], d.countries, { sort: "gross" })}</section></div>`;
  },
  analise() {
    const a = S.allocation, d = S.decisions, b = S.benchmark;
    const last = S.timeline.at(-1), mine = last ? S.summary.unreal + S.summary.realised + S.summary.dividends : 0, theirs = b?.gain.at(-1);
    const data = opt.dim === "position" ? open().map(p => ({ name: p.ticker, value: p.value, isin: p.isin })) : a[opt.dim].map(r => opt.dim === "type" ? { ...r, name: r.name === "ETF" ? "ETF" : "Ações" } : r);
    return `<h1>Análise</h1><p class="lead">Factos sobre a tua carteira, calculados a partir dos teus movimentos. Não são recomendações.</p>
    <section style="margin-top:0"><h2>Sinais</h2>${S.signals.length ? signals(S.signals) : `<p class="muted">Nada a assinalar.</p>`}</section>
    <section><div class="bar"><h2>Repartição</h2>${seg("dim", [["position", "Título"], ["type", "Tipo"], ["country", "País"], ["ccy", "Moeda"], ["sector", "Setor"]])}</div>
      <div class="cols wide"><div>${hbars(data, S.summary.value)}</div><div><p>As 5 maiores posições são <b>${pct(a.top5)}</b> da carteira. Pela distribuição dos pesos, é como se tivesses <b>${a.effective.toFixed(1).replace(".", ",")}</b> posições iguais, e não ${S.summary.positions}.</p>
      <p class="small muted">Um ETF conta aqui como uma só posição e um só país (o domicílio do fundo), mesmo que invista em milhares de empresas. O setor edita-se na ficha de cada título.</p></div></div></section>
    <section><h2>E se tivesses comprado só o índice?</h2>${theirs == null ? `<p>Para comparar com ${esc(S.settings.benchmark)}, atualiza as cotações em <a href="#documentos">Documentos</a>.</p>` : `<p>As mesmas compras e vendas, nos mesmos dias, em ${esc(b.symbol)} dariam um ganho de <b>${sgn(theirs)}</b>. A tua carteira ganhou <b>${sgn(mine)}</b>, ou seja, <b class="${cls(mine - theirs)}">${sgn(mine - theirs)}</b> face ao índice.</p><div class="chart" id="c-bench"></div>`}</section>
    <section><h2>Escada fiscal dos teus lotes</h2><p class="muted">Cada ponto é uma compra que ainda tens. Ao vender com ganho, 10% ficam fora do imposto depois de 2 anos, 20% a partir dos 5 e 30% a partir dos 8.</p>${ladder(open())}</section>
    <section><h2>As vendas que fizeste</h2>${d.n ? `<p>${d.n} vendas, ${pct(d.win_rate)} com ganho. Ganho médio de ${sgn(d.avg_win)} e perda média de ${sgn(d.avg_loss)}. ${d.since == null ? "" : `Se não tivesses vendido, essas ações valeriam hoje <b>${eur(Math.abs(d.since))}</b> ${d.since >= 0 ? "a mais" : "a menos"} do que recebeste.`}</p>
      ${table("sales", [["ticker", "Título", title, , "l"], ["sold", "Data", r => day(r.sold)], ["proceeds", "Recebido", r => eur(r.proceeds)], ["gain", "Ganho", r => `<span class="${cls(r.gain)}">${sgn(r.gain)}</span>`], ["days", "Dias em carteira", r => r.days], ["since", "Variação desde então", r => r.since == null ? "sem cotação" : sgn(r.since)]], d.rows, { sort: "sold" })}` : `<p class="muted">Ainda não vendeste nada.</p>`}</section>
    <section><h2>Quanto te custa investir</h2><p>Pagaste <b>${eur(S.costs.total)}</b> em ${eur(S.costs.volume, 0)} transacionados (${pct(S.costs.share)}).</p>${S.costs.kinds.length ? hbars(S.costs.kinds, S.costs.total) : ""}</section>`;
  },
  planear() {
    const sum = open().reduce((a, p) => a + (p.target || 0), 0);
    return `<h1>Planear</h1><p class="lead">Calculadoras com os teus números. Fazem contas, não dão conselhos.</p>
    <section style="margin-top:0" class="panel"><h2>Distribuir o próximo reforço</h2><p class="muted">Define o peso que queres para cada título e vê como repartir o dinheiro novo sem vender nada.</p>
      <div class="form"><label>Montante a investir (€)<input id="r-amount" inputmode="decimal" value="${esc(store.get("amount") || "300")}" size="9"></label></div>
      <div class="scroll"><table><thead><tr><th>Título</th><th>Peso atual</th><th>Peso-alvo (%)</th><th>Comprar</th><th>Peso depois</th></tr></thead><tbody>${open().map(p => `<tr data-row="${esc(p.isin)}"><td>${title(p)}</td><td>${pct(p.weight)}</td><td><input class="target" data-target="${esc(p.isin)}" inputmode="decimal" size="4" value="${p.target == null ? "" : String(p.target).replace(".", ",")}" aria-label="Peso-alvo de ${esc(p.ticker)}"></td><td class="buy"></td><td class="after"></td></tr>`).join("")}</tbody></table></div><p id="r-note" class="small muted" style="margin-top:10px">${sum}</p></section>
    <section class="panel"><h2>Objetivo de dividendos</h2><div class="cols wide"><div><div class="chart s" id="c-goal"></div></div><div style="display:grid;gap:12px"><p id="g-out" style="margin:0"></p>
      <label>Objetivo líquido por mês (€)<input id="g-goal" inputmode="decimal" value="${esc(S.settings.dividend_goal)}"></label>
      <label><span>Reforço mensal: <output id="o-c"></output></span><input type="range" id="g-c" min="0" max="2000" step="25" value="${Math.min(2000, Math.round(avgBuy() / 25) * 25)}"></label>
      <label><span>Rendimento líquido em dividendos: <output id="o-y"></output></span><input type="range" id="g-y" min="0.5" max="8" step="0.1" value="${Math.min(8, Math.max(.5, projYield() * 100)).toFixed(1)}"></label>
      <label><span>Crescimento anual dos preços e dividendos: <output id="o-g"></output></span><input type="range" id="g-g" min="0" max="10" step="0.5" value="4"></label></div></div>
      <p class="small muted">Assume que reinvestes tudo e que as taxas não mudam. Não desconta o IRS português.</p></section>
    <section class="panel"><h2>Simular uma venda</h2><p class="muted">Mostra que lotes sairiam primeiro (FIFO), o ganho e o efeito no imposto deste ano à taxa de 28%.</p>
      <div class="form"><label>Título<select id="s-isin">${open().map(p => `<option value="${esc(p.isin)}">${esc(p.ticker)}</option>`).join("")}</select></label><label>Quantidade<input id="s-qty" size="12" inputmode="decimal"></label><label>Preço por ação (€)<input id="s-price" size="10" inputmode="decimal"></label><button class="btn" id="s-go">Simular</button></div><div id="s-out"></div></section>`;
  },
  irs() {
    const y = opt.irs ||= String(Math.max(...S.summary.years.filter(v => v < +S.today.slice(0, 4)), S.summary.years.at(-1)));
    return `<div class="bar"><div><h1>IRS: rendimentos de ${y}</h1><p class="muted" style="margin:0">Prazo de entrega: 1 de abril a 30 de junho de ${+y + 1}.</p></div>${seg("irs", S.summary.years.map(v => [String(v), v]))}</div><div id="irs-body"><p class="muted">A calcular…</p></div>`;
  },
  documentos() {
    const docs = S.documents, miss = open().filter(p => !p.live);
    const KEY = { dividends_gross: "Dividendos brutos", dividends_net: "Dividendos líquidos", wht: "Imposto retido", result: "Ganho realizado (contas da Trading 212)", fx_fee: "Taxas FX", moved: "Depósitos menos levantamentos", cfd_result: "Resultado dos CFD", interest: "Juros", lending: "Empréstimo de ações", deposits: "Depósitos", withdrawals: "Levantamentos" };
    return `<h1>Documentos</h1><p class="lead">Tudo fica neste computador, na pasta <code>data</code>, que o Git ignora.</p>
    <div class="drop" id="drop"><h2>Larga aqui os ficheiros da Trading 212</h2><p class="muted">CSV do histórico e extratos em PDF. Podes importar o mesmo período duas vezes: nada é contado a dobrar.</p><input type="file" id="file" multiple accept=".csv,.pdf" hidden><button class="btn" id="pick">Escolher ficheiros</button></div><div id="import-out" style="margin-top:14px"></div>
    <details ${docs.length ? "" : "open"}><summary>Que ficheiros descarregar</summary><ol class="steps"><li><b>CSV do histórico, um por ano.</b> Menu, Histórico, exportar, com todos os tipos de dados. É a fonte principal dos movimentos.</li><li><b>Extrato de atividade, em PDF.</b> Confirma o CSV linha a linha e traz o imposto retido com mais casas decimais.</li><li><b>Extrato anual, em PDF, um por ano.</b> Menu, Documentos, Extratos de conta, Anuais. Tem os totais oficiais, os países para o IRS e o resultado dos CFD.</li></ol><p>Cada fonte cobre falhas das outras, por isso o ideal é ter as três. Podem sobrepor-se: cada movimento conta uma só vez.</p></details>
    ${S.gaps.length ? `<p class="alert warning">Períodos sem movimentos importados: ${S.gaps.map(g => `${day(g.start)} a ${day(g.end)}`).join("; ")}.</p>` : ""}
    ${S.status.length ? `<section><h2>Estado dos dados</h2><div class="scroll"><table><thead><tr><th>Ano</th><th class="l">CSV</th><th class="l">Atividade</th><th class="l">Anual</th><th class="l">Totais conferidos</th><th class="l">Posições conferidas</th><th class="l">Conclusão</th></tr></thead><tbody>${S.status.map(y => `<tr><td>${y.year}</td><td class="l">${y.csv}</td><td class="l">${y.activity}</td><td class="l">${y.annual ? "sim" : y.closed ? "não" : "em janeiro"}</td><td class="l">${y.checks ? `${y.ok} de ${y.checks}` : "–"}</td><td class="l">${y.held_total ? `${y.held} de ${y.held_total}` : "–"}</td><td class="l wrap">${icon(y.level)} ${y.missing.length ? "Falta: " + esc(y.missing.join("; ")) + "." : y.closed ? "Confirmado pelo extrato anual." : "Provisório, o ano ainda não fechou."}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
    ${S.cross ? `<section><h2>CSV contra extrato de atividade</h2><p>${icon(S.cross.only_csv.length + S.cross.only_pdf.length + S.cross.differ.length ? "warning" : "good")} Nos dias que ambos cobrem, coincidem <b>${S.cross.orders}</b> compras e vendas e <b>${S.cross.dividends}</b> dividendos.</p>${[["only_csv", "Só no CSV"], ["only_pdf", "Só no extrato"], ["differ", "Com valores diferentes"]].map(([k, t]) => S.cross[k].length ? `<details><summary>${t}: ${S.cross[k].length}</summary><table style="max-width:680px"><thead><tr><th>Data</th><th class="l">Título</th><th class="l">Tipo</th><th>Quantidade</th><th>Valor</th></tr></thead><tbody>${S.cross[k].slice(0, 100).map(r => `<tr><td>${day(r.ts)}</td><td class="l">${esc(r.ticker)}</td><td class="l">${{ buy: "Compra", sell: "Venda", dividend: "Dividendo" }[r.kind]}</td><td>${num(r.qty)}</td><td>${eur(r.total)}${r.other == null ? "" : `<small>extrato: ${eur(r.other)}</small>`}</td></tr>`).join("")}</tbody></table></details>` : "").join("")}</section>` : ""}
    ${docs.length ? `<section><h2>Importados</h2><div class="scroll"><table><thead><tr><th>Ficheiro</th><th class="l">Período</th><th class="l">O que tem</th><th class="l">Leitura</th><th></th></tr></thead><tbody>${docs.map(d => `<tr><td class="wrap">${esc(d.filename)}${d.warnings.map(w => `<br><span class="small muted">${esc(w)}</span>`).join("")}</td><td class="l">${d.start ? `${day(d.start)} a ${day(d.end)}` : "por determinar"}</td><td class="l wrap">${contents(d)}</td><td class="l">${d.self?.length ? (d.self.every(x => x.ok) ? `${icon("good")} ${d.self.length} totais batem certo` : `${icon("warning")} ${d.self.filter(x => !x.ok).length} de ${d.self.length} totais não batem certo`) : ""}</td><td><button class="link" data-del="${d.id}">Remover</button></td></tr>`).join("")}</tbody></table></div><p class="small muted" style="margin-top:8px">A leitura compara a soma das linhas lidas com os totais que o próprio extrato indica.</p></section>` : ""}
    ${docs.filter(d => d.check?.length || d.held).map(d => `<section><h2>Conferência: ${esc(d.filename)}</h2>${d.check.length ? `<div class="scroll" style="max-width:680px"><table><thead><tr><th>Total</th><th>Extrato</th><th>Movimentos</th><th class="l">Resultado</th></tr></thead><tbody>${d.check.map(c => `<tr><td>${KEY[c.key]}</td><td>${eur(c.pdf)}</td><td>${eur(c.calc)}</td><td class="l">${icon(c.ok ? "good" : "warning")} ${c.ok ? "Bate certo" : `Diferença de ${eur(Math.abs(Math.abs(c.pdf) - Math.abs(c.calc)))}`}</td></tr>`).join("")}</tbody></table></div>` : ""}
      ${d.held ? d.held.diff.length === 0 ? `<p style="margin-top:10px">${icon("good")} As ${d.held.total} posições em ${day(d.end)} batem certo com os teus movimentos.</p>` : `<details><summary>${d.held.total - d.held.diff.filter(x => x.pdf).length} de ${d.held.total} posições em ${day(d.end)} batem certo; ver as diferenças</summary><table style="max-width:640px"><thead><tr><th>Título</th><th>Extrato</th><th>Movimentos</th></tr></thead><tbody>${d.held.diff.map(x => `<tr><td>${esc(x.name)}</td><td>${ui.hidden ? "•••" : +x.pdf.toFixed(8)}</td><td>${ui.hidden ? "•••" : +x.calc.toFixed(8)}</td></tr>`).join("")}</tbody></table></details>` : ""}</section>`).join("")}
    ${S.notes.length ? `<section><h2>Operações deduzidas</h2><p class="muted">Os extratos não listam desdobramentos nem trocas de títulos. Deduzi-os das quantidades que a Trading 212 indica: confirma se fazem sentido.</p><ul>${S.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></section>` : ""}
    <section><div class="bar"><div><h2>Cotações e câmbios</h2><p class="muted" style="margin:0">Vêm do Yahoo Finance e do BCE. São enviados só os símbolos ou ISIN, nunca quantidades nem valores.</p></div><button class="btn" id="prices" ${S.demo || !S.positions.length ? "disabled" : ""}>Atualizar cotações</button></div><div id="prices-out">${miss.length ? `<p class="small">Sem cotação confirmada: ${miss.map(p => `<button class="link" data-isin="${esc(p.isin)}">${esc(p.ticker)}</button>`).join(", ")}. Abre a ficha para indicar o símbolo do Yahoo.</p>` : ""}</div></section>
    <section><h2>Definições</h2><div class="form" id="settings"><label>Índice de comparação (símbolo Yahoo)<input name="benchmark" value="${esc(S.settings.benchmark)}"></label><label>Limite por empresa (%)<input name="concentration_limit" value="${esc(S.settings.concentration_limit)}" size="6"></label><button class="btn quiet" data-save="settings">Guardar definições</button></div></section>
    <section><h2>Um PDF não foi bem lido?</h2><p>Gera a estrutura do documento com os algarismos trocados por 9 e os nomes por x. Revê o texto e usa-o para pedir um ajuste ao parser sem partilhar os teus dados.</p><input type="file" id="diag" accept=".pdf" aria-label="PDF a diagnosticar"></section>`;
  },
};

const contents = d => d.type === "csv" ? "CSV do histórico" : d.stale ? `${icon("critical")} Lido por uma versão antiga, não está a contar. Larga o ficheiro outra vez.` : (d.kind === "activity" ? "Extrato de atividade: " : "Extrato anual: ") + [[d.found.orders, "compras e vendas"], [d.found.closed, "vendas"], [d.found.dividends, "dividendos"], [d.found.positions, "posições no fim do período"], [d.found.cfd, "CFD fechados"]].filter(x => x[0]).map(x => x.join(" ")).join(", ");
const signals = l => `<ul class="signals">${l.map(s => `<li>${icon(s.level)}<div>${s.isin ? `<button class="link" data-isin="${esc(s.isin)}">${esc(s.title)}</button>` : `<b>${esc(s.title)}</b>`}<p>${esc(s.text)}</p></div></li>`).join("")}</ul>`;
const yrs = l => (Date.parse(S.today) - Date.parse(l.day)) / 31557600000;
const ladder = ps => `<div class="ladder"><div class="rung axis"><span></span><div class="lane">${[[0, "hoje"], [2, "2 anos"], [5, "5 anos"], [8, "8 anos"]].map(([y, t]) => `<span class="m" style="left:${y / 8 * 100}%">${t}</span>`).join("")}</div><span>Sem exclusão</span></div>${ps.map(p => { const none = p.lots.filter(l => !l.excl).reduce((a, l) => a + l.value, 0); return `<div class="rung"><button class="link" data-isin="${esc(p.isin)}">${esc(p.ticker)}</button><div class="lane">${p.lots.map(l => `<i style="left:${Math.min(yrs(l), 8) / 8 * 100}%" title="${day(l.day)}: ${esc(eur(l.value))}"></i>`).join("")}</div><span>${pct(p.value ? none / p.value : 0)}</span></div>`; }).join("")}</div>`;
const avgBuy = () => { const from = shift(S.today, -365), t = S.timeline, i = t.findIndex(x => x.d >= from); return t.length ? Math.max(0, (t.at(-1).net - (t[i - 1]?.net || 0)) / 12) : 0; };
const projYield = () => S.summary.value ? S.dividends.projection.reduce((a, p) => a + p.net, 0) / S.summary.value : .02;

const after = {
  painel() { if ($("#c-growth")) growth(); divBars("#c-div", false); },
  dividendos() { divBars("#c-divproj", true); },
  analise() {
    if (S.benchmark) lines("#c-bench", [["A tua carteira", S.timeline.map(gainOf), "--s1"], [S.benchmark.symbol, S.benchmark.gain, "--s2"]], S.timeline.map(t => t.d));
  },
  planear() { contribution(); goal(); fillSale(); },
  irs() { loadIrs(); },
  documentos() {
    const d = $("#drop");
    ["dragover", "dragenter"].forEach(e => d.addEventListener(e, x => { x.preventDefault(); d.classList.add("over"); }));
    d.addEventListener("dragleave", () => d.classList.remove("over"));
    d.addEventListener("drop", x => { x.preventDefault(); d.classList.remove("over"); upload(x.dataTransfer.files); });
  },
};
const gainOf = t => +(t.value - t.cost + t.realised + t.div).toFixed(2);
function lines(q, series, dates, area) {
  chart($(q), {
    xAxis: { type: "category", data: dates, boundaryGap: false, axisLabel: { formatter: v => MONTHS[+v.slice(5, 7) - 1] + " " + v.slice(2, 4) } }, yAxis: { type: "value", scale: !area, axisLabel: { formatter: axisEur } },
    tooltip: { formatter: ps => `${day(ps[0].axisValue)}<br>` + ps.map(p => `${p.marker}${esc(p.seriesName)}: <b>${eur(p.value)}</b>`).join("<br>") },
    series: series.map(([name, data, color], i) => ({ name, type: "line", data, showSymbol: false, step: name === "Custo" ? "end" : false, lineStyle: { width: 2 }, itemStyle: { color: css(color) }, areaStyle: area && !i ? { opacity: .1 } : undefined })),
  });
}
function growth() {
  const from = opt.range === "all" ? "" : shift(S.today, -opt.range), i = Math.max(0, S.timeline.findIndex(t => t.d >= from)), t = S.timeline.slice(i), dates = t.map(x => x.d);
  const note = $("#growth-note"), low = S.summary.live_share < .9 ? "Sem cotações de mercado para parte da carteira: a linha move-se só quando transacionas. " : "";
  if (opt.mode === "valor") { lines("#c-growth", [["Valor", t.map(x => x.value), "--s1"], ["Custo", t.map(x => x.cost), "--s2"]], dates, true); note.textContent = low + "A distância entre as duas linhas é a valorização por realizar."; }
  else if (opt.mode === "ganho") { lines("#c-growth", [["Ganho acumulado", t.map(gainOf), "--s1"], ["Só dividendos", t.map(x => x.div), "--s3"]], dates, true); note.textContent = low + "Ganho acumulado: valorização, vendas e dividendos líquidos."; }
  else if (S.benchmark) { lines("#c-growth", [["A tua carteira", t.map(gainOf), "--s1"], [S.benchmark.symbol, S.benchmark.gain.slice(i), "--s2"]], dates); note.textContent = "O índice simulado recebe as mesmas compras e vendas, nos mesmos dias."; }
  else { $("#c-growth").innerHTML = `<p style="padding-top:60px">Para comparar com o índice, atualiza as cotações em <a href="#documentos">Documentos</a>.</p>`; note.textContent = ""; }
}
function divBars(q, project) {
  const keys = [], e = S.dividends.entries.filter(x => !x.approx), latest = e.reduce((a, x) => x.d > a ? x.d : a, "").slice(0, 7);
  const cur = !project && latest && latest < shift(S.today, -365).slice(0, 7) ? latest : S.today.slice(0, 7);   // histórico antigo: termina no último pagamento
  if (!e.length) { $(q).innerHTML = `<p class="muted">Sem dividendos com data de pagamento.</p>`; return; }
  let [y, m] = [+cur.slice(0, 4), +cur.slice(5)]; m -= project ? 12 : 24; while (m <= 0) { m += 12; y--; }
  const first = e.reduce((a, x) => x.d < a ? x.d : a, e[0].d).slice(0, 7);
  for (let k = 0; k <= 24; k++) { const s = `${y}-${String(m).padStart(2, "0")}`; if (s >= first) keys.push(s); if (++m > 12) { m = 1; y++; } }
  const sum = (rows, f) => { const o = {}; rows.forEach(r => o[r.d.slice(0, 7)] = (o[r.d.slice(0, 7)] || 0) + f(r)); return keys.map(k => +(o[k] || 0).toFixed(2)); };
  const bar = (name, data, color, extra = {}) => ({ name, type: "bar", stack: "a", barMaxWidth: 24, data, itemStyle: { color: css(color), borderColor: css("--bg"), borderWidth: 1, borderRadius: [3, 3, 0, 0], ...extra } });
  const series = [bar("Líquido", sum(e, r => r.net), "--s3"), bar("Retido no estrangeiro", sum(e, r => r.wht), "--s2")];
  if (project) series.push(bar("Projeção", sum(S.dividends.projection.filter(p => p.d > S.today), r => r.net), "--s3", { opacity: .4 }));
  chart($(q), { xAxis: { type: "category", data: keys, axisLabel: { formatter: v => MONTHS[+v.slice(5) - 1] + " " + v.slice(2, 4) } }, yAxis: { type: "value", axisLabel: { formatter: axisEur } }, series,
    tooltip: { axisPointer: { type: "shadow" }, formatter: ps => `${MONTHS[+ps[0].axisValue.slice(5) - 1]} ${ps[0].axisValue.slice(0, 4)}<br>` + ps.filter(p => p.value).map(p => `${p.marker}${p.seriesName}: <b>${eur(p.value)}</b>`).join("<br>") } });
}

function contribution() {
  const x = parseNum($("#r-amount")?.value), total = S.summary.value + (x || 0), ps = open();
  const need = ps.map(p => { const t = parseNum($(`[data-target="${p.isin}"]`).value || "0"); return { p, t, need: Math.max(0, (t || 0) / 100 * total - p.value) }; });
  const sum = need.reduce((a, n) => a + n.need, 0), k = sum > x ? x / sum : 1, targets = need.reduce((a, n) => a + (n.t || 0), 0);
  need.forEach(n => { const buy = n.need * k || 0, tr = $(`tr[data-row="${n.p.isin}"]`); $(".buy", tr).innerHTML = buy >= .01 ? `<b>${eur(buy)}</b>` : "–"; $(".after", tr).textContent = pct((n.p.value + buy) / total); });
  $("#r-note").textContent = !(x > 0) ? "Indica um montante." : `Os pesos-alvo somam ${String(+targets.toFixed(1)).replace(".", ",")}%${Math.abs(targets - 100) > .05 ? ", e deviam somar 100%" : ""}. ${sum < x - .01 ? `Ficam ${eur(x - sum)} por distribuir.` : ""}`;
}
function goal() {
  const g = parseNum($("#g-goal").value) || 0, c = +$("#g-c").value, y = +$("#g-y").value / 100, r = +$("#g-g").value / 100;
  $("#o-c").textContent = eur(c, 0); $("#o-y").textContent = pct(y); $("#o-g").textContent = pct(r);
  let v = S.summary.value, hit = null; const pts = [];
  for (let m = 0; m <= 480; m++) { const inc = v * y / 12; if (m % 12 === 0) pts.push([m / 12, +inc.toFixed(2)]); if (hit == null && inc >= g) { hit = m; } if (hit != null && m >= Math.max(hit + 24, 60) && m % 12 === 0) break; v = v * (1 + r) ** (1 / 12) + c + inc; }
  $("#g-out").innerHTML = hit === 0 ? `Já recebes mais de <b>${eur(g)}</b> por mês a este ritmo.` : hit == null ? `A este ritmo não chegas a <b>${eur(g)}</b> por mês em 40 anos.` : `A este ritmo chegas a <b>${eur(g)}</b> por mês em <b>${Math.floor(hit / 12)} anos${hit % 12 ? ` e ${hit % 12} meses` : ""}</b>.`;
  const el = $("#c-goal"); echarts.getInstanceByDom(el)?.dispose();
  chart(el, { legend: false, xAxis: { type: "value", max: pts.at(-1)[0], axisLabel: { formatter: v => v + " a" } }, yAxis: { type: "value", axisLabel: { formatter: axisEur } }, tooltip: { formatter: p => `Ao fim de ${p[0].value[0]} anos: <b>${eur(p[0].value[1])}</b> por mês` },
    series: [{ type: "line", data: pts, showSymbol: false, lineStyle: { width: 2 }, itemStyle: { color: css("--s3") }, markLine: { silent: true, symbol: "none", lineStyle: { color: css("--muted"), type: "dashed" }, label: { formatter: "Objetivo", color: css("--muted"), position: "insideStartTop" }, data: [{ yAxis: g }] } }] });
}
function fillSale() { const p = S.positions.find(p => p.isin === $("#s-isin")?.value); if (!p) return; $("#s-qty").value = String(+p.qty.toFixed(8)).replace(".", ","); $("#s-price").value = p.price.toFixed(4).replace(".", ","); }
async function simulate() {
  const out = $("#s-out");
  try {
    const r = await api("/api/simulate-sale", { method: "POST", json: { isin: $("#s-isin").value, qty: String(parseNum($("#s-qty").value)), price: String(parseNum($("#s-price").value)) } });
    out.innerHTML = `<p>Recebias <b>${eur(r.proceeds)}</b>, com um ganho de <b class="${cls(r.gain)}">${sgn(r.gain)}</b>. ${r.tax_delta >= 0 ? "O imposto deste ano subia" : "O imposto deste ano descia"} <b>${eur(Math.abs(r.tax_delta))}</b>.</p><p class="small muted">Saldo tributável já realizado este ano: ${sgn(r.ytd)}. Não inclui a taxa de conversão cambial.</p>
    <div class="scroll"><table><thead><tr><th>Comprado em</th><th>Quantidade</th><th>Custo</th><th>Ganho</th><th>Exclusão</th><th>Ganho tributável</th></tr></thead><tbody>${r.rows.map(l => `<tr><td>${day(l.bought)}</td><td>${num(l.qty)}</td><td>${eur(l.cost)}</td><td class="${cls(l.gain)}">${sgn(l.gain)}</td><td>${pct(l.exclusion)}</td><td>${sgn(l.taxable)}</td></tr>`).join("")}</tbody></table></div>`;
  } catch (e) { out.innerHTML = `<p class="alert critical">${esc(e.message)}</p>`; }
}

const cp = v => { const s = Number(v).toFixed(2).replace(".", ","); return ui.hidden ? "•••" : `<button class="copy" data-copy="${s}" title="Copiar">${s}</button>`; };
async function loadIrs() {
  const y = opt.irs, el = $("#irs-body"); let r;
  try { r = await api("/api/irs/" + y); } catch (e) { el.innerHTML = `<p class="alert critical">${esc(e.message)}</p>`; return; }
  if (opt.irs !== y || view !== "irs") return;
  const e = r.estimate, g = r.englobamento, s = S.settings, sum = (a, k) => a.reduce((t, x) => t + x[k], 0);
  const sales = rows => `<div class="scroll"><table><thead><tr><th>País da fonte</th><th class="l">Código</th><th>Realização</th><th>Valor</th><th>Aquisição</th><th>Valor</th><th>Despesas</th><th>Imposto no estr.</th><th>Contraparte</th><th>Admitido à neg.</th><th>Ganho</th><th>Exclusão</th></tr></thead><tbody>${rows.map(x => `<tr class="${x.missing ? "bad" : ""}"><td>${x.country}<small>${esc(x.ticker)}, ${esc(x.country_name)}</small></td><td class="l">${x.code}</td><td>${day(x.sold)}</td><td>${cp(x.proceeds)}</td><td>${x.missing ? "falta a compra" : day(x.bought)}</td><td>${x.missing ? "?" : cp(x.cost)}</td><td>${cp(x.fees)}</td><td>${cp(x.foreign_tax)}</td><td>${x.broker}</td><td>${x.listed}</td><td class="${cls(x.gain)}">${sgn(x.gain)}</td><td>${pct(x.exclusion)}</td></tr>`).join("")}</tbody><tfoot><tr><td>Total</td><td></td><td></td><td>${eur(sum(rows, "proceeds"))}</td><td></td><td>${eur(sum(rows, "cost"))}</td><td>${eur(sum(rows, "fees"))}</td><td></td><td></td><td></td><td>${sgn(sum(rows, "gain"))}</td><td></td></tr></tfoot></table></div>`;
  const checks = [["conta", "Quadro 11: declara a conta na corretora com o IBAN e o BIC, mesmo sem rendimentos. Sem IBAN, usa o número da conta. A plataforma não guarda estes dados."], ["8a", "Quadro 8A: copia as linhas de dividendos e juros."], ["92", "Quadro 9.2A: copia uma linha por cada lote vendido."], ["pre", "Confere o total retido com o extrato anual da Trading 212."], ["glob", "Decide sobre o englobamento e simula as duas opções no Portal das Finanças antes de entregar."], ["pdf", "Guarda os CSV, os extratos e o comprovativo de entrega."]];
  el.innerHTML = `${r.alerts.map(([l, t]) => `<p class="alert ${l}">${esc(t)}</p>`).join("")}
  <section><div class="bar"><h2>Anexo J, quadro 8A: dividendos e juros</h2><a class="btn quiet" href="/api/irs/${y}/csv" download>Descarregar CSV</a></div><p class="muted">Carrega num valor para o copiar.</p>
    ${r.j8a.length ? `<div class="scroll"><table><thead><tr><th>Código do rendimento</th><th>País da fonte</th><th>Rendimento bruto</th><th>Imposto pago no estrangeiro</th><th>Crédito estimado</th></tr></thead><tbody>${r.j8a.map(x => `<tr><td>${x.code}<small>${x.code === "E21" ? "Juros" : x.code === "E11" ? "Dividendos" : "Outros rendimentos"}</small></td><td>${x.country}<small>${esc(x.country_name)}</small></td><td>${cp(x.gross)}</td><td>${cp(x.foreign_tax)}</td><td>${eur(x.credit)}</td></tr>`).join("")}</tbody><tfoot><tr><td>Total</td><td></td><td>${eur(sum(r.j8a, "gross"))}</td><td>${eur(sum(r.j8a, "foreign_tax"))}</td><td>${eur(sum(r.j8a, "credit"))}</td></tr></tfoot></table></div>
    <details><summary>De que títulos vêm estes dividendos</summary><table style="max-width:680px"><thead><tr><th>Título</th><th>Bruto</th><th>Retido</th></tr></thead><tbody>${r.income_detail.map(x => `<tr><td>${esc(x.ticker)}<small>${esc(x.name)}</small></td><td>${eur(x.gross)}</td><td>${eur(x.wht)}</td></tr>`).join("")}</tbody></table></details>` : `<p>Sem dividendos nem juros em ${y}.</p>`}</section>
  <section><h2>Anexo J, quadro 9.2A: vendas</h2><p class="muted">Cada linha é um lote, do mais antigo para o mais recente. A coluna da exclusão é informativa: não se preenche.</p>${r.j92.length ? sales(r.j92) : `<p>Não vendeste nada em ${y}, por isso este quadro fica vazio.</p>`}</section>
  ${r.annex_g.length ? `<section><h2>Vendas de empresas portuguesas</h2><p class="muted">Confirma se vão para o Anexo G, quadro 9.</p>${sales(r.annex_g)}</section>` : ""}
  ${r.cfd ? `<section><h2>Anexo J, quadro 9.2B: CFD</h2><p class="muted">${r.cfd.trades} posições fechadas, declaradas pelo resultado líquido do ano.</p><div class="scroll"><table><thead><tr><th>País da fonte</th><th class="l">Código</th><th>Rendimento líquido</th><th>Imposto no estr.</th><th>Contraparte</th></tr></thead><tbody><tr><td>${r.cfd.country}<small>${esc(r.cfd.country_name)}</small></td><td class="l">${r.cfd.code}</td><td>${cp(r.cfd.net)}</td><td>${cp(r.cfd.foreign_tax)}</td><td>${r.cfd.broker}</td></tr></tbody></table></div><p class="small muted" style="margin-top:8px">Pagaste também ${eur(Math.abs(r.cfd.overnight))} de juros a um dia, ${s.cfd_overnight === "sim" ? "já descontados neste valor" : "que não estão neste valor"}. Podes mudar isso nas opções fiscais.</p></section>` : ""}
  <section><h2>Imposto estimado</h2><div class="cols"><table><tbody><tr><td>Saldo de mais-valias</td><td>${sgn(e.gain_nominal)}</td></tr><tr><td>Saldo depois da exclusão por tempo</td><td>${sgn(e.gain_taxable)}</td></tr>${r.cfd ? `<tr><td>Resultado dos CFD</td><td>${sgn(e.cfd)}</td></tr><tr><td>Saldo conjunto</td><td>${sgn(e.balance)}</td></tr>` : ""}<tr><td>Imposto sobre mais-valias (28%)</td><td>${eur(e.tax_gains)}</td></tr><tr><td>Dividendos e juros brutos</td><td>${eur(e.income_gross)}</td></tr><tr><td>Crédito por imposto pago lá fora</td><td>${eur(-e.credit)}</td></tr><tr><td>Imposto sobre dividendos e juros (28%)</td><td>${eur(e.tax_income)}</td></tr></tbody><tfoot><tr><td>Total a pagar</td><td>${eur(e.total)}</td></tr></tfoot></table>
    <div><h3>E se englobares?</h3><div class="form" id="glob"><label>O teu rendimento coletável em ${y} (€)<input name="taxable_income" inputmode="decimal" value="${esc(s.taxable_income)}" placeholder="24000"></label><button class="btn quiet" data-save="glob">Calcular</button></div>
    ${g ? `<table><thead><tr><th>Imposto adicional</th><th>Taxa de 28%</th><th>Englobando</th></tr></thead><tbody><tr><td>Mais-valias</td><td>${eur(e.tax_gains)}</td><td>${eur(g.gains)}</td></tr><tr><td>Dividendos e juros</td><td>${eur(e.tax_income)}</td><td>${eur(g.income)}</td></tr><tr><td>Ambos</td><td>${eur(e.total)}</td><td>${eur(g.both)}</td></tr></tbody></table><p class="small muted" style="margin-top:8px">Escalões: ${esc(g.source)}. Englobar uma categoria obriga a incluir todos os rendimentos dessa categoria, de todas as corretoras e bancos.</p>${g.mandatory ? `<p class="alert warning">Com este rendimento, o ganho de títulos detidos há menos de 365 dias é de englobamento obrigatório.</p>` : ""}` : `<p class="small muted">Está na nota de liquidação do ano anterior. Fica guardado só neste computador.</p>`}</div></div></section>
  <section><h2>Lista de verificação</h2>${checks.map(([k, t]) => `<label class="check"><input type="checkbox" data-check="${y}-${k}" ${store.get(`c-${y}-${k}`) ? "checked" : ""}><span>${t}</span></label>`).join("")}</section>
  <section><h2>Opções fiscais</h2><p class="muted">Onde as fontes não são unânimes, a escolha é tua.</p><div class="form" id="tax">
    <label>Venda de ETF<select name="etf_sale_code">${["G20", "G01", "G90"].map(c => `<option ${s.etf_sale_code === c ? "selected" : ""}>${c}</option>`).join("")}</select></label><label>Dividendos de ETF<select name="etf_income_code">${["E11", "E22"].map(c => `<option ${s.etf_income_code === c ? "selected" : ""}>${c}</option>`).join("")}</select></label><label>Empréstimo de ações<select name="lending_code">${["E21", "E22"].map(c => `<option ${s.lending_code === c ? "selected" : ""}>${c}</option>`).join("")}</select></label>
    <label>Juros a um dia dos CFD<select name="cfd_overnight">${[["nao", "Não descontar"], ["sim", "Descontar"]].map(([v, l]) => `<option value="${v}" ${s.cfd_overnight === v ? "selected" : ""}>${l}</option>`).join("")}</select></label><label>País da corretora<input name="broker_country" size="4" value="${esc(s.broker_country)}"></label><label>Mudou para o país<input name="broker_country_after" size="4" value="${esc(s.broker_country_after)}"></label><label>Desde<input type="date" name="broker_change_date" value="${esc(s.broker_change_date)}"></label><button class="btn quiet" data-save="tax">Guardar opções</button></div>
    <p class="small muted">196 é Chipre (Trading 212 Markets Ltd) e 276 é Alemanha (Trading 212 EU GmbH). O extrato diz que entidade te servia em cada período. Isto é um apoio ao preenchimento e não substitui um contabilista certificado.</p></section>`;
}

function detail(isin) {
  const p = S.positions.find(p => p.isin === isin); if (!p) return;
  const d = $("#dialog"), divs = S.dividends.entries.filter(e => e.isin === isin).reverse();
  d.innerHTML = `<button class="link close" data-close>Fechar</button><h1>${esc(p.ticker)}</h1><p class="muted">${esc(p.name)}, ${esc(p.isin)}</p>
  ${facts([["Valor", eur(p.value), num(p.qty) + " ações"], ["Custo", eur(p.cost)], ["Retorno total", `<span class="${cls(p.total)}">${sgn(p.total)}</span>`, pct(p.total_pct, 1)], ["Dividendos", eur(p.dividends)], ["XIRR", pct(p.xirr, 1)]])}
  ${p.lots.length ? `<section><h2>Lotes</h2><div class="scroll" style="max-height:300px"><table><thead><tr><th>Comprado em</th><th>Quantidade</th><th>Custo</th><th>Ganho</th><th>Exclusão hoje</th><th>Próximo degrau</th></tr></thead><tbody>${p.lots.map(l => `<tr><td>${day(l.day)}</td><td>${num(l.qty)}</td><td>${eur(l.cost)}</td><td class="${cls(l.value - l.cost)}">${sgn(l.value - l.cost)}</td><td>${pct(l.excl)}</td><td>${l.next ? `${pct(l.next.excl)} em ${day(l.next.date)}` : "máximo atingido"}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
  ${divs.length ? `<section><h2>Dividendos</h2><div class="scroll" style="max-height:240px"><table><thead><tr><th>Data</th><th>Líquido</th><th>Retido</th><th class="l">Nota</th></tr></thead><tbody>${divs.map(e => `<tr><td>${e.approx ? "Total de " + e.d.slice(0, 4) : day(e.d)}</td><td>${eur(e.net)}</td><td>${eur(e.wht)}</td><td class="l">${e.manuf ? "Ação emprestada" : ""}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
  <section><h2>Dados do título</h2><div class="form" id="inst"><label>Tipo<select name="type">${["ETF", "Ação"].map(t => `<option ${p.type === t ? "selected" : ""}>${t}</option>`).join("")}</select></label><label>País da fonte<input name="source_country" size="4" maxlength="2" value="${esc(p.source_country)}"></label><label>Setor<input name="sector" value="${esc(p.sector)}" maxlength="40"></label><label>Símbolo Yahoo<input name="yahoo" size="10" value="${esc(p.yahoo)}"></label><button class="btn" data-inst="${esc(isin)}">Guardar</button></div><p class="small muted">O país da fonte é o da sede da empresa. Num ADR, o ISIN começa por US mas a empresa é de outro país.</p></section>`;
  d.showModal();
}

async function upload(files) {
  if (!files.length) return;
  const f = new FormData(); [...files].forEach(x => f.append("files", x));
  $("#import-out").innerHTML = `<p class="muted">A ler ${files.length} ficheiro${files.length > 1 ? "s" : ""}…</p>`;
  let html;
  try {
    const r = await api("/api/import", { method: "POST", body: f });
    html = r.map(x => `<p class="alert ${x.status === "erro" ? "critical" : x.warnings.length ? "warning" : "good"}"><b>${esc(x.filename)}</b>: ${x.status === "erro" ? esc(x.error) : x.status === "repetido" ? "já estava importado." : x.type === "pdf" ? `${x.status === "relido" ? "lido outra vez" : "lido"}, com ${x.total ? `${x.new} movimentos novos e ` : ""}${x.dividends} dividendos.` : `${x.new} movimentos novos${x.total > x.new ? `, ${x.total - x.new} já existiam` : ""}.`}${x.warnings.map(w => `<br><span class="small">${esc(w)}</span>`).join("")}</p>`).join("");
    await load();
  } catch (e) { html = `<p class="alert critical">${esc(e.message)}</p>`; }
  render(); if ($("#import-out")) $("#import-out").innerHTML = html;
}
async function refreshPrices(b) {
  b.disabled = true; b.textContent = "A atualizar…"; let html;
  try { const r = await api("/api/prices/refresh", { method: "POST" }); await load(); html = `<p class="alert ${r.failed.length ? "warning" : "good"}">${r.ok.length} títulos atualizados.${r.failed.map(f => `<br>${f.isin ? `<button class="link" data-isin="${esc(f.isin)}">${esc(f.ticker)}</button>` : esc(f.ticker)}: ${esc(f.error)}`).join("")}</p>`; }
  catch (e) { html = `<p class="alert critical">${esc(e.message)}</p>`; }
  render(); if ($("#prices-out")) $("#prices-out").innerHTML = html;
}
async function save(id) {
  const json = Object.fromEntries($$("[name]", $("#" + id)).map(i => [i.name, i.type !== "date" && /income|limit/.test(i.name) && i.value ? String(parseNum(i.value)) : i.value.trim()]));
  await api("/api/settings", { method: "PUT", json }); await load(); render(true); toast("Guardado");
}

async function load() { S = await api("/api/state"); }
function render(keep) {
  view = views[location.hash.slice(1)] ? location.hash.slice(1) : "painel";
  $$("nav a").forEach(a => a.getAttribute("href") === "#" + view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  clearCharts();
  const empty = !S.summary.first && view !== "documentos", y = scrollY;
  $("#main").innerHTML = (S.demo ? `<p class="demo">Carteira de demonstração: os dados e as cotações são fictícios.</p>` : "") + (empty ? `<h1>Ainda não há movimentos</h1><p>${S.documents.length ? "O que importaste até agora não tem movimentos. " : ""}Importa o extrato de atividade ou o CSV do histórico da Trading 212 para veres a tua carteira.</p><a class="btn" href="#documentos">Importar documentos</a>` : views[view]());
  document.title = (empty ? "" : $("h1")?.textContent + " | ") + "Invest";
  if (!empty) after[view]?.();
  scrollTo(0, keep ? y : 0);
}

document.addEventListener("click", async ev => {
  const t = ev.target.closest("button"); if (!t) return; const d = t.dataset;
  try {
    if (d.opt) { opt[d.opt] = d.val; render(true); }
    else if (d.sort) { resort(t.closest("table").dataset.table, d.sort); render(true); }
    else if (d.isin) { if ($("#dialog").open) $("#dialog").close(); detail(d.isin); }
    else if ("close" in d) $("#dialog").close();
    else if (d.copy) { await navigator.clipboard.writeText(d.copy); toast("Copiado: " + d.copy); }
    else if (d.del) { if (confirm("Remover este documento e os movimentos que só existem nele?")) { await api("/api/documents/" + d.del, { method: "DELETE" }); await load(); render(true); } }
    else if (d.save) await save(d.save);
    else if (d.inst) { await api("/api/instruments/" + d.inst, { method: "PATCH", json: Object.fromEntries($$("[name]", $("#inst")).map(i => [i.name, i.value])) }); $("#dialog").close(); await load(); render(true); toast("Guardado"); }
    else if (t.id === "pick") $("#file").click();
    else if (t.id === "prices") await refreshPrices(t);
    else if (t.id === "s-go") await simulate();
    else if (t.id === "privacy") { ui.hidden = !ui.hidden; t.setAttribute("aria-pressed", ui.hidden); t.textContent = ui.hidden ? "Mostrar valores" : "Ocultar valores"; render(true); }
    else if (t.id === "theme") { const n = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = n; store.set("theme", n); render(true); }
  } catch (e) { toast(e.message); }
});
document.addEventListener("input", e => { const t = e.target; if (t.id === "r-amount") { store.set("amount", t.value); contribution(); } else if (t.classList.contains("target")) contribution(); else if (/^g-/.test(t.id)) goal(); });
document.addEventListener("change", async e => {
  const t = e.target;
  try {
    if (t.id === "file") await upload(t.files);
    else if (t.id === "s-isin") { fillSale(); $("#s-out").innerHTML = ""; }
    else if (t.dataset.check) t.checked ? store.set("c-" + t.dataset.check, "1") : store.set("c-" + t.dataset.check, "");
    else if (t.dataset.target) { const v = t.value.trim() ? parseNum(t.value) : null; await api("/api/instruments/" + t.dataset.target, { method: "PATCH", json: { target: v } }); S.positions.find(p => p.isin === t.dataset.target).target = v; }
    else if (t.id === "g-goal") await api("/api/settings", { method: "PUT", json: { dividend_goal: String(parseNum(t.value)) } });
    else if (t.id === "diag" && t.files[0]) { const f = new FormData(); f.append("file", t.files[0]); const txt = await api("/api/diagnose", { method: "POST", body: f }); const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([txt], { type: "text/plain" })); a.download = "diagnostico.txt"; a.click(); toast("Diagnóstico descarregado. Revê-o antes de o partilhares."); }
  } catch (err) { toast(err.message); }
});
addEventListener("hashchange", () => { if (S) render(); });
document.documentElement.dataset.theme = store.get("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
Promise.all([load(), document.fonts.load('15px "Public Sans"').catch(() => {})]).then(() => render()).catch(e => { $("#main").innerHTML = `<h1>Não consegui abrir a carteira</h1><p>${esc(e.message)}</p>`; });
