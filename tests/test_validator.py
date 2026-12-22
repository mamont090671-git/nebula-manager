"""
Tests for config validator.
Based on tests/test_config.py from nebula-config.
"""

import pytest

from config.validator import ConfigValidator


class TestValidateConfigSafe:
    """Тесты безопасной валидации (не бросает исключение)."""

    def test_valid_config_returns_true(self):
        config = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {
                    "lh-1": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.101/24"},
                        "ip_suffix": 101,
                        "port": "4242",
                        "public_ip": "203.0.113.1",
                        "am_relay": True,
                    }
                },
                "hosts": {
                    "server-1": {
                        "groups": "home,ssh",
                        "nebula_ip": {"ipv4": "192.168.10.100/24"},
                        "ip_suffix": 100,
                        "port": "4242",
                        "public_ip": "203.0.113.2",
                    }
                },
            }
        )
        assert config == (True, "")

    def test_invalid_config_returns_false(self):
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "",
                "hosts": {},
            }
        )
        assert is_valid is False
        # lighthouse_required срабатывает раньше net-name — это ожидаемо
        assert "lighthouse" in error or "net-name" in error

    def test_missing_net_name(self):
        config = ConfigValidator.validate(
            {
                "lighthouse": {
                    "lh-1": {"nebula_ip": {"ipv4": "192.168.10.1/24", "ip_suffix": 1}},
                },
                "hosts": {},
            }
        )
        assert config[0] is False
        assert "net-name" in config[1]

    @pytest.mark.parametrize(
        "bad_name",
        [
            "has space",  # пробел
            "имя-сети",  # кириллица
            "x" * 16,  # >15 символов (IFNAMSIZ)
            "dot.name",  # точка
            "slash/name",  # слэш (путь деплоя /etc/nebula-<net-name>)
        ],
    )
    def test_net_name_format_validated(self, bad_name):
        """net-name проходит NETWORK_NAME_RE {1,15}."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": bad_name,
                "lighthouse": {
                    "lh-1": {"nebula_ip": {"ipv4": "192.168.10.1/24", "ip_suffix": 1}},
                },
                "hosts": {},
            }
        )
        assert is_valid is False
        assert "net-name" in error

    def test_net_name_valid_formats_accepted(self):
        """валидные net-name (латиница/цифры/-/_, 1-15) проходят."""
        for good in ("net-homelab", "a", "ABC-123", "x" * 15):
            is_valid, error = ConfigValidator.validate(
                {
                    "net-name": good,
                    "lighthouse": {
                        "lh-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 1},
                    },
                    "hosts": {},
                }
            )
            assert is_valid is True, f"{good!r}: {error}"

    @pytest.mark.parametrize(
        "evil_id",
        [
            "x');alert(1)//",  # вырыв из onclick-атрибута
            'x"onmouseover="alert(1)',  # атрибутный инъект
            "id with space",  # пробел ломает onclick='...'
            "<img src=x onerror=alert(1)>",  # тег-инъекция в data-node
        ],
    )
    def test_map_id_xss_rejected(self, evil_id):
        """_map_id с кавычками/спецсимволами → невалиен.

        _map_id уходит в onclick-атрибуты app.js сырой интерполяцией ('${n.id}');
        валидатор — единая точка всех путей записи (save_config, /import, /map/import).
        """
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 2}},
                "hosts": {
                    "h-1": {
                        "_map_id": evil_id,
                        "nebula_ip": {"ipv4": "192.168.10.1/24"},
                        "ip_suffix": 1,
                    }
                },
            }
        )
        assert is_valid is False
        assert "_map_id" in error

    def test_map_id_safe_accepted(self):
        """safe _map_id (UUID-подобный, [a-zA-Z0-9_-]) проходит."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 2}},
                "hosts": {
                    "h-1": {
                        "_map_id": "550e8400-e29b-41d4-a716-446655440000",
                        "nebula_ip": {"ipv4": "192.168.10.1/24"},
                        "ip_suffix": 1,
                    }
                },
            }
        )
        assert is_valid is True, error

    def test_duplicate_ip_suffix_rejected(self):
        """дубль ip_suffix внутри сети → невалиен (жёсткий блок).

        Два узла с одинаковым suffix получают одинаковый nebula IP (base+suffix) —
        конфликт маршрутизации overlay. Требование пользователя: suffix уникален.
        """
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 101}},
                "hosts": {
                    "h-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 100},
                    "h-2": {"nebula_ip": {"ipv4": "192.168.10.3/24"}, "ip_suffix": 101},
                },
            }
        )
        assert is_valid is False
        assert "101" in error and "lh-1" in error

    def test_unique_ip_suffixes_accepted(self):
        """разные suffix проходят (страховка от ложного срабатывания)."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {
                    "h-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 2},
                    "h-2": {"nebula_ip": {"ipv4": "192.168.10.3/24"}, "ip_suffix": 3},
                },
            }
        )
        assert is_valid is True, error

    def test_node_requires_ip_by_class(self):
        """узел обязан иметь IP своего класса.

        Маппинг: локальный класс (router/switch/firewall/
        ap/other/printer/storage) → ip_local обязателен; небула-класс (server/pc/
        phone + legacy без _node_type) → nebula_ip обязателен.
        """
        # Локальный класс без Local IP → невалиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {"r-1": {"_node_type": "router", "ip_suffix": None}},
            }
        )
        assert is_valid is False
        assert "Local IP" in error
        # Локальный класс с Local IP → валиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {"r-1": {"_node_type": "router", "ip_local": "192.168.8.1/24"}},
            }
        )
        assert is_valid is True, error
        # Небула-класс (legacy host без _node_type) без nebula_ip → невалиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {"h-1": {}},
            }
        )
        assert is_valid is False
        assert "Nebula IP" in error
        # Небула-класс (pc) без nebula_ip → невалиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {"p-1": {"_node_type": "pc"}},
            }
        )
        assert is_valid is False
        assert "Nebula IP" in error

    def test_duplicate_local_ip_rejected(self):
        """дубль local IP внутри сети → невалиен («НИКАКИХ ДУБЛЕЙ»)."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {
                    "r-1": {"_node_type": "router", "ip_local": "192.168.8.1"},
                    "r-2": {"_node_type": "router", "ip_local": "192.168.8.1/24"},
                },
            }
        )
        assert is_valid is False
        assert "192.168.8.1" in error and "дубли запрещены" in error
        # Разные local IP проходят (страховка от ложного срабатывания)
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}},
                "hosts": {
                    "r-1": {"_node_type": "router", "ip_local": "192.168.8.1"},
                    "r-2": {"_node_type": "router", "ip_local": "192.168.8.2"},
                },
            }
        )
        assert is_valid is True, error

    def test_missing_lighthouse(self):
        """Валидация требует хотя бы один lighthouse."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "hosts": {},
            }
        )
        assert is_valid is False
        assert "lighthouse" in error

    def test_lighthouse_no_ip(self):
        """Lighthouse без nebula_ip отклоняется."""
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {
                    "lh-1": {
                        "groups": "home",
                        "ip_suffix": 101,
                        "port": "4242",
                    }
                },
                "hosts": {},
            }
        )
        assert is_valid is False
        assert "nebula_ip" in error

    def test_node_name_field_must_match_key(self):
        """Поле name узла обязано совпадать с внутренним ключом (если присутствует).

        name — это CN сертификата (generator.py: cert_name = node_data.get("name",
        node_name)). name ≠ ключ → label в map-export ≠ ключ → UI-идентификаторы
        ломаются (deploy-single/export-node шлют label), а import переименовывает
        ключ конфига. Единая точка: ConfigValidator.validate — покрывает все пути
        записи (save_config / import_config / import_map).
        """
        lh = {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}}
        # name ≠ ключ → невалиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": lh,
                "hosts": {"h-1": {"name": "other", "nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 2}},
            }
        )
        assert is_valid is False
        assert "other" in error
        # name == ключ → валиен
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": lh,
                "hosts": {"h-1": {"name": "h-1", "nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 2}},
            }
        )
        assert is_valid is True, error
        # поле name отсутствует → валиен (страховка от ложного срабатывания)
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": lh,
                "hosts": {"h-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 2}},
            }
        )
        assert is_valid is True, error

    def test_inline_certs_bool_validated(self):
        """inline_certs — bool если задан (по образцу admin_access)."""
        lh = {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 1}}
        host_base = {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 2}
        for val in (True, False):
            is_valid, error = ConfigValidator.validate(
                {
                    "net-name": "test",
                    "lighthouse": lh,
                    "hosts": {"h-1": {**host_base, "inline_certs": val}},
                }
            )
            assert is_valid is True, f"{val!r}: {error}"
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": lh,
                "hosts": {"h-1": {**host_base, "inline_certs": "yes"}},
            }
        )
        assert is_valid is False
        assert "inline_certs" in error


class TestRealConfigValidation:
    """Тесты на реальном config-nebula.yaml."""

    def test_example_config_is_valid(self):
        """Валидировать минимальный валидный конфиг (пример удалён)."""
        config = {
            "net-name": "test-network",
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00::1/64"},
                    "ip_suffix": 101,
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "am_lighthouse": True,
                    "am_relay": True,
                }
            },
            "hosts": {
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "ip_suffix": 100,
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                    "ssh_target": "root@203.0.113.2",
                }
            },
            "relay_servers": ["192.168.10.101"],
            "blocklist": [],
        }
        is_valid, error = ConfigValidator.validate(config)
        assert is_valid is True, f"Config should be valid: {error}"

    def test_nat_hosts_need_relay(self):
        """NAT-хосты (port 0) должны иметь relay_servers."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {
                    "lh-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 1},
                },
                "relay_servers": ["192.168.10.101"],
                "hosts": {
                    "nat-client": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.102/24"},
                        "ip_suffix": 102,
                        "port": "0",
                    }
                },
            }
        )
        assert is_valid is True  # relay_servers указан, всё ОК


