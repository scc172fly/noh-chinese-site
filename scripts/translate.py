"""Resumable translation memory generation. Build-time only, never in the browser.

The distributable already contains all translations. Optional local model:
Argos Translate en→zh 1.9 (CTranslate2 + SentencePiece).
Reviewed strings in content/overrides*.json always take precedence.
"""
from __future__ import annotations
import argparse, collections, json, re, time
from pathlib import Path
from content import ROOT, load_json, save_json, HAN, EN, FOREIGN, normalized

DEFAULTS={
 'Learnatorium':'学习中心','Heroes of Newerth Reborn':'超神英雄：重生','Heroes of Newerth':'超神英雄',
 'HoN Wiki':'HoN 百科','HoN Reborn':'HoN 重生','Magic Damage':'魔法伤害','Physical Damage':'物理伤害',
 'True Damage':'真实伤害','Pure Damage':'纯粹伤害','Superior Magic Damage':'高等魔法伤害',
 'Movement Speed':'移动速度','Attack Speed':'攻击速度','Attack Damage':'攻击伤害',
 'Max Health':'最大生命值','Maximum Health':'最大生命值','Health Regeneration':'生命回复',
 'Health Regen':'生命回复','Mana Regeneration':'魔法回复','Mana Regen':'魔法回复',
 'Magic Armor':'魔法护甲','Armor':'护甲','Strength':'力量','Agility':'敏捷','Intelligence':'智力',
 'Health':'生命值','Mana':'魔法值','Range':'距离','Radius':'范围半径','Melee':'近战','Ranged':'远程',
 'CD':'冷却','Cooldown':'冷却时间','Tier':'等级','Castable':'主动技能','Ultimate':'终极技能',
 'Passive':'被动','Activation':'主动效果','Passive Bonuses':'被动加成','Required Items':'合成材料',
 'Value:':'价格：','Statistics':'属性数据','Attributes':'属性','Abilities':'技能',
 'Carry':'核心','Mid':'中单','Jungle':'打野','Offlane':'劣势路','Solo Offlane':'单人劣势路',
 'Hard Support':'纯辅助','Soft Support':'半辅助','All':'全部','Support':'辅助',
 'Debuffs':'减益效果','Debuff':'减益效果','Stun':'眩晕','Stunned':'眩晕','Silence':'沉默',
 'Back to Heroes':'返回英雄列表','Back to Items':'返回物品列表','Back to Mechanics':'返回机制列表',
 'Back to Maps':'返回地图列表','Back to Mobs':'返回野怪列表','Back to Bosses':'返回首领列表',
 'Search heroes, items, maps, mechanics...':'搜索英雄、物品、地图、机制……',
 'Learn More':'了解详情','Play For Free':'免费畅玩','Sign In':'登录官网',
}
IDENTITIES={'HoN','Kongor Studios','Garena Online','Discord','YouTube','Facebook','Twitch','Steam','Windows','Linux','macOS','DX11','DirectX','Vulkan','HDR','TAA','FXAA','MSAA','FPS','MMR','API','CPU','GPU','HTML','JSON','UTF-8','FAQ','Q','W','E','R','A','S','D','F','KB','MB','GB','USD','EUR','MOBA'}
POST={
 '健康再生':'生命回复','健康再生成':'生命回复','健康回复':'生命回复','健康点':'生命值','健康':'生命值',
 '法力再生':'魔法回复','法力值':'魔法值','法力':'魔法值','魔力再生':'魔法回复','魔力':'魔法值',
 '魔术伤害':'魔法伤害','魔术损伤':'魔法伤害','魔法损伤':'魔法伤害','物理损伤':'物理伤害',
 '损伤':'伤害','魔术装甲':'魔法护甲','魔法装甲':'魔法护甲','装甲':'护甲',
 '移动速率':'移动速度','攻击速率':'攻击速度','德布夫':'减益效果','德布福':'减益效果',
 '冷却期':'冷却时间','冷却下来':'冷却','隐形单位':'隐身单位',
}
LITERAL = re.compile(r'((?:https?://|www\.)[^\s<>]+|`[^`]+`|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|(?<![A-Za-z0-9_])(?:[A-Za-z0-9-]+\.)+(?:com|org|net|io|gg|tv|site|co|dev)(?:/[^\s<>，。；！？]*)?)', re.I)

def glossary():
    result={**load_json(ROOT/'content/original-ui-zh.json'),**DEFAULTS,**load_json(ROOT/'content/glossary.json')}
    for p in sorted((ROOT/'content').glob('glossary-*.json')):
        result.update(load_json(p))
    return result

_PATTERNS={}
def replace_terms(text,terms):
    cache_key=id(terms)
    pattern=_PATTERNS.get(cache_key)
    if pattern is None:
        keys=[x for x in terms if x and EN.search(x)]
        if not keys:return text
        pattern=re.compile(r'(?<![A-Za-z0-9_])(?:'+ '|'.join(map(re.escape,sorted(keys,key=len,reverse=True)))+r')(?![A-Za-z0-9_])')
        _PATTERNS[cache_key]=pattern
    return ''.join(part if LITERAL.fullmatch(part) else pattern.sub(lambda m:terms[m.group()],part) for part in LITERAL.split(text))

