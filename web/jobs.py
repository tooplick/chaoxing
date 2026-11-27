# -*- coding: utf-8 -*-
"""章节任务点的进程内预取服务.

web.cli 查询子进程每次都要重新登录(约 10s), 章节树有几十上百章:
逐章点击太慢, 整树同步等待又阻塞界面. 这里在 Flask 进程内为每个账号
维护已登录会话, 后台线程逐章抓取任务点, 前端轮询渐进合并.

并行策略: 学习通对"同一会话并发请求"会返回降级页, 但互相独立的会话
(各自持有 cookie 副本)可以并行——课程列表接口已是这种用法. 因此预取
开 PRELOAD_WORKERS 个线程, 每线程一个独立会话, 互不共享.
"""
import os
import threading
import time

from web.cli import _collect_card_jobs, _thread_session

# 并行预取线程数(每线程一个独立会话)
PRELOAD_WORKERS = 3
# 每章抓取间隔: 任务点卡片页每章 1-2 个请求; 0 表示不额外等待
FETCH_INTERVAL = 0.0


def _cookie_session(cookie_text: str):
    """从 cookies.txt 文本构造带超时/重试的独立会话."""
    import requests

    template = requests.Session()
    for item in (cookie_text or "").split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            template.cookies.set(k, v)
    return _thread_session(template)


