const state = {
  readings: new Map(),
  nodes: [],
  zones: [],
  feeders: [],
  events: [],
  contacts: new Map(),
  threats: [],
  samples: [],
  tariff: 8.5,
  costs: new Map(),
  map: null,
  mapMarkers: new Map(),
  poleLayer: null,
  meterLayer: null,
};

const $ = (selector) => document.querySelector(selector);
const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const currencyFormat = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
let toastTimer;
let knownThreatIds = new Set();
const inAppNotifications = [];

function formatNumber(value, digits = 1) {
  if (!Number.isFinite(Number(value))) return "—";
  return Number(value).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

function formatCurrency(value) {
  return Number.isFinite(Number(value)) ? currencyFormat.format(Number(value)) : "—";
}

function applyMeterCosts(payload) {
  state.tariff = payload.tariff_per_kwh;
  state.costs = new Map(payload.meters.map((meter) => [meter.node_id, meter]));
  $("#meter-cost-note").textContent = `Estimated MTD · ${formatCurrency(state.tariff)}/kWh`;
}

function formatTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function activeThreatForMeter(meterId) {
  return state.threats.find((threat) => threat.meter_id === meterId && threat.status === "active") || null;
}

function threatEmailMessage(threat) {
  if (!threat) return "Threat alerts are simulated.";
  if (threat.email_status === "sent") return "Email notification sent to the saved meter contact.";
  if (threat.email_status === "not_configured") return threat.email_error || "SMTP is not configured; no email was sent.";
  if (threat.email_status === "failed") return threat.email_error || "Email delivery failed.";
  if (threat.email_status === "no_recipient") return "No email address is saved for this meter.";
  return "Seeded demo threat; no email was sent.";
}

function meterPopupContent(meter) {
  const reading = state.readings.get(meter.id);
  const cost = state.costs.get(meter.id);
  const contact = state.contacts.get(meter.id);
  const threat = activeThreatForMeter(meter.id);
  return `<strong>${escapeHtml(meter.name)}</strong><br>`
    + `Meter ${escapeHtml(meter.id)}<br>`
    + `${escapeHtml(meter.zone_id)} · Phase ${escapeHtml(meter.phase)}<br>`
    + `Power: ${reading ? `${formatNumber(Number(reading.real_power) / 1000, 2)} kW` : "—"}`
    + ` · Voltage: ${reading ? `${formatNumber(reading.voltage, 0)} V` : "—"}<br>`
    + `MTD cost: ${cost ? formatCurrency(cost.cost_inr) : "—"}<br>`
    + `Alert email: ${escapeHtml(contact?.email || "Not set")}<br>`
    + (threat
      ? `<span class="map-popup-threat">⚠ ${escapeHtml(threat.severity)} demo threat: ${escapeHtml(threat.description)}</span><br>`
      : "Threat status: No active threat<br>")
    + `${formatNumber(meter.latitude, 5)}, ${formatNumber(meter.longitude, 5)}`;
}

function refreshMapPopups() {
  for (const meter of state.nodes) {
    const marker = state.mapMarkers.get(meter.id);
    if (marker) marker.setPopupContent(meterPopupContent(meter));
  }
}

function setConnection(connected) {
  for (const selector of ["#sidebar-connection-dot", "#top-connection-dot"]) {
    const dot = $(selector);
    dot.classList.toggle("connected", connected);
    dot.classList.toggle("disconnected", !connected);
  }
  $("#sidebar-connection-label").textContent = connected ? "Connected" : "Reconnecting";
  $("#top-connection-label").textContent = connected ? "Live data connected" : "Live data disconnected";
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (body.detail) detail = body.detail;
    } catch {
      // Keep the HTTP status as the actionable error when there is no JSON body.
    }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("visible");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 3200);
}

function meterName(meterId) {
  return state.nodes.find((meter) => meter.id === meterId)?.name || meterId;
}

function renderNotifications() {
  const unreadCount = inAppNotifications.filter((notification) => notification.unread).length;
  const badge = $("#notification-count");
  badge.textContent = String(unreadCount);
  badge.hidden = unreadCount === 0;

  const list = $("#notification-list");
  list.innerHTML = inAppNotifications.length
    ? inAppNotifications.map((notification) => `
        <div class="notification-item ${notification.unread ? "" : "read"}">
          <strong>${escapeHtml(notification.title)}</strong>
          <p>${escapeHtml(notification.message)}</p>
          <small>${escapeHtml(notification.detail)} · ${escapeHtml(formatTime(notification.time))}</small>
        </div>`).join("")
    : `<div class="notification-empty">No meter issues</div>`;
}

