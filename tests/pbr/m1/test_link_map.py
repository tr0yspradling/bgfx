"""Offline controls for the macOS M1 integration check."""

from pathlib import Path
import unittest

from link_map import audit


ARCHIVE = Path("/build dir/libbgfx.a")
CORE = "_bgfx_get_interface"
FRAME = "__ZN4bgfx3pbr13validateFrameEv"
QUERY = "__ZN4bgfx3pbr12getBuildInfoEv"
DETAIL = "__ZNK4bgfx3pbr6detail4Test3runEv"


def evidence(amalgamated=False, enabled=True):
    core = "amalgamated.o" if amalgamated else "bgfx.o"
    members = f"__.SYMDEF SORTED\n{core}\n"
    symbols = f"\n{core}:\n0000 T {CORE}\n"
    objects = f"# Object files:\n[  1] main.o\n[  2] {ARCHIVE}({core})\n"
    live = f"# Symbols:\n0x0000\t0x0010\t[  2] {CORE}\n"
    if enabled:
        if not amalgamated:
            members += "pbr.o\n"
            symbols += "\npbr.o:\n"
            objects += f"[  3] {ARCHIVE}(pbr.o)\n"
        symbols += f"0010 T {FRAME}\n0020 t {DETAIL}\n0030 T {QUERY}\n"
        live += f"0x0010\t0x0010\t[  {2 if amalgamated else 3}] {FRAME}\n"
        live += f"0x0030\t0x0010\t[  {2 if amalgamated else 3}] {QUERY}\n"
    return dict(archive=ARCHIVE, members=members, symbols=symbols, link_map=objects + live,
                amalgamated=amalgamated, enabled=enabled)


class LinkMapTests(unittest.TestCase):
    def test_owners_and_definition_counts(self):
        for amalgamated, enabled, core, pbr in (
            (False, False, "bgfx.o", None),
            (False, True, "bgfx.o", "pbr.o"),
            (True, False, "amalgamated.o", None),
            (True, True, "amalgamated.o", "amalgamated.o"),
        ):
            with self.subTest(amalgamated=amalgamated, enabled=enabled):
                self.assertEqual(audit(**evidence(amalgamated, enabled)),
                                 dict(core_owner=core, pbr_owner=pbr, pbr_definitions=2 if enabled else 0))

    def test_duplicate_hidden_in_unlinked_member(self):
        for symbol in (FRAME, QUERY, CORE):
            row = evidence()
            row["members"] += "other.o\n"
            row["symbols"] += f"\nother.o:\n0000 T {symbol}\n"
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                audit(**row)

    def test_incorrect_archive_or_incomplete_nm(self):
        for amalgamated, enabled in ((False, False), (True, True), (False, True)):
            row = evidence(amalgamated, enabled)
            row["members"] += "pbr.o\n"
            row["symbols"] += "\npbr.o:\n"
            with self.subTest(amalgamated=amalgamated, enabled=enabled), self.assertRaises(ValueError):
                audit(**row)
        row = evidence()
        row["members"] += "unexamined.o\n"
        with self.assertRaises(ValueError):
            audit(**row)

    def test_disabled_definitions(self):
        for field, extra in (("symbols", f"0010 t {DETAIL}\n"),
                             ("symbols", f"0030 T {QUERY}\n"),
                             ("link_map", f"0x0030\t0x0010\t[  2] {QUERY}\n")):
            row = evidence(amalgamated=True, enabled=False)
            row[field] += extra
            with self.subTest(field=field, extra=extra), self.assertRaises(ValueError):
                audit(**row)

    def test_query_absent_from_both_archive_and_link(self):
        row = evidence()
        for field in ("symbols", "link_map"):
            row[field] = row[field].replace(QUERY, "_other")
        with self.assertRaises(ValueError):
            audit(**row)

    def test_stray_object_or_duplicate_linked_definition(self):
        for extra in (f"[  4] {ARCHIVE}(pbr.o)\n", "[  4] /build/pbr.o\n",
                      f"0x0020\t0x0010\t[  2] {FRAME}\n", f"0x0040\t0x0010\t[  2] {QUERY}\n"):
            row = evidence(amalgamated=True)
            if extra.startswith("["):
                row["link_map"] = row["link_map"].replace("# Symbols:", extra + "# Symbols:")
            else:
                row["link_map"] += extra
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                audit(**row)

    def test_missing_local_or_misowned_definitions(self):
        for field, old, new in (
            ("symbols", f"T {FRAME}", f"t {FRAME}"),
            ("symbols", f"T {QUERY}", f"t {QUERY}"),
            ("symbols", QUERY, "_other"),
            ("symbols", CORE, "_other"),
            ("symbols", "bgfx.o:", "other.o:"),
            ("link_map", f"[  3] {FRAME}", f"[  1] {FRAME}"),
            ("link_map", f"[  3] {QUERY}", f"[  2] {QUERY}"),
            ("link_map", QUERY, "_other"),
            ("link_map", f"[  2] {CORE}", f"[  3] {CORE}"),
            ("link_map", str(ARCHIVE), "/other/libbgfx.a"),
            ("link_map", FRAME, FRAME + "i"),
            ("link_map", "0x0010\t0x0010", "# Dead Stripped Symbols:\n0x0010\t0x0010"),
        ):
            row = evidence()
            row[field] = row[field].replace(old, new)
            with self.subTest(field=field, old=old, new=new), self.assertRaises(ValueError):
                audit(**row)


if __name__ == "__main__":
    unittest.main()
