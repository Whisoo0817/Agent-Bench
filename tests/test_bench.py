import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from bench import VENDOR, client, compare, live, mock, qps, replay, script, summary, tasks, timeline

APPWORLD = unittest.skipUnless(VENDOR.exists(), "needs the AppWorld data")


def args(**kw):
    base = dict(split=["dev"], level=None, app=None, kind=None, num_apps=None, session=None, type=None, task=None, short=False, limit=None)
    return Namespace(**{**base, **kw})


class Selection(unittest.TestCase):
    def test_counts_and_filters(self):
        self.assertEqual(len(tasks.select(args(split=["iot"]))), 100)
        self.assertEqual({r["type"] for r in tasks.select(args(split=["iot"], app=["alarms"]))}, {"procedure"})
        self.assertEqual({r["scenario"] for r in tasks.select(args(split=["iot"], type=["question"], level=[2]))}, {"wasted_cooling"})
        self.assertEqual(len(tasks.select(args(split=["session"]))), 96)
        with self.assertRaises(ValueError):
            tasks.select(args(split=["iot"], app=["nope"]))

    @APPWORLD
    def test_appworld_counts_and_filters(self):
        self.assertEqual(len(tasks.load()), 100 + 96 + 732)
        self.assertEqual(len(tasks.select(args())), 57)
        self.assertEqual(len(tasks.select(args(level=[3]))), 3)
        rows = tasks.select(args(app=["venmo"]))
        self.assertTrue(rows and all("venmo" in r["apps"] for r in rows))
        kinds = [len(tasks.select(args(split=["train", "dev"], kind=[k]))) for k in ("question", "action")]
        self.assertEqual(kinds, [39, 108])
        one = tasks.select(args(task=[rows[0]["id"]] * 2, level=[3]))
        self.assertEqual([r["id"] for r in one], [rows[0]["id"]])

    def test_types_and_levels(self):
        """Every kind has one type, and its level follows from the functions its solution uses."""
        from iot.scenarios import SCENARIOS, TYPE_OF

        self.assertEqual(TYPE_OF.keys(), SCENARIOS.keys())
        self.assertEqual(set(TYPE_OF.values()), set(tasks.TYPES))
        gold = json.loads((script.IOT / "gold.json").read_text())
        for name, s in SCENARIOS.items():
            used = max(len({n for n, _ in gold[f"{name}_{i + 1}"]}) for i in range(s.variants))
            self.assertEqual(s.level, 1 if used <= 4 else 2 if used <= 7 else 3, (name, used))

    def test_short_has_every_kind_once(self):
        rows = tasks.select(args(split=["iot"], short=True))
        self.assertEqual((len(rows), len({r["scenario"] for r in rows})), (36, 36))

    def test_sessions_stay_whole(self):
        rows = tasks.select(args(split=["session"], session=["m1", "m2"]))
        self.assertEqual([len(u) for u in tasks.units(rows)], [8, 8])
        some = tasks.select(args(split=["session"], kind=["question"]))
        self.assertTrue(all(len(u) == 1 for u in tasks.units(some, isolated=True)))
        with self.assertRaises(ValueError):
            tasks.units(some)

    @APPWORLD
    def test_bad_requests_stop(self):
        for bad in (args(task=["nope"]), args(split=["test_normal"], app=["venmo"]), args(split=["test_normal"], kind=["action"]), args(app=["nope"]), args(split=["iot", "dev"])):
            with self.assertRaises(ValueError):
                tasks.select(bad)

    def test_score_uses_only_chosen_tasks(self):
        rows = [{"success": True, "level": 1}, {"success": False, "level": 1}]
        self.assertEqual(live.score(rows)["all"], {"pass": 1, "total": 2})
        self.assertNotIn("level 2", live.score(rows))


