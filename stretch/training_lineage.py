"""S12: nối dataset Gold với lần huấn luyện MLflow (Track 5 / Module 6).

MLflow 3 chưa phát OpenLineage, nên lab nối hai phía bằng tay: tag trên run MLflow mang digest
snapshot Gold, và sự kiện OpenLineage của job huấn luyện mang facet "mlflow" trỏ về run đó.
"""
from lib.clock import parse_utc, run_id, utc
from lib.runevent import RUN_SCHEMA, dataset_version_facet
from stretch.ol_facets import MLFLOW_SCHEMA, NAMESPACE, PRODUCER

TRAIN_JOB = "train_cancel_model"


def training_run_record(gate: dict, snapshot: dict, params: dict) -> dict:
    """Nhận kết quả cổng {"decision": "PUBLISH" | "HOLD", "reason", "candidate_id"},
    snapshot Gold {"name", "version", "sha256", "rows"} và tham số huấn luyện.
    Cổng không PUBLISH: trả {"allowed": False, "reason": "GATE_" + decision, "tags": {}}.
    Ngược lại trả:
    {"allowed": True, "reason": None,
     "tags": {"lineage.dataset_name", "lineage.dataset_version", "lineage.dataset_sha256",
              "lineage.gate_decision", "lineage.candidate_id"},
     "dataset": {"name", "digest": 16 ký tự đầu của sha256, "context": "training", "rows"},
     "params": params}
    Giá trị tag là chuỗi (MLflow lưu tag dạng chuỗi).
    """
    decision = gate["decision"]
    if decision != "PUBLISH":
        return {"allowed": False, "reason": f"GATE_{decision}", "tags": {}}
    return {
        "allowed": True,
        "reason": None,
        "tags": {
            "lineage.dataset_name": str(snapshot["name"]),
            "lineage.dataset_version": str(snapshot["version"]),
            "lineage.dataset_sha256": str(snapshot["sha256"]),
            "lineage.gate_decision": str(decision),
            "lineage.candidate_id": str(gate["candidate_id"]),
        },
        "dataset": {
            "name": snapshot["name"],
            "digest": str(snapshot["sha256"])[:16],
            "context": "training",
            "rows": snapshot["rows"],
        },
        "params": params,
    }


def training_event(record: dict, mlflow_run_id: str, experiment: str, event_time: str) -> dict:
    """Nhận record cho phép huấn luyện, run_id MLflow, tên experiment và eventTime UTC.
    Trả RunEvent COMPLETE cho job TRAIN_JOB:
    - runId = run_id(dataset_version, TRAIN_JOB) từ lib.clock.
    - input là dataset Gold (namespace NAMESPACE) với facet version = dataset_version
      (dùng lib.runevent.dataset_version_facet).
    - run.facets.mlflow = {"_producer": PRODUCER, "_schemaURL": MLFLOW_SCHEMA,
      "runId": mlflow_run_id, "experiment": experiment, "datasetDigest": digest}.
    - outputs rỗng. validate_full phải qua.
    record không cho phép thì ném ValueError.
    """
    if not record.get("allowed"):
        raise ValueError("Training record is not allowed by gate")
    dataset_name = record["tags"]["lineage.dataset_name"]
    dataset_version = record["tags"]["lineage.dataset_version"]
    digest = record["dataset"]["digest"]
    ts = utc(parse_utc(event_time))
    return {
        "eventType": "COMPLETE",
        "eventTime": ts,
        "producer": PRODUCER,
        "schemaURL": RUN_SCHEMA + "#/$defs/RunEvent",
        "run": {
            "runId": run_id(dataset_version, TRAIN_JOB),
            "facets": {
                "mlflow": {
                    "_producer": PRODUCER,
                    "_schemaURL": MLFLOW_SCHEMA,
                    "runId": mlflow_run_id,
                    "experiment": experiment,
                    "datasetDigest": digest,
                }
            },
        },
        "job": {"namespace": NAMESPACE, "name": TRAIN_JOB, "facets": {}},
        "inputs": [
            {
                "namespace": NAMESPACE,
                "name": dataset_name,
                "facets": {"version": dataset_version_facet(dataset_version)},
            }
        ],
        "outputs": [],
    }


def log_to_mlflow(record: dict, tracking_uri: str, experiment: str) -> str:
    """Tùy chọn, cần extra obs (mlflow-skinny + sqlalchemy/alembic cho backend sqlite).
    Từ chối (ValueError) nếu record không allowed. Ghi một run MLflow:
    log_params(record["params"]), set_tags(record["tags"]) và một dataset input dùng
    mlflow.entities.Dataset(name, digest, source_type, source) + DatasetInput với InputTag
    "mlflow.data.context" = record["dataset"]["context"], gửi qua MlflowClient.log_inputs.
    (mlflow.data.MetaDataset cần mlflow.types/numpy nên không chạy với bản skinny.)
    Trả run_id. Không gọi mạng ngoài: tracking_uri là sqlite cục bộ trong bài kiểm.
    """
    if not record.get("allowed"):
        raise ValueError("Training record is not allowed by gate")
    import mlflow
    from mlflow.entities import Dataset, DatasetInput, InputTag
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)
    with mlflow.start_run() as run:
        mlflow.log_params(record["params"])
        mlflow.set_tags(record["tags"])
        ds = record["dataset"]
        dataset_entity = Dataset(
            name=ds["name"],
            digest=ds["digest"],
            source_type="local",
            source=record["tags"]["lineage.dataset_version"],
        )
        dataset_input = DatasetInput(
            dataset=dataset_entity,
            tags=[InputTag(key="mlflow.data.context", value=ds["context"])],
        )
        MlflowClient(tracking_uri=tracking_uri).log_inputs(run.info.run_id, [dataset_input])
        return run.info.run_id
