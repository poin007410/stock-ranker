/* 종목 순위 사이트. 빌드 도구 없이 동작하는 단일 스크립트. */
"use strict";

// ---------- 저장(이 기기) ----------
const LS = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem(k); } catch {} },
};

function detectRepo() {
  const h = location.hostname;
  if (h.endsWith(".github.io")) {
    const owner = h.split(".")[0];
    const seg = location.pathname.split("/").filter(Boolean)[0];
    return { owner, repo: seg || `${owner}.github.io` };
  }
  return { owner: "", repo: "" };
}

const DEFAULT_RULES = { rankTop: 30, holdDays: 30, lossPct: 10 };
const cfg = () => {
  const auto = detectRepo();
  const c = LS.get("cfg", {});
  return {
    owner: c.owner || auto.owner, repo: c.repo || auto.repo, dataRepo: c.dataRepo || "stock-data",
    token: c.token || "", rules: { ...DEFAULT_RULES, ...(c.rules || {}) },
  };
};
const saveCfg = (patch) => LS.set("cfg", { ...LS.get("cfg", {}), ...patch });

// ---------- 상태 ----------
const S = {
  market: LS.get("market", "kr"),
  tab: "picks",
  data: {},              // market -> {latest, history, ranks} | {missing:true}
  holdings: null,        // {kr:[], us:[]}
  holdingsSha: null,
  holdingsError: null,
  query: "",
};

// ---------- 유틸 ----------
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const cls = (x) => (x == null || Math.abs(x) < 0.0005 ? "flat" : x > 0 ? "up" : "down");
const pct = (x, d = 1, sign = true) => (x == null || isNaN(x) ? "-" : `${sign && x > 0 ? "+" : ""}${(x * 100).toFixed(d)}%`);
const money = (v, m = S.market) => {
  if (v == null || isNaN(v)) return "-";
  return m === "kr" ? `${Math.round(v).toLocaleString("ko-KR")}원` : `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};
const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10); // 한국 날짜
const daysBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / 86400e3);
const fmtDate = (d) => (d ? `${Number(d.slice(5, 7))}월 ${Number(d.slice(8, 10))}일` : "");
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), 2600);
}

// ---------- 데이터 읽기 ----------
async function fetchJSON(url) {
  const r = await fetch(`${url}?v=${Date.now()}`, { cache: "no-store" });
  if (!r.ok) throw Object.assign(new Error(`${r.status}`), { status: r.status });
  return r.json();
}

async function loadMarket(m, force = false) {
  if (S.data[m] && !force) return S.data[m];
  try {
    const [latest, history, ranks, prices] = await Promise.all([
      fetchJSON(`data/${m}/latest.json`), fetchJSON(`data/${m}/history.json`),
      fetchJSON(`data/${m}/ranks.json`).catch(() => ({})),
      fetchJSON(`data/${m}/prices.json`).catch(() => null),
    ]);
    S.data[m] = { latest, history, ranks, prices };
  } catch (e) {
    S.data[m] = { missing: true };
  }
  return S.data[m];
}

// ---------- GitHub (매수 기록 저장소, 분석 실행) ----------
async function gh(path, opts = {}) {
  const c = cfg();
  const r = await fetch(`https://api.github.com${path}`, {
    ...opts,
    headers: {
      Accept: "application/vnd.github+json", Authorization: `Bearer ${c.token}`,
      "X-GitHub-Api-Version": "2022-11-28", ...(opts.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (r.status === 204) return null;
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.message || `GitHub 오류 ${r.status}`), { status: r.status });
  return body;
}
const b64encode = (s) => { const b = new TextEncoder().encode(s); let bin = ""; b.forEach((x) => (bin += String.fromCharCode(x))); return btoa(bin); };
const b64decode = (s) => new TextDecoder().decode(Uint8Array.from(atob(s.replace(/\n/g, "")), (ch) => ch.charCodeAt(0)));

async function loadHoldings() {
  const c = cfg();
  if (!c.token || !c.owner) { S.holdings = null; return null; }
  try {
    const f = await gh(`/repos/${c.owner}/${c.dataRepo}/contents/holdings.json`);
    S.holdings = JSON.parse(b64decode(f.content));
    S.holdingsSha = f.sha;
  } catch (e) {
    if (e.status === 404) {
      // 저장소는 있는데 파일이 아직 없으면 빈 기록으로 시작
      try { await gh(`/repos/${c.owner}/${c.dataRepo}`); S.holdings = { kr: [], us: [] }; S.holdingsSha = null; S.holdingsError = null; return S.holdings; }
      catch { S.holdingsError = `기록 저장소 "${c.dataRepo}"를 찾을 수 없어요. GitHub에서 비공개 저장소를 만들고 토큰 권한에 포함했는지 확인해 주세요.`; }
    } else if (e.status === 401) {
      S.holdingsError = "토큰이 올바르지 않거나 만료됐어요. 설정에서 새 토큰을 넣어 주세요.";
    } else {
      S.holdingsError = `기록을 불러오지 못했어요: ${e.message}`;
    }
    S.holdings = null;
    return null;
  }
  S.holdings.kr ||= []; S.holdings.us ||= [];
  S.holdingsError = null;
  return S.holdings;
}

// 항상 최신 기록에 변경을 적용해서 저장 (다른 기기에서 바꾼 내용도 보존)
async function mutateHoldings(fn, message) {
  const c = cfg();
  for (let attempt = 0; attempt < 3; attempt++) {
    await loadHoldings();
    if (!S.holdings) throw new Error(S.holdingsError || "기록 저장소에 연결되지 않았어요.");
    fn(S.holdings);
    try {
      const res = await gh(`/repos/${c.owner}/${c.dataRepo}/contents/holdings.json`, {
        method: "PUT",
        body: JSON.stringify({ message, content: b64encode(JSON.stringify(S.holdings, null, 2)), ...(S.holdingsSha ? { sha: S.holdingsSha } : {}) }),
      });
      S.holdingsSha = res.content.sha;
      return;
    } catch (e) {
      if (e.status !== 409 && e.status !== 422) throw e;
    }
  }
  throw new Error("저장이 계속 충돌했어요. 잠시 후 다시 시도해 주세요.");
}

