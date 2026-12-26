// Polyfill: crypto.randomUUID() недоступен в non-secure context (HTTP без localhost)
if (typeof crypto !== 'undefined' && !crypto.randomUUID) {
  crypto.randomUUID = function() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  };
}

// Глобальный порт маяка для авто-подстановки
let _LH_PORT = "";/* global localStorage */

// ═══════════════════════════════════════════
//  CONSTANTS
// ═══════════════════════════════════════════
const FOCUS_DELAY_MS = 100;  // задержка фокуса в модалках
const PING_INTERVAL_MS = 30000;  // интервал пинга узлов (дефолт 30 сек = 30000 мс)
const TOOLTIP_DELAY_MS = 150;  // задержка показа tooltip
const MS_PER_DAY = 1000 * 60 * 60 * 24;  // миллисекунды в сутках

// ═══════════════════════════════════════════
//  STATE
// ═══════════════════════════════════════════
let nodes = [];
let accessLinks = []; // связи-доступа (верхний уровень конфига config["access_links"])
let cloud = { x: 0, y: 0, name: 'Internet', visible: false };
let dragCloud = false, cloudDragOffX = 0, cloudDragOffY = 0;

// Transliteration Cyrillic → Latin
// ── API Token ──
const API_TOKEN_STORAGE = 'nebula_api_token';
function getToken() {
  return sessionStorage.getItem(API_TOKEN_STORAGE) || '';
}
function setToken(token) {
  if (token) { sessionStorage.setItem(API_TOKEN_STORAGE, token); }
}

// ── вкладки сетей (super) + scoped URL ──
// SUPER видит вкладки;ACTIVE_NETWORK — выбранная сеть ('default' = старые пути,
// сервер сам скоупит: super→default, admin сети→его сеть). Префикс /api/net/<name>/
// включается только когда супер-админ явно выбрал НЕ-default вкладку.
let ACTIVE_NETWORK = 'default';
let NETWORK_LIST = [];
// Отображаемые имена сетей (net-name из конфига каждой сети). Требование
// пользователя 2026-12-12: ВСЕ кнопки переключения сетей показывают ИМЯ СЕТИ,
// которое она показывает; «default» как надпись — нет. Ключ — внутреннее имя.
let NET_NAMES = {};
const SERVER_LEVEL_PREFIXES = ['/api/networks', '/api/tokens', '/api/env/', '/api/shutdown', '/api/auth/rotate', '/api/backup/', '/api/ansible-inventory', '/api/settings'];
function scopedUrl(url) {
  if (!url.startsWith('/api/')) return url;
  if (SERVER_LEVEL_PREFIXES.some(p => url.startsWith(p))) return url;
  // url уже начинается с '/api/' — отрезаем префикс и вставляем /api/net/<сеть>
  if (ACTIVE_NETWORK && ACTIVE_NETWORK !== 'default') return '/api/net/' + ACTIVE_NETWORK + url.slice(4);
  return url;
}

// ── Token-aware fetch ──
async function apiFetch(url, options = {}) {
  url = scopedUrl(url);
  const token = getToken();
  const headers = { ...options.headers };
  if (token) { headers['X-API-Token'] = token; }
  if (!headers['Content-Type'] && options.body) { headers['Content-Type'] = 'application/json'; }
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    clearToken();
    showStatus('Session expired — enter token', false);
    openTokenModal();
    throw new Error('Unauthorized');
  }
  return res;
}

// ── Token Modal ──
function openTokenModal() {
  document.getElementById('token-modal').classList.add('open');
  document.getElementById('token-error').textContent = '';
  document.getElementById('token-input').value = '';
  setTimeout(() => document.getElementById('token-input').focus(), FOCUS_DELAY_MS);
}
function closeTokenModal() {
  document.getElementById('token-modal').classList.remove('open');
}
function submitToken() {
  const token = document.getElementById('token-input').value.trim();
  const errEl = document.getElementById('token-error');
  if (!token) {
    errEl.textContent = 'Token is required';
    return;
  }
  errEl.textContent = '';
  setToken(token);
  closeTokenModal();
  showStatus('Token saved ✓', true);
  location.reload();
}

// ── Server role: админ сети видит маяк read-only ──
// Роль приходит с сервера (GET /api/networks → {role}); скрытие кнопок —
// только косметика, принуждение выполняется на бэкенде.
let SERVER_ROLE = 'super';
let BLOCKED_NETS = []; // заблокированные сети (GET /api/networks → blocked)
async function loadServerRole() {
  try {
    const res = await apiFetch('/api/networks');
    if (res.ok) {
      const d = await res.json();
      SERVER_ROLE = (d && d.role === 'network') ? 'network' : 'super';
      NETWORK_LIST = (d && Array.isArray(d.networks)) ? d.networks : [];
      NET_NAMES = (d && d.net_names && typeof d.net_names === 'object') ? d.net_names : {};
      BLOCKED_NETS = (d && Array.isArray(d.blocked)) ? d.blocked : [];
    }
  } catch (e) { /* 401 обрабатывает apiFetch */ }
  renderNetTabs();
  if (typeof nodes !== 'undefined' && nodes.length) renderNodes();
}

// ── панель вкладок сетей (только super; без эмодзи) ──
// ALLOW_NETWORKS_FLAG — состояние флага .env ALLOW_NETWORKS.
// renderNetTabs перерисовывает кнопку при переключении сетей, поэтому гейт
// флага живёт здесь (иначе renderNetTabs вернул бы скрытую кнопку).
let ALLOW_NETWORKS_FLAG = true;
function renderNetTabs() {
  const row = document.getElementById('net-tabs-row');
  const btn = document.getElementById('btn-networks');
  const networkNameEl = document.getElementById('network-name-overlay');
  if (!row) return;
  if (SERVER_ROLE !== 'super') {
    row.style.display = 'none';
    if (btn) btn.style.display = 'none';
    if (networkNameEl) networkNameEl.textContent = '';
    updateCaRotateButtonVisibility();
    return;
  }
  updateCaRotateButtonVisibility();
  row.style.display = 'flex';
  if (btn) btn.style.display = ALLOW_NETWORKS_FLAG ? '' : 'none';
  const nets = NETWORK_LIST.includes('default') ? NETWORK_LIST : ['default'].concat(NETWORK_LIST);
  // Метка кнопки = ИМЯ СЕТИ (net-name), которое она показывает; не внутренний
  // идентификатор. esc() — net-name приходит из пользовательского конфига.
  // имена сетей в onclick-атрибутах не экранируются — это безопасно,
  // только пока validate_network_name (config/security.py) режет кавычки в именах.
  row.innerHTML = nets.map(n =>
    '<button class="net-tab' + (n === ACTIVE_NETWORK ? ' active' : '') + '" onclick="setActiveNetwork(\'' + n + '\')">' + esc(NET_NAMES[n] || n) + '</button>'
  ).join('');
  // Название текущей сети НА КАРТЕ (крупный оверлей сверху по центру)
  if (networkNameEl) {
    const currentName = NET_NAMES[ACTIVE_NETWORK] || ACTIVE_NETWORK;
    networkNameEl.textContent = currentName;
  }
}

function setActiveNetwork(name) {
  if (ACTIVE_NETWORK === name) return;
  ACTIVE_NETWORK = name;
  renderNetTabs();
  loadMap();
}

// ── модалка «Networks» (только super) ──
function openNetworksModal() {
  document.getElementById('net-token-once').style.display = 'none';
  document.getElementById('networks-modal').classList.add('open');
  refreshNetworksModal();
}
function closeNetworksModal() {
  document.getElementById('networks-modal').classList.remove('open');
}
async function refreshNetworksModal() {
  const errEl = document.getElementById('net-modal-err');
  if (errEl) errEl.textContent = '';
  const listEl = document.getElementById('net-modal-list');
  try {
    const res = await apiFetch('/api/networks');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const d = await res.json();
    SERVER_ROLE = (d && d.role === 'network') ? 'network' : 'super';
    NETWORK_LIST = (d && Array.isArray(d.networks)) ? d.networks : [];
    NET_NAMES = (d && d.net_names && typeof d.net_names === 'object') ? d.net_names : {};
    BLOCKED_NETS = (d && Array.isArray(d.blocked)) ? d.blocked : [];
    renderNetTabs();
    let html = '';
    if (NETWORK_LIST.length) {
      html += NETWORK_LIST.map(n => {
        // Токены админов выдаются ТОЛЬКО для именованных сетей: токен с network=default
        // давал бы доступ к сети супер-админа — это ловушка, кнопка для default скрыта.
        if (n === 'default') {
          return '<div style="display:flex;gap:6px;align-items:center;margin-bottom:6px"><span style="min-width:140px;font-weight:600">default</span><span style="color:var(--text-dim);font-size:12px">сеть супер-админа — админ-токены не выдаются</span></div>';
        }
        // Block/Unblock — только супер-админ (бэкенд всё равно вернёт 403)
        const isBlocked = BLOCKED_NETS.includes(n);
        const blockBtn = isBlocked
          ? '<button onclick="unblockNetwork(\'' + n + '\')">Unblock</button>'
          : '<button onclick="blockNetwork(\'' + n + '\')">Block</button>';
        const blockedMark = isBlocked ? '<span style="color:var(--red);font-size:11px;font-weight:600">BLOCKED</span>' : '';
        const del = '<button onclick="deleteNetwork(\'' + n + '\')">Delete</button>';
        return '<div style="display:flex;gap:6px;align-items:center;margin-bottom:6px"><span style="min-width:140px;font-weight:600">' + n + '</span>' + blockedMark + '<button onclick="issueNetworkToken(\'' + n + '\')">Issue token</button>' + blockBtn + del + '</div>';
      }).join('');
    } else {
      html += '<div style="color:var(--text-dim)">No networks</div>';
    }
    let tokensHtml = '';
    const tRes = await apiFetch('/api/tokens');
    if (tRes.ok) {
      const td = await tRes.json();
      const toks = (td && td.tokens) || [];
      if (toks.length) {
        tokensHtml = '<div style="border-top:1px solid var(--border);padding-top:8px;margin-top:8px"><div style="font-weight:600;margin-bottom:6px">Network tokens</div>' +
          toks.map(t => '<div style="display:flex;gap:6px;align-items:center;margin-bottom:4px;font-size:12px"><code style="min-width:110px">' + t.hash8 + '</code><span style="min-width:90px">' + t.network + '</span><span style="color:var(--text-dim)">' + (t.expires_at ? new Date(t.expires_at * 1000).toLocaleString() : 'never') + '</span><button onclick="revokeNetworkToken(\'' + t.hash8 + '\')">Revoke</button></div>').join('') + '</div>';
      }
    }
    listEl.innerHTML = html + tokensHtml;
  } catch (e) {
    if (errEl) errEl.textContent = 'Error: ' + e.message;
  }
}
async function createNetwork() {
  const input = document.getElementById('net-new-name');
  const errEl = document.getElementById('net-modal-err');
  const name = (input.value || '').trim();
  errEl.textContent = '';
  if (!name) { errEl.textContent = 'Name is required'; return; }
  try {
    const res = await apiFetch('/api/networks', { method: 'POST', body: JSON.stringify({ name }) });
    if (res.ok) {
      input.value = '';
      await loadServerRole();
      await refreshNetworksModal();
      loadMap();
      showStatus('Network created: ' + name, true);
    } else {
      const err = await res.json().catch(() => ({}));
      errEl.textContent = String(err.detail || err.error || ('HTTP ' + res.status));
    }
  } catch (e) { errEl.textContent = 'Error: ' + e.message; }
}
async function deleteNetwork(name) {
  if (!await showConfirm('Delete network', 'Delete network "' + name + '" and all its data (config, tokens, output)?')) return;
  try {
    const res = await apiFetch('/api/networks/' + encodeURIComponent(name), { method: 'DELETE' });
    if (res.ok) {
      if (ACTIVE_NETWORK === name) ACTIVE_NETWORK = 'default';
      await loadServerRole();
      await refreshNetworksModal();
      showStatus('Network deleted: ' + name, true);
      loadMap();
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + String(err.detail || err.error || ('HTTP ' + res.status)), false);
    }
  } catch (e) { showStatus('Error: ' + e.message, false); }
}
async function blockNetwork(name) {
  if (!await showConfirm('Block network', 'Block network "' + name + '"? Its Nebula service will be stopped on the lighthouse — nodes will lose connectivity. Unblock is available later.')) return;
  try {
    const res = await apiFetch('/api/networks/' + encodeURIComponent(name) + '/block', { method: 'POST' });
    if (res.ok) {
      await loadServerRole();
      await refreshNetworksModal();
      loadMap();
      showStatus('Network blocked: ' + name, true);
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + String(err.detail || err.error || ('HTTP ' + res.status)), false);
    }
  } catch (e) { showStatus('Error: ' + e.message, false); }
}
async function unblockNetwork(name) {
  try {
    const res = await apiFetch('/api/networks/' + encodeURIComponent(name) + '/unblock', { method: 'POST' });
    if (res.ok) {
      await loadServerRole();
      await refreshNetworksModal();
      loadMap();
      showStatus('Network unblocked: ' + name, true);
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + String(err.detail || err.error || ('HTTP ' + res.status)), false);
    }
  } catch (e) { showStatus('Error: ' + e.message, false); }
}
async function issueNetworkToken(network) {
  if (!await showConfirm('Issue token', 'Issue a new admin token for network "' + network + '"? The token will be shown ONLY ONCE.')) return;
  try {
    const res = await apiFetch('/api/tokens', { method: 'POST', body: JSON.stringify({ network }) });
    if (res.ok) {
      const d = await res.json();
      showIssuedToken(d.token);
      await refreshNetworksModal();
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + String(err.detail || err.error || ('HTTP ' + res.status)), false);
    }
  } catch (e) { showStatus('Error: ' + e.message, false); }
}
async function revokeNetworkToken(hash8) {
  if (!await showConfirm('Revoke token', 'Revoke token ' + hash8 + '? Clients using it will lose access.')) return;
  try {
    const res = await apiFetch('/api/tokens/' + encodeURIComponent(hash8), { method: 'DELETE' });
    if (res.ok) { showStatus('Token revoked', true); await refreshNetworksModal(); }
    else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + String(err.detail || err.error || ('HTTP ' + res.status)), false);
    }
  } catch (e) { showStatus('Error: ' + e.message, false); }
}
function showIssuedToken(token) {
  const box = document.getElementById('net-token-once');
  box.style.display = 'block';
  const inp = document.getElementById('net-token-once-value');
  inp.value = token;
  inp.select();
}
async function copyIssuedToken() {
  const inp = document.getElementById('net-token-once-value');
  inp.select();
  try { await navigator.clipboard.writeText(inp.value); showStatus('Token copied', true); }
  catch (e) { try { document.execCommand('copy'); } catch (e2) { /* manual */ } }
}
// ── Confirm Modal ──
let _confirmResolve = null;

function showConfirm(title, message) {
  document.getElementById('confirm-title').textContent = title;
  document.getElementById('confirm-message').textContent = message;
  document.getElementById('confirm-modal').classList.add('open');
  return new Promise(r => { _confirmResolve = r; });
}

function hideConfirm() {
  document.getElementById('confirm-modal').classList.remove('open');
  if (_confirmResolve) { _confirmResolve(false); _confirmResolve = null; }
}

function confirmYes() {
  if (_confirmResolve) { _confirmResolve(true); _confirmResolve = null; }
  hideConfirm();
}

document.getElementById('confirm-confirm-btn')?.addEventListener('click', confirmYes);

// ── Passphrase Modal (парольная фраза CA — вместо prompt()) ──
let _passphraseResolve = null;

function askPassphrase() {
  document.getElementById('passphrase-input').value = '';
  document.getElementById('passphrase-modal').classList.add('open');
  setTimeout(() => document.getElementById('passphrase-input').focus(), FOCUS_DELAY_MS);
  return new Promise(r => { _passphraseResolve = r; });
}

function closePassphraseModal() {
  document.getElementById('passphrase-modal').classList.remove('open');
  if (_passphraseResolve) { _passphraseResolve(''); _passphraseResolve = null; }
}

function savePassphraseModal() {
  const v = document.getElementById('passphrase-input').value;
  document.getElementById('passphrase-modal').classList.remove('open');
  if (_passphraseResolve) { _passphraseResolve(v); _passphraseResolve = null; }
}

document.getElementById('passphrase-input')?.addEventListener('keydown', e => {
  if (e.key === 'Enter') { savePassphraseModal(); }
});

// ── Ping status (fast_ping через /api/ping) ──
let _pingTimer = null;
let pingResults = {};  // ip → 'up' | 'down' — снимок последнего пинга
async function refreshPingStatus() {
  try {
    const res = await apiFetch('/api/ping');
    if (!res.ok) return;
    const data = await res.json();
    applyPingStatus(data.results || {});
  } catch {
    // тихо: пинг — декоративная подсветка, ошибки не показываем
  }
}
function applyPingStatus(results) {
  results = results || {};
  const prev = pingResults;
  pingResults = results;
  document.querySelectorAll('.node-card [data-ip]').forEach(el => {
    const ip = el.getAttribute('data-ip');
    el.classList.toggle('ip-alive', results[ip] === 'up');
  });
  // Связи перерисовываем только если снимок пинга реально изменился —
  // иначе полная перерисовка каждые 60 с давала бы мерцание и гасила hover ✕
  const changed = Object.keys(results).length !== Object.keys(prev).length
    || Object.keys(results).some(ip => results[ip] !== prev[ip]);
  if (changed) renderAccessLinks();
}

