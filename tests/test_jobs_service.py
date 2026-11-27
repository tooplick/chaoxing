# -*- coding: utf-8 -*-
"""web.jobs 任务点预取服务: 后台渐进抓取与进度快照(不联网)."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.jobs as jobs_mod  # noqa: E402
from web.jobs import JobsService  # noqa: E402
from web.store import Store  # noqa: E402


class _FakeStore(Store):
    pass


class JobsServiceTestCase(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(data_dir=self.tmp.name)
        self.service = JobsService(self.store)
        self.account = {"id": "acc1", "username": "138", "password": "pw"}

        # 抓取加速: 不真发请求
        self._orig_interval = jobs_mod.FETCH_INTERVAL
        jobs_mod.FETCH_INTERVAL = 0

        def fake_fetch(sess, params, nums="0123456"):
            chapter_id = params["knowledgeid"]
            return [{"type": "video", "name": f"{chapter_id}.mp4", "done": False}]

        self._orig_collect = jobs_mod._collect_card_jobs
        jobs_mod._collect_card_jobs = fake_fetch

        self._orig_session_for = JobsService._session_for
        JobsService._session_for = lambda self, account, key='api': object()

    def tearDown(self):
        jobs_mod.FETCH_INTERVAL = self._orig_interval
        jobs_mod._collect_card_jobs = self._orig_collect
        JobsService._session_for = self._orig_session_for
        self.tmp.cleanup()

    def _wait_done(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            st = self.service.progress("acc1")
            if not st["running"]:
                return st
            time.sleep(0.02)
        return self.service.progress("acc1")

    def test_preload_fills_all_chapters(self):
        items = [(f"c{i}", f"ch{i}") for i in range(5)]
        snap = self.service.preload(self.account, items)
        self.assertEqual(snap["total"], 5)
        st = self._wait_done()
        self.assertFalse(st["running"])
        self.assertEqual(st["done"], 5)
        self.assertEqual(len(st["jobs"]), 5)
        self.assertEqual(st["jobs"]["ch3"][0]["name"], "ch3.mp4")

    def test_preload_skips_already_loaded(self):
        self.service.preload(self.account, [("c1", "ch1")])
        st = self._wait_done()
        self.assertEqual(st["done"], 1)
        # 第二次只补缺失章节, 已有结果保留
        self.service.preload(self.account, [("c1", "ch1"), ("c1", "ch2")])
        st = self._wait_done()
        self.assertEqual(st["done"], 2)
        self.assertIn("ch1", st["jobs"])
        self.assertIn("ch2", st["jobs"])

    def test_preload_courses_builds_queue_itself(self):
        """按课程预取: worker 自行拉章节列表构建队列, 不依赖调用方给章节ID."""
        def fake_list(sess, course_arg):
            return [("ch-a", True), ("ch-b", False)]

        self._orig_list = JobsService._list_chapters
        JobsService._list_chapters = staticmethod(fake_list)
        try:
            self.service.preload_courses(self.account, ["c1:2:3"])
            st = self._wait_done()
        finally:
            JobsService._list_chapters = self._orig_list
        self.assertFalse(st["running"])
        self.assertEqual(st["done"], 2)
        self.assertIn("ch-a", st["jobs"])
        self.assertIn("ch-b", st["jobs"])

    def test_click_fetch_merges_into_preload(self):
        """用户点击的单章直查结果并入队列, 后台不再重复抓该章."""
        items = [(f"c{i}", f"ch{i}") for i in range(3)]
        self.service.preload(self.account, items)
        # 点击 ch2: 单章直查
        jobs = self.service.fetch_one(self.account, "c2", "ch2")
        self.assertEqual(jobs[0]["name"], "ch2.mp4")
        st = self._wait_done()
        self.assertFalse(st["running"])
        # 三章全部就绪, 且 ch2 用的是点击时的结果
        self.assertEqual(st["done"], 3)
        self.assertEqual(st["jobs"]["ch2"][0]["name"], "ch2.mp4")

    def test_running_preload_is_not_restarted(self):
        items = [(f"c{i}", f"ch{i}") for i in range(3)]
        self.service.preload(self.account, items)
        # 仍在运行时再次调用: 返回当前快照, 不重复排队
        snap = self.service.preload(self.account, items)
        self.assertLessEqual(snap["total"], 3)
        st = self._wait_done()
        self.assertLessEqual(st["total"], 3)


if __name__ == "__main__":
    unittest.main()
