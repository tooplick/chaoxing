# -*- coding: utf-8 -*-
"""API 错误路径: 子进程超时/损坏数据/非法入参都必须返回 JSON, 而不是 500 HTML."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
import web.api as api_mod  # noqa: E402


class ApiErrorPathTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=self.tmp.name)
        self.client = self.app.test_client()
        self.client.post("/api/auth/setup", json={"password": "x" * 8})
        account = self.client.post(
            "/api/accounts", json={"label": "t", "username": "13800000000", "password": "pw"}
        ).get_json()["account"]
        self.account_id = account["id"]
        self._orig_cli = api_mod._run_cli

    def tearDown(self):
        api_mod._run_cli = self._orig_cli
        api_mod._courses_cache.clear()
        self.tmp.cleanup()

    def test_cli_timeout_returns_json_not_html(self):
        def raise_timeout(cli_args, account_dir, timeout):
            raise RuntimeError(f"查询超时({timeout}s), 请稍后重试")

        api_mod._run_cli = raise_timeout
        api_mod._courses_cache.clear()
        resp = self.client.get(f"/api/accounts/{self.account_id}/courses")
        self.assertEqual(resp.status_code, 500)
        body = resp.get_json()
        self.assertIn("查询超时", body["error"])
        self.assertNotIn("<html", resp.get_data(as_text=True).lower())

    def test_bad_course_ids_type_rejected(self):
        resp = self.client.put(
            f"/api/accounts/{self.account_id}", json={"course_ids": "12345"}
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("course_ids", resp.get_json()["error"])

    def test_corrupt_accounts_json_returns_json_error(self):
        with open(os.path.join(self.tmp.name, "accounts.json"), "w", encoding="utf-8") as f:
            f.write("{ broken json !!")
        resp = self.client.get("/api/accounts")
        self.assertEqual(resp.status_code, 500)
        self.assertIn("accounts.json", resp.get_json()["error"])

    def test_bad_params_returns_config_error(self):
        resp = self.client.put(
            f"/api/accounts/{self.account_id}", json={"params": {"speed": "abc"}}
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("speed", resp.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
