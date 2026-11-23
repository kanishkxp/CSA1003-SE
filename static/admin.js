'use strict';
/* ============ ADMIN PAGES ============ */
const ADMIN_PAGES = {};
let navCountHook = () => {};

function alertRow(a, withActions = true) {
  const col = a.kind === 'overflow' ? COLORS.overflow : a.kind === 'fire' ? '#C8691F' : '#B7860B';
  return `<div class="it"><div class="dot" style="background:${col}"></div><div style="flex:1">
    <div class="t">${esc(a.message)}</div><div class="when">${badge(a.kind, a.kind)} ${ago(a.created_at)}${a.acknowledged_at ? ' · acknowledged' : ''}</div></div>
    ${withActions ? `<div class="row" style="flex-wrap:nowrap">${a.acknowledged_at ? '' : `<button class="btn sm" data-act="ack" data-id="${a.id}">Ack</button>`}<button class="btn sm" data-act="resolve" data-id="${a.id}">Resolve</button></div>` : ''}</div>`;
}
const alertHandlers = refresh => ({
  ack: async b => { await api(`/alerts/${b.dataset.id}/ack`, { method: 'POST' }); toast('Alert acknowledged'); refresh(); },
  resolve: async b => { await api(`/alerts/${b.dataset.id}/resolve`, { method: 'POST' }); toast('Alert resolved'); refresh(); },
});

/* ---------------- Dashboard ---------------- */
ADMIN_PAGES.dashboard = () => {
  let map, bins = {}, trucks = {}, fitted = false;
  return {
    title: 'Dashboard', meta: 'City-wide overview · live from the sensor network',
    mount(el) {
      el.innerHTML = `<div id="brief"></div><div class="kpis" id="kpis">${'<div class="skel"></div>'.repeat(6)}</div>
        <div class="grid2">
          <div class="panel"><div class="ph"><h3>Live map</h3>
            <div class="legend"><span><i style="background:${COLORS.empty}"></i>Empty</span><span><i style="background:${COLORS.half}"></i>Half</span><span><i style="background:${COLORS.full}"></i>Full</span><span><i style="background:${COLORS.overflow}"></i>Overflow</span><span><i style="background:none;border:2px solid ${COLORS.scheduled}"></i>Scheduled</span></div></div>
            <div class="map" id="map"></div></div>
          <div class="stack">
            <div class="panel"><div class="ph"><h3>Open alerts</h3><a class="sm" href="#/alerts">View all</a></div><div class="feed" id="alerts"></div></div>
            <div class="panel"><div class="ph"><h3>Predicted to overflow soon</h3><span class="hint">from fill-rate forecast</span></div><div id="due"></div></div>
          </div></div>
        <div class="panel"><div class="ph"><h3>Fill level ranking</h3><a class="sm" href="#/bins">All bins</a></div><div id="rank"></div></div>`;
      map = makeMap($('#map', el));
      on(el, alertHandlers(() => this.update()));
    },
    async update() {
      const s = await api('/state'), k = s.kpis;
      navCountHook('alerts', k.open_alerts);
      const soon = s.bins.filter(b => !b.scheduled && b.status !== 'overflow' && b.hours_to_full != null && b.hours_to_full <= 3).length;
      const hr = new Date().getHours(), hello = hr < 12 ? 'Good morning' : hr < 17 ? 'Good afternoon' : 'Good evening';
      $('#brief').innerHTML = k.overflow
        ? `<div class="brief warn"><div class="ic">${icon('alerts')}</div><div class="bt"><h3>${hello}. ${k.overflow} bin${k.overflow > 1 ? 's are' : ' is'} overflowing right now</h3><p>${soon ? `${soon} more ${soon > 1 ? 'are' : 'is'} forecast to fill within 3 hours. ` : ''}Plan a collection to clear ${k.overflow > 1 ? 'them' : 'it'} first.</p></div><a class="btn light" href="#/dispatch">Plan collection</a><a class="btn ghost" href="#/alerts">See alerts</a></div>`
        : soon ? `<div class="brief"><div class="ic">${icon('clock')}</div><div class="bt"><h3>${hello}. Nothing is overflowing</h3><p>${soon} bin${soon > 1 ? 's are' : ' is'} forecast to fill within 3 hours. Plan ahead to stay on top.</p></div><a class="btn light" href="#/dispatch">Plan collection</a></div>`
        : `<div class="brief ok"><div class="ic">${icon('check')}</div><div class="bt"><h3>${hello}. All clear</h3><p>Every bin is under control and no pickups are urgent.</p></div></div>`;
      $('#kpis').innerHTML = kpi('Bins monitored', k.total_bins, 'sensors reporting', '', 'bins', 'Bins sending readings') +
        kpi('Overflowing', k.overflow, 'bins ≥ threshold', k.overflow ? 'bad' : 'good', 'alerts', 'Bins at or above the overflow threshold') +
        kpi('Average fill', k.avg_fill + '%', 'city-wide', '', 'gauge', 'Mean fill level across all bins') +
        kpi('Vehicles on route', `${k.vehicles_on_route}<small> / ${k.vehicles_total}</small>`, 'GPS tracked', '', 'fleet', 'Trucks currently collecting') +
        kpi('Collected today', k.collections_today, 'confirmed by drivers', 'good', 'check', 'Bins emptied and confirmed today') +
        kpi('Open alerts', k.open_alerts, `${k.open_complaints} resident reports open`, k.open_alerts ? 'bad' : 'good', 'complaints', 'Alerts waiting for action');
      $('#alerts').innerHTML = s.alerts.length ? s.alerts.slice(0, 5).map(a => alertRow(a)).join('') : `<div class="empty-msg"><div class="eic">${icon('check')}</div>No open alerts. Nice work.</div>`;
      const due = s.bins.filter(b => !b.scheduled && b.status !== 'overflow' && b.hours_to_full != null).sort((a, b) => a.hours_to_full - b.hours_to_full).slice(0, 5);
      $('#due').innerHTML = due.length ? `<table><tbody>${due.map(b => `<tr><td><b>${esc(b.id)}</b><div class="dim sm">${esc(b.location)}</div></td><td>${pctText(b.fill)}</td><td class="m">+${b.rate_per_hour}%/h</td><td class="m">${hrsText(b.hours_to_full)}</td></tr>`).join('')}</tbody></table>` : `<div class="empty-msg"><div class="eic">${icon('leaf')}</div>No bin is about to fill up</div>`;
      $('#rank').innerHTML = `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:6px 26px">${[...s.bins].sort((a, b) => b.fill - a.fill).map(b =>
        `<div class="row" style="flex-wrap:nowrap;justify-content:space-between;padding:5px 0"><div style="min-width:0"><b class="mono sm">${esc(b.id)}</b> <span class="dim sm">${esc(b.location)}</span></div>${fillCell(b.fill, b.status)}</div>`).join('')}</div>`;
      if (!map) return;
      syncLayer(bins, map, s.bins, b => b.id, b => binMarker(b).bindPopup(''), (m, b) => {
        m.setStyle({ fillColor: COLORS[b.status], color: b.scheduled ? '#1F3A5F' : '#FFFFFF', weight: b.scheduled ? 3 : 2 }); m.setPopupContent(binPopup(b));
      });
      syncLayer(trucks, map, s.vehicles.filter(v => v.lat != null), v => v.id, v => L.marker([v.lat, v.lng], { icon: truckIcon(v.status), zIndexOffset: 1000 }).bindPopup(''), (m, v) => {
        m.setLatLng([v.lat, v.lng]); m.setIcon(truckIcon(v.status));
        m.setPopupContent(`<b>${esc(v.id)}</b> · ${esc(v.driver || 'no driver')}<br>${LABEL[v.status]}${v.job_id ? ` · ${v.stops_done}/${v.stops_total} stops` : ''}<br><span class="dim">ping ${ago(v.last_ping_at)}</span>`);
      });
      if (!fitted && s.bins.length) { map.fitBounds(s.bins.map(b => [b.lat, b.lng]), { padding: [30, 30] }); fitted = true; }
    },
    destroy() { map && map.remove(); },
  };
};

