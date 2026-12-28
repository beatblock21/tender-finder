"""
ppip_live.py - DataLabs: pull the OPEN tenders from the PPIP public feed (the same JSON the portal's home page uses).
Stdlib only. Read-only GET requests. One run a day is plenty.

  python ppip_live.py --peek        # prints field NAMES + paging info only (no values). Run this first.
  python ppip_live.py               # fetch all pages -> out/tenders_live.csv (same columns ppip_radar.py reads)
  python ppip_live.py --max-pages 3 # small test run
  (a full run takes a few minutes: it pauses whenever the portal's rate limit runs low)

Politeness: identifies itself, waits between pages (portal limit is 60 requests/minute), stops if the limit gets close.
PRIVACY: the feed embeds procurement staff names, phones and emails inside each tender. We keep an ALLOW-LIST of
business fields only and never write personal details to disk (Kenya Data Protection Act).
"""
import argparse, csv, json, os, sys, time, urllib.error, urllib.request
from collections import Counter, defaultdict
from ppip_clean import sector_of, kind_of, name_key, buyer_type, norm_name

UA = "DataLabsBot/1.0 (+datalabssolutions.agent@gmail.com)"
OUT = "out"

def get(url, tries=2):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8")), r.headers
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt + 1 < tries:           # told to slow down: obey Retry-After, once
                wait = int(e.headers.get("Retry-After") or 60); print(f"429: waiting {wait}s"); time.sleep(wait); continue
            sys.exit(f"HTTP {e.code} from {url}: stopping (do not work around this).")
    sys.exit("gave up")

def dig(d, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d

def method_name(s):     # [v1.1] the feed nests the names: procurement_method.title / procurement_category.title
    s = (s or "").lower()
    return "open" if "open" in s else "selective" if ("restricted" in s or "selective" in s) else "direct" if "direct" in s else s

def category_name(s):
    s = (s or "").lower()
    return "works" if "work" in s else "goods" if "good" in s else "services" if ("serv" in s or "consult" in s) else s

def buyer_of(t):   # business name of the procuring entity (NOT the staff member)
    for p in (("pe", "name"), ("procuring_entity", "name"), ("created_by", "pe", "name")):
        v = dig(t, *p)
        if v: return norm_name(v)
    return ""

def peek(base):
    j, h = get(base + "/api/active-tenders")
    print("paging:", {k: j.get(k) for k in ("current_page", "per_page", "last_page", "total")})
    print("rate limit remaining:", h.get("X-RateLimit-Remaining"), "of", h.get("X-RateLimit-Limit"))
    t = (j.get("data") or [{}])[0]
    print("tender fields:", sorted(t.keys()))
    for k, v in t.items():
        if isinstance(v, dict): print(f"  nested '{k}' fields:", sorted(v.keys()))

def learn_maps(rows):
    """Portal gives numeric ids for method/category; learn id -> name from tenders that also exist in the OCDS snapshot."""
    snap = {}
    if os.path.exists(os.path.join(OUT, "tenders.csv")):
        for r in csv.DictReader(open(os.path.join(OUT, "tenders.csv"), encoding="utf-8")): snap[r["ocid"]] = r
    votes = {"method": defaultdict(Counter), "category": defaultdict(Counter)}
    for r in rows:
        s = snap.get(r["ocid"])
        if s:
            votes["method"][r["method_id"]][s["method"]] += 1; votes["category"][r["category_id"]][s["category"]] += 1
    maps = {}
    for f, d in votes.items():
        maps[f] = {}
        for i, c in d.items():
            name, n = c.most_common(1)[0]
            if name and n >= 5 and n / sum(c.values()) >= .8: maps[f][i] = name
        print(f"learned {f} ids:", maps[f] or "none yet (needs overlap with the snapshot)")
    return maps

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--peek", action="store_true")
    ap.add_argument("--base", default="https://tenders.go.ke"); ap.add_argument("--max-pages", type=int, default=300)
    ap.add_argument("--reclass", action="store_true", help="no fetching: re-apply sector/kind rules to the existing out/tenders_live.csv")
    ap.add_argument("--delay", type=float, default=3.0)
    ap.add_argument("--low", type=int, default=12, help="wait for the limit window to refill below this many requests left")
    ap.add_argument("--refill-wait", type=int, default=65)
    a = ap.parse_args()
    if a.peek: return peek(a.base)
    os.makedirs(OUT, exist_ok=True)
    if a.reclass:                                       # [v1.2] after editing the sector rules in ppip_clean.py: seconds, not minutes
        p = os.path.join(OUT, "tenders_live.csv"); rs = list(csv.DictReader(open(p, encoding="utf-8")))
        for r in rs: r["kind"] = kind_of(r["title"]); r["sector"] = sector_of(r["title"], r["category"])
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rs[0].keys())); w.writeheader(); w.writerows(rs)
        return print(f"reclassified {len(rs)} live tenders")
    rows, page, last = [], 1, 1
    while page <= min(last, a.max_pages):
        j, h = get(f"{a.base}/api/active-tenders?page={page}")
        last = int(j.get("last_page") or 1)
        for t in j.get("data") or []:
            if t.get("terminated") in (1, True) or not t.get("ocid"): continue
            title = norm_name(t.get("title")); buyer = buyer_of(t)
            rows.append({"ocid": t["ocid"], "tender_ref": t.get("tender_ref") or "",                       # ---- allow-list only ----
                         "published": (t.get("published_at") or "")[:10], "deadline": (t.get("close_at") or "")[:16],
                         "buyer": buyer, "buyer_key": name_key(buyer), "buyer_type": buyer_type(buyer), "title": title,
                         "method": method_name(dig(t, "procurement_method", "title")), "category": category_name(dig(t, "procurement_category", "title")),
                         "method_id": str(t.get("procurement_method_id") or ""), "category_id": str(t.get("procurement_category_id") or ""),
                         "tender_fee": t.get("tender_fee") or 0, "bid_security_value": t.get("bid_security_value") or "",
                         "bid_security_percent": t.get("bid_security_percent") or "", "addendum_added": t.get("addendum_added") or 0,
                         "is_agpo": t.get("is_agpo") or "", "county_id": dig(t, "pe", "county_id") or dig(t, "created_by", "pe", "county_id") or ""})
        print(f"page {page}/{last}: {len(rows)} tenders so far (rate limit left: {h.get('X-RateLimit-Remaining')})")
        rem = h.get("X-RateLimit-Remaining")
        if rem is not None and int(rem) < a.low and page < last:   # [v1.1] was: stop. Now: wait for the window to refill, then carry on
            print(f"rate limit low ({rem} left): waiting {a.refill_wait}s, then continuing"); time.sleep(a.refill_wait)
        page += 1; time.sleep(a.delay)
    maps = learn_maps(rows)
    for r in rows:
        r["method"] = r["method"] or maps["method"].get(r["method_id"], ""); r["category"] = r["category"] or maps["category"].get(r["category_id"], "")
        r["kind"] = kind_of(r["title"]); r["sector"] = sector_of(r["title"], r["category"]); r["has_award"] = 0
    cols = ["ocid", "published", "deadline", "buyer", "buyer_key", "buyer_type", "title", "kind", "method", "category", "sector", "has_award",
            "tender_ref", "method_id", "category_id", "tender_fee", "bid_security_value", "bid_security_percent", "addendum_added", "is_agpo", "county_id"]
    with open(os.path.join(OUT, "tenders_live.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    print(f"wrote out/tenders_live.csv: {len(rows)} open tenders | fetched {time.strftime('%d %b %Y %H:%M')}")

if __name__ == "__main__":
    main()
