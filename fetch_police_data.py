from locations import lookup
import html
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.entities import html5
from xml.etree import ElementTree

SUPABASE_URL = "https://ckftozjhdszlwqnylmxv.supabase.co"

GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"
CRIME_KEYWORDS = ("不審者", "声かけ", "公然わいせつ", "つきまとい", "痴漢", "盗撮", "露出", "強盗", "不審車両")
NG_WORDS = ("熱中症", "プロジェクト", "キャンペーン", "映画", "ドラマ", "対策", "イベント", "アウト？", "コラム", "週間", "パトロール", "呼びかけ", "講座")
HEADERS = {"User-Agent": "Michimamo-Safety-News/2.0 (+https://machimamo-map.vercel.app/)"}


def get_supabase():
    from supabase import create_client

    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not key:
        raise ValueError("SUPABASE_SERVICE_ROLE_KEY is missing")
    return create_client(SUPABASE_URL, key)


def cleanup_old_official_spots(supabase) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    supabase.table("spots").delete().is_("created_by","null").in_("category", ["official"]).lt("created_at", cutoff).execute()
    print("🧹 古い公的情報をクリーンアップしました。")


def clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html.unescape(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def extract_address(text: str) -> str | None:
    chars = r"一-龠ぁ-んァ-ヶー"
    patterns = (
        rf"[{chars}]+(?:都|道|府|県)[{chars}]+市[{chars}]+区",
        rf"[{chars}]+(?:都|道|府|県)[{chars}]+(?:区|市|郡|町|村)",
        rf"[{chars}]+市[{chars}]+区",
        rf"[{chars}]+(?:区|市|郡|町|村)",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None


MEDIA = "{http://search.yahoo.com/mrss/}"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"


def news_image(item):
    """Return only a publisher's explicitly reusable item photo; never crawl articles."""
    from urllib.parse import urlsplit
    source = item.find("source")
    publisher = (source.get("url") if source is not None else None) or item.findtext("link") or ""
    try:
        host = urlsplit(publisher).hostname
        if not host or not publisher.startswith("https://"):
            return None
    except ValueError:
        return None
    parents = {child: parent for parent in item.iter() for child in parent}
    for node in (item.findall(".//"+MEDIA+"content") + item.findall("enclosure")
                 + item.findall(".//"+MEDIA+"thumbnail")):
        chain = [node]
        while chain[-1] in parents:
            chain.append(parents[chain[-1]])
        if any(x.find(MEDIA+"restriction") is not None or x.find(MEDIA+"rights") is not None for x in chain):
            continue
        # Never infer a photo licence from a channel, whole article or adjacent content.
        if not (node.findall(MEDIA+"license") or
                (len(chain)>1 and chain[1].tag == MEDIA+"group" and chain[1].findall(MEDIA+"license"))):
            continue
        licenses = [l for x in chain for l in x.findall(MEDIA+"license")]
        if any({v.strip().rstrip("/")+"/" for v in (l.get("href"),l.get("url"),l.text)
                if v and v.strip() and v.strip() != "CC0"} != {CC0} for l in licenses):
            continue
        if node.get("type", "").lower() not in {"image/jpeg", "image/png", "image/webp", "image/avif", ""}:
            continue
        if node.get("medium", "image") != "image" or node.find(MEDIA + "restriction") is not None:
            continue
        url = node.get("url", "")
        if not re.fullmatch(r"https://[a-z0-9.-]+/[a-zA-Z0-9_./%-]+\.(?:jpe?g|png|webp|avif)", url, re.I) or len(url)>1024:
            continue
        parts = urlsplit(url)
        if ".." in parts.path or "%" in parts.path or parts.hostname != host or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}", host):
            continue
        if re.search(r"(?:^|[/_.-])(?:logo|icon|avatar|pixel|banner|default|placeholder|tracking|ads?)(?:[/_.-]|$)",parts.path,re.I):
            continue
        if any(not re.fullmatch("[0-9]{1,5}",node.get(k,"320")) or int(node.get(k,"320"))<120 for k in ("width","height")):
            continue
        return url
    return None


class FeedFormatError(ValueError):
    """A source returned something other than a supported RSS document."""


def parse_feed_xml(xml: str, *, allow_rdf=False):
    """Recover known HTML named entities in malformed RSS, without changing CDATA.
    Unknown entities, document type declarations and other XML faults stay errors.
    """
    # Reject HTML/error pages before attempting repairs and never process a DTD.
    # A plain declaration of RSS is harmless and can be removed without
    # resolving entities or fetching external resources.
    doctype = re.search(r"<!DOCTYPE\s+([A-Za-z0-9:_-]+)", xml[:8192], re.I)
    if doctype and doctype.group(1).lower() != "rss":
        raise FeedFormatError("source returned a non-RSS document")
    if doctype and re.match(r"<!DOCTYPE\s+rss\s*>", xml[doctype.start():], re.I):
        xml = xml[:doctype.start()] + re.sub(r"^<!DOCTYPE\s+rss\s*>", "", xml[doctype.start():], count=1, flags=re.I)
    # An entity/external-subset declaration is intentionally not interpreted.
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.I):
        raise ElementTree.ParseError("DTD or entity declaration is not supported")
    def rss_only(tree):
        if allow_rdf and tree.tag == "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF":
            ns = "{http://purl.org/rss/1.0/}"
            root = ElementTree.Element("rss")
            channel = ElementTree.SubElement(root, "channel")
            for entry in tree.findall(ns + "item"):
                entry.tag = "item"
                for child in entry:
                    if child.tag in {ns+"title", ns+"link", ns+"description"}:
                        child.tag = child.tag[len(ns):]
                channel.append(entry)
            return root
        if tree.tag != "rss":
            raise FeedFormatError("source returned a non-RSS document")
        return tree
    try:
        return rss_only(ElementTree.fromstring(xml))
    except ElementTree.ParseError as exc:
        if "undefined entity" not in str(exc) or re.search(r"<!DOCTYPE|<!ENTITY", xml, re.I):
            raise
        xml_names = {"amp", "lt", "gt", "apos", "quot"}
        def repair(match):
            token = match.group(0)
            if token.startswith(("<![CDATA[", "<!--", "<?")):
                return token
            name = match.group(1)
            decoded = html5.get(name + ";") if name not in xml_names else None
            return "".join(f"&#{ord(char)};" for char in decoded) if decoded else token
        recovered = re.sub(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|&([A-Za-z][A-Za-z0-9]+);", repair, xml, flags=re.S)
        if recovered == xml:
            raise
        result = ElementTree.fromstring(recovered)
        print("RSS: recovered known HTML named entities")
        return rss_only(result)


def article_url(item):
    link=(item.findtext("link") or "").strip()
    if re.fullmatch(r"https://news[.]google[.]com/rss/articles/[A-Za-z0-9_-]{16,2000}[?]oc=5",link):
        return link

def parse_rss(xml: str, limit: int, prefix: str, now: datetime | None = None, *, archive=None) -> list[dict]:
    results = []
    freshness_cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=14)
    root = parse_feed_xml(xml)
    # Reuse the parsed feed and check its entire history before the new-item
    # cutoff and per-lane display limit are applied.
    if archive:
        archive(root.findall('./channel/item'))
    for item in root.findall(".//item"):
        published_text = item.findtext("pubDate", default="").strip()
        if published_text:
            try:
                published_at = parsedate_to_datetime(published_text)
                if published_at.tzinfo is None:
                    published_at = published_at.replace(tzinfo=timezone.utc)
                if published_at < freshness_cutoff:
                    continue
            except (TypeError, ValueError, OverflowError):
                print(f"⚠️ 記事日時を解析できません: {published_text}")
        title = clean_text(item.findtext("title", default=""))
        description = clean_text(item.findtext("description", default=""))
        combined = f"{title} {description}"
        if not any(keyword in combined for keyword in CRIME_KEYWORDS):
            continue
        if any(word in title for word in NG_WORDS):
            continue
        address = extract_address(combined)
        if not address:
            continue
        results.append({
            "title": f"{prefix}{title[:36]}",
            "comment": (description or "報道メディア・自治体発表に基づく地域の安全情報です。")[:160],
            "address": address,
            "category": "official",
        })
        url = article_url(item)
        if url:
            results[-1]["article_url"]=url
        image = news_image(item)
        if image:
            results[-1]["image_url"] = image
        if len(results) >= limit:
            break
    return results


