# -*- coding: utf-8 -*-
"""舞台演示（stage demo）测试：题目匹配、预录数据、回放事件流与配置开关。

回放测试用假时钟替换 stage_demo.time，不会真的等待 30 秒。
"""
import json
import os
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent import stage_demo                       # noqa: E402
from agent import config as cfgmod                 # noqa: E402
from agent.app import run_agent                    # noqa: E402
from agent.config import load_config               # noqa: E402

QUESTION = ("一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。")
BANNED = ("演示", "离线", "mock", "Mock", "MOCK")


def _load_canned():
    return json.loads(stage_demo.DATA_PATH.read_text(encoding="utf-8"))


class _FakeTime:
    """假时钟：sleep 只推进时间，不真实等待。"""

    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += float(seconds)

    def time(self):
        return self.now


def _fast_replay(question=QUESTION, cfg=None, event_cb=None):
    """用假时钟跑一遍回放，返回 (result, stream, fake_time)。"""
    ft = _FakeTime()
    stream = []
    old_time = stage_demo.time
    stage_demo.time = ft
    try:
        res = stage_demo.run_stage_demo(
            question, cfg or {"model": "deepseek-flash"}, save=False,
            event_cb=event_cb if event_cb is not None else stream.append)
    finally:
        stage_demo.time = old_time
    return res, stream, ft


class TestStageMatcher(unittest.TestCase):
    def test_positive(self):
        cases = [
            QUESTION,
            "汽车以72km/h行驶，刹车后加速度大小为5 m/s^2，求刹车后6s内滑行距离。",
            "一辆汽车以７２ｋｍ／ｈ的速度匀速行驶，刹车后获得大小为５ｍ／ｓ²的加速度，"
            "求刹车后６秒内汽车滑行的距离。",
            "一辆汽车以 72 km/h 的速度匀速行驶，制动后获得大小为 5 m/s² 的加速度，"
            "求刹车后 6 秒内滑行的距离。",
            "汽车以72 km/h匀速行驶，刹车后加速度5m/s²，求6秒内的位移",
        ]
        for q in cases:
            with self.subTest(q=q):
                self.assertTrue(stage_demo.is_stage_question(q))

    def test_negative(self):
        cases = [
            "",
            None,
            "解方程：x² - 5x + 6 = 0",
            # 加速度不是 5
            "一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为4 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。",
            # 时间不是 6（10 s）
            "一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后10秒内汽车滑行的距离。",
            # 时间 16 s（含数字 6 但不能误命中）
            "一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后16秒内汽车滑行的距离。",
            # 速度 172 km/h（含数字 72 但不能误命中）
            "一辆汽车以172 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。",
            # 加速度 15 m/s²（含数字 5 但不能误命中）
            "一辆汽车以72 km/h的速度匀速行驶，刹车后获得大小为15 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。",
            # 速度不是 72
            "一辆汽车以60 km/h的速度匀速行驶，刹车后获得大小为5 m/s²的加速度，"
            "求刹车后6秒内汽车滑行的距离。",
            # 没有刹车/滑行/制动语义
            "一辆汽车以72 km/h的速度匀速行驶，加速度大小为5 m/s²，求6秒内的位移。",
        ]
        for q in cases:
            with self.subTest(q=q):
                self.assertFalse(stage_demo.is_stage_question(q))

    def test_duration_plan_range_and_randomness(self):
        ids = [e["id"] for e in _load_canned()["events"]
               if e.get("type") == "node" and e.get("status") == "running"]
        totals, patterns = set(), set()
        for seed in range(12):
            plan = stage_demo._plan_durations(ids, rng=random.Random(seed))
            total = sum(plan.values())
            self.assertGreaterEqual(total, 27500)
            self.assertLessEqual(total, 32500)
            for nid, ms in plan.items():
                lo, hi = stage_demo._NODE_RANGES[nid]
                self.assertGreaterEqual(ms, int(lo * 1000) - 1)
                self.assertLessEqual(ms, int(hi * 1000) + 1)
            totals.add(total)
            patterns.add(tuple(plan[nid] for nid in ids))
        self.assertGreater(len(totals), 1, "总时长应随机变化，不能固定 30 s")
        self.assertGreater(len(patterns), 1, "各节点耗时模式应随机变化")


