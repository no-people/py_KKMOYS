"""기능 4 정산 테스트. 공통 함수 queries.is_locked 와 자료 항목 locks 포함."""

import argparse
import contextlib
import datetime as dt
import io
import json
from unittest import mock

from helpers import StoreCase

from moim import cli
from moim.commands import settle as settle_cmd
from moim.common import ledger, money, queries
from moim.common.store import Store
from moim.features import settle


class SplitWeightsTest(StoreCase):
    """money.split 비율 분배. 공통모듈_함수규격.md 1-1, 규약 2."""

    MEMBERS = ["가", "나", "다"]

    def test_spec_example_remainder_to_payer(self):
        # 규격 1-1 예: 101×2//4=50, 25, 25 → 합 100, 남는 1원 → 낸 사람 다
        self.assertEqual(money.split(101, self.MEMBERS, payer="다", weights={"가": 2, "나": 1, "다": 1}),
                         {"가": 50, "나": 25, "다": 26})

    def test_remainder_in_member_order_when_payer_not_member(self):
        # 100×1//6=16, 33, 50 → 합 99, 남는 1원 → 라는 참여자가 아니므로 목록 첫 사람 가
        self.assertEqual(money.split(100, self.MEMBERS, payer="라", weights={"가": 1, "나": 2, "다": 3}),
                         {"가": 17, "나": 33, "다": 50})

    def test_several_remainder_won(self):
        # 10×1//7=1, 10×3//7=4, 10×3//7=4 → 합 9, 남는 1원 → 낸 사람 나
        self.assertEqual(money.split(10, self.MEMBERS, payer="나", weights={"가": 1, "나": 3, "다": 3}),
                         {"가": 1, "나": 5, "다": 4})
        # 5×1//3=1씩 → 합 3, 남는 2원 → 낸 사람 다, 그다음 목록 순서 가
        self.assertEqual(money.split(5, self.MEMBERS, payer="다", weights={"가": 1, "나": 1, "다": 1}),
                         {"가": 2, "나": 1, "다": 2})

    def test_sum_always_amount(self):
        weights = {"가": 3, "나": 5, "다": 7}
        for amount in (0, 1, 2, 14, 15, 16, 9999, 10000, 123457):
            shares = money.split(amount, self.MEMBERS, payer="나", weights=weights)
            self.assertEqual(sum(shares.values()), amount, amount)

    def test_zero_amount(self):
        self.assertEqual(money.split(0, self.MEMBERS, weights={"가": 2, "나": 1, "다": 1}),
                         {"가": 0, "나": 0, "다": 0})

    def test_keys_in_member_order(self):
        shares = money.split(100, ["다", "가", "나"], weights={"가": 1, "나": 1, "다": 2})
        self.assertEqual(list(shares), ["다", "가", "나"])

    def test_equal_weights_same_as_none(self):
        self.assertEqual(money.split(100, self.MEMBERS, payer="나", weights={"가": 1, "나": 1, "다": 1}),
                         money.split(100, self.MEMBERS, payer="나"))

    def test_extra_name_in_weights_ignored(self):
        # 참여자가 아닌 이름의 비율은 쓰지 않는다(참여자와 맞는지는 ledger.validate 가 검사)
        self.assertEqual(money.split(100, ["가", "나"], weights={"가": 1, "나": 1, "다": 5}),
                         {"가": 50, "나": 50})

    def test_missing_member_weight_raises(self):
        with self.assertRaises(ValueError):
            money.split(100, self.MEMBERS, weights={"가": 1, "나": 1})

    def test_empty_weights_raises(self):
        # {} 는 None(균등)이 아니라 "참여자의 비율이 없음"
        with self.assertRaises(ValueError):
            money.split(100, self.MEMBERS, weights={})

    def test_zero_or_negative_weight_raises(self):
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                money.split(100, self.MEMBERS, weights={"가": 1, "나": bad, "다": 1})

    def test_non_dict_weights_raises(self):
        # 손으로 고친 자료의 "weights": [1, 2] 같은 값도 AttributeError 가 아니라 ValueError (ledger.validate 와 같음)
        for bad in ([1, 1, 1], (1, 1, 1), "가:1", 1):
            with self.assertRaises(ValueError):
                money.split(100, self.MEMBERS, weights=bad)

    def test_non_int_weight_raises(self):
        for bad in (1.5, "2", True, None):
            with self.assertRaises(ValueError):
                money.split(100, self.MEMBERS, weights={"가": 1, "나": bad, "다": 1})

    def test_non_int_amount_raises(self):
        # 규격 1-1 amount: int. 소수·bool·문자열은 ValueError (True 가 1원으로 계산되지 않게)
        for bad in (100.0, True, "100", None):
            with self.assertRaises(ValueError):
                money.split(bad, self.MEMBERS)
            with self.assertRaises(ValueError):
                money.split(bad, self.MEMBERS, weights={"가": 1, "나": 1, "다": 1})

    def test_members_not_list_raises(self):
        # 문자열 "가나" 를 글자별 참여자로 나누지 않는다
        with self.assertRaises(ValueError):
            money.split(100, "가나")

    def test_duplicate_members_raises(self):
        with self.assertRaises(ValueError):
            money.split(100, ["가", "가"])

    def test_tuple_members_ok(self):
        self.assertEqual(money.split(100, ("가", "나"), weights={"가": 3, "나": 1}), {"가": 75, "나": 25})

    def test_error_message_shows_type(self):
        # 문자 "2" 와 숫자 2 를 메시지에서 구분한다
        with self.assertRaises(ValueError) as cm:
            money.split(100, self.MEMBERS, weights={"가": 1, "나": "2", "다": 1})
        self.assertIn("'2'", str(cm.exception))


class IsLockedTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.data["locks"].append({"start": "2026-11-01", "end": "2026-11-30"})

    def test_empty_has_locks(self):
        self.assertEqual(Store(self.path("new.json")).load().data["locks"], [])

    def test_no_locks_is_false(self):
        self.store.data["locks"] = []
        self.assertFalse(queries.is_locked(self.store, "2026-11-15"))

    def test_start_and_end_included(self):
        # 규약 6: 확정 기간의 시작일·끝일도 잠긴다
        self.assertTrue(queries.is_locked(self.store, "2026-11-01"))
        self.assertTrue(queries.is_locked(self.store, "2026-11-30"))

    def test_outside_period(self):
        self.assertFalse(queries.is_locked(self.store, "2026-10-31"))
        self.assertFalse(queries.is_locked(self.store, "2026-12-01"))

    def test_any_of_several_locks(self):
        self.store.data["locks"].append({"start": "2027-01-01", "end": "2027-01-31"})
        self.assertTrue(queries.is_locked(self.store, "2027-01-31"))
        self.assertFalse(queries.is_locked(self.store, "2026-12-15"))

    def test_old_file_without_locks(self):
        # locks 가 없는 옛 자료 파일도 읽으면 기본값 [] 로 채워져 False
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 1}, f)
        old = Store(self.path("old.json")).load()
        self.assertFalse(queries.is_locked(old, "2026-11-15"))

    def test_old_file_locks_null(self):
        # "locks": null 인 옛 자료 파일도 TypeError 없이 False (규격 3-10 "locks 가 없으면 False")
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 1, "locks": None}, f)
        old = Store(self.path("old.json")).load()
        self.assertFalse(queries.is_locked(old, "2026-11-15"))

    def test_locks_not_list_raises(self):
        # 깨진 locks 를 확정 기간 없음으로 넘기지 않는다
        for bad in ({}, "abc", 0, False):
            self.store.data["locks"] = bad
            with self.assertRaisesRegex(ValueError, "locks 형식"):
                queries.is_locked(self.store, "2026-11-15")

    def test_broken_lock_item_raises(self):
        # 항목 하나가 깨져도 KeyError·TypeError 가 아니라 몇 번째인지 담은 ValueError
        for bad in ({"start": "2026-12-01"}, {"end": "2026-12-31"}, None, "2026-12-01", [],
                    {"start": "2026-12-01", "end": None}, {"start": "2026-12-01", "end": "2026-12-32"}):
            self.store.data["locks"] = [{"start": "2026-10-01", "end": "2026-10-31"}, bad]
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "2번째 확정 기간"):
                queries.is_locked(self.store, "2026-12-15")

    def test_broken_item_found_even_if_earlier_lock_matches(self):
        # 앞 기간에 드는 날짜여도 뒤의 깨진 항목을 넘기지 않는다(날짜에 따라 결과가 달라지지 않게)
        self.store.data["locks"] = [{"start": "2026-11-01", "end": "2026-11-30"}, {"start": "2026-12-01"}]
        with self.assertRaisesRegex(ValueError, "2번째 확정 기간"):
            queries.is_locked(self.store, "2026-11-15")

    def test_reversed_lock_raises(self):
        self.store.data["locks"] = [{"start": "2026-11-30", "end": "2026-11-01"}]
        with self.assertRaisesRegex(ValueError, "1번째 확정 기간.*시작일이 끝일보다 늦음"):
            queries.is_locked(self.store, "2026-11-15")

    def test_single_day_lock(self):
        # 시작일과 끝일이 같은 하루짜리 확정 기간
        self.store.data["locks"] = [{"start": "2026-11-15", "end": "2026-11-15"}]
        self.assertTrue(queries.is_locked(self.store, "2026-11-15"))
        self.assertFalse(queries.is_locked(self.store, "2026-11-16"))

    def test_insert_with_broken_lock_raises_value_error(self):
        # 호출부(ledger.insert, 기능 1·5·6 이 씀)에도 KeyError 대신 ValueError 로 올라가고 자료는 그대로
        self.store.data["locks"] = [{"start": "2026-11-01"}]
        with self.assertRaisesRegex(ValueError, "1번째 확정 기간"):
            ledger.insert(self.store, "2026-12-05", "김민수", 1000, ["김민수", "이서연"])
        self.assertEqual((self.store.data["expenses"], self.store.data["next_id"]), ([], 1))
        self.assertEqual(self.store.data["history"], [])

    def test_bad_date_raises(self):
        with self.assertRaises(ValueError):
            queries.is_locked(self.store, "2026-11-31")

    def test_bad_date_raises_without_locks(self):
        # 확정 기간이 비어 있어도 없는 날짜·형식이 틀린 날짜는 False 가 아니라 ValueError
        self.store.data["locks"] = []
        for bad in ("2026-11-31", "2026-02-29", "2026/11/15", "", None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    queries.is_locked(self.store, bad)

    def test_bad_date_raises_with_locks_null(self):
        self.store.data["locks"] = None
        with self.assertRaises(ValueError):
            queries.is_locked(self.store, "2026-11-31")

    def test_leap_day_valid_without_locks(self):
        # 윤년 2028-02-29 는 있는 날짜이므로 확정 기간이 없으면 오류 없이 False
        self.store.data["locks"] = []
        self.assertFalse(queries.is_locked(self.store, "2028-02-29"))

    def test_date_object_accepted(self):
        self.assertTrue(queries.is_locked(self.store, dt.date(2026, 11, 30)))
        self.assertFalse(queries.is_locked(self.store, dt.date(2026, 12, 1)))


class WeightsFormatTest(StoreCase):
    """지출 한 건의 weights 항목: {참여자 전원의 이름: 1 이상 정수 비율} 또는 None(균등). 공통모듈_함수규격.md "지출 한 건의 형식"."""

    def _expense(self, eid, weights="없음"):
        e = {"id": eid, "date": "2026-11-12", "payer": "김민수", "amount": 101,
             "members": ["김민수", "이서연", "박지훈"], "category": None, "memo": ""}
        if weights != "없음":
            e["weights"] = weights
        return e

    def test_weights_saved_and_loaded_as_int_dict(self):
        self.store.data["expenses"].append(self._expense(1, {"김민수": 2, "이서연": 1, "박지훈": 1}))
        self.store.save()
        e = Store(self.store.path).load().get_expense(1)
        self.assertEqual(e["weights"], {"김민수": 2, "이서연": 1, "박지훈": 1})
        self.assertTrue(all(type(w) is int for w in e["weights"].values()))

    def test_none_weights_kept_as_none(self):
        self.store.data["expenses"].append(self._expense(1, None))
        self.store.save()
        self.assertIsNone(Store(self.store.path).load().get_expense(1)["weights"])

    def test_old_expense_without_weights_reads_as_none(self):
        # weights 가 생기기 전의 옛 자료 파일: 읽는 쪽은 e.get("weights") 로 None(균등)을 얻는다
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [self._expense(1)], "next_id": 2}, f)
        e = Store(self.path("old.json")).load().get_expense(1)
        self.assertNotIn("weights", e)
        self.assertIsNone(e.get("weights"))