async function runAnalysis(market) {
  const c = cfg();
  const repo = await gh(`/repos/${c.owner}/${c.repo}`);
  await gh(`/repos/${c.owner}/${c.repo}/actions/workflows/update.yml/dispatches`, {
    method: "POST", body: JSON.stringify({ ref: repo.default_branch || "main", inputs: { market } }),
  });
}
async function lastRun() {
  const c = cfg();
  const r = await gh(`/repos/${c.owner}/${c.repo}/actions/workflows/update.yml/runs?per_page=1`);
  return r.workflow_runs?.[0] || null;
}

// ---------- 계산 ----------
function priceSeries(d, t) {
  const h = d.history; const arr = h.close?.[t]; if (!arr) return [];
  return h.dates.map((dt, i) => [dt, arr[i]]).filter(([, v]) => v != null);
}
// 실시간 가격은 마지막 분석보다 나중에 받은 것만 쓴다 (그 전 것은 종가보다 오래됨)
function liveOK(d) { return !!(d.prices && d.prices.generated_at > d.latest.generated_at); }
function live(d, t) { return liveOK(d) ? d.prices.prices?.[t] || null : null; }
const kstTime = (iso) => new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });
const kstDay = (iso) => new Date(iso).toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric" });
// 받은 가격들의 실제 마지막 거래 시각과 장 마감 여부
function liveStamp(p) {
  const times = Object.values(p.prices || {}).map((x) => Date.parse(x.time)).filter((x) => !isNaN(x));
  const last = times.length ? Math.max(...times) : Date.parse(p.generated_at);
  const iso = new Date(last).toISOString();
  const closed = p.market === "KR"
    ? Object.values(p.prices || {}).some((x) => x.status && x.status !== "OPEN")
    : Date.parse(p.generated_at) - last > 30 * 60e3;
  return { text: `${kstDay(iso)} ${kstTime(iso)}${closed ? " (장 마감)" : ""}`, closed };
}
function todayChip(d, t) {
  const l = live(d, t);
  return l && l.change_pct != null ? ` <small class="${cls(l.change_pct)}">오늘 ${pct(l.change_pct)}</small>` : "";
}
function currentPrice(d, t) {
  const l = live(d, t);
  if (l) return l.price;
  const s = d.latest.stocks[t]?.close;
  if (s != null) return s;
  const ps = priceSeries(d, t); return ps.length ? ps[ps.length - 1][1] : null;
}
function stockName(d, t) { return d.latest.stocks[t]?.name || d.history.names?.[t] || t; }
function marketSince(d, date) {
  const h = d.history; if (!h.market?.length) return null;
  let i = h.dates.findIndex((x) => x >= date); if (i < 0) return null;
  return h.market[h.market.length - 1] / h.market[i] - 1;
}
function rankSeries(d, t, since = "") {
  return Object.keys(d.ranks || {}).sort().filter((dt) => dt >= since).map((dt) => [dt, d.ranks[dt][t] ?? null]);
}
function holdingView(d, h) {
  const rules = cfg().rules;
  const cur = h.status === "closed" ? h.sell_price : currentPrice(d, h.ticker);
  const ret = cur != null ? cur / h.buy_price - 1 : null;
  const endDate = h.status === "closed" ? h.sell_date : d.latest.asof;
  const held = daysBetween(h.buy_date, endDate);
  const st = d.latest.stocks[h.ticker];
  const mkt = h.status === "closed" ? null : marketSince(d, h.buy_date);
  const alerts = [];
  if (h.status !== "closed") {
    if (!st) alerts.push("순위 대상에서 빠짐");
    else if (st.pct < 1 - rules.rankTop / 100) alerts.push(`순위가 상위 ${rules.rankTop}% 밖`);
    if (held >= rules.holdDays) alerts.push(`보유 ${held}일 경과`);
    if (ret != null && ret <= -rules.lossPct / 100) alerts.push(`손실 ${pct(ret, 1, false)}`);
  }
  return { cur, ret, held, st, mkt, alerts, value: cur != null ? cur * (h.qty || 0) : null };
}
function journal(d, h) {
  const since = h.buy_date, until = h.status === "closed" ? h.sell_date : "9999";
  const items = [];
  const ev = (d.history.events?.[h.ticker] || []).filter(([dt]) => dt >= since && dt <= until);
  // 같은 사건이 며칠 연달아 일어나면 한 줄로 묶기 (마지막 날짜에 "n일 연속")
  const streak = {};
  for (const [dt, code, v] of ev) {
    const s = streak[code];
    let text = d.history.event_text?.[code] || code;
    if ((code === "jump" || code === "drop") && v != null) text += ` (${pct(v)})`;
    if (s && daysBetween(s.last, dt) <= 4 && code !== "jump" && code !== "drop") {
      s.n += 1; s.last = dt; s.item[0] = dt; s.item[1] = `${text} (${s.n}일 연속)`;
    } else {
      const item = [dt, text]; items.push(item); streak[code] = { n: 1, last: dt, item };
    }
  }
  let prev = null;
  for (const [dt, p] of rankSeries(d, h.ticker, since)) {
    if (dt > until) break;
    if (p == null) { if (prev != null) items.push([dt, "순위 대상에서 빠짐"]); prev = null; continue; }
    if (prev != null && Math.abs(p - prev) >= 0.2) items.push([dt, `순위 ${p > prev ? "상승" : "하락"}: 상위 ${Math.max(1, Math.round((1 - prev) * 100))}% → ${Math.max(1, Math.round((1 - p) * 100))}%`]);
    prev = p;
  }
  items.push([h.buy_date, `매수 ${money(h.buy_price)} × ${h.qty}주`]);
  if (h.status === "closed") items.push([h.sell_date, `매도 ${money(h.sell_price)} (수익률 ${pct(h.sell_price / h.buy_price - 1)})`]);
  return items.sort((a, b) => (a[0] < b[0] ? 1 : a[0] > b[0] ? -1 : 0));
}

