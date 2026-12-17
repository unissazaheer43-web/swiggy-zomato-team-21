/* ZestDrop Admin Portal — Order Information, Cleaned Datasets & ML Studio */

const ADMIN = {
  data: null,
  selectedOrderId: null,
  selectedComponent: null,
  recordsPage: 1,
};

async function bootstrapAdmin() {
  try {
    ADMIN.data = await apiJson("/api/bootstrap");
    applyAdminStateToUI();
    await loadRecords(1);
  } catch (err) {
    showToast(`Failed to load Admin Portal: ${err.message}`);
  }
}

async function refreshAdminData() {
  await bootstrapAdmin();
  showToast("Orders & dataset telemetry refreshed");
}

function applyAdminStateToUI() {
  const d = ADMIN.data;
  if (!d) return;
  const rep = d.cleaning_report || {};
  document.getElementById("admin-dataset-label").textContent =
    `${d.dataset_name} • ${rep.cleaned_rows ?? 0} cleaned • ${rep.missing_after ?? 0} missing`;
  document.getElementById("admin-orders-badge").textContent = String((d.orders || []).length);

  renderAdminOrders();
  renderOperationsHub();
  renderMLStudio();
}

function switchAdminView(viewName) {
  document.querySelectorAll(".view").forEach((el) => el.classList.remove("active"));
  document.querySelectorAll(".nav-tab").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === viewName);
  });
  const target = document.getElementById(`view-${viewName}`);
  if (target) target.classList.add("active");
}

/* ==================== ADMIN ORDER INFORMATION & DISPATCH ==================== */

