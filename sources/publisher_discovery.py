"""Bounded public publisher sitemap & RSS fallback; robots and transport gates apply."""
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from .adapters import parse_feed
from .story_identity import tokens

SA_PUBLISHER_FEEDS=(
    ('Daily Maverick','https://www.dailymaverick.co.za/rss/'),
    ('Moneyweb','https://www.moneyweb.co.za/feed/'),
    ('BusinessTech','https://businesstech.co.za/news/feed/'),
    ('SAnews','https://www.sanews.gov.za/rss.xml'),
)

def discover(query,fetch,*,archive_pages=2):
    if type(archive_pages) is not int or not 2<=archive_pages<=16:raise ValueError('ARCHIVE_SITEMAP_PAGE_LIMIT')
    anchors=tokens({'title':query});rows=[];seen_urls=set()
    index='https://www.enca.com/sitemap.xml'
    try:
        raw=fetch(index)
        maps=[e.text for e in ET.fromstring(raw).iter() if e.tag.endswith('}loc')]
        maps=[u for u in maps if u.startswith(index+'?page=')]
        # eNCA's chronological sitemap pages: only the newest requested pages, never a full crawl.
        maps=sorted(maps,key=lambda u:int(u.rsplit('=',1)[1]),reverse=True)[:archive_pages]
        for url in maps:
            try:
                raw=fetch(url)
                for e in ET.fromstring(raw).iter():
                    if not e.tag.endswith('}loc') or not e.text:continue
                    link=e.text
                    if urlsplit(link).hostname!='www.enca.com' or link in seen_urls:continue
                    title=urlsplit(link).path.rsplit('/',1)[-1].replace('-',' ')
                    common=tokens({'title':title})&anchors
                    if len(common)<2:continue
                    seen_urls.add(link)
                    rows.append({'url':link,'title':title,'snippet':'Publisher sitemap lead; article capture and review required.',
                        'outlet':'eNCA','kind':'news','discovery_basis':'public_publisher_sitemap'})
            except Exception:
                continue
    except Exception:
        pass
    for outlet,feed_url in SA_PUBLISHER_FEEDS:
        if len(rows)>=10:break
        try:
            raw_feed=fetch(feed_url)
            for item in parse_feed(raw_feed,'publisher_sitemap',query):
                u=item.get('canonical_url') or item.get('url','')
                if not u or u in seen_urls:continue
                common=tokens({'title':f"{item.get('title','')} {item.get('snippet','')}"})&anchors
                if len(common)<min(2,max(1,len(anchors))):continue
                seen_urls.add(u)
                item['outlet']=item.get('outlet') or outlet
                item['discovery_basis']='public_publisher_rss'
                rows.append(item)
        except Exception:
            continue
    return rows[:10]
