"""기능 6. 가져오기·내보내기.

이 기능을 구현하려면 아래 공통 함수를 이 기능 담당자가 채운다(공통 모듈 병합 요청으로).
  - common/ledger.py duplicates — 같은 날·같은 사람·같은 금액 지출 찾기(공용: 기능 1)
  - common/dates.py month_key — 날짜의 달 이름(공용: 기능 3)
  - common/queries.py period_total — 기간 합계(공용: 기능 3·5)
  - common/csvio.py detect_encoding, read_csv_rows — 인코딩 판별과 CSV 읽기(공용: 기능 5의 은행 거래내역 가져오기)

아래 함수의 이름과 인자는 바꾸지 않는다(인수 테스트와 채점이 이 이름으로 실행된다).
필요하면 함수를 더 만들어도 된다. 다른 기능 파일은 불러 쓰지 않는다.
"""

import csv
import copy
import json
import os
from ..common import dates, ledger, money  # noqa: F401
from ..common.csvio import detect_encoding, read_csv_rows  # noqa: F401
from ..common.queries import active_members, category_of, expenses_in  # noqa: F401
from ..common.rules import UNCATEGORIZED

EXPORT_FIELDS = ("id", "date", "payer", "amount", "category", "members", "weights", "memo")


def _select_expenses(store, start=None, end=None, category=None):
    """조건(기간·분류)에 맞는 유효 지출 목록을 고른다. 논리 삭제는 제외한다."""
    if start is not None or end is not None:
        if start is None or end is None:
            raise ValueError("시작일과 끝일을 함께 지정해야 합니다")
        items = expenses_in(store, start, end)
    else:
        items = [copy.deepcopy(e) for e in store.data.get("expenses", []) if not e.get("deleted")]

    if category is not None:
        target = category.strip()
        if not target:
            raise ValueError("분류 이름은 비어 있을 수 없습니다")
        items = [e for e in items if category_of(e) == target]
    return items


def _format_weights(weights):
    if not weights:
        return ""
    return ",".join(f"{name}:{ratio}" for name, ratio in weights.items())