function addActiveThreatNotification(threat, showAlert = true) {
  const existingIndex = inAppNotifications.findIndex((item) =>
    item.threatId === threat.id && item.status === "active"
  );
  if (existingIndex !== -1) return;

  const name = meterName(threat.meter_id);
  const title = `${name} (${threat.meter_id}) needs maintenance`;
  const message = `${threat.severity.toUpperCase()} issue: ${threat.description}`;
  inAppNotifications.unshift({
    threatId: threat.id,
    status: "active",
    unread: true,
    title,
    message,
    detail: threat.is_demo ? "Demo alert" : "Active meter alert",
    time: threat.created_at,
  });
  if (inAppNotifications.length > 20) inAppNotifications.pop();
  renderNotifications();
  if (showAlert) showToast(`${title} — ${threat.description}`);
}

function addResolvedThreatNotification(threat) {
  if (inAppNotifications.some((item) => item.threatId === threat.id && item.status === "resolved")) return;
  inAppNotifications.unshift({
    threatId: threat.id,
    status: "resolved",
    unread: true,
    title: `${meterName(threat.meter_id)} (${threat.meter_id}) issue resolved`,
    message: "The maintenance issue is now resolved.",
    detail: "Resolved alert",
    time: new Date().toISOString(),
  });
  if (inAppNotifications.length > 20) inAppNotifications.pop();
  renderNotifications();
  showToast(`Issue for meter ${threat.meter_id} was resolved.`);
}

function uniqueLatest(readings) {
  const sorted = [...readings].sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
  for (const reading of sorted) {
    const existing = state.readings.get(reading.node_id);
    if (!existing || new Date(reading.timestamp) >= new Date(existing.timestamp)) {
      state.readings.set(reading.node_id, reading);
    }
  }
}

function renderDashboard() {
  const readings = [...state.readings.values()];
  const consumers = readings.filter((reading) => reading.node_type === "consumer");
  const powerKw = consumers.reduce((sum, reading) => sum + Number(reading.real_power || 0), 0) / 1000;
  const avgVoltage = consumers.length
    ? consumers.reduce((sum, reading) => sum + Number(reading.voltage || 0), 0) / consumers.length
    : null;

  $("#consumer-count").textContent = consumers.length ? numberFormat.format(consumers.length) : "—";
  $("#feeder-count").textContent = `${state.feeders.length} monitored feeder${state.feeders.length === 1 ? "" : "s"}`;
  $("#power-value").textContent = consumers.length ? formatNumber(powerKw) : "—";
  $("#voltage-value").textContent = avgVoltage === null ? "—" : formatNumber(avgVoltage, 0);
  $("#chart-current-value").innerHTML = `${consumers.length ? formatNumber(powerKw) : "—"} <small>kW</small>`;
  $("#last-updated").textContent = readings.length ? formatTime(readings.reduce((latest, item) => new Date(item.timestamp) > new Date(latest) ? item.timestamp : latest, readings[0].timestamp)) : "Waiting for data";
  renderMeterReading();
  renderReadings();
  drawChart();
}

