import json
import unittest
from helpers import NAMES, StoreCase
from moim import cli

KIM, _, _ = NAMES


class TestTransferIoImportCli(StoreCase):
    def test_cli_import_csv_preview_and_apply(self):
        self.store.save()
        cfg_path = self.path("config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)

        csv_path = self.path("cli_import.csv")
        csv_lines = (
            "날짜,사람,돈",
            f"2026-11-12,{KIM},18000",
        )
        with open(csv_path, "w", encoding="utf-8-sig") as f:
            f.write("\n".join(csv_lines) + "\n")

        out_lines = []
        code = cli.main(
            [
                "--config",
                cfg_path,
                "io",
                "import-csv",
                csv_path,
                "--map",
                "날짜=date,사람=payer,돈=amount",
                "--preview",
            ],
            out=out_lines.append,
        )
        self.assertEqual(code, 0)
        (preview_msg,) = out_lines
        self.assertIn("(미리 보기)", preview_msg)
        self.assertEqual(self.store.load().data["expenses"], list())

        out_lines.clear()
        code = cli.main(
            [
                "--config",
                cfg_path,
                "io",
                "import-csv",
                csv_path,
                "--map",
                "날짜=date,사람=payer,돈=amount",
            ],
            out=out_lines.append,
        )
        self.assertEqual(code, 0)
        (apply_msg,) = out_lines
        self.assertIn("추가 1건", apply_msg)
        self.assertEqual(len(self.store.load().data["expenses"]), 1)


if __name__ == "__main__":
    unittest.main()
