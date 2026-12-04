from collections import defaultdict

from lib.clock import parse_utc


def check_training(rows):
    """Nhận các hàng kèm order_id, feature_id, split và hai mốc UTC.
    Trả {"decision": "HOLD" hoặc "PASS", "future_features": [feature_id, đã sắp xếp],
    "overlap_orders": [order_id, đã sắp xếp]}.
    Feature đúng mốc dự báo được chấp nhận. Một đơn có thể có nhiều hàng trong cùng split.
    Một đơn xuất hiện ở 2 split dẫn đến HOLD.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch8 s83–s92.
    """
    future_features: set[str] = set()
    splits_by_order: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if parse_utc(row["available_at"]) > parse_utc(row["prediction_at"]):
            future_features.add(row["feature_id"])
        splits_by_order[row["order_id"]].add(row["split"])
    overlap_orders = sorted(order_id for order_id, splits in splits_by_order.items() if len(splits) > 1)
    future_sorted = sorted(future_features)
    return {
        "decision": "HOLD" if (future_sorted or overlap_orders) else "PASS",
        "future_features": future_sorted,
        "overlap_orders": overlap_orders,
    }
