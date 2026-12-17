import csv
import json
import shutil
import struct
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEED_DIR = ROOT / "scripts" / "monitoring_feed"
if str(FEED_DIR) not in sys.path:
    sys.path.insert(0, str(FEED_DIR))

import gnss_adapter  # noqa: E402
import seismic_adapter  # noqa: E402
import weather_adapter  # noqa: E402
from common import redact_obj, redact_text  # noqa: E402

def make_temp_dir() -> Path:
    path = Path(__file__).resolve().parent / f"_monitoring_feed_test_{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cleanup_temp_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


class WeatherAdapterTests(unittest.TestCase):
    def test_pressure_is_converted_from_pa_to_hpa(self):
        self.assertEqual(weather_adapter.normalize_metric_value("4101", 78540), 785.4)
        self.assertEqual(weather_adapter.normalize_metric_value("4097", 0.12), 0.1)

    def test_platform_observation_shape_and_bucketing(self):
        ts1 = 1797435933347
        ts2 = ts1 + 5000
        history = {
            "4097": [[ts1, 0.1]],
            "4098": [[ts1, 90.6]],
            "4113": [[ts1, 0.0]],
            "4213": [[ts1, 1522.52]],
        }
        latest = {
            "4104": {"value": 51.3, "timestampMs": ts2},
            "4105": {"value": 0.0, "timestampMs": ts2},
        }
        observations, latest_obs_ms = weather_adapter.build_platform_observations(
            history,
            latest,
            {"deviceEui": "EUI", "deviceName": "CHGS01", "channelIndex": "20"},
            "CHGS01",
        )
        self.assertEqual(len(observations), 1)
        self.assertEqual(latest_obs_ms, ts2)
        obs = observations[0]
        self.assertEqual(obs["station_id"], "CHGS01")
        self.assertEqual(obs["temperature_c"], 0.1)
        self.assertEqual(obs["humidity_pct"], 90.6)
        self.assertEqual(obs["wind_direction_deg"], 51.3)
        self.assertEqual(obs["precipitation_mm"], 0.0)
        self.assertEqual(obs["source"], "sensecap-chgs01")
        self.assertEqual(obs["raw"]["measurements"]["4213"]["value"], 1522.52)
        self.assertTrue(obs["obs_time"].endswith("Z"))


class SeismicAdapterTests(unittest.TestCase):
    @staticmethod
    def _frame(dtype, dev_id, channel_type, payload, weeks=2449, ms=315400000):
        header = struct.pack(
            "<IIIIIIII",
            dtype,
            dev_id,
            channel_type,
            32,
            len(payload),
            0,
            weeks,
            ms,
        )
        return header + payload

    def test_registration_packet_is_324_bytes(self):
        packet = seismic_adapter.build_registration_packet(
            "test-key", "project:test", 955555
        )
        self.assertEqual(len(packet), 324)
        self.assertEqual(struct.unpack_from("<I", packet, 0)[0], 201)
        self.assertEqual(struct.unpack_from("<I", packet, 16)[0], 292)

    def test_waveform_frame_parses_24bit_samples(self):
        raw_values = [1, 0, -1]
        payload = b"".join(
            int(value & 0xFFFFFF).to_bytes(3, "big") for value in raw_values
        )
        frame = self._frame(280, 5200369, 0, payload)
        parser = seismic_adapter.FrameParser()
        # Split across two chunks to verify TCP fragmentation handling.
        events = parser.feed(frame[:17]) + parser.feed(frame[17:])
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["channel"], "Z")
        self.assertEqual(event["nSamples"], 3)
        self.assertEqual(event["samples"][0], seismic_adapter.SCALE)
        self.assertEqual(event["samples"][2], -seismic_adapter.SCALE)
        expected_ts = seismic_adapter.gps_to_unix_ms(2449, 315400000)
        self.assertEqual(event["timestampMs"], expected_ts)

    def test_telemetry_frame_parses_503_json(self):
        payload = json.dumps(
            {
                "battery": 8255,
                "tilt": 5.48,
                "latitude": 30.1746998,
                "longitude": 94.9354706,
                "height": 2352.9,
                "signalintensity": -77,
                "sinr": 22,
                "gspintensity": 43,
                "memory": 246,
                "chargingstatus": 7,
                "chargingvalue": 0,
            }
        ).encode("utf-8")
        frame = self._frame(503, 5200369, 0, payload)
        events = seismic_adapter.FrameParser().feed(frame)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["type"], "status")
        self.assertEqual(event["battery"], 8.255)
        self.assertEqual(event["latitude"], 30.1746998)
        self.assertEqual(event["signalIntensity"], -77.0)

    def test_wave_csv_matches_platform_contract(self):
        temp = make_temp_dir()
        try:
            dzd_dir = temp / "dzd"
            dzd_dir.mkdir()
            points = [(1797436135500 + i * 4, 0.01 * i) for i in range(10)]
            meta = seismic_adapter._write_wave_file(dzd_dir, "Z", points)
            self.assertIsNotNone(meta)
            path = dzd_dir / meta["name"]
            self.assertRegex(path.name, r"^wave_Z_\d{8}_\d{6}\.csv$")
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "Timestamp,Direction,Voltage_mV")
            self.assertEqual(len(lines), 11)
            cols = lines[1].split(",")
            self.assertEqual(len(cols), 3)
            self.assertEqual(cols[1], "Z")
            self.assertAlmostEqual(float(cols[2]), 0.0, places=6)
        finally:
            cleanup_temp_dir(temp)


