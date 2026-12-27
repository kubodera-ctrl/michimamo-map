"""Offline fixtures only. Never read live reports or user locations."""
from locations import lookup,centers,towns

for title,address in (
    ('（東京）府中市','広島県府中市'),
    ('（東京）港区','東京都新宿区'),
    ('（東京）北区西が丘3丁目','東京都北区赤羽1丁目'),
    ('（東京）北区','大阪府大阪市北区'),
    ('府中市','府中市'),
    ('（東京）広島県府中市','府中市'),
    ('（東京）北区西が丘3丁目','北区西が丘二丁目'),
    ('（京都）京都市中京区','京都府京都市南区'),
    ('（京都）京都市中京区','南区'),
    ('（東京）港区','横浜市'),
    ('（広島）福山市松永町６丁目','福山市松永町五丁目'),
    ('（広島）福山市引野町北３丁目','福山市引野町南'),
):
    assert lookup('【防犯ニュース】'+title+'で声かけ',address) is None,(title,address)

for title,address,expected in (
    ('（東京）北区西が丘３丁目','東京都北区西が丘3丁目','東京都北区西が丘三丁目'),
    ('（東京）北区西が丘3丁目','北区','東京都北区西が丘三丁目'),
    ('（東京）北区','東京都北区西が丘3丁目','東京都北区'),
    ('（広島）府中市','広島県府中市','広島県府中市'),
    ('府中市','広島県府中市','広島県府中市'),
    ('（京都）京都市中京区','京都府京都市','京都府京都市中京区'),
    ('（京都）京都市北区','京都府京都市北区','京都府京都市北区'),
    ('（京都）京都市北区','北区','京都府京都市北区'),
    ('（広島）福山市松永町６丁目','福山市松永町','広島県福山市松永町六丁目'),
    ('（広島）福山市松永町','福山市松永町６丁目','広島県福山市松永町'),
    ('（広島）福山市引野町北３丁目','福山市引野町北','広島県福山市引野町北三丁目'),
    ('（広島）福山市引野町南','福山市引野町南二丁目','広島県福山市'),
):
    point=centers.get(expected) or next(v[expected[len(c):]] for c,v in towns.items() if expected.startswith(c) and expected[len(c):] in v)
    assert lookup('【防犯ニュース】'+title+'で声かけ',address)==(expected,point),(title,address)
print('Offline locality conflict and precision checks PASS')
