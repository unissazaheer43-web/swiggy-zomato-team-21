/* ZestDrop Customer Website — Storefront, Location Pin/Map & Live Order Tracker */

const APP = {
  data: null,
  quotes: {},
  category: "All",
  location: {
    id: "loc_indiranagar",
    zone: "Indiranagar",
    address: "100 Feet Road, Indiranagar, Bengaluru",
    lat: 12.9719,
    lng: 77.6412,
  },
  cart: {
    restaurantId: null,
    items: [],
    orderType: "Regular",
    promoCode: "",
    customerName: "Aarav Mehta",
  },
  selectedOrderId: null,
  autoSimTimer: null,
};

// Map projection bounds covering Bengaluru restaurant & neighborhood coordinates
const MAP_BOUNDS = {
  minLat: 12.895,
  maxLat: 13.025,
  minLng: 77.560,
  maxLng: 77.755,
  w: 440,
  h: 310,
};

async function bootstrap() {
  try {
    APP.data = await apiJson("/api/bootstrap");
    const firstLoc = (APP.data.saved_locations || [])[0];
    if (firstLoc) {
      APP.location = { ...firstLoc };
    }
    applyCustomerStateToUI();
    await refreshQuotes();
  } catch (err) {
    showToast(`Failed to load ZestDrop: ${err.message}`);
  }
}

function applyCustomerStateToUI() {
  const d = APP.data;
  if (!d) return;

  document.getElementById("nav-orders-badge").textContent = String((d.orders || []).length);
  updateLocationLabels();
  syncEnvironmentDropdowns();
  renderRestaurants();
  renderTracker();
  renderCartDrawer();
}

function updateLocationLabels() {
  const loc = APP.location;
  document.getElementById("nav-loc-zone").textContent = loc.zone;
  document.getElementById("nav-loc-addr").textContent =
    loc.address.length > 26 ? `${loc.address.slice(0, 26)}...` : loc.address;
  document.getElementById("delivery-address-input").value = loc.address;
  document.getElementById("hero-zone-name").textContent = loc.zone;
  document.getElementById("hero-coords").textContent = `${loc.lat.toFixed(3)}, ${loc.lng.toFixed(3)}`;
  document.getElementById("hero-stat-zone").textContent = loc.zone;
  const modalCoords = document.getElementById("loc-modal-coords");
  if (modalCoords) modalCoords.textContent = `${loc.lat.toFixed(4)}, ${loc.lng.toFixed(4)}`;
}

function syncEnvironmentDropdowns() {
  const opts = APP.data?.analytics?.filter_options || {};
  const syncSelect = (id, key, fallback) => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const vals = opts[key] && opts[key].length ? opts[key] : fallback;
    const prev = sel.value;
    sel.innerHTML = vals.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
    if (vals.includes(prev)) sel.value = prev;
  };
  syncSelect("env-traffic", "traffic", ["Low", "Medium", "High"]);
  syncSelect("env-weather", "weather", ["Clear", "Cloudy", "Rainy"]);
  syncSelect("env-order-type", "order_type", ["Regular", "Express"]);
}

function switchView(viewName) {
  document.querySelectorAll(".view").forEach((el) => el.classList.remove("active"));
  document.querySelectorAll(".nav-tab").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === viewName);
  });
  const target = document.getElementById(`view-${viewName}`);
  if (target) target.classList.add("active");
}

/* ==================== LOCATION PICKER, GPS & CITY MAP ==================== */

function openLocationModal() {
  renderSavedLocations();
  renderCityMap();
  updateLocationLabels();
  document.getElementById("location-modal").classList.add("open");
}

function closeLocationModal(event) {
  if (!event || event.target.id === "location-modal") {
    document.getElementById("location-modal").classList.remove("open");
  }
}

function selectSavedLocation(locId) {
  const loc = (APP.data?.saved_locations || []).find((l) => l.id === locId);
  if (!loc) return;
  APP.location = { ...loc };
  updateLocationLabels();
  renderSavedLocations();
  renderCityMap();
  refreshQuotes();
  showToast(`Delivery location set to ${loc.zone}`);
}

function renderSavedLocations() {
  const listEl = document.getElementById("saved-locations-list");
  const locs = APP.data?.saved_locations || [];
  listEl.innerHTML = locs
    .map(
      (l) => `
    <button class="saved-loc-item ${APP.location.id === l.id ? "active" : ""}" onclick="selectSavedLocation('${l.id}')">
      <strong>${escapeHtml(l.label)}</strong>
      <small class="muted">${escapeHtml(l.address)}</small>
    </button>`
    )
    .join("");
}

