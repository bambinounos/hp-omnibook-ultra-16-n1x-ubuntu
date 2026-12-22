#!/usr/bin/env python3
r"""
build_acpi_override_hp_8e6a.py
Compilador determinista e idempotente del override ACPI (CPIO sin comprimir)
para la HP OmniBook Ultra Laptop 16-bk000 (Board ID 8E6A, NVIDIA RTX Spark N1X).

Resuelve los fallos de la BIOS de fabrica (F.06 / F.07) sin romper la GPU NVIDIA:
  1. DSDT (\_SB.FFA0.RBUF): Corrige AE_AML_BUFFER_LIMIT (0x0190 -> 0x0130 bits),
     habilitando BAT0, ADP1, FAN0, TZ01, USB-C UCSI (USBC000) y limites dinamicos EC.
  2. DSDT (\_SB.BAT0._BST): Reemplaza el stub SREQ(Local0, HPBM) por UPBS().
  3. DSDT (\_SB.FAN0._FST): Invoca F1LS() en cada lectura para reportar RPM en vivo.
  4. SSDT Audio (SWD2..SWD5): Inyecta Name(_SUB, "103C8E6A") y la propiedad _DSD
     "cirrus,firmware-uid" = "103c8e6a" requerida por snd-soc-cs35l56 en Linux 7.0+.
  5. Preservacion de GPU PCIe (SSDT1..SSDT{k-1}): En BIOS F.07, SSDT1..SSDT4 comparten
     Signature="SSDT", OEM_ID="HPQOEM", OEM_Table_ID="8E6A    ". Para evitar que
     acpi_table_initrd_override() aplique SSDT4 sobre SSDT1 (ocultando el puente PCIe
     PCIF de la GPU NVIDIA Blackwell y PLDS), empaqueta las SSDT previas con igual
     cabecera conservando sus bytes AML originales intactos (solo oem_revision + 1 y
     recalculo de checksum).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile


CS35L56_SLAVES: list[tuple[str, str]] = [
    ("SWD2", "0x00003001FA355601"),
    ("SWD3", "0x00003101FA355601"),
    ("SWD4", "0x00003201FA355601"),
    ("SWD5", "0x00003301FA355601"),
]


def detect_boot_override_active() -> bool:
    for cmd in (["journalctl", "-b", "0", "-k", "--no-pager"], ["dmesg"]):
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and "ACPI: Table Upgrade: override" in proc.stdout:
            return True
    return False


def read_bios_version() -> str:
    p = Path("/sys/class/dmi/id/bios_version")
    if p.is_file():
        val = p.read_text(encoding="utf-8", errors="ignore").strip()
        if val:
            return re.sub(r"[^A-Za-z0-9._-]+", "_", val)
    return "unknown"


def load_ordered_tables(tables_dir: Path) -> tuple[bytes, list[tuple[int, bytes]]]:
    """
    Carga DSDT y SSDT1..SSDT{N} en orden estricto de instancia XSDT.
    Soporta tanto /sys/firmware/acpi/tables/{DSDT,SSDT1..N} como volcados {dsdt.dat,ssdt1.dat..}.
    """
    dsdt_candidates = [tables_dir / "DSDT", tables_dir / "dsdt.dat", tables_dir / "dsdt.aml"]
    dsdt_bytes: bytes | None = None
    for cand in dsdt_candidates:
        if cand.is_file():
            dsdt_bytes = cand.read_bytes()
            break
    if dsdt_bytes is None:
        raise FileNotFoundError(f"No se encontró DSDT en {tables_dir}")

    ssdts: dict[int, bytes] = {}
    for entry in tables_dir.iterdir():
        if not entry.is_file():
            continue
        m = re.fullmatch(r"(?:SSDT|ssdt)(\d+)(?:\.(?:dat|aml))?", entry.name)
        if m:
            idx = int(m.group(1))
            ssdts[idx] = entry.read_bytes()

    # Fallback por si existe un unico 'SSDT' / 'ssdt.dat' sin sufijo numerico
    if not ssdts:
        for single in (tables_dir / "SSDT", tables_dir / "ssdt.dat"):
            if single.is_file():
                ssdts[1] = single.read_bytes()
                break

    ordered = sorted(ssdts.items(), key=lambda kv: kv[0])
    return dsdt_bytes, ordered


def verify_acpi_checksum(raw: bytes, label: str) -> None:
    if len(raw) < 36:
        raise ValueError(f"Tabla ACPI {label} demasiado corta ({len(raw)} bytes).")
    total = sum(raw) & 0xFF
    if total != 0:
        raise ValueError(f"Checksum ACPI inválido en {label}: sum mod 256 = {total}")


def acpi_header_tuple(raw: bytes) -> tuple[bytes, bytes, bytes, int]:
    sig = raw[0:4]
    oem_id = raw[10:16]
    oem_tid = raw[16:24]
    oem_rev = struct.unpack_from("<I", raw, 24)[0]
    return sig, oem_id, oem_tid, oem_rev


def bump_binary_oem_revision(raw: bytes, min_increment: int = 1) -> bytes:
    buf = bytearray(raw)
    old_rev = struct.unpack_from("<I", buf, 24)[0]
    new_rev = old_rev + max(1, min_increment)
    struct.pack_into("<I", buf, 24, new_rev)
    buf[9] = 0
    buf[9] = (-sum(buf)) & 0xFF
    out = bytes(buf)
    verify_acpi_checksum(out, f"{buf[0:4].decode('ascii', 'ignore')}_rev_{new_rev:#x}")
    return out


def disassemble_aml(aml_bytes: bytes, prefix: str, work_dir: Path) -> str:
    dat_path = work_dir / f"{prefix}.dat"
    dsl_path = work_dir / f"{prefix}.dsl"
    dat_path.write_bytes(aml_bytes)
    proc = subprocess.run(
        ["iasl", "-d", str(dat_path)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if not dsl_path.is_file():
        raise RuntimeError(f"iasl -d falló sobre {prefix}: {proc.stderr or proc.stdout}")
    return dsl_path.read_text(encoding="utf-8", errors="replace")


def compile_dsl(dsl_text: str, prefix: str, work_dir: Path) -> bytes:
    dsl_path = work_dir / f"{prefix}.dsl"
    aml_path = work_dir / f"{prefix}.aml"
    dsl_path.write_text(dsl_text, encoding="utf-8")
    proc = subprocess.run(
        ["iasl", "-ve", "-p", str(work_dir / prefix), str(dsl_path)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not aml_path.is_file():
        raise RuntimeError(f"iasl falló compilando {prefix}.dsl:\n{proc.stdout}\n{proc.stderr}")
    aml = aml_path.read_bytes()
    verify_acpi_checksum(aml, f"{prefix}.aml")
    return aml


def bump_dsl_definition_block_rev(dsl: str, increment: int = 1) -> str:
    def _repl(m: re.Match[str]) -> str:
        old_rev = int(m.group(2), 16)
        return f"{m.group(1)}0x{old_rev + increment:08X}"

    patched, count = re.subn(
        r'(DefinitionBlock\s*\(\s*"[^"]*"\s*,\s*"(?:DSDT|SSDT)"\s*,\s*\d+\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*,\s*)(0x[0-9A-Fa-f]+)',
        _repl,
        dsl,
        count=1,
    )
    if count != 1:
        raise RuntimeError("No se encontró cabecera DefinitionBlock para incrementar OEM Revision.")
    return patched


def patch_dsdt_dsl(dsl: str) -> tuple[str, list[str], bool]:
    """
    Aplica parches sobre DSDT. Devuelve (dsl_modificado, lista_cambios_aplicados, ya_tenia_parches_previos).
    """
    applied: list[str] = []
    already_patched = False
    out = dsl

    # 1. FFA0.RBUF buffer overflow (208 + 400 = 608 > 512 bits)
    if "CreateField (BUFF, 0xD0, 0x0190, DATA)" in out:
        out = out.replace(
            "CreateField (BUFF, 0xD0, 0x0190, DATA)",
            "CreateField (BUFF, 0xD0, 0x0130, DATA)",
            1,
        )
        applied.append("FFA0.RBUF (0x0190 -> 0x0130)")
    elif "CreateField (BUFF, 0xD0, 0x0130, DATA)" in out:
        already_patched = True

    # 2. BAT0._BST -> UPBS()
    bst_bug_re = re.compile(
        r'Method \(_BST, 0, NotSerialized\)(?:  // _BST: Battery Status)?\n'
        r'(\s*)\{\n'
        r'(?:(?!            Method ).)*?SREQ\s*\(Local0,\s*HPBM\)(?:(?!            Method ).)*?'
        r'Return \(PBST\)[^\n]*\n'
        r'\1\}',
        flags=re.S,
    )
    if bst_bug_re.search(out):
        out, n = bst_bug_re.subn(
            'Method (_BST, 0, NotSerialized)  // _BST: Battery Status\n'
            '            {\n'
            '                UPBS ()\n'
            '                Return (PBST)\n'
            '            }',
            out,
            count=1,
        )
        if n == 1:
            applied.append("BAT0._BST -> UPBS()")
    elif re.search(r'Method \(_BST, 0, NotSerialized\)[^\n]*\n\s*\{\s*UPBS \(\)', out):
        already_patched = True

    # 3. FAN0._FST -> F1LS() live RPM refresh
    fst_re = re.compile(
        r'(Method \(_FST, 0, NotSerialized\)(?:  // _FST: Fan Status)?\n'
        r'(\s*)\{\n)'
        r'(\s*TFST \[One\] = FSLV)'
    )
    if fst_re.search(out):
        out, n = fst_re.subn(r'\1\2    F1LS ()\n\3', out, count=1)
        if n == 1:
            applied.append("FAN0._FST -> F1LS()")
    elif re.search(r'Method \(_FST, 0, NotSerialized\)[^\n]*\n\s*\{\s*F1LS \(\)', out):
        already_patched = True

    return out, applied, already_patched


def patch_audio_ssdt_dsl(dsl: str) -> tuple[str, list[str], bool]:
    """
    Aplica _SUB = "103C8E6A" y _DSD "cirrus,firmware-uid" = "103c8e6a" sobre SWD2..SWD5.
    """
    applied: list[str] = []
    already_patched = False
    out = dsl

    for dev, adr in CS35L56_SLAVES:
        dev_block_re = re.compile(
            rf'(        Device \({dev}\)\n'
            rf'        \{{\n'
            rf'            Name \(_ADR, {adr}\)[^\n]*\n)'
            rf'((?:            Name \(_SUB, "[^"]+"\)[^\n]*\n)?)'
            rf'(            Name \(_DSD, Package \(0x04\)[^\n]*\n'
            rf'            \{{\n'
            rf'                ToUUID \("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"\)[^\n]*\n'
            rf'                Package \()(0x[0-9A-Fa-f]+)(\)\n'
            rf'                \{{\n)'
            rf'(.*?)'
            r'(\n                \}\s*,)',
            flags=re.S,
        )
        m = dev_block_re.search(out)
        if not m:
            continue

        has_sub = "_SUB" in m.group(2)
        has_uid = '"cirrus,firmware-uid"' in m.group(6)
        if has_sub and has_uid:
            already_patched = True
            continue

        sub_line = m.group(2) if has_sub else '            Name (_SUB, "103C8E6A")  // _SUB: Subsystem ID\n'
        old_cnt = int(m.group(4), 16)
        new_cnt = old_cnt if has_uid else (old_cnt + 1)
        uid_entry = (
            ""
            if has_uid
            else (
                '                    Package (0x02)\n'
                '                    {\n'
                '                        "cirrus,firmware-uid", \n'
                '                        "103c8e6a"\n'
                '                    }, \n\n'
            )
        )
        replacement = (
            f"{m.group(1)}{sub_line}{m.group(3)}0x{new_cnt:02X}{m.group(5)}"
            f"{uid_entry}{m.group(6)}{m.group(7)}"
        )
        out = out[: m.start()] + replacement + out[m.end() :]
        applied.append(f"{dev}(_SUB+cirrus,firmware-uid)")

    return out, applied, already_patched


def build_cpio_archive(entries: list[tuple[str, bytes]], output_path: Path, work_dir: Path) -> None:
    cpio_root = work_dir / "cpio_root"
    acpi_dir = cpio_root / "kernel" / "firmware" / "acpi"
    acpi_dir.mkdir(parents=True, exist_ok=True)

    manifest_paths = [
        "kernel",
        "kernel/firmware",
        "kernel/firmware/acpi",
    ]
    for fname, payload in entries:
        verify_acpi_checksum(payload, fname)
        (acpi_dir / fname).write_bytes(payload)
        manifest_paths.append(f"kernel/firmware/acpi/{fname}")

    tmp_out = work_dir / "acpi_override.img.tmp"
    with open(tmp_out, "wb") as out_f:
        proc = subprocess.run(
            ["cpio", "-H", "newc", "-R", "0:0", "--create", "--quiet"],
            input="\n".join(manifest_paths) + "\n",
            cwd=str(cpio_root),
            stdout=out_f,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"Error creando archivo CPIO: {proc.stderr}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tmp_out, output_path)
    os.chmod(output_path, 0o644)


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila /boot/acpi_override_hp_8e6a.img de forma segura e idempotente.")
    parser.add_argument(
        "--tables-dir",
        type=Path,
        default=Path("/sys/firmware/acpi/tables"),
        help="Directorio con tablas ACPI (por defecto: /sys/firmware/acpi/tables).",
    )
    parser.add_argument(
        "--raw-cache-dir",
        type=Path,
        default=None,
        help="Directorio para cachear tablas crudas originales de la BIOS activa.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("/boot/acpi_override_hp_8e6a.img"),
        help="Ruta del archivo CPIO de salida (por defecto: /boot/acpi_override_hp_8e6a.img).",
    )
    parser.add_argument(
        "--override-active",
        choices=("auto", "yes", "no"),
        default="auto",
        help="Indica si el kernel actual ya arrancó con un override ACPI activo.",
    )
    args = parser.parse_args()

    bios_ver = read_bios_version()
    if args.override_active == "auto":
        override_active = detect_boot_override_active()
    else:
        override_active = args.override_active == "yes"

    raw_cache = args.raw_cache_dir
    if raw_cache is None and os.geteuid() == 0 and args.tables_dir == Path("/sys/firmware/acpi/tables"):
        raw_cache = Path(f"/var/lib/hp-8e6a-linux/bios_raw/{bios_ver}")

    using_raw_bios = False
    source_dir = args.tables_dir

    if raw_cache is not None and (raw_cache / "DSDT").is_file():
        source_dir = raw_cache
        using_raw_bios = True
    elif not override_active:
        using_raw_bios = True
        if raw_cache is not None:
            try:
                dsdt_raw, ssdts_raw = load_ordered_tables(args.tables_dir)
                raw_cache.mkdir(parents=True, exist_ok=True)
                (raw_cache / "DSDT").write_bytes(dsdt_raw)
                for idx, sbytes in ssdts_raw:
                    (raw_cache / f"SSDT{idx}").write_bytes(sbytes)
                source_dir = raw_cache
                print(f"  -> Respaldo inmutable de tablas ACPI nativas (BIOS {bios_ver}) guardado en {raw_cache}")
            except PermissionError:
                pass

    dsdt_bytes, ssdts = load_ordered_tables(source_dir)
    verify_acpi_checksum(dsdt_bytes, "DSDT_origen")

    with tempfile.TemporaryDirectory(prefix="hp_8e6a_acpi_") as tmp_s:
        work_dir = Path(tmp_s)
        cpio_entries: list[tuple[str, bytes]] = []

        # 1. Procesar DSDT
        dsdt_dsl = disassemble_aml(dsdt_bytes, "dsdt_src", work_dir)
        dsdt_patched_dsl, dsdt_changes, dsdt_already = patch_dsdt_dsl(dsdt_dsl)

        if dsdt_changes:
            # Si venimos de tablas ya overrideadas sin cache crudo, subir +1 adicional garantiza superar a la BIOS
            dsdt_patched_dsl = bump_dsl_definition_block_rev(dsdt_patched_dsl, increment=1)
            dsdt_out_aml = compile_dsl(dsdt_patched_dsl, "dsdt_fixed", work_dir)
            cpio_entries.append(("00_dsdt.aml", dsdt_out_aml))
            print(f"  -> DSDT compilado con parches: {', '.join(dsdt_changes)}")
        elif not using_raw_bios and dsdt_already:
            # Ya estaba parcheado en RAM: conservar bytes actuales en el CPIO para no perder el arreglo al reiniciar
            cpio_entries.append(("00_dsdt.aml", dsdt_bytes))
            print("  -> DSDT activo ya contiene los 3 parches; preservando 00_dsdt.aml.")

        # 2. Localizar SSDT de Audio SoundWire (CS35L56 SWD2..SWD5)
        audio_pos: int | None = None
        audio_idx: int | None = None
        audio_dsl: str = ""
        for pos, (idx, sbytes) in enumerate(ssdts):
            dsl_txt = disassemble_aml(sbytes, f"ssdt{idx}_src", work_dir)
            if "0x00003001FA355601" in dsl_txt:
                audio_pos = pos
                audio_idx = idx
                audio_dsl = dsl_txt
                break

        if audio_pos is not None and audio_idx is not None:
            audio_raw = ssdts[audio_pos][1]
            audio_sig, audio_oem, audio_tid, _ = acpi_header_tuple(audio_raw)
            ssdt_patched_dsl, ssdt_changes, ssdt_already = patch_audio_ssdt_dsl(audio_dsl)

            need_audio_in_cpio = bool(ssdt_changes) or (not using_raw_bios and ssdt_already)
            if need_audio_in_cpio:
                # Preservar todas las SSDT anteriores en el XSDT con identico (Signature, OEM_ID, OEM_Table_ID)
                for prev_idx, prev_bytes in ssdts[:audio_pos]:
                    p_sig, p_oem, p_tid, p_rev = acpi_header_tuple(prev_bytes)
                    if (p_sig, p_oem, p_tid) == (audio_sig, audio_oem, audio_tid):
                        if using_raw_bios:
                            safe_prev = bump_binary_oem_revision(prev_bytes, min_increment=1)
                        else:
                            # Si ya viene de un override en RAM (p_rev >= 2), conservar o subir si estaba en 1
                            safe_prev = bump_binary_oem_revision(prev_bytes, min_increment=1) if p_rev <= 1 else prev_bytes
                            verify_acpi_checksum(safe_prev, f"SSDT{prev_idx}")
                        cpio_entries.append((f"{prev_idx:02d}_ssdt{prev_idx}.aml", safe_prev))
                        print(
                            f"  -> SSDT{prev_idx} preservada binariamente (protege puente PCIe GPU NVIDIA y PLDS)."
                        )

                if ssdt_changes:
                    ssdt_patched_dsl = bump_dsl_definition_block_rev(ssdt_patched_dsl, increment=1)
                    audio_out_aml = compile_dsl(ssdt_patched_dsl, f"ssdt{audio_idx}_fixed", work_dir)
                    cpio_entries.append((f"{audio_idx:02d}_ssdt{audio_idx}.aml", audio_out_aml))
                    print(f"  -> SSDT{audio_idx} compilada con parches: {', '.join(ssdt_changes)}")
                else:
                    cpio_entries.append((f"{audio_idx:02d}_ssdt{audio_idx}.aml", audio_raw))
                    print(f"  -> SSDT{audio_idx} activa ya contiene _SUB y cirrus,firmware-uid; preservando.")

        if not cpio_entries:
            print("STATUS=NO_OVERRIDE_NEEDED (La BIOS nativa ya incluye todas las correcciones).")
            if args.output.is_file():
                args.output.unlink()
            return 0

        build_cpio_archive(cpio_entries, args.output, work_dir)
        print(
            f"STATUS=OVERRIDE_BUILT ({len(cpio_entries)} tablas empaquetadas en {args.output}, "
            f"{args.output.stat().st_size} bytes)"
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
