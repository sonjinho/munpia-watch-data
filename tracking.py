"""Track novels between recorded Today Best appearances. Times are Unix milliseconds."""
from conversion24 import DAY

INACTIVE = 30 * DAY


def ranked_ids(snapshot):
    return {str(n) for source in ("free", "paid") for n in snapshot[source] if n is not None}


def seed(snapshots):
    active = {}
    previous = set()
    last_rank = 0
    for snapshot in sorted(snapshots, key=lambda s: s["ts"]):
        previous = ranked_ids(snapshot)
        for key in previous:
            active.setdefault(key, {})
        last_rank = snapshot["ts"]
    return {"active": active, "ranked": sorted(previous), "lastRank": last_rank}


def accept_ranking(tracking, snapshot):
    current = ranked_ids(snapshot)
    for key in current.difference(tracking["ranked"], tracking.get("paid", {})):
        tracking["active"].setdefault(key, {})
    tracking["ranked"] = sorted(current)
    tracking["lastRank"] = snapshot["ts"]


def next_batch(active, now):
    # Older outstanding checks go first even if a previous run was interrupted.
    return sorted((k for k in active if active[k].get("due", 0) <= now),
                  key=lambda k: (active[k].get("due", 0), int(k)))


def latest_needed(record, now):
    return now - record.get("release", 0) >= INACTIVE


def record_detail(tracking, key, release, now, next_day, names):
    if now - release >= INACTIVE:
        del tracking["active"][key]
        return False
    tracking["active"][key] = {"release": release, "due": min(next_day, release + INACTIVE), "tags": names}
    return True


def stop_paid_details(tracking, key):
    tracking["active"].pop(key, None)
    tracking.setdefault("paid", {})[key] = True
