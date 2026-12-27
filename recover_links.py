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
    # Repeated RSS hits for the same article are normal. Never pick a winner
    # when a row has competing URLs, or a URL has competing rows.
    pairs={(r['id'],r['url']):r for r in records}
    ids=Counter(i for i,u in pairs)
    urls=Counter(u for i,u in pairs)
    accepted=[r for (i,u),r in pairs.items() if u not in used and ids[i]==urls[u]==1]
    used.update(urls)  # also quarantine conflicting URLs during this run
    return accepted

def recovery_index(rows):
    # A truncated summary cannot identify its original provider reliably.
    counts=Counter((r['title'],r['comment']) for r in rows)
    index={}
    for row in rows:
        key=row['title'],row['comment']
        if (counts[key]!=1 or not (key[0] or '').startswith('【防犯ニュース】')
                or not key[1] or len(key[1])>=160
                or key[1]=='報道メディア・自治体発表に基づく地域の安全情報です。'):
            continue
        try:date.fromisoformat(row['created_at'][:10])
        except (TypeError,ValueError,KeyError):continue
        index[key]=row
    return index

def save_matches(records,used,source,write):
    # Only the RPC's affected-row count proves a write. A timed-out request
    # may already have committed, so never replay it here.
    approved=reserve(records,used)
    matched=len({r['id'] for r in records})
    stored=unknown=0
    for n in range(0,len(approved),100):
        batch=approved[n:n+100]
        try:
            count=write('rpc/attach_news_articles',body={'items':batch})
            if type(count) is not int or not 0<=count<=len(batch):
                raise ValueError('Invalid affected-row count')
            stored+=count
        except Exception as exc:
            unknown+=len(batch)
            print('::warning::Historical link write unconfirmed:',type(exc).__name__)
    print('Historical links',source,'matched',matched,'approved',len(approved),
          'stored',stored,'unchanged',len(approved)-stored-unknown,'unconfirmed',unknown,flush=True)
    return stored,unknown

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
    if not row or not title or not desc or len(desc)>=160:return
    try:delta=(date.fromisoformat(row['created_at'][:10])-parsedate_to_datetime(item.findtext('pubDate')).date()).days
    except Exception:return
    if -1<=delta<=15:return dict(id=row['id'],title=row['title'],summary=row['comment'],url=url)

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

def local_queries(rows,regional=False,windowed=False):
    # Use only municipality names and incident types from published reports.
    # No street names, device locations or personal information enter the query.
    areas=Counter()
    for row in rows:
        lead=re.match(r'^[（(]([^）)]+)[）)]\s*(.*)',row['comment'])
        if not lead:continue
        p=next((p for p in prefs if lead[1] in (p,p if p=='北海道' else p[:-1])),None)
        if not p:continue
        city=next((c for c in cities[p] if lead[2].startswith(c)),None)
        if not city and not regional:continue
        kind=re.search('つきまとい|声かけ|露出|盗撮|痴漢|不審車両|不審者|強盗|公然わいせつ',lead[2])
        bucket=date.fromisoformat(row['created_at'][:10]).toordinal()//7 if windowed else None
        if kind:areas[(p,'' if regional else city,kind[0],bucket)]+=1
    for (pref,city,kind,bucket),count in areas.most_common():
        if not city:city=pref
        elif len(city)<3:city=pref+' '+city
        query=city+' '+kind
        if windowed:
            # Search the full accepted date range for this week's records so
            # recent reports don't crowd out older links in capped results.
            first=date.fromordinal(max(1,bucket*7))
            query+=' after:'+str(first-timedelta(days=16))+' before:'+str(first+timedelta(days=8))
        yield query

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

def plan(rows,limit,step):
    local=list(local_queries(rows))
    windows=list(local_queries(rows,windowed=True))
    days=list(date_queries(rows))
    regions=list(local_queries(rows,True))
    grouped=list(prefecture_windows(rows))
    if limit>12:
        # Include single-city queries as combined queries can exclude smaller outlets.
        # Run 16 was the last fixed window. A workflow rerun retains the same number.
        batch=max(0,int(os.environ.get('GITHUB_RUN_NUMBER','17'))-17)
        single=rotate(local,182+batch*12)
        print('archive window',batch,'available city groups',len(local))
        queries=(single[:12]+rotate(windows,batch*2)[:2]+rotate(regions,25+batch*3)[:3]
                 +single[12:]+grouped+days)
    else:
        cities_left=rotate(local,step*9)
        wide=rotate(regions,step*2)
        dates=rotate(days,step*2)
        # Prefer single municipalities. No raw headline or street detail is sent.
        queries=(cities_left[:6]+wide[:2]+rotate(windows,step*2)[:2]+list(combine_local(cities_left[6:9]))
                 +rotate(grouped,step)[:1]+cities_left+wide+dates+grouped)
    return list(dict.fromkeys(queries))[:limit]

def run():
    rows=pending()
    if not rows:return
    idx=recovery_index(rows)
    print('pending',len(rows),'eligible',len(idx),flush=True)
    if not idx:return
    used=used_urls()
    found=[]
    calls=errors=0
    start=time.monotonic()
    # Visit oldest and newest regions without bias. No retries after rate limiting.
    limit=max(0,min(36,int(os.getenv("NEWS_LOOKUPS","36"))))
    step=int(time.time()//21600)
    eligible=sorted(idx.values(),key=lambda r:r['created_at'],reverse=True)
    for q in plan(eligible,limit,step):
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
        for item in items:
            rec=match(item,idx)
            if rec:found.append(rec)
        if calls%10==0:print("feeds",calls,"hits",len(found),flush=True)
    if errors:print('::warning::Archive lookups failed:',errors)
    print('feeds',calls,'errors',errors,flush=True)
    _,unknown=save_matches(found,used,'archive',api)
    if unknown:raise RuntimeError('Archive link write unconfirmed')
if __name__=='__main__':run()