// Узел считается недоступным: есть nebula-адреса, но ни один не 'up' в
// последнем снимке. Пинг считается только по nebula-адресам (IPv4/IPv6) —
// VPN-связность; локальный и публичный адреса не учитываются. Узел без
// nebula-адресов не «мёртвый» — данных nebula-пинга нет.
function isNodeDown(node) {
  if (!node) return false;
  const ips = [node.ip_nebula, node.ipv6_nebula]
    .filter(Boolean)
    .map(ip => String(ip).split('/')[0]);
  if (!ips.length) return false;
  return !ips.some(ip => pingResults[ip] === 'up');
}

// Связь красится серым, если недоступен ЛЮБОЙ из её концов — связь мертва,
// когда недоступна хотя бы одна сторона.
function linkIsDown(src, tgt) {
  return isNodeDown(src) || isNodeDown(tgt);
}

window.addEventListener('load', async () => {
  await loadServerRole();
  resizeCanvas();
  loadMap();
  loadCaExpiry();
  loadTokenExpiry();
  loadShutdownAllowed();
  loadFeatureFlags();
  updateCaRotateButtonVisibility();
  refreshPingStatus();
  if (_pingTimer) clearInterval(_pingTimer);
  // Интервал пинга: localStorage хранит СЕКУНДЫ, ×1000 → мс для setInterval
  const _pingIntervalSec = parseInt(localStorage.getItem('nm-ping-interval'));
  const _pingIntervalMs = (_pingIntervalSec >= 5 && _pingIntervalSec <= 300) ? _pingIntervalSec * 1000 : PING_INTERVAL_MS;
  _pingTimer = setInterval(refreshPingStatus, _pingIntervalMs);
});

// ── Tooltip via event delegation ──
const tooltipEl = document.getElementById('nm-tooltip');
let _tooltipTimer = null;

function showTooltip(text, el) {
  if (!tooltipEl) return;
  tooltipEl.textContent = text;
  tooltipEl.classList.toggle('multiline', text.includes('\n'));
  tooltipEl.classList.add('visible');
  const rect = el.getBoundingClientRect();
  const w = tooltipEl.offsetWidth || 100;
  let left = rect.left + rect.width / 2 - w / 2;
  let top = rect.top - 8;
  if (left < 4) left = 4;
  if (left + w > window.innerWidth - 4) left = window.innerWidth - w - 4;
  if (top < 4) top = rect.bottom + 8;
  tooltipEl.style.left = left + 'px';
  tooltipEl.style.top = top + 'px';
}

function hideTooltip() {
  if (!tooltipEl) return;
  tooltipEl.classList.remove('visible');
}

document.addEventListener('mouseover', e => {
  const btn = e.target.closest('[data-tooltip]');
  if (!btn) return;
  clearTimeout(_tooltipTimer);
  _tooltipTimer = setTimeout(() => showTooltip(btn.dataset.tooltip, btn), TOOLTIP_DELAY_MS);
});

document.addEventListener('mouseout', e => {
  const btn = e.target.closest('[data-tooltip]');
  if (!btn) return;
  const related = e.relatedTarget;
  if (btn.contains(related)) return;
  clearTimeout(_tooltipTimer);
  hideTooltip();
});

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    // Не закрывать token-modal по Escape — токен обязателен
    if (document.getElementById('token-modal').classList.contains('open')) return;
    // Escape закрывает ТОЛЬКО верхний открытый диалог (один — за нажатие):
    // стек-порядок — confirm (z-index 250), затем модалки 200 в обратном
    // DOM-порядке. Без return одно нажатие гасило весь стек открытых диалогов.
    if (document.getElementById('confirm-modal').classList.contains('open')) {
      hideConfirm();
      return;
    }
    if (document.getElementById('token-rotate-modal').classList.contains('open')) {
      closeTokenRotateModal();
      return;
    }
    if (document.getElementById('ca-rotate-modal').classList.contains('open')) {
      closeCaRotateModal();
      return;
    }
    if (document.getElementById('passphrase-modal').classList.contains('open')) {
      closePassphraseModal();
      return;
    }
  }
});
function clearToken() {
  sessionStorage.removeItem(API_TOKEN_STORAGE);
}

function toASCII(text) {
  if (!text) return '';
  const map = {
    'а':'a','б':'b','в':'v','г':'g','д':'d','е':'e','ё':'yo','ж':'zh',
    'з':'z','и':'i','й':'y','к':'k','л':'l','м':'m','н':'n','о':'o',
    'п':'p','р':'r','с':'s','т':'t','у':'u','ф':'f','х':'kh','ц':'ts',
    'ч':'ch','ш':'sh','щ':'shch','ъ':'','ы':'y','ь':'','э':'e','ю':'yu',
    'я':'ya',
    'А':'A','Б':'B','В':'V','Г':'G','Д':'D','Е':'E','Ё':'Yo','Ж':'Zh',
    'З':'Z','И':'I','Й':'Y','К':'K','Л':'L','М':'M','Н':'N','О':'O',
    'П':'P','Р':'R','С':'S','Т':'T','У':'U','Ф':'F','Х':'Kh','Ц':'Ts',
    'Ч':'Ch','Ш':'Sh','Щ':'Shch','Ъ':'','Ы':'Y','Ь':'','Э':'E','Ю':'Yu',
    'Я':'Ya',
  };
  return text.split('').map(c => map[c] !== undefined ? map[c] : (c.match(/[a-zA-Z0-9_-]/) ? c : '')).join('');
}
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
// Сводная карта: карточки сетей админов на карте супер-админа
let SUMMARY_NETS = []; // GET /api/map/export-all → admin_networks
let NET_CARD_POS = {}; // {имя-сети: {x, y}} — позиции карточек (localStorage)
let dragNetCard = null, dragNetOff = { x: 0, y: 0 }, netCardStart = null, netCardMoved = false;
const NET_CARD_W = 300, NET_CARD_H = 130;
function loadNetCardPos() {
  try { NET_CARD_POS = JSON.parse(localStorage.getItem('nm-net-card-pos')) || {}; } catch { NET_CARD_POS = {}; }
}
function saveNetCardPos() {
  try { localStorage.setItem('nm-net-card-pos', JSON.stringify(NET_CARD_POS)); } catch {}
}
let panStart = null, isPanning = false;
let linkMode = false, linkSourceNode = null, linkSourceSide = null;
let linkPreviewLine = null;
let selectedNodeId = null;
let editingNode = null;

const canvas = document.getElementById('canvas');
const svgLayer = document.getElementById('svg-layer');
const wrap = document.getElementById('canvas-wrap');
const statusEl = document.getElementById('status-text');
const minimapCanvas = document.getElementById('minimap-canvas');
const minimapCtx = minimapCanvas ? minimapCanvas.getContext('2d') : null;

const ICONS = {
  server: 'Server', switch: 'Switch', router: 'Router', firewall: 'Firewall',
  pc: 'PC', printer: 'Printer', storage: 'Storage', phone: 'Phone', ap: 'AP', other: 'Other',
};
const NODE_COLORS = {
  server: '#4a90d9', switch: '#27ae60', router: '#e67e22', firewall: '#c0392b',
  pc: '#8e44ad', printer: '#16a085', storage: '#2c3e50', phone: '#f39c12',
  ap: '#3498db', other: '#95a5a6',
};

// ═══════════════════════════════════════════
//  THEME
// ═══════════════════════════════════════════
function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function updateThemeButton() {
  const btn = document.getElementById('btn-theme');
  if (btn) btn.textContent = document.documentElement.dataset.theme === 'light' ? 'Dark' : 'Light';
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('nm-theme', next); } catch {}
  updateThemeButton();
  renderAll();
}

updateThemeButton();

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
}
// Оверлей занятости для долгих операций (генерация, деплой): линия-спарклайн
// из логотипа Nebula, узлы вспыхивают по очереди (CSS-анимация, без JS-цикла)
function showBusy() {
  const el = document.getElementById('busy-overlay');
  if (el) el.classList.add('open');
}
function hideBusy() {
  const el = document.getElementById('busy-overlay');
  if (el) el.classList.remove('open');
}
function getConnPoint(nodeId, side) {
  if (nodeId === '__cloud__') return getCloudPoint('center');
  const n = nodes.find(x => x.id === nodeId);
  if (!n) return { x: 0, y: 0 };
  const el = canvas.querySelector(`.node-card[data-id="${nodeId}"]`);
  const w = (el && el.offsetWidth) ? el.offsetWidth : 300;
  const h = (el && el.offsetHeight) ? el.offsetHeight : 90;
  switch (side) {
    case 'top': return { x: n.x + w / 2, y: n.y };
    case 'bottom': return { x: n.x + w / 2, y: n.y + h };
    case 'left': return { x: n.x, y: n.y + h / 2 };
    case 'right': return { x: n.x + w, y: n.y + h / 2 };
    case 'tl': return { x: n.x, y: n.y };
    case 'tr': return { x: n.x + w, y: n.y };
    case 'bl': return { x: n.x, y: n.y + h };
    case 'br': return { x: n.x + w, y: n.y + h };
  }
  return { x: n.x + w / 2, y: n.y + h / 2 };
}

function getCloudPoint(side) {
  const cw = 160, ch = 120;
  // Центр облака
  if (side === 'center') return { x: cloud.x + cw / 2, y: cloud.y + ch / 2 };
  switch (side) {
    case 'top': return { x: cloud.x + cw / 2, y: cloud.y };
    case 'bottom': return { x: cloud.x + cw / 2, y: cloud.y + ch };
    case 'left': return { x: cloud.x, y: cloud.y + ch / 2 };
    case 'right': return { x: cloud.x + cw, y: cloud.y + ch / 2 };
    case 'tl': return { x: cloud.x, y: cloud.y };
    case 'tr': return { x: cloud.x + cw, y: cloud.y };
    case 'bl': return { x: cloud.x, y: cloud.y + ch };
    case 'br': return { x: cloud.x + cw, y: cloud.y + ch };
  }
  return { x: cloud.x + cw / 2, y: cloud.y + ch / 2 };
}

function getClosestSides(srcId, tgtId) {
  const sides = ['top', 'bottom', 'left', 'right', 'tl', 'tr', 'bl', 'br', 'center'];
  let best = { sourceSide: 'right', targetSide: 'left', dist: Infinity };
  for (const s of sides) {
    const p1 = getConnPoint(srcId, s);
    for (const t of sides) {
      const p2 = getConnPoint(tgtId, t);
      const dist = Math.hypot(p2.x - p1.x, p2.y - p1.y);
      if (dist < best.dist) best = { sourceSide: s, targetSide: t, dist };
    }
  }
  return best;
}
function screenToWorld(sx, sy) {
  const rect = wrap.getBoundingClientRect();
  return { x: (sx - rect.left - panX) / zoom, y: (sy - rect.top - panY) / zoom };
}

// ═══════════════════════════════════════════
//  TABS — removed, single-page map only
// ═══════════════════════════════════════════

// ═══════════════════════════════════════════
//  CA CERT EXPIRY
// ═══════════════════════════════════════════
async function loadCaExpiry() {
  const el = document.getElementById('ca-expiry');
  try {
    const res = await apiFetch('/api/certs/status');
    const data = await res.json();
    if (data.ca && data.ca.notAfter) {
      const expiry = new Date(data.ca.notAfter);
      const now = new Date();
      const daysLeft = Math.ceil((expiry - now) / MS_PER_DAY);
      const dateStr = expiry.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });

      let text = `CA: ${dateStr} (${daysLeft}д)`;
      let color = 'var(--green)';
      if (daysLeft <= 0) {
        text = `CA ПРОСРОЧЕН: ${dateStr}`;
        color = 'var(--red)';
      } else if (daysLeft <= 30) {
        text = `CA истекает: ${dateStr} (${daysLeft}д)`;
        color = 'var(--yellow)';
      } else if (daysLeft <= 90) {
        color = 'var(--accent)';
      }

      el.textContent = text;
      el.style.fontWeight = daysLeft <= 30 ? '600' : '400';
    } else {
      el.textContent = 'CA не сгенерирован';
      el.style.color = 'var(--text-muted)';
    }
  } catch {
    el.textContent = '—';
    el.style.color = 'var(--text-muted)';
  }
}

// ═══════════════════════════════════════════
//  API TOKEN EXPIRY
// ═══════════════════════════════════════════
async function loadTokenExpiry() {
  const el = document.getElementById('token-expiry');
  try {
    const res = await fetch('/api/env/token-status');
    const data = await res.json();
    if (!data.has_token) {
      el.textContent = '';
      return;
    }
    if (!data.expires_at) {
      el.textContent = 'Token: без срока';
      el.style.color = 'var(--text-muted)';
      return;
    }
    const expiresAt = data.expires_at;
    const days = data.days_remaining;
    const expiry = new Date(expiresAt * 1000);
    const dateStr = expiry.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });

    let text = `Token: ${dateStr} (${days}д)`;
    let color = 'var(--green)';
    if (data.expired) {
      text = 'Token истёк';
      color = 'var(--red)';
    } else if (days <= 5) {
      text = `Token истекает: ${dateStr} (${days}д)`;
      color = 'var(--yellow)';
    } else if (days <= 14) {
      color = 'var(--yellow)';
    } else if (days <= 30) {
      color = 'var(--accent)';
    }

    el.textContent = text;
    el.style.fontWeight = (data.expired || days <= 5) ? '600' : '400';
    el.style.color = color;
  } catch {
    el.textContent = '';
  }
}

// ═══════════════════════════════════════════════════════════
//  SHUTDOWN ALLOWED — hide Exit button
// ═══════════════════════════════════════════════════════════
async function loadShutdownAllowed() {
  const btn = document.getElementById('btn-exit');
  if (!btn) {
    console.error('[nm] btn-exit not found in DOM');
    return;
  }
  try {
    const res = await apiFetch('/api/shutdown-status');
    const data = await res.json();
    if (data.allow_shutdown) {
      btn.style.display = '';
    } else {
      btn.style.display = 'none';
    }
  } catch (e) {
    console.error('[nm] loadShutdownAllowed error:', e);
    btn.style.display = 'none';
  }
}

// ═══════════════════════════════════════════════════════════
//  FEATURE FLAGS  — опциональные кнопки тулбара
//  Deploy / Networks. Флаги .env ALLOW_DEPLOY / ALLOW_NETWORKS (по
//  аналогии с ALLOW_SHUTDOWN). Гейт и на API тоже: ALLOW_DEPLOY=false →
//  POST /api/deploy/push = 403; ALLOW_NETWORKS=false → POST /api/networks
//  = 403. Индивидуальный деплой с карточки узла (кнопка D) и S (архив)
//  НЕ скрываются никогда.
// ═══════════════════════════════════════════════════════════
async function loadFeatureFlags() {
  const deployBtn = document.getElementById('btn-deploy');
  const netBtn = document.getElementById('btn-networks');
  try {
    const res = await apiFetch('/api/flags-status');
    const data = await res.json();
    if (deployBtn) deployBtn.style.display = data.allow_deploy ? '' : 'none';
    // Networks: показывать только при super-роли И allow_networks
    // (renderNetTabs скрывает кнопку для не-super; здесь — для флага)
    ALLOW_NETWORKS_FLAG = !!data.allow_networks;
    if (netBtn && SERVER_ROLE === 'super') {
      netBtn.style.display = data.allow_networks ? '' : 'none';
    }
  } catch (e) {
    console.error('[nm] loadFeatureFlags error:', e);
    // Fail-closed: при ошибке скрываем обе кнопки, как в loadShutdownAllowed
    if (deployBtn) deployBtn.style.display = 'none';
    if (netBtn) netBtn.style.display = 'none';
    ALLOW_NETWORKS_FLAG = false;
  }
}

// ═══════════════════════════════════════════
//  TOKEN ROTATION (модалка ротации токена)
// ═══════════════════════════════════════════
function openTokenRotateModal() {
  document.getElementById('token-rotate-error').textContent = '';
  document.getElementById('token-rotate-result').style.display = 'none';
  document.getElementById('token-rotate-value').textContent = '';
  const btn = document.getElementById('token-rotate-btn');
  btn.textContent = 'Rotate';
  btn.disabled = false;
  document.getElementById('token-rotate-modal').classList.add('open');
}

function closeTokenRotateModal() {
  document.getElementById('token-rotate-modal').classList.remove('open');
}