function renderReadings() {
  const selectedZone = $("#zone-filter").value;
  const readings = [...state.readings.values()]
    .filter((reading) => !selectedZone || reading.zone_id === selectedZone)
    .sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
  const tbody = $("#readings-body");
  if (!readings.length) {
    tbody.innerHTML = `<tr><td class="table-empty" colspan="9">${state.readings.size ? "No meter readings in this zone." : "Waiting for meter data…"}</td></tr>`;
  } else {
    tbody.innerHTML = readings.map((reading) => `
      <tr>
        <td>${escapeHtml(reading.node_id)}<span class="node-type">${reading.node_type === "consumer" ? "consumer" : "upstream"}</span></td>
        <td>${escapeHtml(reading.zone_id)}</td>
        <td><span class="phase-tag">Phase ${escapeHtml(reading.phase)}</span></td>
        <td>${formatNumber(reading.voltage, 0)} V</td>
        <td>${formatNumber(reading.phase_current)} A</td>
        <td>${formatNumber(Number(reading.real_power) / 1000, 2)} kW</td>
        <td>${reading.node_type === "consumer" ? formatCurrency(state.costs.get(reading.node_id)?.cost_inr) : "—"}</td>
        <td>${formatTime(reading.timestamp)}</td>
        <td>${reading.node_type === "consumer"
          ? `<button class="delete-meter-button" type="button" data-meter-id="${escapeHtml(reading.node_id)}" aria-label="Delete meter ${escapeHtml(reading.node_id)}">Delete</button>`
          : "—"}</td>
      </tr>`).join("");
  }
  $("#readings-count").textContent = readings.length ? `${readings.length} meter nodes` : "No readings received yet";
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function renderNetwork() {
  const poles = state.feeders.reduce((count, feeder) => count + feeder.poles.length, 0);
  const zones = state.feeders.flatMap((feeder) => feeder.zones);
  $("#network-zone-count").textContent = numberFormat.format(zones.length);
  $("#network-feeder-count").textContent = numberFormat.format(state.feeders.length);
  $("#network-pole-count").textContent = numberFormat.format(poles);
  $("#network-node-count").textContent = numberFormat.format(state.nodes.length);
  $("#feeders-list").innerHTML = state.feeders.length
    ? state.feeders.map((feeder) => `
      <div class="feeder-row">
        <span class="feeder-mark">⌁</span>
        <div class="feeder-details"><strong>${escapeHtml(feeder.name)}</strong><small>${escapeHtml(feeder.id)} · ${escapeHtml(feeder.voltage_level)}</small></div>
        <div class="feeder-meta">${feeder.poles.length} poles · ${feeder.zones.length} zones<span class="online-label">● Online</span></div>
      </div>`).join("")
    : `<div class="loading-row">No feeder data returned by the API.</div>`;
  const filter = $("#zone-filter");
  const currentValue = filter.value;
  filter.innerHTML = `<option value="">All zones</option>${zones.map((zone) => `<option value="${escapeHtml(zone.id)}">${escapeHtml(zone.id)}</option>`).join("")}`;
  if (zones.some((zone) => zone.id === currentValue)) filter.value = currentValue;
  renderMeterSelector();
}

function validCoordinates(latitude, longitude) {
  const lat = Number(latitude);
  const lon = Number(longitude);
  return Number.isFinite(lat) && Number.isFinite(lon)
    && lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

function renderMap() {
  const mapElement = $("#meter-map");
  const mapStatus = $("#map-status");
  if (!window.L) {
    mapStatus.textContent = "Map library unavailable";
    mapElement.innerHTML = `<div class="map-error">The map could not load. Check your internet connection and reload the dashboard.</div>`;
    return;
  }

  if (!state.map) {
    mapElement.innerHTML = "";
    state.map = L.map(mapElement).setView([23.1532009, 77.1503159], 13);
    state.poleLayer = L.layerGroup().addTo(state.map);
    state.meterLayer = L.layerGroup().addTo(state.map);
    L.control.layers(null, {
      Poles: state.poleLayer,
      Meters: state.meterLayer,
    }, { collapsed: false }).addTo(state.map);

    mapStatus.textContent = "Loading OpenStreetMap tiles";
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    })
      .on("load", () => { mapStatus.textContent = "OpenStreetMap loaded"; })
      .on("tileerror", () => { mapStatus.textContent = "Map tiles unavailable · check internet"; })
      .addTo(state.map);
  }

  const emptyMessage = mapElement.querySelector(".map-empty");
  if (emptyMessage) emptyMessage.remove();
  state.poleLayer.clearLayers();
  state.meterLayer.clearLayers();
  state.mapMarkers.clear();
  const mapLocations = [];

  for (const feeder of state.feeders) {
    for (const pole of feeder.poles) {
      if (!validCoordinates(pole.latitude, pole.longitude)) continue;
      const location = [Number(pole.latitude), Number(pole.longitude)];
      mapLocations.push(location);
      L.circleMarker(location, {
        radius: 6,
        color: "#31556f",
        fillColor: "#eaf2f8",
        fillOpacity: 1,
        weight: 2,
      })
        .bindPopup(`<strong>${escapeHtml(pole.name)}</strong><br>Pole ${escapeHtml(pole.id)}<br>Feeder ${escapeHtml(pole.feeder_id)}<br>${formatNumber(location[0], 5)}, ${formatNumber(location[1], 5)}`)
        .addTo(state.poleLayer);
    }
  }

  for (const meter of state.nodes) {
    if (meter.node_type !== "consumer" || !validCoordinates(meter.latitude, meter.longitude)) continue;
    const location = [Number(meter.latitude), Number(meter.longitude)];
    mapLocations.push(location);
    const hasThreat = Boolean(activeThreatForMeter(meter.id));
    const marker = L.circleMarker(location, {
      radius: 7,
      color: hasThreat ? "#a83232" : "#ffffff",
      fillColor: hasThreat ? "#d94c4c" : "#eb8749",
      fillOpacity: 1,
      weight: 2,
    })
      .bindPopup(meterPopupContent(meter))
      .addTo(state.meterLayer);
    marker.on("click", () => {
      $("#meter-selector").value = meter.id;
      renderMeterReading();
    });
    state.mapMarkers.set(meter.id, marker);
  }

  if (mapLocations.length) {
    state.map.fitBounds(L.latLngBounds(mapLocations).pad(0.15), { maxZoom: 16 });
  } else {
    mapStatus.textContent = "No valid coordinates";
    mapElement.insertAdjacentHTML("beforeend", `<div class="map-empty">No meter or pole coordinates are available.</div>`);
  }
  refreshMapPopups();
  window.setTimeout(() => state.map.invalidateSize(), 0);
}

