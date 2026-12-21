"""Capture or verify M4-T03 tangent frames and tilted normal errors on Apple Silicon."""

from run_mesh import AssetChecks, BGFX, LIMITS, NATIVE_LIMITS, TOOL, main
from tangent_checks import CSV, LIMIT, TILT, measure, verify_cases


CONTRACT = dict(task="M4-T03", test="ASSET-02", source_profile=1, evidence_level="E2",
                scope="Authored and generated tangent frames, mirrored seams and negative transforms",
                configuration="Release", release="unqualified", seed=None, source_limits=LIMITS,
                mesh_limits=NATIVE_LIMITS, tangent_command=[str(TOOL.relative_to(BGFX)), "--tangents", *map(str, TILT)],
                max_normal_error_degrees=LIMIT, csv=CSV)
TANGENTS = AssetChecks("tangent-cases.json", "test_tangent*.py", CONTRACT, measure, verify_cases,
                       ("run_tangents.py", "tangent_cases.py", "tangent_checks.py"))


if __name__ == "__main__":
    main(__doc__, TANGENTS)
