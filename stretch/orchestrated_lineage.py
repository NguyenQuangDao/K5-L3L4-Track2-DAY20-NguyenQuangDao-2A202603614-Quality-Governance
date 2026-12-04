"""S11: lineage cấp orchestrator. Mô phỏng sự kiện mà provider OpenLineage của Airflow 3 phát ra.

Một DAG run có job tên dag_id, jobType DAG. Mỗi task có job tên "{dag_id}.{task_id}", jobType TASK,
và facet parent trỏ về DAG run (root cũng là DAG run). Nhờ đó Marquez/DataHub nối task với DAG.
Hằng số và hàm kiểm nằm ở stretch/ol_facets.py; runId dùng lib.clock.run_id(batch, job).
"""
from collections import defaultdict
from datetime import timedelta

from lib.clock import parse_utc, run_id, utc
from lib.runevent import RUN_SCHEMA
from stretch.ol_facets import JOB_TYPE_SCHEMA, NAMESPACE, PARENT_SCHEMA, PRODUCER


def _job_type_facet(job_type: str) -> dict:
    return {
        "_producer": PRODUCER,
        "_schemaURL": JOB_TYPE_SCHEMA,
        "processingType": "BATCH",
        "integration": "AIRFLOW",
        "jobType": job_type,
    }


def _parent_facet(dag_id: str, dag_run_id: str) -> dict:
    dag_ref = {"run": {"runId": dag_run_id}, "job": {"namespace": NAMESPACE, "name": dag_id}}
    return {
        "_producer": PRODUCER,
        "_schemaURL": PARENT_SCHEMA,
        "run": dag_ref["run"],
        "job": dag_ref["job"],
        "root": dag_ref,
    }


def _datasets(names: list[str]) -> list[dict]:
    return [{"namespace": NAMESPACE, "name": name, "facets": {}} for name in names]


def _make_event(event_type: str, event_time: str, job_name: str, rid: str, job_type: str,
                inputs: list[dict], outputs: list[dict], parent: dict | None = None) -> dict:
    run_facets = {"parent": parent} if parent is not None else {}
    return {
        "eventType": event_type,
        "eventTime": event_time,
        "producer": PRODUCER,
        "schemaURL": RUN_SCHEMA + "#/$defs/RunEvent",
        "run": {"runId": rid, "facets": run_facets},
        "job": {
            "namespace": NAMESPACE,
            "name": job_name,
            "facets": {"jobType": _job_type_facet(job_type)},
        },
        "inputs": inputs,
        "outputs": outputs,
    }


def dag_run_events(dag_id: str, logical_date: str, tasks: list, failed_task: str | None = None) -> list:
    """Nhận dag_id, logical_date UTC dạng "...Z", danh sách task theo thứ tự chạy
    [{"task_id", "inputs": [tên dataset], "outputs": [tên dataset]}] và task lỗi (nếu có).
    Trả danh sách RunEvent 2-0-2 theo thứ tự thời gian:
    DAG START, rồi mỗi task START và COMPLETE (task lỗi phát FAIL, các task sau không chạy),
    cuối cùng DAG COMPLETE hoặc FAIL.

    Quy ước:
    - batch = "{dag_id}/{logical_date}"; runId = run_id(batch, tên job).
    - eventTime = logical_date + i giây, i là chỉ số sự kiện trong danh sách (0, 1, 2, ...).
    - job.facets.jobType: processingType "BATCH", integration "AIRFLOW", jobType "DAG" hoặc "TASK".
    - Sự kiện task có run.facets.parent: run.runId và job của DAG, root cũng trỏ về DAG run.
    - Dataset dùng namespace NAMESPACE, facets rỗng. Sự kiện DAG không có inputs/outputs.
    Mọi facet có _producer = PRODUCER và _schemaURL đúng phiên bản. validate_full phải qua.

    Khi bị kẹt, xem docs/STRETCH.md mục S11 và tài liệu Airflow OpenLineage "Job hierarchy".
    """
    base_time = parse_utc(logical_date)
    batch = f"{dag_id}/{logical_date}"
    dag_rid = run_id(batch, dag_id)
    parent = _parent_facet(dag_id, dag_rid)
    events: list[dict] = []

    def next_time() -> str:
        return utc(base_time + timedelta(seconds=len(events)))

    events.append(_make_event("START", next_time(), dag_id, dag_rid, "DAG", [], []))
    dag_failed = False
    for task in tasks:
        job_name = f"{dag_id}.{task['task_id']}"
        task_rid = run_id(batch, job_name)
        inputs = _datasets(task.get("inputs", []))
        outputs = _datasets(task.get("outputs", []))
        events.append(_make_event("START", next_time(), job_name, task_rid, "TASK", inputs, [], parent))
        if task["task_id"] == failed_task:
            events.append(_make_event("FAIL", next_time(), job_name, task_rid, "TASK", inputs, [], parent))
            dag_failed = True
            break
        events.append(_make_event("COMPLETE", next_time(), job_name, task_rid, "TASK", inputs, outputs, parent))

    events.append(
        _make_event("FAIL" if dag_failed else "COMPLETE", next_time(), dag_id, dag_rid, "DAG", [], [])
    )
    return events


def derive_task_graph(events: list) -> list:
    """Nhận danh sách sự kiện do dag_run_events tạo.
    Chỉ xét sự kiện COMPLETE của task (có facet parent). Một cạnh nối task A → task B khi một output
    của A là input của B và cả hai cùng DAG run. Trả [{"upstream", "downstream", "dataset"}]
    với upstream/downstream là tên job, sắp theo (upstream, downstream, dataset).
    """
    by_parent: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        parent = event.get("run", {}).get("facets", {}).get("parent")
        if event.get("eventType") == "COMPLETE" and parent is not None:
            by_parent[parent["run"]["runId"]].append(event)

    edges: set[tuple[str, str, str]] = set()
    for task_events in by_parent.values():
        for upstream in task_events:
            out_names = {ds["name"] for ds in upstream.get("outputs", [])}
            up_job = upstream["job"]["name"]
            for downstream in task_events:
                down_job = downstream["job"]["name"]
                if up_job == down_job:
                    continue
                in_names = {ds["name"] for ds in downstream.get("inputs", [])}
                for ds_name in out_names & in_names:
                    edges.add((up_job, down_job, ds_name))

    return [
        {"upstream": up, "downstream": down, "dataset": ds}
        for up, down, ds in sorted(edges)
    ]
