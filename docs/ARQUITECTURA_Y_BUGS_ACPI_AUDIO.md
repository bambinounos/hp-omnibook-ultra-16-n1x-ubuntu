# Arquitectura de Hardware, Bugs ACPI (BIOS `F.07`) y Audio SoundWire en HP OmniBook Ultra 16 (`8E6A`)

Este documento detalla los hallazgos técnicos reales obtenidos al auditar el hardware, los buses PCI/USB/I2C/SoundWire, las tablas ACPI descompiladas (`DSDT` y `SSDT1..10`) y el `DriverStore` de fábrica de la **HP OmniBook Ultra Laptop 16-bk000** (Board ID `8E6A`, BIOS AMI `F.07` / EC `56.69`).

---

## 1. Inventario de IDs de Hardware (`8E6A`)

- **SoC / CPU:** NVIDIA RTX Spark™ N1X (`aarch64`): 10× ARM Cortex-X925 (`max 4004 MHz`) + 10× ARM Cortex-A725 (`max 2808 MHz`), `cppc_cpufreq`.
- **GPU Integrada (Memoria Unificada):** `000f:01:00.0` — `NVIDIA Corporation GB20B [RTX Spark N1X (6144-core Blackwell RTX GPU)] [10de:2e03] (rev a1)`, Subsystem `103c:8e6a`.
- **Puentes PCIe del SoC:** `10de:22ce` (Gen5 x4 NVMe), `10de:22d0` (Gen4 x1 SD/Wi-Fi), `10de:22cf` (×2), `10de:22d1` (GB20B bridge).
- **Wi-Fi 7 + Bluetooth 5.4:**
  - Wi-Fi PCIe: `14c3:7925` (`MEDIATEK MT7925 802.11be 160MHz 2x2 [Filogic 360]`, Subsystem `103c:8c94`, driver `mt7925e`).
  - Bluetooth USB: `0e8d:8c38` (`btusb` / `btmtk`).
- **Almacenamiento & Lector SD:**
  - SSD NVMe PCIe 5.0: `1e0f:0031` (`KIOXIA XG10`, driver `nvme`).
  - Lector de tarjetas PCIe: `10ec:525a` (`Realtek RTS525A`, Subsystem `103c:8e6a`, driver `rtsx_pci`).
- **Pantalla:** Panel Samsung OLED 16" (`EDID Manufacturer: SDC`, `Product: 0x4257`, `2880x1800 @ 120 Hz / 60 Hz`, rango VRR `30–120 Hz`, backlight `/sys/class/backlight/nvidia_0`).
- **Cámara + Sensores IIO:** USB `30c9:00fb` (`Luxvisions Innotech Limited HP 5MP Camera` + `HP IR Camera` + 2× nodos `hid_sensor_prox`).
- **Dispositivos de entrada I2C-HID:**
  - Teclado: `MKB0001:00` (`048D:8987` en `NVDA0200:02`)
  - Touchpad: `SYNA3581:00` (`06CB:D019` en `NVDA0200:01`)
  - Pantalla táctil: `ELAN2513:00` (`04F3:44C1` en `NVDA0200:03`)
- **Subsistema de Audio SoundWire (`NVDA9022` / `NVDA9100`):**
  - Controlador: `mt8901-soundwire` (`mt8901_acp_sdw_legacy_mach`)
  - Link 0 (`sdw-master-0-0`): 4× amplificadores inteligentes **Cirrus Logic `CS35L56` Rev B0** (`sdw:0:0:01fa:3556:01:{0..3}` → nodos ACPI `SWD2..SWD5`)
  - Link 1 (`sdw-master-0-1`): Códec de jack/micrófonos **Cirrus Logic `CS42L43` Rev A1** (`sdw:0:1:01fa:4243:01` → nodo ACPI `SWD6`)

---

## 2. El Bug Crítico de `DSDT` en BIOS `F.07`: `\_SB.FFA0.RBUF` (`AE_AML_BUFFER_LIMIT`)

### Síntoma en Linux sin parche
Al arrancar Linux con la BIOS `F.07` sin modificar, `dmesg` registra cientos de errores:
```text
ACPI BIOS Error (bug): AE_AML_BUFFER_LIMIT, Field [DATA] at bit offset/length 208/400 exceeds size of target Buffer (512 bits)
ACPI Error: Aborting method \_SB.FFA0.RBUF due to previous error (AE_AML_BUFFER_LIMIT)
```
Esto deja `/sys/class/power_supply/` completamente vacío (sin batería ni adaptador AC), `/sys/class/typec/` vacío (`ucsi_acpi USBC000:00: probe failed with error -5`), `TZ01` sin puntos térmicos, `acpi_fan` fijo en `0 RPM` y `nvidia-ffa ARML0002:00: Failed to execute notify`.

