# Launchpad Bug Report — Canonical / NVIDIA RTX Spark (`dgx-desktop-defaults` / `linux-nvidia-bos` / `linux-firmware`)

## Where to submit (Official Canonical RTX Spark Tracker)

1. Open in browser:
   **https://bugs.launchpad.net/ubuntu/+source/dgx-desktop-defaults/+filebug**
2. Paste the **Summary (Title)** and **Description** below.
3. *(Optional after creating the ticket)* Click **"Also affects distribution"** → add packages **`linux-nvidia-bos`** and **`linux-firmware`** so the Ubuntu Kernel, HWE RTX Spark, and Firmware teams all receive it on the same ticket.

---

## Summary (Title)

```text
[RTX Spark N1X] HP OmniBook Ultra 16-bk000 (Board 8E6A, BIOS F.07): ACPI FFA0.RBUF AE_AML_BUFFER_LIMIT breaks BAT0/ADP1/FAN0/TZ01/UCSI + missing CS35L56 (103c:8e6a) _DSD cirrus,firmware-uid & firmware + mtk_sdw_mc PipeWire cutouts
```

---

## Description (Copy & Paste into Launchpad)

```text
Hardware Platform
=================
- Model: HP OmniBook Ultra Laptop 16-bk000 (NVIDIA RTX Spark N1X / GB20B 10de:2e03)
- Board ID / Subsystem ID: HP 8E6A (103c:8e6a)
- BIOS / EC: AMI F.07 (10/16/2026) / EC 56.69
- Memory: 128 GB LPDDR5x-9400 Unified Memory
- OS / Image: Ubuntu 26.04.1 LTS Concept for NVIDIA RTX Spark (linux-nvidia-bos 7.0.0-2027.28, nvidia-driver-620-open 620.85.02, hwe-rtx-spark-meta 1.3ubuntu~26.04.2~rtxspark2, alsa-ucm-conf 1.2.15.3-1ubuntu1.8~rtxspark2)

Summary of 5 Verified Root Causes & Working Fixes
=================================================
Full reproduction scripts, idempotent multi-SSDT ACPI compiler, SHA-256 firmware manifest, and ASL patches are available at:
https://github.com/bambinounos/hp-omnibook-ultra-16-n1x-ubuntu

1. [HP BIOS F.07 DSDT Bug] \_SB.FFA0.RBUF AE_AML_BUFFER_LIMIT breaks Battery, AC Adapter, Fans, TZ01, and USB-C UCSI
--------------------------------------------------------------------------------------------------------------------
Symptom:
- /sys/class/power_supply/ is empty (BAT0 and ADP1 fail _STA / _PSR).
- /sys/class/typec/ is empty: `ucsi_acpi USBC000:00: ucsi_acpi_dsm: failed to evaluate _DSM 2` -> `probe failed with error -5`.
- ThermalZone TZ01 fails, `acpi_fan` reports 0 RPM, and `nvidia-ffa ARML0002:00: Failed to execute notify` spams dmesg.
- Kernel log:
  `ACPI BIOS Error (bug): AE_AML_BUFFER_LIMIT, Field [DATA] at bit offset/length 208/400 exceeds size of target Buffer (512 bits)`
  `ACPI Error: Aborting method \_SB.FFA0.RBUF due to previous error (AE_AML_BUFFER_LIMIT)`

Root Cause (DSDT):
In `Device (FFA0)` (`ARML0002`), `Method (RBUF, 4, Serialized)` allocates `Name (BUFF, Buffer (0x40){})` (512 bits), then declares an unused field:
  `CreateField (BUFF, 0xD0, 0x0190, DATA)`  // offset 208 + length 400 = 608 bits > 512 bits!
ACPICA aborts `RBUF`, cascading across `BAT0`, `ADP1._PSR`, `FAN0.F1LS`, `TZ01._TMP`, `USC1._DSM` (leaving `UCMU` mutex locked), and `FFA0._DSM` Case `0x2F` (`_PL1`/`_PL2`/`PTJK`/`PGPU`).

Verified Fix:
Change `CreateField (BUFF, 0xD0, 0x0190, DATA)` to `CreateField (BUFF, 0xD0, 0x0130, DATA)` (208 + 304 = 512 bits).


2. [HP BIOS F.07 DSDT Bugs] \_SB.BAT0._BST unimplemented SREQ stub & \_SB.FAN0._FST stale F1CS reading
------------------------------------------------------------------------------------------------------
Root Cause (DSDT):
- In `Device (BAT0)`, `_BIF` calls `UPBI()` and `_BIX` calls `UPBX()`, whereas `_BST` calls `SREQ(Local0, HPBM)` against unimplemented FF-A UUID `25cb5207-ac36-427d-aaef-3aa78877d27e` instead of calling HP's native `UPBS()`.
- In `Device (FAN0)`, `_FST` returns cached `F1CS` without calling `F1LS()` first, leaving `fan1_input` stale between EC notifications.

Verified Fix:
Call `UPBS()` before `Return (PBST)` in `\_SB.BAT0._BST`, and call `F1LS()` at the start of `\_SB.FAN0._FST`.


3. [HP BIOS F.07 SSDT1..SSDT4 Header Collision] Duplicate OEM Table ID "8E6A    " across SSDT1..SSDT4
-----------------------------------------------------------------------------------------------------
Note for HP BIOS Team & Linux ACPI maintainers:
In BIOS F.07, `SSDT1` (which defines `\_SB.PCIF` for the NVIDIA GB20B GPU `10de:2e03` and `PLDS`), `SSDT2`, `SSDT3`, and `SSDT4` (SoundWire audio) all share `Signature="SSDT"`, `OEM ID="HPQOEM"`, `OEM Table ID="8E6A    "`. Please assign distinct `OEM Table ID` strings per SSDT in future BIOS releases (e.g., `F.08+`) so individual SSDT overrides do not collide with `SSDT1`.


4. [HP BIOS F.07 SSDT4 + linux-firmware] Missing _DSD "cirrus,firmware-uid" on CS35L56 nodes & missing 103c8e6a firmware
------------------------------------------------------------------------------------------------------------------------
Symptom:
All 4 Cirrus Logic CS35L56 Rev B0 amplifiers (`sdw:0:0:01fa:3556:01:{0..3}`) stay on ROM firmware `3.4.4 (patched=0)` without speaker protection/calibration.

Root Cause & Verified Fix:
1) In `7.0.0-2027-nvidia-bos`, `snd-soc-cs35l56` (`cs35l56_common_probe`) on ACPI platforms queries `_DSD` property `"cirrus,firmware-uid"` (UUID `daffd814-6eba-4d8c-8a91-bc9bbf4aa301`), which is missing from `\_SB.CNT0.SWD2..SWD5` in `SSDT4`. Adding `Package (0x02) { "cirrus,firmware-uid", "103c8e6a" }` (alongside `Name (_SUB, "103C8E6A")`) causes all 4 amplifiers to request `cirrus/cs35l56-b0-dsp1-misc-103c8e6a-spkid0.wmfw` and `-spkid0-amp{1..4}.bin` (or `-spkid0-l0u{0..3}.bin`).
2) Please upstream HP `103c8e6a` CS35L56 Rev B0 v3.13.5 firmware & tuning files to `linux-firmware` (`cirrus/`):
   - Shared DSP firmware (`35804 B`, sha256 `816853191b40050c31fbeba1c82aff3dab8ab69b30e82e5b9274b7f1d0c10eb6`): `cs35l56-b0-dsp1-misc-103c8e6a-spkid0.wmfw`
   - `SWD2` (`AMP1` / `l0u0`, Right Woofer, `11480 B`, sha256 `e95c110f512231e8f28e5e749caa301165c2fb9d8ce5b5da2f57f4919c3859a6`): `cs35l56-b0-dsp1-misc-103c8e6a-spkid0-amp1.bin`
   - `SWD3` (`AMP2` / `l0u1`, Left Woofer,  `11480 B`, sha256 `eeac56094881e4fd872bfeb866251025e8dce0b98ef06b14892fafc6441f9a9a`): `cs35l56-b0-dsp1-misc-103c8e6a-spkid0-amp2.bin`
   - `SWD4` (`AMP3` / `l0u2`, Left Tweeter, `11448 B`, sha256 `9e31dfffac34e6b478c76e6ef2ce405076cce069f51aeaab2e350f7fada33804`): `cs35l56-b0-dsp1-misc-103c8e6a-spkid0-amp3.bin`
   - `SWD5` (`AMP4` / `l0u3`, Right Tweeter,`11448 B`, sha256 `cf6fb095d0849a4ef1bfeb489302d1508a9d00233fd1c169b1f21c91b2d642ee`): `cs35l56-b0-dsp1-misc-103c8e6a-spkid0-amp4.bin`
   Verified result on live hardware: all 4 amps load `v3.13.5, 41 algorithms`, `Calibration applied`, `Tuning PID: 0x103135, TID: 0x5e0618`, `SID: 0x231009..0x231309`.


5. [dgx-desktop-defaults / hwe-rtx-spark-meta] PipeWire / WirePlumber mtk_sdw_mc SoundWire browser audio stalls
---------------------------------------------------------------------------------------------------------------
Symptom:
HTML5/WebAudio playback (e.g., YouTube) stalls after a few seconds with `mtk-soundwire NVDA9100:00: [0]slave alert int IntStatus:0x80004000` when PipeWire negotiates `clock.min-quantum = 32` or WirePlumber suspends `alsa_output.platform-mtk_sdw_mc.HiFi__Speaker__sink` after 5s idle.

Suggested addition to `dgx-desktop-defaults`:
Ship PipeWire `default.clock.min-quantum = 1024` and a WirePlumber rule matching `~alsa_.*mtk_sdw_mc.*` (and `alsa.card_name = "mt8901-soundwire"`) with `session.suspend-timeout-seconds = 0`, `api.alsa.period-size = 1024`, and `api.alsa.headroom = 1024`.
```
