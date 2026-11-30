"""기능 4. 정산.

이 기능을 구현하려면 아래 공통 함수를 이 기능 담당자가 채운다(공통 모듈 병합 요청으로).
  - common/money.py split 의 비율 분배 부분(공용: 기능 5의 회비 차감)
  - common/queries.py expense_shares, member_shares — 지출별·사람별 부담액(공용: 기능 5)
  - common/queries.py is_locked — 확정 기간인가(공용: 기능 1·6)

이 기능에 필요한 자료 항목은 common/store.py 의 EMPTY 에 이 기능 담당자가 추가한다.
  - 사람별 비율(weights)
  - 송금 기록(transfers 목록)
  - 확정 기간(locks 목록)
  - 반복 지출(recurring 목록)

아래 함수의 이름과 인자는 바꾸지 않는다(인수 테스트와 채점이 이 이름으로 실행된다).
필요하면 함수를 더 만들어도 된다. 다른 기능 파일은 불러 쓰지 않는다.
"""

import copy
import datetime as dt

from ..common import dates, ledger, money
from ..common.queries import expense_shares, expenses_in, is_locked, member_shares, person_paid


def _transfers_in(store, start, end):
    """추가 함수: 기간 안의 송금 기록 [(보낸 사람, 받은 사람, 원)]. "transfers": null 이나 키가 없으면 빈 목록.

    locks·recurring 처럼 기간과 상관없이 모든 기록을 먼저 검사한다. 깨진 기록이 있으면
    "자료 파일의 N번째 송금 기록이 잘못되었습니다: 이유" ValueError.
    """
    items = store.data.get("transfers")
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError("자료 파일의 transfers 형식이 잘못되었습니다")
    checked = []
    for i, t in enumerate(items, 1):
        try:
            if not isinstance(t, dict):
                raise ValueError("항목이 사전(dict)이 아닙니다")
            if not all(k in t for k in ("date", "from", "to", "amount")):
                raise ValueError("date·from·to·amount 가 있어야 합니다")
            day = dates.parse(t["date"])
            frm, to = t["from"], t["to"]
            for name in (frm, to):
                if not isinstance(name, str) or not name.strip():
                    raise ValueError(f"이름이 잘못되었습니다: {name!r}")
            if frm == to:
                raise ValueError(f"보낸 사람과 받은 사람이 같습니다: {frm}")
            try:
                won = money.to_won(t["amount"])
            except (ArithmeticError, ValueError):   # "Infinity"·"NaN" 도 같은 한국어 문구로
                raise ValueError(f"금액 형식이 잘못되었습니다: {t['amount']}") from None
            if won <= 0:
                raise ValueError(f"송금액은 0원보다 커야 합니다: {won}")
        except ValueError as exc:
            raise ValueError(f"자료 파일의 {i}번째 송금 기록이 잘못되었습니다: {exc}") from None
        checked.append((day, frm, to, won))
    return [(frm, to, won) for day, frm, to, won in checked if dates.in_period(day, start, end)]


def _ordered(store, names):
    """추가 함수: 명부 순서대로, 명부에 없는 이름은 그 뒤에 가나다순."""
    roster = [m.get("name") for m in store.data.get("members") or [] if isinstance(m, dict)]
    first = [n for n in roster if n in names]
    return first + sorted(n for n in names if n not in first)


def balances(store, start, end):
    """사람마다 낸 돈, 부담할 돈, 이미 보낸·받은 송금, 잔액.
    잔액 = 낸 돈 - 부담할 돈 + 보낸 송금 - 받은 송금. 양수면 받을 돈, 음수면 보낼 돈.

    돌려주는 값: {이름: {"paid", "owed", "sent", "received", "balance"}} (모두 원 단위 int).
    기간(양 끝 포함) 안에 낸 사람·부담한 사람·송금한 사람만 들어가고, 순서는 명부 순서다.
    삭제 표시된 지출은 빠진다(규약 6-1). 부담은 지출마다 money.split 으로 나눈 값의 합(member_shares).
    """
    start, end = dates.parse(start), dates.parse(end)
    if start > end:
        raise ValueError(f"기간이 잘못되었습니다(시작일이 끝일보다 늦음): {dates.fmt(start)} ~ {dates.fmt(end)}")
    owed = member_shares(store, start, end)   # 먼저: 깨진 지출을 "N번 지출을 나눌 수 없습니다" 로 알린다(규격 3-9)
    paid = person_paid(store, start, end)
    sent, received = {}, {}
    for frm, to, won in _transfers_in(store, start, end):
        sent[frm] = sent.get(frm, 0) + won
        received[to] = received.get(to, 0) + won
    rows = {}
    for name in _ordered(store, set(paid) | set(owed) | set(sent) | set(received)):
        row = {"paid": paid.get(name, 0), "owed": owed.get(name, 0),
               "sent": sent.get(name, 0), "received": received.get(name, 0)}
        row["balance"] = row["paid"] - row["owed"] + row["sent"] - row["received"]
        rows[name] = row
    return rows


