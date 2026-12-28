"""
ppip_clean.py - DataLabs: PPIP (OCDS) -> clean tables. Stdlib only.

  python ppip_clean.py 2025.jsonl.gz 2026.jsonl.gz          # any number of year files (or full.jsonl.gz)
Writes into ./out/ :
  tenders.csv          one row per tender (deduped by ocid, latest release wins)
  awards.csv           one row per award, with sector + outlier flag
  benchmark.csv        award price percentiles per sector x buyer_type (outliers excluded)
  supplier_leads.csv   suppliers with 2+ clean wins in a sector (proven bidders)
  review_sample.csv    60 random titles + predicted sector -> HAND-CHECK THIS before trusting the classifier
"""
import csv, gzip, json, os, random, re, statistics as st, sys
from collections import Counter, defaultdict

OUT = "out"

# ---- first-pass sector rules: ORDER MATTERS (first match wins). Tune using review_sample.csv ----------
SECTORS = [
    # [v3.2] "Purchase of Land for Proposed Drilling of ... Borehole" is a land purchase, not drilling work
    ("land_property",   r"\b(purchase of land|acquisition of land|land acquisition|buying of land|purchase of plot)\b"),
    # [v3] rule order = priority. Strict, unambiguous rules first.
    ("consultancy",     r"\b(consultanc\w*|consultany|consultants?|feasibility|advisory|impact assessment)\b"),
    ("ict",             r"\b(laptop|computer|(?:multi-?functional|colou?r|laser|network|ink ?jet)\b[a-z ,-]{0,25}printer|photocopier|server|software|scanner|office ?365|microsoft|tracking system|e-?board|cloud|e-?parliament|airtime|bundle|erp|enterprise resource planning|website|portal)\b"),  # [v3] strict ICT BEFORE medical/stationery: "laptops for Dept of Health", "Office 365"
    ("roads_works",     r"\b(road|bridge|culvert|murram|gravel|grading|drainage|footbridge|bitumen|tarmac|paving|cabro)\b"),
    ("hardware_tools",  r"\b(dispenser|kettle|fridge|refrigerator|microwave)\b"),  # [v3.1] appliances: "water dispenser" is not water infrastructure
    ("water_sanitation", r"\b(water|reticulation|borehole|sewer|sewerage|pipeline|pipe|piping|plumbing|dam|earth ?dam|spring|canal|irrigation|sanitation|sludge|pan|tank|pump)\b"),
    ("energy_electrical", r"\b(solar|electrical|transformer|lighting|street ?lighting|luminaires?|luminaries|generator|power|street ?light|floodlight|highmast|mast|battery|batteries|earthing)\b"),
    ("building_construction", r"\b(construction|building|renovation|rehabilitation|refurbish\w*|upgrading|extension|completion|classroom|hostel|toilet|ablution|latrine|fence|fencing|perimeter|stall|market|shed|shede|roofing|restoration|fit-?outs?|finishes|housing|build)\b"),  # [v3.1] housing/build: "design, finance, build and sale of affordable housing" matched consultancy via "design"
    ("insurance_finance", r"\b(insurance|group life|work injury|personal accident|accident cover|medical cover|indemnity|actuarial|banking)\b"),  # [v3] before vehicles ("motor vehicle insurance"); removed "financial": "financial year" was matching it
    ("medical_health",  r"\b(medical|oxygen|drug|pharmaceutical|hospital|laborator\w*|reagent|ppe|health|dental|surgical|vaccine|ambulance|nutrition)\b"),
    ("ict2",            r"\b(ict|software|network\w*|digital|cctv|internet|data|licen[cs]e|wi-?fi|lan|wan|cabling|biometric|pabx|telephone|telephony)\b"),
    ("ict_system",      r"\b(system)\b"),   # [v3.4] generic "system" is ICT only when no engineering word vetoes it (see NON_ICT_SYSTEM)
    ("security_services", r"\b(security (guard|service)|guarding|surveillance|alarm|fire)\b"),
    ("leasing_property", r"\b(lease|leasing|rent|rental|tenancy|hire|hiring|parking)\b"),  # [v3] before vehicles: "motor vehicle parking facilities"
    ("travel_transport", r"\b(air ?tickets?|travel|flight|ticket|ticketing|transport\w*)\b"),
    ("vehicles_fuel",   r"\b(vehicle|motor|tyre|fuel|lubricant|spare parts|servicing|garage|tractor|machinery|plant hire|engine|caterpillar|automotive)\b"),
    ("food_catering",   r"\b(food|catering|ration|foodstuff|meal|milk|grain|maize|bean|meat|beef|tea|sugar|rice|flour|bread|vegetable|fruit|beverage)\b"),
    ("hospitality_events", r"\b(hotel|accommodation|conference|conferencing|confrence|venue|event|workshop|boarding|meeting)\b"),  # [v3] removed "training": matched "training materials for engineering dept"
    ("education_sports", r"\b(sports?|books?|textbooks?|teaching|learning|trophy|trophies|jersey|balls?)\b"),
    ("stationery_office", r"\b(stationery|stationeries|stationary|furniture|locker|chair|seater|sofa|bed|desk|table|mattress|shelves|cabinet|office|printing|toner|tonner|cartridge|uniform|branded|branding|banner|regalia)\b"),
    ("professional_services", r"\b(legal|advocate|auctioneer\w*|valuer|valuation|audit|accounting|recruitment|media|advertis\w*|publicity|photography|public participation|translation)\b"),
    ("cleaning_services", r"\b(cleaning|janitorial|fumigation|sanitary ?(service|disposal|waste)\w*|detergent|waste|garbage|refuse)\b"),  # [v3] "sanitary towels" is a good, not a cleaning service
    ("hardware_tools",  r"\b(hardware|tool|paint|nail|cement|timber|ironmongery|kitchen\w*|building materials)\b"),
    ("consultancy",     r"\b(design|study|survey|architect\w*)\b"),
    ("agriculture",     r"\b(seed|seedling|tree|firewood|forest|plantation|grass|hay|fodder|fertili[sz]er|livestock|agro\w*|farm\w*|crop|pesticide|veterinary|fish\w*)\b"),
]
# keywords are written singular; this makes every rule also match plurals (road -> roads, foods, pharmaceuticals)
SECTORS = [(n, p[:-2] + "(?:s|es)?" + p[-2:]) for n, p in SECTORS]
SECTORS = [("ict" if n == "ict2" else n, p) for n, p in SECTORS]
# [v3] KeRRA/KURA road jobs often have no word "road": "E7242: MAZIWA-KAPKET", "ROUTINE MAINTENANCE AND SPOT IMPROVEMENT OF ..."
ROAD_JOB_RX = re.compile(r"(routine|rountine|periodic) maintenance|spot improvement|^\s*[a-z]{1,2}\d{3,6}\b", re.I)
SITE_JOB_RX = re.compile(r"\b(primary|secondary|school|dispensary|ecde|chief'?s office|police|church|stadium|hall|block|house|gate)\b", re.I)
# [v3] kind: what sort of notice this is (a contractor cares: prequalification and disposals are not normal bids)
NON_ICT_SYSTEM = re.compile(r"filtration|fuel|irrigation|drainage|water|pipe|fire|solar|cooling|conditioning|hvac|sewer|power|lighting|boiler|pump|hydraulic|ventilation|brake|exhaust|heating|oil", re.I)
WORKS_ICT_RX = re.compile(r"\b(centre|center|complex|block|building|laborator\w*|hub)\b", re.I)   # "PROPOSED ICT CENTRE COMPLEX AT ... SCHOOL" is building work
KIND = [("prequalification", re.compile(r"pre-?qualification|registration of suppliers|supplier registration|\bpanel\b|\bregistration\b", re.I)),
        ("disposal", re.compile(r"\b(disposal|sale of|auction|obsolete|unserviceable)\b", re.I)),
        ("framework", re.compile(r"framework", re.I))]
