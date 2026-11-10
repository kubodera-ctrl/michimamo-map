"""Run only after news-schema.sql is approved and installed."""
import json,os
from datetime import datetime,timedelta
from urllib.request import Request,urlopen
from keishicho_source import download,normalize,JST,SOURCE

def main():
    end=datetime.now(JST).replace(hour=0,minute=0,second=0,microsecond=0)
    start=end-timedelta(days=60)
    records=normalize(download(start,end),start,end)
    snapshot=dict(source_url=SOURCE,window_start=start.isoformat(),window_end=end.isoformat(),fetched_at=datetime.now(JST).isoformat(),records=records)
    key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
    request=Request('https://ckftozjhdszlwqnylmxv.supabase.co/rest/v1/rpc/sync_keishicho_news',data=json.dumps({'snapshot':snapshot},ensure_ascii=False).encode(),headers={'apikey':key,'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    with urlopen(request,timeout=60) as r: result=json.load(r)
    if result!=len(records):raise RuntimeError('unexpected sync count; inspect state before retry')
    print(json.dumps({'synced':result,'correction_review':sum(x['correction_review'] for x in records)}))
if __name__=='__main__':main()