def numeric_signature(s):
    # Ignore thousands separators and decimal formatting, preserve order and signs.
    s=re.sub(r'(?<![\w.])\.(?=\d)', '0.', s)  # Skill timings such as .35 seconds.
    out=[]
    for x in re.findall(r'(?<![0-9])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?',s):
        try:out.append(float(x.replace(',','')))
        except ValueError: pass
    return out

def quick(text,terms):
    if text in terms:return terms[text]
    if text in IDENTITIES:return text
    if FOREIGN.search(text):return None
    if HAN.search(text):return replace_terms(text,terms)
    result=replace_terms(text,terms)
    remaining=EN.findall(result)
    if not remaining or all(x in IDENTITIES for x in remaining):
        return result
    if re.fullmatch(r'[\d\s.,/+%():\-]+s(?:\s*/\s*[\d.]+s)*(?:\s+CD)?',text):
        return text.replace('s',' 秒').replace('CD','冷却')
    return None

def clean_translation(s):
    s=s.replace('▁','').strip()
    for a,b in POST.items():s=s.replace(a,b)
    return s

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--model',required=True,help='Path containing model/ and sentencepiece.model')
    ap.add_argument('--limit',type=int,default=0)
    ap.add_argument('--batch-size',type=int,default=32)
    ap.add_argument('--long-first',action='store_true')
    args=ap.parse_args()
    import ctranslate2, sentencepiece
    model=Path(args.model)
    sp=sentencepiece.SentencePieceProcessor(model_file=str(model/'sentencepiece.model'))
    engine=ctranslate2.Translator(str(model/'model'),device='cpu',compute_type='int8',inter_threads=2,intra_threads=4)
    source=load_json(ROOT/'content/source-strings.json')
    languages=load_json(ROOT/'content/source-languages.json')
    memory=load_json(ROOT/'content/translations.json')
    reviewed={}
    for p in (ROOT/'content').glob('overrides*.json'):reviewed.update(load_json(p))
    terms=glossary()
    pending=[]; quick_count=0
    for text in source:
        if text in memory or text in reviewed:continue
        lang=languages.get(text)
        if isinstance(lang,dict):lang=lang.get('language')
        if FOREIGN.search(text) or lang and lang not in ('en','zh','zh-cn'):
            continue
        result=quick(text,terms)
        if result is not None:
            memory[text]={'zh':result,'method':'glossary' if result!=text else 'preserved'}
            quick_count+=1
        else:pending.append(text)
    if args.long_first:pending.sort(key=len,reverse=True)
    if args.limit:pending=pending[:args.limit]
    save_json(ROOT/'content/translations.json',memory)
    start=time.time()
    print(json.dumps({'new_glossary':quick_count,'machine_pending':len(pending),'memory':len(memory)}),flush=True)
    issues=load_json(ROOT/'reports/numeric-review.json')
    for i in range(0,len(pending),args.batch_size):
        batch=pending[i:i+args.batch_size]
        # Long paragraphs are split at sentence boundaries. No silent truncation.
        tasks=[]; mapping=[]
        for text in batch:
            pieces=[]
            # URLs and inline code must survive exactly. Splitting real literals
            # avoids fragile placeholder tokens and preserves link destinations.
            for fragment in LITERAL.split(text):
                if not fragment:continue
                if LITERAL.fullmatch(fragment):
                    pieces.append(('literal',fragment));continue
                for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z])|\n+',fragment):
                    if not sentence.strip():continue
                    tokens=sp.encode(sentence,out_type=str)
                    units=[]
                    if len(tokens)<=140:units.append(tokens)
                    else:
                        words=sentence.split();part=[]
                        for word in words:
                            if len(sp.encode(' '.join(part+[word]),out_type=str))>130 and part:
                                units.append(sp.encode(' '.join(part),out_type=str));part=[]
                            part.append(word)
                        if part:units.append(sp.encode(' '.join(part),out_type=str))
                    for unit in units:
                        pieces.append(('task',len(tasks)));tasks.append(unit)
            mapping.append(pieces)
        output=engine.translate_batch(tasks,beam_size=3,max_decoding_length=400,max_batch_size=32)
        for text,pieces in zip(batch,mapping):
            result=' '.join(value if kind=='literal' else replace_terms(clean_translation(sp.decode(output[value].hypotheses[0])),terms) for kind,value in pieces)
            if numeric_signature(text)!=numeric_signature(result):
                issues[text]={'zh':result,'source_numbers':numeric_signature(text),'translated_numbers':numeric_signature(result)}
            memory[text]={'zh':result,'method':'machine','engine':'argos-en-zh-1.9'}
        save_json(ROOT/'content/translations.json',memory)
        if i%128==0 or i+len(batch)>=len(pending):
            save_json(ROOT/'reports/numeric-review.json',issues)
            print(json.dumps({'translated':min(i+len(batch),len(pending)),'total':len(pending),'seconds':round(time.time()-start),'numeric_review':len(issues)}),flush=True)
    save_json(ROOT/'reports/numeric-review.json',issues)

if __name__=='__main__':main()
