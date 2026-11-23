'use strict';
/* ============ BOOT / AUTH / ROUTER ============ */
let me = null, current = null, timer = null;
const PAGE_SETS = {
  admin: { pages: ADMIN_PAGES, nav: [['dashboard', 'Dashboard', 'Overview'], ['bins', 'Bin Monitoring', 'Operations'], ['alerts', 'Alerts', 'Operations'], ['dispatch', 'Dispatch & Routes', 'Operations'], ['fleet', 'Vehicle Tracking', 'Operations'], ['complaints', 'Resident Reports', 'Operations'], ['reports', 'Reports', 'Insights'], ['admin', 'Administration', 'System']], first: 'dashboard' },
  driver: { pages: DRIVER_PAGES, nav: [['route', 'My Route']], first: 'route' },
  resident: { pages: RESIDENT_PAGES, nav: [['home', 'My Bin']], first: 'home' },
};

function showAuth(mode = 'login') {
  $('#root').innerHTML = `<div class="auth-wrap"><section class="auth-hero"><div class="logo"><i></i>WasteGrid</div>
    <div><h1>Clean cities run on good timing.</h1><p class="lead">See every bin, forecast which will fill next, and send trucks only where they are needed.</p>
    <ul class="perks"><li>${icon('gauge')}<span><b>Live fill levels</b> from every sensor</span></li><li>${icon('route')}<span><b>Shorter routes</b> planned automatically</span></li><li>${icon('complaints')}<span><b>Residents</b> can report problems in seconds</span></li></ul></div>
    <p class="fine">Smart Waste Collection Management System</p></section>
    <section class="auth-side"><div class="auth-card">
    <h1>${mode === 'login' ? 'Welcome back' : 'Create resident account'}</h1><p class="sub">${mode === 'login' ? 'Sign in to continue.' : 'Report problems and track your nearest bin.'}</p>
    <div class="tabs"><button class="${mode === 'login' ? 'on' : ''}" data-m="login">Sign in</button><button class="${mode === 'register' ? 'on' : ''}" data-m="register">Resident sign-up</button></div>
    <form id="af" novalidate>
      ${mode === 'register' ? '<div class="field"><label>Your name</label><input name="name" autocomplete="name" placeholder="e.g. Priya Sharma" required></div>' : ''}
      <div class="field"><label>Email</label><input name="email" type="email" autocomplete="username" placeholder="you@example.com" required></div>
      <div class="field"><label>Password</label><div class="pw"><input name="password" type="password" autocomplete="${mode === 'login' ? 'current-password' : 'new-password'}" required><button type="button" class="eye" id="eye">Show</button></div></div>
      ${mode === 'register' ? '<div class="field"><label>Your nearest bin / street</label><select name="home_bin_id" id="hb"></select></div><p class="dim sm" style="margin:-4px 0 10px">At least 8 characters, with a letter and a number.</p>' : ''}
      <div class="err" id="aerr" role="alert"></div>
      <button class="btn primary block">${mode === 'login' ? 'Sign in' : 'Create account'}</button></form>
    ${mode === 'login' ? `<div class="demo"><p>Try a demo account</p><div class="roles">
      <button class="role" data-fill="admin@wastegrid.city|Admin@123">${icon('dashboard')}<span><b>Administrator</b>Monitor, dispatch and report</span></button>
      <button class="role" data-fill="kumar@wastegrid.city|Driver@123">${icon('fleet')}<span><b>Driver</b>Follow today's route</span></button>
      <button class="role" data-fill="priya@example.com|Resident@123">${icon('home')}<span><b>Resident</b>Check your bin, report issues</span></button></div></div>` : ''}
  </div></section></div>`;
  const eye = $('#eye'); if (eye) eye.onclick = () => { const i = $('[name=password]'), sh = i.type === 'password'; i.type = sh ? 'text' : 'password'; eye.textContent = sh ? 'Hide' : 'Show'; };
  $$('.tabs button').forEach(b => b.onclick = () => showAuth(b.dataset.m));
  $$('[data-fill]').forEach(b => b.onclick = () => { const [e, p] = b.dataset.fill.split('|'); $('[name=email]').value = e; $('[name=password]').value = p; $('#af').requestSubmit(); });
  if (mode === 'register') fetch('/api/public/bins').then(r => r.json()).then(list => $('#hb').innerHTML = list.map(b => `<option value="${esc(b.id)}">${esc(b.location)} (${esc(b.zone)})</option>`).join(''));
  $('#af').onsubmit = async e => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target)), btn = $('button.primary', e.target);
    btn.disabled = true; $('#aerr').textContent = '';
    try {
      const r = await api(mode === 'login' ? '/auth/login' : '/auth/register', { method: 'POST', data: f });
      me = r.user; startApp();
    } catch (err) { $('#aerr').textContent = err.message; btn.disabled = false; }
  };
}