class RecurringFormatTest(StoreCase):
    """자료 항목 recurring. 공통모듈_함수규격.md "EMPTY 에 새로 추가할 최상위 항목" 표의 recurring 행."""

    R = {"id": 1, "day": 31, "payer": "김민수", "amount": 300000, "members": ["김민수", "이서연", "박지훈"],
         "memo": "정기 대관료", "category": None, "start": "2026-11", "made": ["2026-11"]}

    def test_empty_has_recurring(self):
        self.assertEqual(Store(self.path("new.json")).load().data["recurring"], [])

    def test_saved_and_loaded(self):
        self.store.data["recurring"].append(dict(self.R))
        self.store.save()
        loaded = Store(self.store.path).load().data["recurring"]
        self.assertEqual(loaded, [self.R])
        self.assertIs(type(loaded[0]["day"]), int)
        self.assertIs(type(loaded[0]["amount"]), int)
        self.assertEqual(loaded[0]["made"], ["2026-11"])
        self.assertEqual(loaded[0]["start"], "2026-11")
        self.assertIsNone(loaded[0]["category"])   # add_recurring 은 분류를 받지 않으므로 None(미분류)

    def test_old_file_without_recurring(self):
        # recurring 이 생기기 전의 옛 자료 파일도 읽으면 기본값 [] 로 채워진다
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 1}, f)
        self.assertEqual(Store(self.path("old.json")).load().data["recurring"], [])

    def test_existing_recurring_kept_on_load(self):
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 2, "recurring": [self.R]}, f)
        self.assertEqual(Store(self.path("old.json")).load().data["recurring"], [self.R])


class ExpenseSharesTest(StoreCase):
    """queries.expense_shares. 공통모듈_함수규격.md 3-8, 규약 2."""

    def _e(self, **kw):
        e = {"id": 1, "date": "2026-11-12", "payer": "이서연", "amount": 100,
             "members": ["김민수", "이서연", "박지훈"], "weights": None, "category": None,
             "memo": "", "deleted": False, "recurring_id": None}
        e.update(kw)
        return e

    def test_spec_example(self):
        # 규격 3-8 예: 100원, 낸 사람 이서연 → 남는 1원은 이서연
        self.assertEqual(queries.expense_shares(self._e()), {"김민수": 33, "이서연": 34, "박지훈": 33})

    def test_broken_expense_value_error(self):
        # 규격 3-8 오류: 사전이 아니거나 amount·members·payer 가 없으면 KeyError·TypeError 가 아니라 ValueError
        for e, msg in [("x", "^지출 형식이 잘못되었습니다: 'x'$"), (None, "^지출 형식이 잘못되었습니다: None$"),
                       ({"amount": 1, "members": ["가"]}, "^지출에 payer 항목이 없습니다$"),
                       ({"payer": "가"}, "^지출에 amount·members 항목이 없습니다$")]:
            with self.subTest(e=e), self.assertRaisesRegex(ValueError, msg):
                queries.expense_shares(e)
        self.assertEqual(queries.expense_shares({"amount": 2, "members": ["가", "나"], "payer": "가"}), {"가": 1, "나": 1})

    def test_weights_used(self):
        e = self._e(amount=101, payer="박지훈", weights={"김민수": 2, "이서연": 1, "박지훈": 1})
        self.assertEqual(queries.expense_shares(e), {"김민수": 50, "이서연": 25, "박지훈": 26})

    def test_same_as_money_split(self):
        # 따로 나누지 않고 money.split 결과와 같다
        e = self._e(amount=10000, payer="라", weights={"김민수": 3, "이서연": 5, "박지훈": 7})
        self.assertEqual(queries.expense_shares(e),
                         money.split(10000, e["members"], "라", e["weights"]))

    def test_old_expense_without_weights_key(self):
        # weights 키가 없는 옛 지출은 균등
        e = self._e()
        del e["weights"]
        self.assertEqual(queries.expense_shares(e), {"김민수": 33, "이서연": 34, "박지훈": 33})

    def test_payer_not_member(self):
        e = self._e(amount=101, payer="외부인")
        self.assertEqual(queries.expense_shares(e), {"김민수": 34, "이서연": 34, "박지훈": 33})

    def test_sum_equals_amount(self):
        e = self._e(amount=36001, weights={"김민수": 1, "이서연": 2, "박지훈": 4})
        self.assertEqual(sum(queries.expense_shares(e).values()), 36001)

    def test_does_not_change_expense(self):
        e = self._e(weights={"김민수": 2, "이서연": 1, "박지훈": 1})
        before = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
                  for k, v in e.items()}
        queries.expense_shares(e)
        self.assertEqual(e, before)

    def test_bad_weights_raise(self):
        with self.assertRaises(ValueError):
            queries.expense_shares(self._e(weights={"김민수": 1}))

    def test_zero_amount(self):
        self.assertEqual(queries.expense_shares(self._e(amount=0)), {"김민수": 0, "이서연": 0, "박지훈": 0})

    def test_negative_amount_raises(self):
        with self.assertRaises(ValueError):
            queries.expense_shares(self._e(amount=-1))

    def test_amount_read_like_period_total(self):
        # 손으로 고친 자료의 문자열 금액도 period_total·person_paid 와 같은 money.to_won 값으로 나눈다
        self.assertEqual(queries.expense_shares(self._e(amount="6000")), {"김민수": 2000, "이서연": 2000, "박지훈": 2000})
        self.assertEqual(queries.expense_shares(self._e(amount="6,000원")), {"김민수": 2000, "이서연": 2000, "박지훈": 2000})
        # 규약 1 사사오입: "100.5" → 101 원, 남는 2원은 낸 사람(이서연)부터 목록 순서로
        self.assertEqual(queries.expense_shares(self._e(amount="100.5")), {"김민수": 34, "이서연": 34, "박지훈": 33})

    def test_string_zero_amount_same_as_int_zero(self):
        self.assertEqual(queries.expense_shares(self._e(amount="0")), queries.expense_shares(self._e(amount=0)))

    def test_string_negative_amount_rejected(self):
        # 문자열로 바꿔도 음수는 split 이 거부한다(int -1 과 같은 동작)
        for bad in ("-6000", "-0.5"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "음수"):
                queries.expense_shares(self._e(amount=bad))

    def test_bad_amount_raises_value_error(self):
        for bad in ("abc", "Infinity", "-Infinity", "NaN", "sNaN", None, True):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "^금액 형식이 잘못되었습니다"):
                queries.expense_shares(self._e(amount=bad))

    def test_single_member_payer_outside(self):
        # 참여자 1명, 낸 사람은 참여자가 아님 → 그 한 명이 전액
        self.assertEqual(queries.expense_shares(self._e(amount=5, payer="김민수", members=["박지훈"])),
                         {"박지훈": 5})


