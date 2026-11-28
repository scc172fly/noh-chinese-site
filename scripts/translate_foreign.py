#!/usr/bin/env python3
"""Classify public guide prose and translate supported foreign languages offline.

This helper never writes the English translation memory or manual dictionaries.
Classification uses the complete guide body as context and exact rendered text
nodes as keys. Author names are excluded by the renderer's data-preserve flag.
Models are fetched only from HTTPS links in the official Argos package index.

Optional build-time dependencies: langid, ctranslate2, sentencepiece, httpx[socks].
Example:
  python scripts/translate_foreign.py --classify
  python scripts/translate_foreign.py --download-models
  python scripts/translate_foreign.py --translate --languages ru,th,pt
"""
from __future__ import annotations

import argparse
import collections
import functools
import html as std_html
import json
import os
import re
import time
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from content import ROOT, load_json, normalized, save_json, source_tree, strings

RESEARCH = ROOT.parent / 'hon-research'
INDEX_URL = 'https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json'
INDEX_PATH = RESEARCH / 'argos-model-index.json'
LANGUAGE_PATH = ROOT / 'content/source-languages.json'
REPORT_PATH = ROOT / 'reports/foreign-languages.json'
MEMORY_PATH = ROOT / 'content/translations-foreign.json'
REVIEW_PATH = ROOT / 'reports/foreign-translation-review.json'
LANGUAGE_OVERRIDES = load_json(ROOT / 'content/source-language-overrides.json')
LANGUAGE_NAMES = {
    'en':'English', 'zh':'Chinese', 'ru':'Russian', 'uk':'Ukrainian',
    'bg':'Bulgarian', 'th':'Thai', 'pt':'Portuguese', 'es':'Spanish',
    'de':'German', 'fr':'French', 'tr':'Turkish', 'pl':'Polish',
    'ja':'Japanese', 'ko':'Korean', 'el':'Greek', 'ar':'Arabic',
    'my':'Burmese', 'id':'Indonesian', 'ms':'Malay', 'vi':'Vietnamese',
    'sv':'Swedish', 'fi':'Finnish', 'tl':'Tagalog', 'cs':'Czech',
    'sk':'Slovak', 'hu':'Hungarian', 'it':'Italian', 'nl':'Dutch',
}
SCRIPT_PATTERNS = {
    'th': re.compile(r'[\u0e00-\u0e7f]'),
    'ja': re.compile(r'[\u3040-\u30ff]'),
    'ko': re.compile(r'[\uac00-\ud7af]'),
    'el': re.compile(r'[\u0370-\u03ff]'),
    'ar': re.compile(r'[\u0600-\u06ff]'),
    'my': re.compile(r'[\u1000-\u109f]'),
    'cyrl': re.compile(r'[\u0400-\u052f]'),
}
HAN = re.compile(r'[\u3400-\u9fff]')
URL = re.compile(r'https?://\S+|www\.\S+', re.I)
LITERAL = re.compile(r'((?:https?://|www\.)[^\s<>]+|`[^`]+`)', re.I)
COLOR = re.compile(r'\^(?:[0-9a-fA-F]{3}|[a-zA-Z*])')
NUMBER = re.compile(r'(?<![\w])[-+]?(?:\d+(?:[.,]\d+)?|\.\d+)')
WORDS = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)

# Default category descriptions must not turn a short Russian/Thai guide English.
BOILERPLATE = {
    'Items to start the game with.',
    'Items to start the game with to help with early farming and sustain.',
    'Items to buy during the laning phase to help with early farming and sustain.',
    "Essential items crucial for the hero's performance and synergy within the team.",
    "Items to consider depending on the game's state and the opposing team's composition.",
    'Initial Buys', 'Starting Items', 'Core Items', 'Situational Items',
    'Extension Items', 'Luxury Items', 'Early Game', 'Mid Game', 'Late Game',
}
ENGLISH_LABELS = BOILERPLATE | {
    'Early', 'Core', 'Luxury', 'Situational', 'Early game', 'Mid game',
    'Late game', 'Starting', 'Start', 'Support', 'Hard Support', 'Soft Support',
    'Carry', 'Mid', 'Jungle', 'Offlane', 'Counter Items', 'Boots', 'Optional',
}


def plain(value):
    """Only for language context; actual translation keys come from HTML nodes."""
    text = str(value or '')
    text = COLOR.sub('', text)
    text = re.sub(r'<[^>]*>', ' ', text)
    text = re.sub(r'\[(?:/?(?:b|i|u|color|size|url|img)[^\]]*)\]', ' ', text, flags=re.I)
    return normalized(std_html.unescape(text))


