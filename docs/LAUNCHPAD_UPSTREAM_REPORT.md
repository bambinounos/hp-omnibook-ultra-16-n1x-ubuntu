# Launchpad Bug Report — Canonical / NVIDIA RTX Spark (`dgx-desktop-defaults` / `linux-nvidia-bos` / `linux-firmware`)

## Where to submit (Official Canonical RTX Spark Tracker)

1. Open in Firefox:
   **https://bugs.launchpad.net/ubuntu/+source/dgx-desktop-defaults/+filebug**
2. Paste the **Summary (Title)** and **Description** below.
3. *(Optional after creating the ticket)* Click **"Also affects distribution"** → add package **`linux-nvidia-bos`** and **`linux-firmware`** so the Ubuntu Kernel, HWE RTX Spark, and Firmware teams all receive it on the same ticket.

---

## Summary (Title)

```text
[RTX Spark N1X] HP OmniBook Ultra 16-bk000 (Board 8E6A, BIOS F.07): ACPI FFA0.RBUF AE_AML_BUFFER_LIMIT breaks BAT0/ADP1/FAN0/TZ01/UCSI + missing CS35L56 (103c:8e6a) firmware & MT8901 SoundWire PipeWire cutouts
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
- OS / Image: Ubuntu 26.04.1 LTS Concept for NVIDIA RTX Spark (rtx-spark-concept-rc4.iso, linux-nvidia-bos 7.0.0-2024.25 / 7.0.0-2027.28, hwe-rtx-spark-meta 1.3ubuntu~26.04.2~rtxspark2)

Summary of 4 Verified Root Causes & Working Fixes
=================================================
Full diagnostic reproduction scripts, ASL patches, and hardware mappings are documented at:
https://github.com/bambinounos/hp-omnibook-ultra-16-n1x-ubuntu

1. [HP BIOS F.07 DSDT Bug] \_SB.FFA0.RBUF AE_AML_BUFFER_LIMIT breaks Battery, AC Adapter, Fans, TZ01, and USB-C UCSI
--------------------------------------------------------------------------------------------------------------------
Symptom:
- /sys/class/power_supply/ is completely empty (BAT0 and ADP1 fail _STA / _PSR).
- /sys/class/typec/ is empty: `ucsi_acpi USBC000:00: ucsi_acpi_dsm: failed to evaluate _DSM 2` -> `probe failed with error -5`.
- ThermalZone TZ01 fails (`No valid trip points!`), hwmon0 `acpi_fan` reports 0 RPM, and `nvidia-ffa ARML0002:00: Failed to execute notify` spams dmesg continuously.
- Kernel log:
  `ACPI BIOS Error (bug): AE_AML_BUFFER_LIMIT, Field [DATA] at bit offset/length 208/400 exceeds size of target Buffer (512 bits)`
  `ACPI Error: Aborting method \_SB.FFA0.RBUF due to previous error (AE_AML_BUFFER_LIMIT)`

Root Cause (DSDT):
In `Device (FFA0)` (`ARML0002`), `Method (RBUF, 4, Serialized)` allocates `Name (BUFF, Buffer (0x40){})` (512 bits), then declares an unused field:
  `CreateField (BUFF, 0xD0, 0x0190, DATA)`  // offset 208 + length 400 = 608 bits > 512 bits!
ACPICA strictly aborts `RBUF`, cascading into failures across `BAT0`, `ADP1._PSR`, `FAN0.F1LS`/`SFNN`, `TZ01._TMP`, `USC1._DSM` (via `FFA0.EC14`, leaving `UCMU` mutex locked), and `FFA0._DSM` Case `0x2F` (EC dynamic power limits `_PL1`/`_PL2`/`PTJK`/`PGPU`).

Verified Fix (for HP BIOS team / ACPICA quirk):
Change `CreateField (BUFF, 0xD0, 0x0190, DATA)` to `CreateField (BUFF, 0xD0, 0x0130, DATA)` (208 + 304 = 512 bits).


2. [HP BIOS F.07 DSDT Bug] \_SB.BAT0._BST calls unimplemented SREQ stub instead of native UPBS()
------------------------------------------------------------------------------------------------
Root Cause (DSDT):
While `_BIF` calls `UPBI()` and `_BIX` calls `UPBX()`, `_BST` calls `SREQ(Local0, HPBM)` against reference FF-A UUID `25cb5207-ac36-427d-aaef-3aa78877d27e` instead of calling HP's native EC polling method `UPBS()` already present in `Device (BAT0)`.

Verified Fix:
Call `UPBS()` and `Return (PBST)` in `\_SB.BAT0._BST`.


3. [HP BIOS F.07 SSDT4 + linux-firmware] Missing _SUB on CS35L56 SoundWire nodes & missing 103c:8e6a DSP firmware
-----------------------------------------------------------------------------------------------------------------
Symptom:
All 4 Cirrus Logic CS35L56 Rev B0 amplifiers (`sdw:0:0:01fa:3556:01:{0..3}`) log:
  `cs35l56 sdw:0:0:01fa:3556:01:0: DSP system name: '(null)'`
  `cs35l56 sdw:0:0:01fa:3556:01:0: FIRMWARE_MISSING`
  `cs35l56 sdw:0:0:01fa:3556:01:0: Calibration disabled due to missing firmware controls`

Root Cause:
1) In `SSDT4`, `Name (_SUB, "8E6A103C")` is declared on `ASD0` (`NVDA9022`) and `CNT0` (`NVDA9100`), but omitted from the four CS35L56 slave devices `\_SB.CNT0.SWD2..SWD5` (`_ADR` `0x00003{0..3}01FA355601`). Because `NVDA9100` is an ACPI platform device rather than PCI, `snd_soc_cs35l56` queries `_SUB` on the child ACPI node and gets `NULL` (or needs fallback to parent `CNT0` `_SUB` byte-order normalized to `103c8e6a`).
2) `linux-firmware` does not yet ship the HP `103c:8e6a` CS35L56 v3.13.5 firmware & tuning binaries (verified mapping from `XuCsMeExt_8E6A_FDL.inf` and ASoC DAPM):
   - `sdw:0:0:01fa:3556:01:0` (`SWD2`, `AMP1`) -> Right Woofer (`b0_dflt_8e6a_rw_l0u0.bin` -> `cs35l56-b0-dsp1-misc-103c8e6a-amp1.bin`)
   - `sdw:0:0:01fa:3556:01:1` (`SWD3`, `AMP2`) -> Left Woofer  (`b0_dflt_8e6a_lw_l0u1.bin` -> `cs35l56-b0-dsp1-misc-103c8e6a-amp2.bin`)
   - `sdw:0:0:01fa:3556:01:2` (`SWD4`, `AMP3`) -> Left Tweeter (`b0_dflt_8e6a_lt_l0u2.bin` -> `cs35l56-b0-dsp1-misc-103c8e6a-amp3.bin`)
   - `sdw:0:0:01fa:3556:01:3` (`SWD5`, `AMP4`) -> Right Tweeter(`b0_dflt_8e6a_rt_l0u3.bin` -> `cs35l56-b0-dsp1-misc-103c8e6a-amp4.bin`)
   - Halo Core DSP firmware: `b0_dflt_35l56_3.13.5.wmfw` -> `cs35l56-b0-dsp1-misc-103c8e6a.wmfw`
   With `_SUB = "103C8E6A"` on `SWD2..SWD5` and these files in `/lib/firmware/cirrus/`, all 4 amplifiers initialize cleanly on `v3.13.5` (41 algorithms, `Calibration applied`, `Tuning PID: 0x103135`).


4. [dgx-desktop-defaults / hwe-rtx-spark-meta] PipeWire / WirePlumber MT8901 SoundWire browser audio stream stalls
------------------------------------------------------------------------------------------------------------------
Symptom:
Playing HTML5/WebAudio video (e.g., YouTube in Firefox) works briefly and then stalls/cuts out with:
  `mtk-soundwire NVDA9100:00: [0]slave alert int IntStatus:0x80004000`
when PipeWire allows `clock.min-quantum = 32` or WirePlumber suspends/resumes `alsa_output.*mt8901*` after 5s idle.

Suggested addition to `dgx-desktop-defaults` (`hwe-rtx-spark-meta`):
Ship PipeWire `default.clock.min-quantum = 1024` alongside a WirePlumber rule matching `~alsa_.*mt8901.*` setting `session.suspend-timeout-seconds = 0`, `api.alsa.period-size = 1024`, and `api.alsa.headroom = 1024`, which completely eliminates the browser audio cutouts in live testing.
```