class MemberSharesTest(StoreCase):
    """queries.member_shares. 공통모듈_함수규격.md 3-9, 규약 2·3·6-1."""

    S, E = "2026-11-10", "2026-11-20"

    def _add(self, date, payer, amount, members=None, weights=None, deleted=False):
        e = {"id": self.store.new_id(), "date": date, "payer": payer, "amount": amount,
             "members": members or ["김민수", "이서연", "박지훈"], "weights": weights,
             "category": None, "memo": "", "deleted": deleted, "recurring_id": None}
        self.store.data["expenses"].append(e)
        return e

    def test_spec_example(self):
        # 규격 3-9 예: 11-12 이서연 6,000 → 2000씩, 11-13 김민수 100 더 → 나머지 1원은 김민수
        self._add("2026-11-12", "이서연", 6000)
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 2000, "이서연": 2000, "박지훈": 2000})
        self._add("2026-11-13", "김민수", 100)
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 2034, "이서연": 2033, "박지훈": 2033})

    def test_string_amount_same_as_person_paid(self):
        # 같은 자료로 낸 돈(person_paid)과 부담(member_shares)의 합이 같다 → 정산 잔액 합 0
        self._add("2026-11-12", "이서연", "6000")
        self._add("2026-11-13", "김민수", "1,000.5")
        shares = queries.member_shares(self.store, self.S, self.E)
        self.assertEqual(sum(shares.values()), sum(queries.person_paid(self.store, self.S, self.E).values()))
        self.assertEqual(sum(shares.values()), 7001)
        self.assertEqual(settle.balance_sum(settle.balances(self.store, self.S, self.E)), 0)

    def test_bad_amount_reported_with_id(self):
        self._add("2026-11-12", "이서연", "Infinity")
        with self.assertRaisesRegex(ValueError, "1번 지출을 나눌 수 없습니다: 금액 형식"):
            queries.member_shares(self.store, self.S, self.E)

    def test_period_start_end_included(self):
        # 규약 3: 시작일·끝일 포함, 밖은 제외
        self._add("2026-11-09", "김민수", 3000)
        self._add("2026-11-10", "김민수", 300)
        self._add("2026-11-20", "김민수", 600)
        self._add("2026-11-21", "김민수", 9000)
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 300, "이서연": 300, "박지훈": 300})

    def test_deleted_excluded(self):
        # 규약 6-1: 삭제 표시한 지출은 정산에서 뺀다
        self._add("2026-11-12", "김민수", 3000)
        self._add("2026-11-13", "김민수", 9000, deleted=True)
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 1000, "이서연": 1000, "박지훈": 1000})

    def test_sum_equals_period_total(self):
        # 합계는 기간 안(삭제 제외) 지출 금액 합(= period_total)과 같다
        self._add("2026-11-12", "김민수", 10001, weights={"김민수": 1, "이서연": 2, "박지훈": 4})
        self._add("2026-11-13", "이서연", 333, members=["이서연", "박지훈"])
        self._add("2026-11-14", "박지훈", 7)
        self._add("2026-11-15", "박지훈", 5000, deleted=True)
        shares = queries.member_shares(self.store, self.S, self.E)
        self.assertEqual(sum(shares.values()), 10001 + 333 + 7)

    def test_weights_and_partial_members(self):
        self._add("2026-11-12", "박지훈", 101, weights={"김민수": 2, "이서연": 1, "박지훈": 1})
        self._add("2026-11-13", "이서연", 1001, members=["이서연", "박지훈"])
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 50, "이서연": 25 + 501, "박지훈": 26 + 500})

    def test_only_people_who_owe(self):
        # 그 기간 지출에 참여하지 않은 사람은 결과에 없다
        self._add("2026-11-12", "김민수", 1000, members=["김민수", "이서연"])
        self.assertEqual(queries.member_shares(self.store, self.S, self.E), {"김민수": 500, "이서연": 500})

    def test_empty_period(self):
        self._add("2026-12-01", "김민수", 3000)
        self.assertEqual(queries.member_shares(self.store, self.S, self.E), {})

    def test_old_expense_without_weights_or_deleted(self):
        # weights·deleted 키가 없는 옛 지출도 균등·삭제 아님으로 본다
        self.store.data["expenses"].append({"id": 1, "date": "2026-11-12", "payer": "김민수",
                                            "amount": 3000, "members": ["김민수", "이서연", "박지훈"],
                                            "category": None, "memo": ""})
        self.assertEqual(queries.member_shares(self.store, self.S, self.E),
                         {"김민수": 1000, "이서연": 1000, "박지훈": 1000})

    def test_broken_expense_error_has_id(self):
        # 나눌 수 없는 지출은 번호가 담긴 ValueError (KeyError 가 그대로 올라가지 않음)
        e = self._add("2026-11-12", "김민수", 1000, weights={"김민수": 1})
        with self.assertRaisesRegex(ValueError, f"{e['id']}번 지출"):
            queries.member_shares(self.store, self.S, self.E)
        self.store.data["expenses"] = [{"id": 7, "date": "2026-11-12", "amount": 1000,
                                        "members": ["김민수"]}]   # payer 없음
        with self.assertRaisesRegex(ValueError, "7번 지출"):
            queries.member_shares(self.store, self.S, self.E)
        self.store.data["expenses"] = [{"id": 8, "date": "2026-11-12", "payer": "김민수", "amount": 1000,
                                        "members": [["김민수"]]}]   # 이름 대신 목록 → TypeError 가 아니라 ValueError
        with self.assertRaisesRegex(ValueError, "8번 지출"):
            queries.member_shares(self.store, self.S, self.E)

    def test_bad_period_raises(self):
        # 지출이 없어도 시작일·끝일이 잘못되면 ValueError
        for start, end in (("2026-11-31", self.E), (self.S, "2026-11-31"), (self.S, "x")):
            with self.subTest(start=start, end=end):
                with self.assertRaises(ValueError):
                    queries.member_shares(self.store, start, end)


class BalancesTest(StoreCase):
    """settle.balances·balance_sum. 공고문 기능 4 기본 필수, 규약 2·3·6-1, 잔액 = 낸 돈 - 부담 + 보낸 송금 - 받은 송금."""

    S, E = "2026-11-10", "2026-11-20"
    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def _add(self, date, payer, amount, members=None, weights=None, deleted=False):
        e = {"id": self.store.new_id(), "date": date, "payer": payer, "amount": amount,
             "members": members or [self.KIM, self.LEE, self.PARK], "weights": weights,
             "category": None, "memo": "", "deleted": deleted, "recurring_id": None}
        self.store.data["expenses"].append(e)
        return e

    def _send(self, date, frm, to, amount):
        self.store.data["transfers"].append({"date": date, "from": frm, "to": to, "amount": amount})

    def rows(self):
        return settle.balances(self.store, self.S, self.E)

    def test_broken_expense_one_line_error(self):
        # 금액이 Infinity·낸 사람 키 없음이어도 트레이스백 대신 member_shares 의 "N번 지출을 나눌 수 없습니다"
        e = self._add("2026-11-12", self.KIM, 3000)
        for key, value, msg in [("amount", "Infinity", "^1번 지출을 나눌 수 없습니다: 금액 형식이 잘못되었습니다: Infinity$"),
                                ("payer", None, "^1번 지출을 나눌 수 없습니다: ")]:
            old = e[key]
            if value is None:
                del e[key]
            else:
                e[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, msg):
                self.rows()
            e[key] = old
        e["amount"] = "Infinity"
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["--config", config, "settle", "balance", "--month", "2026-11"], out=[].append)
        self.assertEqual((code, err.getvalue()),
                         (1, "오류: 1번 지출을 나눌 수 없습니다: 금액 형식이 잘못되었습니다: Infinity\n"))

    def test_basic_balance(self):
        # 기본 테스트 F4 test_balance 와 같은 값: 9,000 을 3명이 → 김민수 낸 돈 9000, 부담 3000, 잔액 6000
        self._add("2026-11-12", self.KIM, 9000)
        r = self.rows()[self.KIM]
        self.assertEqual((r["paid"], r["owed"], r["sent"], r["received"], r["balance"]), (9000, 3000, 0, 0, 6000))
        self.assertEqual(self.rows()[self.LEE]["balance"], -3000)

    def test_even_split(self):
        self._add("2026-11-12", self.LEE, 6000)
        self.assertEqual({n: r["owed"] for n, r in self.rows().items()}, {self.KIM: 2000, self.LEE: 2000, self.PARK: 2000})

    def test_remainder_to_payer(self):
        # 규약 2: 10,000 / 3 = 3333 남는 1원은 낸 사람(박지훈)
        self._add("2026-11-12", self.PARK, 10000)
        rows = self.rows()
        self.assertEqual({n: r["owed"] for n, r in rows.items()}, {self.KIM: 3333, self.LEE: 3333, self.PARK: 3334})
        self.assertEqual(settle.balance_sum(rows), 0)

    def test_weights(self):
        # 가중치 2:1:1, 101원 → 50·25·26(남는 1원은 낸 사람 박지훈)
        self._add("2026-11-12", self.PARK, 101, weights={self.KIM: 2, self.LEE: 1, self.PARK: 1})
        self.assertEqual({n: r["owed"] for n, r in self.rows().items()}, {self.KIM: 50, self.LEE: 25, self.PARK: 26})

    def test_period_ends_included(self):
        # 규약 3: 시작일·끝일 포함, 밖은 빠짐
        self._add("2026-11-09", self.KIM, 3000)
        self._add("2026-11-10", self.KIM, 3000)
        self._add("2026-11-20", self.KIM, 6000)
        self._add("2026-11-21", self.KIM, 3000)
        self.assertEqual(self.rows()[self.KIM]["paid"], 9000)

    def test_deleted_excluded(self):
        # 규약 6-1: 삭제 표시된 지출은 정산에서 빠진다
        self._add("2026-11-12", self.KIM, 9000)
        self._add("2026-11-13", self.LEE, 3000, deleted=True)
        rows = self.rows()
        self.assertEqual((rows[self.LEE]["paid"], rows[self.LEE]["owed"]), (0, 3000))

    def test_payer_not_member(self):
        # 낸 사람이 참여자가 아니면 부담 0, 낸 돈 전액이 받을 돈
        self._add("2026-11-12", self.KIM, 6000, members=[self.LEE, self.PARK])
        rows = self.rows()
        self.assertEqual((rows[self.KIM]["owed"], rows[self.KIM]["balance"]), (0, 6000))
        self.assertEqual(settle.balance_sum(rows), 0)

    def test_transfers(self):
        # 이서연이 김민수에게 3,000 보냄 → 이서연 잔액 0, 김민수 6000 - 3000 = 3000
        self._add("2026-11-12", self.KIM, 9000)
        self._send("2026-11-15", self.LEE, self.KIM, 3000)
        rows = self.rows()
        self.assertEqual((rows[self.LEE]["sent"], rows[self.LEE]["balance"]), (3000, 0))
        self.assertEqual((rows[self.KIM]["received"], rows[self.KIM]["balance"]), (3000, 3000))
        self.assertEqual(settle.balance_sum(rows), 0)

    def test_transfer_outside_period_ignored(self):
        self._add("2026-11-12", self.KIM, 9000)
        self._send("2026-11-21", self.LEE, self.KIM, 3000)
        self.assertEqual(self.rows()[self.LEE]["sent"], 0)

    def test_transfers_null_or_missing(self):
        self._add("2026-11-12", self.KIM, 9000)
        self.store.data["transfers"] = None
        self.assertEqual(self.rows()[self.KIM]["balance"], 6000)
        del self.store.data["transfers"]
        self.assertEqual(self.rows()[self.KIM]["balance"], 6000)

    def test_transfers_bad_shape(self):
        self.store.data["transfers"] = {"date": "2026-11-12"}
        with self.assertRaisesRegex(ValueError, "transfers 형식"):
            self.rows()

    def test_broken_transfer_item(self):
        self._send("2026-11-12", self.LEE, self.KIM, 1000)
        self.store.data["transfers"].append({"date": "2026-11-13", "from": self.LEE, "amount": 1000})
        with self.assertRaisesRegex(ValueError, "2번째 송금 기록"):
            self.rows()

    def test_zero_transfer_rejected(self):
        self._send("2026-11-12", self.LEE, self.KIM, 0)
        with self.assertRaisesRegex(ValueError, "1번째 송금 기록"):
            self.rows()

    def test_bad_transfer_names_rejected(self):
        # 이름이 문자열이 아니거나 비었거나, 자기 자신에게 보낸 기록은 번호를 붙여 거부
        for frm, to in [(None, self.KIM), (["가"], self.KIM), (self.LEE, " "), (self.KIM, self.KIM)]:
            self.store.data["transfers"] = [{"date": "2026-11-12", "from": frm, "to": to, "amount": 1000}]
            with self.subTest(frm=frm, to=to), self.assertRaisesRegex(ValueError, "1번째 송금 기록"):
                self.rows()

    def test_roster_order(self):
        # 명부 순서(김민수, 이서연, 박지훈). 낸 순서와 상관없음
        self._add("2026-11-12", self.PARK, 300)
        self.assertEqual(list(self.rows()), [self.KIM, self.LEE, self.PARK])

    def test_empty_period(self):
        self.assertEqual(self.rows(), {})
        self.assertEqual(settle.balance_sum({}), 0)

    def test_int_values(self):
        self._add("2026-11-12", self.KIM, 10000)
        for row in self.rows().values():
            for v in row.values():
                self.assertIs(type(v), int)

    def test_many_expenses_sum_zero(self):
        for i, (payer, amount) in enumerate([(self.KIM, 10001), (self.LEE, 7), (self.PARK, 33333), (self.KIM, 1)]):
            self._add(f"2026-11-{11 + i}", payer, amount)
        self._add("2026-11-16", self.LEE, 1000, members=[self.KIM, self.PARK], weights={self.KIM: 3, self.PARK: 1})
        self._send("2026-11-17", self.PARK, self.KIM, 2500)
        self.assertEqual(settle.balance_sum(self.rows()), 0)

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            settle.balances(self.store, "2026-11-31", self.E)
        with self.assertRaisesRegex(ValueError, "기간이 잘못"):
            settle.balances(self.store, self.E, self.S)

    def test_date_objects(self):
        self._add("2026-11-12", self.KIM, 9000)
        self.assertEqual(settle.balances(self.store, dt.date(2026, 11, 10), dt.date(2026, 11, 20))[self.KIM]["balance"], 6000)

    def test_broken_expense_reported(self):
        self._add("2026-11-12", self.KIM, 9000, members="김민수")
        with self.assertRaisesRegex(ValueError, "1번 지출"):
            self.rows()


