"""Meaningful static-site checks, also usable before a Pages push."""
from __future__ import annotations
import collections, json, re, sys
from pathlib import Path
from urllib.parse import urlsplit, unquote, urljoin
from lxml import html
from content import ROOT, ORIGIN, load_json, save_json, normalized, route_of
from translate import numeric_signature, glossary, replace_terms

DIST=ROOT/'dist'
STAT_PAGE=re.compile(r'/learnatorium/(?:heroes|bosses|mobs)/[^/]+')
ITEM_PAGE=re.compile(r'/learnatorium/items(?:/[^/]+)?')
MONTHS=dict(zip('January February March April May June July August September October November December'.split(),range(1,13)))

def values(text):
    text=re.sub(r'^\s*[-–—]\s+(?=\d)','',text)
    text=re.sub(r'([+-])\s+(?=\d)',r'\1',text)
    return collections.Counter(numeric_signature(text))

def date_values(text):
    """Normalize a written English month only in a complete calendar date."""
    pattern=r'\b(\d{1,2}) ('+'|'.join(MONTHS)+r') (\d{4})\b'
    return values(re.sub(pattern,lambda m:f'{m.group(1)} {MONTHS[m.group(2)]} {m.group(3)}',text))

def check_stat_help(tree,route,failures):
    labels=tree.find_class('stat-label')
    ids=collections.Counter(tree.xpath('//@id'))
    for label in labels:
        row=label.getparent()
        buttons=row.find_class('zh-stat-info')
        tips=row.xpath('.//*[@role="tooltip" and normalize-space(@data-en) and normalize-space(@data-zh)]')
        if len(buttons)==len(tips)==1:
            button=buttons[0];tip_id=tips[0].get('id')
            if (button.tag=='button' and normalized(button.get('aria-label')) and button.find_class('fa-circle-info')
                and tip_id and ids[tip_id]==1 and button.get('aria-describedby')==tip_id):
                continue
        failures.append({'route':route,'error':'missing or invalid stat tooltip','stat':normalized(label.text_content())})
    return len(labels)

def item_snapshot(tree,asset_map=None):
    # Compare prices and icon identities in order, including repeated components.
    areas=tree.xpath('//*[@id="items-grid" or @class="item-detail-view"]')
    if len(areas)!=1:return None
    area=areas[0]
    images=area.xpath('.//img/@src')
    if asset_map is not None:
        images=[asset_map.get(urljoin(ORIGIN,url),{}).get('local_path','') for url in images]
    costs=area.find_class('item-detail-cost')+area.find_class('wiki-item-cost')
    return {
        'images':[url.rsplit('/',1)[-1] for url in images],
        'prices':[numeric_signature(n.text_content()) for n in costs],
        'icons':collections.Counter(c for classes in area.xpath('.//@class') for c in classes.split()
                                    if c.startswith('bi-') or c=='fa-coins'),
    }

