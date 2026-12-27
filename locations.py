"""Offline locality matching. Geolonia Japanese Addresses, CC BY 4.0, rounded subset."""
import json,re,unicodedata
from pathlib import Path
def data(name):
    return json.loads(Path(__file__).with_name(name+'.json').read_text())
centers=data('centers')
towns=data('towns')
prefs=list(centers)[:47]
assert '東京都' in prefs and '沖縄県' in prefs
cities={p:sorted([k[len(p):] for k in centers if k.startswith(p) and k!=p],key=len,reverse=True) for p in prefs}
wards={c.split('市')[-1] for cs in cities.values() for c in cs if '市' in c and c.endswith('区')}
def kanji(m):
    n=int(m[1])
    s=' 一二三四五六七八九'
    return (('' if n<20 else s[n//10])+'十' if n>=10 else '')+s[n%10].strip()+'丁目'
def lookup(title,address):
    start=re.sub(r'^【(?:防犯ニュース|警察アラート)】\s*','',title)
    hint=re.match(r'^[（(]([^）)]+)[）)]\s*',start)
    if hint:start=start[hint.end():]
    pref=next((p for p in prefs if hint and hint[1] in [p,p.rstrip('都府県')]),None)
    pref=pref or next((p for p in prefs if start.startswith(p) or address.startswith(p)),None)
    for text in (start,address):
        raw=text.removeprefix(pref or '')
        if not pref and any(raw.startswith(w) for w in wards):return None
        matches=[(p,next((c for c in cities[p] if raw.startswith(c)),None)) for p in ([pref] if pref else prefs)]
        matches=[m for m in matches if m[1]]
        if len(matches)>1:return None
        if matches:
            p,c=matches[0]
            if re.match(r'役所|役場|警察署|議会', raw[len(c):]):continue
            tail=re.sub(r'(?<![0-9])([1-9][0-9]?)丁目',kanji,unicodedata.normalize('NFKC',raw[len(c):]))
            options=towns.get(p+c,{})
            t=next((k for k in sorted(options,key=len,reverse=True) if tail.startswith(k)),None)
            return (p+c+t,options[t]) if t else (p+c,centers[p+c])