// ---------- 그래프 ----------
function lineChart(series, { height = 160, baseline = null, fmt = (v) => v, yMin = null, yMax = null } = {}) {
  const W = 340, H = height, L = 44, R = 8, T = 10, B = 22;
  const all = series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => v != null);
  if (baseline != null) all.push(baseline);
  if (!all.length) return `<p class="muted">그래프를 그릴 데이터가 아직 없어요.</p>`;
  let lo = yMin ?? Math.min(...all), hi = yMax ?? Math.max(...all);
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.08; if (yMin == null) lo -= pad; if (yMax == null) hi += pad;
  const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort();
  const xi = new Map(xs.map((x, i) => [x, i]));
  const px = (x) => L + (xs.length < 2 ? 0 : (xi.get(x) / (xs.length - 1)) * (W - L - R));
  const py = (v) => T + ((hi - v) / (hi - lo)) * (H - T - B);
  let g = "";
  for (let k = 0; k < 4; k++) {
    const v = lo + ((hi - lo) * k) / 3, y = py(v);
    g += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="#E4E9E7"/><text x="${L - 6}" y="${y + 4}" font-size="10" text-anchor="end" fill="#5A6578">${esc(fmt(v))}</text>`;
  }
  if (baseline != null) g += `<line x1="${L}" x2="${W - R}" y1="${py(baseline)}" y2="${py(baseline)}" stroke="#9AA4B2" stroke-dasharray="3 3"/>`;
  if (xs.length) {
    g += `<text x="${L}" y="${H - 6}" font-size="10" fill="#5A6578">${esc(xs[0])}</text><text x="${W - R}" y="${H - 6}" font-size="10" text-anchor="end" fill="#5A6578">${esc(xs[xs.length - 1])}</text>`;
  }
  for (const s of series) {
    let dpath = "", pen = false;
    for (const [x, v] of s.points) {
      if (v == null) { pen = false; continue; }
      dpath += `${pen ? "L" : "M"}${px(x).toFixed(1)},${py(v).toFixed(1)}`; pen = true;
    }
    g += `<path d="${dpath}" fill="none" stroke="${s.color}" stroke-width="2" ${s.dash ? 'stroke-dasharray="5 4"' : ""} stroke-linejoin="round"/>`;
  }
  const legend = series.length > 1 ? `<div class="legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>` : "";
  return `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img">${g}</svg>${legend}</div>`;
}

const gauge = (p) => {
  if (p == null) return "";
  const cut = 100 - cfg().rules.rankTop;
  return `<div class="gauge" aria-label="순위 위치" style="background:linear-gradient(90deg,#E9ECEB 0 ${cut}%,var(--teal-soft) ${cut}% 100%)"><i style="left:${(p * 100).toFixed(1)}%"></i></div><div class="gauge-labels"><span>하위</span><span>색칠된 곳이 상위 ${cfg().rules.rankTop}%</span><span>상위</span></div>`;
};

// ---------- 화면: 추천 ----------
function renderPicks(d) {
  const L = d.latest;
  const held = new Set((S.holdings?.[S.market] || []).filter((h) => h.status !== "closed").map((h) => h.ticker));
  const q = S.query.trim().toLowerCase();
  let list;
  if (q) {
    list = Object.keys(L.stocks).filter((t) => t.toLowerCase().includes(q) || L.stocks[t].name.toLowerCase().includes(q)).slice(0, 50);
  } else list = L.picks;
  const total = Object.keys(L.stocks).length;
  const rows = list.map((t) => {
    const s = L.stocks[t];
    return `<li><button class="row" data-stock="${esc(t)}">
      <span class="rank num r${s.rank}">${s.rank}</span>
      <span><span class="name">${esc(s.name)}</span><span class="code">${esc(t)}</span>${held.has(t) ? '<span class="chip">보유 중</span>' : ""}</span>
      <span class="rets num"><b class="${cls(s.ret_1m)}">${pct(s.ret_1m)}</b><br><small>1개월</small></span>
      <span class="why">${esc(s.reasons)}</span>
    </button></li>`;
  }).join("");
  return `
    <h1>${q ? "검색 결과" : `한 달 뒤가 기대되는 ${L.picks.length}종목`}</h1>
    <p class="lead">${q ? `전체 ${total}종목 중에서 찾았어요.` : `대상 ${total}종목을 ${esc(L.winner)} 방식으로 순위를 매겼어요.${L.warning ? "" : " 과거 검증에서 순위를 더 잘 맞혔던 방식이에요."}`}</p>
    ${L.warning ? `<div class="banner">${esc(L.warning)}</div>` : ""}
    <input class="search" type="search" placeholder="종목 이름이나 코드로 찾기" value="${esc(S.query)}" aria-label="종목 검색">
    <ul class="list">${rows || `<li class="empty">"${esc(S.query)}"에 맞는 종목이 없어요.</li>`}</ul>
    <p class="foot">공부와 참고를 위한 정보이며 투자 권유가 아닙니다.</p>`;
}

function stockSheet(d, t) {
  const L = d.latest, s = L.stocks[t];
  const name = stockName(d, t);
  const ps = priceSeries(d, t);
  const ev = (d.history.events?.[t] || []).slice(-6).reverse();
  const holding = (S.holdings?.[S.market] || []).find((h) => h.ticker === t && h.status !== "closed");
  return `
    <h1 id="sheet-title">${esc(name)} <small>${esc(t)}</small></h1>
    ${s ? `<p class="lead">오늘 순위 <b class="num">${s.rank}위</b> / ${Object.keys(L.stocks).length}종목 (상위 ${Math.max(1, Math.round((1 - s.pct) * 100))}%)</p>${gauge(s.pct)}` : `<p class="lead">지금은 순위 대상이 아니에요.</p>`}
    <div class="kv">
      <div><span>현재가</span><b class="num">${money(currentPrice(d, t))}</b>${todayChip(d, t)}</div>
      <div><span>변동성(연)</span><b class="num">${s ? pct(s.vol_60, 0, false) : "-"}</b></div>
      <div><span>1개월</span><b class="num ${cls(s?.ret_1m)}">${pct(s?.ret_1m)}</b></div>
      <div><span>6개월</span><b class="num ${cls(s?.ret_6m)}">${pct(s?.ret_6m)}</b></div>
    </div>
    ${s ? `<h2>뽑힌 이유</h2><p>${esc(s.reasons)}</p>` : ""}
    <h2>최근 1년 가격</h2>
    ${lineChart([{ name: "가격", color: "#18233A", points: ps }], { fmt: (v) => (S.market === "kr" ? Math.round(v).toLocaleString("ko-KR") : v.toFixed(0)) })}
    ${ev.length ? `<h2>최근 주요 변화</h2><ul class="log">${ev.map(([dt, code, v]) => `<li><time>${esc(dt)}</time><span>${esc(d.history.event_text?.[code] || code)}${(code === "jump" || code === "drop") && v != null ? ` (${pct(v)})` : ""}</span></li>`).join("")}</ul>` : ""}
    <div class="actions">
      ${holding ? `<button class="btn ghost block" data-open-holding="${esc(holding.id)}">내 종목에서 보기</button>`
               : `<button class="btn primary block" data-buy="${esc(t)}">샀어요 기록하기</button>`}
    </div>`;
}