function projectToMap(lat, lng) {
  const x = ((lng - MAP_BOUNDS.minLng) / (MAP_BOUNDS.maxLng - MAP_BOUNDS.minLng)) * MAP_BOUNDS.w;
  const y = MAP_BOUNDS.h - ((lat - MAP_BOUNDS.minLat) / (MAP_BOUNDS.maxLat - MAP_BOUNDS.minLat)) * MAP_BOUNDS.h;
  return { x, y };
}

function unprojectFromMap(x, y) {
  const lng = MAP_BOUNDS.minLng + (x / MAP_BOUNDS.w) * (MAP_BOUNDS.maxLng - MAP_BOUNDS.minLng);
  const lat = MAP_BOUNDS.minLat + ((MAP_BOUNDS.h - y) / MAP_BOUNDS.h) * (MAP_BOUNDS.maxLat - MAP_BOUNDS.minLat);
  return { lat, lng };
}

function renderCityMap() {
  const wrap = document.getElementById("interactive-city-map");
  if (!wrap) return;
  const userPt = projectToMap(APP.location.lat, APP.location.lng);
  const restaurants = APP.data?.restaurants || [];

  // Approximate pixel scale for 2 km and 5 km radius rings
  const pxPerKm = MAP_BOUNDS.w / 21.0;
  const r2 = (2 * pxPerKm).toFixed(1);
  const r5 = (5 * pxPerKm).toFixed(1);

  const rstPins = restaurants
    .map((r) => {
      const pt = projectToMap(r.lat, r.lng);
      const q = APP.quotes[r.id];
      const distLbl = q ? `${q.distance_km} km • ${q.eta_min}m` : r.zone;
      return `
        <g style="cursor:pointer;" onclick="event.stopPropagation(); openRestaurantMenu('${r.id}')">
          <title>${escapeHtml(r.name)} (${escapeHtml(r.zone)}) — ${escapeHtml(distLbl)}</title>
          <circle cx="${pt.x.toFixed(1)}" cy="${pt.y.toFixed(1)}" r="7" fill="${r.accent}" stroke="#fff" stroke-width="2"/>
          <text x="${pt.x.toFixed(1)}" y="${(pt.y - 10).toFixed(1)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f172a">${escapeHtml(r.zone)}</text>
        </g>`;
    })
    .join("");

  wrap.innerHTML = `
    <svg id="city-map-svg" viewBox="0 0 ${MAP_BOUNDS.w} ${MAP_BOUNDS.h}" class="city-map-svg" onclick="handleMapClick(event)">
      <rect width="${MAP_BOUNDS.w}" height="${MAP_BOUNDS.h}" rx="14" fill="#eef3f8"/>
      <g stroke="#dce4ef" stroke-width="1">
        <line x1="0" y1="78" x2="${MAP_BOUNDS.w}" y2="78"/>
        <line x1="0" y1="155" x2="${MAP_BOUNDS.w}" y2="155"/>
        <line x1="0" y1="232" x2="${MAP_BOUNDS.w}" y2="232"/>
        <line x1="110" y1="0" x2="110" y2="${MAP_BOUNDS.h}"/>
        <line x1="220" y1="0" x2="220" y2="${MAP_BOUNDS.h}"/>
        <line x1="330" y1="0" x2="330" y2="${MAP_BOUNDS.h}"/>
      </g>
      <circle cx="${userPt.x.toFixed(1)}" cy="${userPt.y.toFixed(1)}" r="${r5}" fill="rgba(255,90,31,0.06)" stroke="#ff5a1f" stroke-dasharray="4,4" stroke-width="1.3"/>
      <circle cx="${userPt.x.toFixed(1)}" cy="${userPt.y.toFixed(1)}" r="${r2}" fill="rgba(16,185,129,0.08)" stroke="#10b981" stroke-dasharray="3,3" stroke-width="1.3"/>
      ${rstPins}
      <g>
        <circle cx="${userPt.x.toFixed(1)}" cy="${userPt.y.toFixed(1)}" r="10" fill="#ff5a1f" stroke="#fff" stroke-width="2.5"/>
        <text x="${userPt.x.toFixed(1)}" y="${(userPt.y + 21).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="800" fill="#e0440c">YOU (${escapeHtml(APP.location.zone)})</text>
      </g>
    </svg>`;
}