/* ---------------- Bins ---------------- */
function binForm(bin, afterSave) {
  const isNew = !bin;
  const b = bin || { location: '', zone: 'Central', lat: 13.05, lng: 80.25, capacity_l: 660, depth_cm: 100 };
  let pickMap, marker;
  openModal(`<h3>${isNew ? 'Register new bin' : 'Edit ' + esc(bin.id)}</h3>
    <form id="bf"><div class="form2">
      <div class="field"><label>Location name</label><input name="location" required maxlength="80" value="${esc(b.location)}"></div>
      <div class="field"><label>Zone</label><input name="zone" required maxlength="30" list="zones" value="${esc(b.zone)}"><datalist id="zones"><option>Central</option><option>North</option><option>East</option><option>South</option></datalist></div>
      <div class="field"><label>Capacity (litres)</label><input name="capacity_l" type="number" min="50" max="5000" value="${b.capacity_l}"></div>
      <div class="field"><label>Sensor height / bin depth (cm)</label><input name="depth_cm" type="number" min="20" max="400" step="1" value="${b.depth_cm}"></div>
      <div class="field"><label>Latitude</label><input name="lat" type="number" step="0.000001" required value="${b.lat}"></div>
      <div class="field"><label>Longitude</label><input name="lng" type="number" step="0.000001" required value="${b.lng}"></div>
    </div><p class="dim sm" style="margin-bottom:8px">Click the map to set the location.</p><div class="map short" id="pick"></div>
    <div class="err" id="bf-err"></div>
    <div class="actions"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">${isNew ? 'Register bin' : 'Save changes'}</button></div></form>`,
    {
      onMount: (m, close) => {
        $('[data-close]', m).onclick = close;
        setTimeout(() => {
          pickMap = makeMap($('#pick', m), [b.lat, b.lng], 14);
          if (!pickMap) return;
          marker = L.circleMarker([b.lat, b.lng], { radius: 9, color: '#1F3A5F', fillColor: '#1F3A5F', fillOpacity: .6 }).addTo(pickMap);
          pickMap.on('click', e => { marker.setLatLng(e.latlng); $('[name=lat]', m).value = e.latlng.lat.toFixed(6); $('[name=lng]', m).value = e.latlng.lng.toFixed(6); });
          pickMap.invalidateSize();
        }, 60);
        $('#bf', m).onsubmit = async e => {
          e.preventDefault();
          const f = Object.fromEntries(new FormData(e.target));
          try {
            if (isNew) await api('/bins', { method: 'POST', data: f }); else await api('/bins/' + bin.id, { method: 'PUT', data: f });
            toast(isNew ? 'Bin registered' : 'Bin updated'); close(); afterSave && afterSave();
          } catch (err) { $('#bf-err', m).textContent = err.message; }
        };
      },
    });
}
async function binDetail(id, afterChange) {
  const r = await api(`/bins/${id}/readings?hours=72`), b = r.bin;
  const pts = r.readings.map(x => ({ t: Date.parse(x.ts), v: x.fill }));
  openModal(`<div class="row sb"><div><h3 style="margin:0">${esc(b.id)} · ${esc(b.location)}</h3><div class="muted sm">${esc(b.zone)} zone · ${b.capacity_l} L</div></div>${badge(b.state)}</div>
    <div class="row" style="margin:16px 0;gap:26px">${gauge(b.fill, COLORS[b.status], 110)}
      <dl class="kv"><dt>Est. load</dt><dd>${b.load_kg} kg</dd><dt>Fill rate</dt><dd>${b.rate_per_hour == null ? '—' : (b.rate_per_hour > 0 ? '+' : '') + b.rate_per_hour + ' %/h'}</dd>
      <dt>Overflow in</dt><dd>${hrsText(b.hours_to_full)}</dd><dt>Temperature</dt><dd>${b.temp_c ?? '—'} °C</dd><dt>Sensor battery</dt><dd>${b.battery == null ? '—' : Math.round(b.battery) + '%'}</dd>
      <dt>Last reading</dt><dd>${ago(b.last_reading_at)}</dd><dt>Last collected</dt><dd>${b.last_collected_at ? ago(b.last_collected_at) : '—'}</dd></dl></div>
    <div class="chart"><div class="muted sm" style="margin-bottom:4px">Fill history, last 72 h (dashed green = collections)</div>${lineChart(pts, { threshold: 85, marks: r.collections.map(c => Date.parse(c.collected_at)) })}</div>
    <div class="actions"><button class="btn danger" data-del>Deactivate</button><button class="btn" data-edit>Edit</button><button class="btn primary" data-close>Close</button></div>`,
    {
      wide: true, onMount: (m, close) => {
        $('[data-close]', m).onclick = close;
        $('[data-edit]', m).onclick = () => { close(); binForm(b, afterChange); };
        $('[data-del]', m).onclick = async () => {
          close();
          if (await confirmBox(`Deactivate ${b.id}? It will stop appearing in monitoring and planning.`, 'Deactivate')) {
            try { await api('/bins/' + b.id, { method: 'DELETE' }); toast('Bin deactivated'); afterChange && afterChange(); } catch (e) { toast(e.message, true); }
          }
        };
      },
    });
}
ADMIN_PAGES.bins = () => {
  let all = [];
  const draw = () => {
    const q = $('#q').value.toLowerCase(), st = $('#st').value, zn = $('#zn').value, so = $('#so').value;
    let rows = all.filter(b => (!q || (b.id + b.location).toLowerCase().includes(q)) && (st === 'all' || b.state === st || b.status === st) && (zn === 'all' || b.zone === zn));
    rows.sort((a, b) => so === 'fill' ? b.fill - a.fill : so === 'soon' ? (a.hours_to_full ?? 1e9) - (b.hours_to_full ?? 1e9) : a.location.localeCompare(b.location));
    $('#tb').innerHTML = rows.map(b => `<tr class="click" data-act="open" data-id="${esc(b.id)}"><td><b class="mono">${esc(b.id)}</b></td><td>${esc(b.location)}<div class="dim sm">${esc(b.zone)}</div></td>
      <td>${fillCell(b.fill, b.status)}</td><td>${badge(b.state)}</td><td class="m">${b.hours_to_full == null ? '—' : hrsText(b.hours_to_full)}</td>
      <td class="m">${b.temp_c ?? '—'}°C</td><td class="m">${b.battery == null ? '—' : Math.round(b.battery) + '%'}</td><td class="m">${ago(b.last_reading_at)}</td></tr>`).join('');
    $('#none').classList.toggle('hidden', rows.length > 0);
  };
  return {
    title: 'Bin Monitoring', meta: 'Sensor readings, status and overflow forecast for every bin',
    mount(el) {
      el.innerHTML = `<div class="toolbar"><input id="q" placeholder="Search by bin ID or location…" aria-label="Search bins">
        <select id="st"><option value="all">All states</option><option value="overflow">Overflow</option><option value="full">Full</option><option value="half">Half</option><option value="empty">Empty</option><option value="scheduled">Scheduled</option></select>
        <select id="zn"><option value="all">All zones</option></select>
        <select id="so"><option value="fill">Highest fill first</option><option value="soon">Overflow soonest</option><option value="loc">Location A–Z</option></select>
        <button class="btn primary" data-act="add">+ Register bin</button></div>
        <div class="panel"><div class="tablewrap"><table><thead><tr><th>Bin</th><th>Location</th><th>Fill</th><th>State</th><th>Overflow in</th><th>Temp</th><th>Battery</th><th>Last reading</th></tr></thead><tbody id="tb"></tbody></table></div>
        <div class="empty-msg hidden" id="none">No bins match.</div></div>`;
      ['q', 'st', 'zn', 'so'].forEach(i => $('#' + i).addEventListener('input', draw));
      on(el, { open: b => binDetail(b.dataset.id, () => this.update()), add: () => binForm(null, () => this.update()) });
    },
    async update() {
      const s = await api('/state'); all = s.bins; navCountHook('alerts', s.kpis.open_alerts);
      const zn = $('#zn'), cur = zn.value;
      zn.innerHTML = '<option value="all">All zones</option>' + [...new Set(all.map(b => b.zone))].sort().map(z => `<option>${esc(z)}</option>`).join('');
      zn.value = cur || 'all'; draw();
    },
  };
};