function renderAdminOrders() {
  const orders = ADMIN.data?.orders || [];
  const stages = ADMIN.data?.order_stages || [];
  const search = (document.getElementById("admin-order-search")?.value || "").trim().toLowerCase();
  const stageFilter = document.getElementById("admin-order-stage-filter")?.value || "All";

  const activeCount = orders.filter((o) => o.stage !== "Delivered").length;
  const totalRevenue = orders.reduce((s, o) => s + Number(o.total_inr || 0), 0);
  const avgEta = orders.length
    ? (orders.reduce((s, o) => s + Number(o.predicted_eta_min || 0), 0) / orders.length).toFixed(1)
    : "0.0";
  const expressCount = orders.filter((o) => o.order_type === "Express").length;

  document.getElementById("admin-order-kpis").innerHTML = `
    <div class="kpi-card"><span>Total Live Orders</span><strong>${orders.length}</strong><small>${activeCount} active in queue</small></div>
    <div class="kpi-card"><span>Gross Order Value</span><strong>₹${totalRevenue.toFixed(2)}</strong><small>Customer checkouts</small></div>
    <div class="kpi-card"><span>Avg Predicted ETA</span><strong>${avgEta} min</strong><small>Live ML dispatch</small></div>
    <div class="kpi-card"><span>Express Priority Orders</span><strong>${expressCount}</strong><small>${orders.length ? Math.round((expressCount / orders.length) * 100) : 0}% of orders</small></div>
  `;

  const filtered = orders.filter((o) => {
    if (stageFilter !== "All" && o.stage !== stageFilter) return false;
    if (search) {
      const hay = [o.order_id, o.customer_name, o.restaurant_name, o.delivery_address, o.zone]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });

  if (!ADMIN.selectedOrderId || !orders.some((o) => o.order_id === ADMIN.selectedOrderId)) {
    ADMIN.selectedOrderId = orders[0]?.order_id || null;
  }

  document.getElementById("admin-orders-table").innerHTML = filtered.length
    ? `<table class="data-table">
        <thead>
          <tr>
            <th>Order ID</th>
            <th>Time</th>
            <th>Customer</th>
            <th>Kitchen (Zone)</th>
            <th>Dist</th>
            <th>Tier</th>
            <th>ETA</th>
            <th>Total</th>
            <th>Stage Control</th>
          </tr>
        </thead>
        <tbody>
          ${filtered
            .map(
              (o) => `
            <tr class="${o.order_id === ADMIN.selectedOrderId ? "row-selected" : ""}" style="cursor:pointer;" onclick="selectAdminOrder('${o.order_id}')">
              <td><strong>${escapeHtml(o.order_id)}</strong></td>
              <td>${escapeHtml(o.created_at)}</td>
              <td>${escapeHtml(o.customer_name)}</td>
              <td>${escapeHtml(o.restaurant_name)} <span class="muted small">(${escapeHtml(o.zone)})</span></td>
              <td>${o.distance_km} km</td>
              <td><span class="${o.order_type === "Express" ? "badge-blue" : "badge-green"}">${escapeHtml(o.order_type)}</span></td>
              <td><strong>${o.predicted_eta_min}m</strong></td>
              <td><strong>₹${o.total_inr}</strong></td>
              <td onclick="event.stopPropagation()">
                <select class="inline-stage-select" onchange="setOrderStage('${o.order_id}', this.value)">
                  ${stages
                    .map(
                      (st, idx) =>
                        `<option value="${idx}" ${idx === o.stage_index ? "selected" : ""}>${escapeHtml(st)}</option>`
                    )
                    .join("")}
                </select>
              </td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`
    : `<p class="muted small">No orders match the current filter.</p>`;

  renderAdminOrderDetail();
}

function selectAdminOrder(orderId) {
  ADMIN.selectedOrderId = orderId;
  renderAdminOrders();
}

function renderAdminOrderDetail() {
  const detailEl = document.getElementById("admin-order-detail");
  const order = (ADMIN.data?.orders || []).find((o) => o.order_id === ADMIN.selectedOrderId);
  if (!order) {
    detailEl.innerHTML = `<p class="muted small">Select an order above to inspect full details.</p>`;
    return;
  }
  const stages = ADMIN.data?.order_stages || [];

  detailEl.innerHTML = `
    <div class="panel-head">
      <div>
        <span class="badge-blue">Order Details • ${escapeHtml(order.order_id)}</span>
        <h3 style="margin-top:6px;">${escapeHtml(order.customer_name)} — ${escapeHtml(order.restaurant_name)}</h3>
        <p class="muted small" style="margin:2px 0 0;">Dropoff: ${escapeHtml(order.delivery_address)} (Lat ${order.customer_lat ?? "—"}, Lng ${order.customer_lng ?? "—"})</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn-secondary" onclick="advanceAdminOrder('${order.order_id}')" ${order.stage_index >= stages.length - 1 ? "disabled" : ""}>
          Advance Stage →
        </button>
        <button class="btn-primary" onclick="setOrderStage('${order.order_id}', ${stages.length - 1})" ${order.stage_index >= stages.length - 1 ? "disabled" : ""}>
          Mark Delivered ✓
        </button>
      </div>
    </div>

    <div class="two-col-grid">
      <div>
        <strong style="font-size:0.86rem;">Ordered Items</strong>
        <div class="bill-box" style="margin-top:8px;">
          ${order.items
            .map(
              (it) =>
                `<div class="bill-row"><span>${it.qty} × ${escapeHtml(it.name)}</span><span>₹${(it.price * it.qty).toFixed(2)}</span></div>`
            )
            .join("")}
          <div class="bill-row"><span>Delivery Cost (${escapeHtml(order.order_type)})</span><span>₹${order.delivery_cost_inr}</span></div>
          ${order.discount_inr > 0 ? `<div class="bill-row" style="color:var(--emerald);"><span>Discount</span><span>−₹${order.discount_inr}</span></div>` : ""}
          <div class="bill-row total"><span>Grand Total</span><span>₹${order.total_inr}</span></div>
        </div>
      </div>

      <div>
        <strong style="font-size:0.86rem;">Dispatch &amp; Dataset Telemetry</strong>
        <div class="bill-box" style="margin-top:8px;">
          <div class="bill-row"><span>Assigned Partner</span><strong>${escapeHtml(order.rider_name)}</strong></div>
          <div class="bill-row"><span>Route Coordinates</span><span>(${order.restaurant_lat ?? "—"}, ${order.restaurant_lng ?? "—"}) → (${order.customer_lat ?? "—"}, ${order.customer_lng ?? "—"})</span></div>
          <div class="bill-row"><span>Distance / Prep Time</span><span>${order.distance_km} km • ${order.restaurant_prep_time_min} min prep</span></div>
          <div class="bill-row"><span>Traffic / Weather / Riders</span><span>${escapeHtml(order.traffic)} / ${escapeHtml(order.weather)} / ${order.rider_availability} riders</span></div>
          <div class="bill-row"><span>Time Window</span><span>${escapeHtml(order.order_time)} (${escapeHtml(order.peak_period)})</span></div>
          <div class="bill-row"><span>ML ETA (${escapeHtml(order.model_used)})</span><strong>${order.predicted_eta_min} min</strong></div>
        </div>
      </div>
    </div>
  `;
}

async function advanceAdminOrder(orderId) {
  try {
    const res = await apiJson(`/api/orders/${orderId}/advance`, { method: "POST" });
    ADMIN.data.orders = res.orders;
    renderAdminOrders();
    showToast(`Order ${orderId} updated to ${res.order.stage}`);
  } catch (err) {
    showToast(err.message);
  }
}

async function setOrderStage(orderId, stageIndex) {
  try {
    const res = await apiJson(`/api/orders/${orderId}/stage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage_index: Number(stageIndex) }),
    });
    ADMIN.data.orders = res.orders;
    renderAdminOrders();
    showToast(`Order ${orderId} set to ${res.order.stage}`);
  } catch (err) {
    showToast(err.message);
  }
}