def balance_sum(rows):
    """모든 사람 잔액의 합. 규칙대로라면 항상 0이다."""
    return sum(row["balance"] for row in rows.values())


def _row_balance(name, row):
    """추가 함수: balances 한 줄의 잔액(원 단위 int). 깨져 있으면 이유를 담은 ValueError (규격 0장 오류 약속)."""
    try:
        balance = row["balance"]
    except (KeyError, TypeError):
        raise ValueError(f"{name}의 잔액이 없습니다: {row!r}") from None
    if type(balance) is not int:
        raise ValueError(f"{name}의 잔액이 원 단위 정수가 아닙니다: {balance!r}")
    return balance


def minimal_transfers(rows):
    """송금 횟수를 줄인 '누가 누구에게 얼마' 목록. 가장 많이 보낼 사람이 가장 많이 받을 사람에게 보내는 방식.

    rows: balances 의 결과({이름: {"balance": 원, ...}}).
    돌려주는 값: [(보낼 사람, 받을 사람, 원)] — 보내는 순서대로. 다 보내면 모든 잔액이 0 이 되고, 송금은 사람 수 - 1 번 이하.
    금액이 같으면 rows 순서(명부 순서)가 앞인 사람부터. 잔액 합이 0 이 아니면 ValueError(나눌 수 없음).
    """
    debtors, creditors = [], []   # [남은 금액, rows 안 순서, 이름]
    for i, (name, row) in enumerate(rows.items()):
        balance = _row_balance(name, row)
        if balance < 0:
            debtors.append([-balance, i, name])
        elif balance > 0:
            creditors.append([balance, i, name])
    total = sum(c[0] for c in creditors) - sum(d[0] for d in debtors)
    if total != 0:
        raise ValueError(f"잔액 합이 0이 아니라 송금 목록을 만들 수 없습니다: {money.fmt(total)}원")
    out = []
    while debtors and creditors:
        debtors.sort(key=lambda x: (-x[0], x[1]))
        creditors.sort(key=lambda x: (-x[0], x[1]))
        give, take = debtors[0], creditors[0]
        won = min(give[0], take[0])
        out.append((give[2], take[2], won))
        give[0] -= won
        take[0] -= won
        if give[0] == 0:
            debtors.pop(0)
        if take[0] == 0:
            creditors.pop(0)
    return out


def record_transfer(store, date, frm, to, amount):
    """이미 보낸 송금을 기록한다(부분 정산).

    frm 이 to 에게 amount 원을 보냈다. 금액은 원 단위 사사오입(규약 1), 0원 이하는 거부.
    두 사람 모두 명부에 있어야 한다. 그날 회원인지(가입일·탈퇴일)는 보지 않는다: 규약 4·6-2 는 지출의 낸 사람·참여자에
    대한 규칙이고, 탈퇴한 사람도 탈퇴 뒤에 남은 잔액을 갚거나 돌려받는 송금을 기록할 수 있어야 한다.
    송금은 송금 날짜가 든 기간의 잔액에 반영된다. 같은 사람끼리는 거부.
    정산이 확정된 기간의 날짜면 거부한다: 송금도 그 기간의 잔액을 바꾸기 때문이다(규약 6 의 취지).
    store.data["transfers"] 에 {"date", "from", "to", "amount"} 를 덧붙이고 그 기록을 돌려준다. 저장하지 않는다.
    """
    day = dates.fmt(date)
    for name in (frm, to):
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"이름이 잘못되었습니다: {name!r}")
    if frm == to:
        raise ValueError(f"보낸 사람과 받은 사람이 같습니다: {frm}")
    try:
        won = money.to_won(amount)
    except (ArithmeticError, ValueError):   # "Infinity"·"NaN" 은 Decimal 오류나 영어 메시지가 나온다
        raise ValueError(f"금액 형식이 잘못되었습니다: {amount}") from None
    if won <= 0:
        raise ValueError(f"송금액은 0원보다 커야 합니다: {won}")
    for name in (frm, to):
        if store.member(name) is None:
            raise ValueError(f"명부에 없는 사람입니다: {name}")
    if is_locked(store, day):
        raise ValueError(f"정산이 확정된 기간입니다: {day}")
    _transfers_in(store, dt.date.min, dt.date.max)   # 이미 있는 기록 전체 형식 검사(깨졌으면 덧붙이지 않음)
    items = store.data.get("transfers") or []          # 옛 자료의 "transfers": null 은 빈 목록
    t = {"date": day, "from": frm, "to": to, "amount": won}
    store.data["transfers"] = items + [t]
    return t


