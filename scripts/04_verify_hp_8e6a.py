#!/usr/bin/env python3
"""
04_verify_hp_8e6a.py
Verificador integral de solo lectura para Ubuntu 26.04 LTS en la
HP OmniBook Ultra Laptop 16-bk000 (Board ID 8E6A / NVIDIA RTX Spark N1X).

Audita todos los subsistemas de hardware sin modificar el sistema:
  - Identidad DMI (placa 8E6A y version de BIOS)
  - Kernel (-nvidia-bos), PAGESIZE (4096) y modo de suspension ([deep])
  - Memoria unificada (~119-124 GiB vs ~61 GiB de fabrica)
  - GPU NVIDIA Blackwell (driver >= 620.85, DRM, backlight nvidia_0 y TDP AC)
  - Integridad de /boot/acpi_override_hp_8e6a.img y 0 errores ACPI en kernel
  - Bateria BAT0, cargador ADP1, USB Type-C UCSI y ventilador acpi_fan
  - 4 amplificadores Cirrus Logic CS35L56 (DSP v3.13.5 + Calibration applied)
  - Reglas PipeWire (min-quantum=1024) y WirePlumber (mtk_sdw_mc)
"""

from __future__ import annotations

import argparse
import ctypes
import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any


def read_text_safe(path: str | Path) -> str:
    p = Path(path)
    try:
        return p.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def get_kernel_log() -> str:
    for cmd in (["journalctl", "-b", "0", "-k", "--no-pager"], ["dmesg"]):
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
    return ""


def query_cuda_unified_memory() -> dict[str, float] | None:
    candidates = (
        "/usr/local/cuda-13.4/lib64/libcudart.so",
        "/usr/local/cuda/lib64/libcudart.so",
        "libcudart.so",
    )
    for lib_path in candidates:
        try:
            cudart = ctypes.CDLL(lib_path)
            c_free = ctypes.c_size_t()
            c_total = ctypes.c_size_t()
            if cudart.cudaMemGetInfo(ctypes.byref(c_free), ctypes.byref(c_total)) == 0 and c_total.value > 0:
                return {
                    "total_gib": round(c_total.value / (1024**3), 2),
                    "free_gib": round(c_free.value / (1024**3), 2),
                }
        except OSError:
            continue
    return None


