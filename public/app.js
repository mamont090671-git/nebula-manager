/* global localStorage */

// ═══════════════════════════════════════════
//  STATE
// ═══════════════════════════════════════════
let nodes = [];
let links = [];
let panX = 0, panY = 0, zoom = 1;

function saveViewport() {
  try { localStorage.setItem('nm-viewport', JSON.stringify({ panX, panY, zoom })); } catch {}
}

function loadViewport() {
  try {
    const v = JSON.parse(localStorage.getItem('nm-viewport'));
    if (v && typeof v.panX === 'number' && typeof v.panY === 'number' && typeof v.zoom === 'number') {
      panX = v.panX; panY = v.panY; zoom = v.zoom;
    }
  } catch {}
}

let dragNode = null, dragOffX = 0, dragOffY = 0;
let panStart = null, isPanning = false;
let linkMode = false, linkSourceNode = null, linkSourceSide = null;
let linkPreviewLine = null;
let currentLinkType = 'physical';
let selectedNodeId = null;
let editingNode = null, editingLink = null, editingNodeFromPopup = null;
let nodePopupNode = null;
let currentConfigData = null;

const canvas = document.getElementById('canvas');
const svgLayer = document.getElementById('svg-layer');
const wrap = document.getElementById('canvas-wrap');
const statusEl = document.getElementById('status-text');
let linkPopup = document.getElementById('link-popup');
let nodePopup = document.getElementById('node-popup');
let linkTypePicker = document.getElementById('link-type-picker');
const minimapCanvas = document.getElementById('minimap-canvas');
const minimapCtx = minimapCanvas.getContext('2d');

const ICONS = {
  server: '🖥', switch: '🔀', router: '🌐', firewall: '🛡',
  pc: '💻', printer: '🖨', storage: '💾', phone: '📱', ap: '📡', other: '⚙️',
};
const NODE_COLORS = {
  server: '#4a90d9', switch: '#27ae60', router: '#e67e22', firewall: '#c0392b',
  pc: '#8e44ad', printer: '#16a085', storage: '#2c3e50', phone: '#f39c12',
  ap: '#3498db', other: '#95a5a6',
};
const LINK_COLORS = { physical: '#27ae60', wifi: '#2980b9', virtual: '#8e44ad' };

// ═══════════════════════════════════════════
//  UTILS
// ═══════════════════════════════════════════
function snap(v) { return Math.round(v / 10) * 10; }
function esc(str) {
  const d = document.createElement('div');
  d.textContent = str || '';
  return d.innerHTML;
}
function showStatus(msg, saved) {
  statusEl.textContent = msg;
  statusEl.className = 'status' + (saved ? ' saved' : '');
  clearTimeout(showStatus._t);
  showStatus._t = setTimeout(() => { statusEl.textContent = ''; }, 3000);
}
function getConnPoint(nodeId, side) {
  const n = nodes.find(x => x.id === nodeId);
  if (!n) return { x: 0, y: 0 };
  switch (side) {
    case 'top': return { x: n.x + 150, y: n.y };
    case 'bottom': return { x: n.x + 150, y: n.y + 90 };
    case 'left': return { x: n.x, y: n.y + 45 };
    case 'right': return { x: n.x + 300, y: n.y + 45 };
  }
  return { x: n.x + 150, y: n.y + 45 };
}
function screenToWorld(sx, sy) {
  return { x: (sx - panX) / zoom, y: (sy - panY) / zoom };
}

// ═══════════════════════════════════════════
//  TABS
// ═══════════════════════════════════════════
document.querySelectorAll('#tab-bar button').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#tab-bar button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const tab = btn.dataset.tab;
    document.getElementById('toolbar').classList.toggle('visible', tab === 'map');
    document.getElementById('canvas-wrap').style.display = tab === 'map' ? 'block' : 'none';
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
    const panel = document.getElementById('panel-' + tab);
    if (panel) panel.classList.add('active');
    if (tab === 'map' && nodes.length === 0) loadMap();
    if (tab === 'certs') refreshCerts();
  });
});

// ═══════════════════════════════════════════
//  API
// ═══════════════════════════════════════════
async function loadMap() {
  try {
    const res = await fetch('/api/map/export');
    const data = await res.json();
    nodes = data.nodes || [];
    links = data.links || [];
    loadViewport();
    renderAll();
    showStatus('Карта загружена', true);
  } catch (e) {
    showStatus('Ошибка загрузки карты: ' + e.message, false);
    renderAll();
  }
}

let _saveTimer = null;
async function saveMap() {
  clearTimeout(_saveTimer);
  _saveTimer = setTimeout(async () => {
    try {
      await fetch('/api/map/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nodes, links }),
      });
      showStatus('Сохранено ✓', true);
    } catch (e) {
      showStatus('Ошибка сохранения: ' + e.message, false);
    }
  }, 300);
}

// ═══════════════════════════════════════════
//  RENDER
// ═══════════════════════════════════════════
function renderAll() {
  renderNodes();
  renderLinks();
  updateViewport();
  updateMinimap();
}

function updateViewport() {
  canvas.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
  canvas.style.transformOrigin = '0 0';
}

