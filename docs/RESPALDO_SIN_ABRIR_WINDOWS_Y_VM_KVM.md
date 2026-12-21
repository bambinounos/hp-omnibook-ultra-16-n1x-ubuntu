# Respaldo 1:1 de Fábrica sin Cuenta Microsoft y Máquina Virtual QEMU/KVM ARM64

Si compras una **HP OmniBook Ultra 16 (N1X)** y quieres instalar Linux puro sin iniciar sesión con una cuenta de Microsoft —pero conservando un respaldo 100% restaurable y montable en una Máquina Virtual—, debes conocer **dos trampas técnicas críticas** que descubrimos en este hardware.

---

## 1. Cómo funciona la "Clear Key" de BitLocker antes del OOBE

De fábrica, la partición principal de Windows 11 ARM64 (`nvme0n1p3`, ~1.9 TB) viene cifrada con **BitLocker Used-Space-Only**, pero en estado *Waiting for Activation*:
- En los metadatos FVE de la partición, el protector de la clave maestra (`VMK`) tiene tipo **`0x0000` (`ClearKey`)** (no está sellada todavía al TPM ni a una cuenta Microsoft).
- Si apagas el equipo antes de iniciar sesión en la pantalla de cuenta Microsoft del OOBE, la *Clear Key* permanece intacta y Linux puede abrir el volumen en modo solo lectura (`dislocker -r -V /dev/nvme0n1p3 -c`).

---

## 2. Las dos trampas al clonar el SSD de 2 TB desde un Live USB

### Trampa 1: Explosión de tamaño con `dislocker` + `ntfsclone` (>850 GB incomprimibles)
- En cifrado BitLocker *Used-Space-Only*, solo los clústeres asignados están cifrados con AES-XTS; el **~96% restante del SSD NVMe de 1.9 TB son ceros puros (`0x00`)** en el dispositivo crudo `/dev/nvme0n1p3`.
- Sin embargo, si Windows llegó a encenderse hasta la pantalla OOBE, puede dejar cientos de GB marcados temporalmente en `$Bitmap` (más `hiberfil.sys` de 64 GB). Si pasas sectores en cero a través de `dislocker`, `dislocker` aplica descifrado AES-XTS sobre `0x00`, convirtiendo ceros en **bloques pseudoaleatorios incomprimibles** que desbordan un USB de 128 GB.
- **Solución:** Clonar **directamente el dispositivo de bloques crudo `/dev/nvme0n1p3`** con `zstd`. Los ~1,840 GiB de ceros en crudo se comprimen a casi nada en pocos minutos, y toda la partición de 1.9 TB ocupa solo **~60–65 GiB** (preservando bit a bit la cabecera BitLocker con su *Clear Key* y evitando errores de puntos de análisis NTFS como `ClickToRun` o `Recovery/OEM`).

### Trampa 2: `systemd-oomd` mata la terminal por caché de páginas (49+ GB)
- En el escritorio Live de Ubuntu (`Swap: 0B`), ejecutar un simple `dd if=/dev/nvme0n1p3 | zstd | split` hacia un pendrive USB lento hace que el kernel acumule **decenas de GB de caché de páginas** dentro del `cgroup` de la terminal (`user@1000.service`).
- Cuando empieza el reclamo de páginas (`Pgscan`) esperando la escritura flash del USB, `systemd-oomd` detecta presión de memoria >50% en `user@1000.service` y **mata la terminal a mitad de la copia** (además de hundir la velocidad del USB por debajo de 2 MB/s).
- **Solución (`scripts/01_clone_factory_nvme_oom_safe.py`):**
  1. Leer el NVMe con **`iflag=direct` (`O_DIRECT`)** (0 bytes de caché de lectura en RAM).
  2. Forzar `os.fdatasync()` + `os.posix_fadvise(..., POSIX_FADV_DONTNEED)` cada **32 MiB** escritos al USB y dividir automáticamente en partes `< 3800 MiB` (compatibles incluso con USB en `FAT32`).
  3. Ejecutarlo en `system.slice` mediante `systemd-run --slice=system.slice --property=MemoryMax=3G`: el consumo total de RAM se mantiene plano en **~128 MB** de principio a fin y la escritura fluye limpia.

---

## 3. Cómo montar el respaldo de fábrica en una Máquina Virtual QEMU/KVM en Ubuntu

Como el host Ubuntu corre sobre ARM64 nativo con `/dev/kvm` activo, puedes arrancar tu Windows 11 ARM64 respaldado dentro de QEMU/KVM a velocidad casi nativa:

