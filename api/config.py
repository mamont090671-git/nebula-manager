"""Config CRUD, generate, template, export/import endpoints."""

import asyncio
import ipaddress
import logging
import os
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from config.generator import GENERATE_MAX_WORKERS, NO_DEPLOY_TYPES, PHYSICAL_TYPES, node_remote_dir, run_ca_cmd
from config.security import NODE_NAME_RE, secure_key_file
from config.server_config import CONFIG_FILENAME, atomic_write_text

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/config", tags=["config"])

# версия nebula фиксируется
NEBULA_VERSION = "1.12.0"


def render_gateway_setup(
    template: str | None, node_name: str, node_data: dict, network_dev: str, network_subnet: str
) -> str | None:
    """Рендер templates/gateway-setup.sh для узла-шлюза (advertised_routes).

    Возвращает готовый bash-скрипт или None, если узел не шлюз (нет advertised_routes)
    или шаблон отсутствует. Плейсхолдеры: {{NODE_NAME}}, {{NEBULA_DEV}},
    {{OVERLAY_SUBNET}}, {{ADVERTISED_ROUTES}} (кавычченный пробельный список CIDR
    для bash-массива). CIDR нормализуются через ip_network(strict=False).
    """
    if template is None:
        return None
    adv = node_data.get("advertised_routes") or []
    nets = []
    for raw in adv:
        try:
            nets.append(f'"{ipaddress.ip_network(str(raw), strict=False)}"')
        except ValueError:
            continue
    if not nets:
        return None
    script = template.replace("{{NODE_NAME}}", node_name)
    script = script.replace("{{NEBULA_DEV}}", network_dev)
    script = script.replace("{{OVERLAY_SUBNET}}", network_subnet)
    script = script.replace("{{ADVERTISED_ROUTES}}", " ".join(nets))
    return script


# Чувствительные поля маяка, не показываемые админу сети. Маяк — чёрный ящик:
# пинг да, доступ нет (публичный адрес / SSH-цель админу скрыты).
_SENSITIVE_LH_FIELDS = ("ssh_target", "public_ip", "ip_local")


def _sanitize_config(data: dict, is_admin: bool) -> dict:
    """Санитизация сетевого конфига для выдачи — единая точка get_config / export_config.

    - ca_passphrase убирается у всех (никогда не покидает сервер);
    - админу сети обнуляются чувствительные поля маяка (ssh_target/public_ip/ip_local) —
      маяк чёрный ящик: пинг да, доступ нет.
    Возвращает копию — оригинал (словарь репозитория) не мутируем.
    """
    data = dict(data)
    data.pop("ca_passphrase", None)
    if is_admin:
        lh = data.get("lighthouse")
        if isinstance(lh, dict):
            data["lighthouse"] = {
                name: (
                    {k: ("" if k in _SENSITIVE_LH_FIELDS else v) for k, v in entry.items()}
                    if isinstance(entry, dict)
                    else entry
                )
                for name, entry in lh.items()
            }
    return data


@router.get("")
def get_config(request: Request):
    """Get master config (БД — единственное хранилище)."""
    data = shared._read_network_config(shared.current_network())
    if not data:
        raise HTTPException(status_code=404, detail="Network config not found")
    return _sanitize_config(data, shared.is_network_admin(request))