/* ==================== CLEANED DATASET HUB ==================== */

function renderOperationsHub() {
  const rep = ADMIN.data?.cleaning_report || {};
  const analytics = ADMIN.data?.analytics || {};
  const kpis = analytics.kpis || {};

  document.getElementById("clean-status-badge").textContent =
    `${rep.cleaned_rows ?? 0} Clean Rows • ${rep.missing_after ?? 0} Missing`;

  document.getElementById("cleaning-audit-strip").innerHTML = `
    <div class="kpi-card"><span>Raw → Cleaned Rows</span><strong>${rep.raw_rows ?? 0} → ${rep.cleaned_rows ?? 0}</strong><small>${rep.duplicates_removed ?? 0} duplicates removed</small></div>
    <div class="kpi-card"><span>Missing Cells Fixed</span><strong>${rep.missing_before ?? 0} → ${rep.missing_after ?? 0}</strong><small>${escapeHtml(rep.num_impute || "median")} + mode fill</small></div>
    <div class="kpi-card"><span>Outliers Handled</span><strong>${rep.outliers_modified ?? 0}</strong><small>Action: ${escapeHtml(rep.outlier_action || "winsorize")}</small></div>
    <div class="kpi-card"><span>Avg / P90 ETA</span><strong>${kpis.avg_eta_min ?? "N/A"}m</strong><small>P90: ${kpis.p90_eta_min ?? "N/A"} min</small></div>
    <div class="kpi-card"><span>SLA ≤ 45 min</span><strong>${kpis.sla_under_45_pct ?? "N/A"}%</strong><small>Avg Distance ${kpis.avg_distance_km ?? "N/A"} km</small></div>
    <div class="kpi-card"><span>Avg Delivery Fee</span><strong>₹${kpis.avg_cost_inr ?? "N/A"}</strong><small>Avg Riders: ${kpis.avg_riders ?? "N/A"}</small></div>
  `;

  const iqrRows = rep.iqr_report || [];
  document.getElementById("iqr-audit-table").innerHTML = iqrRows.length
    ? `<table class="data-table">
        <thead><tr><th>Column</th><th>Q1</th><th>Q3</th><th>Lower</th><th>Upper</th><th>Flagged</th></tr></thead>
        <tbody>${iqrRows
          .map(
            (r) => `<tr><td><code>${escapeHtml(r.column)}</code></td><td>${r.q1}</td><td>${r.q3}</td><td>${r.lower_fence}</td><td>${r.upper_fence}</td><td><strong>${r.outliers_detected}</strong></td></tr>`
          )
          .join("")}</tbody>
      </table>`
    : `<p class="muted small">No numeric columns for IQR audit.</p>`;

  const schema = rep.schema || [];
  document.getElementById("component-count-badge").textContent = `${schema.length} cleaned components`;
  if (!ADMIN.selectedComponent || !schema.some((s) => s.column === ADMIN.selectedComponent)) {
    ADMIN.selectedComponent = schema.find((s) => s.column === "delivery_duration_min")?.column || schema[0]?.column;
  }

  document.getElementById("components-grid").innerHTML = schema
    .map((s) => {
      const statsText =
        s.kind === "numeric" && s.summary
          ? `Med ${s.summary.median} • Range ${s.summary.min}–${s.summary.max}`
          : (s.top_values || [])
              .slice(0, 2)
              .map((t) => `${t.label} (${t.count})`)
              .join(" • ");
      return `
        <div class="comp-card ${s.column === ADMIN.selectedComponent ? "selected" : ""}" onclick="selectComponent('${escapeHtml(s.column)}')">
          <div class="comp-head">
            <span class="comp-name">${escapeHtml(s.column)}</span>
            <span class="comp-kind">${escapeHtml(s.kind)}</span>
          </div>
          <div class="comp-meta">${s.non_null} clean • Fixed ${s.missing_before} missing • ${s.unique_count} unique</div>
          <div class="comp-stats">${escapeHtml(statsText)}</div>
        </div>
      `;
    })
    .join("");

  renderSelectedComponentDetail();

  renderBarHistogram("chart-eta-hist", analytics.histograms?.delivery_duration_min || [], "#ff5a1f", "ETA (min)");
  renderScatterChart("chart-dist-scatter", analytics.scatter_sample || [], "distance_km", "delivery_duration_min", "Distance (km)", "Delivery Duration (min)");
  renderHourlyChart("chart-hourly", analytics.hourly_trend || []);
  renderConditionBars("chart-conditions", analytics.breakdowns?.traffic || [], analytics.breakdowns?.weather || []);
  renderRiderChart("chart-riders", analytics.rider_trend || []);
  renderOrderTypeChart("chart-order-type", analytics.breakdowns?.order_type || [], analytics.histograms?.restaurant_prep_time_min || []);
  renderCorrelationTable("chart-correlation", analytics.correlation || { columns: [], matrix: [] });

  const fOpts = analytics.filter_options || {};
  const populateFilter = (id, key, label) => {
    const el = document.getElementById(id);
    if (!el) return;
    const vals = fOpts[key] || [];
    el.innerHTML = `<option value="All">All ${label}</option>` + vals.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
  };
  populateFilter("rec-traffic", "traffic", "Traffic");
  populateFilter("rec-weather", "weather", "Weather");
  populateFilter("rec-order-type", "order_type", "Order Types");
  populateFilter("rec-peak", "peak_period", "Periods");
}

