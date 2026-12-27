"""Offline locality matching. Geolonia Japanese Addresses, CC BY 4.0, rounded subset."""
import json,re,unicodedata
from pathlib import Path
def data(name):
    return json.loads(Path(__file__).with_name(name+'.json').read_text())
centers=data('centers')
towns=data('towns')
def keys_with_districts(options):
    roots={re.sub(r'[一二三四五六七八九十]+丁目$','',key) for key in options}
    return sorted(set(options)|roots-{''},key=len,reverse=True)
town_keys={city:keys_with_districts(options) for city,options in towns.items()}
prefs=list(centers)[:47]
assert '東京都' in prefs and '沖縄県' in prefs
cities={p:sorted([k[len(p):] for k in centers if k.startswith(p) and k!=p],key=len,reverse=True) for p in prefs}
wards={c.split('市')[-1] for cs in cities.values() for c in cs if '市' in c and c.endswith('区')}
all_cities=tuple({c for cs in cities.values() for c in cs})
def kanji(m):
    n=int(m[1])
    s=' 一二三四五六七八九'
    return (('' if n<20 else s[n//10])+'十' if n>=10 else '')+s[n%10].strip()+'丁目'
def lookup(title,address):
    start=re.sub(r'^【(?:防犯ニュース|警察アラート)】\s*','',title or '').strip()
    address=(address or '').strip()
    hint=re.match(r'^[（(]([^）)]+)[）)]\s*',start)
    if hint:start=start[hint.end():]
    # Compare all explicit prefectures before resolving either municipality.
    # Removing exactly one suffix preserves 京都 in 京都府.
    explicit={p for p in prefs if start.startswith(p) or address.startswith(p)
              or (hint and hint[1] in (p,p if p=='北海道' else p[:-1]))}
    if len(explicit)>1:return None
    pref=next(iter(explicit),None)
    resolved=[]
    ward_hints=set()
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
            t=next((k for k in town_keys.get(p+c,()) if tail.startswith(k)),None)
            resolved.append((p+c,t,options.get(t,centers[p+c])))
        elif pref:
            # A standalone ward can abbreviate a local designated city.
            ward=next((w for w in wards if raw.startswith(w)),None)
            if ward and any(c.endswith('市'+ward) for c in cities[pref]):
                ward_hints.add(ward)
            elif raw.startswith(all_cities):
                return None
    if not resolved:return None
    city,town,point=resolved[0]
    if any(not (city.endswith('市'+w) or
                (city.endswith('市') and city+w in centers)) for w in ward_hints):
        return None
    if len(resolved)==2:
        other,other_town,_=resolved[1]
        if city!=other:
            parent,child=sorted((city,other),key=len)
            if not (parent.endswith('市') and child.startswith(parent) and child.endswith('区')):
                return None
        elif town and other_town and town!=other_town:
            # A bare town and its numbered district are compatible, but
            # two distinct numbered districts must not be collapsed.
            parent,child=sorted((town,other_town),key=len)
            if not child.startswith(parent) or not re.fullmatch(r'[一二三四五六七八九十]+丁目',child[len(parent):]):
                return None
    # Preserve headline precision. A finer address never sharpens the result.
    return city+(town if town in towns.get(city,{}) else ''),point
