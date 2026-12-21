"""Certificate management endpoints."""

import datetime
import io
import json
import logging
import os
import subprocess
import tarfile
from datetime import UTC

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from config.generator import run_ca_cmd

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/certs", tags=["certs"])


@router.post("/generate-ca")
async def generate_ca(request: Request):
    """Generate CA certificate (with optional passphrase)."""
    import asyncio

    identity = getattr(request.state, "identity", None)
    logger.info(f"CA generation request: user={identity}")

    # единый разбор тела — битый JSON → 400,
    # пустое тело → {}, не-объект → {}
    body = await shared._json_body(request)
    passphrase = body.get("passphrase", "") if body else ""

    def _blocking_work():
        if not shared.active_config_path().exists():
            raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")

        network_name = config.get("net-name", "nebula-net")
        ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
        if not ca_passphrase:
            ca_passphrase = passphrase

        nebula_cert = shared.find_nebula_cert()
        if not nebula_cert:
            raise HTTPException(status_code=500, detail="nebula-cert not found. Install in for-all/ or PATH.")

        ca_dir = shared.active_output_dir() / "ca"
        ca_dir.mkdir(parents=True, exist_ok=True)

        ca_crt = ca_dir / "ca.crt"
        ca_key = ca_dir / "ca.key"
        if ca_crt.exists() and ca_key.exists():
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase), "exists": True}

        try:
            result = run_ca_cmd(nebula_cert, network_name, ca_dir, ca_passphrase)
            if result.returncode != 0:
                raise HTTPException(status_code=500, detail=f"CA generation failed: {result.stderr}")
            shared.secure_output_dir(shared.active_output_dir())
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase)}
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="CA generation timed out")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"CA generation error: {e}")

    result = await asyncio.to_thread(_blocking_work)
    return result


@router.post("/generate-ca-v2")
async def generate_ca_v2(request: Request):
    """Generate CA v2 certificate for rotation (without downtime).

    Генерирует ca_v2.crt/ca_v2.key в том же каталоге, НЕ трогая текущую CA.
    Guard идемпотентности: если ca_v2.crt уже существует — возвращает exists: true.
    """
    import asyncio

    body = await shared._json_body(request)
    passphrase = body.get("passphrase", "") if body else ""

    def _blocking_work():
        if not shared.active_config_path().exists():
            raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")

        network_name = config.get("net-name", "nebula-net")
        ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
        if not ca_passphrase:
            ca_passphrase = passphrase

        nebula_cert = shared.find_nebula_cert()
        if not nebula_cert:
            raise HTTPException(status_code=500, detail="nebula-cert not found. Install in for-all/ or PATH.")

        ca_dir = shared.active_output_dir() / "ca"
        ca_dir.mkdir(parents=True, exist_ok=True)

        ca_v2_crt = ca_dir / "ca_v2.crt"
        ca_v2_key = ca_dir / "ca_v2.key"

        # Guard идемпотентности: v2 уже сгенерирован
        if ca_v2_crt.exists() and ca_v2_key.exists():
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase), "exists": True}

        try:
            result = run_ca_cmd(nebula_cert, network_name, ca_dir, ca_passphrase, "ca_v2.crt", "ca_v2.key")
            if result.returncode != 0:
                raise HTTPException(status_code=500, detail=f"CA v2 generation failed: {result.stderr}")
            shared.secure_output_dir(shared.active_output_dir())
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase)}
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="CA v2 generation timed out")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"CA v2 generation error: {e}")

    result = await asyncio.to_thread(_blocking_work)
    return result


@router.post("/generate-host-certs")
async def generate_host_certs(request: Request):
    """Generate host certificates for all nodes."""
    import asyncio

    # единый разбор тела
    body = await shared._json_body(request)
    passphrase = body.get("passphrase", "") if body else ""

    def _blocking_work(passphrase: str):
        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")
        # админ сети не перевыпускает certs маяка — только супер-админ
        if shared.is_network_admin(request):
            config = {**config, "lighthouse": {}}
        return shared.gen.generate_host_certs(
            config,
            passphrase,
            output_dir=shared.active_output_dir(),
            find_nebula_cert=shared.find_nebula_cert,
            output_dir_cls=type(shared.OUTPUT_DIR),
        )

    return await asyncio.to_thread(_blocking_work, passphrase)


