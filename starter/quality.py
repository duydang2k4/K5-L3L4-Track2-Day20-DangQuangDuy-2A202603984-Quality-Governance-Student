from lib.types import BatchAction, RuleResult, RuleSpec


def summarize_rule(
    rule: RuleSpec,
    eligible_count: int,
    bad_ids: list[str],
) -> RuleResult:
    # Loại bỏ ID trùng lặp và sắp xếp
    bad_ids = sorted(set(bad_ids))
    bad_count = len(bad_ids)

    # Kiểm tra tính hợp lệ của mẫu số
    if bad_count > eligible_count:
        raise ValueError("Bad count exceeds eligible count")

    if eligible_count == 0:
        pass_rate = None
        outcome = "NO_DATA"
        action = "WARN" if rule.severity == "WARN" else "HOLD"

    else:
        passed_count = eligible_count - bad_count
        pass_rate = passed_count / eligible_count

        # So sánh trực tiếp để tránh sai số số thực
        if passed_count * 100 >= rule.threshold * eligible_count:
            outcome = "PASS"
            action = "PASS"
        else:
            outcome = "FAIL"
            action = rule.action

    return RuleResult(
        rule_id=rule.rule_id,
        eligible_count=eligible_count,
        bad_ids=bad_ids,
        pass_rate=pass_rate,
        outcome=outcome,
        severity=rule.severity,
        action=action,
    )


def decide_action(results: list[RuleResult]) -> BatchAction:
    priority = {
        "PASS": 0,
        "WARN": 1,
        "QUARANTINE": 2,
        "HOLD": 3,
    }

    return max(
        (result.action for result in results),
        key=lambda action: priority[action],
        default="PASS",
    )