function focusMapMarker(meterId) {
  const marker = state.mapMarkers.get(meterId);
  if (!state.map || !marker) return false;
  $("#meter-map-panel").scrollIntoView({ behavior: "smooth", block: "center" });
  state.map.setView(marker.getLatLng(), Math.max(state.map.getZoom(), 16), { animate: true });
  marker.openPopup();
  return true;
}

function renderMeterSelector() {
  const selector = $("#meter-selector");
  const currentValue = selector.value;
  const meters = state.nodes.filter((node) => node.node_type === "consumer");
  selector.innerHTML = meters.map((meter) => `<option value="${escapeHtml(meter.id)}">${escapeHtml(meter.name)} · ${escapeHtml(meter.id)}</option>`).join("");
  selector.disabled = meters.length === 0;
  if (meters.some((meter) => meter.id === currentValue)) {
    selector.value = currentValue;
  } else if (meters.length) {
    selector.value = meters[0].id;
  }
  renderMeterReading();
}

function renderMeterReading() {
  const meter = state.nodes.find((node) => node.id === $("#meter-selector").value);
  const deleteButton = $("#delete-selected-meter-button");
  if (deleteButton) deleteButton.disabled = !meter;
  const reading = meter ? state.readings.get(meter.id) : null;
  const cost = meter ? state.costs.get(meter.id) : null;
  const status = $("#meter-status");
  const statusDot = $("#meter-status-dot");
  const progress = $("#meter-gauge-progress");
  const needle = $("#meter-gauge-needle");
  const circumference = 298.45;

  if (!meter) {
    $("#meter-name").textContent = "No consumer meters available";
    $("#meter-id").textContent = "—";
    $("#meter-location").textContent = "—";
    $("#meter-cost").textContent = "—";
    status.textContent = "No meter selected";
    statusDot.classList.remove("online");
    $("#meter-power").innerHTML = "— <small>kW</small>";
    $("#meter-voltage").innerHTML = "— <small>V</small>";
    $("#meter-current").innerHTML = "— <small>A</small>";
    $("#meter-power-factor").textContent = "—";
    $("#meter-contact-email").value = "";
    $("#meter-contact-email").disabled = true;
    $("#save-meter-email").disabled = true;
    $("#meter-email-status").textContent = "Select a meter to manage its alert email.";
    $("#meter-threat-status").textContent = "No meter selected";
    $("#meter-threat-email-status").textContent = "Threat alerts are simulated.";
    $("#simulate-threat-button").disabled = true;
    $("#resolve-threat-button").hidden = true;
    progress.style.strokeDashoffset = String(circumference);
    needle.setAttribute("transform", "rotate(-90 120 120)");
    refreshMapPopups();
    return;
  }

  const contact = state.contacts.get(meter.id);
  const threat = activeThreatForMeter(meter.id);
  const emailInput = $("#meter-contact-email");
  if (document.activeElement !== emailInput) emailInput.value = contact?.email || "";
  emailInput.disabled = false;
  $("#save-meter-email").disabled = false;
  $("#meter-email-status").textContent = contact
    ? `Saved for ${meter.id}: ${contact.email}`
    : "No alert email saved for this meter.";
  $("#meter-threat-status").textContent = threat
    ? `${threat.severity.toUpperCase()} ${threat.is_demo ? "demo " : ""}threat · ${meter.id}`
    : "No active meter threat";
  $("#meter-threat-email-status").textContent = threatEmailMessage(threat);
  $("#simulate-threat-button").disabled = Boolean(threat);
  $("#resolve-threat-button").hidden = !threat?.is_demo;

  $("#meter-name").textContent = meter.name;
  $("#meter-id").textContent = meter.id;
  $("#meter-location").textContent = `${meter.zone_id} · ${meter.phase}`;
  $("#meter-cost").textContent = cost ? formatCurrency(cost.cost_inr) : "—";
  if (!reading) {
    status.textContent = "Waiting for first reading";
    statusDot.classList.remove("online");
    $("#meter-power").innerHTML = "— <small>kW</small>";
    $("#meter-voltage").innerHTML = "— <small>V</small>";
    $("#meter-current").innerHTML = "— <small>A</small>";
    $("#meter-power-factor").textContent = "—";
    progress.style.strokeDashoffset = String(circumference);
    needle.setAttribute("transform", "rotate(-90 120 120)");
    refreshMapPopups();
    return;
  }

  const powerKw = Math.max(0, Number(reading.real_power) / 1000);
  const gaugeFraction = Math.min(powerKw / 15, 1);
  status.textContent = `Live · ${formatTime(reading.timestamp)}`;
  statusDot.classList.add("online");
  $("#meter-power").innerHTML = `${formatNumber(powerKw, 2)} <small>kW</small>`;
  $("#meter-voltage").innerHTML = `${formatNumber(reading.voltage, 0)} <small>V</small>`;
  $("#meter-current").innerHTML = `${formatNumber(reading.phase_current)} <small>A</small>`;
  $("#meter-power-factor").textContent = formatNumber(reading.power_factor, 2);
  progress.style.strokeDashoffset = String(circumference * (1 - gaugeFraction));
  needle.setAttribute("transform", `rotate(${-90 + gaugeFraction * 180} 120 120)`);
  refreshMapPopups();
}