def unpack_guide(payload):
    value = payload
    while isinstance(value, dict) and isinstance(value.get('guide'), dict):
        value = value['guide']
    return value if isinstance(value, dict) else {}


def guide_prose(guide):
    result = [plain(guide.get(key)) for key in ('description', 'intro')]
    for category in guide.get('itemCategories') or []:
        if isinstance(category, dict):
            result.append(plain(category.get('description')))
    return [x for x in result if x and x not in BOILERPLATE]


def script_language(text):
    counts = {key: len(pattern.findall(text)) for key, pattern in SCRIPT_PATTERNS.items()}
    script, count = max(counts.items(), key=lambda row: row[1])
    if count >= 2:
        return script, count
    if HAN.search(text):
        return 'zh', len(HAN.findall(text))
    return None, 0


_IDENTIFIER = None


def identifier():
    global _IDENTIFIER
    if _IDENTIFIER is None:
        from langid.langid import LanguageIdentifier, model
        _IDENTIFIER = LanguageIdentifier.from_modelstring(model, norm_probs=True)
    return _IDENTIFIER


@functools.lru_cache(maxsize=30000)
def rank_language(text):
    cleaned = URL.sub('', text)
    ranked = identifier().rank(cleaned)
    first, second = ranked[:2]
    return str(first[0]), float(first[1]), float(first[1] - second[1])


def classify_text(text, context=None, body=False):
    """Conservative language classification; und is reported for manual review."""
    text = normalized(text)
    if text in LANGUAGE_OVERRIDES:
        return dict(LANGUAGE_OVERRIDES[text])
    if not text:
        return {'language':'und', 'confidence':0.0, 'detection':'empty'}
    if text in ENGLISH_LABELS:
        return {'language':'en', 'confidence':1.0, 'detection':'stock-english'}
    script, count = script_language(text)
    letters = sum(c.isalpha() for c in text)
    if script == 'zh':
        return {'language':'zh', 'confidence':1.0, 'detection':'han-only'}
    if script:
        if script == 'cyrl':
            lang, confidence, margin = rank_language(text)
            if lang not in {'ru','uk','bg','be','sr','mk','kk','ky'}:
                lang, confidence = 'ru', 0.8
            # Distinctive Ukrainian letters resolve short ambiguous paragraphs.
            if re.search(r'[іІїЇєЄґҐ]', text):
                lang, confidence = 'uk', max(confidence, 0.98)
            elif count < 25 and context and context['language'] in {'ru','uk','bg'}:
                lang, confidence = context['language'], context['confidence']
            return {'language':lang, 'confidence':round(confidence, 6), 'detection':'cyrillic+langid'}
        return {'language':script, 'confidence':1.0, 'detection':'unicode-script'}
    words = WORDS.findall(URL.sub('', text))
    if not words:
        return {'language':'und', 'confidence':0.0, 'detection':'no-prose'}
    lang, confidence, margin = rank_language(text)
    substantial = letters >= (60 if body else 35) and len(words) >= (10 if body else 6)
    if lang == 'en' and confidence >= 0.75:
        return {'language':'en', 'confidence':round(confidence, 6), 'detection':'langid'}
    if substantial and confidence >= 0.98 and margin >= 0.95:
        if body or context and context.get('language') == lang or letters >= 80:
            return {'language':lang, 'confidence':round(confidence, 6), 'detection':'langid-long'}
    # A short Latin label needs matching non-English prose context plus its own
    # evidence. Context alone must never translate ordinary English headings.
    if context and context.get('language') not in {'en','zh','und'}:
        hinted = context['language']
        if lang == hinted and len(words) >= 2 and confidence >= 0.80:
            return {'language':lang, 'confidence':round(confidence, 6), 'detection':'guide-context+langid'}
        if any(ord(c) > 127 and c.isalpha() for c in text) and lang == hinted and confidence >= 0.60:
            return {'language':lang, 'confidence':round(confidence, 6), 'detection':'guide-context+diacritics'}
    if lang == 'en':
        return {'language':'en', 'confidence':round(confidence, 6), 'detection':'langid-short'}
    return {'language':'und', 'confidence':round(confidence, 6), 'detection':'ambiguous-latin', 'candidate':lang}


