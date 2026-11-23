'use strict';
/* ============ DRIVER + RESIDENT PAGES ============ */
const DRIVER_PAGES = {}, RESIDENT_PAGES = {};

/* ---------------- Driver: my route ---------------- */
DRIVER_PAGES.route = () => {
  let map, group, truck, data = null, watch = null, lastSent = 0, fitted = false, jobKey = '';
  const navUrl = s => `https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lng}&travelmode=driving`;
  const startGps = vid => {
    if (!navigator.geolocation) { toast('This device has no GPS', true); $('#gps').checked = false; return; }
    watch = navigator.geolocation.watchPosition(p => {
      if (Date.now() - lastSent < 5000) return;
      lastSent = Date.now();
      api(`/vehicles/${vid}/gps`, { method: 'POST', data: { lat: p.coords.latitude, lng: p.coords.longitude, speed: (p.coords.speed || 0) * 3.6 } }).catch(() => { });
    }, e => { toast('GPS error: ' + e.message, true); $('#gps').checked = false; }, { enableHighAccuracy: true, maximumAge: 4000 });
    toast('Sharing live location');
  };
  const stopGps = () => { if (watch != null) navigator.geolocation.clearWatch(watch); watch = null; };
  return {
    title: 'My Route', meta: 'Today’s assigned collection run',
    mount(el) {
      el.innerHTML = `<div id="head"></div><div class="grid2"><div class="panel"><div class="ph"><h3>Stops</h3></div><div id="stops"></div></div>
        <div class="panel"><div class="ph"><h3>Route map</h3></div><div class="map" id="map"></div></div></div><div class="panel" id="recent"></div>`;
      map = makeMap($('#map', el)); if (map) group = L.layerGroup().addTo(map);
      on(el, {
        start: async () => { await api(`/jobs/${data.job.id}/start`, { method: 'POST' }); toast('Route started — drive safe!'); this.update(); },
        collect: async b => { await api(`/jobs/${data.job.id}/stops/${b.dataset.id}/collect`, { method: 'POST' }); toast('Marked as collected'); this.update(); },
        skip: b => {
          openModal(`<h3>Skip this bin?</h3><div class="field"><label>Reason (required)</label><select id="why"><option>Vehicle or object blocking the bin</option><option>Bin not accessible</option><option>Bin already empty</option><option>Truck full</option><option>Safety concern</option></select></div>
            <div class="actions"><button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Skip bin</button></div>`, {
            onMount: (m, close) => {
              $('[data-close]', m).onclick = close;
              $('[data-ok]', m).onclick = async () => {
                try { await api(`/jobs/${data.job.id}/stops/${b.dataset.id}/skip`, { method: 'POST', data: { note: $('#why', m).value } }); close(); toast('Bin skipped'); this.update(); } catch (e) { toast(e.message, true); }
              };
            },
          });
        },
      });
      el.addEventListener('change', e => { if (e.target.id === 'gps') { e.target.checked ? startGps(data.vehicle.id) : stopGps(); } });
    },
    async update() {
      data = await api('/driver/job');
      const v = data.vehicle, j = data.job;
      if (!v) { $('#head').innerHTML = '<div class="note warn">No vehicle is assigned to your account. Ask an administrator to assign you one.</div>'; return; }
      const done = j ? j.stops.filter(s => s.status !== 'pending').length : 0;
      const gpsOn = watch != null;
      $('#head').innerHTML = `<div class="panel" style="margin-bottom:14px"><div class="row sb"><div><div class="muted sm">Vehicle</div><div style="font:700 24px var(--display)">${esc(v.id)} <span class="muted" style="font:400 14px var(--body)">· ${esc(v.zone)} zone</span></div></div>
        <label class="row sm muted" style="gap:10px"><span>Share my phone GPS</span><span class="switch"><input type="checkbox" id="gps" ${gpsOn ? 'checked' : ''}><span></span></span></label></div>
        ${j ? `<div class="stat" style="margin-top:14px"><div><div class="n">${done}/${j.stops.length}</div><div class="l">stops done</div></div><div><div class="n">${j.planned_km}</div><div class="l">km planned</div></div><div><div class="n">${j.load_kg}</div><div class="l">kg expected</div></div><div><div class="n">${j.expected_minutes}</div><div class="l">min estimated</div></div></div>
        <div class="row" style="margin-top:14px">${j.status === 'planned' ? '<button class="btn primary" data-act="start">▶ Start route</button>' : badge(j.status)}${j.delayed ? badge('delayed', 'Running late') : ''}</div>` : ''}</div>`;
      if (!j) {
        $('#stops').innerHTML = '<div class="empty-msg">No route assigned right now.<br>New runs appear here as soon as the dispatcher plans them.</div>';
        group && group.clearLayers();
      } else {
        const nextId = (j.stops.find(s => s.status === 'pending') || {}).id;
        $('#stops').innerHTML = j.stops.map(s => `<div class="stopcard ${s.id === nextId ? 'next' : ''} ${s.status !== 'pending' ? 'done' : ''}"><div class="no">${s.seq}</div>
          <div class="info"><b>${esc(s.bin_id)}</b> · ${esc(s.location)}<div class="dim sm">${s.status === 'pending' ? 'Fill now ' + pctText(s.fill_now) : badge(s.status) + ' ' + (s.collected_at ? clock(s.collected_at) : esc(s.note || ''))}</div></div>
          ${s.status === 'pending' ? `<div class="row"><a class="btn sm" href="${navUrl(s)}" target="_blank" rel="noopener">Navigate</a><button class="btn sm primary" data-act="collect" data-id="${s.id}">✓ Collected</button><button class="btn sm" data-act="skip" data-id="${s.id}">Skip</button></div>` : ''}</div>`).join('') +
          `<div class="stopcard done"><div class="no">⌂</div><div class="info"><b>${esc(j.dump.name)}</b><div class="dim sm">Final stop — unload</div></div></div>`;
        const key = j.id + ':' + j.stops.map(s => s.status).join();
        if (map && key !== jobKey) { group.clearLayers(); drawRoute(group, j, '#1F3A5F'); jobKey = key; if (!fitted) { map.fitBounds([j.depot, ...j.stops.map(s => [s.lat, s.lng])], { padding: [30, 30] }); fitted = true; } }
      }
      if (map && v.lat != null) {
        if (!truck) truck = L.marker([v.lat, v.lng], { icon: truckIcon(v.status), zIndexOffset: 1000 }).addTo(map);
        truck.setLatLng([v.lat, v.lng]); truck.setIcon(truckIcon(v.status));
      }
      $('#recent').innerHTML = `<div class="ph"><h3>Recent runs</h3></div>${data.recent.length ? `<table><tbody>${data.recent.map(r => `<tr><td class="m">#${r.id}</td><td>${dateTime(r.completed_at)}</td><td class="m">${r.planned_km} km</td><td class="m">${r.load_kg} kg</td></tr>`).join('')}</tbody></table>` : '<div class="empty-msg">No completed runs yet.</div>'}`;
    },
    destroy() { stopGps(); map && map.remove(); },
  };
};

