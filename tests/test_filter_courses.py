# -*- coding: utf-8 -*-
"""main.filter_courses: 课程/班级精确匹配与"匹配不到不能静默全刷"."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.exceptions import InputFormatError  # noqa: E402
from main import filter_courses  # noqa: E402

ALL = [
    {"courseId": "111", "clazzId": "aaa", "title": "课程A-班1"},
    {"courseId": "111", "clazzId": "bbb", "title": "课程A-班2"},
    {"courseId": "222", "clazzId": "ccc", "title": "课程B"},
]


class FilterCoursesTestCase(unittest.TestCase):
    def test_plain_id_matches_all_classes(self):
        # 既有语义: 只给 courseId 时该课程的所有班级都学习
        result = filter_courses(ALL, ["111"])
        self.assertEqual([c["clazzId"] for c in result], ["aaa", "bbb"])

    def test_id_clazz_matches_exact_class(self):
        result = filter_courses(ALL, ["111:bbb"])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["clazzId"], "bbb")

    def test_no_match_raises_instead_of_running_all(self):
        with self.assertRaises(InputFormatError):
            filter_courses(ALL, ["999"])

    def test_mixed_entries(self):
        result = filter_courses(ALL, ["111:bbb", "222"])
        self.assertEqual([c["title"] for c in result], ["课程A-班2", "课程B"])


if __name__ == "__main__":
    unittest.main()
