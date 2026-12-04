from typing import Literal

from lib.contracts import (
    contract_columns,
    contract_primary_key,
    enum,
    fixture_valid,
    logical_type,
    migration_matches,
    valid_contract,
    version,
)

from lib.types import (
    Approval,
    Change,
    CiResult,
    Contract,
    Migration,
    Ownership,
)


def classify_changes(
    base: Contract,
    proposed: Contract,
) -> list[Change]:

    old = contract_columns(base)
    new = contract_columns(proposed)

    changes = []

    # 1. Cột bị xóa
    for field in sorted(old.keys() - new.keys()):
        changes.append(
            Change(field, "REMOVE", "BREAKING", old[field])
        )

    # 2. Cột được thêm
    for field in sorted(new.keys() - old.keys()):
        classification = (
            "BREAKING"
            if new[field].get("required")
            else "COMPATIBLE"
        )

        changes.append(
            Change(
                field,
                "ADD",
                classification,
                after=new[field],
            )
        )

    # 3. Các cột tồn tại trong cả hai hợp đồng
    for field in sorted(old.keys() & new.keys()):
        before = old[field]
        after = new[field]

        # 3.1. Thay đổi kiểu dữ liệu
        old_type = logical_type(before)
        new_type = logical_type(after)

        if old_type != new_type:
            classification = (
                "COMPATIBLE"
                if (old_type, new_type) == ("int", "bigint")
                else "BREAKING"
            )

            changes.append(
                Change(
                    field,
                    "TYPE",
                    classification,
                    old_type,
                    new_type,
                )
            )

        # 3.2. Thay đổi required
        old_required = bool(before.get("required"))
        new_required = bool(after.get("required"))

        if old_required != new_required:
            classification = (
                "BREAKING" if new_required else "COMPATIBLE"
            )

            changes.append(
                Change(
                    field,
                    "REQUIRED",
                    classification,
                    old_required,
                    new_required,
                )
            )

        # 3.3. Thay đổi miền enum
        old_enum = enum(before)
        new_enum = enum(after)

        old_domain = (
            None if old_enum is None else set(old_enum)
        )

        new_domain = (
            None if new_enum is None else set(new_enum)
        )

        if old_domain != new_domain:

            if new_domain is None:
                # Bỏ giới hạn enum: mở rộng miền
                classification = "COMPATIBLE"

            elif old_domain is None:
                # Thêm giới hạn enum: thu hẹp miền
                classification = "BREAKING"

            elif old_domain <= new_domain:
                # Mọi giá trị cũ vẫn được chấp nhận
                classification = "COMPATIBLE"

            else:
                classification = "BREAKING"

            changes.append(
                Change(
                    field,
                    "ENUM",
                    classification,
                    old_enum,
                    new_enum,
                )
            )

        # 3.4. Thay đổi mô tả
        if before.get("description") != after.get("description"):
            changes.append(
                Change(
                    field,
                    "DESCRIPTION",
                    "COMPATIBLE",
                    before.get("description"),
                    after.get("description"),
                )
            )

        # 3.5. Thay đổi nhãn classification
        if before.get("classification") != after.get("classification"):
            changes.append(
                Change(
                    field,
                    "CLASSIFICATION",
                    "COMPATIBLE",
                    before.get("classification"),
                    after.get("classification"),
                )
            )

    # 4. Thay đổi khóa chính
    old_pk = contract_primary_key(base)
    new_pk = contract_primary_key(proposed)

    if old_pk != new_pk:
        changes.append(
            Change(
                "primary_key",
                "PRIMARY_KEY",
                "BREAKING",
                old_pk,
                new_pk,
            )
        )

    return changes


def required_bump(
    changes: list[Change],
) -> Literal["major", "minor", "patch"]:

    # Breaking change yêu cầu major
    if any(
        change.classification == "BREAKING"
        for change in changes
    ):
        return "major"

    # Thay đổi tương thích ngoài description yêu cầu minor
    if any(
        change.kind != "DESCRIPTION"
        for change in changes
    ):
        return "minor"

    # Chỉ sửa description hoặc không có thay đổi
    return "patch"


def contract_gate(
    base: Contract,
    proposed: Contract,
    migration: Migration | None,
    trusted_approvals: list[Approval],
    ownership: Ownership,
    rows: list[dict[str, object]],
) -> CiResult:

    # 1. Kiểm tra cấu trúc hợp đồng
    if (
        not valid_contract(base)
        or not valid_contract(proposed)
        or base.document["id"] != proposed.document["id"]
    ):
        return CiResult(
            "BLOCK",
            "INVALID_CONTRACT",
        )

    changes = classify_changes(base, proposed)
    bump = required_bump(changes)

    old_version = version(base)
    new_version = version(proposed)

    major_increased = new_version[0] > old_version[0]

    # 2. Breaking change bắt buộc tăng major
    if bump == "major" and not major_increased:
        return CiResult(
            "BLOCK",
            "BREAKING_REQUIRES_MAJOR",
            "SKIPPED",
            changes,
        )

    # 3. Kiểm tra mức tăng phiên bản tối thiểu
    if bump == "major":
        version_valid = major_increased

    elif bump == "minor":
        version_valid = (
            major_increased
            or (
                new_version[0] == old_version[0]
                and new_version[1] > old_version[1]
            )
        )

    else:
        version_valid = new_version > old_version

    if not version_valid:
        return CiResult(
            "BLOCK",
            "VERSION_BUMP_TOO_SMALL",
            "SKIPPED",
            changes,
        )

    # 4. Thay đổi tương thích, không tăng major
    if not major_increased:
        return CiResult(
            "PASS",
            "COMPATIBLE_CHANGE",
            "SKIPPED",
            changes,
        )

    # 5. Kiểm tra phê duyệt từ registry đáng tin cậy
    approved_consumers = {
        approval.consumer_id
        for approval in trusted_approvals
        if (
            approval.to_version == proposed.document["version"]
            and approval.candidate_sha256 == proposed.sha256
        )
    }

    if not ownership.required_consumers <= approved_consumers:
        return CiResult(
            "BLOCK",
            "MISSING_CONSUMER_APPROVAL",
            "SKIPPED",
            changes,
        )

    # 6. Kiểm tra migration
    if not migration_matches(base, proposed, migration):
        return CiResult(
            "BLOCK",
            "MIGRATION_MISMATCH",
            "SKIPPED",
            changes,
        )

    # 7. Kiểm tra fixture
    if not fixture_valid(proposed, rows, migration):
        return CiResult(
            "BLOCK",
            "FIXTURE_FAILED",
            "FAIL",
            changes,
        )

    # 8. Major được phê duyệt, migration và fixture hợp lệ
    return CiResult(
        "PASS",
        "MIGRATION_VERIFIED",
        "PASS",
        changes,
    )