def main():
    failures=[];links=0;assets=0;external=set();numbers={};missing_imgs=set();runtime_scripts=set();terms=glossary();number_names=set()
    lexical={x['en']:x for p in ('guide-numeric-lexical-review.json','numeric-lexical-review.json','accuracy-numeric-semantic-review.json') for x in load_json(ROOT/'reports'/p,[])}
    lexical_used={};rendered_videos=collections.Counter();rendered_stats={}
    rendered_items={};asset_map=load_json(ROOT/'reports/asset-manifest.json')['assets']
    patch_previews=load_json(ROOT/'content/patch-previews.json')
    for filename in ('fa-solid-900.woff2','fontawesome-LICENSE.txt'):
        target=DIST/'assets'/filename
        if not target.is_file() or target.read_bytes()!=(ROOT/'content'/filename).read_bytes():
            failures.append({'error':'missing or incorrect coin font asset','file':filename})
    pages=sorted(DIST.rglob('*.html'))
    for page in pages:
        tree=html.fromstring(page.read_bytes())
        route=tree.xpath('string(//body/@data-route)')
        if route=='/':
            styles=''.join(tree.xpath('//head/style/text()'))
            if '.video-hero' not in styles or tree.xpath('//head/link[@rel="stylesheet"]'):
                failures.append({'error':'homepage trailer styles must be available at first paint'})
            for url in set(re.findall(r"""url\(["']?([^"')]+)""",styles)):
                if url.startswith('data:'):continue
                if not url.startswith('assets/') or not (DIST/url).is_file():
                    failures.append({'error':'missing inline homepage style asset','url':url})
                assets+=1
            videos=tree.xpath('//video[@muted and @playsinline and @loop]')
            if len(tree.xpath('//video[@autoplay and @preload="auto"]'))!=1 or len(tree.xpath('//video[@data-preview and not(@autoplay) and @preload="none"]'))!=2:
                failures.append({'error':'only the homepage trailer should load on startup'})
            if tree.xpath('//script[contains(@src,"search-index.js")]'):
                failures.append({'error':'unused search index on homepage'})
            clips=tree.xpath('//video/@src|//video/source/@src|//*[@data-video]/@data-video')
            if len(videos)!=3 or len(set(clips))!=9 or not all(x.startswith('assets/') and x.endswith('.mp4') for x in clips):
                failures.append({'error':'homepage video coverage or autoplay attributes changed'})
        if route in patch_previews:
            expected={ORIGIN+v+'.webm' for v in patch_previews[route].values()}
            # Older notes also embed before/after map videos outside the preview buttons.
            actual=set(tree.xpath('//video[@class="zh-patch-preview" and @controls and @poster]/@src'))
            if actual!=expected or tree.find_class('preview-video'):
                failures.append({'page':route,'error':'incomplete patch previews'})
        if STAT_PAGE.fullmatch(route):rendered_stats[route]=check_stat_help(tree,route,failures)
        if ITEM_PAGE.fullmatch(route):rendered_items[route]=item_snapshot(tree)
        for trigger in tree.xpath('//*[@data-youtube-id]'):
            video_id=trigger.get('data-youtube-id')
            rendered_videos[(route,video_id)]+=1
            if trigger.tag!='a' or trigger.get('href')!='https://www.youtube.com/watch?v='+video_id or not trigger.xpath('.//img[@src]'):
                failures.append({'page':str(page.relative_to(DIST)),'error':'video missing usable watch link or thumbnail','video_id':video_id})
        if tree.get('lang')!='zh-CN':failures.append({'page':str(page.relative_to(DIST)),'error':'missing zh-CN lang'})
        if tree.xpath('//form|//input[@type="password"]'):failures.append({'page':str(page.relative_to(DIST)),'error':'unexpected authentication/submission form'})
        for node in tree.xpath('//*[@href or @src or @poster or @data-video or @data-poster]'):
            for key in ('href','src','poster','data-video','data-poster'):
                url=node.get(key)
                if not url:continue
                p=urlsplit(url)
                if p.scheme or p.netloc:
                    if p.scheme in ('http','https'):external.add(url)
                    continue
                if not p.path:continue
                target=(page.parent/unquote(p.path)).resolve()
                if p.path.startswith('/'):
                    failures.append({'page':str(page.relative_to(DIST)),'error':'root absolute local path','url':url});continue
                if not target.is_relative_to(DIST.resolve()):failures.append({'page':str(page.relative_to(DIST)),'error':'local path escapes dist','url':url});continue
                if not target.exists():failures.append({'page':str(page.relative_to(DIST)),'error':'missing local target','url':url})
                if node.tag=='a':links+=1
                else:assets+=1
        for node in tree.xpath('//script[@src]'):
            runtime_scripts.add(node.get('src').split('/')[-1])
            if node.get('src').split('/')[-1] not in ('site.js','search-index.js'):
                failures.append({'page':str(page.relative_to(DIST)),'error':'unexpected runtime script','url':node.get('src')})
        for node in tree.xpath('//*[@data-en and @data-zh]'):
            en=node.get('data-en');zh=node.get('data-zh')
            if en in lexical and lexical[en]['zh']==zh and values(en)!=values(zh):
                lexical_used[en]=lexical[en];continue
            # Named skills and ordinal labels may spell numbers in Chinese. This
            # is accepted only for the exact, reviewed glossary transformation.
            if values(en)!=values(zh) and (replace_terms(en,terms)==zh or date_values(en)==values(zh)):
                number_names.add(en);continue
            if values(en)!=values(zh):
                entry=numbers.setdefault(en,{'en':en,'zh':zh,'source_numbers':numeric_signature(en),'translated_numbers':numeric_signature(zh),'pages':[]})
                if len(entry['pages'])<3:entry['pages'].append(str(page.relative_to(DIST)))
    # Compare output against original facade thumbnails, not the generated
    # manifest: this catches accidentally converting a player back to a link.
    source_videos=collections.Counter();source_heroes=set();source_items=set()
    source_records={r['route']:r for r in load_json(ROOT/'reports/crawl-manifest.json').get('pages',[]) if r.get('status')==200 and r.get('content_available',True)}
    for route,record in source_records.items():
        path=ROOT/record.get('file','')
        if not path.is_file():continue
        raw=path.read_text()
        if route=='/learnatorium/heroes':
            source_heroes={route_of(url) for url in html.fromstring(raw).xpath('//*[@id="heroes-grid"]/a/@href')}
            source_heroes.discard(None)
        if ITEM_PAGE.fullmatch(route):
            original=html.fromstring(raw)
            if route=='/learnatorium/items':
                source_items={route_of(url) for url in original.xpath('//*[@id="items-grid"]/a/@href')}
            expected=item_snapshot(original,asset_map)
            if not expected or rendered_items.get(route)!=expected:
                failures.append({'route':route,'error':'item image, price or icon mismatch'})
        if STAT_PAGE.fullmatch(route):
            expected=raw.count('fa-circle-info')
            if rendered_stats.get(route,0)!=expected:
                failures.append({'route':route,'error':'stat tooltip coverage mismatch','expected':expected,'actual':rendered_stats.get(route,0)})
        if 'youtube-facade' not in raw:continue
        original=html.fromstring(raw)
        for trigger in original.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," youtube-facade ")]'):
            source=trigger.xpath('string(.//img/@src)')
            parts=urlsplit(source).path.split('/')
            if len(parts)>=4 and parts[1] in ('vi','vi_webp'):
                source_videos[(route,parts[2])]+=1
    if rendered_videos!=source_videos:
        failures.append({'error':'source video coverage mismatch','missing':[list(k)+[n] for k,n in (source_videos-rendered_videos).items()],'unexpected':[list(k)+[n] for k,n in (rendered_videos-source_videos).items()]})
    video_check={'source_videos':sum(source_videos.values()),'restored_videos':sum(rendered_videos.values()),'video_pages':len({route for route,video_id in source_videos}),'passed':rendered_videos==source_videos}
    save_json(ROOT/'reports/video-validation.json',video_check)
    index=(DIST/'assets/search-index.js').read_text()
    records=json.loads(index.removeprefix('window.HON_SEARCH_INDEX=').strip().removesuffix(';'))
    byroute=collections.Counter(x['route'] for x in records)
    for route,count in byroute.items():
        if count!=1:failures.append({'error':'duplicate search route','route':route})
    heroes={r for r in byroute if re.fullmatch('/learnatorium/heroes/[^/]+',r)}
    counts={'heroes':len(heroes),'items':sum(bool(re.fullmatch('/learnatorium/items/[^/]+',r)) for r in byroute)}
    if len(source_heroes)<112:
        failures.append({'error':'incomplete source hero list','minimum':112,'actual':len(source_heroes)})
    if heroes!=source_heroes:
        failures.append({'error':'hero coverage mismatch','missing':sorted(source_heroes-heroes),'unexpected':sorted(heroes-source_heroes)})
    items={r for r in byroute if r.startswith('/learnatorium/items/')}
    if len(source_items)<196 or items!=source_items:
        failures.append({'error':'item coverage mismatch','minimum':196,'actual':len(items),'missing':sorted(source_items-items),'unexpected':sorted(items-source_items)})
    report={'html_pages':len(pages),'indexed_pages':len(records),'internal_links_checked':links,'local_assets_checked':assets,'runtime_scripts':sorted(runtime_scripts),'core_detail_counts':counts,'structural_errors':failures,'numeric_mismatches':list(numbers.values()),'reviewed_number_name_translations':sorted(number_names),'reviewed_numeric_lexical_exceptions':list(lexical_used.values()),'external_url_count':len(external),'video_coverage':video_check}
    save_json(ROOT/'reports/validation.json',report)
    save_json(ROOT/'reports/numeric-final-review.json',list(numbers.values()))
    print(json.dumps({k:v for k,v in report.items() if k not in ('structural_errors','numeric_mismatches')},ensure_ascii=False))
    print(json.dumps({'structural_errors':len(failures),'numeric_review_required':len(numbers)},ensure_ascii=False))
    if failures:
        print(json.dumps(failures[:10],ensure_ascii=False,indent=2));return 1
    if numbers:return 1
    return 0

if __name__=='__main__':sys.exit(main())
