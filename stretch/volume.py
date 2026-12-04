from datetime import datetime
from fractions import Fraction
import math
import statistics


def _require_finite_number(value, name: str, *, allow_zero: bool = True, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} must be non-negative")
    if not allow_zero and value == 0:
        raise ValueError(f"{name} must be positive")
    return float(value)


def volume_check(baseline: int, observed: int, minimum: float = 0.75) -> dict:
    """Nhận số hàng nền, số quan sát cùng cửa sổ và ngưỡng tối thiểu.
    Trả {"volume_ratio": float hoặc None, "action": "WARN" hoặc "PASS"}.
    Mẫu số 0 cho tỷ lệ None. Báo lỗi với số hàng âm hoặc ngưỡng ngoài đoạn từ 0 đến 1.
    260/1.000 = 0,26, thấp hơn 0,75 nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    b = _require_finite_number(baseline, "baseline")
    o = _require_finite_number(observed, "observed")
    m = _require_finite_number(minimum, "minimum")
    if not (0.0 <= m <= 1.0):
        raise ValueError("minimum must be within [0, 1]")
    if b == 0:
        return {"volume_ratio": None, "action": "WARN"}
    ratio = o / b
    return {"volume_ratio": ratio, "action": "WARN" if ratio < m else "PASS"}


def _parse_iso_tz(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Timestamp must be an ISO-8601 string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone info")
    return parsed


def freshness_check(checked_at: str, latest_published_at: str, max_minutes: float = 15) -> dict:
    """Nhận thời điểm kiểm và mốc công bố mới nhất dạng ISO-8601 có múi giờ (chấp nhận hậu tố Z).
    Trả {"age_minutes": float, "action": "WARN" hoặc "PASS"}.
    WARN khi tuổi dữ liệu lớn hơn ngưỡng; đúng bằng ngưỡng vẫn PASS.
    Báo lỗi khi thiếu múi giờ, khi mốc công bố nằm sau thời điểm kiểm, hoặc ngưỡng không dương hay không hữu hạn.
    Kiểm 08:20, mốc mới nhất 08:01 cho 19 phút, lớn hơn 15 nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    limit = _require_finite_number(max_minutes, "max_minutes", allow_zero=False)
    t_checked = _parse_iso_tz(checked_at)
    t_latest = _parse_iso_tz(latest_published_at)
    delta_seconds = (t_checked - t_latest).total_seconds()
    if delta_seconds < 0:
        raise ValueError("latest_published_at cannot be after checked_at")
    age_minutes = delta_seconds / 60.0
    return {"age_minutes": round(age_minutes, 4), "action": "WARN" if delta_seconds > limit * 60.0 else "PASS"}


