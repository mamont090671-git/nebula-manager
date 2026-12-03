"""
Config validator for nebula-manager.
Wraps validators.py logic from nebula-config.
"""

import ipaddress
import re
from dataclasses import dataclass, field

from api.shared import CONFIG_PATH


def _validate_fingerprint(fp: str) -> bool:
    """Проверяет формат отпечатка SHA-256: sha256:<64 hex chars>"""
    pattern = r"^sha256:[0-9a-fA-F]{64}$"
    return bool(re.match(pattern, fp))


@dataclass
class NebulaIP:
    ipv4: str | None = None
    ipv6: str | None = None

    def __post_init__(self):
        if self.ipv4:
            try:
                IPv4Network = ipaddress.IPv4Network
                IPv4Network(self.ipv4, strict=False)
            except ValueError:
                raise ValueError(f"Невалидный IPv4 CIDR: {self.ipv4}")
        if self.ipv6:
            try:
                IPv6Network = ipaddress.IPv6Network
                IPv6Network(self.ipv6, strict=False)
            except ValueError:
                raise ValueError(f"Невалидный IPv6 CIDR: {self.ipv6}")


@dataclass
class HostConfig:
    groups: str
    nebula_ip: NebulaIP
    ip_suffix: int
    port: str = "4242"
    public_ip: str | None = None
    name: str | None = None

    def __post_init__(self):
        try:
            p = int(self.port)
        except ValueError:
            raise ValueError(f"Порт должен быть числом: {self.port}")
        if p < 0 or p > 65535:
            raise ValueError(f"Порт должен быть 0-65535, получено: {p}")
        if self.public_ip:
            try:
                ipaddress.ip_address(self.public_ip)
            except ValueError:
                raise ValueError(f"Невалидный публичный IP: {self.public_ip}")
        if not (1 <= self.ip_suffix <= 254):
            raise ValueError(f"ip_suffix должен быть 1-254, получено: {self.ip_suffix}")


@dataclass
class LighthouseConfig:
    groups: str
    nebula_ip: NebulaIP
    ip_suffix: int
    port: str
    public_ip: str | None = None
    am_relay: bool = False

    def __post_init__(self):
        try:
            p = int(self.port)
        except ValueError:
            raise ValueError(f"Порт должен быть числом: {self.port}")
        if p < 0 or p > 65535:
            raise ValueError(f"Порт должен быть 0-65535, получено: {p}")
        if self.public_ip:
            try:
                ipaddress.ip_address(self.public_ip)
            except ValueError:
                raise ValueError(f"Невалидный публичный IP: {self.public_ip}")
        if self.am_relay and not self.public_ip:
            raise ValueError("am_relay: true требует public_ip")
        if not (1 <= self.ip_suffix <= 254):
            raise ValueError(f"ip_suffix должен быть 1-254, получено: {self.ip_suffix}")


