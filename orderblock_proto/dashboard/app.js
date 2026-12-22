/* OrderBlock Proto — Full-Screen Institutional Flow Terminal UI */

const STATE = {
  board: null,
  selectedSector: null,
  hoveredSymbol: null,
  search: "",
  activeList: [],
  activeIndex: -1,
  chart: null,
  candleSeries: null,
  vwapSeries: null,
  priceLines: [],
  dotHitboxes: [],
  flowEndpoints: {},
};

const $ = (id) => document.getElementById(id);

async function loadBoard() {
  const urls = ["/api/board", "./data/board.json"];
  let data = null;
  for (const u of urls) {
    try {
      const resp = await fetch(u + "?t=" + Date.now(), { cache: "no-store" });
      if (resp.ok) { data = await resp.json(); break; }
    } catch (_) {}
  }
  if (!data) {
    $("status-pill").textContent = "NO DATA";
    $("status-pill").classList.add("closed");
    return;
  }
  STATE.board = data;
  renderAll();
}

const fmtSigned = (v, dec = 2, suf = "") => `${Number(v || 0) >= 0 ? "+" : ""}${Number(v || 0).toFixed(dec)}${suf}`;
const fmtPrice = (v) => (v === null || v === undefined || isNaN(v)) ? "--" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const matchesFilter = (item) => {
  if (STATE.selectedSector && item.sector !== STATE.selectedSector) return false;
  const q = STATE.search.trim().toUpperCase();
  if (q && !item.symbol.includes(q) && !item.sector.includes(q)) return false;
  return true;
};

/* ---------- Header & Micro Top Strip ---------- */
function renderHeader() {
  const m = STATE.board.meta;
  const live = m.market_status === "LIVE";
  $("status-pill").textContent = m.market_status;
  $("status-pill").classList.toggle("closed", !live);
  $("live-dot-rail").classList.toggle("closed", !live);
  $("rail-provider").textContent = m.provider === "FYERS" ? "FY" : "YF";
  $("oi-pill").textContent = m.has_oi ? `EOD OI · ${m.oi_date}` : "NO OI";
  $("stamp-line").textContent = `${m.session_date} · ${m.latest_bar_ist} (upd ${m.generated_at_ist.split(" ")[1]})`;
  $("clear-sector-btn").classList.toggle("hidden", !STATE.selectedSector);

  $("bull-count").textContent = m.bull_count;
  $("bear-count").textContent = m.bear_count;
  $("gate-all-lbl").textContent = m.total_stocks;
  $("gate-40-lbl").textContent = m.contenders_count;
  $("div-summary").textContent = `${m.total_stocks} → ${m.contenders_count} → ${m.picks_count} PICKS`;
  $("axis-end").textContent = (m.latest_bar_ist || "").replace(" IST", "");
  if (m.leading_sector) {
    $("leading-badge").textContent = `▲ ${m.leading_sector.sector} ${fmtSigned(m.leading_sector.avg_chg_pct, 2, "%")}`;
  }
}

/* ---------- Micro Dot Plot (zero label overlap) ---------- */
function renderDotPlot() {
  const canvas = $("dotplot-canvas");
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 20) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);

  const dots = STATE.board.dots || [];
  if (!dots.length) return;
  const padL = 34, padR = 8, midY = rect.height * 0.52;
  const maxAbs = Math.max(2.5, ...dots.map((d) => Math.min(8.0, Math.abs(d.chg_pct))));

  ctx.strokeStyle = "rgba(148,163,184,0.22)";
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(padL, midY); ctx.lineTo(rect.width - padR, midY); ctx.stroke();

  ctx.fillStyle = "#5b6d85";
  ctx.font = "8.5px 'JetBrains Mono', monospace";
  ctx.fillText(`+${maxAbs.toFixed(0)}%`, 4, 11);
  ctx.fillText("0%", 12, midY + 3);
  ctx.fillText(`-${maxAbs.toFixed(0)}%`, 4, rect.height - 4);

  const sorted = [...dots].sort((a, b) => a.chg_pct - b.chg_pct);
  const spanX = rect.width - padL - padR;
  const hitboxes = [];
  sorted.forEach((d, i) => {
    const x = padL + (i / Math.max(1, sorted.length - 1)) * spanX;
    const clamped = Math.max(-maxAbs, Math.min(maxAbs, d.chg_pct));
    const y = midY - (clamped / maxAbs) * (rect.height * 0.39);
    const dim = STATE.selectedSector && d.sector !== STATE.selectedSector;
    const r = d.is_pick ? 3.5 : d.is_contender ? 2.4 : 1.5;
    let clr = d.event_risk ? "#f59e0b" : d.chg_pct >= 0 ? (d.is_contender ? "#11e08a" : "rgba(17,224,138,0.3)") : (d.is_contender ? "#f44a65" : "rgba(244,74,101,0.3)");
    if (dim) clr = "rgba(71,85,105,0.16)";
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = clr; ctx.fill();
    if (d.is_pick && !dim) {
      ctx.beginPath(); ctx.arc(x, y, r + 1.5, 0, Math.PI * 2);
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 1; ctx.stroke();
    }
    hitboxes.push({ x, y, r: 7, d });
  });
  STATE.dotHitboxes = hitboxes;
}