@router.post("")
def save_config(data: dict, request: Request):
    """Save master config (БД — единственное хранилище)."""
    data.pop("ca_passphrase", None)
    # принуждение (единая точка): для админа сети lighthouse берётся ИЗ ХРАНИЛИЩА
    data = shared.apply_lighthouse_enforcement(request, data)
    # tun.dev каждой сети = <net-name> (ОТОБРАЖАЕМОЕ имя сети),
    # БЕЗ префикса "nebula-". У сети default net-name = "nebula-net" → dev = "nebula-net"
    # (НЕ "nebula-default" и НЕ "nebula-nebula-net").
    # dev выводится из incoming net-name ТЕЛА запроса, а не из
    # current_net_name() (та читает СОХРАНЁННЫЙ файл → устаревшее значение при
    # переименовании сети в этом же POST). Фолбэк — current_net_name(), если
    # net-name в теле пуст (валидатор всё равно потребует непустой → 400).
    data["dev"] = str(data.get("net-name") or "").strip() or shared.current_net_name()
    old_net_name = shared.current_net_name()  # до сохранения — старый net-name
    # Свежая установка: супер-админ сохраняет имя сети из окна настроек, когда
    # сети ещё нет и маяка нет. Валидатор требует маяк, но для первичного
    # создания сети по имени его ещё нет. Разрешаем сохранение без маяка ТОЛЬКО
    # если у сети действительно нет маяка (ни в запросе, ни в хранилище) — чтобы
    # не дать снять уже существующий маяк. маяк на карту НЕ сеется.
    _stored_lh = (shared._read_network_config(shared.current_network()) or {}).get("lighthouse") or {}
    _allow_no_lh = not data.get("lighthouse") and not _stored_lh
    try:
        shared.save_validated_config(data, allow_no_lighthouse=_allow_no_lh)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Validation error: {exc}")
    # Выходная папка = net_name: при переименовании сети переносим папку, иначе
    # старая папка с CA осиротела бы → новый CA убил бы сертификаты узлов.
    new_net_name = str(data.get("net-name") or "").strip()
    if new_net_name and new_net_name != old_net_name:
        shared.rename_output_dir(old_net_name, new_net_name)
    return {"ok": True, "message": "Config saved"}


@router.post("/validate")
def validate_config(data: dict | None = None):
    """Validate config (accepts inline data or reads from storage)."""
    if data is None:
        data = shared._read_network_config(shared.current_network())
        if not data:
            raise HTTPException(status_code=404, detail="Network config not found")
    if not data:
        data = {}
    is_valid, error = shared.val.validate(data)
    return {"valid": is_valid, "error": error}


@router.get("/template")
def get_template():
    """Get config template (templates/config.yaml)."""
    if not shared.TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(shared.TEMPLATE_PATH, encoding="utf-8") as f:
        return {"template": f.read()}


@router.post("/generate")
async def generate_configs(request: Request):
    """Generate configs + certs + binaries for all nodes."""
    identity = getattr(request.state, "identity", None)
    logger.info(f"Config generation request: user={identity}")

    body = await shared._json_body(request)
    # Весь генератор (download CA-бинарника, subprocess nebula-cert, рендер) — в thread,
    # чтобы не блокировать event loop на время генерации.
    result = await asyncio.to_thread(_generate_configs_impl, body, shared.is_network_admin(request))
    logger.info(f"Config generation completed: user={identity}, nodes={result.get('generated', 0)}")
    return result


def generate_scaffold(network_name: str) -> dict:
    """Каркас новой сети: CA + сертификаты и config.yaml маяка в output/<net-name>/.

    Вызывается из create_network сразу после записи сети в БД — маяк новой сети
    готов к деплою без отдельного нажатия Generate. Ставит current_network на
    новую сеть (выполняется в thread pool — ContextVar не течёт в контекст
    основного запроса). Ошибки пробрасывает вызывающему: сбой генерации не должен
    ронять создание сети (создавший вернёт статус в ответе).
    """
    shared.set_current_network(network_name)
    return _generate_configs_impl({}, False)


