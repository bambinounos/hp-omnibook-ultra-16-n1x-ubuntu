# Ubuntu 26.04 LTS en HP OmniBook Ultra 16 (`16-bk000` / Placa `8E6A`) — NVIDIA RTX Spark™ N1X (ARM64)

Guía completa, scripts automatizados y parches ACPI/Audio para instalar **Ubuntu 26.04 LTS** al 100% en la laptop **HP OmniBook Ultra Laptop 16-bk000** con el SoC **NVIDIA RTX Spark™ N1X** (`aarch64`, 20 núcleos ARM + GPU Blackwell integrada + hasta 128 GB de memoria unificada), **sin siquiera tener que iniciar sesión en Windows ni usar cuenta de Microsoft**.

> **Nota legal:** Este repositorio **no** redistribuye ningún firmware binario propietario (`.wmfw`, `.bin`, `.efi`) ni tablas BIOS completas. Incluye los scripts que extraen localmente los firmwares de tu propia partición de fábrica en modo solo lectura y parchan dinámicamente tus propias tablas ACPI.

---

## 1. Matriz de estado del hardware en Ubuntu 26.04 LTS

| Subsistema | Hardware exacto (`HP 8E6A`) | Live ISO de fábrica | Con este repo | Cómo se resuelve |
| :--- | :--- | :---: | :---: | :--- |
| **CPU (20 núcleos)** | 10× Cortex-X925 (4.0 GHz) + 10× Cortex-A725 (2.8 GHz) | ✅ | ✅ | `cppc_cpufreq` + `hwe-rtx-spark-meta` |
| **GPU Blackwell + CUDA** | NVIDIA GB20B RTX Spark N1X (`10de:2e03`, 6144 cores) | ⚠️ Limitada en AC | ✅ 42–66W | Driver `620.85.02+` + `RMSkipACPIBattCap=1` |
| **Memoria Unificada (128 GB)** | Samsung LPDDR5x-9400 | ⚠️ Solo ve ~61 GiB | ✅ ~122–124 GiB | `nvidia-display-carveout --set-display-carveout 4096` |
| **Pantalla OLED 16"** | Samsung `SDC 0x4257` 2880×1800 @ 120 Hz / 60 Hz | ✅ | ✅ | `nvidia_drm` + deslizador de brillo GNOME (`nvidia_0`) |
| **Batería 99 Wh (`BAT0`)** | ACPI `PNP0C0A` | ❌ Invisible (0%) | ✅ 100% funcional | Parche `DSDT`: `FFA0.RBUF` (512 bits) + `_BST` → `UPBS()` |
| **Cargador USB-C 140W (`ADP1`)** | ACPI `ACPI0003` | ❌ Invisible | ✅ 100% funcional | Parche `DSDT`: `FFA0.RBUF` desbloquea `ADP1._PSR` |
| **Ventiladores y Térmica EC** | `FAN0` (`PNP0C0B`) + `TZ01` + `TSOC` | ❌ `0 RPM` + spam error | ✅ RPM + trip points | Parche `DSDT`: `FFA0.RBUF` desbloquea `FAN0`, `TZ01` y `_DSM 0x2F` |
| **USB4 / Type-C PD (`USBC000`)** | `ucsi_acpi` (`PNP0CA0`) + 5× xHCI | ❌ `error -5` | ✅ Funcional | Parche `DSDT`: `FFA0.EC14` deja de abortar en `USC1._DSM` |
| **Audio 4 Altavoces + Mic + Jack** | SoundWire `MT8901` + `CS42L43` + 4× `CS35L56` (`103c:8e6a`) | ⚠️ Sin calibrar y se corta en YouTube | ✅ DSP v3.13.5 + estable | Parche `SSDT4` (`_SUB`) + extracción `.wmfw`/`.bin` + reglas PipeWire/WirePlumber |
| **Wi-Fi 7 + Bluetooth 5.4** | MediaTek `MT7925` (`14c3:7925` / `0e8d:8c38`) | ✅ | ✅ | `mt7925e` + `btusb`/`btmtk` nativos |
| **Cámara 5 MP + IR** | Luxvisions `30c9:00fb` | ✅ | ✅ | `uvcvideo` + `libcamera` |
| **Teclado / Touchpad / Táctil** | ITE `048d:8987` + Synaptics `06cb:d019` + ELAN `04f3:44c1` | ✅ | ✅ | `i2c_hid_acpi` nativo |
| **SSD NVMe Gen5 & Lector SD** | KIOXIA `1e0f:0031` + Realtek `RTS525A` (`10ec:525a`) | ✅ | ✅ | `nvme` + `rtsx_pci` nativos |
| **Suspensión (`deep`)** | S3 / `mem_sleep` `deep` | ⚠️ Regresión en 620.73 | ✅ Corregida | Driver `620.85.02` (`R620 GA3`) del PPA oficial |
| **Virtualización KVM ARM64** | `/dev/kvm` + TPM 2.0 (`/dev/tpm0`) | ✅ | ✅ | Aceleración nativa para VMs Windows 11 ARM64 / Linux |

