#!/usr/bin/env bash
# ==============================================================================
# 03_extract_cirrus_firmware.sh
# Extractor universal de los 5 archivos de audio Cirrus Logic CS35L56 (103c:8e6a)
# hacia ./extracted_local/firmware_cirrus/ con verificacion SHA-256.
#
# Nota: Este repositorio ya incluye los 5 binarios redistribuibles verificados en
# firmware/cirrus/103c8e6a/, por lo que ejecutar este script es OPCIONAL (util si
# deseas re-extraerlos desde un USB de HP Cloud Recovery tras borrar Windows, o
# desde una nueva version del driver OEM de HP).
#
# Fuentes soportadas:
#   1. USB creado con HP Cloud Recovery (PRELOAD/BASE*.SWM o *.WIM, sin instalar Windows):
#        bash scripts/03_extract_cirrus_firmware.sh --from-recovery-usb /run/media/$USER/HP_RECOVERY
#   2. Carpeta de Windows montada, respaldo descomprimido o paquete DriverStore:
#        bash scripts/03_extract_cirrus_firmware.sh --from-dir /ruta/a/DriverStore_o_SWSetup
#   3. Particion Windows aun presente en el SSD NVMe interno (BitLocker / NTFS):
#        sudo bash scripts/03_extract_cirrus_firmware.sh --from-nvme
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${REPO_ROOT}/extracted_local/firmware_cirrus"
PINS_JSON="${REPO_ROOT}/pins/hp-8e6a-audio-firmware.json"

MODE=""
SRC_PATH=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --from-recovery-usb)
            MODE="recovery-usb"
            SRC_PATH="${2:-}"
            shift 2
            ;;
        --from-dir)
            MODE="dir"
            SRC_PATH="${2:-}"
            shift 2
            ;;
        --from-nvme)
            MODE="nvme"
            shift
            ;;
        -h|--help)
            sed -n '2,23p' "$0" | sed 's/^# \?//'
            exit 0
            ;;
        *)
            echo "[ERROR] Argumento desconocido: $1 (usa --help)" >&2
            exit 1
            ;;
    esac
done

if [[ -z "${MODE}" ]]; then
    MODE="nvme"
fi

if [[ "${MODE}" == "nvme" ]]; then
    exec bash "${REPO_ROOT}/scripts/00_extract_factory_firmware.sh"
fi

if [[ -z "${SRC_PATH}" || ! -d "${SRC_PATH}" ]]; then
    echo "[ERROR] Debes indicar un directorio valido existente: '${SRC_PATH}'" >&2
    exit 1
fi

TMP_WORK="$(mktemp -d /tmp/hp_8e6a_fw_extract.XXXXXX)"
trap 'rm -rf "${TMP_WORK}"' EXIT

SEARCH_ROOT="${SRC_PATH}"

if [[ "${MODE}" == "recovery-usb" ]]; then
    if ! command -v wimlib-imagex >/dev/null 2>&1; then
        echo "Instalando 'wimtools' para leer archivos .SWM/.WIM de HP Cloud Recovery..."
        sudo apt-get update -y && sudo apt-get install -y wimtools
    fi

    SWM_MAIN=""
    for cand in "${SRC_PATH}/PRELOAD/BASE.SWM" "${SRC_PATH}/preload/base.swm" "${SRC_PATH}/sources/install.wim" "${SRC_PATH}/sources/install.swm"; do
        if [[ -f "${cand}" ]]; then
            SWM_MAIN="${cand}"
            break
        fi
    done

    if [[ -z "${SWM_MAIN}" ]]; then
        SWM_MAIN="$(find "${SRC_PATH}" -maxdepth 3 \( -iname "base.swm" -o -iname "install.wim" -o -iname "install.swm" \) | head -n 1 || true)"
    fi
    if [[ -z "${SWM_MAIN}" ]]; then
        echo "[ERROR] No se encontro PRELOAD/BASE.SWM ni install.wim dentro de ${SRC_PATH}." >&2
        exit 1
    fi

    SWM_DIR="$(dirname "${SWM_MAIN}")"
    SWM_GLOB="${SWM_DIR}/BASE*.SWM"
    REF_ARGS=()
    if compgen -G "${SWM_GLOB}" >/dev/null; then
        REF_ARGS=(--ref="${SWM_GLOB}")
    fi

    echo "Buscando paquete Cirrus 8E6A dentro de ${SWM_MAIN} (solo lectura)..."
    REL_PATHS="$(wimlib-imagex dir "${SWM_MAIN}" 1 "${REF_ARGS[@]}" 2>/dev/null | grep -iE "xucsmeext_8e6a.*(\.wmfw|\.bin)$|35l56.*\.wmfw$|8e6a_(rw_l0u0|lw_l0u1|lt_l0u2|rt_l0u3)\.bin$" || true)"
    if [[ -z "${REL_PATHS}" ]]; then
        echo "[ERROR] No se encontraron archivos CS35L56 (8E6A) dentro de la imagen WIM/SWM." >&2
        exit 1
    fi

    while IFS= read -r wpath; do
        [[ -z "${wpath}" ]] && continue
        wimlib-imagex extract "${SWM_MAIN}" 1 "${wpath}" "${REF_ARGS[@]}" \
            --dest-dir="${TMP_WORK}" --no-acls --no-attributes >/dev/null
    done <<< "${REL_PATHS}"
    SEARCH_ROOT="${TMP_WORK}"