function buySheet(d, t) {
  return `
    <h1 id="sheet-title">${esc(stockName(d, t))} 매수 기록</h1>
    <p class="lead">기록해 두면 이 종목의 수익률과 순위 변화를 매일 이어서 보여드려요.</p>
    <form id="buy-form">
      <label for="b-date">산 날짜</label><input id="b-date" type="date" required value="${today()}" max="${today()}">
      <div class="field-row">
        <div><label for="b-price">산 가격 (1주)</label><input id="b-price" type="number" inputmode="decimal" step="any" min="0" required value="${currentPrice(d, t) ?? ""}"></div>
        <div><label for="b-qty">수량 (주)</label><input id="b-qty" type="number" inputmode="decimal" step="any" min="0" required value="1"></div>
      </div>
      <label for="b-memo">메모 (선택)</label><input id="b-memo" type="text" maxlength="200" placeholder="예: 추천 3위라서 소액 매수">
      <div class="actions"><button class="btn primary block" type="submit">기록 저장</button></div>
      <p class="status" id="buy-status"></p>
    </form>`;
}

// ---------- 화면: 내 종목 ----------
function needConnect() {
  const c = cfg();
  if (!c.token) return `<div class="empty"><b>먼저 기록 저장소를 연결해 주세요</b>매수 기록은 내 GitHub 비공개 저장소에 저장돼요. 설정에서 한 번만 연결하면 돼요.<div class="actions"><button class="btn primary" data-goto="settings">설정으로 가기</button></div></div>`;
  if (S.holdingsError) return `<div class="banner">${esc(S.holdingsError)}</div><div class="actions"><button class="btn ghost" data-goto="settings">설정 확인하기</button></div>`;
  return null;
}

function renderMine(d) {
  const block = needConnect(); if (block) return `<h1>내 종목</h1>${block}`;
  if (!S.holdings) return `<h1>내 종목</h1><p class="lead">기록을 불러오는 중…</p>`;
  const all = S.holdings[S.market] || [];
  const open = all.filter((h) => h.status !== "closed"), closed = all.filter((h) => h.status === "closed");
  if (!all.length) return `<h1>내 종목</h1><div class="empty"><b>아직 기록한 종목이 없어요</b>추천 화면에서 종목을 누르고 "샀어요 기록하기"를 눌러 주세요.<div class="actions"><button class="btn primary" data-goto="picks">추천 보러 가기</button></div></div>`;
  let cost = 0, value = 0;
  const cards = open.map((h) => {
    const v = holdingView(d, h);
    cost += h.buy_price * h.qty; value += v.value ?? h.buy_price * h.qty;
    return `<button class="hold" data-open-holding="${esc(h.id)}">
      <div class="hold-head"><span class="name">${esc(h.name)}</span><span class="ret num ${cls(v.ret)}">${pct(v.ret)}</span></div>
      <dl>
        <div><dt>현재가</dt><dd class="num">${money(v.cur)}${todayChip(d, h.ticker)}</dd></div>
        <div><dt>시장 평균은</dt><dd class="num ${cls(v.mkt)}">${pct(v.mkt)}</dd></div>
        <div><dt>오늘 순위</dt><dd class="num">${v.st ? `상위 ${Math.max(1, Math.round((1 - v.st.pct) * 100))}%` : "대상 밖"}</dd></div>
      </dl>
      ${v.alerts.length ? `<div class="alerts">${v.alerts.map((a) => `<span class="chip warn">${esc(a)}</span>`).join("")}</div>` : ""}
    </button>`;
  }).join("");
  const tot = cost ? value / cost - 1 : null;
  const past = closed.slice().sort((a, b) => (a.sell_date < b.sell_date ? 1 : -1)).map((h) => {
    const r = h.sell_price / h.buy_price - 1;
    return `<li><button class="row" data-open-holding="${esc(h.id)}" style="grid-template-columns:1fr auto">
      <span><span class="name">${esc(h.name)}</span><br><small>${fmtDate(h.buy_date)} → ${fmtDate(h.sell_date)}</small></span>
      <span class="rets num"><b class="${cls(r)}">${pct(r)}</b></span></button></li>`;
  }).join("");
  return `
    <h1>내 종목</h1>
    ${open.length ? `<div class="total"><small>보유 ${open.length}종목 평가 수익률</small><div class="big num ${cls(tot)}">${pct(tot)}</div><small class="num">${money(cost)} → ${money(value)}</small></div>${cards}` : `<p class="lead">지금 보유 중인 종목은 없어요.</p>`}
    <p class="muted" style="font-size:13px">알림은 팔라는 뜻이 아니에요. 처음 샀던 근거를 다시 살펴볼 때라는 표시예요.</p>
    ${closed.length ? `<h2>지난 거래</h2><ul class="list">${past}</ul>` : ""}`;
}