@dataclass
class NebulaConfig:
    net_name: str
    relay_servers: list = field(default_factory=list)
    ca_pem: str = ""
    in_pub: str | dict | None = None
    ca_key_path: str = ""
    blocklist: list = field(default_factory=list)
    lighthouse: dict = field(default_factory=dict)
    hosts: dict = field(default_factory=dict)
    preferred_ranges: list = field(default_factory=list)
    routes: dict = field(default_factory=dict)
    unsafe_routes: dict = field(default_factory=dict)
    firewall_inbound: list = field(default_factory=list)

    def __post_init__(self):
        if not self.net_name.strip():
            raise ValueError("net-name не может быть пустым")
        self.ca_pem = self.ca_pem.strip() if self.ca_pem else ""
        self.in_pub = self.in_pub.strip() if isinstance(self.in_pub, str) else self.in_pub
        self.ca_key_path = self.ca_key_path.strip() if self.ca_key_path else ""

        # in_pub должен быть путём к .pub/.pem файлу, а не IP/текстом
        if self.in_pub:
            if not (self.in_pub.startswith("/") or self.in_pub.startswith("./")):
                raise ValueError(f"in_pub должен быть путём к файлу (начинаться с / или ./): '{self.in_pub}'")
            if not any(self.in_pub.endswith(ext) for ext in (".pub", ".pem")):
                raise ValueError(f"in_pub должен заканчиваться на .pub или .pem: '{self.in_pub}'")

        # nebula_ip обязателен для генерации конфигов, но НЕ для map editor
        # placeholder-узлы без IP должны сохраняться

        # валидация relay_servers
        seen = set()
        for ip in self.relay_servers:
            if ip in seen:
                raise ValueError(f"Дублирующийся relay_server: {ip}")
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                raise ValueError(f"Невалидный relay_server IP: {ip}")
            seen.add(ip)

        # валидация ssh_target и node_name
        NODE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
        for label, nodes in [("lighthouse", self.lighthouse), ("host", self.hosts)]:
            for name, data in nodes.items():
                if not NODE_NAME_RE.match(name):
                    raise ValueError(f"{label} '{name}': допустимые символы [a-zA-Z0-9_-]")
                if isinstance(data, dict):
                    st = data.get("ssh_target", "")
                    if st and not re.match(r"^[a-zA-Z0-9_]+@[a-zA-Z0-9._-]+:/[a-zA-Z0-9/_-]+$", st):
                        raise ValueError(f"{label} '{name}': неверный формат ssh_target: {st}")
                    # Валидация ip_suffix
                    has_nebula = bool(data.get("nebula_ip") or data.get("ipv6_nebula"))
                    suffix = data.get("ip_suffix")
                    if has_nebula and suffix is None:
                        raise ValueError(f"{label} '{name}': имеет IP, но без ip_suffix")
                    if suffix is not None:
                        try:
                            s = int(suffix)
                            if not (1 <= s <= 254):
                                raise ValueError
                        except (ValueError, TypeError):
                            raise ValueError(f"{label} '{name}': ip_suffix={suffix} должен быть 1-254")

        # валидация blocklist
        for fp in self.blocklist:
            if not _validate_fingerprint(fp):
                raise ValueError(f"Невалидный отпечаток в blocklist: {fp}")


class ConfigValidator:
    """Валидатор config-nebula.yaml."""

    @staticmethod
    def validate(config_dict: dict) -> tuple[bool, str]:
        """Безопасная валидация. Возвращает (is_valid, error)."""
        try:
            # Проверка: хотя бы один lighthouse с nebula_ip обязателен
            lighthouses = config_dict.get("lighthouse", {})
            if not lighthouses:
                return False, "Необходимо хотя бы один lighthouse"
            has_ip = False
            for lh in lighthouses.values():
                lh_ip = lh.get("nebula_ip") or {}
                if lh_ip.get("ipv4") or lh_ip.get("ipv6"):
                    has_ip = True
                    break
            if not has_ip:
                return False, "Хотя бы один lighthouse должен иметь nebula_ip (ipv4 или ipv6)"
            NebulaConfig(
                net_name=config_dict.get("net-name", ""),
                relay_servers=config_dict.get("relay_servers", []),
                ca_pem=config_dict.get("ca_pem", ""),
                in_pub=config_dict.get("in_pub", ""),
                ca_key_path=config_dict.get("ca_key_path", ""),
                blocklist=config_dict.get("blocklist", []) or [],
                lighthouse=config_dict.get("lighthouse", {}),
                hosts=config_dict.get("hosts", {}),
                preferred_ranges=config_dict.get("preferred_ranges", []) or [],
                routes=config_dict.get("routes", {}) or {},
                unsafe_routes=config_dict.get("unsafe_routes", {}) or {},
                firewall_inbound=config_dict.get("firewall_inbound", []) or [],
            )
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def load_config() -> dict | None:
        """Загрузить и валидировать config-nebula.yaml."""
        if not CONFIG_PATH.exists():
            return None
        try:
            import yaml

            with open(CONFIG_PATH, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if not isinstance(data, dict):
                return None
            # Проверка: хотя бы один lighthouse с nebula_ip обязателен
            lighthouses = data.get("lighthouse", {})
            if not lighthouses:
                return None
            has_ip = False
            for lh in lighthouses.values():
                lh_ip = lh.get("nebula_ip") or {}
                if lh_ip.get("ipv4") or lh_ip.get("ipv6"):
                    has_ip = True
                    break
            if not has_ip:
                return None
            return data
        except Exception:
            return None
