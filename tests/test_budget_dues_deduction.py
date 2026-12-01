"""월별 회비 부족액 계산, 읽기 전용."""
import copy
import contextlib
import io
import json
from unittest import mock

from helpers import NAMES, StoreCase
from moim import cli
from moim.features import budget

KIM, LEE, PARK = NAMES


class DuesDeductionTest(StoreCase):
    def command(self, *args):
        self.store.save()
        path = self.path("config.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"data": self.store.path, "dues": self.cfg["dues"]}, stream)
        with open(self.store.path, "rb") as stream:
            before = stream.read()
        lines, error = [], io.StringIO()
        with contextlib.redirect_stderr(error), mock.patch("moim.cli.Store.save", autospec=True) as save:
            code = cli.main(["--config", path, "budget", "deduction", *args],
                            out=lines.append)
            save.assert_not_called()
        with open(self.store.path, "rb") as stream:
            self.assertEqual(stream.read(), before)
        return code, lines, error.getvalue()

    def pay(self, name, amount, day="2026-11-02", source="manual"):
        self.store.data.setdefault("payments", []).append({
            "date": day, "member": name, "amount": amount, "source": source})

    def test_partial_full_and_overpayment(self):
        self.pay(KIM, 7000)
        self.pay(KIM, 5000, "2026-11-30", "bank")
        self.pay(LEE, 20000)
        self.pay(PARK, 25000)
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"),
                         {KIM: 8000})

    def test_membership_endpoints_and_roster_order(self):
        self.store.data["members"] = [
            {"name": "초일탈퇴", "joined": "2026-09-01", "left": "2028-02-01"},
            {"name": "말일가입", "joined": "2028-02-29", "left": None},
            {"name": "중간회원", "joined": "2028-02-02", "left": "2028-02-28"}]
        result = budget.dues_deduction(self.store, self.cfg, (2028, 2))
        self.assertEqual(result, {"초일탈퇴": 20000, "말일가입": 20000})
        self.assertEqual(list(result), ["초일탈퇴", "말일가입"])

    def test_other_month_payments_do_not_reduce_this_month(self):
        self.pay(KIM, 20000, "2026-10-31")
        self.pay(KIM, 20000, "2026-12-01")
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"),
                         {KIM: 20000, LEE: 20000, PARK: 20000})

    def test_empty_old_payments_and_zero_due(self):
        for old in (None, []):
            self.store.data["payments"] = old
            self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"),
                             {KIM: 20000, LEE: 20000, PARK: 20000})
            self.assertEqual(self.store.data["payments"], old)
        self.cfg["dues"]["monthly"] = 0
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"), {})
        self.store.data["members"] = []
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"), {})

    def test_invalid_month_and_missing_or_invalid_due(self):
        for month in ("2026-13", (True, 11)):
            with self.subTest(month=month), self.assertRaises(ValueError):
                budget.dues_deduction(self.store, self.cfg, month)
        for cfg in ({}, {"dues": {"monthly": None}}, {"dues": {"monthly": -1}}):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                budget.dues_deduction(self.store, cfg, "2026-11")

    def test_store_configuration_and_file_are_unchanged(self):
        self.pay(KIM, 1000)
        self.store.save()
        original = copy.deepcopy(self.store.data), copy.deepcopy(self.cfg)
        with open(self.store.path, "rb") as stream:
            saved = stream.read()
        budget.dues_deduction(self.store, self.cfg, "2026-11")
        self.assertEqual((self.store.data, self.cfg), original)
        with open(self.store.path, "rb") as stream:
            self.assertEqual(stream.read(), saved)

    def test_cli_displays_deduction_without_changing_settlement_data(self):
        self.pay(KIM, 19000)
        self.pay(LEE, 20000)
        self.pay(PARK, 25000)
        before = copy.deepcopy(self.store.data)
        code, lines, error = self.command("--month", "2026-11")
        self.assertEqual((code, error), (0, ""))
        text = "\n".join(lines)
        rows = [line.split() for line in text.splitlines() if line.startswith(tuple(NAMES))]
        self.assertEqual(rows, [[KIM, "0", "1,000", "-1,000"],
                                [LEE, "0", "0", "0"], [PARK, "0", "0", "0"]])
        self.assertIn("회비 차감 합계 1,000원", text)
        self.assertEqual(self.store.data, before)

    def test_cli_no_deduction(self):
        self.cfg["dues"]["monthly"] = 0
        code, lines, error = self.command("--month", "2026-11")
        self.assertEqual((code, error), (0, ""))
        text = "\n".join(lines)
        rows = [line.split() for line in text.splitlines() if line.startswith(tuple(NAMES))]
        self.assertEqual(rows, [[name, "0", "0", "0"] for name in NAMES])
        self.assertIn("회비 차감 합계 0원", text)

    def test_cli_invalid_month_returns_one_error_line(self):
        code, lines, error = self.command("--month", "2026-13")
        self.assertEqual((code, lines), (1, []))
        self.assertEqual(len(error.splitlines()), 1)
        self.assertTrue(error.startswith("오류: "))

    def test_one_won_short_zero_payment_and_unknown_member(self):
        self.pay(KIM, 19999)
        self.pay(LEE, 0)
        self.pay("명부밖", 999999)
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2026-11"),
                         {KIM: 1, LEE: 20000, PARK: 20000})

    def test_previous_month_leave_and_next_month_join_are_excluded(self):
        self.store.data["members"] = [
            {"name": "전월탈퇴", "joined": "2026-01-01", "left": "2027-01-31"},
            {"name": "다음달가입", "joined": "2027-03-01", "left": None},
            {"name": "이번달회원", "joined": "2027-02-01", "left": None}]
        self.assertEqual(budget.dues_deduction(self.store, self.cfg, "2027-02"),
                         {"이번달회원": 20000})
