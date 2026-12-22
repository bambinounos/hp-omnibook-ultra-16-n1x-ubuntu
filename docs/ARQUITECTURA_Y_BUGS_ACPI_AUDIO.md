# Arquitectura de Hardware, Colisión `SSDT1..4`, Bugs ACPI (BIOS `F.07`) y Audio SoundWire en HP OmniBook Ultra 16 (`8E6A`)

Este documento detalla los hallazgos técnicos reales verificados sobre hardware físico al auditar los buses PCI/USB/I2C/SoundWire, desensamblar los módulos del kernel `7.0.0-2027-nvidia-bos`, analizar las tablas ACPI (`DSDT` y `SSDT1..10`) y cruzar el paquete OEM `XuCsMeExt_8E6A_FDL.inf` de la **HP OmniBook Ultra Laptop 16-bk000** (Board ID `8E6A`, BIOS AMI `F.07` / EC `56.69`).

---

## 1. Inventario de IDs de Hardware (`8E6A`)

- **SoC / CPU:** NVIDIA RTX Spark™ N1X (`aarch64`): 10× ARM Cortex-X925 (`max 4004 MHz`) + 10× ARM Cortex-A725 (`max 2808 MHz`), `cppc_cpufreq`.
- **GPU Integrada (Memoria Unificada):** `000f:01:00.0` — `NVIDIA Corporation GB20B [RTX Spark N1X (6144-core Blackwell RTX GPU)] [10de:2e03] (rev a1)`, Subsystem `103c:8e6a`, `Compute 12.1 (sm_121)`.
- **Puentes PCIe del SoC:** `10de:22ce` (Gen5 x4 NVMe), `10de:22d0` (Gen4 x1 SD/Wi-Fi), `10de:22cf` (×2), `10de:22d1` (GB20B bridge, definido en `SSDT1` bajo `\_SB.PCIF`).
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
  - Controlador: `mt8901-soundwire` (nodo PipeWire/ALSA `mtk_sdw_mc`)
  - Link 0 (`sdw-master-0-0`): 4× amplificadores inteligentes **Cirrus Logic `CS35L56` Rev B0** (`sdw:0:0:01fa:3556:01:{0..3}` → nodos ACPI `SWD2..SWD5`)
  - Link 1 (`sdw-master-0-1`): Códec de jack/micrófonos **Cirrus Logic `CS42L43` Rev A1** (`sdw:0:1:01fa:4243:01` → nodo ACPI `SWD6`)

---

## 2. Los 3 Bugs de `DSDT` en BIOS `F.07`: `FFA0.RBUF`, `BAT0._BST` y `FAN0._FST`

### Bug 2.1 — `\_SB.FFA0.RBUF` (`AE_AML_BUFFER_LIMIT`)
En `Device (FFA0)` (`_HID = "ARML0002"`, puente ARM FF-A hacia el Embedded Controller), el método `RBUF` declara un buffer de **64 bytes (`0x40` = 512 bits)**, pero intenta mapear un campo `DATA` sin uso que rebasa los 512 bits:

```asl
Name (BUFF, Buffer (0x40){})               // 64 bytes = 512 bits
CreateByteField (BUFF, 0x20, CMDD)
CreateDWordField (BUFF, 0x21, ADDR)
CreateByteField (BUFF, 0x25, DLEN)
CreateField (BUFF, 0xD0, 0x0190, DATA)     // BUG: 208 + 400 = 608 bits > 512 bits
```

ACPICA en Linux valida `offset + length <= buffer_size` y aborta `RBUF` por completo, tumbando en cascada:
1. `\_SB.BAT0` (Batería de 99 Wh).
2. `\_SB.ADP1._PSR` (Cargador USB-C de 140W).
3. `\_SB.FAN0.F1LS` (RPM del ventilador en `0x06000530`).
4. `\_TZ.TZ01._TMP` (Temperatura del EC en `0x06000358`).
5. `\_SB.USC1._DSM` (`USBC000` / `ucsi_acpi` falla con `error -5` y deja bloqueado el mutex `FFA0.UCMU`).
6. `\_SB.FFA0._DSM` (Caso `0x2F` de límites dinámicos de potencia `_PL1`, `_PL2`, `PTJK`, `PGPU`).

**Solución:** Cambiar `0x0190` por `0x0130` (`208 + 304 = 512` bits exactos).

