import contextlib
import io
import json
import unittest
from helpers import NAMES, StoreCase
from moim import cli
from moim.features import transfer_io

KIM, LEE, PARK = NAMES


class TestTransferIoRoundtripCli(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.data["expenses"] = [
            {
                "id": 1,
                "date": "2026-11-01",
                "payer": KIM,
                "amount": 12000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "점심",
            },
            {
                "id": 2,
                "date": "2026-12-02",
                "payer": PARK,
                "amount": 18000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "12월 모임",
            },
        ]

    def test_cli_roundtrip_command_and_errors(self):
        self.store.save()
        cfg_path = self.path("config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)

        csv_path = self.path("cli_rt.csv")
        transfer_io.export_csv(self.store, csv_path, start="2026-11-01", end="2026-11-30")

        lines = []
        code = cli.main(
            ["--config", cfg_path, "io", "roundtrip", csv_path, "--month", "2026-11"],
            out=lines.append,
        )
        self.assertEqual(code, 0)
        (msg,) = lines
        self.assertIn("왕복 검증 일치", msg)

        bad_json = self.path("bad_cli.json")
        with open(bad_json, "w", encoding="utf-8") as f:
            json.dump([1], f)

        for target in (self.path("missing.json"), bad_json):
            with self.subTest(target=target):
                err_buf = io.StringIO()
                with contextlib.redirect_stderr(err_buf):
                    err_code = cli.main(["--config", cfg_path, "io", "roundtrip", target])
                self.assertEqual(err_code, 1)
                err_lines = err_buf.getvalue().strip().splitlines()
                self.assertEqual(len(err_lines), 1)
                (only_line,) = err_lines
                self.assertTrue(only_line.startswith("오류:"))


if __name__ == "__main__":
    unittest.main()
