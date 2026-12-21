"""FRAME-02. A successful lifecycle pass alone cannot satisfy a clean sequence replay."""
from copy import deepcopy
import unittest

from replay_cases import expected_sequence, check_sequence, check_motion


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.ids = [], list(range(1, 60))
        for i, pose in enumerate(expected_sequence()):
            order = [21, 20] if pose["host_first"] else [20, 21]
            self.rows.append(dict(pose, read=[1+i*3, 3+i*3, 3+i*3],
                profile=[[view, 0 if view == 25 else 2, 1] for view in (*order, 23, 25, 30, 40, 50)]))

    def test_both_widths_depth_orders_motion_and_reflection(self):
        check_sequence(self.rows, self.ids)
        self.assertEqual(len(self.rows), 14)
        self.assertEqual({x["angle"] for x in self.rows}, {-90, 0, 90})
        for key, bad in (("width", 1280), ("host_first", True), ("angle", 90),
                         ("reflected", True), ("read", [1,3,2]), ("profile", [[20,2,1]])):
            changed = deepcopy(self.rows)
            changed[0][key] = bad
            with self.assertRaises(ValueError, msg=key):
                check_sequence(changed, self.ids)
        for table in ([], self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                check_sequence(table, self.ids)

    def test_blank_image_is_not_motion(self):
        with self.assertRaises(ValueError):
            check_motion(bytes(2560*1440*4), 2560, 90)

if __name__ == "__main__":
    unittest.main()