class SettleBalanceCommandTest(StoreCase):
    """명령 settle balance. 스켈레톤 PDF 8절 정산 결과 화면(열·잔액 합계 줄), 기간 인자, 저장 안 함."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def _add(self, date, payer, amount, members=None, deleted=False):
        self.store.data["expenses"].append({
            "id": self.store.new_id(), "date": date, "payer": payer, "amount": amount,
            "members": members or [self.KIM, self.LEE, self.PARK], "weights": None, "category": None,
            "memo": "", "deleted": deleted, "recurring_id": None})

    def _send(self, date, frm, to, amount):
        self.store.data["transfers"].append({"date": date, "from": frm, "to": to, "amount": amount})

    def call(self, *argv):
        lines = []
        args = cli.build_parser().parse_args(["settle", *argv])
        changed = cli.run(args, self.cfg, self.store, lines.append)
        return changed, lines

    def test_month_table(self):
        self._add("2026-11-12", self.KIM, 9000)
        changed, lines = self.call("balance", "--month", "2026-11")
        self.assertFalse(changed)   # 보기만 하므로 저장하지 않는다
        self.assertEqual(lines[0].split(), ["이름", "낸", "돈", "부담", "보낸", "송금", "받은", "송금", "잔액"])
        self.assertEqual(lines[2].split(), [self.KIM, "9,000", "3,000", "0", "0", "6,000"])
        self.assertEqual(lines[3].split(), [self.LEE, "0", "3,000", "0", "0", "-3,000"])
        self.assertEqual(lines[4].split(), [self.PARK, "0", "3,000", "0", "0", "-3,000"])
        self.assertEqual(lines[-1], "잔액 합계: 0")
        self.assertEqual(len(lines), 6)

    def test_start_end_period(self):
        # 규약 3: 시작일·끝일 포함, 전날·다음 날은 빠짐
        self._add("2026-11-09", self.KIM, 3000)
        self._add("2026-11-10", self.KIM, 3000)
        self._add("2026-11-20", self.LEE, 3000)
        self._add("2026-11-21", self.LEE, 6000)
        _, lines = self.call("balance", "--start", "2026-11-10", "--end", "2026-11-20")
        self.assertEqual(lines[2].split()[:3], [self.KIM, "3,000", "2,000"])
        self.assertEqual(lines[3].split()[:3], [self.LEE, "3,000", "2,000"])

    def test_remainder_shown(self):
        # 규약 2: 10,000 / 3 → 낸 사람 박지훈 3,334
        self._add("2026-11-12", self.PARK, 10000)
        _, lines = self.call("balance", "--month", "2026-11")
        self.assertEqual(lines[4].split()[:3], [self.PARK, "10,000", "3,334"])
        self.assertEqual(lines[-1], "잔액 합계: 0")

    def test_transfer_columns(self):
        # 이서연이 김민수에게 3,000 보냄 → 송금 열에 보이고 잔액에 반영
        self._add("2026-11-12", self.KIM, 9000)
        self._send("2026-11-15", self.LEE, self.KIM, 3000)
        _, lines = self.call("balance", "--month", "2026-11")
        self.assertEqual(lines[2].split(), [self.KIM, "9,000", "3,000", "0", "3,000", "3,000"])
        self.assertEqual(lines[3].split(), [self.LEE, "0", "3,000", "3,000", "0", "0"])
        self.assertEqual(lines[-1], "잔액 합계: 0")

    def test_deleted_expense_not_shown(self):
        # 규약 6-1: 삭제 표시된 지출은 정산에서 빠진다
        self._add("2026-11-12", self.KIM, 9000)
        self._add("2026-11-13", self.LEE, 999999, deleted=True)
        _, lines = self.call("balance", "--month", "2026-11")
        self.assertEqual(lines[3].split()[:3], [self.LEE, "0", "3,000"])
        self.assertNotIn("999,999", "\n".join(lines))

    def test_balance_lines_exact(self):
        # 명령 출력 전체: textfmt.table(규격 6-1) 모양 — 머리줄 왼쪽 정렬, 열마다 - 줄, 숫자 열 오른쪽 정렬, 한글 2칸
        rows = {self.KIM: {"paid": 1234567, "owed": 3000, "sent": 0, "received": 0, "balance": 1231567},
                "Al": {"paid": 0, "owed": 1231567, "sent": 0, "received": 0, "balance": -1231567}}
        self.assertEqual(settle_cmd.balance_lines(rows), [
            "이름    낸 돈      부담       보낸 송금  받은 송금  잔액",
            "------  ---------  ---------  ---------  ---------  ----------",
            "김민수  1,234,567      3,000          0          0   1,231,567",
            "Al              0  1,231,567          0          0  -1,231,567",
            "잔액 합계: 0",
        ])

    def test_empty_period(self):
        _, lines = self.call("balance", "--month", "2026-11")
        self.assertEqual(lines, ["이 기간에 정산할 지출·송금이 없습니다"])

    def test_nonzero_sum_warning(self):
        rows = {self.KIM: {"paid": 100, "owed": 0, "sent": 0, "received": 0, "balance": 100}}
        with mock.patch.object(settle, "balances", return_value=rows):
            _, lines = self.call("balance", "--month", "2026-11")
        self.assertEqual(lines[-1], "잔액 합계: 100 (경고: 0이 아닙니다. 자료를 확인하십시오)")

    def test_period_required(self):
        with self.assertRaisesRegex(ValueError, "기간을 지정"):
            self.call("balance")

    def test_bad_month(self):
        with self.assertRaisesRegex(ValueError, "달 형식"):
            self.call("balance", "--month", "2026-13")

    def test_subcommand_required(self):
        with self.assertRaisesRegex(cli.UsageError, "cmd"):
            cli.build_parser().parse_args(["settle"])

    def test_does_not_change_data(self):
        self._add("2026-11-12", self.KIM, 9000)
        before = repr(self.store.data)
        self.call("balance", "--month", "2026-11")
        self.assertEqual(repr(self.store.data), before)


class MinimalTransfersTest(StoreCase):
    """settle.minimal_transfers 와 명령 settle transfers. 공고문 기능 4 확장 필수 "송금 횟수를 줄인 누가 누구에게 얼마"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    @staticmethod
    def rows(**balances):
        return {name: {"paid": 0, "owed": 0, "sent": 0, "received": 0, "balance": b} for name, b in balances.items()}

    def settle_all(self, rows, transfers):
        # 송금을 그대로 반영하면 모든 잔액이 0 이 되는지
        left = {name: r["balance"] for name, r in rows.items()}
        for frm, to, won in transfers:
            self.assertGreater(won, 0)
            left[frm] += won
            left[to] -= won
        return left

    def _add(self, date, payer, amount, members=None):
        self.store.data["expenses"].append({
            "id": self.store.new_id(), "date": date, "payer": payer, "amount": amount,
            "members": members or [self.KIM, self.LEE, self.PARK], "weights": None, "category": None,
            "memo": "", "deleted": False, "recurring_id": None})

    def test_basic(self):
        # 김민수가 9,000 낸 경우: 이서연·박지훈이 3,000씩. 금액이 같으면 rows(명부) 순서
        rows = self.rows(김민수=6000, 이서연=-3000, 박지훈=-3000)
        self.assertEqual(settle.minimal_transfers(rows), [(self.LEE, self.KIM, 3000), (self.PARK, self.KIM, 3000)])

    def test_largest_first(self):
        # 가장 많이 보낼 사람(C 120)이 가장 많이 받을 사람(A 100)에게 먼저 보낸다
        rows = self.rows(A=100, B=50, C=-120, D=-30)
        self.assertEqual(settle.minimal_transfers(rows), [("C", "A", 100), ("D", "B", 30), ("C", "B", 20)])

    def test_count_at_most_people_minus_one_and_all_settled(self):
        import random
        rng = random.Random(4)
        for _ in range(300):
            n = rng.randint(1, 7)
            vals = [rng.randint(-50000, 50000) for _ in range(n - 1)]
            vals.append(-sum(vals))
            rows = self.rows(**{f"p{i}": v for i, v in enumerate(vals)})
            transfers = settle.minimal_transfers(rows)
            self.assertLessEqual(len(transfers), max(n - 1, 0))
            self.assertEqual(self.settle_all(rows, transfers), {name: 0 for name in rows})   # 실패하면 남은 잔액이 보인다

    def test_no_transfer_when_all_zero_or_empty(self):
        self.assertEqual(settle.minimal_transfers(self.rows(김민수=0, 이서연=0)), [])
        self.assertEqual(settle.minimal_transfers({}), [])

    def test_one_won(self):
        self.assertEqual(settle.minimal_transfers(self.rows(김민수=1, 이서연=-1)), [(self.LEE, self.KIM, 1)])

    def test_nonzero_sum_raises(self):
        with self.assertRaisesRegex(ValueError, "잔액 합이 0이 아니라"):
            settle.minimal_transfers(self.rows(김민수=100, 이서연=-99))

    def test_bad_balance_raises(self):
        for bad in ("100", 1.5, None, True):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "원 단위 정수"):
                settle.minimal_transfers(self.rows(김민수=bad, 이서연=-100))

    def test_broken_row_raises(self):
        for bad in ({}, None, [1]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "김민수의 잔액이 없습니다"):
                settle.minimal_transfers({"김민수": bad, "이서연": {"balance": 0}})

    def test_does_not_change_rows(self):
        rows = self.rows(김민수=6000, 이서연=-3000, 박지훈=-3000)
        before = repr(rows)
        settle.minimal_transfers(rows)
        self.assertEqual(repr(rows), before)

    def test_from_balances_with_remainder_and_recorded_transfer(self):
        # 10,000 을 박지훈이 냄(3334/3333/3333) + 이서연이 이미 1,000 보냄 → 남은 것만 송금
        self._add("2026-11-12", self.PARK, 10000)
        self.store.data["transfers"].append({"date": "2026-11-13", "from": self.LEE, "to": self.PARK, "amount": 1000})
        rows = settle.balances(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(settle.minimal_transfers(rows), [(self.KIM, self.PARK, 3333), (self.LEE, self.PARK, 2333)])

    def call(self, *argv):
        lines = []
        args = cli.build_parser().parse_args(["settle", *argv])
        changed = cli.run(args, self.cfg, self.store, lines.append)
        return changed, lines

    def test_command_output(self):
        # 스켈레톤 PDF 8절 송금 목록 화면 모양: "이름 -> 이름 금액원"
        self._add("2026-11-12", self.KIM, 9000)
        changed, lines = self.call("transfers", "--month", "2026-11")
        self.assertFalse(changed)
        self.assertEqual(lines, ["이서연 -> 김민수 3,000원", "박지훈 -> 김민수 3,000원"])

    def test_command_period_and_empty(self):
        self._add("2026-11-09", self.KIM, 9000)
        _, lines = self.call("transfers", "--start", "2026-11-10", "--end", "2026-11-20")
        self.assertEqual(lines, ["보낼 송금이 없습니다"])
        with self.assertRaisesRegex(ValueError, "기간을 지정"):
            self.call("transfers")

    def test_command_does_not_change_data(self):
        self._add("2026-11-12", self.KIM, 9000)
        before = repr(self.store.data)
        self.call("transfers", "--month", "2026-11")
        self.assertEqual(repr(self.store.data), before)


class LockPeriodTest(StoreCase):
    """settle.lock_period 와 명령 settle lock. 공고문 기능 4 확장 필수 "정산 확정", 규약 6."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def _add(self, date, payer, amount):
        self.store.data["expenses"].append({
            "id": self.store.new_id(), "date": date, "payer": payer, "amount": amount,
            "members": [self.KIM, self.LEE, self.PARK], "weights": None, "category": None,
            "memo": "", "deleted": False, "recurring_id": None})

    def test_lock_adds_period_ends_included(self):
        self._add("2026-11-12", self.KIM, 9000)
        self.assertEqual(settle.lock_period(self.store, "2026-11-01", "2026-11-30"),
                         {"start": "2026-11-01", "end": "2026-11-30"})
        self.assertEqual(self.store.data["locks"], [{"start": "2026-11-01", "end": "2026-11-30"}])
        self.assertTrue(queries.is_locked(self.store, "2026-11-01"))
        self.assertTrue(queries.is_locked(self.store, "2026-11-30"))
        self.assertFalse(queries.is_locked(self.store, "2026-10-31"))
        self.assertFalse(queries.is_locked(self.store, "2026-12-01"))

    def test_insert_blocked_after_lock(self):
        # 규약 6: 확정 뒤에는 그 기간에 지출을 넣을 수 없다(기간 밖은 됨)
        settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        with self.assertRaisesRegex(ValueError, "정산이 확정된 기간"):
            ledger.insert(self.store, "2026-11-30", self.KIM, 1000, [self.KIM, self.LEE])
        ledger.insert(self.store, "2026-12-01", self.KIM, 1000, [self.KIM, self.LEE])

    def test_nonzero_sum_refused(self):
        # 규약 6: 잔액 합이 0 이 아니면 확정하지 않고 locks 도 그대로
        rows = {self.KIM: {"paid": 100, "owed": 0, "sent": 0, "received": 0, "balance": 100}}
        with mock.patch.object(settle, "balances", return_value=rows):
            with self.assertRaisesRegex(ValueError, "잔액 합이 0이 아니라 확정할 수 없습니다: 100원"):
                settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(self.store.data["locks"], [])

    def test_overlap_allowed(self):
        # 겹쳐도 확정된다(잔액 합 0 일 때). 겹친 날·새로 든 날 모두 막힌다
        settle.lock_period(self.store, "2026-11-01", "2026-11-15")
        settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(self.store.data["locks"], [{"start": "2026-11-01", "end": "2026-11-15"},
                                                    {"start": "2026-11-01", "end": "2026-11-30"}])
        self.assertTrue(queries.is_locked(self.store, "2026-11-30"))
        self.assertFalse(queries.is_locked(self.store, "2026-12-01"))

    def test_same_period_twice_no_error_no_duplicate(self):
        first = settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(settle.lock_period(self.store, dt.date(2026, 11, 1), "2026-11-30"), first)
        self.assertEqual(self.store.data["locks"], [first])

    def test_single_day(self):
        settle.lock_period(self.store, "2026-11-15", "2026-11-15")
        self.assertTrue(queries.is_locked(self.store, "2026-11-15"))
        self.assertFalse(queries.is_locked(self.store, "2026-11-16"))

    def test_bad_period_raises(self):
        with self.assertRaisesRegex(ValueError, "시작일이 끝일보다 늦음"):
            settle.lock_period(self.store, "2026-11-30", "2026-11-01")
        with self.assertRaises(ValueError):
            settle.lock_period(self.store, "2026-11-31", "2026-12-01")
        self.assertEqual(self.store.data["locks"], [])

    def test_date_objects_stored_as_strings(self):
        lock = settle.lock_period(self.store, dt.date(2028, 2, 1), dt.date(2028, 2, 29))
        self.assertEqual(lock, {"start": "2028-02-01", "end": "2028-02-29"})

    def test_broken_lock_item_without_is_locked_check(self):
        # 공통 is_locked 가 형식 검사를 하지 않는 판(채점 때 정상 판으로 바꿔 끼움)이어도 트레이스백 대신 ValueError
        with mock.patch.object(settle, "is_locked", return_value=False):
            good = {"start": "2026-11-01", "end": "2026-11-30"}
            for broken, msg in [(["x"], "확정 기간이 잘못되었습니다: 'x'"), ([{"start": "2026-11-01"}], "날짜가 잘못되었습니다"),
                                ([None], "확정 기간이 잘못되었습니다: None"),
                                ([good, "x"], "확정 기간이 잘못되었습니다: 'x'"),   # 같은 기간이 앞에 있어도 뒤를 검사
                                ("2026-11", "^자료 파일의 locks 형식이 잘못되었습니다$"), (5, "locks 형식"), ({"a": 1}, "locks 형식")]:
                self.store.data["locks"] = broken
                with self.subTest(locks=broken), self.assertRaisesRegex(ValueError, msg):
                    settle.lock_period(self.store, "2026-11-01", "2026-11-30")

    def test_old_locks_null_or_missing(self):
        self.store.data["locks"] = None
        settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(self.store.data["locks"], [{"start": "2026-11-01", "end": "2026-11-30"}])
        del self.store.data["locks"]
        settle.lock_period(self.store, "2026-12-01", "2026-12-31")
        self.assertEqual(self.store.data["locks"], [{"start": "2026-12-01", "end": "2026-12-31"}])

    def test_broken_locks_refused(self):
        self.store.data["locks"] = {"start": "2026-10-01"}
        with self.assertRaisesRegex(ValueError, "locks 형식"):
            settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        self.store.data["locks"] = [{"start": "2026-10-01"}]
        with self.assertRaisesRegex(ValueError, "1번째 확정 기간"):
            settle.lock_period(self.store, "2026-11-01", "2026-11-30")

    def call(self, *argv):
        lines = []
        args = cli.build_parser().parse_args(["settle", *argv])
        changed = cli.run(args, self.cfg, self.store, lines.append)
        return changed, lines

    def test_command_lock(self):
        self._add("2026-11-12", self.KIM, 9000)
        changed, lines = self.call("lock", "--month", "2026-11")
        self.assertTrue(changed)   # 자료를 바꿨으므로 cli 가 저장한다
        self.assertEqual(lines, ["정산 확정: 2026-11-01 ~ 2026-11-30 (이 기간의 지출은 추가·수정·삭제·되살리기를 할 수 없고, "
                                 "다른 날짜의 지출을 이 기간으로 옮길 수도 없습니다)"])
        changed, lines = self.call("lock", "--month", "2026-11")   # 같은 기간 다시: 바뀐 것 없음 → 저장 안 함
        self.assertFalse(changed)
        self.assertEqual(lines, ["이미 확정된 기간입니다: 2026-11-01 ~ 2026-11-30"])
        changed, _ = self.call("lock", "--start", "2026-11-15", "--end", "2026-12-15")   # 겹쳐도 됨
        self.assertTrue(changed)
        with self.assertRaisesRegex(ValueError, "기간을 지정"):
            self.call("lock")


class TransfersFormatTest(StoreCase):
    """자료 항목 transfers: [{"date", "from", "to", "amount"}]. 공통모듈_함수규격.md "EMPTY 에 새로 추가할 최상위 항목"."""

    def test_empty_has_transfers(self):
        self.assertEqual(Store(self.path("new.json")).load().data["transfers"], [])

    def test_saved_and_loaded(self):
        t = {"date": "2026-11-21", "from": "이서연", "to": "김민수", "amount": 3000}
        self.store.data["transfers"].append(t)
        self.store.save()
        loaded = Store(self.store.path).load().data["transfers"]
        self.assertEqual(loaded, [t])
        self.assertIs(type(loaded[0]["amount"]), int)

    def test_broken_record_message_and_scope(self):
        # locks·recurring 과 같은 문구("자료 파일의 N번째 …이 잘못되었습니다: 한국어 이유"), 기간 밖 기록도 검사
        good = {"date": "2026-11-12", "from": "박지훈", "to": "김민수", "amount": 1000}
        cases = [("junk", "항목이 사전\\(dict\\)이 아닙니다"), ({"date": "2026-12-05"}, "date·from·to·amount 가 있어야 합니다"),
                 ({**good, "date": "2026-12-05", "amount": "abc"}, "금액 형식이 잘못되었습니다: abc"),
                 ({**good, "date": "2026-12-05", "amount": "Infinity"}, "금액 형식이 잘못되었습니다: Infinity"),
                 ({**good, "date": "12월"}, "날짜가 잘못되었습니다")]
        for broken, reason in cases:
            self.store.data["transfers"] = [good, broken]
            for f in (lambda: settle.balances(self.store, "2026-11-01", "2026-11-30"),
                      lambda: settle.lock_period(self.store, "2026-11-01", "2026-11-30")):
                with self.subTest(broken=broken), self.assertRaisesRegex(ValueError, "^자료 파일의 2번째 송금 기록이 잘못되었습니다: " + reason):
                    f()
        self.assertEqual(self.store.data["locks"], [])

    def test_old_file_without_transfers(self):
        # transfers 가 생기기 전의 옛 자료 파일도 읽으면 기본값 [] 로 채워진다
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 1}, f)
        self.assertEqual(Store(self.path("old.json")).load().data["transfers"], [])

    def test_existing_transfers_kept_on_load(self):
        # 이미 있는 송금 기록을 기본값으로 덮어쓰지 않는다
        t = {"date": "2026-11-21", "from": "박지훈", "to": "김민수", "amount": 1}
        with open(self.path("old.json"), "w", encoding="utf-8") as f:
            json.dump({"members": [], "expenses": [], "next_id": 1, "transfers": [t]}, f)
        self.assertEqual(Store(self.path("old.json")).load().data["transfers"], [t])


class RecurringTest(StoreCase):
    """settle.add_recurring·run_recurring 과 명령 settle recurring-add·recurring-run. 공고문 기능 4 확장 필수 "반복 지출"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"
    ALL = [KIM, LEE, PARK]

    def add(self, day=31, start="2026-11", amount=300000, members=None, memo="정기 대관료"):
        return settle.add_recurring(self.store, day, self.KIM, amount, members or self.ALL, memo, start)

    def made(self, until):
        return [(e["date"], e["recurring_id"]) for e in settle.run_recurring(self.store, until)]

    def test_add_format(self):
        # 규격 recurring 행: id 는 반복 지출끼리 1부터, start 는 두 자리 월, category None, made 빈 목록
        r = self.add(start="2026-9", amount="300,000")
        self.assertEqual(r, {"id": 1, "day": 31, "payer": self.KIM, "amount": 300000, "members": self.ALL,
                             "memo": "정기 대관료", "category": None, "start": "2026-09", "made": []})
        self.assertEqual(self.store.data["recurring"], [r])
        self.assertEqual(self.add()["id"], 2)
        self.assertEqual(self.add(start=(2026, 11))["start"], "2026-11")   # 규격 0장: (연, 월) 튜플도
        self.assertEqual(self.store.data["expenses"], [])   # 등록만 하고 지출은 만들지 않는다

    def test_add_rejects(self):
        for day in (0, 32, True, "5", None):
            with self.assertRaisesRegex(ValueError, "반복 날짜는 1~31 정수"):
                self.add(day=day)
        for start in ("2026-13", (2026, 13), (2026, "11"), (True, 1)):
            with self.assertRaisesRegex(ValueError, "달 형식"):
                self.add(start=start)
        with self.assertRaisesRegex(ValueError, "0원 이하"):
            self.add(amount=0)
        with self.assertRaisesRegex(ValueError, "명부에 없는 사람"):
            self.add(members=[self.KIM, "없는사람"])
        with self.assertRaisesRegex(ValueError, "그날 회원이 아닙니다"):
            self.add(start="2026-08")   # 가입일 2026-09-01 전(첫 달 8/31 기준)
        self.assertEqual(self.store.data["recurring"], [])

    def test_run_month_end_and_leap_year(self):
        # 그달에 없는 날은 말일(30일 달·2월·윤년 2028-02-29), 양 끝 달 포함
        self.add(day=31, start="2027-11")
        self.assertEqual(self.made("2028-03-31"), [("2027-11-30", 1), ("2027-12-31", 1), ("2028-01-31", 1),
                                                   ("2028-02-29", 1), ("2028-03-31", 1)])

    def test_run_creates_expense_via_insert(self):
        self.add()
        [e] = settle.run_recurring(self.store, "2026-11-30")
        self.assertEqual((e["date"], e["amount"], e["members"], e["memo"], e["weights"], e["category"]),
                         ("2026-11-30", 300000, self.ALL, "정기 대관료", None, None))
        self.assertEqual(e["recurring_id"], 1)
        self.assertEqual(self.store.data["history"][-1]["action"], "recurring")   # 규격 4-3 action
        self.assertEqual(self.store.data["recurring"][0]["made"], ["2026-11"])

    def test_made_month_not_again(self):
        self.add()
        self.made("2026-12-31")
        self.assertEqual(self.made("2026-12-31"), [])
        self.assertEqual(self.made("2027-01-31"), [("2027-01-31", 1)])
        self.assertEqual(len(self.store.data["expenses"]), 3)
        self.store.data["recurring"][0]["made"] = ["2026-11", "2026-12", "2027-1"]   # 한 자리 월도 같은 달
        self.assertEqual(self.made("2027-01-31"), [])

    def test_until_before_day_waits(self):
        self.add(day=15)
        self.assertEqual(self.made("2026-11-14"), [])   # 아직 그날이 아님 → made 에도 안 넣음
        self.assertEqual(self.store.data["recurring"][0]["made"], [])
        self.assertEqual(self.made("2026-11-15"), [("2026-11-15", 1)])   # 그날 포함
        self.assertEqual(self.made("2026-10-31"), [])   # start 보다 이른 until

    def test_ids_in_date_order(self):
        self.add(day=20)
        self.add(day=5)
        self.assertEqual(self.made("2026-12-31"), [("2026-11-05", 2), ("2026-11-20", 1),
                                                   ("2026-12-05", 2), ("2026-12-20", 1)])
        self.assertEqual([e["id"] for e in self.store.data["expenses"]], [1, 2, 3, 4])

    def test_locked_month_skipped(self):
        self.add()
        self.store.data["locks"] = [{"start": "2026-12-01", "end": "2026-12-31"}]
        created, skipped = settle.run_recurring_report(self.store, "2027-01-31")
        self.assertEqual([e["date"] for e in created], ["2026-11-30", "2027-01-31"])
        self.assertEqual(skipped, [(1, "2026-12", "정산이 확정된 기간입니다: 2026-12-31")])
        self.assertEqual(self.store.data["recurring"][0]["made"], ["2026-11", "2027-01"])   # 12월은 남김

    def test_broken_locks_is_error_not_skip(self):
        # locks 가 깨졌으면 record_transfer·exclude_member·lock_period 처럼 오류로 멈춘다(건너뜀·종료 코드 0 이 아님)
        self.add()
        for broken in ("2026-12", [{"start": "2026-12-01"}], ["x"]):
            self.store.data["locks"] = broken
            with self.subTest(locks=broken), self.assertRaisesRegex(ValueError, "locks 형식|확정 기간이 잘못"):
                settle.run_recurring_report(self.store, "2026-12-31")
            self.assertEqual((self.store.data["expenses"], self.store.data["recurring"][0]["made"]), ([], []))

    def test_left_member_month_skipped(self):
        self.add()
        self.store.member(self.PARK)["left"] = "2026-12-15"   # 탈퇴일 당일까지 회원(규약 4)
        created, skipped = settle.run_recurring_report(self.store, "2026-12-31")
        self.assertEqual([e["date"] for e in created], ["2026-11-30"])
        self.assertEqual(skipped, [(1, "2026-12", f"그날 회원이 아닙니다: {self.PARK} (2026-12-31)")])

    def test_old_and_broken_recurring(self):
        for value in (None,):
            self.store.data["recurring"] = value
            self.assertEqual(settle.run_recurring(self.store, "2026-11-30"), [])
            self.assertEqual(self.add()["id"], 1)
        del self.store.data["recurring"]
        self.assertEqual(settle.run_recurring(self.store, "2026-11-30"), [])
        good = dict(RecurringFormatTest.R, made=[])
        no_payer = {k: v for k, v in good.items() if k != "payer"}
        no_amount = {k: v for k, v in good.items() if k != "amount"}
        for broken in ({}, [good, {**good, "day": 0}], [good, {**good, "start": "11월"}], [good, "x"],
                       [good, {**good, "made": "2026-11"}], [good, {**good, "id": "1"}], [good, no_payer],
                       [good, no_amount], [good, {**good, "members": "김민수"}], [good, {**good, "category": 5}]):
            self.store.data["recurring"] = broken
            with self.assertRaisesRegex(ValueError, "recurring 형식|번째 반복 지출이 잘못"):
                settle.run_recurring(self.store, "2026-11-30")
            self.assertEqual(self.store.data["expenses"], [])   # 깨진 항목이 있으면 하나도 만들지 않음

    def test_commands(self):
        out = []
        self.assertTrue(settle_cmd.run("recurring-add", self._args(day=31, payer=self.KIM, amount="300,000",
                                       members=";".join(self.ALL), memo="정기 대관료", start="2026-11"),
                                       {}, self.store, out.append))
        self.assertEqual(out, ["반복 지출 등록 1번: 매달 31일 김민수 300,000원 (3명) 정기 대관료, 2026-11부터 "
                               "(그달에 없는 날은 말일, settle recurring-run 으로 만듦)"])
        self.store.data["locks"] = [{"start": "2026-12-01", "end": "2026-12-31"}]
        out.clear()
        self.assertTrue(settle_cmd.run("recurring-run", self._args(until="2026-12-31"), {}, self.store, out.append))
        self.assertEqual(out, ["반복 지출 만듦 1번: 2026-11-30 김민수 300,000원 (3명) 정기 대관료 (반복 1번)",
                               "건너뜀: 반복 1번 2026-12 (정산이 확정된 기간입니다: 2026-12-31)",
                               "반복 지출 1건을 만들었습니다"])
        out.clear()
        self.assertFalse(settle_cmd.run("recurring-run", self._args(until="2026-11-30"), {}, self.store, out.append))
        self.assertEqual(out, ["새로 만들 반복 지출이 없습니다"])   # 바꾼 것 없음 → 저장 안 함

    def test_cli_parses_and_saves(self):
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        lines = []
        for argv in (["recurring-add", "31", self.KIM, "300000", "김민수;이서연", "--start", "2026-11"],
                     ["recurring-run", "--until", "2026-11-30"]):
            self.assertEqual(cli.main(["--config", config, "settle", *argv], out=lines.append), 0)
        self.assertEqual(lines[-1], "반복 지출 1건을 만들었습니다")
        saved = Store(self.store.path).load().data
        self.assertEqual(saved["recurring"][0]["made"], ["2026-11"])
        self.assertEqual(saved["expenses"][0]["recurring_id"], 1)

    @staticmethod
    def _args(**kw):
        return argparse.Namespace(**kw)


class RecordTransferTest(StoreCase):
    """settle.record_transfer 와 명령 settle transfer. 공고문 기능 4 선택 "이미 보낸 송금 반영(부분 정산)"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def setUp(self):
        super().setUp()
        ledger.insert(self.store, "2026-11-12", self.KIM, 90000, [self.KIM, self.LEE, self.PARK])

    def rec(self, date="2026-11-20", frm=PARK, to=KIM, amount=30000):
        return settle.record_transfer(self.store, date, frm, to, amount)

    def test_record_format(self):
        t = self.rec(date=dt.date(2026, 11, 20), amount="30,000원")
        self.assertEqual(t, {"date": "2026-11-20", "from": self.PARK, "to": self.KIM, "amount": 30000})
        self.assertEqual(self.store.data["transfers"], [t])
        self.assertEqual(self.rec(amount="0.5")["amount"], 1)   # 규약 1 사사오입
        self.assertEqual(len(self.store.data["transfers"]), 2)

    def test_partial_settlement_in_balances(self):
        # 잔액 = 낸 돈 − 부담 + 보낸 송금 − 받은 송금. 일부만 보내면 남은 만큼만 송금 목록에 나온다
        self.rec(amount=10000)
        rows = settle.balances(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual((rows[self.PARK]["sent"], rows[self.PARK]["balance"]), (10000, -20000))
        self.assertEqual((rows[self.KIM]["received"], rows[self.KIM]["balance"]), (10000, 50000))
        self.assertEqual(settle.balance_sum(rows), 0)
        self.assertEqual(settle.minimal_transfers(rows), [(self.LEE, self.KIM, 30000), (self.PARK, self.KIM, 20000)])
        self.rec(amount=20000)
        self.rec(frm=self.LEE, amount=30000)
        self.assertEqual(settle.minimal_transfers(settle.balances(self.store, "2026-11-01", "2026-11-30")), [])

    def test_rejects(self):
        cases = [({"frm": self.KIM}, "보낸 사람과 받은 사람이 같습니다"), ({"frm": " "}, "이름이 잘못되었습니다"),
                 ({"to": None}, "이름이 잘못되었습니다"), ({"date": "2026-11-31"}, "날짜가 잘못되었습니다"),
                 ({"frm": "없는사람"}, "명부에 없는 사람입니다: 없는사람"), ({"to": "없는사람"}, "명부에 없는 사람입니다: 없는사람")]
        cases += [({"amount": a}, "금액 형식이 잘못되었습니다") for a in ("abc", "NaN", "Infinity", True, None)]
        cases += [({"amount": a}, "송금액은 0원보다 커야 합니다") for a in (0, -1, "0.4")]
        for kw, msg in cases:
            with self.subTest(kw=kw), self.assertRaisesRegex(ValueError, msg):
                self.rec(**kw)
        self.assertEqual(self.store.data["transfers"], [])   # 거부하면 아무것도 남기지 않는다

    def test_left_member_can_settle_after_leaving(self):
        # 명부에만 있으면 된다: 탈퇴한 뒤에도 남은 잔액을 갚거나(보냄) 돌려받는(받음) 송금을 기록할 수 있다
        self.store.member(self.PARK)["left"] = "2026-11-15"
        self.rec(date="2026-11-30")
        self.rec(date="2026-12-10", frm=self.KIM, to=self.PARK, amount=1000)
        self.rec(date="2026-08-31")   # 가입일(2026-09-01) 전 날짜도 명부에 있으면 기록
        self.assertEqual(len(self.store.data["transfers"]), 3)
        rows = settle.balances(self.store, "2026-11-01", "2026-11-30")
        self.assertEqual(rows[self.PARK]["sent"], 30000)   # 탈퇴 뒤 송금도 그 기간 잔액에 반영
        # 송금은 송금 날짜가 든 기간에 반영: 12-10 송금은 12월, 08-31 송금은 8월
        self.assertEqual(settle.balances(self.store, "2026-12-01", "2026-12-31")[self.PARK]["received"], 1000)
        self.assertEqual(settle.balances(self.store, "2026-08-01", "2026-08-31")[self.PARK]["sent"], 30000)

    def test_locked_period_refused(self):
        settle.lock_period(self.store, "2026-11-01", "2026-11-30")
        for day in ("2026-11-01", "2026-11-30"):
            with self.assertRaisesRegex(ValueError, f"정산이 확정된 기간입니다: {day}"):
                self.rec(date=day)
        self.assertEqual(self.store.data["transfers"], [])
        self.rec(date="2026-12-01")   # 확정 기간 뒤 날짜는 된다

    def test_old_and_broken_transfers(self):
        self.store.data["transfers"] = None
        self.rec()
        self.assertEqual(len(self.store.data["transfers"]), 1)
        del self.store.data["transfers"]
        self.rec()
        self.assertEqual(len(self.store.data["transfers"]), 1)
        self.store.data["transfers"] = {"x": 1}
        with self.assertRaisesRegex(ValueError, "transfers 형식이 잘못되었습니다"):
            self.rec()
        good = {"date": "2026-10-01", "from": self.PARK, "to": self.KIM, "amount": 1}   # 기간과 상관없이 전체 검사
        for broken in ("junk", {**good, "amount": 0}, {**good, "to": self.PARK}, {**good, "date": "10월"}):
            self.store.data["transfers"] = [good, broken]
            with self.assertRaisesRegex(ValueError, "2번째 송금 기록이 잘못되었습니다"):
                self.rec()
            self.assertEqual(len(self.store.data["transfers"]), 2)   # 깨진 목록에 덧붙이지 않는다

    def test_command_and_cli(self):
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        lines = []
        code = cli.main(["--config", config, "settle", "transfer", "2026-11-20", self.PARK, self.KIM, "30,000"],
                        out=lines.append)
        self.assertEqual((code, lines), (0, ["송금 기록: 2026-11-20 박지훈 -> 김민수 30,000원 (남은 잔액은 settle balance 로 확인)"]))
        self.assertEqual(Store(self.store.path).load().data["transfers"],
                         [{"date": "2026-11-20", "from": self.PARK, "to": self.KIM, "amount": 30000}])
        lines.clear()
        cli.main(["--config", config, "settle", "transfers", "--month", "2026-11"], out=lines.append)
        self.assertEqual(lines, ["이서연 -> 김민수 30,000원"])   # 박지훈은 다 보냈다


class StatementTest(StoreCase):
    """settle.statement 와 명령 settle statement. 공고문 기능 4 선택 "정산 내역서"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def setUp(self):
        super().setUp()
        ins = ledger.insert
        ins(self.store, "2026-11-30", self.KIM, 10000, [self.KIM, self.LEE, self.PARK], "택시")   # 1번: 3334/3333/3333
        ins(self.store, "2026-11-01", self.LEE, 9000, [self.LEE, self.PARK], "점심")              # 2번
        ins(self.store, "2026-11-12", self.KIM, 6000, [self.LEE, self.PARK], "간식")              # 3번: 김민수는 내기만
        ins(self.store, "2026-11-12", self.PARK, 3000, [self.KIM, self.PARK], "음료", weights={self.KIM: 2, self.PARK: 1})
        ins(self.store, "2026-12-01", self.KIM, 5000, [self.KIM, self.LEE], "다음 달")            # 5번: 기간 밖
        ins(self.store, "2026-10-31", self.KIM, 5000, [self.KIM, self.LEE], "지난달")             # 6번: 기간 밖

    def st(self, person, start="2026-11-01", end="2026-11-30"):
        return settle.statement(self.store, start, end, person)

    def test_rows_in_date_order(self):
        # [(날짜, 번호, 메모, 지출 금액, 내 부담액)], 날짜·번호 순, 양 끝 날짜 포함, 기간 밖 제외
        self.assertEqual(self.st(self.PARK), [("2026-11-01", 2, "점심", 9000, 4500), ("2026-11-12", 3, "간식", 6000, 3000),
                                              ("2026-11-12", 4, "음료", 3000, 1000), ("2026-11-30", 1, "택시", 10000, 3333)])

    def test_payer_only_not_in_statement_and_weights(self):
        self.assertEqual(self.st(self.KIM), [("2026-11-12", 4, "음료", 3000, 2000), ("2026-11-30", 1, "택시", 10000, 3334)])

    def test_sum_equals_balances_owed(self):
        # 규약 2: 내 부담은 money.split 값이라 합하면 balances 의 부담과 같다
        rows = settle.balances(self.store, "2026-11-01", "2026-11-30")
        for name in (self.KIM, self.LEE, self.PARK):
            self.assertEqual(sum(r[4] for r in self.st(name)), rows[name]["owed"], name)

    def test_deleted_and_empty(self):
        self.store.get_expense(2)["deleted"] = True   # 규약 6-1
        self.assertNotIn(2, [r[1] for r in self.st(self.PARK)])
        self.assertEqual(self.st(self.PARK, "2026-11-02", "2026-11-11"), [])
        self.store.data["expenses"][0]["memo"] = None   # 옛 자료의 메모 null
        self.assertEqual(self.st(self.KIM)[-1][2], "")
        self.store.data["expenses"][0]["memo"] = 5      # 손으로 고친 메모도 문자열로
        self.assertEqual(self.st(self.KIM)[-1][2], "5")

    def test_broken_expense_message(self):
        # member_shares(settle balance)와 같은 문구: 트레이스백 대신 "N번 지출을 나눌 수 없습니다"
        del self.store.get_expense(3)["members"]
        for f in (lambda: self.st(self.PARK), lambda: queries.member_shares(self.store, "2026-11-01", "2026-11-30")):
            with self.assertRaisesRegex(ValueError, "^3번 지출을 나눌 수 없습니다: 지출에 members 항목이 없습니다$"):
                f()
        self.store.get_expense(3)["members"] = None
        with self.assertRaisesRegex(ValueError, "^3번 지출을 나눌 수 없습니다"):
            self.st(self.PARK)

    def test_rejects(self):
        with self.assertRaisesRegex(ValueError, "명부에 없는 사람입니다: 없는사람"):
            self.st("없는사람")
        with self.assertRaisesRegex(ValueError, "시작일이 끝일보다 늦음"):
            self.st(self.KIM, "2026-11-30", "2026-11-01")
        with self.assertRaisesRegex(ValueError, "날짜가 잘못되었습니다"):
            self.st(self.KIM, "2026-11-31", "2026-12-01")

    def run_cli(self, *argv):
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        lines = []
        code = cli.main(["--config", config, "settle", "statement", *argv], out=lines.append)
        return code, lines

    def test_command_output(self):
        settle.record_transfer(self.store, "2026-11-20", self.PARK, self.KIM, 2000)
        code, lines = self.run_cli(self.PARK, "--month", "2026-11")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "[박지훈 정산 내역서 2026-11-01 ~ 2026-11-30]")
        self.assertEqual(lines[1].split(), ["날짜", "번호", "메모", "지출", "금액", "내", "부담"])
        self.assertEqual(lines[3].split(), ["2026-11-01", "2번", "점심", "9,000", "4,500"])
        self.assertEqual(len(lines), 8)   # 제목·머리·구분선·4줄·요약
        self.assertEqual(lines[-1], "부담 11,833원, 낸 돈 3,000원, 보낸 송금 2,000원, 받은 송금 0원 → 잔액 -6,833원 (보낼 돈)")

    def test_command_empty_and_unchanged(self):
        before = json.dumps(self.store.data, ensure_ascii=False, sort_keys=True)
        code, lines = self.run_cli(self.KIM, "--start", "2026-11-02", "--end", "2026-11-11")
        self.assertEqual((code, lines), (0, ["[김민수 정산 내역서 2026-11-02 ~ 2026-11-11]", "이 기간에 부담한 지출이 없습니다",
                                             "부담 0원, 낸 돈 0원, 보낸 송금 0원, 받은 송금 0원 → 잔액 0원 (정산 끝)"]))
        self.assertEqual(json.dumps(Store(self.store.path).load().data, ensure_ascii=False, sort_keys=True), before)


