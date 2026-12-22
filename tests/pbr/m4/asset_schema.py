"""CPU reference for the ASSET-01 source subset, independent of the offline compiler."""

from pathlib import Path

from asset_source import (LIMITS, Rejection, buffer_views, check, fingerprint, images,
                          index, integer, objects, read_container)


def unsupported(obj, at, keys):
    for key in keys:
        check(key not in obj, "unsupported-feature", at + "/" + key, f"Unsupported feature {key}")


def declarations(doc, *, supported=()):
    asset = doc.get("asset")
    check(isinstance(asset, dict) and asset.get("version") == "2.0",
          "asset-version", "/asset/version", "Expected glTF 2.0")
    check(asset.get("minVersion", "2.0") == "2.0", "asset-version", "/asset/minVersion",
          "Only glTF 2.0 is supported")
    for field in ("extensionsUsed", "extensionsRequired"):
        names = doc.get(field, [])
        check(isinstance(names, list) and (names or field not in doc)
              and all(isinstance(n, str) and n for n in names) and len(set(names)) == len(names),
              "extensions", "/" + field, "Expected distinct extension names")
    used = set(doc.get("extensionsUsed", []))
    for i, name in enumerate(doc.get("extensionsRequired", [])):
        at = f"/extensionsRequired/{i}"
        if name not in supported:
            raise Rejection("required-extension", at, f"Unsupported extension {name}")
        check(name in used, "extensions", at, "Required extension missing from extensionsUsed")

    def visit(obj, at, depth, core=True):
        check(depth <= LIMITS["json_depth"], "limit", at, "JSON nesting limit exceeded")
        if isinstance(obj, (list, dict)):
            check(len(obj) <= LIMITS["entries"], "limit", at, "Too many entries")
        if isinstance(obj, list):
            for i, item in enumerate(obj):
                visit(item, f"{at}/{i}", depth + 1, core)
        elif isinstance(obj, dict):
            for key, item in obj.items():
                if core and key == "extensions":
                    check(isinstance(item, dict) and item.keys() <= used
                          and all(isinstance(payload, dict) for payload in item.values()),
                          "extensions", at + "/extensions", "Declare extension objects in extensionsUsed")
                visit(item, at + "/" + key, depth + 1, core and key not in ("extras", "extensions"))

    visit(doc, "", 0)
    unsupported(doc, "", ("animations", "skins"))
    return sorted(used.difference(supported))


def accessors(doc, views):
    """Keep the source view and declared bounds. Mesh decoding is a separate check."""
    out, digests = [], {}
    for i, obj in enumerate(objects(doc, "accessors")):
        at = f"/accessors/{i}"
        unsupported(obj, at, ("sparse",))
        view = index(obj.get("bufferView"), views, at + "/bufferView")
        if view not in digests:
            digests[view] = fingerprint(views[view])
        count = integer(obj.get("count"), at + "/count", minimum=1, maximum=LIMITS["elements"])
        offset = integer(obj.get("byteOffset", 0), at + "/byteOffset")
        check(offset < len(views[view]), "view-range", at, "Offset outside view")
        kind = obj.get("type")
        components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
        check(isinstance(kind, str) and kind in components, "structure", at + "/type", "Invalid shape")
        component = obj.get("componentType")
        check(component in (5120, 5121, 5122, 5123, 5125, 5126), "structure", at + "/componentType",
              "Invalid component type")
        normalized = obj.get("normalized", False)
        check(type(normalized) is bool, "structure", at + "/normalized", "Expected a boolean")
        row = dict(componentType=component, type=kind, count=count, byteOffset=offset,
                   normalized=normalized, **digests[view])
        layout = doc["bufferViews"][view]
        if "byteStride" in layout:
            row["byteStride"] = integer(layout["byteStride"], f"/bufferViews/{view}/byteStride",
                                        minimum=4, maximum=252)
        for key in ("min", "max"):
            if key in obj:
                values = obj[key]
                check(isinstance(values, list) and len(values) == components[kind]
                      and all(type(v) in (int, float) for v in values), "structure", at + "/" + key,
                      "Bounds must match the accessor shape")
                row[key] = values
        if "min" in row and "max" in row:
            check(all(a <= b for a, b in zip(row["min"], row["max"])), "bounds", at,
                  "Declared minimum exceeds maximum")
        out.append(row)
    return out


