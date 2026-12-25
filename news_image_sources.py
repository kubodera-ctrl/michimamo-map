"""Check new official feeds for actual, article-bound images.
Source discovery only. No article/image republication, DB, or affiliate activity:
site-level commercial reuse does not establish an individual image's rights.
"""
import json
import re
from collections import Counter
from fetch_police_data import MEDIA, CC0, parse_feed_xml, news_image, clean_text, CRIME_KEYWORDS

SOURCES = (
    {"id": "konan_city",
     "url": "https://www.city.konan.lg.jp/news.rss",
     "rss_policy": "https://www.city.konan.lg.jp/about/site/rss.html",
     "rights_policy": "https://www.city.konan.lg.jp/about/site/1004611.html",
     "policy": "commercial_reuse_with_source_and_third_party_clearance",
     "checked_jst": "2026-12-25", "publication": "held"},
    {"id": "kuma_village",
     "url": "https://www.kumamura.com/dynamic/hpkiji/feed/index.html",
     "rss_policy": "https://www.kumamura.com/kiji0031472/index.html",
     "rights_policy": "https://www.kumamura.com/kiji0031472/index.html",
     "policy": "commercial_rss_reuse_permitted_individual_image_rights_unverified",
     "checked_jst": "2026-12-25", "publication": "held"},
)
MAX_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 100
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"

def fetch_source(source):
    # Exact verified official endpoints only; never follow arbitrary URLs, entry
    # links or image links. A changed feed endpoint must be reviewed separately.
    if source["url"] not in {s["url"] for s in SOURCES}:
        raise ValueError("unreviewed feed")
    import requests
    with requests.get(source["url"], headers={"User-Agent": "MachimamoMAP-RSS/2.1 (+https://machimamo.sumion.net/)"},
                      timeout=(5, 8), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            return None, response.status_code
        data = bytearray()
        for chunk in response.iter_content(16384):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("feed size limit")
        return bytes(data).decode("utf-8-sig"), 200

def examine(xml):
    rows = Counter(items=0, safety_items=0, media_items=0, html_image_items=0,
                   explicit_cc0_items=0, parser_accepted_cc0_items=0,
                   safety_items_with_candidate=0, publishable_images=0)
    for item in parse_feed_xml(xml).findall("./channel/item")[:MAX_ITEMS]:
        rows["items"] += 1
        description = item.findtext("description", "") + " " + item.findtext(CONTENT+"encoded", "")
        title = clean_text(item.findtext("title", ""))
        safe = any(word in (title+" "+clean_text(description)) for word in
             (*CRIME_KEYWORDS, "防犯", "特殊詐欺", "交通安全", "防災", "安全安心"))
        rows["safety_items"] += safe
        nodes = item.findall(".//"+MEDIA+"content") + item.findall(".//"+MEDIA+"thumbnail") + item.findall("enclosure")
        rows["media_items"] += bool(nodes)
        rows["html_image_items"] += bool(re.search(r"<img\b", description, re.I))
        licenses = [n.find(MEDIA+"license") for n in nodes]
        rows["explicit_cc0_items"] += any(x is not None and
            (x.get("href") or x.get("url") or (x.text or "").strip()).rstrip("/")+"/" == CC0
            for x in licenses)
        candidate = bool(news_image(item))
        rows["parser_accepted_cc0_items"] += candidate
        rows["safety_items_with_candidate"] += safe and candidate
    # A municipal source requires attribution and confirmation of ownership and
    # other rights, which current spots records cannot reliably represent.
    # Never return image URLs or article contents or count candidates as published.
    return dict(rows)

def check_sources():
    for source in SOURCES:
        try:
            xml, status = fetch_source(source)
            if xml is None:
                print("OFFICIAL_IMAGE_SOURCE", source["id"], "HTTP", status, "publication=held")
                continue
            print("OFFICIAL_IMAGE_SOURCE", source["id"], json.dumps(examine(xml), sort_keys=True),
                  "publication=held")
        except Exception as exc:
            print("OFFICIAL_IMAGE_SOURCE", source["id"], "ERROR", type(exc).__name__, "publication=held")

if __name__ == "__main__":
    check_sources()