def guide_keys(page):
    tree = source_tree(page)
    # Use the same traversal as the main extractor, scoped to user-facing fields.
    # This excludes shared navigation, gameplay stat names and item tooltips.
    nodes = tree.xpath("//article[contains(concat(' ',normalize-space(@class),' '),' zh-guide-detail ')]")
    if not nodes:
        return []
    body = nodes[0]
    allowed = set()
    selectors = ".//h1|.//section[contains(@class,'zh-guide-intro')]|.//section[contains(@class,'zh-guide-description')]|.//section[contains(@class,'zh-guide-category')]/h3|.//section[contains(@class,'zh-guide-category')]/p"
    for element in body.xpath(selectors):
        for raw in element.xpath('.//text()'):
            node = raw.getparent()
            if node.get('data-preserve') is None and not node.xpath('ancestor::*[@data-preserve]'):
                value = normalized(str(raw))
                if value:
                    allowed.add(value)
    return sorted(allowed.intersection(strings(tree)))


def classify():
    language_map = {}
    guide_records = {}
    guide_counts = collections.Counter()
    string_counts = collections.Counter()
    ambiguous = []
    guide_files = sorted((ROOT/'source/guides').glob('*.json'))
    seen_ambiguous = set()
    for path in guide_files:
        try:
            guide = unpack_guide(load_json(path))
        except (OSError, ValueError):
            continue
        guide_id = str(guide.get('id') or path.stem)
        prose = guide_prose(guide)
        context_text = '\n'.join(prose)
        context = classify_text(context_text, body=True)
        # A substantial foreign paragraph should not be hidden by many default
        # English item labels; classify each substantive field independently.
        parts = [classify_text(text, body=True) for text in prose]
        foreign_parts = [v for v in parts if v['language'] not in {'en','zh','und'}]
        if context['language'] in {'en','und'} and foreign_parts:
            part_counts = collections.Counter(v['language'] for v in foreign_parts)
            winner = part_counts.most_common(1)[0][0]
            context = max((v for v in foreign_parts if v['language'] == winner), key=lambda v:v['confidence'])
        guide_counts[context['language']] += 1
        page = ROOT/'source/pages'/f'guide-api__{guide_id}.html'
        keys = guide_keys(page) if page.exists() else []
        # Unrendered JSON is used for demand planning, not translation keys.
        guide_records[guide_id] = {**context, 'body_characters':len(context_text), 'rendered':page.exists(), 'sample':context_text[:350]}
        for text in keys:
            result = classify_text(text, context=context)
            lang = result['language']
            if lang == 'und':
                if text not in seen_ambiguous and (len(WORDS.findall(text)) >= 4 or context['language'] not in {'en','zh','und'}):
                    ambiguous.append({'text':text, 'guide_id':guide_id, 'guide_language':context['language'], **result})
                    seen_ambiguous.add(text)
                continue
            if lang in {'en','zh'}:
                continue
            prior = language_map.get(text)
            if prior is None or result['confidence'] > prior['confidence']:
                language_map[text] = {**result, 'guide_ids':[]}
            record = language_map[text]
            if guide_id not in record['guide_ids'] and len(record['guide_ids']) < 5:
                record['guide_ids'].append(guide_id)
    # Foreign-script keys can also occur on hero-guide listing pages; their
    # intrinsic script is sufficient and authors are already excluded upstream.
    for text in load_json(ROOT/'content/source-strings.json'):
        script, count = script_language(text)
        if script and script != 'zh' and text not in language_map:
            result = classify_text(text)
            if result['language'] not in {'en','zh','und'}:
                language_map[text] = {**result, 'guide_ids':[], 'detection':result['detection']+'+source-extraction'}
    for record in language_map.values():
        string_counts[record['language']] += 1
    model_demand = {}
    translated = load_json(MEMORY_PATH)
    for override_path in sorted((ROOT/'content').glob('overrides*.json')):
        translated.update(load_json(override_path))
    all_languages = (set(guide_counts) | set(string_counts)) - {'en','zh','und'}
    for lang in sorted(all_languages):
        examples = [text for text, value in language_map.items() if value['language'] == lang][:10]
        meaningful_guides = [row for row in guide_records.values() if row['language'] == lang and row['body_characters'] >= 25]
        chars = sum(len(text) for text, value in language_map.items() if value['language'] == lang)
        pending = [text for text,value in language_map.items() if value['language'] == lang and text not in translated]
        pending_chars = sum(map(len,pending))
        model_demand[lang] = {'name':LANGUAGE_NAMES.get(lang,lang), 'guides':guide_counts[lang], 'meaningful_guides':len(meaningful_guides), 'unique_strings':string_counts[lang], 'characters':chars, 'untranslated_strings':len(pending), 'untranslated_characters':pending_chars, 'examples':examples, 'download_recommended':bool(pending and (meaningful_guides or pending_chars >= 80))}
    report = {
        'generated_at':datetime.now(timezone.utc).isoformat(),
        'guide_files':len(guide_files), 'rendered_guides':sum(v['rendered'] for v in guide_records.values()),
        'guide_languages':dict(guide_counts.most_common()), 'foreign_string_languages':dict(string_counts.most_common()),
        'foreign_unique_strings':len(language_map), 'model_demand':model_demand,
        'ambiguous_count':len(ambiguous), 'ambiguous':ambiguous,
        'guides':guide_records,
        'notes':[
            'Language confidence is langid model output, not a calibrated probability of correctness.',
            'Latin languages require substantial body evidence; titles and author names never establish the guide language.',
            'Stock English category labels and boilerplate are excluded from body language context.',
            'Translation keys are exact normalized visible text nodes from the shared content extractor.',
            'Guide downloads may still be streaming; rerun classification after the final render.',
        ],
    }
    save_json(LANGUAGE_PATH, language_map)
    save_json(REPORT_PATH, report)
    print(json.dumps({key:report[key] for key in ('guide_files','rendered_guides','guide_languages','foreign_string_languages','foreign_unique_strings','ambiguous_count')},ensure_ascii=False),flush=True)
    return report