function selectComponent(col) {
  ADMIN.selectedComponent = col;
  renderOperationsHub();
}

function renderSelectedComponentDetail() {
  const wrap = document.getElementById("selected-component-chart");
  const col = ADMIN.selectedComponent;
  const analytics = ADMIN.data?.analytics || {};
  if (!col) {
    wrap.innerHTML = "";
    return;
  }

  if (analytics.histograms?.[col]) {
    wrap.innerHTML = `<div style="font-weight:700;margin-bottom:8px;">Cleaned Component Distribution: <code>${escapeHtml(col)}</code></div><div id="comp-detail-svg"></div>`;
    renderBarHistogram("comp-detail-svg", analytics.histograms[col], "#2563eb", col);
  } else if (analytics.breakdowns?.[col]) {
    const items = analytics.breakdowns[col].map((r) => ({ label: r.category, count: r.orders, avg_eta: r.avg_eta }));
    wrap.innerHTML = `<div style="font-weight:700;margin-bottom:8px;">Cleaned Category Breakdown: <code>${escapeHtml(col)}</code></div><div id="comp-detail-svg"></div>`;
    renderBarHistogram("comp-detail-svg", items, "#10b981", col);
  } else {
    wrap.innerHTML = `<p class="muted small">Component <code>${escapeHtml(col)}</code> is an identifier/time field with unique values per order.</p>`;
  }
}

function renderConditionBars(containerId, trafficList, weatherList) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const rows = [
    ...trafficList.map((r) => ({ group: "Traffic", label: r.category, eta: r.avg_eta ?? 0, orders: r.orders, color: TRAFFIC_COLORS[r.category] || "#6366f1" })),
    ...weatherList.map((r) => ({ group: "Weather", label: r.category, eta: r.avg_eta ?? 0, orders: r.orders, color: "#2563eb" })),
  ];
  if (!rows.length) {
    el.innerHTML = `<p class="muted small">No traffic or weather columns found.</p>`;
    return;
  }
  const maxEta = Math.max(...rows.map((r) => r.eta), 1);
  el.innerHTML = rows
    .map(
      (r) => `
    <div style="margin-bottom:10px;">
      <div style="display:flex;justify-content:space-between;font-size:0.83rem;margin-bottom:4px;">
        <span><strong>${escapeHtml(r.group)}: ${escapeHtml(r.label)}</strong> <span class="muted">(${r.orders} orders)</span></span>
        <strong>${r.eta} min</strong>
      </div>
      <div style="height:10px;background:var(--surface-alt);border-radius:999px;overflow:hidden;">
        <div style="height:100%;width:${((r.eta / maxEta) * 100).toFixed(1)}%;background:${r.color};border-radius:999px;"></div>
      </div>
    </div>`
    )
    .join("");
}