def _generate_configs_impl(body: dict, is_net_admin: bool = False) -> dict:
    """Синхронная часть генерации — выполняется в thread pool."""
    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=404, detail="Network config not found")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    # для админа сети маяк не генерируется (config/deploy.sh/gateway/tar) — только супер-админ
    gen_nodes = hosts if is_net_admin else {**lighthouses, **hosts}

    from config.ip_allocator import IPAllocator

    warnings_list = []
    all_nodes = {**lighthouses, **hosts}

    for node_name, node_data in all_nodes.items():
        suffix = node_data.get("ip_suffix")
        if suffix is None:
            if node_data.get("nebula_ip"):
                warnings_list.append(f"Узел '{node_name}' имеет IP, но без ip_suffix")
            continue
        alloc_result = IPAllocator.allocate(node_data, lighthouses, hosts, exclude_node=node_name)
        if alloc_result["warning"]:
            warnings_list.append(alloc_result["warning"])
        if alloc_result["ipv4"] and not node_data.get("nebula_ip"):
            node_data["nebula_ip"] = {"ipv4": alloc_result["ipv4"]}
        elif alloc_result["ipv4"] and isinstance(node_data.get("nebula_ip"), dict):
            node_data["nebula_ip"]["ipv4"] = alloc_result["ipv4"]
        if alloc_result["ipv6"]:
            # IPAllocator.allocate() возвращает IPv6 с CIDR — храним ТОЛЬКО адрес
            ipv6_addr = alloc_result["ipv6"].split("/")[0]
            if not node_data.get("nebula_ip"):
                node_data["nebula_ip"] = {"ipv6": ipv6_addr}
            elif isinstance(node_data.get("nebula_ip"), dict):
                node_data["nebula_ip"]["ipv6"] = ipv6_addr

    # Ensure nebula-cert
    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        import io
        import ssl
        import tarfile
        import urllib.request

        os.makedirs(shared.FOR_ALL_DIR, exist_ok=True)
        from config.arch_map import SUPPORTED_PLATFORMS, uname_to_nebula_arch

        arch = uname_to_nebula_arch(os.uname().machine)
        if arch is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Неизвестная архитектура: {os.uname().machine}. Поддерживаемые платформы: {SUPPORTED_PLATFORMS}"
                ),
            )
        url = f"https://github.com/slackhq/nebula/releases/download/v{NEBULA_VERSION}/nebula-linux-{arch}.tar.gz"
        try:
            req = urllib.request.Request(url)
            ssl_ctx = ssl.create_default_context()
            with urllib.request.urlopen(req, context=ssl_ctx, timeout=60) as resp:
                data = resp.read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                tf.extract("nebula-cert", str(shared.FOR_ALL_DIR))
            nebula_cert = str(shared.FOR_ALL_DIR / "nebula-cert")
            Path(nebula_cert).chmod(0o755)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to download nebula-cert: {e}")

    # Generate CA
    ca_crt = shared.active_output_dir() / "ca" / "ca.crt"
    ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
    if not ca_passphrase:
        ca_passphrase = body.get("passphrase", "") if body else ""
    if not ca_crt.exists():
        ca_dir = shared.active_output_dir() / "ca"
        ca_dir.mkdir(parents=True, exist_ok=True)
        network_name = config.get("net-name", "nebula-net")
        try:
            result = run_ca_cmd(nebula_cert, network_name, ca_dir, ca_passphrase)
            if result.returncode != 0:
                raise HTTPException(status_code=500, detail=f"CA generation failed: {result.stderr}")
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="CA generation timed out")

    # Generate host certs (DRY — shared method)
    cert_errors = []
    # админ сети не перевыпускает certs маяка — только супер-админ
    cert_config = {**config, "lighthouse": {}} if is_net_admin else config
    if ca_crt.exists():
        try:
            cert_result = shared.gen.generate_host_certs(
                cert_config,
                ca_passphrase,
                output_dir=shared.active_output_dir(),
                find_nebula_cert=shared.find_nebula_cert,
                output_dir_cls=type(shared.OUTPUT_DIR),
            )
            for node_name, err in cert_result.get("failed", []):
                cert_errors.append(f"{node_name}: {err}")
        except RuntimeError as e:
            cert_errors.append(str(e))

    # Generate config.yaml
    if not shared.TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(shared.TEMPLATE_PATH, encoding="utf-8") as f:
        template = f.read()

    relay_servers = config.get("relay_servers", [])
    blocklist = config.get("blocklist", []) or []
    access_links = config.get("access_links", []) or []
    # current_net_name() читает + парсит YAML на КАЖДЫЙ вызов — вынесено в
    # локальную переменную один раз на generate (было O(N) полных чтений: вызовы
    # в циклах ниже). Без модульного кэша: кэш протух бы между запросами.
    net_name = shared.resolve_net_name()
    # Сеть админа = внутреннее имя сети != default (своя сеть супер-админа — default).
    # Для маяка такой сети в firewall НЕ генерируется админ-правило group: admin → any:
    # маяк — машина супер-админа, у сети админа к нему доступа нет (только пинг).
    is_admin_network = shared.current_network() != "default"
    network_dev = config.get("dev") or net_name
    # routines: глобальная настройка сети (многопоточность обработки пакетов, только Linux)
    routines = config.get("routines", 4)
    # handshakes: tuning рукопожатий (глобальная настройка сети)
    _hs = config.get("handshakes", {}) or {}
    # фолбэк — СВОЯ подсеть текущей сети, а не чужая константа.
    # _overlay_cidrs_of() извлекает base_ipv4/base_ipv6 или nebula_ip узлов (v4→/24, v6→/64);
    # sorted() ставит IPv4 первым — правила gateway-setup.sh IPv4, а IPv6 валиден
    # в preferred_ranges (вики 1-wiki/nebula/nebula-preferred_ranges-config.md).
    # Константа остаётся только если у сети нет адресации вовсе (напр. маркер 0.0.0.0).
    network_subnet = next((c for _, c in sorted(shared._overlay_cidrs_of(config))), "192.168.10.0/24")

    for _name, data in gen_nodes.items():
        nebula_ip = data.get("nebula_ip", {}).get("ipv4", "")
        if nebula_ip:
            if "/" not in nebula_ip:
                nebula_ip = f"{nebula_ip}/24"
            network_subnet = str(ipaddress.ip_network(nebula_ip, strict=False))
            break

    generated = {"lighthouses": [], "hosts": [], "errors": []}

    for lh_name, lh_data in ({} if is_net_admin else lighthouses).items():
        try:
            node_relays = relay_servers if lh_data.get("am_relay", False) else []
            rendered = shared.gen.render_config(
                template,
                lh_name,
                lh_data,
                "lighthouse",
                lighthouses,
                node_relays,
                blocklist,
                network_dev=network_dev,
                network_subnet=network_subnet,
                all_nodes=all_nodes,
                access_links=access_links,
                network_name=net_name,
                is_admin_network=is_admin_network,
                routines=routines,
                hs_try_interval=_hs.get("try_interval", "100ms"),
                hs_retries=_hs.get("retries", 10),
                hs_trigger_buffer=_hs.get("trigger_buffer", 64),
                hs_query_buffer=_hs.get("query_buffer", 1024),
                output_dir=shared.active_output_dir(),
            )
            node_dir = shared.active_output_dir() / lh_name
            node_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(node_dir / "config.yaml", rendered)
            generated["lighthouses"].append(lh_name)
        except Exception as e:
            generated["errors"].append(f"lighthouse {lh_name}: {e}")

    for host_name, host_data in hosts.items():
        node_type = host_data.get("_node_type", "host")
        if node_type in PHYSICAL_TYPES:  # единый источник — config.generator.PHYSICAL_TYPES
            generated["hosts"].append(host_name + " (physical — no config)")
            continue
        # Прямая проверка nebula_ip вместо устаревшего флага _deployable:
        # _deployable — производный UI-флаг, может устареть до следующего сохранения карты.
        nebula_ip = host_data.get("nebula_ip") or {}
        if not nebula_ip.get("ipv4") and not nebula_ip.get("ipv6"):
            generated["hosts"].append(host_name + " (no nebula IP)")
            continue
        node_relays = relay_servers if host_data.get("use_relays", False) else []
        try:
            rendered = shared.gen.render_config(
                template,
                host_name,
                host_data,
                "host",
                lighthouses,
                node_relays,
                blocklist,
                network_dev=network_dev,
                network_subnet=network_subnet,
                all_nodes=all_nodes,
                access_links=access_links,
                network_name=net_name,
                is_admin_network=is_admin_network,
                routines=routines,
                hs_try_interval=_hs.get("try_interval", "100ms"),
                hs_retries=_hs.get("retries", 10),
                hs_trigger_buffer=_hs.get("trigger_buffer", 64),
                hs_query_buffer=_hs.get("query_buffer", 1024),
                output_dir=shared.active_output_dir(),
            )
            node_dir = shared.active_output_dir() / host_name
            node_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(node_dir / "config.yaml", rendered)
            generated["hosts"].append(host_name)
        except Exception as e:
            generated["errors"].append(f"host {host_name}: {e}")

    # Generate deploy.sh
    template_path = shared.TEMPLATES_DIR / "deploy.sh"
    if not template_path.exists():
        raise HTTPException(status_code=500, detail="deploy.sh template not found")
    deploy_script_template = template_path.read_text(encoding="utf-8")

    # Templates for other platforms
    openwrt_template_path = shared.TEMPLATES_DIR / "deploy-openwrt.sh"
    openwrt_template = openwrt_template_path.read_text(encoding="utf-8") if openwrt_template_path.exists() else None

    windows_template_path = shared.TEMPLATES_DIR / "deploy-windows.ps1"
    windows_template = windows_template_path.read_text(encoding="utf-8") if windows_template_path.exists() else None

    for node_name, node_data in gen_nodes.items():
        node_type = node_data.get("_node_type", "host")
        if node_type in NO_DEPLOY_TYPES:  # PHYSICAL_TYPES + phone — deploy.sh не нужен
            continue
        nebula_ip = node_data.get("nebula_ip") or {}
        if not nebula_ip.get("ipv4") and not nebula_ip.get("ipv6"):
            continue
        node_dir = shared.active_output_dir() / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        # деплой-каталог ОДИНАКОВ для всех узлов сети =
        # /etc/nebula-<имя_сети> (путь из имени сети, не из ssh_target).
        remote_base = node_remote_dir(net_name)
        remote_base_q = shlex.quote(remote_base)

        # Determine platform and select template
        # For now, we generate all templates; deployer.py will pick the right one based on detection
        # In future, we could detect platform from node metadata if available

        # Generate deploy.sh (systemd)
        script = deploy_script_template.replace("{{NODE_NAME}}", node_name)
        script = script.replace("{{REMOTE_DIR}}", remote_base_q)
        script = script.replace("{{NEBULA_VERSION}}", NEBULA_VERSION)
        script = script.replace("{{INLINE_CERTS}}", "true" if node_data.get("inline_certs", False) else "false")
        script = script.replace("{{SERVICE_NAME}}", f"nebula-{node_name}.service")
        script = script.replace("{{OLD_SERVICE_NAME}}", f"nebula-{shared.current_network()}.service")
        atomic_write_text(node_dir / "deploy.sh", script, mode=0o755)
        node_dir.joinpath("deploy.sh").chmod(0o755)

        # Generate deploy-openwrt.sh (if template exists)
        if openwrt_template:
            script = openwrt_template.replace("{{NODE_NAME}}", node_name)
            script = script.replace("{{REMOTE_DIR}}", remote_base_q)
            script = script.replace("{{NEBULA_VERSION}}", NEBULA_VERSION)
            script = script.replace("{{INLINE_CERTS}}", "true" if node_data.get("inline_certs", False) else "false")
            script = script.replace("{{OLD_SERVICE_NAME}}", f"nebula-{shared.current_network()}")
            atomic_write_text(node_dir / "deploy-openwrt.sh", script, mode=0o755)
            node_dir.joinpath("deploy-openwrt.sh").chmod(0o755)

        # Generate deploy-windows.ps1 (if template exists)
        if windows_template:
            script = windows_template.replace("{{NODE_NAME}}", node_name)
            script = script.replace("{{NETWORK_NAME}}", net_name)
            script = script.replace("{{NEBULA_VERSION}}", NEBULA_VERSION)
            script = script.replace("{{INLINE_CERTS}}", "$true" if node_data.get("inline_certs", False) else "$false")
            atomic_write_text(node_dir / "deploy-windows.ps1", script)

    # Generate gateway-setup.sh для узлов-шлюзов (advertised_routes) — .
    # Генерируется для ВСЕХ узлов с advertised_routes (включая без ssh_target —
    # для офлайн-архива).
    gw_template_path = shared.TEMPLATES_DIR / "gateway-setup.sh"
    gw_template = gw_template_path.read_text(encoding="utf-8") if gw_template_path.exists() else None
    if gw_template is None:
        generated["errors"].append("gateway-setup.sh template not found")
    for node_name, node_data in gen_nodes.items():
        node_dir = shared.active_output_dir() / node_name
        script = render_gateway_setup(gw_template, node_name, node_data, network_dev, network_subnet)
        if script is None:
            # Убрать устаревший gateway-setup.sh, если маршруты больше не объявлены
            stale = node_dir / "gateway-setup.sh"
            if stale.exists():
                stale.unlink()
            continue
        node_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(node_dir / "gateway-setup.sh", script, mode=0o755)
        node_dir.joinpath("gateway-setup.sh").chmod(0o755)
        generated.setdefault("gateway_setup", []).append(node_name)

    # Copy ca.crt — фильтр тот же, что у генерации конфигов: физическим типам
    # конфиг не генерируется, узлам без Nebula IP ca.crt не нужен. Прямая
    # проверка nebula_ip вместо устаревшего производного флага _deployable
    # (устаревает до следующего сохранения карты).
    for node_name, node_data in gen_nodes.items():
        node_type = node_data.get("_node_type", "host")
        if node_type in PHYSICAL_TYPES:
            continue
        nebula_ip = node_data.get("nebula_ip") or {}
        if not nebula_ip.get("ipv4") and not nebula_ip.get("ipv6"):
            continue
        node_dir = shared.active_output_dir() / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        if node_data.get("inline_certs", False):
            # inline-узел: config.yaml самодостаточен — ca.crt не копируется,
            # отдельные .crt/.key удаляются (честный один файл)
            for _ext in (".crt", ".key"):
                _stale = node_dir / f"{node_name}{_ext}"
                if _stale.exists():
                    _stale.unlink()
            continue
        if ca_crt.exists() and not (node_dir / "ca.crt").exists():
            shutil.copy2(ca_crt, node_dir / "ca.crt")

    generated["errors"].extend(cert_errors)
    if warnings_list:
        generated["warnings"] = warnings_list

    # ── Pack tar.gz для ВСЕХ узлов ──
    import tarfile as _tf

    # output_root поднят из главного потока: active_output_dir() читает
    # contextvar текущей сети, а в рабочие потоки пула контекст не копируется
    # (иначе именованная сеть упаковывала бы в каталог default).
    output_root = shared.active_output_dir()

    def _pack_node(node_name, node_data):
        node_dir = output_root / node_name
        if not node_dir.is_dir():
            return None
        # Явный список: только то, что нужно узлу
        members = [
            node_dir / "config.yaml",
            node_dir / "ca.crt",
            node_dir / f"{node_name}.crt",
            node_dir / f"{node_name}.key",
            node_dir / "gateway-setup.sh",
        ]
        # deploy.sh в архиве ТОЛЬКО у узлов без ssh_target —
        # сценарий «распаковал → sudo bash deploy.sh → забыл». Узлам с SSH
        # deploy.sh едет отдельно через деплоер (scp), в архиве его нет.
        if not node_data.get("ssh_target", ""):
            members.append(node_dir / "deploy.sh")
        members = [m for m in members if m.is_file()]
        if not members:
            return None
        archive_path = node_dir / f"{node_name}.tar.gz"
        try:
            with _tf.open(str(archive_path), "w:gz", compresslevel=9) as tar:
                for m in members:
                    tar.add(m, arcname=m.name)
        except Exception as e:
            # Поузловый перехват: сбой упаковки одного узла не роняет всю
            # генерацию (ранее такое исключение приводило к ответу 500).
            logger.warning("упаковка архива узла %s пропущена: %s", node_name, e)
            return None
        return node_name

    # Параллельная упаковка: pool.map сохраняет порядок, packed собирается
    # в главном потоке. gzip (zlib) освобождает GIL на сжатии → потоки
    # эффективны; каждый узел пишет в свой архив.
    with ThreadPoolExecutor(max_workers=GENERATE_MAX_WORKERS) as pool:
        packed = [n for n in pool.map(_pack_node, gen_nodes.keys(), gen_nodes.values()) if n]

    generated["packed_no_ssh"] = packed

    shared.secure_output_dir(shared.active_output_dir())
    # inline_certs: в конфиге приватный ключ внутри → 0600 (secure_output_dir
    # выше ставит 0644 всем не-.key файлам). Best-effort — как в secure_output_dir.
    for _inline_name, _inline_data in {**lighthouses, **hosts}.items():
        if _inline_data.get("inline_certs", False):
            secure_key_file(shared.active_output_dir() / _inline_name / "config.yaml")
    return generated


