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
import tempfile
import tempfile
from ..common import dates, ledger, money  # noqa: F401
from ..common.csvio import detect_encoding, read_csv_rows  # noqa: F401
from ..common.queries import active_members, category_of, expenses_in  # noqa: F401
from ..common.rules import UNCATEGORIZED

EXPORT_FIELDS = ("id", "date", "payer", "amount", "category", "members", "weights", "memo")
RECORD_REQUIRED_FIELDS = ("id", "date", "payer", "amount")
IMPORT_REQUIRED_FIELDS = ("date", "payer", "amount")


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


def _parse_members_and_weights(raw_members, raw_weights, active_list):
    active_set = set(active_list)
    if raw_members:
        members = [m.strip() for m in raw_members.split(",") if m.strip()]
        if not members:
            raise ValueError("참여자가 비어 있습니다")
        if len(set(members)) != len(members):
            raise ValueError("참여자에 중복된 이름이 있습니다")
        inactive = [m for m in members if m not in active_set]
        if inactive:
            raise ValueError(f"그날 활동 회원이 아닌 참여자가 있습니다: {', '.join(inactive)}")
    else:
        members = list(active_list)
        if not members:
            raise ValueError("그날 활동 중인 회원이 없습니다")

    if not raw_weights:
        return members, None

    weights = {}
    for token in raw_weights.split(","):
        part = token.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"비율 형식이 잘못되었습니다: {part}")
        name, raw_ratio = part.split(":", 1)
        name = name.strip()
        try:
            ratio = int(raw_ratio.strip())
        except ValueError as exc:
            raise ValueError(f"비율은 정수여야 합니다: {part}") from exc
        if ratio <= 0:
            raise ValueError(f"비율은 1 이상이어야 합니다: {part}")
        if name in weights:
            raise ValueError(f"비율에 중복된 이름이 있습니다: {name}")
        weights[name] = ratio

    if set(weights) != set(members):
        raise ValueError("비율에 적은 사람과 참여자가 다릅니다")
    return members, weights


def import_csv(store, path, mapping=None, encoding=None, preview=False):
    """CSV 지출을 가져온다. 돌려주는 값: {"encoding", "added": [번호], "duplicates": [줄 번호], "errors": [(줄 번호, 오류)]}
    preview=True 면 실제로 넣지 않고 검사만 한다. 이때 added 에는 들어갈 줄 번호가 담긴다."""
    enc, rows = read_csv_rows(path, mapping=mapping, encoding=encoding)
    if rows:
        _, sample = next(iter(rows))
        missing = [req for req in IMPORT_REQUIRED_FIELDS if req not in sample]
        if missing:
            raise ValueError(f"필수 열이 없습니다: {', '.join(missing)}")

    added = []
    duplicates = []
    errors = []
    seen_keys = set()

    for lineno, row in rows:
        try:
            day = dates.fmt(dates.parse(row.get("date", "")))
            payer = (row.get("payer") or "").strip()
            if not payer:
                raise ValueError("낸 사람(payer)이 비어 있습니다")
            won = money.to_won(row.get("amount", ""))
            if won <= 0:
                raise ValueError("금액은 1원 이상이어야 합니다")

            if ledger.is_locked(store, day):
                raise ValueError(f"확정된 기간의 날짜입니다: {day}")

            active = active_members(store, day)
            if payer not in set(active):
                raise ValueError(f"그날 활동 회원이 아닙니다: {payer}")

            raw_category = (row.get("category") or "").strip()
            category = raw_category if raw_category else UNCATEGORIZED
            members, weights = _parse_members_and_weights(
                (row.get("members") or "").strip(),
                (row.get("weights") or "").strip(),
                active,
            )
            memo = (row.get("memo") or "").strip()

            dup_key = (day, payer, won)
            if dup_key in seen_keys or ledger.duplicates(store, day, payer, won):
                duplicates.append(lineno)
                continue
            seen_keys.add(dup_key)

            if preview:
                added.append(lineno)
            else:
                eid = ledger.insert(
                    store,
                    day,
                    payer,
                    won,
                    members,
                    category=category,
                    weights=weights,
                    memo=memo,
                    action="import",
                )
                added.append(eid["id"])
        except ValueError as exc:
            errors.append((lineno, str(exc)))

    return {
        "encoding": enc,
        "added": added,
        "duplicates": duplicates,
        "errors": errors,
    }