function startApp() {
  const set = PAGE_SETS[me.role], simple = me.role !== 'admin';
  $('#root').innerHTML = `<div class="shell ${simple ? 'simple' : ''}"><aside class="side"><div class="logo"><i></i><span>WasteGrid</span></div>
    <nav class="nav">${set.nav.map(([k, l, g], i) => `${g && g !== (set.nav[i - 1] || [])[2] ? `<h6>${g}</h6>` : ''}<a href="#/${k}" data-p="${k}">${icon(k === 'route' ? 'route' : k === 'home' ? 'home' : k)}<span>${l}</span><em class="count hidden" data-count="${k}"></em></a>`).join('')}</nav>
    <div class="side-foot"><div class="who"><div class="av">${esc(me.name.split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase())}</div><div><b>${esc(me.name)}</b><span>${esc(me.role)}</span></div></div><div class="fl"><button id="pw">Password</button><button id="out">Log out</button></div></div></aside>
    <main class="main"><div class="top"><div><h2 id="ttl"></h2><div class="meta" id="meta"></div></div><div class="row"><span class="date">${new Date().toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}</span>${simple ? `<span class="muted sm">${esc(me.name)}</span><button class="btn sm" id="out2">Log out</button>` : ''}<div class="live" id="live"><i></i><span>LIVE</span></div></div></div>
    <div class="content" id="content"></div></main></div>`;
  onConnection = ok => { const l = $('#live'); if (!l) return; l.classList.toggle('off', !ok); $('span', l).textContent = ok ? 'LIVE' : 'OFFLINE'; };
  navCountHook = (k, n) => { const c = $(`[data-count="${k}"]`); if (c) { c.textContent = n; c.classList.toggle('hidden', !n); } };
  const logout = async () => { try { await api('/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ } location.hash = ''; location.reload(); };
  $('#out').onclick = logout; const o2 = $('#out2'); if (o2) o2.onclick = logout;
  $('#pw').onclick = () => openModal(`<h3>Change password</h3><form id="pf"><div class="field"><label>Current password</label><input name="current" type="password" required autocomplete="current-password"></div>
    <div class="field"><label>New password</label><input name="new" type="password" required autocomplete="new-password"></div><div class="err" id="perr"></div>
    <div class="actions"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Update</button></div></form>`, {
    onMount: (m, close) => {
      $('[data-close]', m).onclick = close;
      $('#pf', m).onsubmit = async e => { e.preventDefault(); try { await api('/auth/password', { method: 'POST', data: Object.fromEntries(new FormData(e.target)) }); close(); toast('Password updated'); } catch (err) { $('#perr', m).textContent = err.message; } };
    },
  });
  document.addEventListener('keydown', e => { if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { const i = $('.toolbar input'); if (i) { e.preventDefault(); i.focus(); } } });
  window.onhashchange = route;
  route();
}

function route() {
  const set = PAGE_SETS[me.role];
  let name = (location.hash || '').replace(/^#\//, '');
  if (!set.pages[name]) { name = set.first; history.replaceState(null, '', '#/' + name); }
  clearInterval(timer);
  if (current && current.destroy) current.destroy();
  const content = $('#content'); content.innerHTML = '';
  current = set.pages[name]();
  $$('.nav a').forEach(a => a.classList.toggle('on', a.dataset.p === name));
  $('#ttl').textContent = current.title; $('#meta').textContent = current.meta || '';
  document.title = `${current.title} · WasteGrid`;
  current.mount(content);
  const run = async () => { try { await current.update(); } catch (e) { if (!/reach the server/.test(e.message)) toast(e.message, true); } };
  const page = current;
  run().then(() => { if (page === current && page.poll !== 0) timer = setInterval(() => { if (!document.hidden) run(); }, page.poll || 3000); });
}

(async function boot() {
  try { const r = await api('/auth/me'); me = r.user; } catch (e) { /* offline */ }
  me ? startApp() : showAuth();
})();
