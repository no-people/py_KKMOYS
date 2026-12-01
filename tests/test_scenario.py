"""통합 시나리오 테스트(팀 공동 작업, 담당: 강동휘). 역할분담_작업순서.md 6장.

한 달치 연습 자료(tools/gen_data.py)로 명령을 처음부터 끝까지 이어서 실행하고,
보고서·정산·내보내기의 합계와 규약 값이 기능끼리 같은지 확인한다.
시나리오 명령이 실패하면 테스트도 실패한다. 아직 만들지 않은 명령이 생기면 PENDING 에 넣어 건너뜀(skipped)으로 표시한다.
"""

import contextlib
import csv
import io
import json
import os
import subprocess
import sys
import unittest

from helpers import StoreCase

from moim import cli
from moim.common import ledger, money, queries
from moim.common.rules import UNCATEGORIZED

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONTH, START, END = "2026-11", "2026-11-01", "2026-11-30"

# 기능 파일·명령 뼈대가 아직 구현 전일 때 나오는 문구
NOT_IMPLEMENTED = ("아직 만들지 않은 명령입니다", "아직 구현되지 않은 기능입니다")
# 6장 시나리오 명령 중 아직 만들지 않은 명령(없음). 생기면 여기 넣어 "invalid choice" 만 건너뛰고, 그 밖의 이름 오류는 실패시킨다.
PENDING = set()


class ScenarioCase(StoreCase):
    """연습 자료를 만들고, 설정 파일을 쓰고, cli.main 을 실행하는 도우미."""

    def setUp(self):
        super().setUp()
        self.skipped = []   # 건너뛴 단계(step 이 채운다)
        self.sample = self.path("sample")
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen_data.py"), self.sample,
                        "--month", MONTH], check=True, stdout=subprocess.DEVNULL)
        self.config = self.path("config.json")
        self.write_config()

    def write_config(self):
        """시나리오 설정을 쓴다. 설정 파일이 이미 있으면(init 이 만든 기본값) 그 위에 덧붙인다."""
        cfg = {}
        if os.path.exists(self.config):
            with open(self.config, encoding="utf-8") as f:
                cfg = json.load(f)
        cfg.update({"data": self.store.path, "rules": self.cfg["rules"], "treasurer": "김민수",
                    "members_file": os.path.join(self.sample, "members.txt")})
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)

    def run_cli(self, *argv):
        """명령을 실행해 (종료 코드, 출력 줄 목록, 오류 문자열)을 돌려준다."""
        lines, err = [], io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["--config", self.config, *argv], out=lines.append)
        return code, lines, err.getvalue()

    def pending_reason(self, argv, lines, err):
        """아직 구현 전이라 건너뛸 명령이면 실제 오류 문장을, 아니면 None 을 돌려준다."""
        text = "\n".join(lines) + err
        if any(word in text for word in NOT_IMPLEMENTED):
            return text.strip().splitlines()[-1]
        if "invalid choice" in err and (tuple(argv[:1]) in PENDING or tuple(argv[:2]) in PENDING):
            return err.strip()
        return None

    def cli_ok(self, *argv):
        """명령이 성공해야 한다. 아직 구현 전인 명령이면 그 오류 문장으로 건너뜀."""
        code, lines, err = self.run_cli(*argv)
        reason = self.pending_reason(argv, lines, err)
        if reason:
            self.skipTest(f"{' '.join(argv)}: {reason}")
        self.assertEqual(code, 0, f"{' '.join(argv)} 실패: {err}")
        return lines

    def step(self, *argv):
        """시나리오 한 단계. 구현 전이면 self.skipped 에 적고 None, 성공하면 출력 줄 목록."""
        code, lines, err = self.run_cli(*argv)
        reason = self.pending_reason(argv, lines, err)
        if reason:
            self.skipped.append(f"{' '.join(argv[:2])} ({reason})")
            return None
        self.assertEqual(code, 0, f"{' '.join(argv)} 실패: {err}")
        return "\n".join(lines).splitlines()   # 여러 줄을 한 번에 내는 명령(report)도 한 줄씩

    def sample_rows(self):
        with open(os.path.join(self.sample, "expenses.csv"), encoding="utf-8") as f:
            return list(csv.reader(f))

    def insert_members(self):
        """연습 명부를 자료 파일에 넣는다(명령을 거치지 않고 연습 명부를 넣는 길)."""
        self.store.load()   # 앞 단계 명령이 저장한 파일을 다시 읽는다
        with open(os.path.join(self.sample, "members.txt"), encoding="utf-8") as f:
            self.store.data["members"] = [{"name": n, "joined": j, "left": None}
                                          for n, j in (line.strip().split(",") for line in f if line.strip())]
        self.store.save()

    def insert_expenses(self):
        """연습 지출을 공통 함수(ledger.insert)로 넣는다(명령을 거치지 않고 연습 지출을 넣는 길)."""
        self.store.load()
        for day, payer, amount, members, memo in self.sample_rows():
            ledger.insert(self.store, day, payer, amount, members.split(";"), memo)
        self.store.save()

    def insert_sample(self):
        self.insert_members()
        self.insert_expenses()


