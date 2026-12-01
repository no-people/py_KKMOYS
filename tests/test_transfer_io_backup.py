import contextlib
import copy
import io
import json
import os
import unittest
from helpers import NAMES, StoreCase
from moim import cli
from moim.features import transfer_io

KIM, LEE, PARK = NAMES


class TestTransferIoBackupRestore(StoreCase):
    def test_backup_all_and_restore_all_roundtrip(self):
        self.store.data["expenses"] = [
            {
                "id": 1,
                "date": "2026-11-01",
                "payer": KIM,
                "amount": 15000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "점심",
            },
            {
                "id": 2,
                "date": "2026-11-02",
                "payer": LEE,
                "amount": 5000,
                "category": "교통",
                "members": list(NAMES),
                "deleted": True,
                "memo": "삭제된 항목",
            },
        ]
        self.store.data["payments"] = list(({"id": 1, "member": KIM, "amount": 20000, "date": "2026-11-01"},))
        self.store.data["next_id"] = 3
        self.store.save()

        bak_path = os.path.join(self.path("sub"), "full_backup.json")
        m_cnt, e_cnt = transfer_io.backup_all(self.store, bak_path)
        self.assertEqual((m_cnt, e_cnt), (3, 1))
        self.assertTrue(os.path.exists(bak_path))

        self.store.data["members"] = list()
        self.store.data["expenses"] = list()
        self.store.data["payments"] = list()

        rm_cnt, re_cnt = transfer_io.restore_all(self.store, bak_path)
        self.assertEqual((rm_cnt, re_cnt), (3, 1))
        self.assertEqual(len(self.store.data["members"]), 3)
        self.assertEqual(len(self.store.data["expenses"]), 2)
        self.assertEqual(len(self.store.data["payments"]), 1)
        self.assertEqual(self.store.data["next_id"], 3)

    def test_restore_all_rejects_invalid_structures_without_mutating(self):
        self.store.data["expenses"] = [
            {"id": 1, "date": "2026-11-01", "payer": KIM, "amount": 10000, "category": "식비", "members": list(NAMES)}
        ]
        self.store.data["next_id"] = 2
        self.store.save()
        before_data = copy.deepcopy(self.store.data)
        with open(self.store.path, "rb") as f:
            before_bytes = f.read()

        with self.assertRaises(FileNotFoundError):
            transfer_io.restore_all(self.store, self.path("no_such_backup.json"))

        bad_json = self.path("broken.json")
        with open(bad_json, "w", encoding="utf-8") as f:
            f.write("{invalid")
        with self.assertRaises(ValueError):
            transfer_io.restore_all(self.store, bad_json)

        invalid_payloads = (
            {"only": "wrong"},
            {"members": list(("김민수",)), "expenses": list(), "next_id": 1},
            {"members": list(({"name": KIM},)), "expenses": list((1, 2)), "next_id": 3},
            {"members": list(({"name": KIM},)), "expenses": list(({"id": 7},)), "next_id": 7},
            {"members": list(({"name": KIM},)), "expenses": list(({"id": 7},))},
            {"members": list(({"name": KIM},)), "expenses": list(), "next_id": 1, "history": "not_a_list"},
            {"members": list(({"name": KIM},)), "expenses": list(), "next_id": 1, "locks": {"bad": 1}},
        )
        for idx, payload in enumerate(invalid_payloads):
            with self.subTest(idx=idx):
                bad_file = self.path(f"invalid_{idx}.json")
                with open(bad_file, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                with self.assertRaises(ValueError):
                    transfer_io.restore_all(self.store, bad_file)
                self.assertEqual(self.store.data, before_data)
                with open(self.store.path, "rb") as f:
                    self.assertEqual(f.read(), before_bytes)

    def test_cli_backup_default_dir_restore_and_error_handling(self):
        self.store.data["expenses"] = [
            {"id": 1, "date": "2026-11-05", "payer": PARK, "amount": 25000, "category": "식비", "members": list(NAMES)}
        ]
        self.store.data["next_id"] = 2
        self.store.save()

        bak_dir = self.path("my_backups")
        cfg_path = self.path("config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path, "backup_dir": bak_dir}, f)

        # CLI 오류 경로 검증 (없는 파일 및 형식 오류 -> 종료 코드 1, 한 줄 오류, 원본 유지)
        bad_bak = self.path("bad_cli.json")
        with open(bad_bak, "w", encoding="utf-8") as f:
            json.dump({"members": list(), "expenses": list(), "next_id": 0}, f)

        for target in (self.path("missing_cli.json"), bad_bak):
            with self.subTest(target=target):
                err_buf = io.StringIO()
                with contextlib.redirect_stderr(err_buf):
                    code = cli.main(["--config", cfg_path, "io", "restore", target])
                self.assertEqual(code, 1)
                err_lines = err_buf.getvalue().strip().splitlines()
                self.assertEqual(len(err_lines), 1)
                (only_line,) = err_lines
                self.assertTrue(only_line.startswith("오류:"))
                self.assertEqual(len(self.store.load().data["expenses"]), 1)

        lines = []
        code = cli.main(["--config", cfg_path, "io", "backup"], out=lines.append)
        self.assertEqual(code, 0)
        (bak_line,) = lines
        self.assertIn("전체 백업 완료", bak_line)
        created = [os.path.join(bak_dir, name) for name in os.listdir(bak_dir) if name.startswith("full-backup-")]
        self.assertEqual(len(created), 1)
        (bak_file,) = created

        self.store.data["expenses"] = list()
        self.store.save()

        lines.clear()
        code = cli.main(["--config", cfg_path, "io", "restore", bak_file], out=lines.append)
        self.assertEqual(code, 0)
        (res_line,) = lines
        self.assertIn("전체 복원 완료", res_line)
        self.assertEqual(len(self.store.load().data["expenses"]), 1)


if __name__ == "__main__":
    unittest.main()
