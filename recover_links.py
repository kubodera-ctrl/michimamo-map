"""Recover only exact provider/title and text matches in a bounded date range."""
from fetch_police_data import (SUPABASE_URL,GOOGLE_NEWS_RSS_URL,HEADERS,clean_text,parse_feed_xml,article_url)
from datetime import date,timedelta
from email.utils import parsedate_to_datetime
import requests,os,time,re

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
        time.sleep(2.5)
        r=requests.get(GOOGLE_NEWS_RSS_URL,params=dict(q=q,hl='ja',gl='JP',ceid='JP:ja'),headers=HEADERS,timeout=(5,20))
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

def date_queries(rows):
    # A single source query can bring back up to 100 items. Match the full
    # stored provider text and date as before, never infer a URL from a title.
    by_day={}
    for row in rows:
        day=date.fromisoformat(row['created_at'][:10])
        by_day[day]=by_day.get(day,0)+1
    terms=['"強盗" OR "痴漢" OR "不審者" OR "不審車両"', '"声かけ" OR "つきまとい" OR "露出" OR "盗撮"']
    for day in sorted(by_day,key=by_day.get,reverse=True):
        for term in terms:
            yield term+' after:'+str(day-timedelta(days=1))+' before:'+str(day+timedelta(days=1))

def run():
    rows=pending()
    if not rows:return
    rows.sort(key=lambda r:r['created_at'],reverse=True)
    idx={(r['title'],r['comment']):r for r in rows}
    print('pending',len(rows),flush=True)
    done=set()
    calls=errors=stored=0
    start=time.monotonic()
    # Visit oldest and newest regions without bias. No retries after rate limiting.
    limit=int(os.getenv("NEWS_LOOKUPS","36"))
    step=int(time.time()//21600)
    groups=list(batch_queries(rows,6 if limit>12 else 8))
    shift=(step*limit+37)%len(groups) if groups else 0
    groups=groups[shift:]+groups[:shift]
    days=list(date_queries(rows))
    if limit<=12 and days:
        start_day=(step*6)%len(days)
        days=(days[start_day:]+days[:start_day])[:limit//2]
    for q in (days+groups)[:limit]:
        if time.monotonic()-start>450:break
        items=fetch(q)
        calls+=1
        if items=="stop":
            print("Source rate limit. Ending run.",flush=True)
            break
        if items is None:
            errors+=1
            if errors>=6:break
            continue
        found={}
        for item in items:
            rec=match(item,idx)
            if rec and rec['id'] not in done:found[rec['id']]=rec
        if found:
            stored+=int(api('rpc/attach_news_articles',body={'items':list(found.values())}))
            done.update(found)
        if calls%10==0:print("feeds",calls,"matched",len(done),flush=True)
    print('feeds',calls,'errors',errors,'matched',len(done),'stored',stored,flush=True)
if __name__=='__main__':run()
