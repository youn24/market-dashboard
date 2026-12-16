/* 相場ダッシュボード描画（data/data.json を読んで表示するだけ。外部APIへはアクセスしない） */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const UNKNOWN = "未確認";

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNum = (x) => typeof x === "number" && isFinite(x);

  function fmtJst(iso) {
    if (!iso) return UNKNOWN;
    const d = new Date(iso);
    if (isNaN(d)) return esc(iso);
    const p = new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(d);
    const g = (t) => (p.find((x) => x.type === t) || {}).value || "";
    return `${g("month")}/${g("day")} ${g("hour")}:${g("minute")} JST`;
  }
  function fmtNum(x, digits) {
    if (!isNum(x)) return UNKNOWN;
    return x.toLocaleString("ja-JP", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function cls(x) { return !isNum(x) || x === 0 ? "flat" : x > 0 ? "up" : "down"; }
  function signed(x, digits, suffix) {
    if (!isNum(x)) return UNKNOWN;
    const s = x > 0 ? "+" : x < 0 ? "−" : "±";
    return s + Math.abs(x).toLocaleString("ja-JP", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + (suffix || "");
  }
  function srcLink(url, name) {
    return url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(name || "出典")}</a>` : esc(name || "");
  }

  function sparkline(series, color) {
    const pts = (series || []).filter((p) => isNum(p.v));
    if (pts.length < 2) return `<div class="spark-empty"></div>`;
    const W = 160, H = 44, pad = 3;
    const vs = pts.map((p) => p.v);
    const min = Math.min(...vs), max = Math.max(...vs);
    const span = max - min || 1;
    const xy = pts.map((p, i) => [pad + (i * (W - 2 * pad)) / (pts.length - 1), pad + (H - 2 * pad) * (1 - (p.v - min) / span)]);
    const line = xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const area = `${pad},${H - pad} ${line} ${(W - pad).toFixed(1)},${H - pad}`;
    const [lx, ly] = xy[xy.length - 1];
    const c = color || (vs[vs.length - 1] >= vs[0] ? "#ff6b6b" : "#4dabf7");
    return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="直近1カ月の推移 ${esc(pts[0].d)}〜${esc(pts[pts.length - 1].d)}">
      <polygon points="${area}" fill="${c}" opacity="0.12"></polygon>
      <polyline points="${line}" fill="none" stroke="${c}" stroke-width="1.8" vector-effect="non-scaling-stroke" stroke-linejoin="round"></polyline>
      <circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="2.4" fill="${c}"></circle>
    </svg>`;
  }

  function metaLines(o, srcName) {
    const stale = o.status === "stale" ? `<span class="stale">更新失敗・前回値</span>` : "";
    return `<div class="meta">データ時刻 ${fmtJst(o.data_time)}<br>取得 ${fmtJst(o.fetched_at || o.attempted_at)}${stale}<br>出典 ${srcLink(o.source_url, srcName || o.source_name)}</div>`;
  }

  function daysOld(d) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(d || "");
    if (!m) return null;
    // 今日（JST）との暦日差
    const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
    const t = Date.UTC(+today.slice(0, 4), +today.slice(5, 7) - 1, +today.slice(8, 10));
    const o = Date.UTC(+m[1], +m[2] - 1, +m[3]);
    return Math.round((t - o) / 86400000);
  }

  function obsLabel(d) {
    // "2026-12-11" → "日次・12月11日の値"
    if (!d) return "日次・日付" + UNKNOWN;
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(d);
    return m ? `日次・${Number(m[2])}月${Number(m[3])}日の値` : esc(d);
  }

  function renderFred(g) {
    const el = $("fred");
    const items = (g && g.items) || [];
    if (!items.length) { el.innerHTML = `<div class="card"><span class="unknown">${UNKNOWN}</span></div>`; return; }
    el.innerHTML = items.map((q) => {
      const ok = q.status === "ok" || q.status === "stale";
      if (!ok) {
        return `<div class="q"><div class="name">${esc(q.name)}</div><div class="unknown">${UNKNOWN}</div>
          <div class="spark-empty"></div><div class="meta">取得を試みた時刻 ${fmtJst(q.attempted_at)}<br>出典 ${srcLink(q.source_url, q.source_name)}</div></div>`;
      }
      const stale = q.status === "stale" ? `<span class="stale">更新失敗・前回値</span>` : "";
      const pts = q.series_pts || [];
      const range = pts.length ? `${esc(pts[0].d)}〜${esc(pts[pts.length - 1].d)}` : "";
      const isRate = q.delta_unit === "pt";
      const chgTxt = isRate
        ? `${signed(q.change, q.digits, "pt")}`
        : `${signed(q.change, q.digits)}${q.change_pct !== null && q.change_pct !== undefined ? `（${signed(q.change_pct, 2, "%")}）` : ""}`;
      const monTxt = isRate ? signed(q.month_change, q.digits, "pt") : signed(q.month_change_pct, 2, "%");
      return `<div class="q">
        <div class="name">${esc(q.name)}</div>
        <div class="obs">${obsLabel(q.obs_date)}</div>
        ${(daysOld(q.obs_date) ?? 0) > 2 ? `<div class="lag-note">最新の公表値（数日遅れ）</div>` : ""}
        <div class="price">${fmtNum(q.value, q.digits)}${q.unit ? `<span class="unit">${esc(q.unit)}</span>` : ""}</div>
        <div class="chg ${cls(q.change)}">前回比 ${chgTxt}</div>
        ${sparkline(pts, "#a9bcf0")}
        <div class="meta">1カ月 ${range}：${monTxt}</div>
        <div class="meta">取得 ${fmtJst(q.fetched_at)}${stale}<br>出典 ${srcLink(q.source_url, q.source_name)}（${esc(q.series)}）</div>
      </div>`;
    }).join("");
  }

  function renderBtc(b) {
    const el = $("btc");
    if (!b) { el.innerHTML = `<div class="card"><span class="unknown">${UNKNOWN}</span></div>`; return; }
    const attrib = `出典 <a href="https://www.coingecko.com/" target="_blank" rel="noopener">Data provided by CoinGecko</a> ・ <a href="${esc(b.source_url || "https://www.coingecko.com/en/coins/bitcoin")}" target="_blank" rel="noopener">BTCページ</a>`;
    if (!(b.status === "ok" || b.status === "stale")) {
      el.innerHTML = `<div class="card"><div class="name">${esc(b.name)}</div><div class="unknown">${UNKNOWN}</div><div class="meta">取得を試みた時刻 ${fmtJst(b.attempted_at)}<br>${attrib}</div></div>`;
      return;
    }
    const stale = b.status === "stale" ? `<span class="stale">更新失敗・前回値</span>` : "";
    const pts = b.series || [];
    const range = pts.length ? `${esc(pts[0].d)}〜${esc(pts[pts.length - 1].d)}` : "";
    el.innerHTML = `<div class="card btc-card">
      <div class="btc-left">
        <div class="name">${esc(b.name)}</div>
        <div class="price">${fmtNum(b.price, 0)}<span class="unit">ドル</span></div>
        <div class="chg ${cls(b.change_24h_pct)}">24時間変化 ${signed(b.change_24h_pct, 2, "%")}</div>
        <div class="meta">データ時刻 ${fmtJst(b.data_time)}<br>取得 ${fmtJst(b.fetched_at)}${stale}<br>${attrib}</div>
      </div>
      <div class="btc-right">
        ${pts.length >= 2 ? sparkline(pts) : `<div class="spark-empty muted small">1カ月チャート ${UNKNOWN}</div>`}
        ${pts.length >= 2 ? `<div class="meta">1カ月 ${range}：${signed(b.month_change_pct, 2, "%")}</div>` : ""}
      </div>
    </div>`;
  }

  function renderLinkOnly(nikkei, others) {
    const list = [...(nikkei || []), ...(others || [])];
    $("link-only").innerHTML = list.map((n) => `<a href="${esc(n.url)}" target="_blank" rel="noopener"><span class="lbl">${esc(n.name)}</span><span class="ext">${esc(n.source ? n.source + " " : "")}公式 ↗</span></a>`).join("");
  }

  const FG_CLASS = { "extreme fear": "fg-extreme-fear", "fear": "fg-fear", "neutral": "fg-neutral", "greed": "fg-greed", "extreme greed": "fg-extreme-greed" };

  function fgCard(o, fallbackName) {
    if (!o) return `<div class="q fg"><div class="name">${esc(fallbackName)}</div><div class="unknown">${UNKNOWN}</div></div>`;
    const ok = o.status === "ok" || o.status === "stale";
    if (!ok) {
      return `<div class="q fg"><div class="name">${esc(o.name)}</div><div class="unknown">${UNKNOWN}</div>
        <div class="meta">取得できませんでした（${fmtJst(o.attempted_at)} 試行）<br>出典 ${srcLink(o.source_url, o.source_name)}</div></div>`;
    }
    const v = Math.max(0, Math.min(100, o.value));
    const rcls = FG_CLASS[String(o.rating || "").toLowerCase()] || "";
    return `<div class="q fg">
      <div class="name">${esc(o.name)}</div>
      <div class="val">${fmtNum(o.value, o.value % 1 ? 1 : 0)}<span style="font-size:12px;color:var(--muted)"> / 100</span></div>
      <div class="rating ${rcls}">${esc(o.rating_ja || o.rating || "")}</div>
      <div class="gauge" aria-hidden="true"><i style="left:${v}%"></i></div>
      <div class="gauge-labels"><span>0 恐怖</span><span>強欲 100</span></div>
      <div class="meta">前日 ${fmtNum(o.previous_close, 0)} ／ 1週間前 ${fmtNum(o.previous_1_week, 0)}</div>
      ${sparkline(o.series, "#a9bcf0")}
      ${metaLines(o)}
    </div>`;
  }
  function renderFG(g) {
    $("fg").innerHTML = fgCard(g && g.crypto, "暗号資産 恐怖・強欲指数");
  }

  const ORDER = [["hike_big", "0.50%以上<br>利上げ"], ["hike25", "0.25%<br>利上げ"], ["hold", "据え置き"], ["cut25", "0.25%<br>利下げ"], ["cut_big", "0.50%以上<br>利下げ"]];

  function probCell(o, kind) {
    if (!o || !isNum(o.prob)) return `<td>${UNKNOWN}</td>`;
    let d = "";
    if (kind === "kalshi" && isNum(o.prev)) d = `<span class="d ${cls(o.prob - o.prev)}">${signed(o.prob - o.prev, 1, "pt")}</span>`;
    if (kind === "poly" && isNum(o.change_1d)) d = `<span class="d ${cls(o.change_1d)}">${signed(o.change_1d, 1, "pt")}</span>`;
    return `<td>${fmtNum(o.prob, 1)}%${d}</td>`;
  }

  function renderPred(g) {
    const el = $("pred");
    if (!g) { el.innerHTML = `<div class="card"><span class="unknown">${UNKNOWN}</span></div>`; return; }
    const K = g.kalshi || {}, P = g.polymarket || {};
    const kOk = K.status === "ok" || K.status === "stale";
    const pOk = P.status === "ok" || P.status === "stale";
    const keys = new Map();
    if (kOk) (K.events || []).forEach((e) => keys.set(`${e.year}-${e.month}`, { year: e.year, month: e.month, label: e.label }));
    if (pOk) (P.events || []).forEach((e) => { const k = `${e.year}-${e.month}`; if (!keys.has(k)) keys.set(k, { year: e.year, month: e.month, label: e.label }); });
    const meetings = [...keys.values()].sort((a, b) => a.year - b.year || a.month - b.month).slice(0, 2);
    if (!meetings.length) {
      el.innerHTML = `<div class="card"><span class="unknown">${UNKNOWN}</span><div class="meta">取得を試みた時刻 ${fmtJst(g.fetched_at)}</div></div>`;
      return;
    }
    const find = (src, m) => (src.events || []).find((e) => e.year === m.year && e.month === m.month);
    el.innerHTML = meetings.map((m) => {
      const ke = kOk ? find(K, m) : null, pe = pOk ? find(P, m) : null;
      const rows = ORDER.map(([key, lab]) => {
        const ko = ke && ke.outcomes[key];
        const top = ko && isNum(ko.prob) ? ko.prob : (pe && pe.outcomes[key] && pe.outcomes[key].prob) || 0;
        return `<tr><td>${lab}<div class="bar"><i style="width:${Math.max(0, Math.min(100, top))}%"></i></div></td>${probCell(ko, "kalshi")}${probCell(pe && pe.outcomes[key], "poly")}</tr>`;
      }).join("");
      const kmeta = ke ? `Kalshi 取得 ${fmtJst(K.fetched_at)}${K.status === "stale" ? "（更新失敗・前回値）" : ""} <a href="${esc(ke.url)}" target="_blank" rel="noopener">Kalshiで見る ↗</a>`
                       : `Kalshi ${UNKNOWN}（${fmtJst(K.attempted_at || K.fetched_at)}）`;
      const pmeta = pe ? `Polymarket 取得 ${fmtJst(P.fetched_at)}${P.status === "stale" ? "（更新失敗・前回値）" : ""} <a href="${esc(pe.url)}" target="_blank" rel="noopener">Polymarketで見る ↗</a>`
                       : `Polymarket ${UNKNOWN}（${fmtJst(P.attempted_at || P.fetched_at)}）`;
      return `<div class="meet"><h3>${esc(m.label)}</h3>
        <table class="pred"><thead><tr><th>結果</th><th>Kalshi</th><th>Polymarket</th></tr></thead><tbody>${rows}</tbody></table>
        <div class="meta">${kmeta}<br>${pmeta}<br>Kalshi＝買い気配と売り気配の中間値、Polymarket＝最良気配の中間値。下段は前日比（pt）。</div></div>`;
    }).join("");
  }

  function renderSybil(s) {
    const el = $("sybil");
    const img = `<img src="data:image/webp;base64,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" width="56" height="56" alt="シビル">`;
    if (!s || s.status !== "ok" || !(s.items || []).length) {
      el.innerHTML = img + `<div><span class="unknown">${UNKNOWN}</span></div>`;
      return;
    }
    el.innerHTML = img + `<ul>` + s.items.map((it) => `<li>
        <div class="hl">${esc(it.headline)}</div>
        ${it.value ? `<div class="small muted">${esc(it.value)}</div>` : ""}
        <div class="vw">${esc(it.view)}</div>
        <div class="meta">${esc(it.data_time || "")}${it.grade ? " ・ " + esc(it.grade) : ""} ・ 出典 ${srcLink(it.source_url, "元データ")}</div>
      </li>`).join("") + `</ul>`;
  }

  function renderCalendar(c) {
    const el = $("calendar");
    if (c && (c.items || []).length) {
      el.innerHTML = `<ul>` + c.items.map((i) => `<li>${esc(i.date)} ${esc(i.title)}</li>`).join("") + `</ul>`;
    } else {
      el.innerHTML = `<div class="placeholder"><span class="tag">仮置き</span>${esc((c && c.note) || "今週の予定は未入力です。")}</div>`;
    }
  }

  function renderLinks(l) {
    if (l && l.x) $("link-x").href = l.x;
    if (l && l.note) $("link-note").href = l.note;
  }

  fetch("data/data.json", { cache: "no-store" })
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((d) => {
      $("generated").textContent = `最終更新 ${fmtJst(d.generated_at)}（各数値の取得時刻は各カードに表示）`;
      renderLinks(d.links);
      renderFred(d.groups && d.groups.fred);
      renderBtc(d.groups && d.groups.btc);
      renderLinkOnly(d.nikkei_links, d.link_only);
      renderFG(d.groups && d.groups.sentiment);
      renderPred(d.groups && d.groups.predictions);
      renderSybil(d.sybil);
      renderCalendar(d.calendar);
    })
    .catch((e) => {
      $("generated").textContent = `データを読み込めませんでした（${UNKNOWN}）`;
      ["fred", "btc", "fg", "pred", "sybil"].forEach((id) => { $(id).innerHTML = `<div class="card"><span class="unknown">${UNKNOWN}</span></div>`; });
      renderCalendar(null);
      console.error(e);
    });
})();
