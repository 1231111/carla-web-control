"""Synthetic fixtures for isolated, local HTML rendering."""
import base64
from copy import deepcopy
from hashlib import sha256
from html.parser import HTMLParser
import json
import unittest

from scripts.dynamics_report import render_report


class Page(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.nodes = {}
        self.current = None
        self.csp = ""
        self.resources = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp = attrs["content"]
        if tag in ("script", "style"):
            self.current = attrs.get("id", tag)
            if self.current in self.nodes:
                raise ValueError("duplicate script or style")
            self.nodes[self.current] = ""
        if any(key in ("src", "href") or key.startswith("on") for key in attrs):
            self.resources.append(attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.current = None

    def handle_data(self, data):
        if self.current:
            self.nodes[self.current] += data


def fixture():
    return {"runId": "synthetic", "source": "test-fixture", "status": "blocked",
            "cases": [{"case": {"id": "coast-1", "maneuver": "coast", "speedKph": 20},
                       "samples": [{"tS": 0, "speedMps": 5.5, "requestedBrake": 1, "appliedBrake": .1,
                                    "modelPressureKPa": 25, "originSlipDeg": -1},
                                   {"tS": .05, "speedMps": None}, {"tS": .1, "speedMps": 0}],
                       "reference": [{"tS": 0, "speedMps": 5.51, "brakePressureKPa": 4}],
                       "evaluation": {"status": "blocked", "metrics": {"speedRmseMps": {
                           "value": .01, "uncertainty": None, "unit": "m/s", "limit": .5,
                           "status": "blocked", "aboveLimitAtS": []}}}}]}


class DynamicsReportTests(unittest.TestCase):
    def test_preflight_without_samples(self):
        html = render_report({"runId": "preflight", "source": "preflight", "status": "blocked",
                              "reasons": ["无可用引擎"], "productionAccepted": False})
        for label in ("预检", "阻塞", "无可用引擎", "未记录工况", "未签署生产验收"):
            self.assertIn(label, html)
        self.assertEqual(json.loads(Page(html).nodes["cases"]), [])

    def test_timestamps_gaps_and_measurement_provenance(self):
        data = fixture()
        original = deepcopy(data)
        page = Page(render_report(data))
        self.assertEqual(data, original)
        pair = json.loads(page.nodes["pair0"])
        self.assertEqual(pair["simulation"]["tS"], [0, .05, .1])
        self.assertEqual(pair["simulation"]["speedMps"], [5.5, None, 0])
        self.assertEqual(pair["simulation"]["requestedBrake"][0], 1)
        self.assertEqual(pair["simulation"]["appliedBrake"][0], .1)
        self.assertEqual(pair["simulation"]["modelPressureKPa"][0], 25)
        self.assertNotIn("brakePressureKPa", pair["simulation"])
        self.assertNotIn("sideslipDeg", pair["simulation"])
        self.assertEqual(pair["simulation"]["originSlipDeg"][0], -1)
        self.assertEqual(pair["reference"]["brakePressureKPa"], [4])
        self.assertIsNone(pair["metrics"]["speedRmseMps"]["uncertainty"])
        self.assertNotIn("aboveLimitAtS", pair["metrics"]["speedRmseMps"])

    def test_hostile_strings_are_data_not_executable(self):
        attack = '</script><img src=x onerror=alert(1)><script>/*恶意内容*/&'
        data = fixture()
        data.update(runId=attack, reasons=[attack])
        data["cases"][0]["case"]["id"] = attack
        data["cases"][0]["evaluation"]["reasons"] = [attack]
        html = render_report(data)
        page = Page(html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img", html)
        self.assertEqual(json.loads(page.nodes["cases"])[0]["case"]["id"], attack)
        self.assertEqual(json.loads(page.nodes["pair0"])["reasons"], [attack])
        self.assertIn("default-src 'none'", page.csp)
        self.assertEqual(page.resources, [])
        self.assertNotIn("innerHTML", page.nodes["script"])
        for name in ("style", "script"):
            digest = base64.b64encode(sha256(page.nodes[name].encode()).digest()).decode()
            self.assertIn(f"{name}-src 'sha256-{digest}'", page.csp)

    def test_invalid_curve_value_is_rejected(self):
        for value in (float("nan"), float("inf"), True, "9"):
            data = fixture()
            data["cases"][0]["samples"][1]["speedMps"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                render_report(data)

    def test_each_case_has_a_separate_trace_and_only_allowed_columns(self):
        data = fixture()
        data["cases"][0]["samples"][0]["private"] = "not-a-report-field"
        data["cases"].append({"case": {"id": "pending"}, "reference": None, "samples": [],
                              "reasons": ["无数据"]})
        html = render_report(data)
        self.assertNotIn("not-a-report-field", html)
        page = Page(html)
        self.assertEqual(len(json.loads(page.nodes["cases"])), 2)
        pending = json.loads(page.nodes["pair1"])
        self.assertEqual(pending["simulation"]["tS"], [])
        self.assertEqual(pending["reference"]["tS"], [])
        self.assertEqual(pending["reasons"], ["无数据"])

    def test_archive_label_contains_vehicle_and_multiplier(self):
        data = fixture()
        data["source"] = "offline"
        data["cases"][0]["case"] = dict(id="vehicle.test.roadcar · 轮胎倍率 0.9",
                                        maneuver="emergency", speedKph=21.678)
        page = Page(render_report(data))
        title = json.loads(page.nodes["cases"])[0]["title"]
        for text in ("vehicle.test.roadcar", "轮胎倍率 0.9", "紧急制动", "初速 21.68 km/h"):
            self.assertIn(text, title)

    def test_external_source_label(self):
        data = fixture()
        data["source"] = "external-simulation"
        self.assertIn("外部仿真 · 离线复算", render_report(data))

    def test_current_title_binds_vehicle_direction_g_repeat_and_partition(self):
        data = fixture()
        data["plan"] = {"blueprintId": "vehicle.test.roadcar"}
        data["cases"][0]["case"].update(maneuver="slalom", direction=-1, targetG=.2, speedKph=40,
                                        repeat=3, split="holdout")
        title = json.loads(Page(render_report(data)).nodes["cases"])[0]["title"]
        for text in ("vehicle.test.roadcar", "蛇形转向", "向左", "目标 0.2 g", "第 3 次", "独立留出"):
            self.assertIn(text, title)

    def test_missing_sample_intervals_marked_without_dropping_points(self):
        data = fixture()
        entry = data["cases"][0]
        entry["samples"] = [{"tS": t, "speedMps": 5} for t in (0, .05, .15, .2)]
        entry["reference"] = [{"tS": t, "speedMps": 5} for t in (0, .01, .02, .04)]
        pair = json.loads(Page(render_report(data)).nodes["pair0"])
        self.assertEqual(pair["simulation"]["breaks"], [2])
        self.assertEqual(pair["reference"]["breaks"], [3])
        self.assertEqual(pair["simulation"]["tS"], [0, .05, .15, .2])
        self.assertEqual(pair["reference"]["tS"], [0, .01, .02, .04])
