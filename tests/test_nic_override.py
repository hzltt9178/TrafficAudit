"""验证网卡覆盖及恢复智能默认对历史样本的影响。"""
import os
import tempfile
import unittest

import db


class NicOverrideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "traffic.db")
        db.init_db(self.path)
        self.sid = db.start_new_session("2026-12-15 10:00:00", self.path)["id"]

    def sample(self, m, n, default_tun=0):
        readings = [
            dict(nic_name="Wi-Fi", category="physical", default_include=1,
                 is_up=1, raw_recv=n, raw_sent=0),
            dict(nic_name="Mihomo", category="virtual_uplink" if default_tun else "vpn_tun",
                 default_include=default_tun, is_up=1, raw_recv=n, raw_sent=0),
        ]
        return db.record_samples(self.sid, f"2026-12-15 10:{m:02}:00",
                                 1, readings, m == 0, self.path)

    def total(self):
        return db.get_session_summary(self.sid, self.path)["recv_bytes"]

    def test_reset_tun_include(self):
        self.sample(0, 0)
        self.assertEqual(self.sample(1, 100), (100, 0))
        db.set_nic_override("Mihomo", 1, self.path)
        self.assertEqual(self.sample(2, 200), (200, 0))
        self.assertEqual(self.total(), 400)
        db.set_nic_override("Mihomo", None, self.path)
        self.assertEqual(self.total(), 200)

    def test_reset_physical_exclude(self):
        self.sample(0, 0)
        db.set_nic_override("Wi-Fi", 0, self.path)
        self.assertEqual(self.sample(1, 100), (0, 0))
        self.assertEqual(self.total(), 0)
        db.reset_nic_overrides(self.path)
        self.assertEqual(self.total(), 100)

    def test_default_classification_saved_per_sample(self):
        self.sample(0, 0)
        self.sample(1, 100, default_tun=1)
        self.sample(2, 200, default_tun=0)
        self.assertEqual(self.total(), 300)
        db.set_nic_override("Mihomo", 0, self.path)
        self.assertEqual(self.total(), 200)
        db.reset_nic_overrides(self.path)
        self.assertEqual(self.total(), 300)


if __name__ == "__main__":
    unittest.main()
