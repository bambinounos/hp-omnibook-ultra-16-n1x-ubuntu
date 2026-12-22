# Ubuntu 26.04 LTS on HP OmniBook Ultra 16 (`16-bk000` / Board `8E6A`) — NVIDIA RTX Spark™ N1X (ARM64)

> 🇪🇸 **Versión en Español:** **[Leer la Guía completa en Español (`README.md`)](README.md)**

One-command idempotent hardware enablement, dynamic multi-table ACPI compiler, and 4-speaker Cirrus Logic `CS35L56` DSP calibration for **Ubuntu 26.04 LTS (`aarch64`)** on the **HP OmniBook Ultra Laptop 16-bk000** powered by **NVIDIA RTX Spark™ N1X** (20 ARM cores + integrated 6144-core Blackwell GPU `10de:2e03` + up to 128 GB unified LPDDR5x memory).

> **Already wiped Windows without backing up your SSD?**
> **Everything in this repository works 100% standalone — no Windows partition or disk clone required:**
> - ACPI tables (`DSDT` and `SSDT1..SSDT4`) are dumped and patched dynamically from your own live BIOS (`/sys/firmware/acpi/tables/`) while preserving `SSDT1..SSDT3` byte-for-byte so the NVIDIA Blackwell PCIe root bridge (`PCIF`) is never displaced.
> - The 5 unmodified **Cirrus Logic `CS35L56` (`103c:8e6a`) `v3.13.5`** DSP firmware and per-speaker calibration binaries are bundled in [`firmware/cirrus/103c8e6a/`](firmware/cirrus/103c8e6a/) under Cirrus Logic's redistribution license ([`firmware/cirrus/LICENCE.cirrus`](firmware/cirrus/LICENCE.cirrus)) and verified via SHA-256 ([`pins/hp-8e6a-audio-firmware.json`](pins/hp-8e6a-audio-firmware.json)).

---

## 1. Verified Hardware Matrix on Ubuntu 26.04 LTS (`7.0.0-2027-nvidia-bos`)

| Subsystem | Hardware (`HP Board 8E6A`) | Stock Ubuntu | With This Repo | Fix Applied |
| :--- | :--- | :---: | :---: | :--- |
| **CPU (20 cores)** | 10× Cortex-X925 (4.0 GHz) + 10× Cortex-A725 (2.8 GHz) | ✅ | ✅ | `cppc_cpufreq` + `hwe-rtx-spark-meta` |
| **Blackwell GPU + CUDA 13.4** | NVIDIA GB20B RTX Spark N1X (`10de:2e03`, `sm_121`) | ❌ `simpledrm` / AC throttled | ✅ 42–66W + CUDA | `nvidia-driver-620-open` (`>= 620.85.02`) + `RMSkipACPIBattCap=1` + `SSDT1` preservation |
| **Unified Memory (128 GB)** | Samsung LPDDR5x-9400 | ⚠️ ~61 GiB visible | ✅ ~120–124 GiB | `nvidia-display-carveout --set-display-carveout 4096` |
| **16" 2.8K OLED Display** | Samsung `SDC 0x4257` 2880×1800 @ 120 Hz / VRR | ⚠️ No brightness slider | ✅ 120 Hz + backlight | `nvidia_drm` + `/sys/class/backlight/nvidia_0` |
| **99 Wh Battery (`BAT0`)** | ACPI `PNP0C0A` | ❌ Not detected | ✅ Full telemetry | `DSDT`: `FFA0.RBUF` (`0x0130`) + `_BST` → `UPBS()` |
| **140W USB-C Charger (`ADP1`)** | ACPI `ACPI0003` | ❌ Not detected | ✅ Working | `DSDT`: `FFA0.RBUF` unblocks `ADP1._PSR` |
| **EC Fan RPM & Thermals** | `FAN0` (`PNP0C0B`) + `TZ01` | ❌ Stuck at `0 RPM` | ✅ Live RPM polling | `DSDT`: `FFA0.RBUF` + `FAN0._FST` → `F1LS()` |
| **USB-C Power Delivery** | `ucsi_acpi` (`USBC000`) | ❌ `probe error -5` | ✅ `port0` + `port1` | `DSDT`: `FFA0.EC14` no longer aborts in `USC1._DSM` |
| **Quad Speakers + Mic + Jack** | `mt8901-soundwire` + `CS42L43` + 4× `CS35L56` (`103c:8e6a`) | ❌ Uncalibrated + browser audio stalls | ✅ DSP `v3.13.5` calibrated + zero cutouts | `SSDT4` `_DSD` `"cirrus,firmware-uid" = "103c8e6a"` + `103c8e6a` tunings + WirePlumber `mtk_sdw_mc` rule |
| **Wi-Fi 7 + Bluetooth 5.4** | MediaTek `MT7925` (`14c3:7925` / `0e8d:8c38`) | ✅ | ✅ | Native `mt7925e` + `btusb` |
| **5 MP + IR Camera** | Luxvisions `30c9:00fb` | ✅ | ✅ | Native `uvcvideo` |
| **Keyboard / Touchpad / Touch** | ITE + Synaptics + ELAN I2C-HID | ✅ | ✅ | Native `i2c_hid_acpi` |
| **PCIe Gen5 NVMe & SD Reader** | KIOXIA `1e0f:0031` + Realtek `RTS525A` | ✅ | ✅ | Native `nvme` + `rtsx_pci` |
| **Deep Suspend (`deep`)** | S3 / `mem_sleep` `[deep]` | ⚠️ Broken in 620.73 | ✅ Working | Driver `620.85.02+` (`R620 GA3`) from official PPA |
| **ARM64 KVM Virtualization** | `/dev/kvm` + `/dev/tpm0` | ✅ | ✅ | Runs Windows 11 ARM64 / Linux VMs at near-native speed |