### Bug 2.2 — `\_SB.BAT0._BST`
Mientras `_BIF` llama a `UPBI()` y `_BIX` llama a `UPBX()`, `_BST` invoca un stub `SREQ(Local0, HPBM)` contra un UUID FF-A de referencia no implementado. **Solución:** Invocar `UPBS ()` y `Return (PBST)`.

### Bug 2.3 — `\_SB.FAN0._FST` (RPM del ventilador congeladas entre eventos)
`Method (_FST)` devuelve el registro cacheado `F1CS`, el cual solo se refrescaba cuando llegaba una notificación `0x80` (`SFNN`). **Solución:** Invocar `F1LS ()` al inicio de `_FST` para que cada lectura de `sensors` consulte las RPM reales al EC.

---

## 3. La Trampa Crítica de Colisión `SSDT1..SSDT4` (por qué un override ingenuo oculta la GPU NVIDIA)

En la BIOS `F.07`, las cuatro primeras tablas secundarias del XSDT comparten **idéntica firma, OEM ID y OEM Table ID**:

| Tabla en XSDT | Signature | OEM ID | OEM Table ID | OEM Revision | Contenido crítico |
| :--- | :---: | :---: | :--- | :---: | :--- |
| `SSDT1` | `SSDT` | `HPQOEM` | `"8E6A    "` | `0x00000001` | **Puente PCIe `\_SB.PCIF` (GPU NVIDIA `10de:2e03`), `IGPU`, `LCD0` y `PLDS`** |
| `SSDT2` | `SSDT` | `HPQOEM` | `"8E6A    "` | `0x00000001` | Dispositivos auxiliares de plataforma |
| `SSDT3` | `SSDT` | `HPQOEM` | `"8E6A    "` | `0x00000001` | Dispositivos auxiliares de plataforma |
| `SSDT4` | `SSDT` | `HPQOEM` | `"8E6A    "` | `0x00001000` | **Controlador SoundWire `CNT0` y amplificadores `SWD2..SWD6`** |

En el kernel Linux (`drivers/acpi/tables.c`, `acpi_table_initrd_override()`), el emparejamiento compara **únicamente `(signature, oem_id, oem_table_id)`** y verifica `existing->oem_revision < initrd->oem_revision` recorriendo las tablas de la BIOS en orden secuencial y marcando cada archivo del CPIO en `acpi_initrd_installed`.

Si un CPIO en `/boot/acpi_override_hp_8e6a.img` incluye **solo** `dsdt.aml` y `ssdt4.aml` (`oem_rev = 0x1001`):
1. Al evaluar la **primera** `SSDT` del XSDT (`SSDT1`, `oem_rev = 0x1`), el kernel ve que `ssdt4.aml` coincide en `("SSDT", "HPQOEM", "8E6A    ")` y `0x1 < 0x1001`, por lo que **reemplaza `SSDT1` con `ssdt4.aml`**.
2. Como consecuencia, **`\_SB.PCIF` y `PLDS` desaparecen del namespace ACPI** (la GPU NVIDIA Blackwell desaparece del bus PCIe: `NVRM: No NVIDIA GPU found`), y cuando la BIOS carga después la `SSDT4` original en el índice 4 se producen docenas de colisiones `AE_ALREADY_EXISTS` (`\_SB.ASD0`, `\_SB.CNT0`).

**Solución implementada en [`scripts/build_acpi_override_hp_8e6a.py`](../scripts/build_acpi_override_hp_8e6a.py):**
- Empaquetar en orden explícito `00_dsdt.aml`, `01_ssdt1.aml`, `02_ssdt2.aml`, `03_ssdt3.aml` y `04_ssdt4.aml` (`cpio -H newc -R 0:0`).
- Para `SSDT1..SSDT3`, **no recompilar con `iasl`**: conservar sus bytes AML originales de fábrica intactos, incrementando únicamente los 4 bytes de `oem_revision` (`offset 24`) y recalculando el byte de checksum (`offset 9`).
- Además, respaldar en la primera ejecución las tablas crudas de la BIOS en `/var/lib/hp-8e6a-linux/bios_raw/<BIOS_VERSION>/` para que ejecuciones posteriores sean **100% idempotentes**.

---

## 4. Audio SoundWire: 4× Cirrus Logic `CS35L56` (`103c:8e6a`) y Estabilidad `mtk_sdw_mc`