def resolve_defaults(rows, references, field, default):
    # Validate every explicit index against the original source arrays first.
    # Omitted references then share one effective default in the comparison.
    fallback = None
    for obj in references:
        if field not in obj:
            if fallback is None:
                try:
                    fallback = rows.index(default)
                except ValueError:
                    fallback = len(rows)
                    rows.append(default)
            obj[field] = fallback


def texture_inputs(doc, pictures):
    choices = dict(wrapS=(33071, 33648, 10497), wrapT=(33071, 33648, 10497),
                   magFilter=(9728, 9729), minFilter=(9728, 9729, 9984, 9985, 9986, 9987))
    samplers, textures = [], []
    default = dict(wrapS=10497, wrapT=10497)
    for i, obj in enumerate(objects(doc, "samplers")):
        sampler = default.copy()
        for key, allowed in choices.items():
            if key in obj:
                check(obj[key] in allowed, "sampler-value", f"/samplers/{i}/{key}", "Unknown sampler mode")
                sampler[key] = obj[key]
        samplers.append(sampler)
    for i, obj in enumerate(objects(doc, "textures")):
        texture = dict(source=index(obj.get("source"), pictures, f"/textures/{i}/source"))
        if "sampler" in obj:
            texture["sampler"] = index(obj["sampler"], samplers, f"/textures/{i}/sampler")
        textures.append(texture)
    resolve_defaults(samplers, textures, "sampler", default)
    return samplers, textures


def factor(value, at, count=1, low=0, high=1):
    values = [value] if count == 1 else value
    check(isinstance(values, list) and len(values) == count
          and all(type(v) in (int, float) and low <= v <= high for v in values),
          "material-value", at, f"Expected {count} numeric components in [{low}, {high}]")
    return value


def material(obj, at, textures):
    mode = obj.get("alphaMode", "OPAQUE")
    check(mode in ("OPAQUE", "MASK"), "material-mode", at + "/alphaMode",
          f"Unsupported alpha mode {mode!r}, expected OPAQUE or MASK")
    sided = obj.get("doubleSided", False)
    check(type(sided) is bool, "material-value", at + "/doubleSided", "Expected a boolean")
    base = at + "/pbrMetallicRoughness"
    pbr = obj.get("pbrMetallicRoughness", {})
    check(isinstance(pbr, dict), "structure", base, "Expected an object")
    result = dict(alphaMode=mode, doubleSided=sided,
                  baseColor=factor(pbr.get("baseColorFactor", [1] * 4), base + "/baseColorFactor", 4),
                  metallic=factor(pbr.get("metallicFactor", 1), base + "/metallicFactor"),
                  roughness=factor(pbr.get("roughnessFactor", 1), base + "/roughnessFactor"),
                  emissive=factor(obj.get("emissiveFactor", [0] * 3), at + "/emissiveFactor", 3))
    check("alphaCutoff" not in obj or "alphaMode" in obj, "material-value", at + "/alphaCutoff",
          "An explicit cutoff needs an alpha mode")
    cutoff = factor(obj.get("alphaCutoff", 0.5), at + "/alphaCutoff", high=3.4028235e38)
    if mode == "MASK":
        result["alphaCutoff"] = cutoff
    for key in ("baseColorTexture", "metallicRoughnessTexture", "normalTexture",
                "occlusionTexture", "emissiveTexture"):
        parent, prefix = (pbr, base) if key in ("baseColorTexture", "metallicRoughnessTexture") else (obj, at)
        if key not in parent:
            continue
        binding, path = parent[key], prefix + "/" + key
        check(isinstance(binding, dict), "structure", path, "Expected a texture binding")
        ref = dict(index=index(binding.get("index"), textures, path + "/index"),
                   texCoord=index(binding.get("texCoord", 0), (0, 1), path + "/texCoord"))
        if key == "normalTexture":
            ref["scale"] = factor(binding.get("scale", 1), path + "/scale", low=-3.4028235e38, high=3.4028235e38)
        if key == "occlusionTexture":
            ref["strength"] = factor(binding.get("strength", 1), path + "/strength")
        result[key] = ref
    return result