function renderNodes() {
  canvas.querySelectorAll('.node-card').forEach(el => el.remove());
  nodes.forEach(n => {
    const el = document.createElement('div');
    el.className = 'node-card' + (selectedNodeId === n.id ? ' selected' : '');
    el.dataset.id = n.id;
    el.style.left = snap(n.x) + 'px';
    el.style.top = snap(n.y) + 'px';
    el.style.borderColor = NODE_COLORS[n.type] || '#4a90d9';
    const icon = ICONS[n.type] || ICONS.other;
    el.innerHTML = `
      <div class='node-header'>
        <span class='icon'>${icon}</span>
        <span>${esc(n.label)}</span>
        ${n.is_lh ? '<span class="lh-badge">🗼 LH</span>' : ''}
        ${n.is_relay ? '<span class="relay-badge">📡 RLY</span>' : ''}
      </div>
      <div class="node-body"><span class="ip-col"><span class="ip-label">v4</span><span>${n.ip_nebula || '—'}</span>${n.port_nebula ? '<span class="ip-port">:' + n.port_nebula + '</span>' : ''}</span></div>
      <div class="node-body"><span class="ip-col"><span class="ip-label">v6</span><span>${n.ipv6_nebula || '—'}</span></span></div>
      <div class="node-body"><span class="ip-col"><span class="ip-label">pub</span><span>${n.ip_public || '—'}</span></span></div>
      <div class="node-actions">
        <button class="edit" onclick="event.stopPropagation(); openEditNode('${n.id}')" title="Редактировать">✏</button>
        <button class="del" onclick="event.stopPropagation(); deleteNode('${n.id}')" title="Удалить">✕</button>
      </div>
      <div class="conn-dot top" data-side="top" data-node="${n.id}"></div>
      <div class="conn-dot bottom" data-side="bottom" data-node="${n.id}"></div>
      <div class="conn-dot left" data-side="left" data-node="${n.id}"></div>
      <div class="conn-dot right" data-side="right" data-node="${n.id}"></div>
    `;
    el.addEventListener('mousedown', e => onNodeMouseDown(e, n));
    el.querySelectorAll('.conn-dot').forEach(dot => {
      dot.addEventListener('mousedown', e => {
        e.stopPropagation();
        linkMode = true;
        linkSourceNode = n.id;
        linkSourceSide = dot.dataset.side;
        dot.style.background = '#fff';
        dot.style.transform = 'scale(2)';
        showStatus('Тяните к целевому узлу...', false);
      });
    });
    canvas.appendChild(el);
  });
}

