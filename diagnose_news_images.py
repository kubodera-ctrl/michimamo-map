"""Read-only RSS diagnostics: no geocoder, database, ads, or image downloads."""
from fetch_police_data import (MCAP_FEED_URL, GOOGLE_NEWS_RSS_URL, MEDIA, CC0,
    build_search_lanes, fetch_rss, parse_feed_xml, parse_rss, news_image, FeedFormatError)
from collections import Counter
import json, re
from xml.etree import ElementTree
from html.entities import html5

def diagnose():
    lanes=build_search_lanes()
    targets=[("MCAP",MCAP_FEED_URL,None,"【警察アラート】")]
    for label, lane in [("Tokyo-Minato",lanes[2]),("Hokkaido",lanes[24]),("National",lanes[-1])]:
        targets.append((label,GOOGLE_NEWS_RSS_URL,{"q":lane["query"],"hl":"ja","gl":"JP","ceid":"JP:ja"},"【防犯ニュース】"))
    total=Counter()
    for label,url,params,prefix in targets:
        xml=""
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
            if isinstance(exc,(ElementTree.ParseError, FeedFormatError)):
                declaration=re.search(r"<!DOCTYPE\s+([A-Za-z0-9:_-]+)",xml[:8192],re.I)
                print(label,"FORMAT",json.dumps({"doctype_kind":("rss" if declaration.group(1).lower()=="rss" else "html" if declaration.group(1).lower()=="html" else "other") if declaration else "none",
                    "rss_tag":bool(re.search(r"<rss(?:\s|>)",xml[:8192],re.I)),
                    "html_tag":bool(re.search(r"<html(?:\s|>)",xml[:8192],re.I))}))
            if isinstance(exc,ElementTree.ParseError):
                clean=re.sub(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>","",xml,flags=re.S)
                names=re.findall(r"&([A-Za-z][A-Za-z0-9]+);",clean)
                unknown=sum(name not in {"amp","lt","gt","apos","quot"} and name+";" not in html5 for name in names)
                print(label,"XML_ERROR",json.dumps({"code":getattr(exc,"code",None),"position":getattr(exc,"position",None),
                    "message":str(exc),"doctype":bool(re.search(r"<!DOCTYPE|<!ENTITY",xml,re.I)),
                    "unknown_entity_count":unknown,
                    "bare_ampersand_count":len(re.findall(r"&(?![A-Za-z][A-Za-z0-9]+;|#(?:[0-9]+|x[0-9a-fA-F]+);)",clean)),
                    "xml_length":len(xml)}))
    print("NEWS_IMAGE_DIAGNOSTIC_TOTAL",json.dumps(dict(total),sort_keys=True))
    if not total["successful_sources"]:
        raise SystemExit(1)

if __name__=="__main__":
    diagnose()