/* ---------------- Alerts ---------------- */
ADMIN_PAGES.alerts = () => {
  let mode = 'open';
  return {
    title: 'Alerts', meta: 'Overflow, fire-risk, sensor and battery alerts',
    mount(el) {
      el.innerHTML = `<div class="toolbar"><div class="chips"><button class="chip on" data-act="m" data-m="open">Open</button><button class="chip" data-act="m" data-m="all">History</button></div></div>
        <div class="panel"><div class="feed" id="list"></div></div>`;
      on(el, { ...alertHandlers(() => this.update()), m: b => { mode = b.dataset.m; $$('.chip', el).forEach(c => c.classList.toggle('on', c === b)); this.update(); } });
    },
    async update() {
      const rows = await api('/alerts?status=' + mode);
      if (mode === 'open') navCountHook('alerts', rows.length);
      $('#list').innerHTML = rows.length ? rows.map(a => a.resolved_at
        ? `<div class="it"><div class="dot" style="background:#9AA3AB"></div><div><div class="t">${esc(a.message)}</div><div class="when">${badge(a.kind, a.kind)} ${dateTime(a.created_at)} → resolved ${dateTime(a.resolved_at)}</div></div></div>`
        : alertRow(a)).join('') : '<div class="empty-msg">Nothing here.</div>';
    },
  };
};