/* ---------- Zone 1: Live Intraday Spaghetti Flow + Sector Column ---------- */
function renderFlowCanvas() {
  const wrap = $("spaghetti-wrap");
  const canvas = $("flow-canvas");
  const rect = wrap.getBoundingClientRect();
  if (rect.width < 40 || rect.height < 40) return;

  // Sector labels sidebar (interactive filter!)
  const secEl = $("flow-sectors");
  secEl.innerHTML = "";
  (STATE.board.sectors || []).forEach((s) => {
    const item = document.createElement("div");
    item.className = "fs-item" + (STATE.selectedSector === s.sector ? " active" : "");
    item.dataset.sector = s.sector;
    const clr = s.avg_chg_pct >= 0 ? "var(--bull)" : "var(--bear)";
    item.innerHTML = `<span class="fs-name">${s.sector}</span><span class="fs-pct" style="color:${clr}">${fmtSigned(s.avg_chg_pct, 2, "%")}</span>`;
    item.title = `${s.sector}: ${s.bull_count}/${s.count} bullish`;
    item.addEventListener("click", () => {
      STATE.selectedSector = STATE.selectedSector === s.sector ? null : s.sector;
      renderAll();
    });
    secEl.appendChild(item);
  });

  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);

  const dots = STATE.board.dots || [];
  if (!dots.length) return;

  const padL = 128, padR = 14, padT = 16, padB = 26;
  const W = rect.width - padL - padR;
  const H = rect.height - padT - padB;
  const midY = padT + H * 0.5;
  const maxAbs = Math.max(2.5, ...dots.map((d) => Math.min(6.0, Math.abs(d.open_chg_pct || d.chg_pct))));

  // Faint horizontal guide lines
  ctx.strokeStyle = "rgba(148,163,184,0.10)";
  ctx.lineWidth = 1;
  for (const frac of [0.15, 0.32, 0.5, 0.68, 0.85]) {
    const gy = padT + H * frac;
    ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(rect.width - padR, gy); ctx.stroke();
  }
  // Center zero line
  ctx.strokeStyle = "rgba(226,232,240,0.22)";
  ctx.beginPath(); ctx.moveTo(padL, midY); ctx.lineTo(rect.width - padR, midY); ctx.stroke();

  // Gate vertical bars (218 column -> 40 column)
  const gateAllX = rect.width - 56;
  const gate40X = rect.width - 14;
  ctx.strokeStyle = "rgba(148,163,184,0.32)";
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(gateAllX, padT + 4); ctx.lineTo(gateAllX, rect.height - padB - 4); ctx.stroke();
  ctx.strokeStyle = "rgba(34,211,238,0.4)";
  ctx.beginPath(); ctx.moveTo(gate40X, padT + 14); ctx.lineTo(gate40X, rect.height - padB - 14); ctx.stroke();

  // Draw non-contender background paths first, then glowing contenders, picks, and hovered spotlight last!
  const ordered = [...dots].sort((a, b) => {
    const wa = a.symbol === STATE.hoveredSymbol ? 4 : a.is_pick ? 2 : a.is_contender ? 1 : 0;
    const wb = b.symbol === STATE.hoveredSymbol ? 4 : b.is_pick ? 2 : b.is_contender ? 1 : 0;
    return wa - wb;
  });
  const endPts = {};
  const hasHover = Boolean(STATE.hoveredSymbol);
  for (const d of ordered) {
    const curve = d.curve;
    if (!curve || curve.length < 2) continue;
    const match = matchesFilter(d);
    const isBull = (d.open_chg_pct !== undefined ? d.open_chg_pct : d.chg_pct) >= 0;
    const isSpot = d.symbol === STATE.hoveredSymbol;

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < curve.length; i++) {
      const px = padL + (i / (curve.length - 1)) * (gateAllX - padL);
      const val = Math.max(-maxAbs, Math.min(maxAbs, curve[i]));
      const py = midY - (val / maxAbs) * (H * 0.45);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }

    if (isSpot) {
      ctx.strokeStyle = isBull ? "#11e08a" : "#f44a65";
      ctx.lineWidth = 2.6;
      ctx.shadowColor = isBull ? "#11e08a" : "#f44a65";
      ctx.shadowBlur = 12;
    } else if (hasHover || !match) {
      ctx.strokeStyle = "rgba(71,85,105,0.08)";
      ctx.lineWidth = 0.6;
    } else if (d.is_pick) {
      ctx.strokeStyle = isBull ? "rgba(17,224,138,0.92)" : "rgba(244,74,101,0.92)";
      ctx.lineWidth = 1.65;
    } else if (d.is_contender) {
      ctx.strokeStyle = isBull ? "rgba(17,224,138,0.48)" : "rgba(244,74,101,0.48)";
      ctx.lineWidth = 1.0;
    } else {
      ctx.strokeStyle = isBull ? "rgba(17,224,138,0.14)" : "rgba(244,74,101,0.14)";
      ctx.lineWidth = 0.7;
    }
    ctx.stroke();
    ctx.restore();

    const lastV = Math.max(-maxAbs, Math.min(maxAbs, curve[curve.length - 1]));
    const endY = midY - (lastV / maxAbs) * (H * 0.45);
    endPts[d.symbol] = { x: gateAllX, y: endY, isBull };

    // Glowing terminal dot at 218 gate
    if (isSpot || (!hasHover && match && d.is_contender)) {
      ctx.beginPath();
      ctx.arc(gateAllX, endY, isSpot ? 4.2 : d.is_pick ? 2.8 : 1.7, 0, Math.PI * 2);
      ctx.fillStyle = isBull ? "#11e08a" : "#f44a65";
      ctx.fill();
    }
  }
  STATE.flowEndpoints = endPts;
}

