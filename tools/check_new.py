"""Has any supermarket published a newer brochure than the one Ka-Ching! has?

Cheap check (plain web requests, no downloads): reads each store's brochure page and takes a fingerprint
(viewer link + promo dates, PDF file name, catalogue ids). Compares with the fingerprints of the brochures
already in the app (seen.json). Prints JSON: {slug: {"status": "new"|"same"|"error", "title", "dates", "url", "fp"}}.
Usage:
  python3 -I check_new.py <seen.json>            check (does not change seen.json)
  python3 -I check_new.py <seen.json> --init     record the current brochures as already in the app
  python3 -I check_new.py <seen.json> --mark slug   after fetching that store, record its current brochure as seen
  python3 -I check_new.py <seen.json> --news news.json   also write the result for the app (runs free on GitHub Actions)
"""
import json, re, sys, ssl, html, datetime, urllib.request
CTX = ssl.create_default_context(cafile="/root/.ccr/ca-bundle.crt") if __import__("os").path.exists("/root/.ccr/ca-bundle.crt") else ssl.create_default_context()
UA = {"User-Agent": "Mozilla/5.0 (KaChing grocery app)"}
NAMES = {"dream-price": "Dream Price", "gsr": "GSR", "intermart": "Intermart", "super-u": "Super U", "way": "WAY",
         "family-supermarket": "Family Supermarket", "lolo": "Lolo", "kingsavers": "KingSavers", "winners": "Winners",
         "carrefour": "Carrefour", "myfamily-grocer": "MyFamily Grocer"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), context=CTX, timeout=40).read().decode("utf-8", "replace")


def ebrochures(slug):
    s = get(f"https://e-brochures.mu/{slug}")
    src = re.search(r'<iframe[^>]*src="([^"]+)"', s)
    dates = re.search(r"Promos? du[^<]{4,60}", s)
    h = re.search(r"hash=([A-Za-z0-9=+/]+)", src.group(1)) if src else None
    if not h: return None
    d = html.unescape(dates.group(0)).strip() if dates else ""
    return {"fp": h.group(1) + "|" + d, "title": NAMES[slug] + " brochure", "dates": d, "url": f"https://e-brochures.mu/{slug}"}


def lolo():
    s = get("https://lolohyper.mu/brochure/").replace("\\/", "/")
    m = re.findall(r"https://lolohyper\.mu/wp-content/uploads/[^\"' ]+\.pdf", s)
    m = [x for x in m if "LOLO" in x.upper()] or m
    if not m: return None
    f = m[-1].rsplit("/", 1)[1]
    return {"fp": f, "title": f, "dates": "", "url": "https://lolohyper.mu/brochure/"}


def kingsavers():
    s = get("https://brochure.kingsavers.mu/")
    m = re.findall(r"/pdf/(\d+)\.pdf", s)
    if not m: return None
    i = max(m, key=int)
    return {"fp": i + ".pdf", "title": f"KingSavers brochure {i}", "dates": "", "url": "https://brochure.kingsavers.mu/"}


def winners():
    s = html.unescape(get("https://www.winners.mu/ebrochure"))
    m = re.findall(r"https://winner-s\.paperturn-view\.com/([a-z0-9-]+)\?pid=(\w+)", s)
    if not m: return None
    slug, pid = m[0]
    return {"fp": pid + "|" + slug, "title": slug.replace("-", " ").capitalize(), "dates": "", "url": "https://www.winners.mu/ebrochure"}


def carrefour():
    s = get("https://carrefourmaurice.com/catalogues/carrefour")
    cards = re.findall(r'class="title">([^<]+)</div>\s*<div class="subtitle">([^<]+)</div>.*?data-flipping-book-id="(\d+)"', s, re.S)
    if not cards: return None
    items = sorted({c[2]: f"{html.unescape(c[0]).strip()} ({html.unescape(c[1]).strip()})" for c in cards}.items())
    return {"fp": [i for i, _ in items], "title": "; ".join(t for _, t in items), "dates": "", "url": "https://carrefourmaurice.com/catalogues/carrefour", "items": dict(items)}


def myfamily():
    s = get("https://myfamilygrocer.mu/specials/")
    pdfs = sorted({p.rsplit("/", 1)[1] for p in re.findall(r"wp-content/uploads/[^\"' ]+\.pdf", s) if "loyalty" not in p.lower() and "tc-" not in p.lower()})
    if not pdfs: return None
    return {"fp": pdfs, "title": "; ".join(pdfs), "dates": "", "url": "https://myfamilygrocer.mu/specials/"}