/* ---------------- Dispatch ---------------- */
ADMIN_PAGES.dispatch = () => {
  let map, group, preview = null, jobs = [], settings = null, fitted = false;
  const redraw = () => {
    if (!map) return;
    group.clearLayers();
    const bounds = [];
    if (preview) {
      preview.routes.forEach((rt, i) => { drawRoute(group, { depot: rt.depot, stops: rt.stops, dump: preview.dump, status: 'planned' }, ROUTE_COLORS[i % 6]); rt.stops.forEach(s => bounds.push([s.lat, s.lng])); });
    } else {
      jobs.filter(j => j.status === 'planned' || j.status === 'in_progress').forEach((j, i) => { drawRoute(group, j, ROUTE_COLORS[i % 6]); j.stops.forEach(s => bounds.push([s.lat, s.lng])); });
    }
    if (bounds.length && !fitted) { map.fitBounds(bounds, { padding: [30, 30] }); fitted = true; }
  };
  const previewHtml = () => {
    if (!preview) return '<div class="empty-msg">Press “Preview plan” to see which bins would be collected and in what order.</div>';
    const p = preview;
    if (!p.routes.length) return `<div class="note">No routes needed — no bin meets the criteria (or all vehicles are busy). ${p.meta.idle_vehicles} idle vehicle(s), ${p.meta.candidates} candidate bin(s).</div>`;
    return `<div class="grid2e" style="margin:0">${p.routes.map((r, i) => `<div class="routecard" style="border-left:4px solid ${ROUTE_COLORS[i % 6]}">
      <div class="row sb"><h4>${esc(r.vehicle_id)}</h4><span class="mono sm muted">${r.load_kg} kg load</span></div>
      <div class="row sm muted" style="margin-top:4px"><span>Route <b class="mono" style="color:var(--text)">${r.planned_km} km</b></span><span>vs fixed schedule <b class="mono" style="color:var(--text)">${r.baseline_km} km</b></span><span style="color:var(--brand)">saves ${r.saved_km} km</span></div>
      <ol>${r.stops.map((s, n) => `<li><span class="n">${n + 1}</span><span><b>${esc(s.bin_id)}</b> ${esc(s.location)} <span class="dim">— ${esc(s.reason)}</span></span></li>`).join('')}</ol></div>`).join('')}</div>
      ${p.unassigned.length ? `<div class="note warn" style="margin-top:12px">Not enough vehicle capacity for: ${p.unassigned.map(u => esc(u.bin_id)).join(', ')} — they stay in the queue for the next run.</div>` : ''}`;
  };
  const jobsHtml = () => {
    const rows = jobs.filter(j => j.status !== 'completed' || true).slice(0, 12);
    return rows.length ? `<div class="tablewrap"><table><thead><tr><th>Job</th><th>Vehicle</th><th>Status</th><th>Progress</th><th>Distance</th><th>Saved</th><th></th></tr></thead><tbody>${rows.map(j => {
      const done = j.stops.filter(s => s.status !== 'pending').length;
      const live = j.status === 'planned' || j.status === 'in_progress';
      return `<tr><td class="m">#${j.id}</td><td><b>${esc(j.vehicle_id)}</b><div class="dim sm">${esc(j.driver || '')}</div></td><td>${badge(j.status)}${j.delayed ? ' ' + badge('delayed', 'Delayed') : ''}</td>
        <td><div class="fillcell"><b>${done}/${j.stops.length}</b><div class="bar"><i style="width:${j.stops.length ? done / j.stops.length * 100 : 0}%;background:var(--brand)"></i></div></div></td>
        <td class="m">${j.planned_km} km</td><td class="m">${j.saved_km} km</td>
        <td>${live ? `<button class="btn sm danger" data-act="cancel" data-id="${j.id}">Cancel</button>` : ''}</td></tr>`;
    }).join('')}</tbody></table></div>` : '<div class="empty-msg">No jobs yet.</div>';
  };
  return {
    title: 'Dispatch & Routing', meta: 'Priority-based planning with capacity-aware route optimisation',
    mount(el) {
      el.innerHTML = `<div class="panel" style="margin-bottom:14px"><div class="ph"><h3>Plan collection</h3><span class="hint">Bins above the fill threshold, or forecast to overflow soon, or with an open resident complaint</span></div>
        <div class="row"><div class="field" style="margin:0"><label>Fill threshold %</label><input id="thr" type="number" min="1" max="100" style="width:110px"></div>
          <div class="field" style="margin:0"><label>Look-ahead (hours)</label><input id="hor" type="number" min="0" max="48" step="0.5" style="width:120px"></div>
          <div style="align-self:flex-end;display:flex;gap:10px"><button class="btn" data-act="preview">Preview plan</button><button class="btn primary" data-act="dispatch">Dispatch routes</button></div></div>
        <div id="prev" style="margin-top:16px"></div></div>
        <div class="grid2"><div class="panel"><div class="ph"><h3>Route map</h3><span class="hint" id="maphint"></span></div><div class="map tall" id="map"></div></div>
        <div class="panel"><div class="ph"><h3>Jobs</h3></div><div id="jobs"></div></div></div>`;
      map = makeMap($('#map', el)); if (map) group = L.layerGroup().addTo(map);
      on(el, {
        preview: async () => { preview = await runPlan(false); fitted = false; $('#prev').innerHTML = previewHtml(); redraw(); },
        dispatch: async () => {
          const r = await runPlan(true);
          preview = null; fitted = false; $('#prev').innerHTML = ''; await this.update();
          toast(r.created_job_ids.length ? `${r.created_job_ids.length} job(s) dispatched` : 'Nothing to dispatch');
        },
        cancel: async b => { if (await confirmBox('Cancel this job? Its bins return to the queue.', 'Cancel job')) { await api(`/jobs/${b.dataset.id}/cancel`, { method: 'POST' }); toast('Job cancelled'); fitted = false; this.update(); } },
      });
      const runPlan = async commit => {
        const r = await api('/dispatch/plan', { method: 'POST', data: { threshold: +$('#thr').value, horizon_hours: +$('#hor').value, commit } });
        return r;
      };
      $('#prev').innerHTML = previewHtml();
    },
    async update() {
      if (!settings) { settings = await api('/settings'); $('#thr').value = settings.plan_threshold_pct; $('#hor').value = settings.plan_predict_hours; }
      jobs = await api('/jobs');
      $('#jobs').innerHTML = jobsHtml();
      $('#maphint').textContent = preview ? 'showing plan preview (not dispatched yet)' : 'showing active jobs';
      redraw();
    },
    destroy() { map && map.remove(); },
  };
};