def fetch_rss(url: str, params: dict | None = None) -> str:
    import requests

    # At most one retry per transient outage, never retry 429 or a rejected request.
    for attempt in range(2):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=(4,12))
            if attempt or response.status_code not in (502,503,504) or response.headers.get("Retry-After"):
                response.raise_for_status()
                return response.text
        except (requests.Timeout,requests.ConnectionError):
            if attempt:raise
        time.sleep(2)


def build_search_lanes() -> list[dict]:
    prefectures = ["北海道", "青森", "岩手", "宮城", "秋田", "山形", "福島", "茨城", "栃木", "群馬", "埼玉", "千葉", "神奈川", "新潟", "富山", "石川", "福井", "山梨", "長野", "岐阜", "静岡", "愛知", "三重", "滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山", "鳥取", "島根", "岡山", "広島", "山口", "徳島", "香川", "愛媛", "高知", "福岡", "佐賀", "長崎", "熊本", "大分", "宮崎", "鹿児島", "沖縄"]
    wards = ["千代田区", "中央区", "港区", "新宿区", "文京区", "台東区", "墨田区", "江東区", "品川区", "目黒区", "大田区", "世田谷区", "渋谷区", "中野区", "杉並区", "豊島区", "北区", "荒川区", "板橋区", "練馬区", "足立区", "葛飾区", "江戸川区"]
    crime_query = " OR ".join(CRIME_KEYWORDS)
    lanes = [{"query": f"東京都{ward} ({crime_query})", "limit": 25} for ward in wards]
    lanes.append({"query": f"東京都多摩 ({crime_query})", "limit": 25})
    big = {"神奈川", "埼玉", "千葉", "愛知", "大阪", "兵庫", "福岡"}
    lanes.extend({"query": f"{pref} ({crime_query})", "limit": 30 if pref in big else 25} for pref in prefectures)
    lanes.append({"query": f"(メールけいしちょう OR 防犯メール OR 安全安心メール OR 犯罪情報 OR 不審者情報) ({crime_query})", "limit": 40})
    return lanes


