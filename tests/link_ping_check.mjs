// Тест-якорь: серые связи недоступных узлов (isNodeDown / linkIsDown).
// Извлекает чистые функции из public/app.js посимвольным матчингом скобок и
// проверяет на моках:
//   1) узел недоступен, когда ни один nebula-адрес не 'up' (локальный/публичный
//      не учитываются — считается только VPN-связность);
//   2) связь красится серым, когда недоступен ЛЮБОЙ из её концов.
// Запуск: node tests/link_ping_check.mjs  (exit 0 = всё зелёно).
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

// isNodeDown/linkIsDown ссылаются на pingResults (свободная переменная);
// linkIsDown вызывает isNodeDown — обе функции в одном теле new Function,
// pingResults — параметр.
function makeEnv(pingResults) {
  const body = [
    extractFn('isNodeDown'),
    extractFn('linkIsDown'),
    'return { isNodeDown, linkIsDown };',
  ].join('\n');
  return new Function('pingResults', body)(pingResults);
}

// ── 1. isNodeDown: пинг считается только по nebula-адресам ──────────────────
let env = makeEnv({ '10.0.0.1': 'down', 'fd00::1': 'down' });
assert(env.isNodeDown({ ip_nebula: '10.0.0.1', ipv6_nebula: 'fd00::1' }) === true,
  'isNodeDown: все nebula-адреса down → true');

env = makeEnv({ '10.0.0.1': 'down', 'fd00::1': 'up' });
assert(env.isNodeDown({ ip_nebula: '10.0.0.1', ipv6_nebula: 'fd00::1' }) === false,
  'isNodeDown: один nebula-адрес up → false');

env = makeEnv({ '192.168.1.1': 'up' });
assert(env.isNodeDown({ ip_local: '192.168.1.1' }) === false,
  'isNodeDown: нет nebula-адресов → false (данных пинга нет)');

env = makeEnv({ '10.0.0.1': 'down', '192.168.1.1': 'up', '8.8.8.8': 'up' });
assert(env.isNodeDown({ ip_nebula: '10.0.0.1', ip_local: '192.168.1.1', ip_public: '8.8.8.8' }) === true,
  'isNodeDown: nebula down, локальный/публичный up → true (они не в счёт)');

env = makeEnv({ '10.0.0.1': 'up' });
assert(env.isNodeDown({ ip_nebula: '10.0.0.1/24' }) === false,
  'isNodeDown: CIDR срезан → адрес считается up');

env = makeEnv({});
assert(env.isNodeDown(null) === false, 'isNodeDown: null → false');

// ── 2. linkIsDown: серый при ЛЮБОМ недоступном конце ────────────────────────
env = makeEnv({ '10.0.0.1': 'down', '10.0.0.2': 'up' });
const srcDown = { ip_nebula: '10.0.0.1' };
const tgtUp = { ip_nebula: '10.0.0.2' };
assert(env.linkIsDown(srcDown, tgtUp) === true, 'linkIsDown: источник down → true');
assert(env.linkIsDown(tgtUp, srcDown) === true, 'linkIsDown: цель down → true');
assert(env.linkIsDown(tgtUp, { ip_nebula: '10.0.0.2' }) === false, 'linkIsDown: оба up → false');
assert(env.linkIsDown(null, srcDown) === true, 'linkIsDown: облако (null) + узел down → true');

console.log('link ping: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);