/* Local navigation, filtering and bilingual search. No server or analytics. */
(() => {
  'use strict';
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const base = document.body.dataset.root || './';
  const linkFor = (route) => base + (route === '/' ? '' : route.replace(/^\//, '') + '/') + 'index.html';
  const nav = $('.zh-nav');
  $('.zh-menu-toggle')?.addEventListener('click', event => {
    const opened = nav.classList.toggle('is-open');
    event.currentTarget.setAttribute('aria-expanded', String(opened));
  });
  $('.zh-source-toggle')?.addEventListener('click', event => {
    const original = document.body.classList.toggle('zh-original');
    $$('[data-en][data-zh]').forEach(element => {
      element.textContent = original ? element.dataset.en : element.dataset.zh;
    });
    event.currentTarget.textContent = original ? '显示中文' : '中英对照';
    event.currentTarget.setAttribute('aria-pressed', String(original));
  });
  $('.zh-back-top')?.addEventListener('click', () => window.scrollTo({top:0, behavior:'smooth'}));
  // Hover or focus previews a stat. Clicking or tapping keeps it visible.
  const statButtons = $$('.zh-stat-info');
  if (statButtons.length) {
    const header = $('.zh-header');
    let active = null, pinned = false;
    function positionTip() {
      if (!active) return;
      const rect = active.getBoundingClientRect();
      const tip = active.nextElementSibling;
      const center = rect.left + rect.width / 2;
      const edge = tip.offsetWidth / 2 + 8;
      const x = Math.max(edge, Math.min(center, document.documentElement.clientWidth - edge));
      tip.style.setProperty('--shift', (x - center) + 'px');
      tip.classList.toggle('is-below', rect.top - tip.offsetHeight - 8 < header.getBoundingClientRect().bottom);
    }
    function closeTip() {
      if (!active) return;
      active.nextElementSibling.hidden = true;
      active = null;
      pinned = false;
    }
    function showTip(button) {
      if (active === button) return;
      closeTip();
      active = button;
      button.nextElementSibling.hidden = false;
      positionTip();
    }
    statButtons.forEach(button => {
      const wrapper = button.parentElement;
      wrapper.addEventListener('pointerenter', event => {
        if (event.pointerType === 'mouse' && !pinned) showTip(button);
      });
      wrapper.addEventListener('pointerleave', () => {
        if (active === button && !pinned) closeTip();
      });
      button.addEventListener('focus', () => {
        if (button.matches(':focus-visible')) showTip(button);
      });
      button.addEventListener('blur', () => { if (active === button) closeTip(); });
      button.addEventListener('click', () => {
        if (active === button && pinned) return closeTip();
        showTip(button);
        pinned = true;
      });
    });
    document.addEventListener('pointerdown', event => {
      if (active && !active.parentElement.contains(event.target)) closeTip();
    });
    document.addEventListener('keydown', event => { if (event.key === 'Escape') closeTip(); });
    window.addEventListener('resize', positionTip);
    window.addEventListener('scroll', positionTip, {passive:true});
  }
  // File URLs have no usable HTTP referrer for YouTube. Keep the real watch
  // link as the file/no-JavaScript fallback; embed only on HTTP(S), on click.
  $$('[data-youtube-id]').forEach(trigger => {
    const frame = trigger.closest('.zh-video-frame');
    const info = frame?.nextElementSibling;
    const note = info?.querySelector('[data-video-note]');
    const id = trigger.dataset.youtubeId;
    if (!frame || !/^[A-Za-z0-9_-]{11}$/.test(id || '')) return;
    if (!/^https?:$/.test(window.location.protocol)) {
      if (note) note.textContent = '直接双击打开时，点击封面会在 YouTube 新页面播放，无需启动本地服务。';
      trigger.setAttribute('aria-label', '在 YouTube 观看：' + trigger.dataset.videoTitle);
      return;
    }
    trigger.addEventListener('click', event => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const player = document.createElement('iframe');
      player.title = trigger.dataset.videoTitle || '原站视频';
      player.referrerPolicy = 'strict-origin-when-cross-origin';
      player.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
      player.allowFullscreen = true;
      player.src = 'https://www.youtube.com/embed/' + id + '?autoplay=1&playsinline=1&hl=zh-CN';
      trigger.replaceWith(player);
      if (note) note.textContent = '视频由 YouTube 在线提供；若播放器无法加载，可点击“在 YouTube 观看”。';
    });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      $$('.zh-search-results').forEach(node => node.hidden = true);
      $$('.zh-more[open]').forEach(node => node.open = false);
    }
    if (event.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '')) {
      const input = $('.search-input, .zh-search-field');
      if (input) { event.preventDefault(); input.focus(); }
    }
  });
  const searchIndex = window.HON_SEARCH_INDEX || [];
  const normalize = value => String(value || '').normalize('NFKC').toLowerCase().trim();
  const cards = $$('[data-filter-card]');
  let category = 'all';
  let activeQuery = '';
  const guideFilters={map:'',role:''};
  function applyFilters() {
    let count = 0;
    cards.forEach(card => {
      const cats = (card.dataset.categories || '').split('|');
      const text = normalize(card.dataset.search || card.textContent);
      const visible = (category === 'all' || cats.includes(category)) && (!activeQuery || text.includes(activeQuery)) && (!guideFilters.map || card.dataset.guideMap===guideFilters.map) && (!guideFilters.role || card.dataset.guideRole===guideFilters.role);
      card.hidden = !visible; if (visible) count++;
    });
    $$('[data-filter-group]').forEach(group => {
      group.hidden = !$$('[data-filter-card]',group).some(card => !card.hidden);
    });
    $$('[data-group-heading]').forEach(heading=>{heading.hidden=!cards.some(card=>!card.hidden&&(card.dataset.categories||'').split('|').includes(heading.dataset.groupHeading));});
    const countLabel = $('[data-filter-count]');
    if (countLabel) countLabel.textContent = `显示 ${count} / ${cards.length} 个条目`;
    const empty = $('[data-filter-empty]');
    if (empty) empty.hidden = count > 0;
  }
  $$('.filter-btn[data-filter]').forEach(button => {
    button.addEventListener('click', () => {
      category = button.dataset.filter;
      $$('.filter-btn[data-filter]').forEach(other => {
        const selected = other === button;
        other.classList.toggle('active', selected);
        other.setAttribute('aria-pressed', String(selected));
      });
      applyFilters();
    });
  });
  $$('[data-guide-filter]').forEach(button=>button.addEventListener('click',()=>{
    const group=button.dataset.guideFilter,value=button.dataset.filterValue;
    guideFilters[group]=guideFilters[group]===value?'':value;
    $$('[data-guide-filter]').forEach(other=>{const active=guideFilters[other.dataset.guideFilter]===other.dataset.filterValue;other.classList.toggle('active',active);other.setAttribute('aria-pressed',String(active));});
    applyFilters();
  }));
  $$('.search-input, .zh-search-field').forEach((input, number) => {
    input.setAttribute('aria-label','搜索中文名称、英文名称和资料');
    input.setAttribute('autocomplete','off');
    input.setAttribute('role','combobox');
    input.setAttribute('aria-autocomplete','list');
    const list = document.createElement('ul');
    list.className = 'zh-search-results'; list.id = `zh-search-${number}`; list.hidden = true;
    list.setAttribute('aria-label','全站搜索结果');
    input.setAttribute('aria-controls',list.id);
    input.parentElement.insertAdjacentElement('afterend',list);
    function render() {
      const query = normalize(input.value); activeQuery = query; applyFilters();
      list.replaceChildren();
      if (!query) { list.hidden=true; input.setAttribute('aria-expanded','false'); return; }
      const tokens = query.split(/\s+/).filter(Boolean);
      const matches = searchIndex.map(entry => {
        const zhTitle=normalize(entry.title),enTitle=normalize(entry.en),title=normalize(entry.title+' '+entry.en),haystack=normalize(title+' '+entry.summary);
        return {entry, score:zhTitle===query||enTitle===query?100:title.startsWith(query)?70:title.includes(query)?50:tokens.every(token=>haystack.includes(token))?10:0};
      }).filter(x=>x.score).sort((a,b)=>b.score-a.score).slice(0,30);
      matches.forEach(({entry})=>{
        const li=document.createElement('li'),a=document.createElement('a'),small=document.createElement('small');
        a.href=linkFor(entry.route);a.textContent=entry.title;
        small.textContent=`${entry.type} · ${entry.en || entry.summary || ''}`;
        a.append(small);li.append(a);list.append(li);
      });
      if (!matches.length) { const li=document.createElement('li');li.className='zh-search-empty';li.textContent='没有找到匹配内容，请尝试中文译名或英文名称。';list.append(li); }
      list.hidden=false;input.setAttribute('aria-expanded','true');
    }
    input.addEventListener('input',render);
    input.addEventListener('focus',()=>{if(input.value)render();});
    input.addEventListener('keydown',event=>{
      if(event.key==='ArrowDown'){event.preventDefault();$('a',list)?.focus();}
      if(event.key==='Enter'){const first=$('a',list);if(first){event.preventDefault();window.location.href=first.href;}}
    });
    list.addEventListener('keydown',event=>{
      const all=$$('a',list),at=all.indexOf(document.activeElement);
      if(event.key==='ArrowDown'){event.preventDefault();all[Math.min(at+1,all.length-1)]?.focus();}
      if(event.key==='ArrowUp'){event.preventDefault();if(at<=0)input.focus();else all[at-1]?.focus();}
    });
  });
  if (cards.length) applyFilters();
  $('.guide-hero-toggle')?.addEventListener('click',event=>{
    const list=document.getElementById('guide-hero-links');if(!list)return;
    const open=list.classList.toggle('zh-expanded');event.currentTarget.setAttribute('aria-expanded',String(open));event.currentTarget.textContent=open?'收起英雄列表':'显示全部英雄';
  });
  function sortGuides(){
    const grid=$('.guides-grid');if(!grid)return;
    const key=$('.guide-sort-select')?.value||'approval';
    const entries=$$('.guide-card',grid).sort((a,b)=>key==='default'?(b.dataset.updated||'').localeCompare(a.dataset.updated||''):Number(b.dataset[key]||0)-Number(a.dataset[key]||0));
    entries.forEach(entry=>grid.append(entry));
  }
  $('.guide-sort-select')?.addEventListener('change',sortGuides);
  if($('.guide-sort-select'))sortGuides();
  const roleTabs=$$('[data-home-role]');
  function selectRole(tab){
    roleTabs.forEach(other=>{const active=other===tab;other.classList.toggle('is-active',active);other.setAttribute('aria-selected',String(active));});
    $$('[data-home-hero]').forEach(hero=>{hero.hidden=!(hero.dataset.homeRoles||'').split('|').includes(tab.dataset.homeRole);});
    previewVideo('role',tab);
  }
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const visiblePreviews=new Set();
  function playMuted(video) {
    video.muted=true;
    if(motion.matches){
      video.autoplay=false;
      video.pause();
      video.controls=true;
      return;
    }
    if(video.dataset.preview && !visiblePreviews.has(video))return;
    video.play().catch(error=>{
      if(error.name!=='AbortError')video.controls=true;
    });
  }
  function previewVideo(kind,tab){
    const video=$('video[data-preview="'+kind+'"]');
    if(!video || !tab.dataset.video || video.getAttribute('src')===tab.dataset.video)return;
    if(tab.dataset.poster)video.poster=tab.dataset.poster;
    video.src=tab.dataset.video;
    playMuted(video);
  }
  const backgroundVideos=$$('video[autoplay]');
  const previewObserver=new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries){
      if(isIntersecting){
        visiblePreviews.add(target);
        playMuted(target);
      }else{
        visiblePreviews.delete(target);
        target.pause();
      }
    }
  });
  // Start the hero immediately. Defer the larger previews below the fold.
  for(const video of backgroundVideos.filter(v=>v.dataset.preview)){
    video.autoplay=false;
    previewObserver.observe(video);
  }
  backgroundVideos.forEach(playMuted);
  motion.addEventListener('change',()=>backgroundVideos.forEach(playMuted));
  $$('.js-boss[data-video]').forEach(tab=>{
    for(const event of ['mouseenter','focus']){
      tab.addEventListener(event,()=>{
        $$('.js-boss[data-video]').forEach(card=>card.classList.toggle('is-active',card===tab));
        previewVideo('boss',tab);
      });
    }
  });
  roleTabs.forEach(tab=>{tab.addEventListener('click',()=>selectRole(tab));tab.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();selectRole(tab);}});});
  if(roleTabs.length)selectRole(roleTabs.find(tab=>tab.getAttribute('aria-selected')==='true')||roleTabs[0]);
  // Source accordion content is retained; details/summary works without JavaScript.
  $$('[data-zh-collapse]').forEach(button=>button.addEventListener('click',()=>{
    const target=document.getElementById(button.dataset.zhCollapse);if(!target)return;
    target.hidden=!target.hidden;button.setAttribute('aria-expanded',String(!target.hidden));
  }));
})();