class JobsService:
    """每账号若干独立会话 + 后台并行预取线程."""

    def __init__(self, store):
        self._store = store
        self._lock = threading.Lock()
        self._relogin_lock = threading.Lock()
        # 单章直查(fetch_one)与会话键隔离, 避免和预取线程共享同一会话
        self._fetch_lock = threading.Lock()
        # {account_id: {session_key: session}}
        self._sessions: dict[str, dict] = {}
        # {account_id: {running, total, jobs, pending, course_args, error, started_at}}
        self._state: dict[str, dict] = {}

    # ---------- 会话管理 ----------
    def _session_for(self, account: dict, key: str = "api"):
        """按 (账号, 键) 取已验证会话; 失效(或首次)时用 cookies/账密重建.

        不同 key 拿到的是互相独立的 Session(独立 cookie 副本), 可以安全并行.
        """
        account_id = account["id"]
        with self._lock:
            sess = self._sessions.get(account_id, {}).get(key)
        if sess is not None and self._validate(sess):
            return sess
        sess = self._build_session(account)
        with self._lock:
            self._sessions.setdefault(account_id, {})[key] = sess
        return sess

    def _build_session(self, account: dict):
        cookies_path = os.path.join(self._store.account_dir(account["id"]), "cookies.txt")
        cookie_text = ""
        if os.path.exists(cookies_path):
            try:
                with open(cookies_path, "r", encoding="utf-8") as f:
                    cookie_text = f.read().strip()
            except OSError:
                cookie_text = ""
        if cookie_text:
            sess = _cookie_session(cookie_text)
            if self._validate(sess):
                return sess
        return self._relogin(account)

    def _relogin(self, account: dict):
        if not account.get("password"):
            raise RuntimeError("账号未配置密码, 无法登录")
        from api.base import Account, Chaoxing

        # 多个 worker 同时失效时串行重登, 避免并发重复登录
        with self._relogin_lock:
            result = Chaoxing(Account(account.get("username", ""), account.get("password", ""))).login()
        if not result.get("status"):
            raise RuntimeError(f"登录失败: {result.get('msg', '未知错误')}")
        cookies_path = os.path.join(self._store.account_dir(account["id"]), "cookies.txt")
        try:
            with open(cookies_path, "r", encoding="utf-8") as f:
                return _cookie_session(f.read().strip())
        except OSError as exc:
            raise RuntimeError(f"读取登录 cookies 失败: {exc}") from None

    @staticmethod
    def _validate(sess) -> bool:
        """轻量校验会话有效性(登录页重定向即失效)."""
        try:
            resp = sess.post(
                "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata",
                data={"courseType": 1, "courseFolderId": 0, "query": "", "superstarClass": 0},
                timeout=15,
            )
        except Exception:  # noqa: BLE001 - 网络/超时一律按失效处理, 走重建
            return False
        if resp.status_code != 200:
            return False
        text = resp.text
        return "passport2.chaoxing.com" not in text and "login" not in text.lower()

    def drop_session(self, account_id: str, key: str = None) -> None:
        with self._lock:
            if key is None:
                self._sessions.pop(account_id, None)
            else:
                self._sessions.get(account_id, {}).pop(key, None)

    # ---------- 单章抓取(同步, 供 chapter-jobs 端点) ----------
    @staticmethod
    def fetch_jobs(sess, course_arg: str, chapter_id: str) -> list:
        course_id, clazz_id, cpi = (course_arg.split(":") + ["", ""])[:3]
        params = {
            "clazzid": clazz_id, "courseid": course_id, "knowledgeid": chapter_id,
            "ut": "s", "cpi": cpi, "v": "2025-0424-1038", "mooc2": 1,
        }
        return _collect_card_jobs(sess, params, nums="01")

    def fetch_one(self, account: dict, course_arg: str, chapter_id: str) -> list:
        account_id = account["id"]
        with self._fetch_lock:
            try:
                sess = self._session_for(account)
                jobs = self.fetch_jobs(sess, course_arg, chapter_id)
            except Exception:  # noqa: BLE001 - 会话可能中途失效, 重建后重试一次
                self.drop_session(account_id)
                sess = self._session_for(account)
                jobs = self.fetch_jobs(sess, course_arg, chapter_id)
        # 单章直查(用户点击)的结果并入预取队列: 该章视为已完成, 后台不再重复抓
        with self._lock:
            st = self._state.get(account_id)
            if st is not None:
                st["pending"] = [(a, c) for a, c in st["pending"] if c != chapter_id]
                st["jobs"][chapter_id] = jobs
        return jobs

    # ---------- 后台预取(异步, 供 jobs-preload/jobs-progress) ----------
    def preload(self, account: dict, items: list) -> dict:
        """items: [(course_arg, chapter_id)]; 未抓取的章节进后台队列, 返回当前进度快照."""
        account_id = account["id"]
        with self._lock:
            st = self._state.get(account_id)
            if st and st["running"]:
                return self._snapshot_locked(st)
            jobs = st["jobs"] if st else {}
            pending = [(arg, ch) for arg, ch in items if ch not in jobs]
            st = {
                "running": True, "total": len(jobs) + len(pending),
                "jobs": jobs, "pending": pending, "course_args": [],
                "error": None, "started_at": time.time(),
            }
            self._state[account_id] = st
            if not pending:
                st["running"] = False
                return self._snapshot_locked(st)
        threading.Thread(
            target=self._lead_worker, args=(account, st), daemon=True,
            name=f"jobs-preload-{account_id}",
        ).start()
        return self._snapshot_locked(st)

    def preload_courses(self, account: dict, course_args: list) -> dict:
        """按课程后台预取: lead 线程自行拉取章节列表(每课 1 个请求), 不依赖章节树缓存."""
        account_id = account["id"]
        with self._lock:
            st = self._state.get(account_id)
            if st and st["running"]:
                return self._snapshot_locked(st)
            jobs = st["jobs"] if st else {}
            st = {
                "running": True, "total": len(jobs),
                "jobs": jobs, "pending": [], "course_args": list(course_args),
                "error": None, "started_at": time.time(),
            }
            self._state[account_id] = st
        threading.Thread(
            target=self._lead_worker, args=(account, st), daemon=True,
            name=f"jobs-preload-{account_id}",
        ).start()
        return self._snapshot_locked(st)

    def progress(self, account_id: str) -> dict:
        with self._lock:
            st = self._state.get(account_id)
            return self._snapshot_locked(st) if st else {"running": False, "total": 0, "done": 0, "jobs": {}}

    @staticmethod
    def _snapshot_locked(st: dict) -> dict:
        return {
            "running": st["running"], "total": st["total"],
            "done": min(len(st["jobs"]), st["total"]),
            "jobs": dict(st["jobs"]), "error": st["error"],
        }

    @staticmethod
    def _list_chapters(sess, course_arg: str) -> list:
        """拉取课程章节列表: [(chapter_id, done)], 复用章节树同一解析逻辑."""
        from api.decode import decode_course_point

        course_id, clazz_id, cpi = (course_arg.split(":") + ["", ""])[:3]
        resp = sess.get(
            "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/studentcourse",
            params={"courseid": course_id, "clazzid": clazz_id, "cpi": cpi, "ut": "s"},
            timeout=30,
        )
        points = decode_course_point(resp.text).get("points", [])
        if not points:
            raise RuntimeError(f"课程 {course_id} 章节列表为空")
        return [(str(p.get("id", "")), bool(p.get("has_finished"))) for p in points]

    # ---------- 工作线程 ----------
    def _lead_worker(self, account: dict, st: dict) -> None:
        """lead 线程: 阶段1 拉章节列表, 然后按队列大小开出并行 worker 并自己也参与抓取."""
        account_id = account["id"]
        try:
            sess = self._session_for(account, "worker-0")
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                st["error"] = f"任务点加载失败: {exc}"
                st["pending"] = []
                st["running"] = False
            return

        # 阶段1: 有 course_args 时自行拉章节列表, 未完成章节优先
        if st.get("course_args"):
            items = []
            for course_arg in list(st["course_args"]):
                try:
                    chapters = self._list_chapters(sess, course_arg)
                except Exception as exc:  # noqa: BLE001 - 单课失败不影响其他课程
                    with self._lock:
                        st["error"] = f"课程章节列表读取失败: {exc}"
                    continue
                with self._lock:
                    for chapter_id, done in sorted(chapters, key=lambda x: x[1]):
                        if chapter_id and chapter_id not in st["jobs"]:
                            items.append((course_arg, chapter_id))
            with self._lock:
                st["course_args"] = []
                st["pending"] = items
                st["total"] = len(st["jobs"]) + len(items)

        # 阶段2: 并行 worker(每线程独立会话), 数量不超过剩余章节数
        with self._lock:
            pending_left = sum(1 for _c, ch in st["pending"] if ch not in st["jobs"])
        workers = max(1, min(PRELOAD_WORKERS, pending_left or 1))
        for i in range(1, workers):
            threading.Thread(
                target=self._fetch_worker, args=(account, st, i), daemon=True,
                name=f"jobs-worker-{account_id}-{i}",
            ).start()
        self._fetch_worker(account, st, 0)

    def _fetch_worker(self, account: dict, st: dict, index: int) -> None:
        """阶段2 抓取线程: 从共享队列弹出章节, 失败重试一次后跳过."""
        account_id = account["id"]
        session_key = f"worker-{index}"
        while True:
            with self._lock:
                # 跳过已被单章直查合并的章节; 队列空了即结束
                item = next(
                    ((a, c) for a, c in st["pending"] if c not in st["jobs"]), None
                )
                if item is None:
                    st["running"] = False
                    return
            course_arg, chapter_id = item
            try:
                sess = self._session_for(account, session_key)
                jobs = self.fetch_jobs(sess, course_arg, chapter_id)
            except Exception:  # noqa: BLE001 - 会话失效重建一次; 单章失败不中断整体
                self.drop_session(account_id, session_key)
                try:
                    sess = self._session_for(account, session_key)
                    jobs = self.fetch_jobs(sess, course_arg, chapter_id)
                except Exception as exc:  # noqa: BLE001
                    with self._lock:
                        st["pending"] = [i for i in st["pending"] if i != item]
                        st["error"] = f"章节 {chapter_id} 任务点读取失败: {exc}"
                    continue
            with self._lock:
                st["pending"] = [i for i in st["pending"] if i != item]
                st["jobs"][chapter_id] = jobs
            time.sleep(FETCH_INTERVAL)
