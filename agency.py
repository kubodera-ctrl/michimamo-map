"""Index links and safety topics only. No copies of announcements, media or personal names."""
import json,re,sys,requests,concurrent.futures,urllib.parse as url
from pathlib import Path
from datetime import datetime,timedelta,timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from recover_links import api
from fetch_police_data import news_image, MEDIA
import time
images={}
SOURCES=json.loads(Path(__file__).with_name('agency.json').read_text())
topics=[('不審な?(?:メール|電話|ショートメッセージ|SMS)|フィッシング|なりすまし','不審な連絡・詐欺対策'),('通行止め|路面凍結|道路規制','道路・通行情報'),('(?:クマ|熊|ツキノワグマ).{0,6}出没','野生動物の出没情報'),('火災発生状況|火災発生件数|避難所運営|避難所を開設','防災・避難情報'),('特殊詐欺|詐欺|アポ電','詐欺・被害防止'),('不審者|声かけ|つきまとい|子供の安全','不審者・子どもの安全'),('交通事故|交通安全','交通安全'),('窃盗|盗難|車上ねらい|空き巣','盗難・防犯'),('犯罪発生|犯罪統計|犯罪情勢|防犯情報|犯罪認知|犯罪発生|防犯対策','犯罪・防犯情報'),('避難情報|防災マップ|災害情報','防災情報')]
topics += [
 ('交通規制|冬用タイヤ|除雪実施状況|雪に関するお問い合わせ|積雪時|路面の凍結|交通死亡事故','冬道・交通規制などの案内'),
 ('防災対策|防災訓練|地震注意情報|地震に関する情報|防災講座|防災学講座|災害への備え|防災行政無線','防災・地震への備え'),
 ('救命講習|救急講習|救急医療について|AEDの設置','救命・救急の案内'),
 ('こども性暴力防止|虐待の状況|虐待防止|子どもの安全|子供の見守り','虐待・被害の防止'),
 ('情報漏えい|不正アクセス|悪質商法|架空請求|偽サイト|消費者被害','情報セキュリティ・消費者被害'),
 ('断水|停電情報|水道管の凍結','ライフラインの安全情報'),
 ('食中毒|感染症にご注意|感染症対策のポイント|感染流行状況','暮らしの安全・感染予防'),
 ('安全に生活するために気をつけること|防犯パトロール|地域安全情報','地域の防犯対策')]
def parse(data,source):
 name,pref,feed=source
 if len(data)>2000000 or re.search(b'<!DOCTYPE|<!ENTITY',data,re.I):raise ValueError('XML format')
 now=datetime.now(timezone.utc)
 for e in ET.fromstring(data).iter():
  if e.tag.split('}')[-1]!='item':continue
  item={c.tag.split('}')[-1]:(c.text or '').strip() for c in e}
  title=item.get('title','')
  if re.search('終了しました|意見募集|審議会|予算|パブリックコメント|入札|調達|コンテスト|職員|募集|会議|議事|経歴証明|交付|プロポーザル|採用|表彰|委託|基本計画|協議会|交付金|寄附|申請受付終了|締結|贈呈|公募',title):continue
  topic=next((v for pat,v in topics if re.search(pat,title)),None)
  if topic=='野生動物の出没情報':
   if '解除' in title:topic='クマに関する注意報等の解除情報'
   elif 'クマ' in title:topic='クマの出没情報'
  elif topic=='救命・救急の案内' and '救命講習' in title:topic='救命講習の案内'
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
  # No second fetch. Check each item's own media rights, only on a known official host.
  media=any(x.tag in (MEDIA+'content',MEDIA+'thumbnail','enclosure') for x in e.iter())
  licensed=False
  if media:
   try:
    photo=news_image(e)
    licensed=bool(photo and url.urlsplit(photo).netloc==u.netloc)
   except (ValueError,TypeError):pass
  images[link]=(media,licensed)
  yield dict(source_url=link,prefecture=pref,source_name=name,title=topic,published_at=t.isoformat())
def read(pair,attempt=0):
 key,src=pair
 try:
  if '--fixture' in sys.argv:data=Path('/tmp/agency/'+key+'.xml').read_bytes()
  else:
   with requests.get(src[2],headers={'User-Agent':'MachimamoMAP/1.0 (+https://machimamo.sumion.net/)'},timeout=(4,10),stream=True,allow_redirects=False) as r:
    if r.status_code in (502,503,504) and not attempt and not r.headers.get("Retry-After"):
     r.close()
     time.sleep(2)
     return read(pair,1)
    if r.status_code!=200:raise ValueError('http')
    data=b''.join(chunk for chunk in limited(r))
  return list(parse(data,src))
 except (requests.Timeout,requests.ConnectionError):
  if not attempt:
   time.sleep(2)
   return read(pair,1)
  return None
 except Exception:return None
def limited(r):
 size=0
 for b in r.iter_content(16384):
  size+=len(b)
  if size>2000000:raise ValueError('size')
  yield b
