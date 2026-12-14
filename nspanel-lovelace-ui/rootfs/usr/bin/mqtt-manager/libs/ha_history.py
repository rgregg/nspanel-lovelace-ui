"""Recent history of a numeric entity, as a fixed number of evenly spaced points (for sparklines).

Asks Home Assistant's recorder over the existing websocket: long-term statistics first
(`recorder/statistics_during_period`, 5-minute means, only for sensors with a state_class), else the
raw state history (`history/history_during_period`). Each series is cached for 5 minutes and
refreshed in the background; when new points arrive the entity gets an update, so the card showing
it renders again. Callers never wait on Home Assistant.
"""
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from threading import Event, RLock, Thread

import libs.home_assistant as ha

CACHE_SECONDS = 300
RETRY_SECONDS = 60
TIMEOUT_SECONDS = 15

_lock = RLock()
_cache = {}  # (entity_id, hours, points) -> {"series": [...], "expires": t, "pending": bool}


def get_series(entity_id, hours=24.0, points=48):
    """The last `hours` of `entity_id` as `points` values (None where nothing is known); [] at first."""
    points = max(2, min(int(points), 240))
    key = (entity_id, float(hours), points)
    with _lock:
        entry = _cache.setdefault(key, {"series": [], "expires": 0, "pending": False})
        if not entry["pending"] and time.monotonic() >= entry["expires"]:
            entry["pending"] = True
            Thread(target=_refresh, args=(key, entry), daemon=True).start()
        return list(entry["series"])


def _request(message):
    pending = {"event": Event(), "result": None, "error": None}
    call_id = ha.send_message(message, pending=pending)
    if call_id is None:
        return None
    try:
        if not pending["event"].wait(TIMEOUT_SECONDS) or pending["error"] is not None:
            return None
        return pending["result"]
    finally:
        with ha.request_lock:
            if ha.response_buffer.get(call_id) is pending:
                ha.response_buffer.pop(call_id, None)


def _seconds(value):
    """A recorder timestamp (epoch seconds or ms, or ISO text) as epoch seconds."""
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return None


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def samples_from_statistics(result, entity_id):
    rows = result.get(entity_id) if isinstance(result, dict) else None
    samples = []
    for row in rows or []:
        t, v = _seconds(row.get("start")), _number(row.get("mean", row.get("state")))
        if t is not None:
            samples.append((t, v))
    return samples


def samples_from_history(result, entity_id):
    rows = result.get(entity_id) if isinstance(result, dict) else None
    samples = []
    for row in rows or []:
        t = _seconds(row.get("lu", row.get("last_updated", row.get("lc", row.get("last_changed")))))
        if t is not None:
            samples.append((t, _number(row.get("s", row.get("state")))))
    return samples


def bucket(samples, start, end, points):
    """Time-weighted mean of a step series in each of `points` equal buckets from start to end.
    A sample holds its value until the next one; buckets with no known value are None."""
    samples = sorted(samples)
    width = (end - start) / points
    out = []
    index = 0
    current = None
    # The value in force at `start` is the last sample at or before it.
    while index < len(samples) and samples[index][0] <= start:
        current = samples[index][1]
        index += 1
    for b in range(points):
        b_start, b_end = start + b * width, start + (b + 1) * width
        total = weight = 0.0
        cursor = b_start
        while True:
            next_t = samples[index][0] if index < len(samples) else None
            seg_end = b_end if next_t is None or next_t >= b_end else next_t
            if current is not None and seg_end > cursor:
                total += current * (seg_end - cursor)
                weight += seg_end - cursor
            cursor = seg_end
            if next_t is None or next_t >= b_end:
                break
            current = samples[index][1]
            index += 1
        out.append(total / weight if weight > 0 else None)
    return out


def _refresh(key, entry):
    entity_id, hours, points = key
    series = None
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours)
        iso_start, iso_end = start.isoformat(), end.isoformat()
        samples = []
        stats = _request({"type": "recorder/statistics_during_period", "start_time": iso_start, "end_time": iso_end,
                          "statistic_ids": [entity_id], "period": "5minute" if hours <= 48 else "hour",
                          "types": ["mean"]})
        if stats:
            samples = [s for s in samples_from_statistics(stats, entity_id) if s[1] is not None]
        if not samples:
            history = _request({"type": "history/history_during_period", "start_time": iso_start, "end_time": iso_end,
                                "entity_ids": [entity_id], "include_start_time_state": True,
                                "significant_changes_only": False, "minimal_response": True, "no_attributes": True})
            if history:
                samples = samples_from_history(history, entity_id)
        if samples:
            series = bucket(samples, start.timestamp(), end.timestamp(), points)
    except Exception:
        logging.exception("History for %s failed", entity_id)
    changed = False
    with _lock:
        if series is not None:
            changed = series != entry["series"]
            entry["series"] = series
        entry["expires"] = time.monotonic() + (CACHE_SECONDS if series is not None else RETRY_SECONDS)
        entry["pending"] = False
    if changed:
        ha.send_entity_update(entity_id)
