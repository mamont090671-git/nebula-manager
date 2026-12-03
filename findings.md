# Findings & Decisions

## Requirements
Исправить баги nebula-manager, выявленные при аудите кода (2026-12-03).

## Research Findings

### Баг 1: KeyError use_relays — УЖЕ ИСПРАВЛЕН
Файл: config/generator.py:164
Статус: защита на месте. Баг неактуален.

### Баг 2: phone не в deployable
Файл: api/config.py:234
Текущий код: if node_type in ("printer", "storage"):
Статус: нужен fix.

### Баг 3: Мёртвый dataclass-код
Файл: config/validator.py
Статус: НЕЛЬЗЯ удалить без обновления тестов.

### Баг 4: Валидация import_map — критический пробел
Файл: api/map.py:126, config/validator.py:167-186
Статус: нужен fix.

### Баг 5: Transliterated warning
Файл: api/config.py:93
Статус: нужен fix.

### Баг 6: ssh_target split
Файл: api/config.py:279
Статус: нужен fix.

### Фаза 7: Исправление UI формы создания/редактирования узла
Файл: public/index.html:669-731, public/app.js:1070-1356

Текущая проблема: форма содержит 19 полей, занимает весь экран, большинство полей не нужно.

Текущие поля формы (index.html:670-731):
1. Name (nm-label) — input, активный
2. Type (nm-type) — select, активный
3. Nebula IP (nm-ip-nebula) — input, активный (НЕ НАДО, авто)
4. IPv6 Nebula (nm-ipv6-nebula) — input, активный (НЕ НАДО, авто)
5. Nebula Port (nm-port-nebula) — input, активный (только для lighthouse)
6. IP Suffix (nm-ip-suffix) — input, активный (только для первого lighthouse)
7. Base IPv4 (nm-base-ipv4) — input, активный (только для первого lighthouse)
8. Base IPv6 (nm-base-ipv6) — input, активный (только для первого lighthouse)
9. IPv4 (nm-auto-ipv4) — input readonly (НЕ НУЖНО)
10. IPv6 (nm-auto-ipv6) — input readonly (НЕ НУЖНО)
11. Сеть (nm-network-info) — input readonly (НЕ НУЖНО)
12. Groups (nm-groups) — input, активный
13. Public IP (nm-ip-public) — input, активный
14. Local IP (nm-ip-local) — input, активный
15. Lighthouse (nm-is-lh) — checkbox
16. Relay (nm-is-relay) — checkbox
17. Use relays (nm-use-relays) — checkbox
18. SSH target (nm-ssh-target) — input, активный
19. Description (nm-desc) — textarea, активный

Требуемые изменения:

### 7.1: Удалить ненужные поля (9, 10, 11)
Файл: public/index.html:700-703
Удалить row с полями:
- IPv4 (nm-auto-ipv4)
- IPv6 (nm-auto-ipv6)
- Сеть (nm-network-info)

### 7.2: Сделать поля Nebula IP и IPv6 Nebula readonly
Файл: public/index.html:690-691
Заменить:
  <input id="nm-ip-nebula" placeholder="10.128.x.x" />
На:
  <input id="nm-ip-nebula" readonly style="color:var(--text-muted);background:var(--bg)" placeholder="Авто" />
  <input id="nm-ipv6-nebula" readonly style="color:var(--text-muted);background:var(--bg)" placeholder="Авто" />

