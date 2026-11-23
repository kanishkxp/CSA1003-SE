'use strict';
/* ---------- tiny helpers ---------- */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const COLORS = { empty: '#2F6EA5', half: '#B7860B', full: '#C8691F', overflow: '#B83227', scheduled: '#2E7D4F' };
const ROUTE_COLORS = ['#1F3A5F', '#B7860B', '#2E7D4F', '#7B4A9E', '#C8691F', '#17808F'];
const LABEL = { empty: 'Empty', half: 'Half', full: 'Full', overflow: 'Overflow', scheduled: 'Scheduled', on_route: 'On route', assigned: 'Assigned', idle: 'Idle',
  in_progress: 'In progress', planned: 'Planned', completed: 'Completed', cancelled: 'Cancelled', pending: 'Pending', collected: 'Collected', skipped: 'Skipped',
  open: 'Open', resolved: 'Resolved' };

const ICONS = {
  dashboard: '<path d="M3 3h8v8H3zM13 3h8v5h-8zM13 11h8v10h-8zM3 14h8v7H3z"/>',
  bins: '<path d="M5 8h14l-1.2 12a2 2 0 0 1-2 1.8H8.2a2 2 0 0 1-2-1.8L5 8Z"/><path d="M9 8V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3M4 8h16"/>',
  alerts: '<path d="M12 3 2 20h20L12 3Z"/><path d="M12 10v4M12 17h.01"/>',
  dispatch: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.5 6H15a3 3 0 0 1 0 6H9a3 3 0 0 0 0 6h6.5"/>',
  fleet: '<path d="M3 16V9a1 1 0 0 1 1-1h9l4 4h3a1 1 0 0 1 1 1v3"/><path d="M3 16h17"/><circle cx="7" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
  complaints: '<path d="M4 5h16v11H9l-5 4V5Z"/>',
  reports: '<path d="M4 20V10M12 20V4M20 20v-7"/>',
  admin: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  route: '<path d="M4 19c4-1 3-7 8-7s4-6 8-7"/><circle cx="4" cy="19" r="1.5"/><circle cx="20" cy="5" r="1.5"/>',
  home: '<path d="M3 11 12 3l9 8M5 10v10h14V10"/>',
  gauge: '<path d="M4 16a8 8 0 1 1 16 0"/><path d="M12 16l4-5"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  leaf: '<path d="M5 19c0-8 5-14 15-14 0 10-6 15-14 15"/><path d="M5 19c3-4 6-6 9-8"/>',
};
const icon = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[n] || ''}</svg>`;
const TRUCK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 16V7h11v9M13 10h4l4 4v2h-8"/><circle cx="7" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/></svg>';

/* ---------- time + number formatting ---------- */
function ago(ts) {
  if (!ts) return '—';
  const s = Math.max(0, (Date.now() - Date.parse(ts)) / 1000);
  if (s < 45) return 'just now';
  if (s < 3600) return Math.round(s / 60) + ' min ago';
  if (s < 86400) return Math.round(s / 3600) + ' h ago';
  return Math.round(s / 86400) + ' d ago';
}
const clock = ts => ts ? new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';
const dateTime = ts => ts ? new Date(ts).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—';
const hrsText = h => h == null ? '—' : h <= 0 ? 'now' : h < 1 ? Math.round(h * 60) + ' min' : h.toFixed(1) + ' h';
const pctText = n => Math.round(n) + '%';

/* ---------- api ---------- */
let onConnection = () => {};
async function api(path, { method = 'GET', data } = {}) {
  let res;
  try {
    res = await fetch('/api' + path, {
      method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
  } catch (e) {
    onConnection(false);
    throw new Error('Cannot reach the server');
  }
  onConnection(true);
  let json = null;
  try { json = await res.json(); } catch (e) { /* non-json */ }
  if (res.status === 401 && !path.startsWith('/auth/')) { location.reload(); throw new Error('Session expired'); }
  if (!res.ok) throw new Error((json && json.error) || `Request failed (${res.status})`);
  return json;
}

/* ---------- toast + modal ---------- */
let toastT;
function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'show' + (bad ? ' bad' : '');
  clearTimeout(toastT); toastT = setTimeout(() => t.className = '', 3400);
}
function openModal(html, { wide = false, onMount } = {}) {
  const root = $('#modal-root');
  root.innerHTML = `<div class="overlay" role="dialog" aria-modal="true"><div class="modal ${wide ? 'wide' : ''}">${html}</div></div>`;
  const close = () => { root.innerHTML = ''; document.removeEventListener('keydown', onKey); };
  const onKey = e => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  $('.overlay', root).addEventListener('mousedown', e => { if (e.target.classList.contains('overlay')) close(); });
  if (onMount) onMount($('.modal', root), close);
  return close;
}
function confirmBox(message, okText = 'Confirm') {
  return new Promise(resolve => {
    const close = openModal(`<h3>Please confirm</h3><p class="muted">${esc(message)}</p>
      <div class="actions"><button class="btn" data-no>Cancel</button><button class="btn primary" data-ok>${esc(okText)}</button></div>`,
      { onMount: m => { $('[data-no]', m).onclick = () => { close(); resolve(false); }; $('[data-ok]', m).onclick = () => { close(); resolve(true); }; } });
  });
}
function on(el, handlers) {            // event delegation on data-act="name"
  el.addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b || !el.contains(b) || !handlers[b.dataset.act]) return;
    e.preventDefault();
    try { await handlers[b.dataset.act](b, e); } catch (err) { toast(err.message, true); }
  });
}

/* ---------- small ui builders ---------- */
const badge = (cls, text) => `<span class="badge ${esc(cls)}">${esc(text ?? LABEL[cls] ?? cls)}</span>`;
function fillCell(pct, status) {
  return `<div class="fillcell"><b>${pctText(pct)}</b><div class="bar"><i style="width:${Math.min(100, pct)}%;background:${COLORS[status]}"></i></div></div>`;
}
function gauge(pct, color, size = 120, stroke = 10) {
  const r = 50, c = 2 * Math.PI * r;
  return `<div class="gauge" style="width:${size}px;height:${size}px"><svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="${r}" fill="none" stroke="#E6E1D6" stroke-width="${stroke}"/>
    <circle cx="60" cy="60" r="${r}" fill="none" stroke="${color}" stroke-width="${stroke}" stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c - c * Math.min(100, pct) / 100}"/></svg>
    <div class="c"><div>${Math.round(pct)}%<small>fill</small></div></div></div>`;
}
const kpi = (label, value, sub = '', cls = '', ic = '', tip = '') => `<div class="kpi ${cls}" ${tip ? `title="${esc(tip)}"` : ''}>${ic ? `<div class="ic">${icon(ic)}</div>` : ''}<div class="l">${esc(label)}</div><div class="v">${value}</div><div class="d">${esc(sub)}</div></div>`;

/* ---------- charts (plain SVG) ---------- */
function niceMax(v) { if (v <= 0) return 1; const p = 10 ** Math.floor(Math.log10(v)); return Math.ceil(v / p) * p; }
function barChart(items, { w = 640, h = 220, color = '#1F3A5F', unit = '' } = {}) {
  const L = 34, B = 24, T = 10, max = niceMax(Math.max(...items.map(i => i.value), 1)), bw = (w - L) / items.length;
  let g = '';
  for (let i = 0; i <= 4; i++) {
    const y = T + (h - T - B) * (1 - i / 4);
    g += `<line x1="${L}" x2="${w}" y1="${y}" y2="${y}" stroke="#DDD8CC" stroke-width=".6"/><text x="${L - 5}" y="${y + 3}" text-anchor="end">${+(max * i / 4).toFixed(1)}</text>`;
  }
  items.forEach((it, i) => {
    const bh = (h - T - B) * it.value / max, x = L + i * bw + bw * .18;
    g += `<rect x="${x}" y="${h - B - bh}" width="${bw * .64}" height="${bh}" rx="3" fill="${it.color || color}"><title>${esc(it.label)}: ${it.value}${unit}</title></rect>
          <text x="${x + bw * .32}" y="${h - 8}" text-anchor="middle">${esc(it.label)}</text>`;
  });
  return `<svg viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
}
function groupedBars(items, { w = 640, h = 220, aColor = '#1F3A5F', bColor = '#9AA3AB' } = {}) {
  const L = 34, B = 24, T = 10, max = niceMax(Math.max(...items.flatMap(i => [i.a, i.b]), 1)), bw = (w - L) / items.length;
  let g = '';
  for (let i = 0; i <= 4; i++) {
    const y = T + (h - T - B) * (1 - i / 4);
    g += `<line x1="${L}" x2="${w}" y1="${y}" y2="${y}" stroke="#DDD8CC" stroke-width=".6"/><text x="${L - 5}" y="${y + 3}" text-anchor="end">${+(max * i / 4).toFixed(0)}</text>`;
  }
  items.forEach((it, i) => {
    const x = L + i * bw + bw * .1, half = bw * .38;
    [[it.b, bColor, 'fixed schedule'], [it.a, aColor, 'optimised']].forEach(([v, c, nm], k) => {
      const bh = (h - T - B) * v / max;
      g += `<rect x="${x + k * half}" y="${h - B - bh}" width="${half * .92}" height="${bh}" rx="2" fill="${c}"><title>${esc(it.label)} ${nm}: ${v.toFixed(1)} km</title></rect>`;
    });
    g += `<text x="${x + half}" y="${h - 8}" text-anchor="middle">${esc(it.label)}</text>`;
  });
  return `<svg viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
}
function donut(items, size = 170) {
  const total = items.reduce((a, i) => a + i.value, 0) || 1, r = 60, c = 2 * Math.PI * r;
  let off = 0, arcs = '';
  items.forEach(i => {
    const len = c * i.value / total;
    arcs += `<circle cx="80" cy="80" r="${r}" fill="none" stroke="${i.color}" stroke-width="22" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-off}" transform="rotate(-90 80 80)"><title>${esc(i.label)}: ${i.value}</title></circle>`;
    off += len;
  });
  return `<svg viewBox="0 0 160 160" style="width:${size}px;height:${size}px">${arcs}<text x="80" y="82" text-anchor="middle" style="fill:#1F2933;font:700 24px 'Space Grotesk',sans-serif">${total}</text><text x="80" y="98" text-anchor="middle" style="fill:#5B6670;font:10px sans-serif">BINS</text></svg>`;
}
function lineChart(points, { w = 700, h = 200, threshold, marks = [] } = {}) {
  if (points.length < 2) return '<div class="empty-msg">Not enough readings yet</div>';
  const L = 34, B = 22, T = 8, t0 = points[0].t, t1 = points[points.length - 1].t, span = Math.max(1, t1 - t0);
  const X = t => L + (w - L - 6) * (t - t0) / span, Y = v => T + (h - T - B) * (1 - v / 100);
  let g = '';
  [0, 25, 50, 75, 100].forEach(v => g += `<line x1="${L}" x2="${w}" y1="${Y(v)}" y2="${Y(v)}" stroke="#DDD8CC" stroke-width=".6"/><text x="${L - 5}" y="${Y(v) + 3}" text-anchor="end">${v}</text>`);
  if (threshold) g += `<line x1="${L}" x2="${w}" y1="${Y(threshold)}" y2="${Y(threshold)}" stroke="#B83227" stroke-dasharray="4 4" stroke-width="1"/><text x="${w - 4}" y="${Y(threshold) - 4}" text-anchor="end" style="fill:#B83227">overflow ${threshold}%</text>`;
  marks.forEach(t => { if (t >= t0 && t <= t1) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${h - B}" stroke="#1F3A5F" stroke-dasharray="2 4" stroke-width="1" opacity=".7"/>`; });
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join('');
  g += `<path d="${d}L${X(t1)},${Y(0)}L${X(t0)},${Y(0)}Z" fill="#1F3A5F" opacity=".10"/><path d="${d}" fill="none" stroke="#1F3A5F" stroke-width="2"/>`;
  const fmt = t => new Date(t).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
  g += `<text x="${L}" y="${h - 6}">${fmt(t0)}</text><text x="${w - 4}" y="${h - 6}" text-anchor="end">${fmt(t1)}</text>`;
  return `<svg viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
}

/* ---------- maps ---------- */
function makeMap(el, center = [13.05, 80.25], zoom = 12) {
  if (typeof L === 'undefined') { el.innerHTML = '<div class="empty-msg">Map library could not load (check internet connection).</div>'; return null; }
  const map = L.map(el, { zoomControl: true, attributionControl: true }).setView(center, zoom);
  L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
    maxZoom: 19, subdomains: 'abcd', attribution: '&copy; OpenStreetMap contributors &copy; CARTO',
  }).addTo(map);
  return map;
}
const truckIcon = status => L.divIcon({ className: '', html: `<div class="truck ${status}">${TRUCK_SVG}</div>`, iconSize: [30, 30], iconAnchor: [15, 15] });
const stopIcon = (n, color = '#1F3A5F') => L.divIcon({ className: '', html: `<div class="stopnum" style="border-color:${color}">${n}</div>`, iconSize: [22, 22], iconAnchor: [11, 11] });
const dumpIcon = () => L.divIcon({ className: '', html: '<div class="stopnum" style="border-color:#7B4A9E;color:#7B4A9E">⌂</div>', iconSize: [22, 22], iconAnchor: [11, 11] });
function binMarker(b) {
  return L.circleMarker([b.lat, b.lng], { radius: 9, weight: b.scheduled ? 3 : 2, color: b.scheduled ? '#1F3A5F' : '#FFFFFF', fillColor: COLORS[b.status], fillOpacity: .95 });
}
function binPopup(b) {
  return `<b>${esc(b.id)}</b> · ${esc(b.location)}<br>Fill <b>${pctText(b.fill)}</b> (${LABEL[b.status]})${b.scheduled ? ` · scheduled for ${esc(b.scheduled_vehicle)}` : ''}<br>
    Forecast: ${b.hours_to_full == null ? 'stable' : 'overflow in ' + hrsText(b.hours_to_full)}<br><span class="dim">updated ${ago(b.last_reading_at)}</span>`;
}
function syncLayer(store, map, items, key, make, update) {
  const seen = new Set();
  for (const it of items) {
    const k = key(it); seen.add(k);
    let m = store[k];
    if (!m) { m = store[k] = make(it); m.addTo(map); }
    update(m, it);
  }
  for (const k of Object.keys(store)) if (!seen.has(k)) { map.removeLayer(store[k]); delete store[k]; }
}
function drawRoute(group, job, color) {   // job: {depot, stops:[{lat,lng,bin_id,...}], dump}
  const pts = [job.depot, ...job.stops.map(s => [s.lat, s.lng]), [job.dump.lat, job.dump.lng]];
  L.polyline(pts, { color, weight: 4, opacity: .85, dashArray: job.status === 'planned' ? '8 8' : null }).addTo(group);
  job.stops.forEach((s, i) => L.marker([s.lat, s.lng], { icon: stopIcon(i + 1, s.status === 'collected' ? '#8A939B' : color), zIndexOffset: 500 })
    .bindPopup(`<b>Stop ${i + 1}</b> · ${esc(s.bin_id)}<br>${esc(s.location || '')}<br>${esc(LABEL[s.status] || s.reason || '')}`).addTo(group));
  L.marker([job.dump.lat, job.dump.lng], { icon: dumpIcon() }).bindPopup(esc(job.dump.name || 'Transfer station')).addTo(group);
}