function searchMeter() {
  const query = $("#meter-search-input").value.trim().toLowerCase();
  if (!query) {
    showToast("Enter a meter number to search.");
    return;
  }

  const meters = state.nodes.filter((node) => node.node_type === "consumer");
  const meter = meters.find((node) => node.id.toLowerCase() === query)
    || meters.find((node) => node.id.toLowerCase().includes(query));
  if (!meter) {
    showToast(`No meter number matches "${query}".`);
    return;
  }

  $("#meter-selector").value = meter.id;
  renderMeterReading();
  $("#meter-search-input").value = meter.id;
  if (!focusMapMarker(meter.id)) {
    showToast(`Meter ${meter.id} has no valid map coordinates.`);
  }
}

function renderAddMeterOptions() {
  const zoneSelect = $("#new-meter-zone");
  const currentValue = zoneSelect.value;
  zoneSelect.innerHTML = state.zones.map((zone) => `<option value="${escapeHtml(zone.id)}">${escapeHtml(zone.name)} · ${escapeHtml(zone.id)}</option>`).join("");
  if (state.zones.some((zone) => zone.id === currentValue)) {
    zoneSelect.value = currentValue;
  }
  updateMeterPhases();
}

function updateMeterPhases() {
  const zoneId = $("#new-meter-zone").value;
  const phaseSelect = $("#new-meter-phase");
  const currentValue = phaseSelect.value;
  const phases = [...new Set(state.nodes
    .filter((node) => node.zone_id === zoneId && node.node_type === "upstream")
    .map((node) => node.phase))].sort();
  phaseSelect.innerHTML = phases.map((phase) => `<option value="${escapeHtml(phase)}">Phase ${escapeHtml(phase)}</option>`).join("");
  if (phases.includes(currentValue)) {
    phaseSelect.value = currentValue;
  }
  phaseSelect.disabled = phases.length === 0;
  $("#submit-add-meter").disabled = phases.length === 0;
}

function renderEvents() {
  const activeEvents = state.events.filter((event) => String(event.status).toLowerCase() === "active");
  const activeThreats = state.threats.filter((threat) => threat.status === "active");
  const openCount = activeEvents.length + activeThreats.length;
  const eventRows = [
    ...state.threats.map((threat) => `
      <div class="event-row">
        <span class="event-severity"></span>
        <div class="event-detail"><strong>Meter threat · ${escapeHtml(threat.meter_id)}</strong><small>${escapeHtml(threat.severity)} severity · ${threat.is_demo ? "Demo · " : ""}${formatTime(threat.created_at)} · ${escapeHtml(threatEmailMessage(threat))}</small></div>
        ${threat.is_demo && threat.status === "active" ? `<button class="resolve-threat-button" type="button" data-threat-id="${threat.id}">Resolve demo</button>` : `<span class="event-state">${escapeHtml(threat.status)}</span>`}
      </div>`),
    ...state.events.map((event) => `
      <div class="event-row">
        <span class="event-severity ${String(event.severity).toLowerCase() === "medium" ? "medium" : ""}"></span>
        <div class="event-detail"><strong>${escapeHtml(event.event_type.replaceAll("_", " "))} · ${escapeHtml(event.zone_id)}</strong><small>${escapeHtml(event.severity)} severity · ${formatTime(event.start_time)}</small></div>
        <span class="event-state">${escapeHtml(event.status)}</span>
      </div>`),
  ];
  $("#open-event-value").textContent = numberFormat.format(openCount);
  $("#event-count").textContent = String(openCount);
  $("#event-summary").textContent = openCount ? "Requires operator review" : "No open events";
  $("#event-dot").classList.toggle("green", openCount === 0);
  $("#events-badge").textContent = `${openCount} OPEN`;
  $("#events-list").innerHTML = eventRows.length
    ? eventRows.slice(0, 4).join("")
    : `<div class="empty-event"><span>✓</span>No recorded events in the register</div>`;
}

