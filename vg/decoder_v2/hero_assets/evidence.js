  const fixed = n => Number.isFinite(n)?n.toFixed(3)+'초':'—';
  const observedTime = at => '기록 '+fixed(at.record_time)+' · 추정 경기 '+fixed(at.projected_game_time);
  function jump(g,p,at,view,caption) {
    const id=g.id,key=p.key;
    if (!/^M[0-9]{3,}$/.test(id) || !/^P[1-9][0-9]?$/.test(key) ||
        !Number.isSafeInteger(at.tick) || at.tick<0 || at.tick>g.at.tick || !Object.hasOwn(sections,view)) {
      return el('span','이동 불가');
    }
    const fragment='#tick='+at.tick+'&player='+key+'&view='+view;
    const b=mode==='linked'?el('a',caption):makeButton(caption,'',()=>showReport(id,key,view,fragment));
    if (mode==='linked') {
      b.href='matches/'+id+'.html'+fragment;
      b.target='_blank';
      b.rel='noopener noreferrer';
    }
    b.dataset.jump=view;
    b.dataset.tick=String(at.tick);
    b.setAttribute('aria-label',id+' '+key+' '+caption+' · tick '+at.tick);
    b.title=observedTime(at)+' · tick '+at.tick;
    return b;
  }

  function evidenceAt(id,key) {
    const g=games.get(id), p=g.players.find(x=>x.key===key);
    const row={g,p,at:g.at,values:p,reason:null};
    const growth=pane==='growth';
    const mapped=pane==='items' && when.value!=='last';
    if (!growth && !mapped) return row;
    const sample=mapped?report.mapped[id][Number(when.value)]:report.windows[id][period];
    row.at=sample.at;
    row.reason=sample.reason;
    row.values=sample.players.find(x=>x.key===key);
    if (growth && sample.at) {
      row.team=sample.teams.find(t=>t.team===p.team);
      row.start=sample.start;
      row.seconds=sample.seconds;
    }
    return row;
  }
  function focusEvidence() {
    $('hh-proof-title').focus({preventScroll:true});
    $('hh-proof').scrollIntoView({block:'start'});
  }
  function evidenceRow({g,p,at,reason,values,team,start,seconds}) {
    const row=el('article',null,'hh-row');
    row.dataset.game=g.id;
    row.dataset.slot=p.key;
    const identity=makeButton(null,'hh-identity',()=>details(g,p));
    identity.append(el('strong',g.id+' · '+p.team+'팀 · '+p.key),el('bdi',title(p)),el('span','전적 보기 ›'));
    const card=el('div',null,'hh-observed');
    const links=el('div',null,'hh-links');
    if (!at) {
      card.append(el('b',blocked[reason]+' · 비교 보류'));
      row.append(identity,card);
      if (pane==='items') row.append(playerPath(g,p));
      return row;
    }
    const heading=el('div',null,'hh-line');
    const add=(name,v)=>heading.append(el('span',name+' '+v));
    if (pane==='summary') {
      const m=p.metrics;
      add('K/D/A',[m.kills,m.deaths,m.assists].map(num).join(' / '));
      add('CS',num(m.minion_kills));
      add('골드',num(m.net_worth));
      add('보유',num(m.slots)+'칸');
      links.append(jump(g,p,at,'timeline','타임라인'));
    } else if (pane==='growth') {
      const k=measure.value;
      const value=signed(k)?team[k]:values[k];
      add(names[k],formatValue(k,value));
      if (k.endsWith('_per_minute') && value!=null) {
        add('구간',fixed(seconds));
        links.append(jump(g,p,start,'growth','구간 시작'));
      }
      links.append(jump(g,p,at,signed(k)?'flow':'growth',signed(k)?'팀 격차':'성장 시점'));
    } else {
      const metrics=values.metrics || values;
      add('누적 골드',num(metrics.net_worth));
      add('CS',num(metrics.minion_kills));
      if (!validBag(values)) add('집계 제외',values.items==null?'미관측':'유지 미확인');
      card.append(inventory(values,true));
      if (values.since) links.append(jump(g,p,values.since,'items','구성 관측 시작'));
      links.append(jump(g,p,at,'items','보유 시점'));
    }
    card.prepend(heading);
    card.append(el('small',observedTime(at)+' · tick '+at.tick));
    row.append(identity,card,links);
    if (pane==='items') row.append(playerPath(g,p));
    return row;
  }
  function renderEvidence() {
    const pool=$('hh-pool');
    pool.replaceChildren();
    panels().forEach(h=>{
      const b=makeButton(label(h),'',()=>{
        evidenceHero=h;
        predicate=null;
        proofInput.value='';
        renderPanel(false);
        $('hh-pool').children[panels().indexOf(h)].focus();
      });
      active(b,h===evidenceHero);
      pool.append(b);
    });
    const q=normalize(proofInput.value);
    const found=evidenceHero.members.map(([id,key])=>evidenceAt(id,key)).filter(r=>
      (!q || [r.g.id,title(r.p),r.p.key].some(s=>normalize(s).includes(q))) &&
      (!predicate || predicate.test(r.values)));
    $('hh-remove').hidden=!predicate;
    if (predicate) text('hh-remove',predicate.title+'　×');
    const suffix=pane==='growth'?' · 기록 '+clock(report.rules.targets[period]):
      pane==='items'?' · '+when.selectedOptions[0].textContent:'';
    text('hh-proof-title',label(evidenceHero)+' 관측 근거'+suffix);
    text('hh-found',found.length+' / '+evidenceHero.rows+'행');
    itemTrack();
    const rows=$('hh-rows');
    rows.replaceChildren(...found.map(evidenceRow));
    if (!found.length) rows.append(el('p','일치하는 행이 없습니다. 검색어 또는 보유 조건을 지워 보세요.','hh-note'));
    text('hh-how','행 검색은 위 집계에 영향을 주지 않습니다. '+
      (pane==='items'?'구성 관측 시작은 현재 구성이 처음 보인 기록 시점입니다. 구매·판매·사용은 확인할 수 없습니다. ':
      pane==='growth'?'시점 버튼에서 기록 tick을 확인하세요. 같은 팀의 격차는 선수별로 반복 표시해도 집계는 한 번입니다. ':'')+
      '전적 보기는 해당 녹화본의 원래 관측 경계를 엽니다.');
  }

  async function startHeroPanel() {
    const raw=JSON.parse($('hero-data').textContent);
    if (mode==='embedded') {
      const payload=Uint8Array.from(atob(raw),c=>c.charCodeAt(0));
      const stream=new Blob([payload]).stream().pipeThrough(new DecompressionStream('gzip'));
      report=await new Response(stream).json();
    } else report=raw;
    if (report.schema_version!=='decoder_v2.hero_observations.v1') throw new Error('schema');
    if (alias) proofInput.placeholder='선수 번호 또는 경기 번호';
    wire();
    app.dataset.ready='true';
  }
  startHeroPanel().catch(()=>{
    switchPage(false);
    $('hh-home').disabled=true;
    notes('영웅 분석을 열 수 없습니다',[['호환성','최신 브라우저를 사용하거나 ZIP을 풀고 index.html을 열어 주세요.']]);
  });
