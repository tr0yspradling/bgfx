"""Check Darwin archive and static link evidence for M1-T02 and M1-T03."""

from pathlib import Path
import re


CORE = "_bgfx_get_interface"
FRAME = "__ZN4bgfx3pbr13validateFrameE"
QUERY = "__ZN4bgfx3pbr12getBuildInfoEv"


def archive_definitions(members, symbols, *, amalgamated, enabled):
    """Check every member, including those the static link did not extract."""
    core = "amalgamated.o" if amalgamated else "bgfx.o"
    pbr = core if amalgamated else "pbr.o"
    names = [s for s in members.splitlines() if s and not s.startswith("__.SYMDEF")]
    if amalgamated:
        if names != [core]:
            raise ValueError(f"expected only {core} in amalgamated archive, got {names}")
    elif names.count(core) != 1 or names.count(pbr) != int(enabled) or "amalgamated.o" in names:
        raise ValueError(f"wrong ordinary archive members for enabled={enabled}: {names}")

    seen, frames, interfaces, queries = [], [], [], []
    for line in symbols.splitlines():
        if not line:
            continue
        if line.endswith(".o:"):
            seen.append(line[:-1])
            continue
        fields = line.split(maxsplit=2)
        if not seen or len(fields) != 3:
            raise ValueError(f"unexpected nm -U line: {line}")
        _, kind, name = fields
        if not enabled and "4bgfx3pbr" in name:
            raise ValueError(f"disabled archive defines {name} in {seen[-1]}")
        if name == CORE:
            interfaces.append((seen[-1], kind))
        elif name == QUERY:
            queries.append((seen[-1], kind))
        elif name.startswith(FRAME):
            frames.append((seen[-1], kind, name))
    if seen != names:
        raise ValueError("nm member headers differ from ar -t")
    if interfaces != [(core, "T")]:
        raise ValueError(f"expected one global {CORE} in {core}, got {interfaces}")
    if enabled and (len(frames) != 1 or frames[0][:2] != (pbr, "T")):
        raise ValueError(f"expected one global validateFrame in {pbr}, got {frames}")
    if enabled and queries != [(pbr, "T")]:
        raise ValueError(f"expected one global getBuildInfo in {pbr}, got {queries}")
    return [(CORE, core)] + ([(frames[0][2], pbr), (QUERY, pbr)] if enabled else [])


def audit(archive: Path, members: str, symbols: str, link_map: str, *,
          amalgamated: bool, enabled: bool) -> dict:
    """Match the archive definitions to their live symbol owners in an Apple ld map."""
    definitions = archive_definitions(members, symbols, amalgamated=amalgamated, enabled=enabled)
    objects, _, live = link_map.partition("# Symbols:")
    live = live.partition("# Dead Stripped Symbols:")[0]
    owners = {}
    for index, path in re.findall(r"^\[ *(\d+)\]\s+(.+)$", objects, re.MULTILINE):
        if index in owners:
            raise ValueError(f"duplicate link map object index {index}")
        owners[index] = path
    standalone = [path for path in owners.values()
                  if path.endswith("(pbr.o)") or Path(path).name == "pbr.o"]
    if standalone != ([f"{archive}(pbr.o)"] if enabled and not amalgamated else []):
        raise ValueError(f"unexpected standalone PBR objects in link map: {standalone}")

    linked = []
    pattern = r"^0x[\da-fA-F]+\s+0x[\da-fA-F]+\s+\[ *(\d+)\]\s+(\S+)$"
    for index, name in re.findall(pattern, live, re.MULTILINE):
        if not enabled and "4bgfx3pbr" in name:
            raise ValueError(f"disabled link contains {name}")
        if name in (CORE, QUERY) or name.startswith(FRAME):
            linked.append((name, owners.get(index, "<unknown>")))
    expected = [(name, f"{archive}({owner})") for name, owner in definitions]
    if sorted(linked) != sorted(expected):
        raise ValueError(f"expected live definitions {expected}, got {linked}")
    return dict(core_owner=definitions[0][1], pbr_definitions=len(definitions) - 1,
                pbr_owner=definitions[1][1] if enabled else None)
