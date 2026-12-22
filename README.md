# Ubuntu 26.04 LTS en HP OmniBook Ultra 16 (`16-bk000` / Placa `8E6A`) — NVIDIA RTX Spark™ N1X (ARM64)

> 🌐 **English version available:** **[Read the full English Guide (`README_EN.md`)](README_EN.md)**

Instalador automatizado en **un solo comando**, parches dinámicos ACPI y calibración DSP de los 4 altavoces para dejar **Ubuntu 26.04 LTS (`aarch64`) 100% funcional** en la **HP OmniBook Ultra Laptop 16-bk000** con el SoC **NVIDIA RTX Spark™ N1X** (20 núcleos ARM + GPU Blackwell `10de:2e03` + hasta 128 GB de memoria unificada).

> **¿Ya borraste Windows sin hacer respaldo o clonación?**
> **No pasa nada: este repositorio funciona al 100% sin Windows.**
> - Las tablas ACPI (`DSDT` y `SSDT1..SSDT4`) se extraen y parchan dinámicamente desde el **chip BIOS** de tu propia placa (`/sys/firmware/acpi/tables/`), preservando intacto el puente PCIe de la GPU NVIDIA.
> - Los 5 archivos originales sin modificar de firmware/calibración DSP `v3.13.5` para los 4 amplificadores **Cirrus Logic `CS35L56` (`103c:8e6a`)** están incluidos en [`firmware/cirrus/103c8e6a/`](firmware/cirrus/103c8e6a/) bajo licencia oficial de redistribución [`LICENCE.cirrus`](firmware/cirrus/LICENCE.cirrus) y verificados por SHA-256 ([`pins/hp-8e6a-audio-firmware.json`](pins/hp-8e6a-audio-firmware.json)).

---

## 1. Matriz de estado del hardware verificado en Ubuntu 26.04 LTS

| Subsistema | Hardware exacto (`HP 8E6A`) | Ubuntu de fábrica | Con este repo | Cómo se resuelve |
| :--- | :--- | :---: | :---: | :--- |
| **CPU (20 núcleos)** | 10× Cortex-X925 (4.0 GHz) + 10× Cortex-A725 (2.8 GHz) | ✅ | ✅ | `cppc_cpufreq` + `hwe-rtx-spark-meta` |
| **GPU Blackwell + CUDA 13.4** | NVIDIA GB20B RTX Spark N1X (`10de:2e03`, 6144 cores, `sm_121`) | ❌ `simpledrm` / limitada | ✅ 42–66W + CUDA | `nvidia-driver-620-open` (`>= 620.85.02`) + `RMSkipACPIBattCap=1` + preservación `SSDT1` |
| **Memoria Unificada (128 GB)** | Samsung LPDDR5x-9400 | ⚠️ Solo ve ~61 GiB | ✅ ~120–124 GiB | `nvidia-display-carveout --set-display-carveout 4096` |
| **Pantalla OLED 16"** | Samsung `SDC 0x4257` 2880×1800 @ 120 Hz / VRR | ⚠️ Sin control brillo | ✅ 120 Hz + brillo | `nvidia_drm` + `/sys/class/backlight/nvidia_0` |
| **Batería 99 Wh (`BAT0`)** | ACPI `PNP0C0A` | ❌ Invisible (0%) | ✅ 100% funcional | Parche `DSDT`: `FFA0.RBUF` (`0x0130`) + `_BST` → `UPBS()` |
| **Cargador USB-C 140W (`ADP1`)** | ACPI `ACPI0003` | ❌ Invisible | ✅ 100% funcional | Parche `DSDT`: `FFA0.RBUF` desbloquea `ADP1._PSR` |
| **Ventiladores y Térmica EC** | `FAN0` (`PNP0C0B`) + `TZ01` | ❌ `0 RPM` / estático | ✅ RPM en tiempo real | Parche `DSDT`: `FFA0.RBUF` + `FAN0._FST` → `F1LS()` |
| **USB-C PD (`USBC000`)** | `ucsi_acpi` (`PNP0CA0`) + 5× xHCI | ❌ `error -5` | ✅ `port0` + `port1` | Parche `DSDT`: `FFA0.EC14` deja de abortar en `USC1._DSM` |
| **Audio 4 Altavoces + Mic + Jack** | SoundWire `MT8901` + `CS42L43` + 4× `CS35L56` (`103c:8e6a`) | ❌ Sin calibrar y se corta en YouTube | ✅ DSP `v3.13.5` calibrado + estable | `SSDT4` (`_DSD` `"cirrus,firmware-uid" = "103c8e6a"` + `_SUB`) + firmwares `103c8e6a` + WirePlumber (`mtk_sdw_mc`) |
| **Wi-Fi 7 + Bluetooth 5.4** | MediaTek `MT7925` (`14c3:7925` / `0e8d:8c38`) | ✅ | ✅ | `mt7925e` + `btusb`/`btmtk` nativos |
| **Cámara 5 MP + IR** | Luxvisions `30c9:00fb` | ✅ | ✅ | `uvcvideo` nativo |
| **Teclado / Touchpad / Táctil** | ITE `048d:8987` + Synaptics `06cb:d019` + ELAN `04f3:44c1` | ✅ | ✅ | `i2c_hid_acpi` nativo |
| **SSD NVMe Gen5 & Lector SD** | KIOXIA `1e0f:0031` + Realtek `RTS525A` (`10ec:525a`) | ✅ | ✅ | `nvme` + `rtsx_pci` nativos |
| **Suspensión (`deep`)** | S3 / `mem_sleep` `[deep]` | ⚠️ Regresión en 620.73 | ✅ Corregida | Driver `620.85.02+` (`R620 GA3`) del PPA oficial |
| **Virtualización KVM ARM64** | `/dev/kvm` + TPM 2.0 (`/dev/tpm0`) | ✅ | ✅ | Aceleración nativa para VMs Windows 11 ARM64 / Linux |