def kind_of(title):
    for k, rx in KIND:
        if rx.search(title or ""):
            return k
    return "tender"


LEGAL = re.compile(r"\b(ltd|limited|llc|inc|plc|co|company|\(k\)|\(e\.a\.?\))\b\.?", re.I)

SECTORS = [(n, re.compile(p, re.I)) for n, p in SECTORS]

def sector_of(title, category):
    t = title or ""
    for name, rx in SECTORS:
        if rx.search(t):
            if name == "ict_system":                       # [v3.4]
                if NON_ICT_SYSTEM.search(t): continue
                name = "ict"
            if name == "ict" and (category or "").lower() == "works" and WORKS_ICT_RX.search(t):
                return "building_construction"
            return name
    cat = (category or "").lower()
    if cat == "works":  # [v3] no keyword hit: use works-specific patterns before giving up
        if ROAD_JOB_RX.search(t): return "roads_works"
        if SITE_JOB_RX.search(t): return "building_construction"
    return {"works": "works_unclassified", "goods": "other_goods", "services": "other_services"}.get(cat, "other")  # [v2] works fallback was building_construction: inflated it to 21%

def fix_mojibake(s):
    """[v3.3] the portal sometimes double-encodes: "MUNGâ€™ORE" should be "MUNG’ORE". Undo it when it round-trips cleanly."""
    if s and ("\u00e2\u20ac" in s or "\u00c3" in s):
        try: return s.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError): return s
    return s

def norm_name(s):
    s = re.sub(r"\s+", " ", fix_mojibake(s or "").strip())
    return s

def name_key(s):
    k = LEGAL.sub(" ", (s or "").lower())
    k = re.sub(r"[^a-z0-9 ]", " ", k)
    return re.sub(r"\s+", " ", k).strip()

def buyer_type(name):
    n = (name or "").lower()
    return "county" if "county" in n else "national"

def pct(sorted_vals, p):
    return sorted_vals[int(p * (len(sorted_vals) - 1))]