class Recording(unittest.TestCase):
    def test_delta_restores_prompts(self):
        a = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
        b = [*a, {"role": "assistant", "content": "x"}]
        c = [a[0], {"role": "user", "content": "changed"}]
        with tempfile.TemporaryDirectory() as d:
            prev, lines = [], []
            for i, m in enumerate((a, b, c)):
                lines.append(json.dumps({"task": "t", "index": i, "messages": live.delta(prev, m)}))
                prev = m
            (Path(d) / "calls.jsonl").write_text("\n".join(reversed(lines)))
            got = replay.load(d)["t"]
        self.assertEqual([r["prompt"] for r in got], [a, b, c])

    def test_arrivals_are_seeded(self):
        x = live.arrivals(2000, 4, 1)
        self.assertEqual(x, live.arrivals(2000, 4, 1))
        for n in (5, 24, 2000):
            self.assertLessEqual(live.arrivals(n, 4, 1)[-1], n / 4)
        self.assertAlmostEqual(2000 / x[-1], 4, delta=0.05)


class TurnMarker(unittest.TestCase):
    def test_only_the_user_marker_keeps_the_prefix(self):
        import os
        import sys

        from bench import ENGINE, ROOT

        os.environ["JOI_LANG"] = "en"
        site = ROOT / "runs/sites/unit"
        site.mkdir(parents=True, exist_ok=True)
        (site / "site.json").write_text(json.dumps({"url": "", "catalog": str(ROOT / "build/iot/catalog"), "now_ms": 0}))
        os.environ["JOI_SITE"] = str(site)
        sys.path.insert(0, str(ENGINE))
        from joi_agent.agent import Conversation

        for marker, kept in ((False, False), (True, True)):
            prompts = []

            def chat(messages, tools):
                prompts.append(json.loads(json.dumps(messages)))
                return {"role": "assistant", "content": "ok"}, {}

            talk = Conversation("appworld", chat=chat, system_prompt="s", limits={"turn_in_user": marker})
            talk.ask("one")
            talk.ask("two")
            self.assertEqual(prompts[1][:2] == prompts[0], kept)
            self.assertIn("Turn 2", prompts[1][-1 if marker else 0]["content"])


class Client(unittest.TestCase):
    def test_stream_timing_and_failure(self):
        server, url = mock.Mock(ttft=0.1, tpot=0.01, fail_every=2).start()
        self.addCleanup(server.shutdown)
        body = {"model": "gold", "messages": [{"role": "user", "content": "x"}], "min_tokens": 21}
        message, usage, timing = client.chat(url, body)
        self.assertEqual(usage["completion_tokens"], 21)
        self.assertAlmostEqual(timing["ttft"], 0.1, delta=0.05)
        self.assertAlmostEqual(timing["tpot"], 0.01, delta=0.003)
        with self.assertRaises(client.CallError):
            client.chat(url, body)


def write(folder, wins):
    folder.mkdir()
    rows = [
        {"id": f"s{i // 3}_{i % 3}", "scenario": f"s{i // 3}", "level": 1, "success": bool(w)}
        for i, w in enumerate(wins)
    ]
    (folder / "tasks.jsonl").write_text("\n".join(map(json.dumps, rows)))
    return str(folder)


