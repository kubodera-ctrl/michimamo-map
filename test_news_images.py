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