function setHoverSpotlight(sym) {
  if (STATE.hoveredSymbol === sym) return;
  STATE.hoveredSymbol = sym;
  renderFlowCanvas();
  renderConnectors();
  let spotSector = null;
  let spotSide = null;
  if (sym && STATE.board) {
    const found = (STATE.board.dots || []).find((d) => d.symbol === sym);
    if (found) {
      spotSector = found.sector;
      spotSide = (found.open_chg_pct !== undefined ? found.open_chg_pct : found.chg_pct) >= 0 ? "bull" : "bear";
    }
  }
  document.querySelectorAll(".ptile, .hero-card").forEach((el) => {
    const isThis = sym && el.dataset.symbol === sym;
    el.classList.toggle("spot-active", Boolean(isThis));
    el.classList.toggle("spot-dim", Boolean(sym) && !isThis);
  });
  document.querySelectorAll(".fs-item").forEach((el) => {
    const isSec = spotSector && el.dataset.sector === spotSector;
    el.classList.toggle("fs-spot-bull", Boolean(isSec && spotSide === "bull"));
    el.classList.toggle("fs-spot-bear", Boolean(isSec && spotSide === "bear"));
    el.classList.toggle("fs-spot-dim", Boolean(spotSector) && !isSec);
  });
}

/* ---------- Mini 5m Candlestick Canvas (used in Pyramid cols 3-4 & Hero cards) ---------- */
function drawMiniObChart(canvas, row, det, showLabels = false) {
  if (!canvas || !det || !det.candles || !det.candles.length) return;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 14) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const candles = det.candles;
  const vwap = det.vwap || [];
  let minP = Infinity, maxP = -Infinity;
  for (const c of candles) { if (c.low < minP) minP = c.low; if (c.high > maxP) maxP = c.high; }
  if (det.levels && !row.event_risk) {
    for (const lv of [det.levels.stop_price, det.levels.t1_price, det.levels.t2_price]) {
      if (lv > 0 && Math.abs(lv - row.ltp) / row.ltp < 0.06) {
        if (lv < minP) minP = lv; if (lv > maxP) maxP = lv;
      }
    }
  }
  const padP = Math.max((maxP - minP) * 0.14, row.ltp * 0.002);
  minP -= padP; maxP += padP;
  const padR = showLabels ? 48 : 3;
  const padL = 2, padT = showLabels ? 16 : 3, padB = 3;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const xAt = (i) => padL + (i / Math.max(1, candles.length - 1)) * plotW;
  const yAt = (p) => padT + (1 - (p - minP) / Math.max(maxP - minP, 1e-6)) * plotH;

  // Draw active Order Block shaded box
  const activeBox = (det.ob_boxes || []).find((b) => b.is_active);
  if (activeBox && !row.event_risk) {
    let obIdx = candles.findIndex((c) => c.time >= activeBox.time);
    if (obIdx < 0) obIdx = 0;
    const bx = xAt(obIdx);
    const by1 = yAt(activeBox.high), by2 = yAt(activeBox.low);
    const bh = Math.max(3, Math.abs(by2 - by1));
    ctx.fillStyle = row.side === "bullish" ? "rgba(17,224,138,0.22)" : "rgba(244,74,101,0.22)";
    ctx.strokeStyle = row.side === "bullish" ? "rgba(17,224,138,0.8)" : "rgba(244,74,101,0.8)";
    ctx.lineWidth = 0.9;
    ctx.fillRect(bx, Math.min(by1, by2), W - padR - bx, bh);
    ctx.strokeRect(bx, Math.min(by1, by2), W - padR - bx, bh);
  }

  // Draw Candles
  const bodyW = Math.max(1.4, Math.min(4.2, plotW / candles.length * 0.65));
  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    const x = xAt(i);
    const up = c.close >= c.open;
    const clr = up ? "#11e08a" : "#f44a65";
    ctx.strokeStyle = clr; ctx.lineWidth = 0.8;
    ctx.beginPath(); ctx.moveTo(x, yAt(c.high)); ctx.lineTo(x, yAt(c.low)); ctx.stroke();
    const yt = yAt(Math.max(c.open, c.close));
    const yb = yAt(Math.min(c.open, c.close));
    ctx.fillStyle = clr;
    ctx.fillRect(x - bodyW / 2, yt, bodyW, Math.max(1, yb - yt));
  }

  // Dashed VWAP line
  if (vwap.length > 1) {
    ctx.save();
    ctx.setLineDash([2.5, 2.5]);
    ctx.strokeStyle = "rgba(56,189,248,0.75)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    vwap.forEach((v, idx) => {
      const ci = Math.min(candles.length - 1, idx);
      const x = xAt(ci), y = yAt(v.value);
      if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  }

  // Hero card horizontal price labels (Z, S1, R1, R2) with vertical de-collision!
  if (showLabels && det.levels && !row.event_risk) {
    const lv = det.levels;
    const rawLines = [
      [lv.z_entry, "Z", "#22d3ee"],
      [lv.stop_price, lv.stop_label, "#f59e0b"],
      [lv.t1_price, lv.t1_label, "#11e08a"],
      [lv.t2_price, lv.t2_label, "#11e08a"],
    ].filter(([price]) => price >= minP && price <= maxP)
     .map(([price, lbl, clr]) => ({ price, lbl, clr, y: yAt(price), ly: yAt(price) }))
     .sort((a, b) => a.y - b.y);

    // Draw horizontal dashed guide lines at exact price y
    for (const item of rawLines) {
      ctx.save();
      ctx.setLineDash([2, 2]);
      ctx.strokeStyle = item.clr;
      ctx.lineWidth = 0.7;
      ctx.beginPath(); ctx.moveTo(padL, item.y); ctx.lineTo(W - padR, item.y); ctx.stroke();
      ctx.restore();
    }
    // Push label Y positions apart by >= 8.5px so text never overlaps
    const minGap = 8.5;
    for (let i = 1; i < rawLines.length; i++) {
      if (rawLines[i].ly - rawLines[i - 1].ly < minGap) {
        rawLines[i].ly = rawLines[i - 1].ly + minGap;
      }
    }
    // Clamp upward if bottom label overflows H
    if (rawLines.length && rawLines[rawLines.length - 1].ly > H - 2) {
      rawLines[rawLines.length - 1].ly = H - 2;
      for (let i = rawLines.length - 2; i >= 0; i--) {
        if (rawLines[i + 1].ly - rawLines[i].ly < minGap) {
          rawLines[i].ly = rawLines[i + 1].ly - minGap;
        }
      }
    }
    ctx.font = "bold 7.2px 'JetBrains Mono', monospace";
    for (const item of rawLines) {
      ctx.fillStyle = item.clr;
      ctx.fillText(`${item.lbl} ${Math.round(item.price)}`, W - padR + 2, Math.max(8, item.ly + 2));
    }
  }
}

