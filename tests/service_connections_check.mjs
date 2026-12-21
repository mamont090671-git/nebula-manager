// Тест-якорь: сервисные связи на карте (членство в сервис-группе).
// Извлекает чистые функции из public/app.js посимвольным матчингом скобок и
// проверяет на моках поведение «связь = членство в группе»:
//   1) связь появляется сама при совпадении группы источника с сервис-группой цели;
//   2) удаление связи (✕) вырезает группу у узла целиком.
// Запуск: node tests/service_connections_check.mjs  (exit 0 = всё зелёно).
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

const __dirname = dirname(fileURLToPath(import.meta.url));
const appJs = readFileSync(join(__dirname, '..', 'public', 'app.js'), 'utf8');

// Извлечь текст функции по имени: от «function имя(» до парной «}» (счётчик
// глубины). Тело этих функций не содержит фигурных скобок в строках — точный
// посимвольный счётчик достаточен.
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
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ── 1. serviceGroupOverlap (чистая) ─────────────────────────────────────────
const overlap = new Function(extractFn('serviceGroupOverlap') + '\nreturn serviceGroupOverlap;')();
assert(eq(overlap(['llm', 'user'], [{ group: 'llm', ports: '8585', proto: 'tcp' }]), ['llm']),
  'overlap: находит совпадающую сервис-группу');
assert(eq(overlap(['admin'], [{ group: 'llm' }]), []),
  'overlap: нет совпадения — пустой список');
assert(eq(overlap([], [{ group: 'llm' }]), []), 'overlap: пустые группы источника');
assert(eq(overlap(['llm'], []), []), 'overlap: пустые сервисы цели');
assert(eq(overlap(['llm', 'files'], [{ group: 'llm' }, { group: 'files' }]), ['llm', 'files']),
  'overlap: несколько совпавших групп');
assert(eq(overlap(null, null), []), 'overlap: null-безопасность');
assert(eq(overlap([' llm '], [{ group: 'llm' }]), ['llm']), 'overlap: trim пробелов');

// ── 2. computeServiceConnections (моки nodes) ───────────────────────────────
const mockNodes = [
  { id: '1', label: 'user-1', groups: ['user', 'llm'], services: [] },
  { id: '2', label: 'FEVM', groups: ['llm'], services: [{ group: 'llm', ports: '8585', proto: 'tcp' }] },
  { id: '3', label: 'GPD-WIN-5', groups: ['admin'], services: [] },
];
const compute = new Function('nodes',
  extractFn('serviceGroupOverlap') + '\n' + extractFn('computeServiceConnections') + '\nreturn computeServiceConnections;')(mockNodes);
const conns = compute();
assert(conns.length === 1, 'compute: ровно одна сервисная связь, получено ' + conns.length);
assert(conns[0] && conns[0].from === 'user-1' && conns[0].to === 'FEVM',
  'compute: направление user-1 → FEVM (группа компа = сервис-группа сервера)');
assert(conns[0] && eq(conns[0].groups, ['llm']), 'compute: связь несёт группу llm');
// Обратное направление и админ-узел связи не дают: у user-1 нет сервисов, у
// GPD-WIN-5 группа admin не совпадает с сервис-группой llm.
assert(!conns.some(c => c.from === 'FEVM' && c.to === 'user-1'), 'compute: нет обратной связи FEVM → user-1');
assert(!conns.some(c => c.from === 'GPD-WIN-5'), 'compute: админ-узел без сервисов связи не даёт');

// ── 3. revokeServiceAccess (моки nodes + saveMap/renderAll/showStatus) ──────
const revokeNodes = [
  { id: '1', label: 'user-1', groups: ['user', 'llm', 'files'], services: [] },
  { id: '2', label: 'FEVM', groups: ['llm'], services: [{ group: 'llm', ports: '8585' }] },
];
const revokeBody = [
  'let _saved = false;',
  'function saveMap(){ _saved = true; }',
  'function renderAll(){}',
  'function showStatus(){}',
  extractFn('serviceGroupOverlap'),
  extractFn('revokeServiceAccess'),
  'return { revoke: revokeServiceAccess, wasSaved: () => _saved };',
].join('\n');
const env = new Function('nodes', revokeBody)(revokeNodes);
env.revoke('user-1', 'FEVM');
assert(eq(revokeNodes[0].groups, ['user', 'files']),
  'revoke: вырезает только сервис-группу llm, сохраняет user/files, получено ' + JSON.stringify(revokeNodes[0].groups));
assert(env.wasSaved() === true, 'revoke: вызывает saveMap (сохранение через /api/map/import)');
// Идемпотентность: группа уже убрана — повторный отзыв ничего не меняет.
const before = JSON.stringify(revokeNodes[0].groups);
env.revoke('user-1', 'FEVM');
assert(JSON.stringify(revokeNodes[0].groups) === before, 'revoke: повторный отзыв не меняет группы');
// Целевой узел (сервер) не трогается.
assert(eq(revokeNodes[1].groups, ['llm']), 'revoke: группы сервера не изменяются');

console.log('service connections: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);