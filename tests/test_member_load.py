import contextlib
import copy
import io
import json
import unittest
from helpers import NAMES, StoreCase
from moim import cli
from moim.features import expenses

KIM, LEE, PARK = NAMES


class TestMemberLoad(StoreCase):
    def test_load_members_file_adds_new_and_trailing_comma(self):
        by_name = {m.get("name"): m for m in self.store.data.get("members", [])}
        kim_joined = by_name.get(KIM).get("joined")
        members_txt = self.path("members.txt")
        lines = (
            "# 모임 회원 명부",
            "",
            f"{KIM},{kim_joined}",
            "최유진,2026-11-05,",
            "정하늘,2026-11-02,2026-11-20",
        )
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        added, left_applied, errors = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added, ["최유진", "정하늘"])
        self.assertEqual(left_applied, [])
        self.assertEqual(errors, [])

        updated = {m.get("name"): m for m in self.store.data.get("members", [])}
        self.assertEqual(updated.get("최유진").get("joined"), "2026-11-05")
        self.assertIsNone(updated.get("최유진").get("left"))
        self.assertEqual(updated.get("정하늘").get("joined"), "2026-11-02")
        self.assertEqual(updated.get("정하늘").get("left"), "2026-11-20")

    def test_load_members_file_applies_leave_and_reports_errors_with_reasons(self):
        by_name = {m.get("name"): m for m in self.store.data.get("members", [])}
        kim_joined = by_name.get(KIM).get("joined")
        members_txt = self.path("leave_update.txt")
        lines = (
            f"{KIM},{kim_joined},2026-11-25",
            f"{LEE},2026-08-01,2026-11-20",
        )
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        added, left_applied, errors = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added, [])
        self.assertEqual(left_applied, [KIM])
        self.assertEqual(len(errors), 1)
        (first_err,) = errors
        err_line, err_msg = first_err
        self.assertEqual(err_line, 2)
        self.assertIn("가입일이 기존 명부와 다릅니다", err_msg)

        added2, left_applied2, errors2 = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added2, [])
        self.assertEqual(left_applied2, [])
        self.assertEqual(len(errors2), 2)
        err2_first, _ = errors2
        err2_line, err2_msg = err2_first
        self.assertEqual(err2_line, 1)
        self.assertIn("이미 탈퇴했습니다", err2_msg)

    def test_load_members_file_leave_rejected_by_later_expense_recorded_in_errors(self):
        by_name = {m.get("name"): m for m in self.store.data.get("members", [])}
        lee_joined = by_name.get(LEE).get("joined")
        self.store.data.update({
            "expenses": [
                {
                    "id": 1,
                    "date": "2026-11-25",
                    "payer": LEE,
                    "amount": 10000,
                    "category": "식비",
                    "members": list(NAMES),
                }
            ]
        })
        members_txt = self.path("leave_conflict.txt")
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write(f"이수,2026-11-01\n{LEE},{lee_joined},2026-11-20\n")

        added, left_applied, errors = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added, ["이수"])
        self.assertEqual(left_applied, [])
        self.assertEqual(len(errors), 1)
        (only_err,) = errors
        err_line, err_msg = only_err
        self.assertEqual(err_line, 2)
        self.assertIn("지출이 있습니다", err_msg)

    def test_load_members_file_cp949_encoding(self):
        cp949_txt = self.path("members_cp949.txt")
        with open(cp949_txt, "w", encoding="cp949") as f:
            f.write("강서준,2026-11-03\n")
        added, left_applied, errors = expenses.load_members_file(self.store, cp949_txt)
        self.assertEqual((added, left_applied, errors), (["강서준"], [], []))

    def test_load_members_file_atomic_validation_preserves_store_on_error(self):
        before = copy.deepcopy(self.store.data)

        bad_name_txt = self.path("bad_name.txt")
        with open(bad_name_txt, "w", encoding="utf-8") as f:
            f.write("이수,2026-11-01\n가=나,2026-11-01\n")
        with self.assertRaises(ValueError) as cm_name:
            expenses.load_members_file(self.store, bad_name_txt)
        self.assertIn("2번째 줄", str(cm_name.exception))
        self.assertEqual(self.store.data, before)

        bad_dates = self.path("bad_dates.txt")
        with open(bad_dates, "w", encoding="utf-8") as f:
            f.write("한도윤,2026-11-01\n송민재,2026-11-10,2026-11-05\n")
        with self.assertRaises(ValueError) as cm_date:
            expenses.load_members_file(self.store, bad_dates)
        self.assertIn("2번째 줄", str(cm_date.exception))
        self.assertEqual(self.store.data, before)

        dup_txt = self.path("dup_members.txt")
        with open(dup_txt, "w", encoding="utf-8") as f:
            f.write("송민재,2026-11-01\n송민재,2026-11-02\n")
        with self.assertRaises(ValueError):
            expenses.load_members_file(self.store, dup_txt)
        self.assertEqual(self.store.data, before)

    def test_cli_member_load_uses_config_members_file_and_skips_save_on_repeat(self):
        self.store.data.update({"members": []})
        self.store.save()

        members_txt = self.path("roster.txt")
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write("이서연,2026-11-01\n김민수,2026-11-01\n박지훈,2026-11-01,2026-11-15\n")

        cfg_path = self.path("config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path, "members_file": members_txt}, f)

        lines = []
        code = cli.main(["--config", cfg_path, "member", "load"], out=lines.append)
        self.assertEqual(code, 0)
        (msg,) = lines
        self.assertIn("추가 3명, 탈퇴 반영 0명, 오류 0건", msg)
        self.assertEqual(len(self.store.load().data.get("members", [])), 3)

        with open(self.store.path, "rb") as f:
            saved_bytes = f.read()
        lines.clear()
        code2 = cli.main(["--config", cfg_path, "member", "load"], out=lines.append)
        self.assertEqual(code2, 0)
        (msg2, err_detail) = lines
        self.assertIn("추가 0명, 탈퇴 반영 0명, 오류 1건", msg2)
        self.assertIn("이미 탈퇴했습니다", err_detail)

        with open(self.store.path, "rb") as f:
            self.assertEqual(f.read(), saved_bytes)

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            err_code = cli.main(
                ["--config", cfg_path, "member", "load", self.path("missing_members.txt")],
            )
        self.assertEqual(err_code, 1)
        err_lines = err_buf.getvalue().strip().splitlines()
        self.assertEqual(len(err_lines), 1)
        (only_err_line,) = err_lines
        self.assertTrue(only_err_line.startswith("오류:"))


if __name__ == "__main__":
    unittest.main()
