"""CM4Stack SensorHub: Auswertung, Verläufe, Kachel-Werte, Alarme."""

import unittest

import _helpers  # noqa: F401  (Pfade/Ersatzmodule)
_helpers.require_mode("hmi")
from _helpers import sample, sample_with_plant, reset_hub
import cm4_hub


class ParseTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)

    def test_sensors_from_sample(self):
        p = cm4_hub.parse_data(sample())
        used = {k: v for k, v in p["sensors"].items() if v["used"]}
        self.assertEqual(sorted(used), [1, 2, 3])
        self.assertEqual(used[1]["name"], "Inlet")
        self.assertAlmostEqual(used[2]["temp_c"], 25.87)
        self.assertTrue(used[3]["ok"])
        self.assertFalse(p["sensors"][4]["used"])
        self.assertEqual(p["sensors"][4]["msg"], "Kein Sensor gefunden")   # übersetzt
        self.assertEqual(p["diff"]["dp_pa"], 38.0)
        self.assertEqual(p["diff"]["avg"], 39.9)

    def test_rejects_other_json(self):
        with self.assertRaises(ValueError):
            cm4_hub.parse_data({"bme680": {}})

    def test_split_url(self):
        self.assertEqual(cm4_hub.split_url("192.168.1.105"), ("192.168.1.105", "/api/data"))
        self.assertEqual(cm4_hub.split_url("http://h:8080/"), ("h:8080", "/api/data"))
        self.assertEqual(cm4_hub.split_url("http://h/x/y"), ("h", "/x/y"))
        self.assertIsNone(cm4_hub.split_url(""))

    def test_parse_source(self):
        self.assertEqual(cm4_hub.parse_source("hub3"), 3)
        self.assertIsNone(cm4_hub.parse_source("hub10"))
        self.assertIsNone(cm4_hub.parse_source("ext1"))
        self.assertIsNone(cm4_hub.parse_source(cm4_hub.PLANT_SOURCE))


class ApplyTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)

    def test_history_only_on_new_reading(self):
        p = cm4_hub.parse_data(sample())
        self.assertTrue(cm4_hub.apply(p))
        self.assertFalse(cm4_hub.apply(p))           # gleiche Messung nicht doppelt
        self.assertEqual(len(cm4_hub.history(1)), 1)
        self.assertIsNone(cm4_hub.history(4))        # unbelegter Slot: kein Verlauf
        self.assertEqual(len(cm4_hub.diff_history), 1)

    def test_reading(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        r = cm4_hub.reading(2)
        self.assertTrue(r["ok"])
        self.assertEqual(r["name"], "outlet")
        self.assertFalse(cm4_hub.reading(5)["ok"])

    def test_reading_before_first_answer(self):
        self.assertEqual(cm4_hub.reading(1)["msg"], "Verbinde...")

    def test_plant_values(self):
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        latest = cm4_hub.plant_history.latest()[1]
        self.assertEqual(latest["hp_bar"], 27.2)
        self.assertEqual(latest["superheat_k"], 2.1)
        self.assertEqual(latest["power_w"], 4210)
        self.assertEqual(latest["noise_db"], 88.0)

    def test_no_plant_values_in_plain_sample(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        self.assertIsNone(cm4_hub.plant_history.latest())

    def test_sections_for_tiles(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        self.assertEqual(cm4_hub.section("system")["ip"], "192.168.1.105")
        self.assertFalse(cm4_hub.section("noise")["present"])
        cm4_hub.STATE["last_ok_ms"] -= 10 ** 7
        self.assertTrue(cm4_hub.section("noise")["_offline"])


class AlarmTest(unittest.TestCase):
    def setUp(self):
        self.cfg = {"cm4_hub": {"enabled": True, "base_url": "http://x",
                                "alarms": {"hp_max_bar": 26, "repeat_min": 0}}}
        reset_hub(cm4_hub, self.cfg)
        self.fired = []
        cm4_hub.on_alarm = lambda new, settings: self.fired.append([a["key"] for a in new])

    def test_no_alarm_in_sample(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        self.assertEqual(cm4_hub.update_alarms(), [])

    def test_alarms_and_rising_edge(self):
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        cm4_hub.update_alarms()
        keys = [a["key"] for a in cm4_hub.STATE["alarms"]]
        self.assertEqual(keys, ["noise", "superheat_low", "hp_high"])
        cm4_hub.update_alarms()
        self.assertEqual(len(self.fired), 1, "Ton nur beim Auftreten, nicht bei jeder Runde")

    def test_disabled_checks(self):
        self.cfg["cm4_hub"]["alarms"].update({"noise": False, "superheat_min_k": 0, "hp_max_bar": 0})
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        self.assertEqual(cm4_hub.check_alarms(), [])

    def test_offline_alarm(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        cm4_hub.STATE["last_ok_ms"] -= 10 ** 7
        cm4_hub.update_alarms()
        self.assertEqual([a["key"] for a in cm4_hub.STATE["alarms"]], ["offline"])
        self.assertFalse(cm4_hub.STATE["alarms"][0]["beep"], "Hub offline piept standardmäßig nicht")

    def test_offline_alarm_with_beep(self):
        self.cfg["cm4_hub"]["alarms"]["offline_beep"] = True
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        cm4_hub.STATE["last_ok_ms"] -= 10 ** 7
        cm4_hub.update_alarms()
        self.assertTrue(cm4_hub.STATE["alarms"][0]["beep"])

    def test_other_alarms_still_beep(self):
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        cm4_hub.update_alarms()
        self.assertTrue(all(a.get("beep", True) for a in cm4_hub.STATE["alarms"]))


if __name__ == "__main__":
    unittest.main()
