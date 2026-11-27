# -*- coding: utf-8 -*-
"""章节测验自动提交: 覆盖率不达标时的 pyFlag 判定."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.base import Account, Chaoxing, StudyResult  # noqa: E402

COURSE = {"courseId": "1", "clazzId": "2", "title": "课程"}
JOB = {"jobid": "work-123", "enc": "abc"}
JOB_INFO = {"knowledgeid": "9", "ktoken": "kt", "cpi": "10"}

# 覆盖率 0%: query_all 返回 None -> 随机答案, 不算命中
QUESTIONS = {
    "questions": [
        {"id": "1", "type": "single", "title": "1+1", "options": "A.1\nB.2",
         "answerField": {"answertype1": "0"}},
    ],
    "workId": "123",
}


class FakeTiku:
    COVER_RATE = 0.9
    DISABLE = False

    def get_submit_params(self):
        """题库 submit=false 时返回 '1' (只保存不提交)."""
        return "1"

    def query_all(self, questions, query_delay=0):
        return [None] * len(questions)


class FakeResp:
    status_code = 200
    text = ""

    def __init__(self, payload=None):
        self._payload = payload or {"status": True, "msg": "ok"}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self):
        self.posted = {}

    def get(self, *_args, **_kwargs):
        questions = {k: (list(v) if isinstance(v, list) else v) for k, v in QUESTIONS.items()}
        return mock.Mock(status_code=200, text="<html/>", _questions=questions)

    def post(self, _url, data=None, **_kwargs):
        self.posted = dict(data or {})
        return FakeResp()


class StudyWorkSubmitTestCase(unittest.TestCase):
    def _run(self, auto_submit):
        session = FakeSession()
        chaoxing = Chaoxing(account=Account("138", "pw"), tiku=FakeTiku(),
                            work_auto_submit=auto_submit)
        with mock.patch("api.base.SessionManager.get_session", return_value=session), \
                mock.patch("api.base.decode_questions_info",
                           side_effect=lambda _t: {k: (list(v) if isinstance(v, list) else v)
                                                   for k, v in QUESTIONS.items()}), \
                mock.patch.object(Chaoxing, "_check_work_result", return_value=None):
            result = chaoxing.study_work(COURSE, JOB, JOB_INFO)
        return result, session.posted

    def test_low_coverage_saves_without_submit_by_default(self):
        result, posted = self._run(auto_submit=False)
        self.assertIs(result, StudyResult.SUCCESS)
        self.assertEqual(posted["pyFlag"], "1")

    def test_auto_submit_ignores_low_coverage(self):
        result, posted = self._run(auto_submit=True)
        self.assertIs(result, StudyResult.SUCCESS)
        self.assertEqual(posted["pyFlag"], "")


if __name__ == "__main__":
    unittest.main()
