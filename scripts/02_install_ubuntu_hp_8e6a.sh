#!/usr/bin/env bash
# ==============================================================================
# 02_install_ubuntu_hp_8e6a.sh
# Configuracion integral post-instalacion para Ubuntu 26.04 LTS en:
#   HP OmniBook Ultra Laptop 16-bk000 (Board ID 8E6A) — NVIDIA RTX Spark N1X
#
# Ejecuta en una sola pasada:
#   1. Restaura /boot/efi/EFI/HP desde ./extracted_local/ (mantiene F2 HP UEFI)
#   2. Configura ppa:canonical-nvidia/rtx-spark + kernel linux-nvidia-bos +
#      driver NVIDIA >= 620.85.02 + hwe-rtx-spark-meta + alsa-ucm-conf
#   3. Habilita TDP completo en AC (RMSkipACPIBattCap=1) y reduce la reserva de
#      memoria de pantalla de ~64 GiB a 4 GiB (~122-124 GiB RAM unificada libre)
#   4. Instala los firmwares Cirrus Logic CS35L56 (103c:8e6a) extraidos por el
#      usuario en ./extracted_local/firmware_cirrus/
#   5. Compila dinamicamente el override ACPI (DSDT: FFA0.RBUF + BAT0._BST;
#      SSDT4: _SUB 103C8E6A en SWD2..SWD5) adaptado a la BIOS activa y lo
#      registra en GRUB_EARLY_INITRD_LINUX_CUSTOM
#   6. Configura PipeWire y WirePlumber para evitar cortes en SoundWire MT8901
#
# Opciones:
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh                 -> Instalar todo
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --status        -> Ver estado
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --uninstall-acpi -> Quitar override ACPI
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    exec sudo bash "$0" "$@"
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXTRACTED="${REPO_ROOT}/extracted_local"
BOOT_IMG="/boot/acpi_override_hp_8e6a.img"
GRUB_ACPI_CFG="/etc/default/grub.d/95-hp-8e6a-acpi-override.cfg"
CIRRUS_DST="/lib/firmware/cirrus"
EFIVAR_DISP="/sys/firmware/efi/efivars/EXPOSED_DISP_FRM-4b086294-0740-4f71-a7b5-85a329c7ec5f"

if [[ "${1:-}" == "--status" ]]; then
    echo "=== ESTADO HP OMNIBOOK ULTRA 16 (8E6A / RTX SPARK N1X) ==="
    echo "Placa / BIOS       : $(cat /sys/class/dmi/id/board_name 2>/dev/null || echo N/D) / $(cat /sys/class/dmi/id/bios_version 2>/dev/null || echo N/D)"
    echo "Kernel activo      : $(uname -r) (PAGESIZE=$(getconf PAGESIZE))"
    echo "Memoria visible    : $(awk '/^MemTotal:/ {printf "%.2f GiB", $2/1048576}' /proc/meminfo)"
    echo "Suspension         : $(cat /sys/power/mem_sleep 2>/dev/null || echo N/D)"
    echo "Driver NVIDIA      : $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null || echo N/D)"
    echo "Override ACPI      : $([[ -f "${BOOT_IMG}" ]] && echo "ACTIVO (${BOOT_IMG})" || echo "INACTIVO")"
    echo "Bateria / AC       : $(ls /sys/class/power_supply/ 2>/dev/null | tr '\n' ' ' || echo vacio)"
    echo "USB Type-C UCSI    : $(ls /sys/class/typec/ 2>/dev/null | tr '\n' ' ' || echo vacio)"
    echo "Firmwares Cirrus   : $(ls "${CIRRUS_DST}"/*103c8e6a* 2>/dev/null | wc -l) archivos"
    echo "Errores FFA0 dmesg : $(dmesg | grep -c "AE_AML_BUFFER_LIMIT" || true)"
    echo "CS35L56 calibrados : $(dmesg | grep -c "Calibration applied" || true)"
    if [[ -x /usr/local/sbin/nvidia-display-carveout ]]; then
        /usr/local/sbin/nvidia-display-carveout --get-display-carveout || true
    fi
    exit 0