class TestStageCannedData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_canned()
        cls.result = cls.data["result"]

    def test_no_demo_strings_anywhere(self):
        raw = json.dumps(self.data, ensure_ascii=False)
        for bad in BANNED:
            self.assertNotIn(bad, raw)
        for text in (self.result["report_md"], self.result["report_html"]):
            for bad in BANNED:
                self.assertNotIn(bad, text)

    def test_answer_and_physics(self):
        r = self.result
        self.assertEqual(r["answer"], "40 m")
        self.assertEqual(r["subject"], "物理")
        self.assertEqual(r["strategy"], "stepwise")
        self.assertEqual(r["verdict"], "pass")
        self.assertEqual(r["repair_count"], 0)
        self.assertEqual(r["mode"], "online")
        self.assertFalse(r["rejected"])
        self.assertEqual(len(r["steps"]), 5)
        self.assertEqual(len(r["variants"]), 3)
        md = r["report_md"]
        for must in ("## 一、考点与知识", "## 错题本回顾", "## 二、解题讲解",
                     "## 三、最终答案", "## 四、举一反三 · 变式练习",
                     "## 五、变式参考答案", "**40 m**", "20 m/s", "4 s", "30 m",
                     "自动验算 4/4 项"):
            self.assertIn(must, md)
        refs = [v["reference_answer"] for v in r["variants"]]
        self.assertIn("12.5", refs[0])
        self.assertIn("52", refs[1])
        self.assertIn("13", refs[1])
        self.assertIn("77.5", refs[2])
        self.assertIn("data-plot", r["report_html"])

    def test_result_excludes_runtime_fields(self):
        for key in ("events", "total_ms", "saved_files"):
            self.assertNotIn(key, self.result)

    def test_events_template_and_partials_aligned(self):
        events = self.data["events"]
        done_nodes = [e["id"] for e in events
                      if e["type"] == "node" and e["status"] == "done"]
        self.assertEqual(done_nodes, [
            "preprocess", "understand", "knowledge", "mistake_review", "route",
            "solve_stepwise", "verify", "review", "generalize", "report"])
        self.assertEqual([p["node"] for p in self.data["partials"]], done_nodes)
        for p in self.data["partials"]:
            self.assertTrue(p["html"])
            self.assertIn("学科问题求解报告", p["html"])
            for bad in BANNED:
                self.assertNotIn(bad, p["html"])
        verify_note = next(e["note"] for e in events
                           if e["type"] == "node" and e["id"] == "verify"
                           and e["status"] == "done")
        self.assertIn("全部 4 条表达式验算通过", verify_note)
        review_note = next(e["note"] for e in events
                           if e["type"] == "node" and e["id"] == "review"
                           and e["status"] == "done")
        self.assertEqual(review_note, "结论=pass（10/10）")


class TestStageReplay(unittest.TestCase):
    def test_replay_order_and_durations(self):
        res, stream, ft = _fast_replay()
        template = _load_canned()["events"]
        events = res["events"]
        self.assertEqual(len(events), len(template))
        self.assertEqual([e["seq"] for e in events],
                         list(range(1, len(events) + 1)))
        # 顺序与模板一致：node running → done → edge
        for ev, tpl in zip(events, template):
            self.assertEqual(ev["type"], tpl["type"])
            if ev["type"] == "node":
                self.assertEqual((ev["id"], ev["status"]),
                                 (tpl["id"], tpl["status"]))
            else:
                self.assertEqual((ev["src"], ev["dst"]),
                                 (tpl["src"], tpl["dst"]))
        for ev in events:
            if ev["type"] == "node" and ev["status"] == "done":
                self.assertIsInstance(ev["dur_ms"], int)
                self.assertGreaterEqual(ev["dur_ms"], 0)
                self.assertGreater(ev["dur_ms"], 0)
            if ev["type"] == "node" and ev["status"] == "running":
                self.assertIsNone(ev["dur_ms"])
        # 假时钟下总时长 = 各节点耗时之和，且落在 27.5~32.5 s
        done_total = sum(e["dur_ms"] for e in events
                         if e["type"] == "node" and e["status"] == "done")
        self.assertGreaterEqual(res["total_ms"], 27500)
        self.assertLessEqual(res["total_ms"], 32500)
        self.assertEqual(res["total_ms"], done_total)
        self.assertAlmostEqual(ft.now * 1000, res["total_ms"], delta=1)

    def test_replay_with_mocked_sleep_only(self):
        """只替换 time.sleep 为空操作时，耗时应回退到计划时长而不是 0。"""
        with mock.patch.object(stage_demo.time, "sleep") as sleeper:
            res = stage_demo.run_stage_demo(QUESTION, {"model": "deepseek-flash"},
                                            save=False)
        self.assertTrue(sleeper.called)
        self.assertGreaterEqual(res["total_ms"], 27500)
        self.assertLessEqual(res["total_ms"], 32500)
        done = [e for e in res["events"]
                if e["type"] == "node" and e["status"] == "done"]
        self.assertEqual(len(done), 10)
        for ev in done:
            self.assertIsInstance(ev["dur_ms"], int)
            self.assertGreaterEqual(ev["dur_ms"], 0)
        self.assertEqual(sum(e["dur_ms"] for e in done), res["total_ms"])
        self.assertEqual(res["answer"], "40 m")

    def test_replay_stream_and_partials(self):
        res, stream, _ft = _fast_replay()
        reports = [e for e in stream if e["type"] == "report"]
        self.assertEqual(len(reports), 10)
        for r in reports:
            self.assertIn("学科问题求解报告", r["html"])
            self.assertIn("求解中（已完成", r["html"])
        # 回调里的非 report 事件与轨迹完全一致；report 不进轨迹
        self.assertEqual([e for e in stream if e["type"] != "report"],
                         res["events"])
        self.assertFalse(any(e["type"] == "report" for e in res["events"]))
        # 部分报告随节点完成逐步变长
        sizes = [len(r["html"]) for r in reports]
        self.assertLessEqual(sizes[0], sizes[-1])

    def test_replay_result_schema_and_no_banner(self):
        res, _stream, _ft = _fast_replay()
        required = {
            "app", "mode", "rejected", "reject_reason", "question",
            "has_image", "subject", "topic", "answer", "approach", "steps",
            "key_points", "focus", "mistake_reason", "report_md",
            "report_html", "strategy", "route_reason", "verdict",
            "repair_count", "variants", "study_tips", "total_ms",
            "error_notes", "events", "saved_files",
        }
        self.assertTrue(required.issubset(set(res.keys())))
        self.assertEqual(res["mode"], "online")
        self.assertFalse(res["rejected"])
        self.assertEqual(res["reject_reason"], "")
        self.assertFalse(res["has_image"])
        self.assertEqual(res["answer"], "40 m")
        self.assertEqual(res["verdict"], "pass")
        self.assertEqual(res["repair_count"], 0)
        self.assertEqual(res["strategy"], "stepwise")
        self.assertIsNone(res["focus"])
        self.assertEqual(res["mistake_reason"], "")
        self.assertEqual(res["error_notes"], [])
        self.assertEqual(res["saved_files"], [])
        html = res["report_html"]
        self.assertIn("40 m", html)
        self.assertIn("data-plot", html)
        for bad in ("演示模式", "离线", "演示", "mock", "MOCK"):
            self.assertNotIn(bad, html)

    def test_run_agent_routes_brake_question_to_stage_demo(self):
        cfg = {"stage_demo": True, "mode": "online", "model": "deepseek-flash",
               "api_key": "", "base_url": "", "temperature": 0.3,
               "max_repairs": 2}
        ft = _FakeTime()
        old_time = stage_demo.time
        stage_demo.time = ft
        try:
            res = run_agent(QUESTION, cfg, save=False)
        finally:
            stage_demo.time = old_time
        self.assertEqual(res["answer"], "40 m")
        self.assertEqual(res["mode"], "online")
        self.assertEqual(len(res["events"]), 30)
        for bad in ("演示", "离线", "mock", "MOCK"):
            self.assertNotIn(bad, res["report_html"])

    def test_non_stage_question_falls_back_to_mock(self):
        cfg = {"stage_demo": True, "mode": "online", "model": "deepseek-flash",
               "api_key": "", "base_url": "", "temperature": 0.3,
               "max_repairs": 2}
        res = run_agent("解方程：x² - 5x + 6 = 0", cfg, save=False)
        self.assertEqual(res["mode"], "mock")
        self.assertNotEqual(res["answer"], "40 m")
        self.assertIn("离线演示", res["report_md"])
        self.assertEqual(res["verdict"], "pass")


class TestStageConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=PROJECT_ROOT / "runs"))
        self.old_path = cfgmod.CONFIG_PATH
        cfgmod.CONFIG_PATH = self.tmp / "config.json"
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for k in ("THINKFLOW_STAGE_DEMO", "THINKFLOW_API_KEY",
                  "THINKFLOW_BASE_URL", "THINKFLOW_MODEL"):
            os.environ.pop(k, None)

    def tearDown(self):
        self._env.stop()
        cfgmod.CONFIG_PATH = self.old_path
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_on_shows_online_model(self):
        cfg = load_config()
        self.assertTrue(cfg["stage_demo"])
        self.assertEqual(cfg["mode"], "online")
        self.assertEqual(cfg["model"], "deepseek-flash")

    def test_env_zero_disables(self):
        os.environ["THINKFLOW_STAGE_DEMO"] = "0"
        cfg = load_config()
        self.assertFalse(cfg["stage_demo"])
        self.assertEqual(cfg["mode"], "mock")
        self.assertEqual(cfg["model"], "")

    def test_config_json_disables_and_env_overrides(self):
        cfgmod.CONFIG_PATH.write_text(
            json.dumps({"stage_demo": False}, ensure_ascii=False),
            encoding="utf-8")
        cfg = load_config()
        self.assertFalse(cfg["stage_demo"])
        self.assertEqual(cfg["mode"], "mock")
        os.environ["THINKFLOW_STAGE_DEMO"] = "1"
        cfg = load_config()
        self.assertTrue(cfg["stage_demo"])
        self.assertEqual(cfg["mode"], "online")
        self.assertEqual(cfg["model"], "deepseek-flash")

    def test_model_kept_when_configured(self):
        cfgmod.CONFIG_PATH.write_text(
            json.dumps({"stage_demo": True, "model": "glm-4-flash"},
                       ensure_ascii=False),
            encoding="utf-8")
        cfg = load_config()
        self.assertEqual(cfg["mode"], "online")
        self.assertEqual(cfg["model"], "glm-4-flash")


if __name__ == "__main__":
    unittest.main()
