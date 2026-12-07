"""Tests for config.ip_allocator.IPAllocator."""

from config.ip_allocator import IPAllocator


class TestIPAllocatorAllocate:
    """Тесты IPAllocator.allocate()."""

    def test_allocate_ipv4_with_lighthouse(self):
        """IPv4 вычисляется из lighthouse по suffix."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}}}
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        assert result["ipv4"] == "192.168.10.101/24"
        assert result["ipv6"] is None
        assert result["warning"] is None

    def test_allocate_ipv6_with_lighthouse(self):
        """IPv6 вычисляется из lighthouse по suffix."""
        lh = {"lh1": {"nebula_ip": {"ipv6": "fd00:1234:5678:a::100/64"}}}
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        assert result["ipv4"] is None
        assert result["ipv6"] == "fd00:1234:5678:a::101/64"
        assert result["warning"] is None

    def test_allocate_both_ips(self):
        """Оба IPv4 и IPv6 из lighthouse."""
        lh = {
            "lh1": {
                "nebula_ip": {
                    "ipv4": "192.168.10.100/24",
                    "ipv6": "fd00:1234:5678:a::100/64",
                }
            }
        }
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        assert result["ipv4"] == "192.168.10.101/24"
        assert result["ipv6"] == "fd00:1234:5678:a::101/64"
        assert result["warning"] is None

    def test_allocate_ipv6_sparse_compressed(self):
        """Edge-кейс: /64 с разреженной свёрнутой формой (fd00::) — валидный адрес."""
        lh = {"lh1": {"nebula_ip": {"ipv6": "fd00::100/64"}}}
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        # Раньше давало невалидный fd00::::101
        assert result["ipv6"] is not None
        addr = result["ipv6"].split("/")[0]
        import ipaddress

        ipaddress.IPv6Address(addr)  # не бросает — адрес валиден
        assert result["warning"] is None

    def test_allocate_no_lighthouse(self):
        """Нет lighthouse — warning, IP не вычисляется."""
        result = IPAllocator.allocate({"ip_suffix": 101}, {}, {})
        assert result["ipv4"] is None
        assert result["ipv6"] is None
        assert "Нет lighthouse" in result["warning"]

    def test_allocate_fallback_relay(self):
        """Fallback на relay-хост при отсутствии lighthouse."""
        hosts = {
            "relay1": {
                "nebula_ip": {"ipv4": "10.0.0.1/24"},
                "am_relay": True,
            }
        }
        result = IPAllocator.allocate({"ip_suffix": 50}, {}, hosts)
        assert result["ipv4"] == "10.0.0.50/24"
        assert result["warning"] is None

    def test_allocate_suffix_collision(self):
        """Коллизия suffix — warning с предложением."""
        lh = {
            "lh1": {
                "nebula_ip": {"ipv4": "192.168.10.100/24"},
                "ip_suffix": 101,
            }
        }
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        assert result["ipv4"] is None
        assert "101" in result["warning"]
        assert "Предложение" in result["warning"]
        assert "102" in result["warning"]

    def test_allocate_suffix_out_of_range(self):
        """Suffix вне диапазона 1-254 — warning."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}}}
        result = IPAllocator.allocate({"ip_suffix": 255}, lh, {})
        assert result["ipv4"] is None
        assert "вне диапазона" in result["warning"]

        result = IPAllocator.allocate({"ip_suffix": 0}, lh, {})
        assert result["ipv4"] is None
        assert "вне диапазона" in result["warning"]

    def test_allocate_existing_nebula_ip(self):
        """Если nebula_ip уже есть — allocate() возвращает расчёт, но не перезаписывает."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}}}
        node = {"ip_suffix": 101, "nebula_ip": {"ipv4": "10.0.0.5/24"}}
        result = IPAllocator.allocate(node, lh, {})
        # allocate() всегда возвращает расчёт по suffix
        assert result["ipv4"] == "192.168.10.101/24"
        assert result["warning"] is None

    def test_allocate_cidr_no_prefix(self):
        """IPv4 CIDR без / — добавляется /24, но 3-октетный адрес невалиден."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10"}}}
        result = IPAllocator.allocate({"ip_suffix": 101}, lh, {})
        # 3 октета невалидный для IPv4Network — ipv4=None, warning
        assert result["ipv4"] is None
        assert "Неверный IPv4" in result["warning"]

    def test_allocate_exclude_node(self):
        """exclude_node: при редактировании узла свой suffix не конфликтует."""
        lh = {
            "lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "ip_suffix": 101},
            "lh2": {"nebula_ip": {"ipv4": "192.168.10.101/24"}, "ip_suffix": 102},
        }
        # Редактируем lh2 — suffix 102 не должен конфликтовать с lh1 (101)
        result = IPAllocator.allocate({"ip_suffix": 102}, lh, {}, exclude_node="lh2")
        assert result["ipv4"] == "192.168.10.102/24"
        assert result["warning"] is None

    def test_allocate_no_suffix(self):
        """Нет suffix — IP из данных, warning если nebula_ip есть."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}}}
        result = IPAllocator.allocate({"nebula_ip": {"ipv4": "10.0.0.5/24"}}, lh, {})
        assert result["ipv4"] is None
        assert result["ipv6"] is None
        assert "имеет IP, но без ip_suffix" in result["warning"]

    def test_allocate_empty_node(self):
        """Пустой node_data — None/None/no warning."""
        lh = {"lh1": {"nebula_ip": {"ipv4": "192.168.10.100/24"}}}
        result = IPAllocator.allocate({}, lh, {})
        assert result["ipv4"] is None
        assert result["ipv6"] is None
        assert result["warning"] is None