function holdingSheet(d, h) {
  const v = holdingView(d, h);
  const ps = priceSeries(d, h.ticker).filter(([dt]) => dt >= h.buy_date && (h.status !== "closed" || dt <= h.sell_date));
  const rs = rankSeries(d, h.ticker, h.buy_date).map(([dt, p]) => [dt, p == null ? null : Math.round(p * 100)]);
  const items = journal(d, h);
  const closed = h.status === "closed";
  return `
    <h1 id="sheet-title">${esc(h.name)} <small>${esc(h.ticker)}</small></h1>
    <p class="lead">${fmtDate(h.buy_date)} 매수${closed ? `, ${fmtDate(h.sell_date)} 매도` : ""} (${v.held}일)${h.memo ? `<br>메모: ${esc(h.memo)}` : ""}</p>
    <div class="kv">
      <div><span>${closed ? "최종 수익률" : "수익률"}</span><b class="num ${cls(v.ret)}">${pct(v.ret)}</b></div>
      <div><span>${closed ? "판 가격" : "현재가"}</span><b class="num">${money(v.cur)}</b>${closed ? "" : todayChip(d, h.ticker)}</div>
      <div><span>산 가격 × 수량</span><b class="num" style="font-size:15px">${money(h.buy_price)} × ${h.qty}</b></div>
      <div><span>${closed ? "손익" : "평가 손익"}</span><b class="num ${cls(v.ret)}">${v.cur != null ? money((v.cur - h.buy_price) * h.qty) : "-"}</b></div>
    </div>
    ${!closed && v.st ? `<p>오늘 순위 <b>${v.st.rank}위</b> (상위 ${Math.max(1, Math.round((1 - v.st.pct) * 100))}%)</p>${gauge(v.st.pct)}` : ""}
    ${v.alerts.length ? `<div class="alerts">${v.alerts.map((a) => `<span class="chip warn">${esc(a)}</span>`).join("")}</div>` : ""}
    <h2>매수 후 가격</h2>
    ${lineChart([{ name: "가격", color: "#18233A", points: ps }], { baseline: h.buy_price, fmt: (v) => (S.market === "kr" ? Math.round(v).toLocaleString("ko-KR") : v.toFixed(0)) })}
    <h2>매수 후 순위 위치</h2>
    ${rs.filter(([, p]) => p != null).length >= 2 ? lineChart([{ name: "순위 백분위", color: "#0E6B61", points: rs }], { yMin: 0, yMax: 100, baseline: 100 - cfg().rules.rankTop, height: 130, fmt: (v) => `${Math.round(v)}` }) + `<p class="muted" style="font-size:12px">100에 가까울수록 상위예요. 점선 위가 상위 ${cfg().rules.rankTop}%예요.</p>` : `<p class="muted">순위 기록은 매일 분석할 때마다 쌓여요. 이틀 이상 쌓이면 그래프가 보여요.</p>`}
    <h2>변화 일지</h2>
    <ul class="log">${items.map(([dt, t]) => `<li><time>${esc(dt)}</time><span>${esc(t)}</span></li>`).join("")}</ul>
    <div class="actions">
      ${closed ? "" : `<button class="btn primary block" data-sell="${esc(h.id)}">팔았어요 기록하기</button>`}
      <button class="btn danger block" data-delete="${esc(h.id)}">이 기록 삭제</button>
    </div>`;
}

function sellSheet(d, h) {
  return `
    <h1 id="sheet-title">${esc(h.name)} 매도 기록</h1>
    <form id="sell-form">
      <label for="s-date">판 날짜</label><input id="s-date" type="date" required value="${today()}" min="${h.buy_date}" max="${today()}">
      <label for="s-price">판 가격 (1주)</label><input id="s-price" type="number" inputmode="decimal" step="any" min="0" required value="${currentPrice(d, h.ticker) ?? ""}">
      <div class="actions"><button class="btn primary block" type="submit">매도 저장</button></div>
      <p class="status" id="sell-status"></p>
    </form>`;
}

// ---------- 화면: 성적표 ----------
// IC의 t값: 2 이상이면 통계적으로 의미 있는 수준
function trust(t) {
  if (t == null || isNaN(t)) return "-";
  if (t >= 2) return '<b class="used">높음</b>';
  if (t >= 1) return "보통";
  return '<span class="muted">낮음</span>';
}
function renderRecord(d) {
  const L = d.latest, names = Object.keys(L.summaries);
  const row = (label, f) => `<tr><td>${label}</td>${names.map((n) => `<td class="num">${f(L.summaries[n])}</td>`).join("")}</tr>`;
  const s0 = L.summaries[names[0]] || {};
  const colors = { "점수표": "#2F6BDB", "머신러닝": "#0E6B61", "가치+수익성": "#B4570B", "시장 평균": "#9AA4B2" };
  const eq = L.equity || {};
  const keys = [...names, "시장 평균"];
  const series = keys.filter((k) => eq[k]?.length).map((k) => ({
    name: k, color: colors[k] || "#7A4FB5", dash: k === "시장 평균", points: eq.dates.map((dt, i) => [dt, (eq[k][i] - 1) * 100]),
  }));
  return `
    <h1>과거에 얼마나 맞았나</h1>
    <p class="lead">${s0.start ? `${s0.start.slice(0, 7)}부터 ${s0.end.slice(0, 7)}까지 ${s0.months}개월 동안,` : ""} 매달 말 그때 알 수 있던 정보만으로 상위 ${L.top_n}종목을 골라 한 달 보유했다고 가정했어요. 거래비용(왕복 ${(L.cost * 100).toFixed(1)}%)은 뺐어요.</p>
    <table class="score-table">
      <thead><tr><th></th>${names.map((n) => `<th class="${n === L.winner ? "used" : ""}">${esc(n)}${n === L.winner ? "<br><small>지금 사용 중</small>" : ""}</th>`).join("")}</tr></thead>
      <tbody>
        ${row("적중률", (s) => pct(s.hit_rate, 1, false))}
        ${row("시장을 이긴 달", (s) => pct(s.beat_rate, 0, false))}
        ${row("연평균 수익률", (s) => pct(s.ann_port))}
        ${row("시장 평균", (s) => pct(s.ann_mkt))}
        ${row("연평균 초과수익", (s) => `<b class="${cls(s.ann_excess)}">${pct(s.ann_excess)}</b>`)}
        ${row("예측 상관(IC)", (s) => (s.ic_mean == null ? "-" : s.ic_mean.toFixed(3)))}
        ${row("믿을 만한 정도", (s) => trust(s.ic_t))}
      </tbody>
    </table>
    ${L.warning ? `<div class="banner">${esc(L.warning)}</div>` : ""}
    <h2>누적 수익</h2>
    ${lineChart(series, { height: 200, baseline: 0, fmt: (v) => `${Math.round(v)}%` })}
    <h2>읽는 법</h2>
    <ul class="explain">
      <li>적중률: 뽑은 종목 중 다음 달 시장 평균보다 더 오른 비율이에요. 50%를 조금만 넘어도 의미가 있어요.</li>
      <li>예측 상관(IC): 0보다 크면 예측력이 있고, 0.03 이상이면 양호해요.</li>
      <li>믿을 만한 정도: 예측 상관이 매달 꾸준했는지 본 거예요. "낮음"이면 과거 성적이 운이었을 수 있어요.</li>
      <li>연평균 초과수익은 크게 오른 몇 종목 때문에 부풀려지기 쉬워요. 적중률과 믿을 만한 정도를 함께 보세요.</li>
      ${(L.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}
      <li>과거에 통한 패턴이 앞으로도 통한다는 보장은 없어요. 20종목에 나눠 담는 것을 전제로 한 결과예요.</li>
    </ul>`;
}

