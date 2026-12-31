  const games = new Map(data.games.map(g => [g.id, g]));
  const app = $('hh-app');
  const sizeButtons = $('hh-sizes');
  const stageSelect = $('hh-stage'), modeSelect = $('hh-mode'), patchSelect = $('hh-patch');
  const picker = $('hh-pick'), queryHero = $('hh-query'), compare = $('hh-compare');
  const center = $('hh-center'), measure = $('hh-measure'), bags = $('hh-bags'), when = $('hh-when');
  const proofInput = $('hh-person');
  const names = {
    kills:'킬', deaths:'데스', assists:'어시스트', minion_kills:'CS', net_worth:'누적 골드',
    slots:'보유 칸', gold_per_minute:'골드 증가 / 분', cs_per_minute:'CS 증가 / 분',
    gold_gap:'팀 골드 격차', kill_gap:'팀 킬 격차'
  };
  const blocked = {unmapped:'시계 미확인', outside:'범위 밖', gap:'시각 공백', ambiguous:'시각 중첩'};
  const label = h => h.ko || h.hero;
  const fullName = h => h.ko ? h.ko+' · '+h.hero : h.hero;
  const legend = (h, index) => el('span',label(h),'hh-label '+(index?'violet':'teal'));
  const cohortMode = id => {
    const items = {GameMode_HF_Ranked:'3v3 랭크',GameMode_5v5_Ranked:'5v5 랭크'};
    return items[id] || id || '모드 미확인';
  };
  const versionText = c => c.patch ? '패치 '+c.patch+' · 화면 표기' :
    c.version ? '패치 미상 · 버전 '+c.version : '패치 미상';
  const warn = (s) => text('hh-live',s);
  const active = (b,v) => b.setAttribute('aria-pressed',String(v));
  const configure = (node, options, chosen) => {
    node.replaceChildren(...options.map(([k,t])=>new Option(t,String(k))));
    if (chosen!==undefined) node.value = String(chosen);
    if (node.selectedIndex < 0 && options.length) node.selectedIndex = 0;
  };
  let report, cohort, primary, secondary, evidenceHero, predicate;
  let pane='summary', period=2, selectedSize, results;
  const panels = () => [primary,secondary].filter(Boolean);
  const isHero = () => document.body.dataset.section==='heroes';
  const oldHelp = $('help').onclick;

  function guide() {
    const c = data.counts;
    notes('무엇을 집계했나요?',[
      ['비교 단위', '입력 '+c.total+'개 중 '+report.eligible+'개 포함 · 일부 누락 '+c.partial+
        '개 포함 · 중복 '+c.duplicate+'개 · 제외 '+c.excluded+'개. 같은 내용·화면·경기의 대표 녹화본만 사용하고, 동일성 충돌은 보류합니다. 실제 고유 경기 수는 미확정입니다.'],
      ['등장 분모', '등장이 확인된 녹화본과 명단에서 부재를 확인한 녹화본을 셉니다. 해당 영웅이 없고 영웅 미상 칸이 남은 녹화본은 분모에서 뺍니다. 한 팀에 여러 번 등장하면 선수는 여러 행, 팀은 한 번입니다. 양 팀에 등장하면 두 팀, 녹화본은 한 번입니다.'],
      ['표본 구분', '팀 인원·기록 모드·화면 단계·명시 버전·패치별로 분리합니다. 패치는 같은 대조 화면에 표시된 패치라는 별도 검토 기록이 필요합니다. 미상 집합에는 여러 버전이 섞일 수 있습니다.'],
      ['관측 수치','선수 행별로 측정한 값만 사용합니다. —는 누락, 0은 관측된 0입니다. 대조는 검토자 입력과 기록이 일치한 행 수입니다. 이미지 내용은 자동 판독하지 않습니다. 영웅명은 리플레이 명단과 카탈로그에서 가져옵니다. 골드는 자원 7의 누적값입니다.'],
      ['보유 조합', '경기 시각은 매핑된 시계에서 선택 시각 이하의 마지막 유효 tick입니다. 양옆의 공백과 역행에 걸리면 보류합니다. 마지막 관측은 녹화본마다 시점이 다릅니다. 해당 tick까지 같은 구성이 기록 시각 2초 이상 유지된 행만 셉니다. 보유 상태로 구매 시각·효과·시너지를 추정하지 않습니다.'],
      ['성장과 격차', '기록 시각 기준입니다. 직전 60초 경계 이하의 마지막 tick부터 실제 기록 초로 나눈 분당 변화입니다. 5초 초과 공백, 값 초기화, 미관측은 이어 붙이지 않습니다. 팀 격차는 해당 팀 합계에서 상대 팀 합계를 뺀 값입니다.'],
      ['한계', '다른 시점의 표본 구성이 달라질 수 있습니다. 반복 등장한 팀·선수의 관측은 독립적이지 않습니다. 표시명으로 계정을 연결하지 않습니다. 화면 진영은 서버 인증이 아니며 승률을 계산하지 않습니다.']
    ]);
  }

  function switchPage(heroes) {
    document.body.dataset.section=heroes?'heroes':'history';
    document.body.classList.remove('inside');
    document.title=(heroes?'영웅 분석':'전적 검색')+' · VGR';
    $('help').onclick=heroes?guide:oldHelp;
    active($('hh-home'),heroes);
    active($('hh-history'),!heroes);
    if (!heroes) listMode(false);
    window.scrollTo(0,0);
  }

  function details(g,p) {
    switchPage(false);
    $('query').value=$('stage').value=$('evidence').value='';
    setSize('');
    openGame(g,true);
    choose(p,true);
    if (!mobile.matches) rowFor(p).focus();
  }

  function fromSearch() {
    const c=report.cohorts.find(x=>x.ids.includes(game?.id));
    const h=c?.heroes.find(x=>x.hero===player?.hero);
    if (!h) {
      notes('영웅 근거 부족',[['비교 보류','이 선수의 영웅을 확인할 수 없습니다.']]);
      return;
    }
    switchPage(true);
    selectGroup(c,h);
    $('hh-title').focus();
  }

  function selectGroup(c, preferred) {
    selectedSize=c.size;
    const sizes=report.cohorts.filter(x=>x.size===selectedSize);
    for (const b of sizeButtons.children) active(b,Number(b.value)===selectedSize);
    const stagesHere=[...new Set(sizes.map(x=>x.stage))];
    configure(stageSelect,stagesHere.map(k=>[k,stages[k]]),c.stage);
    const modes=[...new Set(sizes.filter(x=>x.stage===c.stage).map(x=>x.mode))];
    configure(modeSelect,modes.map(k=>[k,cohortMode(k)]),c.mode);
    const available=sizes.filter(x=>x.stage===c.stage && x.mode===c.mode);
    configure(patchSelect,available.map(x=>[report.cohorts.indexOf(x),versionText(x)]),report.cohorts.indexOf(c));
    cohort=c;
    const count=cohort.recordings;
    const known=cohort.rows-cohort.unknown_heroes;
    text('hh-context',count+'개 녹화본  ·  '+cohort.heroes.length+'종  ·  영웅 확인 '+known+'/'+cohort.rows+'행');
    text('hh-audit','전체 '+data.counts.total+'개 중 포함 '+report.eligible+'개　입력 내역 ›');
    text('hh-scope',stages[c.stage]+' · '+versionText(c)+' · 일부 누락 '+c.partial+'/'+count+
      '개 · 승리 진영 표기 '+c.screen_sides+'/'+count+'개 · 명단 전체 확인 '+c.complete_rosters+'/'+count+'개');
    queryHero.value='';
    primary=preferred || cohort.heroes.find(h=>h.hero===primary?.hero) || cohort.heroes[0];
    secondary=undefined;
    filterHeroes();
  }

  function filterHeroes() {
    const q=normalize(queryHero.value);
    results=cohort.heroes.filter(h=>normalize(fullName(h)).includes(q));
    text('hh-count',results.length+' / '+cohort.heroes.length);
    configure(picker,results.map(h=>[h.hero,fullName(h)+'　'+h.recordings+'/'+h.presence_denominator]),
              primary?.hero);
    picker.hidden=!results.length;
    $('hh-none').hidden=!!results.length;
    $('hh-analysis').hidden=!results.length;
    const list=$('hh-list');
    list.replaceChildren();
    if (!results.length) {
      text('hh-none-title',q?'일치하는 영웅이 없습니다':'확인된 영웅이 없습니다');
      text('hh-none-note',q?'영웅 이름을 짧게 입력해 보세요.':'명단을 확인할 수 있는 다른 표본을 선택하세요.');
      $('hh-clear').hidden=!q;
      warn($('hh-none-title').textContent);
      return;
    }
    for (const h of results) {
      const b=makeButton(null,'hh-option',()=>selectHero(h));
      const desc=el('span');
      desc.append(el('strong',label(h)),el('small',h.ko?h.hero:h.rows+'행'));
      b.append(crest(h),desc,el('span',h.recordings+' / '+h.presence_denominator,'hh-incidence'));
      b.dataset.hero=h.hero;
      b.addEventListener('keydown',e=>{
        const next={ArrowDown:b.nextElementSibling, ArrowUp:b.previousElementSibling,
                    Home:list.firstElementChild,End:list.lastElementChild}[e.key];
        if (next) {e.preventDefault();next.focus();}
      });
      list.append(b);
    }
    selectHero(results.includes(primary)?primary:results[0]);
  }

  function selectHero(h) {
    if (secondary===h) secondary=primary;
    primary=h;
    picker.value=h.hero;
    const choices=cohort.heroes.filter(x=>x!==primary);
    if (secondary!==null && !choices.includes(secondary)) secondary=choices[0] || null;
    configure(compare,[['','비교 안 함'],...choices.map(x=>[x.hero,fullName(x)])],secondary?.hero||'');
    for (const b of $('hh-list').children) active(b,b.dataset.hero===h.hero);
    $('hh-emblem').replaceChildren(crest(h));
    $('hh-title').replaceChildren(el('span',label(h)),el('small',h.ko?h.hero:''));
    text('hh-occurs','등장 '+h.recordings+' / '+h.presence_denominator+'개 · '+h.rows+'행 · '+h.teams+'팀'+
      (h.unresolved?' · 부재 미확인 '+h.unresolved+'개':'')+
      (h.mirrors?' · 양쪽 등장 '+h.mirrors+'개':'')+(h.repeated_team_rows?' · 같은 팀 추가 '+h.repeated_team_rows+'행':''));
    warn(fullName(h)+' · '+h.rows+'행');
    renderPanel(true);
  }

  function wire() {
    $('hh-home').onclick=()=>switchPage(true);
    $('hh-history').onclick=()=>{switchPage(false);$('query').focus();};
    $('hh-audit').onclick=()=>$('audit').click();
    $('hh-guide').onclick=guide;
    reasons.unresolved_overlap='연장본 또는 같은 원본 여부 미확정';
    $('table').before(makeButton('선택한 선수의 영웅 분석 보기　›','hh-backlink',fromSearch));
    queryHero.oninput=e=>{if (!e.isComposing) filterHeroes();};
    queryHero.oncompositionend=filterHeroes;
    queryHero.onkeydown=e=>{
      if (!e.isComposing && ['Enter','ArrowDown'].includes(e.key) && results.length) {
        e.preventDefault();
        (mobile.matches?picker:$('hh-list').firstElementChild).focus();
      }
    };
    document.addEventListener('keydown',e=>{
      if (!isHero() || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return;
      if (e.key==='/' && !e.target.matches('input,select,textarea')) {
        e.preventDefault();e.stopPropagation();queryHero.focus();queryHero.select();
      } else if (e.key==='Escape') e.stopPropagation();
    },true);
    picker.onchange=()=>selectHero(results[picker.selectedIndex]);
    $('hh-clear').onclick=()=>{queryHero.value='';filterHeroes();queryHero.focus();};
    stageSelect.onchange=()=>selectGroup(report.cohorts.find(c=>c.size===selectedSize && c.stage===stageSelect.value));
    modeSelect.onchange=()=>selectGroup(report.cohorts.find(c=>c.size===selectedSize && c.stage===stageSelect.value && c.mode===modeSelect.value));
    patchSelect.onchange=()=>selectGroup(report.cohorts[Number(patchSelect.value)]);
    compare.onchange=()=>{
      secondary=cohort.heroes.find(h=>h.hero===compare.value) || null;
      renderPanel(true);
    };
    for (const b of $('hh-tabs').children) b.onclick=()=>{pane=b.dataset.pane;renderPanel(true);};
    configure(measure,['net_worth','minion_kills','gold_per_minute','cs_per_minute','gold_gap','kill_gap'].map(k=>[k,names[k]]));
    configure(when,[...report.rules.item_targets.map((time,i)=>[i,'추정 경기 '+clock(time)]),['last','마지막 관측']],1);
    for (const select of [bags,when,measure,center]) select.onchange=()=>renderPanel(select===bags);
    proofInput.oninput=e=>{if(!e.isComposing) renderEvidence();};
    proofInput.oncompositionend=renderEvidence;
    $('hh-remove').onclick=()=>{predicate=null;renderPanel(false);proofInput.focus();};
    switchPage(true);
    if (!report.cohorts.length) {
      $('hh-blank').hidden=false;
      $('hh-board').hidden=$('hh-filters').hidden=true;
      text('hh-context','관측 가능한 녹화본이 없습니다.');
      text('hh-audit','입력 내역 ›');
      return;
    }
    for (const size of [5,3]) {
      const choices=report.cohorts.filter(c=>c.size===size);
      const b=makeButton(size+'v'+size,'',()=>selectGroup(choices.find(c=>c.stage===cohort.stage)||choices[0]));
      b.value=String(size);
      b.disabled=!choices.length;
      sizeButtons.append(b);
    }
    selectGroup(report.cohorts[0]);
  }
