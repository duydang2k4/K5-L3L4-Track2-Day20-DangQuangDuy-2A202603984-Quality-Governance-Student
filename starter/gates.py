from datetime import datetime

from duckdb import DuckDBPyConnection

from lib.clock import parse_utc
from lib.db import compare_groups, compare_orders
from lib.silver_rules import group_by_key
from lib.types import DedupResult, Event, GateResult


def validate_envelope(raw: object) -> str | None:
    # 1. Kiểm tra operation
    if not isinstance(raw, dict) or raw.get("op") not in ("c", "u"):
        return "BAD_OP"

    # 2. Kiểm tra after
    after = raw.get("after")
    if not isinstance(after, dict):
        return "MISSING_AFTER"

    # 3. Kiểm tra source
    source = raw.get("source")
    if not isinstance(source, dict):
        return "MISSING_SOURCE"

    # 4. Kiểm tra order_id
    order_id = after.get("order_id")
    if not isinstance(order_id, str) or not order_id.strip():
        return "EMPTY_ORDER_ID"

    # 5. Kiểm tra source_seq
    source_seq = source.get("source_seq")
    if type(source_seq) is not int or not (0 <= source_seq < 2**63):
        return "BAD_SOURCE_SEQ"

    # 6. Kiểm tra timestamp
    try:
        parse_utc(after.get("event_at"))
        parse_utc(raw.get("ingest_ts"))
    except ValueError:
        return "BAD_TIMESTAMP"

    # 7. Kiểm tra ingest_id
    ingest_id = raw.get("ingest_id")
    if not isinstance(ingest_id, str) or not ingest_id.strip():
        return "BAD_INGEST_ID"

    return None


def deduplicate(events: list[Event]) -> DedupResult:
    kept = []
    replayed_ids = []
    quarantined_ids = []

    # Nhóm các sự kiện theo (order_id, source_seq)
    groups = group_by_key(events)

    for group in groups.values():
        # Sắp xếp theo thời gian nhận và ingest_id
        ordered = sorted(
            group,
            key=lambda event: (event.ingest_ts, event.ingest_id),
        )

        representative = ordered[0]

        # Kiểm tra xung đột nội dung nghiệp vụ
        has_conflict = any(
            event.payload != representative.payload
            for event in ordered[1:]
        )

        if has_conflict:
            # Cách ly toàn bộ sự kiện cùng khóa
            quarantined_ids.extend(
                event.ingest_id for event in ordered
            )
        else:
            # Giữ lần nhận sớm nhất
            kept.append(representative)

            # Các lần nhận còn lại là replay
            replayed_ids.extend(
                event.ingest_id for event in ordered[1:]
            )

    return DedupResult(
        kept=kept,
        replayed_ids=sorted(replayed_ids),
        quarantined_ids=sorted(quarantined_ids),
    )


def reconcile(
    con: DuckDBPyConnection,
    candidate_id: str,
    cutoff: datetime,
) -> GateResult:

    # Đối soát theo từng nhóm giữa Silver và Gold
    upstream_hold, silver_count, group_diffs = compare_groups(
        con, candidate_id, cutoff
    )

    # Thu thập chênh lệch ở cấp đơn hàng
    order_diffs = compare_orders(
        con, candidate_id, cutoff
    )

    # Xác định quyết định theo đúng thứ tự ưu tiên
    if upstream_hold:
        decision = "HOLD"
        reason = "UPSTREAM_HOLD"

    elif silver_count == 0:
        decision = "HOLD"
        reason = "EMPTY_SILVER"

    elif group_diffs:
        decision = "HOLD"
        reason = "GROUP_MISMATCH"

    else:
        decision = "PUBLISH"
        reason = "RECONCILED"

    return GateResult(
        decision=decision,
        reason=reason,
        group_diffs=group_diffs,
        order_diffs=order_diffs,
    )