/* ---------- Zone 2: Stepped Contender Pyramid (Ranks 13–20 | 8–12 | 4–7 | 1–3) ---------- */
function renderPyramidHalf(containerId, items, side) {
  const wrap = $(containerId);
  wrap.innerHTML = "";
  const isBull = side === "bullish";
  const cols = [
    { slice: items.slice(12, 20), cls: "col-sm", showChart: false, showOi: false },
    { slice: items.slice(7, 12), cls: "col-md", showChart: false, showOi: false },
    { slice: items.slice(3, 7), cls: "col-md", showChart: true, showOi: true },
    { slice: items.slice(0, 3), cls: "col-lg", showChart: true, showOi: true },
  ];

  const pendingCharts = [];
  cols.forEach((colDef, cIdx) => {
    const colDiv = document.createElement("div");
    colDiv.className = "pyr-col";
    colDiv.dataset.col = `${side}-${cIdx}`;
    colDef.slice.forEach((r) => {
      const tile = document.createElement("div");
      const cls = ["ptile", colDef.cls, isBull ? "bull" : "bear"];
      if (r.is_pick) cls.push(isBull ? "is-pick-bull" : "is-pick-bear");
      if (!matchesFilter(r)) cls.push("dimmed");
      tile.className = cls.join(" ");
      tile.dataset.symbol = r.symbol;

      const pctClr = isBull ? "var(--bull)" : "var(--bear)";
      const oi = r.eod_oi;
      const oiTxt = colDef.showOi && oi ? `<div class="pt-oi" style="color:${oi.short_tag === "LB" ? "var(--bull)" : oi.short_tag === "SB" ? "var(--bear)" : "var(--cyan)"}">${oi.buildup.replace("BUILDUP", "BUILD").replace("COVERING", "COVER").replace("UNWINDING", "UNWIND")}</div>` : "";
      const chartHtml = colDef.showChart
        ? `<div class="pt-chart"><canvas></canvas><span class="pt-ltp">${fmtPrice(r.ltp)}</span></div>`
        : "";

      tile.innerHTML = `
        <div class="pt-top">
          <span class="pt-sym">${r.symbol}</span>
          <span class="pt-rk">${String(r.rank_in_side).padStart(2, "0")}</span>
        </div>
        <div class="pt-pct" style="color:${pctClr}">${fmtSigned(r.chg_pct, 2, "%")}</div>
        ${oiTxt}
        ${chartHtml}
      `;
      tile.addEventListener("click", () => openModalBySymbol(r.symbol));
      tile.addEventListener("mouseenter", () => setHoverSpotlight(r.symbol));
      tile.addEventListener("mouseleave", () => setHoverSpotlight(null));
      colDiv.appendChild(tile);

      if (colDef.showChart) {
        pendingCharts.push({ canvas: tile.querySelector("canvas"), row: r, det: (STATE.board.details || {})[r.symbol] });
      }
    });
    wrap.appendChild(colDiv);
  });

  requestAnimationFrame(() => {
    pendingCharts.forEach((p) => drawMiniObChart(p.canvas, p.row, p.det, false));
  });
}

