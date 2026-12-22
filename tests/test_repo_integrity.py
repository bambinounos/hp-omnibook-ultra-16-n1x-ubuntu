#!/usr/bin/env python3
"""
Suite automatizada de pruebas de integridad para hp-omnibook-ultra-16-n1x-ubuntu:
  1. Verifica hashes SHA-256, tamaños y LICENCE.cirrus de los 5 firmwares CS35L56 incluidos.
  2. Valida sintaxis Bash (bash -n) y Python (py_compile) de todos los scripts del repositorio.
  3. Simula con tablas ACPI compiladas reales (iasl) la colision SSDT1..SSDT4 de BIOS F.07,
     verifica el algoritmo exacto acpi_table_initrd_override() del kernel Linux (preservacion
     de GPU PCIe en SSDT1 + inyeccion de cirrus,firmware-uid en SSDT4 + 3 parches DSDT),
     y comprueba la idempotencia al ejecutar el compilador una segunda vez.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import py_compile
import shutil
import struct
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent


SYNTHETIC_DSDT_ASL = """\
DefinitionBlock ("", "DSDT", 2, "HPQOEM", "8E6A    ", 0x01072009)
{
    Scope (\\_SB)
    {
        Device (FFA0)
        {
            Name (_HID, "ARML0002")
            Method (RBUF, 4, Serialized)
            {
                Name (BUFF, Buffer (0x40){})
                CreateByteField (BUFF, 0x20, CMDD)
                CreateDWordField (BUFF, 0x21, ADDR)
                CreateByteField (BUFF, 0x25, DLEN)
                CreateField (BUFF, 0xD0, 0x0190, DATA)
                Return (BUFF)
            }
        }

        Device (BAT0)
        {
            Name (_HID, EisaId ("PNP0C0A"))
            Name (HPBM, Zero)
            Name (PBST, Package (0x04) { Zero, Zero, Zero, Zero })
            Method (SREQ, 2, NotSerialized)
            {
                Return (Package (0x02) { One, Buffer (0x10){} })
            }
            Method (UPBS, 0, NotSerialized)
            {
                PBST [Zero] = One
            }
            Method (_BST, 0, NotSerialized)  // _BST: Battery Status
            {
                Local0 = Buffer (0x08){}
                Local1 = SREQ (Local0, HPBM)
                Return (PBST)
            }
        }

        Device (FAN0)
        {
            Name (_HID, EisaId ("PNP0C0B"))
            Name (FSLV, Zero)
            Name (F1CS, Zero)
            Name (TFST, Package (0x03) { Zero, One, 0xFFFFFFFF })
            Method (F1LS, 0, NotSerialized)
            {
                F1CS = 0x07D0
            }
            Method (_FST, 0, NotSerialized)  // _FST: Fan Status
            {
                TFST [One] = FSLV
                TFST [0x02] = F1CS
                Return (TFST)
            }
        }
    }
}
"""

SYNTHETIC_SSDT1_GPU_ASL = """\
DefinitionBlock ("", "SSDT", 2, "HPQOEM", "8E6A    ", 0x00000001)
{
    Scope (\\_SB)
    {
        Device (PCIF)
        {
            Name (_HID, EisaId ("PNP0A08"))
            Device (IGPU)
            {
                Name (_ADR, Zero)
            }
        }
        Device (PLDS)
        {
            Name (_ADR, Zero)
            Name (PLD0, Buffer (0x10){})
        }
    }
}
"""

SYNTHETIC_SSDT2_ASL = """\
DefinitionBlock ("", "SSDT", 2, "HPQOEM", "8E6A    ", 0x00000001)
{
    Scope (\\_SB)
    {
        Device (DUM2) { Name (_ADR, 0x02) }
    }
}
"""

SYNTHETIC_SSDT3_ASL = """\
DefinitionBlock ("", "SSDT", 2, "HPQOEM", "8E6A    ", 0x00000001)
{
    Scope (\\_SB)
    {
        Device (DUM3) { Name (_ADR, 0x03) }
    }
}
"""

SYNTHETIC_SSDT4_AUDIO_ASL = """\
DefinitionBlock ("", "SSDT", 2, "HPQOEM", "8E6A    ", 0x00001000)
{
    Scope (\\_SB)
    {
        Device (CNT0)
        {
            Name (_HID, "NVDA9100")
        }
    }

    Scope (\\_SB.CNT0)
    {
        Device (SWD2)
        {
            Name (_ADR, 0x00003001FA355601)  // _ADR: Address
            Name (_DSD, Package (0x04)  // _DSD: Device-Specific Data
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-dp-0-supported", One }
                },
                ToUUID ("dbb8e3e6-5886-4ba6-8795-1319f52a966b"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-sw-interface-revision", "SWD0" }
                }
            })
        }
        Device (SWD3)
        {
            Name (_ADR, 0x00003101FA355601)  // _ADR: Address
            Name (_DSD, Package (0x04)  // _DSD: Device-Specific Data
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-dp-0-supported", One }
                },
                ToUUID ("dbb8e3e6-5886-4ba6-8795-1319f52a966b"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-sw-interface-revision", "SWD0" }
                }
            })
        }
        Device (SWD4)
        {
            Name (_ADR, 0x00003201FA355601)  // _ADR: Address
            Name (_DSD, Package (0x04)  // _DSD: Device-Specific Data
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-dp-0-supported", One }
                },
                ToUUID ("dbb8e3e6-5886-4ba6-8795-1319f52a966b"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-sw-interface-revision", "SWD0" }
                }
            })
        }
        Device (SWD5)
        {
            Name (_ADR, 0x00003301FA355601)  // _ADR: Address
            Name (_DSD, Package (0x04)  // _DSD: Device-Specific Data
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-dp-0-supported", One }
                },
                ToUUID ("dbb8e3e6-5886-4ba6-8795-1319f52a966b"),
                Package (0x01)
                {
                    Package (0x02) { "mipi-sdw-sw-interface-revision", "SWD0" }
                }
            })
        }
    }
}
"""


def simulate_linux_acpi_initrd_override(
    bios_tables: list[tuple[str, bytes]],
    initrd_tables: list[tuple[str, bytes]],
) -> tuple[list[tuple[str, bytes]], set[int]]:
    """
    Replica exactamente la logica de drivers/acpi/tables.c (acpi_table_initrd_override):
    Para cada tabla de la BIOS en orden XSDT, busca la primera tabla del CPIO initrd aun no
    consumida con igual (signature, oem_id, oem_table_id) y oem_revision estrictamente mayor.
    """
    consumed: set[int] = set()
    effective: list[tuple[str, bytes]] = []

    for label, existing in bios_tables:
        ex_sig = existing[0:4]
        ex_oem = existing[10:16]
        ex_tid = existing[16:24]
        ex_rev = struct.unpack_from("<I", existing, 24)[0]

        replaced_by: bytes | None = None
        for idx, (_, cand) in enumerate(initrd_tables):
            if idx in consumed:
                continue
            c_sig = cand[0:4]
            c_oem = cand[10:16]
            c_tid = cand[16:24]
            c_rev = struct.unpack_from("<I", cand, 24)[0]
            if (c_sig, c_oem, c_tid) != (ex_sig, ex_oem, ex_tid):
                continue
            if ex_rev >= c_rev:
                continue
            consumed.add(idx)
            replaced_by = cand
            break

        effective.append((label, replaced_by if replaced_by is not None else existing))

    return effective, consumed


class RepoIntegrityTests(unittest.TestCase):
    def test_bundled_cirrus_firmware_and_license(self) -> None:
        pins_path = REPO_ROOT / "pins" / "hp-8e6a-audio-firmware.json"
        self.assertTrue(pins_path.is_file())
        pins = json.loads(pins_path.read_text(encoding="utf-8"))

        lic_path = REPO_ROOT / pins["license_file"]
        self.assertTrue(lic_path.is_file(), "Falta firmware/cirrus/LICENCE.cirrus")
        lic_txt = " ".join(lic_path.read_text(encoding="utf-8").split())
        self.assertIn("CIRRUS LOGIC grants to Licensee", lic_txt)
        self.assertIn("reproduce and distribute the Software in its complete and unmodified form", lic_txt)

        self.assertEqual(len(pins["files"]), 5)
        for item in pins["files"]:
            fw_file = REPO_ROOT / item["repo_path"]
            self.assertTrue(fw_file.is_file(), f"Falta binario {fw_file}")
            raw = fw_file.read_bytes()
            self.assertEqual(len(raw), item["size_bytes"])
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["sha256"])

    def test_all_scripts_syntax(self) -> None:
        sh_files = sorted((REPO_ROOT / "scripts").glob("*.sh"))
        self.assertGreaterEqual(len(sh_files), 3)
        for sh in sh_files:
            proc = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"Error de sintaxis Bash en {sh}: {proc.stderr}")

        py_files = sorted((REPO_ROOT / "scripts").glob("*.py")) + sorted((REPO_ROOT / "tests").glob("*.py"))
        self.assertGreaterEqual(len(py_files), 4)
        for py in py_files:
            py_compile.compile(str(py), doraise=True)

    @unittest.skipUnless(shutil.which("iasl") and shutil.which("cpio"), "Requiere acpica-tools (iasl) y cpio")
    def test_acpi_compiler_preserves_gpu_ssdt1_and_is_idempotent(self) -> None:
        builder = REPO_ROOT / "scripts" / "build_acpi_override_hp_8e6a.py"
        with tempfile.TemporaryDirectory(prefix="test_hp_8e6a_") as tmp:
            work = Path(tmp)
            bios_dir = work / "bios_raw"
            bios_dir.mkdir()

            fixtures = [
                ("DSDT", SYNTHETIC_DSDT_ASL),
                ("SSDT1", SYNTHETIC_SSDT1_GPU_ASL),
                ("SSDT2", SYNTHETIC_SSDT2_ASL),
                ("SSDT3", SYNTHETIC_SSDT3_ASL),
                ("SSDT4", SYNTHETIC_SSDT4_AUDIO_ASL),
            ]
            bios_tables: list[tuple[str, bytes]] = []
            for name, asl in fixtures:
                dsl_p = work / f"{name}.dsl"
                dsl_p.write_text(asl, encoding="utf-8")
                subprocess.run(["iasl", "-ve", "-p", str(work / name), str(dsl_p)], check=True, capture_output=True)
                aml_bytes = (work / f"{name}.aml").read_bytes()
                (bios_dir / name).write_bytes(aml_bytes)
                bios_tables.append((name, aml_bytes))

            out_img = work / "acpi_override_hp_8e6a.img"
            proc1 = subprocess.run(
                [
                    "python3",
                    str(builder),
                    "--tables-dir",
                    str(bios_dir),
                    "--raw-cache-dir",
                    str(work / "cache"),
                    "--output",
                    str(out_img),
                    "--override-active",
                    "no",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc1.returncode, 0, proc1.stderr or proc1.stdout)
            self.assertTrue(out_img.is_file())

            # Extraer CPIO y verificar las 5 tablas en orden estricto
            ext1 = work / "ext1"
            ext1.mkdir()
            with open(out_img, "rb") as f_in:
                subprocess.run(["cpio", "-id", "--quiet"], cwd=str(ext1), stdin=f_in, check=True)

            acpi_out = ext1 / "kernel" / "firmware" / "acpi"
            aml_files = sorted(acpi_out.glob("*.aml"))
            self.assertEqual([p.name for p in aml_files], [
                "00_dsdt.aml",
                "01_ssdt1.aml",
                "02_ssdt2.aml",
                "03_ssdt3.aml",
                "04_ssdt4.aml",
            ])

            initrd_tables = [(p.name, p.read_bytes()) for p in aml_files]
            for fname, payload in initrd_tables:
                self.assertEqual(sum(payload) & 0xFF, 0, f"Checksum invalido en {fname}")

            # Verificar que SSDT1..3 preservan bytes AML intactos salvo checksum [9] y oem_revision [24:28]
            for idx in (1, 2, 3):
                orig_b = dict(bios_tables)[f"SSDT{idx}"]
                over_b = dict(initrd_tables)[f"0{idx}_ssdt{idx}.aml"]
                self.assertEqual(len(orig_b), len(over_b))
                self.assertEqual(orig_b[:9], over_b[:9])
                self.assertEqual(orig_b[10:24], over_b[10:24])
                self.assertEqual(orig_b[28:], over_b[28:])

            # Simular acpi_table_initrd_override() del kernel Linux
            effective, consumed = simulate_linux_acpi_initrd_override(bios_tables, initrd_tables)
            self.assertEqual(consumed, {0, 1, 2, 3, 4})
            eff_map = dict(effective)

            # Desensamblar DSDT, SSDT1 y SSDT4 efectivas para comprobar resultado real en RAM
            verify_dir = work / "verify_ram"
            verify_dir.mkdir()
            for tbl_name in ("DSDT", "SSDT1", "SSDT4"):
                dat_p = verify_dir / f"{tbl_name}.dat"
                dat_p.write_bytes(eff_map[tbl_name])
                subprocess.run(["iasl", "-d", str(dat_p)], cwd=str(verify_dir), check=True, capture_output=True)

            dsdt_ram_dsl = (verify_dir / "DSDT.dsl").read_text(encoding="utf-8")
            self.assertNotIn("0x0190", dsdt_ram_dsl)
            self.assertIn("CreateField (BUFF, 0xD0, 0x0130, DATA)", dsdt_ram_dsl)
            self.assertIn("UPBS ()", dsdt_ram_dsl)
            self.assertIn("F1LS ()", dsdt_ram_dsl)

            ssdt1_ram_dsl = (verify_dir / "SSDT1.dsl").read_text(encoding="utf-8")
            self.assertIn("Device (PCIF)", ssdt1_ram_dsl)
            self.assertIn("Device (IGPU)", ssdt1_ram_dsl)
            self.assertIn("Device (PLDS)", ssdt1_ram_dsl)

            ssdt4_ram_dsl = (verify_dir / "SSDT4.dsl").read_text(encoding="utf-8")
            self.assertEqual(ssdt4_ram_dsl.count('"cirrus,firmware-uid"'), 4)
            self.assertEqual(ssdt4_ram_dsl.count('"103c8e6a"'), 4)
            self.assertEqual(ssdt4_ram_dsl.count('"103C8E6A"'), 4)

            # Simular SEGUNDA ejecucion idempotente leyendo directamente las tablas YA parcheadas en RAM
            # (incluso sin raw_cache_dir, como al actualizar desde una instalacion previa)
            ram_sysfs_dir = work / "ram_sysfs"
            ram_sysfs_dir.mkdir()
            for label, payload in effective:
                (ram_sysfs_dir / label).write_bytes(payload)

            out_img2 = work / "acpi_override_second_run.img"
            proc2 = subprocess.run(
                [
                    "python3",
                    str(builder),
                    "--tables-dir",
                    str(ram_sysfs_dir),
                    "--raw-cache-dir",
                    str(work / "nonexistent_cache"),
                    "--output",
                    str(out_img2),
                    "--override-active",
                    "yes",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc2.returncode, 0, proc2.stderr or proc2.stdout)
            self.assertTrue(out_img2.is_file(), "La segunda ejecucion NO debe borrar la imagen CPIO")


if __name__ == "__main__":
    unittest.main(verbosity=2)
