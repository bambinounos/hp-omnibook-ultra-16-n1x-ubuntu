#!/usr/bin/env bash
# ==============================================================================
# 02_install_ubuntu_hp_8e6a.sh
# Instalador integral e idempotente para Ubuntu 26.04 LTS (ARM64) en:
#   HP OmniBook Ultra Laptop 16-bk000 (Board ID 8E6A) — NVIDIA RTX Spark N1X
#
# Funciona al 100% en UN SOLO COMANDO incluso si ya borraste Windows sin clonar:
#   1. Herramientas base (acpica-tools, cpio, zstd, jq, nvme-cli, lm-sensors...)
#   2. Restaura /boot/efi/EFI/HP (opcional, si existe en ./extracted_local/)
#   3. Menu GRUB (5s), TDP completo GPU AC (RMSkipACPIBattCap=1) y liberacion
#      de ~122-124 GiB de RAM unificada (4096 MiB display carveout)
#   4. Instala y verifica por SHA-256 los 5 firmwares Cirrus Logic CS35L56 v3.13.5
#      (103c:8e6a) incluidos en ./firmware/cirrus/103c8e6a/ (o ./extracted_local/)
#      con sus 36 entradas/enlaces (-amp1..4 y -l0u0..3, con y sin -spkid0)
#   5. Compila de forma idempotente /boot/acpi_override_hp_8e6a.img preservando
#      binariamente SSDT1..SSDT3 (GPU NVIDIA PCIe + PLDS) y parcheando DSDT
#      (FFA0.RBUF + BAT0._BST + FAN0._FST) y SSDT4 (_SUB + cirrus,firmware-uid)
#   6. Configura PipeWire (min-quantum=1024) y WirePlumber (mtk_sdw_mc / mt8901)
#      eliminando los cortes de audio en YouTube / navegadores
#   7. Activa ppa:canonical-nvidia/rtx-spark e instala al final nvidia-driver-620-open,
#      modulos firmados nvidia-bos/HWE, hwe-rtx-spark-meta y alsa-ucm-conf
#      (mas CUDA 13.4 + NVIDIA Container Toolkit si se pasa --with-cuda),
#      protegido con trap HUP contra cierres de terminal si simpledrm cambia.
#
# Uso:
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh                 -> Instalar todo
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --with-cuda     -> + CUDA 13.4 & Container Toolkit
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --acpi-only     -> Solo recompilar override ACPI
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --status        -> Verificacion completa del sistema
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --uninstall-acpi -> Quitar override ACPI
#   sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --restore-vram  -> Revertir VRAM UEFI a 64 GB
# ==============================================================================
set -euo pipefail

WITH_CUDA=0
ACPI_ONLY=0
ACTION="install"

for arg in "$@"; do
    case "${arg}" in
        --with-cuda)      WITH_CUDA=1 ;;
        --acpi-only)      ACPI_ONLY=1 ;;
        --status)         ACTION="status" ;;
        --uninstall-acpi) ACTION="uninstall-acpi" ;;
        --restore-vram)   ACTION="restore-vram" ;;
        -h|--help)
            sed -n '2,35p' "$0" | sed 's/^# \?//'
            exit 0
            ;;
        *)
            echo "[ERROR] Opcion no reconocida: ${arg} (usa --help)" >&2
            exit 1
            ;;
    esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXTRACTED="${REPO_ROOT}/extracted_local"
BUNDLED_FW="${REPO_ROOT}/firmware/cirrus/103c8e6a"
FW_PINS_JSON="${REPO_ROOT}/pins/hp-8e6a-audio-firmware.json"
BOOT_IMG="/boot/acpi_override_hp_8e6a.img"
GRUB_RESCUE_CFG="/etc/default/grub.d/90-hp-n1x-rescue-menu.cfg"
GRUB_ACPI_CFG="/etc/default/grub.d/95-hp-8e6a-acpi-override.cfg"
CIRRUS_DST="/lib/firmware/cirrus"
EFIVAR_DISP="/sys/firmware/efi/efivars/EXPOSED_DISP_FRM-4b086294-0740-4f71-a7b5-85a329c7ec5f"