### 7.3: Nebula Port — активен только для lighthouse
Файл: public/index.html:692
Добавить onchange: onPortToggle()
В app.js добавить:
  function onPortToggle() {
    const isLighthouse = document.getElementById('nm-is-lh').checked;
    const portField = document.getElementById('nm-port-nebula');
    if (isLighthouse) {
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
В openAddNode() вызвать onPortToggle() после установки default.
В openEditNode() вызвать onPortToggle() после установки is_lh.

### 7.4: IP Suffix, Base IPv4, Base IPv6 — активны только для первого lighthouse
Файл: public/index.html:694-698
В openAddNode() и openEditNode() добавить проверку:
  const lighthouseCount = Object.keys(config.lighthouse || {}).length;
  const isLighthouse = document.getElementById('nm-is-lh').checked;
  const baseFields = ['nm-ip-suffix', 'nm-base-ipv4', 'nm-base-ipv6'];
  if (isLighthouse) {
    if (lighthouseCount === 0) {
      baseFields.forEach(id => {
        document.getElementById(id).disabled = false;
        document.getElementById(id).style.pointerEvents = 'auto';
        document.getElementById(id).style.opacity = '1';
      });
    } else {
      baseFields.forEach(id => {
        document.getElementById(id).disabled = true;
        document.getElementById(id).style.pointerEvents = 'none';
        document.getElementById(id).style.opacity = '0.4';
      });
    }
  } else {
    baseFields.forEach(id => {
      document.getElementById(id).disabled = true;
      document.getElementById(id).style.pointerEvents = 'none';
      document.getElementById(id).style.opacity = '0.4';
    });
  }

### 7.5: Подписаться на checkbox Lighthouse на изменение видимости
Файл: public/index.html:711
В onTypeChange() добавить вызов:
  onPortToggle();
  if (isLighthouse) checkFirstLighthouse();
  else disableBaseFields();

### 7.6: Обновить saveNodeModal() — убрать поля 9, 10, 11 из отправки
Файл: public/app.js:1363+
Убрать из saveNodeModal() сбор данных для nm-auto-ipv4, nm-auto-ipv6, nm-network-info.

### 7.7: Обновить openAddNode() — очистить поля 9, 10, 11
Файл: public/app.js:1070+
Убрать очистку nm-auto-ipv4, nm-auto-ipv6, nm-network-info (строки 1080-1082).

### 7.8: Обновить openEditNode() — очистить поля 9, 10, 11
Файл: public/app.js:1267+
Убрать очистку nm-auto-ipv4, nm-auto-ipv6, nm-network-info (строки 1284-1289).

### 7.9: Обновить loadBaseFromLighthouse() — убрать авто-расчёт auto-полей
Файл: public/app.js:1104+
Убрать из loadBaseFromLighthouse() код авто-расчёта IPv4/IPv6/Сети (строки 1167-1223).

### Результат
Форма уменьшится с ~20 строк до ~10 строк.
Поля будут: Name, Type, Nebula IP (readonly), IPv6 Nebula (readonly), Nebula Port (conditional), IP Suffix (conditional), Base IPv4 (conditional), Base IPv6 (conditional), Groups, Public IP, Local IP, Lighthouse, Relay, Use relays, SSH target, Description.

## Technical Decisions

| Решение | Обоснование |
|---------|-------------|
| Удалить баг 1 из плана | Уже исправлен |
| Удалить dataclass только с обновлением тестов | Все 4 класса используются в тестах |
| Добавить проверку lighthouse в валидатор | Защита от импорта YAML без lighthouse |
| Исправить UI форму | Уменьшить форму, убрать ненужные поля, сделать conditional-поля |

## Issues Encountered

| Issue | Resolution |
|-------|------------|
| Баг 1 уже исправлен | Убран из плана |
| Dataclass классы используются в тестах | Требуется отдельная фаза |
| Валидатор не проверяет наличие lighthouse | Критический пробел — нужно добавить |
| Форма слишком большая, много ненужных полей | Фаза 7 — детальное исправление |

## Resources

- config/generator.py:164 — KeyError (исправлен)
- api/config.py:234 — deployable
- config/validator.py:39-160 — dead code + тесты
- api/map.py:126 — импорт без валидации lighthouse
- api/config.py:197-207 — subnet
- api/config.py:93 — warning
- api/config.py:279 — ssh_target split
- config/ip_allocator.py — нужен тест
- tests/test_validator.py:8 — импорты dataclass
- public/index.html:669-731 — форма узла
- public/app.js:1070-1356 — логика формы
