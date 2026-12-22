// Тест-якорь: маяк СЕТИ АДМИНА в UI — админ получает ТОЛЬКО ПИНГ.
// Извлекает чистые функции из public/app.js посимвольным матчингом скобок и
// проверяет на моках (зеркало admin_net_lh в config/generator.py):
//   1) сеть админа (ACTIVE_NETWORK != 'default'): админ → маяк = pingOnly (icmp),
//      а не полный доступ; не-админу к маяку доступа нет;
//   2) сеть супер-админа (default): админ → маяк = any (как прежде);
//   3) syncAdminLinks не создаёт админ-связь allow к маяку сети админа
//      (в default — создаёт, как прежде);
//   4) сохранённая allow-связь к маяку сети админа НЕ переопределяет pingOnly.
// Запуск: node tests/admin_net_lighthouse_check.mjs  (exit 0 = всё зелёно).
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

const __dirname = dirname(fileURLToPath(import.meta.url));
const appJs = readFileSync(join(__dirname, '..', 'public', 'app.js'), 'utf8');

// Извлечь текст функции по имени: от «function имя(» до парной «}» (счётчик
// глубины). Тело не содержит фигурных скобок в строках — посимвольного счётчика
// достаточно.
function extractFn(name) {
  const marker = 'function ' + name + '(';
  const start = appJs.indexOf(marker);
  if (start === -1) throw new Error('function ' + name + ' not found in app.js');
  let depth = 0;
  let i = appJs.indexOf('{', start);
  if (i === -1) throw new Error('no body for function ' + name);
  for (; i < appJs.length; i++) {
    if (appJs[i] === '{') depth++;
    else if (appJs[i] === '}') { depth--; if (depth === 0) break; }
  }
  return appJs.slice(start, i + 1);
}

let passed = 0;
let failed = 0;
function assert(cond, msg) {
  if (cond) passed++;
  else { failed++; console.error('FAIL: ' + msg); }
}

// Свободные переменные функций (nodes, accessLinks, ACTIVE_NETWORK, crypto) —
// параметры new Function; все четыре функции в одном теле (взаимные вызовы).
const cryptoMock = globalThis.crypto || { randomUUID: () => 'test-' + Math.random().toString(36).slice(2) };
function makeEnv(nodes, accessLinks, ACTIVE_NETWORK, SERVER_ROLE) {
  if (SERVER_ROLE === undefined) SERVER_ROLE = 'super';
  const body = [
    extractFn('isAdminNetworkView'),
    extractFn('groupReachable'),
    extractFn('effectiveAccess'),
    extractFn('isAdminNetLighthouse'),
    extractFn('hasRealAccess'),
    extractFn('pushAdminLink'),
    extractFn('syncAdminLinks'),
    'return { groupReachable, effectiveAccess, isAdminNetworkView, isAdminNetLighthouse, hasRealAccess, syncAdminLinks };',
  ].join('\n');
  return new Function('nodes', 'accessLinks', 'ACTIVE_NETWORK', 'SERVER_ROLE', 'crypto', body)(
    nodes, accessLinks, ACTIVE_NETWORK, SERVER_ROLE, cryptoMock
  );
}

const LH = { id: 'lh', label: 'lh-1', is_lh: true, groups: [] };
const ADMIN = { id: 'adm', label: 'pc-admin', is_lh: false, groups: ['admin'], admin_access: false };
const HOST = { id: 'h', label: 'pc-1', is_lh: false, groups: ['user'], admin_access: true };

// ── 1. Сеть админа: маяк — только пинг для админа ──────────────────────────
{
  const nodes = [LH, ADMIN, HOST];
  const env = makeEnv(nodes, [], 'test-1');
  const r = env.groupReachable('pc-admin', 'lh-1');
  assert(r && r.pingOnly === true && r.proto === 'icmp',
    'сеть админа: админ → маяк = pingOnly icmp');
  const eff = env.effectiveAccess('pc-admin', 'lh-1');
  assert(eff.allowed === true && eff.pingOnly === true,
    'effectiveAccess админ→маяк сети админа: allowed + pingOnly');
  const r2 = env.groupReachable('pc-1', 'lh-1');
  assert(r2 === null, 'сеть админа: не-админ → маяк = null (доступа нет)');
}

// ── 2. Сеть супер-админа (default): админ → маяк = any (как прежде) ─────────
{
  const nodes = [LH, ADMIN];
  const env = makeEnv(nodes, [], 'default');
  const r = env.groupReachable('pc-admin', 'lh-1');
  assert(r && r.ports === 'any' && r.proto === 'any' && !r.pingOnly,
    'default: админ → маяк = any (не pingOnly)');
}

// ── 3. syncAdminLinks: нет админ-связи к маяку сети админа ──────────────────
{
  const nodes = [LH, ADMIN, HOST];
  const accessLinks = [];
  const env = makeEnv(nodes, accessLinks, 'test-1');
  env.syncAdminLinks(ADMIN); // pc-admin — админ: видит обычные узлы, но не маяк сети админа
  assert(!accessLinks.some(l => l.from === 'pc-admin' && l.to === 'lh-1'),
    'syncAdminLinks сеть админа: связь pc-admin → маяк НЕ создана');
  assert(accessLinks.some(l => l.from === 'pc-admin' && l.to === 'pc-1'),
    'syncAdminLinks сеть админа: связь pc-admin → pc-1 создана (обычный узел)');
}

