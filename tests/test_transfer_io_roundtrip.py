import csv
import json
import unittest
from helpers import NAMES, StoreCase
from moim.features import transfer_io

KIM, LEE, PARK = NAMES


class TestTransferIoRoundtrip(StoreCase):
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
                "date": "2026-11-15",
                "payer": LEE,
                "amount": 30000,
                "category": "교통",
                "members": list((KIM, LEE)),
                "weights": {KIM: 2, LEE: 1},
                "memo": "택시",
            },
            {
                "id": 3,
                "date": "2026-12-02",
                "payer": PARK,
                "amount": 18000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "12월 모임",
            },
        ]

    def test_roundtrip_check_csv_and_json_match_and_diff(self):
        csv_path = self.path("rt.csv")
        transfer_io.export_csv(self.store, csv_path)
        self.assertEqual(transfer_io.roundtrip_check(self.store, csv_path), list())

        json_path = self.path("rt.json")
        transfer_io.export_json(
            self.store, json_path, start="2026-11-01", end="2026-11-30", category="교통"
        )
        self.assertEqual(
            transfer_io.roundtrip_check(
                self.store, json_path, start="2026-11-01", end="2026-11-30", category="교통"
            ),
            list(),
        )

        self.store.data["expenses"] = [
            self.store.data["expenses"].pop(0),
            {
                "id": 2,
                "date": "2026-11-15",
                "payer": LEE,
                "amount": 35000,
                "category": "교통",
                "members": list((KIM, LEE)),
                "weights": {KIM: 2, LEE: 1},
                "memo": "택시",
            },
            {
                "id": 3,
                "date": "2026-12-02",
                "payer": PARK,
                "amount": 18000,
                "category": "식비",
                "members": list(NAMES),
                "memo": "12월 모임",
            },
        ]
        self.assertEqual(transfer_io.roundtrip_check(self.store, csv_path), list((2,)))

    def test_roundtrip_check_detects_tampered_and_missing_csv_rows(self):
        csv_path = self.path("tampered.csv")
        transfer_io.export_csv(self.store, csv_path)
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        first_row, second_row, third_row = rows
        third_row["memo"] = "수정된 메모"
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=transfer_io.EXPORT_FIELDS)
            writer.writeheader()
            writer.writerows((first_row, second_row, third_row))

        self.assertEqual(transfer_io.roundtrip_check(self.store, csv_path), list((3,)))

        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=transfer_io.EXPORT_FIELDS)
            writer.writeheader()
            writer.writerows((first_row, third_row))
        self.assertEqual(transfer_io.roundtrip_check(self.store, csv_path), list((2, 3)))

    def test_roundtrip_check_rejects_malformed_files_even_when_store_empty(self):
        self.store.data["expenses"] = list()

        non_dict_json = self.path("non_dict.json")
        with open(non_dict_json, "w", encoding="utf-8") as f:
            json.dump([1], f)
        with self.assertRaises(ValueError):
            transfer_io.roundtrip_check(self.store, non_dict_json)

        missing_fields_json = self.path("bad_row.json")
        with open(missing_fields_json, "w", encoding="utf-8") as f:
            json.dump([{"bad": "row"}], f)
        with self.assertRaises(ValueError):
            transfer_io.roundtrip_check(self.store, missing_fields_json)

        bad_id_json = self.path("bad_id.json")
        with open(bad_id_json, "w", encoding="utf-8") as f:
            json.dump([{"id": "abc", "date": "2026-11-01", "payer": KIM, "amount": 1000}], f)
        with self.assertRaises(ValueError):
            transfer_io.roundtrip_check(self.store, bad_id_json)

        cp949_csv = self.path("cp949.csv")
        with open(cp949_csv, "w", encoding="cp949", newline="") as f:
            f.write("id,date,payer,amount\n1,2026-11-01,김민수,1000\n")
        with self.assertRaises(ValueError):
            transfer_io.roundtrip_check(self.store, cp949_csv)


if __name__ == "__main__":
    unittest.main()
