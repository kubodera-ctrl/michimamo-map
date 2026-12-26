"""Recover only exact provider/title and text matches in a bounded date range."""
from fetch_police_data import (SUPABASE_URL,GOOGLE_NEWS_RSS_URL,HEADERS,clean_text,parse_feed_xml,article_url)
from datetime import date,timedelta
from email.utils import parsedate_to_datetime
from collections import defaultdict
import requests,os,time,re,concurrent.futures as cf

def api(table,params=None,body=None):
    key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
    r=requests.request('POST' if body else 'GET',SUPABASE_URL+'/rest/v1/'+table,
         headers={'apikey':key,'Authorization':'Bearer '+key},params=params,json=body,
         timeout=25,allow_redirects=False)
    if r.status_code!=200:raise RuntimeError('News API '+str(r.status_code))
    return r.json()

def pending():
    rows=[]
    while True:
        part=api('spots',dict(select='id,title,comment,created_at',category='eq.official',is_hidden='eq.false',
           created_by='is.null',article_url='is.null',order='id.asc',limit=500,id='gt.'+str(rows[-1]['id'] if rows else 0)))
        if not part:break
        rows.extend(part)
    return rows

def fetch(q):
    try:
        time.sleep(0.35)
        r=requests.get(GOOGLE_NEWS_RSS_URL,params=dict(q=q,hl='ja',gl='JP',ceid='JP:ja'),headers=HEADERS,timeout=(5,10))
        if r.status_code==429:return 'stop'
        r.raise_for_status()
        return parse_feed_xml(r.text).findall('./channel/item')
    except Exception:return None

def match(item,idx):
    url=article_url(item)
    if not url:return
    title=clean_text(item.findtext('title',''))
    desc=clean_text(item.findtext('description',''))
    row=idx.get(('【防犯ニュース】'+title[:36],desc))
    if not row or len(desc)>=160:return
    try:delta=(date.fromisoformat(row['created_at'][:10])-parsedate_to_datetime(item.findtext('pubDate')).date()).days
    except Exception:return
    if -1<=delta<=15:return dict(id=row['id'],title=row['title'],summary=row['comment'],url=url)

def batch_queries(rows,size):
    for i in range(0,len(rows),size):
        chunk=rows[i:i+size]
        terms=[]
        for row in chunk:
            t=row['comment'].rsplit(' ',1)[0]
            t=re.sub(r'^[（(][^）)]+[）)]','',t)
            t=re.split('[０-９]+月',t)[0].strip().replace('"','')[:23]
            if len(t)>=6:terms.append('"'+t+'"')
        if terms:
            ds=[date.fromisoformat(r['created_at'][:10]) for r in chunk]
            yield '('+' OR '.join(terms)+') after:'+str(min(ds)-timedelta(days=16))+' before:'+str(max(ds)+timedelta(days=2))

def run():
    rows=pending()
    if not rows:return
    rows.sort(key=lambda r:('高輪１丁目でつきまとい' not in r['comment'],r['created_at']))
    idx={(r['title'],r['comment']):r for r in rows}
    print('pending',len(rows),flush=True)
    done=set()
    start=time.monotonic()
    dates=sorted({date.fromisoformat(r['created_at'][:10]) for r in rows})
    def stages():
        yield ['"日本不審者情報センター" after:'+str(d-timedelta(days=1))+' before:'+str(d+timedelta(days=1)) for d in dates]
        for size in (6,2,1):
            yield list(batch_queries([r for r in rows if r['id'] not in done],size))
    calls=errors=0
    with cf.ThreadPoolExecutor(3) as pool:
        for queries in stages():
            for i in range(0,len(queries),12):
                if time.monotonic()-start>460 or calls>=700:return
                found={}
                for items in pool.map(fetch,queries[i:i+12]):
                    calls+=1
                    if items=='stop':print('rate limited');return
                    if items is None:errors+=1;continue
                    for item in items:
                        rec=match(item,idx)
                        if rec and rec['id'] not in done:found[rec['id']]=rec
                data=list(found.values())
                for n in range(0,len(data),100):
                    api('rpc/attach_news_articles',body={'items':data[n:n+100]})
                done.update(found)
                print('feeds',calls,'errors',errors,'matched',len(done),flush=True)
                if errors>=10 and errors*2>calls:return
if __name__=='__main__':run()