def download_models(languages, model_root):
    import httpx
    model_root.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180, follow_redirects=True, headers={'User-Agent':'Mozilla/5.0'}) as client:
        if not INDEX_PATH.exists():
            response = client.get(INDEX_URL)
            response.raise_for_status()
            INDEX_PATH.parent.mkdir(parents=True,exist_ok=True)
            INDEX_PATH.write_bytes(response.content)
        index = load_json(INDEX_PATH, [])
        records = load_json(model_root/'models.json')
        for lang in sorted(languages):
            candidates = [entry for entry in index if entry.get('from_code') == lang and entry.get('to_code') == 'en']
            if not candidates:
                records[lang] = {'status':'unsupported', 'reason':'No source→English model in the official Argos index'}
                print(json.dumps({'model_language':lang,'status':'unsupported'}),flush=True)
                continue
            entry = candidates[-1]
            link = next((url for url in entry.get('links',[]) if url.startswith('https://')),None)
            if not link:
                continue
            archive = model_root / Path(urlsplit(link).path).name
            old = records.get(lang,{})
            if old.get('model_path') and (model_root/old['model_path']/'model/model.bin').exists():
                continue
            if not archive.exists():
                partial = archive.with_suffix(archive.suffix+'.part')
                with client.stream('GET',link) as response:
                    response.raise_for_status()
                    with partial.open('wb') as handle:
                        for data in response.iter_bytes(1024*1024):
                            handle.write(data)
                partial.replace(archive)
            with zipfile.ZipFile(archive) as package:
                bad = [name for name in package.namelist() if Path(name).is_absolute() or '..' in Path(name).parts]
                if bad:
                    raise ValueError('Unsafe paths in Argos model archive')
                package.extractall(model_root)
                roots = [Path(name).parent for name in package.namelist() if name.endswith('/metadata.json')]
            if not roots:
                raise ValueError(f'No model metadata in {archive.name}')
            records[lang] = {'status':'ok','model_path':str(roots[0]),'package_version':entry.get('package_version'),'source_url':link,'archive_bytes':archive.stat().st_size}
            save_json(model_root/'models.json',records)
            print(json.dumps({'model_language':lang,**records[lang]}),flush=True)
    save_json(model_root/'models.json',records)
    return records