function renderRiderChart(containerId, riderTrend) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!riderTrend.length) {
    el.innerHTML = `<p class="muted small">No rider_availability column found.</p>`;
    return;
  }
  const bins = riderTrend.map((r) => ({ label: `${r.riders} riders`, count: r.avg_eta, avg_eta: r.avg_eta }));
  const maxVal = Math.max(...bins.map((b) => b.count), 1);
  el.innerHTML = bins
    .map(
      (b) => `
    <div style="margin-bottom:9px;">
      <div style="display:flex;justify-content:space-between;font-size:0.82rem;margin-bottom:3px;">
        <strong>${escapeHtml(b.label)}</strong>
        <span>${b.avg_eta} min avg ETA</span>
      </div>
      <div style="height:9px;background:var(--surface-alt);border-radius:999px;overflow:hidden;">
        <div style="height:100%;width:${((b.avg_eta / maxVal) * 100).toFixed(1)}%;background:#10b981;border-radius:999px;"></div>
      </div>
    </div>`
    )
    .join("");
}

function renderOrderTypeChart(containerId, orderTypes, prepBins) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const cards = orderTypes
    .map(
      (o) => `
    <div class="kpi-card" style="background:var(--surface-alt);">
      <span>${escapeHtml(o.category)} (${o.orders} orders)</span>
      <strong>${o.avg_eta ?? "N/A"} min</strong>
      <small>Avg Cost ₹${o.avg_cost ?? "N/A"} • Avg Prep ${o.avg_prep ?? "N/A"}m</small>
    </div>`
    )
    .join("");

  el.innerHTML = `
    <div class="kpi-grid-4" style="grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin-bottom:12px;">
      ${cards || `<p class="muted small">No order_type column.</p>`}
    </div>
    <div id="prep-mini-hist"></div>`;
  if (prepBins.length) {
    renderBarHistogram("prep-mini-hist", prepBins, "#6366f1", "restaurant_prep_time_min");
  }
}

function renderCorrelationTable(containerId, corr) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const cols = corr.columns || [];
  const mat = corr.matrix || [];
  if (cols.length < 2) {
    el.innerHTML = `<p class="muted small">Need at least 2 numeric columns for correlation.</p>`;
    return;
  }

  const cellStyle = (v) => {
    const alpha = Math.min(0.85, Math.abs(v) * 0.75);
    const bg = v >= 0 ? `rgba(255, 90, 31, ${alpha})` : `rgba(37, 99, 235, ${alpha})`;
    const fg = Math.abs(v) > 0.45 ? "#ffffff" : "#0f172a";
    return `background:${bg};color:${fg};font-weight:600;`;
  };

  el.innerHTML = `
    <table class="corr-table">
      <thead><tr><th>Feature</th>${cols.map((c) => `<th><code>${escapeHtml(c)}</code></th>`).join("")}</tr></thead>
      <tbody>
        ${cols
          .map(
            (c, i) => `<tr><th style="text-align:left;"><code>${escapeHtml(c)}</code></th>${mat[i]
              .map((v) => `<td style="${cellStyle(v)}">${v.toFixed(2)}</td>`)
              .join("")}</tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