// ── 4. syncAdminLinks default: админ-связь к маяку создаётся (как прежде) ────
{
  const nodes = [LH, ADMIN];
  const accessLinks = [];
  const env = makeEnv(nodes, accessLinks, 'default');
  env.syncAdminLinks(ADMIN);
  assert(accessLinks.some(l => l.from === 'pc-admin' && l.to === 'lh-1'),
    'syncAdminLinks default: связь pc-admin → маяк создана');
}

// ── 5. Сохранённая allow-связь НЕ переопределяет pingOnly (reach проверяется
//      в effectiveAccess первым) — попап верен, даже если связь осталась в БД ─
{
  const nodes = [LH, ADMIN];
  const links = [{ id: 'x', from: 'pc-admin', to: 'lh-1', action: 'allow', ports: 'any', proto: 'any' }];
  const env = makeEnv(nodes, links, 'test-1');
  const eff = env.effectiveAccess('pc-admin', 'lh-1');
  assert(eff.pingOnly === true,
    'allow-связь к маяку сети админа не переопределяет pingOnly');
}

// ── 6. isAdminNetLighthouse: маяк сети админа ──────────────────────────────────────
{
  const env = makeEnv([LH, ADMIN], [], 'test-1');
  assert(env.isAdminNetLighthouse(LH) === true, 'isAdminNetLighthouse: маяк сети админа → true');
  assert(env.isAdminNetLighthouse(ADMIN) === false, 'isAdminNetLighthouse: хост → false');
  const envDef = makeEnv([LH, ADMIN], [], 'default');
  assert(envDef.isAdminNetLighthouse(LH) === false, 'isAdminNetLighthouse: маяк сети default → false');
}

// ── 7. hasRealAccess: ping-only — не настоящий доступ ───────────────────────────────
{
  const env = makeEnv([LH, ADMIN, HOST], [], 'test-1');
  assert(env.hasRealAccess('pc-admin', 'lh-1') === false, 'hasRealAccess: админ → маяк сети админа (pingOnly) → false');
  assert(env.hasRealAccess('pc-admin', 'pc-1') === true, 'hasRealAccess: админ → хост (admin_access) → true');
  const envDef = makeEnv([LH, ADMIN], [], 'default');
  assert(envDef.hasRealAccess('pc-admin', 'lh-1') === true, 'hasRealAccess: админ → маяк сети default (any) → true');
}

// ── 8. Админ сети (SERVER_ROLE='network'): ACTIVE_NETWORK остаётся 'default'
//      (вкладки сетей только у супер-админа), но маяк — сети админа, поэтому
//      админ получает pingOnly. Баг: был полный доступ (any). ────────────────────────
{
  const env = makeEnv([LH, ADMIN], [], 'default', 'network');
  assert(env.isAdminNetworkView() === true, 'isAdminNetworkView: админ сети → true (даже при ACTIVE_NETWORK=default)');
  const r = env.groupReachable('pc-admin', 'lh-1');
  assert(r && r.pingOnly === true && r.proto === 'icmp',
    'админ сети: админ → маяк = pingOnly (не полный доступ)');
  const eff = env.effectiveAccess('pc-admin', 'lh-1');
  assert(eff.allowed === true && eff.pingOnly === true,
    'админ сети: effectiveAccess админ→маяк = pingOnly');
  // Регрессия: супер-админ в default — маяк его собственный, админ → any.
  const envSuper = makeEnv([LH, ADMIN], [], 'default', 'super');
  const r2 = envSuper.groupReachable('pc-admin', 'lh-1');
  assert(r2 && r2.ports === 'any' && !r2.pingOnly,
    'супер-админ в default: админ → маяк = any (регрессия)');
}

// ── 9. user-узел → маяк СЕТИ АДМИНА: настоящего доступа нет (зеркало
//      генератора admin_net_lh: только icmp-правило, без per-node host-правил). ────────
{
  const nodes = [LH, ADMIN, HOST]; // HOST = pc-1, groups ['user'] — без admin
  const links = [{ id: 'x', from: 'pc-1', to: 'lh-1', action: 'allow', ports: 'any', proto: 'any' }];
  const env = makeEnv(nodes, links, 'test-1');
  // effectiveAccess: allow-связь на маяк сети админа НЕ даёт доступ — pingOnly
  const eff = env.effectiveAccess('pc-1', 'lh-1');
  assert(eff.pingOnly === true, 'user → маяк сети админа: pingOnly (не полный доступ)');
  // hasRealAccess: false — настоящего доступа нет (чёрный ящик)
  assert(env.hasRealAccess('pc-1', 'lh-1') === false, 'user → маяк сети админа: hasRealAccess false');
  // Регрессия: сеть default — связь user-узла материализуется (настоящий доступ есть)
  const envDef = makeEnv([LH, HOST], links, 'default');
  assert(envDef.hasRealAccess('pc-1', 'lh-1') === true, 'default: user → маяк = настоящий доступ (регрессия)');
}

console.log('admin net lighthouse UI: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);