"""FRAME-04 mutation checks, independent of the native executable."""

from copy import deepcopy
from pathlib import Path
import unittest

from lifecycle_cases import validate_cycles, save_cycles


def observation():
    doc = dict(baseline=[0]*11, settled=[0]*11, host=[1]*11, cycles=[], frame_ids=list(range(60)))
    for i in range(2):
        cycle = dict(index=i, epoch=i+1, mini_event=[1,1], restore_event=[1,1], duplicate=True, foreign=True, stale=True, late=True,
                     missing_variant=True, second_allocation=True, rollback=True, suspended=True,
                     minimized=True, restored=True, borrowed=True, partial_pair=True, target_generation=True, destroyed=True, settled=[1]*11, phases=[])
        for name, mini in (("mini_window", True), ("restore_window", False)):
            cycle[name] = dict(visible=not mini, miniaturized=mini, active_space=True, disabled_checks=0)
        doc["cycles"].append(cycle)
        for j, (w, h, s) in enumerate(((2560, 1440, 2), (1280, 720, 1), (3440, 1440, 2))):
            frame = i*20+4*j
            profile = [[20, 2, 1], [21, 2, 1], [23, 2, 1], [25, 0, 1],
                       [30, 2, 1], [40, 2, 1], [50, 2, 1]]
            if j == 2:
                profile[:2] = profile[1::-1]
            cycle["phases"].append(dict(size=[w,h], target_ref=[i+1,j+1], points=[w//s,h//s], scale=s, backing=2,
                drawable=[w,h], stats=[w,h], handles=[3,4,0], bound=[3,4], profile=profile,
                read=[frame,frame+2,frame+2], linear=[[v,v,v,15360] for v in (12739,15360,17408)],
                display=[[109]*3+[255], [188]*3+[255], [231]*3+[255], [140,70,228,255],
                         [25,153,209,255] if j == 2 else [0,201,0,255], [255]*4, [0,255,0,255]]))
    return doc


class LifecycleTests(unittest.TestCase):
    def test_native_controls_and_coverage(self):
        good = observation()
        self.assertEqual(len(validate_cycles(good, 2)), 6)
        with self.assertRaisesRegex(ValueError, "100"):
            save_cycles(good, 2, Path("never-write.csv"))
        for key, value in good["cycles"][1].items():
            if value is True:
                bad = deepcopy(good)
                bad["cycles"][1][key] = False
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate_cycles(bad, 2)

    def test_request_without_real_transition(self):
        for field in ("mini_event", "restore_event"):
            for observation_pair in ([1,0], [0,1], [1,2], [], [True,1]):
                doc = observation()
                doc["cycles"][0][field] = observation_pair
                with self.subTest(field=field, pair=observation_pair), self.assertRaises(ValueError):
                    validate_cycles(doc, 2)

    def test_notification_without_window_state(self):
        for key, mini in (("mini_window", True), ("restore_window", False)):
            for field, value in (("visible", mini), ("miniaturized", not mini),
                                 ("disabled_checks", -1), ("visible", int(not mini))):
                doc = observation()
                doc["cycles"][0][key][field] = value
                with self.subTest(key=key, field=field, value=value), self.assertRaises(ValueError):
                    validate_cycles(doc, 2)

    def test_restore_off_active_space(self):
        doc = observation()
        doc["cycles"][1]["restore_window"]["active_space"] = False
        with self.assertRaisesRegex(ValueError, "restore_window"):
            validate_cycles(doc, 2)

    def test_reject_unobserved_frames_size_changes_or_lost_handles(self):
        for path, value in [(("frame_ids", 9), 11), (("cycles", 1, "epoch"), 1),
                            (("cycles", 0, "settled", 2), 2), (("settled", 2), 1),
                            (("cycles", 0, "phases"), [])]:
            doc = cur = observation()
            for key in path[:-1]:
                cur = cur[key]
            cur[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_cycles(doc, 2)
        for key, value in (("size", [1280,720]), ("scale", 1), ("backing", 1),
                           ("drawable", [3440,720]), ("points", [3440,1440]),
                           ("stats", [2560,1440]), ("bound", [4,3]), ("handles", [3,4,65535]),
                           ("target_ref", [2,1]), ("target_ref", [1,2]), ("read", [28,30,29]), ("read", [4,6,7]), ("profile", [])):
            doc = observation()
            doc["cycles"][1]["phases"][2][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_cycles(doc, 2)
        for key, n in (("linear", 3), ("display", 7)):
            for i in range(n):
                doc = observation()
                doc["cycles"][1]["phases"][1][key][i] = [0]*4
                with self.subTest(key=key, index=i), self.assertRaises(ValueError):
                    validate_cycles(doc, 2)