/* ---------------- Fleet ---------------- */
ADMIN_PAGES.fleet = () => {
  let map, trucks = {}, group, sel = null, vehicles = [], jobs = [], users = [], fitted = false;
  return {
    title: 'Vehicle Tracking', meta: 'Live GPS position, route adherence and driver assignment',
    mount(el) {
      el.innerHTML = `<div class="grid2"><div class="panel"><div class="ph"><h3>Live fleet map</h3><span class="hint">Click a vehicle to see its route and recent trail</span></div><div class="map tall" id="map"></div></div>
        <div class="stack" id="cards"></div></div>`;
      map = makeMap($('#map', el)); if (map) group = L.layerGroup().addTo(map);
      on(el, {
        pick: b => { sel = sel === b.dataset.id ? null : b.dataset.id; fitted = false; this.update(); },
        driver: () => { },
      });
      el.addEventListener('change', async e => {
        if (e.target.dataset.driver) {
          try { await api('/vehicles/' + e.target.dataset.driver, { method: 'PUT', data: { driver_id: +e.target.value } }); toast('Driver reassigned'); this.update(); } catch (err) { toast(err.message, true); }
        }
      });
    },
    async update() {
      [vehicles, jobs] = await Promise.all([api('/vehicles'), api('/jobs')]);
      if (!users.length) users = (await api('/users')).filter(u => u.role === 'driver' && u.active);
      if (!document.activeElement || !document.activeElement.closest('#cards')) $('#cards').innerHTML = vehicles.map((v, i) => {
        const j = jobs.find(j => j.id === v.job_id);
        return `<div class="panel" style="padding:14px;${sel === v.id ? 'border-color:var(--brand)' : ''}">
          <div class="row sb"><b style="cursor:pointer" data-act="pick" data-id="${v.id}">🚛 ${esc(v.id)} <span class="muted sm">${esc(v.zone)}</span></b><span>${badge(v.status)}${v.delayed ? ' ' + badge('delayed', 'Delayed') : ''}</span></div>
          <div class="row sm muted" style="margin:8px 0"><span>${v.speed_kmph ? Math.round(v.speed_kmph) + ' km/h' : 'stopped'}</span><span>ping ${ago(v.last_ping_at)}</span><span>cap ${v.capacity_kg} kg</span></div>
          ${v.job_id ? `<div class="fillcell"><b>${v.stops_done}/${v.stops_total}</b><div class="bar"><i style="width:${v.stops_total ? v.stops_done / v.stops_total * 100 : 0}%;background:var(--brand)"></i></div></div>` : ''}
          <div class="field" style="margin:10px 0 0"><label>Driver</label><select data-driver="${v.id}">${users.map(u => `<option value="${u.id}" ${u.id === v.driver_id ? 'selected' : ''}>${esc(u.name)}</option>`).join('')}</select></div></div>`;
      }).join('');
      if (!map) return;
      syncLayer(trucks, map, vehicles.filter(v => v.lat != null), v => v.id, v => L.marker([v.lat, v.lng], { icon: truckIcon(v.status), zIndexOffset: 1000 }).bindPopup('').on('click', () => { sel = v.id; this.update(); }), (m, v) => {
        m.setLatLng([v.lat, v.lng]); m.setIcon(truckIcon(v.status));
        m.setPopupContent(`<b>${esc(v.id)}</b> · ${esc(v.driver || '—')}<br>${LABEL[v.status]}<br><span class="dim">${v.lat.toFixed(5)}, ${v.lng.toFixed(5)}</span>`);
      });
      group.clearLayers();
      const targets = sel ? vehicles.filter(v => v.id === sel) : vehicles;
      const bounds = [];
      for (const [i, v] of targets.entries()) {
        const j = jobs.find(j => j.id === v.job_id);
        if (j) { drawRoute(group, j, ROUTE_COLORS[vehicles.indexOf(v) % 6]); j.stops.forEach(s => bounds.push([s.lat, s.lng])); }
        if (sel === v.id) {
          const trail = await api(`/vehicles/${v.id}/trail?minutes=120`);
          if (trail.length > 1) L.polyline(trail.map(p => [p.lat, p.lng]), { color: '#1F3A5F', weight: 2, opacity: .7 }).addTo(group);
        }
      }
      if (!fitted) { const pts = bounds.length ? bounds : vehicles.filter(v => v.lat).map(v => [v.lat, v.lng]); if (pts.length) { map.fitBounds(pts, { padding: [40, 40], maxZoom: 14 }); fitted = true; } }
    },
    destroy() { map && map.remove(); },
  };
};

