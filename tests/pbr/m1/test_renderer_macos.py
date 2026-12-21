"""Offline controls for the M1-T04 selection evidence."""

import unittest

from renderer_macos import validate


DEVICE = {"name": "Apple M3 Max", "registry_id": 72}
BUILD = {"build_id": "a" * 64, "commit": "b" * 40,
         "compatibility": "pbr-1/bgfx-178/shader-14/environment-0/asset-0"}
REJECT = "Requested renderer Direct3D 12 unavailable. Fallback disabled."
DEGRADE = "Requested renderer Direct3D 12 unavailable. Using Metal."


def fixture():
    base = dict(BUILD, supported=["Noop", "Metal", "OpenGL"], fallback=False)
    native = dict(base, requested="Metal", diagnostic="", init_type="Metal",
                  init_fallback=False, init_count=1, frames=2, shutdown_count=1,
                  actual="Metal", caps_renderer="Metal", after="Metal",
                  adapter=dict(DEVICE, queue_registry_id=72, layer_registry_id=72,
                               vendor_id=0x106b, device_id=1009, family_supported=True),
                  caps=dict(supported=123, limits={"maxViews": 256}, formats={"BGRA8": 1},
                            color_space={"Srgb": True}, homogeneous_depth=False,
                            origin_bottom_left=False),
                  surface=dict(width=640, height=360, actual_width=640, actual_height=360,
                               format="BGRA8", samples=1, flags=0, reset=0),
                  pixel_bgra=[96, 64, 32, 255])
    return {
        "strict": (dict(native, pid=11), 0, ""),
        "unavailable": (dict(base, pid=12, requested="Direct3D 12", diagnostic=REJECT,
                             init_count=0, frames=0, shutdown_count=0, actual=None), 20, REJECT),
        "degraded": (dict(native, pid=13, requested="Direct3D 12", diagnostic=DEGRADE,
                          fallback=True), 0, DEGRADE),
    }


class RendererTests(unittest.TestCase):
    def test_separate_runs(self):
        validate(fixture(), BUILD, DEVICE)

    def test_wrong_or_partial_observations_fail(self):
        for key, value in (
            ("actual", "Noop"), ("after", "Noop"), ("caps_renderer", "OpenGL"),
            ("supported", ["Noop"]), ("init_type", "Noop"), ("fallback", True),
            ("init_fallback", True), ("init_count", 2), ("shutdown_count", 0),
            ("frames", 0), ("build_id", "c" * 64), ("commit", ""), ("compatibility", ""),
            ("adapter.name", "Software"), ("adapter.registry_id", 0),
            ("adapter.queue_registry_id", 7), ("adapter.layer_registry_id", 7),
            ("adapter.vendor_id", 0), ("adapter.device_id", 0), ("adapter.family_supported", False),
            ("caps.supported", 0), ("caps.limits", {"maxViews": 0}), ("caps.formats", {}),
            ("caps.color_space", {"Srgb": False}), ("caps.homogeneous_depth", 0),
            ("caps.origin_bottom_left", 0), ("surface.actual_width", 320),
            ("surface.actual_height", 180), ("surface.format", "RGBA8"), ("surface.samples", 2),
            ("surface.flags", 1), ("surface.reset", 1), ("pixel_bgra", [0] * 4),
        ):
            cases = fixture()
            obj = cases["strict"][0]
            if "." in key:
                group, key = key.split(".")
                obj = obj[group]
            obj[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(cases, BUILD, DEVICE)

    def test_rejection_needs_specific_failure_and_no_initialization(self):
        for change, status, text in (
            ({}, 0, REJECT), ({}, 20, ""), ({}, 1, "init failed"),
            ({"actual": "Metal"}, 20, REJECT), ({"init_count": 1}, 20, REJECT),
            ({"pid": 11}, 20, REJECT), ({"diagnostic": ""}, 20, REJECT),
            ({"supported": ["Metal", "Direct3D 12"]}, 20, REJECT),
        ):
            cases = fixture()
            cases["unavailable"] = (cases["unavailable"][0] | change, status, text)
            with self.subTest(change=change, status=status), self.assertRaises(ValueError):
                validate(cases, BUILD, DEVICE)

    def test_degraded_cannot_substitute_for_strict(self):
        for mode in fixture():
            cases = fixture()
            del cases[mode]
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate(cases, BUILD, DEVICE)
        cases = fixture()
        cases["degraded"][0]["fallback"] = False
        with self.assertRaises(ValueError):
            validate(cases, BUILD, DEVICE)
