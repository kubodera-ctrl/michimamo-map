"""Read-only RSS diagnostics: no geocoder, database, ads, or image downloads."""
from fetch_police_data import (MCAP_FEED_URL, GOOGLE_NEWS_RSS_URL, MEDIA, CC0,
    build_search_lanes, fetch_rss, parse_feed_xml, parse_rss, news_image)
from collections import Counter
import json

def diagnose():
    lanes=build_search_lanes()
    targets=[("MCAP",MCAP_FEED_URL,None,"【警察アラート】")]
    for label, lane in [("Tokyo-Minato",lanes[2]),("Hokkaido",lanes[24]),("National",lanes[-1])]:
        targets.append((label,GOOGLE_NEWS_RSS_URL,{"q":lane["query"],"hl":"ja","gl":"JP","ceid":"JP:ja"},"【防犯ニュース】"))
    total=Counter()
    for label,url,params,prefix in targets:
        try:
            xml=fetch_rss(url,params)
            items=parse_feed_xml(xml).findall(".//item")
            accepted=parse_rss(xml,100,prefix)
            row=Counter(items=len(items),eligible_news=len(accepted),eligible_news_images=sum(bool(a.get("image_url")) for a in accepted))
            for item in items:
                nodes=item.findall(".//"+MEDIA+"content")+item.findall("enclosure")+item.findall(".//"+MEDIA+"thumbnail")
                row["media_items"]+=bool(nodes)
                rights=[node.find(MEDIA+"license") for node in nodes]
                row["per_photo_rights_items"]+=any(r is not None for r in rights)
                row["cc0_items"]+=any(r is not None and (r.get("href") or r.get("url") or (r.text or "").strip()).rstrip("/")+"/"==CC0 for r in rights)
                row["accepted_image_items"]+=bool(news_image(item))
            row["successful_sources"]=1
            print(label,json.dumps(dict(row),sort_keys=True))
            total.update(row)
        except Exception as exc:
            total["failed_sources"]+=1
            print(label,"ERROR",type(exc).__name__)
    print("NEWS_IMAGE_DIAGNOSTIC_TOTAL",json.dumps(dict(total),sort_keys=True))
    if not total["successful_sources"]:
        raise SystemExit(1)

if __name__=="__main__":
    diagnose()
