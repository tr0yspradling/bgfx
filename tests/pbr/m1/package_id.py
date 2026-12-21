"""Derive the M1 development identity before building or running the consumer."""

import hashlib
import json
import re


UPSTREAM = "480b30456b652d39d5bff0e2cdba07755f3bb910"
COMPATIBILITY = "pbr-6/bgfx-178/shader-14/environment-1/asset-0"
T03_COMPATIBILITY = "pbr-1/bgfx-178/shader-14/environment-0/asset-0"
T03_BASE = "c86043ec8d573a93355e5d087beafe0088db30ee"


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
    commits = {repo: git["head"] for repo, git in info["git"].items()}
    if compatibility == T03_COMPATIBILITY:
        # Only the historical reader requests this frozen profile. It
        # checks the live ancestry and ZIP before hashing the archived
        # sources. All six T03 packages were built on the same fork base.
        commits["bgfx"] = T03_BASE
    inputs = {
        "compatibility": compatibility, "upstream": UPSTREAM,
        "commits": commits,
        "local": {path: digest for path, digest in info["local_inputs"].items()
                  if not path.startswith("tests/")},
        "target": "macos-" + info["arch"], "sdk": info["sdk"],
        "compiler_sha256": info["compiler"]["sha256"],
        "route": route, "mode": mode, "recipe": recipe,
    }
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return {"build_id": hashlib.sha256(canonical).hexdigest(), "inputs": inputs}