class TestCheckCertsParsing:
    """Тесты парсинга nebula-cert print вывод."""

    def test_fingerprint_format(self):
        """Проверить формат SHA-256 отпечатка."""
        valid_fp = "sha256:abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"
        assert ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 1}},
                "blocklist": [valid_fp],
            }
        ) == (True, "")

    def test_invalid_fingerprint_format(self):
        """Проверить что невалидный формат отпечатка отклоняется."""
        invalid_fps = [
            "sha256:short",
            "md5:abcdef",
            "abcdef1234567890",
            "sha256:GGGG1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
        ]
        for fp in invalid_fps:
            is_valid, _ = ConfigValidator.validate(
                {
                    "net-name": "test",
                    "blocklist": [fp],
                }
            )
            assert is_valid is False, f"Should reject: {fp}"

    def test_routines_valid(self):
        """routines=4 (валидно по умолчанию)."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "routines": 4,
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is True

    def test_routines_valid_custom(self):
        """routines=6 (валидно)."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "routines": 6,
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is True

    def test_routines_invalid_zero(self):
        """routines=0 -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "routines": 0,
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "routines должен быть целым числом 1-8" in err

    def test_routines_invalid_too_high(self):
        """routines=9 -> ошибка (максимум 8)."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "routines": 9,
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "routines должен быть целым числом 1-8" in err

    def test_routines_invalid_string(self):
        """routines='abc' -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "routines": "abc",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "routines должен быть целым числом 1-8" in err

    def test_handshakes_valid_default(self):
        """handshakes дефолты проходят."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is True

    def test_handshakes_valid_custom(self):
        """handshakes custom проходят."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "handshakes": {"try_interval": "200ms", "retries": 20, "trigger_buffer": 128, "query_buffer": 2048},
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is True

    def test_handshakes_invalid_try_interval(self):
        """handshakes.try_interval='abc' -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "handshakes": {"try_interval": "abc"},
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "handshakes.try_interval" in err

    def test_handshakes_invalid_retries(self):
        """handshakes.retries=0 -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "handshakes": {"retries": 0},
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "handshakes.retries" in err

    def test_handshakes_invalid_trigger_buffer(self):
        """handshakes.trigger_buffer=0 -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "handshakes": {"trigger_buffer": 0},
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
            }
        )
        assert is_valid is False
        assert "handshakes.trigger_buffer" in err

    def test_advertise_addrs_valid(self):
        """advertise_addrs валидный ip:port проходит."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
                "hosts": {
                    "node1": {
                        "advertise_addrs": ["203.0.113.42:5555"],
                        "nebula_ip": {"ipv4": "10.0.0.2"},
                        "ip_suffix": 2,
                    }
                },
            }
        )
        assert is_valid is True

    def test_advertise_addrs_invalid_format(self):
        """advertise_addrs мусор -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
                "hosts": {"node1": {"advertise_addrs": ["мусор"], "nebula_ip": {"ipv4": "10.0.0.2"}, "ip_suffix": 2}},
            }
        )
        assert is_valid is False
        assert "advertise_addrs" in err

    def test_advertise_addrs_invalid_port(self):
        """advertise_addrs порт 99999 -> ошибка."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
                "hosts": {
                    "node1": {
                        "advertise_addrs": ["203.0.113.42:99999"],
                        "nebula_ip": {"ipv4": "10.0.0.2"},
                        "ip_suffix": 2,
                    }
                },
            }
        )
        assert is_valid is False
        assert "порт должен быть 0-65535" in err

    def test_services_ports_out_of_range(self):
        """F4: services ports 70000 (>65535) -> ошибка диапазона (формат бы прошёл)."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
                "hosts": {
                    "node1": {
                        "services": [{"group": "llm", "ports": "70000", "proto": "tcp"}],
                        "nebula_ip": {"ipv4": "10.0.0.2"},
                        "ip_suffix": 2,
                    }
                },
            }
        )
        assert is_valid is False
        assert "0-65535" in err

    def test_access_links_ports_out_of_range(self):
        """F4: access_links ports 70000 (>65535) -> ошибка диапазона."""
        is_valid, err = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {"lh1": {"nebula_ip": {"ipv4": "10.0.0.1"}, "ip_suffix": 1, "groups": "admin"}},
                "hosts": {"node1": {"nebula_ip": {"ipv4": "10.0.0.2"}, "ip_suffix": 2}},
                "access_links": [
                    {"id": "l1", "from": "node1", "to": "node2", "action": "allow", "ports": "70000", "proto": "tcp"}
                ],
            }
        )
        assert is_valid is False
        assert "0-65535" in err


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