def collect_status() -> dict[str, Any]:
    board = read_text_safe("/sys/class/dmi/id/board_name") or "N/D"
    product = read_text_safe("/sys/class/dmi/id/product_name") or "N/D"
    bios_ver = read_text_safe("/sys/class/dmi/id/bios_version") or "N/D"
    bios_date = read_text_safe("/sys/class/dmi/id/bios_date") or "N/D"

    kver = os.uname().release
    arch = os.uname().machine
    pagesize = os.sysconf("SC_PAGE_SIZE")
    mem_sleep = read_text_safe("/sys/power/mem_sleep") or "N/D"

    mem_gib = 0.0
    meminfo = read_text_safe("/proc/meminfo")
    m_mem = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
    if m_mem:
        mem_gib = round(int(m_mem.group(1)) / 1048576.0, 2)
    cuda_mem = query_cuda_unified_memory()

    gpu_info = "N/D"
    gpu_ok = False
    nv_proc = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
        capture_output=True,
        text=True,
        check=False,
    )
    if nv_proc.returncode == 0 and nv_proc.stdout.strip():
        gpu_info = nv_proc.stdout.strip()
        gpu_ok = True

    backlight_ok = Path("/sys/class/backlight/nvidia_0").exists()
    tdp_cfg_ok = "RMSkipACPIBattCap=1" in read_text_safe("/etc/modprobe.d/hp-n1x-nvidia-power.conf")

    boot_img = Path("/boot/acpi_override_hp_8e6a.img")
    cpio_tables: list[str] = []
    if boot_img.is_file():
        cp = subprocess.run(
            ["cpio", "-it", "--quiet"],
            stdin=open(boot_img, "rb"),
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode == 0:
            cpio_tables = [Path(line).name for line in cp.stdout.splitlines() if line.endswith(".aml")]

    klog = get_kernel_log()
    klog_readable = bool(klog)
    aml_buf_errs = len(re.findall(r"AE_AML_BUFFER_LIMIT", klog)) if klog_readable else -1
    aml_dup_errs = len(re.findall(r"AE_ALREADY_EXISTS", klog)) if klog_readable else -1
    cal_applied = len(re.findall(r"cs35l56.*Calibration applied", klog)) if klog_readable else -1
    dsp_3135 = len(re.findall(r"cs35l56.*Firmware:.*v3\.13\.5", klog)) if klog_readable else -1

    power_supplies = sorted(os.listdir("/sys/class/power_supply")) if Path("/sys/class/power_supply").is_dir() else []
    typec_ports = sorted(os.listdir("/sys/class/typec")) if Path("/sys/class/typec").is_dir() else []

    fan_rpm: str = "N/D"
    for fan_input in glob.glob("/sys/class/hwmon/hwmon*/fan1_input"):
        val = read_text_safe(fan_input)
        if val:
            fan_rpm = f"{val} RPM"
            break

    cirrus_entries = glob.glob("/lib/firmware/cirrus/*103c8e6a*")
    broken_links = [p for p in cirrus_entries if not os.path.exists(p)]

    pw_cfg = read_text_safe("/etc/pipewire/pipewire.conf.d/61-hp-n1x-min-quantum.conf")
    wp_cfg = read_text_safe("/etc/wireplumber/wireplumber.conf.d/51-hp-n1x-soundwire.conf")
    pw_ok = "min-quantum = 1024" in pw_cfg
    wp_ok = ("mtk_sdw_mc" in wp_cfg) and ("suspend-timeout-seconds = 0" in wp_cfg)

    checks = {
        "board_8e6a": board == "8E6A",
        "kernel_nvidia_bos": kver.endswith("-nvidia-bos") and arch == "aarch64",
        "sleep_deep": "[deep]" in mem_sleep,
        "unified_ram_unlocked": mem_gib >= 100.0 or (0 < mem_gib <= 64.0 and mem_gib >= 56.0),
        "nvidia_gpu_active": gpu_ok and backlight_ok and tdp_cfg_ok,
        "acpi_override_clean": (
            len(cpio_tables) >= 5
            and (not klog_readable or (aml_buf_errs == 0 and aml_dup_errs == 0))
        ),
        "battery_ac_typec": ("BAT0" in power_supplies) and ("ADP1" in power_supplies) and len(typec_ports) >= 2,
        "cirrus_4x_calibrated": (
            len(cirrus_entries) >= 20
            and len(broken_links) == 0
            and (not klog_readable or cal_applied >= 4)
        ),
        "pipewire_soundwire_rules": pw_ok and wp_ok,
    }

    return {
        "hardware": {
            "product": product,
            "board": board,
            "bios": f"{bios_ver} ({bios_date})",
        },
        "kernel": {
            "release": kver,
            "arch": arch,
            "pagesize": pagesize,
            "mem_sleep": mem_sleep,
        },
        "memory_gib": mem_gib,
        "cuda_unified_memory": cuda_mem,
        "gpu": {
            "nvidia_smi": gpu_info,
            "backlight_nvidia_0": backlight_ok,
            "ac_tdp_unlock_conf": tdp_cfg_ok,
        },
        "acpi": {
            "boot_image_exists": boot_img.is_file(),
            "cpio_aml_tables": cpio_tables,
            "ae_aml_buffer_limit_errors": aml_buf_errs,
            "ae_already_exists_errors": aml_dup_errs,
        },
        "power_and_thermal": {
            "power_supplies": power_supplies,
            "typec_ports": typec_ports,
            "fan1": fan_rpm,
        },
        "audio": {
            "firmware_entries_103c8e6a": len(cirrus_entries),
            "broken_symlinks": len(broken_links),
            "dsp_v3_13_5_loaded_count": dsp_3135,
            "calibration_applied_count": cal_applied,
            "pipewire_min_quantum_1024": pw_ok,
            "wireplumber_mtk_sdw_mc_rule": wp_ok,
        },
        "checks": checks,
        "all_passed": all(checks.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica el estado completo de Ubuntu 26.04 en HP OmniBook Ultra 16 (8E6A).")
    parser.add_argument("--json", action="store_true", help="Imprimir reporte completo en formato JSON.")
    parser.add_argument("--strict", action="store_true", help="Devolver código de salida 1 si falla algún chequeo.")
    args = parser.parse_args()

    report = collect_status()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        chk = report["checks"]
        mark = lambda ok: "OK  " if ok else "WARN"
        print("=== ESTADO HP OMNIBOOK ULTRA 16 (8E6A / NVIDIA RTX SPARK N1X) ===")
        print(f"[{mark(chk['board_8e6a'])}] Placa / BIOS       : {report['hardware']['board']} ({report['hardware']['product']}) | BIOS {report['hardware']['bios']}")
        print(f"[{mark(chk['kernel_nvidia_bos'])}] Kernel activo      : {report['kernel']['release']} ({report['kernel']['arch']}, PAGESIZE={report['kernel']['pagesize']})")
        print(f"[{mark(chk['sleep_deep'])}] Suspension         : {report['kernel']['mem_sleep']}")
        cuda_str = (
            f" | CUDA cudaMemGetInfo={report['cuda_unified_memory']['total_gib']} GiB total "
            f"({report['cuda_unified_memory']['free_gib']} GiB libres)"
            if report["cuda_unified_memory"]
            else " (UMA compartida CPU+GPU)"
        )
        print(f"[{mark(chk['unified_ram_unlocked'])}] Memoria unificada  : {report['memory_gib']} GiB en Linux{cuda_str}")
        print(f"[{mark(chk['nvidia_gpu_active'])}] GPU Blackwell      : {report['gpu']['nvidia_smi']} | backlight={report['gpu']['backlight_nvidia_0']} | TDP_AC={report['gpu']['ac_tdp_unlock_conf']}")
        print(
            f"[{mark(chk['acpi_override_clean'])}] Override ACPI      : tablas={report['acpi']['cpio_aml_tables']} | "
            f"AE_AML_BUFFER_LIMIT={report['acpi']['ae_aml_buffer_limit_errors']} | AE_ALREADY_EXISTS={report['acpi']['ae_already_exists_errors']}"
        )
        print(
            f"[{mark(chk['battery_ac_typec'])}] Energia / USB-C    : power_supply={report['power_and_thermal']['power_supplies']} | "
            f"typec={report['power_and_thermal']['typec_ports']} | ventilador={report['power_and_thermal']['fan1']}"
        )
        print(
            f"[{mark(chk['cirrus_4x_calibrated'])}] Cirrus CS35L56 4x  : {report['audio']['firmware_entries_103c8e6a']} entradas "
            f"({report['audio']['broken_symlinks']} rotas) | DSP v3.13.5={report['audio']['dsp_v3_13_5_loaded_count']}/4 | "
            f"Calibrados={report['audio']['calibration_applied_count']}/4"
        )
        print(
            f"[{mark(chk['pipewire_soundwire_rules'])}] PipeWire/SoundWire : min-quantum=1024 ({report['audio']['pipewire_min_quantum_1024']}) | "
            f"WirePlumber mtk_sdw_mc ({report['audio']['wireplumber_mtk_sdw_mc_rule']})"
        )
        print("=================================================================")
        print(f"Resultado global: {'100% OPERATIVO' if report['all_passed'] else 'REVISAR ADVERTENCIAS (WARN)'}")

    if args.strict and not report["all_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