def load(paths):
    best = {}  # ocid -> (date, record): same tender can reappear in later releases, keep the latest
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                k, d = r.get("ocid"), r.get("date") or ""
                if k and (k not in best or d > best[k][0]):
                    best[k] = (d, r)
        print(f"loaded {path}: {len(best)} distinct tenders so far")
    return [r for _, r in best.values()]

VERSION = "v3.4"  # [v3] printed at start so you can see you are running the file you think you are

def main(paths):
    print(f"ppip_clean.py {VERSION}")
    os.makedirs(OUT, exist_ok=True)
    recs = load(paths)
    tenders, awards = [], []
    for r in recs:
        t = r.get("tender") or {}
        title = norm_name(t.get("title"))
        buyer = norm_name((r.get("buyer") or {}).get("name"))
        sec = sector_of(title, t.get("mainProcurementCategory"))
        # [cleaning] tenderPeriod.startDate is a placeholder in ~2/3 of records -> publish date = release date
        tenders.append({"ocid": r.get("ocid"), "published": (r.get("date") or "")[:10],
                        "deadline": ((t.get("tenderPeriod") or {}).get("endDate") or "")[:10],
                        "buyer": buyer, "buyer_key": name_key(buyer), "buyer_type": buyer_type(buyer),
                        "title": title, "kind": kind_of(title), "method": t.get("procurementMethod") or "",
                        "category": t.get("mainProcurementCategory") or "", "sector": sec,
                        "has_award": int(bool(r.get("awards")))})
        for aw in r.get("awards") or []:
            v = aw.get("value") or {}
            amt = v.get("amount")
            if not isinstance(amt, (int, float)) or amt <= 0:
                continue
            for s in (aw.get("suppliers") or [{}]):
                nm = norm_name(s.get("name"))
                awards.append({"ocid": r.get("ocid"), "award_date": (aw.get("date") or r.get("date") or "")[:10],
                               "buyer": buyer, "buyer_type": buyer_type(buyer), "title": title, "sector": sec,
                               "supplier": nm, "supplier_key": name_key(nm), "amount": float(amt),
                               "currency": v.get("currency") or ""})
    # [outliers] flag awards > 20x their sector's p90, or >= KES 1bn. Heuristic: tune after hand review.
    by_sec = defaultdict(list)
    for a in awards: by_sec[a["sector"]].append(a["amount"])
    p90 = {s: pct(sorted(v), .9) for s, v in by_sec.items() if len(v) >= 20}
    for a in awards:
        lim = 20 * p90[a["sector"]] if a["sector"] in p90 else 1e9
        a["outlier"] = int(a["amount"] > lim or a["amount"] >= 1e9)

    def write(name, rows):
        if not rows: return
        with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        print(f"wrote out/{name}: {len(rows)} rows")
    write("tenders.csv", tenders); write("awards.csv", awards)

    # benchmark: robust percentiles, outliers excluded
    grp = defaultdict(list)
    for a in awards:
        if not a["outlier"]: grp[(a["sector"], a["buyer_type"])].append(a["amount"])
    bench = []
    for (s, bt), v in sorted(grp.items()):
        if len(v) < 10: continue
        v.sort()
        bench.append({"sector": s, "buyer_type": bt, "n": len(v), "p25": round(pct(v, .25)),
                      "median": round(st.median(v)), "p75": round(pct(v, .75)), "p90": round(pct(v, .9))})
    write("benchmark.csv", bench)

    # proven bidders: 2+ clean wins in one sector (company names only; no contact data exists in this feed)
    wins = defaultdict(lambda: {"wins": 0, "value": 0.0, "name": "", "buyers": Counter()})
    for a in awards:
        if a["outlier"] or not a["supplier_key"]: continue
        w = wins[(a["supplier_key"], a["sector"])]
        w["wins"] += 1; w["value"] += a["amount"]; w["name"] = a["supplier"]; w["buyers"][a["buyer"]] += 1
    leads = [{"supplier": w["name"], "sector": k[1], "wins": w["wins"], "total_value": round(w["value"]),
              "top_buyer": w["buyers"].most_common(1)[0][0]} for k, w in wins.items() if w["wins"] >= 2]
    leads.sort(key=lambda x: (-x["wins"], -x["total_value"]))
    write("supplier_leads.csv", leads)

    # classifier health + hand-check sample (same method that exposed verify.py's false positives)
    c = Counter(t["sector"] for t in tenders)
    print("\nsector share of tenders:")
    for s, n in c.most_common(): print(f"  {s:<22}{n:>7}  {n / len(tenders):.0%}")
    rnd = random.Random(9)  # [v2] new seed = FRESH titles (v1 sample was used to tune the rules, so it is no longer an honest test)
    write("review_sample_v3.csv", [{"title": t["title"], "predicted": t["sector"], "correct?": ""}
                                for t in rnd.sample(tenders, min(60, len(tenders)))])
    print(f"\nawards: {len(awards)} | flagged outliers: {sum(a['outlier'] for a in awards)}"
          f" | distinct supplier names: {len({a['supplier'] for a in awards})}"
          f" -> after key-normalising: {len({a['supplier_key'] for a in awards})}")

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    main(sys.argv[1:])
