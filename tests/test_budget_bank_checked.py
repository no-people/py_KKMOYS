"""실제 은행 CSV의 열 오류·업무 오류·중복을 함께 처리한다."""
import copy
import json
import logging
from pathlib import Path
from unittest.mock import patch

from helpers import NAMES, StoreCase
from moim import cli
from moim.common.store import Store
from moim.features import budget

KIM, LEE, PARK = NAMES


class BankCheckedCsvTest(StoreCase):
    def mixed_file(self, encoding):
        path = Path(self.path("mixed.csv"))
        path.write_text(
            "거래일자,거래시각,적요,출금액,입금액,잔액\n"
            f"2026.11.01,09:10,{LEE},,20000,20000\n"
            "2026.11.02,10:00,열부족,1000,\n"
            f"2026.11.02,25:00,{LEE},,1000,21000\n"
            "\n"
            '2026.11.03,19:42,"회의 후\n저녁",48000,,-28000\n'
            "2026.11.04,10:00,열초과,1000,,-29000,추가\n"
            f"2026.11.01,09:10,{LEE},,20000,20000\n",
            encoding=encoding, newline="",
        )
        return str(path)

    def test_real_encodings_skip_bad_rows_and_preserve_duplicate_rules(self):
        original = copy.deepcopy(self.store.data)
        for encoding in ("utf-8-sig", "cp949"):
            with self.subTest(encoding=encoding):
                self.store.data = copy.deepcopy(original)
                path = self.mixed_file(encoding)
                result = budget.import_bank(self.store, path, KIM)
                self.assertEqual((result["expenses"], result["payments"], result["duplicates"]), ([1], 1, [9]))
                self.assertEqual([line for line, _ in result["errors"]], [3, 4, 8])
                expense = self.store.data["expenses"][0]
                self.assertEqual((expense["amount"], expense["members"], expense["memo"]),
                                 (48000, NAMES, "회의 후\n저녁"))
                self.assertEqual(budget.treasury_balance(self.store), -28000)
                before = copy.deepcopy(self.store.data)
                again = budget.import_bank(self.store, path, KIM)
                self.assertEqual((again["expenses"], again["payments"], again["duplicates"]), ([], 0, [2, 6, 9]))
                self.assertEqual([line for line, _ in again["errors"]], [3, 4, 8])
                self.assertEqual(self.store.data, before)

    def test_file_errors_reject_before_any_store_changes(self):
        before = copy.deepcopy(self.store.data)
        for name, data in (("missing-column", b"a,b\n1,2\n"), ("empty", b""),
                           ("duplicate-header", b"a,a\n1,2\n"), ("encoding", b"\xff\xff\xff")):
            with self.subTest(name=name):
                path = Path(self.path(name + ".csv"))
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    budget.import_bank(self.store, str(path), KIM)
                self.assertEqual(self.store.data, before)
        with self.assertRaises(FileNotFoundError):
            budget.import_bank(self.store, self.path("missing.csv"), KIM)
        self.assertEqual(self.store.data, before)

    def test_cli_mixed_rows_save_once_and_reimport_preserves_file(self):
        self.store.save()
        cfg = Path(self.path("config.json"))
        cfg.write_text(json.dumps({"data": self.store.path, "treasurer": KIM}), encoding="utf-8")
        args = ["--config", str(cfg), "budget", "import-bank", self.mixed_file("cp949")]
        original_save = Store.save
        try:
            with patch.object(Store, "save", autospec=True, side_effect=original_save) as save:
                lines = []
                self.assertEqual(cli.main(args, out=lines.append), 0)
                self.assertEqual(lines[0], "은행 가져오기: 지출 1건, 회비 입금 1건")
                self.assertEqual([line.split("행:")[0] for line in lines if line.startswith("오류 ")],
                                 ["오류 3", "오류 4", "오류 8"])
                self.assertEqual(save.call_count, 1)
                before = Path(self.store.path).read_bytes()
                self.assertEqual(cli.main(args, out=lambda _: None), 0)
                self.assertEqual(save.call_count, 1)
                self.assertEqual(Path(self.store.path).read_bytes(), before)
        finally:
            logging.shutdown()
