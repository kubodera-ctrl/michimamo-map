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