/* ---------------- Complaints ---------------- */
const KIND = { missed: 'Missed collection', overflow: 'Overflowing bin', illegal_dump: 'Illegal dumping', damaged: 'Damaged bin', other: 'Other' };
ADMIN_PAGES.complaints = () => {
  let rows = [];
  return {
    title: 'Resident Reports', meta: 'Complaints raised by residents — open overflow/missed reports raise a bin’s dispatch priority',
    mount(el) {
      el.innerHTML = '<div class="panel"><div class="tablewrap"><table><thead><tr><th>#</th><th>Resident</th><th>Bin</th><th>Type</th><th>Note</th><th>Status</th><th>Raised</th><th></th></tr></thead><tbody id="tb"></tbody></table></div></div>';
      on(el, {
        edit: b => {
          const c = rows.find(r => r.id == b.dataset.id);
          openModal(`<h3>Report #${c.id}</h3><p class="muted sm" style="margin-bottom:12px">${esc(KIND[c.kind])} at ${esc(c.bin_id)} — ${esc(c.note || 'no note')}</p>
            <div class="field"><label>Status</label><select id="cs"><option value="open">Open</option><option value="in_progress">In progress</option><option value="resolved">Resolved</option></select></div>
            <div class="field"><label>Message to resident</label><textarea id="cn" maxlength="300">${esc(c.resolution_note || '')}</textarea></div>
            <div class="actions"><button class="btn" data-close>Cancel</button><button class="btn primary" data-save>Save</button></div>`, {
            onMount: (m, close) => {
              $('#cs', m).value = c.status; $('[data-close]', m).onclick = close;
              $('[data-save]', m).onclick = async () => {
                try { await api('/complaints/' + c.id, { method: 'PUT', data: { status: $('#cs', m).value, resolution_note: $('#cn', m).value } }); close(); toast('Report updated'); this.update(); } catch (e) { toast(e.message, true); }
              };
            },
          });
        },
      });
    },
    async update() {
      rows = await api('/complaints');
      $('#tb').innerHTML = rows.length ? rows.map(c => `<tr><td class="m">${c.id}</td><td>${esc(c.user_name)}</td><td><b class="mono">${esc(c.bin_id)}</b><div class="dim sm">${esc(c.location || '')}</div></td>
        <td>${esc(KIND[c.kind] || c.kind)}</td><td class="sm" style="max-width:260px">${esc(c.note || '—')}</td><td>${badge(c.status)}</td><td class="m">${ago(c.created_at)}</td>
        <td><button class="btn sm" data-act="edit" data-id="${c.id}">Update</button></td></tr>`).join('') : '<tr><td colspan="8" class="empty-msg">No reports yet.</td></tr>';
    },
  };
};

