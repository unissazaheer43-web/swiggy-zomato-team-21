/* Shared utilities and SVG chart renderers for ZestDrop Customer & Admin pages */

const TRAFFIC_COLORS = {
  Low: "#10b981",
  Medium: "#f59e0b",
  High: "#ef4444",
};

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const wrap = document.getElementById("toast-container");
  if (!wrap) return;
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || "Request failed");
  }
  return data;
}

function renderBarHistogram(containerId, bins, color, xTitle) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!bins.length) {
    el.innerHTML = `<p class="muted small">No distribution data available for ${escapeHtml(xTitle)}.</p>`;
    return;
  }
  const w = 540, h = 230, padL = 42, padR = 16, padT = 18, padB = 46;
  const maxVal = Math.max(...bins.map((b) => b.count), 1);
  const bw = (w - padL - padR) / bins.length;

  const bars = bins
    .map((b, i) => {
      const bh = (b.count / maxVal) * (h - padT - padB);
      const x = padL + i * bw + 2;
      const y = h - padB - bh;
      const lbl = String(b.label).slice(0, 10);
      const showLbl = bins.length <= 8 || i % 2 === 0;
      return `
        <g>
          <title>${escapeHtml(b.label)}: ${b.count} orders${b.avg_eta != null ? ` | Avg ETA ${b.avg_eta} min` : ""}</title>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(4, bw - 4).toFixed(1)}" height="${bh.toFixed(1)}" rx="4" fill="${color}" opacity="0.88"/>
          <text x="${(x + bw / 2 - 2).toFixed(1)}" y="${(y - 4).toFixed(1)}" text-anchor="middle" font-size="9.5" fill="#475569">${b.count}</text>
          ${showLbl ? `<text x="${(x + bw / 2 - 2).toFixed(1)}" y="${h - 14}" text-anchor="middle" font-size="9.5" fill="#64748b">${escapeHtml(lbl)}</text>` : ""}
        </g>`;
    })
    .join("");

  el.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" class="chart-svg">
      <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1"/>
      ${bars}
    </svg>`;
}

function renderScatterChart(containerId, points, xKey, yKey, xLabel, yLabel) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const valid = points.filter((p) => p[xKey] != null && p[yKey] != null);
  if (!valid.length) {
    el.innerHTML = `<p class="muted small">Columns ${escapeHtml(xKey)} and ${escapeHtml(yKey)} needed for scatter plot.</p>`;
    return;
  }
  const w = 540, h = 240, padL = 46, padR = 18, padT = 18, padB = 38;
  const xs = valid.map((p) => p[xKey]);
  const ys = valid.map((p) => p[yKey]);
  const minX = Math.min(...xs), maxX = Math.max(...xs, minX + 1);
  const minY = Math.min(...ys), maxY = Math.max(...ys, minY + 1);

  const circles = valid
    .map((p) => {
      const cx = padL + ((p[xKey] - minX) / (maxX - minX)) * (w - padL - padR);
      const cy = h - padB - ((p[yKey] - minY) / (maxY - minY)) * (h - padT - padB);
      const col = TRAFFIC_COLORS[p.traffic] || "#2563eb";
      return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.6" fill="${col}" opacity="0.72">
        <title>${escapeHtml(p.order_id || "")} | ${xLabel}: ${p[xKey]} | ${yLabel}: ${p[yKey]}${p.traffic ? ` | Traffic: ${p.traffic}` : ""}</title>
      </circle>`;
    })
    .join("");

  el.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" class="chart-svg">
      <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1"/>
      <text x="${w / 2}" y="${h - 8}" text-anchor="middle" font-size="10.5" fill="#64748b">${escapeHtml(xLabel)}</text>
      <text x="14" y="${h / 2}" transform="rotate(-90 14 ${h / 2})" text-anchor="middle" font-size="10.5" fill="#64748b">${escapeHtml(yLabel)}</text>
      <text x="${padL}" y="${h - 22}" font-size="9.5" fill="#64748b">${minX.toFixed(1)}</text>
      <text x="${w - padR}" y="${h - 22}" text-anchor="end" font-size="9.5" fill="#64748b">${maxX.toFixed(1)}</text>
      <text x="${padL - 6}" y="${padT + 6}" text-anchor="end" font-size="9.5" fill="#64748b">${maxY.toFixed(0)}</text>
      <text x="${padL - 6}" y="${h - padB}" text-anchor="end" font-size="9.5" fill="#64748b">${minY.toFixed(0)}</text>
      ${circles}
    </svg>
    <div class="muted small" style="display:flex;gap:14px;margin-top:4px;">
      <span><b style="color:#10b981;">●</b> Low Traffic</span>
      <span><b style="color:#f59e0b;">●</b> Medium Traffic</span>
      <span><b style="color:#ef4444;">●</b> High Traffic</span>
    </div>`;
}

function renderHourlyChart(containerId, trend) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!trend.length) {
    el.innerHTML = `<p class="muted small">No hourly time feature found.</p>`;
    return;
  }
  const w = 540, h = 235, padL = 42, padR = 16, padT = 18, padB = 38;
  const etas = trend.map((t) => t.avg_eta ?? 0);
  const minY = Math.max(0, Math.min(...etas) - 4);
  const maxY = Math.max(...etas, minY + 5);

  const pts = trend.map((t, i) => {
    const x = padL + (i / Math.max(trend.length - 1, 1)) * (w - padL - padR);
    const y = h - padB - (((t.avg_eta ?? 0) - minY) / (maxY - minY)) * (h - padT - padB);
    return { x, y, ...t };
  });

  const path = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  const dots = pts
    .map(
      (p) => `<g>
        <title>${p.label} | Avg ETA: ${p.avg_eta} min | Orders: ${p.orders}</title>
        <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.2" fill="#ff5a1f"/>
        <text x="${p.x.toFixed(1)}" y="${h - 14}" text-anchor="middle" font-size="9.5" fill="#64748b">${p.hour}</text>
      </g>`
    )
    .join("");

  el.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" class="chart-svg">
      <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1"/>
      <path d="${path}" fill="none" stroke="#ff5a1f" stroke-width="2.6"/>
      ${dots}
      <text x="${padL - 6}" y="${padT + 6}" text-anchor="end" font-size="9.5" fill="#64748b">${maxY.toFixed(0)}m</text>
      <text x="${padL - 6}" y="${h - padB}" text-anchor="end" font-size="9.5" fill="#64748b">${minY.toFixed(0)}m</text>
    </svg>`;
}