/* ---------------- Resident: home ---------------- */
RESIDENT_PAGES.home = () => {
  let map, truck, home, data = null, kind = 'overflow', mapKey = '';
  const draw = () => {
    const b = data.bin, e = data.eta;
    $('#binpanel').innerHTML = b ? `<div class="ph"><h3>Your bin · ${esc(b.location)}</h3>${badge(b.state)}</div>
      <div class="row" style="gap:24px;flex-wrap:nowrap">${gauge(b.fill, COLORS[b.status], 112)}<dl class="kv"><dt>Bin ID</dt><dd>${esc(b.id)}</dd><dt>Last collected</dt><dd>${b.last_collected_at ? ago(b.last_collected_at) : '—'}</dd>
      <dt>Expected full</dt><dd>${b.hours_to_full == null ? 'not soon' : b.hours_to_full <= 0 ? 'now' : 'in ~' + hrsText(b.hours_to_full)}</dd><dt>Updated</dt><dd>${ago(b.last_reading_at)}</dd></dl></div>` : '<div class="empty-msg">Your bin is no longer active. Contact the municipality.</div>';
    $('#eta').innerHTML = e ? `<div class="ph"><h3>Collection truck</h3>${badge(e.job_status === 'in_progress' ? 'on_route' : 'planned', e.job_status === 'in_progress' ? 'En route' : 'Scheduled today')}</div>
      <div class="stat"><div><div class="n">${e.job_status === 'in_progress' ? e.eta_min : '—'}</div><div class="l">minutes away</div></div><div><div class="n">${e.job_status === 'in_progress' ? e.distance_km : '—'}</div><div class="l">km</div></div><div><div class="n">${e.stops_before}</div><div class="l">stops before you</div></div></div>
      <p class="dim sm" style="margin-top:10px">Vehicle ${esc(e.vehicle_id)} · ETA is an estimate from distance and stops remaining.</p><div class="map short" id="map" style="margin-top:12px"></div>`
      : `<div class="ph"><h3>Collection truck</h3>${badge('idle', 'Not scheduled')}</div><p class="muted">No truck is scheduled for your bin right now. ${b && b.hours_to_full != null && b.hours_to_full < 24 ? `Based on how quickly it’s filling, it is expected to need a pickup in about <b>${hrsText(b.hours_to_full)}</b>.` : 'Your bin has plenty of space.'}</p>`;
    if (e) {
      const key = e.job_id + ':' + b.id;
      if (key !== mapKey) { map && map.remove(); map = makeMap($('#map'), [b.lat, b.lng], 14); truck = null; mapKey = key; if (map) L.circleMarker([b.lat, b.lng], { radius: 10, color: '#1F3A5F', fillColor: '#1F3A5F', fillOpacity: .5 }).bindPopup('Your bin').addTo(map); }
      if (map) { if (!truck) truck = L.marker([e.vehicle.lat, e.vehicle.lng], { icon: truckIcon('on_route') }).addTo(map); truck.setLatLng([e.vehicle.lat, e.vehicle.lng]); map.fitBounds([[b.lat, b.lng], [e.vehicle.lat, e.vehicle.lng]], { padding: [40, 40], maxZoom: 15 }); }
    } else if (map) { map.remove(); map = null; mapKey = ''; }
    const unread = data.notifications.filter(n => !n.read).length;
    $('#notes').innerHTML = `<div class="ph"><h3>Notifications ${unread ? badge('open', unread + ' new') : ''}</h3>${unread ? '<button class="btn sm" data-act="read">Mark read</button>' : ''}</div>` +
      (data.notifications.length ? `<div class="feed">${data.notifications.slice(0, 6).map(n => `<div class="it ${n.read ? '' : 'unread'}"><div style="flex:1"><div class="t">${esc(n.message)}</div><div class="when">${ago(n.created_at)}</div></div></div>`).join('')}</div>` : '<div class="empty-msg">Nothing yet. You’ll be notified when a truck is scheduled for your bin.</div>');
    $('#mine').innerHTML = data.complaints.length ? `<table><tbody>${data.complaints.slice(0, 6).map(c => `<tr><td>${esc(KIND[c.kind] || c.kind)}<div class="dim sm">${esc(c.note || '')}${c.resolution_note ? ' — ' + esc(c.resolution_note) : ''}</div></td><td>${badge(c.status)}</td><td class="m">${ago(c.updated_at)}</td></tr>`).join('')}</tbody></table>` : '<div class="empty-msg">You haven’t reported anything.</div>';
    $('#near').innerHTML = data.nearby.length ? `<table><tbody>${data.nearby.map(n => `<tr><td>${esc(n.location)}</td><td>${fillCell(n.fill, n.status)}</td><td>${badge(n.state)}</td></tr>`).join('')}</tbody></table>` : '<div class="empty-msg">No other bins in your zone.</div>';
  };
  return {
    title: 'My Bin', meta: 'Live bin status and truck tracking for your street',
    mount(el) {
      el.innerHTML = `<div class="grid2e"><div class="panel" id="binpanel"></div><div class="panel" id="eta"></div></div>
        <div class="grid2e"><div class="panel"><div class="ph"><h3>Report a problem</h3></div>
          <div class="chips" id="kinds">${Object.entries(KIND).map(([k, l]) => `<button class="chip ${k === kind ? 'on' : ''}" data-act="kind" data-k="${k}">${l}</button>`).join('')}</div>
          <div class="field" style="margin-top:14px"><label>Details (optional)</label><textarea id="note" maxlength="500" placeholder="e.g. Bin is overflowing onto the footpath"></textarea></div>
          <button class="btn primary" data-act="send">Send report</button>
          <h3 class="sm muted" style="margin:20px 0 8px">My reports</h3><div id="mine"></div></div>
          <div class="stack"><div class="panel" id="notes"></div><div class="panel"><div class="ph"><h3>Other bins in your zone</h3></div><div id="near"></div></div></div></div>`;
      on(el, {
        kind: b => { kind = b.dataset.k; $$('#kinds .chip').forEach(c => c.classList.toggle('on', c === b)); },
        send: async () => { await api('/complaints', { method: 'POST', data: { kind, note: $('#note').value } }); $('#note').value = ''; toast('Report sent — the municipality has been notified'); this.update(); },
        read: async () => { await api('/notifications/read', { method: 'POST' }); this.update(); },
      });
    },
    async update() { data = await api('/resident/home'); draw(); },
    destroy() { map && map.remove(); },
  };
};