def _same_lock(item, start, end):
    """추가 함수: locks 항목이 start~end 와 같은 기간인가. 깨진 항목은 KeyError·TypeError 대신 ValueError.
    (queries.is_locked 가 형식 검사를 하지 않는 판이어도 lock_period 가 트레이스백을 내지 않게)"""
    if not isinstance(item, dict):
        raise ValueError(f"자료 파일의 확정 기간이 잘못되었습니다: {item!r}")
    return dates.parse(item.get("start")) == start and dates.parse(item.get("end")) == end


def lock_period(store, start, end):
    """정산을 확정한다. 이 기간의 지출은 더 이상 추가·수정·삭제할 수 없다.

    규약 6: 잔액 합이 0 이 아니면 확정하지 않는다(ValueError). 확정 기간은 양 끝 포함으로
    store.data["locks"] 에 {"start", "end"}("YYYY-MM-DD")를 더하고, 확정 뒤에는 queries.is_locked 가 막는다.
    이미 확정된 기간과 겹쳐도 된다(겹친 날은 이미 막혀 있으므로). 같은 기간이 이미 있으면 다시 더하지 않는다.
    시작일 > 끝일이면 ValueError. 돌려주는 값: 확정 기간(dict). 저장은 하지 않는다.
    """
    start, end = dates.parse(start), dates.parse(end)
    if start > end:
        raise ValueError(f"기간이 잘못되었습니다(시작일이 끝일보다 늦음): {dates.fmt(start)} ~ {dates.fmt(end)}")
    is_locked(store, start)   # 이미 있는 locks 의 형식을 검사한다(목록 아님·깨진 항목이면 ValueError)
    locks = store.data.get("locks") or []
    if not isinstance(locks, list):   # is_locked 가 형식 검사를 하지 않는 판이어도 같은 문구로
        raise ValueError("자료 파일의 locks 형식이 잘못되었습니다")
    same = [_same_lock(x, start, end) for x in locks]   # 모든 항목을 먼저 검사(앞에서 멈추지 않게)
    lock = {"start": dates.fmt(start), "end": dates.fmt(end)}
    if any(same):
        return lock   # 같은 기간을 다시 확정해도 오류 없이 그대로
    total = balance_sum(balances(store, start, end))
    if total != 0:
        raise ValueError(f"잔액 합이 0이 아니라 확정할 수 없습니다: {money.fmt(total)}원")
    store.data["locks"] = locks + [lock]
    return lock


def statement(store, start, end, person):
    """정산 내역서: 그 사람이 어떤 지출에 얼마를 부담했는지. [(날짜, 번호, 메모, 지출 금액, 내 부담액)]

    기간(양 끝 포함) 안에서 person 이 참여자인 지출만, 날짜·번호 순(queries.expenses_in). 삭제 표시된 지출은 빠진다.
    내 부담액은 expense_shares(money.split) 값이라 합하면 balances 의 owed 와 같다. 낸 사람이어도 참여자가 아니면 없다.
    명부에 없는 사람이거나 시작일이 끝일보다 늦으면 ValueError.
    """
    start, end = dates.parse(start), dates.parse(end)
    if start > end:
        raise ValueError(f"기간이 잘못되었습니다(시작일이 끝일보다 늦음): {dates.fmt(start)} ~ {dates.fmt(end)}")
    if not isinstance(person, str) or store.member(person) is None:
        raise ValueError(f"명부에 없는 사람입니다: {person}")
    rows = []
    for e in expenses_in(store, start, end):
        try:   # 깨진 지출은 member_shares(규격 3-9)와 같은 문구로 안내
            shares = expense_shares(e)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{e.get('id')}번 지출을 나눌 수 없습니다: {exc}") from None
        if person in shares:
            memo = e.get("memo")
            rows.append((e["date"], e["id"], "" if memo is None else str(memo), money.to_won(e["amount"]),
                         shares[person]))
    return rows