/* ---------- Zone 3: 6 Hero Pick Cards (3 Bullish + 3 Bearish) ---------- */
function renderHeroStack(containerId, items, side) {
  const wrap = $(containerId);
  wrap.innerHTML = "";
  const isBull = side === "bullish";
  const picks = items.filter((x) => x.is_pick).slice(0, 3);
  const pending = [];

  picks.forEach((r) => {
    const det = (STATE.board.details || {})[r.symbol] || {};
    const lv = det.levels;
    const oi = r.eod_oi;
    const card = document.createElement("div");
    card.className = `hero-card ${isBull ? "bull" : "bear"}${matchesFilter(r) ? "" : " dimmed"}`;
    card.dataset.symbol = r.symbol;

    const pctClr = isBull ? "var(--bull)" : "var(--bear)";
    const oiChip = oi ? `${oi.buildup} · ${fmtSigned(oi.oi_chg_pct, 1, "%")} EOD OI` : "NO EOD OI";
    const footHtml = lv
      ? `
        <div class="hf-cell"><span class="hf-k">${lv.stop_label}</span><span class="hf-v" style="color:var(--amber)">${fmtPrice(lv.stop_price)}</span></div>
        <div class="hf-cell" style="grid-column:span 2"><span class="hf-k">ZONE (OB)</span><span class="hf-v">${fmtPrice(lv.zone_low)}–${fmtPrice(lv.zone_high)}</span></div>
        <div class="hf-cell"><span class="hf-k">${lv.t1_label}</span><span class="hf-v" style="color:${pctClr}">${fmtPrice(lv.t1_price)}</span></div>
        <div class="hf-cell"><span class="hf-k">${lv.t2_label}</span><span class="hf-v" style="color:${pctClr}">${fmtPrice(lv.t2_price)}</span></div>
        <div class="hf-cell"><span class="hf-k">RISK ${lv.risk_pct.toFixed(2)}%</span><span class="hf-v" style="color:#fff">1:${lv.rr.toFixed(1)}</span></div>
      `
      : `<div class="hf-cell" style="grid-column:span 6"><span class="hf-k" style="color:var(--amber)">EVENT RISK</span><span class="hf-v">No levels generated</span></div>`;

    card.innerHTML = `
      <div class="hero-body">
        <div class="hero-left">
          <div class="hero-head">
            <div class="hero-logo">${r.symbol.slice(0, 2)}</div>
            <div class="hero-sym-blk">
              <div class="hero-sym">${r.symbol}</div>
              <div class="hero-sec">${r.sector} · #${r.pick_rank}</div>
            </div>
          </div>
          <div class="hero-badges">
            <span class="hb-side ${isBull ? "bull" : "bear"}">${isBull ? "BULLISH" : "BEARISH"}</span>
            <span class="hb-score">${r.score_100}</span>
            <span class="hb-open">O ${fmtSigned(r.open_chg_pct, 1, "%")}</span>
          </div>
          <div class="hero-big-pct" style="color:${pctClr}">${fmtSigned(r.chg_pct, 2, "%")}</div>
          <div class="hero-ltp-row"><span>₹${fmtPrice(r.ltp)}</span><span style="color:${pctClr}">${fmtSigned(r.chg_pts, 2)}</span></div>
        </div>
        <div class="hero-right">
          <span class="hero-oi-chip">${oiChip}</span>
          <canvas></canvas>
        </div>
      </div>
      <div class="hero-foot">${footHtml}</div>
    `;
    card.addEventListener("click", () => openModalBySymbol(r.symbol));
    card.addEventListener("mouseenter", () => setHoverSpotlight(r.symbol));
    card.addEventListener("mouseleave", () => setHoverSpotlight(null));
    wrap.appendChild(card);
    pending.push({ canvas: card.querySelector("canvas"), row: r, det });
  });

  requestAnimationFrame(() => {
    pending.forEach((p) => drawMiniObChart(p.canvas, p.row, p.det, true));
  });
}

/* ---------- Bezier Funnel Connectors (Flow Gate -> Pyramid -> Hero Picks) ---------- */
function renderConnectors() {
  const svg = $("flow-connectors");
  const term = $("flow-terminal");
  if (!svg || !term || window.innerWidth <= 1180) {
    if (svg) svg.innerHTML = "";
    return;
  }
  const tRect = term.getBoundingClientRect();
  svg.setAttribute("viewBox", `0 0 ${tRect.width} ${tRect.height}`);
  const parts = [];

  const drawCurve = (x1, y1, x2, y2, color, w = 1.1) => {
    const cx = (x1 + x2) / 2;
    parts.push(`<path d="M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx.toFixed(1)} ${y1.toFixed(1)}, ${cx.toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}" fill="none" stroke="${color}" stroke-width="${w}"/>`);
  };

  // Connect Flow right edge to Pyramid #1-3 column left edge
  const spRect = $("spaghetti-wrap").getBoundingClientRect();
  const xFlowEnd = spRect.right - tRect.left;

  for (const [side, clr, stackId] of [["bullish", "rgba(17,224,138,0.28)", "heroes-bull"], ["bearish", "rgba(244,74,101,0.28)", "heroes-bear"]]) {
    const midYStart = side === "bullish" ? spRect.top - tRect.top + spRect.height * 0.25 : spRect.top - tRect.top + spRect.height * 0.75;
    const col0 = document.querySelector(`[data-col="${side}-0"]`);
    if (col0) {
      col0.querySelectorAll(".ptile").forEach((el) => {
        const er = el.getBoundingClientRect();
        drawCurve(xFlowEnd, midYStart, er.left - tRect.left, er.top - tRect.top + er.height / 2, clr, 0.9);
      });
    }
    // Connect Pyramid Pick tiles (#1-#3) to Hero Pick Cards
    const heroCards = $(stackId).querySelectorAll(".hero-card");
    heroCards.forEach((hc) => {
      const sym = hc.dataset.symbol;
      const srcTile = document.querySelector(`.ptile[data-symbol="${sym}"]`);
      if (!srcTile) return;
      const sr = srcTile.getBoundingClientRect();
      const hr = hc.getBoundingClientRect();
      const isSpot = STATE.hoveredSymbol === sym;
      const baseClr = side === "bullish" ? "rgba(17,224,138,0.55)" : "rgba(244,74,101,0.55)";
      const dimClr = "rgba(71,85,105,0.12)";
      drawCurve(
        sr.right - tRect.left,
        sr.top - tRect.top + sr.height / 2,
        hr.left - tRect.left,
        hr.top - tRect.top + hr.height / 2,
        isSpot ? (side === "bullish" ? "#11e08a" : "#f44a65") : (STATE.hoveredSymbol ? dimClr : baseClr),
        isSpot ? 2.6 : 1.5
      );
    });
  }

  // Spotlight glowing Bezier trace directly from spaghetti terminal dot -> hovered Pyramid tile!
  if (STATE.hoveredSymbol && STATE.flowEndpoints[STATE.hoveredSymbol]) {
    const ep = STATE.flowEndpoints[STATE.hoveredSymbol];
    const targetEl = document.querySelector(`.ptile[data-symbol="${STATE.hoveredSymbol}"]`);
    if (targetEl) {
      const er = targetEl.getBoundingClientRect();
      drawCurve(
        spRect.left - tRect.left + ep.x,
        spRect.top - tRect.top + ep.y,
        er.left - tRect.left,
        er.top - tRect.top + er.height / 2,
        ep.isBull ? "#11e08a" : "#f44a65",
        2.5
      );
    }
  }
  svg.innerHTML = parts.join("");
}

