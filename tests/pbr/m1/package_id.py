"""Derive the M1 development identity before building or running the consumer."""

import hashlib
import json
import re


UPSTREAM = "480b30456b652d39d5bff0e2cdba07755f3bb910"
COMPATIBILITY = "pbr-6/bgfx-178/shader-14/environment-1/asset-0"


def verify_versions(root):
    for name, pattern in (
        ("include/bgfx/defines.h", r"#define BGFX_API_VERSION UINT32_C\(178\)"),
        ("tools/shaderc/shaderc.cpp", r"#define BGFX_SHADER_BIN_VERSION 14"),
    ):
        if not re.search(f"^{pattern}$", (root / name).read_text(), re.MULTILINE):
            raise ValueError(f"review PBR package compatibility against {name}")


def package_record(info, route, mode, recipe, *, compatibility=COMPATIBILITY):
    # Include local production changes on top of HEAD. Run paths, times,
    # audits and consumer-only fixtures are not library build inputs.
    inputs = {
        "compatibility": compatibility, "upstream": UPSTREAM,
        "commits": {repo: git["head"] for repo, git in info["git"].items()},
        "local": {path: digest for path, digest in info["local_inputs"].items()
                  if not path.startswith("tests/")},
        "target": "macos-" + info["arch"], "sdk": info["sdk"],
        "compiler_sha256": info["compiler"]["sha256"],
        "route": route, "mode": mode, "recipe": recipe,
    }
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return {"build_id": hashlib.sha256(canonical).hexdigest(), "inputs": inputs}
