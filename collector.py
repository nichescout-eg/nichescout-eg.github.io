#!/usr/bin/env python3
"""Niche Finder collector. Fetches Amazon US and Amazon Egypt public search pages for each term in
terms.txt, keeps only real parsed results in collected.json, rebuilds data.json and index.html.
Backs off (stops that source for the rest of the run) after 2 consecutive blocks. Never invents numbers."""
import json, os, re, sys, time, random, statistics, urllib.parse, datetime
from collections import Counter
import requests
from bs4 import BeautifulSoup

UAS = ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
       "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
       "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0"]
LANGS = ["en-US,en;q=0.9", "en-GB,en;q=0.9"]
TOPN = 24
S = requests.Session()

def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)

def fetch(url):
    time.sleep(random.uniform(4, 8))
    S.headers.update({"User-Agent": random.choice(UAS), "Accept-Language": random.choice(LANGS)})
    try:
        r = S.get(url, timeout=25)
    except Exception as e:
        return None, "request failed: " + type(e).__name__
    return (r.text, None) if r.status_code == 200 else (None, f"HTTP {r.status_code}")

def num(s):
    m = re.match(r"([\d.]+)\s*([KM]?)", s.replace(",", "").strip().upper())
    return int(float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(2)]) if m else None

def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    if soup.find("form", action=re.compile("validateCaptcha")) or "Robot Check" in (soup.title.get_text() if soup.title else ""):
        return None, "captcha"
    total, over = None, False
    m = re.search(r"of (over )?([\d,]+) results", soup.get_text(" "))
    if m: total, over = int(m.group(2).replace(",", "")), bool(m.group(1))
    items = []
    for c in soup.select('div[data-component-type="s-search-result"]'):
        if not c.get("data-asin"): continue
        h2 = c.find("h2"); text = c.get_text(" ", strip=True)
        reviews = 0
        for el in c.find_all("a", attrs={"aria-label": re.compile(r"[\d,]+ ratings?$")}):
            reviews = int(re.match(r"([\d,]+)", el["aria-label"]).group(1).replace(",", "")); break
        b = re.search(r"([\d.,]+[KM]?)\+ bought in past month", text)
        items.append(dict(title=h2.get_text(" ", strip=True) if h2 else "", sponsored=bool(re.search(r"\bSponsored\b", text)),
                          reviews=reviews, bought=num(b.group(1)) if b else None))
    if not items and total is None: return None, "no results parsed"
    return dict(total=total, over=over, items=items), None

STOP = {"the", "a", "for", "set", "pack", "of", "and", "new"}
def brand(t):
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9&'-]*", t):
        if w.lower() not in STOP: return w.lower()

def get_us(term):
    url = "https://www.amazon.com/s?k=" + urllib.parse.quote_plus(term)
    html, err = fetch(url)
    if err: return None, err
    d, err = parse(html)
    if err: return None, err
    org = [i for i in d["items"] if not i["sponsored"]][:TOPN]; bd = [i["bought"] for i in org if i["bought"]]
    return dict(status="OK", url=url, organic_listings_read=len(org), listings_with_badge=len(bd), units_month_lower_bound=sum(bd)), None

def get_eg(term):
    url = "https://www.amazon.eg/s?language=en_AE&k=" + urllib.parse.quote_plus(term)
    html, err = fetch(url)
    if err: return None, err
    d, err = parse(html)
    if err: return None, err
    if d["total"] is None: return None, "no result count"
    org = [i for i in d["items"] if not i["sponsored"]][:TOPN]; rv = [i["reviews"] for i in org]
    bd = [i["bought"] for i in org if i["bought"]]
    tb = Counter(b for b in (brand(i["title"]) for i in org) if b).most_common(1)
    return dict(status="OK", url=url, total_results=d["total"], total_is_floor=d["over"], organic_listings_read=len(org),
                median_reviews=statistics.median(rv) if rv else None, max_reviews=max(rv) if rv else None,
                listings_over_500_reviews=sum(1 for r in rv if r >= 500), units_month_lower_bound=sum(bd),
                top_title_word=tb[0][0] if tb else None, top_title_word_share=round(tb[0][1] / len(org), 2) if tb and org else None), None