function renderAvPScatter(containerId, pts) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!pts.length) {
    el.innerHTML = `<p class="muted small">No evaluation points available.</p>`;
    return;
  }
  const w = 540, h = 240, padL = 46, padR = 18, padT = 18, padB = 38;
  const vals = pts.flatMap((p) => [p.actual, p.predicted]);
  const minV = Math.min(...vals), maxV = Math.max(...vals, minV + 1);
  const mapX = (v) => padL + ((v - minV) / (maxV - minV)) * (w - padL - padR);
  const mapY = (v) => h - padB - ((v - minV) / (maxV - minV)) * (h - padT - padB);

  const dots = pts
    .map(
      (p) => `<circle cx="${mapX(p.actual).toFixed(1)}" cy="${mapY(p.predicted).toFixed(1)}" r="3.8" fill="#2563eb" opacity="0.72">
        <title>Actual: ${p.actual} min | Predicted: ${p.predicted} min | Error: ${p.residual} min</title>
      </circle>`
    )
    .join("");

  el.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" class="chart-svg">
      <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1"/>
      <line x1="${mapX(minV)}" y1="${mapY(minV)}" x2="${mapX(maxV)}" y2="${mapY(maxV)}" stroke="#ff5a1f" stroke-dasharray="5,4" stroke-width="2"/>
      ${dots}
      <text x="${w / 2}" y="${h - 8}" text-anchor="middle" font-size="10.5" fill="#64748b">Actual ETA (min)</text>
      <text x="14" y="${h / 2}" transform="rotate(-90 14 ${h / 2})" text-anchor="middle" font-size="10.5" fill="#64748b">Predicted ETA (min)</text>
    </svg>`;
}