function renderAll() {
  renderHeader();
  renderDotPlot();
  renderFlowCanvas();
  renderPyramidHalf("pyr-bull", STATE.board.bullish || [], "bullish");
  renderPyramidHalf("pyr-bear", STATE.board.bearish || [], "bearish");
  renderHeroStack("heroes-bull", STATE.board.bullish || [], "bullish");
  renderHeroStack("heroes-bear", STATE.board.bearish || [], "bearish");
  requestAnimationFrame(() => requestAnimationFrame(renderConnectors));
}

/* ---------- Dot Plot Hover ---------- */
function setupDotPlotEvents() {
  const canvas = $("dotplot-canvas");
  const tip = $("dot-tooltip");
  canvas.addEventListener("mousemove", (e) => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = null, bd = 12;
    for (const h of STATE.dotHitboxes) {
      const dist = Math.hypot(mx - h.x, my - h.y);
      if (dist < bd) { bd = dist; best = h; }
    }
    if (!best) { tip.classList.add("hidden"); return; }
    const d = best.d;
    const clr = d.event_risk ? "#f59e0b" : d.chg_pct >= 0 ? "#11e08a" : "#f44a65";
    tip.innerHTML = `<b style="color:${clr}">${d.symbol}</b> · ${d.sector} · <b>${fmtSigned(d.chg_pct, 2, "%")}</b>`;
    tip.style.left = `${Math.min(rect.width - 150, Math.max(4, mx + 10))}px`;
    tip.style.top = `${Math.max(4, my - 26)}px`;
    tip.classList.remove("hidden");
  });
  canvas.addEventListener("mouseleave", () => tip.classList.add("hidden"));
  canvas.addEventListener("click", (e) => {
    const rect = canvas.getBoundingClientRect();
    for (const h of STATE.dotHitboxes) {
      if (Math.hypot(e.clientX - rect.left - h.x, e.clientY - rect.top - h.y) < 10) {
        openModalBySymbol(h.d.symbol); break;
      }
    }
  });
}

/* ---------- Full-Screen Interactive Modal Popup ---------- */
function getCombinedContenders() {
  return [...(STATE.board.bullish || []), ...(STATE.board.bearish || [])];
}
function openModalBySymbol(sym) {
  const list = getCombinedContenders();
  const idx = list.findIndex((x) => x.symbol === sym);
  if (idx === -1) return;
  STATE.activeList = list;
  STATE.activeIndex = idx;
  $("modal-backdrop").classList.remove("hidden");
  document.body.style.overflow = "hidden";
  requestAnimationFrame(() => renderModal(list[idx]));
}
function closeModal() {
  $("modal-backdrop").classList.add("hidden");
  document.body.style.overflow = "";
}
function renderModal(row) {
  const det = (STATE.board.details || {})[row.symbol] || {};
  const m = STATE.board.meta;
  const isBull = row.side === "bullish";
  $("m-symbol").textContent = row.symbol;
  $("m-sector").textContent = row.sector;
  const sb = $("m-side-badge");
  sb.textContent = row.event_risk ? "EVENT RISK" : row.side.toUpperCase();
  sb.className = `side-badge ${row.side}`;
  $("m-score-badge").textContent = `${row.score_100}`;
  const sideTot = isBull ? m.side_bull_total : m.side_bear_total;
  const ratioTxt = row.dir_ratio >= 25 ? ">25x" : `${row.dir_ratio}x`;
  $("m-rank-text").textContent = `RANK p${row.rank_pct.toFixed(1)} · #${row.rank_in_side}/${sideTot} · 2× Ratio ${ratioTxt} · vs Open ${fmtSigned(row.open_chg_pct, 2, "%")}`;
  const rb = $("m-rule-badge");
  rb.textContent = row.pick_rule;
  rb.className = "rule-badge" + (row.event_risk ? " event" : row.is_pick ? (isBull ? " pick-bull" : " pick-bear") : "");
  $("m-ltp").textContent = `₹${fmtPrice(row.ltp)}`;
  const chgEl = $("m-chg");
  chgEl.textContent = `${fmtSigned(row.chg_pts, 2)} (${fmtSigned(row.chg_pct, 2, "%")})`;
  chgEl.style.color = row.event_risk ? "var(--amber)" : isBull ? "var(--bull)" : "var(--bear)";
  const vwStatus = det.vwap_status || (det.vwap_last && row.ltp >= det.vwap_last ? "above" : "below");
  const vwTag = vwStatus === "above"
    ? `<span style="color:var(--bull);font-weight:700">▲ above VWAP</span>`
    : `<span style="color:var(--bear);font-weight:700">▼ below VWAP</span>`;
  $("m-session-tag").innerHTML = `· ${m.session_date} · VWAP ₹${fmtPrice(det.vwap_last)} ${vwTag}`;

  const ls = $("m-levels-strip");
  if (row.event_risk || !det.levels) {
    ls.innerHTML = `<div class="lv-box" style="grid-column:1/-1;border-color:rgba(245,158,11,0.45)"><div class="lv-k" style="color:var(--amber)">EVENT RISK EXCLUSION</div><div class="lv-v lv-amber">Abnormal drop detected (≤ -3.5× 50D avg range). No OB levels generated.</div></div>`;
  } else {
    const lv = det.levels;
    ls.innerHTML = `
      <div class="lv-box"><div class="lv-k">OB ZONE</div><div class="lv-v">${fmtPrice(lv.zone_low)}–${fmtPrice(lv.zone_high)}</div></div>
      <div class="lv-box"><div class="lv-k">ENTRY (Z)</div><div class="lv-v lv-cyan">₹${fmtPrice(lv.z_entry)}</div></div>
      <div class="lv-box"><div class="lv-k">STOP (${lv.stop_label})</div><div class="lv-v lv-bear">₹${fmtPrice(lv.stop_price)}</div></div>
      <div class="lv-box"><div class="lv-k">TARGET (${lv.t1_label})</div><div class="lv-v lv-bull">₹${fmtPrice(lv.t1_price)}</div></div>
      <div class="lv-box"><div class="lv-k">TARGET (${lv.t2_label})</div><div class="lv-v lv-bull">₹${fmtPrice(lv.t2_price)}</div></div>
      <div class="lv-box"><div class="lv-k">RISK %</div><div class="lv-v lv-amber">${lv.risk_pct.toFixed(2)}%</div></div>
      <div class="lv-box"><div class="lv-k">R:R RATIO</div><div class="lv-v" style="color:#fff">1 : ${lv.rr.toFixed(1)}</div></div>
    `;
  }
  const oi = row.eod_oi;
  $("m-oi-strip").innerHTML = oi
    ? `<span class="oi-label">EOD OI (${oi.bhav_date}):</span><span class="oi-strong" style="color:${oi.short_tag === "LB" ? "var(--bull)" : oi.short_tag === "SB" ? "var(--bear)" : "var(--cyan)"}">${oi.buildup} (${fmtSigned(oi.oi_chg_pct, 2, "%")} OI)</span><span class="oi-label">Fut Chg: <b style="color:var(--text)">${fmtSigned(oi.fut_chg_pct, 2, "%")}</b></span><span class="oi-label">PE Support Wall: <b style="color:var(--bull)">${oi.pe_wall ? "₹" + fmtPrice(oi.pe_wall) : "--"}</b></span><span class="oi-label">CE Resist Wall: <b style="color:var(--bear)">${oi.ce_wall ? "₹" + fmtPrice(oi.ce_wall) : "--"}</b></span><span class="oi-label">PCR: <b style="color:var(--text)">${oi.pcr ?? "--"}</b></span>`
    : `<span class="oi-label">EOD BhavCopy OI unavailable for ${row.symbol}.</span>`;
  renderChart(row, det);
}