async function rotateTokenFromModal() {
  const btn = document.getElementById('token-rotate-btn');
  const errEl = document.getElementById('token-rotate-error');
  errEl.textContent = '';
  btn.disabled = true;
  try {
    const res = await apiFetch('/api/auth/rotate', { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
    // Новый токен уже используется всеми запросами (автосохранение через setToken)
    setToken(data.new_token);
    document.getElementById('token-rotate-value').textContent = data.new_token;
    document.getElementById('token-rotate-result').style.display = 'block';
    btn.textContent = 'Rotated';
    loadTokenExpiry();
  } catch (e) {
    errEl.textContent = 'Error: ' + e.message;
  } finally {
    btn.disabled = false;
  }
}

function copyRotatedToken() {
  const val = document.getElementById('token-rotate-value').textContent;
  if (!val) return;
  try {
    navigator.clipboard.writeText(val).then(
      () => showStatus('Token copied', true),
      () => showStatus('Copy failed', false)
    );
  } catch (e) {
    showStatus('Copy failed', false);
  }
}

// ═══════════════════════════════════════════
async function loadMap() {
  try {
    // Сводный режим: у супер-админа на вкладке СВОЕЙ сети — полноценная
    // карта + карточки сетей админов (GET /api/map/export-all). Остальные
    // вкладки и не-супер — обычная карта одной сети.
    const summaryMode = SERVER_ROLE === 'super' && ACTIVE_NETWORK === 'default';
    let data;
    if (summaryMode) {
      const res = await apiFetch('/api/map/export-all');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const all = await res.json();
      SUMMARY_NETS = (all && all.admin_networks) || [];
      data = (all && all.network) || {};
      loadNetCardPos();
    } else {
      const res = await apiFetch('/api/map/export');
      data = await res.json();
      SUMMARY_NETS = [];
    }
    nodes = (data.nodes || []).map(n => ({
      ...n,
      label: toASCII(n.label || n.name || 'node'),
    }));
    accessLinks = data.access_links || [];
    cloud = data.cloud || { x: 0, y: 0, name: 'Internet', visible: false };
    loadViewport();
    renderAll();
    showStatus('Map loaded', true);

    // Загрузим порт маяка для авто-подстановки
    try {
      const cfgRes = await apiFetch('/api/config');
      if (cfgRes.ok) {
        const cfg = await cfgRes.json();
        if (cfg?.lighthouse) {
          for (const [, v] of Object.entries(cfg.lighthouse)) {
            if (v.am_lighthouse && v.port) {
              _LH_PORT = v.port;
              break;
            }
          }
        }
      }
    } catch(e) {}

    // Если сервер вернул пустую карту — проверить localStorage
    if (nodes.length === 0) {
      const restored = restoreFromLocalStorage();
      if (restored) {
        showStatus('Restored from local cache', true);
      }
    }
  } catch (e) {
    showStatus('Map load error: ' + e.message, false);
    renderAll();
  }
}
let _saveFailures = 0;
let _lastSaveTime = 0;

// Auto-save on page close — uses sync XHR (sendBeacon has 64KB limit and drops silently)
window.addEventListener('beforeunload', () => {
  try {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/map/import', false); // sync = blocks page close
    xhr.setRequestHeader('Content-Type', 'application/json');
    const token = getToken();
    if (token) xhr.setRequestHeader('X-API-Token', token);
    xhr.send(JSON.stringify({ nodes, access_links: accessLinks }));
  } catch (e) {
    // best effort — nothing we can do on unload
  }
});

// IMMEDIATE save — no debounce. 300ms debounce was losing data because
// user changes outpaced the timer, so saves never fired while user was working.
let _lastSaveAttempt = 0;
const MIN_SAVE_INTERVAL_MS = 100; // rate limit to 10 saves/sec max

async function saveMap() {
  const now = Date.now();
  if (now - _lastSaveAttempt < MIN_SAVE_INTERVAL_MS) {
    // Throttle but still save — don't drop data
    await new Promise(r => setTimeout(r, MIN_SAVE_INTERVAL_MS - (now - _lastSaveAttempt)));
  }

  // Always save to localStorage as backup
  try {
    localStorage.setItem('nm-unsaved-nodes', JSON.stringify(nodes));
    localStorage.setItem('nm-unsaved-access', JSON.stringify(accessLinks));
  } catch {}

  _lastSaveAttempt = Date.now();
  try {
    const res = await apiFetch('/api/map/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nodes, access_links: accessLinks, cloud }),
    });
    if (res.ok) {
      _saveFailures = 0;
      _lastSaveTime = Date.now();
      showStatus('Saved ✓', true);
    } else {
      const err = await res.json().catch(() => ({}));
      _saveFailures++;
      showStatus(`Save failed (${_saveFailures}/3): ` + (err.detail || 'unknown'), false);
    }
  } catch (e) {
    _saveFailures++;
    showStatus(`Save error (${_saveFailures}/3): ` + e.message, false);
  }
}

// Restore from localStorage if server has no data
function restoreFromLocalStorage() {
  try {
    const nodesStr = localStorage.getItem('nm-unsaved-nodes');
    if (nodesStr) {
      const localNodes = JSON.parse(nodesStr);
      accessLinks = JSON.parse(localStorage.getItem('nm-unsaved-access') || '[]');
      if (localNodes.length > 0) {
        nodes = localNodes;
        return true;
      }
    }
  } catch {}
  return false;
}

// ═══════════════════════════════════════════
//  RENDER
// ═══════════════════════════════════════════
function renderAll() {
  renderNodes();
  renderNetCards();
  renderCloud();
  renderAccessLinks();
  renderAccessPanel();
  updateViewport();
  updateMinimap();
}

// ═══════════════════════════════════════════
//  ACCESS LINKS (связи-доступа) — стрелки вместо топологических связей
// ═══════════════════════════════════════════
const ACCESS_COLORS = { allow: '#3fb950', deny: '#f85149' };
// Цвет производных сервисных связей (членство в сервис-группе) — отдельный
// от allow/deny, чтобы связь «комп → сервер по группе» не путалась с явной.
const SERVICE_COLOR = '#58a6ff';

// ═══════════════════════════════════════════
//  СЕРВИСНЫЕ СВЯЗИ (членство в сервис-группе)
// ═══════════════════════════════════════════

// Сервис-группы источника, совпадающие с сервис-группами цели. Связь
// «источник → цель» существует, когда группа источника входит в group
// сервисов цели. Возвращает список совпавших групп (пустой = связи нет).
function serviceGroupOverlap(srcGroups, dstServices) {
  const svcGroups = new Set();
  (dstServices || []).forEach(s => {
    if (s && s.group) svcGroups.add(String(s.group).trim());
  });
  return (srcGroups || []).map(g => String(g).trim()).filter(g => svcGroups.has(g));
}

// Производные сервисные связи: для каждой упорядоченной пары узлов A→B, где
// группы A пересекаются с сервис-группами B. НЕ хранятся в accessLinks —
// вычисляются из членства в группах при каждом рендере (появляются сами).
function computeServiceConnections() {
  const out = [];
  for (const a of nodes) {
    for (const b of nodes) {
      if (a.id === b.id) continue;
      const overlap = serviceGroupOverlap(a.groups, b.services);
      if (overlap.length) out.push({ from: a.label, to: b.label, groups: overlap });
    }
  }
  return out;
}

// Удаление сервисной связи A→B: вырезать из groups узла A все группы,
// совпадающие с сервис-группами узла B. Узел теряет доступ ко ВСЕМ серверам
// с этими сервис-группами: группа зашита в сертификат целиком, точечный отзыв
// отдельной пары невозможен. Сохранение через saveMap → /api/map/import.
function revokeServiceAccess(srcLabel, dstLabel) {
  const src = nodes.find(n => n.label === srcLabel);
  const dst = nodes.find(n => n.label === dstLabel);
  if (!src || !dst) return;
  const overlap = serviceGroupOverlap(src.groups, dst.services);
  if (!overlap.length) return;
  src.groups = (src.groups || []).filter(g => !overlap.includes(String(g).trim()));
  saveMap(); renderAll(); showStatus('Service access revoked', true);
}

// Геометрия кривой Безье между двумя точками (та же математика контрольных
// точек, что в рендере accessLinks): путь d + истинная середина кривой t=0.5
// для кнопки ✕ (кнопка на середине хорды висела бы вне изогнутой линии).
function linkBezierGeometry(src, tgt, sourceSide, targetSide) {
  const dx = tgt.x - src.x, dy = tgt.y - src.y;
  const absDx = Math.abs(dx), absDy = Math.abs(dy);
  let cp1x = src.x, cp1y = src.y, cp2x = tgt.x, cp2y = tgt.y;
  if (absDx > absDy) {
    const offset = Math.max(40, absDy * 0.3);
    cp1x = src.x + dx * 0.4;
    if (sourceSide === 'tl' || sourceSide === 'bl') cp1y = src.y + (sourceSide === 'bl' ? offset : -offset);
    else cp1y = src.y + (sourceSide === 'top' ? -offset : sourceSide === 'bottom' ? offset : 0);
    cp2x = tgt.x - dx * 0.4;
    if (targetSide === 'tl' || targetSide === 'bl') cp2y = tgt.y + (targetSide === 'bl' ? offset : -offset);
    else cp2y = tgt.y + (targetSide === 'top' ? -offset : targetSide === 'bottom' ? offset : 0);
  } else {
    const offset = Math.max(40, absDx * 0.3);
    if (sourceSide === 'tl' || sourceSide === 'tr') cp1x = src.x + (sourceSide === 'tr' ? offset : -offset);
    else cp1x = src.x + (sourceSide === 'left' ? -offset : sourceSide === 'right' ? offset : 0);
    cp1y = src.y + dy * 0.4;
    cp2x = tgt.x + (targetSide === 'left' ? -offset : targetSide === 'right' ? offset : 0);
    cp2y = tgt.y - dx * 0.4;
  }
  const d = `M${src.x},${src.y} C${cp1x},${cp1y} ${cp2x},${cp2y} ${tgt.x},${tgt.y}`;
  const cmx = 0.125 * src.x + 0.375 * cp1x + 0.375 * cp2x + 0.125 * tgt.x;
  const cmy = 0.125 * src.y + 0.375 * cp1y + 0.375 * cp2y + 0.125 * tgt.y;
  return { d, cmx, cmy };
}

// Кнопка ✕ на связи (тёмный rect с рамкой, стиль .link-del-btn). onClick —
// действие при клике: удаление записи accessLinks или отзыв сервис-группы.
function createLinkDelButton(NS, cmx, cmy, tooltip, onClick) {
  const delGroup = document.createElementNS(NS, 'g');
  delGroup.setAttribute('class', 'link-del-btn');
  delGroup.style.cursor = 'pointer';
  delGroup.style.transform = `translate(${cmx - 10}px, ${cmy - 10}px)`;
  delGroup.setAttribute('data-tooltip', tooltip);
  const delBtn = document.createElementNS(NS, 'rect');
  delBtn.setAttribute('x', '0'); delBtn.setAttribute('y', '0');
  delBtn.setAttribute('width', '20'); delBtn.setAttribute('height', '20');
  delBtn.setAttribute('rx', '4');
  delBtn.setAttribute('fill', cssVar('--surface'));
  delBtn.setAttribute('stroke', cssVar('--border'));
  delBtn.setAttribute('stroke-width', '1');
  delBtn.setAttribute('pointer-events', 'all');
  const delText = document.createElementNS(NS, 'text');
  delText.setAttribute('x', '10'); delText.setAttribute('y', '14');
  delText.setAttribute('text-anchor', 'middle');
  delText.setAttribute('fill', cssVar('--text-dim'));
  delText.setAttribute('font-size', '12');
  delText.setAttribute('font-weight', '600');
  delText.setAttribute('pointer-events', 'none');
  delText.textContent = '✕';
  delGroup.addEventListener('mouseenter', () => {
    delBtn.setAttribute('fill', cssVar('--surface-hover'));
    delBtn.setAttribute('stroke', cssVar('--border-light'));
    delText.setAttribute('fill', cssVar('--red'));
  });
  delGroup.addEventListener('mouseleave', () => {
    delBtn.setAttribute('fill', cssVar('--surface'));
    delBtn.setAttribute('stroke', cssVar('--border'));
    delText.setAttribute('fill', cssVar('--text-dim'));
  });
  delGroup.addEventListener('click', e => {
    e.stopPropagation();
    onClick();
  });
  delGroup.appendChild(delBtn);
  delGroup.appendChild(delText);
  return delGroup;
}

function renderAccessLinks() {
  svgLayer.innerHTML = '';
  const serviceConns = computeServiceConnections();
  if (!accessLinks.length && !serviceConns.length && !SUMMARY_NETS.length) return;
  const NS = 'http://www.w3.org/2000/svg';
  const downColor = cssVar('--text-dim'); // серый мёртвой связи (конц недоступен)
  // Маркерные наконечники стрелок для каждого цвета (включая сервисные и серый)
  const defs = document.createElementNS(NS, 'defs');
  const markerColors = Object.assign({}, ACCESS_COLORS, { service: SERVICE_COLOR, gray: downColor });
  for (const [action, color] of Object.entries(markerColors)) {
    const marker = document.createElementNS(NS, 'marker');
    marker.setAttribute('id', 'arrow-' + action);
    marker.setAttribute('viewBox', '0 0 10 10');
    marker.setAttribute('refX', '9');
    marker.setAttribute('refY', '5');
    marker.setAttribute('markerWidth', '7');
    marker.setAttribute('markerHeight', '7');
    marker.setAttribute('orient', 'auto-start-reverse');
    const head = document.createElementNS(NS, 'path');
    head.setAttribute('d', 'M0,0 L10,5 L0,10 z');
    head.setAttribute('fill', color);
    marker.appendChild(head);
    defs.appendChild(marker);
  }
  svgLayer.appendChild(defs);

  const nodeByLabel = {};
  nodes.forEach(n => { nodeByLabel[n.label] = n; });

  accessLinks.forEach(link => {
    // Резолв источника/цели: узел по label или облако '__cloud__'
    const srcId = link.from === '__cloud__' ? '__cloud__' : nodeByLabel[link.from] ? nodeByLabel[link.from].id : null;
    const tgtId = link.to === '__cloud__' ? '__cloud__' : nodeByLabel[link.to] ? nodeByLabel[link.to].id : null;
    if (!srcId || !tgtId) return; // висячая связь (узел удалён) — не рисуем
    const { sourceSide, targetSide } = getClosestSides(srcId, tgtId);
    const src = getConnPoint(srcId, sourceSide);
    const tgt = getConnPoint(tgtId, targetSide);
    const action = link.action === 'deny' ? 'deny' : 'allow';
    const down = linkIsDown(nodeByLabel[link.from], nodeByLabel[link.to]);
    const color = down ? downColor : ACCESS_COLORS[action];

    // Кривая Безье — та же математика контрольных точек, что в старой топологии
    const dx = tgt.x - src.x, dy = tgt.y - src.y;
    const absDx = Math.abs(dx), absDy = Math.abs(dy);
    let cp1x = src.x, cp1y = src.y, cp2x = tgt.x, cp2y = tgt.y;
    if (absDx > absDy) {
      const offset = Math.max(40, absDy * 0.3);
      cp1x = src.x + dx * 0.4;
      if (sourceSide === 'tl' || sourceSide === 'bl') cp1y = src.y + (sourceSide === 'bl' ? offset : -offset);
      else cp1y = src.y + (sourceSide === 'top' ? -offset : sourceSide === 'bottom' ? offset : 0);
      cp2x = tgt.x - dx * 0.4;
      if (targetSide === 'tl' || targetSide === 'bl') cp2y = tgt.y + (targetSide === 'bl' ? offset : -offset);
      else cp2y = tgt.y + (targetSide === 'top' ? -offset : targetSide === 'bottom' ? offset : 0);
    } else {
      const offset = Math.max(40, absDx * 0.3);
      if (sourceSide === 'tl' || sourceSide === 'tr') cp1x = src.x + (sourceSide === 'tr' ? offset : -offset);
      else cp1x = src.x + (sourceSide === 'left' ? -offset : sourceSide === 'right' ? offset : 0);
      cp1y = src.y + dy * 0.4;
      cp2x = tgt.x + (targetSide === 'left' ? -offset : targetSide === 'right' ? offset : 0);
      cp2y = tgt.y - dx * 0.4;
    }
    const d = `M${src.x},${src.y} C${cp1x},${cp1y} ${cp2x},${cp2y} ${tgt.x},${tgt.y}`;

    // Группа — переиспользую CSS топологии: .link-group:hover показывает кнопку ✕
    const group = document.createElementNS(NS, 'g');
    group.setAttribute('class', 'link-group');
    group.dataset.linkId = link.id;

    // Невидимый толстый hitPath — удобная цель ховера для тонкой стрелки
    const hitPath = document.createElementNS(NS, 'path');
    hitPath.setAttribute('d', d);
    hitPath.setAttribute('stroke', 'transparent');
    hitPath.setAttribute('stroke-width', '16');
    hitPath.setAttribute('fill', 'none');
    hitPath.setAttribute('pointer-events', 'stroke');
    hitPath.style.cursor = 'pointer';
    hitPath.addEventListener('mousedown', e => e.stopPropagation());
    group.appendChild(hitPath);

    const path = document.createElementNS(NS, 'path');
    path.setAttribute('class', 'link-path');
    path.setAttribute('d', d);
    path.setAttribute('stroke', color);
    path.setAttribute('stroke-width', action === 'deny' ? '2' : '2.5');
    path.setAttribute('fill', 'none');
    if (action === 'deny') path.setAttribute('stroke-dasharray', '6,4');
    path.setAttribute('opacity', '0.85');
    path.setAttribute('marker-end', down ? 'url(#arrow-gray)' : 'url(#arrow-' + action + ')');
    path.setAttribute('pointer-events', 'none');
    group.appendChild(path);

    // Истинная середина кривой Безье (t=0.5), а не середина хорды: кривая
    // выгибается в сторону от хорды, и ✕ по середине хорды висел бы ВНЕ линии —
    // при наведении курсора на него она покидала зону hover (hitPath у кривой)
    // и кнопка исчезала до клика.
    const cmx = 0.125 * src.x + 0.375 * cp1x + 0.375 * cp2x + 0.125 * tgt.x;
    const cmy = 0.125 * src.y + 0.375 * cp1y + 0.375 * cp2y + 0.125 * tgt.y;
    // Подпись портов над кривой (any — без подписи)
    const ports = String(link.ports || 'any');
    if (ports !== 'any') {
      const label = document.createElementNS(NS, 'text');
      label.setAttribute('x', cmx);
      label.setAttribute('y', cmy - 12);
      label.setAttribute('text-anchor', 'middle');
      label.setAttribute('fill', color);
      label.setAttribute('font-size', '10');
      label.setAttribute('font-family', 'monospace');
      label.setAttribute('paint-order', 'stroke');
      label.setAttribute('stroke', '#0d1117');
      label.setAttribute('stroke-width', '3');
      label.setAttribute('pointer-events', 'none');
      label.textContent = ports;
      group.appendChild(label);
    }

    // Кнопка удаления ✕ — по центру НА кривой (t=0.5), видна при ховере на
    // .link-group; лежит поверх hitPath, поэтому курсор не теряет hover по пути
    const delGroup = document.createElementNS(NS, 'g');
    delGroup.setAttribute('class', 'link-del-btn');
    delGroup.style.cursor = 'pointer';
    delGroup.style.transform = `translate(${cmx - 10}px, ${cmy - 10}px)`;
    delGroup.setAttribute('data-tooltip', 'Delete access link');
    const delBtn = document.createElementNS(NS, 'rect');
    delBtn.setAttribute('x', '0'); delBtn.setAttribute('y', '0');
    delBtn.setAttribute('width', '20'); delBtn.setAttribute('height', '20');
    delBtn.setAttribute('rx', '4');
    delBtn.setAttribute('fill', cssVar('--surface'));
    delBtn.setAttribute('stroke', cssVar('--border'));
    delBtn.setAttribute('stroke-width', '1');
    delBtn.setAttribute('pointer-events', 'all');
    const delText = document.createElementNS(NS, 'text');
    delText.setAttribute('x', '10'); delText.setAttribute('y', '14');
    delText.setAttribute('text-anchor', 'middle');
    delText.setAttribute('fill', cssVar('--text-dim'));
    delText.setAttribute('font-size', '12');
    delText.setAttribute('font-weight', '600');
    delText.setAttribute('pointer-events', 'none');
    delText.textContent = '✕';
    delGroup.addEventListener('mouseenter', () => {
      delBtn.setAttribute('fill', cssVar('--surface-hover'));
      delBtn.setAttribute('stroke', cssVar('--border-light'));
      delText.setAttribute('fill', cssVar('--red'));
    });
    delGroup.addEventListener('mouseleave', () => {
      delBtn.setAttribute('fill', cssVar('--surface'));
      delBtn.setAttribute('stroke', cssVar('--border'));
      delText.setAttribute('fill', cssVar('--text-dim'));
    });
    delGroup.addEventListener('click', e => {
      e.stopPropagation();
      accessLinks = accessLinks.filter(l => l.id !== link.id);
      saveMap(); renderAll(); showStatus('Access link deleted', true);
    });
    delGroup.appendChild(delBtn);
    delGroup.appendChild(delText);
    group.appendChild(delGroup);

    svgLayer.appendChild(group);
  });

  // Производные сервисные связи (членство в сервис-группе): рисуются поверх
  // явных accessLinks. ✕ отзывает сервис-группу у источника (revokeServiceAccess)
  // — узел теряет доступ ко всем серверам с этой сервис-группой.
  serviceConns.forEach(conn => {
    const srcNode = nodeByLabel[conn.from];
    const tgtNode = nodeByLabel[conn.to];
    if (!srcNode || !tgtNode) return;
    const down = linkIsDown(srcNode, tgtNode);
    const color = down ? downColor : SERVICE_COLOR;
    const { sourceSide, targetSide } = getClosestSides(srcNode.id, tgtNode.id);
    const src = getConnPoint(srcNode.id, sourceSide);
    const tgt = getConnPoint(tgtNode.id, targetSide);
    const { d, cmx, cmy } = linkBezierGeometry(src, tgt, sourceSide, targetSide);

    const group = document.createElementNS(NS, 'g');
    group.setAttribute('class', 'link-group');
    group.dataset.linkId = 'svc:' + conn.from + '->' + conn.to;

    const hitPath = document.createElementNS(NS, 'path');
    hitPath.setAttribute('d', d);
    hitPath.setAttribute('stroke', 'transparent');
    hitPath.setAttribute('stroke-width', '16');
    hitPath.setAttribute('fill', 'none');
    hitPath.setAttribute('pointer-events', 'stroke');
    hitPath.style.cursor = 'pointer';
    hitPath.addEventListener('mousedown', e => e.stopPropagation());
    group.appendChild(hitPath);

    const path = document.createElementNS(NS, 'path');
    path.setAttribute('class', 'link-path');
    path.setAttribute('d', d);
    path.setAttribute('stroke', color);
    path.setAttribute('stroke-width', '2.5');
    path.setAttribute('fill', 'none');
    path.setAttribute('opacity', '0.85');
    path.setAttribute('marker-end', down ? 'url(#arrow-gray)' : 'url(#arrow-service)');
    path.setAttribute('pointer-events', 'none');
    group.appendChild(path);

    // Подпись: сервис-группа(ы), дающие доступ
    const label = document.createElementNS(NS, 'text');
    label.setAttribute('x', cmx);
    label.setAttribute('y', cmy - 12);
    label.setAttribute('text-anchor', 'middle');
    label.setAttribute('fill', color);
    label.setAttribute('font-size', '10');
    label.setAttribute('font-family', 'monospace');
    label.setAttribute('paint-order', 'stroke');
    label.setAttribute('stroke', '#0d1117');
    label.setAttribute('stroke-width', '3');
    label.setAttribute('pointer-events', 'none');
    label.textContent = conn.groups.join(', ');
    group.appendChild(label);

    const delGroup = createLinkDelButton(NS, cmx, cmy, 'Revoke service group', () => {
      revokeServiceAccess(conn.from, conn.to);
    });
    group.appendChild(delGroup);

    svgLayer.appendChild(group);
  });

  // Сводная карта: пунктир от карточки сети к её маяку (цвет сервиса)
  if (SUMMARY_NETS.length) {
    const lhByLabel = {};
    nodes.forEach(n => { if (n.is_lh) lhByLabel[n.label] = n; });
    SUMMARY_NETS.forEach(net => {
      const pos = NET_CARD_POS[net.name];
      const lh = lhByLabel[net.lighthouse];
      if (!pos || !lh) return;
      const src = { x: pos.x, y: pos.y + NET_CARD_H / 2 };
      const tgt = getConnPoint(lh.id, 'right');
      const dx = tgt.x - src.x, dy = tgt.y - src.y;
      let c1x = src.x, c1y = src.y, c2x = tgt.x, c2y = tgt.y;
      if (Math.abs(dx) > Math.abs(dy)) { c1x = src.x + dx * 0.4; c2x = tgt.x - dx * 0.4; }
      else { c1y = src.y + dy * 0.4; c2y = tgt.y - dy * 0.4; }
      const path = document.createElementNS(NS, 'path');
      path.setAttribute('d', `M${src.x},${src.y} C${c1x},${c1y} ${c2x},${c2y} ${tgt.x},${tgt.y}`);
      path.setAttribute('stroke', SERVICE_COLOR);
      path.setAttribute('stroke-width', '2');
      path.setAttribute('fill', 'none');
      path.setAttribute('stroke-dasharray', '6,4');
      path.setAttribute('opacity', '0.85');
      path.setAttribute('marker-end', 'url(#arrow-service)');
      path.setAttribute('pointer-events', 'none');
      svgLayer.appendChild(path);
    });
  }
}

// ═══════════════════════════════════════════
//  ACCESS PANEL (панель связей-доступа по фокус-узлу)
// ═══════════════════════════════════════════

// Вид СЕТИ АДМИНА: админ сети всегда в сети админа (у него ACTIVE_NETWORK
// остаётся 'default' — вкладки сетей только у супер-админа), супер-админ —
// когда ACTIVE_NETWORK != 'default'.
function isAdminNetworkView() {
  return SERVER_ROLE === 'network' || ACTIVE_NETWORK !== 'default';
}

// Маяк СЕТИ АДМИНА: у админа только пинг, доступа нет.
// Зеркало admin_net_lh генератора. Для такого маяка скрываем UI выдачи доступа.
function isAdminNetLighthouse(n) {
  return !!(n && n.is_lh && isAdminNetworkView());
}

// Сервисный авто-доступ A→B — UI-эвристика по сервисной модели бэкенда
// (build_inbound_rules_for_node, config/generator.py). Общие группы
// больше НЕ дают доступ (фикс «все ко всем») — доступ дают сервисы B, чья
// сервис-группа входит в группы A, либо админ (если у B не выключен admin_access).
function groupReachable(aLabel, bLabel) {
  const a = nodes.find(n => n.label === aLabel);
  const b = nodes.find(n => n.label === bLabel);
  if (!a || !b) return null;
  const aGroups = a.groups || [];
  // D5: deny-связь A→B гасит админ-правило (админ не «видит» B)
  const deny = accessLinks.some(l => l.from === aLabel && l.to === bLabel && l.action === 'deny');
  if (b.is_lh) {
    // Маяк СЕТИ АДМИНА (isAdminNetworkView): админ — ТОЛЬКО ПИНГ (icmp),
    // доступа к портам нет. Зеркало admin_net_lh в генераторе: маяк сети админа —
    // машина супер-админа, у сети админа к нему доступа нет (только пинг).
    // У админа сети ACTIVE_NETWORK остаётся 'default' — поэтому проверка через SERVER_ROLE.
    if (isAdminNetworkView()) {
      return aGroups.includes('admin') && !deny ? { pingOnly: true, proto: 'icmp' } : null;
    }
    // Маяк сети супер-админа (default): только админ (group: admin) → any.
    // 80/443 убраны — веб-порты не протокол Nebula, не-админу к маяку доступа нет.
    return aGroups.includes('admin') && !deny ? { ports: 'any', proto: 'any' } : null;
  }
  // Админ-доступ к B (если не выключен флагом admin_access и нет deny-связи)
  if (aGroups.includes('admin') && b.admin_access !== false && !deny) return { ports: 'any', proto: 'any' };
  // Сервисы B, чья сервис-группа входит в группы A
  const matched = (b.services || []).filter(s => aGroups.includes(s.group));
  if (!matched.length) return null;
  const ports = [];
  const protos = new Set();
  matched.forEach(s => {
    protos.add(s.proto || 'any');
    String(s.ports || 'any').split(',').forEach(p => { p = p.trim(); if (p && !ports.includes(p)) ports.push(p); });
  });
  const proto = protos.size === 1 ? [...protos][0] : 'any';
  return { ports: ports.length ? ports.join(',') : 'any', proto };
}

// Эффективный доступ A→B = сервисный/админ reach ИЛИ allow-связь, минус deny-связь.
// Зеркало генерации: групповые правила (сервисы/админ) deny НЕ исключает (правила
// групп Nebula широкие), deny исключает только per-node allow-связь.
function effectiveAccess(aLabel, bLabel) {
  const reach = groupReachable(aLabel, bLabel);
  if (reach) return reach.pingOnly ? { allowed: true, pingOnly: true, proto: 'icmp' } : { allowed: true, ports: reach.ports };
  const deny = accessLinks.some(l => l.from === aLabel && l.to === bLabel && l.action === 'deny');
  const allow = accessLinks.find(l => l.from === aLabel && l.to === bLabel && l.action === 'allow');
  if (allow && !deny) {
    // Маяк СЕТИ АДМИНА — чёрный ящик: allow-связь не даёт доступ — зеркало
    // генератора (admin_net_lh: только icmp-правило, никаких per-node host-правил).
    const b = nodes.find(n => n.label === bLabel);
    if (isAdminNetLighthouse(b)) return { allowed: true, pingOnly: true, proto: 'icmp' };
    return { allowed: true, ports: allow.ports || 'any' };
  }
  if (deny) return { allowed: false, explicit: true };
  return { allowed: false, explicit: false };
}

// Настоящий доступ (не ping-only): пинг (icmp) — не доступ к портам.
// Счётчик «acc» на карточках узлов считает только настоящий доступ.
function hasRealAccess(aLabel, bLabel) {
  const r = effectiveAccess(aLabel, bLabel);
  return r.allowed && !r.pingOnly;
}

// D8: авто-связи админа — ЯВНЫЕ стрелки админ->узел в accessLinks. Админ
// «видит» все узлы: связь между каждым админ-узлом и каждым обычным узлом.
// При создании узла добавляются связи между ним и админ-узлами (для обычного
// узла — если админ-доступ не выключен флагом admin_access).
function pushAdminLink(from, to) {
  const exists = accessLinks.some(l => l.from === from && l.to === to && l.action === 'allow');
  if (!exists) accessLinks.push({ id: crypto.randomUUID(), from, to, action: 'allow', ports: 'any', proto: 'any' });
}
function syncAdminLinks(node) {
  const isAdmin = n => (n.groups || []).includes('admin');
  // Маяк сети админа (isAdminNetworkView): админ-связь allow any/any не
  // создаём — у сети админа к маяку только пинг, доступа нет (зеркало генератора).
  const adminNetLh = n => n.is_lh && isAdminNetworkView();
  if (isAdmin(node)) {
    // узел — админ: он должен видеть все обычные узлы (кроме маяка сети админа)
    nodes.forEach(other => {
      if (other.id !== node.id && !isAdmin(other) && !adminNetLh(other)) pushAdminLink(node.label, other.label);
    });
  } else if (node.admin_access !== false && !adminNetLh(node)) {
    // узел обычный и админ-доступ включён: админ-узлы должны его видеть
    nodes.forEach(other => {
      if (other.id !== node.id && isAdmin(other)) pushAdminLink(other.label, node.label);
    });
  }
}

function renderAccessPanel() {
  const panel = document.getElementById('access-panel');
  if (!panel) return;
  const n = selectedNodeId ? nodes.find(x => x.id === selectedNodeId) : null;
  if (!n) { panel.classList.remove('open'); panel.innerHTML = ''; panel.onclick = null; return; }

  const canTo = [], canFrom = [], denied = [];
  let blocked = 0;
  nodes.forEach(o => {
    if (o.id === n.id) return;
    const a1 = effectiveAccess(n.label, o.label);
    const a2 = effectiveAccess(o.label, n.label);
    if (a1.allowed) canTo.push({ o, a: a1 });
    else if (a1.explicit) denied.push({ from: n.label, to: o.label });
    else blocked++;
    if (a2.allowed) canFrom.push({ o, a: a2 });
    else if (a2.explicit) denied.push({ from: o.label, to: n.label });
    else blocked++;
  });

  const portsTxt = p => (p === 'any' ? 'any port' : p);
  // pingOnly (маяк сети админа): вместо портов — «ping only»; кнопка deny скрыта —
  // пинг есть всегда (константа генератора), это не переключаемый доступ.
  const accessTxt = a => (a.pingOnly ? 'ping only (icmp)' : portsTxt(a.ports));
  const denyBtn = (from, to) =>
    '<button class="deny" data-act="revoke" data-from="' + from + '" data-to="' + to + '">deny</button>';
  let html = '<h2>' + esc(n.label) + '</h2>' +
    '<div class="sub">' + esc(n.ip_nebula || n.ip_public || '—') +
    (n.groups && n.groups.length ? ' · ' + esc(n.groups.join(', ')) : ' · no groups') + '</div>';

  // System info section (only if node has ssh_target)
  if (n.ssh_target) {
    html += '<div class="panel-section"><h3>System Information</h3>' +
      '<div id="system-info-loading" class="empty-note">Loading...</div></div>';
  }

  html += '<div class="panel-section"><h3>Can access</h3>';
  if (!canTo.length) html += '<div class="empty-note">no nodes — all denied</div>';
  canTo.forEach(c => {
    html += '<div class="access-row"><span class="dot green"></span>' +
      '<span class="name">' + esc(c.o.label) + '</span>' +
      '<span class="ports">' + accessTxt(c.a) + '</span>' +
      (c.a.pingOnly ? '' : denyBtn(n.label, c.o.label)) + '</div>';
  });
  html += '</div>';

  html += '<div class="panel-section"><h3>Accessible by</h3>';
  if (!canFrom.length) html += '<div class="empty-note">nobody — denied by default</div>';
  canFrom.forEach(c => {
    html += '<div class="access-row"><span class="dot green"></span>' +
      '<span class="name">' + esc(c.o.label) + '</span>' +
      '<span class="ports">' + accessTxt(c.a) + '</span>' +
      (c.a.pingOnly ? '' : denyBtn(c.o.label, n.label)) + '</div>';
  });
  html += '</div>';

  if (denied.length) {
    html += '<div class="panel-section"><h3>Explicitly denied</h3>';
    denied.forEach(d => {
      html += '<div class="access-row"><span class="dot red"></span>' +
        '<span class="name">' + esc(d.from) + ' → ' + esc(d.to) + '</span>' +
        '<button class="remove" data-act="remove" data-from="' + d.from + '" data-to="' + d.to + '">remove</button></div>';
    });
    html += '</div>';
  }

  const others = nodes.filter(o => o.id !== n.id);
  // Маяк только-пинг (сеть админа): выдавать доступ некому — секцию прячем.
  if (!isAdminNetLighthouse(n)) {
    html += '<div class="panel-section"><h3>Grant access to me</h3>' +
      '<div class="grant-row"><select id="grant-select">' +
      others.map(o => '<option value="' + o.label + '">' + esc(o.label) + '</option>').join('') +
      '</select><button class="grant" data-act="grant" data-to="' + n.label + '">grant</button></div></div>';
  }

  html += '<div class="default-note">' + blocked + ' more connections denied by default (no shared access, no explicit rules).</div>';

  panel.innerHTML = html;
  panel.classList.add('open');

  // Load system info if node has ssh_target
  if (n.ssh_target) {
    loadSystemInfo(n.label);
  }

  // Делегирование: один обработчик на все кнопки панели (без inline onclick).
  panel.onclick = e => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === 'revoke') revokeAccess(btn.dataset.from, btn.dataset.to);
    else if (act === 'remove') clearDeny(btn.dataset.from, btn.dataset.to);
    else if (act === 'grant') grantAccess(btn.dataset.to);
  };
}

