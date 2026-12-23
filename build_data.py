"""python build_data.py [path/to/tenders_live.csv]  -> tenders.json"""
import csv, json, sys, datetime as dt
src = sys.argv[1] if len(sys.argv) > 1 else "out/tenders_live.csv"
EAT = dt.timezone(dt.timedelta(hours=3))
now = dt.datetime.now(EAT)
seen, out = set(), []
for r in csv.DictReader(open(src, encoding="utf-8-sig")):
    if r["kind"] == "disposal": continue
    s = r["deadline"].strip().replace("T", " ")
    try:
        has_time = len(s) >= 16 and s[11:16] != "00:00"
        d = dt.datetime.fromisoformat(s[:16] if has_time else s[:10] + " 23:59").replace(tzinfo=EAT)
    except ValueError:
        continue
    title = " ".join(r["title"].split())
    key = (r["buyer"], title.upper(), r["deadline"])
    if d < now or key in seen: continue
    seen.add(key)
    out.append({"id": r["ocid"], "title": title, "buyer": " ".join(r["buyer"].split()), "sector": r["sector"],
                "ref": r["tender_ref"], "closes": d.isoformat(), "hasTime": has_time,
                "addendum": r["addendum_added"] in ("1", "True", "true")})
out.sort(key=lambda x: x["closes"])
json.dump({"updated": now.isoformat(timespec="minutes"), "tenders": out}, open("tenders.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(len(out), "open tenders written to tenders.json")