function drawChart() {
  const canvas = $("#demand-chart");
  const context = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(rect.width * ratio));
  canvas.height = Math.max(1, Math.round(rect.height * ratio));
  context.scale(ratio, ratio);
  const width = rect.width;
  const height = rect.height;
  const samples = state.samples;
  $("#chart-empty").classList.toggle("hidden", samples.length > 0);
  if (!samples.length || width <= 0 || height <= 0) return;

  const padding = { top: 12, right: 4, bottom: 9, left: 4 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;
  const maximum = Math.max(...samples, 1) * 1.18;
  context.font = "9px DM Sans";
  context.strokeStyle = "#eef0f4";
  context.lineWidth = 1;
  for (let row = 0; row < 4; row += 1) {
    const y = padding.top + plotHeight * row / 3;
    context.beginPath();
    context.moveTo(padding.left, y);
    context.lineTo(width - padding.right, y);
    context.stroke();
  }
  const points = samples.map((value, index) => ({
    x: padding.left + (samples.length === 1 ? plotWidth : plotWidth * index / (samples.length - 1)),
    y: padding.top + plotHeight * (1 - value / maximum),
  }));
  context.beginPath();
  context.moveTo(points[0].x, height - padding.bottom);
  points.forEach((point) => context.lineTo(point.x, point.y));
  context.lineTo(points[points.length - 1].x, height - padding.bottom);
  context.closePath();
  const fill = context.createLinearGradient(0, padding.top, 0, height);
  fill.addColorStop(0, "#f28a4530");
  fill.addColorStop(1, "#f28a4500");
  context.fillStyle = fill;
  context.fill();
  context.beginPath();
  points.forEach((point, index) => index ? context.lineTo(point.x, point.y) : context.moveTo(point.x, point.y));
  context.strokeStyle = "#ef8b4d";
  context.lineWidth = 2;
  context.lineJoin = "round";
  context.lineCap = "round";
  context.stroke();
  const last = points[points.length - 1];
  context.beginPath();
  context.arc(last.x, last.y, 3.5, 0, Math.PI * 2);
  context.fillStyle = "#ef8b4d";
  context.fill();
  context.beginPath();
  context.arc(last.x, last.y, 7, 0, Math.PI * 2);
  context.fillStyle = "#ef8b4d25";
  context.fill();
}

function addSample() {
  const consumers = [...state.readings.values()].filter((reading) => reading.node_type === "consumer");
  if (!consumers.length) return;
  const total = consumers.reduce((sum, reading) => sum + Number(reading.real_power || 0), 0) / 1000;
  state.samples.push(total);
  if (state.samples.length > 36) state.samples.shift();
  renderDashboard();
}