*(Limitaciones menores conocidas a diciembre de 2026 en kernel 7.0: las teclas físicas `Fn` de brillo aún requieren usar el control deslizante de GNOME; algunos adaptadores USB-C a DisplayPort pueden requerir reconectar el cable tras reiniciar).*

---

## 2. Requisitos previos

1. **ISO oficial de Ubuntu para RTX Spark:** Descarga la imagen **Ubuntu 26.04 LTS Concept for NVIDIA RTX Spark** (`rtx-spark-concept-rc4.iso` o posterior) desde la [documentación oficial de Ubuntu para NVIDIA Workstation](https://ubuntu.com/docs/nvidia-workstation/how-to/rtx-spark/) y ponla en un USB arrancable (por ejemplo con Ventoy o BalenaEtcher).
2. **Segundo pendrive o SSD externo USB (recomendado 128 GB+):** Para guardar la extracción de firmwares locales y, opcionalmente, el clon 1:1 completo del Windows de fábrica.
3. **Secure Boot desactivado (`Disabled`):** Necesario para que el kernel Linux acepte la carga temprana (`GRUB_EARLY_INITRD_LINUX_CUSTOM`) de las tablas ACPI corregidas (`DSDT` + `SSDT4`).
   - Al encender la HP, pulsa `F10` → *Security* → *Secure Boot Configuration* → `Disabled` → `F10` (*Save and Exit*).
4. **No inicies sesión en Windows OOBE si quieres clonar/extraer sin clave BitLocker:** Mientras no completes el asistente inicial de cuenta Microsoft, la partición BitLocker de fábrica mantiene una **Clear Key (`0x0000`)** que Linux puede abrir limpiamente en modo solo lectura con `dislocker -r -c`.

---

## 3. Paso a paso desde cero (Día 1)

### Paso 1 — Arrancar el Live USB y extraer los firmwares de fábrica (obligatorio antes de borrar Windows)

1. Conecta el USB con la ISO de Ubuntu RTX Spark y el segundo USB de respaldo.
2. Enciende pulsando `F9`, elige el USB y entra en **"Try or Install Ubuntu"** → **"Try Ubuntu"**.
3. Conéctate al Wi-Fi, monta tu segundo USB (o clona este repositorio dentro de él) y ejecuta:

```bash
sudo bash scripts/00_extract_factory_firmware.sh
```

Esto abre la partición de Windows en **modo estrictamente solo lectura** usando la *Clear Key* de BitLocker y guarda en `./extracted_local/` (ignorado por Git):
- El firmware DSP `v3.13.5` (`b0_dflt_35l56_3.13.5.wmfw`) y las **4 calibraciones individuales** (`RW`, `LW`, `LT`, `RT`) de tus altavoces Cirrus Logic `CS35L56` (`103c:8e6a`).
- La carpeta `/EFI/HP` (para conservar **HP UEFI Diagnostics y actualizador de BIOS con `F2`** tras borrar Windows).
- El respaldo original de `EXPOSED_DISP_FRM` y un volcado de tus tablas ACPI de fábrica.

### Paso 2 — (Opcional pero muy recomendado) Clonar Windows 11 ARM64 completo a prueba de OOM

Si quieres guardar una imagen 1:1 exacta de todo el disco de fábrica (restaurable al SSD físico **y** arrancable directamente en una máquina virtual QEMU/KVM), ejecuta el clonador blindado contra `systemd-oomd` (`< 130 MB` de RAM):

```bash
sudo systemd-run --unit=hp-factory-clone --slice=system.slice \
  --property=MemoryHigh=2G --property=MemoryMax=3G --wait --pipe \
  python3 scripts/01_clone_factory_nvme_oom_safe.py /ruta/a/tu/usb_128gb/IMAGEN_FABRICA_HP
```
*(Ver detalles técnicos y comandos de restauración / Máquina Virtual KVM en [docs/RESPALDO_SIN_ABRIR_WINDOWS_Y_VM_KVM.md](docs/RESPALDO_SIN_ABRIR_WINDOWS_Y_VM_KVM.md)).*

### Paso 3 — Instalar Ubuntu 26.04 LTS en el SSD NVMe

1. Si la sesión Live lleva mucho tiempo abierta tras una clonación larga, refresca el servicio del instalador antes de abrirlo:
   ```bash
   sudo snap restart ubuntu-desktop-bootstrap
   ```
2. Abre **"Install Ubuntu 26.04.1 LTS"**, elige **Erase disk and install Ubuntu** seleccionando el SSD NVMe interno (verifica el modelo/tamaño, ej. KIOXIA 2 TB) y completa la instalación.
3. Reinicia en tu nuevo Ubuntu instalado en el SSD.

### Paso 4 — Aplicar el stack oficial N1X + los parches/firmwares HP `8E6A`

Conéctate al Wi-Fi, monta el USB donde guardaste este repositorio (con su carpeta `extracted_local/`) y ejecuta:

```bash
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh
```

Este script automatiza todo en una sola pasada:
1. Restaura `/boot/efi/EFI/HP` (conserva herramientas UEFI `F2` de HP).
2. Activa `ppa:canonical-nvidia/rtx-spark` y actualiza al kernel **`linux-nvidia-bos` (`>= 7.0.0-2027`)**, driver **`nvidia-driver-620-open` (`>= 620.85.02`)**, `hwe-rtx-spark-meta` y `alsa-ucm-conf`.
3. Desbloquea el TDP completo en cargador (`RMSkipACPIBattCap=1`) y reduce la reserva estática de pantalla de `64000 MiB` a **`4096 MiB`**, liberando **~122–124 GiB de RAM unificada**.
4. Instala los firmwares Cirrus `CS35L56` (`103c:8e6a`) desde `./extracted_local/` para los 4 altavoces.
5. Vuelca, verifica y parcha dinámicamente las tablas `DSDT` y `SSDT4` de tu BIOS actual (con detección automática por si una futura BIOS `F.08+` ya trae alguno de los arreglos), generando `/boot/acpi_override_hp_8e6a.img` vía `GRUB_EARLY_INITRD_LINUX_CUSTOM`.
6. Configura PipeWire (`min-quantum = 1024`) y WirePlumber (`suspend-timeout-seconds = 0`, `period-size = 1024`, `headroom = 1024`) para eliminar los cortes de audio en YouTube / navegadores sobre el bus SoundWire `MT8901`.

Reinicia cuando lo indique el script y verifica todo con:

```bash
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --status
nvidia-smi && free -h
upower -d && sensors
```

---

## 4. Reversión / Desinstalación limpia

- Ver estado completo en cualquier momento:
  ```bash
  sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --status
  ```
- Revertir el override ACPI (por ejemplo, tras actualizar BIOS en el futuro para probar las tablas nuevas de HP):
  ```bash
  sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --uninstall-acpi
  ```
- Revertir la reserva de memoria unificada al valor de fábrica (64 GB):
  ```bash
  sudo nvidia-display-carveout --reset-display-carveout
  ```

---

## 5. Documentación técnica detallada

- [Arquitectura, Bugs ACPI (`FFA0.RBUF` / `_BST` / `SSDT4`) y Audio SoundWire Cirrus `CS35L56`](docs/ARQUITECTURA_Y_BUGS_ACPI_AUDIO.md)
- [Respaldo 1:1 sin cuenta Microsoft, Trampas de OOM/BitLocker y Máquina Virtual QEMU/KVM ARM64](docs/RESPALDO_SIN_ABRIR_WINDOWS_Y_VM_KVM.md)
- Parches de referencia legibles sobre BIOS `F.07`: [`patches/dsdt_F07_reference.patch`](patches/dsdt_F07_reference.patch) y [`patches/ssdt4_F07_reference.patch`](patches/ssdt4_F07_reference.patch)

---

## Créditos y referencias

- **Canonical & NVIDIA:** Soporte Ubuntu 26.04 LTS Concept para RTX Spark (`ppa:canonical-nvidia/rtx-spark`, `hwe-rtx-spark-meta` y `nvidia-display-carveout`).
- **Comunidad Linux en N1X / OmniBook Ultra 16:** Investigación comunitaria sobre `FFA0.RBUF` / `UPBS()` en plataformas HP N1X (`omarchy-omnibook-ultra-16`, `awesome-rtx-spark`).
