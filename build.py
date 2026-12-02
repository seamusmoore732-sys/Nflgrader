"""Pulls every NFL game since 2011 from ESPN's public API, derives drama stats,
and writes docs/index.html. Only new games are fetched on later runs."""
import argparse, json, os, re, sys, time, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests

BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "data", "games.json")
ROUND = {1: "WC", 2: "DV", 3: "CC", 5: "SB"}
FIX = {"STL": "LAR", "SD": "LAC", "OAK": "LV"}
S = requests.Session()
S.headers["User-Agent"] = "nfl-game-grader/1.0"


def get(url, params=None, tries=4):
    for i in range(tries):
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(1.5 * (i + 1))
    return None


def secs(clock):
    c = clock or {}
    if isinstance(c.get("value"), (int, float)):
        return float(c["value"])
    m = re.match(r"(\d+):(\d+)", str(c.get("displayValue", "")))
    return int(m[1]) * 60 + int(m[2]) if m else 900.0


def derive(hs, as_, ot, rnd, summ):
    """Return (comeback deficit, decided-late flag, lead changes, legacy 0-10, note)."""
    home_won = hs > as_
    sign = 1 if home_won else -1
    tl = [(1, 900.0, 0)]  # (period, secs left, winner-perspective diff)
    for p in (summ or {}).get("scoringPlays") or []:
        try:
            d = (int(p["homeScore"]) - int(p["awayScore"])) * sign
        except (KeyError, TypeError, ValueError):
            continue
        per = (p.get("period") or {}).get("number", 4)
        tl.append((per, secs(p.get("clock")), d))
    cb = max(0, -min(d for _, _, d in tl))
    lc, last = 0, 0
    for _, _, d in tl:
        s = (d > 0) - (d < 0)
        if s:
            if last and s != last:
                lc += 1
            last = s
    fin, go = 0, None
    for i in range(1, len(tl)):
        if tl[i][2] > 0 >= tl[i - 1][2]:
            go = tl[i]
    if go and (go[0] >= 5 or (go[0] == 4 and go[1] <= 120)):
        fin = 1
    wp = [x.get("homeWinPercentage") for x in (summ or {}).get("winprobability") or []]
    wp = [x for x in wp if isinstance(x, (int, float))]
    if wp:
        if max(wp) > 1.5:
            wp = [x / 100 for x in wp]
        w = [x if home_won else 1 - x for x in wp]
        minwp = min(w)
        cross = sum(1 for a, b in zip(w, w[1:]) if (a - .5) * (b - .5) < 0)
    else:
        minwp, cross = max(0, .5 - cb / 40), lc
    lg = 4 * min(1, (.5 - minwp) / .5) + 2 * min(lc, 8) / 8 + 2 * min(cross, 10) / 10
    lg += 1 if ot else 0
    lg += {"SB": 1, "CC": .5}.get(rnd, 0)
    lg += .5 if fin and abs(hs - as_) <= 3 else 0
    lg = round(min(10, max(0, lg)), 1)
    note = f"{lc} lead changes" + (f", winner trailed by {cb}" if cb >= 10 else "") + (", overtime" if ot else "")
    return cb, fin, lc, lg, note


def season_games(year, start_year):
    reg = 18 if year >= 2021 else 17
    for st, weeks in ((2, range(1, reg + 1)), (3, (1, 2, 3, 5))):
        for wk in weeks:
            d = get(f"{BASE}/scoreboard", {"dates": year, "seasontype": st, "week": wk, "limit": 100})
            for ev in (d or {}).get("events", []):
                if not ev.get("status", {}).get("type", {}).get("completed"):
                    continue
                comp = ev["competitions"][0]["competitors"]
                h = next(c for c in comp if c["homeAway"] == "home")
                a = next(c for c in comp if c["homeAway"] == "away")
                ab = lambda c: FIX.get(c["team"]["abbreviation"], c["team"]["abbreviation"])
                yield {"id": ev["id"], "y": year, "r": "RG" if st == 2 else ROUND.get(wk, "SB"),
                       "a": ab(a), "h": ab(h), "as": int(a["score"]), "hs": int(h["score"]),
                       "ot": 1 if ev["status"].get("period", 4) > 4 else 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=2011)
    ap.add_argument("--end", type=int, default=None)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    today = dt.date.today()
    end = args.end or (today.year if today.month >= 9 else today.year - 1)
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    todo = []
    for y in range(args.start, end + 1):
        for g in season_games(y, args.start):
            if g["id"] not in cache:
                todo.append(g)
        print(f"{y}: {len(todo)} new games so far", flush=True)

    def work(g):
        summ = get(f"{BASE}/summary", {"event": g["id"]})
        cb, fin, lc, lg, note = derive(g["hs"], g["as"], g["ot"], g["r"], summ)
        return g["id"], [g["y"], g["r"], g["a"], g["h"], g["as"], g["hs"], g["ot"], cb, fin, lg, note]

    try:
        with ThreadPoolExecutor(args.workers) as ex:
            for i, (k, row) in enumerate(ex.map(work, todo), 1):
                cache[k] = row
                if i % 200 == 0:
                    print(f"  {i}/{len(todo)}", flush=True)
    finally:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump(cache, open(CACHE, "w"), ensure_ascii=False)
    ov = json.load(open(os.path.join(HERE, "overrides.json")))
    rows = []
    for row in cache.values():
        row = list(row)
        key = f"{row[0]}|{row[1]}|{'-'.join(sorted([row[2], row[3]]))}"
        if key in ov:
            row[9], row[10] = ov[key]
        rows.append(row)
    rows.sort(key=lambda r: (-r[0], r[1]))
    html = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    html = html.replace("__DATA__", json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    html = html.replace("__UPDATED__", f"{len(rows)} games \u00b7 updated {today:%b %d, %Y}")
    os.makedirs(os.path.join(HERE, "docs"), exist_ok=True)
    open(os.path.join(HERE, "docs", "index.html"), "w", encoding="utf-8").write(html)
    print(f"Wrote docs/index.html with {len(rows)} games")


if __name__ == "__main__":
    main()
