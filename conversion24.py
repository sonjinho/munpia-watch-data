"""Prospective paired 24-hour chapter measurements. All timestamps are Unix milliseconds."""
import time
from datetime import datetime, timedelta, timezone

import httpx

KST = timezone(timedelta(hours=9))
MINUTE = 60_000
DAY = 24 * 60 * MINUTE
WINDOW = 15 * MINUTE
TRACK_LIMIT = 25 * 60 * MINUTE


def millis(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=KST)
    return int(parsed.timestamp() * 1000)


def register(state, nid, info, now):
    switch = millis(info.get("paidConversionOpenAt"))
    if info.get("paidSerial") is not False or not switch or switch <= now:
        return
    key = str(nid)
    current = state["watch"].get(key)
    if key not in state["results"] and (not current or current["switchAt"] != switch):
        state["watch"][key] = {"switchAt": switch}


def sample(row, now):
    if not row:
        return None
    published = millis(row.get("createdAt"))
    count = row.get("viewCount")
    if (published is None or now < published or
            type(count) is not int or count < 0 or type(row.get("num")) is not int or not row.get("id")):
        return None
    return {"n": row["num"], "id": row["id"], "published": published, "at": now, "count": count}


def observe(state, key, rows, now):
    if key in state["results"]:
        return
    watch = state["watch"][key]
    switch = watch["switchAt"]
    if now >= switch + TRACK_LIMIT:
        return
    if switch - 30 * MINUTE <= now < switch:
        latest = max(rows, key=lambda row: row["num"], default=None)
        free = sample(latest, now)
        if free and free["count"] > 0 and latest.get("free") is True:
            watch["free"] = free
        return
    free = watch.get("free")
    if not free or now < switch:
        return
    boundary = next((r for r in rows if r.get("paidConversionBeforeEntry") is True), None)
    if not boundary or boundary["id"] != free["id"] or boundary["num"] != free["n"]:
        return
    first = next((r for r in rows if r["num"] == free["n"] + 1 and r.get("free") is False), None)
    if not first:
        return
    published = millis(first.get("createdAt"))
    if published is None or published < switch:
        return
    watch["due"] = published + DAY
    paid = sample(first, now)
    if paid and published + DAY - WINDOW <= now <= published + DAY:
        state["results"][key] = {"version": 1, "startedAt": state["startedAt"], "switchAt": switch,
                                 "free": free, "paid": paid}
        del state["watch"][key]


def poll(session, state, site):
    for key, watch in list(state["watch"].items()):
        now = time.time_ns() // 1_000_000
        switch = watch["switchAt"]
        due = watch.get("due")
        if (key in state["results"] or (now >= switch and "free" not in watch) or (due and now > due) or now >= switch + TRACK_LIMIT):
            del state["watch"][key]
            continue
        if now < switch - 30 * MINUTE or (due and now < due - WINDOW):
            continue
        if now >= switch and not due and now < switch + DAY - WINDOW:
            continue
        base = f"{site}/api/v1/pc/novel-detail/{key}"
        try:
            response = session.get(base, timeout=15)
            response.raise_for_status()
            info = response.json()["result"]["novelInfo"]
            if millis(info.get("paidConversionOpenAt")) != switch:
                del state["watch"][key]
                register(state, key, info, now)
                continue
            if info.get("paidSerial") is not (now >= switch):
                continue
            time.sleep(1.2)
            if time.time_ns() // 1_000_000 >= switch + TRACK_LIMIT:
                continue
            response = session.get(base + "/chapters", params={"page": 1, "size": 100}, timeout=15)
            response.raise_for_status()
            observe(state, key, response.json()["result"]["list"], time.time_ns() // 1_000_000)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            print(f"Skipped conversion sample {key}: {exc}")
        time.sleep(1.2)