---

## 2. Quick Start (1 Command — No Windows Needed)

### Prerequisites
1. Install **Ubuntu 26.04 LTS ARM64 Concept for NVIDIA RTX Spark** (`linux-nvidia-bos` kernel flavour, available from [Canonical's NVIDIA RTX Spark documentation](https://ubuntu.com/docs/nvidia-workstation/how-to/rtx-spark/)).
2. **Set `Secure Boot = Disabled` in BIOS (`F10` → *Security* → *Secure Boot Configuration*):** Required so the Linux kernel accepts early initrd ACPI table overrides (`GRUB_EARLY_INITRD_LINUX_CUSTOM`).

### Run the Installer

```bash
git clone https://github.com/bambinounos/hp-omnibook-ultra-16-n1x-ubuntu.git
cd hp-omnibook-ultra-16-n1x-ubuntu

# Recommended for AI / LLM workstations (includes CUDA 13.4 + NVIDIA Container Toolkit):
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --with-cuda

# Or hardware enablement only (GPU, ~124 GiB RAM, ACPI, calibrated quad speakers):
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh
```

> **First-boot `simpledrm` note:** On a fresh install where GNOME Wayland initially booted on `simpledrm`, the display may freeze at the very end of Step `[7/7]` when `nvidia-driver-620-open` loads `nvidia_drm` and unbinds `simpledrm`. The installer ignores `SIGHUP` (`trap '' HUP`) and logs to `/var/log/hp-8e6a-install.log` so `update-initramfs` and `update-grub` finish cleanly in the background (~30s). Reboot once and everything comes up natively on `nvidia_drm`.

### Verify Everything After Reboot

```bash
bash scripts/02_install_ubuntu_hp_8e6a.sh --status
```

---

## 3. Key Technical Root Causes Solved

1. **`SSDT1..SSDT4` Header Collision Preserving the NVIDIA GPU (`scripts/build_acpi_override_hp_8e6a.py`):**
   In HP BIOS `F.07`, `SSDT1` (which defines the `\_SB.PCIF` PCIe root bridge for the NVIDIA Blackwell GPU and `PLDS`), `SSDT2`, `SSDT3`, and `SSDT4` (SoundWire audio) all share identical ACPI headers (`SSDT` / `HPQOEM` / `8E6A    `). Shipping only a patched `SSDT4` in an initrd CPIO causes Linux's `acpi_table_initrd_override()` to overwrite **instance 0 (`SSDT1`)**, making the NVIDIA GPU disappear (`NVRM: No NVIDIA GPU found`). Our compiler preserves `01_ssdt1.aml..03_ssdt3.aml` byte-for-byte (bumping only `oem_revision` and recalculating the 1-byte checksum without `iasl` recompilation) before `04_ssdt4.aml`, and caches genuine raw BIOS tables in `/var/lib/hp-8e6a-linux/bios_raw/<BIOS_VER>/` so re-runs are 100% idempotent.
2. **Cirrus Logic `CS35L56` `_DSD` `"cirrus,firmware-uid"` Discovery:**
   On `7.0.0-2027-nvidia-bos`, `snd-soc-cs35l56` on ACPI platforms queries `device_property_read_string(dev, "cirrus,firmware-uid", ...)` rather than `_SUB`. Injecting `"cirrus,firmware-uid" = "103c8e6a"` (plus `_SUB = "103C8E6A"`) into `SWD2..SWD5` enables all 4 smart amplifiers to load `v3.13.5` (41 algorithms) and apply individual woofer/tweeter calibration (`rw_l0u0`, `lw_l0u1`, `lt_l0u2`, `rt_l0u3`).
3. **Eliminating Browser/YouTube Audio Cutouts (`mtk_sdw_mc`):**
   PipeWire low-latency WebAudio requests (`quantum = 32`) trigger SoundWire FIFO underruns, and WirePlumber's 5-second idle suspend causes clock-stop desync on `alsa_output.platform-mtk_sdw_mc.HiFi__Speaker__sink`. Setting `default.clock.min-quantum = 1024`, `session.suspend-timeout-seconds = 0`, `api.alsa.period-size = 1024`, and `api.alsa.headroom = 1024` matching `~alsa_.*mtk_sdw_mc.*` eliminates cutouts completely.
4. **`DSDT` `FFA0.RBUF`, `BAT0._BST`, and `FAN0._FST` Fixes:**
   Fixes the `608 > 512` bit `AE_AML_BUFFER_LIMIT` abort in `\_SB.FFA0.RBUF`, routes `BAT0._BST` to `UPBS()`, and prepends `F1LS()` to `FAN0._FST` for real-time fan RPM readings in `lm-sensors`.

---

## 4. Maintenance, Recovery Extraction & Tests

```bash
# Run full read-only system verification (human-readable or JSON)
python3 scripts/04_verify_hp_8e6a.py
python3 scripts/04_verify_hp_8e6a.py --json

# Optional: re-extract CS35L56 firmware from an HP Cloud Recovery USB (PRELOAD/BASE*.SWM)
bash scripts/03_extract_cirrus_firmware.sh --from-recovery-usb /run/media/$USER/HP_RECOVERY

# Rebuild only the ACPI override CPIO (e.g. after a BIOS update)
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --acpi-only

# Remove ACPI override or reset display carveout to factory 64 GB
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --uninstall-acpi
sudo bash scripts/02_install_ubuntu_hp_8e6a.sh --restore-vram

# Run automated repository test suite (SHA-256 pins, syntax, Linux kernel ACPI override simulation)
python3 -m unittest discover -s tests -v
```

---

## 5. FAQ — Why does `NVIDIA X Server Settings` show GPU Memory as *"Unknown"* and `nvidia-smi` show *"Memory-Usage: Not Supported"*?

This is **expected behavior by design** on NVIDIA **Unified Memory Architecture (UMA)** SoCs such as **RTX Spark N1X (`GB20B`)** and **DGX Spark (`GB10`)**:
- `nvidia-settings` (`TotalDedicatedGPUMemory`) and `nvidia-smi`'s global framebuffer summary (`nvmlDeviceGetMemoryInfo`) query a discrete, isolated VRAM pool. Because the 20 ARM cores and the Blackwell GPU share the 128 GB LPDDR5x-9400 unified pool directly, NVML intentionally returns `Operation not supported` (displayed as *"Unknown"* in the legacy X11 GUI).
- **CUDA, Ollama, PyTorch, and Blender see and use the full ~120 GiB** via the CUDA Runtime API (`cudaMemGetInfo`), which `bash scripts/02_install_ubuntu_hp_8e6a.sh --status` queries and displays automatically when CUDA is installed.
- To monitor unified memory and active GPU compute workloads, use `btop`, `free -h`, `nvtop`, or `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`.

---

## Licensing

- **Scripts, ACPI compiler, tests, and documentation:** MIT License ([`LICENSE`](LICENSE)).
- **Bundled unmodified Cirrus Logic `CS35L56` firmware & tunings (`firmware/cirrus/103c8e6a/`):** Redistributed solely for use with Cirrus Logic hardware under [`firmware/cirrus/LICENCE.cirrus`](firmware/cirrus/LICENCE.cirrus). No raw BIOS dumps or HP/Microsoft executables are stored in this repository.
