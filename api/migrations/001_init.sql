-- nebula-manager — схема хранилища v1
-- БД — единственный источник истины; YAML — экспортный артефакт.
-- Все JSON-колонки — TEXT с json-содержимым (json_extract доступен в SQLite >= 3.9).

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS networks (
    name          TEXT PRIMARY KEY,             -- внутреннее имя (default, ...)
    net_name      TEXT NOT NULL,                -- отображаемое имя (net-name)
    dev           TEXT NOT NULL,                -- tun.dev = net-name
    routines      INTEGER NOT NULL DEFAULT 4,
    handshakes    TEXT NOT NULL DEFAULT '{}',   -- JSON
    relay_servers TEXT NOT NULL DEFAULT '[]',   -- JSON
    blocklist     TEXT NOT NULL DEFAULT '[]',   -- JSON
    internet      TEXT,                         -- JSON облака {x,y,name} или NULL
    extra         TEXT NOT NULL DEFAULT '{}',   -- JSON легаси/неизвестных ключей
                                                -- верхнего уровня (ca_pem, in_pub,
                                                -- _links и т.п.) — round-trip без потерь
    updated_at    INTEGER NOT NULL              -- unix timestamp
);

CREATE TABLE IF NOT EXISTS nodes (
    network TEXT NOT NULL REFERENCES networks(name) ON DELETE CASCADE,
    name    TEXT NOT NULL,                      -- ключ в секции lighthouse/hosts
    section TEXT NOT NULL CHECK (section IN ('lighthouse', 'hosts')),
    data    TEXT NOT NULL,                      -- JSON ВСЕХ полей узла
    PRIMARY KEY (network, name)
);

CREATE TABLE IF NOT EXISTS access_links (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    network TEXT NOT NULL REFERENCES networks(name) ON DELETE CASCADE,
    ord     INTEGER NOT NULL,                   -- порядок сохранения списка
    data    TEXT NOT NULL                       -- JSON связи
);

CREATE TABLE IF NOT EXISTS tokens (
    hash       TEXT PRIMARY KEY,                -- sha256-хэш токена (открытый текст не храним)
    network    TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created    INTEGER NOT NULL
);
-- БЕЗ FK на networks: токен выдаётся для сети ДО её создания (штатный поток —
-- супер-админ выпускает токен, админ сети уже создаёт свою сеть по этому токену;
-- issue_token не проверяет существование сети). Каскад при удалении сети —
-- явный purge_network_tokens (repository.delete_network), а не FK CASCADE.

-- Глобальные настройки супер-админа (ключ-значение): «маяк для новых сетей»
-- и т.п. — настройки уровня приложения, не привязанные к одной сети.
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Индексы для горячих сканов (подсети/порты вместо glob+парсинга всех YAML)
CREATE INDEX IF NOT EXISTS idx_nodes_ipv4 ON nodes (json_extract(data, '$.nebula_ip.ipv4'));
CREATE INDEX IF NOT EXISTS idx_nodes_port ON nodes (json_extract(data, '$.port'));
CREATE INDEX IF NOT EXISTS idx_tokens_network ON tokens (network);