class GnssAdapterTests(unittest.TestCase):
    def setUp(self):
        self.station = {
            "id": "ZMN01",
            "name": "西藏01站",
            "ref_baseline": [780.3616, -856.9933, -58.8131],
            "ref_xyz": [-476382.028, 5500046.763, 3187794.326],
            "ref_llh": [30.17039716, 94.95027249, 2141.266],
        }
        self.fix_line = (
            "2026/12/16 15:45:55.000 780.3616 -856.9933 -58.8131 "
            "1 25 0.010 0.010 0.020 0.001 0.001 0.001 0.50 8.0 "
            "30.170397160 94.950272490 2141.266000000"
        )

    def test_fix_line_is_zero_displacement_and_utc_converted(self):
        epoch = gnss_adapter.parse_monitor_line(self.fix_line, self.station)
        self.assertIsNotNone(epoch)
        self.assertEqual(epoch["q"], 1)
        self.assertEqual(epoch["q_label"], "FIX")
        self.assertAlmostEqual(epoch["de_mm"], 0.0, places=2)
        self.assertAlmostEqual(epoch["dn_mm"], 0.0, places=2)
        self.assertAlmostEqual(epoch["du_mm"], 0.0, places=2)
        self.assertEqual(epoch["timestamp_utc"], "2026-12-16T15:45:37.000Z")
        self.assertEqual(epoch["horizontal_displacement_mm"], 0.0)

    def test_float_line_reports_horizontal_resultant(self):
        line = (
            "2026/12/16 15:45:56.000 779.9491 -857.2531 -59.0713 "
            "2 6 2.3377 1.7567 8.0501 1.5527 -2.4099 -3.5641 0.00 0.0 "
            "30.170394822 94.950268211 2141.007822530"
        )
        epoch = gnss_adapter.parse_monitor_line(line, self.station)
        self.assertIsNotNone(epoch)
        self.assertEqual(epoch["q_label"], "FLOAT")
        self.assertAlmostEqual(epoch["de_mm"], -412.5, places=1)
        self.assertAlmostEqual(epoch["dn_mm"], -259.8, places=1)
        self.assertAlmostEqual(
            epoch["horizontal_displacement_mm"],
            round((epoch["de_mm"] ** 2 + epoch["dn_mm"] ** 2) ** 0.5, 2),
            places=2,
        )

    def test_station_outputs_have_platform_shapes(self):
        epoch = gnss_adapter.parse_monitor_line(self.fix_line, self.station)
        temp = make_temp_dir()
        try:
            output_dir = temp
            outputs = gnss_adapter._write_station_outputs(output_dir, "ZMN01", [epoch])
            payload = json.loads((output_dir / outputs["platformJson"]).read_text(encoding="utf-8"))
            self.assertTrue(payload["success"])
            self.assertEqual(payload["total"], 1)
            self.assertEqual(payload["data"][0]["record_time"], "2026-12-16T15:45:37.000Z")
            self.assertEqual(payload["data"][0]["displacement"], 0.0)

            with (output_dir / outputs["uploadCsv"]).open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], ["timestamp", "displ"])
            self.assertEqual(rows[1][0], "2026-12-16 15:45")
            self.assertEqual(rows[1][1], "0.00")
        finally:
            cleanup_temp_dir(temp)


class CommonTests(unittest.TestCase):
    def test_redaction_masks_secrets(self):
        self.assertNotIn("secret", redact_text("ntrip://user:secret@example.com:2101/ZMN01"))
        masked = redact_obj({"accessKey": "abc", "accessId": "def", "key": "ghi", "ok": 1})
        self.assertEqual(masked["accessKey"], "***")
        self.assertEqual(masked["accessId"], "***")
        self.assertEqual(masked["key"], "***")
        self.assertEqual(masked["ok"], 1)


if __name__ == "__main__":
    unittest.main()