/* ---------------- Reports ---------------- */
ADMIN_PAGES.reports = () => {
  let days = 7;
  return {
    title: 'Reports & Analytics', meta: 'Computed from stored readings, jobs and alerts', poll: 15000,
    mount(el) {
      el.innerHTML = `<div class="toolbar no-print"><select id="days"><option value="7">Last 7 days</option><option value="14">Last 14 days</option><option value="30">Last 30 days</option></select>
        <div style="flex:1"></div><button class="btn" onclick="print()">Print / save as PDF</button>
        <a class="btn" href="/api/export/collections.csv">⇩ Collections CSV</a><a class="btn" href="/api/export/bins.csv">⇩ Bins CSV</a><a class="btn" href="/api/export/alerts.csv">⇩ Alerts CSV</a><a class="btn" href="/api/export/readings.csv">⇩ Readings CSV</a></div>
        <div class="kpis" id="k"></div><div class="charts"><div class="panel chart"><div class="ph"><h3>Collections per day</h3></div><div id="c1"></div></div>
        <div class="panel chart"><div class="ph"><h3>Bin status now</h3></div><div class="row" style="justify-content:center;gap:24px" id="c2"></div></div></div>
        <div class="charts"><div class="panel chart"><div class="ph"><h3>Distance: optimised vs fixed-schedule</h3><div class="legend"><span><i style="background:#1F3A5F"></i>Optimised</span><span><i style="background:#9AA3AB"></i>Fixed schedule</span></div></div><div id="c3"></div></div>
        <div class="panel"><div class="ph"><h3>Zones — average fill</h3></div><div id="c4"></div></div></div>
        <div class="grid2e"><div class="panel"><div class="ph"><h3>Most frequently overflowing bins</h3></div><div id="t1"></div></div><div class="panel"><div class="ph"><h3>Vehicle performance</h3></div><div id="t2"></div></div></div>`;
      $('#days').onchange = e => { days = +e.target.value; this.update(); };
    },
    async update() {
      const r = await api('/reports/summary?days=' + days), t = r.totals;
      $('#k').innerHTML = kpi('Collections', t.collections, `${t.jobs} jobs · ${t.load_kg} kg`) + kpi('Distance saved', t.saved_km + ' km', `${t.saved_pct}% vs fixed schedule`, 'good') +
        kpi('Fuel saved', t.fuel_saved_l + ' L', `≈ ₹${t.cost_saved.toLocaleString()}`) + kpi('CO₂ avoided', t.co2_saved_kg + ' kg', 'estimated') +
        kpi('Resident reports', r.complaints.open + ' open', r.complaints.avg_resolution_hours == null ? 'none resolved yet' : `avg fix ${r.complaints.avg_resolution_hours} h`);
      $('#c1').innerHTML = barChart(r.per_day.map(d => ({ label: d.date.slice(5), value: d.collections })));
      const sd = r.status_distribution;
      $('#c2').innerHTML = donut(['empty', 'half', 'full', 'overflow'].map(k => ({ label: LABEL[k], value: sd[k], color: COLORS[k] }))) +
        `<div class="legend" style="flex-direction:column;gap:8px">${['empty', 'half', 'full', 'overflow'].map(k => `<span><i style="background:${COLORS[k]}"></i>${LABEL[k]} · ${sd[k]}</span>`).join('')}</div>`;
      $('#c3').innerHTML = groupedBars(r.per_day.map(d => ({ label: d.date.slice(5), a: d.planned_km, b: d.baseline_km })));
      $('#c4').innerHTML = r.zones.map(z => `<div class="row sb" style="padding:7px 0"><span>${esc(z.zone)} <span class="dim sm">${z.bins} bins</span></span>${fillCell(z.avg_fill, z.avg_fill >= 85 ? 'overflow' : z.avg_fill >= 60 ? 'full' : z.avg_fill >= 25 ? 'half' : 'empty')}</div>`).join('');
      $('#t1').innerHTML = r.top_overflow.length ? `<table><tbody>${r.top_overflow.map(x => `<tr><td><b class="mono">${esc(x.bin_id)}</b> ${esc(x.location)}</td><td class="m">${x.c}× overflow</td></tr>`).join('')}</tbody></table>` : '<div class="empty-msg">No overflow events in this period.</div>';
      $('#t2').innerHTML = r.vehicles.length ? `<table><thead><tr><th>Vehicle</th><th>Jobs</th><th>Stops</th><th>Km</th><th>Load</th></tr></thead><tbody>${r.vehicles.map(v => `<tr><td><b>${esc(v.vehicle_id)}</b></td><td class="m">${v.jobs}</td><td class="m">${v.stops}</td><td class="m">${v.km.toFixed(1)}</td><td class="m">${Math.round(v.kg)} kg</td></tr>`).join('')}</tbody></table>` : '<div class="empty-msg">No completed jobs yet.</div>';
    },
  };
};

