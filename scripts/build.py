"""Build the fully static Chinese snapshot. Requires Python 3.10+ and the packages in requirements.txt.

No original React bundle, tracker, authentication form or live API is shipped.
All URLs are relative, including under GitHub project Pages subdirectories.
"""
from __future__ import annotations
import argparse, collections, html as stdhtml, json, os, re, shutil
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from lxml import html, etree
from content import ROOT, ORIGIN, ATTRS, HAN, EN, FOREIGN, source_tree, route_of, normalized, load_json, save_json
from translate import glossary, quick, replace_terms, numeric_signature, IDENTITIES

DIST=ROOT/'dist'
DATE='2026-11-28'
ICONS={
 'fa-search':'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
 'fa-id-badge':'<rect x="5" y="2" width="14" height="20" rx="2"/><circle cx="12" cy="8" r="2.4"/><path d="M8 18v-2a4 4 0 0 1 8 0v2Z"/>',
 'fa-bag-shopping':'<path d="M4 8h16l1 14H3L4 8Z"/><path d="M8 9V6a4 4 0 0 1 8 0v3"/>',
 'fa-map':'<path d="m3 5 6-3 6 3 6-3v17l-6 3-6-3-6 3V5Z"/><path d="M9 2v17M15 5v17"/>',
 'fa-gear':'<path d="m9 2-1 3-3 1-3 3 2 3-1 4 3 3 4-1 2 3 4-1 1-3 3-2-1-4 1-3-3-3-4 1-2-2Z"/><circle cx="11.5" cy="11.5" r="3"/>',
 'fa-trophy':'<path d="M7 3h10v7a5 5 0 0 1-10 0V3ZM7 5H3v4a4 4 0 0 0 4 4M17 5h4v4a4 4 0 0 1-4 4M12 15v6M7 22h10"/>',
 'fa-shield-halved':'<path d="m12 2 9 4-1 9-8 7-8-7-1-9 9-4Z"/><path d="M12 2v20"/>',
 'fa-circle-info':'<path fill="currentColor" fill-rule="evenodd" stroke="none" d="M12 0a12 12 0 1 0 0 24 12 12 0 1 0 0-24Zm0 5.5a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 1 0 0-3.4ZM9 10.5h4.5V16H15v2H9v-2h1.5v-3.5H9Z"/>',
 'fa-thumbtack':'<path d="m9 3 6 0 0 5 4 4v2H5v-2l4-4V3ZM12 14v8"/>',
 'fa-star':'<path d="m12 2 3 7 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1 3-7Z"/>',
 'fa-heart':'<path d="M12 21 3 12C-2 4 8-1 12 6c4-7 14-2 9 6l-9 9Z"/>',
}

def esc(s):return stdhtml.escape(str(s),quote=True)
def path_for(route):return DIST/route.lstrip('/')/'index.html' if route!='/' else DIST/'index.html'
def relative(target,page):return os.path.relpath(target,page.parent).replace(os.sep,'/')
def href(route,page):return relative(path_for(route),page)
def slug(value):return re.sub(r'[^a-z0-9]+','-',value.lower().replace("'",'')).strip('-')
def class_has(node,value):return value in (node.get('class') or '').split()

