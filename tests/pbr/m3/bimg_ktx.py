"""M3-T02 fixed host fixtures. KTX1 revision 4, little endian, no metadata."""
from functools import lru_cache
from pathlib import Path
import struct

SPEC = "https://registry.khronos.org/KTX/specs/1.0/ktxspec.v1.html"
CASES = ((32, 1, 6), (256, 7, 6), (256, 1, 1))
FIELDS = "magic endian type type_size format internal base width height depth layers faces levels keys".split()
HEADER = struct.Struct("<12s13I")


@lru_cache(maxsize=3)
def fixture(edge, levels, faces):
    # GL_HALF_FLOAT / GL_RGBA16F or GL_FLOAT / GL_RGBA32F, both GL_RGBA.
    cube = faces == 6
    scalar, size, internal = (0x140B, 2, 0x881A) if cube else (0x1406, 4, 0x8814)
    out = bytearray(HEADER.pack(b"\xabKTX 11\xbb\r\n\x1a\n", 0x04030201, scalar, size,
                                0x1908, internal, 0x1908, edge, edge, 0, 0, faces, levels, 0))
    pack = struct.Struct("<4e" if cube else "<4f").pack
    for level in range(levels):
        width = edge >> level
        out.extend(struct.pack("<I", width**2 * 4 * size))
        for face in range(faces):
            for y in range(width):
                for x in range(width):
                    # Exactly representable, including HDR and distinct fourth-channel data.
                    r = 2**(face+1) if cube else 0.5 + (y*width + x) * 2**-24
                    out.extend(pack(r, level + 0.25, x / 256, (y+1) / 512))
    return bytes(out)


def differences(blob, *case):
    expected = fixture(*case)
    if len(blob) != len(expected):
        return ["length"]
    errors = [field for field, got, want in zip(FIELDS, HEADER.unpack_from(blob),
                                                HEADER.unpack_from(expected)) if got != want]
    if blob[64:] != expected[64:]:
        errors.append("payload")
    return errors


def audit(dest, report, libs):
    from experiment import build, require, run_command, sha256
    detail = report["bimg_ktx"] = dict(spec=SPEC, scope="host imageParse + imageGetRawData",
                                       samples="RGBA components per input, compared bitwise",
                                       limitation="Use format for channel count. m_hasAlpha may be false for RGBA.")
    binary = build(dest, report, "bimg-ktx", [Path(__file__).with_suffix(".cpp")],
                   flags=["-DBX_CONFIG_DEBUG=0", "-isystem", "../bx/include",
                          "-isystem", "../bimg/include"], libs=libs)
    rows = []
    for name, case in zip(("diffuse", "specular", "lut"), CASES):
        edge, levels, faces = case
        stem = "ktx-" + name
        source, target = dest/(stem+"-typed.ktx"), dest/(stem+"-bimg.ktx")
        expected = fixture(*case)
        with source.open("xb") as stream:
            stream.write(expected)
        log = run_command(dest, report, stem, [binary, name, target], stdin=source)
        actual = target.read_bytes()
        errors = differences(actual, *case)
        detail[name] = dict(typed=sha256(source), written=sha256(target), mismatches=errors,
                            expected=dict(zip(FIELDS[1:], HEADER.unpack_from(expected)[1:])),
                            observed=dict(zip(FIELDS[1:], HEADER.unpack_from(actual)[1:])),
                            alpha_flags=[line for line in log.splitlines() if "hasAlpha" in line])
        require("length" not in errors and "payload" not in errors, stem+" layout mismatch")
        rows.append(dict(stage=stem+"-header", level=0, samples=len(FIELDS),
                         maximum=float(bool(errors)), relative=float(bool(errors)), limit=0.,
                         status="fail" if errors else "pass",
                         note="header error flag (0 expected), mismatched: " + ", ".join(errors)))
        for level in range(levels):
            rows.append(dict(stage=stem, level=level, samples=(edge >> level)**2 * faces * 4,
                             maximum=0., relative=0., limit=0., status="pass",
                             note="typed and bimg containers both preserve exact RGBA bytes"))
    return rows