fi

WMFW_FILE="$(find "${SEARCH_ROOT}" -type f \( -iname "*35l56*.wmfw" -o -iname "cs35l56-b0-dsp1-misc-103c8e6a.wmfw" \) | head -n 1 || true)"
RW_BIN="$(find "${SEARCH_ROOT}" -type f \( -iname "*8e6a*rw*l0u0*.bin" -o -iname "*103c8e6a-amp1.bin" \) | head -n 1 || true)"
LW_BIN="$(find "${SEARCH_ROOT}" -type f \( -iname "*8e6a*lw*l0u1*.bin" -o -iname "*103c8e6a-amp2.bin" \) | head -n 1 || true)"
LT_BIN="$(find "${SEARCH_ROOT}" -type f \( -iname "*8e6a*lt*l0u2*.bin" -o -iname "*103c8e6a-amp3.bin" \) | head -n 1 || true)"
RT_BIN="$(find "${SEARCH_ROOT}" -type f \( -iname "*8e6a*rt*l0u3*.bin" -o -iname "*103c8e6a-amp4.bin" \) | head -n 1 || true)"

if [[ -z "${WMFW_FILE}" || -z "${RW_BIN}" || -z "${LW_BIN}" || -z "${LT_BIN}" || -z "${RT_BIN}" ]]; then
    echo "[ERROR] No se encontraron los 5 archivos CS35L56 (8E6A) en ${SEARCH_ROOT}." >&2
    exit 1
fi

mkdir -p "${OUT_DIR}"
install -m 0644 "${WMFW_FILE}" "${OUT_DIR}/cs35l56-b0-dsp1-misc-103c8e6a.wmfw"
install -m 0644 "${RW_BIN}"    "${OUT_DIR}/cs35l56-b0-dsp1-misc-103c8e6a-amp1.bin"
install -m 0644 "${LW_BIN}"    "${OUT_DIR}/cs35l56-b0-dsp1-misc-103c8e6a-amp2.bin"
install -m 0644 "${LT_BIN}"    "${OUT_DIR}/cs35l56-b0-dsp1-misc-103c8e6a-amp3.bin"
install -m 0644 "${RT_BIN}"    "${OUT_DIR}/cs35l56-b0-dsp1-misc-103c8e6a-amp4.bin"

python3 - "${OUT_DIR}" "${PINS_JSON}" << 'PY'
import hashlib, json, sys
from pathlib import Path

out_dir = Path(sys.argv[1])
pins = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
for item in pins["files"]:
    p = out_dir / item["linux_primary_name"]
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    match = "COINCIDE CON REFERENCIA F.07 (v3.13.5)" if sha == item["sha256"] else "NUEVA REVISION DETECTADA"
    print(f"  [OK] {p.name} ({p.stat().st_size} bytes) | sha256={sha[:16]}... -> {match}")
PY

echo ""
echo "[OK] Firmwares extraidos en: ${OUT_DIR}"
echo "     Ahora puedes instalarlos con: sudo bash scripts/02_install_ubuntu_hp_8e6a.sh"