function renderChart(row, det) {
  const container = $("lw-chart");
  if (!det.candles || !det.candles.length) { $("chart-empty").classList.remove("hidden"); return; }
  $("chart-empty").classList.add("hidden");
  if (!STATE.chart) {
    STATE.chart = LightweightCharts.createChart(container, {
      layout: { background: { color: "#080c13" }, textColor: "#94a3b8", fontFamily: "'JetBrains Mono', monospace", fontSize: 10 },
      grid: { vertLines: { color: "#121a28" }, horzLines: { color: "#121a28" } },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#1d2738" },
      timeScale: { borderColor: "#1d2738", timeVisible: true, secondsVisible: false },
    });
    STATE.candleSeries = STATE.chart.addCandlestickSeries({ upColor: "#11e08a", downColor: "#f44a65", borderUpColor: "#11e08a", borderDownColor: "#f44a65", wickUpColor: "#11e08a", wickDownColor: "#f44a65" });
    STATE.vwapSeries = STATE.chart.addLineSeries({ color: "#38bdf8", lineWidth: 1.6, lineStyle: LightweightCharts.LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false });
    STATE.chart.timeScale().subscribeVisibleTimeRangeChange(() => drawObBoxes());
    STATE.chart.timeScale().subscribeVisibleLogicalRangeChange(() => drawObBoxes());
    if (window.ResizeObserver) {
      new ResizeObserver(() => {
        const sr = $("chart-stage").getBoundingClientRect();
        if (sr.width > 10 && sr.height > 10 && STATE.chart) { STATE.chart.resize(sr.width, sr.height); drawObBoxes(); }
      }).observe($("chart-stage"));
    }
  }
  for (const pl of STATE.priceLines) { try { STATE.candleSeries.removePriceLine(pl); } catch (_) {} }
  STATE.priceLines = [];
  STATE.candleSeries.setData(det.candles);
  STATE.vwapSeries.setData($("toggle-vwap").checked ? (det.vwap || []) : []);
  const addLine = (price, title, color, style = LightweightCharts.LineStyle.Solid, width = 1) => {
    if (price === null || price === undefined || isNaN(price)) return;
    STATE.priceLines.push(STATE.candleSeries.createPriceLine({ price, color, lineWidth: width, lineStyle: style, axisLabelVisible: true, title }));
  };
  if (det.levels && !row.event_risk) {
    const lv = det.levels;
    addLine(lv.z_entry, "Z", "#22d3ee", LightweightCharts.LineStyle.Solid, 1);
    addLine(lv.stop_price, lv.stop_label, "#f44a65", LightweightCharts.LineStyle.Solid, 1);
    addLine(lv.t1_price, lv.t1_label, "#11e08a", LightweightCharts.LineStyle.Dashed, 1);
    addLine(lv.t2_price, lv.t2_label, "#11e08a", LightweightCharts.LineStyle.Solid, 1);
  }
  for (const rl of det.reaction_levels || []) addLine(rl.price, rl.label, "#f59e0b", LightweightCharts.LineStyle.Dotted, 1);
  if ($("toggle-walls").checked && row.eod_oi) {
    const oi = row.eod_oi;
    if (oi.ce_wall && Math.abs(oi.ce_wall - row.ltp) / row.ltp <= 0.08) addLine(oi.ce_wall, "CE WALL", "#a78bfa", LightweightCharts.LineStyle.LargeDashed, 1);
    if (oi.pe_wall && Math.abs(oi.pe_wall - row.ltp) / row.ltp <= 0.08) addLine(oi.pe_wall, "PE WALL", "#c084fc", LightweightCharts.LineStyle.LargeDashed, 1);
  }
  const sr = $("chart-stage").getBoundingClientRect();
  if (sr.width > 10 && sr.height > 10) STATE.chart.resize(Math.floor(sr.width), Math.floor(sr.height));
  STATE.chart.timeScale().fitContent();
  STATE._currentRow = row; STATE._currentDet = det;
  requestAnimationFrame(() => requestAnimationFrame(() => drawObBoxes()));
  setTimeout(() => drawObBoxes(), 80);
}