if [[ "${ACTION}" == "status" ]]; then
    exec python3 "${REPO_ROOT}/scripts/04_verify_hp_8e6a.py"
fi

if [[ "${EUID}" -ne 0 ]]; then
    exec sudo bash "$0" "$@"
fi

if [[ "${ACTION}" == "uninstall-acpi" ]]; then
    rm -f "${BOOT_IMG}" "${GRUB_ACPI_CFG}"
    update-grub || true
    sync
    echo "[OK] Override ACPI eliminado. Reinicia para usar las tablas ACPI nativas de la BIOS."
    exit 0
fi

if [[ "${ACTION}" == "restore-vram" ]]; then
    if [[ -x /usr/local/sbin/nvidia-display-carveout ]]; then
        /usr/local/sbin/nvidia-display-carveout --reset-display-carveout
        echo "[OK] Reserva de memoria UEFI restaurada al valor de fabrica. Reinicia para aplicar."
    else
        echo "[ERROR] No se encontro /usr/local/sbin/nvidia-display-carveout." >&2
        exit 1
    fi
    exit 0
fi

if grep -q " /cdrom " /proc/mounts || [[ -d /rofs ]]; then
    echo "[ERROR] Estas en el entorno Live USB. Instala primero Ubuntu 26.04 LTS en el SSD NVMe," >&2
    echo "        reinicia en el sistema instalado y ejecuta alli este script." >&2
    exit 1
fi

# Proteger la ejecucion contra SIGHUP si el postinst de nvidia-driver reemplaza simpledrm en vivo
trap '' HUP
LOG_FILE="/var/log/hp-8e6a-install.log"
exec > >(tee -a "${LOG_FILE}") 2>&1

echo "======================================================================"
echo "  INSTALADOR HP OMNIBOOK ULTRA 16 (8E6A / NVIDIA RTX SPARK N1X)"
echo "  Fecha: $(date -Is) | Registro: ${LOG_FILE}"
echo "======================================================================"

if (( ACPI_ONLY == 1 )); then
    echo "=== Modo --acpi-only: Recompilando e instalando override ACPI ==="
    python3 "${REPO_ROOT}/scripts/build_acpi_override_hp_8e6a.py" --output "${BOOT_IMG}"
    install -d /etc/default/grub.d
    if [[ -f "${BOOT_IMG}" ]]; then
        cat > "${GRUB_ACPI_CFG}" << 'EOF'
# Carga temprana de tablas ACPI corregidas (DSDT + SSDT1..4) para HP OmniBook Ultra 16 (8E6A)
GRUB_EARLY_INITRD_LINUX_CUSTOM="acpi_override_hp_8e6a.img"
EOF
    else
        rm -f "${GRUB_ACPI_CFG}"
    fi
    update-grub
    sync
    echo "[OK] Override ACPI actualizado en ${BOOT_IMG}."
    exit 0
fi

APT_OPTS=(
    -o DPkg::Lock::Timeout=180
    -o Dpkg::Options::="--force-confdef"
    -o Dpkg::Options::="--force-confold"
)

echo ""
echo "=== [1/7] Instalando utilidades base de compilacion ACPI y sistema ==="
if [[ -f /etc/apt/sources.list.d/ubuntu.sources ]] && ! grep -q "multiverse" /etc/apt/sources.list.d/ubuntu.sources; then
    sed -i 's/^Components:.*/Components: main restricted universe multiverse/' /etc/apt/sources.list.d/ubuntu.sources
fi
DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" update -y
DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y \
    software-properties-common curl git jq acpica-tools cpio zstd \
    nvme-cli efibootmgr lm-sensors alsa-utils

echo ""
echo "=== [2/7] Restaurando /boot/efi/EFI/HP (opcional, si fue respaldado) ==="
if [[ -d "${EXTRACTED}/efi_hp/EFI/HP" && -d /boot/efi/EFI && ! -d /boot/efi/EFI/HP ]]; then
    cp -r "${EXTRACTED}/efi_hp/EFI/HP" /boot/efi/EFI/
    echo "  -> /boot/efi/EFI/HP restaurado desde extracted_local/."