def _validate_and_count_backup(data, path):
    if not isinstance(data, dict):
        raise ValueError(f"백업 파일 형식이 잘못되었습니다: {path}")
    members = data.get("members")
    expenses = data.get("expenses")
    if not isinstance(members, list) or not isinstance(expenses, list):
        raise ValueError(f"백업 파일에 회원 또는 지출 목록이 없습니다: {path}")
    if any(not isinstance(m, dict) for m in members):
        raise ValueError(f"백업 파일의 회원 항목 형식이 잘못되었습니다: {path}")
    if any(not isinstance(e, dict) for e in expenses):
        raise ValueError(f"백업 파일의 지출 항목 형식이 잘못되었습니다: {path}")

    for list_key in ("payments", "history", "locks"):
        if list_key in data and data[list_key] is not None and not isinstance(data[list_key], list):
            raise ValueError(f"백업 파일의 {list_key} 형식이 잘못되었습니다: {path}")

    max_id = 0
    for e in expenses:
        eid = e.get("id")
        if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
            raise ValueError(f"백업 파일의 지출 번호가 잘못되었습니다: {path}")
        if eid > max_id:
            max_id = eid

    next_id = data.get("next_id")
    if isinstance(next_id, bool) or not isinstance(next_id, int) or next_id <= max_id:
        raise ValueError(f"백업 파일의 다음 지출 번호(next_id)가 잘못되었습니다: {path}")

    valid_expenses = [e for e in expenses if not e.get("deleted")]
    return len(members), len(valid_expenses)


def backup_all(store, path):
    """전체 모임 자료를 지정한 JSON 파일로 백업한다. 돌려주는 값: (회원 수, 유효 지출 수)"""
    snapshot = copy.deepcopy(store.data)
    counts = _validate_and_count_backup(snapshot, path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".", prefix=".tmp_backup_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return counts


def restore_all(store, path):
    """백업 JSON 파일에서 전체 모임 자료를 복원한다. 돌려주는 값: (회원 수, 유효 지출 수)"""
    if not os.path.exists(path):
        raise FileNotFoundError(f"백업 파일이 없습니다: {path}")
    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"백업 파일 형식이 잘못되었습니다: {path} ({exc.lineno}번째 줄)") from exc

    restored = copy.deepcopy(loaded)
    counts = _validate_and_count_backup(restored, path)

    if os.path.exists(store.path):
        store.save()

    store.data.clear()
    store.data.update(restored)
    return counts


def merge(store, other_path):
    """다른 모임 자료(백업 파일)의 회원·지출을 합친다. 지출 번호는 새로 매긴다. 돌려주는 값: 합친 지출 수"""
    if not os.path.exists(other_path):
        raise FileNotFoundError(f"백업 파일이 없습니다: {other_path}")
    try:
        with open(other_path, encoding="utf-8") as f:
            loaded = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"백업 파일 형식이 잘못되었습니다: {other_path} ({exc.lineno}번째 줄)") from exc

    other = copy.deepcopy(loaded)
    _validate_and_count_backup(other, other_path)

    staging = copy.copy(store)
    staging.data = copy.deepcopy(store.data)
    existing_names = {m.get("name") for m in staging.data.get("members", [])}
    for m in other.get("members", []):
        name = (m.get("name") or "").strip()
        if not name:
            raise ValueError(f"백업 파일의 회원 이름이 비어 있습니다: {other_path}")
        if name not in existing_names:
            staging.data.setdefault("members", []).append({
                "name": name,
                "joined": m.get("joined"),
                "left": m.get("left"),
            })
            existing_names.add(name)

    valid_expenses = [e for e in other.get("expenses", []) if not e.get("deleted")]
    for e in valid_expenses:
        day = dates.fmt(dates.parse(e.get("date")))
        payer = (e.get("payer") or "").strip()
        won = money.to_won(e.get("amount"))
        members = list(e.get("members") or [])
        ledger.insert(
            staging,
            day,
            payer,
            won,
            members,
            category=category_of(e),
            weights=copy.deepcopy(e.get("weights")),
            memo=str(e.get("memo") or ""),
            action="merge",
        )

    store.data.clear()
    store.data.update(staging.data)
    return len(valid_expenses)
