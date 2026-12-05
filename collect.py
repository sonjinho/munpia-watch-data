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

from conversion24 import poll, register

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
    if "--tick" in sys.argv and index and now - datetime.fromisoformat(index["updated"]) < timedelta(hours=4):
        if index.get("conversions24") != state["results"]:
            index["conversions24"] = state["results"]
            write(manifest, index)
        return
    with httpx.Client(follow_redirects=True) as session:
        free = ranking(session, "/best/today")
        time.sleep(2)
        paid = ranking(session, "/best/plsa.eachtoday")
        day["rankings"].append({"ts": stamp, "free": free, "paid": paid})
        if not day["totals"]:
            counts = Counter()
            tagged = 0
            ids = list(dict.fromkeys(n for n in free + paid[:100] if n is not None))
            for novel_id in ids:
                time.sleep(2)
                response = session.get(f"{SITE}/api/v1/pc/novel-detail/{novel_id}", timeout=30)
                if response.status_code in (403, 404):
                    continue
                response.raise_for_status()
                info = (response.json().get("result") or {}).get("novelInfo")
                if not info:
                    continue
                register(state, novel_id, info, time.time_ns() // 1_000_000)
                day["totals"].append([stamp, novel_id, info["viewCount"], info["preferenceCount"]])
                names = {t["title"] for t in info.get("tags") or [] if t.get("title")}
                if names:
                    counts.update(names)
                    tagged += 1
            if not day["totals"]:
                raise ValueError("No novel totals received")
            tags = {"total": tagged, "tags": dict(sorted(counts.items()))}
    write(path, day)
    write(state_file, state)
    publish(now, tags, state["results"])


if __name__ == "__main__":
    main()