fi

if [[ "${1:-}" == "--uninstall-acpi" ]]; then
    rm -f "${BOOT_IMG}" "${GRUB_ACPI_CFG}"
    update-grub || true
    echo "[OK] Override ACPI eliminado. Reinicia para usar las tablas ACPI nativas de la BIOS."
    exit 0
fi

if grep -q " /cdrom " /proc/mounts || [[ -d /rofs ]]; then
    echo "[ERROR] Estas en el entorno Live USB. Ejecuta primero scripts/00_extract_factory_firmware.sh,"
    echo "        instala Ubuntu en el SSD NVMe, reinicia en el SSD y ejecuta este script."
    exit 1
fi

echo "=== [1/6] Restaurando /boot/efi/EFI/HP (si fue extraido previamente) ==="
if [[ -d "${EXTRACTED}/efi_hp/EFI/HP" && -d /boot/efi/EFI && ! -d /boot/efi/EFI/HP ]]; then
    cp -r "${EXTRACTED}/efi_hp/EFI/HP" /boot/efi/EFI/
    echo "  -> /boot/efi/EFI/HP restaurado."
fi

echo "=== [2/6] Actualizando stack oficial Canonical/NVIDIA RTX Spark ==="
if [[ -f /etc/apt/sources.list.d/ubuntu.sources ]] && ! grep -q "multiverse" /etc/apt/sources.list.d/ubuntu.sources; then
    sed -i 's/^Components:.*/Components: main restricted universe multiverse/' /etc/apt/sources.list.d/ubuntu.sources
fi
DEBIAN_FRONTEND=noninteractive apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y software-properties-common curl git acpica-tools cpio zstd nvme-cli efibootmgr lm-sensors
if ! grep -Rqs "canonical-nvidia/rtx-spark" /etc/apt/sources.list /etc/apt/sources.list.d/ 2>/dev/null; then
    add-apt-repository -y ppa:canonical-nvidia/rtx-spark
fi
DEBIAN_FRONTEND=noninteractive apt-get update
DEBIAN_FRONTEND=noninteractive apt-get full-upgrade -y
DEBIAN_FRONTEND=noninteractive apt-get install -y hwe-rtx-spark-meta

echo "=== [3/6] Configurando GRUB (5s), TDP GPU AC (RMSkipACPIBattCap=1) y RAM Unificada (4 GiB carveout) ==="
install -d /etc/default/grub.d /etc/modprobe.d
cat > /etc/default/grub.d/90-hp-n1x-rescue-menu.cfg << 'EOF'
GRUB_TIMEOUT_STYLE=menu
GRUB_TIMEOUT=5
EOF

cat > /etc/modprobe.d/hp-n1x-nvidia-power.conf << 'EOF'
options nvidia NVreg_RegistryDwords="RMSkipACPIBattCap=1"
EOF

if [[ ! -x /usr/local/sbin/nvidia-display-carveout ]]; then
    TMP_U="$(mktemp -d)"
    if git clone --depth 1 https://github.com/NVIDIA/nvidia-linux-utils.git "${TMP_U}/u" >/dev/null 2>&1; then
        install -m 0755 "${TMP_U}/u/nvidia-display-carveout/nvidia-display-carveout.sh" /usr/local/sbin/nvidia-display-carveout
    fi
    rm -rf "${TMP_U}"
fi

if [[ -x /usr/local/sbin/nvidia-display-carveout && -f "${EFIVAR_DISP}" ]]; then
    [[ ! -f /root/EXPOSED_DISP_FRM.factory.bak ]] && cat "${EFIVAR_DISP}" > /root/EXPOSED_DISP_FRM.factory.bak
    /usr/local/sbin/nvidia-display-carveout --set-display-carveout 4096 || true
fi

