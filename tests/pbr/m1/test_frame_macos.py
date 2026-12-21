"""Offline FRAME-02 controls for the mixed-frame reader."""

import unittest

from frame_cases import check_trace, sample_mixed


def trace():
    # Hand-written host data, independent of the native recorder and CASES.
    inputs = {
        20: (417, 412316860463, 4, 10),
        21: (6, 274877906975, 1, 10),
        30: (3, 15, 2, 11),
        40: (12, 15, 4, 10),
        50: (3, 15, 1, 10),
    }
    draws = []
    for name, d, first, second in [
            ("crossing-scene-first", 3, 20, 21), ("crossing-host-first", 3, 21, 20),
            ("behind-scene-first", 9, 20, 21), ("behind-host-first", 9, 21, 20)]:
        commands = []
        for view in (50, first, second, 30, 40):
            count, state, texture, program = inputs[view]
            commands.append(dict(view=view, fb=0 if view < 30 else 65535, clear=3 if view == first else 0,
                                 scissor=view == first, vertices=count, state=state, texture=texture,
                                 program=program, discard=255))
        draws.append(dict(case=name, frame_id=9+len(draws), distance=d, registry_id=75,
                          commands=commands, submissions=5,
                          profile=[[first, 2, 1], [second, 2, 1], [30, 2, 1], [40, 2, 1], [50, 2, 1]]))
    return dict(frames=12, frame_ids=list(range(4, 16)), draws=draws, adapter=dict(registry_id=75),
                attachments=[2, 3, 0], bound_textures=[2, 3], resources=[4, 1, 10, 11])


class MixedChecks(unittest.TestCase):
    def test_reject_frame_gaps_reordering_and_aliased_inputs(self):
        check_trace(trace())
        for path, bad in [
                (("frame_ids", 7), 12), (("frame_ids", 1), True), (("frames",), 13),
                (("draws", 0, "frame_id"), 10), (("draws", 1, "case"), "crossing-scene-first"),
                (("draws", 2, "registry_id"), 76), (("draws", 3, "distance"), 3),
                (("draws", 0, "submissions"), 4), (("draws", 1, "profile", 0), [20, 2, 1]),
                (("draws", 1, "profile", 1), [21, 2, 1]), (("draws", 2, "profile", 2), [30, 1, 1]),
                (("draws", 3, "profile", 3), [40, 2, 2]), (("draws", 0, "profile", 4), [50, 2, True]),
                (("resources", 0), 3), (("resources", 3), 10), (("bound_textures", 1), 2),
                (("attachments", 2), 65535)]:
            row = target = trace()
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_trace(row)

    def test_reject_second_clear_and_state_leaks(self):
        for index, bad in [
                (0, dict(view=40)), (1, dict(clear=1)), (2, dict(clear=2)), (1, dict(discard=247)),
                (2, dict(scissor=True)), (2, dict(fb=1)), (2, dict(fb=False)), (1, dict(vertices=3)),
                (3, dict(texture=1)), (3, dict(program=10)), (4, dict(state=0)), (4, dict(clear=False))]:
            row = trace()
            row["draws"][1]["commands"][index].update(bad)
            with self.subTest(index=index, bad=bad), self.assertRaises(ValueError):
                check_trace(row)

    def test_pixels_distinguish_depth_overlay_and_corner_boundaries(self):
        w = 2560
        data = bytearray([0, 0, 0, 255]) * (w * 1440)

        def paint(x, y, r, g, b):
            start = 4 * (w * y + x)
            data[start:start+3] = bytes((b, g, r))

        paint(1460, 772, 228, 70, 140)
        for x in (1685, 1960, 2390):
            paint(x, 772, 0, 201, 0)
        paint(1685, 810, 209, 153, 25)
        paint(1880, 744, 33, 52, 74)
        for x, y in [(1852, 772), (1852, 737), (1852, 807), (1814, 772), (1890, 772)]:
            paint(x, y, 255, 255, 255)
        paint(32, 28, 0, 255, 0)
        paint(63, 43, 0, 255, 0)
        sample_mixed(data, w, "crossing-scene-first")
        with self.assertRaisesRegex(ValueError, "amber-overlap"):
            sample_mixed(data, w, "behind-host-first")
        paint(1685, 772, 209, 153, 25)
        paint(1960, 772, 33, 52, 74)
        sample_mixed(data, w, "behind-host-first")
        for x, y, tag in [(1460, 772, "rose-over-strip"), (2390, 772, "exposed-end"),
                          (1852, 772, "overlay-center"), (1880, 744, "overlay-gap"),
                          (63, 43, "host-opposite"), (31, 35, "outside-left")]:
            offset = 4 * (w*y+x)
            data[offset] ^= 32
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, tag):
                sample_mixed(data, w, "behind-scene-first")
            data[offset] ^= 32


if __name__ == "__main__":
    unittest.main()
