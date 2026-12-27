"""Recover only exact provider/title and text matches in a bounded date range."""
from fetch_police_data import (SUPABASE_URL,GOOGLE_NEWS_RSS_URL,HEADERS,clean_text,parse_feed_xml,article_url)
from datetime import date,timedelta
from collections import Counter
from locations import cities,prefs
from email.utils import parsedate_to_datetime
import requests,os,time,re

def api(table,params=None,body=None):
    key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
    r=requests.request('POST' if body else 'GET',SUPABASE_URL+'/rest/v1/'+table,
         headers={'apikey':key,'Authorization':'Bearer '+key},params=params,json=body,
         timeout=25,allow_redirects=False)
    if r.status_code!=200:raise RuntimeError('News API '+str(r.status_code))
    return r.json()

def used_urls():
    urls=set()
    last=0
    while True:
        part=api('spots',dict(select='id,article_url',category='eq.official',
                   article_url='not.is.null',order='id.asc',limit=500,id='gt.'+str(last)))
        if not part:return urls
        last=part[-1]['id']
        urls.update(row['article_url'] for row in part)

def reserve(records,used):
    # Never reassign an existing publisher link to another headline.
    seen=Counter(r['url'] for r in records)
    accepted=[r for r in records if r['url'] not in used and seen[r['url']]==1]
    used.update(r['url'] for r in accepted)
    return accepted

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
        time.sleep(3.0)
        r=requests.get(GOOGLE_NEWS_RSS_URL,params=dict(q=q,hl='ja',gl='JP',ceid='JP:ja'),headers=HEADERS,timeout=(5,20))
        if r.status_code==429:
            wait=r.headers.get('Retry-After','')
            if wait.isdigit():print("Retry-After seconds",int(wait))
            return 'stop' 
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

def local_queries(rows,regional=False):
    # Use only municipality names and incident types from published reports.
    # No street names, device locations or personal information enter the query.
    areas=Counter()
    for row in rows:
        lead=re.match(r'^[（(]([^）)]+)[）)]\s*(.*)',row['comment'])
        if not lead:continue
        p=next((p for p in prefs if lead[1] in (p,p.rstrip('都府県'))),None)
        if not p:continue
        city=next((c for c in cities[p] if lead[2].startswith(c)),None)
        if not city and not regional:continue
        kind=re.search('つきまとい|声かけ|露出|盗撮|痴漢|不審車両|不審者|強盗',lead[2])
        if kind:areas[(p,'' if regional else city,kind[0])]+=1
    for (pref,city,kind),count in areas.most_common():
        if not city:city=pref
        elif len(city)<3:city=pref+' '+city
        yield city+' '+kind

def rotate(values,offset):
    if not values:return []
    k=offset%len(values)
    return values[k:]+values[:k]

def prefecture_windows(rows):
    # Group high-volume archives without disclosing exact addresses or names.
    periods=Counter()
    labels={p if p=="北海道" else p[:-1] for p in prefs}
    for row in rows:
        m=re.match(r"^[（(]([^）)]+)[）)]",row["comment"])
        if m and m[1] in labels:
            periods[(m[1],date.fromisoformat(row["created_at"][:10]).toordinal()//10)]+=1
    for (label,bucket),_ in periods.most_common():
        d=date.fromordinal(bucket*10)
        yield (label+" (声かけ OR 露出 OR つきまとい OR 盗撮 OR 不審車両 OR 不審者)"
               +" after:"+str(d-timedelta(days=2))+" before:"+str(d+timedelta(days=11)))

def combine_local(queries):
    # Combine three municipality / event searches per request. Match each item
    # against the original unabridged text and provider after retrieval.
    for i in range(0,len(queries),3):
        terms=queries[i:i+3]
        yield ' OR '.join('('+q+')' for q in terms) if len(terms)>1 else terms[0]

def provider_windows(rows):
    # Search the public index only. No publisher page fetch and no address in queries.
    dates=Counter(date.fromisoformat(row['created_at'][:10]) for row in rows
                  if row['comment'].endswith('ｄメニューニュース'))
    for d,_ in dates.most_common():
        yield ('site:topics.smt.docomo.ne.jp (声かけ OR 露出 OR つきまとい OR 盗撮 OR 痴漢 OR 不審車両)'
               +' after:'+str(d-timedelta(days=2))+' before:'+str(d+timedelta(days=1)))

def plan(rows,limit,step):
    local=list(local_queries(rows))
    days=list(date_queries(rows))
    groups=list(batch_queries(rows,6 if limit>12 else 8))
    regions=list(local_queries(rows,True))
    grouped=list(prefecture_windows(rows))
    domains=rotate(list(provider_windows(rows)),(step-83256)*2)
    if limit>12:
        queries=domains[:12]+list(combine_local(rotate(local,161+(step-83256)*45)))+rotate(regions,step*4)+grouped+days+groups
    else:
        cities_left=list(combine_local(rotate(local,step*9)))
        wide=rotate(regions,step*2)
        dates=rotate(days,step*2)
        exact=rotate(groups,step*2+37)
        queries=rotate(grouped,step*3)[:3]+cities_left[:3]+wide[:2]+dates[:2]+domains[:2]+exact[:2]+cities_left+wide+dates+exact
    return list(dict.fromkeys(queries))[:limit]

def run():
    rows=pending()
    if not rows:return
    rows.sort(key=lambda r:r['created_at'],reverse=True)
    counts=Counter((r['title'],r['comment']) for r in rows)
    idx={(r['title'],r['comment']):r for r in rows if counts[(r['title'],r['comment'])]==1}
    print('pending',len(rows),flush=True)
    used=used_urls()
    done=set()
    calls=errors=stored=0
    start=time.monotonic()
    # Visit oldest and newest regions without bias. No retries after rate limiting.
    limit=max(0,min(36,int(os.getenv("NEWS_LOOKUPS","36"))))
    step=int(time.time()//21600)
    for q in plan(rows,limit,step):
        if time.monotonic()-start>(190 if limit<=12 else 450):break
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
        approved=reserve(list(found.values()),used)
        if approved:
            stored+=int(api('rpc/attach_news_articles',body={'items':approved}))
            done.update(v['id'] for v in approved)
        if calls%10==0:print("feeds",calls,"matched",len(done),flush=True)
    if errors:print('::warning::Archive lookups failed:',errors)
    print('feeds',calls,'errors',errors,'matched',len(done),'stored',stored,flush=True)
if __name__=='__main__':run()
