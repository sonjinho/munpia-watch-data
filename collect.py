"""Collect public Today Best statistics. All dates in the feed use Korea time."""
import hashlib
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from conversion24 import millis, poll, register
from tracking import accept_ranking, latest_needed, next_batch, record_detail, seed, stop_paid_details

KST = timezone(timedelta(hours=9))
DAILY = Path("daily")
SITE = "https://www.munpia.com"


def write(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode())


def publish(updated, tag_stats, results):
    cutoff = (updated.date() - timedelta(days=29)).isoformat()
    days = {}
    for path in sorted(DAILY.glob("????-??-??.json")):
        if path.stem < cutoff:
            path.unlink()
        else:
            days[path.stem] = hashlib.sha256(path.read_bytes()).hexdigest()
    write(Path("manifest.json"), {"version": 1, "updated": updated.isoformat(),
                                  "days": days, "tagStats": tag_stats, "conversions24": results})


def ranking(session, path):
    response = session.get(SITE + path, params={"displayType": "GRID"}, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    ranks = {}
    for i, link in enumerate(soup.select(".novel-top5 a.novel-wrap, .best-rank-list > a[href]"), 1):
        match = re.search(r"/novel/detail/(\d+)", link.get("href", ""))
        if not match:
            continue
        num = link.select_one(".num")
        rank = int(num.get_text(strip=True)) if num else i
        ranks[rank] = int(match[1])
    if not ranks:
        raise ValueError("Incomplete ranking: " + path)
    return [ranks.get(n) for n in range(1, max(ranks) + 1)]


def main():
    now = datetime.now(KST)
    stamp = int(now.timestamp() * 1000)
    DAILY.mkdir(exist_ok=True)
    path = DAILY / (now.date().isoformat() + ".json")
    day = json.loads(path.read_bytes()) if path.exists() else {"rankings": [], "totals": []}
    manifest = Path("manifest.json")
    index = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    tags = index.get("tagStats", {"total": 0, "tags": {}})
    state_file = Path("conversion24-state.json")
    state = json.loads(state_file.read_bytes()) if state_file.exists() else {"startedAt": stamp, "watch": {}, "results": {}}
    with httpx.Client(follow_redirects=True) as session:
        poll(session, state, SITE)
    write(state_file, state)
    registry = Path("tracking.json")
    if registry.exists():
        tracking = json.loads(registry.read_bytes())
    else:
        tracking = seed(snapshot for file in DAILY.glob("????-??-??.json")
                        for snapshot in json.loads(file.read_bytes())["rankings"])
    for key in state["results"]:
        stop_paid_details(tracking, key)
    active = tracking["active"]
    changed = False
    with httpx.Client(follow_redirects=True) as session:
        if "--tick" not in sys.argv or stamp - tracking["lastRank"] >= 4 * 3600_000:
            try:
                free = ranking(session, "/best/today")
                time.sleep(2)
                paid = ranking(session, "/best/plsa.eachtoday")
            except (httpx.HTTPError, ValueError) as exc:
                if not tracking["lastRank"]:
                    raise
                print(f"Skipping incomplete ranking: {exc}")
            else:
                snapshot = {"ts": stamp, "free": free, "paid": paid}
                day["rankings"].append(snapshot)
                accept_ranking(tracking, snapshot)
                changed = True
        collected = {row[1] for row in day["totals"]}
        next_day = int((now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp() * 1000)
        # Leave room for the next time-sensitive conversion tick.
        deadline = time.monotonic() + 5 * 60
        for key in next_batch(active, stamp):
            if time.monotonic() >= deadline or time.time_ns() // 1_000_000 >= next_day:
                break
            base = f"{SITE}/api/v1/pc/novel-detail/{key}"
            record = active[key]
            try:
                time.sleep(2)
                response = session.get(base, timeout=15)
                response.raise_for_status()
                info = response.json()["result"]["novelInfo"]
                checked = time.time_ns() // 1_000_000
                if info.get("paidSerial") is True:
                    # A pending 24-hour sample is owned by poll(); daily totals can stop now.
                    stop_paid_details(tracking, key)
                    continue
                if latest_needed(record, checked):
                    time.sleep(2)
                    response = session.get(base + "/chapters", params={"page": 1, "size": 1}, timeout=15)
                    response.raise_for_status()
                    chapters = response.json()["result"]["list"]
                    release = millis(chapters[0]["createdAt"]) if chapters else None
                    if release is None:
                        record["due"] = next_day
                        continue
                else:
                    release = record["release"]
                views, preferences = info["viewCount"], info["preferenceCount"]
                names = sorted({t["title"] for t in info.get("tags") or [] if t.get("title")})
                # Record one observation on admission or re-entry, even for a dormant novel.
                admission = "release" not in record
                keep = record_detail(tracking, key, release, checked, next_day, names)
                if keep:
                    register(state, int(key), info, checked)
                else:
                    state["watch"].pop(key, None)
                if (keep or admission) and int(key) not in collected and checked < next_day:
                    day["totals"].append([checked, int(key), views, preferences])
                    collected.add(int(key))
                    changed = True
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                print(f"Skipped detail {key}: {exc}")
                record["due"] = time.time_ns() // 1_000_000 + 3600_000
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (403, 404):
                    record["due"] = max(record["due"], next_day)
    write(registry, tracking)
    write(state_file, state)
    if changed:
        write(path, day)
        counts = Counter(tag for record in active.values() for tag in record.get("tags", []))
        if counts:
            tags = {"total": sum(bool(record.get("tags")) for record in active.values()), "tags": dict(sorted(counts.items()))}
        publish(now, tags, state["results"])
    elif index.get("conversions24") != state["results"] and index:
        index["conversions24"] = state["results"]
        write(manifest, index)


if __name__ == "__main__":
    main()