async function loadRecords(page = 1) {
  ADMIN.recordsPage = page;
  const params = new URLSearchParams({
    page: String(page),
    page_size: "12",
    search: document.getElementById("rec-search")?.value || "",
    traffic: document.getElementById("rec-traffic")?.value || "All",
    weather: document.getElementById("rec-weather")?.value || "All",
    order_type: document.getElementById("rec-order-type")?.value || "All",
    peak_period: document.getElementById("rec-peak")?.value || "All",
  });

  const res = await apiJson(`/api/records?${params.toString()}`);
  const cols = res.columns || [];
  const rows = res.records || [];

  document.getElementById("records-table-wrap").innerHTML = rows.length
    ? `<table class="data-table">
        <thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>
        <tbody>${rows
          .map((r) => `<tr>${cols.map((c) => `<td>${escapeHtml(r[c] ?? "")}</td>`).join("")}</tr>`)
          .join("")}</tbody>
      </table>`
    : `<p class="muted small">No matching records.</p>`;

  const totalPages = Math.max(1, Math.ceil((res.total || 0) / (res.page_size || 12)));
  document.getElementById("records-pagination").innerHTML = `
    <span>Showing ${rows.length} of ${res.total} cleaned rows (Page ${res.page} of ${totalPages})</span>
    <div style="display:flex;gap:8px;">
      <button class="btn-secondary" onclick="loadRecords(${Math.max(1, res.page - 1)})" ${res.page <= 1 ? "disabled" : ""}>← Prev</button>
      <button class="btn-secondary" onclick="loadRecords(${Math.min(totalPages, res.page + 1)})" ${res.page >= totalPages ? "disabled" : ""}>Next →</button>
    </div>`;
}

async function applyCleaning() {
  try {
    ADMIN.data = await apiJson("/api/clean", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        remove_duplicates: document.getElementById("clean-dups").checked,
        impute_cat: document.getElementById("clean-cat").checked,
        num_impute: document.getElementById("clean-num-impute").value,
        outlier_action: document.getElementById("clean-outliers").value,
      }),
    });
    applyAdminStateToUI();
    await loadRecords(1);
    showToast("Dataset cleaned & ML models retrained!");
  } catch (err) {
    showToast(`Cleaning failed: ${err.message}`);
  }
}

async function resetSampleDataset() {
  try {
    ADMIN.data = await apiJson("/api/reset-sample", { method: "POST" });
    applyAdminStateToUI();
    await loadRecords(1);
    showToast("Reset to sample_data.csv");
  } catch (err) {
    showToast(err.message);
  }
}

/* ==================== UPLOAD MODAL ==================== */

function openUploadModal() {
  document.getElementById("upload-modal").classList.add("open");
}

function closeUploadModal(event) {
  if (!event || event.target.id === "upload-modal") {
    document.getElementById("upload-modal").classList.remove("open");
  }
}

function handleFileSelected(input) {
  const file = input.files?.[0];
  document.getElementById("selected-file-name").textContent = file
    ? `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`
    : "Click to choose a CSV file or drag & drop here";
}

async function uploadSelectedFile() {
  const input = document.getElementById("csv-file-input");
  const file = input.files?.[0];
  if (!file) {
    showToast("Please select a .csv file first.");
    return;
  }

  const form = new FormData();
  form.append("file", file);
  form.append("remove_duplicates", String(document.getElementById("up-dups").checked));
  form.append("impute_cat", String(document.getElementById("up-cat").checked));
  form.append("num_impute", document.getElementById("up-num").value);
  form.append("outlier_action", document.getElementById("up-out").value);

  const btn = document.getElementById("btn-upload-submit");
  btn.textContent = "Cleaning & Training...";
  btn.disabled = true;

  try {
    ADMIN.data = await apiJson("/api/upload", { method: "POST", body: form });
    applyAdminStateToUI();
    await loadRecords(1);
    closeUploadModal();
    switchAdminView("datasets");
    showToast(`Uploaded & cleaned ${file.name}!`);
  } catch (err) {
    showToast(`Upload failed: ${err.message}`);
  } finally {
    btn.textContent = "Upload & Clean Dataset";
    btn.disabled = false;
  }
}

/* ==================== ML ETA STUDIO ==================== */