// ---------- 화면: 설정 ----------
function renderSettings() {
  const c = cfg();
  return `
    <h1>설정</h1>
    <h2>기록 저장소 연결</h2>
    <p class="lead">매수 기록은 내 GitHub 비공개 저장소에 저장돼요. 토큰은 이 기기 브라우저에만 저장돼요.</p>
    <form id="cfg-form">
      <div class="field-row">
        <div><label for="c-owner">GitHub 아이디</label><input id="c-owner" type="text" autocapitalize="off" value="${esc(c.owner)}" required></div>
        <div><label for="c-repo">사이트 저장소</label><input id="c-repo" type="text" autocapitalize="off" value="${esc(c.repo)}" required></div>
      </div>
      <label for="c-data">기록 저장소 (비공개)</label><input id="c-data" type="text" autocapitalize="off" value="${esc(c.dataRepo)}" required>
      <label for="c-token">GitHub 토큰</label><input id="c-token" type="password" autocomplete="off" placeholder="${c.token ? "저장됨 (바꾸려면 새로 입력)" : "github_pat_로 시작하는 토큰"}">
      <div class="actions"><button class="btn primary block" type="submit">저장하고 연결 확인</button></div>
      <p class="status" id="cfg-status"></p>
    </form>
    ${c.token ? `<button class="btn ghost block" id="disconnect" style="margin-top:8px">이 기기에서 토큰 지우기</button>` : ""}

    <h2>지금 분석하기</h2>
    <p class="lead">평일에는 자동으로 분석해요 (국내 오후 4시 40분, 미국 오전 7시). 기다리지 않고 바로 분석하려면 눌러 주세요. 10~20분 걸려요.</p>
    <div class="field-row">
      <select id="run-market" aria-label="분석할 시장"><option value="all">국내와 미국</option><option value="kr">국내만</option><option value="us">미국만</option></select>
      <button class="btn primary" id="run-now">분석 시작</button>
    </div>
    <p class="status" id="run-status"></p>

    <h2>알림 기준</h2>
    <form id="rules-form">
      <label for="r-rank">순위가 상위 몇 % 밖으로 밀리면 알릴까요</label><input id="r-rank" type="number" min="5" max="95" value="${c.rules.rankTop}">
      <label for="r-days">보유 며칠이 지나면 알릴까요</label><input id="r-days" type="number" min="1" max="365" value="${c.rules.holdDays}">
      <label for="r-loss">손실이 몇 %를 넘으면 알릴까요</label><input id="r-loss" type="number" min="1" max="90" value="${c.rules.lossPct}">
      <div class="actions"><button class="btn ghost block" type="submit">알림 기준 저장</button></div>
    </form>

    <h2>홈 화면에 추가하기</h2>
    <ul class="explain">
      <li>아이폰: Safari에서 공유 버튼 → "홈 화면에 추가"</li>
      <li>안드로이드: Chrome 메뉴(⋮) → "홈 화면에 추가" 또는 "앱 설치"</li>
    </ul>
    <p class="foot">공부와 참고를 위한 정보이며 투자 권유가 아닙니다. 투자 판단과 그 결과의 책임은 본인에게 있습니다.</p>`;
}

// ---------- 렌더링 ----------
async function render() {
  document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.market === S.market)));
  document.querySelectorAll(".tabs button").forEach((b) => (b.dataset.tab === S.tab ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  const view = $("#view");
  if (S.tab === "settings") { view.innerHTML = renderSettings(); $("#asof").textContent = ""; bindSettings(); return; }
  const d = await loadMarket(S.market);
  if (d.missing) {
    $("#asof").textContent = "";
    view.innerHTML = `<div class="empty"><b>아직 분석 결과가 없어요</b>처음 설정한 직후라면 설정에서 "분석 시작"을 눌러 주세요. 첫 분석은 10~20분 걸려요.<div class="actions"><button class="btn primary" data-goto="settings">설정으로 가기</button></div></div>`;
    return;
  }
  $("#asof").innerHTML = liveOK(d)
    ? `순위: ${fmtDate(d.latest.asof)} 종가<br>가격: ${liveStamp(d.prices).text}`
    : `${fmtDate(d.latest.asof)} 종가 기준`;
  if (S.tab === "picks") view.innerHTML = renderPicks(d);
  else if (S.tab === "mine") view.innerHTML = renderMine(d);
  else view.innerHTML = renderRecord(d);
}

function openSheet(html) {
  $("#sheet-content").innerHTML = html;
  $("#sheet").hidden = false;
  document.body.style.overflow = "hidden";
  $(".sheet-body").scrollTop = 0;
  ($("#sheet-content input") || $(".sheet-x")).focus({ preventScroll: true });
}
function closeSheet() { $("#sheet").hidden = true; document.body.style.overflow = ""; }

function findHolding(id) { return (S.holdings?.[S.market] || []).find((h) => h.id === id); }

// ---------- 이벤트 ----------
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button, [data-close]");
  if (!t) return;
  const d = S.data[S.market];
  if (t.dataset.market) { S.market = t.dataset.market; LS.set("market", S.market); S.query = ""; closeSheet(); render(); return; }
  if (t.dataset.tab) { S.tab = t.dataset.tab; closeSheet(); render(); window.scrollTo(0, 0); return; }
  if (t.dataset.goto) { S.tab = t.dataset.goto; closeSheet(); render(); return; }
  if ("close" in t.dataset) { closeSheet(); return; }
  if (t.dataset.stock) { openSheet(stockSheet(d, t.dataset.stock)); return; }
  if (t.dataset.buy) {
    if (needConnect()) { closeSheet(); S.tab = "settings"; render(); toast("먼저 기록 저장소를 연결해 주세요"); return; }
    openSheet(buySheet(d, t.dataset.buy)); bindBuy(d, t.dataset.buy); return;
  }
  if (t.dataset.openHolding) { const h = findHolding(t.dataset.openHolding); if (h) openSheet(holdingSheet(d, h)); return; }
  if (t.dataset.sell) { const h = findHolding(t.dataset.sell); if (h) { openSheet(sellSheet(d, h)); bindSell(d, h); } return; }
  if (t.dataset.delete) {
    const h = findHolding(t.dataset.delete);
    if (!h || !confirm(`${h.name} 기록을 삭제할까요? 되돌릴 수 없어요.`)) return;
    t.disabled = true;
    try {
      await mutateHoldings((H) => { H[S.market] = H[S.market].filter((x) => x.id !== h.id); }, `${h.name} 기록 삭제`);
      closeSheet(); toast("기록을 삭제했어요"); render();
    } catch (err) { t.disabled = false; toast(err.message); }
  }
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#sheet").hidden) closeSheet(); });
document.addEventListener("input", (e) => {
  if (e.target.classList.contains("search")) {
    S.query = e.target.value;
    const pos = e.target.selectionStart;
    $("#view").innerHTML = renderPicks(S.data[S.market]);
    const s = $(".search"); s.focus(); s.setSelectionRange(pos, pos);
  }
});

function bindBuy(d, t) {
  $("#buy-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter || $("#buy-form button"); btn.disabled = true;
    const st = $("#buy-status"); st.className = "status"; st.textContent = "저장 중…";
    const rec = {
      id: uid(), ticker: t, name: stockName(d, t), buy_date: $("#b-date").value,
      buy_price: Number($("#b-price").value), qty: Number($("#b-qty").value),
      memo: $("#b-memo").value.trim(), status: "open", created_at: new Date().toISOString(),
    };
    try {
      await mutateHoldings((H) => { H[S.market].push(rec); }, `${rec.name} 매수 기록`);
      closeSheet(); toast("매수를 기록했어요"); S.tab = "mine"; render();
    } catch (err) { st.className = "status err"; st.textContent = err.message; btn.disabled = false; }
  });
}