// Кэш системной информации (в памяти браузера)
window.systemInfoCache = window.systemInfoCache || {};

// Загрузка системной информации узла
async function loadSystemInfo(nodeName) {
  const infoDiv = document.getElementById('system-info-loading');
  if (!infoDiv) return;

  // Проверка кэша сначала
  if (window.systemInfoCache[nodeName]) {
    renderSystemInfo(infoDiv, window.systemInfoCache[nodeName]);
    return;
  }

  try {
    const res = await apiFetch('/api/node/' + encodeURIComponent(nodeName) + '/system-info');
    const data = await res.json();

    if (data.error) {
      infoDiv.innerHTML = '<div class="empty-note">Error: ' + esc(data.error) + '</div>';
      return;
    }

    // Кэширование результата
    window.systemInfoCache[nodeName] = data;
    renderSystemInfo(infoDiv, data);
  } catch (e) {
    infoDiv.innerHTML = '<div class="empty-note">Error: ' + esc(e.message) + '</div>';
  }
}

// Рендер системной информации
function renderSystemInfo(container, data) {
  const warnings = data.warnings && data.warnings.length > 0
    ? '<div style="color: var(--red); margin-top: 8px;">' + data.warnings.map(w => 'WARNING: ' + esc(w)).join('<br>') + '</div>'
    : '';

  container.innerHTML =
    '<div class="access-row"><span class="name">OS:</span><span class="ports">' + esc(data.os) + '</span></div>' +
    '<div class="access-row"><span class="name">Arch:</span><span class="ports">' + esc(data.arch) + '</span></div>' +
    '<div class="access-row"><span class="name">Init:</span><span class="ports">' + esc(data.init_system) + '</span></div>' +
    warnings;
}