MUC = {"dream-price": "dreamprice", "gsr": "gsr", "intermart": "intermart", "super-u": "super-u", "lolo": "lolo-hyper", "winners": "winners"}


def muc(slug):
    """Backup source: mu-catalogues.com lists the current catalogue of several chains with its dates."""
    s = html.unescape(get(f"https://mu-catalogues.com/{MUC[slug]}-catalogues"))
    t = re.sub(r"<[^>]+>", "\n", re.sub(r"<script.*?</script>|<style.*?</style>", "", s, flags=re.S))
    d = re.search(r"\b(\d{1,2} [A-Z][a-z]+(?: \d{4})? - \d{1,2} [A-Z][a-z]+ \d{4})\b", t)
    if not d: return None
    return {"fp": "muc|" + d.group(1), "title": NAMES[slug] + " catalogue", "dates": d.group(1),
            "url": f"https://mu-catalogues.com/{MUC[slug]}-catalogues"}


CHECKS = {**{s: (lambda s=s: ebrochures(s)) for s in ["dream-price", "gsr", "intermart", "super-u", "way"]},
          "lolo": lolo, "kingsavers": kingsavers, "winners": winners, "carrefour": carrefour, "myfamily-grocer": myfamily}


def is_new(cur, old):
    if old is None: return True
    if isinstance(cur, list): return any(x not in old for x in cur)
    return cur != old


def main():
    seen_p = sys.argv[1]; args = sys.argv[2:]
    try: seen = json.load(open(seen_p))
    except Exception: seen = {}
    only = args[args.index("--mark") + 1] if "--mark" in args else None
    out = {}
    for slug, fn in CHECKS.items():
        if only and slug != only: continue
        try:
            r = fn(); err = None if r else "no brochure link found on the page"
        except Exception as e:
            r, err = None, str(e)[:120]
        old = (seen.get(slug) or {}).get("fp")
        if not r and slug in MUC:                      # store's own site is down: ask mu-catalogues.com instead
            try:
                r = muc(slug)
            except Exception as e:
                r = None; err += "; mu-catalogues: " + str(e)[:60]
            if r: old = (seen.get(slug) or {}).get("muc_fp")
        if not r: out[slug] = {"status": "error", "error": err}; continue
        r["status"] = "new" if is_new(r["fp"], old) else "same"
        if isinstance(r["fp"], list) and old: r["added"] = [x for x in r["fp"] if x not in old]
        r["name"] = NAMES[slug]; out[slug] = r
    if "--init" in args or only:
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for slug, r in out.items():
            if r["status"] != "error":
                fp = r["fp"]
                if isinstance(fp, list) and isinstance((seen.get(slug) or {}).get("fp"), list):
                    fp = sorted(set(fp) | set(seen[slug]["fp"]))    # keep skipped ones (e.g. expired inserts) as seen
                prev = seen.get(slug) or {}
                if str(fp).startswith("muc|"):
                    seen[slug] = {**prev, "muc_fp": fp, "seen": now}; continue
                seen[slug] = {"fp": fp, "title": r.get("title", ""), "dates": r.get("dates", ""), "seen": now}
                if slug in MUC:
                    try:
                        m = muc(slug)
                        if m: seen[slug]["muc_fp"] = m["fp"]
                    except Exception:
                        if prev.get("muc_fp"): seen[slug]["muc_fp"] = prev["muc_fp"]
        json.dump(seen, open(seen_p, "w"), ensure_ascii=False, indent=1)
    if "--news" in args:
        np_ = args[args.index("--news") + 1]
        try: old = json.load(open(np_)).get("stores", {})
        except Exception: old = {}
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stores = {}
        for slug, r in out.items():
            if r["status"] == "new":
                prev = old.get(slug) or {}
                stores[slug] = {"state": "new", "name": r.get("name", NAMES[slug]), "title": r.get("title", ""), "dates": r.get("dates", ""),
                                "url": r.get("url", ""), "found": prev.get("found") if prev.get("state") == "new" else now}
            elif r["status"] == "error":
                stores[slug] = {"state": "error", "name": NAMES[slug], "error": r.get("error", "")}
        json.dump({"checked": now, "stores": stores}, open(np_, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
