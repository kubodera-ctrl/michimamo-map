from fetch_police_data import parse_rss,CC0
photo="https://paper.example/news/scene.jpg"
def get(tag):
    text=f'<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item><source url="https://paper.example">Paper</source><title>東京都新宿区で痴漢事案</title><description>新宿区西新宿2丁目で発生しました</description>{tag}</item></channel></rss>'
    return parse_rss(text,10,'【防犯ニュース】')[0]
valid=f'<media:content url="{photo}" type="image/jpeg"><media:license href="{CC0}"/></media:content>'
assert get(valid)['image_url']==photo
for invalid in ['',valid.replace(CC0,'https://example.org'),valid.replace('paper','unrelated'),valid.replace('scene','logo'),valid.replace('type=', 'width="1" type='),valid.replace('https:', 'http:'),valid.replace('scene.jpg','scene.svg'),valid.replace(photo,'https://[invalid'),valid.replace('image/jpeg','video/mp4')]:
    assert get(invalid)==get('')
print("RSS PASS")


# Reproduce the observed RSS parser failure and ensure rights restrictions remain.
from fetch_police_data import parse_feed_xml, deduplicate_news
from xml.etree import ElementTree
base_xml = '<rss><channel><item><title>東京都新宿区で不審者&nbsp;情報 &amp; 注意</title><description>東京都新宿区西新宿&hellip;<![CDATA[&nbsp;]]></description></item></channel></rss>'
rec = parse_rss(base_xml, 1, '【警察アラート】')
assert len(rec) == 1
assert '不審者 情報 & 注意' in rec[0]['title']
assert '…' in rec[0]['comment']
assert 'image_url' not in rec[0]
assert parse_feed_xml('<rss><x><![CDATA[&nbsp;]]></x><y>&nbsp;</y></rss>').findtext('x') == '&nbsp;'
assert parse_feed_xml('<rss><x>&amp;nbsp;</x></rss>').findtext('x') == '&nbsp;'
assert parse_feed_xml('<rss><x>&copy;</x></rss>').findtext('x') == '©'
for invalid in ['<rss><x>&unknownEntity;</x></rss>', '<rss><x></rss>', '<!DOCTYPE rss [<!ENTITY safe "x">]><rss><x>&unknownEntity;</x></rss>']:
    try:
        parse_feed_xml(invalid)
    except ElementTree.ParseError:
        pass
    else:
        raise AssertionError("unexpected malformed XML recovery")
without = get('')
with_photo = get(valid)
assert deduplicate_news([without, with_photo]) == [with_photo]
assert deduplicate_news([with_photo, without]) == [with_photo]
assert deduplicate_news([without, dict(with_photo, comment="different incident")]) == [without]
assert deduplicate_news([without, dict(with_photo, address="different address")]) == [without]
assert deduplicate_news([without, get(valid.replace(CC0,'https://example.org'))]) == [without]
print("RSS recovery and dedup PASS")

from fetch_police_data import backfill_news_image
class FakeDB:
    def __init__(self, result=None):
        self.calls=[]
        self.result = result if result is not None else [{"id":"system"}]
    def table(self, name): self.calls.append(("table",name)); return self
    def update(self, data): self.calls.append(("update",data)); return self
    def eq(self, key, value): self.calls.append(("eq",key,value)); return self
    def is_(self, key, value): self.calls.append(("is",key,value)); return self
    def execute(self):
        from types import SimpleNamespace
        return SimpleNamespace(data=self.result)

row = dict(without, id="system", created_by=None, is_hidden=False, image_url=None)
db=FakeDB()
assert backfill_news_image(db, with_photo, [row])
assert db.calls == [("table","spots"),("update",{"image_url":photo}),("eq","id","system"),
    *[("eq",key,with_photo[key]) for key in ("title","comment","address","category")],
    ("is","created_by","null"),("eq","is_hidden",False),("is","image_url","null")]
db=FakeDB()
assert backfill_news_image(db, with_photo, [dict(row,image_url="")])
assert db.calls[-1]==("eq","image_url","")
assert not backfill_news_image(FakeDB([]), with_photo, [row])
for rows in ([], [row,row], [dict(row,created_by="user")], [dict(row,is_hidden=True)],
             [dict(row,category="other")], [dict(row,comment="another incident")],
             [dict(row,address="another address")], [dict(row,image_url="https://other.example/photo.jpg")]):
    db=FakeDB()
    assert not backfill_news_image(db, with_photo, rows)
    assert not db.calls
db=FakeDB()
assert not backfill_news_image(db, without, [row])
assert not db.calls
print("Exact system-owned news image backfill: PASS")


