"""Index links and safety topics only. No copies of announcements, media or personal names."""
import json,re,sys,requests,concurrent.futures,urllib.parse as url
from pathlib import Path
from datetime import datetime,timedelta,timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from recover_links import api
SOURCES=json.loads(Path(__file__).with_name('agency.json').read_text())
topics=[('不審な?(?:メール|電話|ショートメッセージ|SMS)|フィッシング|なりすまし','不審な連絡・詐欺対策'),('通行止め|路面凍結|道路規制','道路・通行情報'),('(?:クマ|熊|ツキノワグマ).{0,6}出没','野生動物の出没情報'),('火災発生状況|火災発生件数|避難所運営|避難所を開設','防災・避難情報'),('特殊詐欺|詐欺|アポ電','詐欺・被害防止'),('不審者|声かけ|つきまとい|子供の安全','不審者・子どもの安全'),('交通事故|交通安全','交通安全'),('窃盗|盗難|車上ねらい|空き巣','盗難・防犯'),('犯罪発生|犯罪統計|犯罪情勢|防犯情報|犯罪認知|犯罪発生|防犯対策','犯罪・防犯情報'),('避難情報|防災マップ|災害情報','防災情報')]
def parse(data,source):
 name,pref,feed=source
 if len(data)>2000000 or re.search(b'<!DOCTYPE|<!ENTITY',data,re.I):raise ValueError('XML format')
 now=datetime.now(timezone.utc)
 for e in ET.fromstring(data).iter():
  if e.tag.split('}')[-1]!='item':continue
  item={c.tag.split('}')[-1]:(c.text or '').strip() for c in e}
  title=item.get('title','')
  if re.search('入札|調達|コンテスト|職員|募集|会議|議事|経歴証明|交付|プロポーザル|採用|表彰|委託|基本計画|協議会|交付金|寄附|申請受付終了|締結|贈呈|公募',title):continue
  topic=next((v for pat,v in topics if re.search(pat,title)),None)
  if not topic:continue
  try:
   t=parsedate_to_datetime(item['pubDate']) if item.get('pubDate') else datetime.fromisoformat(item['date'].replace('Z','+00:00'))
   if not t.tzinfo or not now-timedelta(days=60)<t<=now:continue
   link=url.urljoin(feed,item['link'])
   u=url.urlsplit(link)
   if u.scheme not in ('http','https') or u.netloc!=url.urlsplit(feed).netloc or not u.path.strip('/') or len(link)>1000 or re.search(r'[\s\\<>"]',link):continue
   if u.scheme=='http':
    # Legacy RSS can still list plain HTTP. Only accept a verified HTTPS equivalent.
    link=u._replace(scheme='https').geturl()
    if '--fixture' in sys.argv:continue
    try:
     with requests.get(link,stream=True,timeout=(3,5),allow_redirects=False) as response:
      if response.status_code!=200 or 'text/html' not in response.headers.get('Content-Type','').lower():continue
    except requests.RequestException:continue
  except (KeyError,ValueError,TypeError):continue
  yield dict(source_url=link,prefecture=pref,source_name=name,title=topic,published_at=t.isoformat())
def read(pair):
 key,src=pair
 try:
  if '--fixture' in sys.argv:data=Path('/tmp/agency/'+key+'.xml').read_bytes()
  else:
   with requests.get(src[2],headers={'User-Agent':'MachimamoMAP/1.0 (+https://machimamo.sumion.net/)'},timeout=(4,10),stream=True,allow_redirects=False) as r:
    if r.status_code!=200:raise ValueError('http')
    data=b''.join(chunk for chunk in limited(r))
  return list(parse(data,src))
 except Exception:return None
def limited(r):
 size=0
 for b in r.iter_content(16384):
  size+=len(b)
  if size>2000000:raise ValueError('size')
  yield b
def main():
 with concurrent.futures.ThreadPoolExecutor(4) as pool:
  batches=list(pool.map(read,SOURCES.items()))
 configured={v[1] for v in SOURCES.values()}
 reached={src[1] for src,batch in zip(SOURCES.values(),batches) if batch is not None}
 print('regions configured',len(configured),'responding',len(reached),'unavailable',sorted(configured-reached))
 print('feeds unavailable',[k for k,batch in zip(SOURCES,batches) if batch is None])
 rows={}
 for batch in batches:
  for v in batch or []:
   k=v['source_url']
   if k not in rows or v['published_at']>rows[k]['published_at']:rows[k]=v
 print('feeds',len(batches)-batches.count(None),'of',len(batches),'links',len(rows),'sources',len({r['source_name'] for r in rows.values()}))
 print('published regions in batch',len({r['prefecture'] for r in rows.values()}))
 if not rows:raise RuntimeError('No usable agency links')
 if '--fixture' in sys.argv:Path('/tmp/bulletins.json').write_text(json.dumps(list(rows.values()),ensure_ascii=False))
 elif '--write' in sys.argv:print('stored',api('rpc/import_regional_bulletins',body={'items':list(rows.values())}))
if __name__=='__main__':main()