### Causa raíz exacta en AML (`dsdt.dsl`)
En `Device (FFA0)` (`_HID = "ARML0002"`, interfaz ARM FF-A hacia el Embedded Controller), el método `RBUF` declara un buffer de **64 bytes (`0x40` = 512 bits)**, pero intenta mapear un campo `DATA` que se sale del buffer:

```asl
Name (BUFF, Buffer (0x40){})               // 64 bytes = 512 bits
CreateQWordField (BUFF, Zero, BFX0)
CreateQWordField (BUFF, 0x08, BFX1)
CreateField (BUFF, 0x80, 0x80, BX23)
CreateByteField (BUFF, 0x20, CMDD)
CreateDWordField (BUFF, 0x21, ADDR)
CreateByteField (BUFF, 0x25, DLEN)
CreateField (BUFF, 0xD0, 0x0190, DATA)     // BUG: 0xD0 (208) + 0x0190 (400) = 608 bits > 512 bits!
```

Lo más llamativo es que el símbolo `DATA` **ni siquiera se utiliza** dentro de `RBUF` (fue un error de copia desde `SBUF`). Mientras el intérprete ACPI de Windows tolera declaraciones `CreateField` fuera de rango si no se leen, ACPICA en Linux valida estrictamente `offset + length <= buffer_size` y **aborta la ejecución completa de `RBUF`**.

Al abortar `RBUF`, caen en cascada todos los métodos ACPI que consultan al EC a través de `FFA0.RBUF`:
1. `\_SB.BAT0._STA`, `_BIF`, `_BIX`, `UPBI`, `UPBX`, `UPBS` (Batería de 99 Wh).
2. `\_SB.ADP1._PSR` ( Estado del cargador USB-C de 140W).
3. `\_SB.FAN0.F1LS` y `SFNN` (Lectura de RPM del ventilador en `0x06000530` y notificaciones `0x80`).
4. `\_TZ.TZ01._TMP` (Temperatura del EC en `0x06000358`).
5. `\_SB.USC1._DSM` (`USBC000` / `ucsi_acpi`): los casos 1 y 2 adquieren el mutex `^^FFA0.UCMU` y llaman a `^^FFA0.EC14(...)`, que invoca `RBUF` y aborta dejando incluso el mutex bloqueado.
6. `\_SB.FFA0._DSM` (Caso `0x2F` que envía límites de potencia `_PL1`, `_PL2`, `PTJK` y `PGPU` al EC, y casos `0x12..0x2B` de eventos de teclas `Fn` hacia `WMID.GWEV`).

### Segundo bug en `BAT0._BST`
Además, en `Device (BAT0)`, mientras `_BIF` llama correctamente a `UPBI()` y `_BIX` llama a `UPBX()`, el método `_BST` quedó apuntando a una rutina `SREQ(Local0, HPBM)` (UUID de referencia `25cb5207-ac36-427d-aaef-3aa78877d27e`) en lugar de llamar al método nativo `UPBS()` de HP (que ya existe completo unas líneas más abajo en el propio `DSDT` y lee corriente `0x06000383`, capacidad restante, voltaje `0x06000387` y estado `0x06000382`).

### Solución aplicada
1. En `\_SB.FFA0.RBUF`: cambiar `CreateField (BUFF, 0xD0, 0x0190, DATA)` por `CreateField (BUFF, 0xD0, 0x0130, DATA)` (`208 + 304 = 512` bits exactos).
2. En `\_SB.BAT0._BST`: invocar directamente `UPBS ()` y `Return (PBST)`.
3. Incrementar `OEM Revision` del `DSDT` (`+1`) y cargarlo mediante un archivo CPIO sin comprimir en `/boot/acpi_override_hp_8e6a.img` usando `GRUB_EARLY_INITRD_LINUX_CUSTOM`.

---

## 3. Subsistema de Audio SoundWire: 4× Cirrus Logic `CS35L56` (`103c:8e6a`) y Cortes en YouTube

### Problema A: `FIRMWARE_MISSING` y `DSP system name: '(null)'`
En plataformas x86, el driver `snd_soc_cs35l56` obtiene el Subsystem ID (`103c8e6a`) del controlador de audio PCI. En el chip ARM64 NVIDIA N1X, el controlador SoundWire `NVDA9100` es un dispositivo ACPI de plataforma (no PCI), por lo que Linux evalúa el objeto ACPI `_SUB` directamente en cada nodo esclavo (`SWD2`, `SWD3`, `SWD4`, `SWD5`).