function handleMapClick(event) {
  const svg = document.getElementById("city-map-svg");
  if (!svg) return;
  const rect = svg.getBoundingClientRect();
  const x = ((event.clientX - rect.left) / rect.width) * MAP_BOUNDS.w;
  const y = ((event.clientY - rect.top) / rect.height) * MAP_BOUNDS.h;
  const { lat, lng } = unprojectFromMap(x, y);

  APP.location = {
    id: "custom_pin",
    zone: "Custom Map Pin",
    address: `Dropped Pin (${lat.toFixed(4)}, ${lng.toFixed(4)}), Bengaluru`,
    lat,
    lng,
  };
  updateLocationLabels();
  renderSavedLocations();
  renderCityMap();
  refreshQuotes();
  showToast("Pin updated — kitchen distances & ETAs recalculated");
}

function detectGPSLocation() {
  if (!navigator.geolocation) {
    showToast("GPS unsupported in this browser — pick a zone on the map.");
    openLocationModal();
    return;
  }
  showToast("Detecting your GPS coordinates...");
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const lat = pos.coords.latitude;
      const lng = pos.coords.longitude;
      const inCity =
        lat >= MAP_BOUNDS.minLat - 0.15 &&
        lat <= MAP_BOUNDS.maxLat + 0.15 &&
        lng >= MAP_BOUNDS.minLng - 0.15 &&
        lng <= MAP_BOUNDS.maxLng + 0.15;

      if (inCity) {
        APP.location = {
          id: "gps_live",
          zone: "Current GPS",
          address: `GPS Pin (${lat.toFixed(4)}, ${lng.toFixed(4)})`,
          lat,
          lng,
        };
      } else {
        // Keep demo restaurants reachable if user's GPS is outside the Bengaluru demo grid
        const fallback = (APP.data?.saved_locations || [])[2] || APP.location;
        APP.location = {
          ...fallback,
          zone: `${fallback.zone} (GPS Simulated)`,
          address: `${fallback.address} • Detected outside city grid`,
        };
      }
      updateLocationLabels();
      if (document.getElementById("location-modal").classList.contains("open")) {
        renderSavedLocations();
        renderCityMap();
      }
      refreshQuotes();
      showToast(`Location updated: ${APP.location.zone}`);
    },
    () => {
      showToast("GPS permission denied — choose a neighborhood or click the map.");
      openLocationModal();
    },
    { timeout: 6000 }
  );
}

/* ==================== STOREFRONT & QUOTES ==================== */

function getEnvState() {
  return {
    traffic: document.getElementById("env-traffic").value,
    weather: document.getElementById("env-weather").value,
    rider_availability: Number(document.getElementById("env-riders").value),
    order_hour: Number(document.getElementById("env-hour").value),
    order_type: document.getElementById("env-order-type").value,
    customer_lat: APP.location.lat,
    customer_lng: APP.location.lng,
  };
}

function applyPreset(kind) {
  if (kind === "normal") {
    document.getElementById("env-traffic").value = "Medium";
    document.getElementById("env-weather").value = "Clear";
    document.getElementById("env-riders").value = "4";
    document.getElementById("env-hour").value = "20";
    document.getElementById("env-order-type").value = "Regular";
  } else if (kind === "rush") {
    document.getElementById("env-traffic").value = "High";
    document.getElementById("env-weather").value = "Rainy";
    document.getElementById("env-riders").value = "2";
    document.getElementById("env-hour").value = "13";
    document.getElementById("env-order-type").value = "Regular";
  } else if (kind === "express") {
    document.getElementById("env-traffic").value = "Low";
    document.getElementById("env-weather").value = "Clear";
    document.getElementById("env-riders").value = "8";
    document.getElementById("env-hour").value = "23";
    document.getElementById("env-order-type").value = "Express";
  }
  refreshQuotes();
  showToast("Delivery conditions updated — live ETAs recalculated");
}

async function refreshQuotes() {
  try {
    const env = getEnvState();
    const res = await apiJson("/api/restaurants/quotes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(env),
    });
    APP.quotes = res.quotes || {};
    APP.cart.orderType = env.order_type;
    updateHeroLocationStats();
    renderRestaurants();
    renderCartDrawer();
    if (document.getElementById("location-modal").classList.contains("open")) {
      renderCityMap();
    }
  } catch (err) {
    console.error(err);
    renderRestaurants();
    showToast(`Could not refresh live ETAs: ${err.message}`);
  }
}