echo "=== [4/6] Instalando firmwares Cirrus Logic CS35L56 (103c:8e6a) ==="
if [[ -f "${EXTRACTED}/firmware_cirrus/cs35l56-b0-dsp1-misc-103c8e6a.wmfw" ]]; then
    install -d "${CIRRUS_DST}"
    install -m 0644 "${EXTRACTED}/firmware_cirrus/cs35l56-b0-dsp1-misc-103c8e6a.wmfw" "${CIRRUS_DST}/cs35l56-b0-dsp1-misc-103c8e6a.wmfw"
    ln -sf cs35l56-b0-dsp1-misc-103c8e6a.wmfw "${CIRRUS_DST}/cs35l56-b0-dsp1-misc-103c8e6a-spkid0.wmfw"
    ln -sf cs35l56-b0-dsp1-misc-103c8e6a.wmfw "${CIRRUS_DST}/cs35l56-b0-030404-dsp1-misc-103c8e6a.wmfw"
    ln -sf cs35l56-b0-dsp1-misc-103c8e6a.wmfw "${CIRRUS_DST}/cs35l56-b0-030404-dsp1-misc-103c8e6a-spkid0.wmfw"
    for idx in 1 2 3 4; do
        install -m 0644 "${EXTRACTED}/firmware_cirrus/cs35l56-b0-dsp1-misc-103c8e6a-amp${idx}.bin" \
            "${CIRRUS_DST}/cs35l56-b0-dsp1-misc-103c8e6a-amp${idx}.bin"
        ln -sf "cs35l56-b0-dsp1-misc-103c8e6a-amp${idx}.bin" "${CIRRUS_DST}/cs35l56-b0-dsp1-misc-103c8e6a-spkid0-amp${idx}.bin"
        ln -sf "cs35l56-b0-dsp1-misc-103c8e6a-amp${idx}.bin" "${CIRRUS_DST}/cs35l56-b0-030404-dsp1-misc-103c8e6a-amp${idx}.bin"
        ln -sf "cs35l56-b0-dsp1-misc-103c8e6a-amp${idx}.bin" "${CIRRUS_DST}/cs35l56-b0-030404-dsp1-misc-103c8e6a-spkid0-amp${idx}.bin"
    done
    echo "  -> Firmwares CS35L56 instalados."
else
    echo "  [AVISO] No se encontro ${EXTRACTED}/firmware_cirrus/. Ejecutaste 00_extract_factory_firmware.sh antes de instalar?"
fi

