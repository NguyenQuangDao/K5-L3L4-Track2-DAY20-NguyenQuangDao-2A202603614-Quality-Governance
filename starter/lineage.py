from collections import defaultdict, deque
from datetime import datetime

from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(origin: ColumnRef, edges: set[ColumnEdge]) -> dict[ColumnRef, list[ColumnRef]]:
    """Cấp sẵn: duyệt theo chiều rộng, trả {cột tới được: đường đi từ origin}, kể cả origin."""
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


def build_run_event(context: RunContext, event_type: str, inputs: list[DatasetRef],
                    outputs: list[DatasetRef], column_edges: list[ColumnEdge]) -> dict:
    """Nhận ngữ cảnh run, loại sự kiện, danh sách dataset vào, ra và cạnh cấp cột.
    Trả đối tượng RunEvent hợp lệ theo schema OpenLineage kèm facet thích hợp.
    FAIL và START không công bố output thành công. Dataset thiếu version bỏ qua facet version.
    Một job thành công có 2 sự kiện chung runId, START và COMPLETE, với input có thể mang delta:14.
    Helper: dataset(ref) hoặc dataset(ref, column_lineage_facet(ref, column_edges)) và
    to_wire(context, event_type, inputs, outputs). dataset tự thêm facet version khi ref.version có giá trị.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")
    sources = [dataset(ref) for ref in sorted(inputs)]
    targets = (
        [dataset(ref, column_lineage_facet(ref, column_edges)) for ref in sorted(outputs)]
        if event_type == "COMPLETE"
        else []
    )
    return to_wire(context, event_type, sources, targets)


def _event_ts(event: dict) -> datetime:
    return datetime.fromisoformat(event["eventTime"].replace("Z", "+00:00"))


def trace_impact(events: list[dict], origin: ColumnRef, run_ids: set[str],
                 expected_edges: set[ColumnEdge]) -> ImpactResult:
    """Nhận RunEvent, cột gốc, tập runId của lô và tập cạnh kỳ vọng.
    Trả ImpactResult(coverage, observed_edges, impacts, paths):
    coverage là chuỗi "n/m"; observed_edges là danh sách ColumnEdge không trùng, đã sắp xếp;
    impacts là {"serving.orders_agent/order_status": "CONFIRMED_IMPACT" hoặc "POSSIBLE_IMPACT"},
    khóa dạng "<dataset>/<field>", không gồm origin; paths cùng khóa, giá trị là list[ColumnRef].
    Hàm reachable ở trên đã cấp phần duyệt đồ thị.
    Bỏ run thiếu terminal thành công. Đồ thị có thể lặp cạnh hoặc có chu trình.
    Quan sát 2 trong 3 cạnh kỳ vọng cho độ phủ 2/3. Đường phụ thuộc cạnh thiếu chỉ có thể là POSSIBLE_IMPACT.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    grouped: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        rid = event.get("run", {}).get("runId")
        if rid in run_ids:
            grouped[rid].append(event)

    observed: set[ColumnEdge] = set()
    for run_events in grouped.values():
        ordered = sorted(run_events, key=_event_ts)
        if len(ordered) != 2 or [e.get("eventType") for e in ordered] != ["START", "COMPLETE"]:
            continue
        start_job = ordered[0].get("job", {})
        end_job = ordered[1].get("job", {})
        if (start_job.get("namespace"), start_job.get("name")) != (
            end_job.get("namespace"), end_job.get("name")
        ):
            continue
        for out in ordered[1].get("outputs", []):
            target_ns = out["namespace"]
            target_name = out["name"]
            fields = out.get("facets", {}).get("columnLineage", {}).get("fields", {})
            for target_field, spec in fields.items():
                target_col = ColumnRef(target_ns, target_name, target_field)
                for inp in spec.get("inputFields", []):
                    source_col = ColumnRef(inp["namespace"], inp["name"], inp["field"])
                    observed.add(ColumnEdge(source_col, target_col))

    confirmed = reachable(origin, observed)
    possible = reachable(origin, observed | expected_edges)
    impacts: dict[str, str] = {}
    paths: dict[str, list[ColumnRef]] = {}
    for col_ref in sorted(possible):
        if col_ref == origin:
            continue
        key = f"{col_ref.name}/{col_ref.field}"
        if col_ref in confirmed:
            impacts[key] = "CONFIRMED_IMPACT"
            paths[key] = confirmed[col_ref]
        else:
            impacts[key] = "POSSIBLE_IMPACT"
            paths[key] = possible[col_ref]

    coverage = f"{len(observed & expected_edges)}/{len(expected_edges)}"
    return ImpactResult(
        coverage=coverage,
        observed_edges=sorted(observed),
        impacts=impacts,
        paths=paths,
    )