from fetch_police_data import FeedFormatError
assert parse_feed_xml('<!DOCTYPE rss><rss><x>&nbsp;</x></rss>').findtext('x') == '\u00a0'
for doc in ['<!DOCTYPE html><html><body>&nbsp;</body></html>', '<html><body>not a feed</body></html>']:
    try: parse_feed_xml(doc)
    except FeedFormatError: pass
    else: raise AssertionError('HTML accepted as RSS')
for doc in ['<!DOCTYPE rss SYSTEM "https://example.org/a.dtd"><rss/>',
            '<!DOCTYPE rss [<!ENTITY x "synthetic">]><rss><x>&x;</x></rss>']:
    try: parse_feed_xml(doc)
    except ElementTree.ParseError: pass
    else: raise AssertionError('DTD interpreted')
print("RSS document type and DTD fail-closed: PASS")

from news_image_sources import examine, SOURCES, fetch_source
gate_xml = f'<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item><title>防犯情報</title><link>https://paper.example/story</link>{valid}<description><![CDATA[<img src="https://paper.example/story.jpg">]]></description></item><item><title>通常のお知らせ</title></item></channel></rss>'
source_result = examine(gate_xml)
assert source_result == {"items": 2, "safety_items": 1, "media_items": 1, "html_image_items": 1,
                         "explicit_cc0_items": 1, "parser_accepted_cc0_items": 1,
                         "safety_items_with_candidate": 1, "publishable_images": 0}
assert not examine(gate_xml.replace(CC0, "https://example.org"))["parser_accepted_cc0_items"]
assert all(s["publication"] == "held" and s["url"].startswith("https://") for s in SOURCES)
try:
    fetch_source({"url": "https://example.org/unreviewed"})
except ValueError:
    pass
else:
    raise AssertionError("unreviewed endpoint was not blocked")
print("Official image source discovery/rights hold: PASS")
thumb=valid.replace('media:content','media:thumbnail')
group=f'<media:group><media:license href="{CC0}"/><media:content url="{photo}"/></media:group>'
for tag in (thumb,group):
    assert get(tag)['image_url']==photo
    for bad in ['<media:restriction/>','<media:license href="other"/>','<media:rights/>']:
        assert get(bad+tag)==get('')
rdf='<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"><item><title>防犯</title></item></rdf:RDF>'
assert parse_feed_xml(rdf,allow_rdf=True).findtext('channel/item/title')=='防犯'
print('RDF + licence PASS')
from fetch_police_data import article_url
base_url="https://news.google.com/rss/articles/"+"A"*30+"?oc=5"
assert get('<link>'+base_url+'</link>')['article_url']==base_url
for bad in ('javascript:bad','https://news.google.com.attacker.example/',base_url+'#x',base_url.replace('https:', 'http:')):
    assert 'article_url' not in get('<link>'+bad+'</link>')
print('Original news URL PASS')

from recover_links import plan,local_queries,match
from xml.etree import ElementTree as ET
archive_title='（東京）港区台場で声かけ'
row=dict(id=1,title='【防犯ニュース】'+archive_title,comment=archive_title+' 発表元',created_at='2026-12-20')
assert list(local_queries([row,row]))==['東京都 港区 声かけ']
assert not list(local_queries([dict(row,comment='不明な地域で声かけ')]))
assert len(plan([row],12,0))<=12
candidate=ET.fromstring(f'<item><title>{archive_title}</title><description>{row["comment"]}</description><link>{base_url}</link><pubDate>Sat, 19 Dec 2026 01:00:00 GMT</pubDate></item>')
idx={(row['title'],row['comment']):row}
assert match(candidate,idx)['id']==1
candidate.find('pubDate').text='Tue, 01 Dec 2026 01:00:00 GMT'
assert match(candidate,idx) is None
candidate.find('pubDate').text='Sat, 19 Dec 2026 01:00:00 GMT'
candidate.find('description').text+=' 他社'
assert match(candidate,idx) is None
print('Local recovery privacy, budget and exact date/provider check PASS')
from recover_links import reserve
existing={'taken'}
one={'id':1,'url':'alpha'}
assert reserve([one,{'id':2,'url':'taken'}],existing)==[one]
assert reserve([{'id':3,'url':'alpha'}],existing)==[]
assert reserve([{'id':4,'url':'beta'},{'id':5,'url':'beta'}],existing)==[]
print('Archive URL collision checks PASS')
from recover_links import combine_local
sample=['新宿区 露出','中央区 声かけ','大田区 盗撮','大阪市 露出']
assert list(combine_local(sample))==['(新宿区 露出) OR (中央区 声かけ) OR (大田区 盗撮)','大阪市 露出']
assert list(combine_local([]))==[]

from recover_links import recovery_index, save_matches
from datetime import datetime,timezone
from contextlib import redirect_stdout
from io import StringIO