echo "=== [5/6] Compilando override ACPI dinamico para la BIOS activa (DSDT + SSDT Audio) ==="
TMP_ACPI="$(mktemp -d /tmp/hp_8e6a_acpi.XXXXXX)"
trap 'rm -rf "${TMP_ACPI}"' EXIT
(
    cd "${TMP_ACPI}"
    acpidump -b >/dev/null 2>&1
    for f in dsdt.dat ssdt*.dat; do
        [[ -f "$f" ]] && iasl -d "$f" >/dev/null 2>&1 || true
    done
    mkdir -p cpio_root/kernel/firmware/acpi
    NEED_CPIO=0

    if [[ -f dsdt.dsl ]] && grep -q "CreateField (BUFF, 0xD0, 0x0190, DATA)" dsdt.dsl; then
        python3 - << 'PY'
import re
s = open("dsdt.dsl").read()
s = re.sub(r'(DefinitionBlock\s*\("",\s*"DSDT",\s*\d+,\s*"HPQOEM",\s*"8E6A    ",\s*)(0x[0-9A-Fa-f]+)',
           lambda m: m.group(1) + hex(int(m.group(2), 16) + 1), s, count=1)
s = s.replace("CreateField (BUFF, 0xD0, 0x0190, DATA)", "CreateField (BUFF, 0xD0, 0x0130, DATA)")
s = re.sub(r'Method \(_BST, 0, NotSerialized\).*?Return \(PBST\)[^\n]*\n            \}',
           'Method (_BST, 0, NotSerialized)\n            {\n                UPBS ()\n                Return (PBST)\n            }',
           s, count=1, flags=re.S)
open("dsdt_fixed.dsl", "w").write(s)
PY
        iasl -ve -p dsdt_fixed dsdt_fixed.dsl >/dev/null
        cp dsdt_fixed.aml cpio_root/kernel/firmware/acpi/dsdt.aml
        NEED_CPIO=1
        echo "  -> DSDT parcheado (FFA0.RBUF + BAT0._BST)."
    fi

    for ss in ssdt*.dsl; do
        if [[ -f "$ss" ]] && grep -q "0x00003001FA355601" "$ss" && ! grep -A3 "Device (SWD2)" "$ss" | grep -q "_SUB"; then
            python3 - "$ss" << 'PY'
import sys, re
fn = sys.argv[1]
s = open(fn).read()
s = re.sub(r'(DefinitionBlock\s*\("",\s*"SSDT",\s*\d+,\s*"HPQOEM",\s*"8E6A    ",\s*)(0x[0-9A-Fa-f]+)',
           lambda m: m.group(1) + hex(int(m.group(2), 16) + 1), s, count=1)
for dev, adr in [("SWD2","0x00003001FA355601"),("SWD3","0x00003101FA355601"),("SWD4","0x00003201FA355601"),("SWD5","0x00003301FA355601")]:
    t = f"        Device ({dev})\n        {{\n            Name (_ADR, {adr})  // _ADR: Address\n"
    s = s.replace(t, t + '            Name (_SUB, "103C8E6A")  // _SUB: Subsystem ID\n', 1)
open("ssdt_audio_fixed.dsl", "w").write(s)
PY
            iasl -ve -p ssdt_audio_fixed ssdt_audio_fixed.dsl >/dev/null
            cp ssdt_audio_fixed.aml cpio_root/kernel/firmware/acpi/ssdt_audio.aml
            NEED_CPIO=1
            echo "  -> ${ss} parcheado (_SUB 103C8E6A en SWD2..SWD5)."
        fi
    done

    if (( NEED_CPIO == 1 )); then
        (cd cpio_root && find kernel -type d -o -type f | sort | cpio -H newc --create > "${BOOT_IMG}")
        cat > "${GRUB_ACPI_CFG}" << 'GCFG'
GRUB_EARLY_INITRD_LINUX_CUSTOM="acpi_override_hp_8e6a.img"
GCFG
    else
        echo "  -> La BIOS activa ya no presenta los bugs de fabrica; no se requiere override ACPI."
        rm -f "${BOOT_IMG}" "${GRUB_ACPI_CFG}"
    fi
)

echo "=== [6/6] Configurando PipeWire y WirePlumber para estabilidad SoundWire MT8901 ==="
install -d /etc/pipewire/pipewire.conf.d /etc/wireplumber/wireplumber.conf.d
cat > /etc/pipewire/pipewire.conf.d/61-hp-n1x-min-quantum.conf << 'EOF'
context.properties = {
    default.clock.min-quantum = 1024
}
EOF

cat > /etc/wireplumber/wireplumber.conf.d/51-hp-n1x-soundwire.conf << 'EOF'
monitor.alsa.rules = [
  {
    matches = [
      { node.name = "~alsa_output.*mt8901.*" }
      { node.name = "~alsa_input.*mt8901.*" }
    ]
    actions = {
      update-props = {
        session.suspend-timeout-seconds = 0
        api.alsa.period-size = 1024
        api.alsa.headroom = 1024
      }
    }
  }
]
EOF

update-initramfs -u
update-grub
sync

echo ""
echo "======================================================================"
echo "  INSTALACION HP OMNIBOOK ULTRA 16 (N1X) COMPLETADA CON EXITO"
echo "  Manten Secure Boot en 'Disabled' (BIOS F10) y reinicia el sistema."
echo "======================================================================"
