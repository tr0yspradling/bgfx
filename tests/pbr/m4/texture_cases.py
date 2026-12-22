"""Original ASSET-03 texels, geometry, materials and encoded source files."""

import struct
import zlib

from schema_cases import Case, encode, glb, uri


COLORS = ((10, 128, 223, 127), (11, 64, 32, 255),
          (255, 16, 200, 128), (0, 240, 96, 0))
NORMALS = ((153, 204, 230, 12), (200, 160, 226, 237),
           (64, 171, 250, 0), (192, 48, 217, 255))
UV0 = ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75))
UV1 = ((0.25, 0.75), (0.25, 0.25), (0.75, 0.75))
COL0 = ((0.5, 1, 0.25, 1), (1, 0.75, 0.5, 0.5), (1, 1, 1, 1))
POINT = dict(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)


def png(pixels, width=2, bits=8):
    """Write exact unsigned RGBA, without color management or premultiplication."""
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    height, remainder = divmod(len(pixels), width)
    if remainder or not height:
        raise ValueError("Incomplete pattern")
    body = bytearray()
    for start in range(0, len(pixels), width):
        body.append(0)
        for p in pixels[start:start + width]:
            body.extend(struct.pack(">4B" if bits == 8 else ">4H", *p))
    header = struct.pack(">2I5B", width, height, bits, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(body, 0)) + chunk(b"IEND", b""))


def segment(marker, data):
    return struct.pack(">BBH", 255, marker, len(data) + 2) + data


def gray_jpeg():
    # Two pixels in a single grayscale block. Zero DC and immediate EOB
    # put both texels at 128, independently of chroma reconstruction.
    codes = bytes([1]) + bytes(16)
    return (b"\xff\xd8" + segment(0xdb, bytes([0]) + bytes([1])*64)
            + segment(0xc0, bytes([8, 0, 1, 0, 2, 1, 1, 17, 0]))
            + segment(0xc4, b"\0" + codes + b"\x10" + codes)
            + segment(0xda, bytes([1, 1, 0, 0, 63, 0])) + b"\x3f\xff\xd9")


def rgb_jpeg(progressive):
    # One constant block per RGB component. Category 9 encodes DC values
    # 256, -256 and 384, yielding exactly 160, 96 and 176 after the IDCT.
    tables = bytes([1]) + bytes(15)
    components = b"".join(bytes([k, 17, 0]) for k in b"RGB")
    header = (b"\xff\xd8" + segment(0xdb, bytes([0]) + bytes([1])*64)
              + segment(0xc2 if progressive else 0xc0, bytes([8, 0, 1, 0, 1, 3]) + components)
              + segment(0xc4, b"\0" + tables + b"\x09\x10" + tables + b"\0"))
    scan = segment(0xda, b"\x03R\0G\0B\0" + bytes([0, 0 if progressive else 63, 0]))
    bits = "".join(f"0{dc:09b}" + ("" if progressive else "0") for dc in (256, 255, 384))
    bits += "1" * (-len(bits) % 8)
    data = int(bits, 2).to_bytes(len(bits)//8, "big").replace(b"\xff", b"\xff\0")
    if progressive:
        for k in b"RGB":
            data += segment(0xda, bytes([1, k, 0, 1, 63, 0])) + b"\x7f"
    return header + scan + data + b"\xff\xd9"


def painted():
    return dict(alphaMode="MASK", doubleSided=True, pbrMetallicRoughness=dict(
        baseColorTexture=dict(index=0), baseColorFactor=[1, 0.5, 0.75, 1],
        metallicRoughnessTexture=dict(index=0), metallicFactor=0.25, roughnessFactor=0.5),
        occlusionTexture=dict(index=0, strength=0.75),
        emissiveTexture=dict(index=0, texCoord=1), emissiveFactor=[0.5, 1, 0.25],
        normalTexture=dict(index=1, texCoord=1, scale=0.5))


def triangle(name, *, material=None, pictures=None, samplers=(POINT,), textures=None, uv0=UV0, uv1=UV1,
             colors=COL0, tangent=True, reflect=True, error=None):
    """The tangent basis is XYZ. The other instance reflects only X."""
    streams = dict(POSITION=[(0, 0, 0), (1, 0, 0), (0, 1, 0)], NORMAL=[(0, 0, 1)]*3)
    if tangent:
        streams["TANGENT"] = [(1, 0, 0, 1)]*3
    for key, values in (("TEXCOORD_0", uv0), ("TEXCOORD_1", uv1), ("COLOR_0", colors)):
        if values is not None:
            streams[key] = values
    raw, views, accessors, attrs = bytearray(), [], [], {}

    def add_view(data):
        raw.extend(bytes(-len(raw) % 4))
        views.append(dict(buffer=0, byteOffset=len(raw), byteLength=len(data)))
        raw.extend(data)
        return len(views) - 1

    for key, values in streams.items():
        width = len(values[0])
        data = b"".join(struct.pack("<" + str(width) + "f", *v) for v in values)
        accessor = dict(bufferView=add_view(data), count=3, componentType=5126, type="VEC" + str(width))
        if key == "POSITION":
            accessor.update(min=[0, 0, 0], max=[1, 1, 0])
        attrs[key] = len(accessors)
        accessors.append(accessor)
    nodes = [dict(mesh=0)]
    if reflect:
        nodes.append(dict(mesh=0, scale=[-1, 1, 1]))
    primitive = dict(attributes=attrs, material=0)
    doc = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=list(range(len(nodes))))],
               nodes=nodes, meshes=[dict(primitives=[primitive])], accessors=accessors, bufferViews=views,
               materials=[painted() if material is None else material])
    if pictures is None:
        pictures = (png(COLORS), png(NORMALS))
    binary = name.endswith(".glb")
    if pictures:
        doc["images"] = []
        for image in pictures:
            mime = "image/jpeg" if image.startswith(b"\xff\xd8") else "image/png"
            doc["images"].append(dict(mimeType=mime, bufferView=add_view(image)) if binary
                                 else dict(uri=uri(mime, image)))
        if samplers:
            doc["samplers"] = list(samplers)
        if textures is None:
            textures = [dict(source=i, sampler=0) if samplers else dict(source=i) for i in range(len(pictures))]
        doc["textures"] = textures
    doc["buffers"] = [dict(byteLength=len(raw))]
    if binary:
        return Case(name, glb(doc, bytes(raw)), error)
    doc["buffers"][0]["uri"] = uri("application/octet-stream", raw)
    return Case(name, encode(doc), error)