En `ssdt4.dsl`, HP declaró `Name (_SUB, "8E6A103C")` en `ASD0` y `CNT0`, pero **omitió `_SUB` en `SWD2..SWD5`**. Como consecuencia:
- `cs35l56` reporta `DSP system name: '(null)'`.
- Al no conocer el nombre del sistema, `wm_adsp`/`cs_dsp` no puede solicitar las calibraciones individuales `-amp1.bin`..`-amp4.bin`, dejando los 4 altavoces con el firmware ROM antiguo (`v3.4.4`, 37 algoritmos) y sin calibración ni protección (`Calibration disabled`).

### Mapeo físico verificado de los 4 altavoces (`XuCsMeExt_8E6A_FDL.inf` + ASoC `dapm`)
Cruzando `XuCsMeExt_8E6A_FDL.inf` del `DriverStore` de Windows con `/sys/kernel/debug/asoc/mt8901-soundwire/`:

| Dispositivo SoundWire | Nodo ACPI | Prefijo ALSA | Posición física | Archivo en Windows `DriverStore` | Nombre en `/lib/firmware/cirrus/` |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `sdw:0:0:01fa:3556:01:0` | `SWD2` (`u0`) | `AMP1` | **Right Woofer (RW)** | `b0_dflt_8e6a_rw_l0u0.bin` | `cs35l56-b0-dsp1-misc-103c8e6a-amp1.bin` |
| `sdw:0:0:01fa:3556:01:1` | `SWD3` (`u1`) | `AMP2` | **Left Woofer (LW)** | `b0_dflt_8e6a_lw_l0u1.bin` | `cs35l56-b0-dsp1-misc-103c8e6a-amp2.bin` |
| `sdw:0:0:01fa:3556:01:2` | `SWD4` (`u2`) | `AMP3` | **Left Tweeter (LT)** | `b0_dflt_8e6a_lt_l0u2.bin` | `cs35l56-b0-dsp1-misc-103c8e6a-amp3.bin` |
| `sdw:0:0:01fa:3556:01:3` | `SWD5` (`u3`) | `AMP4` | **Right Tweeter (RT)** | `b0_dflt_8e6a_rt_l0u3.bin` | `cs35l56-b0-dsp1-misc-103c8e6a-amp4.bin` |

*(Todos acompañados del firmware DSP Halo Core `b0_dflt_35l56_3.13.5.wmfw` → `cs35l56-b0-dsp1-misc-103c8e6a.wmfw`, que actualiza los 4 chips a `v3.13.5` con 41 algoritmos y `Calibration applied`, `Tuning PID: 0x103135`).*

Al añadir `Name (_SUB, "103C8E6A")` a `SWD2..SWD5` en `ssdt4.aml`, Linux resuelve `103c8e6a` automáticamente y carga la calibración dedicada de cada woofer y tweeter.

### Problema B: Audio funciona unos segundos en YouTube y se corta con error
Cuando Firefox/Chromium reproduce YouTube sin ajustes adicionales:
1. Si `default.clock.min-quantum` está en `32` (por defecto), las peticiones WebAudio de baja latencia provocan *FIFO underrun* en `mtk-soundwire` (`[0]slave alert int IntStatus:0x80004000`).
2. Si WirePlumber suspende el nodo ALSA tras 5 segundos de silencio/buffering (`session.suspend-timeout-seconds = 5`), las transiciones repetidas de *clock-stop* en `mt8901-soundwire` pueden desincronizar el bus y colgar el stream PCM del navegador.

**Solución combinada (incluida en `02_install_ubuntu_hp_8e6a.sh`):**
- PipeWire: `default.clock.min-quantum = 1024`.
- WirePlumber (`51-hp-n1x-soundwire.conf`): `session.suspend-timeout-seconds = 0`, `api.alsa.period-size = 1024`, `api.alsa.headroom = 1024` para los nodos `~alsa_.*mt8901.*`.

---

## 4. Memoria Unificada (128 GB → ~124 GiB) y TDP de GPU en Cargador AC

1. **Reserva UEFI de pantalla (`EXPOSED_DISP_FRM`):**
   - De fábrica, el firmware UEFI reserva `64000 MiB` (~62.5 GiB) de forma estática para framebuffer de pantalla, dejando a Linux con solo `~61.4 GiB`.
   - La variable `DISP_FRM_POLICY` de esta placa soporta `minimum=4096 MiB, maximum=98304 MiB, increment=512 MiB`.
   - Ajustar `nvidia-display-carveout --set-display-carveout 4096` deja 4 GiB para pantallas externas (suficiente para múltiples monitores 4K) y entrega **~122–124 GiB de RAM unificada** al kernel Linux y a CUDA (`sm_121`).
2. **Desbloqueo de potencia GPU en AC (`RMSkipACPIBattCap=1`):**
   - Añadir `options nvidia NVreg_RegistryDwords="RMSkipACPIBattCap=1"` en `/etc/modprobe.d/hp-n1x-nvidia-power.conf` evita que el driver limite el reloj/TDP de la GPU Blackwell en corriente alterna.