class CompareTest(StoreCase):
    """settle.compare 와 명령 settle compare. 공고문 기능 4 선택 "이전 정산과 비교"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    @staticmethod
    def rows(**balances):
        return {name: {"paid": 0, "owed": 0, "sent": 0, "received": 0, "balance": b} for name, b in balances.items()}

    def test_diff_and_order(self):
        old = self.rows(김민수=20000, 이서연=-10000, 박지훈=-10000)
        new = self.rows(이서연=15000, 김민수=-5000, 최유진=-10000)
        self.assertEqual(list(settle.compare(old, new).items()),
                         [(self.KIM, (20000, -5000, -25000)), (self.LEE, (-10000, 15000, 25000)),
                          (self.PARK, (-10000, 0, 10000)), ("최유진", (0, -10000, -10000))])

    def test_empty_and_same(self):
        self.assertEqual(settle.compare({}, {}), {})
        same = self.rows(김민수=3, 이서연=-3)
        self.assertEqual(settle.compare(same, same), {self.KIM: (3, 3, 0), self.LEE: (-3, -3, 0)})

    def test_does_not_change_rows(self):
        old, new = self.rows(김민수=1, 이서연=-1), self.rows(김민수=2, 이서연=-2)
        before = (json.dumps(old), json.dumps(new))
        settle.compare(old, new)
        self.assertEqual((json.dumps(old), json.dumps(new)), before)

    def test_rejects_broken(self):
        for old, new, msg in [(None, {}, "정산 결과 형식"), ({}, [], "정산 결과 형식"),
                              ({self.KIM: {}}, {}, "김민수의 잔액이 없습니다"), ({}, {self.KIM: 5}, "김민수의 잔액이 없습니다"),
                              ({self.KIM: {"balance": 1.5}}, {}, "원 단위 정수가 아닙니다"),
                              ({}, {self.KIM: {"balance": True}}, "원 단위 정수가 아닙니다")]:
            with self.subTest(old=old, new=new), self.assertRaisesRegex(ValueError, msg):
                settle.compare(old, new)

    def run_cli(self, *argv):
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        lines = []
        return cli.main(["--config", config, "settle", "compare", *argv], out=lines.append), lines

    def test_command_with_real_balances(self):
        members = [self.KIM, self.LEE, self.PARK]
        ledger.insert(self.store, "2026-11-30", self.KIM, 30000, members)   # 11월: 김 +20,000 / 이·박 -10,000
        ledger.insert(self.store, "2026-12-01", self.LEE, 30000, members)   # 12월: 이 +20,000 / 김·박 -10,000
        ledger.insert(self.store, "2026-12-31", self.KIM, 15000, [self.KIM, self.LEE, self.PARK])
        code, lines = self.run_cli("--month", "2026-12")   # --prev 생략 → 바로 전 달
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "[정산 비교 2026-11 → 2026-12]")
        self.assertEqual([line.split() for line in lines[3:]], [[self.KIM, "20,000", "0", "-20,000"],
                                                                [self.LEE, "-10,000", "15,000", "+25,000"],
                                                                [self.PARK, "-10,000", "-15,000", "-5,000"]])
        self.assertEqual(settle.balance_sum(settle.balances(self.store, "2026-12-01", "2026-12-31")), 0)

    def test_command_prev_option_year_boundary_and_empty(self):
        ledger.insert(self.store, "2026-10-15", self.KIM, 2000, [self.KIM, self.LEE])
        code, lines = self.run_cli("--month", "2027-01", "--prev", "2026-10")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "[정산 비교 2026-10 → 2027-01]")
        self.assertEqual(lines[3].split(), [self.KIM, "1,000", "0", "-1,000"])
        self.assertEqual(self.run_cli("--month", "2027-01")[1],   # 1월의 바로 전 달은 2026-12
                         ["[정산 비교 2026-12 → 2027-01]", "두 달 모두 정산할 지출·송금이 없습니다"])
        self.assertEqual(self.run_cli("--month", "2026-13")[0], 1)


class ExcludeMemberTest(StoreCase):
    """settle.exclude_member 와 명령 settle exclude. 공고문 기능 4 선택 "특정 지출에서 특정 사람 빼기"."""

    KIM, LEE, PARK = "김민수", "이서연", "박지훈"

    def setUp(self):
        super().setUp()
        self.e = ledger.insert(self.store, "2026-11-12", self.KIM, 10000, [self.KIM, self.LEE, self.PARK], "저녁")

    def shares(self):
        return queries.expense_shares(self.store.get_expense(self.e["id"]))

    def test_share_moves_to_rest(self):
        self.assertEqual(self.shares(), {self.KIM: 3334, self.LEE: 3333, self.PARK: 3333})
        e = settle.exclude_member(self.store, self.e["id"], self.PARK)
        self.assertIs(e, self.store.get_expense(1))
        self.assertEqual(e["members"], [self.KIM, self.LEE])
        self.assertEqual(self.shares(), {self.KIM: 5000, self.LEE: 5000})   # 규약 2: money.split 이 다시 나눔
        rows = settle.balances(self.store, "2026-11-01", "2026-11-30")
        self.assertNotIn(self.PARK, rows)
        self.assertEqual(settle.balance_sum(rows), 0)

    def test_history_exclude_before_after(self):
        settle.exclude_member(self.store, "1", self.LEE)   # 번호는 문자열도 됨(명령 인자)
        h = self.store.data["history"][-1]
        self.assertEqual((h["id"], h["action"]), (1, "exclude"))
        self.assertEqual(h["before"]["members"], [self.KIM, self.LEE, self.PARK])
        self.assertEqual(h["after"]["members"], [self.KIM, self.PARK])

    def test_weights_and_payer(self):
        e = ledger.insert(self.store, "2026-11-13", self.KIM, 1000, [self.KIM, self.LEE, self.PARK],
                          weights={self.KIM: 1, self.LEE: 2, self.PARK: 1})
        settle.exclude_member(self.store, e["id"], self.KIM)   # 낸 사람도 참여자에서 뺄 수 있다(규약 6-2)
        self.assertEqual((e["payer"], e["members"], e["weights"]), (self.KIM, [self.LEE, self.PARK], {self.LEE: 2, self.PARK: 1}))
        self.assertEqual(queries.expense_shares(e), {self.LEE: 667, self.PARK: 333})
        self.assertEqual(settle.balances(self.store, "2026-11-13", "2026-11-13")[self.KIM]["balance"], 1000)

    def test_missing_date_is_value_error(self):
        del self.store.get_expense(1)["date"]   # 깨진 자료: 트레이스백(KeyError) 대신 이유를 담은 ValueError
        with self.assertRaisesRegex(ValueError, "^1번 지출: 날짜가 잘못되었습니다"):
            settle.exclude_member(self.store, 1, self.PARK)
        self.assertEqual(len(self.store.get_expense(1)["members"]), 3)

    def test_rejects_and_unchanged(self):
        self.store.data["expenses"].append(dict(self.e, id=2, members=[self.KIM], deleted=False))
        self.store.data["next_id"] = 3
        cases = [(9, self.KIM, "9번 지출이 없습니다"), ("abc", self.KIM, "지출 번호가 잘못되었습니다"),
                 (True, self.KIM, "지출 번호가 잘못되었습니다"), (1, "최유진", "1번 지출의 참여자가 아닙니다: 최유진"),
                 (2, self.KIM, "2번 지출의 참여자가 김민수 한 명뿐이라 뺄 수 없습니다")]
        for eid, name, msg in cases:
            with self.subTest(eid=eid), self.assertRaisesRegex(ValueError, msg):
                settle.exclude_member(self.store, eid, name)
        self.store.get_expense(1)["deleted"] = True
        with self.assertRaisesRegex(ValueError, "삭제된 지출입니다: 1번"):
            settle.exclude_member(self.store, 1, self.PARK)
        self.assertEqual(self.store.get_expense(1)["members"], [self.KIM, self.LEE, self.PARK])
        self.assertEqual(len(self.store.data["history"]), 1)   # insert 의 add 이력만

    def test_locked_period_refused(self):
        settle.lock_period(self.store, "2026-11-12", "2026-11-12")   # 하루만 확정해도 막힘(규약 6)
        with self.assertRaisesRegex(ValueError, "정산이 확정된 기간입니다: 2026-11-12"):
            settle.exclude_member(self.store, 1, self.PARK)
        self.assertEqual(len(self.store.get_expense(1)["members"]), 3)
        self.store.data["locks"] = [{"start": "2026-11-30", "end": "2026-11-01"}]   # 깨진 locks
        with self.assertRaisesRegex(ValueError, "^1번 지출: "):
            settle.exclude_member(self.store, 1, self.PARK)

    def test_broken_amount_or_weights_unchanged(self):
        # 깨진 지출은 트레이스백 대신 이유를 담은 ValueError, 지출·이력은 그대로
        e = self.store.get_expense(1)
        for field, value, msg in [("weights", "abc", "^1번 지출의 비율 형식이 잘못되었습니다: 'abc'$"),
                                  ("weights", [1, 2], "^1번 지출의 비율 형식이 잘못되었습니다"),
                                  ("amount", "abc", "^1번 지출을 나눌 수 없습니다: 금액 형식이 잘못되었습니다: abc$"),
                                  ("weights", {self.KIM: 1, self.LEE: 0, self.PARK: 1}, "^1번 지출을 나눌 수 없습니다")]:
            old = e[field]
            e[field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, msg):
                settle.exclude_member(self.store, 1, self.PARK)
            self.assertEqual(e["members"], [self.KIM, self.LEE, self.PARK])
            e[field] = old
        self.assertEqual(len(self.store.data["history"]), 1)

    def test_history_failure_leaves_expense(self):
        self.store.data["history"] = "깨짐"
        with self.assertRaisesRegex(ValueError, "history 형식"):
            settle.exclude_member(self.store, 1, self.PARK)
        self.assertEqual(self.store.get_expense(1)["members"], [self.KIM, self.LEE, self.PARK])

    def test_command_and_cli(self):
        self.store.save()
        config = self.path("config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path}, f)
        lines = []
        code = cli.main(["--config", config, "settle", "exclude", "1", self.PARK], out=lines.append)
        self.assertEqual((code, lines), (0, ["1번 지출에서 박지훈 제외: 참여자 3명 → 2명 (박지훈 몫 3,333원을 남은 사람이 나눔)"]))
        saved = Store(self.store.path).load().data
        self.assertEqual(saved["expenses"][0]["members"], [self.KIM, self.LEE])
        self.assertEqual(saved["history"][-1]["action"], "exclude")
        self.assertEqual(cli.main(["--config", config, "settle", "exclude", "1", self.PARK], out=lines.append), 1)