assert recovery_index([row])==idx
assert not recovery_index([row,dict(row,id=2)])
for invalid in (dict(row,comment='長'*160),dict(row,comment=''),
                dict(row,created_at='bad'),dict(row,title='other')):
    assert not recovery_index([invalid])
assert reserve([one,one],set())==[one]
assert reserve([one,dict(one,url='other')],set())==[]
assert not reserve([one,dict(one,id=2),dict(one,url='other')],set())
assert list(local_queries([dict(row,comment='（京都）京都市で公然わいせつ')],regional=True))==['京都府 公然わいせつ']
for limit in [0,1,12,15,36]:
    terms=plan([row],limit,5)
    assert len(terms)==len(set(terms))<=limit
    assert all('台場' not in q and '発表元' not in q for q in terms)
    if limit>=12:assert any(q.startswith('東京都 港区 声かけ after:') for q in terms)

# An old report remains eligible for matching even after the intake cutoff.
candidate.find('description').text=row['comment']
historical=[]
xml='<rss><channel>'+ET.tostring(candidate,encoding='unicode')+'</channel></rss>'
assert not parse_rss(xml,1,'【防犯ニュース】',datetime(2027,1,20,tzinfo=timezone.utc),archive=historical.extend)
assert len(historical)==1 and match(historical[0],idx)['id']==1

batch=[dict(id=i,url='url'+str(i)) for i in range(103)]
calls=[]
def fake_write(path,body):
    assert path=='rpc/attach_news_articles'
    calls.append(len(body['items']))
    if len(calls)>1:raise TimeoutError
    return 97
output=StringIO()
with redirect_stdout(output):
    assert save_matches(batch+[batch[0]],{'url102'},'sample',fake_write)==(97,2)
    assert save_matches([one],set(),'sample',lambda path,body:True)==(0,1)
assert calls==[100,2]
assert 'matched 103 approved 102 stored 97 unchanged 3 unconfirmed 2' in output.getvalue()
print('Archive unique matching, bounded windows, RPC totals and no retry PASS')
linked = dict(without, article_url=base_url)
both = dict(with_photo, article_url=base_url)
for pair in ([linked, with_photo], [with_photo, linked]):
    assert deduplicate_news(pair) == [both]
assert 'image_url' not in linked and 'article_url' not in with_photo
assert deduplicate_news([linked, dict(both, article_url=base_url.replace('AAA','BBB'))]) == [linked]
assert deduplicate_news([without, dict(linked, address='別地域')]) == [without]
other = dict(linked, title="別記事")
assert deduplicate_news([other, without, linked]) == [other, without]
print("Link and image preservation PASS")

import tempfile
from unittest.mock import patch
import requests
import fetch_police_data as collector
for status, wait in [(429, None), (503, "120"), (503, "Wed, 21 Oct 2037 07:28:00 GMT")]:
    blocked = requests.Response()
    blocked.status_code = status
    if wait:
        blocked.headers["Retry-After"] = wait
    ok = requests.Response()
    ok.status_code = 200
    ok._content = b"<rss/>"
    with tempfile.NamedTemporaryFile() as output_file, patch.dict(collector.os.environ, GITHUB_OUTPUT=output_file.name), \
         patch.object(collector, "build_search_lanes", return_value=[dict(query="test", limit=1)]*3), \
         patch.object(collector, "parse_rss", return_value=[linked]), patch.object(collector.time, "sleep"), \
         patch("requests.get", side_effect=[ok, blocked]) as request:
        assert collector.fetch_safety_news() == [linked]
        assert request.call_count == 2 and not collector.intake_healthy
        assert output_file.read() == b"limited=true\n"
print("RSS backoff and partial results PASS")

from pathlib import Path
with tempfile.TemporaryDirectory() as directory:
    marker = Path(directory) / "cursor"
    lanes = [dict(query=str(i), limit=1) for i in range(71)]
    with patch.dict(collector.os.environ, NEWS_CURSOR=str(marker), GITHUB_OUTPUT=""), \
         patch.object(collector, "build_search_lanes", return_value=lanes), \
         patch.object(collector, "parse_rss", return_value=[linked]), patch.object(collector.time, "sleep"):
        marker.write_text("70")
        with patch("requests.get", side_effect=[ok, blocked]) as request:
            collector.fetch_safety_news()
            assert request.call_args_list[0].kwargs["params"]["q"] == "70"
            assert marker.read_text() == "0"
        with patch("requests.get", return_value=ok) as request:
            collector.fetch_safety_news()
            assert request.call_args_list[0].kwargs["params"]["q"] == "0"
            assert request.call_count == 71 and marker.read_text() == "17"
print("RSS cursor resume and wrap PASS")