def exclude_member(store, eid, name):
    """특정 지출에서 특정 사람을 뺀다(그 사람 몫을 남은 사람이 나눈다).

    참여자(members)와 비율(weights)에서 name 을 빼면, 부담은 money.split 이 남은 참여자에게 다시 나눈다(규약 2).
    낸 사람은 그대로다(낸 사람이 참여자일 필요는 없다, 규약 6-2). 지출 변경이므로 history 에 "exclude" 로
    바꾸기 전과 뒤를 남긴다(규약 7, 규격 history 행). 이력을 먼저 남겨 실패하면 지출도 그대로다. 저장하지 않는다.
    거부: 없는 지출, 삭제된 지출, 확정 기간의 지출(규약 6), 참여자가 아닌 사람, 남는 참여자가 없을 때.
    돌려주는 값: 바뀐 지출(dict).
    """
    if isinstance(eid, bool):
        raise ValueError(f"지출 번호가 잘못되었습니다: {eid!r}")
    try:
        eid = int(str(eid).strip())
    except ValueError:
        raise ValueError(f"지출 번호가 잘못되었습니다: {eid!r}") from None
    e = store.get_expense(eid)
    if e.get("deleted"):
        raise ValueError(f"삭제된 지출입니다: {eid}번 (되살린 뒤 고치세요)")
    try:
        locked = is_locked(store, e.get("date"))   # 날짜가 없으면 parse 가 ValueError
    except ValueError as exc:   # 날짜·locks 가 깨졌으면 잠기지 않은 것으로 넘기지 않는다
        raise ValueError(f"{eid}번 지출: {exc}") from None
    if locked:
        raise ValueError(f"정산이 확정된 기간입니다: {dates.fmt(e.get('date'))}")
    members = e.get("members")
    if not isinstance(members, list) or name not in members:
        raise ValueError(f"{eid}번 지출의 참여자가 아닙니다: {name}")
    rest = [m for m in members if m != name]
    if not rest:
        raise ValueError(f"{eid}번 지출의 참여자가 {name} 한 명뿐이라 뺄 수 없습니다")
    weights = e.get("weights")
    if weights is not None and not isinstance(weights, dict):
        raise ValueError(f"{eid}번 지출의 비율 형식이 잘못되었습니다: {weights!r}")
    after = dict(e, members=rest,
                 weights=None if weights is None else {k: v for k, v in weights.items() if k != name})
    try:   # 바꾼 뒤에도 나눌 수 있는지 먼저 본다(금액·비율이 깨졌으면 아무것도 바꾸지 않음). 문구는 member_shares 와 같게
        expense_shares(after)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{eid}번 지출을 나눌 수 없습니다: {exc}") from None
    store.record("exclude", eid, e, after)   # 이력 먼저(실패하면 지출도 그대로)
    e["members"], e["weights"] = after["members"], after["weights"]
    return e


def compare(old_rows, new_rows):
    """이전 정산과 비교: {이름: (이전 잔액, 지금 잔액, 차이)}

    old_rows·new_rows: balances 의 결과. 차이 = 지금 잔액 − 이전 잔액(원 단위 int).
    한쪽 정산에만 있는 사람은 다른 쪽 잔액을 0 으로 본다. 순서: 이전 정산 순서, 그 뒤에 지금 정산에만 있는 사람.
    정산 결과가 사전이 아니거나 잔액이 없는·정수가 아닌 줄이 있으면 ValueError.
    """
    for rows in (old_rows, new_rows):
        if not isinstance(rows, dict):
            raise ValueError(f"정산 결과 형식이 잘못되었습니다: {rows!r}")
    out = {}
    for name in list(old_rows) + [n for n in new_rows if n not in old_rows]:
        old = _row_balance(name, old_rows[name]) if name in old_rows else 0
        new = _row_balance(name, new_rows[name]) if name in new_rows else 0
        out[name] = (old, new, new - old)
    return out


def _month_text(ym):
    return f"{ym[0]:04d}-{ym[1]:02d}"


def _check_day(day):
    if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 31:
        raise ValueError(f"반복 날짜는 1~31 정수여야 합니다: {day!r}")
    return day


def _occurrence(day, ym):
    """그달의 반복 날짜. 그달에 없는 날(31일, 2월 29·30일 등)은 말일로."""
    return dt.date(ym[0], ym[1], min(day, dates.days_in_month(*ym)))


