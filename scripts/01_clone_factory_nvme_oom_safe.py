#!/usr/bin/env python3
"""
01_clone_factory_nvme_oom_safe.py
Clonador completo 1:1 a prueba de OOM (< 130 MiB de RAM) del SSD NVMe de fabrica
de la HP OmniBook Ultra 16 (N1X) hacia un USB/SSD externo de 128 GB+ (FAT32/exFAT/ext4).

Uso recomendado desde el Live USB:
  sudo systemd-run --unit=hp-factory-clone --slice=system.slice \
    --property=MemoryHigh=2G --property=MemoryMax=3G --wait --pipe \
    python3 scripts/01_clone_factory_nvme_oom_safe.py /media/ubuntu/MI_USB/IMAGEN_FABRICA_HP
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

PART_MAX = 3800 * 1024 * 1024  # < 4 GiB para compatibilidad total con FAT32
SYNC_STEP = 32 * 1024 * 1024   # fdatasync + POSIX_FADV_DONTNEED cada 32 MiB
BUF_SIZE = 4 * 1024 * 1024
NVME_DEV = "/dev/nvme0n1"

def run_cmd(cmd: list[str], out_file: str | None = None) -> None:
    if out_file:
        with open(out_file, "wb") as f:
            subprocess.run(cmd, stdout=f, check=True)
    else:
        subprocess.run(cmd, check=True)

def stream_compress_small(cmd_src: list[str], dst_path: str) -> str:
    p1 = subprocess.Popen(cmd_src, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(["zstd", "-T8", "-3", "--check", "-o", dst_path, "-f"], stdin=p1.stdout)
    assert p1.stdout is not None
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError(f"Error comprimiendo hacia {dst_path}")
    subprocess.run(["zstd", "-t", dst_path], check=True)
    h = hashlib.sha256()
    with open(dst_path, "rb") as f:
        while b := f.read(BUF_SIZE):
            h.update(b)
    return h.hexdigest()

def main() -> int:
    if len(sys.argv) < 2:
        print(f"Uso: sudo python3 {sys.argv[0]} /ruta/al/usb_externo/IMAGEN_FABRICA_HP")
        return 1

    out_dir = os.path.abspath(sys.argv[1])
    os.makedirs(out_dir, exist_ok=True)
    sha_entries: list[str] = []

    print(f"[1/4] Guardando tabla GPT y metadatos de {NVME_DEV} en {out_dir}...")
    run_cmd(["sfdisk", "-d", NVME_DEV], os.path.join(out_dir, "00_tabla_particiones_sfdisk.txt"))
    run_cmd(
        ["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,FSTYPE,PARTTYPE,PARTLABEL,LABEL,UUID,PARTUUID", NVME_DEV],
        os.path.join(out_dir, "00_lsblk_bytes.json"),
    )
    gpt_bin = os.path.join(out_dir, "00_gpt_primeros_2MiB.bin")
    run_cmd(["dd", f"if={NVME_DEV}", f"of={gpt_bin}", "bs=1M", "count=2", "status=none"])
    with open(gpt_bin, "rb") as f:
        sha_entries.append(f"{hashlib.sha256(f.read()).hexdigest()}  00_gpt_primeros_2MiB.bin")

    print("[2/4] Clonando particiones auxiliares (p1 EFI, p2 MSR, p4 WinRE)...")
    for p_name, out_name, cmd in [
        ("nvme0n1p1", "nvme0n1p1_EFI_system_partition.raw.zst", ["dd", "if=/dev/nvme0n1p1", "bs=16M", "status=none"]),
        ("nvme0n1p2", "nvme0n1p2_Microsoft_reserved_partition.raw.zst", ["dd", "if=/dev/nvme0n1p2", "bs=16M", "status=none"]),
        ("nvme0n1p4", "nvme0n1p4_WinRE_diag.ntfsclone.zst", ["ntfsclone", "--save-image", "-o", "-", "/dev/nvme0n1p4"]),
    ]:
        if os.path.exists(f"/dev/{p_name}"):
            dst = os.path.join(out_dir, out_name)
            digest = stream_compress_small(cmd, dst)
            sha_entries.append(f"{digest}  {out_name}")
            print(f"  -> {out_name} OK")

    prefix = "nvme0n1p3_Basic_data_partition.raw.zst.part_"
    for old in sorted(glob.glob(os.path.join(out_dir, prefix + "*"))):
        os.unlink(old)

    total_nvme_bytes = os.lseek(os.open("/dev/nvme0n1p3", os.O_RDONLY), 0, os.SEEK_END)
    print(f"[3/4] Clonando /dev/nvme0n1p3 ({total_nvme_bytes/(1024**3):.2f} GiB) con O_DIRECT + fdatasync + DONTNEED...")

    dd_proc = subprocess.Popen(["dd", "if=/dev/nvme0n1p3", "bs=16M", "iflag=direct", "status=none"], stdout=subprocess.PIPE)
    zstd_proc = subprocess.Popen(["zstd", "-T8", "-1", "--check", "-c"], stdin=dd_proc.stdout, stdout=subprocess.PIPE)
    assert dd_proc.stdout is not None and zstd_proc.stdout is not None
    dd_proc.stdout.close()

    part_idx = 0
    part_written = 0
    since_sync = 0
    total_written = 0
    part_hashes: list[tuple[str, str]] = []
    t0 = time.time()
    last_log = t0

    def open_part(idx: int):
        p = os.path.join(out_dir, f"{prefix}{idx:03d}")
        return os.open(p, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644), p, hashlib.sha256()

    fd, part_path, h = open_part(part_idx)
    try:
        while chunk := zstd_proc.stdout.read(BUF_SIZE):
            mv = memoryview(chunk)
            pos = 0
            while pos < len(chunk):
                take = min(PART_MAX - part_written, len(chunk) - pos)
                w = os.write(fd, mv[pos:pos + take])
                h.update(mv[pos:pos + w])
                pos += w
                part_written += w
                since_sync += w
                total_written += w
                if since_sync >= SYNC_STEP:
                    os.fdatasync(fd)
                    try:
                        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                    except OSError:
                        pass
                    since_sync = 0
                if part_written >= PART_MAX:
                    os.fsync(fd)
                    try:
                        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                    except OSError:
                        pass
                    os.close(fd)
                    part_hashes.append((os.path.basename(part_path), h.hexdigest()))
                    part_idx += 1
                    part_written = 0
                    since_sync = 0
                    fd, part_path, h = open_part(part_idx)

            now = time.time()
            if now - last_log >= 15.0:
                last_log = now
                dt = now - t0
                print(
                    f"  -> Escrito en USB: {total_written/(1024**3):.2f} GiB (part_{part_idx:03d}) | "
                    f"{total_written/(1024**2)/dt:.1f} MiB/s | {int(dt)}s",
                    flush=True,
                )
    finally:
        if fd >= 0:
            os.fsync(fd)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            except OSError:
                pass
            os.close(fd)
            if part_written > 0:
                part_hashes.append((os.path.basename(part_path), h.hexdigest()))
            elif os.path.exists(part_path):
                os.unlink(part_path)

    if zstd_proc.wait() != 0 or dd_proc.wait() != 0:
        raise RuntimeError("Fallo dd o zstd durante la clonacion")

    print(f"[4/4] Verificando {len(part_hashes)} partes desde la memoria flash del USB (zstd -t + SHA-256)...")
    t_ver = subprocess.Popen(["zstd", "-t"], stdin=subprocess.PIPE)
    assert t_ver.stdin is not None
    for fname, expected_sha in part_hashes:
        fpath = os.path.join(out_dir, fname)
        rfd = os.open(fpath, os.O_RDONLY)
        vh = hashlib.sha256()
        try:
            while b := os.read(rfd, BUF_SIZE):
                vh.update(b)
                t_ver.stdin.write(b)
            try:
                os.posix_fadvise(rfd, 0, 0, os.POSIX_FADV_DONTNEED)
            except OSError:
                pass
        finally:
            os.close(rfd)
        if vh.hexdigest() != expected_sha:
            raise RuntimeError(f"SHA-256 no coincide en {fname}")
        sha_entries.append(f"{expected_sha}  {fname}")

    t_ver.stdin.close()
    if t_ver.wait() != 0:
        raise RuntimeError("Fallo zstd -t en la verificacion de lectura")

    with open(os.path.join(out_dir, "SHA256SUMS.txt"), "w") as sf:
        sf.write("\n".join(sha_entries) + "\n")
    os.sync()
    print(f"[OK] Clonacion 1:1 completada y verificada ({total_written/(1024**3):.2f} GiB en {out_dir}).")
    return 0

if __name__ == "__main__":
    sys.exit(main())
