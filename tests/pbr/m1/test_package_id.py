"""Offline checks for the development package record."""

import copy
import unittest

from package_id import package_record


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.info = dict(arch="arm64", sdk="26.2", compiler={"sha256": "c" * 64},
                         git={name: {"head": char * 40} for name, char in
                              (("bgfx", "a"), ("bx", "b"), ("bimg", "c"))},
                         local_inputs={"src/pbr.cpp": "d" * 64})

    def test_stable_across_run_directories_and_times(self):
        original = package_record(self.info, "ordinary", "Debug", ["-g"])
        self.assertRegex(original["build_id"], r"^[0-9a-f]{64}$")
        self.assertEqual(original["inputs"]["compatibility"],
                         "pbr-7/bgfx-178/shader-14/environment-1/asset-1")
        self.info.update(command=["other-run"], utc="later", operator="other")
        self.info["compiler"]["path"] = "another/path"
        self.assertEqual(original, package_record(self.info, "ordinary", "Debug", ["-g"]))

    def test_frozen_t03_identity_after_a_fork_commit(self):
        def replay(info):
            return package_record(info, "ordinary", "Release", ["-O3"],
                                  compatibility="pbr-1/bgfx-178/shader-14/environment-0/asset-0")

        original = copy.deepcopy(self.info)
        original["git"]["bgfx"]["head"] = "c86043ec8d573a93355e5d087beafe0088db30ee"
        expected = replay(original)
        self.assertEqual(expected, replay(self.info))
        live = package_record(self.info, "ordinary", "Release", ["-O3"])
        self.assertEqual(live["inputs"]["commits"]["bgfx"], "a" * 40)
        self.assertNotEqual(expected["build_id"], live["build_id"])
        for keys in (("git", "bx", "head"), ("git", "bimg", "head"), ("compiler", "sha256"),
                     ("local_inputs", "src/pbr.cpp")):
            changed = copy.deepcopy(self.info)
            item = changed
            for key in keys[:-1]:
                item = item[key]
            item[keys[-1]] = "changed"
            with self.subTest(keys=keys):
                self.assertNotEqual(expected["build_id"], replay(changed)["build_id"])

    def test_source_and_build_inputs_distinguish_packages(self):
        def identity(info, route="ordinary", mode="Debug", flags=("-g",)):
            return package_record(info, route, mode, list(flags))["build_id"]

        original = identity(self.info)
        for path in (("git", "bgfx", "head"), ("git", "bx", "head"), ("git", "bimg", "head"),
                     ("local_inputs", "src/pbr.cpp"), ("compiler", "sha256"), ("sdk",), ("arch",)):
            other = copy.deepcopy(self.info)
            item = other
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = "changed"
            with self.subTest(path=path):
                self.assertNotEqual(original, identity(other))
        self.assertNotEqual(original, identity(self.info, mode="Release"))
        self.assertNotEqual(original, identity(self.info, route="generated"))
        self.assertNotEqual(original, identity(self.info, flags=("-O3",)))