# Only collect review candidates from the fixed issuer indexes. Never infer
# photo permissions from a link, or follow a URL supplied by the remote page.
PRESS_INDEXES={'tsukiyama':('tsukiyama_news',128),'tsurukoku':('ti_',191),'sakakokuline':('sakakokuline',109)}
PRESS_HOME='https://www.thr.mlit.go.jp/sakata/community/press/'
def new_issues(section,data):
 prefix,reviewed=PRESS_INDEXES[section]
 issues=set()
 for num in re.findall(rb'href=["\']lib/'+prefix.encode()+rb'([0-9]{3,4})\.pdf["\']',data):
  if int(num)>reviewed:issues.add(num.decode())
 return [PRESS_HOME+section+'/lib/'+prefix+n+'.pdf' for n in sorted(issues,key=int,reverse=True)[:5]]

def discover_press():
 if '--fixture' in sys.argv:return
 for section in PRESS_INDEXES:
  try:
   with requests.get(PRESS_HOME+section+'/index.html',stream=True,timeout=(4,8),allow_redirects=False) as r:
    if r.status_code==429:
     print('::warning::Press discovery rate limited')
     break
    if r.status_code!=200:raise ValueError('index')
    data=b''.join(limited(r))
    if ('lib/'+PRESS_INDEXES[section][0]).encode() not in data:raise ValueError('format')
    issues=new_issues(section,data)
    print('Press review candidates',section,len(issues))
    for link in issues:print('::notice::Photo rights review required before use',link)
  except (requests.RequestException,ValueError):print('::warning::Press index unavailable',section)

def press_reports():
 # Only individually reviewed originals. No generic OG or thumbnail reuse.
 import hashlib
 now=datetime.now(timezone.utc)
 reviews=json.loads(Path(__file__).with_name('press.json').read_text())
 existing=set()
 if '--write' in sys.argv:
  try:
   names={e['source_name'] for e in reviews}
   existing={v['source_url'] for v in api('regional_bulletins',dict(select='source_url',source_name='in.('+','.join(json.dumps(name,ensure_ascii=False) for name in sorted(names))+')'))}
  except (requests.RequestException,RuntimeError,ValueError,KeyError):pass
 print('Previously published press reports',len(existing))
 for entry in reviews:
  if entry['source_url'] in existing:continue
  row=dict(entry)
  asset=row.pop('asset')
  digest=row.pop('digest')
  if not now-timedelta(days=60)<datetime.fromisoformat(row['published_at'])<=now:continue
  # Only use a reviewed ministry PDF as the source of its own photographs.
  if asset.endswith('.pdf'):
   if asset != row['source_url']:continue
   if not re.fullmatch(r'https://www\.thr\.mlit\.go\.jp/(?:sakata/community/press/(?:tsukiyama/lib/tsukiyama_news[0-9]+|tsurukoku/lib/ti_[0-9]+|sakakokuline/lib/sakakokuline109)|Bumon/kisya/kisyah/images/109742_1)\.pdf',asset):continue
  elif asset!='https://www.mod.go.jp/asdf/nadmg/second/third/image8/9.png':continue
  try:
   if '--fixture' in sys.argv:continue
   with requests.get(asset,stream=True,timeout=(5,12),allow_redirects=False) as r:
    if r.status_code!=200 or hashlib.sha256(b''.join(limited(r))).hexdigest()!=digest:
     print('::warning::Review changed press source',asset)
     continue
   yield row
  except (requests.RequestException,ValueError):
   print('::warning::Press source unavailable',asset)

def main():
 with concurrent.futures.ThreadPoolExecutor(4) as pool:
  batches=list(pool.map(read,SOURCES.items()))
 configured={v[1] for v in SOURCES.values()}
 reached={src[1] for src,batch in zip(SOURCES.values(),batches) if batch is not None}
 print('regions configured',len(configured),'responding',len(reached),'unavailable',sorted(configured-reached))
 if configured-reached:print('::warning::Missing regional feeds',sorted(configured-reached))
 print('linked notices checked',len(images),'media',sum(m for m,c in images.values()),'licensed candidates',sum(c for m,c in images.values()))
 print('feeds unavailable',[k for k,batch in zip(SOURCES,batches) if batch is None])
 rows={}
 for batch in batches:
  for v in batch or []:
   k=v['source_url']
   if k not in rows or v['published_at']>rows[k]['published_at']:rows[k]=v
 print('feeds',len(batches)-batches.count(None),'of',len(batches),'links',len(rows),'sources',len({r['source_name'] for r in rows.values()}))
 print('published regions in batch',len({r['prefecture'] for r in rows.values()}))
 print('regions with no qualifying releases',sorted(configured-{r['prefecture'] for r in rows.values()}))
 discover_press()
 reviewed=list(press_reports())
 print('Reviewed press photos verified',len(reviewed))
 for report in reviewed:rows[report['source_url']]=report
 if not rows:raise RuntimeError('No usable agency links')
 if '--fixture' in sys.argv:Path('/tmp/bulletins.json').write_text(json.dumps(list(rows.values()),ensure_ascii=False))
 elif '--write' in sys.argv:print('stored',api('rpc/import_regional_bulletins',body={'items':list(rows.values())}))
if __name__=='__main__':main()
