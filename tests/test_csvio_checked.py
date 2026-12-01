import unittest
from helpers import StoreCase
from moim.common import csvio


class TestCsvioChecked(StoreCase):
    def test_read_csv_rows_checked_skips_bad_column_count_and_keeps_valid_rows(self):
        csv_path = self.path("bank_mixed.csv")
        lines = (
            "거래일자,적요,출금액,입금액",
            "2026.11.01,이서연,,20000",
            "2026.11.02,열부족행,15000",
            "",
            "2026.11.03,회의 후 저녁,48000,",
            "2026.11.04,열초과행,1000,,여분열",
        )
        with open(csv_path, "w", encoding="cp949", newline="") as f:
            f.write("\n".join(lines) + "\n")

        enc, rows, errors = csvio.read_csv_rows_checked(
            csv_path,
            mapping={"거래일자": "date", "적요": "memo", "출금액": "out", "입금액": "in"},
        )
        self.assertEqual(enc, "cp949")
        self.assertEqual(len(rows), 2)
        first_row, second_row = rows
        self.assertEqual(first_row, (2, {"date": "2026.11.01", "memo": "이서연", "out": "", "in": "20000"}))
        self.assertEqual(second_row, (5, {"date": "2026.11.03", "memo": "회의 후 저녁", "out": "48000", "in": ""}))

        self.assertEqual(len(errors), 2)
        first_err, second_err = errors
        self.assertEqual(first_err[0], 3)
        self.assertIn("3번째 줄 열 개수가 머리글과 다릅니다", first_err[1])
        self.assertEqual(second_err[0], 6)
        self.assertIn("6번째 줄 열 개수가 머리글과 다릅니다", second_err[1])

        # 기존 read_csv_rows 는 열 개수 불일치 시 첫 오류로 ValueError 유지
        with self.assertRaises(ValueError) as cm:
            csvio.read_csv_rows(csv_path)
        self.assertIn("3번째 줄", str(cm.exception))

    def test_read_csv_rows_checked_still_raises_on_file_or_header_errors(self):
        with self.assertRaises(FileNotFoundError):
            csvio.read_csv_rows_checked(self.path("missing.csv"))

        empty_path = self.path("empty.csv")
        with open(empty_path, "w", encoding="utf-8") as f:
            f.write("")
        self.assertEqual(csvio.read_csv_rows_checked(empty_path), ("utf-8-sig", [], []))
        with self.assertRaises(ValueError):
            csvio.read_csv_rows_checked(empty_path, mapping={"출금액": "out"})

        bad_header = self.path("dup_header.csv")
        with open(bad_header, "w", encoding="utf-8") as f:
            f.write("날짜,날짜\n2026-11-01,2026-11-02\n")
        with self.assertRaises(ValueError):
            csvio.read_csv_rows_checked(bad_header)


if __name__ == "__main__":
    unittest.main()
