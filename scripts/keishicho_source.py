"""Official download transport. Writes a reviewable snapshot; never mutates production."""
import argparse,hashlib,json,os,re,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlencode
SOURCE='https://mail.keishicho.metro.tokyo.lg.jp/opendata/'
POLICY=SOURCE+'policy'
JST=timezone(timedelta(hours=9))

def download(start,end):
    request=Request(SOURCE+'download',data=urlencode(dict(format='json',sdate=start.strftime('%Y%m%d'),edate=end.strftime('%Y%m%d'),topic='',region='')).encode(),headers={'User-Agent':'Machimamo-Safety-News/3.0 (+https://machimamo.sumion.net/)'})
    with urlopen(request,timeout=60) as response:
        if response.url!=SOURCE+'download':raise ValueError('unexpected redirect')
        raw=response.read(32_000_001)
    if len(raw)>32_000_000:raise ValueError('oversized export')
    return raw

def body_text(message):
    # License excludes maps, hyperlinks/descriptions and contact information.
    lines=[]
    for line in message.splitlines():
        if '【問合せ先】' in line or '【問い合わせ先】' in line:break
        if re.search(r'https?://|【地図】|デジポリス|こちらから|ホームページ',line):continue
        lines.append(line)
    return '\n'.join(lines).strip()

def normalize(raw,start,end):
    rows=json.loads(raw.decode('utf-8-sig'))
    if not isinstance(rows,list) or not rows:raise ValueError('empty or invalid export; retain prior snapshot')
    output=[]; seen=set()
    for row in rows:
        if not isinstance(row,dict) or not all(isinstance(row.get(k),str) and row[k].strip() for k in ('send_at','send_by','subject','message')):raise ValueError('source schema changed')
        sent=datetime.strptime(row['send_at'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=JST)
        if not start<=sent<end:raise ValueError('record outside export window')
        # No source event ID supplied. Collision fails closed instead of merging stories.
        identity=row['send_at']+'\x1f'+row['send_by']
        key='keishicho:'+hashlib.sha256(identity.encode()).hexdigest()
        if key in seen:raise ValueError('ambiguous source identity')
        seen.add(key)
        body=body_text(row['message'])
        # Some notices contain only excluded contact/link text; retain as withheld.

        output.append(dict(publishable=bool(body),source_key=key,prefecture='東京都',title=row['subject'],body=body,published_at=sent.isoformat(),source_name='警視庁のメールけいしちょう',source_url=SOURCE,license='CC BY 4.0',license_url='https://creativecommons.org/licenses/by/4.0/deed.ja',rights_evidence=POLICY,source_hash=hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),correction_review=bool(re.search('訂正|取消|取り消|誤報',row['subject']+'\n'+body))))
    # Match explicit source references, not semantic similarity. Suppress superseded
    # original bodies; show the police's correction verbatim to avoid stale facts.
    pattern=r'(\d{4})年(\d{1,2})月(\d{1,2})日.*?(\d{1,2})時(\d{1,2})分頃に配信しました「(.+?)」'
    for correction in output:
        if not correction['correction_review']:continue
        match=re.search(pattern,correction['body'])
        if not match:continue
        y,m,d,h,minute,title=match.groups()
        target=datetime(int(y),int(m),int(d),int(h),int(minute),tzinfo=JST)
        matches=[r for r in output if r['title']==title and 0<=(datetime.fromisoformat(r['published_at'])-target).total_seconds()<60]
        if len(matches)==1:
            original=matches[0]
            original['publishable']=False
            correction['correction_review']=False
            correction['body']='【訂正情報】元の配信内容は訂正されています。以下は警視庁の訂正文です。\n\n'+correction['body']
    return sorted(output,key=lambda x:(x['published_at'],x['source_key']),reverse=True)

def save_snapshot(path,rows,start,end):
    payload=dict(source_url=SOURCE,window_start=start.isoformat(),window_end=end.isoformat(),fetched_at=datetime.now(JST).isoformat(),records=rows)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,delete=False) as f:
            tmp=f.name;json.dump(payload,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and os.path.exists(tmp):os.unlink(tmp)

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--days',type=int,default=60);args=ap.parse_args()
    if not 1<=args.days<=60:ap.error('days must be 1..60')
    end=datetime.now(JST).replace(hour=0,minute=0,second=0,microsecond=0);start=end-timedelta(days=args.days)
    rows=normalize(download(start,end),start,end);save_snapshot(args.output,rows,start,end)
    print(json.dumps({'records':len(rows),'correction_review':sum(r['correction_review'] for r in rows)},ensure_ascii=False))