def _recurring_items(store):
    """추가 함수: recurring 목록을 검사해 돌려준다. null·키 없음은 빈 목록. 깨진 항목이 있으면 하나도 쓰지 않고 ValueError."""
    items = store.data.get("recurring")
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError("자료 파일의 recurring 형식이 잘못되었습니다")
    for i, r in enumerate(items, 1):
        try:
            if not isinstance(r, dict):
                raise ValueError("항목이 사전(dict)이 아닙니다")
            rid = r["id"]
            if isinstance(rid, bool) or not isinstance(rid, int):
                raise ValueError(f"id 가 정수가 아닙니다: {rid!r}")
            _check_day(r["day"])
            dates.parse_month(r["start"])
            r["amount"]   # 금액·이름은 만들 때 ledger.insert 가 검사한다. 여기서는 있는지·모양만
            if not isinstance(r["payer"], str) or not isinstance(r["members"], list):
                raise ValueError(f"낸 사람은 문자열, 참여자는 목록이어야 합니다: {r['payer']!r}, {r['members']!r}")
            if r.get("category") is not None and not isinstance(r["category"], str):
                raise ValueError(f"분류는 문자열 또는 null 이어야 합니다: {r['category']!r}")
            made = r.get("made") or []
            if not isinstance(made, list):
                raise ValueError(f"made 가 목록이 아닙니다: {made!r}")
            for m in made:
                dates.parse_month(m)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"자료 파일의 {i}번째 반복 지출이 잘못되었습니다: {exc}") from None
    return items


def add_recurring(store, day, payer, amount, members, memo, start_month):
    """매달 day 일의 반복 지출을 등록한다(start_month 달부터). 지출은 run_recurring 이 만든다. 저장하지 않는다.

    낸 사람·참여자·금액은 첫 달의 반복 날짜 기준으로 ledger.validate 와 같게 검사한다(규약 1·4·6-2).
    분류는 받지 않으므로 None(미분류). 돌려주는 값: 등록한 반복 지출(dict).
    """
    _check_day(day)
    if isinstance(start_month, tuple) and len(start_month) == 2 and all(type(x) is int for x in start_month):
        start_month = "%d-%d" % start_month   # 규격 0장: 달은 "YYYY-MM" 또는 (연, 월)
    ym = dates.parse_month(start_month)
    _, won = ledger.validate(store, _occurrence(day, ym), payer, amount, members)
    items = _recurring_items(store)
    r = {
        "id": max((x["id"] for x in items), default=0) + 1,
        "day": day,
        "payer": payer,
        "amount": won,
        "members": list(members),
        "memo": str(memo) if memo is not None else "",
        "category": None,
        "start": _month_text(ym),
        "made": [],
    }
    store.data["recurring"] = items + [r]
    return r


def run_recurring_report(store, until):
    """추가 함수: run_recurring 의 본체. (만든 지출 목록, 건너뛴 달 [(반복 id, "YYYY-MM", 이유)]) 를 돌려준다.

    각 반복 지출의 start 달부터 until 의 달까지, made 에 없는 달마다 반복 날짜(없으면 말일)에 지출을 만든다.
    반복 날짜가 until 보다 뒤인 달은 아직 만들지 않는다(다음에 만듦). 날짜 순서대로 만들어 지출 번호도 날짜 순이다.
    ledger.insert 가 거부한 달(정산 확정 기간, 그날 회원이 아님 등)은 만들지 않고 made 에도 넣지 않은 채 건너뛴다.
    자료 파일의 recurring·locks 형식이 깨졌으면 하나도 만들지 않고 ValueError.
    """
    until = dates.parse(until)
    is_locked(store, until)   # locks 형식을 먼저 검사: 깨졌으면 "건너뜀" 으로 넘기지 않고 다른 명령처럼 오류로 멈춘다
    last = (until.year, until.month)
    jobs = []
    for r in _recurring_items(store):
        start = dates.parse_month(r["start"])
        if start > last:
            continue
        made = {_month_text(dates.parse_month(m)) for m in (r.get("made") or [])}
        for ym in dates.months_between(start, last):
            if _month_text(ym) not in made and _occurrence(r["day"], ym) <= until:
                jobs.append((ym, r))
    jobs.sort(key=lambda job: _occurrence(job[1]["day"], job[0]))   # 같은 날이면 목록 순서 그대로(안정 정렬)
    created, skipped = [], []
    for ym, r in jobs:
        try:
            e = ledger.insert(store, _occurrence(r["day"], ym), r["payer"], r["amount"], r["members"],
                              r.get("memo", ""), category=r.get("category"), recurring_id=r["id"],
                              action="recurring")
        except ValueError as exc:
            skipped.append((r["id"], _month_text(ym), str(exc)))
            continue
        r["made"] = list(r.get("made") or []) + [_month_text(ym)]
        created.append(e)
    return created, skipped


def run_recurring(store, until):
    """until 날짜까지 아직 만들지 않은 반복 지출을 만든다. 달 말일보다 큰 날은 말일로. 돌려주는 값: 만든 지출 목록."""
    return run_recurring_report(store, until)[0]
