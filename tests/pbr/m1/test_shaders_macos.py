"""Offline controls for M1-T06 shader observations."""

from copy import deepcopy
from pathlib import Path
import struct
import unittest

from shader_cases import check_draw, check_rejection
from shader_pack import inspect_metal


class ShaderChecks(unittest.TestCase):
    def test_load_error_must_name_entry_before_init(self):
        message = "ShaderLoadError: present.variant"
        row = dict(diagnostic=message, actual=None, init_count=0, frames=0, shutdown_count=0)
        check_rejection(row, 21, message, "present.variant")
        for change in (dict(diagnostic="failed"), dict(init_count=1), dict(frames=1),
                       dict(actual="Metal"), dict(draws=[])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_rejection(dict(row, **change), 21, message, "present.variant")
        with self.assertRaises(ValueError):
            check_rejection(row, 21, "", "present.variant")

    def test_draw_rejects_wrong_bytes_programs_and_stale_frames(self):
        ramp = [[n, n, n, 255] for n in (0, 6, 33, 69, 124, 156, 188, 231)]
        first = dict(submissions=2, bgra=ramp, frame_ns=9)
        warm = dict(submissions=2, bgra=ramp[::-1], frame_ns=2)
        hashes = dict(vertex="v", textured="t", present="p")
        pack = dict(entries={k: dict(sha256=v) for k, v in hashes.items()})
        row = dict(cwd="/stage", manifest_sha256="lock", loaded=hashes, frames=10,
                   load_ns=1, create_commands_ns=2, creation_frame_ns=3,
                   baseline=[1, 0, 12, 10, 6], settled=[1, 0, 12, 10, 6], target=[2560, 1440, 1], draws=[first, warm])
        args = (0, dict(frames=4), pack, "lock", Path("/stage"))
        check_draw(row, *args)
        for change in (dict(draws=[first, first]), dict(draws=[warm]), dict(draws=[]),
                       dict(draws=[dict(first, submissions=1), warm]), dict(frames=9),
                       dict(loaded=dict(hashes, present="t")), dict(settled=[1, 0, 12, 11, 6]),
                       dict(baseline=[], settled=[]), dict(load_ns=-1), dict(creation_frame_ns=None),
                       dict(draws=[first, dict(warm, frame_ns=0)]),
                       dict(manifest_sha256="other"), dict(cwd="/checkout")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_draw(dict(row, **change), *args)
        for value in (128, 223, 191):
            other = deepcopy(row)
            other["draws"][0]["bgra"][6][0] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                check_draw(other, *args)


class MetalChecks(unittest.TestCase):
    def test_interface_is_more_than_a_hash_of_names(self):
        def frame(source):
            # v14, no bindings or uniform records, no vertex attributes.
            return (b"FSH\x0e" + struct.pack("<IIIIHI", 7, 0, 0, 0, 0, len(source))
                    + source + bytes(4))

        msl = (b"float2 v_sampleUV [[user(locn0)]];\nfragment F xlatMtlMain("
               b"texture2d<float> s_linearInput [[texture(0)]], sampler s_linearInputSampler [[sampler(0)]])")
        self.assertEqual(inspect_metal(frame(msl), "textured")["input_hash"], 7)
        # A shader with the other pass's sampler must not acquire a fresh
        # manifest lock under the textured role, even with identical UVs.
        with self.assertRaises(ValueError):
            inspect_metal(frame(msl.replace(b"s_linearInput", b"s_linearHDR")), "textured")
        with self.assertRaises(ValueError):
            inspect_metal(frame(msl), "present")
        for before, after in ((b"float2", b"float3"), (b"locn0", b"locn1"), (b"fragment", b"vertex"),
                              (b"texture(0)", b"texture(1)"), (b"sampler(0)", b"sampler(2)")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                inspect_metal(frame(msl.replace(before, after)), "textured")
        for blob in (frame(msl)[:-1], frame(msl) + bytes(1), frame(msl)[4:], b""):
            with self.assertRaises(ValueError):
                inspect_metal(blob, "textured")