/* ---------------- Admin: users / settings / audit ---------------- */
ADMIN_PAGES.admin = () => {
  let tab = 'users', bins = [];
  const SET_FIELDS = [
    ['Status thresholds', [['empty_max_pct', 'Empty below (%)'], ['half_max_pct', 'Full from (%)'], ['overflow_pct', 'Overflow from (%)']]],
    ['Planning', [['plan_threshold_pct', 'Default plan threshold (%)'], ['plan_predict_hours', 'Default look-ahead (h)'], ['density_kg_per_l', 'Waste density (kg/L)'], ['avg_speed_kmph', 'Avg truck speed (km/h)'], ['minutes_per_stop', 'Minutes per stop']]],
    ['Sensor alerts', [['fire_temp_c', 'Fire-risk temperature (°C)'], ['low_battery_pct', 'Low battery (%)']]],
    ['Cost model', [['fuel_l_per_km', 'Fuel use (L/km)'], ['fuel_price', 'Fuel price (₹/L)'], ['co2_kg_per_l', 'CO₂ per litre (kg)']]],
  ];
  const render = async () => {
    const box = $('#tabbody');
    if (tab === 'users') {
      const users = await api('/users');
      box.innerHTML = `<div class="ph"><h3>Users</h3><button class="btn primary" data-act="newuser">+ Add user</button></div><div class="tablewrap"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th></th></tr></thead><tbody>${users.map(u => `<tr><td>${esc(u.name)}</td><td class="m">${esc(u.email)}</td><td>${badge(u.role === 'admin' ? 'completed' : u.role === 'driver' ? 'progress' : 'idle', u.role)}</td><td>${u.active ? badge('ok', 'Active') : badge('idle', 'Disabled')}</td>
        <td><button class="btn sm" data-act="toggle" data-id="${u.id}" data-active="${u.active ? 0 : 1}">${u.active ? 'Disable' : 'Enable'}</button></td></tr>`).join('')}</tbody></table></div>`;
    } else if (tab === 'settings') {
      const s = await api('/settings');
      box.innerHTML = `<form id="sf">${SET_FIELDS.map(([h, fs]) => `<h3 style="margin:6px 0 10px" class="sm muted">${h}</h3><div class="form2" style="grid-template-columns:repeat(auto-fill,minmax(210px,1fr))">${fs.map(([k, l]) => `<div class="field"><label>${l}</label><input name="${k}" type="number" step="any" value="${esc(s[k])}"></div>`).join('')}</div>`).join('')}
        <div class="err" id="serr"></div><button class="btn primary">Save settings</button></form>`;
      $('#sf').onsubmit = async e => {
        e.preventDefault();
        try { await api('/settings', { method: 'PUT', data: Object.fromEntries(new FormData(e.target)) }); toast('Settings saved'); } catch (err) { $('#serr').textContent = err.message; }
      };
    } else {
      const a = await api('/audit');
      box.innerHTML = `<div class="ph"><h3>Audit log</h3><span class="hint">last 150 actions</span></div><div class="tablewrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead><tbody>${a.map(r => `<tr><td class="m">${dateTime(r.created_at)}</td><td>${esc(r.actor || '—')}</td><td class="m">${esc(r.action)}</td><td class="sm muted">${esc(r.detail || '')}</td></tr>`).join('')}</tbody></table></div>`;
    }
  };
  return {
    title: 'Administration', meta: 'Users, system settings and audit trail', poll: 0,
    mount(el) {
      el.innerHTML = `<div class="tabs" style="max-width:420px"><button data-act="tab" data-t="users" class="on">Users</button><button data-act="tab" data-t="settings">Settings</button><button data-act="tab" data-t="audit">Audit log</button></div><div class="panel" id="tabbody"></div>`;
      on(el, {
        tab: b => { tab = b.dataset.t; $$('.tabs button', el).forEach(x => x.classList.toggle('on', x === b)); render(); },
        toggle: async b => { await api('/users/' + b.dataset.id, { method: 'PUT', data: { active: +b.dataset.active } }); render(); },
        newuser: async () => {
          bins = bins.length ? bins : await api('/public/bins');
          openModal(`<h3>Add user</h3><form id="uf"><div class="form2"><div class="field"><label>Name</label><input name="name" required></div><div class="field"><label>Email</label><input name="email" type="email" required></div>
            <div class="field"><label>Role</label><select name="role"><option value="driver">Driver</option><option value="admin">Administrator</option><option value="resident">Resident</option></select></div>
            <div class="field"><label>Temporary password</label><input name="password" type="text" required minlength="8"></div></div>
            <div class="field hidden" id="hb"><label>Home bin</label><select name="home_bin_id">${bins.map(b => `<option value="${esc(b.id)}">${esc(b.location)}</option>`).join('')}</select></div>
            <div class="err" id="uerr"></div><div class="actions"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Create</button></div></form>`, {
            onMount: (m, close) => {
              $('[data-close]', m).onclick = close;
              $('[name=role]', m).onchange = e => $('#hb', m).classList.toggle('hidden', e.target.value !== 'resident');
              $('#uf', m).onsubmit = async e => {
                e.preventDefault();
                try { await api('/users', { method: 'POST', data: Object.fromEntries(new FormData(e.target)) }); close(); toast('User created'); render(); } catch (err) { $('#uerr', m).textContent = err.message; }
              };
            },
          });
        },
      });
      render();
    },
    update() { },
  };
};