// revoke — запретить разрешённую пару: allow-связь → deny, либо создать deny-связь.
function revokeAccess(srcLabel, dstLabel) {
  const existing = accessLinks.find(l => l.from === srcLabel && l.to === dstLabel);
  if (existing) existing.action = 'deny';
  else accessLinks.push({ id: crypto.randomUUID(), from: srcLabel, to: dstLabel, action: 'deny', ports: 'any', proto: 'any' });
  saveMap(); renderAll(); showStatus('Access denied', true);
}

// clearDeny — убрать deny-связь (восстановить доступ по умолчанию/группам).
function clearDeny(srcLabel, dstLabel) {
  accessLinks = accessLinks.filter(l => !(l.from === srcLabel && l.to === dstLabel && l.action === 'deny'));
  saveMap(); renderAll(); showStatus('Deny removed', true);
}

// grant — разрешить выбранному узлу доступ к фокус-узлу.
function grantAccess(dstLabel) {
  const sel = document.getElementById('grant-select');
  if (!sel) return;
  const srcLabel = sel.value;
  const existing = accessLinks.find(l => l.from === srcLabel && l.to === dstLabel);
  if (existing) existing.action = 'allow';
  else accessLinks.push({ id: crypto.randomUUID(), from: srcLabel, to: dstLabel, action: 'allow', ports: 'any', proto: 'any' });
  saveMap(); renderAll(); showStatus('Access granted', true);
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
    const has_nebula = n.has_nebula ?? (n.ip_nebula || n.ipv6_nebula);
    const icon = ICONS[n.type] || ICONS.other;
    const v4_attr = n.ip_nebula ? ` data-ip="${String(n.ip_nebula).split('/')[0]}"` : '';
    const v6_attr = n.ipv6_nebula ? ` data-ip="${String(n.ipv6_nebula).split('/')[0]}"` : '';
    const lan_attr = n.ip_local ? ` data-ip="${String(n.ip_local).split('/')[0]}"` : '';
    const pub_attr = n.ip_public ? ` data-ip="${String(n.ip_public).split('/')[0]}"` : '';
    const nebula_rows = has_nebula ? `
      <div class="node-body"><span class="ip-col"><span class="ip-label">v4</span><span${v4_attr}>${esc(n.ip_nebula) || '—'}</span>${n.port_nebula ? '<span class="ip-port">:' + esc(n.port_nebula) + '</span>' : ''}</span></div>
      <div class="node-body"><span class="ip-col"><span class="ip-label">v6</span><span${v6_attr}>${esc(n.ipv6_nebula) || '—'}</span></span></div>` : `
      <div class="node-body"><span class="ip-col"><span class="ip-label">LAN</span><span${lan_attr}>${esc(n.ip_local) || '—'}</span></span></div>`;
    const lh_readonly = SERVER_ROLE === 'network' && n.is_lh;
    const can_deploy = has_nebula && (n.ssh_target || n.is_local) && !lh_readonly;
    const deploy_buttons = can_deploy ? `
        <button class="dep" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); deployNebulaFromNode('${n.id}')" data-tooltip="Deploy Nebula">D</button>
        <button class="rem" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); removeNebulaFromNode('${n.id}')" data-tooltip="Remove Nebula">R</button>` : '';
    const ssh_target = n.ssh_target || '';
    const download_button = (has_nebula && !ssh_target && !lh_readonly) ? `
        <button class="dld" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); downloadNodeArchive('${n.id}')" data-tooltip="Extract the archive and run: sudo bash deploy.sh">S</button>` : '';
    // P5: счётчики доступа на карточке (зеркало effectiveAccess — группы + связи-доступа).
    // Считаем только НАСТОЯЩИЙ доступ: ping-only (маяк сети админа) — не доступ к портам.
    const accOut = nodes.filter(o => o.id !== n.id && hasRealAccess(n.label, o.label)).length;
    const accIn = nodes.filter(o => o.id !== n.id && hasRealAccess(o.label, n.label)).length;
    const ips = [];
    if (n.ip_nebula) ips.push('nebula v4: ' + n.ip_nebula + (n.port_nebula ? ':' + n.port_nebula : ''));
    if (n.ipv6_nebula) ips.push('nebula v6: ' + n.ipv6_nebula);
    if (n.ip_public) ips.push('public: ' + n.ip_public);
    if (n.ip_local) ips.push('local: ' + n.ip_local);
    el.innerHTML = `
      <div class='node-header'>
        <span class='icon'>${icon}</span>
        <span>${esc(n.label)}</span>
        ${n.is_lh ? '<span class="lh-badge">LH</span>' : ''}
        ${lh_readonly ? '<span class="badge badge-yellow" style="margin-left:4px;font-size:9px">read-only</span>' : ''}
        ${n.is_relay ? '<span class="relay-badge">relay</span>' : ''}
        ${n.use_relays ? '<span class="badge badge-blue" style="margin-left:4px;font-size:9px">use relay</span>' : ''}
        ${has_nebula ? '' : '<span class="badge badge-yellow" style="margin-left:4px;font-size:9px">Net device</span>'}
      </div>
      ${nebula_rows}
      <div class="node-body"><span class="ip-col"><span class="ip-label">pub</span><span${pub_attr}>${esc(n.ip_public) || '—'}</span></span></div>
      ${n.groups && n.groups.length ? `<div class="node-body"><span class="ip-col"><span class="ip-label">grp</span><span>${esc(n.groups.join(', '))}</span></span></div>` : ''}
      ${(accOut || accIn) ? `<div class="node-body"><span class="ip-col"><span class="ip-label">acc</span><span data-tooltip="Can access → / Accessible by ←">→ ${accOut} · ← ${accIn}</span></span></div>` : ''}
      <div class="node-actions">
        ${deploy_buttons}
        ${download_button}
        ${lh_readonly ? '' : `<button class="edit" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); openEditNode('${n.id}')" data-tooltip="Edit">✏</button>`}
        ${lh_readonly ? '' : `<button class="del" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); deleteNode('${n.id}')" data-tooltip="Delete">✕</button>`}
      </div>
      <div class="conn-dot top" data-side="top" data-node="${n.id}"></div>
      <div class="conn-dot bottom" data-side="bottom" data-node="${n.id}"></div>
      <div class="conn-dot left" data-side="left" data-node="${n.id}"></div>
      <div class="conn-dot right" data-side="right" data-node="${n.id}"></div>
      <div class="conn-dot tl" data-side="top" data-node="${n.id}"></div>
      <div class="conn-dot tr" data-side="top" data-node="${n.id}"></div>
      <div class="conn-dot bl" data-side="bottom" data-node="${n.id}"></div>
      <div class="conn-dot br" data-side="bottom" data-node="${n.id}"></div>
    `;
    el.addEventListener('mousedown', e => onNodeMouseDown(e, n));
    if (ips.length) el.setAttribute('data-tooltip', ips.join('\n'));
    el.querySelectorAll('.conn-dot').forEach(dot => {
      dot.addEventListener('mousedown', e => {
        e.stopPropagation();
        linkMode = true;
        linkSourceNode = n.id;
        linkSourceSide = dot.dataset.side;
        dot.style.background = cssVar('--dot-active');
        dot.style.transform = 'scale(2)';
        showStatus('Drag to target node...', false);
      });
    });
    canvas.appendChild(el);
  });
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
  // Сброс conn-dot облака
  if (cloud.visible) {
    document.querySelectorAll('.cloud-node .conn-dot').forEach(d => {
      d.style.background = ''; d.style.transform = '';
    });
  }
  linkMode = false; linkSourceNode = null; linkSourceSide = null;
}

// ═══════════════════════════════════════════
//  MINIMAP
// ═══════════════════════════════════════════
function updateMinimap() {
  if (!minimapCanvas || !minimapCtx) return;
  const mc = minimapCanvas, mw = 180, mh = 120;
  mc.width = mw; mc.height = mh;
  minimapCtx.clearRect(0, 0, mw, mh);
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  nodes.forEach(n => {
    minX = Math.min(minX, n.x); minY = Math.min(minY, n.y);
    maxX = Math.max(maxX, n.x + 300); maxY = Math.max(maxY, n.y + 90);
  });
  // Облако тоже учитываем
  if (cloud.visible) {
    minX = Math.min(minX, cloud.x); minY = Math.min(minY, cloud.y);
    maxX = Math.max(maxX, cloud.x + 160); maxY = Math.max(maxY, cloud.y + 120);
  }
  if (minX === Infinity) { minX = -200; minY = -200; maxX = 200; maxY = 200; }
  const pad = 20, rangeX = maxX - minX + pad * 2 || 1, rangeY = maxY - minY + pad * 2 || 1;
  const scale = Math.min(mw / rangeX, mh / rangeY);
  const offX = (mw - rangeX * scale) / 2, offY = (mh - rangeY * scale) / 2;
  function toMM(wx, wy) { return { x: (wx - minX + pad) * scale + offX, y: (wy - minY + pad) * scale + offY }; }
  nodes.forEach(n => {
    const p = toMM(n.x, n.y);
    minimapCtx.fillStyle = NODE_COLORS[n.type] || '#4a90d9';
    minimapCtx.fillRect(p.x, p.y, Math.max(4, 300 * scale), Math.max(2, 90 * scale));
  });
  // Облако в миникарте
  if (cloud.visible) {
    const p = toMM(cloud.x, cloud.y);
    minimapCtx.fillStyle = cssVar('--mm-cloud');
    minimapCtx.fillRect(p.x, p.y, Math.max(4, 160 * scale), Math.max(2, 120 * scale));
    minimapCtx.fillStyle = cssVar('--text-dim');
    minimapCtx.font = `${Math.max(8, 10 * scale)}px sans-serif`;
    minimapCtx.textAlign = 'center';
    minimapCtx.fillText('Internet', p.x + 80 * scale, p.y + 60 * scale);
  }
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
// ═══════════════════════════════════════════
//  СВОДНАЯ КАРТА: карточки сетей админов на карте супер-админа
//  Клик по карточке — открыть карту этой сети; драг — перемещение (позиция
//  сохраняется в localStorage); Block/Unblock — эндпоинты P3.
// ═══════════════════════════════════════════
function renderNetCards() {
  canvas.querySelectorAll('.net-card').forEach(el => el.remove());
  if (!SUMMARY_NETS.length) return;
  SUMMARY_NETS.forEach((net, i) => {
    if (!NET_CARD_POS[net.name]) {
      // Дефолтная позиция — правее узлов своей сети, столбиком
      const maxX = nodes.length ? Math.max(...nodes.map(n => n.x)) : 0;
      NET_CARD_POS[net.name] = { x: snap(maxX + 420), y: snap(80 + i * 180) };
    }
    const pos = NET_CARD_POS[net.name];
    const el = document.createElement('div');
    el.className = 'net-card' + (net.blocked ? ' blocked' : '');
    el.dataset.net = net.name;
    el.style.left = pos.x + 'px';
    el.style.top = pos.y + 'px';
    el.innerHTML = `
      <div class="nc-head"><span class="nc-name">${esc(net.net_name || net.name)}</span><span class="nc-tag">admin network</span></div>
      <div class="nc-sub">${esc(net.subnet || '—')}</div>
      <div class="nc-lh">lighthouse: <b>${esc(net.lighthouse || '—')}</b> · nodes: ${net.nodes || 0}</div>
      ${net.blocked ? '<div class="nc-blocked-mark">BLOCKED · instance service stopped</div>' : ''}
      <div class="nc-actions">
        ${net.blocked
          ? `<button class="nc-unblock" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); unblockNetwork('${net.name}')">Unblock</button>`
          : `<button class="nc-block" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); blockNetwork('${net.name}')">Block</button>`}
        <button onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); setActiveNetwork('${net.name}')">Open map</button>
        <button class="nc-del" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); deleteNetwork('${net.name}')">Delete</button>
      </div>`;
    el.addEventListener('mousedown', e => onNetCardMouseDown(e, net));
    el.addEventListener('click', e => {
      if (netCardMoved) { netCardMoved = false; return; }
      if (e.target.closest('button')) return;
      setActiveNetwork(net.name);
    });
    canvas.appendChild(el);
  });
}

function onNetCardMouseDown(e, net) {
  if (e.button !== 0 || e.target.closest('button')) return;
  e.preventDefault(); e.stopPropagation();
  const wp = screenToWorld(e.clientX, e.clientY);
  const pos = NET_CARD_POS[net.name] || { x: 0, y: 0 };
  dragNetCard = net;
  netCardMoved = false;
  netCardStart = { x: wp.x, y: wp.y };
  dragNetOff = { x: wp.x - pos.x, y: wp.y - pos.y };
}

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
  if (e.button === 2 || linkMode || e.target.closest('.node-card') || e.target.closest('.net-card') || e.target.closest('.link-del-btn') || e.target.closest('.link-group') || e.target.closest('.access-panel')) return;
  panStart = { x: e.clientX - panX, y: e.clientY - panY };
  isPanning = true;
  selectedNodeId = null;
  renderAll();
  e.preventDefault();
});

document.addEventListener('mousemove', e => {
  if (linkMode) { renderLinkPreview(e.clientX, e.clientY); return; }
  if (isPanning && panStart) {
    e.preventDefault();
    panX = e.clientX - panStart.x; panY = e.clientY - panStart.y;
    updateViewport(); updateMinimap(); return;
  }
  if (dragNode) {
    e.preventDefault();
    const wp = screenToWorld(e.clientX, e.clientY);
    const nx = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.x - dragOffX))),
      ny = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.y - dragOffY)));
    dragNode.x = nx; dragNode.y = ny;
    const el = canvas.querySelector(`.node-card[data-id="${dragNode.id}"]`);
    if (el) { el.style.left = nx + 'px'; el.style.top = ny + 'px'; }
    renderAccessLinks(); updateMinimap();
    return;
  }
  if (dragNetCard) {
    e.preventDefault();
    const wp = screenToWorld(e.clientX, e.clientY);
    if (!netCardMoved && netCardStart && (Math.abs(wp.x - netCardStart.x) > 4 || Math.abs(wp.y - netCardStart.y) > 4)) netCardMoved = true;
    if (netCardMoved) {
      const nx = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.x - dragNetOff.x))),
        ny = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.y - dragNetOff.y)));
      NET_CARD_POS[dragNetCard.name] = { x: nx, y: ny };
      const el = canvas.querySelector(`.net-card[data-net="${dragNetCard.name}"]`);
      if (el) { el.style.left = nx + 'px'; el.style.top = ny + 'px'; }
      renderAccessLinks(); updateMinimap();
    }
    return;
  }
});

document.addEventListener('mouseup', e => {
  if (linkMode) {
    const target = e.target.closest('.conn-dot') || e.target.closest('.node-card') || e.target.closest('.cloud-node');
    if (target) {
      const targetId = target.dataset.node || target.dataset.id;
      if (targetId && targetId !== linkSourceNode) {
        // Связь-доступа: from/to = label узла (= ключ конфига) или '__cloud__'
        const resolveLabel = (id) => (id === '__cloud__' ? '__cloud__' : (nodes.find(n => n.id === id) || {}).label || null);
        const srcLabel = resolveLabel(linkSourceNode);
        const tgtLabel = resolveLabel(targetId);
        if (srcLabel && tgtLabel && srcLabel !== tgtLabel) {
          // Маяк СЕТИ АДМИНА — чёрный ящик: связь-доступа к нему не создаём —
          // зеркало генератора (admin_net_lh: только icmp-правило, без host-правил).
          const tgtNode = nodes.find(n => n.label === tgtLabel);
          if (isAdminNetLighthouse(tgtNode)) {
            showStatus('Lighthouse is ping-only — access link not created', false);
          } else {
            const exists = accessLinks.some(l => l.from === srcLabel && l.to === tgtLabel);
            if (exists) {
              showStatus('Access link already exists', false);
            } else {
              accessLinks.push({
                id: crypto.randomUUID(),
                from: srcLabel,
                to: tgtLabel,
                action: 'allow',
                ports: 'any',
                proto: 'any',
              });
              saveMap();
              renderAll();
              showStatus('Access link created', true);
            }
          }
        }
      }
    }
    clearLinkPreview(); return;
  }
  isPanning = false; panStart = null;
  e.preventDefault();
  if (dragNode) {
    const el = canvas.querySelector(`.node-card[data-id="${dragNode.id}"]`);
    if (el) el.classList.remove('dragging');
    saveMap(); dragNode = null;
  }
  if (dragNetCard) {
    saveNetCardPos(); dragNetCard = null; netCardStart = null;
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
  const nodeEl = e.target.closest('.node-card');
  if (nodeEl) {
    selectedNodeId = nodeEl.dataset.id;
    renderAll();
  }
});

// ═══════════════════════════════════════════
//  NODE CRUD
// ═══════════════════════════════════════════
function onTypeChange() {
  const type = document.getElementById('nm-type').value;
  onPortToggle();
  toggleBaseFields();
  toggleIpFieldsVisibility();
  clearNodeError();
}

// Тип маяка всегда "server" (единственный тип маяка): чекбокс Lighthouse
// автоматически выбирает server и блокирует селект типа до снятия чекбокса.
function onLhToggle() {
  const isLh = document.getElementById('nm-is-lh').checked;
  const typeSel = document.getElementById('nm-type');
  if (isLh) {
    typeSel.value = 'server';
    typeSel.disabled = true;
    typeSel.style.opacity = '0.5';
  } else {
    typeSel.disabled = false;
    typeSel.style.opacity = '';
  }
  onTypeChange();
}

function onPortToggle() {
  const isLh = document.getElementById('nm-is-lh').checked;
  const portField = document.getElementById('nm-port-nebula');
  if (isLh) {
    portField.disabled = false;
    portField.placeholder = '1194';
    portField.style.pointerEvents = 'auto';
    portField.style.opacity = '1';
  } else {
    portField.disabled = true;
    portField.value = '';
    portField.style.pointerEvents = 'none';
    portField.style.opacity = '0.4';
  }
}

function toggleBaseFields() {
  // Base поля всегда активны — пользователь вводит/меняет вручную
  const baseFields = ['nm-ip-suffix', 'nm-base-ipv4', 'nm-base-ipv6'];
  baseFields.forEach(id => {
    const el = document.getElementById(id);
    el.disabled = false;
    el.style.pointerEvents = 'auto';
    el.style.opacity = '1';
  });
}

function updateLhCheckboxVisibility() {
  // админ сети не создаёт маяки — чекбокс скрыт (принуждение и так на бэкенде)
  const cb = document.getElementById('nm-is-lh');
  if (!cb) return;
  const field = cb.closest('.field');
  if (field) field.style.display = (SERVER_ROLE === 'network') ? 'none' : '';
}

function toggleAdvancedFields() {
  const adv_field = document.getElementById('nm-adv-addrs-field');
  const checked = document.getElementById('nm-advanced').checked;
  if (adv_field) adv_field.style.display = checked ? '' : 'none';
}

// ── Сервисы узла (сервисная модель доступа): динамический список строк
// «группа + порты + протокол». Сервис = группа, для которой узел открывает
// порты. Один узел может держать несколько сервисов. Строки строятся через
// createElement (не innerHTML-интерполяция) — защита от XSS по значению.
function addServiceRow(group, ports, proto) {
  const container = document.getElementById('nm-services');
  if (!container) return;
  const row = document.createElement('div');
  row.className = 'svc-row';
  row.style.cssText = 'display:flex;gap:6px;align-items:center;margin-bottom:4px';
  const grpInput = document.createElement('input');
  grpInput.className = 'svc-group';
  grpInput.placeholder = 'group';
  grpInput.style.cssText = 'flex:1';
  grpInput.value = group || '';
  const portsInput = document.createElement('input');
  portsInput.className = 'svc-ports';
  portsInput.placeholder = 'ports (e.g. 11434 or any)';
  portsInput.style.cssText = 'flex:1';
  portsInput.value = ports || '';
  const protoSel = document.createElement('select');
  protoSel.className = 'svc-proto';
  protoSel.style.cssText = 'width:auto';
  ['any', 'tcp', 'udp', 'icmp'].forEach(p => {
    const opt = document.createElement('option');
    opt.value = p;
    opt.textContent = p;
    if ((proto || 'any') === p) opt.selected = true;
    protoSel.appendChild(opt);
  });
  const rmBtn = document.createElement('button');
  rmBtn.type = 'button';
  rmBtn.className = 'svc-remove';
  rmBtn.textContent = '✕';
  rmBtn.addEventListener('click', () => row.remove());
  row.appendChild(grpInput);
  row.appendChild(portsInput);
  row.appendChild(protoSel);
  row.appendChild(rmBtn);
  container.appendChild(row);
}

function renderServiceRows(services) {
  const container = document.getElementById('nm-services');
  if (!container) return;
  container.innerHTML = '';
  (services || []).forEach(s => addServiceRow(s.group, s.ports, s.proto));
}

function collectServices() {
  const container = document.getElementById('nm-services');
  if (!container) return [];
  const out = [];
  container.querySelectorAll('.svc-row').forEach(row => {
    const group = row.querySelector('.svc-group').value.trim();
    const ports = row.querySelector('.svc-ports').value.trim() || 'any';
    const proto = row.querySelector('.svc-proto').value;
    if (group) out.push({ group, ports, proto });
  });
  return out;
}

function openAddNode() {
  editingNode = null;
  clearNodeError();
  document.getElementById('node-modal-title').textContent = 'New Node';
  document.getElementById('nm-label').value = '';
  document.getElementById('nm-type').value = 'server';
  document.getElementById('nm-ip-nebula').value = '';
  document.getElementById('nm-ipv6-nebula').value = '';
  document.getElementById('nm-ip-suffix').value = '1';
  document.getElementById('nm-base-ipv4').value = '192.168.10.0';
  document.getElementById('nm-base-ipv6').value = 'fd00:1234:5678:abcd::';
  document.getElementById('nm-base-ipv4').style.borderColor = '';
  document.getElementById('nm-base-ipv6').style.borderColor = '';
  document.getElementById('nm-base-ipv4').title = '';
  document.getElementById('nm-base-ipv6').title = '';
  document.getElementById('nm-groups').value = '';
  renderServiceRows([]);
  document.getElementById('nm-admin-access').checked = true;
  document.getElementById('nm-adv-routes').value = '';
  document.getElementById('nm-subnet-group').value = '';
  document.getElementById('nm-port-nebula').value = '';
  document.getElementById('nm-is-lh').checked = false;
  document.getElementById('nm-is-relay').checked = false;
  document.getElementById('nm-use-relays').checked = false;
  document.getElementById('nm-inline-certs').checked = false;
  document.getElementById('nm-advanced').checked = false;
  toggleAdvancedFields();
  onLhToggle();
  document.getElementById('nm-ip-public').value = '';
  document.getElementById('nm-ip-local').value = '';
  document.getElementById('nm-ssh-target').value = '';
  document.getElementById('nm-advertise-addrs').value = '';
  document.getElementById('nm-desc').value = '';
  document.getElementById('node-modal').classList.add('open');
  document.getElementById('nm-label').focus();
  updateLhCheckboxVisibility();
  loadBaseFromLighthouse();
  onPortToggle();
  toggleBaseFields();
}

async function loadBaseFromLighthouse() {
  try {
    const res = await apiFetch('/api/config');
    if (!res.ok) return;
    const config = await res.json();
    const lighthouses = config['lighthouse'] || {};
    if (Object.keys(lighthouses).length === 0) return;

    // Находим первый lighthouse с полными данными
    let lhBaseIpv4 = '', lhBaseIpv6 = '', lhPort = '';
    for (const [name, lhData] of Object.entries(lighthouses)) {
      if (!lhData.am_lighthouse) continue;
      if (!lhBaseIpv4 && lhData.base_ipv4) lhBaseIpv4 = lhData.base_ipv4.split('/')[0];
      else if (!lhBaseIpv4) {
        const nebula = lhData.nebula_ip || {};
        if (nebula.ipv4) lhBaseIpv4 = nebula.ipv4.split('/')[0];
      }
      if (!lhBaseIpv6 && lhData.base_ipv6) lhBaseIpv6 = lhData.base_ipv6.split('/')[0];
      else if (!lhBaseIpv6) {
        const nebula = lhData.nebula_ip || {};
        if (nebula.ipv6) lhBaseIpv6 = nebula.ipv6.split('/')[0];
      }
      if (!lhPort && lhData.port) lhPort = lhData.port;
      if (lhBaseIpv4 && lhBaseIpv6 && lhPort) break;
    }

    if (!lhBaseIpv4 && !lhBaseIpv6) return;

    // Заполняем base поля
    document.getElementById('nm-base-ipv4').value = lhBaseIpv4 || '';
    document.getElementById('nm-base-ipv6').value = lhBaseIpv6 || '';

    // Следующий свободный suffix
    const allNodes = { ...(config.lighthouse || {}), ...(config.hosts || {}) };
    const usedSuffixes = new Set();
    for (const [, nd] of Object.entries(allNodes)) {
      const nt = nd._node_type || nd.type;
      if (['router', 'switch', 'firewall', 'ap', 'other'].includes(nt)) continue;
      const s = nd.ip_suffix;
      if (s && typeof s === 'number') usedSuffixes.add(s);
    }
    // IP Suffix в форме создания = max(существующих)+1 ВСЕГДА
    // (не «первый свободный от маяка» — тот может быть НИЖЕ максимума сети)
    const candidate = usedSuffixes.size ? Math.max(...usedSuffixes) + 1 : 1;
    // Переполнение 254 → поле пусто; saveNodeModal блокирует сохранение с ошибкой
    document.getElementById('nm-ip-suffix').value = candidate <= 254 ? String(candidate) : '';

    // Порт: если у маяка есть порт — копируем
    if (lhPort) {
      document.getElementById('nm-port-nebula').value = lhPort;
    }
    _LH_PORT = lhPort || '';
  } catch (e) {
    console.error('loadBaseFromLighthouse error:', e);
  }
}

function openEditNode(id) {
  const n = nodes.find(x => x.id === id);
  if (!n) return;
  editingNode = n;
  clearNodeError();
  document.getElementById('node-modal-title').textContent = 'Edit Node';
  document.getElementById('nm-label').value = n.label;
  document.getElementById('nm-type').value = n.type;
  document.getElementById('nm-ip-nebula').value = n.ip_nebula || '';
  document.getElementById('nm-ipv6-nebula').value = n.ipv6_nebula || '';
  // Base поля для авто-IP
  document.getElementById('nm-base-ipv4').value = n.base_ipv4 || '';
  document.getElementById('nm-base-ipv6').value = n.base_ipv6 || '';
  document.getElementById('nm-ip-suffix').value = n.ip_suffix || '';
  document.getElementById('nm-groups').value = (n.groups || []).join(',');
  renderServiceRows(n.services || []);
  document.getElementById('nm-admin-access').checked = n.admin_access !== false;
  document.getElementById('nm-adv-routes').value = (n.advertised_routes || []).join(', ');
  document.getElementById('nm-subnet-group').value = n.subnet_access_group || '';
  document.getElementById('nm-port-nebula').value = n.port_nebula || '';
  document.getElementById('nm-is-lh').checked = !!n.is_lh;
  if (n.is_lh) { document.getElementById('nm-type').value = 'server'; }
  document.getElementById('nm-is-relay').checked = !!n.is_relay;
  document.getElementById('nm-use-relays').checked = !!n.use_relays;
  document.getElementById('nm-inline-certs').checked = !!n.inline_certs;
  // Продвинутые настройки: чекбокс включён если есть advertise_addrs
  const has_adv_addrs = !!(n.advertise_addrs && n.advertise_addrs.length);
  document.getElementById('nm-advanced').checked = has_adv_addrs;
  toggleAdvancedFields();
  document.getElementById('nm-ip-public').value = n.ip_public || '';
  document.getElementById('nm-ip-local').value = n.ip_local || '';
  document.getElementById('nm-ssh-target').value = n.ssh_target || '';
  document.getElementById('nm-advertise-addrs').value = (n.advertise_addrs || []).join('\n');
  document.getElementById('nm-desc').value = n.description || '';
  document.getElementById('node-modal').classList.add('open');
  document.getElementById('nm-label').focus();
  updateLhCheckboxVisibility();
  onLhToggle();
  toggleBaseFields();
}

function closeNodeModal() {
  document.getElementById('node-modal').classList.remove('open');
  editingNode = null;
}

// классы типов для обязательного IP (маппинг
//): локальный класс (router/switch/firewall/ap/other/
// printer/storage) обязан иметь Local IP; небула-класс (server/pc/phone +
// legacy/неизвестный тип) обязан иметь Nebula IP; internet — облако, IP нет вовсе.
const LOCAL_IP_TYPES = new Set(['router', 'switch', 'firewall', 'ap', 'other', 'printer', 'storage']);

// ошибка — внутри модалки (тулбар перекрыт оверлеем position:fixed z-index:200)
function showNodeError(msg, fieldId) {
  const el = document.getElementById('node-error');
  if (el) el.textContent = msg;
  if (fieldId) {
    const f = document.getElementById(fieldId);
    if (f) f.style.borderColor = 'var(--red)';
  }
  showStatus('Error: ' + msg, false);
}

function clearNodeError() {
  const el = document.getElementById('node-error');
  if (el) el.textContent = '';
  document.querySelectorAll('#node-modal input, #node-modal textarea').forEach(x => { x.style.borderColor = ''; });
}

// следующий suffix = max(существующих)+1 (исключая редактируемый узел)
function nextSuffix(excludeId) {
  let maxS = 0;
  for (const n of nodes) {
    if (excludeId && n.id === excludeId) continue;
    if (typeof n.ip_suffix === 'number' && n.ip_suffix > maxS) maxS = n.ip_suffix;
  }
  return maxS + 1;
}

// при типе internet IP-поля скрыты — облако не имеет IP-адресов
function toggleIpFieldsVisibility() {
  const hide = document.getElementById('nm-type').value === 'internet';
  const row = document.getElementById('nm-base-row');
  if (row) row.style.display = hide ? 'none' : '';
  const ids = ['nm-ip-nebula', 'nm-ipv6-nebula', 'nm-ip-local', 'nm-ip-public'];
  ids.forEach(id => {
    const el = document.getElementById(id);
    const field = el ? el.closest('.field') : null;
    if (field) field.style.display = hide ? 'none' : '';
  });
}

function saveNodeModal() {
  const label = document.getElementById('nm-label').value.trim() || 'Unnamed';
  const type = document.getElementById('nm-type').value;
  const base_ipv4 = document.getElementById('nm-base-ipv4').value.trim();
  const base_ipv6 = document.getElementById('nm-base-ipv6').value.trim();
  let ip_suffix_raw = document.getElementById('nm-ip-suffix').value.trim();
  // пустое поле при сохранении (не internet) → автозаполнение
  // max(существующих)+1; переполнение 254 → видимая ошибка, сохранение заблокировано.
  if (!ip_suffix_raw && type !== 'internet') {
    const cand = nextSuffix(editingNode ? editingNode.id : null);
    if (cand > 254) {
      showNodeError('Все IP Suffix (1-254) заняты — удалите или измените узел', 'nm-ip-suffix');
      return;
    }
    ip_suffix_raw = String(cand);
    document.getElementById('nm-ip-suffix').value = ip_suffix_raw;
  }
  const ip_suffix = ip_suffix_raw ? parseInt(ip_suffix_raw) : null;

  // Вычисляем Nebula IP из base + suffix
  let ip_nebula = '';
  let ipv6_nebula = '';
  const suffix_num = ip_suffix_raw ? parseInt(ip_suffix_raw) : 0;
  if (suffix_num >= 1 && suffix_num <= 254 && base_ipv4) {
    const parts = base_ipv4.split('.');
    if (parts.length === 4) {
      parts[3] = String(suffix_num);
      ip_nebula = parts.join('.');
    }
  }
  if (suffix_num >= 1 && suffix_num <= 254 && base_ipv6) {
    let hasDC = base_ipv6.includes('::');
    let result = base_ipv6;
    if (hasDC) {
      const idx = base_ipv6.indexOf('::');
      result = base_ipv6.substring(0, idx) + '::' + String(suffix_num);
    } else {
      const parts = base_ipv6.split(':');
      parts[parts.length - 1] = String(suffix_num);
      result = parts.join(':');
    }
    ipv6_nebula = result;
  }

  const hasNebula = !!(ip_nebula || ipv6_nebula);
  const finalSuffix = hasNebula ? (ip_suffix || 1) : ip_suffix;
  const groups_str = document.getElementById('nm-groups').value.trim();
  const services = collectServices();
  const admin_access = document.getElementById('nm-admin-access').checked;
  const adv_routes = document.getElementById('nm-adv-routes').value
    .split(',').map(s => s.trim()).filter(Boolean);
  const subnet_group = document.getElementById('nm-subnet-group').value.trim();
  const is_lh = document.getElementById('nm-is-lh').checked;
  const is_relay = document.getElementById('nm-is-relay').checked;
  const use_relays = document.getElementById('nm-use-relays').checked;
  const inline_certs = document.getElementById('nm-inline-certs').checked;
  const port_nebula = document.getElementById('nm-port-nebula').value.trim();
  const ip_public = document.getElementById('nm-ip-public').value.trim();
  const ip_local = document.getElementById('nm-ip-local').value.trim();
  // ssh_target = только user@IP (путь убран). Если вставили
  // старый формат user@host:/path — обрезаем путь, оставляем user@host.
  const ssh_target = document.getElementById('nm-ssh-target').value.trim().replace(/:.\/.*$/, '');
  const advertise_addrs = document.getElementById('nm-advertise-addrs').value
    .split('\n').map(s => s.trim()).filter(Boolean);
  const desc = document.getElementById('nm-desc').value.trim();

  // Авто-порт: только для НЕ-лайтхаусов
  // Лайтхаус: порт берётся из поля формы (пользователь вводит сам)
  // Обновляем _LH_PORT из текущих нод (может измениться при редактировании маяка)
  for (const n of nodes) {
    if (n.is_lh && n.port_nebula) {
      _LH_PORT = n.port_nebula;
      break;
    }
  }
  let finalPort = port_nebula;
  if (!is_lh) {
    if (port_nebula) {
      finalPort = port_nebula;
    } else if (ip_public) {
      // Публичный IP → порт маяка, если нет → дефолт Nebula 1194
      finalPort = _LH_PORT || '1194';
    } else {
      // Без публичного IP → 0
      finalPort = '0';
    }
  } else if (!finalPort) {
    // Лайтхаус с пустым портом: явное значение вместо '' (мусорные данные
    // в master-конфиге). 4242 = стандартный порт Nebula по умолчанию
    // (генератор теперь подставляет его же в static_host_map).
    finalPort = '4242';
    document.getElementById('nm-port-nebula').value = finalPort;
  }

  // Name validation: ONLY Latin, digits, -, _
  if (label && !/^[a-zA-Z0-9_-]+$/.test(label)) {
    showNodeError('node name — ONLY a-z, 0-9, -, _. Cyrillic is not allowed.', 'nm-label');
    return;
  }

  // обязательный IP по классу типа + запрет дублей local IP.
  // Маппинг: локальный класс (router/switch/firewall/ap/
  // other/printer/storage) → обязателен Local IP; небула-класс (server/pc/phone +
  // legacy/неизвестный тип) → обязателен Nebula IP; internet → IP нет вовсе.
  if (type !== 'internet') {
    // Дубли label запрещены: label — ключ конфига, дубль молча затирает узел
    // (серверный якорь: import_map отдаёт 400; здесь — мгновенный фидбек в модалке)
    if (label) {
      for (const n of nodes) {
        if (editingNode && n.id === editingNode.id) continue;
        if (n.label === label) {
          showNodeError(`Имя узла "${label}" уже занято — дубли запрещены`, 'nm-label');
          return;
        }
      }
    }
    if (LOCAL_IP_TYPES.has(type) && !ip_local) {
      showNodeError(`Узел типа '${type}' обязан иметь Local IP`, 'nm-ip-local');
      return;
    }
    if (!LOCAL_IP_TYPES.has(type) && !ip_nebula && !ipv6_nebula) {
      showNodeError(`Узел типа '${type}' обязан иметь Nebula IP — заполните Base IPv4/IPv6 и IP Suffix`, 'nm-base-ipv4');
      return;
    }
    // дубли local IP запрещены (любой тип, в пределах сети)
    if (ip_local) {
      const localKey = ip_local.split('/')[0].trim().toLowerCase();
      for (const n of nodes) {
        if (editingNode && n.id === editingNode.id) continue;
        const otherLocal = String(n.ip_local || '').split('/')[0].trim().toLowerCase();
        if (otherLocal && otherLocal === localKey) {
          showNodeError(`Local IP ${ip_local} уже занят узлом "${n.label}" — дубли запрещены`, 'nm-ip-local');
          return;
        }
      }
    }
  }

  // IP небула необязателен — для сетевых устройств (роутеры, свитчи, firewall)

  // Если тип "internet" — создаём/перемещаем облако
  if (type === 'internet') {
    const wSize = wrap.getBoundingClientRect();
    const cx = (wSize.width / 2 - panX) / zoom - 80;
    const cy = (wSize.height / 2 - panY) / zoom - 60;
    cloud.x = snap(cx);
    cloud.y = snap(cy);
    cloud.name = label || 'Internet';
    cloud.visible = true;
    closeNodeModal();
    saveMap();
    renderAll();
    showStatus('Internet cloud created', true);
    return;
  }

  // Nebula-адреса (v4+v6) вычисляются из base+suffix для ВСЕХ типов узлов,
  // включая сетевые устройства (решение пользователя 2026-12-21 — отмена
  // правила «netDevices без nebula»): роутер с заполненными Base/Suffix
  // получает адреса наравне с server/pc. Suffix сохраняется всегда —
  // валидатор требует его при наличии nebula_ip.

  // ЖЁСТКИЙ БЛОК дублей ip_suffix + переполнения 1-254.
  // Два узла с одинаковым suffix получают одинаковый nebula IP (base+suffix) —
  // конфликт маршрутизации overlay. suffix уникален внутри сети (требование пользователя).
  const suffixOwner = new Map();
  for (const n of nodes) {
    if (editingNode && n.id === editingNode.id) continue; // свой suffix при редактировании — не дубль
    if (typeof n.ip_suffix === 'number') suffixOwner.set(n.ip_suffix, n.label);
  }
  if (suffixOwner.size >= 254) {
    showNodeError('Все IP Suffix (1-254) заняты — удалите или измените узел', 'nm-ip-suffix');
    return;
  }
  if (finalSuffix != null && suffixOwner.has(finalSuffix)) {
    showNodeError(`IP Suffix ${finalSuffix} уже занят узлом "${suffixOwner.get(finalSuffix)}"`, 'nm-ip-suffix');
    return;
  }

  if (editingNode) {
    editingNode.label = label; editingNode.type = type;
    editingNode.ip_nebula = ip_nebula; editingNode.ipv6_nebula = ipv6_nebula;
    editingNode.base_ipv4 = base_ipv4; editingNode.base_ipv6 = base_ipv6;
    editingNode.ip_suffix = finalSuffix;
    editingNode.groups = groups_str ? groups_str.split(',').map(s => s.trim()).filter(Boolean) : [];
    editingNode.services = services; editingNode.admin_access = admin_access;
    editingNode.advertised_routes = adv_routes;
    editingNode.subnet_access_group = subnet_group;
    editingNode.port_nebula = finalPort; editingNode.is_lh = is_lh;
    editingNode.is_relay = is_relay;
    editingNode.use_relays = use_relays;
    editingNode.inline_certs = inline_certs;
    editingNode.ip_public = ip_public; editingNode.ip_local = ip_local;
    editingNode.ssh_target = ssh_target; editingNode.desc = desc;
    editingNode.advertise_addrs = advertise_addrs;
    editingNode.has_nebula = !!(ip_nebula || ipv6_nebula);
    showStatus('Node updated', true);
  } else {
    const wSize = wrap.getBoundingClientRect();
    const cx = (wSize.width / 2 - panX) / zoom - 150;
    const cy = (wSize.height / 2 - panY) / zoom - 45;
    const newNode = {
      id: crypto.randomUUID(), label, type,
      ip_nebula, ipv6_nebula,
      base_ipv4, base_ipv6,
      ip_suffix: finalSuffix,
      has_nebula: !!(ip_nebula || ipv6_nebula),
      groups: groups_str ? groups_str.split(',').map(s => s.trim()).filter(Boolean) : [],
      services: services, admin_access: admin_access,
      advertised_routes: adv_routes,
      subnet_access_group: subnet_group,
      advertise_addrs: advertise_addrs,
      port_nebula: finalPort, is_lh, is_relay, use_relays, inline_certs, ip_public, ip_local, ssh_target, desc,
      _node_type: type,
      x: snap(cx), y: snap(cy),
      color: NODE_COLORS[type] || '#4a90d9',
      created_at: new Date().toISOString(),
    };
    nodes.push(newNode);
    syncAdminLinks(newNode);  // D8: авто-связь админа (явные стрелки в accessLinks)
    editingNode = newNode;
    showStatus('Node created', true);
  }
  closeNodeModal();
  saveMap();
  renderAll();
  // Ждём save и перечитываем lighthouse для авто-IP следующего узла
  // auto-IP подтянется при следующем открытии
}

async function deleteNode(id) {
  const n = nodes.find(x => x.id === id);
  if (!n) return;
  if (SERVER_ROLE === 'network' && n.is_lh) {
    showStatus('Lighthouse is read-only for network admin', false);
    return;
  }
  if (!await showConfirm('Delete node', `Delete node "${n.label}" and all related links?`)) return;
  nodes = nodes.filter(x => x.id !== id);
  accessLinks = accessLinks.filter(l => l.from !== n.label && l.to !== n.label);
  selectedNodeId = null; saveMap(); renderAll();
  showStatus('Node deleted', true);
}

async function removeNebulaFromNode(nodeId) {
  const n = nodes.find(x => x.id === nodeId);
  if (!n) {
    showStatus('No node selected', false);
    return;
  }
  if (!await showConfirm('Remove Nebula', `Remove Nebula from node "${n.label}"?`)) return;
  showStatus('Removing Nebula...', false);
  try {
    const res = await apiFetch('/api/deploy/remove', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ node: n.label }),
    });
    if (res.ok) {
      showStatus('Nebula removed ✓', true);
      // Инвалидация кэша системной информации после удаления (узел мог измениться)
      delete window.systemInfoCache[n.label];
      loadMap();
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + (err.detail || 'unknown'), false);
    }
  } catch (e) {
    showStatus('Error: ' + e.message, false);
  }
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

async function deployNebula() {
  showStatus('Checking...', false);
  try {
    const dryRes = await apiFetch('/api/deploy/dry-run', { method: 'POST' });
    const dryData = await dryRes.json();

    const deployable = dryData.would_deploy || [];
    const skipped = dryData.would_skip || [];
    const errors = dryData.errors || [];

    if (errors.length > 0) {
      showStatus('Errors: ' + errors.map(e => e.node + ': ' + e.error).join('; '), false);
      return;
    }

    if (deployable.length === 0) {
      showStatus('No deployable nodes', false);
      return;
    }

    const names = deployable.map(n => n.node).join(', ');
    const skipMsg = skipped.length ? '\nSkipped: ' + skipped.map(s => s.node).join(', ') : '';
    const msg = `Deploy to ${deployable.length} node(s):\n${names}${skipMsg}\n\nContinue?`;
    if (!await showConfirm('Deploy Nebula', msg)) {
      showStatus('Deploy cancelled', false);
      return;
    }

    showStatus('Deploying...', false);
    showBusy();
    let pushData;
    try {
      const pushRes = await apiFetch('/api/deploy/push', { method: 'POST' });
      pushData = await pushRes.json();
    } finally {
      hideBusy();
    }

    const deployed = pushData.deployed || [];
    const failed = pushData.failed || [];
    const skippedPush = pushData.skipped || [];

    if (failed.length > 0) {
      showStatus(`Deployed: ${deployed.length}, Failed: ${failed.length}`, false);
    } else {
      showStatus(`Done: ${deployed.length} deployed, ${skippedPush.length} skipped ✓`, true);
    }
  } catch (e) {
    showStatus('Deploy error: ' + e.message, false);
  }
}

async function deployNebulaFromNode(nodeId) {
  const n = nodes.find(x => x.id === nodeId);
  if (!n) {
    showStatus('No node selected', false);
    return;
  }
  if (!await showConfirm('Deploy Nebula', `Deploy Nebula to node "${n.label}"?`)) return;
  showStatus(`Deploying to ${n.label}...`, false);
  showBusy();
  try {
    const res = await apiFetch('/api/deploy/deploy-single', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ node: n.label }),
    });
    if (res.ok) {
      const data = await res.json();
      showStatus(`Deploy OK: ${n.label} ✓`, true);
      // Инвалидация кэша системной информации после деплоя (узел мог измениться)
      delete window.systemInfoCache[n.label];
      loadMap();
    } else {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + (err.detail || 'unknown'), false);
    }
  } catch (e) {
    showStatus('Error: ' + e.message, false);
  } finally {
    hideBusy();
  }
}
async function downloadNodeArchive(nodeId) {
  const n = nodes.find(x => x.id === nodeId);
  if (!n) {
    showStatus('No node selected', false);
    return;
  }
  showStatus(`Downloading ${n.label}...`, false);
  try {
    const res = await apiFetch(`/api/config/export-node/${encodeURIComponent(n.label)}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showStatus('Error: ' + (err.detail || 'unknown'), false);
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${n.label}-nebula.tar.gz`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    showStatus(`Downloaded ${n.label} ✓`, true);
  } catch (e) {
    showStatus('Error: ' + e.message, false);
  }
}

// ═══════════════════════════════════════════
//  EXPORT
// ═══════════════════════════════════════════
async function exportNebulaConfig() {
  showStatus('Validating and generating...', false);
  try {
    // Validation
    const configRes = await apiFetch('/api/config');
    if (!configRes.ok) {
      showStatus('No config-nebula.yaml found', false);
      return;
    }
    const configData = await configRes.json();

    const valRes = await apiFetch('/api/config/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(configData),
    });
    const valResult = await valRes.json();
    if (!valResult.valid) {
      showStatus('Validation error: ' + valResult.error, false);
      return;
    }

    // Check if CA key is encrypted
    let passphrase = '';
    try {
      const caKeyRes = await apiFetch('/api/certs/ca-key-status');
      const caKeyData = await caKeyRes.json();
      if (caKeyData.encrypted) {
        // Берём из .env
        try {
          const envRes = await apiFetch('/api/env/get?key=NEBULA_CA_PASSPHRASE');
          const envData = await envRes.json();
          if (!envData.is_set) {
            passphrase = await askPassphrase();
          }
        } catch {}
      }
    } catch(e) {}

    // Generation
    showBusy();
    let genData;
    try {
      const genRes = await apiFetch('/api/config/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ passphrase }),
      });
      genData = await genRes.json();
    } finally {
      hideBusy();
    }

    if (genData.errors && genData.errors.length > 0) {
      showStatus('Errors: ' + genData.errors.join('; '), false);
    } else {
      const lh = (genData.lighthouses || []).length;
      const hosts = (genData.hosts || []).filter(h => !h.includes(' (physical') && !h.includes(' (no nebula')).length;
      showStatus(`Done: ${lh + hosts} generated ✓`, true);
    }
  } catch (e) {
    showStatus('Error: ' + e.message, false);
  }
}

// ═══════════════════════════════════════════
//  CERTS — removed (use Nebula button)
// ═══════════════════════════════════════════

// ═══════════════════════════════════════════
//  DEPLOY — removed
// ═══════════════════════════════════════════

// ═══════════════════════════════════════════
//  KEYBOARD
// ═══════════════════════════════════════════
document.addEventListener('keydown', e => {
  if (document.querySelector('.modal-overlay.open')) return;
  if ((e.key === 'Delete' || e.key === 'Backspace') && selectedNodeId && !e.target.closest('input,textarea,select')) {
    deleteNode(selectedNodeId);
  }
  if (e.key === 'Escape') {
    closeNodeModal(); clearLinkPreview();
    closeCloudRename();
  }
});

// ═══════════════════════════════════════════
//  INIT
// ═══════════════════════════════════════════
const CANVAS_SIZE = 100000;
const SVG_PADD = 50000;  // SVG covers negative coordinates

function resizeCanvas() {
  canvas.style.width = CANVAS_SIZE + 'px';
  canvas.style.height = CANVAS_SIZE + 'px';
  svgLayer.style.top = -SVG_PADD + 'px';
  svgLayer.style.left = -SVG_PADD + 'px';
  svgLayer.style.width = CANVAS_SIZE + 'px';
  svgLayer.style.height = CANVAS_SIZE + 'px';
  svgLayer.setAttribute('viewBox', `${-SVG_PADD} ${-SVG_PADD} ${CANVAS_SIZE} ${CANVAS_SIZE}`);
}

window.addEventListener('load', () => {
  resizeCanvas();
  loadMap();
  loadCaExpiry();
  loadTokenExpiry();
  loadShutdownAllowed();
  loadFeatureFlags();
});
window.addEventListener('resize', resizeCanvas);

// ─────────────────────────────────────────────
//  SHUTDOWN
// ─────────────────────────────────────────────
async function shutdownApp() {
  if (!await showConfirm('Shutdown', 'Shutdown server?')) return;
  try {
    await apiFetch('/api/shutdown', { method: 'POST' });
    document.body.innerHTML = '<h1 style="color:var(--text);text-align:center;margin-top:40vh">Server stopped</h1>';
  } catch {
    document.body.innerHTML = '<h1 style="color:var(--text);text-align:center;margin-top:40vh">Server stopped</h1>';
  }
}

// ─────────────────────────────────────────────
//  NETWORK SETTINGS
// ─────────────────────────────────────────────
let currentNetSettings = null;

async function openNetSettings() {
  try {
    const res = await apiFetch('/api/config');
    // Свежая установка: сети ещё нет → GET /api/config даёт 404. Чистая база
    // (пустой конфиг), а не тело ошибки — иначе ошибка уезжает в сохранённый конфиг.
    currentNetSettings = res.status === 404 ? {} : await res.json();
    document.getElementById('ns-net-name').value = currentNetSettings['net-name'] || '';
    // Dev readonly — сервер выводит dev из net-name
    // (api/config.py save_config). Поле — только отображение, синхронизируется
    // из Net Name при вводе.
    document.getElementById('ns-dev').value = currentNetSettings['net-name'] || '';
    document.getElementById('ns-net-name').oninput = () => {
      document.getElementById('ns-dev').value = document.getElementById('ns-net-name').value.trim();
    };

    document.getElementById('ns-ca-pem').value = currentNetSettings['ca_pem'] || '';
    document.getElementById('ns-in-pub').value = currentNetSettings['in_pub'] || '';
    // routines: глобальная настройка сети (дефолт 4)
    document.getElementById('ns-routines').value = currentNetSettings['routines'] || 4;
    // handshakes: tuning рукопожатий (дефолты Nebula)
    const _hs = currentNetSettings['handshakes'] || {};
    document.getElementById('ns-hs-try-interval').value = _hs.try_interval || '100ms';
    document.getElementById('ns-hs-retries').value = _hs.retries || 10;
    document.getElementById('ns-hs-trigger-buffer').value = _hs.trigger_buffer || 64;
    document.getElementById('ns-hs-query-buffer').value = _hs.query_buffer || 1024;

    // CA passphrase — не храним в браузере, поле пустое
    // Пользователь вводит при необходимости генерации/сохранения
    document.getElementById('ns-ca-passphrase').value = '';
    // Прозрачность карточек — глобальная настройка (localStorage), дефолт 100
    const _alphaEl = document.getElementById('ns-node-alpha');
    if (_alphaEl) {
      const _savedAlpha = localStorage.getItem('nm-node-alpha');
      _alphaEl.value = _savedAlpha === null ? 100 : _savedAlpha;
    }
    // «Маяк для новых сетей» — поле ТОЛЬКО супер-админа (глобальная настройка,
    // не сетевой конфиг): видимость по роли + заполнение из /api/settings
    const _lhField = document.getElementById('ns-lh-field');
    if (_lhField) _lhField.style.display = SERVER_ROLE === 'super' ? '' : 'none';
    if (SERVER_ROLE === 'super') {
      try {
        const _sRes = await apiFetch('/api/settings');
        if (_sRes.ok) {
          const _sd = await _sRes.json();
          const _sel = document.getElementById('ns-lh-new');
          _sel.innerHTML = '';
          const _auto = document.createElement('option');
          _auto.value = '';
          _auto.textContent = 'Auto (derive from default network)';
          _sel.appendChild(_auto);
          (_sd.lighthouses || []).forEach(lh => {
            const _o = document.createElement('option');
            _o.value = lh.name;
            _o.textContent = lh.name + (lh.public_ip ? ' (' + lh.public_ip + ')' : '');
            _sel.appendChild(_o);
          });
          const _cur = _sd.new_net_lighthouse || '';
          _sel.value = _cur;
          // Сохранённый маяк отсутствует в списке (удалён) — добавить опцию,
          // чтобы значение не потерялось молча
          if (_cur && _sel.value !== _cur) {
            const _o = document.createElement('option');
            _o.value = _cur;
            _o.textContent = _cur;
            _sel.appendChild(_o);
            _sel.value = _cur;
          }
          // Ping interval — глобальная настройка супер-админа (секунды)
          const _pingIntervalEl = document.getElementById('ns-ping-interval');
          if (_pingIntervalEl) {
            _pingIntervalEl.value = _sd.ping_interval || '30';
          }
        }
      } catch (e) { /* 401 обрабатывает apiFetch */ }
    }
    document.getElementById('net-settings-modal').classList.add('open');
  } catch (e) {
    showStatus('Settings load error: ' + e.message, false);
  }
}

function closeNetSettings() {
  document.getElementById('net-settings-modal').classList.remove('open');
  currentNetSettings = null;
}

// ── Прозрачность карточек: глобальная UI-настройка (localStorage nm-node-alpha,
// дефолт 100). Применяется ЖИВО на input — не часть сетевого конфига,
// в saveNetSettings не входит. Значение до применения читается head-скриптом
// index.html (без FOUC до загрузки app.js).
function applyNodeAlpha(raw) {
  const v = parseInt(raw, 10);
  if (isNaN(v)) return;
  const clamped = Math.max(0, Math.min(100, v));
  document.documentElement.style.setProperty('--node-bg-alpha', clamped / 100);
  try {
    localStorage.setItem('nm-node-alpha', String(clamped));
  } catch (e) {
    /* localStorage недоступен — значение живёт до перезагрузки */
  }
}
document.getElementById('ns-node-alpha')?.addEventListener('input', e => applyNodeAlpha(e.target.value));

async function saveNetSettings() {
  if (!currentNetSettings) return;
  currentNetSettings['net-name'] = document.getElementById('ns-net-name').value.trim();
  currentNetSettings['dev'] = document.getElementById('ns-dev').value.trim();

  currentNetSettings['ca_pem'] = document.getElementById('ns-ca-pem').value.trim();
  currentNetSettings['in_pub'] = document.getElementById('ns-in-pub').value.trim();

  // routines: валидация (1-8) + чтение
  const routines = parseInt(document.getElementById('ns-routines').value);
  if (isNaN(routines) || routines < 1 || routines > 8) {
    showStatus('Routines должен быть числом 1-8', false);
    return;
  }
  currentNetSettings['routines'] = routines;

  // handshakes: валидация + чтение
  const hs_try_interval = document.getElementById('ns-hs-try-interval').value.trim();
  if (!/^\d+(ms|s|m)$/.test(hs_try_interval)) {
    showStatus('Handshakes try_interval: формат числа+единицы (ms/s/m), например 100ms', false);
    return;
  }
  const hs_retries = parseInt(document.getElementById('ns-hs-retries').value);
  if (isNaN(hs_retries) || hs_retries < 1 || hs_retries > 100) {
    showStatus('Handshakes retries: число 1-100', false);
    return;
  }
  const hs_trigger_buffer = parseInt(document.getElementById('ns-hs-trigger-buffer').value);
  if (isNaN(hs_trigger_buffer) || hs_trigger_buffer < 1 || hs_trigger_buffer > 65536) {
    showStatus('Handshakes trigger_buffer: число 1-65536', false);
    return;
  }
  const hs_query_buffer = parseInt(document.getElementById('ns-hs-query-buffer').value);
  if (isNaN(hs_query_buffer) || hs_query_buffer < 1 || hs_query_buffer > 65536) {
    showStatus('Handshakes query_buffer: число 1-65536', false);
    return;
  }
  currentNetSettings['handshakes'] = {
    try_interval: hs_try_interval,
    retries: hs_retries,
    trigger_buffer: hs_trigger_buffer,
    query_buffer: hs_query_buffer,
  };

  // «Маяк для новых сетей» и «Интервал пинга» — глобальные настройки супер-админа
  // (НЕ сетевой конфиг): отдельное сохранение через /api/settings. Поля видны только
  // супер-админу. Ошибка сохранения — прерываем (пользователь исправит выбор
  // и нажмёт Save повторно).
  if (SERVER_ROLE === 'super') {
    const _lhSel = document.getElementById('ns-lh-new');
    const _pingIntervalEl = document.getElementById('ns-ping-interval');

    // Валидация ping interval (секунды)
    let pingInterval = '';
    if (_pingIntervalEl) {
      const _pingVal = parseInt(_pingIntervalEl.value);
      if (isNaN(_pingVal) || _pingVal < 5 || _pingVal > 300) {
        showStatus('Ping interval: число 5-300 секунд', false);
        return;
      }
      pingInterval = String(_pingVal);
    }

    if (_lhSel || _pingIntervalEl) {
      try {
        const _settingsBody = {};
        if (_lhSel) _settingsBody.new_net_lighthouse = _lhSel.value;
        if (_pingIntervalEl) _settingsBody.ping_interval = pingInterval;

        const _settingsRes = await apiFetch('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(_settingsBody),
        });
        if (!_settingsRes.ok) {
          const _settingsErr = await _settingsRes.json().catch(() => ({}));
          showStatus('Settings error: ' + (_settingsErr.detail || ('HTTP ' + _settingsRes.status)), false);
          return;
        }
        // Сохранить ping interval в localStorage и применить без перезагрузки
        if (_pingIntervalEl && pingInterval) {
          try {
            localStorage.setItem('nm-ping-interval', pingInterval);
            // Перезапустить таймер пинга с новым интервалом (секунды -> мс)
            if (_pingTimer) clearInterval(_pingTimer);
            _pingTimer = setInterval(refreshPingStatus, parseInt(pingInterval) * 1000);
            refreshPingStatus();
          } catch (e) {
            /* localStorage недоступен — значение применится после перезагрузки */
          }
        }
      } catch (e) {
        showStatus('Failed to save settings: ' + e.message, false);
        return;
      }
    }
  }

  // CA passphrase — сохранить в .env
  const pp = document.getElementById('ns-ca-passphrase').value.trim();
  if (pp) {
    try {
      await apiFetch('/api/env/set', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: 'NEBULA_CA_PASSPHRASE', value: pp }),
      });
    } catch (e) {
      showStatus('Failed to save CA passphrase: ' + e.message, false);
    }
  }

  try {
    const res = await apiFetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(currentNetSettings),
    });
    if (res.ok) {
      showStatus('Settings saved ✓', true);
      closeNetSettings();
      // net-name мог измениться — обновить метки кнопок вкладок сетей
      await loadServerRole();
    } else {
      const err = await res.json();
      showStatus('Error: ' + err.detail, false);
    }
  } catch (e) {
    showStatus('Error: ' + e.message, false);
  }
}

// ═══════════════════════════════════════════
//  CLOUD RENDERING
// ═══════════════════════════════════════════
function renderCloud() {
  // Сначала удаляем старую карточку
  const old = canvas.querySelector('.cloud-node');
  if (old) old.remove();
  if (!cloud.visible) return;

  const el = document.createElement('div');
  el.className = 'cloud-node' + (selectedNodeId === '__cloud__' ? ' selected' : '');
  el.dataset.id = '__cloud__';
  el.style.left = cloud.x + 'px';
  el.style.top = cloud.y + 'px';

  el.innerHTML = `\
    <svg width="160" height="120" viewBox="0 0 160 120" fill="none" xmlns="http://www.w3.org/2000/svg" style="pointer-events: none;">
      <path d="M40 80 Q40 55 65 55 Q70 30 100 30 Q130 30 135 55 Q160 55 160 80 Q160 105 135 105 L40 105 Q15 105 15 80 Q15 55 40 55Z" fill="${cssVar('--surface')}" stroke="${cssVar('--border')}" stroke-width="2"/>
      <text x="80" y="68" text-anchor="middle" fill="${cssVar('--text-dim')}" font-size="14" font-family="-apple-system, BlinkSystemFont, sans-serif" font-weight="600">INTERNET</text>
      <text x="80" y="86" text-anchor="middle" fill="${cssVar('--text')}" font-size="10" font-family="-apple-system, BlinkSystemFont, sans-serif" font-weight="700">${esc(cloud.name)}</text>
    </svg>
    <div class="cloud-actions">
      <button class="edit" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); editCloudName()" data-tooltip="Rename">✏</button>
      <button class="del" onmousedown="event.stopPropagation()" onclick="event.stopPropagation(); deleteCloud()" data-tooltip="Delete cloud">✕</button>
    </div>
    <div class="conn-dot center" data-side="center" data-node="__cloud__" style="position:absolute;left:calc(50% - 6px);top:calc(50% - 6px);"></div>
  `;
  el.style.cursor = 'grab';

  el.addEventListener('mousedown', e => {
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    dragCloud = true;
    const rect = el.getBoundingClientRect();
    cloudDragOffX = e.clientX - rect.left;
    cloudDragOffY = e.clientY - rect.top;
    el.classList.add('dragging');
    selectedNodeId = '__cloud__';
    renderAll();
  });

  canvas.appendChild(el);

  // conn-dot для связи с облаком
  el.querySelectorAll('.conn-dot').forEach(dot => {
    dot.addEventListener('mousedown', e => {
      e.stopPropagation();
      linkMode = true;
      linkSourceNode = '__cloud__';
      linkSourceSide = dot.dataset.side;
      dot.style.background = cssVar('--dot-active');
      dot.style.transform = 'scale(2)';
      showStatus('Drag to target node...', false);
    });
  });
}

async function deleteCloud(e) {
  if (e) { e.stopPropagation(); }
  if (!await showConfirm('Delete cloud', 'Delete Internet cloud and all its connections?')) return;
  cloud.visible = false;
  cloud.x = 0; cloud.y = 0;
  saveMap();
  renderAll();
  showStatus('Cloud deleted', true);
}

function editCloudName() {
  document.getElementById('cloud-rename-input').value = cloud.name || 'Internet';
  document.getElementById('cloud-rename-modal').classList.add('open');
  setTimeout(() => document.getElementById('cloud-rename-input').focus(), FOCUS_DELAY_MS);
}
function closeCloudRename() {
  document.getElementById('cloud-rename-modal').classList.remove('open');
}
function saveCloudRename() {
  const name = document.getElementById('cloud-rename-input').value.trim();
  cloud.name = name || 'Internet';
  closeCloudRename();
  renderAll();
  saveMap();
  showStatus('Cloud name updated', true);
}

document.getElementById('cloud-rename-input')?.addEventListener('keydown', e => {
  if (e.key === 'Enter') { saveCloudRename(); }
});

// Cloud drag events
document.addEventListener('mousemove', e => {
  if (!dragCloud) return;
  e.preventDefault();
  const wp = screenToWorld(e.clientX, e.clientY);
  cloud.x = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.x - cloudDragOffX)));
  cloud.y = Math.max(-SVG_PADD, Math.min(CANVAS_SIZE - SVG_PADD, snap(wp.y - cloudDragOffY)));
  const el = canvas.querySelector('.cloud-node');
  if (el) { el.style.left = cloud.x + 'px'; el.style.top = cloud.y + 'px'; }
  renderAccessLinks(); updateMinimap();
});

document.addEventListener('mouseup', e => {
  if (dragCloud) {
    const el = canvas.querySelector('.cloud-node');
    if (el) el.classList.remove('dragging');
    saveMap(); dragCloud = false;
  }
});


// ═══════════════════════════════════════════
//  CA ROTATION (dual-CA without downtime)
// ═══════════════════════════════════════════
let _caRotateStep = 0; // 0=idle, 1=prepare, 2=trust, 3=certs, 4=finish

function openCaRotateModal() {
  _caRotateStep = 0;
  document.getElementById('ca-rotate-error').textContent = '';
  document.getElementById('ca-rotate-status').textContent = '';
  document.getElementById('ca-rotate-step-btn').textContent = 'Start';
  document.getElementById('ca-rotate-modal').classList.add('open');
  refreshCaRotateStatus();
}

function closeCaRotateModal() {
  document.getElementById('ca-rotate-modal').classList.remove('open');
}

async function refreshCaRotateStatus() {
  const statusEl = document.getElementById('ca-rotate-status');
  try {
    const res = await apiFetch('/api/certs/status');
    if (!res.ok) { statusEl.textContent = 'CA not found'; return; }
    const data = await res.json();
    if (data.ca && data.ca.notAfter) {
      const expiry = new Date(data.ca.notAfter);
      const daysLeft = Math.ceil((expiry - new Date()) / MS_PER_DAY);
      statusEl.textContent = `Current CA expires: ${expiry.toLocaleDateString('ru-RU')} (${daysLeft} days)`;
    } else {
      statusEl.textContent = 'CA not generated';
    }
  } catch (e) {
    statusEl.textContent = 'Error loading CA status';
  }
}

async function caRotateNextStep() {
  const errEl = document.getElementById('ca-rotate-error');
  const btnEl = document.getElementById('ca-rotate-step-btn');
  errEl.textContent = '';
  btnEl.disabled = true;

  try {
    if (_caRotateStep === 0) {
      // Step 1: Generate CA v2
      const ok = await showConfirm('Generate CA v2', 'Generate new CA v2 certificate? Current CA will not be touched.');
      if (!ok) { btnEl.disabled = false; return; }
      const res = await apiFetch('/api/certs/generate-ca-v2', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      _caRotateStep = 1;
      btnEl.textContent = 'Prepare bundle';
      errEl.textContent = '';
      showStatus('CA v2 generated', true);

    } else if (_caRotateStep === 1) {
      // Step 2: Prepare trust bundle + sign host certs v2
      const ok = await showConfirm('Prepare rotation', 'Create trust bundle (old + new CA) and sign host certificates with v2?');
      if (!ok) { btnEl.disabled = false; return; }
      const res = await apiFetch('/api/certs/rotate-prepare', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      _caRotateStep = 2;
      btnEl.textContent = 'Deploy trust';
      showStatus('Trust bundle prepared', true);

    } else if (_caRotateStep === 2) {
      // Step 3: Deploy trust phase
      const ok = await showConfirm('Deploy trust', 'Deploy new CA bundle to all nodes? (reload, no restart)');
      if (!ok) { btnEl.disabled = false; return; }
      const res = await apiFetch('/api/certs/rotate-deploy', {
        method: 'POST',
        body: JSON.stringify({ phase: 'trust' })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      _caRotateStep = 3;
      btnEl.textContent = 'Deploy certs';
      showStatus('Trust phase deployed', true);

    } else if (_caRotateStep === 3) {
      // Step 4: Deploy certs phase
      const ok = await showConfirm('Deploy certs', 'Deploy new host certificates to all nodes? (restart)');
      if (!ok) { btnEl.disabled = false; return; }
      const res = await apiFetch('/api/certs/rotate-deploy', {
        method: 'POST',
        body: JSON.stringify({ phase: 'certs' })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      _caRotateStep = 4;
      btnEl.textContent = 'Finish';
      showStatus('Certs phase deployed', true);

    } else if (_caRotateStep === 4) {
      // Step 5: Finish rotation
      const ok = await showConfirm('Finish rotation', 'Remove old CA from bundle and rotate keys? Old CA will be backed up (.bak files).');
      if (!ok) { btnEl.disabled = false; return; }
      const res = await apiFetch('/api/certs/rotate-finish', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      _caRotateStep = 0;
      btnEl.textContent = 'Start';
      closeCaRotateModal();
      showStatus('CA rotation finished', true);
      loadCaExpiry(); // refresh CA expiry indicator

    }
  } catch (e) {
    errEl.textContent = 'Error: ' + e.message;
  } finally {
    btnEl.disabled = false;
  }
}

// Show/hide Rotate CA button based on role (super only)
function updateCaRotateButtonVisibility() {
  const btn = document.getElementById('btn-rotate-ca');
  if (!btn) return;
  btn.style.display = SERVER_ROLE === 'super' ? '' : 'none';
}