def baseline_band(history: list, observed, sensitivity: float = 3, direction: str = "drop") -> dict:
    """Nhận lịch sử cùng khung giờ, giá trị quan sát, hệ số nhạy và hướng theo dõi.
    Kỳ vọng là trung bình lịch sử, độ lệch chuẩn mẫu (n−1), dải là kỳ vọng ± sensitivity·std.
    Trả {"expected", "lower", "upper", "z_score", "action"} với các số làm tròn 2 chữ số.
    direction nhận "drop", "spike" hoặc "both"; WARN khi quan sát ra ngoài dải về phía theo dõi.
    Độ lệch chuẩn 0 cho z_score None và vẫn WARN nếu quan sát khác kỳ vọng theo hướng theo dõi.
    Báo lỗi khi lịch sử dưới 2 điểm, có giá trị âm, không phải số hoặc không hữu hạn (NaN, vô cực),
    sensitivity ≤ 0 hoặc không hữu hạn, direction lạ.
    Lịch sử 940, 984, 1.020 cho dải 861,13–1.101,53; hôm nay 260 nên z ≈ −18,0 và WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    if direction not in ("drop", "spike", "both"):
        raise ValueError(f"Unsupported direction: {direction}")
    sens = _require_finite_number(sensitivity, "sensitivity", allow_zero=False)
    obs = _require_finite_number(observed, "observed")
    if not isinstance(history, list) or len(history) < 2:
        raise ValueError("history must contain at least 2 points")
    vals = [_require_finite_number(v, "history element") for v in history]
    mean = statistics.mean(vals)
    std = statistics.stdev(vals)
    lower = mean - sens * std
    upper = mean + sens * std
    if std == 0:
        z_score = None
        warn = (direction in ("drop", "both") and obs < mean) or (
            direction in ("spike", "both") and obs > mean
        )
    else:
        z_score = round((obs - mean) / std, 2)
        warn = (direction in ("drop", "both") and obs < lower) or (
            direction in ("spike", "both") and obs > upper
        )
    return {
        "expected": round(mean, 2),
        "lower": round(lower, 2),
        "upper": round(upper, 2),
        "z_score": z_score,
        "action": "WARN" if warn else "PASS",
    }


def _status_share(counts: dict, value: str) -> float:
    if not isinstance(counts, dict) or not counts:
        raise ValueError("counts must be a non-empty dict")
    total = 0.0
    for k, v in counts.items():
        total += _require_finite_number(v, f"count[{k}]")
    if total <= 0:
        raise ValueError("Batch total count must be positive")
    target = _require_finite_number(counts.get(value, 0), f"count[{value}]")
    return target / total


def distribution_check(history: list, observed: dict, value: str = "paid", sensitivity: float = 3) -> dict:
    """Nhận lịch sử số hàng theo trạng thái của từng lô (kết quả GROUP BY status) và lô quan sát.
    Tính tỷ trọng của trạng thái value trong mỗi lô rồi so bằng baseline_band(direction="both").
    Trả {"share", "expected", "lower", "upper", "z_score", "action"}.
    Báo lỗi khi một lô có tổng 0, khi số hàng âm hoặc không phải số.
    Ba lô trước có paid 22 %, 23 %, 21 %; lô thứ tư còn 4 % nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    if not isinstance(history, list):
        raise ValueError("history must be a list of count dicts")
    hist_shares = [_status_share(batch, value) for batch in history]
    obs_share = _status_share(observed, value)
    band = baseline_band(hist_shares, obs_share, sensitivity=sensitivity, direction="both")
    return {"share": round(obs_share, 4)} | band


def slo_check(good: int, total: int, target: float = 0.99) -> dict:
    """Nhận số lượt tốt, tổng số lượt và mục tiêu SLO trong khoảng (0, 1).
    Trả {"sli": float hoặc None, "budget_remaining": float hoặc None, "action": "PASS" hoặc "WARN"}.
    budget_remaining = 1 − bad/((1 − target)·total), có thể âm. Tổng 0 cho None và PASS.
    So tại đúng biên bằng Fraction. Báo lỗi khi good > total, khi số âm, khi target ngoài (0, 1).
    199/200 = 0,995 ≥ 0,99 nên PASS với budget_remaining 0,5.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    if isinstance(good, bool) or not isinstance(good, int) or good < 0:
        raise ValueError("good must be a non-negative integer")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("total must be a non-negative integer")
    if good > total:
        raise ValueError("good cannot exceed total")
    t = _require_finite_number(target, "target", allow_zero=False)
    if not (0.0 < t < 1.0):
        raise ValueError("target must be strictly in (0, 1)")
    if total == 0:
        return {"sli": None, "budget_remaining": None, "action": "PASS"}
    sli_f = Fraction(good, total)
    target_f = Fraction(str(target))
    bad = total - good
    budget_f = 1 - Fraction(bad, total) / (1 - target_f)
    return {
        "sli": round(float(sli_f), 6),
        "budget_remaining": round(float(budget_f), 6),
        "action": "PASS" if sli_f >= target_f else "WARN",
    }
