"""Shared, deterministic HTML cleanup and translation extraction."""
from __future__ import annotations
import json, re
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from lxml import html, etree

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://heroesofnewerth.com"
LOCALES = set('th fil id ms vi my lo km ko zh-hans zh-hant ja ru uk es pt-br de tr fr pl el sv fi da no nl'.split())
ATTRS = ('alt', 'title', 'placeholder', 'aria-label')
EN = re.compile(r'[A-Za-z]{2,}')
HAN = re.compile(r'[\u3400-\u9fff]')
FOREIGN = re.compile(r'[\u0400-\u052f\u0370-\u03ff\u0e00-\u0e7f\u1000-\u109f\u3040-\u30ff\uac00-\ud7af\u0600-\u06ff]{2,}')

def normalized(text):
    return ' '.join((text or '').split())

def route_of(url):
    parts = urlsplit(url)
    if parts.netloc and parts.netloc not in ('heroesofnewerth.com','www.heroesofnewerth.com'):
        return None
    segs = parts.path.strip('/').split('/')
    if segs and segs[0].lower() in LOCALES:
        segs = segs[1:]
    route = '/' + '/'.join(segs)
    return route.rstrip('/') or '/'

def source_tree(path):
    tree = html.fromstring(Path(path).read_bytes())
    # The source application must never hydrate and overwrite translated text,
    # submit a copied login form, register workers or send original analytics.
    for node in list(tree.xpath('//script|//noscript|//iframe|//form|//footer|//nav[contains(concat(" ",normalize-space(@class)," ")," navbar ")]|//*[@id="loginModal"]|//*[contains(concat(" ",normalize-space(@class)," ")," navbar-opaque ")]|//*[contains(concat(" ",normalize-space(@class)," ")," language-selector ")]')):
        if node.getparent() is not None:
            node.drop_tree()
    for node in tree.xpath('//comment()'):
        if node.getparent() is not None:
            node.drop_tree()
    for node in tree.iter():
        if not isinstance(node.tag,str):
            continue
        for attr in list(node.attrib):
            if attr.startswith('on') or attr in ('data-discover','data-reactroot'):
                del node.attrib[attr]
    return tree

def translatable(text):
    text = normalized(text)
    if not EN.search(text) and not FOREIGN.search(text):
        return False
    if re.fullmatch(r'(?:https?://|www\.)\S+|\S+@\S+\.\S+',text):
        return False
    if re.fullmatch(r'[A-Za-z0-9_./-]+\.(?:exe|zip|dll|cfg|png|webp|json|xml)',text):
        return False
    return True

def strings(tree):
    for node in tree.xpath('//body//text()'):
        p = node.getparent().getparent() if node.is_tail else node.getparent()
        if p is None:continue
        if p.tag in ('style','code','pre','kbd','samp') or p.get('data-preserve') is not None or p.xpath('ancestor::code|ancestor::pre|ancestor::*[@data-preserve]'):
            continue
        value = normalized(str(node))
        if translatable(value):
            yield value
    for node in tree.xpath('//body//*'):
        for key in ATTRS:
            value = normalized(node.get(key))
            if translatable(value):
                yield value
    for node in tree.xpath('//title|//meta[@name="description"]'):
        value=normalized(node.get('content') if node.tag=='meta' else node.text_content())
        if translatable(value):
            yield value

def load_json(path, default=None):
    p=Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else ({} if default is None else default)

def save_json(path,value):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    tmp.replace(p)

def extract():
    found={}
    pages=sorted((ROOT/'source/pages').glob('*.html'))
    for path in pages:
        if path.name.startswith('sitemap'):
            continue
        try:
            tree=source_tree(path)
            route=route_of(tree.xpath('string(//link[@rel="canonical"]/@href)'))
            for value in strings(tree):
                record=found.setdefault(value,{'count':0,'pages':[]})
                record['count']+=1
                if len(record['pages'])<3 and route not in record['pages']:
                    record['pages'].append(route)
        except (ValueError,etree.ParserError) as exc:
            print('Extraction error:',path.name,str(exc),flush=True)
    save_json(ROOT/'content/source-strings.json',found)
    print(json.dumps({'pages':len(pages),'unique_strings':len(found),'words':sum(len(x.split()) for x in found),'characters':sum(map(len,found))}),flush=True)

if __name__=='__main__':
    extract()
