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
        members_txt = self.path("members.txt")
        lines = (
            "# 모임 회원 명부",
            "",
            f"{KIM},2026-11-01",
            "최유진,2026-11-05,",
            "정하늘,2026-11-02,2026-11-20",
        )
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        added, left_applied, errors = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added, ["최유진", "정하늘"])
        self.assertEqual(left_applied, [])
        self.assertEqual(errors, [])

        by_name = {m["name"]: m for m in self.store.data["members"]}
        self.assertEqual(by_name["최유진"]["joined"], "2026-11-05")
        self.assertIsNone(by_name["최유진"]["left"])
        self.assertEqual(by_name["정하늘"]["joined"], "2026-11-02")
        self.assertEqual(by_name["정하늘"]["left"], "2026-11-20")

    def test_load_members_file_applies_leave_and_reports_already_left(self):
        members_txt = self.path("leave_update.txt")
        lines = (
            f"{KIM},2026-11-01,2026-11-25",
            f"{LEE},2026-10-01,2026-11-20",
        )
        with open(members_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        added, left_applied, errors = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added, [])
        self.assertEqual(left_applied, [KIM])
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][0], 2)

        # 이미 탈퇴 처리된 KIM 을 다시 탈퇴 반영 시도하면 errors 로 보고
        added2, left_applied2, errors2 = expenses.load_members_file(self.store, members_txt)
        self.assertEqual(added2, [])
        self.assertEqual(left_applied2, [])
        self.assertEqual([lineno for lineno, _ in errors2], [1, 2])

    def test_load_members_file_cp949_encoding(self):
        cp949_txt = self.path("members_cp949.txt")
        with open(cp949_txt, "w", encoding="cp949") as f:
            f.write("강서준,2026-11-03\n")
        added, left_applied, errors = expenses.load_members_file(self.store, cp949_txt)
        self.assertEqual((added, left_applied, errors), (["강서준"], [], []))

    def test_load_members_file_atomic_validation_preserves_store_on_error(self):
        before = copy.deepcopy(self.store.data)

        # 이름 규칙 위반(= 포함) 시 앞 줄도 추가되지 않고 명부 그대로 유지
        bad_name_txt = self.path("bad_name.txt")
        with open(bad_name_txt, "w", encoding="utf-8") as f:
            f.write("이수,2026-11-01\n가=나,2026-11-01\n")
        with self.assertRaises(ValueError) as cm_name:
            expenses.load_members_file(self.store, bad_name_txt)
        self.assertIn("2번째 줄", str(cm_name.exception))
        self.assertEqual(self.store.data, before)

        # 탈퇴일 역전 시 앞 줄도 추가되지 않고 명부 그대로 유지
        bad_dates = self.path("bad_dates.txt")
        with open(bad_dates, "w", encoding="utf-8") as f:
            f.write("한도윤,2026-11-01\n송민재,2026-11-10,2026-11-05\n")
        with self.assertRaises(ValueError) as cm_date:
            expenses.load_members_file(self.store, bad_dates)
        self.assertIn("2번째 줄", str(cm_date.exception))
        self.assertEqual(self.store.data, before)

        # 파일 내 중복 이름 거부
        dup_txt = self.path("dup_members.txt")
        with open(dup_txt, "w", encoding="utf-8") as f:
            f.write("송민재,2026-11-01\n송민재,2026-11-02\n")
        with self.assertRaises(ValueError):
            expenses.load_members_file(self.store, dup_txt)
        self.assertEqual(self.store.data, before)

    def test_cli_member_load_uses_config_members_file_and_handles_missing(self):
        self.store.data["members"] = []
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
        self.assertEqual(len(self.store.load().data["members"]), 3)

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            err_code = cli.main(
                ["--config", cfg_path, "member", "load", self.path("missing_members.txt")],
            )
        self.assertEqual(err_code, 1)
        err_lines = err_buf.getvalue().strip().splitlines()
        self.assertEqual(len(err_lines), 1)
        self.assertTrue(err_lines[0].startswith("오류:"))


if __name__ == "__main__":
    unittest.main()