function bindSell(d, h) {
  $("#sell-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter || $("#sell-form button"); btn.disabled = true;
    const st = $("#sell-status"); st.className = "status"; st.textContent = "저장 중…";
    const sell_date = $("#s-date").value, sell_price = Number($("#s-price").value);
    try {
      await mutateHoldings((H) => {
        const x = H[S.market].find((y) => y.id === h.id);
        if (x) Object.assign(x, { status: "closed", sell_date, sell_price });
      }, `${h.name} 매도 기록`);
      closeSheet(); toast("매도를 기록했어요"); render();
    } catch (err) { st.className = "status err"; st.textContent = err.message; btn.disabled = false; }
  });
}

function bindSettings() {
  $("#cfg-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("#cfg-status");
    const patch = { owner: $("#c-owner").value.trim(), repo: $("#c-repo").value.trim(), dataRepo: $("#c-data").value.trim() };
    const tok = $("#c-token").value.trim(); if (tok) patch.token = tok;
    saveCfg(patch);
    st.className = "status"; st.textContent = "연결 확인 중…";
    try {
      const c = cfg();
      if (!c.token) throw new Error("토큰을 입력해 주세요.");
      const repo = await gh(`/repos/${c.owner}/${c.dataRepo}`).catch((err) => {
        throw new Error(err.status === 404 ? `기록 저장소 "${c.dataRepo}"를 찾을 수 없어요. 저장소를 만들었는지, 토큰 권한에 포함했는지 확인해 주세요.` : err.status === 401 ? "토큰이 올바르지 않아요." : err.message);
      });
      await loadHoldings();
      if (S.holdingsError) throw new Error(S.holdingsError);
      st.className = "status ok";
      st.textContent = `연결됐어요. 매수 기록 ${(S.holdings.kr.length + S.holdings.us.length)}건${repo.private ? "" : " (주의: 기록 저장소가 공개 상태예요. GitHub에서 비공개로 바꾸는 걸 권장해요)"}`;
      $("#c-token").value = "";
    } catch (err) { st.className = "status err"; st.textContent = err.message; }
  });
  $("#disconnect")?.addEventListener("click", () => {
    const c = LS.get("cfg", {}); delete c.token; LS.set("cfg", c);
    S.holdings = null; S.holdingsError = null; toast("이 기기에서 토큰을 지웠어요"); render();
  });
  $("#rules-form").addEventListener("submit", (e) => {
    e.preventDefault();
    saveCfg({ rules: { rankTop: Number($("#r-rank").value), holdDays: Number($("#r-days").value), lossPct: Number($("#r-loss").value) } });
    toast("알림 기준을 저장했어요");
  });
  const runSt = $("#run-status");
  $("#run-now").addEventListener("click", async (e) => {
    const c = cfg();
    if (!c.token) { runSt.className = "status err"; runSt.textContent = "먼저 위에서 토큰을 연결해 주세요."; return; }
    e.target.disabled = true; runSt.className = "status"; runSt.textContent = "요청 중…";
    try {
      await runAnalysis($("#run-market").value);
      runSt.className = "status ok"; runSt.textContent = "분석을 시작했어요. 10~20분 뒤 새로고침하면 결과가 바뀌어 있어요.";
    } catch (err) {
      runSt.className = "status err";
      runSt.textContent = err.status === 403 || err.status === 404 ? "실행 권한이 없어요. 토큰에 사이트 저장소의 Actions 쓰기 권한이 있는지 확인해 주세요." : err.message;
      e.target.disabled = false;
    }
  });
  if (cfg().token) lastRun().then((r) => {
    if (!r || runSt.textContent) return;
    const when = new Date(r.created_at).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
    const state = r.status !== "completed" ? "진행 중" : r.conclusion === "success" ? "성공" : "실패";
    runSt.className = `status ${state === "실패" ? "err" : ""}`;
    runSt.textContent = `최근 분석: ${when} (${state})`;
  }).catch(() => {});
}

