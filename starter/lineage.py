from collections import defaultdict, deque

from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(
    origin: ColumnRef,
    edges: set[ColumnEdge],
) -> dict[ColumnRef, list[ColumnRef]]:

    neighbors = defaultdict(list)

    for edge in sorted(edges):
        neighbors[edge.source].append(edge.target)

    visited = {origin: [origin]}
    queue = deque([origin])

    while queue:
        node = queue.popleft()

        for child in neighbors[node]:
            if child not in visited:
                visited[child] = visited[node] + [child]
                queue.append(child)

    return visited


def build_run_event(
    context: RunContext,
    event_type: str,
    inputs: list[DatasetRef],
    outputs: list[DatasetRef],
    column_edges: list[ColumnEdge],
) -> dict:

    # Kiểm tra loại sự kiện
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")

    # Tạo input datasets, bao gồm version nếu có
    sources = [
        dataset(ref)
        for ref in sorted(inputs)
    ]

    # Chỉ COMPLETE mới công bố output thành công
    destinations = []

    if event_type == "COMPLETE":
        destinations = [
            dataset(
                ref,
                column_lineage_facet(ref, column_edges),
            )
            for ref in sorted(outputs)
        ]

    # Serialize theo schema OpenLineage
    return to_wire(
        context,
        event_type,
        sources,
        destinations,
    )


def trace_impact(
    events: list[dict],
    origin: ColumnRef,
    run_ids: set[str],
    expected_edges: set[ColumnEdge],
) -> ImpactResult:

    # 1. Nhóm sự kiện theo runId thuộc batch hiện tại
    runs = defaultdict(list)

    for event in events:
        run_id = event.get("run", {}).get("runId")

        if run_id in run_ids:
            runs[run_id].append(event)

    observed_edges = set()

    # 2. Chỉ lấy cạnh từ run hoàn thành hợp lệ
    for run_events in runs.values():

        # Mỗi run phải có đúng hai sự kiện
        if len(run_events) != 2:
            continue

        start, complete = run_events

        # Phải START rồi COMPLETE
        if (
            start.get("eventType") != "START"
            or complete.get("eventType") != "COMPLETE"
        ):
            continue

        # Hai sự kiện phải thuộc cùng job
        if start.get("job") != complete.get("job"):
            continue

        # 3. Trích xuất column lineage từ COMPLETE
        for output in complete.get("outputs", []):

            namespace = output["namespace"]
            dataset_name = output["name"]

            fields = (
                output.get("facets", {})
                .get("columnLineage", {})
                .get("fields", {})
            )

            for output_field, lineage in fields.items():

                target = ColumnRef(
                    namespace=namespace,
                    name=dataset_name,
                    field=output_field,
                )

                for input_field in lineage.get("inputFields", []):

                    source = ColumnRef(
                        namespace=input_field["namespace"],
                        name=input_field["name"],
                        field=input_field["field"],
                    )

                    observed_edges.add(
                        ColumnEdge(
                            source=source,
                            target=target,
                        )
                    )

    # 4. Tính độ phủ lineage
    observed_expected = observed_edges & expected_edges

    coverage = (
        f"{len(observed_expected)}/{len(expected_edges)}"
    )

    # 5. Các đường đi đã được xác nhận
    confirmed = reachable(
        origin,
        observed_edges,
    )

    # 6. Các đường đi có thể tồn tại nếu đủ cạnh
    possible = reachable(
        origin,
        observed_edges | expected_edges,
    )

    impacts = {}
    paths = {}

    # 7. Phân loại tác động
    for target in sorted(possible):

        # Không đưa cột gốc vào kết quả
        if target == origin:
            continue

        key = f"{target.name}/{target.field}"

        if target in confirmed:
            impacts[key] = "CONFIRMED_IMPACT"
            paths[key] = confirmed[target]

        else:
            impacts[key] = "POSSIBLE_IMPACT"
            paths[key] = possible[target]

    # 8. Trả kết quả
    return ImpactResult(
        coverage=coverage,
        observed_edges=sorted(observed_edges),
        impacts=impacts,
        paths=paths,
    )