elif [[ -d /boot/efi/EFI/HP ]]; then
    echo "  -> /boot/efi/EFI/HP ya esta presente."
else
    echo "  -> Sin respaldo local de /EFI/HP (opcional; no afecta a Ubuntu)."
fi

echo ""
echo "=== [3/7] Configurando GRUB (5s), TDP GPU AC (RMSkipACPIBattCap=1) y RAM Unificada (~124 GiB) ==="
install -d /etc/default/grub.d /etc/modprobe.d
cat > "${GRUB_RESCUE_CFG}" << 'EOF'
# Muestra menu GRUB 5 segundos para rescate facil entre kernels
GRUB_TIMEOUT_STYLE=menu
GRUB_TIMEOUT=5
EOF

cat > /etc/modprobe.d/hp-n1x-nvidia-power.conf << 'EOF'
# Desbloquea el TDP completo (42-66W) de la GPU NVIDIA Blackwell en cargador AC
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
    /usr/local/sbin/nvidia-display-carveout --get-display-carveout || true
fi

echo ""
echo "=== [4/7] Instalando y verificando firmwares Cirrus Logic CS35L56 v3.13.5 (103c:8e6a) ==="
FW_SRC=""
if [[ -f "${EXTRACTED}/firmware_cirrus/cs35l56-b0-dsp1-misc-103c8e6a.wmfw" ]]; then
    FW_SRC="${EXTRACTED}/firmware_cirrus"
    echo "  -> Usando firmwares extraidos localmente en ${FW_SRC}"
elif [[ -f "${BUNDLED_FW}/cs35l56-b0-dsp1-misc-103c8e6a.wmfw" ]]; then
    FW_SRC="${BUNDLED_FW}"
    echo "  -> Usando firmwares redistribuibles incluidos en el repositorio (${FW_SRC})"
fi

if [[ -n "${FW_SRC}" ]]; then
    python3 - "${FW_SRC}" "${FW_PINS_JSON}" "${CIRRUS_DST}" << 'PY'
import hashlib, json, os, shutil, sys
from pathlib import Path

fw_src = Path(sys.argv[1])
pins = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
dst_dir = Path(sys.argv[3])
dst_dir.mkdir(parents=True, exist_ok=True)

installed = 0
for item in pins["files"]:
    primary = item["linux_primary_name"]
    src_file = fw_src / primary
    if not src_file.is_file():
        raise FileNotFoundError(f"Falta {src_file}")
    raw = src_file.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != item["sha256"]:
        raise ValueError(f"SHA-256 no coincide en {src_file}: esperado {item['sha256']}, actual {sha}")
    dst_primary = dst_dir / primary
    shutil.copyfile(src_file, dst_primary)
    os.chmod(dst_primary, 0o644)
    installed += 1
    for link_name in item["linux_symlinks"]:
        link_path = dst_dir / link_name
        if link_path.is_symlink() or link_path.exists():
            link_path.unlink()
        link_path.symlink_to(primary)
        installed += 1

print(f"  -> {installed} archivos/enlaces CS35L56 verificados por SHA-256 e instalados en {dst_dir}")
PY
else
    echo "  [AVISO] No se encontraron firmwares CS35L56; los altavoces funcionaran en modo ROM v3.4.4."
fi

echo ""
echo "=== [5/7] Compilando override ACPI idempotente (DSDT + preservacion SSDT1..3 + SSDT4 Audio) ==="
python3 "${REPO_ROOT}/scripts/build_acpi_override_hp_8e6a.py" --output "${BOOT_IMG}"
if [[ -f "${BOOT_IMG}" ]]; then
    cat > "${GRUB_ACPI_CFG}" << 'EOF'
# Carga temprana de tablas ACPI corregidas (DSDT + SSDT1..4) para HP OmniBook Ultra 16 (8E6A)
GRUB_EARLY_INITRD_LINUX_CUSTOM="acpi_override_hp_8e6a.img"
EOF
else
    rm -f "${GRUB_ACPI_CFG}"
fi