class Builder:
    def __init__(self):
        self.terms=glossary();self.memory=load_json(ROOT/'content/translations.json');self.overrides={}
        self.memory.update(load_json(ROOT/'content/translations-foreign.json'))
        for p in sorted((ROOT/'content').glob('overrides*.json')):
            if not p.name.startswith('overrides-audit-'):self.overrides.update(load_json(p))
        # Accuracy audit corrections override all legacy translation batches.
        for p in sorted((ROOT/'content').glob('overrides-audit-*.json')):self.overrides.update(load_json(p))
        self.custom=load_json(ROOT/'content/overrides-custom.json')
        self.overrides.update(self.custom)
        # Already-Chinese source paragraphs can still contain English skin names
        # and UI labels. Do not let Chinese identity entries mask those phrases.
        self.inline_terms={k:v for k,v in self.terms.items() if not HAN.search(k)}
        for name in ('overrides-ui.json','overrides-world.json','overrides-patch-quality.json','overrides-quality.json','overrides-final-polish.json','overrides-final-polish-inventory.json','overrides-final-polish-root.json','overrides-custom.json'):
            self.inline_terms.update({k:v for k,v in load_json(ROOT/'content'/name).items() if not HAN.search(k) and len(k)<=100})
        for p in sorted((ROOT/'content').glob('inline-*.json')):self.inline_terms.update(load_json(p))
        self.inline_terms.update({'Kongor Studios':'Kongor Studios','Frostburn Studios':'Frostburn Studios','Heroes of Newerth: Reborn':'超神英雄：重生','HoN: Reborn':'HoN：重生','Learnatorium':'学习中心'})
        for word in ('The','the','A','a','An','an','Of','of','To','to','At','at','In','in','On','on','For','for','As','as'):
            self.inline_terms.pop(word,None)
        self.inline_terms.update({k:v for k,v in self.custom.items() if not HAN.search(k)})
        self.assets=load_json(ROOT/'reports/asset-manifest.json').get('assets',{})
        self.manifest=load_json(ROOT/'reports/crawl-manifest.json')
        self.records={p['route']:p for p in self.manifest.get('pages',[]) if p.get('status')==200 and p.get('content_available',True) and (ROOT/p.get('file','')).is_file()}
        self.gamedata=load_json(ROOT/'source/gamedata.json')
        self.stat_help=load_json(ROOT/'content/stat-help.json')
        self.patch_previews=load_json(ROOT/'content/patch-previews.json')
        self.home_videos=load_json(ROOT/'content/home-videos.json')
        # Fall back to the official file if a later snapshot changes the trailer.
        self.trailer=None
        original=self.assets.get(ORIGIN+'/hon-content/media/video/'+self.home_videos['trailer']+'.mp4')
        optimized=self.home_videos['optimizedTrailer']
        if original and original['sha256']==optimized['sourceSha256']:
            self.trailer=ROOT/'content'/optimized['file']
            self.assets[original['canonical_url']]={**original,'local_path':'assets/'+self.trailer.name}
        self.heroes={slug(x['translatedName']):x for x in self.gamedata.get('heroes',[])}
        self.hero_roles={}
        for route,record in self.records.items():
            if re.fullmatch(r'/learnatorium/heroes/[^/]+',route):
                t=html.fromstring((ROOT/record['file']).read_bytes())
                self.hero_roles[route.split('/')[-1]]=[normalized(n.text_content()) for n in t.xpath('//*[contains(@class,"hero-role-badge")]/span')]
        self.names={x['translatedName'] for section in ('heroes','items','abilities') for x in self.gamedata.get(section,[])}
        self.authors=set()
        self.guides_by_hero=collections.defaultdict(list)
        for record in self.records.values():
            if record['route'].startswith('/guides'):
                raw=(ROOT/record['file']).read_text()
                if record.get('content_kind')=='api-rendered':
                    directory=re.search(r'href="/zh-hans(/guides/heroes/[^"]+)"',raw)
                    if directory:self.guides_by_hero[directory[1]].append(record)
                self.authors.update(re.findall(r'"authorName"\s*:\s*"([^"<>]+)"',raw))
        self.missing=collections.Counter();self.numeric=[];self.report=[];self.index=[];self.asset_missing=set();self.official_links=set()
        self.cache={};self.used={};self.videos=[];self.context_corrections=[]
        self.bridges={
            '/signup':('账号注册','注册、验证邮箱和登录由官方账号系统处理。'),
            '/marketplace':('官方市场','市场报价、交易和库存属于实时账号服务。'),
            '/redeem':('兑换中心','兑换码校验与兑换结果由官方系统处理。'),
            '/vouchers':('代金券','代金券余额、购买和使用由官方系统处理。'),
            '/support':('客服支持','提交工单、查看回复和账号申诉需要使用官方客服。'),
            '/bugs':('问题反馈','提交问题、追踪处理状态和评论需要使用官方反馈系统。'),
            '/custom-icons':('自定义图标','上传、购买和启用自定义图标需要官方账号。'),
            '/submissions':('提交精彩时刻','投稿与视频提交请使用官方表单。'),
            '/login':('登录官网','请在官方站点使用你的 HoN 账号登录。'),
        }
        self.routes=set(self.records)|set(self.bridges)|{'/','/learnatorium','/search','/about-translation','/site-map'}

    def tr(self,text):
        s=normalized(text)
        if re.fullmatch(r'(?:https?://|www\.)\S+|\S+@\S+\.\S+',s):return s
        if s in IDENTITIES or s in self.authors and s not in self.terms and s not in self.overrides:return s
        if s in self.cache:return self.cache[s]
        if s in self.custom:result=self.custom[s];method='custom-override'
        elif s in self.names and s in self.terms:result=self.terms[s];method='entity-glossary'
        elif s in self.overrides:result=self.overrides[s];method='reviewed-override'
        elif not (EN.search(s) or FOREIGN.search(s)):
            result=re.sub(r'(?<![\w.])(\d+(?:[,.]\d+)*)\s*([gs])\b',lambda m:m.group(1)+(' 金币' if m.group(2)=='g' else ' 秒'),s)
            if result==s:return s
            method='unit-format'
        elif s in self.terms:result=self.terms[s];method='glossary'
        elif s in self.inline_terms:result=self.inline_terms[s];method='inline-glossary'
        elif s in self.memory and isinstance(self.memory[s],dict) and self.memory[s].get('method') not in ('glossary','preserved'):
            record=self.memory[s];result=record['zh'];method=record.get('method','saved')
        else:
            result=quick(s,self.terms)
            method='glossary'
            if result is None:
                record=self.memory.get(s)
                if record:result=record['zh'] if isinstance(record,dict) else record;method=record.get('method','saved') if isinstance(record,dict) else 'saved'
                else:result=replace_terms(s,self.terms);self.missing[s]+=1;method='missing'
        if method=='glossary' and HAN.search(s):
            result=replace_terms(s,self.inline_terms)
            result=re.sub(r'([\u3400-\u9fff][\u3400-\u9fff· ]{1,60})\s*[（(]\s*\1\s*[）)]',r'\1',result)
        if method=='human':method='reviewed-memory'
        self.cache[s]=result;self.used[s]=method
        return result

    def asset(self,url,page,base=ORIGIN):
        if not url or url.startswith(('data:','#')):return url
        absolute=urljoin(base,url)
        item=self.assets.get(absolute)
        if item and item.get('status')=='ok':return relative(DIST/item['local_path'],page)
        if not absolute.startswith(('http:','https:')):return absolute
        if re.search(r'\.(mp4|webm|ogg|wav|mp3)(?:$|\?)',absolute):return absolute
        self.asset_missing.add(absolute)
        return absolute

    def header(self,page,route):
        sections=[('/','首页'),('/learnatorium/heroes','英雄'),('/learnatorium/items','物品'),('/learnatorium/mechanics','机制'),('/guides','攻略'),('/patch-notes','更新日志'),('/search','搜索')]
        nav=''.join(f'<a href="{href(r,page)}" class="{"active" if route==r or r!="/" and route.startswith(r+"/") else ""}">{label}</a>' for r,label in sections)
        more=[('/learnatorium/maps','地图与模式'),('/learnatorium/bosses','首领'),('/learnatorium/mobs','小兵与野怪'),('/welcome-back','回归指南'),('/more-information','关于游戏'),('/rules','行为准则'),('/site-map','全站目录'),('/about-translation','汉化说明')]
        more.insert(-2,('/fair-play','公平游戏与反作弊'))
        menu=''.join(f'<a href="{href(r,page)}">{label}</a>' for r,label in more if r in self.routes)
        logo=self.asset('/hon-content/media/img/hon_icon-96.webp',page)
        return f'''<header class="zh-header"><div class="zh-header-inner"><a class="zh-brand" href="{href('/',page)}"><img src="{esc(logo)}" alt="HoN 凤凰徽记" width="42" height="42"><span><strong>超神英雄 · 重生</strong><small>中文资料站</small></span></a><button class="zh-menu-toggle" aria-expanded="false" aria-controls="zh-nav">菜单</button><nav class="zh-nav" id="zh-nav" aria-label="主导航">{nav}<details class="zh-more"><summary>更多</summary><div class="zh-more-panel">{menu}</div></details></nav><button class="zh-source-toggle" aria-pressed="false" title="切换译文与原文，英文名称也可用于搜索">中英对照</button></div></header>'''

    def shell(self,body,title,page,route,source_url=None,summary=''):
        page_date=(self.records.get(route,{}).get('fetched_at') or DATE)[:10]
        styles=['/assets/bootstrap.min-CcYoYf_H.css','/assets/style-UGNptk7S.css']
        if route=='/':
            # Keep the trailer independent of render-blocking stylesheet requests.
            from home_css import home_styles
            paths=[ROOT/self.assets[ORIGIN+url]['source_path'] for url in styles]
            css=['<style>',home_styles(body+self.header(page,route),paths,ROOT/'content/site.css'),'</style>']
        else:
            css=[f'<link rel="stylesheet" href="{esc(self.asset(url,page))}">' for url in styles]
            css.append(f'<link rel="stylesheet" href="{relative(DIST/"assets/site.css",page)}">')
        footer=f'''<footer class="zh-footer"><div class="zh-footer-inner"><div><strong>HoN 重生 · 中文资料站</strong><p>非官方中文翻译快照 · {page_date}。游戏名称、原文和美术素材归原权利人所有。</p><p>Heroes of Newerth © Garena Online · 原站运营：Kongor Studios</p><a href="{href('/about-translation',page)}">译名与翻译说明</a><a href="{href('/site-map',page)}">全站目录</a><a href="https://heroesofnewerth.com/zh-hans/" target="_blank" rel="noopener noreferrer">官方网站</a></div></div></footer>'''
        source=f'<a href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">查看官方原页</a>' if source_url else f'<a href="{href("/about-translation",page)}">查看汉化说明</a>'
        # The homepage has no search input. Keep its first requests for the trailer.
        search_script='' if route=='/' else f'<script src="{relative(DIST/"assets/search-index.js",page)}" defer></script>'
        root=relative(DIST/'index.html',page).removesuffix('index.html')
        return f'''<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><title>{esc(title)} · HoN 中文资料站</title><meta name="description" content="{esc(summary or title+'，超神英雄重生非官方中文资料。')}">{''.join(css)}<link rel="icon" href="{esc(self.asset('/hon-content/media/img/hon_icon-96.webp',page))}"></head><body data-root="{root}" data-route="{esc(route)}">{self.header(page,route)}<div class="zh-notice"><span>非官方中文资料 · {page_date} 快照 · 支持中英文检索</span>{source}</div><main class="zh-content" id="main-content">{body}</main>{footer}<button class="zh-back-top" aria-label="返回页面顶部">回到顶部</button>{search_script}<script src="{relative(DIST/'assets/site.js',page)}" defer></script></body></html>'''

    def context_tr(self,key,route,node,attribute=None):
        # A short source label can describe different entities. Match the source
        # DOM context before translating it; keep explicit user overrides first.
        source=normalized(key)
        if source in self.custom:return self.tr(source)
        result=None;reason=None
        if source=='Gold' and route=='/patch-notes/0.13.1' and node.xpath('ancestor-or-self::*[contains(concat(" ",normalize-space(@class)," ")," vp-inclusion ") or contains(concat(" ",normalize-space(@class)," ")," vp-jade-tier ")]'):
            result='黄金';reason='由礼包继承标签或翡翠币档位表确定黄金档位；通用货币 Gold 仍译金币。'
        elif source=='Frames' and route=='/patch-notes/0.12.7' and node.tag=='strong' and node.getparent() is not None and '头像' in node.getparent().text_content():
            result='头像框';reason='个人资料装饰，非动画帧数。'
        elif source=='OP' and attribute=='alt' and node.tag=='img':
            image_path=urlsplit(node.get('src','')).path
            if image_path=='/heroes/1451/icon.webp':
                result=self.tr('Ophelia');reason='由英雄图标资源 ID 1451 确定奥菲莉娅。'
            elif image_path=='/items/2289/icon.webp':
                result=self.tr("Ophelia's Pact");reason='由物品图标资源 ID 2289 确定奥菲莉娅之契。'
        elif source=='War' and route in ('/guides/8823dda6-7d5c-493d-b149-f4a1d26705d5','/guides/heroes/war-beast','/learnatorium/heroes/war-beast'):
            result=self.tr('War Beast');reason='该攻略的 heroName 为 Hero_WarBeast，标题 War 是英雄简称。'
        elif source=='Damage' and (route=='/learnatorium/mechanics/damage' or any(route_of(x)=='/learnatorium/mechanics/damage' for x in node.xpath('ancestor-or-self::a/@href'))):
            result='攻击力';reason='此机制条目讲述普通攻击属性；一般伤害文本保留伤害。'
        if result is None:return self.tr(source)
        self.context_corrections.append({'route':route,'en':source,'zh':result,'attribute':attribute,'reason':reason})
        return result

    def wrap_text(self,node,route):
        original=str(node);key=normalized(original)
        if not (EN.search(key) or FOREIGN.search(key) or key in self.overrides or re.search(r'\d\s*[gs]\b',key)):return
        parent=node.getparent()
        context=parent.getparent() if node.is_tail else parent
        if context is None or context.tag in ('script','style','code','pre','kbd','samp','svg') or context.get('data-preserve') is not None or context.xpath('ancestor::code|ancestor::pre|ancestor::svg|ancestor::*[@data-preserve]'):return
        result=self.context_tr(key,route,context)
        if result==key:return
        leading=original[:len(original)-len(original.lstrip())];trailing=original[len(original.rstrip()):]
        if parent.tag in ('option','textarea','title'):
            if node.is_tail:parent.tail=leading+result+trailing
            else:parent.text=leading+result+trailing
            return
        span=html.Element('span',{'class':'zh-text','data-en':key,'data-zh':result});span.text=result;span.tail=trailing
        if node.is_tail:
            parent.tail=leading;container=parent.getparent()
            if container is not None:container.insert(container.index(parent)+1,span)
        else:
            parent.text=leading;parent.insert(0,span)

    def prepare_filters(self,tree,route):
        filter_lookup={'全部':'all','All':'all','核心':'Carry','纯辅助':'Hard Support','半辅助':'Soft Support','打野':'Jungle','中单':'Mid','劣势路':'Offlane','单人劣势路':'Solo Offlane'}
        for b in tree.xpath('//button[contains(concat(" ",normalize-space(@class)," ")," filter-btn ")]'):
            text=normalized(b.text_content());key=filter_lookup.get(text,text)
            b.set('data-filter',slug(key));b.set('aria-pressed','true' if key=='all' else 'false')
        cards=[]
        for a in tree.xpath('//*[@id="heroes-grid"]/a'):
            target=route_of(a.get('href',''));name=target.split('/')[-1]
            roles=self.hero_roles.get(name,[])
            a.set('data-categories','|'.join(slug(x) for x in roles));cards.append(a)
        for a in tree.xpath('//*[@id="items-grid"]/a'):
            cats=self.gamedata.get('itemCategories',{}).get(a.get('data-item-id'),[])
            if isinstance(cats,str):cats=cats.split()
            a.set('data-categories','|'.join(slug(x) for x in cats));cards.append(a)
        for group in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," mechanics-category ")]'):
            heading=group.xpath('./h2|./h3|./h4');cat=slug(heading[0].text_content()) if heading else 'all'
            group.set('data-filter-group',cat)
            for a in group.xpath('.//a[contains(@class,"mechanic-card")]'):
                card=a.getparent() if 'col-' in a.getparent().get('class','') else a
                card.set('data-categories',cat);cards.append(card)
        if route=='/learnatorium/mobs':
            containers=tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," wiki-content ")]')
            if containers:
                cat='all'
                for child in containers[0]:
                    if child.tag=='h3':
                        cat=slug(child.text_content());child.set('data-group-heading',cat)
                    elif class_has(child,'row') and cat!='all':
                        child.set('data-filter-group',cat)
                        for card in child:
                            if isinstance(card.tag,str):card.set('data-categories',cat);cards.append(card)
        for card in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," guide-card ")]'):
            card.set('data-categories','all');cards.append(card)
            meta=card.xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," meta-icons ")]/img/@alt')
            if meta:card.set('data-guide-map',slug(meta[0]))
            if len(meta)>1:card.set('data-guide-role',slug(meta[1]))
            card.set('data-approval',re.sub(r'[^\d.]','',card.xpath('string(.//*[contains(@class,"approval-percent")])')) or '0')
            card.set('data-favorites',re.sub(r'\D','',card.xpath('string(.//*[contains(@class,"favorite-count")])')) or '0')
            date=re.findall(r'\d+',card.xpath('string(.//*[contains(@class,"updated-date")])'))
            card.set('data-updated','-'.join(x.zfill(2) for x in date[:3]))
        for a in cards:
            a.set('data-filter-card','');a.set('data-search',normalized(a.text_content()))
        if cards:
            target=cards[0].getparent();count=html.Element('div',{'class':'zh-count','data-filter-count':''});count.text=f'共 {len(cards)} 个条目';target.addprevious(count)
            empty=html.Element('div',{'class':'zh-empty','data-filter-empty':'','hidden':''});empty.text='当前筛选没有匹配条目。';target.addnext(empty)

    def translate_tree(self,tree,route):
        # Game color markup can split one guide title into several spans. The
        # reviewed full title takes precedence, preserving a single original.
        for title in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," guide-info ")]/h3|//*[contains(concat(" ",normalize-space(@class)," ")," zh-guide-heading ")]/h1'):
            original=normalized(title.text_content())
            if original in self.overrides:
                for child in list(title):title.remove(child)
                title.text=original
        for node in list(tree.xpath('//body//text()')):self.wrap_text(node,route)
        for node in tree.xpath('//body//*'):
            for key in ATTRS:
                if node.get(key):node.set(key,self.context_tr(node.get(key),route,node,key))
        for card in tree.xpath('//*[@data-filter-card]'):
            card.set('data-search',card.get('data-search','')+' '+normalized(card.text_content()))

    def rewrite(self,tree,page,route):
        for a in tree.xpath('//a[@href]'):
            original=a.get('href');absolute=urljoin(ORIGIN+route,original)
            target=route_of(absolute)
            if original.startswith('#'):continue
            if a.get('data-official') is not None:
                a.set('href',absolute);a.set('target','_blank');a.set('rel','noopener noreferrer')
            elif target in self.routes:
                a.set('href',href(target,page)+(('#'+urlsplit(original).fragment) if urlsplit(original).fragment else ''))
            elif target is not None:
                a.set('href',absolute);a.set('target','_blank');a.set('rel','noopener noreferrer');self.official_links.add(absolute)
                if re.fullmatch(r'/guides/[0-9a-f-]{36}',target):
                    badge=html.Element('small',{'class':'zh-official-badge'});badge.text='官网';a.append(badge)
                    a.set('title','玩家投稿正文在官方网站查看')
            elif absolute.startswith(('http://','https://')):
                a.set('target','_blank');a.set('rel','noopener noreferrer')
            if original.lower().startswith(('javascript:','data:')):a.attrib.pop('href',None)
        for node in tree.xpath('//*[@src]'):
            node.set('src',self.asset(node.get('src'),page))
            node.attrib.pop('srcset',None)
            if node.tag=='img':node.set('loading','lazy');node.set('decoding','async')
        for node in tree.xpath('//*[@poster]'):node.set('poster',self.asset(node.get('poster'),page))
        for node in tree.xpath('//*[@style]'):
            node.set('style',re.sub(r'url\([\"\x27]?([^\)\"\x27]+)[\"\x27]?\)',lambda m:f'url("{self.asset(m.group(1),page)}")',node.get('style')))
        for node in list(tree.xpath('//link|//meta')):
            if node.getparent() is not None:node.drop_tree()
        for icon in list(tree.xpath('//i')):
            classes=(icon.get('class') or '').split();key=next((k for k in ICONS if k in classes),None)
            if key:
                svg=etree.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" aria-hidden="true" class="zh-icon {esc(icon.get("class", ""))}">{ICONS[key]}</svg>')
                svg.tail=icon.tail;icon.getparent().replace(icon,svg)
            elif any(x.startswith(('fa-','bi-')) for x in classes):
                icon.text='';icon.set('aria-hidden','true')
        for button in list(tree.xpath('//button')):
            if button.get('data-filter') is not None or button.get('data-guide-filter') is not None or class_has(button,'guide-hero-toggle') or class_has(button,'zh-stat-info'):continue
            text=normalized(button.text_content())
            original=' '.join(button.xpath('.//*[@data-en]/@data-en')) or text
            if original.startswith('Back to') or text.startswith('返回'):
                target='/'.join(route.split('/')[:-1]) or '/'
                # Preserve the original back arrow and bilingual label.
                button.tag='a'
                button.attrib.pop('type',None)
                button.set('href',href(target if target in self.routes else '/',page))
            elif text=='浏览市场' or original in ('Browse Market','Browse Marketplace'):
                a=html.Element('a',href=href('/marketplace',page));a.set('class',button.get('class',''));a.text='浏览官方市场';button.getparent().replace(button,a)
            elif button.get('data-bs-target') and button.get('data-bs-toggle')=='collapse':
                button.set('data-zh-collapse',button.get('data-bs-target').lstrip('#'))
            else:
                # Live votes, login, shopping and submissions are official-service links.
                target=ORIGIN+'/zh-hans'+route
                parent_card=button.xpath('ancestor::*[contains(concat(" ",normalize-space(@class)," ")," guide-card ")]')
                if parent_card:
                    link=parent_card[0].xpath('.//*[contains(@class,"guide-actions")]/a/@href')
                    if link:
                        local_route=route_of(urljoin(ORIGIN,link[0]))
                        # Rewritten local links may already be relative; metadata
                        # data-guide-id remains independent of site base paths.
                        original_id=re.search(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',link[0])
                        if original_id:target=ORIGIN+'/zh-hans/guides/'+original_id.group()
                if text in ('创建新攻略','创建攻略','Create a Guide','Create New Guide'):target=ORIGIN+'/zh-hans/guides/create'
                if class_has(button,'approval-btn'):text='赞' if '点赞' in button.get('aria-label','') or 'up' in original.lower() else '踩'
                if class_has(button,'favorite-btn'):text='收藏 '+text
                a=html.Element('a',href=target);a.set('target','_blank');a.set('rel','noopener noreferrer');a.set('class',button.get('class',''))
                a.text=text or '前往官网';a.set('title','此操作在官方网站完成');button.getparent().replace(button,a)
        for node in tree.xpath('//select'):
            # Snapshot contents have no remote pagination/sort. Avoid dead controls.
            if class_has(node,'guide-sort-select'):node.set('title','排序当前列表')
            else:node.set('disabled','disabled');node.set('title','这是公开页面快照，实时排序请使用官方原页。')

    def aliases(self,tree):
        for node in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," wiki-item-name ")]|//h1[contains(@class,"learnatorium-entity-title")]'):
            original=normalized(node.text_content())
            spans=node.xpath('./span[@data-en]')
            if spans:original=spans[0].get('data-en')
            if original in self.names and self.tr(original)!=original:
                alias=html.Element('small',{'class':'zh-alias'});alias.text=original
                if node.tag=='h1':node.addnext(alias)
                else:node.append(alias)

    def title_tr(self,title,route):
        source=normalized(title)
        if source in self.custom:return self.tr(source)
        if source=='War' and route=='/guides/8823dda6-7d5c-493d-b149-f4a1d26705d5':return self.tr('War Beast')
        if source=='Damage' and route=='/learnatorium/mechanics/damage':return '攻击力'
        return self.tr(source)

    def render_record(self,route,record):
        page=path_for(route);tree=source_tree(ROOT/record['file'])
        body=tree.xpath('//body')[0]
        root=tree.xpath('//*[@id="root"]')
        if not root or not normalized(root[0].text_content()):
            return None
        original_title=tree.xpath('string(//title)') or route
        entity=tree.xpath('//*[contains(@class,"learnatorium-entity-title")][1]')
        heading=entity or tree.xpath('//h1[1]')
        title=normalized(heading[0].text_content()) if heading else original_title.split('|')[0].strip()
        directory_titles={'/learnatorium/heroes':'英雄百科','/learnatorium/items':'物品图鉴','/learnatorium/maps':'地图与模式','/learnatorium/mechanics':'游戏机制','/learnatorium/bosses':'首领资料','/learnatorium/mobs':'小兵与野怪','/guides':'玩家攻略目录','/patch-notes':'更新日志'}
        title=directory_titles.get(route,title)
        english=title
        summary=normalized(tree.xpath('string(//meta[@name="description"]/@content)'))
        self.prepare_interactions(tree,route)
        if record.get('archive_only'):
            notice=html.Element('p',{'class':'zh-service-note'})
            notice.text='历史攻略：官网已无法读取这篇攻略，以下保留此前公开的快照，内容可能不适用于当前版本。'
            root[0].insert(0,notice)
        self.prepare_filters(tree,route)
        self.translate_tree(tree,route);self.restore_videos(tree,route);self.aliases(tree);self.rewrite(tree,page,route)
        if route in self.guides_by_hero:
            current=set(tree.xpath('//a/@href'))
            older=[g for g in self.guides_by_hero[route] if href(g['route'],page) not in current]
            if older:
                history=etree.SubElement(root[0],'details',{'class':'zh-panel zh-guide-history'})
                etree.SubElement(history,'summary').text=f'历史攻略（{len(older)} 篇，未列入当前榜单）'
                links=etree.SubElement(history,'ul')
                for guide in older:
                    li=etree.SubElement(links,'li')
                    etree.SubElement(li,'a',href=href(guide['route'],page)).text=self.title_tr(guide['title'],guide['route'])
        inner=''.join(html.tostring(x,encoding='unicode',method='html') for x in body)
        kind='资料'
        for key,label in [('heroes','英雄'),('items','物品'),('mechanics','机制'),('maps','地图'),('bosses','首领'),('mobs','野怪')]:
            if route.startswith('/learnatorium/'+key):kind=label;break
        if route.startswith('/patch-notes'):kind='更新日志'
        if route.startswith('/guides'):kind='攻略'
        self.index.append({'route':route,'title':self.title_tr(title,route),'en':english if english!=self.title_tr(title,route) else '', 'summary':self.tr(summary)[:170],'type':kind})
        self.report.append({'route':route,'source_url':record.get('source_url'),'title':self.title_tr(title,route),'kind':kind,'status':'translated'})
        return self.shell(inner,self.title_tr(title,route),page,route,record.get('source_url'),self.tr(summary))

    def restore_videos(self,tree,route):
        # The official SSR snapshot contains thumbnail buttons, not iframes.
        # Recover observed video IDs before thumbnail URLs are localized.
        for trigger in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," youtube-facade ")]'):
            thumbnail=trigger.xpath('string(.//img/@src)')
            parts=urlsplit(thumbnail)
            match=re.fullmatch(r'/(?:vi_webp|vi)/([A-Za-z0-9_-]{11})/[^/]+',parts.path)
            if parts.hostname!='i.ytimg.com' or not match:
                raise ValueError(f'Unrecognized source video thumbnail in {route}: {thumbnail}')
            video_id=match.group(1)
            title=re.sub(r'^(?:播放视频[：:]|Play video[：:]?)\s*','',trigger.get('aria-label','原站视频'))
            watch_url='https://www.youtube.com/watch?v='+video_id
            trigger.tag='a';trigger.attrib.pop('type',None)
            trigger.set('href',watch_url);trigger.set('data-youtube-id',video_id)
            trigger.set('data-video-title',title);trigger.set('aria-label','播放视频：'+title)
            trigger.set('target','_blank');trigger.set('rel','noopener')
            frame=trigger.getparent()
            frame.set('class',(frame.get('class') or '')+' zh-video-frame')
            info=html.Element('div',{'class':'zh-video-info'})
            note=etree.SubElement(info,'p',{'data-video-note':''})
            note.text='点击封面播放原站视频，需要联网。'
            link=etree.SubElement(info,'a',href=watch_url,target='_blank',rel='noopener')
            link.text='在 YouTube 观看'
            frame.addnext(info)
            self.videos.append({'route':route,'video_id':video_id,'title':title,'watch_url':watch_url,'source_thumbnail':thumbnail})

    def prepare_interactions(self,tree,route):
        # Restore content navigation represented by React-only controls in the source.
        if route.startswith('/learnatorium/'):
            # The source only renders the description on hover. Match the
            # original label before translation, independent of row order.
            for icon in tree.xpath('//i[contains(@class,"fa-circle-info")]'):
                wrapper=icon.getparent()
                label=wrapper.getprevious()
                if label is None or not class_has(label,'stat-label'):continue
                key=normalized(label.text_content())
                help_text=self.stat_help[key]
                tip_id='stat-help-'+slug(key)
                wrapper.attrib.pop('style',None)
                wrapper.set('class','zh-stat-help')
                button=etree.SubElement(wrapper,'button',{'type':'button','class':'zh-stat-info','aria-label':self.tr(key)+'详情','aria-describedby':tip_id})
                button.append(icon)
                tip=etree.SubElement(wrapper,'div',{'id':tip_id,'class':'zh-stat-tip','role':'tooltip','hidden':'','data-zh':help_text['zh'],'data-en':help_text['en']})
                tip.text=help_text['zh']
        for a in tree.xpath('//a[contains(concat(" ",normalize-space(@class)," ")," category-card ")]'):
            parent=a.getparent();parent.set('class',(parent.get('class') or '')+' zh-category-col')
            grand=parent.getparent();grand.set('class',(grand.get('class') or '')+' zh-categories-row')
        for author in tree.xpath('//*[contains(@class,"guide-info")]//*[contains(@class,"fw-semibold")]'):
            author.set('data-preserve','author')
        if route.startswith('/guides'):
            # Older directory snapshots predate some heroes. Fill their
            # missing links without moving the selected hero out of first place.
            for nav in tree.xpath('//*[@id="guide-hero-links"]'):
                present={route_of(url) for url in nav.xpath('./a/@href')}
                for key,hero in sorted(self.heroes.items()):
                    target='/guides/heroes/'+key
                    if target in present or target not in self.routes:continue
                    name=hero['translatedName']
                    link=html.Element('a',{'class':'icon-filter-item','href':target,'title':name})
                    etree.SubElement(link,'img',src=hero['icon'][0],alt=name,width='38',height='38')
                    pos=next((i for i,a in enumerate(nav) if not a.get('aria-current') and a.get('title','')>name),len(nav))
                    nav.insert(pos,link)
            for category in tree.xpath('//section[contains(concat(" ",normalize-space(@class)," ")," zh-guide-category ")]'):
                heading=category.find('h3');description=normalized(' '.join(category.xpath('./p//text()')))
                if heading is not None and normalized(heading.text_content())=='Starting Items' and re.search(r'^Items to (?:buy during (?:the )?|get right away during the )laning phase',description,re.I):
                    heading.text='';span=html.Element('span',{'class':'zh-text','data-en':'Starting Items','data-zh':'对线装备'});span.text='对线装备';heading.append(span)
            for row in tree.xpath('//table[contains(concat(" ",normalize-space(@class)," ")," zh-skill-table ")]//tbody/tr[last()]'):
                label=row.xpath('./th/span')
                if label and normalized(label[0].text_content())=='Attributes':
                    for key in row.xpath('./th/kbd'):key.drop_tree()
                    label[0].text='属性强化';label[0].set('class','zh-text');label[0].set('data-en','Attributes');label[0].set('data-zh','属性强化')
            for control in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," icon-filter-item ")]'):
                if control.tag=='a':continue
                value=control.get('title','')
                control.tag='button';control.set('type','button');control.set('aria-pressed','false')
                control.set('data-guide-filter','map' if value in ('Forests of Caldavar','Midwars') else 'role')
                control.set('data-filter-value',slug(value));control.set('aria-label',value)
            labels=tree.xpath('//label[contains(concat(" ",normalize-space(@class)," ")," checkbox-container ") and .//input[@disabled]]')
            for i,label in enumerate(labels):
                if i==0:
                    a=html.Element('a',href=ORIGIN+'/zh-hans/guides',**{'data-official':'true','class':'zh-guide-account-link'});a.text='在官网管理我的攻略与收藏';label.getparent().replace(label,a)
                else:label.drop_tree()
        for byline in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," hero-guide-link ")]/span[contains(@class,"text-secondary")]'):
            text=normalized(byline.text_content());parts=text.split(' · ',1)
            if len(parts)==2 and parts[0].startswith('作者：'):
                byline.clear();byline.set('class','text-secondary');byline.text='作者：'
                author=html.Element('span',{'data-preserve':'author'});author.text=parts[0].removeprefix('作者：');author.tail=' · '+parts[1];byline.append(author)
        if route.startswith('/guides') and not re.fullmatch(r'/guides/[0-9a-f-]{36}',route):
            heading=tree.xpath('//h1')
            if heading:
                note=html.Element('div',{'class':'zh-service-note'});note.text='公开攻略中文快照 · 可搜索和排序当前列表。投票、收藏、投稿及最新动态请前往官方原页。'
                heading[0].addnext(note)
        for a in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," zh-guide-source ")]//a'):
            a.set('data-official','true')
        # The official app adds these sources only after the preview scrolls into view.
        previews=self.patch_previews.get(route,{})
        for button in tree.find_class('preview-video'):
            label=button.get('aria-label','')
            clip=previews.get(label)
            if clip:
                video=html.Element('video',{'class':'zh-patch-preview','aria-label':label,
                    'controls':'','muted':'','loop':'','playsinline':'','preload':'none',
                    'poster':clip+'-poster.webp','src':clip+'.webm'})
                video.set('style',button.get('style',''))
                button.getparent().replace(button,video)
        for vid in list(tree.xpath('//video')):
            poster=vid.get('poster');source=vid.get('src') or vid.xpath('string(./source/@src)')
            if route=='/' and 'autoplay' in vid.attrib:
                if not source:
                    # An autoplay attribute overrides preload=none before JS can pause it.
                    vid.attrib.pop('autoplay',None)
                    if poster:
                        vid.set('src',poster.replace('-poster.webp','.mp4'))
                        vid.set('data-preview','boss')
                    else:
                        vid.set('src','/hon-content/media/video/'+self.home_videos['roles']['carry']+'.mp4')
                        vid.set('data-preview','role')
                vid.set('muted','')
                vid.set('playsinline','')
                vid.set('loop','')
                vid.set('preload','auto' if source else 'none')
                continue
            if source:
                vid.attrib.pop('autoplay',None);vid.set('controls','controls');vid.set('preload','none')
            elif poster:
                img=html.Element('img',src=poster,alt='官方游戏演示画面');img.set('class',vid.get('class',''))
                vid.getparent().replace(vid,img)
            else:
                panel=html.Element('div',{'class':'zh-role-preview'});panel.text='选择你的战斗位置'
                vid.getparent().replace(vid,panel)
        if route=='/':
            role_videos=self.home_videos['roles']
            for tab in tree.xpath('//*[@role="tab" and contains(@class,"js-role")]'):
                src=tab.xpath('string(.//img/@src)');key=Path(urlsplit(src).path).stem.replace('_','-')
                tab.set('data-home-role',key)
                if key in role_videos:
                    tab.set('data-video',self.asset('/hon-content/media/video/'+role_videos[key]+'.mp4',path_for(route)))
            belts=tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," hero-belt ")]')
            if belts:
                belt=belts[0];belt.clear();belt.set('class','zh-role-grid');belt.set('aria-live','polite')
                for key,hero in sorted(self.heroes.items()):
                    roles=self.hero_roles.get(key,[])
                    a=html.Element('a',href='/learnatorium/heroes/'+key,**{'class':'zh-role-hero','data-home-hero':'','data-home-roles':'|'.join(slug(x) for x in roles)})
                    img=html.Element('img',src=hero['icon'][0],alt=hero['translatedName'],width='64',height='64');a.append(img)
                    span=html.Element('span');span.text=hero['translatedName'];a.append(span);belt.append(a)
                for empty_belt in belts[1:]:
                    label=empty_belt.get('aria-label','官方商品').replace('可出售的','')
                    empty_belt.clear();empty_belt.set('class','zh-market-entry')
                    a=html.Element('a',href='/marketplace',**{'class':'zh-button secondary'});a.text='查看官方'+label
                    p=html.Element('p');p.text='当前商品、价格与库存请以官方市场为准。';empty_belt.extend([a,p])
            for tab in tree.xpath('//*[@role="tab" and (contains(@class,"js-boss") or contains(@class,"js-map"))]'):
                text=normalized(' '.join(n.text_content() for n in tab.xpath('.//h3|.//h4')))
                if class_has(tab,'js-boss'):
                    boss='phoenix' if 'Phoenix' in text or '凤凰' in text else 'kongor'
                    target='/learnatorium/bosses/'+boss
                    base='/hon-content/media/video/'+self.home_videos['bosses'][boss]
                    tab.set('data-video',self.asset(base+'.mp4',path_for(route)))
                    tab.set('data-poster',self.asset(base+'-poster.webp',path_for(route)))
                else:target='/learnatorium/maps/'+('midwars' if 'Mid' in text or '大乱斗' in text else 'foc')
                tab.tag='a';tab.set('href',target);tab.attrib.pop('role',None);tab.attrib.pop('aria-selected',None);tab.set('style','display:block;text-decoration:none;color:inherit')

    def bridge(self,route,title,description):
        page=path_for(route);url=ORIGIN+'/zh-hans'+(route if route!='/login' else '/')
        body=f'<section class="zh-panel"><h1>{esc(title)}</h1><p>{esc(description)}</p><div class="zh-callout">这是 HoN 非官方中文资料站。账号相关操作在官方站点完成，本页不收集账号、密码或支付信息。</div><a class="zh-button" href="{url}" target="_blank" rel="noopener noreferrer">前往官方{esc(title)}</a><a class="zh-button secondary" href="{href("/learnatorium/heroes",page)}">浏览中文资料</a></section>'
        self.report.append({'route':route,'title':title,'status':'official-service','source_url':url})
        return self.shell(body,title,page,route,url)

    def write(self,route,content):
        p=path_for(route);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8')

    def build(self):
        DIST.mkdir(exist_ok=True);(DIST/'assets').mkdir(exist_ok=True)
        for p in (ROOT/'source/assets').glob('*'):
            if p.is_file():shutil.copy2(p,DIST/'assets'/p.name)
        if self.trailer:shutil.copy2(self.trailer,DIST/'assets'/self.trailer.name)
        for name in ('site.css','site.js','fa-solid-900.woff2','fontawesome-LICENSE.txt'):
            shutil.copy2(ROOT/'content'/name,DIST/'assets'/name)
        blank=[]
        for route,record in sorted(self.records.items()):
            if route in self.bridges:continue
            content=self.render_record(route,record)
            if content:self.write(route,content)
            else:blank.append(route)
        for route,(title,description) in self.bridges.items():self.write(route,self.bridge(route,title,description))
        # Metadata-only user guide pages are explicitly official links, never empty local pages.
        for route in blank:self.routes.discard(route)
        self.write('/learnatorium',self.shell(f'<section class="zh-panel"><h1>学习中心</h1><div class="zh-grid">'+''.join(f'<a class="zh-tile" href="{href("/learnatorium/"+r,path_for("/learnatorium"))}"><strong>{label}</strong><small>{desc}</small></a>' for r,label,desc in [('heroes','英雄','技能、属性与出装'),('items','物品','效果、价格与合成'),('maps','地图','地图规则与游戏模式'),('mechanics','机制','属性、状态与战斗规则'),('bosses','首领','地图首领与奖励'),('mobs','小兵与野怪','兵线、中立单位与营地')])+'</div></section>','学习中心',path_for('/learnatorium'),'/learnatorium'))
        self.write('/search',self.shell('<section class="zh-panel"><h1>搜索中文资料</h1><p>输入中文译名、英文名称或关键词。按 / 可快速聚焦搜索框。</p><div class="zh-search-box"><input class="zh-search-field" type="search" placeholder="例如：诅咒者、Accursed、传送、护甲"></div></section>','全站搜索',path_for('/search'),'/search'))
        self.build_about(blank)
        self.build_sitemap()
        (DIST/'assets/search-index.js').write_text('window.HON_SEARCH_INDEX='+json.dumps(self.index,ensure_ascii=False,separators=(',',':'))+';\n',encoding='utf-8')
        (DIST/'.nojekyll').write_text('')
        self.write_404()
        save_json(ROOT/'reports/build-report.json',{'snapshot_date':DATE,'pages':self.report,'counts':dict(collections.Counter(x['status'] for x in self.report)),'translation_methods':dict(collections.Counter(self.used.values())),'metadata_only_official_guides':blank,'missing_translation_count':len(self.missing),'missing_translations':dict(self.missing),'external_assets':sorted(self.asset_missing),'external_official_links':sorted(self.official_links)})
        save_json(ROOT/'reports/translation-key-usage.json',[{'en':k,'zh':self.cache[k],'method':v} for k,v in self.used.items()])
        save_json(ROOT/'reports/translation-accuracy-context-applied.json',self.context_corrections)
        save_json(ROOT/'reports/video-manifest.json',{'video_count':len(self.videos),'page_count':len({x['route'] for x in self.videos}),'videos':self.videos})
        print(json.dumps({'written':len(list(DIST.rglob('*.html'))),'indexed':len(self.index),'untranslated_strings':len(self.missing),'external_assets':len(self.asset_missing),'metadata_only':len(blank)},ensure_ascii=False))

    def build_about(self,blank):
        patches=sum(route.startswith('/patch-notes/') for route in self.records)
        page=path_for('/about-translation')
        items=sum(bool(re.fullmatch(r'/learnatorium/items/[^/]+',x['route'])) for x in self.report)
        guides=sum(bool(re.fullmatch(r'/guides/[0-9a-f-]{36}',x['route'])) for x in self.report)
        fixes=load_json(ROOT/'reports/source-corrections.json',[])
        issues=load_json(ROOT/'reports/source-discrepancies.json',[])+load_json(ROOT/'reports/item-source-discrepancies.json',[])+load_json(ROOT/'reports/guide-source-discrepancies.json',[])+load_json(ROOT/'reports/translation-accuracy-source-issues.json',[])
        issue_html=''.join(f'<li><strong>{esc(x.get("topic","资料差异"))}</strong>：{esc(x.get("action") or x.get("status") or x.get("reason") or "详见工程报告。")}</li>' for x in issues)
        fix_html=''.join(f'<li>{esc(x["reason"])} <a href="{esc(x["source_url"])}" target="_blank" rel="noopener noreferrer">核对原页</a></li>' for x in fixes)
        body=f'''<section class="zh-panel"><h1>中文站与翻译说明</h1>
<p>本站是 Heroes of Newerth（超神英雄）重生官网公开资料的非官方中文快照。基础资料采集于 {DATE}。2026-12-19 补充了英雄属性说明、阿特西娅的资料和攻略，同步至 0.13.7，更新了物品和玩家攻略，并保留历史攻略。保留原站主要布局、图片、数值与来源链接，供中文玩家阅读和对照。</p>
<h2>翻译范围与译名</h2><p>学习中心的 {len(self.hero_roles)} 位英雄、{items} 件展示物品，以及地图、机制、首领、野怪、官网介绍、行为准则、公平游戏与反作弊和 {patches} 篇更新公告均纳入静态站。另保存了公开目录中可读取的 {guides:,} 篇玩家攻略正文，包括作者说明、技能加点和出装路线。</p>
<p>英雄、物品和技能采用统一中文译名，保留英文别名用于检索；这些译名不宣称等同于历史国服官方译名。玩家昵称、品牌名、按键、代码和网址按用途保留原样。</p>
<p>本版已按全站译文清单逐项对照核验，范围包括英雄、技能、物品、机制、地图与单位资料、更新公告、攻略正文与标题，以及界面和文本属性。经上下文确认的译错已修订，原文自身的冲突、旧版信息和含义不明的简称单列记录。这是 AI 辅助对照审校，不是官方中文术语认证，也不等同于逐项游戏客户端实测。右上角“中英对照”可切换原文，也可打开官方原页核实。</p>
<h2>数值与资料版本</h2><p>资料对应采集时的公开站点。原文缺失、占位符和矛盾之处保留核对记录，不能据此推定其他版本的实际数值。玩家攻略可能描述旧版本，作者署名、攻略版本、日期和已提供的加点顺序保持原始信息。</p>
<p>2026-12-19 已逐项复核官网物品目录及详情页的图标、售价、属性、合成材料和升级路径。内容未变的页面保留首次采集日期。</p>
<details class="zh-source-issues"><summary>查看原站资料差异与校订记录</summary><h3>目录摘要校订</h3><p>以下摘要依据同站详情修正，原始英文仍可切换查看。</p><ul>{fix_html}</ul><h3>尚未裁定的来源差异</h3><ul>{issue_html}</ul></details>
<h2>玩家攻略与实时服务</h2><p>本地攻略来源于采集时公开列表可见的条目。公开目录是一个时间点的快照，不代表持续变化的完整投稿数据库，也不含隐藏、删除或需要登录才能访问的内容。投票、收藏、编辑和投稿请使用官方原页。</p>
<p>登录、注册、购买、兑换、举报与客服由官方系统处理。站内相关入口会明确跳转至官网。</p>
<h2>素材来源</h2><p>游戏文字和美术素材来自 heroesofnewerth.com 及其公开资源服务。Heroes of Newerth、HoN 与相关标识归原权利人所有，原站运营为 Kongor Studios。图片和影片内嵌文字、影片语音未重新制作。</p>
<p>金币图标使用 Font Awesome Free 7.1.0 字体，版权归 Fonticons, Inc. 所有，遵循 <a href="{relative(DIST/'assets/fontawesome-LICENSE.txt',page)}">SIL Open Font License 1.1</a>。</p>
<h2>浏览与部署</h2><p>页面、搜索和筛选在静态文件中运行，支持 GitHub Pages 仓库子路径。主要图片、字体、样式和首页的 9 段背景与演示视频已随站点保存。补丁演示、YouTube 视频和实时服务需要联网。部署只需发布工程中的 dist 目录。</p>
<a class="zh-button" href="{href('/learnatorium/heroes',page)}">开始浏览英雄</a></section>'''
        self.write('/about-translation',self.shell(body,'中文站与翻译说明',page,'/about-translation'))

    def build_sitemap(self):
        page=path_for('/site-map');groups=collections.defaultdict(list)
        for item in self.index:groups[item['type']].append(item)
        body='<section class="zh-panel"><h1>全站目录</h1><p>按资料分类浏览已生成的中文页面。</p>'
        for group,items in groups.items():
            body+=f'<h2>{esc(group)} <small>（{len(items)}）</small></h2><div class="zh-grid">'
            for item in items:body+=f'<a class="zh-tile" href="{href(item["route"],page)}"><strong>{esc(item["title"])}</strong><small>{esc(item.get("en", ""))}</small></a>'
            body+='</div>'
        body+='</section>';self.write('/site-map',self.shell(body,'全站目录',page,'/site-map'))

    def write_404(self):
        text='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>页面未找到 · HoN 中文站</title><style>body{background:#111;color:#ddd;font:18px/1.8 system-ui;padding:8vw}a{color:#ffc147}</style><h1>没有找到这个页面</h1><p>请从仓库站点首页重新进入，或使用浏览器返回上一页。</p><p><a href="javascript:history.back()">返回上一页</a></p></html>'''
        (DIST/'404.html').write_text(text,encoding='utf-8')

if __name__=='__main__':Builder().build()