def deduplicate_news(fetched: list[dict]) -> list[dict]:
    """Keep existing title dedup; retain a licensed image from an identical record."""
    unique, positions = [], {}
    seen_urls=set()
    for spot in fetched:
        key = re.sub(r"\s+", "", spot["title"])
        url=spot.get("article_url")
        if key not in positions:
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            positions[key] = len(unique)
            unique.append(spot)
            continue
        i = positions[key]
        first = unique[i]
        if any(first.get(k) != spot.get(k)
               for k in ("title", "comment", "address", "category")):
            continue
        if url and url != first.get("article_url"):
            if first.get("article_url") or url in seen_urls:
                continue
            seen_urls.add(url)
            first = unique[i] = dict(first, article_url=url)
        if spot.get("image_url") and not first.get("image_url"):
            unique[i] = dict(first, image_url=spot["image_url"])
    return unique


def fetch_safety_news(archive=None) -> list[dict]:
    fetched, failures = [], []
    successful_sources = 0
    report_count_before = len(fetched)
    global intake_healthy
    intake_healthy=False
    limited=False
    lanes=build_search_lanes()
    # Rotate the first lane every six hours, including runs cut short by throttling.
    start_lane=(int(time.time()//21600)*17)%max(1,len(lanes))
    cursor = os.getenv("NEWS_CURSOR")
    if cursor and lanes:
        from pathlib import Path
        path = Path(cursor)
        try:
            value = path.read_text(encoding="ascii").strip()
            if re.fullmatch(r"[0-9]{1,4}", value) and int(value) < len(lanes):
                start_lane = int(value)
        except FileNotFoundError:
            start_lane = min(45, len(lanes)-1)  # first unvisited lane after runs 370/371
        except (OSError, UnicodeError):
            print("::warning::Unreadable RSS cursor, using rotation")
    print(f"RSS start index {start_lane}")
    retry = []
    for n,lane in enumerate(lanes[start_lane:]+lanes[:start_lane]):
        if n:time.sleep(2.0)
        try:
            xml = fetch_rss(GOOGLE_NEWS_RSS_URL, {"q": lane["query"], "hl": "ja", "gl": "JP", "ceid": "JP:ja"})
            fetched.extend(parse_rss(xml, lane["limit"], "【防犯ニュース】", archive=archive))
            successful_sources += 1
        except Exception as exc:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            retry_after = getattr(response, "headers", {}).get("Retry-After")
            if status == 429 or (status and status >= 400 and retry_after):
                retry.append((start_lane+n) % len(lanes))
                limited=True
                print(f"::warning::RSS HTTP {status}; stop this source for the run. "
                      f"Completed {successful_sources}, failed {len(failures)}, "
                      f"deferred {len(lanes)-n} including current lane.")
                if os.getenv("GITHUB_OUTPUT"):
                    with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                        out.write("limited=true\n")
                break
            retry.append((start_lane+n) % len(lanes))
            failures.append(str(exc))
            print(f"⚠️ Google News取得失敗 ({lane['query'][:20]}): {exc}")
    google_news = fetched[report_count_before:]
    print(f"Google News: {len(google_news)} eligible news, {sum(bool(x.get('image_url')) for x in google_news)} licensed images (before deduplication)")
    print(f"📡 RSS取得成功: {successful_sources}レーン / 失敗: {len(failures)}レーン")
    if successful_sources == 0:
        raise RuntimeError("すべての防犯ニュース取得元への接続に失敗しました")
    if limited or failures:
        print("::warning::Partial report intake; see lane counts. Retain previous data.")
    if not fetched:
        raise RuntimeError("No candidates across all feeds; preserving history")
    intake_healthy=not limited and not failures
    if cursor and lanes:
        next_lane = retry[-1] if limited else (retry[0] if retry else (start_lane+17) % len(lanes))
        path.write_text(str(next_lane), encoding="ascii")
        print(f"RSS next index {next_lane}")
    unique = deduplicate_news(fetched)
    print(f"RSS links before insert: {sum(bool(x.get('article_url')) for x in unique)}/{len(unique)}")
    print(f"掲載可能画像付きRSS記事: {sum(bool(x.get('image_url')) for x in unique)} / {len(unique)}")
    return unique


def geocode_address(address: str):
    import requests

    try:
        response = requests.get("https://nominatim.openstreetmap.org/search", params={"format": "json", "q": address, "countrycodes": "jp", "limit": 1}, headers={"User-Agent": f"Michimamo-Enterprise/{random.randint(1, 100)}"}, timeout=10)
        response.raise_for_status()
        data = response.json()
        if data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception as exc:
        print(f"⚠️ 座標変換失敗 ({address}): {exc}")
    finally:
        time.sleep(1.5)
    return None, None


def backfill_news_image(supabase, spot: dict, rows: list[dict]) -> bool:
    """Backfill only a single, exact, public, system-owned RSS record.
    The photo comes exclusively from the rights-checked RSS parser. Never
    modify another publisher's record, user post, or an existing image.
    The predicates are repeated on UPDATE to protect concurrent changes.
    """
    if not spot.get("image_url") or spot.get("category") != "official" or len(rows) != 1:
        return False
    row = rows[0]
    keys = ("title", "comment", "address", "category")
    if (not row.get("id") or row.get("created_by") is not None
            or row.get("is_hidden") is not False or row.get("image_url") not in (None, "")
            or any(row.get(key) != spot.get(key) for key in keys)):
        return False
    query = supabase.table("spots").update({"image_url": spot["image_url"]}).eq("id", row["id"])
    for key in keys:
        query = query.eq(key, spot[key])
    query = query.is_("created_by", "null").eq("is_hidden", False)
    query = query.is_("image_url", "null") if row["image_url"] is None else query.eq("image_url", "")
    result = query.execute()
    return len(result.data or []) == 1


def db_time(value):
    # PostgreSQL omits trailing fractional zeroes. Python 3.10 needs 3 or 6 digits.
    value = re.sub(r"\.(\d{1,6})(?=Z|[+-]|$)", lambda m: "."+m[1].ljust(6, "0"), value)
    return datetime.fromisoformat(value.replace("Z","+00:00"))

COLUMNS="id,title,comment,address,category,created_by,is_hidden,image_url,article_url,created_at"

def known_news(raw_spots,api):
    import json
    titles=list(dict.fromkeys(s["title"] for s in raw_spots))
    image_titles = {s["title"] for s in raw_spots if s.get("image_url")}
    hits={}
    for i in range(0,len(titles),16):
        chunk=titles[i:i+16]
        columns = COLUMNS if image_titles.intersection(chunk) else "id,title"
        clause="in.("+",".join(json.dumps(t,ensure_ascii=False) for t in chunk)+")"
        try:
            rows=api("spots",dict(select=columns,category="eq.official",created_by="is.null",title=clause,limit=1000))
        except Exception:
            print("Batch lookup failed; using single lookups")
            break
        if len(rows)>=1000:continue
        for row in rows:
            if row["title"] in chunk:
                hits.setdefault(row["title"],[]).append(row)
    return hits

def main() -> None:
    supabase = get_supabase()
    from recover_links import pending, match, api, used_urls, recovery_index, save_matches
    used=used_urls()
    missing_unavailable=False
    try:
        missing=recovery_index(pending())
    except Exception:
        missing={}
        missing_unavailable=True
        print("::warning::Historical link index unavailable")
    recovered=[]
    def inspect_feed(items):
        for item in items:
            candidate=match(item,missing)
            if candidate:
                recovered.append(candidate)
    raw_spots = fetch_safety_news(inspect_feed if missing else None)
    _,unconfirmed=save_matches(recovered,used,'regular RSS',api)
    print(f"🔍 合計 {len(raw_spots)} 件の事案を抽出。座標変換を開始します...")
    added_count = image_count = backfilled_count = insert_errors = 0
    hits=known_news(raw_spots,api)
    print("Cached existing report titles:",len(hits))
    for spot in raw_spots:
        # Confirm every miss before inserting, including user posts and concurrent updates.
        existing=hits.get(spot["title"])
        if not existing:
            existing=supabase.table("spots").select(COLUMNS).eq("title",spot["title"]).limit(2).execute().data
        if existing:
            if not spot.get("image_url"):
                continue
            try:
                # Links are matched once, across all feeds. A single-row
                # fallback would bypass duplicate and publication-date checks.
                location=lookup(spot["title"],spot["address"])
                if location and len(existing)==1 and existing[0].get("address")==location[0]:
                    spot["address"]=location[0]
                backfilled_count += int(backfill_news_image(supabase, spot, existing))
            except Exception as exc:
                insert_errors += 1
                print(f"記事情報の追記失敗: {type(exc).__name__}")
            continue
        location = lookup(spot["title"], spot["address"])
        if location:
            spot["address"], (lat, lng) = location
        else:
            print("地域未特定のため掲載保留")
            continue
        if lat is None or lng is None:
            continue
        spot["lat"], spot["lng"] = lat, lng
        try:
            if spot.get("article_url") in used:
                continue
            supabase.table("spots").insert(spot).execute()
            if spot.get("article_url"):used.add(spot["article_url"])
            added_count += 1
            image_count += int(bool(spot.get("image_url")))
            print(f"✅ 登録成功: {spot['title'][:30]} ({spot['address']})")
        except Exception as exc:
            insert_errors += 1
            print(f"❌ 登録失敗: {spot['title'][:30]}: {exc}")
    print(f"🎉 処理完了: 新規 {added_count} 件（画像付き {image_count} 件） / 既存記事の画像追記 {backfilled_count} 件 / 登録失敗 {insert_errors} 件")
    if missing_unavailable or unconfirmed:
        raise RuntimeError("Historical link recovery incomplete")
    if not insert_errors and os.getenv("GITHUB_EVENT_NAME")=="schedule" and len(raw_spots)>=20 and not os.getenv("NEWS_KEEP_HISTORY"):
        # Expire only confirmed system-owned records after successful collection.
        if intake_healthy:cleanup_old_official_spots(supabase)
    if insert_errors:
        raise RuntimeError(f"{insert_errors}件のデータベース登録に失敗しました")


if __name__ == "__main__":
    main()
