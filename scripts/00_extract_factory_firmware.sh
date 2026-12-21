#!/usr/bin/env bash
# ==============================================================================
# 00_extract_factory_firmware.sh
# Extrae en modo ESTRICTAMENTE SOLO-LECTURA desde el Live USB de Ubuntu 26.04:
#   1. Firmwares DSP Cirrus Logic CS35L56 (103c:8e6a) desde Windows DriverStore
#      usando la Clear Key de BitLocker (o NTFS directo / clave de recuperacion)
#   2. Herramientas UEFI /EFI/HP (F2 HP Diagnostics y BIOS Update)
#   3. Respaldo de EXPOSED_DISP_FRM y tablas ACPI originales (.dat/.dsl)
#
# Los binarios extraidos se guardan en ./extracted_local/ (ignorado por .gitignore
# para no subir nunca firmware propietario ni numeros de serie a GitHub).
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    exec sudo bash "$0" "$@"
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${REPO_ROOT}/extracted_local"
CIRRUS_OUT="${OUT_DIR}/firmware_cirrus"
EFI_OUT="${OUT_DIR}/efi_hp"
ACPI_OUT="${OUT_DIR}/acpi_orig"
WORK_MNT="$(mktemp -d /tmp/hp_8e6a_extract.XXXXXX)"