def export_csv(store, path, start=None, end=None, category=None):
    """CSV 로 내보낸다(엑셀에서 한글이 깨지지 않게 UTF-8 BOM). 돌려주는 값: (건수, 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    total = sum(money.to_won(e["amount"]) for e in items)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=EXPORT_FIELDS)
        writer.writeheader()
        for e in items:
            writer.writerow({
                "id": e["id"],
                "date": dates.fmt(e["date"]),
                "payer": e["payer"],
                "amount": money.to_won(e["amount"]),
                "category": category_of(e),
                "members": ",".join(e.get("members", [])),
                "weights": _format_weights(e.get("weights")),
                "memo": e.get("memo", ""),
            })
    return len(items), total


def export_json(store, path, start=None, end=None, category=None):
    """JSON 으로 내보낸다. 돌려주는 값: (건수, 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    total = sum(money.to_won(e["amount"]) for e in items)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    return len(items), total


def file_total(path):
    """내보낸 파일의 금액 합계와 건수."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"파일이 없습니다: {path}")
    _, ext = os.path.splitext(path)
    if ext.lower() == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            rows = data.get("expenses", [])
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError(f"지원하지 않는 JSON 형식입니다: {path}")
        valid = [r for r in rows if not r.get("deleted")]
        return sum(money.to_won(r["amount"]) for r in valid), len(valid)

    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "amount" not in reader.fieldnames:
            raise ValueError(f"금액(amount) 열이 없습니다: {path}")
        rows = list(reader)
    return sum(money.to_won(r["amount"]) for r in rows), len(rows)


def verify_export(store, path, start=None, end=None, category=None):
    """내보낸 파일 합계가 원래 기록 합계와 같은가. 돌려주는 값: (같은가, 파일 합계, 기록 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    expected_total = sum(money.to_won(e["amount"]) for e in items)
    exported_total, _ = file_total(path)
    return exported_total == expected_total, exported_total, expected_total


def _normalize_weights_map(raw_weights):
    if not raw_weights:
        return ()
    if isinstance(raw_weights, dict):
        return tuple(sorted((str(k).strip(), int(v)) for k, v in raw_weights.items()))
    if isinstance(raw_weights, str):
        pairs = []
        for token in raw_weights.split(","):
            part = token.strip()
            if not part:
                continue
            if ":" not in part:
                raise ValueError(f"비율 형식이 잘못되었습니다: {part}")
            name, ratio = part.split(":", 1)
            pairs.append((name.strip(), int(ratio.strip())))
        return tuple(sorted(pairs))
    raise ValueError("지원하지 않는 비율 형식입니다")


def _normalize_record(record):
    eid = int(record["id"])
    day = dates.fmt(record["date"])
    payer = str(record["payer"]).strip()
    won = money.to_won(record["amount"])
    cat = category_of(record)
    raw_members = record.get("members", [])
    if isinstance(raw_members, str):
        members = tuple(m.strip() for m in raw_members.split(",") if m.strip())
    else:
        members = tuple(str(m).strip() for m in raw_members)
    weights = _normalize_weights_map(record.get("weights"))
    memo = str(record.get("memo") or "").strip()
    return (eid, day, payer, won, cat, members, weights, memo)


def _read_exported_records(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"파일이 없습니다: {path}")
    _, ext = os.path.splitext(path)
    if ext.lower() == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            rows = data.get("expenses", [])
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError(f"지원하지 않는 JSON 형식입니다: {path}")
        return [r for r in rows if not r.get("deleted")]

    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"CSV 머리글이 없습니다: {path}")
        return list(reader)


def roundtrip_check(store, path, start=None, end=None, category=None):
    """내보낸 파일을 다시 읽어 원래 기록과 똑같은지 대조. 다른 번호 목록을 돌려준다(비어 있으면 같음)."""
    expected_items = _select_expenses(store, start=start, end=end, category=category)
    exported_rows = _read_exported_records(path)

    expected_by_id = {}
    for item in expected_items:
        norm = _normalize_record(item)
        expected_by_id[norm[0]] = norm

    diff_ids = set()
    seen_ids = set()
    for row in exported_rows:
        try:
            norm = _normalize_record(row)
        except (KeyError, TypeError, ValueError):
            raw_id = row.get("id") if isinstance(row, dict) else None
            if raw_id is not None and str(raw_id).strip().isdigit():
                diff_ids.add(int(str(raw_id).strip()))
            else:
                diff_ids.update(expected_by_id.keys())
            continue
        eid = norm[0]
        if eid in seen_ids:
            diff_ids.add(eid)
        seen_ids.add(eid)
        if eid not in expected_by_id or expected_by_id[eid] != norm:
            diff_ids.add(eid)

    for eid in expected_by_id:
        if eid not in seen_ids:
            diff_ids.add(eid)

    return sorted(diff_ids)


def import_csv(store, path, mapping=None, encoding=None, preview=False):
    """CSV 지출을 가져온다. 돌려주는 값: {"encoding", "added": [번호], "duplicates": [줄 번호], "errors": [(줄 번호, 오류)]}
    preview=True 면 실제로 넣지 않고 검사만 한다. 이때 added 에는 들어갈 줄 번호가 담긴다."""
    raise NotImplementedError("이 함수를 구현한다")


def backup_all(store, path):
    raise NotImplementedError("이 함수를 구현한다")


def restore_all(store, path):
    raise NotImplementedError("이 함수를 구현한다")


def merge(store, other_path):
    """다른 모임 자료(백업 파일)의 회원·지출을 합친다. 지출 번호는 새로 매긴다. 돌려주는 값: 합친 지출 수"""
    raise NotImplementedError("이 함수를 구현한다")
"""기능 6. 가져오기·내보내기.

이 기능을 구현하려면 아래 공통 함수를 이 기능 담당자가 채운다(공통 모듈 병합 요청으로).
  - common/ledger.py duplicates — 같은 날·같은 사람·같은 금액 지출 찾기(공용: 기능 1)
  - common/dates.py month_key — 날짜의 달 이름(공용: 기능 3)
  - common/queries.py period_total — 기간 합계(공용: 기능 3·5)
  - common/csvio.py detect_encoding, read_csv_rows — 인코딩 판별과 CSV 읽기(공용: 기능 5의 은행 거래내역 가져오기)

아래 함수의 이름과 인자는 바꾸지 않는다(인수 테스트와 채점이 이 이름으로 실행된다).
필요하면 함수를 더 만들어도 된다. 다른 기능 파일은 불러 쓰지 않는다.
"""

import csv
import copy
import json
import os
from ..common import dates, ledger, money  # noqa: F401
from ..common.csvio import detect_encoding, read_csv_rows  # noqa: F401
from ..common.queries import active_members, category_of, expenses_in  # noqa: F401
from ..common.rules import UNCATEGORIZED

EXPORT_FIELDS = ("id", "date", "payer", "amount", "category", "members", "weights", "memo")
RECORD_REQUIRED_FIELDS = ("id", "date", "payer", "amount")


def _select_expenses(store, start=None, end=None, category=None):
    """조건(기간·분류)에 맞는 유효 지출 목록을 고른다. 논리 삭제는 제외한다."""
    if start is not None or end is not None:
        if start is None or end is None:
            raise ValueError("시작일과 끝일을 함께 지정해야 합니다")
        items = expenses_in(store, start, end)
    else:
        items = [copy.deepcopy(e) for e in store.data.get("expenses", []) if not e.get("deleted")]

    if category is not None:
        target = category.strip()
        if not target:
            raise ValueError("분류 이름은 비어 있을 수 없습니다")
        items = [e for e in items if category_of(e) == target]
    return items


def _format_weights(weights):
    if not weights:
        return ""
    return ",".join(f"{name}:{ratio}" for name, ratio in weights.items())


def export_csv(store, path, start=None, end=None, category=None):
    """CSV 로 내보낸다(엑셀에서 한글이 깨지지 않게 UTF-8 BOM). 돌려주는 값: (건수, 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    total = sum(money.to_won(e["amount"]) for e in items)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=EXPORT_FIELDS)
        writer.writeheader()
        for e in items:
            writer.writerow({
                "id": e["id"],
                "date": dates.fmt(e["date"]),
                "payer": e["payer"],
                "amount": money.to_won(e["amount"]),
                "category": category_of(e),
                "members": ",".join(e.get("members", [])),
                "weights": _format_weights(e.get("weights")),
                "memo": e.get("memo", ""),
            })
    return len(items), total


def export_json(store, path, start=None, end=None, category=None):
    """JSON 으로 내보낸다. 돌려주는 값: (건수, 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    total = sum(money.to_won(e["amount"]) for e in items)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    return len(items), total


def _read_exported_records(path, required_fields=RECORD_REQUIRED_FIELDS):
    if not os.path.exists(path):
        raise FileNotFoundError(f"파일이 없습니다: {path}")
    _, ext = os.path.splitext(path)
    if ext.lower() == ".json":
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"내보낸 JSON 파일 형식이 잘못되었습니다: {path}") from exc
        if isinstance(data, dict):
            rows = data.get("expenses")
            if not isinstance(rows, list):
                raise ValueError(f"지원하지 않는 JSON 형식입니다: {path}")
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError(f"지원하지 않는 JSON 형식입니다: {path}")
        if any(not isinstance(r, dict) for r in rows):
            raise ValueError(f"JSON 항목은 딕셔너리여야 합니다: {path}")
        return [r for r in rows if not r.get("deleted")]

    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError(f"CSV 머리글이 없습니다: {path}")
            missing = [col for col in required_fields if col not in reader.fieldnames]
            if missing:
                raise ValueError(f"필수 열이 없습니다({', '.join(missing)}): {path}")
            rows = list(reader)
    except UnicodeDecodeError as exc:
        raise ValueError(f"파일의 글자 인코딩을 읽을 수 없습니다: {path}") from exc
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        raise ValueError(f"CSV 열 개수가 머리글과 다릅니다: {path}")
    return rows


def file_total(path):
    """내보낸 파일의 금액 합계와 건수."""
    rows = _read_exported_records(path, required_fields=("amount",))
    return sum(money.to_won(r["amount"]) for r in rows), len(rows)


def verify_export(store, path, start=None, end=None, category=None):
    """내보낸 파일 합계가 원래 기록 합계와 같은가. 돌려주는 값: (같은가, 파일 합계, 기록 합계)"""
    items = _select_expenses(store, start=start, end=end, category=category)
    expected_total = sum(money.to_won(e["amount"]) for e in items)
    exported_total, _ = file_total(path)
    return exported_total == expected_total, exported_total, expected_total


def _normalize_weights_map(raw_weights):
    if not raw_weights:
        return ()
    if isinstance(raw_weights, dict):
        pairs = []
        for k, v in raw_weights.items():
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError("비율은 1 이상의 정수여야 합니다")
            pairs.append((str(k).strip(), v))
        return tuple(sorted(pairs))
    if isinstance(raw_weights, str):
        pairs = []
        for token in raw_weights.split(","):
            part = token.strip()
            if not part:
                continue
            if ":" not in part:
                raise ValueError(f"비율 형식이 잘못되었습니다: {part}")
            name, ratio_str = part.split(":", 1)
            ratio = int(ratio_str.strip())
            if ratio <= 0:
                raise ValueError("비율은 1 이상의 정수여야 합니다")
            pairs.append((name.strip(), ratio))
        return tuple(sorted(pairs))
    raise ValueError("지원하지 않는 비율 형식입니다")


def _normalize_record(record):
    if not isinstance(record, dict):
        raise ValueError("지출 항목 형식이 잘못되었습니다")
    missing = [key for key in RECORD_REQUIRED_FIELDS if key not in record or record[key] in (None, "")]
    if missing:
        raise ValueError(f"지출 항목에 필수 필드가 없습니다: {', '.join(missing)}")

    raw_id = record["id"]
    if isinstance(raw_id, bool):
        raise ValueError(f"지출 번호 형식이 잘못되었습니다: {raw_id}")
    if isinstance(raw_id, int):
        eid = raw_id
    elif isinstance(raw_id, str) and raw_id.strip().isdigit():
        eid = int(raw_id.strip())
    else:
        raise ValueError(f"지출 번호 형식이 잘못되었습니다: {raw_id}")
    if eid <= 0:
        raise ValueError(f"지출 번호는 1 이상이어야 합니다: {eid}")

    day = dates.fmt(dates.parse(record["date"]))
    payer = str(record["payer"]).strip()
    if not payer:
        raise ValueError("낸 사람(payer)이 비어 있습니다")
    won = money.to_won(record["amount"])
    cat = category_of(record)
    raw_members = record.get("members", [])
    if isinstance(raw_members, str):
        members = tuple(m.strip() for m in raw_members.split(",") if m.strip())
    elif isinstance(raw_members, (list, tuple)):
        members = tuple(str(m).strip() for m in raw_members)
    else:
        raise ValueError("참여자 형식이 잘못되었습니다")
    weights = _normalize_weights_map(record.get("weights"))
    memo = str(record.get("memo") or "").strip()
    return (eid, day, payer, won, cat, members, weights, memo)


def roundtrip_check(store, path, start=None, end=None, category=None):
    """내보낸 파일을 다시 읽어 원래 기록과 똑같은지 대조. 다른 번호 목록을 돌려준다(비어 있으면 같음)."""
    expected_items = _select_expenses(store, start=start, end=end, category=category)
    exported_rows = _read_exported_records(path)

    expected_by_id = {}
    for item in expected_items:
        norm = _normalize_record(item)
        expected_by_id[norm[0]] = norm

    diff_ids = set()
    seen_ids = set()
    for row in exported_rows:
        norm = _normalize_record(row)
        eid = norm[0]
        if eid in seen_ids:
            diff_ids.add(eid)
        seen_ids.add(eid)
        if eid not in expected_by_id or expected_by_id[eid] != norm:
            diff_ids.add(eid)

    for eid in expected_by_id:
        if eid not in seen_ids:
            diff_ids.add(eid)

    return sorted(diff_ids)


def import_csv(store, path, mapping=None, encoding=None, preview=False):
    """CSV 지출을 가져온다. 돌려주는 값: {"encoding", "added": [번호], "duplicates": [줄 번호], "errors": [(줄 번호, 오류)]}
    preview=True 면 실제로 넣지 않고 검사만 한다. 이때 added 에는 들어갈 줄 번호가 담긴다."""
    raise NotImplementedError("이 함수를 구현한다")


def backup_all(store, path):
    raise NotImplementedError("이 함수를 구현한다")


def restore_all(store, path):
    raise NotImplementedError("이 함수를 구현한다")


def merge(store, other_path):
    """다른 모임 자료(백업 파일)의 회원·지출을 합친다. 지출 번호는 새로 매긴다. 돌려주는 값: 합친 지출 수"""
    raise NotImplementedError("이 함수를 구현한다")