class SampleDataTest(ScenarioCase):
    """0단계: 연습 자료가 시나리오에 쓸 모양으로 만들어지는가."""

    def test_files_and_rows(self):
        for name in ("members.txt", "expenses.csv", "bank_202611.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.sample, name)), name)
        rows = self.sample_rows()
        self.assertEqual(len(rows), 40)
        self.assertTrue(all(START <= r[0] <= END for r in rows))


class FullScenarioTest(ScenarioCase):
    """6장 순서: init → member load → exp import-lines → cat → report → settle → budget import-bank → io.
    명부·지출 넣기는 실제 명령으로만 하고, 실패하면 대신 넣지 않고 테스트가 실패한다.
    그 뒤 단계에서 구현 전 문구가 나오면 적어 두고 다음 단계로 넘어가, 마지막에 건너뛴 단계를 알린다.
    보고서·정산·내보내기의 합계가 모두 기간 합계(period_total)와 같은지 본다."""

    def total(self):
        self.store.load()   # 명령이 저장한 파일을 다시 읽는다
        return queries.period_total(self.store, START, END)

    def test_full_flow(self):
        # init: setUp 이 쓴 설정 파일을 지우고 init 으로 만든 뒤 시나리오 값을 덧붙인다
        os.remove(self.config)
        self.assertEqual(self.cli_ok("init")[0], f"설정 파일을 만들었습니다: {self.config}")
        self.write_config()
        # 명부는 member load 로 넣는다. 구현 전 문구여도 건너뛰지 않고, 0 이 아니면 바로 실패한다
        code, lines, err = self.run_cli("member", "load")
        self.assertEqual(code, 0, f"member load 실패: {err}")
        loaded = "\n".join(lines)
        self.assertIn("추가 6명", loaded)
        self.assertIn("오류 0건", loaded)   # 일부 줄만 실패하는 회귀도 이 단계에서 드러나게
        # 지출도 exp import-lines 로만 넣는다(연습 자료 40건, 잘못된 줄 없음)
        code, lines, err = self.run_cli("exp", "import-lines", os.path.join(self.sample, "expenses.csv"))
        self.assertEqual(code, 0, f"exp import-lines 실패: {err}")
        imported = "\n".join(lines)
        self.assertIn("40건 추가", imported)
        self.assertIn("잘못된 줄 0개", imported)
        total = self.total()
        self.assertEqual(total, sum(int(r[2]) for r in self.sample_rows()))   # 연습 자료 40건 그대로
        self.step("cat", "add", "식비", "--keywords", "저녁", "점심", "김밥", "간식", "음료")
        self.step("cat", "apply")
        self.assertEqual(self.total(), total)   # 다시 분류해도 합계는 그대로
        report = self.step("report", "month", "--month", MONTH)
        if report is not None:
            # 총 지출, 분류별 표·인원별 표의 합계 줄이 모두 기간 합계와 같다
            self.assertIn(f"총 지출: {money.fmt(total)}", report)
            self.assertIn(["합계", "40", money.fmt(total)], [line.split() for line in report])
            self.assertIn(["합계", money.fmt(total)], [line.split() for line in report])
        balance = self.step("settle", "balance", "--month", MONTH)
        if balance is not None:
            # 낸 돈 열의 합 = 기간 합계, 잔액 합계는 0(규약 2 나머지 1원까지 나눈 결과)
            self.assertEqual(balance[-1], "잔액 합계: 0")
            self.assertEqual(sum(money.to_won(line.split()[1]) for line in balance[2:-1]), total)
        self.step("budget", "import-bank", os.path.join(self.sample, "bank_202611.csv"))
        total = self.total()   # 은행 출금이 지출로 들어오면 합계가 바뀐다
        out = self.path("out.csv")
        exported = self.step("io", "export-csv", out, "--month", MONTH)
        if exported is not None:
            self.assertIn(f"합계 {money.fmt(total)}원", exported[-1])
            verify = self.step("io", "verify", out, "--month", MONTH)
            if verify is not None:   # verify 는 불일치여도 종료 코드 0 이므로 문장으로 확인
                self.assertEqual(verify[-1], f"검증 일치: 파일 {money.fmt(total)}원 / 기록 {money.fmt(total)}원")
        if self.skipped:
            self.skipTest("건너뛴 단계: " + " / ".join(self.skipped))


class CategoryTotalsMatchTest(ScenarioCase):
    """분류 단계 합계: cat 명령 결과와 공통 함수(category_totals·period_total)가 같은가."""

    def setUp(self):
        super().setUp()
        self.insert_sample()
        self.cli_ok("cat", "add", "식비", "--keywords", "저녁", "점심", "김밥")
        self.cli_ok("cat", "add", "장소", "--keywords", "대관")
        self.cli_ok("cat", "apply")
        self.store.load()   # cli 가 저장한 파일을 다시 읽는다

    def test_amount_sum_equals_period_total(self):
        totals = queries.category_totals(self.store, START, END)
        # 키워드(저녁·점심·김밥 / 대관)에 맞는 건수·금액, 나머지는 미분류
        self.assertEqual(totals["식비"], {"count": 17, "amount": 821200})
        self.assertEqual(totals["장소"], {"count": 2, "amount": 94500})
        self.assertEqual(totals[UNCATEGORIZED]["count"], 21)
        self.assertEqual(sum(v["amount"] for v in totals.values()),
                         queries.period_total(self.store, START, END))
        self.assertEqual(sum(v["count"] for v in totals.values()), 40)

    def test_uncat_count_matches_totals(self):
        # cat uncat 의 마지막 줄 "미분류 N건" 과 category_totals 의 미분류 건수가 같다(규약 5)
        last = self.cli_ok("cat", "uncat")[-1]
        count = queries.category_totals(self.store, START, END).get(UNCATEGORIZED, {"count": 0})["count"]
        self.assertEqual(last, f"{UNCATEGORIZED} {count}건")


class RuleValuesTest(StoreCase):
    """규약 값이 모든 기능에서 같게 나오는지(역할분담 6장). 명령행으로 넣고, 보고서·정산·내보내기를 비교한다."""

    def setUp(self):
        super().setUp()
        self.store.save()   # 기본 명부(김민수·이서연·박지훈, 2026-09-01 가입)를 파일로
        self.config = self.path("config.json")
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump({"data": self.store.path, "rules": self.cfg["rules"]}, f, ensure_ascii=False)

    def run_cli(self, *argv):
        """(종료 코드, 출력 줄 목록, 오류 문자열). 여러 줄을 한 번에 내는 명령도 한 줄씩 나눈다."""
        lines, err = [], io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["--config", self.config, *argv], out=lines.append)
        return code, "\n".join(lines).splitlines(), err.getvalue()

    def ok(self, *argv):
        code, lines, err = self.run_cli(*argv)
        self.assertEqual(code, 0, f"{' '.join(argv)} 실패: {err}")
        return lines

    def refused(self, reason, *argv):
        """명령이 "오류: 이유" 한 줄과 종료 코드 1 로 거부되는가."""
        code, lines, err = self.run_cli(*argv)
        self.assertEqual((code, lines, err), (1, [], f"오류: {reason}\n"), " ".join(argv))

    def balance(self):
        """settle balance 표 → {이름: (낸 돈, 부담)}. 잔액 합계 0 도 확인한다."""
        lines = self.ok("settle", "balance", "--month", MONTH)
        if lines == ["이 기간에 정산할 지출·송금이 없습니다"]:
            return {}
        self.assertEqual(lines[-1], "잔액 합계: 0")
        return {r[0]: (money.to_won(r[1]), money.to_won(r[2])) for r in (line.split() for line in lines[2:-1])}

    def totals(self):
        """11월 합계를 보고서·정산(낸 돈)·내보내기·공통 함수에서 각각 읽는다."""
        report = next(line for line in self.ok("report", "month", "--month", MONTH) if line.startswith("총 지출: "))
        exported = self.ok("io", "export-csv", self.path("out.csv"), "--month", MONTH)[-1]
        self.store.load()
        return (money.to_won(report.split(": ")[1]), sum(paid for paid, _ in self.balance().values()),
                money.to_won(exported.split("합계 ")[1].split("원")[0]), queries.period_total(self.store, START, END))

    def test_half_up_rounding(self):
        # 손으로 고친 자료의 소수 금액: 건마다 사사오입(1000.5 → 1001, 2000.5 → 2001)한 뒤 더한다(규약 1)
        for eid, (payer, amount) in enumerate((("김민수", 1000.5), ("이서연", 2000.5)), 1):
            self.store.data["expenses"].append({"id": eid, "date": "2026-11-10", "payer": payer, "amount": amount,
                                                "members": ["김민수", "이서연"], "category": None, "memo": ""})
        self.store.save()
        self.assertEqual(self.totals(), (3002, 3002, 3002, 3002))

    def test_remainder_one_won(self):
        # 10,000원을 3명이 나누면 1원이 남고, 낸 사람(참여자)인 이서연이 먼저 받는다(규약 2)
        self.ok("exp", "add", "2026-11-10", "이서연", "10000", "김민수;이서연;박지훈")
        shares = {name: share for name, (_, share) in self.balance().items()}
        self.assertEqual(shares, money.split(10000, ["김민수", "이서연", "박지훈"], "이서연"))
        self.assertEqual(shares, {"김민수": 3333, "이서연": 3334, "박지훈": 3333})

    def test_period_ends_included(self):
        # 11-01·11-30 당일은 11월에 들어가고, 10-31·12-01 은 빠진다(규약 3)
        for day, amount in (("2026-10-31", 1000), ("2026-11-01", 2000), ("2026-11-30", 4000), ("2026-12-01", 8000)):
            self.ok("exp", "add", day, "김민수", str(amount), "김민수;이서연")
        self.assertEqual(self.totals(), (6000, 6000, 6000, 6000))

    def test_member_left_day(self):
        # 탈퇴일 당일까지 회원: 그날 지출에는 참여자로 들어가고 다음 날부터 거부(규약 4)
        self.ok("member", "leave", "박지훈", "2026-11-15")
        self.ok("exp", "add", "2026-11-15", "김민수", "9000", "김민수;박지훈")
        self.refused("그날 회원이 아닙니다: 박지훈 (2026-11-16)", "exp", "add", "2026-11-16", "김민수", "9000", "김민수;박지훈")
        self.assertEqual(self.balance(), {"김민수": (9000, 4500), "박지훈": (0, 4500)})

    def test_locked_period(self):
        # 확정한 11월(끝일 11-30 포함)의 지출은 추가·수정·삭제·분류 지정·옮기기가 모두 막히고 다시 분류도 건너뜀(규약 6)
        self.ok("exp", "add", "2026-11-30", "김민수", "3000", "김민수;이서연", "--memo", "저녁")
        self.ok("exp", "add", "2026-12-01", "김민수", "3000", "김민수;이서연", "--memo", "저녁")
        self.ok("settle", "lock", "--month", MONTH)
        reason = "정산이 확정된 기간입니다: 2026-11-30"
        for argv in (("exp", "add", "2026-11-30", "김민수", "3000", "김민수;이서연"), ("exp", "edit", "1", "--amount", "5000"),
                     ("exp", "delete", "1"), ("cat", "set", "1", "식비"), ("exp", "edit", "2", "--date", "2026-11-30")):
            with self.subTest(argv=argv):
                self.refused(reason, *argv)
        self.ok("cat", "add", "식비", "--keywords", "저녁")
        self.assertEqual(self.ok("cat", "apply"), ["2번: 미분류 → 식비", "1건을 다시 분류했습니다"])
        self.store.load()
        self.assertEqual([(e["amount"], e["category"], e.get("deleted", False)) for e in self.store.data["expenses"]],
                         [(3000, None, False), (3000, "식비", False)])

    def test_deleted_excluded(self):
        # 삭제 표시된 지출은 보고서·정산·내보내기·미분류 목록에서 모두 빠진다(규약 6-1)
        self.ok("exp", "add", "2026-11-10", "김민수", "5000", "김민수;이서연")
        self.ok("exp", "add", "2026-11-11", "이서연", "7000", "김민수;이서연")
        self.ok("exp", "delete", "1")
        self.assertEqual(self.totals(), (7000, 7000, 7000, 7000))
        self.assertEqual(self.ok("cat", "uncat")[-1], f"{UNCATEGORIZED} 1건")


if __name__ == "__main__":
    unittest.main()