class LocalEngine:
    def __init__(self, path, threads=2):
        import ctranslate2, sentencepiece
        self.sp = sentencepiece.SentencePieceProcessor(model_file=str(path/'sentencepiece.model'))
        self.engine = ctranslate2.Translator(str(path/'model'),device='cpu',compute_type='int8',inter_threads=1,intra_threads=threads)

    def translate(self, texts):
        # Split by token budget rather than truncating; works for unspaced Thai.
        tasks, mapping = [], []
        for text in texts:
            pieces = []
            # Do not send link destinations or inline code to either model.
            for fragment in LITERAL.split(text):
                if not fragment:
                    continue
                if LITERAL.fullmatch(fragment):
                    pieces.append(('literal',fragment))
                    continue
                for sentence in re.split(r'(?<=[!?。！？])\s*|(?<=\.)\s+(?!\d)|\n+',fragment):
                    if not sentence.strip():
                        continue
                    tokens = self.sp.encode(sentence,out_type=str)
                    for start in range(0,len(tokens),130):
                        pieces.append(('task',len(tasks)))
                        tasks.append(tokens[start:start+130])
            mapping.append(pieces)
        results = self.engine.translate_batch(tasks,beam_size=3,max_decoding_length=400,max_batch_size=24) if tasks else []
        decoded = [self.sp.decode(row.hypotheses[0]).replace('▁','').strip() for row in results]
        return [' '.join(value if kind=='literal' else decoded[value] for kind,value in pieces) for pieces in mapping]


def numbers(text):
    return collections.Counter(NUMBER.findall(text))


def translate(languages, model_root, en_zh_model, batch_size, threads, limit):
    from translate import clean_translation, glossary, replace_terms
    models = load_json(model_root/'models.json')
    language_map = load_json(LANGUAGE_PATH)
    memory = load_json(MEMORY_PATH)
    review = load_json(REVIEW_PATH)
    terms = glossary()
    manual = {}
    for path in sorted((ROOT/'content').glob('overrides*.json')):
        manual.update(load_json(path))
    chinese = LocalEngine(en_zh_model,threads)
    total = 0
    for lang in sorted(languages):
        model = models.get(lang,{})
        if model.get('status') != 'ok':
            print(json.dumps({'language':lang,'skipped':'No downloaded official model'}),flush=True)
            continue
        pending = [text for text,record in language_map.items() if record['language']==lang and text not in memory and text not in manual and text not in terms]
        if limit:
            pending = pending[:max(0,limit-total)]
        if not pending:
            continue
        bridge = LocalEngine(model_root/model['model_path'],threads)
        started = time.monotonic()
        for start in range(0,len(pending),batch_size):
            batch = pending[start:start+batch_size]
            intermediate = bridge.translate(batch)
            final = chinese.translate(intermediate)
            for text, english, zh in zip(batch,intermediate,final):
                zh = ' '.join(fragment if LITERAL.fullmatch(fragment) else replace_terms(clean_translation(fragment),terms) for fragment in LITERAL.split(zh) if fragment.strip())
                memory[text] = {'zh':zh,'method':'machine','engine':f"argos-{lang}-en-{model['package_version']}+en-zh-1.9",'source_language':lang}
                issues = []
                if numbers(text) != numbers(zh):
                    issues.append('numeric-change')
                if not zh:
                    issues.append('empty-output')
                script,_ = script_language(zh)
                if script not in {None,'zh'}:
                    issues.append('foreign-script-remains')
                if issues:
                    review[text] = {'language':lang,'english_pivot':english,'zh':zh,'issues':issues,'source_numbers':dict(numbers(text)),'translated_numbers':dict(numbers(zh))}
                elif text in review:
                    del review[text]
            total += len(batch)
            save_json(MEMORY_PATH,memory)
            save_json(REVIEW_PATH,review)
            print(json.dumps({'language':lang,'translated':min(start+batch_size,len(pending)),'pending':len(pending),'total_new':total,'seconds':round(time.monotonic()-started),'review':len(review)}),flush=True)
        del bridge
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--classify',action='store_true')
    parser.add_argument('--download-models',action='store_true')
    parser.add_argument('--translate',action='store_true')
    parser.add_argument('--languages',default='',help='Comma-separated codes; default uses actual recommended demand')
    parser.add_argument('--model-root',type=Path,default=RESEARCH/'foreign-models')
    parser.add_argument('--en-zh-model',type=Path,default=RESEARCH/'en-zh-model/translate-en_zh-1_9')
    parser.add_argument('--batch-size',type=int,default=16)
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--limit',type=int,default=0)
    args = parser.parse_args()
    if args.classify or not (args.download_models or args.translate):
        report = classify()
    else:
        report = load_json(REPORT_PATH)
    languages = set(filter(None,args.languages.split(','))) if args.languages else {lang for lang,row in report.get('model_demand',{}).items() if row.get('download_recommended')}
    if args.download_models:
        download_models(languages,args.model_root)
    if args.translate:
        translate(languages,args.model_root,args.en_zh_model,args.batch_size,args.threads,args.limit)


if __name__ == '__main__':
    main()