@router.get("/status")
def certs_status():
    """Get status of all certificates."""
    ca_crt = shared.active_output_dir() / "ca" / "ca.crt"
    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        return {"error": "nebula-cert not found"}

    results = {"ca": {}, "hosts": [], "lighthouses": []}

    try:
        result = subprocess.run(
            [nebula_cert, "print", "-path", str(ca_crt)], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            data = json.loads(result.stdout)
            not_after = data.get("details", {}).get("notAfter", "")
            results["ca"] = {"notAfter": not_after}
    except Exception:
        results["ca"] = {"error": "could not read"}

    for node_dir in shared.active_output_dir().glob("*/"):
        if node_dir.name == "ca":
            continue
        for crt_file in node_dir.glob("*.crt"):
            try:
                result = subprocess.run(
                    [nebula_cert, "print", "-path", str(crt_file)], capture_output=True, text=True, timeout=10
                )
                if result.returncode == 0:
                    data = json.loads(result.stdout)
                    details = data.get("details", {})
                    not_after = details.get("notAfter", "")
                    now = datetime.datetime.now(datetime.UTC)
                    if not_after:
                        expiry = datetime.datetime.fromisoformat(not_after)
                        if expiry.tzinfo:
                            expiry = expiry.astimezone(datetime.UTC)
                        days_left = (expiry - now).days
                    else:
                        days_left = -1
                    results["hosts"].append(
                        {
                            "name": crt_file.stem,
                            "node": node_dir.name,
                            "notAfter": not_after,
                            "daysLeft": days_left,
                            "expired": days_left < 0,
                            "expiring_soon": 0 <= days_left <= 30,
                        }
                    )
            except Exception:
                results["hosts"].append({"name": crt_file.stem, "node": node_dir.name, "error": "read failed"})

    return results


@router.get("/ca-key-status")
def ca_key_status():
    """Check if CA key is encrypted."""
    ca_key = shared.active_output_dir() / "ca" / "ca.key"
    if not ca_key.exists():
        return {"exists": False}
    with open(ca_key) as f:
        first_line = f.readline().strip()
    return {"exists": True, "encrypted": "ENCRYPTED" in first_line}


@router.get("/expiring")
def expiring_certs(days: int = 30):
    """Список сертификатов, истекающих в течение N дней (read-only, НЕ перевыпускает).

    имя прежнее «renew-expiring» обещало действие;
    эндпоинт только перечисляет. Переименован в «expiring»; вызывающих в UI ноль.
    """
    status = certs_status()
    expiring = [
        h
        for h in status.get("hosts", [])
        if h.get("expired") or (isinstance(h.get("daysLeft"), int) and h["daysLeft"] <= days)
    ]
    return {"expiring": len(expiring), "certs": expiring}


@router.get("/download-ca")
def download_ca():
    """Download CA certificate only (ca.key must stay on server)."""
    ca_dir = shared.active_output_dir() / "ca"
    ca_crt = ca_dir / "ca.crt"

    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(ca_crt, arcname="ca.crt")
    buffer.seek(0)

    return Response(
        content=buffer.getvalue(),
        media_type="application/gzip",
        headers={"Content-Disposition": 'attachment; filename="ca-certs.tar.gz"'},
    )


@router.post("/rotate-prepare")
async def rotate_prepare(request: Request):
    """Prepare CA rotation: create trust bundle + sign host certs with v2.

    Шаги:
    1. Бэкап ca.crt → ca.crt.v1.bak
    2. ca.crt = bundle (ca_v1 + ca_v2) — два PEM-блока
    3. Генерация host certs новой печатью: {node}.crt.v2/{node}.key.v2

    Guard идемпотентности: если bundle уже содержит 2 блока — no-op.
    """
    import asyncio

    def _blocking_work():
        ca_dir = shared.active_output_dir() / "ca"
        ca_crt = ca_dir / "ca.crt"
        ca_v2_crt = ca_dir / "ca_v2.crt"
        ca_v2_key = ca_dir / "ca_v2.key"

        if not ca_crt.exists():
            raise HTTPException(status_code=404, detail="CA not found. Generate CA first.")
        if not ca_v2_crt.exists() or not ca_v2_key.exists():
            raise HTTPException(status_code=400, detail="CA v2 not found. Generate CA v2 first.")

        # Guard идемпотентности: bundle уже готов?
        with open(ca_crt) as f:
            pem_count = f.read().count("BEGIN NEBULA CERTIFICATE")
        if pem_count >= 2:
            return {"ok": True, "bundle_ready": True, "message": "Trust bundle already prepared"}

        # Шаг 1: бэкап старой CA
        ca_v1_bak = ca_dir / "ca.crt.v1.bak"
        if not ca_v1_bak.exists():
            import shutil

            shutil.copy2(ca_crt, ca_v1_bak)

        # Шаг 2: склейка bundle (старый + новый)
        with open(ca_crt) as f:
            v1_pem = f.read()
        with open(ca_v2_crt) as f:
            v2_pem = f.read()

        bundle = v1_pem.rstrip() + "\n" + v2_pem
        from config.server_config import atomic_write_text

        atomic_write_text(ca_crt, bundle)

        # Шаг 3: генерация host certs новой печатью
        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")

        results = shared.gen.generate_host_certs(
            config,
            passphrase="",  # passphrase не нужна — CA v2 уже сгенерирована
            output_dir=shared.active_output_dir(),
            find_nebula_cert=shared.find_nebula_cert,
            output_dir_cls=type(shared.OUTPUT_DIR),
            ca_crt_name="ca_v2.crt",
            ca_key_name="ca_v2.key",
            suffix=".v2",
        )

        return {
            "ok": True,
            "bundle_ready": True,
            "host_certs": results,
            "message": f"Trust bundle prepared, {len(results['success'])} host certs signed with v2",
        }

    result = await asyncio.to_thread(_blocking_work)
    return result


@router.post("/rotate-deploy")
async def rotate_deploy(request: Request):
    """Deploy CA rotation: two phases (trust bundle → host certs).

    Фазы:
    - trust: scp только ca.crt на все узлы + systemctl reload (без рестарта)
    - certs: ca.crt + {node}.crt.v2→{node}.crt + {node}.key.v2→{node}.key + restart

    Guard: certs без завершённого trust → 409.
    """
    # Ротация CA деплоит на все узлы — гейт ALLOW_DEPLOY (fail-closed), та же
    # семантика, что у /api/deploy/push: при ALLOW_DEPLOY=false массовый деплой
    # заблокирован, ротация тоже.
    from config.server_config import allow_deploy

    if not allow_deploy():
        raise HTTPException(
            status_code=403,
            detail="Bulk deploy is disabled (ALLOW_DEPLOY=false). CA rotation deploy is blocked.",
        )

    import asyncio
    import json

    body = await shared._json_body(request)
    phase = body.get("phase", "")

    if phase not in ("trust", "certs"):
        raise HTTPException(status_code=400, detail="phase must be 'trust' or 'certs'")

    def _blocking_work(phase: str):
        ca_dir = shared.active_output_dir() / "ca"
        rotation_state = ca_dir / "rotation-state.json"

        # Guard для фазы certs: trust должна быть завершена
        if phase == "certs":
            if not rotation_state.exists():
                raise HTTPException(status_code=409, detail="Trust phase not completed. Run phase=trust first.")
            with open(rotation_state) as f:
                state = json.load(f)
            if state.get("trust_completed") is not True:
                raise HTTPException(status_code=409, detail="Trust phase not completed. Run phase=trust first.")

        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")

        lighthouses = config.get("lighthouse", {})
        hosts = config.get("hosts", {})

        if phase == "trust":
            # trust-фаза по документации nebula (rotate-ca): push нового ca.crt
            # bundle на все узлы + systemctl reload (БЕЗ рестарта — nebula
            # перечитывает доверие на SIGHUP). Bundle готовит rotate-prepare.
            bundle = ca_dir / "ca.crt"
            if not bundle.is_file():
                raise HTTPException(status_code=404, detail="CA bundle not found. Run rotate-prepare first.")
            result = shared.dep.deploy_trust_bundle(
                lighthouses,
                hosts,
                bundle_path=bundle,
                network_name=shared.current_net_name(),
                service_name=f"nebula-{shared.current_network()}.service",
            )
        else:
            # certs-фаза: полный деплой с рестартом (новые host-сертификаты).
            result = shared.dep.deploy_configs(
                config,
                lighthouses,
                hosts,
                dry_run=False,
                output_root=shared.active_output_dir(),
                network_name=shared.current_net_name(),
            )

        # Маркируем завершение только при успешном деплое: при сбойных узлах
        # состояние не пишем (оно врало бы о фазе) — 502 со списком узлов
        failed = result.get("failed", [])
        if failed:
            nodes = ", ".join(str(item.get("node", "?")) for item in failed)
            raise HTTPException(
                status_code=502,
                detail=f"Deploy failed on {len(failed)} node(s): {nodes}. Phase '{phase}' not marked completed.",
            )

        # Отмечаем завершение фазы (merge — не перезапись: флаги предыдущих фаз
        # сохраняются). certs_completed пишется именно здесь — гард rotate-finish
        # требует certs_completed is True, без записи finish недостижим.
        state = {}
        if rotation_state.exists():
            with open(rotation_state) as f:
                state = json.load(f)
        state[f"{phase}_completed"] = True
        ca_dir.mkdir(parents=True, exist_ok=True)
        with open(rotation_state, "w") as f:
            json.dump(state, f)

        return {
            "ok": True,
            "phase": phase,
            "deploy_result": result,
            "message": f"Rotation phase '{phase}' completed",
        }

    result = await asyncio.to_thread(_blocking_work, phase)
    return result


@router.post("/rotate-finish")
async def rotate_finish(request: Request):
    """Finish CA rotation: remove old CA from bundle, rotate keys.

    Шаги:
    1. Проверка: все узлы успешны в phase=certs (иначе 409)
    2. ca.crt остаётся с ОДНИМ v2-блоком
    3. ca_v2.key → ca.key (старый ключ в ca_v1.key.bak)
    4. Запись rotation-state.json с bak_cleanup_after = now + 10 дней

    Guard идемпотентности: если bundle уже 1 блок v2 → 409 already_finished.
    """
    import asyncio
    import json
    import re
    import shutil
    from datetime import datetime, timedelta

    def _blocking_work():
        ca_dir = shared.active_output_dir() / "ca"
        ca_crt = ca_dir / "ca.crt"
        ca_v2_key = ca_dir / "ca_v2.key"
        rotation_state = ca_dir / "rotation-state.json"

        if not ca_crt.exists():
            raise HTTPException(status_code=404, detail="CA not found")

        # Guard идемпотентности: bundle уже одноблочный → ротация завершена.
        # ПРОВЕРЯЕТСЯ ДО гарда ca_v2_key: после первого finish ca_v2.key уже
        # перемещён в ca.key, и гард ключа дал бы 400 вместо 409 already_finished.
        with open(ca_crt) as f:
            pem_count = f.read().count("BEGIN NEBULA CERTIFICATE")
        if pem_count == 1:
            raise HTTPException(status_code=409, detail="Rotation already finished")

        if not ca_v2_key.exists():
            raise HTTPException(status_code=400, detail="CA v2 key not found")

        # Проверка: certs-фаза завершена?
        if not rotation_state.exists():
            raise HTTPException(status_code=409, detail="Certs phase not completed. Run phase=certs first.")
        with open(rotation_state) as f:
            state = json.load(f)
        if state.get("certs_completed") is not True:
            raise HTTPException(status_code=409, detail="Certs phase not completed. Run phase=certs first.")

        # Шаг 1: извлекаем v2-блок из bundle
        with open(ca_crt) as f:
            bundle = f.read()

        # v2 = ПОСЛЕДНИЙ полный PEM-блок (bundle = v1 + v2). split по BEGIN даёт
        # blocks[1] = ТЕЛО ПЕРВОГО (v1) блока — старый сертификат; regex на пары
        # BEGIN...END берёт именно последний блок.
        pairs = re.findall(
            r"-----BEGIN NEBULA CERTIFICATE-----.*?-----END NEBULA CERTIFICATE-----",
            bundle,
            re.DOTALL,
        )
        if len(pairs) < 2:
            raise HTTPException(status_code=500, detail="Bundle corrupted: expected 2 PEM blocks")

        v2_block = pairs[-1] + "\n"

        # Шаг 2: записываем bundle только с v2
        from config.server_config import atomic_write_text

        atomic_write_text(ca_crt, v2_block)

        # Шаг 3: ротируем ключи
        ca_key = ca_dir / "ca.key"
        ca_v1_key_bak = ca_dir / "ca_v1.key.bak"

        if ca_key.exists():
            shutil.move(str(ca_key), str(ca_v1_key_bak))

        shutil.move(str(ca_v2_key), str(ca_key))

        # Шаг 4: запись rotation-state с таймером автоудаления (D2: 10 дней)
        cleanup_after = datetime.now(UTC) + timedelta(days=10)
        state["finished"] = True
        state["bak_cleanup_after"] = cleanup_after.isoformat()
        with open(rotation_state, "w") as f:
            json.dump(state, f)

        return {
            "ok": True,
            "finished": True,
            "message": "CA rotation finished. Old CA removed from bundle. .bak files will be cleaned up after 10 days.",
            "bak_cleanup_after": cleanup_after.isoformat(),
        }

    result = await asyncio.to_thread(_blocking_work)
    return result