function renderMLStudio() {
  const ml = ADMIN.data?.ml || {};
  const comp = ml.comparison || [];
  const best = comp[0];

  document.getElementById("ml-best-badge").textContent = ml.best_model ? `Best: ${ml.best_model}` : "Unavailable";

  document.getElementById("ml-summary-cards").innerHTML = best
    ? `
    <div class="kpi-card"><span>Best ETA Model</span><strong>${escapeHtml(best.model)}</strong><small>80/20 Train/Test Split</small></div>
    <div class="kpi-card"><span>Test MAE</span><strong>${best.mae} min</strong><small>Mean Absolute Error</small></div>
    <div class="kpi-card"><span>Test RMSE</span><strong>${best.rmse} min</strong><small>Root Mean Squared Error</small></div>
    <div class="kpi-card"><span>Test R² Score</span><strong>${best.r2}</strong><small>${best.test_records} held-out records</small></div>`
    : `<div class="kpi-card" style="grid-column:1/-1;"><span>ML Modeling</span><strong>Waiting for target column</strong><small>Upload a CSV with delivery_duration_min to train ETA models.</small></div>`;

  document.getElementById("ml-comparison-table").innerHTML = comp.length
    ? `<table class="data-table">
        <thead><tr><th>Model</th><th>MAE (min)</th><th>RMSE (min)</th><th>R²</th><th>Test Rows</th></tr></thead>
        <tbody>${comp
          .map((r) => `<tr><td><strong>${escapeHtml(r.model)}</strong></td><td>${r.mae}</td><td>${r.rmse}</td><td>${r.r2}</td><td>${r.test_records}</td></tr>`)
          .join("")}</tbody>
      </table>`
    : `<p class="muted small">No trained models available.</p>`;

  document.getElementById("ml-cost-summary").innerHTML = ml.cost_metrics
    ? `Delivery Cost RF Model: Test MAE ₹${ml.cost_metrics.mae} • RMSE ₹${ml.cost_metrics.rmse} • R² ${ml.cost_metrics.r2}`
    : "Delivery Cost model not trained (needs delivery_cost_inr column).";

  const fi = ml.feature_importance || [];
  const maxImp = Math.max(...fi.map((x) => x.importance), 0.01);
  document.getElementById("chart-feat-imp").innerHTML = fi.length
    ? fi
        .map(
          (f) => `
      <div style="margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;font-size:0.8rem;margin-bottom:3px;">
          <code>${escapeHtml(f.feature)}</code>
          <strong>${(f.importance * 100).toFixed(1)}%</strong>
        </div>
        <div style="height:8px;background:var(--surface-alt);border-radius:999px;overflow:hidden;">
          <div style="height:100%;width:${((f.importance / maxImp) * 100).toFixed(1)}%;background:#ff5a1f;border-radius:999px;"></div>
        </div>
      </div>`
        )
        .join("")
    : `<p class="muted small">No feature importances available.</p>`;

  renderAvPScatter("chart-avp", ml.eval_points || []);

  const schema = ml.schema;
  const form = document.getElementById("whatif-form");
  if (!schema) {
    form.innerHTML = `<p class="muted small">Trainable schema unavailable.</p>`;
    return;
  }

  form.innerHTML =
    schema.columns
      .map((col) => {
        if (schema.cat_cols.includes(col)) {
          const opts = schema.cat_options[col] || ["Unknown"];
          const def = schema.modes[col];
          return `<label><span>${escapeHtml(col)}</span><select name="${escapeHtml(col)}">${opts
            .map((o) => `<option value="${escapeHtml(o)}" ${o === def ? "selected" : ""}>${escapeHtml(o)}</option>`)
            .join("")}</select></label>`;
        }
        const defVal = schema.medians[col] ?? 0;
        return `<label><span>${escapeHtml(col)}</span><input type="number" step="any" name="${escapeHtml(col)}" value="${defVal}" /></label>`;
      })
      .join("") +
    `<button type="submit" class="btn-primary whatif-submit">Predict Delivery ETA &amp; Cost</button>`;
}

async function runWhatIf(event) {
  event.preventDefault();
  const fd = new FormData(event.target);
  const schema = ADMIN.data?.ml?.schema;
  const features = {};
  for (const [k, v] of fd.entries()) {
    features[k] = schema?.num_cols?.includes(k) ? Number(v) : v;
  }

  try {
    const res = await apiJson("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ features }),
    });
    const diffHtml =
      res.express_eta_min != null && res.regular_eta_min != null
        ? `<div class="muted small" style="margin-top:6px;">Tier comparison: Regular <b>${res.regular_eta_min} min</b> vs ⚡ Express <b>${res.express_eta_min} min</b></div>`
        : "";
    document.getElementById("whatif-result").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
        <div>
          <span class="muted small">Predicted ETA (${escapeHtml(res.model_used)})</span>
          <div style="font-size:1.4rem;font-weight:800;color:var(--accent);">${res.eta_min} min</div>
        </div>
        <div>
          <span class="muted small">Estimated Delivery Fee</span>
          <div style="font-size:1.4rem;font-weight:800;color:var(--ink);">₹${res.cost_inr}</div>
        </div>
      </div>
      ${diffHtml}
    `;
  } catch (err) {
    showToast(err.message);
  }
}

window.addEventListener("DOMContentLoaded", bootstrapAdmin);

