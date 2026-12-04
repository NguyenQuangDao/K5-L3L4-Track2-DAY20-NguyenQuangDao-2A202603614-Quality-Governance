import argparse
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.contracts import load_contract
from lib.io import canonical, read_jsonl, write_json, write_text
from lib.llm import draft
from lib.paths import CONTRACTS, DATA, RESULTS
from stretch.draft_review import review

_ALLOWED_FIELDS = ("order_id", "customer_id", "status", "amount_vnd", "currency", "event_at")
_FENCE = re.compile(r"\A\s*```(?:ya?ml)?\s*\n(.*?)\n```\s*\Z", re.DOTALL)


def _strip_fence(text: str) -> str:
    match = _FENCE.match(text.strip())
    return match.group(1) if match else text


def _is_reviewable_doc(doc: object) -> bool:
    if not isinstance(doc, dict):
        return False
    schema = doc.get("schema")
    if not isinstance(schema, list) or not schema or not isinstance(schema[0], dict):
        return False
    props = schema[0].get("properties")
    return isinstance(props, list) and all(isinstance(p, dict) and isinstance(p.get("name"), str) for p in props)


def run(out):
    """Nhận thư mục results cần ghi bản nháp, đối chiếu và usage.
    Trả danh sách vấn đề từ bản nháp so với hợp đồng chuẩn.
    Xử lý YAML sai hoặc YAML bọc trong code fence. Mặc định mock.
    Mẫu tối đa 50 lần nhận cho bản nháp mock có 4 sai lệch.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và B-M1 s97.
    """
    out = Path(out)
    raw_events = read_jsonl(DATA / "integration/order_events.jsonl")[:50]
    filtered = [
        {k: row["after"].get(k) for k in _ALLOWED_FIELDS}
        for row in raw_events
        if isinstance(row, dict) and isinstance(row.get("after"), dict)
    ]
    messages = [
        {
            "role": "system",
            "content": (
                "Draft an ODCS v3.2.0 YAML DataContract with top-level apiVersion, kind, id, version, "
                "and schema[0].properties containing name, logicalType, required, primaryKey, enum, classification."
            ),
        },
        {
            "role": "user",
            "content": "Infer an ODCS v3.2.0 YAML contract from these filtered sample receipts:\n" + canonical(filtered),
        },
    ]
    reply = draft(messages, out)
    cleaned = _strip_fence(reply)
    write_text(out / "stretch/draft.odcs.yaml", cleaned)
    try:
        doc = yaml.safe_load(cleaned)
    except yaml.YAMLError:
        doc = None
    if not _is_reviewable_doc(doc):
        issues = ["INVALID_DRAFT"]
    else:
        orders = load_contract(CONTRACTS / "orders.odcs.yaml")
        customers = load_contract(CONTRACTS / "customers.odcs.yaml")
        issues = review(doc, orders, customers)
    write_json(out / "stretch/draft_review.json", {"issues": issues})
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="So bản nháp ODCS với hợp đồng chuẩn")
    parser.add_argument("--out", type=Path, default=RESULTS)
    print("\n".join(run(parser.parse_args().out)))
