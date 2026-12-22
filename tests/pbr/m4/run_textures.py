"""Capture or verify M4-T04 material texture probes on Apple Silicon."""

from run_mesh import AssetChecks, BGFX, LIMITS, NATIVE_LIMITS, TOOL, main
from texture_checks import CSV, TOLERANCE, measure, verify_cases


CONTRACT = dict(task="M4-T04", test="ASSET-03", features=["R13"], source_profile=1, evidence_level="E2",
                scope="Offline material inputs and CPU color and shadow coverage decisions",
                configuration="Release", release="unqualified", seed=None, source_limits=LIMITS,
                mesh_limits=NATIVE_LIMITS, texture_command=[str(TOOL.relative_to(BGFX)), "--textures", "LOD"],
                max_abs_error=TOLERANCE, max_probes=256, csv=CSV)
TEXTURES = AssetChecks("texture-cases.json", "test_texture*.py", CONTRACT, measure, verify_cases,
                       ("run_textures.py", "texture_cases.py", "sampler_cases.py", "texture_checks.py"))


if __name__ == "__main__":
    main(__doc__, TEXTURES)