cleanup() {
    set +e
    umount "${WORK_MNT}/win" 2>/dev/null || true
    umount "${WORK_MNT}/bl" 2>/dev/null || true
    umount "${WORK_MNT}/esp" 2>/dev/null || true
    rm -rf "${WORK_MNT}" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "${CIRRUS_OUT}" "${EFI_OUT}" "${ACPI_OUT}" "${WORK_MNT}"/{win,bl,esp}

echo "=== [1/4] Verificando herramientas (dislocker, acpica-tools) ==="
if ! command -v dislocker >/dev/null 2>&1 || ! command -v acpidump >/dev/null 2>&1 || ! command -v iasl >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y dislocker acpica-tools ntfs-3g zstd
fi

echo "=== [2/4] Respaldando tablas ACPI y variable UEFI EXPOSED_DISP_FRM ==="
(
    cd "${ACPI_OUT}"
    acpidump -b >/dev/null 2>&1 || true
    for f in *.dat; do
        [[ -f "$f" ]] && iasl -d "$f" >/dev/null 2>&1 || true
    done
)
EFIVAR_DISP="/sys/firmware/efi/efivars/EXPOSED_DISP_FRM-4b086294-0740-4f71-a7b5-85a329c7ec5f"
if [[ -f "${EFIVAR_DISP}" ]]; then
    cat "${EFIVAR_DISP}" > "${OUT_DIR}/EXPOSED_DISP_FRM_ORIGINAL.bin"
fi

echo "=== [3/4] Extrayendo /EFI/HP desde la particion EFI del SSD NVMe ==="
NVME_DISK="/dev/nvme0n1"
if [[ ! -b "${NVME_DISK}" ]]; then
    echo "[ERROR] No se encontro ${NVME_DISK}."
    exit 1
fi

for p in "${NVME_DISK}"p*; do
    [[ -b "$p" ]] || continue
    FST="$(blkid -s TYPE -o value "$p" 2>/dev/null || true)"
    if [[ "${FST}" == "vfat" ]]; then
        if mount -o ro "$p" "${WORK_MNT}/esp"; then
            if [[ -d "${WORK_MNT}/esp/EFI/HP" ]]; then
                mkdir -p "${EFI_OUT}/EFI"
                cp -r "${WORK_MNT}/esp/EFI/HP" "${EFI_OUT}/EFI/"
                echo "  -> /EFI/HP respaldado desde $p."
            fi
            umount "${WORK_MNT}/esp"
        fi
    fi
done

echo "=== [4/4] Extrayendo firmwares de audio Cirrus CS35L56 (103c:8e6a) desde Windows ==="
FOUND_FW=0
for p in "${NVME_DISK}"p*; do
    [[ -b "$p" ]] || continue
    FST="$(blkid -s TYPE -o value "$p" 2>/dev/null || true)"
    OPENED=0
    if [[ "${FST}" == "BitLocker" ]] || dd if="$p" bs=1 count=8 skip=3 2>/dev/null | grep -q -- '-FVE-FS-'; then
        if [[ -n "${RECOVERY_KEY:-}" ]]; then
            dislocker -r -V "$p" -p"${RECOVERY_KEY}" -- "${WORK_MNT}/bl" >/dev/null 2>&1 && OPENED=1 || true
        else
            dislocker -r -V "$p" -c -- "${WORK_MNT}/bl" >/dev/null 2>&1 && OPENED=1 || true
        fi
        if (( OPENED == 1 )); then
            mount -t ntfs3 -o ro,loop "${WORK_MNT}/bl/dislocker-file" "${WORK_MNT}/win" 2>/dev/null || \
            mount -t ntfs-3g -o ro,loop "${WORK_MNT}/bl/dislocker-file" "${WORK_MNT}/win"
        fi
    elif [[ "${FST}" == "ntfs" ]]; then
        if mount -t ntfs3 -o ro "$p" "${WORK_MNT}/win" 2>/dev/null || mount -t ntfs-3g -o ro "$p" "${WORK_MNT}/win" 2>/dev/null; then
            OPENED=1
        fi
    fi

    if (( OPENED == 1 )); then
        DS="${WORK_MNT}/win/Windows/System32/DriverStore/FileRepository"
        if [[ -d "${DS}" ]]; then
            WMFW_FILE="$(find "${DS}" -iname "*35l56*.wmfw" | head -n1 || true)"
            RW_BIN="$(find "${DS}" -iname "*8e6a*rw*l0u0*.bin" | head -n1 || true)"
            LW_BIN="$(find "${DS}" -iname "*8e6a*lw*l0u1*.bin" | head -n1 || true)"
            LT_BIN="$(find "${DS}" -iname "*8e6a*lt*l0u2*.bin" | head -n1 || true)"
            RT_BIN="$(find "${DS}" -iname "*8e6a*rt*l0u3*.bin" | head -n1 || true)"

            if [[ -n "${WMFW_FILE}" && -n "${RW_BIN}" && -n "${LW_BIN}" && -n "${LT_BIN}" && -n "${RT_BIN}" ]]; then
                cp "${WMFW_FILE}" "${CIRRUS_OUT}/cs35l56-b0-dsp1-misc-103c8e6a.wmfw"
                cp "${RW_BIN}"    "${CIRRUS_OUT}/cs35l56-b0-dsp1-misc-103c8e6a-amp1.bin"
                cp "${LW_BIN}"    "${CIRRUS_OUT}/cs35l56-b0-dsp1-misc-103c8e6a-amp2.bin"
                cp "${LT_BIN}"    "${CIRRUS_OUT}/cs35l56-b0-dsp1-misc-103c8e6a-amp3.bin"
                cp "${RT_BIN}"    "${CIRRUS_OUT}/cs35l56-b0-dsp1-misc-103c8e6a-amp4.bin"
                FOUND_FW=1
                echo "  -> Extraidos con exito el DSP .wmfw y los 4 binarios de calibracion CS35L56 (8E6A)."
            fi
        fi
        umount "${WORK_MNT}/win" 2>/dev/null || true
        umount "${WORK_MNT}/bl" 2>/dev/null || true
        (( FOUND_FW == 1 )) && break
    fi
done

sync
if (( FOUND_FW == 0 )); then
    echo "[AVISO] No se pudieron extraer los firmwares CS35L56. Si ya iniciaste Windows con cuenta Microsoft,"
    echo "        pasa tu clave BitLocker: sudo RECOVERY_KEY='XXXXXX-...' bash $0"
    exit 1
fi

echo ""
echo "[OK] Extraccion completada en: ${OUT_DIR}"
ls -lh "${CIRRUS_OUT}"