def meshes(doc, data, materials):
    result = []
    for i, mesh in enumerate(objects(doc, "meshes")):
        prefix = f"/meshes/{i}"
        unsupported(mesh, prefix, ("weights",))
        out = []
        for j, obj in enumerate(objects(mesh, "primitives", prefix)):
            at = f"{prefix}/primitives/{j}"
            unsupported(obj, at, ("targets",))
            check(obj.get("mode", 4) == 4, "topology", at + "/mode", "Expected triangles")
            attrs = obj.get("attributes")
            check(isinstance(attrs, dict) and "POSITION" in attrs, "structure", at + "/attributes",
                  "Missing POSITION")
            for key, value in attrs.items():
                path = at + "/attributes/" + key
                check(key in ("POSITION", "NORMAL", "TANGENT", "TEXCOORD_0", "TEXCOORD_1", "COLOR_0"),
                      "unsupported-feature", path, "Unsupported attribute")
                index(value, data, path)
            pos = data[attrs["POSITION"]]
            check(pos["type"] == "VEC3" and pos["componentType"] == 5126
                  and "min" in pos and "max" in pos, "position", at + "/attributes/POSITION",
                  "Expected float VEC3 positions with local bounds")
            item = dict(mode=4, attributes=attrs)
            if "indices" in obj:
                item["indices"] = index(obj["indices"], data, at + "/indices")
            if "material" in obj:
                item["material"] = index(obj["material"], materials, at + "/material")
                for binding in materials[item["material"]].values():
                    if isinstance(binding, dict):
                        uv = "TEXCOORD_" + str(binding["texCoord"])
                        check(uv in attrs, "missing-uv", at + "/attributes", "Missing " + uv)
            out.append(item)
        check(out, "structure", prefix + "/primitives", "Expected at least one primitive")
        result.append(out)
    return result


def scene_description(doc, geometry, requested):
    scenes, nodes = objects(doc, "scenes"), objects(doc, "nodes")
    if "scene" in doc:
        index(doc["scene"], scenes, "/scene")
    if requested is None:
        check("scene" in doc or len(scenes) == 1, "ambiguous-scene", "/scene", "Select one scene")
        requested = doc.get("scene", 0)
    selected = index(requested, scenes, "/scene")
    out = []
    for i, node in enumerate(nodes):
        at = f"/nodes/{i}"
        unsupported(node, at, ("skin", "weights"))
        row = {}
        for key, length in (("matrix", 16), ("scale", 3), ("rotation", 4), ("translation", 3)):
            if key in node:
                values = node[key]
                check(isinstance(values, list) and len(values) == length
                      and all(type(v) in (int, float) for v in values),
                      "structure", at + "/" + key, f"Expected {length} transform components")
                row[key] = values
        check("matrix" not in row or len(row) == 1, "structure", at, "Supply matrix or TRS")
        if "mesh" in node:
            row["mesh"] = index(node["mesh"], geometry, at + "/mesh")
        if "children" in node:
            row["children"] = node_refs(node["children"], nodes, at + "/children")
        out.append(row)
    roots = [node_refs(scene.get("nodes"), nodes, f"/scenes/{i}/nodes")
             for i, scene in enumerate(scenes)]
    return selected, roots[selected], out


def node_refs(values, nodes, at):
    check(isinstance(values, list) and values, "structure", at, "Expected node indices")
    refs = [index(v, nodes, f"{at}/{i}") for i, v in enumerate(values)]
    check(len(refs) == len(set(refs)), "structure", at, "Duplicate node index")
    return refs


def inspect_asset(source, *, scene=None):
    """Return a comparable source record or a single located diagnostic, never a partial scene."""
    source = Path(source)
    root = source.parent.resolve()
    try:
        doc, binary = read_container(source)
        warnings = declarations(doc)
        views, remaining = buffer_views(root, doc, binary)
        data = accessors(doc, views)
        pictures = images(root, doc, views, remaining)
        samplers, textures = texture_inputs(doc, pictures)
        materials = [material(m, f"/materials/{i}", textures)
                     for i, m in enumerate(objects(doc, "materials"))]
        geometry = meshes(doc, data, materials)
        primitives = (item for mesh in geometry for item in mesh)
        resolve_defaults(materials, primitives, "material", material({}, "/materials", textures))
        selected, roots, nodes = scene_description(doc, geometry, scene)
        return dict(scene=dict(scene=selected, roots=roots, nodes=nodes, meshes=geometry, accessors=data,
                               images=pictures, samplers=samplers, textures=textures, materials=materials),
                    warnings=warnings)
    except Rejection as error:
        return dict(error=dict(source=source.name, code=error.code, at=error.at, message=str(error)))
