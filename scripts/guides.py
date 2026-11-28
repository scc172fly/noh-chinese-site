#!/usr/bin/env python3
"""Snapshot already-indexed public guides using the official website's API.

No authentication, cookies, user profiles, comments or guessed identifiers are
used. The input IDs come exclusively from crawl-manifest.discovered_public_guides.
Requires lxml and httpx (httpx[socks] in environments with a SOCKS proxy).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "https://guides.juvio.com/v1/guides/get"
WEB = "https://heroesofnewerth.com"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
STOP = threading.Event()
RATE_LOCK = threading.Lock()
NEXT_START = 0.0
CLIENT = None
INTERVAL = 0.55
DATA = {}
HEROES_ID = {}
HEROES_NAME = {}
ITEMS_ID = {}
ITEMS_NAME = {}
ABILITIES_NAME = {}
KNOWN_ROUTES = set()


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def esc(value):
    return html.escape(str(value or ""), quote=True)


def strip_colors(value):
    """Plain-text counterpart of first-party Sm/Cm HoN color parsing.

    Recognized presentation markers are consumed exactly as in the official
    viewer. Unrecognized carets remain author text; this is not an HTML parser.
    """
    value = str(value or "")
    output = []
    i = 0
    length = len(value)
    palette = set("cmykrgbvpontw")
    special_palette = set("btpyoivlgn")
    while i < length:
        if value[i] == "^":
            glow = False
            if value[i + 1:i + 3] == ":^":
                i += 2
            elif value[i + 1:i + 2] == ":":
                i += 2
                continue
            if value[i + 1:i + 3] == ";^":
                i += 2
            elif value[i + 1:i + 2] == ";":
                i += 2
                continue
            if value[i + 1:i + 3] == "$^":
                i += 2
            if value[i + 1:i + 2] == "$":
                glow = True
                i += 1
            marker = value[i + 1:i + 2]
            special = marker == "!" and value[i + 2:i + 3] in special_palette
            named = marker.lower() in palette or marker in ("*", "#")
            if special or named:
                if value[i + 2:i + 4] == "^:":
                    i += 2
                if value[i + 2:i + 4] == "^;":
                    i += 2
                i += 3 if special else 2
                continue
            digits = value[i + 1:i + 4]
            if len(digits) == 3 and all("0" <= c <= "9" for c in digits):
                if value[i + 4:i + 6] == "^:":
                    i += 2
                if value[i + 4:i + 6] == "^;":
                    i += 2
                if glow and value[i + 4:i + 5] and "0" <= value[i + 4] <= "9":
                    i += 1
                i += 4
                continue
            digits = value[i + 2:i + 6]
            if marker in ("a", "A") and len(digits) == 4 and all("0" <= c <= "9" for c in digits):
                if value[i + 6:i + 8] == "^:":
                    i += 2
                if value[i + 6:i + 8] == "^;":
                    i += 2
                i += 6
                continue
        if i > 0 and value[i - 1] == "^" and value[i] == "$":
            i += 1
            continue
        output.append(value[i])
        i += 1
    return "".join(output)


def plain_title(value):
    return " ".join(strip_colors(value).replace("\\n", " ").split())


def slug(value):
    # The game's display strings contain escaped line breaks and color codes;
    # the public encyclopedia slugs strip those presentation markers.
    value = plain_title(value)
    return re.sub(r"[^a-z0-9]+", "-", value.lower().replace("'", "")).strip("-")


def icon(entity):
    value = entity.get("icon") or entity.get("portrait") or ""
    value = value[0] if isinstance(value, list) and value else value
    if not isinstance(value, str) or not value:
        return ""
    if value.startswith(("http://", "https://")):
        return value
    return "https://gamedata.juvio.com" + ("/" if not value.startswith("/") else "") + value


def display_name(entity, fallback=""):
    value = entity.get("translatedName") or DATA.get("strings", {}).get(entity.get("name", "") + "_name")
    return str(value or fallback or entity.get("name", ""))


def prose(value):
    """Escaped public author text, with no interpreted HTML or executable links."""
    value = strip_colors(value).replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    return "".join("<p>" + esc(line.strip()) + "</p>" for line in value.split("\n") if line.strip())


def guide_texts(guide):
    values = [guide.get("guideName", ""), guide.get("description", ""), guide.get("intro", "")]
    for category in guide.get("itemCategories") or []:
        values += [category.get("name", ""), category.get("description", "")]
    return [str(v) for v in values if v]


def language_stats(guide):
    text = "\n".join(guide_texts(guide))
    ranges = {"latin": r"[A-Za-z]", "han": r"[\u3400-\u9fff]", "cyrillic": r"[\u0400-\u052f]",
              "thai": r"[\u0e00-\u0e7f]", "hangul": r"[\uac00-\ud7af]", "kana": r"[\u3040-\u30ff]",
              "arabic": r"[\u0600-\u06ff]", "myanmar": r"[\u1000-\u109f]"}
    counts = {name: len(re.findall(pattern, text)) for name, pattern in ranges.items()}
    dominant = max(counts, key=counts.get) if any(counts.values()) else "other"
    return {"characters": len(text), "words": len(text.split()), "dominant_script": dominant, "script_characters": counts}


def render(guide, source_url):
    gid = guide["id"]
    hero = HEROES_ID.get(guide.get("heroId")) or HEROES_NAME.get(guide.get("heroName")) or {}
    hero_name = display_name(hero, guide.get("heroName", ""))
    hero_slug = slug(hero_name)
    title = plain_title(guide.get("guideName") or hero_name + " guide")
    author = str(guide.get("authorName") or "Unknown author")
    role = {"ROLE_CARRY": "核心", "ROLE_MID": "中单", "ROLE_OFFLANE": "劣势路", "ROLE_SOFT_SUPPORT": "半辅助",
            "ROLE_HARD_SUPPORT": "纯辅助", "ROLE_JUNGLE": "打野", "ROLE_SOLO_OFFLANE": "单人劣势路", "ROLE_UNSELECTED": "未指定位置"}.get(guide.get("role"), "未指定位置")
    map_name = {"MAP_CALDAVAR": "卡尔达瓦森林", "MAP_MIDWARS": "中路大乱斗"}.get(guide.get("map"), "未指定地图")
    parts = [f'<div id="root"><div class="page-container container py-4"><article class="zh-guide-detail" data-guide-id="{esc(gid)}">',
             f'<a class="btn btn-main mb-4" href="/zh-hans/guides/heroes/{esc(hero_slug)}">查看 <span>{esc(hero_name)}</span> 的全部攻略</a>',
             '<header class="zh-guide-heading">', f'<h1>{esc(title)}</h1>',
             f'<p class="zh-guide-byline">作者：<span class="zh-guide-author" data-preserve="author">{esc(author)}</span></p>',
             f'<p><a href="/zh-hans/learnatorium/heroes/{esc(hero_slug)}">{esc(hero_name)}</a> · {esc(role)} · {esc(map_name)}</p>',
             f'<p class="text-secondary">攻略版本：<span data-preserve="version">{esc(guide.get("versionNumber"))}</span> · 标注补丁：<span data-preserve="version">{esc(guide.get("patchTag"))}</span> · 更新日期：<span data-preserve="date">{esc(str(guide.get("lastUpdated", ""))[:10])}</span></p>',
             f'<p class="zh-guide-votes" data-preserve="counts">赞成 {int(guide.get("upvotes") or 0)} · 反对 {int(guide.get("downvotes") or 0)} · 收藏 {int(guide.get("favoritesCount") or 0)}</p>', '</header>']
    if icon(hero):
        parts.append(f'<img class="zh-guide-hero-icon" src="{esc(icon(hero))}" alt="{esc(hero_name)}" width="96" height="96">')
    if guide.get("intro"):
        parts.append('<section class="zh-guide-intro"><h2>攻略前言</h2>' + prose(guide["intro"]) + '</section>')
    parts.append('<section class="zh-guide-description"><h2>攻略说明</h2>' + (prose(guide.get("description")) or '<p>作者没有提供额外说明。</p>') + '</section>')
    levels = guide.get("levelGuide") or []
    unknown_slots = []
    if levels:
        number = max(25, len(levels))
        parts.append('<section class="zh-guide-skills"><h2>技能加点</h2><p class="text-secondary">高亮单元格表示该等级应升级的技能；没有高亮表示作者未指定。Q、W、E、R 对应英雄技能，属性为属性强化。</p><div class="table-responsive"><table class="table table-dark table-bordered zh-skill-table"><thead><tr><th scope="col">技能 / 等级</th>')
        parts.extend(f'<th scope="col" data-preserve="level">{i}</th>' for i in range(1, number + 1))
        parts.append('</tr></thead><tbody>')
        for slot in range(5):
            key = ["Q", "W", "E", "R", "属性"][slot]
            inventory = hero.get("inventory" + str(slot)) or []
            internal = inventory[0] if isinstance(inventory, list) and inventory else inventory
            ability = ABILITIES_NAME.get(internal) or {}
            name = "Attributes" if slot == 4 else display_name(ability, str(internal or key))
            image = f'<img src="{esc(icon(ability))}" alt="{esc(name)}" width="28" height="28">' if icon(ability) else ''
            parts.append(f'<tr><th scope="row">{image}<kbd>{esc(key)}</kbd> <span>{esc(name)}</span></th>')
            for i in range(number):
                active = i < len(levels) and levels[i] == slot
                css = ' class="active table-warning"' if active else ''
                text = '●' if active else '—'
                parts.append(f'<td{css} data-preserve="skill-level">{text}</td>')
            parts.append('</tr>')
        parts.append('</tbody></table></div></section>')
        unknown_slots = [value for value in levels if value not in (-1, 0, 1, 2, 3, 4)]
    else:
        parts.append('<section><h2>技能加点</h2><p>作者没有提供加点顺序。</p></section>')
    unresolved = []
    parts.append('<section class="zh-guide-build"><h2>出装路线</h2>')
    for category in guide.get("itemCategories") or []:
        parts.append('<section class="build-card zh-guide-category"><h3>' + esc(plain_title(category.get("name") or "Items")) + '</h3>')
        parts.append(prose(category.get("description")))
        parts.append('<ul class="zh-guide-items">')
        names = category.get("items") or []
        ids = category.get("itemIds") or []
        for i in range(max(len(names), len(ids))):
            internal = names[i] if i < len(names) else ""
            item_id = ids[i] if i < len(ids) else None
            # The official guide viewer resolves category.items by internal
            # name. Some legacy guides retain stale numeric itemIds, so prefer
            # that same stable name and only fall back to a numeric identifier.
            entity = ITEMS_NAME.get(internal) or ITEMS_ID.get(item_id)
            if entity:
                item_name = display_name(entity)
                route = '/learnatorium/items/' + slug(item_name)
                image = f'<img src="{esc(icon(entity))}" alt="{esc(item_name)}" width="48" height="48">' if icon(entity) else ''
                content = image + '<span>' + esc(item_name) + '</span>'
                if route in KNOWN_ROUTES:
                    content = f'<a href="/zh-hans{esc(route)}">{content}</a>'
                parts.append('<li class="zh-guide-item">' + content + '</li>')
            else:
                reference = str(internal or item_id or "Unknown item")
                unresolved.append(reference)
                parts.append('<li class="zh-guide-item zh-guide-legacy-item"><code data-preserve="entity-id">' + esc(reference) + '</code><small>原攻略物品，当前图鉴未收录</small></li>')
        parts.append('</ul></section>')
    parts.append('</section>')
    parts.append(f'<p class="zh-guide-source">本页为公开玩家攻略快照。投票、收藏及编辑请前往 <a href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">官方攻略页面</a>。</p>')
    parts.append('</article></div></div>')
    # Only the public display name is included, for exact author preservation.
    metadata = json.dumps({"authorName": author}, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    document = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>' + esc(title) + '</title><link rel="canonical" href="' + esc(source_url) + '"></head><body>' + ''.join(parts) + '<script type="application/json" id="guide-metadata">' + metadata + '</script></body></html>'
    output = ROOT / 'source/pages' / ('guide-api__' + gid + '.html')
    temp = output.with_suffix('.tmp')
    temp.write_text(document, encoding='utf-8')
    temp.replace(output)
    return str(output.relative_to(ROOT)), title, unresolved, unknown_slots


def retry_time(value):
    if not value:
        return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat(timespec='seconds')
    try:
        return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=max(0, int(value)))).isoformat(timespec='seconds')
    except ValueError:
        try:
            return email.utils.parsedate_to_datetime(value).astimezone(dt.timezone.utc).isoformat(timespec='seconds')
        except (TypeError, ValueError):
            return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat(timespec='seconds')


def fetch_one(entry):
    global NEXT_START
    gid = entry['route'].rsplit('/', 1)[-1]
    record = {**entry, 'id': gid, 'data_source_url': API + '?' + urlencode({'guideId': gid}), 'attempted_at': timestamp()}
    path = ROOT / 'source/guides' / (gid + '.json')
    try:
        if path.exists():
            body = path.read_bytes()
            payload = json.loads(body)
            record.update(cache=True, fetched_at=dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec='seconds'))
        else:
            with RATE_LOCK:
                if STOP.is_set():
                    return {**record, 'state': 'deferred'}
                delay = NEXT_START - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                if STOP.is_set():
                    return {**record, 'state': 'deferred'}
                NEXT_START = time.monotonic() + INTERVAL
            # New client has no cookies; none are imported or supplied. The API
            # client never accepts or reuses Set-Cookie for subsequent requests.
            request = CLIENT.build_request('GET', record['data_source_url'])
            request.headers.pop('cookie', None)
            request.headers.pop('authorization', None)
            response = CLIENT.send(request)
            CLIENT.cookies.clear()
            record['http_status'] = response.status_code
            record['fetched_at'] = timestamp()
            if response.status_code == 429:
                STOP.set()
                value = response.headers.get('retry-after')
                return {**record, 'state': 'rate_limited', 'retry_after': value, 'next_allowed_at': retry_time(value)}
            if response.status_code in (401, 403):
                STOP.set()
                return {**record, 'state': 'auth_required', 'reason': 'Unauthenticated access was rejected. No login or alternate access attempted.'}
            if response.status_code in (400, 404, 410):
                return {**record, 'state': 'excluded', 'reason': 'Public guide is missing or no longer available.'}
            response.raise_for_status()
            body = response.content
            payload = response.json()
        guide = payload.get('guide', {}).get('guide', {})
        if guide.get('id') != gid:
            return {**record, 'state': 'failed', 'reason': 'Returned guide ID does not match the indexed guide.'}
        if guide.get('isHidden') or guide.get('isDeleted'):
            return {**record, 'state': 'excluded', 'reason': 'Guide is hidden or deleted.', 'isHidden': bool(guide.get('isHidden')), 'isDeleted': bool(guide.get('isDeleted'))}
        if not path.exists():
            temp = path.with_suffix('.tmp')
            temp.write_bytes(body)
            temp.replace(path)
        output, title, unresolved, unknown_slots = render(guide, entry['source_url'])
        record.update(state='ok', http_status=200, data_file=str(path.relative_to(ROOT)), file=output,
                      title=title, author=guide.get('authorName', ''), bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                      language=language_stats(guide), unresolved_items=unresolved, unexpected_skill_slots=unknown_slots)
        return record
    except Exception as exc:
        return {**record, 'state': 'failed', 'reason': f'{type(exc).__name__}: {exc}'}


def save_state(manifest):
    records = manifest['guides']
    counts = Counter(r.get('state', 'pending') for r in records.values())
    manifest['updated_at'] = timestamp()
    manifest['counts'] = {'expected': manifest['expected'], **dict(counts), 'unattempted': manifest['expected'] - len(records)}
    good = [r for r in records.values() if r.get('state') == 'ok']
    scripts = Counter(r['language']['dominant_script'] for r in good)
    chars = Counter()
    for record in good:
        chars.update(record['language']['script_characters'])
    manifest['language_summary'] = {'dominant_script_guides': dict(scripts), 'script_characters': dict(chars),
                                    'approx_words': sum(r['language']['words'] for r in good),
                                    'characters': sum(r['language']['characters'] for r in good)}
    manifest['complete'] = counts.get('ok', 0) + counts.get('excluded', 0) == manifest['expected']
    write_json(ROOT / 'reports/guide-manifest.json', manifest)
    # Re-read before updating so unrelated main-manifest work is preserved.
    main_path = ROOT / 'reports/crawl-manifest.json'
    main = json.loads(main_path.read_text())
    pages = {r['route']: r for r in main['pages']}
    for record in good:
        prior = pages.get(record['route'], {})
        source_url = prior.get('web_source_url') or prior.get('source_url') or record['source_url']
        source_html = prior.get('web_source_file') or (prior.get('file') if prior.get('content_kind') != 'api-rendered' else None)
        new = {**prior, 'route': record['route'], 'source_url': source_url, 'web_source_url': source_url,
               'data_source_url': record['data_source_url'], 'data_file': record['data_file'], 'file': record['file'],
               'status': 200, 'title': record['title'], 'content_available': True, 'content_kind': 'api-rendered',
               'fetched_at': record['fetched_at'], 'bytes': (ROOT / record['file']).stat().st_size,
               'sha256': hashlib.sha256((ROOT / record['file']).read_bytes()).hexdigest()}
        if source_html:
            new['web_source_file'] = source_html
        for key in ('error', 'attempted_at', 'retry_after', 'deferred'):
            new.pop(key, None)
        pages[record['route']] = new
    for record in records.values():
        if record.get('state') != 'excluded':
            continue
        prior = pages.get(record['route'], {})
        new = {**prior, 'route': record['route'], 'source_url': record['source_url'],
               'web_source_url': prior.get('web_source_url') or prior.get('source_url') or record['source_url'],
               'data_source_url': record['data_source_url'], 'status': record.get('http_status'),
               'content_available': False, 'content_kind': 'public-guide-unavailable',
               'excluded': True, 'exclusion_reason': record.get('reason'), 'fetched_at': record.get('fetched_at')}
        for key in ('error', 'attempted_at', 'retry_after', 'deferred'):
            new.pop(key, None)
        pages[record['route']] = new
    main['pages'] = list(pages.values())
    main['guide_api_snapshot'] = {'expected': manifest['expected'], 'captured': counts.get('ok', 0), 'excluded': counts.get('excluded', 0), 'complete': manifest['complete'], 'manifest': 'reports/guide-manifest.json'}
    main['individual_guides_captured'] = manifest['complete']
    main['guide_source_boundary'] = 'Public guide bodies are captured through the same unauthenticated GET API used by the official guide viewer, limited to IDs exposed by the snapshot indexes. Live voting, favorites and editing stay on the official service. Indexes expose up to 24 guides per hero; this is a bounded public snapshot, not an export of the entire live guide database.'
    main['counts'] = {'pages': len(pages), 'successful': sum(r.get('status') == 200 and not r.get('error') for r in pages.values()),
                      'failed': sum(bool(r.get('error')) for r in pages.values()), 'content_available': sum(bool(r.get('content_available')) and not r.get('error') for r in pages.values()),
                      'metadata_shells': sum(r.get('content_kind') == 'metadata_shell' and not r.get('error') for r in pages.values()), 'service_bridges': len(main.get('excluded', []))}
    main['updated_at'] = timestamp()
    if manifest['complete']:
        # Historical HTML rate limits describe an earlier discovery attempt,
        # not the current availability of the completed public API snapshot.
        incident = main.pop('rate_limit', None)
        if incident:
            history = main.setdefault('crawl_history', [])
            entry = {**incident, 'type': 'website_html_rate_limit', 'resolved': True,
                     'resolution': 'The bounded public guide inventory was subsequently captured through the same unauthenticated guide API used by the official viewer.'}
            if not any(x.get('type') == entry['type'] and x.get('observed_at') == entry.get('observed_at') for x in history):
                history.append(entry)
        main['complete'] = bool(main.get('core_content_complete'))
        main['content_complete'] = bool(main.get('core_content_complete')) and not counts.get('excluded', 0)
        main['scope'] = 'Complete captured public snapshot: one locale per official public sitemap route, linked explanatory pages, and every public guide ID exposed by the captured guide indexes. Account actions and live interactive services remain official-service bridges. No account access or form submission.'
    write_json(main_path, main)


def main():
    global CLIENT, INTERVAL, DATA, HEROES_ID, HEROES_NAME, ITEMS_ID, ITEMS_NAME, ABILITIES_NAME, KNOWN_ROUTES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=float, default=0.55)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--render-only', action='store_true')
    args = parser.parse_args()
    INTERVAL = max(0.5, args.interval)
    workers = max(1, min(2, args.workers))
    source = json.loads((ROOT / 'reports/crawl-manifest.json').read_text())
    indexed = source.get('discovered_public_guides', [])
    unique = {}
    for entry in indexed:
        gid = entry['route'].rsplit('/', 1)[-1]
        if UUID.fullmatch(gid):
            unique[gid] = entry
    if len(unique) != len(indexed):
        raise ValueError('Guide inventory contains duplicate or invalid IDs; refusing to widen or guess scope.')
    DATA = json.loads((ROOT / 'source/gamedata.json').read_text())
    HEROES_ID = {e['id']: e for e in DATA['heroes']}
    HEROES_NAME = {e['name']: e for e in DATA['heroes']}
    ITEMS_ID = {e['id']: e for e in DATA['items']}
    ITEMS_NAME = {e['name']: e for e in DATA['items']}
    ABILITIES_NAME = {e['name']: e for e in DATA['abilities']}
    KNOWN_ROUTES = {r['route'] for r in source['pages'] if r.get('content_available')}
    (ROOT / 'source/guides').mkdir(exist_ok=True)
    path = ROOT / 'reports/guide-manifest.json'
    manifest = json.loads(path.read_text()) if path.exists() else {'started_at': timestamp(), 'guides': {}}
    manifest.update(expected=len(unique), source_inventory='reports/crawl-manifest.json#discovered_public_guides', authentication='none', max_workers=workers, request_interval_seconds=INTERVAL)
    if manifest.get('next_allowed_at') and dt.datetime.fromisoformat(manifest['next_allowed_at']) > dt.datetime.now(dt.timezone.utc) and not args.render_only:
        raise SystemExit('Previous rate-limit cooldown has not elapsed: ' + manifest['next_allowed_at'])
    queue = [entry for gid, entry in unique.items() if args.render_only or manifest['guides'].get(gid, {}).get('state') not in ('ok', 'excluded')]
    if args.render_only:
        queue = [e for e in queue if (ROOT / 'source/guides' / (e['route'].rsplit('/', 1)[-1] + '.json')).exists()]
    CLIENT = httpx.Client(headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}, timeout=45, follow_redirects=False,
                          limits=httpx.Limits(max_connections=workers, max_keepalive_connections=workers))
    print(json.dumps({'event': 'start', 'expected': len(unique), 'queued': len(queue), 'interval': INTERVAL, 'workers': workers}), flush=True)
    iterator = iter(queue)
    count = 0
    last_report = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {}
            def submit():
                if STOP.is_set():
                    return
                entry = next(iterator, None)
                if entry is not None:
                    futures[executor.submit(fetch_one, entry)] = entry
            for _ in range(workers):
                submit()
            while futures:
                done, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    futures.pop(future)
                    record = future.result()
                    manifest['guides'][record['id']] = record
                    count += 1
                    if record['state'] in ('rate_limited', 'auth_required'):
                        manifest['halt_reason'] = record['state']
                        manifest['next_allowed_at'] = record.get('next_allowed_at')
                    elapsed = time.monotonic() - last_report
                    if count % (100 if args.render_only else 10) == 0 or STOP.is_set():
                        save_state(manifest)
                    if count == 100 or elapsed >= 30 or STOP.is_set():
                        save_state(manifest)
                        print(json.dumps({'event': 'progress', 'counts': manifest['counts'], 'language': manifest['language_summary'], 'halt': manifest.get('halt_reason')}, ensure_ascii=False), flush=True)
                        last_report = time.monotonic()
                    submit()
    finally:
        save_state(manifest)
        CLIENT.close()
    print(json.dumps({'event': 'complete' if manifest['complete'] else 'stopped', 'counts': manifest['counts'], 'language': manifest['language_summary']}), flush=True)


if __name__ == '__main__':
    main()