def now_cairo():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Africa/Cairo")).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M") + " UTC"

def load_terms():
    out = []
    for l in open("terms.txt", encoding="utf-8"):
        l = l.strip()
        if not l or l.startswith("#"): continue
        t, _, c = l.partition("|"); out.append((t.strip(), c.strip() or "أخرى"))
    return out

def build(st, terms):
    cat = dict(terms); rows = []; latest = ""; complete = 0
    for t, e in st.items():
        u = e.get("us", {})
        if u.get("status") != "OK": continue
        g = e.get("eg", {}); have_eg = g.get("status") == "OK"; q = urllib.parse.quote_plus(t)
        for f in (u.get("fetched_at", ""), g.get("fetched_at", "") if have_eg else ""):
            if f: latest = max(latest, f)
        rows.append(dict(term=t, cat=cat.get(t, "أخرى"),
            us=dict(units=u["units_month_lower_bound"], badge_listings=u["listings_with_badge"], read=u["organic_listings_read"]),
            eg=(dict(results=g["total_results"], floor=g["total_is_floor"], median_reviews=g["median_reviews"], max_reviews=g["max_reviews"],
                    over500=g["listings_over_500_reviews"], read=g["organic_listings_read"], units=g["units_month_lower_bound"],
                    title_word=g["top_title_word"], title_word_share=g["top_title_word_share"]) if have_eg else None),
            partial=(not have_eg), meta=None, ali=None,
            links=dict(us=u["url"],
                eg=(g["url"] if have_eg else "https://www.amazon.eg/s?language=en_AE&k=" + q),
                meta="https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=EG&media_type=all&q=" + q,
                ali="https://www.alibaba.com/trade/search?SearchText=" + q)))
        if have_eg: complete += 1
    rows.sort(key=lambda r: (0 if r["eg"] else 1, r["term"]))
    day, _, hm = (latest or "unknown").partition(" ")
    d = dict(snapshot_date=day, snapshot_time=(hm + " بتوقيت القاهرة") if hm else "", source="amazon.com و amazon.eg (صفحات البحث العامة)", rows=rows)
    json.dump(d, open("data.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    html = open("template.html", encoding="utf-8").read().replace("/*DATA*/", "window.NICHE_DATA=" + json.dumps(d, ensure_ascii=False) + ";")
    open("index.html", "w", encoding="utf-8").write(html)
    return len(rows), complete

def main():
    terms = load_terms()
    st = json.load(open("collected.json", encoding="utf-8")) if os.path.exists("collected.json") else {}
    budget = float(os.environ.get("BUDGET_SECONDS", "420")); t0 = time.time()
    blocked = {"us": 0, "eg": 0}; got = 0
    if "--build-only" not in sys.argv:
        for t, _ in terms:
            if time.time() - t0 > budget: log("time budget reached"); break
            if blocked["us"] >= 2 and blocked["eg"] >= 2: log("both sources blocked twice: backing off, stopping this run"); break
            e = st.setdefault(t, {})
            for k, fn in (("us", get_us), ("eg", get_eg)):
                if e.get(k, {}).get("status") == "OK" or blocked[k] >= 2: continue
                r, err = fn(t)
                if r: r["fetched_at"] = now_cairo(); e[k] = r; blocked[k] = 0; got += 1; log("ok", k, t)
                else: blocked[k] += 1; log("BLOCK", k, t, err)
        st = {t: v for t, v in st.items() if v}
        json.dump(st, open("collected.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n, complete = build(st, terms)
    log(f"new fetches {got} | blocks {blocked} | products {n} ({complete} complete, {n-complete} US-only) of {len(terms)} terms")

if __name__ == "__main__":
    main()