function updateHeroLocationStats() {
  const quoteList = Object.values(APP.quotes || {});
  if (!quoteList.length) return;
  const minDist = Math.min(...quoteList.map((q) => q.distance_km));
  const minEta = Math.min(...quoteList.map((q) => q.eta_min));
  const hyperCount = quoteList.filter((q) => q.distance_km <= 4.0).length;
  document.getElementById("hero-stat-nearest").textContent = `${minDist.toFixed(1)} km`;
  document.getElementById("hero-stat-fastest").textContent = `${minEta} min`;
  document.getElementById("hero-stat-hyperlocal").textContent = `${hyperCount} kitchens`;
}

function setCategory(cat) {
  APP.category = cat;
  document.querySelectorAll(".cat-pill").forEach((el) => {
    el.classList.toggle("active", el.dataset.cat === cat);
  });
  renderRestaurants();
}

function renderRestaurants() {
  const grid = document.getElementById("restaurant-grid");
  const restaurants = APP.data?.restaurants || [];
  const q = (document.getElementById("store-search").value || "").trim().toLowerCase();
  const vegOnly = document.getElementById("filter-veg").checked;
  const fastOnly = document.getElementById("filter-fast").checked;
  const sortMode = document.getElementById("sort-restaurants")?.value || "recommended";

  let filtered = restaurants.filter((rst) => {
    if (APP.category !== "All" && rst.cuisine !== APP.category) return false;
    if (vegOnly && !rst.veg_only) return false;
    const quote = APP.quotes[rst.id];
    if (fastOnly && quote && quote.eta_min > 35) return false;
    if (q) {
      const hay = [rst.name, rst.cuisine, rst.zone, ...rst.menu.map((m) => m.name)].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  filtered = [...filtered].sort((a, b) => {
    const qa = APP.quotes[a.id] || {};
    const qb = APP.quotes[b.id] || {};
    if (sortMode === "nearest") return (qa.distance_km ?? 99) - (qb.distance_km ?? 99);
    if (sortMode === "fastest") return (qa.eta_min ?? 99) - (qb.eta_min ?? 99);
    if (sortMode === "rating") return b.rating - a.rating;
    if (sortMode === "fee") return (qa.cost_inr ?? 999) - (qb.cost_inr ?? 999);
    return 0;
  });

  if (!filtered.length) {
    grid.innerHTML = `<div class="panel-card" style="grid-column:1/-1;text-align:center;">
      <h3>No kitchens match these filters</h3>
      <p class="muted">Try clearing Pure Veg, Under 35 min, or search filters.</p>
    </div>`;
    return;
  }

  grid.innerHTML = filtered
    .map((rst) => {
      const quote = APP.quotes[rst.id] || {
        distance_km: rst.base_distance_km,
        zone_tier: rst.base_distance_km <= 4 ? "Hyperlocal" : "Standard",
        prep_min: rst.base_prep_min,
        eta_min: 28,
        cost_inr: 49,
      };
      const itemsPreview = rst.menu
        .slice(0, 2)
        .map((m) => `<div class="rst-dish-line"><span>${escapeHtml(m.name)}</span><strong>₹${m.price}</strong></div>`)
        .join("");

      return `
        <article class="rst-card" onclick="openRestaurantMenu('${rst.id}')">
          <div class="rst-cover" style="background:linear-gradient(135deg, ${rst.accent}, #0f172a);">
            <div class="rst-art-orb"></div>
            <div class="rst-cover-top">
              <span class="rst-badge">${escapeHtml(rst.badge)} • ${escapeHtml(quote.zone_tier || "Hyperlocal")}</span>
              <span class="rst-rating">★ ${rst.rating} (${rst.reviews})</span>
            </div>
            <div class="rst-cover-title">
              <span>${escapeHtml(rst.cuisine)} • ${escapeHtml(rst.zone)}</span>
              <h3>${escapeHtml(rst.name)}</h3>
            </div>
          </div>
          <div class="rst-body">
            <div class="rst-metrics">
              <div class="rst-metric">
                <span>Est. Arrival</span>
                <strong class="eta-highlight">${quote.eta_min} min</strong>
              </div>
              <div class="rst-metric">
                <span>From Your Pin</span>
                <strong>${quote.distance_km} km</strong>
              </div>
              <div class="rst-metric">
                <span>Delivery Fee</span>
                <strong>₹${quote.cost_inr}</strong>
              </div>
            </div>
            <div class="rst-dishes-preview">${itemsPreview}</div>
            <div class="rst-footer">
              <span class="muted">${rst.veg_only ? "🌿 Pure Veg" : "🍽️ Veg & Non-Veg"} • ~${quote.prep_min}m prep</span>
              <strong style="color:var(--accent);">View Menu →</strong>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

function openRestaurantMenu(restaurantId) {
  const rst = (APP.data?.restaurants || []).find((r) => r.id === restaurantId);
  if (!rst) return;
  const quote = APP.quotes[rst.id] || {
    distance_km: rst.base_distance_km,
    prep_min: rst.base_prep_min,
    eta_min: 28,
    cost_inr: 49,
  };

  const rowsHtml = rst.menu
    .map((item) => {
      const inCart =
        APP.cart.restaurantId === rst.id ? APP.cart.items.find((x) => x.id === item.id) : null;
      return `
        <div class="menu-item-row">
          <div>
            <div>
              <span class="veg-dot ${item.veg ? "" : "nonveg"}"></span>
              <strong>${escapeHtml(item.name)}</strong>
              <span class="badge-blue" style="margin-left:6px;">${escapeHtml(item.tag)}</span>
            </div>
            <p class="muted small" style="margin:4px 0 4px;">${escapeHtml(item.desc)}</p>
            <strong>₹${item.price}</strong>
          </div>
          <div>
            ${
              inCart
                ? `<div class="qty-pill">
                    <button onclick="updateCartItem('${rst.id}','${item.id}',-1)">−</button>
                    <span>${inCart.qty}</span>
                    <button onclick="updateCartItem('${rst.id}','${item.id}',1)">+</button>
                  </div>`
                : `<button class="btn-primary" onclick="addToCart('${rst.id}','${item.id}')">+ Add</button>`
            }
          </div>
        </div>
      `;
    })
    .join("");

  document.getElementById("menu-modal-content").innerHTML = `
    <div class="modal-header">
      <div>
        <span class="badge-green">${escapeHtml(rst.cuisine)} • ${escapeHtml(rst.zone)}</span>
        <h3 style="margin-top:8px;">${escapeHtml(rst.name)}</h3>
        <p class="muted small">★ ${rst.rating} (${rst.reviews}) • ${quote.distance_km} km from your pin • Prep ~${quote.prep_min} min • Live ETA <strong>${quote.eta_min} min</strong></p>
      </div>
      <button class="icon-close" onclick="closeMenuModal()">&times;</button>
    </div>
    <div id="menu-items-list">${rowsHtml}</div>
    <div class="modal-footer" style="margin-top:16px;">
      <span class="muted small">Delivery fee to ${escapeHtml(APP.location.zone)}: <strong>₹${quote.cost_inr}</strong></span>
      <button class="btn-primary" onclick="closeMenuModal(); toggleCart(true);">Open Cart →</button>
    </div>
  `;
  document.getElementById("menu-modal").classList.add("open");
}

function closeMenuModal(event) {
  if (!event || event.target.id === "menu-modal") {
    document.getElementById("menu-modal").classList.remove("open");
  }
}

/* ==================== CART & CHECKOUT ==================== */

function addToCart(restaurantId, itemId) {
  const rst = (APP.data?.restaurants || []).find((r) => r.id === restaurantId);
  const item = rst?.menu.find((m) => m.id === itemId);
  if (!rst || !item) return;

  if (APP.cart.restaurantId && APP.cart.restaurantId !== restaurantId && APP.cart.items.length > 0) {
    APP.cart.items = [];
    showToast(`Switched cart to ${rst.name}`);
  }
  APP.cart.restaurantId = restaurantId;
  const existing = APP.cart.items.find((x) => x.id === itemId);
  if (existing) existing.qty += 1;
  else APP.cart.items.push({ id: item.id, name: item.name, price: item.price, veg: item.veg, qty: 1 });

  showToast(`Added ${item.name} to cart`);
  updateCartBadge();
  openRestaurantMenu(restaurantId);
  renderCartDrawer();
}

function updateCartItem(restaurantId, itemId, delta) {
  const idx = APP.cart.items.findIndex((x) => x.id === itemId);
  if (idx === -1) return;
  APP.cart.items[idx].qty += delta;
  if (APP.cart.items[idx].qty <= 0) APP.cart.items.splice(idx, 1);
  if (APP.cart.items.length === 0) APP.cart.restaurantId = null;

  updateCartBadge();
  if (document.getElementById("menu-modal").classList.contains("open")) {
    openRestaurantMenu(restaurantId);
  }
  renderCartDrawer();
}

function updateCartBadge() {
  const totalQty = APP.cart.items.reduce((acc, it) => acc + it.qty, 0);
  document.getElementById("cart-badge").textContent = String(totalQty);
}

function toggleCart(open) {
  document.getElementById("cart-backdrop").classList.toggle("open", open);
  document.getElementById("cart-drawer").classList.toggle("open", open);
  if (open) renderCartDrawer();
}

function setCartTier(tier) {
  APP.cart.orderType = tier;
  document.getElementById("env-order-type").value = tier;
  refreshQuotes();
}

function applyPromo() {
  const code = (document.getElementById("cart-promo-input")?.value || "").trim().toUpperCase();
  APP.cart.promoCode = code;
  if (code === "ZEST20" || code === "FREEDEL") {
    showToast(`Promo ${code} applied!`);
  } else if (code) {
    showToast("Invalid code. Try ZEST20 or FREEDEL.");
  }
  renderCartDrawer();
}

function renderCartDrawer() {
  updateCartBadge();
  const body = document.getElementById("cart-body");
  if (!APP.cart.items.length) {
    body.innerHTML = `
      <div style="text-align:center;padding:40px 12px;">
        <h3>Your cart is empty</h3>
        <p class="muted small">Browse ZestDrop kitchens near ${escapeHtml(APP.location.zone)} and add dishes to order.</p>
      </div>
    `;
    return;
  }

  const rst = (APP.data?.restaurants || []).find((r) => r.id === APP.cart.restaurantId);
  const quote = APP.quotes[rst?.id] || {
    distance_km: rst?.base_distance_km || 3.2,
    prep_min: rst?.base_prep_min || 18,
    eta_min: 28,
    express_eta_min: 24.5,
    regular_eta_min: 28,
    cost_inr: 49,
  };

  const subtotal = APP.cart.items.reduce((s, it) => s + it.price * it.qty, 0);
  const isExpress = APP.cart.orderType === "Express";
  const deliveryFee = isExpress ? Math.round((quote.cost_inr + 14) * 100) / 100 : quote.cost_inr;
  let discount = 0;
  if (APP.cart.promoCode === "ZEST20") discount = Math.round(subtotal * 0.2 * 100) / 100;
  if (APP.cart.promoCode === "FREEDEL") discount = deliveryFee;
  const total = Math.max(0, Math.round((subtotal - discount + deliveryFee) * 100) / 100);
  const etaDisplay = isExpress ? quote.express_eta_min : quote.regular_eta_min;

  body.innerHTML = `
    <div style="margin-bottom:12px;">
      <span class="badge-green">${escapeHtml(rst?.name || "Kitchen")}</span>
      <p class="muted small" style="margin:6px 0 0;">Delivering to <b>${escapeHtml(APP.location.zone)}</b> (${quote.distance_km} km) • Live ETA <strong>${etaDisplay} min</strong></p>
    </div>

    ${APP.cart.items
      .map(
        (it) => `
      <div class="menu-item-row">
        <div>
          <span class="veg-dot ${it.veg ? "" : "nonveg"}"></span>
          <strong>${escapeHtml(it.name)}</strong>
          <div class="muted small">₹${it.price} × ${it.qty}</div>
        </div>
        <div class="qty-pill">
          <button onclick="updateCartItem('${rst.id}','${it.id}',-1)">−</button>
          <span>${it.qty}</span>
          <button onclick="updateCartItem('${rst.id}','${it.id}',1)">+</button>
        </div>
      </div>`
      )
      .join("")}

    <div style="margin-top:14px;">
      <strong style="font-size:0.85rem;">Delivery Speed</strong>
      <div class="tier-toggle">
        <button class="tier-btn ${!isExpress ? "active" : ""}" onclick="setCartTier('Regular')">
          <div style="font-weight:700;font-size:0.86rem;">Regular</div>
          <div class="muted small">${quote.regular_eta_min} min • Standard</div>
        </button>
        <button class="tier-btn ${isExpress ? "active" : ""}" onclick="setCartTier('Express')">
          <div style="font-weight:700;font-size:0.86rem;color:var(--accent);">⚡ Express</div>
          <div class="muted small">${quote.express_eta_min} min • Priority</div>
        </button>
      </div>
    </div>

    <div style="display:flex;gap:8px;margin-top:10px;">
      <input id="cart-promo-input" type="text" placeholder="Promo: ZEST20 or FREEDEL" value="${escapeHtml(APP.cart.promoCode)}" style="flex:1;border:1px solid var(--border);border-radius:10px;padding:8px 10px;" />
      <button class="btn-secondary" onclick="applyPromo()">Apply</button>
    </div>

    <div style="margin-top:10px;">
      <label class="muted small" style="display:block;margin-bottom:4px;">Your Name</label>
      <input id="cart-customer-name" type="text" value="${escapeHtml(APP.cart.customerName)}" style="width:100%;border:1px solid var(--border);border-radius:10px;padding:8px 10px;" />
    </div>

    <div class="bill-box">
      <div class="bill-row"><span>Item Total</span><span>₹${subtotal.toFixed(2)}</span></div>
      <div class="bill-row"><span>Delivery Fee (${APP.cart.orderType})</span><span>₹${deliveryFee.toFixed(2)}</span></div>
      ${discount > 0 ? `<div class="bill-row" style="color:var(--emerald);"><span>Promo Discount</span><span>−₹${discount.toFixed(2)}</span></div>` : ""}
      <div class="bill-row total"><span>To Pay</span><span>₹${total.toFixed(2)}</span></div>
    </div>

    <button class="btn-primary" style="width:100%;padding:12px;" onclick="placeOrder(${discount}, ${quote.distance_km}, ${quote.prep_min})">
      Place Order • ETA ${etaDisplay} min
    </button>
  `;
}

async function placeOrder(discount, distanceKm, prepMin) {
  const rstId = APP.cart.restaurantId;
  if (!rstId || !APP.cart.items.length) return;
  const env = getEnvState();
  const customerName = document.getElementById("cart-customer-name")?.value || "Guest Diner";

  try {
    const res = await apiJson("/api/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        restaurant_id: rstId,
        customer_name: customerName,
        delivery_address: APP.location.address,
        customer_lat: APP.location.lat,
        customer_lng: APP.location.lng,
        items: APP.cart.items,
        discount_inr: discount,
        distance_km: distanceKm,
        restaurant_prep_time_min: prepMin,
        traffic: env.traffic,
        weather: env.weather,
        rider_availability: env.rider_availability,
        order_hour: env.order_hour,
        order_type: APP.cart.orderType,
      }),
    });

    APP.data.orders = res.orders;
    APP.selectedOrderId = res.order.order_id;
    APP.cart.items = [];
    APP.cart.restaurantId = null;
    APP.cart.promoCode = "";
    document.getElementById("nav-orders-badge").textContent = String(res.orders.length);

    toggleCart(false);
    renderCartDrawer();
    renderTracker();
    switchView("tracker");
    showToast(`Order ${res.order.order_id} placed! Live ETA: ${res.order.predicted_eta_min} min`);
  } catch (err) {
    showToast(`Order failed: ${err.message}`);
  }
}

/* ==================== CUSTOMER LIVE TRACKER ==================== */

function renderTracker() {
  const orders = APP.data?.orders || [];
  const listEl = document.getElementById("tracker-order-list");
  const detailEl = document.getElementById("tracker-detail");

  if (!orders.length) {
    listEl.innerHTML = `<p class="muted small">No orders placed yet.</p>`;
    detailEl.innerHTML = `<p class="muted">Place an order from the storefront to track it live.</p>`;
    return;
  }

  if (!APP.selectedOrderId || !orders.some((o) => o.order_id === APP.selectedOrderId)) {
    APP.selectedOrderId = orders[0].order_id;
  }

  listEl.innerHTML = orders
    .map(
      (o) => `
    <div class="order-list-item ${o.order_id === APP.selectedOrderId ? "active" : ""}" onclick="selectOrder('${o.order_id}')">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>${escapeHtml(o.order_id)}</strong>
        <span class="badge-green">${escapeHtml(o.stage)}</span>
      </div>
      <div class="muted small" style="margin-top:4px;">${escapeHtml(o.restaurant_name)} • ₹${o.total_inr}</div>
      <div class="muted small">${o.distance_km} km • ETA ${o.predicted_eta_min} min</div>
    </div>`
    )
    .join("");

  const order = orders.find((o) => o.order_id === APP.selectedOrderId);
  const stages = APP.data.order_stages || [];
  const pct = Math.round((order.stage_index / Math.max(stages.length - 1, 1)) * 100);
  const riderX = 60 + pct * 3.8;
  const remainingKm = Math.max(0, order.distance_km * (1 - pct / 100)).toFixed(2);

  detailEl.innerHTML = `
    <div class="panel-head">
      <div>
        <span class="badge-blue">${escapeHtml(order.order_type)} Delivery • ${escapeHtml(order.zone)} → Your Pin</span>
        <h3 style="margin-top:6px;">${escapeHtml(order.restaurant_name)} → ${escapeHtml(order.customer_name)}</h3>
        <p class="muted small" style="margin:2px 0 0;">${escapeHtml(order.delivery_address)} • Partner: ${escapeHtml(order.rider_name)}</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn-secondary" onclick="advanceOrder('${order.order_id}')" ${order.stage_index >= stages.length - 1 ? "disabled" : ""}>
          Advance Stage →
        </button>
        <button class="btn-primary" onclick="toggleAutoSimulate('${order.order_id}')">
          ${APP.autoSimTimer ? "Stop Auto-Sim" : "Auto-Simulate"}
        </button>
      </div>
    </div>

    <div class="stepper">
      ${stages
        .map((st, idx) => {
          const cls = idx < order.stage_index ? "done" : idx === order.stage_index ? "current" : "";
          return `<div class="step-node ${cls}">
            <div class="step-dot">${idx < order.stage_index ? "✓" : idx + 1}</div>
            <div class="step-label">${escapeHtml(st)}</div>
          </div>`;
        })
        .join("")}
    </div>

    <div style="background:var(--surface-alt);border-radius:14px;padding:14px;margin-bottom:16px;">
      <svg viewBox="0 0 520 120" class="chart-svg">
        <path d="M 60 72 Q 260 15 440 72" fill="none" stroke="#cbd5e1" stroke-width="6" stroke-linecap="round"/>
        <path d="M 60 72 Q 260 15 440 72" fill="none" stroke="#ff5a1f" stroke-width="6" stroke-dasharray="440" stroke-dashoffset="${440 - (440 * pct) / 100}" stroke-linecap="round"/>
        <circle cx="60" cy="72" r="10" fill="#0f172a"/>
        <text x="60" y="98" text-anchor="middle" font-size="10.5" fill="#475569" font-weight="600">${escapeHtml(order.zone)} (${order.restaurant_lat?.toFixed(3) ?? "12.97"}, ${order.restaurant_lng?.toFixed(3) ?? "77.64"})</text>
        <circle cx="440" cy="72" r="10" fill="#10b981"/>
        <text x="440" y="98" text-anchor="middle" font-size="10.5" fill="#475569" font-weight="600">Dropoff (${order.customer_lat?.toFixed(3) ?? "12.97"}, ${order.customer_lng?.toFixed(3) ?? "77.64"})</text>
        <circle cx="${riderX}" cy="${72 - Math.sin((pct / 100) * Math.PI) * 28}" r="13" fill="#ff5a1f"/>
        <text x="${riderX}" y="${76 - Math.sin((pct / 100) * Math.PI) * 28}" text-anchor="middle" font-size="12" fill="white" font-weight="700">🛵</text>
      </svg>
    </div>

    <div class="kpi-grid-4">
      <div class="kpi-card"><span>Estimated Arrival</span><strong>${order.predicted_eta_min} min</strong><small>${escapeHtml(order.stage)}</small></div>
      <div class="kpi-card"><span>Distance Remaining</span><strong>${remainingKm} km</strong><small>Total route ${order.distance_km} km</small></div>
      <div class="kpi-card"><span>Conditions</span><strong>${escapeHtml(order.traffic)} / ${escapeHtml(order.weather)}</strong><small>${order.rider_availability} riders nearby</small></div>
      <div class="kpi-card"><span>Order Total</span><strong>₹${order.total_inr}</strong><small>Delivery ₹${order.delivery_cost_inr}</small></div>
    </div>

    <div>
      <strong style="font-size:0.88rem;">Items in Order (${order.items.length})</strong>
      <div class="bill-box" style="margin-top:8px;">
        ${order.items.map((it) => `<div class="bill-row"><span>${it.qty} × ${escapeHtml(it.name)}</span><span>₹${(it.price * it.qty).toFixed(2)}</span></div>`).join("")}
      </div>
    </div>
  `;
}

function selectOrder(orderId) {
  APP.selectedOrderId = orderId;
  renderTracker();
}

async function advanceOrder(orderId) {
  try {
    const res = await apiJson(`/api/orders/${orderId}/advance`, { method: "POST" });
    APP.data.orders = res.orders;
    renderTracker();
    if (res.order.stage === "Delivered" && APP.autoSimTimer) {
      clearInterval(APP.autoSimTimer);
      APP.autoSimTimer = null;
      showToast(`Order ${orderId} Delivered!`);
    }
  } catch (err) {
    showToast(err.message);
  }
}

function toggleAutoSimulate(orderId) {
  if (APP.autoSimTimer) {
    clearInterval(APP.autoSimTimer);
    APP.autoSimTimer = null;
    renderTracker();
    return;
  }
  APP.autoSimTimer = setInterval(() => advanceOrder(orderId), 1400);
  renderTracker();
}

window.addEventListener("DOMContentLoaded", bootstrap);