// ---------- 당겨서 새로고침 ----------
// 화면 맨 위에서 아래로 끌어내렸다 놓으면 최신 분석 결과와 매수 기록을 다시 불러온다.
const PTR_TRIGGER = 70;
const ptr = { startY: null, dist: 0, busy: false };
const ptrEl = document.createElement("div");
ptrEl.className = "ptr"; ptrEl.setAttribute("aria-hidden", "true");
ptrEl.innerHTML = '<span class="ptr-icon">↓</span><span class="ptr-text">당겨서 새로고침</span>';
document.body.prepend(ptrEl);

function setPtr(dist, text) {
  ptrEl.style.transform = `translateY(${Math.min(dist, 110) - 60}px)`;
  ptrEl.style.opacity = dist > 4 ? "1" : "0";
  ptrEl.classList.toggle("ready", dist >= PTR_TRIGGER);
  if (text) ptrEl.querySelector(".ptr-text").textContent = text;
}

// ---------- 실시간 가격 요청 ----------
const LIVE_TIMEOUT = 5 * 60e3;
let livePending = null; // {market, t0, timer}

function liveBar(text) {
  let el = $("#livebar");
  if (!text) { el?.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "livebar"; el.className = "livebar"; el.setAttribute("role", "status"); $(".top").after(el); }
  el.textContent = text;
}

async function fetchPricesViaApi(m) {
  const c = cfg();
  const f = await gh(`/repos/${c.owner}/${c.repo}/contents/docs/data/${m}/prices.json?t=${Date.now()}`);
  return JSON.parse(b64decode(f.content));
}

async function requestLivePrices(m) {
  if (livePending) { toast("실시간 가격을 받는 중이에요. 잠시만 기다려 주세요."); return; }
  const c = cfg();
  if (!c.token) { toast("실시간 가격은 설정에서 GitHub를 연결하면 쓸 수 있어요"); return; }
  const t0 = new Date(Date.now() - 10e3).toISOString().slice(0, 19) + "Z"; // 시계 차이 여유
  try {
    const repo = await gh(`/repos/${c.owner}/${c.repo}`);
    await gh(`/repos/${c.owner}/${c.repo}/actions/workflows/prices.yml/dispatches`, {
      method: "POST", body: JSON.stringify({ ref: repo.default_branch || "main", inputs: { market: m } }),
    });
  } catch (e) {
    toast(e.status === 403 || e.status === 404 ? "실시간 가격 요청 권한이 없어요. 토큰의 Actions 권한을 확인해 주세요." : `실시간 가격 요청 실패: ${e.message}`);
    return;
  }
  const started = Date.now();
  livePending = { market: m, t0 };
  const tick = async () => {
    if (!livePending) return;
    const sec = Math.round((Date.now() - started) / 1000);
    liveBar(`${m === "kr" ? "국내" : "미국"} 실시간 가격 받는 중… ${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")} (보통 1~2분)`);
    if (Date.now() - started > LIVE_TIMEOUT) {
      livePending = null; liveBar(null);
      toast("실시간 가격을 받지 못했어요. 잠시 후 다시 당겨 주세요."); return;
    }
    if (sec >= 20 && sec % 8 < 1.1) {
      try {
        const p = await fetchPricesViaApi(m);
        if (p.generated_at >= t0) {
          livePending = null; liveBar(null);
          if (S.data[m] && !S.data[m].missing) S.data[m].prices = p;
          if (S.market === m && S.tab !== "settings" && $("#sheet").hidden) render();
          const st = liveStamp(p);
          toast(st.closed ? `장이 닫혀 있어요. ${st.text.replace(" (장 마감)", "")} 마지막 가격으로 바꿨어요` : `${st.text} 실시간 가격으로 바뀌었어요`);
          return;
        }
      } catch {}
    }
    setTimeout(tick, 1000);
  };
  tick();
}

async function refreshAll() {
  if (ptr.busy) return;
  ptr.busy = true;
  ptrEl.classList.add("busy");
  ptrEl.querySelector(".ptr-icon").textContent = "↻";
  setPtr(PTR_TRIGGER, "불러오는 중…");
  const before = S.data[S.market]?.latest?.generated_at;
  try {
    S.data = {};
    await loadMarket(S.market, true);
    if (cfg().token) await loadHoldings();
    await render();
    const after = S.data[S.market]?.latest?.generated_at;
    if (S.data[S.market]?.missing) toast("아직 분석 결과가 없어요");
    else if (cfg().token) requestLivePrices(S.market);
    else toast(before && after === before ? "이미 최신 결과예요" : `새로 불러왔어요 (${fmtDate(S.data[S.market].latest.asof)} 종가 기준)`);
  } catch (e) {
    toast("새로고침하지 못했어요. 인터넷 연결을 확인해 주세요.");
  } finally {
    ptr.busy = false;
    ptrEl.classList.remove("busy");
    ptrEl.querySelector(".ptr-icon").textContent = "↓";
    setPtr(0, "당겨서 새로고침");
  }
}

document.addEventListener("touchstart", (e) => {
  if (ptr.busy || !$("#sheet").hidden || window.scrollY > 0 || e.touches.length !== 1) { ptr.startY = null; return; }
  ptr.startY = e.touches[0].clientY; ptr.dist = 0;
}, { passive: true });
document.addEventListener("touchmove", (e) => {
  if (ptr.startY == null) return;
  const dy = e.touches[0].clientY - ptr.startY;
  if (dy <= 0 || window.scrollY > 0) { ptr.dist = 0; setPtr(0); return; }
  ptr.dist = dy * 0.5; // 손가락보다 천천히 따라오게
  setPtr(ptr.dist, ptr.dist >= PTR_TRIGGER ? "놓으면 새로고침" : "당겨서 새로고침");
  if (e.cancelable) e.preventDefault(); // 브라우저 기본 새로고침과 겹치지 않게
}, { passive: false });
document.addEventListener("touchend", () => {
  if (ptr.startY == null) return;
  const go = ptr.dist >= PTR_TRIGGER;
  ptr.startY = null; ptr.dist = 0;
  if (go) refreshAll(); else setPtr(0);
});

// ---------- 시작 ----------
(async function start() {
  await render();
  if (cfg().token) { await loadHoldings(); if (S.tab !== "settings") render(); }
})();