function renderLinks() {
  svgLayer.innerHTML = '';
  links.forEach(link => {
    const src = getConnPoint(link.source, link.sourceSide || 'right');
    const tgt = getConnPoint(link.target, link.targetSide || 'left');
    const isDashed = link.type === 'wifi' || link.type === 'virtual';
    const color = LINK_COLORS[link.type] || '#27ae60';
    const dx = tgt.x - src.x, dy = tgt.y - src.y;
    const absDx = Math.abs(dx), absDy = Math.abs(dy);

    let cp1x = src.x, cp1y = src.y, cp2x = tgt.x, cp2y = tgt.y;
    if (absDx > absDy) {
      const offset = Math.max(40, absDy * 0.3);
      cp1x = src.x + dx * 0.4;
      cp1y = src.y + (link.sourceSide === 'top' ? -offset : link.sourceSide === 'bottom' ? offset : 0);
      cp2x = tgt.x - dx * 0.4;
      cp2y = tgt.y + (link.targetSide === 'top' ? -offset : link.targetSide === 'bottom' ? offset : 0);
    } else {
      const offset = Math.max(40, absDx * 0.3);
      cp1x = src.x + (link.sourceSide === 'left' ? -offset : link.sourceSide === 'right' ? offset : 0);
      cp1y = src.y + dy * 0.4;
      cp2x = tgt.x + (link.targetSide === 'left' ? -offset : link.targetSide === 'right' ? offset : 0);
      cp2y = tgt.y - dy * 0.4;
    }
    const d = `M${src.x},${src.y} C${cp1x},${cp1y} ${cp2x},${cp2y} ${tgt.x},${tgt.y}`;

    const group = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    group.setAttribute('class', 'link-group');
    group.dataset.linkId = link.id;

    const hitPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    hitPath.setAttribute('d', d);
    hitPath.setAttribute('stroke', 'transparent');
    hitPath.setAttribute('stroke-width', '16');
    hitPath.setAttribute('fill', 'none');
    hitPath.setAttribute('pointer-events', 'stroke');
    hitPath.style.cursor = 'pointer';

    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('class', 'link-path');
    path.setAttribute('d', d);
    path.setAttribute('stroke', color);
    path.setAttribute('stroke-width', '3');
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke-dasharray', isDashed ? '8,6' : 'none');
    path.setAttribute('opacity', '0.8');
    path.setAttribute('pointer-events', 'none');

    group.appendChild(hitPath);
    group.appendChild(path);

    if (link.label) {
      const midX = (src.x + tgt.x) / 2, midY = (src.y + tgt.y) / 2;
      const labelEl = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      labelEl.setAttribute('x', midX);
      labelEl.setAttribute('y', midY - 6);
      labelEl.setAttribute('text-anchor', 'middle');
      labelEl.setAttribute('fill', color);
      labelEl.setAttribute('font-size', '11');
      labelEl.setAttribute('font-family', 'monospace');
      labelEl.setAttribute('pointer-events', 'none');
      labelEl.textContent = link.label;
      group.appendChild(labelEl);
    }

    hitPath.addEventListener('click', e => {
      e.stopPropagation();
      let px = e.clientX, py = e.clientY;
      if (px + 220 > window.innerWidth) px = window.innerWidth - 220;
      if (py + 100 > window.innerHeight) py = window.innerHeight - 100;
      linkPopup.style.left = px + 'px';
      linkPopup.style.top = py + 'px';
      linkPopup.classList.add('open');
      editingLink = link;
    });
    hitPath.addEventListener('dblclick', e => { e.stopPropagation(); editLink(); });

    const midX = (src.x + tgt.x) / 2, midY = (cp1y + cp2y) / 2;
    const delGroup = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    delGroup.setAttribute('class', 'link-del-btn');
    delGroup.style.cursor = 'pointer';

    const delBtn = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    delBtn.setAttribute('cx', midX); delBtn.setAttribute('cy', midY);
    delBtn.setAttribute('r', '12'); delBtn.setAttribute('fill', '#e94560');
    delBtn.setAttribute('stroke', '#fff'); delBtn.setAttribute('stroke-width', '2');
    delBtn.setAttribute('pointer-events', 'all');

    const delText = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    delText.setAttribute('x', midX); delText.setAttribute('y', midY + 4);
    delText.setAttribute('text-anchor', 'middle');
    delText.setAttribute('fill', '#fff'); delText.setAttribute('font-size', '14');
    delText.setAttribute('font-weight', 'bold');
    delText.setAttribute('pointer-events', 'none');
    delText.textContent = '✕';

    delGroup.addEventListener('click', e => {
      e.stopPropagation();
      links = links.filter(l => l.id !== link.id);
      saveMap(); renderAll(); showStatus('Связь удалена', true);
    });

    delGroup.appendChild(delBtn);
    delGroup.appendChild(delText);
    group.appendChild(delGroup);
    svgLayer.appendChild(group);
  });

  let defs = svgLayer.querySelector('defs');
  if (!defs) { defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs'); svgLayer.insertBefore(defs, svgLayer.firstChild); }
  defs.innerHTML = `
    <marker id="arrow-green" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
      <path d="M0,0 L8,3 L0,6 Z" fill="#27ae60" opacity="0.8"/>
    </marker>
    <marker id="arrow-blue" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
      <path d="M0,0 L8,3 L0,6 Z" fill="#2980b9" opacity="0.8"/>
    </marker>`;
}

function renderLinkPreview(mx, my) {
  if (!linkMode || !linkSourceNode) return;
  const src = getConnPoint(linkSourceNode, linkSourceSide);
  const wp = screenToWorld(mx, my);
  if (!linkPreviewLine) {
    linkPreviewLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    linkPreviewLine.setAttribute('stroke', '#e94560');
    linkPreviewLine.setAttribute('stroke-width', '2');
    linkPreviewLine.setAttribute('stroke-dasharray', '6,4');
    linkPreviewLine.setAttribute('opacity', '0.6');
    svgLayer.appendChild(linkPreviewLine);
  }
  linkPreviewLine.setAttribute('x1', src.x);
  linkPreviewLine.setAttribute('y1', src.y);
  linkPreviewLine.setAttribute('x2', wp.x);
  linkPreviewLine.setAttribute('y2', wp.y);
}

function clearLinkPreview() {
  if (linkPreviewLine) { linkPreviewLine.remove(); linkPreviewLine = null; }
  if (linkSourceNode) {
    document.querySelectorAll(`.conn-dot[data-node="${linkSourceNode}"]`).forEach(d => {
      d.style.background = ''; d.style.transform = '';
    });
  }
  linkMode = false; linkSourceNode = null; linkSourceSide = null;
  hideLinkTypePicker();
}

// ═══════════════════════════════════════════
//  MINIMAP
// ═══════════════════════════════════════════
function updateMinimap() {
  const mc = minimapCanvas, mw = 180, mh = 120;
  mc.width = mw; mc.height = mh;
  minimapCtx.clearRect(0, 0, mw, mh);
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  nodes.forEach(n => {
    minX = Math.min(minX, n.x); minY = Math.min(minY, n.y);
    maxX = Math.max(maxX, n.x + 300); maxY = Math.max(maxY, n.y + 90);
  });
  if (minX === Infinity) { minX = -200; minY = -200; maxX = 200; maxY = 200; }
  const pad = 20, rangeX = maxX - minX + pad * 2 || 1, rangeY = maxY - minY + pad * 2 || 1;
  const scale = Math.min(mw / rangeX, mh / rangeY);
  const offX = (mw - rangeX * scale) / 2, offY = (mh - rangeY * scale) / 2;
  function toMM(wx, wy) { return { x: (wx - minX + pad) * scale + offX, y: (wy - minY + pad) * scale + offY }; }
  links.forEach(link => {
    const s = toMM(getConnPoint(link.source, link.sourceSide || 'right').x, getConnPoint(link.source, link.sourceSide || 'right').y);
    const t = toMM(getConnPoint(link.target, link.targetSide || 'left').x, getConnPoint(link.target, link.targetSide || 'left').y);
    minimapCtx.strokeStyle = LINK_COLORS[link.type] || '#27ae60';
    minimapCtx.lineWidth = 1;
    minimapCtx.beginPath(); minimapCtx.moveTo(s.x, s.y); minimapCtx.lineTo(t.x, t.y); minimapCtx.stroke();
  });
  nodes.forEach(n => {
    const p = toMM(n.x, n.y);
    minimapCtx.fillStyle = NODE_COLORS[n.type] || '#4a90d9';
    minimapCtx.fillRect(p.x, p.y, Math.max(4, 300 * scale), Math.max(2, 90 * scale));
  });
  const wSize = wrap.getBoundingClientRect(), vw = wSize.width / zoom, vh = wSize.height / zoom;
  const vt = { x: -panX / zoom, y: -panY / zoom };
  const tl = toMM(vt.x, vt.y), br = toMM(vt.x + vw, vt.y + vh);
  minimapCtx.strokeStyle = '#e94560';
  minimapCtx.lineWidth = 1.5;
  minimapCtx.strokeRect(tl.x, tl.y, br.x - tl.x, br.y - tl.y);
}

// ═══════════════════════════════════════════
//  MOUSE EVENTS
// ═══════════════════════════════════════════
function onNodeMouseDown(e, node) {
  if (linkMode || e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  const wp = screenToWorld(e.clientX, e.clientY);
  dragNode = node;
  dragOffX = wp.x - node.x;
  dragOffY = wp.y - node.y;
  const el = canvas.querySelector(`.node-card[data-id="${node.id}"]`);
  if (el) el.classList.add('dragging');
  selectedNodeId = node.id;
  renderAll();
}

wrap.addEventListener('mousedown', e => {
  if (e.button === 2 || linkMode || e.target.closest('.node-card')) return;
  panStart = { x: e.clientX - panX, y: e.clientY - panY };
  isPanning = true;
  selectedNodeId = null;
  renderAll();
});

document.addEventListener('mousemove', e => {
  if (linkMode) { renderLinkPreview(e.clientX, e.clientY); return; }
  if (isPanning && panStart) {
    panX = e.clientX - panStart.x; panY = e.clientY - panStart.y;
    updateViewport(); updateMinimap(); return;
  }
  if (dragNode) {
    const wp = screenToWorld(e.clientX, e.clientY);
    const nx = snap(Math.max(0, wp.x - dragOffX)), ny = snap(Math.max(0, wp.y - dragOffY));
    dragNode.x = nx; dragNode.y = ny;
    const el = canvas.querySelector(`.node-card[data-id="${dragNode.id}"]`);
    if (el) { el.style.left = nx + 'px'; el.style.top = ny + 'px'; }
    renderLinks(); updateMinimap();
  }
});

document.addEventListener('mouseup', e => {
  if (linkMode) {
    const target = e.target.closest('.conn-dot') || e.target.closest('.node-card');
    if (target) {
      const targetId = target.dataset.node || target.dataset.id;
      if (targetId && targetId !== linkSourceNode) {
        const sourceSide = linkSourceSide;
        const targetEl = e.target.closest('.conn-dot');
        let targetSide = targetEl ? targetEl.dataset.side : null;
        if (!targetEl) {
          const tgt = nodes.find(x => x.id === targetId);
          if (tgt && tgt.x !== undefined) {
            const srcPt = getConnPoint(linkSourceNode, linkSourceSide || 'right');
            const dx = tgt.x + 150 - srcPt.x, dy = tgt.y + 45 - srcPt.y;
            targetSide = Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : (dy > 0 ? 'bottom' : 'top');
          }
        }
        if (!targetSide) targetSide = 'left';
        links.push({
          id: crypto.randomUUID(), source: linkSourceNode, target: targetId,
          sourceSide, targetSide, type: currentLinkType, label: '', details: '',
          created_at: new Date().toISOString(),
        });
        saveMap(); renderAll(); showStatus('Связь создана', true);
      }
    }
    clearLinkPreview(); return;
  }
  isPanning = false; panStart = null;
  if (dragNode) {
    const el = canvas.querySelector(`.node-card[data-id="${dragNode.id}"]`);
    if (el) el.classList.remove('dragging');
    saveMap(); dragNode = null;
  }
  saveViewport();
});

wrap.addEventListener('wheel', e => {
  e.preventDefault();
  const rect = wrap.getBoundingClientRect(), mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const oldZoom = zoom;
  zoom = Math.max(0.2, Math.min(3, zoom * (e.deltaY > 0 ? 0.9 : 1.1)));
  panX = mx - (mx - panX) * (zoom / oldZoom);
  panY = my - (my - panY) * (zoom / oldZoom);
  updateViewport(); updateMinimap(); saveViewport();
}, { passive: false });

wrap.addEventListener('contextmenu', e => {
  e.preventDefault();
  linkPopup.classList.remove('open'); nodePopup.classList.remove('open');
  const nodeEl = e.target.closest('.node-card');
  if (nodeEl) {
    selectedNodeId = nodeEl.dataset.id;
    nodePopupNode = nodes.find(n => n.id === selectedNodeId);
    nodePopup.style.left = Math.min(e.clientX, window.innerWidth - 200) + 'px';
    nodePopup.style.top = Math.min(e.clientY, window.innerHeight - 150) + 'px';
    nodePopup.classList.add('open');
    renderAll();
  }
});
document.addEventListener('click', e => {
  if (e.target.closest('.link-popup') || e.target.closest('.node-popup') || e.target.closest('.link-type-picker')) return;
  linkPopup.classList.remove('open'); nodePopup.classList.remove('open');
});

// ═══════════════════════════════════════════
//  LINK TYPE PICKER
// ═══════════════════════════════════════════
if (linkTypePicker) {
  linkTypePicker.addEventListener('click', e => {
    const btn = e.target.closest('.lt-btn');
    if (btn) pickLinkType(btn.dataset.type);
  });
}

function startLinkMode() {
  if (nodes.length < 2) { showStatus('Нужно минимум 2 узла', false); return; }
  currentLinkType = 'physical';
  updateLinkTypePicker(); showLinkTypePicker();
  showStatus('Тяни от коннектора (🔴) к целевому узлу', false);
}
function showLinkTypePicker() {
  if (!linkTypePicker) return;
  linkTypePicker.style.left = '50%'; linkTypePicker.style.top = 'auto';
  linkTypePicker.style.transform = 'translateX(-50%)'; linkTypePicker.style.bottom = '60px';
  linkTypePicker.classList.add('open'); updateLinkTypePicker();
}
function hideLinkTypePicker() {
  if (linkTypePicker) linkTypePicker.classList.remove('open');
}
function updateLinkTypePicker() {
  if (!linkTypePicker) return;
  linkTypePicker.querySelectorAll('.lt-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.type === currentLinkType);
  });
}
function pickLinkType(type) { currentLinkType = type; updateLinkTypePicker(); }

// ═══════════════════════════════════════════
//  NODE CRUD
// ═══════════════════════════════════════════
function openAddNode() {
  editingNode = null;
  document.getElementById('node-modal-title').textContent = 'Новый узел';
  document.getElementById('nm-label').value = '';
  document.getElementById('nm-type').value = 'server';
  document.getElementById('nm-ip-nebula').value = '';
  document.getElementById('nm-ipv6-nebula').value = '';
  document.getElementById('nm-groups').value = '';
  document.getElementById('nm-port-nebula').value = '';
  document.getElementById('nm-is-lh').checked = false;
  document.getElementById('nm-ip-public').value = '';
  document.getElementById('nm-ip-local').value = '';
  document.getElementById('nm-ssh-target').value = '';
  document.getElementById('nm-desc').value = '';
  document.getElementById('node-modal').classList.add('open');
  document.getElementById('nm-label').focus();
}

function openEditNode(id) {
  const n = nodes.find(x => x.id === id);
  if (!n) return;
  editingNode = n;
  document.getElementById('node-modal-title').textContent = 'Редактировать узел';
  document.getElementById('nm-label').value = n.label;
  document.getElementById('nm-type').value = n.type;
  document.getElementById('nm-ip-nebula').value = n.ip_nebula || '';
  document.getElementById('nm-ipv6-nebula').value = n.ipv6_nebula || '';
  document.getElementById('nm-groups').value = (n.groups || []).join(',');
  document.getElementById('nm-port-nebula').value = n.port_nebula || '';
  document.getElementById('nm-is-lh').checked = !!n.is_lh;
  document.getElementById('nm-ip-public').value = n.ip_public || '';
  document.getElementById('nm-ip-local').value = n.ip_local || '';
  document.getElementById('nm-ssh-target').value = n.ssh_target || '';
  document.getElementById('nm-desc').value = n.desc || '';
  document.getElementById('node-modal').classList.add('open');
  document.getElementById('nm-label').focus();
}

function closeNodeModal() {
  document.getElementById('node-modal').classList.remove('open');
  editingNode = null;
}

function saveNodeModal() {
  const label = document.getElementById('nm-label').value.trim() || 'Без названия';
  const type = document.getElementById('nm-type').value;
  const ip_nebula = document.getElementById('nm-ip-nebula').value.trim();
  const ipv6_nebula = document.getElementById('nm-ipv6-nebula').value.trim();
  const groups_str = document.getElementById('nm-groups').value.trim();
  const is_lh = document.getElementById('nm-is-lh').checked;
  const port_nebula = document.getElementById('nm-port-nebula').value.trim();
  const ip_public = document.getElementById('nm-ip-public').value.trim();
  const ip_local = document.getElementById('nm-ip-local').value.trim();
  const ssh_target = document.getElementById('nm-ssh-target').value.trim();
  const desc = document.getElementById('nm-desc').value.trim();

  if (editingNode) {
    editingNode.label = label; editingNode.type = type;
    editingNode.ip_nebula = ip_nebula; editingNode.ipv6_nebula = ipv6_nebula;
    editingNode.groups = groups_str ? groups_str.split(',').map(s => s.trim()).filter(Boolean) : [];
    editingNode.port_nebula = port_nebula; editingNode.is_lh = is_lh;
    editingNode.ip_public = ip_public; editingNode.ip_local = ip_local;
    editingNode.ssh_target = ssh_target; editingNode.desc = desc;
    showStatus('Узел обновлён', true);
  } else {
    const wSize = wrap.getBoundingClientRect();
    const cx = (wSize.width / 2 - panX) / zoom - 150;
    const cy = (wSize.height / 2 - panY) / zoom - 45;
    const newNode = {
      id: crypto.randomUUID(), label, type,
      ip_nebula, ipv6_nebula,
      groups: groups_str ? groups_str.split(',').map(s => s.trim()).filter(Boolean) : [],
      port_nebula, is_lh, ip_public, ip_local, ssh_target, desc,
      x: snap(cx), y: snap(cy),
      color: NODE_COLORS[type] || '#4a90d9',
      created_at: new Date().toISOString(),
    };
    nodes.push(newNode);
    editingNode = newNode;
    showStatus('Узел создан', true);
  }
  closeNodeModal(); saveMap(); renderAll();
}

function deleteNode(id) {
  const n = nodes.find(x => x.id === id);
  if (!n) return;
  if (!confirm(`Удалить узел "${n.label}" и все связанные связи?`)) return;
  nodes = nodes.filter(x => x.id !== id);
  links = links.filter(l => l.source !== id && l.target !== id);
  selectedNodeId = null; saveMap(); renderAll();
  showStatus('Узел удалён', true);
}

function editNodeFromPopup() {
  nodePopup.classList.remove('open');
  if (!nodePopupNode) return;
  openEditNode(nodePopupNode.id);
}

function deleteNodeFromPopup() {
  nodePopup.classList.remove('open');
  if (!nodePopupNode) return;
  deleteNode(nodePopupNode.id);
}

// ═══════════════════════════════════════════
//  LINK CRUD
// ═══════════════════════════════════════════
function editLink() {
  linkPopup.classList.remove('open');
  if (!editingLink) return;
  const n1 = nodes.find(n => n.id === editingLink.source);
  const n2 = nodes.find(n => n.id === editingLink.target);
  document.getElementById('link-modal-title').textContent = `Связь: ${n1?.label || '?'} ↔ ${n2?.label || '?'}`;
  document.getElementById('lm-type').value = editingLink.type;
  document.getElementById('lm-label').value = editingLink.label || '';
  document.getElementById('lm-details').value = editingLink.details || '';
  document.getElementById('link-modal').classList.add('open');
}

function closeLinkModal() {
  document.getElementById('link-modal').classList.remove('open');
  editingLink = null;
}

function saveLinkModal() {
  if (!editingLink) return;
  editingLink.type = document.getElementById('lm-type').value;
  editingLink.label = document.getElementById('lm-label').value.trim();
  editingLink.details = document.getElementById('lm-details').value.trim();
  closeLinkModal(); saveMap(); renderAll();
  showStatus('Связь обновлена', true);
}

function deleteLink() {
  linkPopup.classList.remove('open');
  if (!editingLink) return;
  const n1 = nodes.find(n => n.id === editingLink.source);
  const n2 = nodes.find(n => n.id === editingLink.target);
  if (!confirm(`Удалить связь ${n1?.label || '?'} → ${n2?.label || '?'}`)) return;
  links = links.filter(l => l.id !== editingLink.id);
  editingLink = null; saveMap(); renderAll();
  showStatus('Связь удалена', true);
}

// ═══════════════════════════════════════════
//  ZOOM / PAN
// ═══════════════════════════════════════════
function zoomIn() {
  const oldZoom = zoom; zoom = Math.min(3, zoom * 1.2);
  const wSize = wrap.getBoundingClientRect();
  panX = wSize.width / 2 - (wSize.width / 2 - panX) * (zoom / oldZoom);
  panY = wSize.height / 2 - (wSize.height / 2 - panY) * (zoom / oldZoom);
  updateViewport(); updateMinimap(); saveViewport();
}
function zoomOut() {
  const oldZoom = zoom; zoom = Math.max(0.2, zoom / 1.2);
  const wSize = wrap.getBoundingClientRect();
  panX = wSize.width / 2 - (wSize.width / 2 - panX) * (zoom / oldZoom);
  panY = wSize.height / 2 - (wSize.height / 2 - panY) * (zoom / oldZoom);
  updateViewport(); updateMinimap(); saveViewport();
}
function resetView() {
  panX = 0; panY = 0; zoom = 1;
  updateViewport(); updateMinimap(); saveViewport();
}

// ═══════════════════════════════════════════
//  EXPORT / IMPORT
// ═══════════════════════════════════════════
function exportMap() {
  const data = JSON.stringify({ nodes, links }, null, 2);
  const blob = new Blob([data], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = 'nebula-map-' + new Date().toISOString().slice(0, 10) + '.json';
  a.click(); URL.revokeObjectURL(url);
  showStatus('Карта экспортирована', true);
}

function importMap(event) {
  const file = event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = e => {
    try {
      const data = JSON.parse(e.target.result);
      nodes = data.nodes || []; links = data.links || [];
      saveMap(); renderAll(); showStatus('Карта импортирована', true);
    } catch { showStatus('Ошибка чтения файла', false); }
  };
  reader.readAsText(file); event.target.value = '';
}

async function exportNebulaConfig() {
  showStatus('Экспорт в nebula-config...', false);
  try {
    const res = await fetch('/api/config/generate');
    const data = await res.json();
    if (data.errors && data.errors.length > 0) {
      showStatus('Ошибки: ' + data.errors.join('; '), false);
    } else {
      showStatus('Конфиги сгенерированы ✓', true);
    }
  } catch (e) { showStatus('Ошибка экспорта: ' + e.message, false); }
}

// ═══════════════════════════════════════════
//  CONFIG PANEL
// ═══════════════════════════════════════════
async function loadConfigEditor() {
  try {
    const res = await fetch('/api/config');
    currentConfigData = await res.json();
    document.getElementById('config-editor').value = JSON.stringify(currentConfigData, null, 2);
    showStatus('Конфиг загружен', true);
  } catch (e) {
    showStatus('Ошибка загрузки: ' + e.message, false);
  }
}

async function saveConfigEditor() {
  const text = document.getElementById('config-editor').value;
  try {
    const data = JSON.parse(text);
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    if (res.ok) {
      showStatus('Конфиг сохранён ✓', true);
      await loadMap();
    } else {
      const err = await res.json();
      showStatus('Ошибка: ' + err.detail, false);
    }
  } catch (e) {
    showStatus('Невалидный JSON: ' + e.message, false);
  }
}

async function validateConfig() {
  const text = document.getElementById('config-editor').value;
  try {
    const data = JSON.parse(text);
    const res = await fetch('/api/config/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const result = await res.json();
    if (result.valid) {
      showStatus('Конфиг валиден ✓', true);
    } else {
      showStatus('Ошибка валидации: ' + result.error, false);
    }
  } catch (e) {
    showStatus('Невалидный JSON', false);
  }
}

async function generateConfigs() {
  showStatus('Генерация конфигов...', false);
  try {
    const res = await fetch('/api/config/generate', { method: 'POST' });
    const data = await res.json();
    if (data.errors && data.errors.length > 0) {
      showStatus('Ошибки: ' + data.errors.join('; '), false);
    } else {
      showStatus('Конфиги сгенерированы ✓', true);
    }
  } catch (e) {
    showStatus('Ошибка: ' + e.message, false);
  }
}

// ═══════════════════════════════════════════
//  CERTS PANEL
// ═══════════════════════════════════════════
async function refreshCerts() {
  const el = document.getElementById('certs-status');
  el.innerHTML = '<p>Загрузка...</p>';
  try {
    const res = await fetch('/api/certs/status');
    const data = await res.json();
    if (data.error) { el.innerHTML = '<p class="badge badge-red">' + data.error + '</p>'; return; }

    let html = '<h3>CA сертификат</h3>';
    if (data.ca && data.ca.notAfter) {
      html += `<table><tr><td>Не истекает</td><td>${esc(data.ca.notAfter)}</td></tr></table>`;
    } else {
      html += '<p class="badge badge-yellow">CA не сгенерирован</p>';
    }

    html += '<h3 style="margin-top:20px">Сертификаты узлов</h3>';
    if (data.hosts && data.hosts.length > 0) {
      html += `<table><tr><th>Узел</th><th>Имя</th><th>Осталось дней</th><th>Статус</th></tr>`;
      data.hosts.forEach(h => {
        let badge = 'badge-green';
        if (h.expired) badge = 'badge-red';
        else if (h.expiring_soon) badge = 'badge-yellow';
        html += `<tr>
          <td>${esc(h.node)}</td><td>${esc(h.name)}</td>
          <td>${h.daysLeft ?? '—'}</td>
          <td><span class="badge ${badge}">${h.expired ? 'Истёк' : h.expiring_soon ? 'Скоро истечёт' : 'OK'}</span></td>
        </tr>`;
      });
      html += '</table>';
    } else {
      html += '<p class="badge badge-blue">Нет сертификатов</p>';
    }
    el.innerHTML = html;
  } catch (e) {
    el.innerHTML = '<p class="badge badge-red">Ошибка: ' + esc(e.message) + '</p>';
  }
}

async function generateCA() {
  showStatus('Генерация CA...', false);
  try {
    const res = await fetch('/api/certs/generate-ca', { method: 'POST' });
    const data = await res.json();
    if (data.ok) { showStatus('CA сгенерирован ✓', true); refreshCerts(); }
    else showStatus('Ошибка: ' + data.detail, false);
  } catch (e) { showStatus('Ошибка: ' + e.message, false); }
}

async function generateHostCerts() {
  showStatus('Генерация сертификатов узлов...', false);
  try {
    const res = await fetch('/api/certs/generate-host-certs', { method: 'POST' });
    const data = await res.json();
    const ok = (data.success || []).length;
    const fail = (data.failed || []).length;
    showStatus(`Готово: ${ok} OK, ${fail} ошибок`, fail === 0);
    refreshCerts();
  } catch (e) { showStatus('Ошибка: ' + e.message, false); }
}

async function downloadCA() {
  try {
    const res = await fetch('/api/certs/download-ca');
    const data = await res.json();
    if (data.download_url) {
      window.open(data.download_url, '_blank');
      showStatus('Скачивание CA...', true);
    }
  } catch (e) { showStatus('Ошибка: ' + e.message, false); }
}

// ═══════════════════════════════════════════
//  DEPLOY PANEL
// ═══════════════════════════════════════════
async function deployDryRun() {
  const el = document.getElementById('deploy-status');
  el.innerHTML = '<p>Проверка...</p>';
  try {
    const res = await fetch('/api/deploy/dry-run', { method: 'POST' });
    const data = await res.json();
    let html = '';
    if (data.would_deploy && data.would_deploy.length > 0) {
      html += '<h3>Будет развёрнуто</h3>';
      data.would_deploy.forEach(d => {
        html += `<div class="deploy-card"><h4>${esc(d.node)} → ${esc(d.host)}</h4>
          <p>Файлы: ${esc(d.files.join(', '))}</p>
          <p>Путь: ${esc(d.remote_path)}</p></div>`;
      });
    }
    if (data.would_skip && data.would_skip.length > 0) {
      html += '<h3>Будет пропущено</h3>';
      data.would_skip.forEach(s => {
        html += `<div class="deploy-card"><p>${esc(s.node)} — ${esc(s.reason)}</p></div>`;
      });
    }
    if (data.errors && data.errors.length > 0) {
      html += '<h3>Ошибки</h3>';
      data.errors.forEach(e => {
        html += `<div class="deploy-card"><p class="badge badge-red">${esc(e.node)}: ${esc(e.error)}</p></div>`;
      });
    }
    el.innerHTML = html || '<p>Нет узлов для деплоя</p>';
  } catch (e) {
    el.innerHTML = '<p class="badge badge-red">Ошибка: ' + esc(e.message) + '</p>';
  }
}

async function deployPush() {
  const el = document.getElementById('deploy-status');
  el.innerHTML = '<p>Деплой...</p>';
  try {
    const res = await fetch('/api/deploy/push', { method: 'POST' });
    const data = await res.json();
    let html = '';
    if (data.deployed && data.deployed.length > 0) {
      html += '<h3>Успешно</h3>';
      data.deployed.forEach(d => {
        html += `<div class="deploy-card"><h4 class="badge badge-green">${esc(d.node)}</h4>
          <pre>${esc(JSON.stringify(d.output, null, 2))}</pre></div>`;
      });
    }
    if (data.failed && data.failed.length > 0) {
      html += '<h3>Ошибки</h3>';
      data.failed.forEach(f => {
        html += `<div class="deploy-card"><p class="badge badge-red">${esc(f.node)}: ${esc(f.error)}</p></div>`;
      });
    }
    el.innerHTML = html || '<p>Нет узлов для деплоя</p>';
  } catch (e) {
    el.innerHTML = '<p class="badge badge-red">Ошибка: ' + esc(e.message) + '</p>';
  }
}

async function refreshInventory() {
  try {
    const res = await fetch('/api/ansible-inventory');
    const data = await res.json();
    const el = document.getElementById('deploy-status');
    el.innerHTML = `<h3>Ansible Inventory</h3><pre>${esc(JSON.stringify(data, null, 2))}</pre>
      <button onclick="document.getElementById('inv-win').show()" style="margin-top:8px">Открыть в новом окне</button>
      <iframe id="inv-win" style="display:none;width:100%;height:400px;border:1px solid #444;border-radius:8px;margin-top:8px"
        srcdoc="${esc('<pre>' + esc(JSON.stringify(data, null, 2)) + '</pre>')}"
        sandbox="allow-same-origin"></iframe>`;
    showStatus('Inventory обновлён', true);
  } catch (e) { showStatus('Ошибка: ' + e.message, false); }
}

// ═══════════════════════════════════════════
//  KEYBOARD
// ═══════════════════════════════════════════
document.addEventListener('keydown', e => {
  if (document.querySelector('.modal-overlay.open')) return;
  if ((e.key === 'Delete' || e.key === 'Backspace') && selectedNodeId && !e.target.closest('input,textarea,select')) {
    deleteNode(selectedNodeId);
  }
  if (e.key === 'Escape') {
    closeLinkModal(); closeNodeModal(); clearLinkPreview();
    document.getElementById('net-settings-modal').classList.remove('open');
  }
});

// ═══════════════════════════════════════════
//  INIT
// ═══════════════════════════════════════════
window.addEventListener('load', loadMap);

// ─────────────────────────────────────────────
//  SHUTDOWN
// ─────────────────────────────────────────────
async function shutdownApp() {
  if (!confirm('Завершить сервер?')) return;
  try {
    await fetch('/api/shutdown', { method: 'POST' });
    document.body.innerHTML = '<h1 style="color:#eee;text-align:center;margin-top:40vh">Сервер остановлен</h1>';
  } catch {
    document.body.innerHTML = '<h1 style="color:#eee;text-align:center;margin-top:40vh">Сервер остановлен</h1>';
  }
}

// ─────────────────────────────────────────────
//  NETWORK SETTINGS
// ─────────────────────────────────────────────
let currentNetSettings = null;

async function openNetSettings() {
  try {
    const res = await fetch('/api/config');
    currentNetSettings = await res.json();
    document.getElementById('ns-net-name').value = currentNetSettings['net-name'] || '';
    document.getElementById('ns-dev').value = currentNetSettings['dev'] || 'nebula1';
    document.getElementById('ns-ca-pem').value = currentNetSettings['ca_pem'] || '';
    document.getElementById('ns-in-pub').value = currentNetSettings['in_pub'] || '';
    document.getElementById('net-settings-modal').classList.add('open');
  } catch (e) {
    showStatus('Ошибка загрузки настроек: ' + e.message, false);
  }
}

function closeNetSettings() {
  document.getElementById('net-settings-modal').classList.remove('open');
  currentNetSettings = null;
}

async function saveNetSettings() {
  if (!currentNetSettings) return;
  currentNetSettings['net-name'] = document.getElementById('ns-net-name').value.trim();
  currentNetSettings['dev'] = document.getElementById('ns-dev').value.trim();
  currentNetSettings['ca_pem'] = document.getElementById('ns-ca-pem').value.trim();
  currentNetSettings['in_pub'] = document.getElementById('ns-in-pub').value.trim();

  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(currentNetSettings),
    });
    if (res.ok) {
      showStatus('Настройки сохранены ✓', true);
      closeNetSettings();
    } else {
      const err = await res.json();
      showStatus('Ошибка: ' + err.detail, false);
    }
  } catch (e) {
    showStatus('Ошибка: ' + e.message, false);
  }
}