@router.get("/export")
def export_config(request: Request):
    """Download network config (YAML, рендер из БД).

    БД — единственное хранилище; YAML рендерится на лету из БД.
    Админу сети обнуляются чувствительные поля маяка (та же маскировка, что в
    get_config): маяк — чёрный ящик, пинг да, доступ нет. Супер-админу — полный дамп.
    """
    from api.repository import get_network_dict

    data = get_network_dict(shared.current_network())
    if data is None:
        raise HTTPException(status_code=404, detail="Network config not found")
    data = _sanitize_config(data, shared.is_network_admin(request))
    rendered = yaml.dump(data, default_flow_style=False, allow_unicode=True)
    return Response(
        content=rendered,
        media_type="text/yaml",
        headers={"Content-Disposition": f'attachment; filename="{CONFIG_FILENAME}"'},
    )


@router.get("/export-node/{node_name}")
def export_node_archive(node_name: str, request: Request):
    """Download deployment archive for a node without SSH target."""
    # Whitelist на входе: node_name приходит из URL-пути — мусор получает 400
    # (правило проекта: идентификаторы whitelist'ятся на входе, а не рассчитывают
    # на safety-совпадение жёсткого суффикса .tar.gz и regex-матчинга Starlette)
    if not NODE_NAME_RE.match(node_name):
        raise HTTPException(status_code=400, detail=f"Invalid node name: '{node_name}'")
    if shared.is_network_admin(request):
        # админ сети не скачивает архив маяка — файлы маяка закрыты
        cfg = shared.val.load_config() or {}
        if node_name in (cfg.get("lighthouse") or {}):
            raise HTTPException(status_code=403, detail="super-admin required")
    archive_path = shared.active_output_dir() / node_name / f"{node_name}.tar.gz"
    if not archive_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Archive for '{node_name}' not found. Run /api/config/generate first.",
        )
    return FileResponse(
        str(archive_path),
        media_type="application/gzip",
        filename=f"{node_name}-nebula.tar.gz",
    )


@router.post("/import")
async def import_config(request: Request):
    """Upload config-nebula.yaml as multipart file."""
    form = await request.form()
    file_data = form.get("file")
    if not file_data:
        raise HTTPException(status_code=400, detail="No file uploaded")
    content = await file_data.read()
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise HTTPException(status_code=400, detail=f"Invalid YAML: {e}")

    # не-dict YAML (пустой файл → None, список,
    # строка, число) — это 400, а не 500 на data.pop (тот же класс, что для JSON).
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="YAML must be a mapping (dict)")

    # принуждение (единая точка): для админа сети lighthouse берётся ИЗ ХРАНИЛИЩА
    data = shared.apply_lighthouse_enforcement(request, data)

    data.pop("ca_passphrase", None)
    try:
        shared.save_validated_config(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Validation error: {exc}")
    return {"ok": True, "message": "Config imported"}