echo ""
echo "=== [6/7] Configurando PipeWire y WirePlumber para estabilidad SoundWire (mtk_sdw_mc / mt8901) ==="
install -d /etc/pipewire/pipewire.conf.d /etc/wireplumber/wireplumber.conf.d
cat > /etc/pipewire/pipewire.conf.d/61-hp-n1x-min-quantum.conf << 'EOF'
# Evita FIFO underruns en el bus SoundWire MT8901 cuando navegadores piden latencias < 21 ms
context.properties = {
    default.clock.min-quantum = 1024
}
EOF

cat > /etc/wireplumber/wireplumber.conf.d/51-hp-n1x-soundwire.conf << 'EOF'
monitor.alsa.rules = [
  {
    matches = [
      { node.name = "~alsa_output.*mtk_sdw_mc.*" }
      { node.name = "~alsa_input.*mtk_sdw_mc.*" }
      { node.name = "~alsa_output.*mt8901.*" }
      { node.name = "~alsa_input.*mt8901.*" }
      { alsa.card_name = "mt8901-soundwire" }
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
echo "  -> Reglas PipeWire y WirePlumber instaladas."

echo ""
echo "=== [7/7] Activando PPA oficial Canonical/NVIDIA RTX Spark e instalando drivers GPU/Audio ==="
echo "  (Nota: si este es el primer arranque sobre framebuffer simpledrm, la pantalla puede"
echo "   congelarse unos segundos al final cuando se instale nvidia_drm; este script esta"
echo "   protegido con 'trap HUP' y terminara update-initramfs + update-grub automaticamente)."

for div in /usr/share/alsa/ucm2/MediaTek/mt8901-soundwir/*.conf /usr/share/alsa/ucm2/conf.d/mt8901-soundwir/mt8901-soundwir.conf; do
    if dpkg-divert --list "${div}" 2>/dev/null | grep -q "${div}"; then
        rm -f "${div}" 2>/dev/null || true
        dpkg-divert --rename --remove "${div}" >/dev/null 2>&1 || true
    fi
done

if ! grep -Rqs "canonical-nvidia/rtx-spark" /etc/apt/sources.list /etc/apt/sources.list.d/ 2>/dev/null; then
    add-apt-repository -y ppa:canonical-nvidia/rtx-spark
fi

DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" update -y
DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" full-upgrade -y

PKGS=(
    hwe-rtx-spark-meta
    alsa-ucm-conf
    nvidia-driver-620-open
    linux-modules-nvidia-620-open-nvidia-hwe-26.04
)

CUR_KVER="$(uname -r)"
if [[ "${CUR_KVER}" == *-nvidia-bos ]] && apt-cache show "linux-modules-nvidia-620-open-${CUR_KVER}" >/dev/null 2>&1; then
    PKGS+=("linux-modules-nvidia-620-open-${CUR_KVER}")
fi

if (( WITH_CUDA == 1 )); then
    PKGS+=(cuda-toolkit-13-4 nvidia-container-toolkit)
fi

DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y "${PKGS[@]}"

if (( WITH_CUDA == 1 )); then
    cat > /etc/profile.d/cuda-rtx-spark.sh << 'EOF'
if [ -d /usr/local/cuda-13.4/bin ]; then
    export PATH="/usr/local/cuda-13.4/bin:${PATH}"
elif [ -d /usr/local/cuda/bin ]; then
    export PATH="/usr/local/cuda/bin:${PATH}"
fi
EOF
    chmod 0644 /etc/profile.d/cuda-rtx-spark.sh
    echo "  -> CUDA 13.4 y NVIDIA Container Toolkit instalados."
fi

update-initramfs -u -k all
update-grub
sync

echo ""
echo "======================================================================"
echo "  INSTALACION HP OMNIBOOK ULTRA 16 (8E6A / N1X) COMPLETADA CON EXITO"
echo "  Manten Secure Boot en 'Disabled' (BIOS F10) y reinicia el sistema."
echo "  Tras reiniciar, comprueba todo con:"
echo "    bash scripts/02_install_ubuntu_hp_8e6a.sh --status"
echo "======================================================================"