### 4.1 Por qué `_SUB` no era suficiente en Linux 7.0 (`"cirrus,firmware-uid"`)
Al desensamblar `snd-soc-cs35l56.ko.zst` del kernel `7.0.0-2027-nvidia-bos` (`cs35l56_common_probe`), comprobamos que en dispositivos ACPI el driver no consulta `_SUB`, sino que invoca:
```c
device_property_read_string(dev, "cirrus,firmware-uid", &uid);
```
buscando la propiedad dentro del paquete `_DSD` (`daffd814-6eba-4d8c-8a91-bc9bbf4aa301`) de cada nodo esclavo (`SWD2..SWD5`), y luego formatea los nombres de firmware con `-spkid0` (`cs35l56-b0-dsp1-misc-103c8e6a-spkid0.wmfw` y `-spkid0-amp{1..4}.bin` / `-spkid0-l0u{0..3}.bin`).

Inyectando tanto `Name (_SUB, "103C8E6A")` como `Package (0x02) { "cirrus,firmware-uid", "103c8e6a" }` en `SWD2..SWD5`, los 4 amplificadores cargan `DSP v3.13.5` (41 algoritmos) con `Calibration applied` (`Tuning PID: 0x103135, TID: 0x5e0618`):

| Dispositivo SoundWire | Nodo ACPI | ALSA / Link-UID | Posición física | SID verificado | Binario en `firmware/cirrus/103c8e6a/` |
| :--- | :---: | :---: | :--- | :---: | :--- |
| `sdw:0:0:01fa:3556:01:0` | `SWD2` | `AMP1` / `l0u0` | **Right Woofer (RW)** | `0x231009` | `cs35l56-b0-dsp1-misc-103c8e6a-amp1.bin` |
| `sdw:0:0:01fa:3556:01:1` | `SWD3` | `AMP2` / `l0u1` | **Left Woofer (LW)** | `0x231109` | `cs35l56-b0-dsp1-misc-103c8e6a-amp2.bin` |
| `sdw:0:0:01fa:3556:01:2` | `SWD4` | `AMP3` / `l0u2` | **Left Tweeter (LT)** | `0x231209` | `cs35l56-b0-dsp1-misc-103c8e6a-amp3.bin` |
| `sdw:0:0:01fa:3556:01:3` | `SWD5` | `AMP4` / `l0u3` | **Right Tweeter (RT)** | `0x231309` | `cs35l56-b0-dsp1-misc-103c8e6a-amp4.bin` |

### 4.2 Cortes de audio en navegadores (el nodo real es `mtk_sdw_mc`)
En PipeWire/WirePlumber, el sink creado por el perfil UCM `HiFi-cs35l56x4-cs42l43.conf` se denomina **`alsa_output.platform-mtk_sdw_mc.HiFi__Speaker__sink`** (no contiene la cadena `mt8901` en `node.name`, sino en `alsa.card_name`). Una regla de WirePlumber que solo busque `~alsa_output.*mt8901.*` nunca se aplica.

La regla corregida en `/etc/wireplumber/wireplumber.conf.d/51-hp-n1x-soundwire.conf` incluye `~alsa_output.*mtk_sdw_mc.*`, `~alsa_input.*mtk_sdw_mc.*`, `~alsa_.*mt8901.*` y `alsa.card_name = "mt8901-soundwire"`, fijando `session.suspend-timeout-seconds = 0`, `api.alsa.period-size = 1024` y `api.alsa.headroom = 1024` junto con `default.clock.min-quantum = 1024` en PipeWire.

---

## 5. Memoria Unificada (~124 GiB), TDP AC y Transición `simpledrm` → `nvidia_drm`

1. **Display Carveout (`EXPOSED_DISP_FRM`):** Reducir la reserva estática UEFI de `64000 MiB` a `4096 MiB` (`nvidia-display-carveout --set-display-carveout 4096`) libera **~120–124 GiB de RAM unificada** visibles tanto para el kernel Linux como para CUDA 13.4.
2. **TDP de GPU en AC (`RMSkipACPIBattCap=1`):** `options nvidia NVreg_RegistryDwords="RMSkipACPIBattCap=1"` desbloquea los 42–66W de la GPU Blackwell en corriente alterna.
3. **Protección contra caída de `simpledrm` en el primer arranque:** Cuando se instala `linux-modules-nvidia-620-open-*` por primera vez desde una sesión gráfica iniciada sobre `simpledrm`, la carga de `nvidia_drm` desconecta `/dev/dri/card0` debajo de GNOME Wayland. Por ello `02_install_ubuntu_hp_8e6a.sh` ejecuta toda la configuración crítica (pasos 1–6) antes de APT NVIDIA, ignora `SIGHUP` (`trap '' HUP`) y registra toda la salida en `/var/log/hp-8e6a-install.log`.