function drawObBoxes() {
  const row = STATE._currentRow, det = STATE._currentDet;
  const overlay = $("ob-overlay-canvas"), stage = $("chart-stage");
  if (!overlay || !stage || !STATE.chart || !STATE.candleSeries) return;
  const rect = stage.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 20) return;
  const dpr = window.devicePixelRatio || 1;
  overlay.width = Math.round(rect.width * dpr); overlay.height = Math.round(rect.height * dpr);
  const ctx = overlay.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, rect.width, rect.height);
  if (!det || !det.ob_boxes || !det.ob_boxes.length || !row || row.event_risk) return;
  const ts = STATE.chart.timeScale(), visRange = ts.getVisibleRange();
  let axisW = 70; try { axisW = STATE.chart.priceScale("right").width() || 70; } catch (_) {}
  const rightEdge = Math.max(40, rect.width - axisW);
  for (const box of det.ob_boxes) {
    if (visRange && box.time > visRange.to) continue;
    let xStart = ts.timeToCoordinate(box.time);
    const yTop = STATE.candleSeries.priceToCoordinate(box.high);
    const yBot = STATE.candleSeries.priceToCoordinate(box.low);
    if (yTop === null || yBot === null) continue;
    if (xStart === null) { if (visRange && box.time < visRange.from) xStart = 0; else continue; }
    const x1 = Math.max(0, xStart), w = Math.max(24, rightEdge - x1);
    const rawH = Math.abs(yBot - yTop), h = Math.max(5, rawH);
    const y = Math.min(yTop, yBot) - (rawH < 5 ? (5 - rawH) / 2 : 0);
    if (box.is_active) {
      ctx.fillStyle = box.side === "bullish" ? "rgba(17,224,138,0.18)" : "rgba(244,74,101,0.18)";
      ctx.strokeStyle = box.side === "bullish" ? "rgba(17,224,138,0.9)" : "rgba(244,74,101,0.9)";
      ctx.lineWidth = 1.3; ctx.fillRect(x1, y, w, h); ctx.strokeRect(x1, y, w, h);
      ctx.fillStyle = box.side === "bullish" ? "#11e08a" : "#f44a65";
      ctx.font = "bold 9.5px 'JetBrains Mono', monospace";
      ctx.fillText(`OB ${box.time_str}`, Math.min(rightEdge - 58, x1 + 4), y > 16 ? y - 3 : y + h + 11);
    } else {
      ctx.fillStyle = "rgba(148,163,184,0.08)"; ctx.strokeStyle = "rgba(148,163,184,0.25)";
      ctx.lineWidth = 0.8; ctx.fillRect(x1, y, Math.min(w, 110), h); ctx.strokeRect(x1, y, Math.min(w, 110), h);
    }
  }
}

/* ---------- Events ---------- */
$("refresh-btn").addEventListener("click", loadBoard);
$("rail-refresh").addEventListener("click", loadBoard);
$("search-input").addEventListener("input", (e) => { STATE.search = e.target.value; renderAll(); });
$("clear-sector-btn").addEventListener("click", () => { STATE.selectedSector = null; renderAll(); });
$("m-close").addEventListener("click", closeModal);
$("modal-backdrop").addEventListener("click", (e) => { if (e.target === $("modal-backdrop")) closeModal(); });
$("m-prev").addEventListener("click", () => { if (!STATE.activeList.length) return; STATE.activeIndex = (STATE.activeIndex - 1 + STATE.activeList.length) % STATE.activeList.length; renderModal(STATE.activeList[STATE.activeIndex]); });
$("m-next").addEventListener("click", () => { if (!STATE.activeList.length) return; STATE.activeIndex = (STATE.activeIndex + 1) % STATE.activeList.length; renderModal(STATE.activeList[STATE.activeIndex]); });
$("toggle-vwap").addEventListener("change", () => { if (STATE._currentRow && STATE._currentDet) renderChart(STATE._currentRow, STATE._currentDet); });
$("toggle-walls").addEventListener("change", () => { if (STATE._currentRow && STATE._currentDet) renderChart(STATE._currentRow, STATE._currentDet); });
window.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("search-input").focus(); return; }
  if ($("modal-backdrop").classList.contains("hidden")) return;
  if (e.key === "Escape") closeModal();
  if (e.key === "ArrowRight") $("m-next").click();
  if (e.key === "ArrowLeft") $("m-prev").click();
});
window.addEventListener("resize", () => { if (STATE.board) renderAll(); });

setupDotPlotEvents();
loadBoard();
setInterval(loadBoard, 60000);