class Compare(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_same_dropped_and_undecided(self):
        base = write(self.dir / "a", [i % 5 != 0 for i in range(600)])
        self.assertEqual(compare.compare([base], [base])["verdict"], "kept")
        half = write(self.dir / "b", [i % 5 != 0 and i % 2 for i in range(600)])
        got = compare.compare([base], [half])
        self.assertEqual((got["verdict"], got["gained"]), ("dropped", []))
        self.assertLess(got["p_value"], 0.001)
        few = write(self.dir / "c", [i % 5 != 0 for i in range(30)])
        near = write(self.dir / "d", [i % 5 != 0 and i != 1 for i in range(30)])
        self.assertEqual(compare.compare([few], [near])["verdict"], "undecided")

    def test_different_tasks_are_refused(self):
        with self.assertRaises(ValueError):
            compare.compare([write(self.dir / "a", [1] * 9)], [write(self.dir / "b", [1] * 6)])

    def test_sign_test(self):
        self.assertEqual(compare.flip_test([0, 0]), 1.0)
        self.assertAlmostEqual(compare.flip_test([1] * 5), 0.0625)
        self.assertAlmostEqual(compare.flip_test([1] * 4 + [-1]), 0.375)
        # Many small gains do not hide a few complete losses.
        self.assertLess(compare.flip_test([-1] * 8 + [0.25] * 8), 0.05)


class Throughput(unittest.TestCase):
    def test_counts_only_while_all_users_are_busy(self):
        done = lambda user, start, seconds: {"user": user, "started": start, "seconds": seconds, "success": True}
        call = lambda start, seconds: {"sent": start, "seconds": seconds, "ttft": 0.1, "tpot": 0.01, "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        # User 1 has nothing left to do at 10. From then on user 0 works alone until 30.
        tasks_ = [done(0, 0, 5), done(1, 0, 10), done(0, 5, 10), done(0, 15, 15)]
        got = qps.measure(tasks_, [call(0, 5), call(5, 10), call(20, 5)])
        self.assertEqual((got["users"], got["window_s"]), (2, 10))
        self.assertAlmostEqual(got["requests_per_s"], 2.5 / 10)
        self.assertAlmostEqual(got["calls_per_s"], 1.5 / 10)
        self.assertAlmostEqual(got["calls_in_flight"], 1.0)
        self.assertIsNone(got["cached_share"])  # the server did not say
        # The request of user 0 that began at 15 is outside, so 10 is the longest.
        self.assertEqual(got["request_s_p95"], 10)
        self.assertAlmostEqual(sum(got["time_share"].values()), 1)


class Gold(unittest.TestCase):
    def test_every_released_call_maps_to_a_function(self):
        for r in tasks.load().values():
            if r["split"] in ("train", "dev"):
                self.assertEqual(script.gold(r["id"])[-1][0], "supervisor__complete_task")


class Repeats(unittest.TestCase):
    def test_mean_and_interval(self):
        rows = [{"run": f"u4-r{i}", "server": "a", "speech": 0, "background": 0, "users": 4, "errors": 0, "setup": "x", "requests": 10, "passed": p, "requests_per_s": q}
                for i, (p, q) in enumerate([(9, 0.3), (10, 0.4), (8, 0.5)])]
        one, two, other = summary.summarise([*rows, {**rows[0], "users": 8}, {**rows[0], "setup": "y"}, {**rows[0], "errors": 1, "requests_per_s": 9}])
        self.assertEqual((one["runs"], two["runs"], other["runs"], two["requests_per_s"]), (3, 1, 1, {"mean": 0.3}))
        self.assertAlmostEqual(one["requests_per_s"]["half_95"], 4.303 * 0.1 / 3**0.5, 4)
        self.assertAlmostEqual(one["accuracy"]["mean"], 0.9)

    def test_timeline_splits_the_queue_from_prefill(self):
        with tempfile.TemporaryDirectory() as d:
            task = {"user": 0, "started": 1.0, "seconds": 5.0, "stt": {"sent": 1.0, "seconds": 0.5}, "tts": {"sent": 5.5, "seconds": 0.5}}
            (Path(d) / "tasks.jsonl").write_text(json.dumps(task))
            (Path(d) / "calls.jsonl").write_text(json.dumps({"user": 0, "id": "x", "sent": 1.5, "ttft": 1.0, "seconds": 3.0}))
            parts = {k: (b, round(s, 6)) for _, k, b, s in timeline.spans(d, {"x": 0.75})}
        self.assertEqual(parts, {"Tool call": (1.0, 5.0), "STT": (1.0, 0.5), "Waiting for a slot": (1.5, 0.75), "Prefill": (2.25, 0.25), "Decode": (2.5, 2.0), "TTS": (5.5, 0.5)})


if __name__ == "__main__":
    unittest.main()
