"""회비 차감의 기본 조회: 기존 정산·입금·저장 자료를 보존한다."""
import copy
from types import SimpleNamespace
from unittest.mock import patch
from helpers import StoreCase
from moim.commands import budget as command
from moim.features import settle


class DeductionBalanceViewTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.data["members"] = [{"name": name, "joined": "2026-09-01", "left": None}
                                      for name in ["이서연", "박지훈", "김민수"]]
        self.store.data["expenses"] = [
            {"id": 1, "date": "2026-11-10", "payer": "이서연", "amount": 18000,
             "members": ["이서연", "박지훈", "김민수"], "category": None, "memo": "", "deleted": False},
            {"id": 2, "date": "2026-11-20", "payer": "박지훈", "amount": 2000,
             "members": ["박지훈", "김민수"], "category": None, "memo": "", "deleted": False}]
        self.store.data["payments"] = [
            {"date": "2026-11-01", "member": "이서연", "amount": 12000},
            {"date": "2026-11-01", "member": "김민수", "amount": 20000}]

    def run_view(self, month="2026-11"):
        output = []
        changed = command.run("deduction", SimpleNamespace(month=month),
                              self.cfg, self.store, output.append)
        self.assertFalse(changed)
        return "\n".join(output)

    def test_signed_balances_total_roster_order_and_no_write(self):
        self.store.save()
        before = copy.deepcopy(self.store.data)
        with open(self.store.path, "rb") as stream:
            saved = stream.read()
        basic = settle.balances(self.store, "2026-11-01", "2026-11-30")
        with patch.object(self.store, "save") as save:
            output = self.run_view()
            save.assert_not_called()
        rows = [line.split() for line in output.splitlines() if line.startswith(("이서연", "박지훈", "김민수"))]
        self.assertEqual(rows, [["이서연", "12,000", "8,000", "4,000"],
                                ["박지훈", "-5,000", "20,000", "-25,000"],
                                ["김민수", "-7,000", "0", "-7,000"]])
        self.assertIn("회비 차감 합계 28,000원은 모임 통장 몫", output)
        self.assertEqual(self.store.data, before)
        self.assertEqual(settle.balances(self.store, "2026-11-01", "2026-11-30"), basic)
        with open(self.store.path, "rb") as stream:
            self.assertEqual(stream.read(), saved)

    def test_no_expenses_or_zero_dues_and_invalid_month(self):
        self.store.data["expenses"] = []
        self.assertIn("이서연", self.run_view())
        self.cfg["dues"]["monthly"] = 0
        self.assertIn("회비 차감 합계 0원", self.run_view())
        self.assertEqual(self.store.data["expenses"], [])
        with self.assertRaises(ValueError):
            self.run_view("2026-13")

    def test_only_selected_month_affects_settlement(self):
        expected = self.run_view()
        for eid, day in [(3, "2026-10-31"), (4, "2026-12-01")]:
            self.store.data["expenses"].append({"id": eid, "date": day, "payer": "김민수",
                "amount": 99000, "members": ["이서연", "박지훈", "김민수"], "category": None, "memo": ""})
        self.assertEqual(self.run_view(), expected)