function connectWebSocket() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${window.location.host}/ws/live`);
  socket.addEventListener("open", () => setConnection(true));
  socket.addEventListener("message", (message) => {
    try {
      const payload = JSON.parse(message.data);
      if (payload.type === "readings" && Array.isArray(payload.data)) {
        uniqueLatest(payload.data);
        addSample();
        renderNetwork();
      } else if (payload.type === "threat_created") {
        refreshThreatState(payload.data);
        knownThreatIds.add(payload.data.id);
        addActiveThreatNotification(payload.data);
      } else if (payload.type === "threat_resolved") {
        refreshThreatState(payload.data);
        knownThreatIds.delete(payload.data.id);
        addResolvedThreatNotification(payload.data);
      }
    } catch (error) {
      console.error("Could not process live meter update:", error);
    }
  });
  socket.addEventListener("close", () => {
    setConnection(false);
    window.setTimeout(connectWebSocket, 2500);
  });
  socket.addEventListener("error", () => socket.close());
}

async function loadDashboard() {
  const [feeders, nodes, readings, events, costs, contacts, threats] = await Promise.all([
    api("/api/feeders"),
    api("/api/nodes"),
    api("/api/readings/latest?limit=500"),
    api("/api/events?limit=100"),
    api("/api/costs/month-to-date"),
    api("/api/meters/contacts"),
    api("/api/threats?limit=100"),
  ]);
  state.feeders = feeders;
  state.nodes = nodes;
  state.zones = feeders.flatMap((feeder) => feeder.zones);
  state.events = events;
  state.contacts = new Map(contacts.map((contact) => [contact.meter_id, contact]));
  state.threats = threats;
  const activeThreats = threats.filter((threat) => threat.status === "active");
  for (const threat of activeThreats) {
    if (!knownThreatIds.has(threat.id)) {
      knownThreatIds.add(threat.id);
      addActiveThreatNotification(threat);
    }
  }
  applyMeterCosts(costs);
  uniqueLatest(readings);
  renderAddMeterOptions();
  renderNetwork();
  renderMap();
  renderEvents();
  renderDashboard();
}

async function refreshMeterCosts() {
  const costs = await api("/api/costs/month-to-date");
  applyMeterCosts(costs);
  renderMeterReading();
  renderReadings();
}

function refreshThreatState(threat) {
  state.threats = [threat, ...state.threats.filter((item) => item.id !== threat.id)];
  renderMap();
  renderEvents();
  renderMeterReading();
}

function showThreatDialog(threat) {
  const dialog = $("#threat-dialog");
  const meterNameText = meterName(threat.meter_id);
  const separatorIndex = String(threat.description || "").indexOf(":");
  const scenarioTitle = separatorIndex >= 0
    ? String(threat.description).slice(0, separatorIndex)
    : "Electrical threat detected";
  const scenarioDescription = separatorIndex >= 0
    ? String(threat.description).slice(separatorIndex + 1).trim()
    : String(threat.description || "An unsafe electrical condition has been detected.");
  $("#threat-dialog-meter").textContent = `${meterNameText} · Meter ${threat.meter_id}`;
  $("#threat-dialog-title").textContent = scenarioTitle;
  $("#threat-dialog-description").textContent = scenarioDescription;
  $("#threat-dialog-severity").textContent = String(threat.severity || "high").toUpperCase();
  $("#threat-dialog-status").textContent = String(threat.status || "active").toUpperCase();
  if (!dialog.open) dialog.showModal();
}

function closeThreatDialog() {
  const dialog = $("#threat-dialog");
  if (dialog.open) dialog.close();
}

$("#close-threat-dialog").addEventListener("click", closeThreatDialog);
$("#acknowledge-threat-dialog").addEventListener("click", closeThreatDialog);

$("#notification-button").addEventListener("click", () => {
  const panel = $("#notification-panel");
  const button = $("#notification-button");
  const isOpen = !panel.hidden;
  panel.hidden = isOpen;
  button.setAttribute("aria-expanded", String(!isOpen));
});

$("#mark-notifications-read").addEventListener("click", () => {
  for (const notification of inAppNotifications) notification.unread = false;
  renderNotifications();
});

document.addEventListener("click", (event) => {
  if (!event.target.closest(".notification-center")) {
    $("#notification-panel").hidden = true;
    $("#notification-button").setAttribute("aria-expanded", "false");
  }
});

$("#meter-email-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const meterId = $("#meter-selector").value;
  if (!meterId) return;
  const saveButton = $("#save-meter-email");
  saveButton.disabled = true;
  try {
    const contact = await api(`/api/meters/${encodeURIComponent(meterId)}/contact`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("#meter-contact-email").value.trim() }),
    });
    state.contacts.set(contact.meter_id, contact);
    renderMeterReading();
    showToast(`Alert email saved for meter ${meterId}.`);
  } catch (error) {
    showToast(`Could not save alert email: ${error.message}`);
  } finally {
    saveButton.disabled = false;
  }
});

$("#simulate-threat-button").addEventListener("click", async () => {
  const meterId = $("#meter-selector").value;
  if (!meterId) return;
  const button = $("#simulate-threat-button");
  button.disabled = true;
  try {
    const threat = await api("/api/threats/demo/random", { method: "POST" });
    refreshThreatState(threat);
    knownThreatIds.add(threat.id);
    addActiveThreatNotification(threat);
    showThreatDialog(threat);
  } catch (error) {
    showToast(`Could not create demo threat: ${error.message}`);
    button.disabled = false;
  }
});

$("#resolve-threat-button").addEventListener("click", async () => {
  const meterId = $("#meter-selector").value;
  const threat = activeThreatForMeter(meterId);
  if (!threat?.is_demo) return;
  const button = $("#resolve-threat-button");
  button.disabled = true;
  try {
    const resolvedThreat = await api(`/api/threats/${threat.id}/resolve`, { method: "POST" });
    refreshThreatState(resolvedThreat);
    knownThreatIds.delete(resolvedThreat.id);
    addResolvedThreatNotification(resolvedThreat);
  } catch (error) {
    showToast(`Could not resolve demo threat: ${error.message}`);
  } finally {
    button.disabled = false;
  }
});

$("#events-list").addEventListener("click", async (event) => {
  const button = event.target.closest(".resolve-threat-button");
  if (!button) return;
  button.disabled = true;
  try {
    const threat = await api(`/api/threats/${button.dataset.threatId}/resolve`, { method: "POST" });
    refreshThreatState(threat);
    knownThreatIds.delete(threat.id);
    addResolvedThreatNotification(threat);
  } catch (error) {
    showToast(`Could not resolve demo threat: ${error.message}`);
    button.disabled = false;
  }
});

$("#zone-filter").addEventListener("change", renderReadings);
$("#meter-selector").addEventListener("change", renderMeterReading);
async function deleteMeter(meterId, triggerButton) {
  const meter = state.nodes.find((node) => node.id === meterId);
  if (!meter) return;
  if (!window.confirm(`Delete meter ${meter.name} (${meterId}) and all of its saved readings?`)) return;

  if (triggerButton) triggerButton.disabled = true;
  try {
    await api(`/api/meters/${encodeURIComponent(meterId)}`, { method: "DELETE" });
    state.nodes = state.nodes.filter((node) => node.id !== meterId);
    state.readings.delete(meterId);
    state.contacts.delete(meterId);
    state.costs.delete(meterId);
    state.threats = state.threats.filter((threat) => threat.meter_id !== meterId);
    renderMeterSelector();
    renderNetwork();
    renderMap();
    renderEvents();
    renderDashboard();
    await loadDashboard();
    showToast(`Meter ${meterId} was deleted.`);
  } catch (error) {
    showToast(`Could not delete meter: ${error.message}`);
  } finally {
    if (triggerButton) {
      triggerButton.disabled = !state.nodes.some((node) => node.id === meterId);
    }
  }
}

$("#delete-selected-meter-button").addEventListener("click", () => {
  const meterId = $("#meter-selector").value;
  if (meterId) deleteMeter(meterId, $("#delete-selected-meter-button"));
});

$("#readings-body").addEventListener("click", async (event) => {
  const button = event.target.closest(".delete-meter-button");
  if (!button) return;
  await deleteMeter(button.dataset.meterId, button);
});
$("#search-meter-button").addEventListener("click", searchMeter);
$("#meter-search-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    searchMeter();
  }
});
$("#new-meter-zone").addEventListener("change", updateMeterPhases);
$("#add-meter-button").addEventListener("click", () => {
  renderAddMeterOptions();
  if (!state.zones.length) {
    showToast("Load the network before adding a meter.");
    return;
  }
  $("#add-meter-dialog").showModal();
  $("#new-meter-name").focus();
});
$("#close-add-meter").addEventListener("click", () => $("#add-meter-dialog").close());
$("#cancel-add-meter").addEventListener("click", () => $("#add-meter-dialog").close());
$("#add-meter-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = $("#submit-add-meter");
  submitButton.disabled = true;
  try {
    const meter = await api("/api/nodes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: $("#new-meter-name").value.trim(),
        email: $("#new-meter-email").value.trim(),
        zone_id: $("#new-meter-zone").value,
        phase: $("#new-meter-phase").value,
      }),
    });
    state.nodes.push(meter);
    state.costs.set(meter.id, { node_id: meter.id, energy_kwh: 0, cost_inr: 0 });
    renderNetwork();
    renderMap();
    $("#meter-selector").value = meter.id;
    renderMeterReading();
    $("#add-meter-dialog").close();
    form.reset();
    renderAddMeterOptions();
    showToast(`${meter.name} saved to the database as ${meter.id}. Waiting for its first live reading.`);
  } catch (error) {
    showToast(`Could not add meter: ${error.message}`);
  } finally {
    updateMeterPhases();
  }
});
$("#refresh-button").addEventListener("click", async () => {
  try {
    await loadDashboard();
    showToast("Dashboard data refreshed");
  } catch (error) {
    showToast(`Could not refresh data: ${error.message}`);
  }
});
window.setInterval(() => {
  refreshMeterCosts().catch((error) => {
    console.error("Could not refresh month-to-date meter costs:", error);
    showToast(`Could not refresh meter costs: ${error.message}`);
  });
}, 60_000);
window.addEventListener("resize", drawChart);
$("#current-date").textContent = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" }).format(new Date());

loadDashboard().catch((error) => {
  console.error("Could not load GridGuard dashboard:", error);
  showToast(`Could not load dashboard: ${error.message}`);
  $("#feeders-list").innerHTML = `<div class="loading-row">Backend unavailable. Start the API server, then refresh.</div>`;
  $("#events-list").innerHTML = `<div class="loading-row">Event data is unavailable.</div>`;
});
connectWebSocket();