*(Limitaciones menores de plataforma en kernel 7.0: la retroiluminación del teclado la controla directamente el EC con la tecla `Fn` sin interfaz LED en `/sys/class/leds`; la hibernación a disco no está expuesta en ARM64).*

---

## 2. Instalación rápida en 1 comando (sin necesitar Windows ni backup)

### Requisitos previos
1. Tener instalado **Ubuntu 26.04 LTS ARM64 para NVIDIA RTX Spark** (kernel `linux-nvidia-bos`, imagen `rtx-spark-concept-rc4.iso` o posterior desde [Ubuntu for NVIDIA RTX Spark](https://ubuntu.com/docs/nvidia-workstation/how-to/rtx-spark/)).
2. **Desactivar Secure Boot en BIOS (`Disabled`):** Necesario para que el kernel aplique las tablas ACPI corregidas (`GRUB_EARLY_INITRD_LINUX_CUSTOM`).
   - Al encender pulsa `F10` → *Security* → *Secure Boot Configuration* → `Disabled` → `F10` (*Save and Exit*).

### Ejecutar el instalador

```bash
git clone https://github.com/bambinounos/hp-omnibook-ultra-16-n1x-ubuntu.git
cd hp-omnibook-ultra-16-n1x-ubuntu

# Opcion A (Recomendada para IA / Desarrollo): Hardware completo + CUDA 13.4 + NVIDIA Container Toolkit
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --with-cuda

# Opcion B: Solo soporte completo de hardware, GPU, 124 GiB RAM, ACPI y audio calibrado
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh
```

> **Nota sobre el primer arranque (`simpledrm`):** Si ejecutas el script en una instalación recién hecha donde GNOME aún corre sobre `simpledrm`, al final del paso `[7/7]` (cuando APT instala `nvidia-driver-620-open`) la pantalla puede congelarse unos segundos al activarse `nvidia_drm`. El instalador está protegido con `trap '' HUP` y registro en `/var/log/hp-8e6a-install.log`: espera ~30 segundos a que termine `update-grub` y reinicia. En los arranques siguientes ya no vuelve a ocurrir.

### Verificar todo tras reiniciar

```bash
bash scripts/02_install_ubuntu_hp_8e6a.sh --status
```

---

## 3. Flujo opcional Día 1 (si tu laptop aún conserva el Windows de fábrica)

Si todavía **no** has borrado Windows 11 ARM64 y no has iniciado sesión con cuenta Microsoft (estado OOBE con *BitLocker Clear Key*), puedes guardar además `/EFI/HP` (diagnósticos `F2`) y un clon 1:1 completo arrancable en Máquina Virtual KVM:

1. Arranca desde el Live USB (**"Try Ubuntu"**) y extrae en solo lectura `/EFI/HP` + firmwares de tu unidad:
   ```bash
   sudo bash scripts/00_extract_factory_firmware.sh
   ```
2. *(Opcional)* Clona el SSD completo de 2 TB (~60–65 GiB comprimidos, `< 130 MiB` de RAM, blindado contra `systemd-oomd`):
   ```bash
   sudo systemd-run --unit=hp-factory-clone --slice=system.slice \
     --property=MemoryHigh=2G --property=MemoryMax=3G --wait --pipe \
     python3 scripts/01_clone_factory_nvme_oom_safe.py /ruta/usb_128gb/IMAGEN_FABRICA_HP
   ```
3. Instala Ubuntu 26.04 LTS en el NVMe, reinicia y ejecuta `sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --with-cuda`.

### ¿Cómo re-extraer los firmwares desde un USB de HP Cloud Recovery si ya borraste Windows?

Aunque el repositorio ya incluye los firmwares verificados en `firmware/cirrus/103c8e6a/`, si en el futuro deseas extraerlos tú mismo desde un pendrive creado con la herramienta gratuita **HP Cloud Recovery** (`PRELOAD/BASE*.SWM`) sin reinstalar Windows:

```bash
bash scripts/03_extract_cirrus_firmware.sh --from-recovery-usb /run/media/$USER/HP_RECOVERY
```

---

## 4. Comandos de mantenimiento, pruebas y reversión

```bash
# Ver reporte completo de salud de todos los subsistemas (texto o JSON)
python3 scripts/04_verify_hp_8e6a.py
python3 scripts/04_verify_hp_8e6a.py --json

# Recompilar unicamente el override ACPI (ej. tras actualizar BIOS)
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --acpi-only

# Revertir el override ACPI para probar tablas nativas de una futura BIOS F.08+
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --uninstall-acpi

# Revertir la reserva de memoria unificada al valor de fabrica (64 GB)
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --restore-vram

# Ejecutar la suite automatizada de pruebas (hashes SHA-256, sintaxis y simulacion kernel ACPI)
python3 -m unittest discover -s tests -v
```

---

## 5. Preguntas frecuentes (FAQ)

### ¿Por qué `NVIDIA X Server Settings` muestra la memoria como *"Desconocido"* y `nvidia-smi` dice *"Memory-Usage: Not Supported"*?
Es el **comportamiento oficial y esperado de NVIDIA** en chips con **Arquitectura de Memoria Unificada (UMA)** como el **RTX Spark N1X (`GB20B`)** y el **DGX Spark (`GB10`)**:
- `nvidia-settings` (X11 `NV-CONTROL`) y el resumen global de `nvidia-smi` (`nvmlDeviceGetMemoryInfo`) consultan el tamaño de un *framebuffer* de VRAM dedicada separada, que no existe físicamente porque los 20 núcleos ARM y la GPU Blackwell comparten el mismo pool de **128 GB LPDDR5x-9400**. Por eso el driver devuelve `Operation not supported` (`"Desconocido"`).
- **CUDA, Ollama, PyTorch y Blender sí ven y utilizan los ~120 GiB completos** a través de la API `cudaMemGetInfo` (puedes comprobarlo en vivo con `bash scripts/02_install_ubuntu_hp_8e6a.sh --status`).
- Para monitorear memoria y procesos GPU en tiempo real usa `btop`, `free -h`, `nvtop` o `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`.

---

## 6. Documentación técnica detallada

- [Arquitectura, Colisión `SSDT1..4`, Bugs ACPI (`FFA0.RBUF` / `_BST` / `_FST` / `_DSD`) y Audio SoundWire](docs/ARQUITECTURA_Y_BUGS_ACPI_AUDIO.md)
- [Respaldo 1:1 sin cuenta Microsoft, Trampas de OOM/BitLocker y Máquina Virtual QEMU/KVM ARM64](docs/RESPALDO_SIN_ABRIR_WINDOWS_Y_VM_KVM.md)
- [Reporte técnico upstream listo para Canonical Launchpad / HP BIOS Team](docs/LAUNCHPAD_UPSTREAM_REPORT.md)
- Parches ASL de referencia sobre BIOS `F.07`: [`patches/dsdt_F07_reference.patch`](patches/dsdt_F07_reference.patch) y [`patches/ssdt4_F07_reference.patch`](patches/ssdt4_F07_reference.patch)

---

## Licencias y créditos

- **Scripts, compilador ACPI, tests y documentación:** Licencia MIT ([`LICENSE`](LICENSE)).
- **Firmwares Cirrus Logic `CS35L56` (`firmware/cirrus/103c8e6a/`):** Redistribuidos sin modificación para uso exclusivo con hardware Cirrus Logic conforme a [`firmware/cirrus/LICENCE.cirrus`](firmware/cirrus/LICENCE.cirrus). No se incluyen tablas BIOS completas ni archivos propietarios de Windows/HP en el repositorio.
- **Créditos:** Canonical & NVIDIA (`ppa:canonical-nvidia/rtx-spark`, `hwe-rtx-spark-meta`, `nvidia-display-carveout`) e investigación comunitaria Linux sobre plataformas N1X (`dduan`, `eric-radiate`, `keejkrej`, `johannhartmann`).
