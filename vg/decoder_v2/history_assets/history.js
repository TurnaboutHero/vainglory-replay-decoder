(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const data = JSON.parse($('history-data').textContent);
  const mode = document.body.dataset.mode;
  const demo = data.name_mode === 'synthetic';
  const svg = 'http://www.w3.org/2000/svg';
  const mobile = matchMedia('(max-width: 880px)');
  const stages = {final:'최종 화면', mid:'중간 화면', recorded:'기록 끝'};
  const sections = {timeline:'타임라인', flow:'경기 흐름', growth:'선수 성장', items:'빌드'};
  const points = {observation:'관측 시점', window_start:'마지막 구간 시작', items:'보유 변화',
    peak_gold_start:'골드 증가 시작', peak_gold_end:'골드 증가 끝', peak_cs_start:'CS 증가 시작', peak_cs_end:'CS 증가 끝'};
  const kinds = ['mint','rose','amber','indigo','sky','plum'];
  const fmt = new Intl.NumberFormat('ko-KR', {maximumFractionDigits:2});
  const num = v => Number.isFinite(v) ? fmt.format(v) : '—';
  function clock(v) {
    if (!Number.isFinite(v)) return '—';
    const s = Math.abs(v);
    return (v < 0 ? '−' : '') + Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2,'0');
  }
  const normalize = value => value.normalize('NFKC').trim().toLowerCase().replace(/\s+/gu,' ');
  const title = p => p.display_name || p.key;
  const text = (id,s) => { $(id).textContent = s; };
  function el(tag, value, cls) {
    const n = document.createElement(tag);
    if (value != null) n.textContent = value;
    if (cls) n.className = cls;
    return n;
  }
  function icon(key, cls = 'icon') {
    const node = document.createElementNS(svg,'svg'), use = document.createElementNS(svg,'use');
    node.setAttribute('class',cls);
    node.setAttribute('aria-hidden','true');
    use.setAttribute('href','#'+key);
    node.append(use);
    return node;
  }
  function makeButton(s, cls, fn) {
    const b = el('button',s,cls);
    b.type = 'button';
    b.addEventListener('click',fn);
    return b;
  }
  function hash(s) {
    let n = 7;
    for (const c of s) n = (31 * n + c.codePointAt(0)) >>> 0;
    return n;
  }
  function crest(p) {
    const n = hash(p.hero || p.key);
    const box = el('span',null,'crest '+kinds[n % kinds.length]);
    box.append(icon('crest-'+((n >>> 5) % 4),'avatar'));
    return box;
  }
  // Pictograms are navigation aids. The item name, ID and stack values are evidence.
  function itemIcon(name) {
    const tests = [
      [/boots|treads|chargers/i,'boots','sky'], [/bow|shooter|trigger|salvo/i,'bow','amber'],
      [/blade|sword|shiv|breaking|sins|steel|saw|needle|point/i,'blade','rose'],
      [/flask|potion|infusion|battery/i,'flask','mint'],
      [/shield|armor|aegis|jacket|block|pauldron|plates|crucible|husk/i,'shield','mint'],
      [/crystal|prism|spell|myth|frost|shard|glass|eye|aftershock/i,'crystal','indigo']
    ];
    const [,shape,base] = tests.find(([re])=>re.test(name)) || [null,'disc',kinds[hash(name)%6]];
    const color = hash(name)%3 === 0 ? kinds[(kinds.indexOf(base)+1)%6] : base;
    const slot = el('span',null,'slot '+color);
    slot.append(icon('gear-'+shape,'gear'));
    return slot;
  }
  function inventory(p, detailed) {
    const box = el('span',null,detailed?'inventory':'slots');
    if (p.items == null || !p.items.length) {
      box.textContent = p.items == null ? '—' : '보유 없음';
      return box;
    }
    const names = [];
    for (const item of p.items) {
      const label = item.name || '아이템 #'+item.definition_id;
      for (const q of item.quantities) {
        const name = label+(q === 1 ? '' : ' ×'+q);
        const slot = itemIcon(label);
        const part = el('span',null,'owned');
        slot.title = name;
        part.append(slot);
        if (detailed) part.append(el('span',name));
        else if (q !== 1) slot.append(el('small',String(q)));
        names.push(name);
        box.append(part);
      }
    }
    if (!detailed) box.setAttribute('aria-label',names.join(', '));
    return box;
  }

  let size = '', query = '', shown = [], game = null, player = null;
  let currentMoment, expanded = null;
  const marked = p => !!query && normalize(title(p)).includes(query);
  const hasSide = g => g.stage === 'final' && g.screen_winner_basis === 'documented_screen_side'
    && [1,2].includes(g.screen_winner_team);
  const sideText = g => hasSide(g) ? '승리 진영 표기 · '+g.screen_winner_team+'팀' : '승리 진영 미확정';
  const stamp = g => Number.isFinite(g.at.projected_game_time) ? ['추정',g.at.projected_game_time] : ['기록',g.at.record_time];
  const filter = g => (!size || g.size === Number(size)) && (!$('stage').value || g.stage === $('stage').value)
    && (!$('evidence').value || hasSide(g) === ($('evidence').value === 'known')) && (!query || g.players.some(marked));
  function row(g) {
    const b = makeButton(null,'result',()=>openGame(g,true));
    b.dataset.match = g.id;
    const top = el('span',null,'line'), desc = el('span',null,'line');
    const [label,value] = stamp(g);
    const left = el('span',null,'match-mode');
    left.append(el('b',g.size+'v'+g.size),el('span',stages[g.stage]),el('small',g.id));
    const time = el('span',null,'match-time');
    time.append(icon('i-clock'),label+' '+clock(value));
    top.append(left,time);
    const scores = el('span',null,'compact-score');
    scores.append(icon('i-swords'),el('b',num(g.teams[0].metrics.kills),'one'),el('i','·'),
                  el('b',num(g.teams[1].metrics.kills),'two'));
    const summary = el('span',sideText(g),hasSide(g)?'verified':'pending');
    desc.append(scores,summary,icon('i-next'));
    b.append(top,desc);
    if (g.status === 'partial') left.lastElementChild.append(' *');
    if (query) {
      const matched = g.players.filter(marked);
      for (const p of matched) {
        const line = el('span',null,'found');
        const m = p.metrics;
        line.append(el('bdi',title(p)),el('small',p.team+'팀 · '+p.key),
          el('span',[m.kills,m.deaths,m.assists].map(num).join(' / '),'compact-kda'));
        b.append(line);
      }
    }
    if (g.status === 'partial') b.title = '일부 관측값 누락';
    b.setAttribute('aria-current',String(g === game));
    b.addEventListener('keydown',e=>{
      if (!['ArrowUp','ArrowDown','Home','End'].includes(e.key)) return;
      e.preventDefault();
      const dest = {ArrowUp:b.previousElementSibling,ArrowDown:b.nextElementSibling,
        Home:$('results').firstElementChild,End:$('results').lastElementChild}[e.key];
      dest?.focus();
    });
    return b;
  }
  function listMode(detail) {
    const small = mobile.matches;
    $('library').hidden = small && detail;
    $('detail').hidden = !game || (small && !detail);
    $('empty').hidden = !!shown.length;
    document.body.classList.toggle('inside',small && detail);
  }
  function openGame(g, activate) {
    game = g;
    player = g.players.find(marked) || g.players[0];
    for (const n of $('results').children) n.setAttribute('aria-current',String(n.dataset.match===g.id));
    listMode(activate);
    text('match-title',g.id+'　'+g.size+'v'+g.size);
    text('stage-label',(demo?'합성 · ':'')+stages[g.stage]);
    $('partial').hidden = g.status !== 'partial';
    text('certainty',sideText(g));
    $('basis').classList.toggle('verified',hasSide(g));
    score();
    roster();
    choose(player,false);
    if (activate) {
      const dest = mobile.matches?$('back'):$('match-title');
      dest.focus({preventScroll:true});
      if (mobile.matches || dest.getBoundingClientRect().top < 0) $('detail').scrollIntoView({block:'start'});
    }
  }
  function refresh() {
    query = normalize($('query').value);
    $('clear').hidden = !$('query').value;
    $('slash').hidden = !$('clear').hidden;
    shown = data.games.filter(filter);
    text('count',shown.length);
    $('results').replaceChildren(...shown.map(row));
    $('results').scrollTop = 0;
    const hits = shown.reduce((n,g)=>n+g.players.filter(marked).length,0);
    text('live',shown.length+'경기'+(query?' · 일치한 선수 '+hits+'행':''));
    if (shown.length) openGame(shown[0],false);
    else {
      game = player = null;
      listMode(false);
      text('empty-title',data.games.length?'조건에 맞는 경기가 없습니다':'표시할 경기가 없습니다');
      text('empty-note',data.games.length?'표시명을 줄이거나 필터를 바꿔 보세요.':'입력 내역에서 제외 사유를 확인하세요.');
      $('again').hidden = !data.games.length;
    }
  }
  function setSize(key) {
    size = key;
    for (const n of document.querySelectorAll('[data-size]')) n.setAttribute('aria-pressed',String(n.dataset.size===size));
    refresh();
  }
  function reset() {
    $('stage').value = $('evidence').value = $('query').value = '';
    setSize('');
    $('query').focus();
  }
  function score() {
    const side = (team, cls)=>{
      const box = el('div',null,'team-score '+cls);
      const k = el('span',null,'kills');
      k.append(el('small',team.team+'팀'),el('strong',num(team.metrics.kills)),el('small','킬'));
      const gold = el('span',null,'gold');
      gold.append(icon('i-gold'),num(team.metrics.net_worth),' G');
      box.append(k,gold);
      return box;
    };
    const [label,t] = stamp(game);
    const center = el('div',null,'game-time');
    center.append(el('small',label === '추정' ? '추정 경기 시각':'기록 시각'),el('strong',clock(t)));
    $('score').replaceChildren(side(game.teams[0],'one'),center,side(game.teams[1],'two'));
  }
  function rowFor(p) {
    return Array.from($('table').querySelectorAll('.person')).find(r=>r.dataset.key===p.key);
  }
  function roster() {
    $('table').replaceChildren();
    for (const team of game.teams) {
      const members = game.players.filter(p=>p.team===team.team);
      const wrap = el('section',null,'roster '+(team.team===1?'one':'two'));
      const head = el('div',null,'fields');
      head.append(el('h3',team.team+'팀'),el('span','K / D / A'),el('span','CS'),el('span','누적 골드'),
        el('span','보유 아이템'),el('span',''));
      wrap.append(head);
      for (const p of members) {
        const m = p.metrics;
        const b = makeButton(null,'person',()=>choose(p,true));
        b.dataset.key = p.key;
        b.setAttribute('aria-expanded','false');
        const who = el('span',null,'identity');
        const label = el('span',null,'ident-text');
        const name = el('bdi',title(p));
        const subtitle = (p.hero || '영웅 미확인') + (p.display_name?' · '+p.key:'');
        label.append(name,el('small',subtitle));
        who.append(crest(p),label);
        const kda = el('span',null,'kda');
        kda.append(el('b',num(m.kills)),el('i','/'),el('b',num(m.deaths)),el('i','/'),el('b',num(m.assists)));
        const cs = el('span',num(m.minion_kills),'cs');
        const gold = el('span',num(m.net_worth),'wealth');
        gold.prepend(icon('i-gold'));
        const bag = inventory(p,false);
        if (p.item_state === 'edge') bag.append(el('small','*','edge'));
        b.append(who,kda,cs,gold,bag,icon('i-next'));
        b.classList.toggle('hit',marked(p));
        b.setAttribute('aria-label',[team.team+'팀',title(p),subtitle,
          '킬 '+num(m.kills),'데스 '+num(m.deaths),'어시스트 '+num(m.assists),
          'CS '+num(m.minion_kills),'누적 골드 '+num(m.net_worth),'보유 '+num(m.slots)+'칸','선수 기록 펼치기'].join(', '));
        wrap.append(b);
      }
      $('table').append(wrap);
    }
  }
  function choose(p, toggle) {
    const close = toggle && expanded===p && player===p;
    player = p;
    expanded = toggle && !close ? p : null;
    $('inventory')?.remove();
    for (const b of $('table').querySelectorAll('.person')) {
      const active = b.dataset.key === p.key;
      b.setAttribute('aria-pressed',String(active));
      b.setAttribute('aria-expanded',String(active && !!expanded));
    }
    if (expanded) {
      const info = el('div',null,'player-info');
      info.id = 'inventory';
      const line = el('div',null,'bar');
      const owned = el('strong','보유 · '+num(p.metrics.slots)+'칸');
      owned.prepend(el('bdi',title(p)),'　');
      line.append(owned,
        makeButton('분석 시점 선택','jump-up',()=>{ $('moment').focus(); $('explorer').scrollIntoView({block:'center'}); }));
      info.append(line, inventory(p,true));
      const fields = {kills:'킬',deaths:'데스',assists:'어시스트',minion_kills:'CS',slots:'아이템 칸 수'};
      const observed = p.screen_fields.filter(k=>p.metrics[k]!=null).map(k=>fields[k]).filter(Boolean);
      const origin = demo ? '합성 대조 항목' : '입력값과 일치한 항목';
      info.append(el('p',observed.length?origin+'　'+observed.join(' · '):'입력값 대조 항목 없음'));
      if (p.item_state === 'edge') info.append(el('p','* 마지막 관측 뒤 보유 지속 여부는 확인되지 않았습니다.'));
      info.append(el('p','보유 수량은 구매·판매·사용 내역을 뜻하지 않습니다.'));
      rowFor(p).after(info);
    }
    const selected = el('bdi',title(p));
    const description = [p.display_name?p.key:null,p.hero||'영웅 미확인'].filter(Boolean).join(' · ');
    $('who').replaceChildren(selected,el('small',description));
    $('who').title = title(p)+' · '+description;
    $('moment').replaceChildren(...p.moments.map((m,i)=>new Option(
      m.kinds.map(k=>points[k]).join(' · ')+'　'+clock(m.record_time),String(i))));
    changeMoment();
    if (toggle) text('live',p.key+' 선택 · 분석 시점 '+p.moments.length+'개');
  }
  function changeMoment() {
    currentMoment = player.moments[Number($('moment').value)];
    const m = currentMoment;
    text('stamp','기록 '+clock(m.record_time)+'　·　추정 경기 시각 '+clock(m.projected_game_time)+'　·　tick '+m.tick);
    $('point-note').hidden = m.tick===game.at.tick;
    const links = $('actions');
    links.replaceChildren();
    if (mode === 'index') {
      links.append(el('small','목록 전용 · 원본 분석 페이지 없음'));
      return;
    }
    for (const view of ['timeline','flow','growth','items']) {
      const id = game.id;
      const key = player.key;
      if (!/^M[0-9]{3,}$/.test(id) || !/^P[1-9][0-9]?$/.test(key) || !Number.isSafeInteger(m.tick)) continue;
      const fragment = '#tick='+m.tick+'&player='+key+'&view='+view;
      const b = mode==='linked' ? el('a') : makeButton(null,'',()=>showReport(id,key,view,fragment));
      if (mode==='linked') {
        b.href = 'matches/'+id+'.html'+fragment;
        b.target = '_blank';
        b.rel = 'noopener noreferrer';
      }
      b.dataset.view = view;
      b.setAttribute('aria-label',sections[view]+' 열기 · '+key+' · tick '+m.tick);
      b.append(icon('i-'+view), sections[view]);
      links.append(b);
    }
  }

  let packed, objectURL, session = 0;
  const viewer = $('viewer');
  async function showReport(id,key,view,fragment) {
    const ticket = ++session;
    text('viewer-title',id+'　'+key+'　'+sections[view]);
    text('loading','기록을 여는 중입니다…');
    viewer.showModal();
    try {
      packed ||= JSON.parse($('history-pages').textContent);
      const raw = atob(packed.pages[id]);
      const compressed = Uint8Array.from(raw,c=>c.charCodeAt(0));
      const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'));
      const body = await new Response(stream).text();
      const page = new Blob([packed.shell[0],body,packed.shell[1]],{type:'text/html;charset=utf-8'});
      const sha = await crypto.subtle.digest('SHA-256',await page.arrayBuffer());
      const hex = Array.from(new Uint8Array(sha),n=>n.toString(16).padStart(2,'0')).join('');
      if (ticket!==session || !viewer.open) return;
      if (hex!==digests[id]) throw new Error('integrity');
      const frame = document.createElement('iframe');
      frame.title = sections[view];
      frame.sandbox = 'allow-scripts';
      objectURL = URL.createObjectURL(page);
      frame.src = objectURL+fragment;
      frame.addEventListener('load',()=>{ if (ticket===session) text('loading',''); });
      $('frame').replaceChildren(frame);
    } catch (e) {
      if (ticket===session) text('loading',e.message==='integrity'?'분석 파일의 무결성을 확인할 수 없습니다.':
        '이 환경에서 내장 분석을 열 수 없습니다. 최신 브라우저 또는 압축을 푼 ZIP의 index.html을 사용하세요.');
    }
  }
  viewer.addEventListener('close',()=>{
    ++session;
    $('frame').replaceChildren();
    if (objectURL) URL.revokeObjectURL(objectURL);
    objectURL = null;
  });
  for (const b of document.querySelectorAll('.close')) b.onclick = ()=>b.closest('dialog').close();

  const reasons = {
    same_recording:'동일한 조각 묶음',same_observations:'동일 관측',same_match:'동일 경기',
    missing_end:'종료 요청 누락',ambiguous_end:'종료 요청 모호',screen_mismatch:'화면 불일치',
    ambiguous_time:'시각 경계 또는 공백',unmapped_time:'경기 시각 환산 불가',replay_gap:'조각 누락',
    mixed_segments:'기록 혼합',screen_missing:'화면 누락',invalid_evidence:'관측값 오류',
    not_reviewed:'화면 대조 없음',replay_empty:'빈 조각',missing_start:'시작 조각 누락',
    conflicting_observations:'관측 근거 충돌',replay_malformed:'형식 오류',unresolved_roster:'명단 미확정'
  };
  function notes(heading, rows) {
    text('notes-title',heading);
    $('notes-body').replaceChildren(...rows.map(([k,v])=>{
      const p = el('section');
      p.append(el('h3',k),el('p',v));
      return p;
    }));
    $('notes').showModal();
  }
  $('help').onclick = ()=>notes('기록을 읽는 방법',[
    ['로컬 검색','이 파일에 포함된 경기만 검색합니다. 같은 표시명을 쓴 사람이나 이름을 바꾼 사람의 계정을 연결하지 않습니다. 선수 번호는 경기마다 새로 매깁니다.'],
    ['관측 시점','최종과 중간은 검토자가 지정한 화면의 종류입니다. 기록 끝은 종료 요청이 있는 원본의 마지막 관측입니다. 중간 화면 이후의 사건은 표시하지 않습니다.'],
    ['승리 진영','승리 진영은 최종 화면에 대해 검토자가 근거와 함께 입력한 값입니다. 킬과 골드의 우위로 승패를 정하지 않습니다. 실제 경기 날짜, 패치, 정확한 종료 및 서버 결과는 미확정입니다.'],
    ['선수 기록','선수 행을 선택해 아이템과 입력값 대조 항목을 펼칠 수 있습니다. 아이콘은 구분용 그림입니다. 아이템명과 수량을 확인하세요. *는 지속 여부가 미확정인 아이템입니다.'],
    ['골드와 시점 이동','누적 골드는 리플레이 자원 7의 관측값이며 결과 화면의 축약 수치와 다를 수 있습니다. 이동 시점은 기록 시각 기준입니다. 선택한 시점은 분석을 열 때 적용하고 명단은 원래 관측 시점으로 유지합니다.'],
    ['개인정보','전적과 선수 표시명이 포함된 파일은 개인용입니다. 검색어를 전송하거나 이 페이지의 저장소에 기록하지 않습니다.']
  ]);
  $('basis').onclick = ()=>{
    const at = game.at;
    const desc = [game.stage==='mid'?'중간 화면 요청 '+clock(game.requested_game_time):stages[game.stage],
      '기록 '+at.record_time.toFixed(3)+'초',
      at.projected_game_time==null?'추정 경기 시각 미확정':'추정 경기 시각 '+at.projected_game_time.toFixed(3)+'초',
      'tick '+at.tick].join(' · ');
    notes(game.id+' 근거',[
      ['관측 시점',desc],
      ['자료 출처',demo?'설명을 위해 만든 합성 기록입니다. 실제 대회나 선수에 대한 증거로 사용할 수 없습니다.':
        mode==='index'?'교체한 로컬 JSON의 표기입니다. 원본과 화면을 다시 검사하지 않았습니다.':
        game.stage==='recorded'?'로컬 리플레이의 기록 끝. 독립 화면 대조 없음.':'이미지 파일은 해시로 연결하고 검토자가 입력한 선수별 수치를 기록과 대조했습니다. 화면 내용과 판독의 독립성은 별도로 확인해야 합니다.'],
      ['화면 승리 진영',hasSide(game)?game.screen_winner_team+(demo?'팀 · 합성 예시':'팀 · 검토자 입력'):'승리 진영 미확정'],
      ['자료 상태','5초 초과 기록 공백 '+game.gaps+'곳. —는 관측 근거가 부족한 값이며 0으로 집계하지 않습니다. 경기 번호 옆 *는 일부 관측이 누락됐다는 뜻입니다.'],
      ['확정하지 않은 결과','실제 경기 날짜 · 버전 · 승자 · 서버 판정 · 정확한 종료 시각'],
      ['선수 식별','표시명과 P 번호는 이 경기에서만 유효합니다. 팀 번호는 진영의 색상이나 구단명이 아닙니다.']
    ]);
  };
  $('audit').onclick = ()=>{
    const c=data.counts;
    const items=data.inputs.filter(r=>r.status!=='included').map(r=>[r.id,
      (r.status==='partial'?'일부 누락 · 포함':r.status==='duplicate'?'중복 · 제외':'제외')+
      (r.reason?'　'+(reasons[r.reason] || '검증 조건 미충족'):'')+(r.copy_of?' → '+r.copy_of:'')]);
    notes('입력 내역', [['총 '+c.total+'개','포함 '+c.included+'경기 (일부 누락 '+c.partial+'건 포함) · 중복 '+c.duplicate+'건 · 제외 '+c.excluded+'건'],...items]);
  };
  $('query').oninput = e=>{ if (!e.isComposing) refresh(); };
  $('query').addEventListener('compositionend',refresh);
  $('stage').onchange = $('evidence').onchange = refresh;
  $('moment').onchange = changeMoment;
  $('reset').onclick = $('again').onclick = reset;
  $('clear').onclick = ()=>{ $('query').value=''; refresh(); $('query').focus(); };
  for (const b of document.querySelectorAll('[data-size]')) b.onclick = ()=>setSize(b.dataset.size);
  $('back').onclick = ()=>{
    listMode(false);
    Array.from($('results').children).find(n=>n.dataset.match===game.id)?.focus();
  };
  mobile.addEventListener('change',()=>listMode(false));
  document.addEventListener('keydown',e=>{
    if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return;
    if (e.target===$('query')) {
      if (e.key==='Enter' && shown.length) { e.preventDefault(); openGame(shown[0],true); }
      if (e.key==='ArrowDown' && shown.length) { e.preventDefault(); $('results').firstElementChild.focus(); }
    } else if (e.key==='/' && !e.target.matches('input,select,textarea')) {
      e.preventDefault();
      if (mobile.matches && !$('detail').hidden) listMode(false);
      $('query').focus(); $('query').select();
    } else if (e.key==='Escape' && mobile.matches && !$('detail').hidden) $('back').click();
  });
  const alias = data.name_mode==='aliases';
  text('privacy',demo?'합성 데이터 데모':alias?'로컬 · 별칭만':'로컬 · 개인용');
  text('search-help',alias?'경기별 선수 번호로 검색합니다. 같은 번호는 같은 계정을 뜻하지 않습니다.':
    '한 글자부터 검색할 수 있습니다. 같은 표시명도 경기별로 구분합니다.');
  if (alias) $('query').placeholder = '선수 번호로 검색 (P1)';
  text('audit-note','입력 내역　'+data.counts.included+' / '+data.counts.total+'경기');
  refresh();
  // @history:extension
})();
