import contextlib
import copy
import io
import json
import unittest
from helpers import NAMES, StoreCase
from moim import cli
from moim.features import transfer_io

KIM, LEE, PARK = NAMES


class TestTransferIoMerge(StoreCase):
    def test_merge_combines_members_and_reindexes_expenses(self):
        self.store.data["expenses"] = [
            {
                "id": 1,
                "date": "2026-11-01",
                "payer": KIM,
                "amount": 10000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "기존 지출",
            }
        ]
        self.store.data["next_id"] = 2

        other_path = self.path("other_moim.json")
        other_data = {
            "members": [
                {"name": KIM, "joined": "2026-09-01", "left": None},
                {"name": "최유진", "joined": "2026-11-03", "left": None},
            ],
            "expenses": [
                {
                    "id": 1,
                    "date": "2026-11-05",
                    "payer": "최유진",
                    "amount": 25000,
                    "category": "교통",
                    "members": list((KIM, "최유진")),
                    "memo": "합쳐질 지출 1",
                },
                {
                    "id": 2,
                    "date": "2026-11-06",
                    "payer": LEE,
                    "amount": 9000,
                    "category": "식비",
                    "members": list((KIM, LEE)),
                    "deleted": True,
                    "memo": "삭제된 지출 제외",
                },
                {
                    "id": 5,
                    "date": "2026-11-07",
                    "payer": PARK,
                    "amount": 18000,
                    "category": "숙박",
                    "members": list((PARK, "최유진")),
                    "memo": "합쳐질 지출 2",
                },
            ],
            "next_id": 6,
        }
        with open(other_path, "w", encoding="utf-8") as f:
            json.dump(other_data, f, ensure_ascii=False)

        count = transfer_io.merge(self.store, other_path)
        self.assertEqual(count, 2)
        member_names = [m["name"] for m in self.store.data["members"]]
        self.assertEqual(member_names, list((KIM, LEE, PARK, "최유진")))

        ids = [e["id"] for e in self.store.data["expenses"]]
        self.assertEqual(ids, list((1, 2, 3)))
        self.assertEqual(self.store.data["next_id"], 4)

    def test_merge_rejects_invalid_backup_atomically(self):
        before = copy.deepcopy(self.store.data)
        with self.assertRaises(FileNotFoundError):
            transfer_io.merge(self.store, self.path("missing_other.json"))

        bad_path = self.path("bad_other.json")
        with open(bad_path, "w", encoding="utf-8") as f:
            json.dump({"members": list(), "expenses": list(({"id": 1},)), "next_id": 1}, f)
        with self.assertRaises(ValueError):
            transfer_io.merge(self.store, bad_path)
        self.assertEqual(self.store.data, before)

    def test_cli_io_merge_and_error_handling(self):
        self.store.save()
        cfg_path = self.path("config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)

        other_path = self.path("cli_other.json")
        with open(other_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "members": list(({"name": KIM, "joined": "2026-09-01", "left": None},)),
                    "expenses": list((
                        {
                            "id": 10,
                            "date": "2026-11-10",
                            "payer": KIM,
                            "amount": 14000,
                            "category": "식비",
                            "members": list(NAMES),
                            "memo": "합치기 테스트",
                        },
                    )),
                    "next_id": 11,
                },
                f,
                ensure_ascii=False,
            )

        lines = []
        code = cli.main(["--config", cfg_path, "io", "merge", other_path], out=lines.append)
        self.assertEqual(code, 0)
        (msg,) = lines
        self.assertIn("자료 합치기 완료: 지출 1건 추가", msg)
        self.assertEqual(len(self.store.load().data["expenses"]), 1)

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            err_code = cli.main(["--config", cfg_path, "io", "merge", self.path("no_such.json")])
        self.assertEqual(err_code, 1)
        err_lines = err_buf.getvalue().strip().splitlines()
        self.assertEqual(len(err_lines), 1)
        (only_line,) = err_lines
        self.assertTrue(only_line.startswith("오류:"))


if __name__ == "__main__":
    unittest.main()
