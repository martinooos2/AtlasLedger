"""Editable snapshots must never alter inventory baselines or stash balances."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from app import Handler
from atlas.scans import LocalData
from atlas.snapshots import Snapshots
from atlas.wealth import WealthSessions


def scan(i, qty, *, col=0, method="Stash open"):
    when = datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(minutes=i)
    items = [dict(id="chaos", name="Chaos Orb", quantity=qty, row=0, col=col)] if qty else []
    return dict(id=str(i), when=when.isoformat(), method=method,
                inventory=dict(kind="inventory", items=items))


def change(qty, price=0.1):
    return dict(id="chaos", name="Chaos Orb", quantity=qty, price=price)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.data = LocalData(Path(temp.name))
        self.data.put("prices", {"chaos": 0.1})
        self.shots = Snapshots(self.data)

    def rows(self):
        return self.shots.state()["snapshots"]

    def act(self, action, key, **params):
        return self.shots.action(dict(action=action, id=str(key), **params))["snapshots"]

    def test_only_inventory_scans_establish_the_time_and_loot_baseline(self):
        self.assertEqual(self.rows(), [])
        self.data.append(scan(1, 3))
        self.data.append(dict(id="tab", when=scan(2, 0)["when"], method="F8",
                              tab=dict(kind="currency", items=[change(3000)])))
        self.data.append(scan(3, 3))
        # A carried stack has moved slots during the deposit.
        self.data.append(scan(4, 1, col=1, method="After dump"))
        self.data.append(scan(5, 6, col=1))
        last, closing, repeat, first = self.rows()
        self.assertIsNone(first["start"])
        self.assertEqual(repeat["start"], first["when"])
        self.assertEqual(last["start"], closing["when"])
        self.assertEqual(last["previous_id"], first["id"])
        self.assertEqual(last["inventory_div"], 0.5)
        self.assertEqual(last["carried"][0]["quantity"], 1)
        self.assertEqual(first["inventory_div"], 0.3)
        for row in (repeat, closing):
            self.assertFalse(row["map_loot"])
            self.assertEqual(row["items"], [])
            self.assertEqual(row["inventory_div"], 0)
        self.assertFalse((self.data.folder / "snapshots.json").exists())

    def test_manual_signed_prices_and_empty_rows_are_local_to_a_snapshot(self):
        self.data.append(scan(1, 2))
        self.data.append(scan(2, 5))
        before = WealthSessions(self.data).state()
        items = [change(4), change(-7, 0.25), change(2, None)]
        row, first = self.act("set", 2, items=items)
        self.assertEqual((row["revenue_div"], row["cost_div"], row["inventory_div"]),
                         (0.4, 1.75, -1.35))
        self.assertTrue(row["partial"])
        self.assertEqual(row["unpriced"], 1)
        self.assertEqual(first["inventory_div"], 0.2)
        self.assertEqual(before, WealthSessions(self.data).state())
        self.data.put("prices", {"chaos": 0.2})
        self.assertEqual([i["value"] for i in self.rows()[0]["items"]], [0.8, -1.75, None])
        self.assertIsNone(self.act("set", 2, items=[change(3, None)])[0]["inventory_div"])
        zero = self.act("set", 2, items=[])[0]
        self.assertTrue(zero["map_loot"])
        self.assertEqual(zero["inventory_div"], 0)
        self.assertEqual(self.data.read("inventory", {})["items"][0]["quantity"], 5)

    def test_merge_uses_previous_chronological_loot_with_same_rate_aggregation(self):
        self.data.put("scans", [scan(0, 0), scan(1, 2), scan(2, 0, method="After dump"),
                                scan(3, 2), scan(4, 3)])
        self.act("rename", 1, name="  Test map  ")
        self.act("pin", 3)
        self.act("set", 3, items=[change(2), change(1, 0.3), change(-1)])
        newest, merged, _, _ = self.act("merge", 3, previous_id="1")
        self.assertEqual(newest["previous_id"], merged["id"])
        self.assertEqual(merged["start"], scan(0, 0)["when"])
        self.assertEqual(merged["when"], scan(3, 0)["when"])
        self.assertEqual(merged["merged"], 2)
        self.assertTrue(merged["pinned"])
        self.assertEqual(merged["name"], "Test map")
        self.assertEqual([(i["quantity"], i["price"]) for i in merged["items"]],
                         [(4, 0.1), (1, 0.3), (-1, 0.1)])
        self.assertEqual(merged["inventory_div"], 0.6)
        merged = self.act("merge", 4)[0]
        self.assertEqual(merged["merged"], 3)
        self.assertEqual(merged["inventory_div"], 0.7)
        self.assertEqual(len(self.data.read("scans", [])), 5)
        self.assertEqual(self.rows(), Snapshots(self.data).state()["snapshots"])

    def test_pin_and_merged_rows_survive_log_rotation(self):
        self.data.put("scans", [scan(1, 1), scan(2, 3), scan(3, 4)])
        self.act("pin", 1)
        self.act("rename", 2, name="Rounds 2 and 3")
        self.act("merge", 3)
        self.data.put("scans", [scan(i, i) for i in range(4, 104)])
        rows = Snapshots(self.data).state()["snapshots"]
        self.assertEqual(len(rows), 102)
        self.assertEqual(rows[-2]["name"], "Rounds 2 and 3")
        self.assertEqual(rows[-2]["inventory_div"], 0.3)
        self.assertTrue(rows[-1]["pinned"])
        self.assertFalse(self.act("pin", 1)[-1]["pinned"])
        self.act("delete", 1)
        self.act("delete", 2)
        self.assertEqual(len(self.rows()), 100)

    def test_merge_into_first_snapshot_uses_the_first_known_time(self):
        self.data.put("scans", [scan(1, 2), scan(2, 4), scan(3, 5)])
        self.act("merge", 2)
        row, = self.act("merge", 3)
        self.assertEqual((row["start"], row["when"]), (scan(1, 2)["when"], scan(3, 5)["when"]))
        self.assertEqual(row["inventory_div"], 0.5)

    def test_deleting_a_snapshot_does_not_count_the_same_item_again(self):
        self.data.append(scan(1, 10))
        self.data.append(scan(2, 11))
        raw = (self.data.folder / "scans.json").read_bytes()
        last, = self.act("delete", 1)
        self.assertEqual(last["inventory_div"], 0.1)
        self.assertIsNone(last["previous_id"])
        self.assertEqual(self.rows(), [last])
        self.assertEqual((self.data.folder / "scans.json").read_bytes(), raw)

    def test_invalid_edits_and_stale_merges_do_not_modify_the_file(self):
        self.data.put("scans", [scan(1, 1), scan(2, 3)])
        self.act("pin", 1)
        original = self.data.read("snapshots", {})
        for action, key, params in [
                ("merge", 1, {}), ("merge", 2, {"previous_id": "old"}),
                ("rename", 2, {"name": "a\nline"}), ("delete", 999, {}),
                ("missing", 1, {}), ("set", 1, {"items": {}})]:
            with self.assertRaises(ValueError):
                self.act(action, key, **params)
        for item in [change(True), change(0), change(1.5), change(2, -1),
                     change(2, float("nan")), change(1, float("inf")), change(2**53),
                     dict(change(1), id=""), dict(change(2), name="\ud800")]:
            with self.assertRaises(ValueError):
                self.act("set", 1, items=[item])
        self.assertEqual(original, self.data.read("snapshots", {}))

    def test_authenticated_snapshot_endpoint(self):
        self.data.append(scan(1, 3))
        server = SimpleNamespace(host="127.0.0.1:8080", url="http://127.0.0.1:8080",
                                 token="test", snapshots=self.shots, profiles=None,
                                 data=self.data, profile_lock=self.data.lock)

        def request(status, *, token="", action=None):
            method = "POST" if action else "GET"
            body = json.dumps(action).encode() if action else b""
            headers = (f"{method} /api/snapshots HTTP/1.0\r\nHost: {server.host}\r\n"
                       f"X-Atlas: {token}\r\nContent-Length: {len(body)}\r\n\r\n").encode()
            connection = Mock()
            connection.makefile.return_value = BytesIO(headers + body)
            Handler(connection, ("127.0.0.1", 10000), server)
            response = b"".join(call.args[0] for call in connection.sendall.call_args_list)
            head, payload = response.split(b"\r\n\r\n", 1)
            self.assertEqual(int(head.split()[1]), status)
            return json.loads(payload)

        request(403)
        request(400, token=server.token, action={"action": "set"})
        result = request(200, token=server.token, action={"action": "pin", "id": "1"})
        self.assertTrue(result["snapshots"][0]["pinned"])
        self.assertEqual(request(200, token=server.token), result)
