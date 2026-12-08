/* Plan2Walk frontend: F1 chat, F2 vision import, F3 report, F4 SVG editor, F5 launch. */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const svg = $('plan');
  const NS = 'http://www.w3.org/2000/svg';

  const state = {
    plan: null,
    report: null,
    selected: null,       // {kind:'room'|'opening', id:number}
    adding: null,         // 'door' | 'window'
    view: null,           // {x,y,w,h} in metres
    viewPlanId: null,
    drag: null,
    pan: null,
    lastPrompt: '',
    seed: 0,
    busy: false,
    visionReady: null,
  };

  const ROOM_FILL = {
    living_room: '#E0ECDC',
    kitchen: '#F3E8D2',
    bedroom: '#DFE9EE',
    bathroom: '#DCECE8',
    hall: '#E9E5DC',
    other: '#EAE6E1',
  };
  const ROOM_TYPES = ['living_room', 'kitchen', 'bedroom', 'bathroom', 'hall', 'other'];
  const CANVAS_BG = '#EBE8DF';
  const INK = '#262B26';
  const INK_MUTED = '#5F665E';
  const WALL_INK = '#3A413A';
  const ACCENT = '#3F7D6B';

  // ------------------------------------------------------------------ utils
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));

  let toastTimer = null;
  function toast(message, isError = false) {
    const el = $('toast');
    el.textContent = message;
    el.classList.toggle('error', isError);
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), isError ? 5200 : 2600);
  }

  function addMessage(role, text) {
    const box = $('messages');
    const turn = document.createElement('div');
    turn.className = `msg ${role}`;
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    turn.appendChild(bubble);
    box.appendChild(turn);
    syncChatEmpty();
    box.scrollTop = box.scrollHeight;
    return bubble;
  }

  /** Show example prompts only while the thread is still empty. */
  function syncChatEmpty() {
    const empty = $('chatEmpty');
    if (!empty) return;
    const hasUser = !!document.querySelector('#messages .msg.user');
    empty.hidden = hasUser;
  }

  /** Status chip + small stat chips under an assistant reply. */
  function addReplyMeta(bubble, plan, report) {
    if (!bubble || !bubble.parentElement) return;
    const meta = document.createElement('div');
    meta.className = 'msg-meta';
    const r = report || (plan && plan.validation) || {};
    const errors = (r.errors || []).length;
    const repairs = (r.repairs || []).length;

    let status, cls;
    if (errors) { status = `${errors} check${errors === 1 ? '' : 's'} need attention`; cls = 'err'; }
    else if (repairs) { status = `Repaired ${repairs} issue${repairs === 1 ? '' : 's'}`; cls = 'warn'; }
    else { status = '✓ All checks passed'; cls = 'ok'; }
    meta.appendChild(chip(status, cls));

    const m = (r.metrics) || {};
    if (m.area_m2) meta.appendChild(chip(`${m.area_m2} m²`));
    if (m.rooms) meta.appendChild(chip(`${m.rooms} room${m.rooms === 1 ? '' : 's'}`));
    bubble.parentElement.appendChild(meta);
    const box = $('messages');
    box.scrollTop = box.scrollHeight;
  }

  function chip(text, cls) {
    const el = document.createElement('span');
    el.className = cls ? `chip ${cls}` : 'chip';
    el.textContent = text;
    return el;
  }

   // Allow override via window variable, otherwise use relative paths for local, or the new Cloudflare URL for prod
  const API_BASE = (
    window.PLAN2WALK_API_BASE ??
    (["localhost", "127.0.0.1"].includes(location.hostname)
      ? ""
      : "https://von-recorder-previously-lauren.trycloudflare.com")
  ).replace(/\/$/, "");

  async function api(method, path, body) {
    const opts = { method, headers: {} };
    if (body instanceof FormData) {
      opts.body = body;
    } else if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(API_BASE + path, opts);
    let data = null;
    try { data = await res.json(); } catch { /* empty body */ }
    if (!res.ok) {
      const detail = data && data.detail;
      throw new Error(typeof detail === 'string' ? detail : (detail ? JSON.stringify(detail) : `${res.status} ${res.statusText}`));
    }
    return data;
  }

  // --------------------------------------------------------------- plan maths
  const scale = () => (state.plan && state.plan.units === 'm')
    ? 1
    : ((state.plan && state.plan.plan_width_m) || 15) / ((state.plan && state.plan.grid) || 1000);

  function wallGeom(w) {
    const S = scale();
    const a = state.plan.vertices[w.a];
    const b = state.plan.vertices[w.b];
    const ax = a[0] * S, ay = a[1] * S;
    const bx = b[0] * S, by = b[1] * S;
    const len = Math.hypot(bx - ax, by - ay) || 1e-6;
    const dx = (bx - ax) / len, dy = (by - ay) / len;
    return { ax, ay, bx, by, len, dx, dy, nx: -dy, ny: dx };
  }

  function wallThickness(w) {
    const S = scale();
    const raw = (w.thickness || state.plan.wall_thickness || 6) * S;
    return clamp(raw, 0.06, 0.4);
  }

  function pointAt(g, offsetM) {
    return { x: g.ax + g.dx * offsetM, y: g.ay + g.dy * offsetM };
  }

  function polygonAreaM2(poly) {
    const S = scale();
    let area = 0;
    for (let i = 0; i < poly.length; i++) {
      const [x0, y0] = poly[i];
      const [x1, y1] = poly[(i + 1) % poly.length];
      area += x0 * y1 - x1 * y0;
    }
    return Math.abs(area / 2) * S * S;
  }

  function roomBounds(room) {
    const S = scale();
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of room.polygon || []) {
      x0 = Math.min(x0, x * S); y0 = Math.min(y0, y * S);
      x1 = Math.max(x1, x * S); y1 = Math.max(y1, y * S);
    }
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
  }

  function planBounds() {
    const S = scale();
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of state.plan.vertices || []) {
      x0 = Math.min(x0, x * S); y0 = Math.min(y0, y * S);
      x1 = Math.max(x1, x * S); y1 = Math.max(y1, y * S);
    }
    if (!Number.isFinite(x0)) return { x0: 0, y0: 0, x1: 12, y1: 10 };
    return { x0, y0, x1, y1 };
  }

  function fitView() {
    if (!state.plan) { state.view = null; return; }
    const b = planBounds();
    const pad = Math.max(0.6, Math.max(b.x1 - b.x0, b.y1 - b.y0) * 0.06);
    let x = b.x0 - pad, y = b.y0 - pad;
    let w = (b.x1 - b.x0) + pad * 2, h = (b.y1 - b.y0) + pad * 2;
    const rect = svg.getBoundingClientRect();
    const aspect = (rect.width || 800) / (rect.height || 520);
    if (w / h > aspect) h = w / aspect; else w = h * aspect;
    state.view = { x: x + ((b.x1 - b.x0) + pad * 2 - w) / 2, y: y + ((b.y1 - b.y0) + pad * 2 - h) / 2, w, h };
  }

  function setViewBox() {
    if (!state.view) return;
    const v = state.view;
    svg.setAttribute('viewBox', `${v.x} ${v.y} ${v.w} ${v.h}`);
  }

  function screenToPlan(event) {
    const pt = svg.createSVGPoint();
    pt.x = event.clientX; pt.y = event.clientY;
    const m = svg.getScreenCTM();
    if (!m) return { x: 0, y: 0 };
    const p = pt.matrixTransform(m.inverse());
    return { x: p.x, y: p.y };
  }

  // ------------------------------------------------------------------- render
  function el(name, attrs, parent) {
    const node = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v !== null && v !== undefined) node.setAttribute(k, v);
    }
    if (parent) parent.appendChild(node);
    return node;
  }

  function renderAll() {
    renderHeader();
    renderSvg();
    renderInspector();
    renderReport();
    renderButtons();
  }

  function renderHeader() {
    const title = $('planTitle');
    const sub = $('planSub');
    const stats = $('statsLine');
    const p = state.plan;
    if (!p) {
      title.textContent = 'No plan loaded';
      sub.textContent = 'Generate or upload a plan to begin';
      if (stats) stats.textContent = 'No plan loaded';
      return;
    }
    const metrics = (state.report && state.report.metrics) || {};
    const plot = p.plot ? `${p.plot.width_m} × ${p.plot.depth_m} m plot` : '';
    title.textContent = p.title || p.plan_id;
    sub.textContent = [plot, p.source ? `from ${p.source}` : ''].filter(Boolean).join(' · ')
      || 'generate or import a plan to begin';
    if (stats) {
      const parts = [];
      if (metrics.area_m2) parts.push(`<b>${esc(metrics.area_m2)} m²</b> floor area`);
      if (metrics.rooms) parts.push(`<b>${esc(metrics.rooms)}</b> rooms`);
      if (metrics.doors !== undefined) parts.push(`<b>${esc(metrics.doors)}</b> doors`);
      if (metrics.windows !== undefined) parts.push(`<b>${esc(metrics.windows)}</b> windows`);
      stats.innerHTML = parts.length ? parts.join('<span aria-hidden="true"> · </span>') : 'Geometry not checked yet';
    }
  }

  function renderButtons() {
    const has = !!state.plan;
    const opening = selectedOpening();
    $('open3dBtn').disabled = !has;
    $('historyBtn').disabled = !has;
    $('exportBtn').disabled = !has;
    $('exportGlbBtn').disabled = !has;
    $('emailBtn').disabled = !has;
    $('validateBtn').disabled = !has;
    $('repairBtn').disabled = !has;
    $('deleteOpeningBtn').disabled = !opening;
    $('addDoorBtn').classList.toggle('active', state.adding === 'door');
    $('addWindowBtn').classList.toggle('active', state.adding === 'window');
    svg.classList.toggle('adding', !!state.adding);
  }

  function renderSvg() {
    svg.innerHTML = '';
    if (!state.plan) {
      $('emptyState').style.display = 'grid';
      svg.style.display = 'none';
      return;
    }
    $('emptyState').style.display = 'none';
    svg.style.display = 'block';
    if (!state.view) fitView();
    setViewBox();

    const p = state.plan;
    const S = scale();
    const walls = new Map(p.walls.map((w) => [w.id, w]));
    const geom = new Map(p.walls.map((w) => [w.id, wallGeom(w)]));

    const bg = el('rect', { x: -1000, y: -1000, width: 3000, height: 3000, fill: CANVAS_BG }, svg);
    bg.dataset.bg = '1';

    // Rooms
    for (const room of p.rooms) {
      const pts = (room.polygon || []).map(([x, y]) => `${x * S},${y * S}`).join(' ');
      const node = el('polygon', {
        points: pts,
        fill: ROOM_FILL[room.type] || ROOM_FILL.other,
        stroke: 'none',
        'data-rid': room.id,
      }, svg);
      node.style.cursor = 'pointer';
    }

    // Room labels
    for (const room of p.rooms) {
      const b = roomBounds(room);
      const cx = (b.x0 + b.x1) / 2;
      const cy = (b.y0 + b.y1) / 2;
      const small = Math.min(b.w, b.h) < 1.5;
      const text = el('text', {
        x: cx, y: cy,
        'text-anchor': 'middle',
        'dominant-baseline': 'middle',
        fill: INK,
        'font-family': 'Inter, ui-sans-serif, system-ui, sans-serif',
        'font-size': small ? 0.19 : 0.26,
        'font-weight': 600,
        'pointer-events': 'none',
      }, svg);
      text.textContent = room.name || room.type;
      if (!small) {
        const t2 = el('tspan', {
          x: cx, dy: 0.24, 'font-size': 0.18, 'font-weight': 450, fill: INK_MUTED,
        }, text);
        t2.textContent = `${b.w.toFixed(1)} × ${b.h.toFixed(1)} m`;
        const t3 = el('tspan', {
          x: cx, dy: 0.19, 'font-size': 0.16, 'font-weight': 450, fill: INK_MUTED,
        }, text);
        t3.textContent = `${polygonAreaM2(room.polygon || []).toFixed(1)} m²`;
      }
    }

    // Walls
    for (const w of p.walls) {
      const g = geom.get(w.id);
      const t = wallThickness(w);
      el('line', {
        x1: g.ax, y1: g.ay, x2: g.bx, y2: g.by,
        stroke: w.cls === 'exterior' ? WALL_INK : '#4A514A',
        'stroke-width': t,
        'stroke-linecap': 'square',
        'pointer-events': 'none',
      }, svg);
    }

    // Openings
    for (const o of p.openings || []) {
      const w = walls.get(o.wall);
      const g = geom.get(o.wall);
      if (!w || !g) continue;
      const off = (o.offset || 0) * S;
      const width = (o.width || 0) * S;
      const p0 = pointAt(g, off);
      const p1 = pointAt(g, off + width);
      const t = wallThickness(w);

      // erase the wall inside the opening
      el('line', {
        x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
        stroke: CANVAS_BG, 'stroke-width': t * 1.25, 'pointer-events': 'none',
      }, svg);

      if (o.kind === 'window') {
        el('line', {
          x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
          stroke: '#9CC0B4', 'stroke-width': Math.max(t * 0.55, 0.07), 'pointer-events': 'none',
        }, svg);
        el('line', {
          x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
          stroke: ACCENT, 'stroke-width': Math.max(t * 0.16, 0.025), 'pointer-events': 'none',
        }, svg);
      } else {
        const leaf = { x: p0.x + g.nx * width, y: p0.y + g.ny * width };
        el('line', {
          x1: p0.x, y1: p0.y, x2: leaf.x, y2: leaf.y,
          stroke: '#5F665E', 'stroke-width': Math.max(t * 0.22, 0.035), 'pointer-events': 'none',
        }, svg);
        el('path', {
          d: `M ${leaf.x} ${leaf.y} A ${width} ${width} 0 0 1 ${p1.x} ${p1.y}`,
          fill: 'none', stroke: '#A9AFA6', 'stroke-width': Math.max(t * 0.14, 0.02),
          'pointer-events': 'none',
        }, svg);
      }

      // hit target (transparent, wide)
      el('line', {
        x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
        stroke: 'transparent',
        'stroke-width': Math.max(t + 0.22, 0.34),
        'data-oid': o.id,
      }, svg).style.cursor = 'pointer';
    }

    // Selection overlays
    const sel = state.selected;
    if (sel && sel.kind === 'room') {
      const room = p.rooms.find((r) => r.id === sel.id);
      if (room) {
        const outline = el('polygon', {
          points: (room.polygon || []).map(([x, y]) => `${x * S},${y * S}`).join(' '),
          fill: 'none', stroke: ACCENT, 'stroke-width': 2,
          'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none',
        }, svg);
        outline.setAttribute('stroke-linejoin', 'round');
      }
    } else if (sel && sel.kind === 'opening') {
      const o = (p.openings || []).find((x) => x.id === sel.id);
      const g = o && geom.get(o.wall);
      if (o && g) {
        const off = (o.offset || 0) * S, width = (o.width || 0) * S;
        const p0 = pointAt(g, off), p1 = pointAt(g, off + width);
        el('line', {
          x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
          stroke: ACCENT, 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke',
          'stroke-linecap': 'round', 'pointer-events': 'none',
        }, svg);
      }
    }

    // Wall hit targets (only while adding)
    if (state.adding) {
      for (const w of p.walls) {
        const g = geom.get(w.id);
        el('line', {
          x1: g.ax, y1: g.ay, x2: g.bx, y2: g.by,
          stroke: 'transparent', 'stroke-width': 0.55, 'data-wid': w.id,
        }, svg).style.cursor = 'crosshair';
      }
    }

    // Delegated handlers
    svg.querySelectorAll('[data-rid]').forEach((node) => {
      node.addEventListener('pointerdown', (e) => {
        if (state.adding) return;
        e.stopPropagation();
        select({ kind: 'room', id: Number(node.dataset.rid) });
      });
    });
    svg.querySelectorAll('[data-oid]').forEach((node) => {
      node.addEventListener('pointerdown', (e) => {
        if (state.adding) return;
        e.stopPropagation();
        const id = Number(node.dataset.oid);
        select({ kind: 'opening', id });
        startOpeningDrag(e, id);
      });
    });
    svg.querySelectorAll('[data-wid]').forEach((node) => {
      node.addEventListener('pointerdown', (e) => {
        if (!state.adding) return;
        e.stopPropagation();
        placeOpening(Number(node.dataset.wid), e);
      });
    });
  }

  // ---------------------------------------------------------------- selection
  function selectedRoom() {
    const s = state.selected;
    if (!state.plan || !s || s.kind !== 'room') return null;
    return state.plan.rooms.find((r) => r.id === s.id) || null;
  }
  function selectedOpening() {
    const s = state.selected;
    if (!state.plan || !s || s.kind !== 'opening') return null;
    return (state.plan.openings || []).find((o) => o.id === s.id) || null;
  }

  function select(sel) {
    state.selected = sel;
    renderSvg();
    renderInspector();
    renderButtons();
    if (sel) openInspector();
  }

  function openInspector() {
    const panel = $('inspector');
    const scrim = $('inspectorScrim');
    if (!panel) return;
    panel.classList.add('open');
    panel.setAttribute('aria-hidden', 'false');
    if (scrim) { scrim.hidden = false; requestAnimationFrame(() => scrim.classList.add('show')); }
    const close = $('inspectorClose');
    if (close) close.focus();
  }

  function closeInspector() {
    const panel = $('inspector');
    const scrim = $('inspectorScrim');
    if (!panel) return;
    panel.classList.remove('open');
    panel.setAttribute('aria-hidden', 'true');
    if (scrim) { scrim.classList.remove('show'); scrim.hidden = true; }
    if (state.selected) {
      state.selected = null;
      renderSvg();
      renderInspector();
      renderButtons();
    }
  }

  // --------------------------------------------------------------- inspector
  function syncInspectorOpen() {
    const panel = $('inspector');
    const scrim = $('inspectorScrim');
    if (!panel) return;
    const open = !!(selectedRoom() || selectedOpening());
    panel.classList.toggle('open', open);
    panel.setAttribute('aria-hidden', open ? 'false' : 'true');
    if (scrim) {
      if (open) { scrim.hidden = false; requestAnimationFrame(() => scrim.classList.add('show')); }
      else { scrim.classList.remove('show'); scrim.hidden = true; }
    }
  }

  function renderInspector() {
    const body = $('inspectorBody');
    const room = selectedRoom();
    const opening = selectedOpening();
    if (!state.plan || (!room && !opening)) {
      body.innerHTML = '<div class="empty-note">Select a room, door or window on the plan to rename it or change its size and position.</div>';
      syncInspectorOpen();
      return;
    }
    if (room) {
      const b = roomBounds(room);
      body.innerHTML = `
        <h3>${esc(room.name || 'Room')}</h3>
        <div class="sub">Room ${room.id} · ${esc(room.type.replace('_', ' ').replace(/^./, (c) => c.toUpperCase()))} · ${b.w.toFixed(2)} × ${b.h.toFixed(2)} m · ${polygonAreaM2(room.polygon || []).toFixed(1)} m²</div>
        <div class="fields">
          <label class="field wide">Room name
            <input id="roomName" maxlength="80" value="${esc(room.name || '')}">
          </label>
          <label class="field wide">Room type
            <select id="roomType">${ROOM_TYPES.map((t) => `<option value="${t}"${t === room.type ? ' selected' : ''}>${t.charAt(0).toUpperCase() + t.slice(1).replace('_', ' ')}</option>`).join('')}</select>
          </label>
        </div>
        <div class="selection-actions">
          <button class="primary" id="applyRoomBtn">Save room</button>
        </div>`;
      $('applyRoomBtn').addEventListener('click', applyRoom);
      $('roomName').addEventListener('keydown', (e) => { if (e.key === 'Enter') applyRoom(); });
      syncInspectorOpen();
      return;
    }
    if (opening) {
      const wall = state.plan.walls.find((w) => w.id === opening.wall);
      const g = wall ? wallGeom(wall) : null;
      const isDoor = opening.kind === 'door';
      body.innerHTML = `
        <h3>${isDoor ? 'Door' : 'Window'}</h3>
        <div class="sub">Opening ${opening.id} · wall ${opening.wall}${wall ? ` · ${g.len.toFixed(2)} m long` : ''}</div>
        <div class="fields">
          <label class="field">Kind
            <select id="opKind">
              <option value="door"${isDoor ? ' selected' : ''}>door</option>
              <option value="window"${!isDoor ? ' selected' : ''}>window</option>
            </select>
          </label>
          <label class="field">Wall
            <input id="opWall" type="number" min="0" step="1" value="${opening.wall}">
          </label>
          <label class="field">Offset (m)
            <input id="opOffset" type="number" min="0" step="0.05" value="${((opening.offset || 0) * scale()).toFixed(2)}">
          </label>
          <label class="field">Width (m)
            <input id="opWidth" type="number" min="0.3" step="0.05" value="${((opening.width || 0) * scale()).toFixed(2)}">
          </label>
          <label class="field">Sill (m)
            <input id="opSill" type="number" min="0" step="0.05" value="${(opening.sill || 0).toFixed(2)}">
          </label>
          <label class="field">Height (m)
            <input id="opHeight" type="number" min="0.4" step="0.05" value="${(opening.height || 0).toFixed(2)}">
          </label>
        </div>
        <div class="selection-actions">
          <button class="primary" id="applyOpeningBtn">Save opening</button>
          <button id="deleteOpeningBtn2">Delete</button>
        </div>
        <div class="tip">Drag the opening on the plan to slide it along its wall.</div>`;
      $('applyOpeningBtn').addEventListener('click', applyOpening);
      $('deleteOpeningBtn2').addEventListener('click', deleteSelectedOpening);
      syncInspectorOpen();
      return;
    }
  }

  async function applyRoom() {
    const room = selectedRoom();
    if (!room) return;
    const name = $('roomName').value.trim();
    const type = $('roomType').value;
    try {
      const data = await api('PATCH', `/api/plans/${state.plan.plan_id}/rooms/${room.id}`, { name, type });
      applyPlan(data.plan, data.validation);
      toast(`Renamed to “${name}”.`);
    } catch (err) { toast(err.message, true); }
  }

  async function applyOpening() {
    const opening = selectedOpening();
    if (!opening) return;
    const body = {
      kind: $('opKind').value,
      wall: Number($('opWall').value),
      offset: Number($('opOffset').value),
      width: Number($('opWidth').value),
      sill: Number($('opSill').value),
      height: Number($('opHeight').value),
    };
    try {
      const data = await api('PATCH', `/api/plans/${state.plan.plan_id}/openings/${opening.id}`, body);
      applyPlan(data.plan, data.validation);
      toast('Opening updated.');
    } catch (err) { toast(err.message, true); }
  }

  async function deleteSelectedOpening() {
    const opening = selectedOpening();
    if (!opening) return;
    try {
      const data = await api('DELETE', `/api/plans/${state.plan.plan_id}/openings/${opening.id}`);
      state.selected = null;
      applyPlan(data.plan, data.validation);
      toast('Opening deleted.');
    } catch (err) { toast(err.message, true); }
  }

  // -------------------------------------------------------------- add opening
  function setAdding(kind) {
    state.adding = state.adding === kind ? null : kind;
    renderButtons();
    renderSvg();
    if (state.adding) toast(`Click a wall to place a ${state.adding}.`, false);
  }

  async function placeOpening(wallId, event) {
    const wall = state.plan.walls.find((w) => w.id === wallId);
    if (!wall) return;
    if (state.adding === 'window' && wall.cls !== 'exterior') {
      toast('Windows go on exterior walls — pick an outside wall.', true);
      return;
    }
    const g = wallGeom(wall);
    const pt = screenToPlan(event);
    const along = clamp((pt.x - g.ax) * g.dx + (pt.y - g.ay) * g.dy, 0, g.len);
    const width = state.adding === 'door' ? 0.9 : 1.2;
    const offset = clamp(along - width / 2, 0.05, Math.max(0.05, g.len - width - 0.05));
    try {
      const data = await api('POST', `/api/plans/${state.plan.plan_id}/openings`, {
        kind: state.adding, wall: wallId, offset, width,
      });
      const newId = data.opening && data.opening.id;
      state.adding = null;
      applyPlan(data.plan, data.validation);
      if (newId !== undefined) select({ kind: 'opening', id: newId });
      toast('Opening added and validated.');
    } catch (err) { toast(err.message, true); }
  }

  // --------------------------------------------------------------- drag opening
  function startOpeningDrag(event, id) {
    const opening = (state.plan.openings || []).find((o) => o.id === id);
    if (!opening) return;
    const wall = state.plan.walls.find((w) => w.id === opening.wall);
    if (!wall) return;
    const g = wallGeom(wall);
    const pt = screenToPlan(event);
    const along = (pt.x - g.ax) * g.dx + (pt.y - g.ay) * g.dy;
    state.drag = {
      id,
      wall,
      grab: along - (opening.offset || 0) * scale(),
      moved: false,
    };
    svg.classList.add('panning');
  }

  function moveDrag(event) {
    const d = state.drag;
    if (!d) return;
    const opening = (state.plan.openings || []).find((o) => o.id === d.id);
    if (!opening) return;
    const g = wallGeom(d.wall);
    const pt = screenToPlan(event);
    const along = (pt.x - g.ax) * g.dx + (pt.y - g.ay) * g.dy;
    const width = (opening.width || 0) * scale();
    const offset = clamp(along - d.grab, 0.03, Math.max(0.03, g.len - width - 0.03));
    opening.offset = Number((offset / scale()).toFixed(4));
    d.moved = true;
    renderSvg();
  }

  async function endDrag() {
    const d = state.drag;
    state.drag = null;
    svg.classList.remove('panning');
    if (!d || !d.moved) return;
    const opening = (state.plan.openings || []).find((o) => o.id === d.id);
    if (!opening) return;
    try {
      const data = await api('PATCH', `/api/plans/${state.plan.plan_id}/openings/${d.id}`, {
        offset: opening.offset * scale(),
      });
      applyPlan(data.plan, data.validation, { keepSelection: true });
    } catch (err) {
      toast(err.message, true);
      try {
        const plan = await api('GET', `/api/plans/${state.plan.plan_id}`);
        applyPlan(plan, plan.validation, { keepSelection: true });
      } catch { /* ignore */ }
    }
  }

  // ------------------------------------------------------------------- report
  /** Extra plain-language advice for each rule, shown under the message. */
  const ISSUE_HINT = {
    degenerate_wall: 'Merge it with its neighbour.',
    bad_wall_vertices: 'That wall is not joined to the layout. Delete it or redraw it.',
    room_too_small: 'Give the room more space, or merge it with a neighbour.',
    room_overlap: 'Pull the two rooms apart so they stop overlapping.',
    bad_room_polygon: 'This room needs a closed outline.',
    duplicate_room_ids: 'Two rooms share the same number.',
    duplicate_wall_ids: 'Two walls share the same number.',
    duplicate_opening_ids: 'Two openings share the same number.',
    opening_without_wall: 'Move it onto a wall, or delete it.',
    opening_zero_width: 'Give it a width, or delete it.',
    door_width: 'A door should be between 0.6 and 1.2 m wide.',
    window_width: 'A window should be at least 0.6 m wide.',
    opening_outside_wall: 'Slide it back onto its wall.',
    door_sill: 'A door sits on the floor — set the sill to 0.',
    window_sill: 'Raise the sill to at least 0.2 m.',
    opening_too_tall: 'Make it shorter than the wall height.',
    opening_overlap: 'Move one of the two so they stop overlapping.',
    room_unreachable: 'Add a door so every room can be reached.',
    no_rooms: 'Describe the rooms you need and generate the plan again.',
    no_walls: 'Describe the rooms you need and generate the plan again.',
  };

  function plainIssue(issue) {
    return ISSUE_HINT[issue.code] ? `${issue.message} ${ISSUE_HINT[issue.code]}` : issue.message;
  }

  function renderReport() {
    const pill = $('okPill');
    const list = $('issues');
    const metrics = $('metrics');
    const badge = $('tabBadge');
    const report = state.report;
    if (metrics) metrics.innerHTML = '';
    if (!state.plan || !report) {
      pill.className = 'pill';
      pill.textContent = 'not run';
      if (list) list.innerHTML = '<li class="plain"><span class="msg-text">No plan loaded yet.</span></li>';
      if (badge) { badge.hidden = true; }
      return;
    }
    const errors = report.errors || [];
    const warnings = report.warnings || [];
    const repairs = report.repairs || [];
    if (report.ok) {
      pill.className = 'pill ok';
      pill.textContent = 'all checks passed';
    } else {
      pill.className = 'pill bad';
      pill.textContent = `${errors.length} to fix`;
    }
    if (badge) {
      const count = errors.length + warnings.length;
      badge.hidden = count === 0;
      badge.textContent = String(count);
      badge.classList.toggle('ok', count === 0);
    }

    const items = [];
    const canFocus = (entity) => {
      if (entity === undefined || entity === null) return false;
      const id = Array.isArray(entity) ? entity[0] : entity;
      return state.plan.rooms.some((r) => r.id === id)
        || (state.plan.openings || []).some((o) => o.id === id);
    };
    for (const issue of repairs) items.push({ cls: 'repair', code: issue.code, text: `Repaired: ${issue.message}` });
    for (const issue of errors) items.push({ cls: 'error', code: issue.code, text: plainIssue(issue), entity: issue.entity, fix: true });
    for (const issue of warnings) items.push({ cls: 'warning', code: issue.code, text: plainIssue(issue), entity: issue.entity });

    if (!items.length) {
      list.innerHTML = '<li class="repair"><span class="msg-text">All geometry checks passed. Rooms are closed, nothing overlaps, openings sit on walls and every room is reachable.</span></li>';
    } else {
      list.innerHTML = items.map((it, i) => `
        <li class="${it.cls}" data-i="${i}">
          <span class="msg-text">${esc(it.text)}</span>
          <div class="row">
            ${canFocus(it.entity) ? '<button class="quiet" data-show="1">Show on plan</button>' : ''}
            ${it.fix ? '<button class="fix" data-fix="1">Fix automatically</button>' : ''}
            <details class="tech"><summary>Technical detail</summary><code>${esc(it.code)}</code></details>
          </div>
        </li>`).join('');

      list.querySelectorAll('li[data-i]').forEach((node) => {
        const it = items[Number(node.dataset.i)];
        const show = node.querySelector('[data-show]');
        if (show) show.addEventListener('click', () => focusEntity(it.entity));
        const fix = node.querySelector('[data-fix]');
        if (fix) fix.addEventListener('click', () => validatePlan(true));
      });
    }

    const m = report.metrics || {};
    if (metrics) {
      metrics.innerHTML = [
        ['Rooms', m.rooms], ['Floor area', `${m.area_m2 ?? 0} m²`],
        ['Doors', m.doors], ['Windows', m.windows],
      ].map(([label, value]) => `<div class="metric"><b>${esc(value ?? '–')}</b><span>${label}</span></div>`).join('');
    }
  }

  function focusEntity(entity) {
    if (!state.plan) return;
    const id = Array.isArray(entity) ? entity[0] : entity;
    if (state.plan.rooms.some((r) => r.id === id)) {
      select({ kind: 'room', id });
    } else if ((state.plan.openings || []).some((o) => o.id === id)) {
      select({ kind: 'opening', id });
    }
  }

  // -------------------------------------------------------------- plan loading
  function applyPlan(plan, report, opts = {}) {
    if (!plan) return;
    const changed = !state.plan || state.plan.plan_id !== plan.plan_id;
    state.plan = plan;
    state.report = report || plan.validation || null;
    if (changed) {
      state.selected = null;
      state.view = null;
      state.viewPlanId = plan.plan_id;
      state.adding = null;
    } else if (!opts.keepSelection) {
      // keep selection if the entity still exists
      const sel = state.selected;
      if (sel && sel.kind === 'room' && !plan.rooms.some((r) => r.id === sel.id)) state.selected = null;
      if (sel && sel.kind === 'opening' && !(plan.openings || []).some((o) => o.id === sel.id)) state.selected = null;
    }
    renderAll();
    refreshPlans();
  }

  async function loadPlan(planId) {
    try {
      const plan = await api('GET', `/api/plans/${encodeURIComponent(planId)}`);
      applyPlan(plan, plan.validation);
      const url = new URL(location.href);
      url.searchParams.set('plan', planId);
      history.replaceState(null, '', url);
    } catch (err) { toast(err.message, true); }
  }

  async function refreshPlans() {
    try {
      const data = await api('GET', '/api/plans');
      renderPlanList(data.plans || []);
    } catch { /* offline list */ }
  }

  function renderPlanList(items) {
    const list = $('planList');
    if (!items.length) {
      list.innerHTML = '<li><small>No plans yet.</small></li>';
      return;
    }
    list.innerHTML = items.map((it) => {
      const active = state.plan && state.plan.plan_id === it.plan_id;
      const m = it.metrics || {};
      return `<li data-id="${esc(it.plan_id)}" class="${active ? 'active' : ''}">
        <span><strong>${esc(it.title)}</strong><small>${m.rooms || 0} rooms · ${m.area_m2 || 0} m²</small></span>
        <button class="del" data-del="${esc(it.plan_id)}" title="Delete plan" aria-label="Delete ${esc(it.title)}">×</button>
      </li>`;
    }).join('');
    list.querySelectorAll('li[data-id]').forEach((node) => {
      node.addEventListener('click', (e) => {
        if (e.target.closest('[data-del]')) return;
        loadPlan(node.dataset.id);
      });
    });
    list.querySelectorAll('[data-del]').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const id = btn.dataset.del;
        if (!confirm('Delete this plan?')) return;
        try {
          await api('DELETE', `/api/plans/${encodeURIComponent(id)}`);
          if (state.plan && state.plan.plan_id === id) {
            state.plan = null; state.report = null; state.selected = null; state.view = null;
            renderAll();
            const url = new URL(location.href);
            url.searchParams.delete('plan');
            history.replaceState(null, '', url);
          }
          refreshPlans();
          toast('Plan deleted.');
        } catch (err) { toast(err.message, true); }
      });
    });
  }

  // ------------------------------------------------------------------ actions
  async function withBusy(btn, label, fn) {
    if (state.busy) return;
    state.busy = true;
    const original = btn.innerHTML;
    btn.innerHTML = `<span class="spinner"></span> ${esc(label)}`;
    [$('generateBtn'), $('anotherBtn'), $('uploadBtn')].forEach((b) => { b.disabled = true; });
    try {
      await fn();
    } finally {
      state.busy = false;
      btn.innerHTML = original;
      [$('generateBtn'), $('anotherBtn'), $('uploadBtn')].forEach((b) => { b.disabled = false; });
      renderButtons();
    }
  }

  async function generate(seed, useLast, display, promptOverride) {
    const prompt = (promptOverride || (useLast ? state.lastPrompt : $('prompt').value.trim())).trim();
    if (!prompt) { toast('Describe the home you want first.', true); return; }
    const editing = !!state.plan && !seed;
    const previousId = state.plan && state.plan.plan_id;
    if (!useLast && !promptOverride) $('prompt').value = '';
    state.seed = seed || 0;
    const btn = seed ? $('anotherBtn') : $('generateBtn');
    addMessage('user', display || (seed ? `Another option please.\n${prompt}` : prompt));
    const thinking = addMessage('assistant', editing ? 'Refining your layout…' : seed ? 'Designing another arrangement…' : 'Designing your layout…');
    await withBusy(btn, editing ? 'Refining' : seed ? 'Re-planning' : 'Designing', async () => {
      const started = Date.now();
      try {
        const payload = { message: prompt, seed: state.seed };
        if (editing) payload.plan_id = previousId;
        const data = await api('POST', '/api/chat', payload);
        const secs = ((Date.now() - started) / 1000).toFixed(1);
        thinking.textContent = `${data.message}\n\n— ${data.provider} · ${secs} s`;
        if (!previousId || data.plan.plan_id !== previousId) state.lastPrompt = prompt;
        applyPlan(data.plan, data.validation);
        addReplyMeta(thinking, data.plan, data.validation);
      } catch (err) {
        thinking.textContent = `${editing ? 'Could not edit the plan' : 'Could not generate the plan'}: ${err.message}`;
        toast(err.message, true);
      }
    });
  }

  async function uploadPlan() {
    if (state.visionReady === false) {
      toast('Vision model missing. Run: ollama pull qwen2.5vl:3b', true);
      return;
    }
    const input = $('planFile');
    const file = input.files && input.files[0];
    if (!file) { toast('Choose a PNG, JPG or PDF first.', true); return; }
    const width = Number($('scaleInput').value);
    const fd = new FormData();
    fd.append('file', file);
    if (Number.isFinite(width) && width > 0) fd.append('width_m', String(width));
    addMessage('user', `Uploaded ${file.name}${Number.isFinite(width) && width > 0 ? ` (${width} m wide)` : ''}.`);
    const thinking = addMessage('assistant', 'Reading the plan with the vision model… this can take a minute.');
    await withBusy($('uploadBtn'), 'Reading plan', async () => {
      const started = Date.now();
      try {
        const data = await api('POST', '/api/upload', fd);
        const secs = ((Date.now() - started) / 1000).toFixed(1);
        thinking.textContent = `${data.message}\n\n— ${data.provider} · ${secs} s`;
        applyPlan(data.plan, data.validation);
        addReplyMeta(thinking, data.plan, data.validation);
      } catch (err) {
        thinking.textContent = `Could not read the plan: ${err.message}`;
        toast(err.message, true);
      }
    });
  }

  async function validatePlan(repair) {
    if (!state.plan) return;
    try {
      const data = await api('POST', `/api/plans/${state.plan.plan_id}/validate`, { repair });
      applyPlan(data.plan, data.validation, { keepSelection: true });
      const r = data.validation;
      toast(repair
        ? (r.repairs.length ? `Fixed ${r.repairs.length} issue${r.repairs.length === 1 ? '' : 's'}; ${r.errors.length} left.` : `Nothing to fix; ${r.errors.length} left.`)
        : (r.ok ? 'All checks passed.' : `${r.errors.length} check${r.errors.length === 1 ? '' : 's'} need attention.`), !r.ok);
    } catch (err) { toast(err.message, true); }
  }

  function versionTime(at) {
    if (!at) return 'Unknown time';
    try {
      return new Date(at * 1000).toLocaleString([], {
        month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
      });
    } catch {
      return 'Unknown time';
    }
  }

  async function loadHistory() {
    const pop = $('historyPop');
    if (!state.plan) return;
    pop.innerHTML = '<button disabled><b>Loading history…</b></button>';
    try {
      const data = await api('GET', `/api/plans/${state.plan.plan_id}/versions`);
      renderHistory(data.versions || []);
    } catch (err) {
      pop.innerHTML = `<button disabled><b>Could not load history</b><small>${esc(err.message)}</small></button>`;
    }
  }

  function renderHistory(items) {
    const pop = $('historyPop');
    if (!items.length) {
      pop.innerHTML = '<button disabled><b>No versions yet</b></button>';
      return;
    }
    pop.innerHTML = items.map((version) => `
      <button data-version="${esc(version.id)}">
        <b>${esc(version.label || 'Version')}</b>
        <small>${esc(versionTime(version.at))} · ${esc(version.area_m2 || 0)} m² · ${esc(version.rooms || 0)} rooms</small>
      </button>`).join('');
  }

  async function restoreVersion(versionId) {
    if (!state.plan) return;
    try {
      const data = await api('POST', `/api/plans/${state.plan.plan_id}/versions/${encodeURIComponent(versionId)}/restore`);
      applyPlan(data.plan, data.validation);
      addMessage('assistant', data.message || 'Restored an earlier version.');
      closePops();
      refreshPlans();
      toast('Earlier version restored.');
    } catch (err) { toast(err.message, true); }
  }

  function open3d() {
    if (!state.plan) return;
    const model = `${API_BASE}/api/plans/${encodeURIComponent(state.plan.plan_id)}/scene.glb`;
    const name = state.plan.title || state.plan.plan_id;
    const overlay = $('viewerOverlay');
    const frame = $('viewerFrame');
    if (!overlay || !frame) return;
    $('viewerTitle').textContent = name;
    frame.src = `/viewer.html?model=${encodeURIComponent(model)}&api=${encodeURIComponent(API_BASE)}&name=${encodeURIComponent(name)}`;
    overlay.classList.add('show');
    overlay.setAttribute('aria-hidden', 'false');
    document.body.classList.add('viewer-open');
    $('tab3d').classList.add('active');
    $('tab3d').setAttribute('aria-selected', 'true');
    $('tabPlan').classList.remove('active');
    $('tabPlan').setAttribute('aria-selected', 'false');
    $('tabChecks').classList.remove('active');
    $('tabChecks').setAttribute('aria-selected', 'false');
    $('viewerClose').focus();
  }

  function close3d() {
    const overlay = $('viewerOverlay');
    if (!overlay || !overlay.classList.contains('show')) return;
    overlay.classList.remove('show');
    overlay.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('viewer-open');
    const frame = $('viewerFrame');
    if (frame) frame.src = 'about:blank';
    setTab('plan');
    setMobileView('plan');
    $('open3dBtn').focus();
  }

  function downloadJson() {
    if (!state.plan) return;
    window.location.href = `${API_BASE}/api/plans/${encodeURIComponent(state.plan.plan_id)}/export.json`;
  }

  async function downloadGlb() {
    if (!state.plan) return;
    try {
      const res = await fetch(`${API_BASE}/api/plans/${encodeURIComponent(state.plan.plan_id)}/scene.glb`);
      if (!res.ok) throw new Error(`GLB export failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${state.plan.plan_id}.glb`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
      toast('GLB downloaded.');
    } catch (err) { toast(err.message, true); }
  }

  async function shareEmail() {
    if (!state.plan) return;
    const entered = window.prompt('Recipient email (leave blank to use SHARE_EMAIL_TO):', '');
    if (entered === null) return;
    const body = entered.trim() ? { to: entered.trim() } : {};
    try {
      const data = await api('POST', `/api/plans/${encodeURIComponent(state.plan.plan_id)}/email`, body);
      toast(`Sent to ${data.to}.`);
    } catch (err) { toast(err.message, true); }
  }

  // ------------------------------------------------------------- UI chrome
  const mqMobile = window.matchMedia('(max-width: 1020px)');

  function setTab(name) {
    const plan = name === 'plan';
    const checks = name === 'checks';
    $('panelPlan').hidden = !plan;
    $('panelChecks').hidden = !checks;
    [['tabPlan', plan], ['tabChecks', checks], ['tab3d', false]].forEach(([id, on]) => {
      const btn = $(id);
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-selected', String(on));
    });
    if (plan && state.plan && !state.view) fitView();
  }

  function closePops() {
    const legendPop = $('legendPop');
    if (legendPop) { legendPop.hidden = true; $('legendBtn').setAttribute('aria-expanded', 'false'); }
    const menuPop = $('exportMenuPop');
    if (menuPop) { menuPop.hidden = true; $('exportMenuBtn').setAttribute('aria-expanded', 'false'); }
    const historyPop = $('historyPop');
    if (historyPop) { historyPop.hidden = true; $('historyBtn').setAttribute('aria-expanded', 'false'); }
  }

  function togglePop(btnId, popId) {
    const pop = $(popId);
    const btn = $(btnId);
    const willOpen = pop.hidden;
    closePops();
    pop.hidden = !willOpen;
    btn.setAttribute('aria-expanded', String(willOpen));
  }

  function zoomBy(factor) {
    if (!state.view) { fitView(); setViewBox(); return; }
    const v = state.view;
    const cx = v.x + v.w / 2;
    const cy = v.y + v.h / 2;
    const w = clamp(v.w * factor, 1, 260);
    const h = w * (v.h / v.w);
    state.view = { x: cx - w / 2, y: cy - h / 2, w, h };
    setViewBox();
  }

  function setMobileView(view) {
    if (view === '3d') { open3d(); return; }
    document.body.dataset.view = view;
    document.querySelectorAll('.mob-tabs button').forEach((b) => {
      b.classList.toggle('active', b.dataset.view === view);
    });
  }

  /** Refine the current design with a short instruction. */
  function sendSuggestion(text) {
    if (!state.plan) {
      toast('Generate or upload a plan first, then use these edits.', true);
      return;
    }
    generate(0, false, text, text);
  }

  function newPlan() {
    state.plan = null;
    state.report = null;
    state.selected = null;
    state.view = null;
    state.adding = null;
    state.lastPrompt = '';
    state.seed = 0;
    document.querySelectorAll('#messages .msg').forEach((n) => n.remove());
    syncChatEmpty();
    $('prompt').value = '';
    closeInspector();
    renderAll();
    refreshPlans();
    setTab('plan');
    setMobileView('chat');
    const url = new URL(location.href);
    url.searchParams.delete('plan');
    history.replaceState(null, '', url);
    $('prompt').focus();
  }

  // -------------------------------------------------------------------- health
  async function loadHealth() {
    const pill = $('providerPill');
    try {
      const info = await api('GET', '/api/health');
      const ok = info.available;
      state.visionReady = info.vision_ready !== false;
      pill.classList.toggle('offline', !ok || !state.visionReady);
      if (ok) {
        pill.innerHTML = `<b>●</b><span>${esc(info.provider)} · ${esc(info.text_model)}${info.vision_model ? ` / ${esc(info.vision_model)}` : ''}</span>`;
        if (!state.visionReady) {
          pill.title = `Vision model missing. Run: ollama pull ${info.vision_model || 'qwen2.5vl:3b'}`;
        }
      } else {
        pill.innerHTML = '<b>●</b><span>no GenAI provider · deterministic fallback</span>';
        pill.title = 'Start Ollama (ollama serve) or set OPENAI_API_KEY for the full GenAI path.';
      }
    } catch {
      pill.classList.add('offline');
      pill.innerHTML = '<b>●</b><span>backend unreachable</span>';
    }
  }

  // ------------------------------------------------------------------- events
  function initEvents() {
    $('generateBtn').addEventListener('click', () => generate(0, false));
    $('anotherBtn').addEventListener('click', () => {
      if (!state.lastPrompt) { toast('Generate a plan first, then ask for another option.', true); return; }
      generate(state.seed + 1, true);
    });
    $('prompt').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        generate(0, false);
      } else if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
        generate(0, false);
      }
    });
    $('examples').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-prompt]');
      if (!btn) return;
      $('prompt').value = btn.dataset.prompt;
      $('prompt').focus();
    });
    $('suggestChips').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-suggest]');
      if (!btn) return;
      sendSuggestion(btn.dataset.suggest);
    });
    $('uploadBtn').addEventListener('click', uploadPlan);
    $('addDoorBtn').addEventListener('click', () => setAdding('door'));
    $('addWindowBtn').addEventListener('click', () => setAdding('window'));
    $('deleteOpeningBtn').addEventListener('click', deleteSelectedOpening);
    $('validateBtn').addEventListener('click', () => validatePlan(false));
    $('repairBtn').addEventListener('click', () => validatePlan(true));
    $('open3dBtn').addEventListener('click', open3d);
    $('viewerClose').addEventListener('click', close3d);
    $('viewerOverlay').addEventListener('click', (e) => {
      if (e.target === $('viewerOverlay')) close3d();
    });
    window.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if ($('viewerOverlay').classList.contains('show')) { close3d(); return; }
      const popOpen = !$('legendPop').hidden || !$('exportMenuPop').hidden;
      if (popOpen) { closePops(); return; }
      if ($('inspector').classList.contains('open')) { closeInspector(); return; }
      if (mqMobile.matches && $('shell').classList.contains('sidebar-open')) {
        $('shell').classList.remove('sidebar-open');
        $('sidebarToggle').setAttribute('aria-expanded', 'false');
      }
    });
    $('historyBtn').addEventListener('click', () => {
      const willOpen = $('historyPop').hidden;
      togglePop('historyBtn', 'historyPop');
      if (willOpen) loadHistory();
    });
    $('historyPop').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-version]');
      if (!btn) return;
      restoreVersion(btn.dataset.version);
    });
    $('exportBtn').addEventListener('click', () => { closePops(); downloadJson(); });
    $('exportGlbBtn').addEventListener('click', () => { closePops(); downloadGlb(); });
    $('emailBtn').addEventListener('click', () => { closePops(); shareEmail(); });
    $('docsBtn').addEventListener('click', () => window.open('/docs', '_blank'));

    // tabs
    $('tabPlan').addEventListener('click', () => setTab('plan'));
    $('tabChecks').addEventListener('click', () => setTab('checks'));
    $('tab3d').addEventListener('click', open3d);

    // sidebar: collapse on desktop, slide in on smaller screens
    $('sidebarToggle').addEventListener('click', () => {
      const shell = $('shell');
      const mobile = mqMobile.matches;
      const open = mobile
        ? shell.classList.toggle('sidebar-open')
        : !shell.classList.toggle('collapsed');
      $('sidebarToggle').setAttribute('aria-expanded', String(open));
    });

    $('newPlanBtn').addEventListener('click', newPlan);

    // popovers
    $('legendBtn').addEventListener('click', () => togglePop('legendBtn', 'legendPop'));
    $('exportMenuBtn').addEventListener('click', () => togglePop('exportMenuBtn', 'exportMenuPop'));
    document.addEventListener('click', (e) => {
      if (e.target.closest('.legend, .menu')) return;
      closePops();
      if (mqMobile.matches && $('shell').classList.contains('sidebar-open')
          && !e.target.closest('#sidebar') && !e.target.closest('#sidebarToggle')) {
        $('shell').classList.remove('sidebar-open');
        $('sidebarToggle').setAttribute('aria-expanded', 'false');
      }
    });

    // canvas toolbar
    $('zoomIn').addEventListener('click', () => zoomBy(0.8));
    $('zoomOut').addEventListener('click', () => zoomBy(1.25));
    $('zoomFit').addEventListener('click', () => { fitView(); setViewBox(); });

    // inspector
    $('inspectorClose').addEventListener('click', closeInspector);
    $('inspectorScrim').addEventListener('click', closeInspector);

    // mobile section tabs
    document.querySelectorAll('.mob-tabs button').forEach((btn) => {
      btn.addEventListener('click', () => setMobileView(btn.dataset.view));
    });

    // background pan + wheel zoom
    svg.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      if (e.target.closest('[data-rid],[data-oid],[data-wid]')) return;
      state.pan = {
        x: e.clientX,
        y: e.clientY,
        view: { ...state.view },
        start: screenToPlan(e),
        rect: svg.getBoundingClientRect(),
      };
      svg.classList.add('panning');
    });
    svg.addEventListener('wheel', (e) => {
      if (!state.view) return;
      e.preventDefault();
      const v = state.view;
      const rect = svg.getBoundingClientRect();
      const unit = Math.min(rect.width / v.w, rect.height / v.h);
      const offsetX = (rect.width - v.w * unit) / 2;
      const offsetY = (rect.height - v.h * unit) / 2;
      const px = (e.clientX - rect.left - offsetX) / unit;
      const py = (e.clientY - rect.top - offsetY) / unit;
      const factor = Math.exp(e.deltaY * 0.0015);
      const w = clamp(v.w * factor, 1, 260);
      const h = w * (v.h / v.w);
      const unit2 = Math.min(rect.width / w, rect.height / h);
      const offsetX2 = (rect.width - w * unit2) / 2;
      const offsetY2 = (rect.height - h * unit2) / 2;
      state.view = {
        x: v.x + px - (e.clientX - rect.left - offsetX2) / unit2,
        y: v.y + py - (e.clientY - rect.top - offsetY2) / unit2,
        w, h,
      };
      setViewBox();
    }, { passive: false });

    window.addEventListener('pointermove', (e) => {
      if (state.pan) {
        const rect = state.pan.rect;
        const v0 = state.pan.view;
        const unit = Math.min(rect.width / v0.w, rect.height / v0.h);
        const offsetX = (rect.width - v0.w * unit) / 2;
        const offsetY = (rect.height - v0.h * unit) / 2;
        state.view = {
          ...state.view,
          x: state.pan.start.x - (e.clientX - rect.left - offsetX) / unit,
          y: state.pan.start.y - (e.clientY - rect.top - offsetY) / unit,
        };
        setViewBox();
      } else if (state.drag) {
        moveDrag(e);
      }
    });
    window.addEventListener('pointerup', () => {
      if (state.pan) {
        state.pan = null;
        svg.classList.remove('panning');
      }
      if (state.drag) endDrag();
    });

    window.addEventListener('keydown', (e) => {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (e.key === 'Escape') {
        state.adding = null;
        renderButtons();
        renderSvg();
      }
      if ((e.key === 'Delete' || e.key === 'Backspace') && selectedOpening()) {
        e.preventDefault();
        deleteSelectedOpening();
      }
    });

    window.addEventListener('resize', () => {
      if (!state.plan || !state.view) return;
      const rect = svg.getBoundingClientRect();
      const aspect = rect.width / Math.max(1, rect.height);
      const v = state.view;
      const cx = v.x + v.w / 2, cy = v.y + v.h / 2;
      let w = v.w, h = v.h;
      if (w / h > aspect) h = w / aspect; else w = h * aspect;
      state.view = { x: cx - w / 2, y: cy - h / 2, w, h };
      setViewBox();
    });
  }

  // --------------------------------------------------------------------- boot
  async function boot() {
    initEvents();
    loadHealth();
    refreshPlans();
    const planId = new URLSearchParams(location.search).get('plan');
    if (planId) {
      await loadPlan(planId);
    } else {
      try {
        const data = await api('GET', '/api/plans');
        if (data.plans && data.plans.length) {
          await loadPlan(data.plans[0].plan_id);
        } else {
          renderAll();
        }
      } catch {
        renderAll();
      }
    }
  }

  boot();
})();