1. **No necesitas 1.9 TB libres:** Al descomprimir con `zstd -dc --sparse` sobre un archivo en `ext4` (o convertir a `qcow2`), Linux crea un archivo *sparse* cuyo tamaño lógico es 1.9 TB pero **solo ocupa ~65 GB reales en disco**.
2. **Sin pantalla azul de drivers (`INACCESSIBLE_BOOT_DEVICE`):** Como la imagen original arrancaba desde un SSD NVMe (`stornvme.sys` activo) y tiene BitLocker en *Clear Key* (no atado al TPM físico), al adjuntar el disco virtual con `-device nvme` Windows 11 ARM64 arranca directamente a la primera sin pedir clave de recuperación.
3. **Afinidad de CPU híbrida (`big.LITTLE`):** Fija QEMU a los 10 núcleos de rendimiento Cortex-X925 (`taskset -c 0-9`) para evitar problemas del planificador de Windows ARM con topologías heterogéneas virtualizadas.

### Comandos paso a paso para levantar la VM

```bash
sudo apt update && sudo apt install -y qemu-system-arm qemu-efi-aarch64 qemu-utils swtpm

mkdir -p ~/win11_arm64_vm && cd ~/win11_arm64_vm
IMG_DIR="/media/$USER/TU_USB/IMAGEN_FABRICA_HP"

# 1. Reconstruir el disco completo como archivo sparse (~65 GB reales en ext4)
# Ajusta el tamaño exacto en bytes segun 00_lsblk_bytes.json de tu unidad (2048408248320 para 2 TB)
DISK_BYTES=$(python3 -c "import json; d=json.load(open('$IMG_DIR/00_lsblk_bytes.json')); print(d['blockdevices'][0]['size'])")
truncate -s "$DISK_BYTES" win11_hp_factory.raw
sfdisk win11_hp_factory.raw < "$IMG_DIR/00_tabla_particiones_sfdisk.txt"

LOOP_VM=$(sudo losetup -fP --show win11_hp_factory.raw)
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p1_EFI_system_partition.raw.zst' > ${LOOP_VM}p1"
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p2_Microsoft_reserved_partition.raw.zst' > ${LOOP_VM}p2"
sudo sh -c "cat '$IMG_DIR'/nvme0n1p3_Basic_data_partition.raw.zst.part_* | zstd -dc --sparse > ${LOOP_VM}p3"
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p4_WinRE_diag.ntfsclone.zst' | ntfsclone --restore-image -O ${LOOP_VM}p4 -"
sudo losetup -d "${LOOP_VM}"

# Convertir a qcow2 sparse
qemu-img convert -p -f raw -O qcow2 win11_hp_factory.raw win11_hp_factory.qcow2
rm -f win11_hp_factory.raw

# 2. Iniciar TPM virtual y arrancar Windows 11 ARM64 con KVM
cp /usr/share/AAVMF/AAVMF_VARS.fd ./AAVMF_VARS.fd
mkdir -p ./tpm
swtpm socket --tpm2 --tpmstate dir=./tpm --ctrl type=unixio,path=./tpm/swtpm-sock --daemon

taskset -c 0-9 qemu-system-aarch64 \
  -M virt,gic-version=3 -accel kvm -cpu host -smp 8 -m 16G \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/AAVMF/AAVMF_CODE.fd \
  -drive if=pflash,format=raw,file=./AAVMF_VARS.fd \
  -chardev socket,id=chrtpm,path=./tpm/swtpm-sock \
  -tpmdev emulator,id=tpm0,chardev=chrtpm \
  -device tpm-tis-device,tpmdev=tpm0 \
  -drive file=win11_hp_factory.qcow2,if=none,id=nvme0,format=qcow2 \
  -device nvme,drive=nvme0,serial=HPFACTORY1 \
  -device ramfb -device qemu-xhci -device usb-kbd -device usb-tablet \
  -nic none
```
*(Arrancar la primera vez con `-nic none` facilita crear una cuenta local offline; luego puedes cambiarlo a `-nic user,model=virtio-net-pci` e instalar `virtio-win` ARM64).*

---

## 4. Cómo restaurar el SSD NVMe físico a fábrica al 100%

Desde un Live USB de Ubuntu:

```bash
IMG_DIR="/media/ubuntu/TU_USB/IMAGEN_FABRICA_HP"
(cd "$IMG_DIR" && sha256sum -c SHA256SUMS.txt)

sudo sfdisk /dev/nvme0n1 < "$IMG_DIR/00_tabla_particiones_sfdisk.txt"
sudo partprobe /dev/nvme0n1
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p1_EFI_system_partition.raw.zst' > /dev/nvme0n1p1"
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p2_Microsoft_reserved_partition.raw.zst' > /dev/nvme0n1p2"
sudo sh -c "cat '$IMG_DIR'/nvme0n1p3_Basic_data_partition.raw.zst.part_* | zstd -dc --sparse > /dev/nvme0n1p3"
sudo sh -c "zstd -dc '$IMG_DIR/nvme0n1p4_WinRE_diag.ntfsclone.zst' | ntfsclone --restore-image -O /dev/nvme0n1p4 -"
sync
```
