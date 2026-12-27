'use strict';
// Pure data model. Stamps are labels, never the iteration order.
function readIndex(d) {
  const {summary:s,groups,refs,rows,parts,codes,breaks} = d;
  const n = codes.length;
  if (!n || n !== s.records || !groups.length) throw Error('invalid directory');
  const offsets = new Float64Array(n);
  const jumps = new Map(), cuts = [], snapshots = [];
  const spans = {record:new Map(), projected:new Map()};
  const valid = parts.filter(p => p.stop > p.start);
  const bySection = new Map(valid.map((v,i) => [v.section, i]));
  for (const p of valid) {
    let offset=0;
    for (let i=p.start; i<p.stop; i++) {
      offsets[i]=offset;
      offset+=s.variants[codes[i]].width + 10;
    }
    if (offset!==p.framed) throw Error('bad frame total');
  }
  for (let g=0;g<groups.length;g++) {
    for (const axis of ['record','projected']) {
      const value=groups[g][axis==='record'?2:3];
      if (value===null) continue;
      const sec=Math.floor(value), bins=spans[axis];
      if (!bins.has(sec)) bins.set(sec,[]);
      const runs=bins.get(sec), last=runs[runs.length-1];
      if (last && last[1]===g) last[1]++;
      else runs.push([g,g+1]);
    }
  }
  function resetLocal(m) {
    for (const key of m.keys()) if (typeof key==='number'||key.endsWith('.header_primary')||key.endsWith('.pool_candidate')) m.delete(key);
  }
  function apply(m,i) {
    if (rows[i]) for (const key of Object.keys(rows[i])) m.set(key,i);
    const ref=refs[i];
    if (!ref) return;
    const [role,first]=ref;
    if (first!==null) {
      if (role==='register'||role==='signal') m.set(first,i);
      if (role==='remove_request'||role==='reused') m.delete(first);
    }
  }
  const current=new Map();
  for (let i=0;i<n;i++) {
    if (breaks[i]==='gap') current.clear();
    else if (breaks[i]==='section') resetLocal(current);
    else if (breaks[i]==='pool_cut') {
      for (const k of current.keys()) if(typeof k==='string'&&k.endsWith('.pool_candidate')) current.delete(k);
    }
    if (i%512===0||breaks[i]) {
      cuts.push(i);
      snapshots.push(new Map(current));
    }
    apply(current,i);
    if (rows[i]) for (const key of Object.keys(rows[i])) {
      if (!jumps.has(key)) jumps.set(key,[]);
      jumps.get(key).push(i);
    }
  }
  function upper(arr,key,k) {
    let lo=0,hi=arr.length;
    while(lo<hi) {
      const mid=lo+Math.floor((hi-lo)/2);
      if ((k ? arr[mid][0] : arr[mid])<=key) lo=mid+1;
      else hi=mid;
    }
    return lo;
  }
  function bounds(i) {
    if (!Number.isSafeInteger(i)||i<0||i>=n) throw Error('outside recording');
  }
  function state(i,before=false) {
    bounds(i);
    const at=upper(cuts,i)-1, m=new Map(snapshots[at]);
    for (let j=cuts[at]; j<i+(before?0:1); j++) apply(m,j);
    return m;
  }
  function group(g) {
    if (!Number.isSafeInteger(g)||g<0||g>=groups.length) return null;
    const [first,section,r,p]=groups[g],end=g+1<groups.length ? groups[g+1][0]:n;
    return {g,first,end,section,r,p,part:bySection.get(section)};
  }
  function locate(i) {
    bounds(i);
    const t=group(upper(groups,i,1)-1);
    return {...t,i,tie:i-t.first,offset:offsets[i],form:s.variants[codes[i]],index:i-valid[t.part].start};
  }
  function step(i,kind,by) {
    if (!Number.isSafeInteger(by)) return null;
    const pos=locate(i);
    if (!by) return i;
    if (kind==='row') return i+by<0||i+by>=n ? null : i+by;
    if (kind==='tick') return group(pos.g+by)?.first??null;
    if (kind==='part') return valid[pos.part+by]?.start??null;
    return null;
  }
  function windowAt(axis,sec) {
    const runs=(spans[axis].get(sec)||[]).map(([a,b])=>[a,b,groups[a][0],b<groups.length?groups[b][0]:n]);
    let reasons=[],carry=null,prefixes=null;
    if (axis==='projected') {
      if (d.guards[sec]) [reasons,carry,prefixes]=d.guards[sec];
      else reasons=s.hud_blockers.length?s.hud_blockers:['no_tick'];
    } else if (!runs.length) reasons=['no_tick'];
    return {axis,second:sec,runs,reasons,carry,prefixes,
            groups:runs.reduce((n,r)=>n+r[1]-r[0],0),
            records:runs.reduce((n,r)=>n+r[3]-r[2],0)};
  }
  function find(i,mode,variant) {
    if (variant!=='all'&&codes[i]!==+variant) return false;
    if (mode==='observed') return !!rows[i];
    if (mode==='changed') return !!rows[i] && Object.values(rows[i]).some(v=>v[3]==='changed');
    if (mode==='registrations') return !!refs[i] && !['signal','pair'].includes(refs[i][0]);
    if (mode==='tags') return !!d.tags[i];
    if (mode==='pools') return !!rows[i] && Object.keys(rows[i]).some(k=>k.endsWith('.pool_candidate'));
    if (mode==='short') return !!d.short[i];
    if (mode==='checks') return !!d.checks[i];
    if (mode==='triple') return !!d.samples[i]?.triple;
    if (mode==='grant') return !!d.samples[i]?.grant;
    if (mode==='opaque') return !s.variants[codes[i]].typed_fields;
    if (mode==='residual') return s.variants[codes[i]].residual_bytes>0;
    return true;
  }
  function links(i) {
    bounds(i);
    const ids=[...(refs[i]?.slice(1)||[]), ...(d.short[i]?.slice(1)||[])];
    for(const [, ,key] of d.tags[i]||[])ids.push(key);
    return [...new Set(ids.filter(n=>n!==null))];
  }
  function trace(origin) {
    const p=locate(origin);
    if(refs[origin]?.[0]!=='register')throw Error('not a registration');
    const out=[];
    for(let j=origin;j<valid[p.part].stop;j++)if(links(j).includes(origin))out.push(j);
    return out;
  }
  function address(axis,raw) {
    if(!/^\d+(:\d+)?$/.test(raw))return null;
    const [a,b]=raw.split(':');
    const index=b===undefined?0:Number(b);
    if(!Number.isSafeInteger(index))return null;
    if(axis==='part') {
      const p=valid[bySection.get(a)];
      return p&&index<p.stop-p.start ? p.start+index : null;
    }
    if(axis==='tick') {
      const g=group(Number(a));
      return g&&index<g.end-g.first ? g.first+index : null;
    }
    if(axis==='row'&&b===undefined&&Number(a)<n)return Number(a);
    return null;
  }
  return {locate,step,group,state,find,upper,windowAt,jumps,valid,bySection,address,links,trace};
}

const $=id=>document.getElementById(id);
const set=(id,v)=>{$(id).textContent=v};
const fmt=n=>n===null||n===undefined?'—':Number(n).toLocaleString('ko-KR',{maximumFractionDigits:7});
const pad=(v,n=2)=>String(v).padStart(n,'0');
function time(t,precise=true) {
  if (t===null||t===undefined) return '—';
  const abs=Math.abs(t), seconds=Math.floor(abs);
  return (t<0?'−':'')+pad(Math.floor(seconds/60))+':'+pad(seconds%60)+
         (precise?'.'+pad(Math.floor((abs-seconds)*1000),3):'');
}
const reasons={
  record_order:'기록 순서 확인 불가', roster:'명단 미확인', incomplete_header:'불완전한 헤더',
  mode_or_layout:'모드 또는 구성 불일치', unsupported_width:'지원하지 않는 길이',
  roster_conflict:'명단 충돌', uncorroborated_hero:'영웅 등록 미확인', actor_conflict:'개체 충돌',
  ambiguous_hero:'영웅 중복', removed_hero:'영웅 제거 요청', misplaced_short_spawn:'등록 위치 불일치',
  offset_change:'섹션 시계 차이 변경', projection_reversal:'투영 시각 역행',
  projection_jump:'투영 시각 공백', record_gap:'기록 공백', outside_coverage:'범위 밖',
  unmapped:'시간 대응 미지원', framing:'불완전한 행', missing_sections:'누락 섹션',
  unresolved_roster:'팀 구성 미확인', no_tick:'기록 그룹 없음', empty_prefix:'읽을 수 있는 행 없음',
  invalid_order_or_clock:'순서 또는 시계 확인 불가', record_reversal:'기록 시각 역행',
  ambiguous_order:'복수 구간', checkpoint_disagreement:'체크포인트 불일치', inventory_order:'슬롯 순서 차이',
  inventory_count:'슬롯 수 차이', inventory_entries:'아이템 관측 차이', unbased_operation:'기준값 없음',
};
const why=xs=>xs.map(x=>reasons[x]||x).join(' · ');
const fields={kills:'킬',deaths:'데스',assists:'어시스트',minion_kills:'CS',gold_balance:'보유 골드',
  net_worth:'누적 골드 후보',items:'관측 보유',level_candidate:'레벨 후보',header_primary:'헤더 체력 후보',pool_candidate:'자원 수치 후보'};
const roles={register:'등록 관측',signal:'상태 참조',pair:'두 참조',remove_request:'제거 요청',
  reused:'같은 번호 재등장 · 연결 보류',reserved:'예약 번호'};
const relations={baseline:'기준 관측',changed:'변경',unchanged:'재관측',candidate:'후보',
  unavailable:'보류',sample:'헤더 관측',computed:'계산 후보'};
function element(tag,text,css) {
  const e=document.createElement(tag);
  if(text!==undefined)e.textContent=text;
  if(css)e.className=css;
  return e;
}
function pair(parent,k,...values) {
  const row=element('div',undefined,'pairs'),v=element('span');
  v.append(...values);row.append(element('span',k),v);parent.append(row);
}
function startReader(data) {
  const api=readIndex(data), s=data.summary, last=s.records-1;
  const players=s.players;
  const focus=data.focus.windows||[];
  const point=focus.find(w=>w.runs.length);
  let i=data.focus.record ?? data.focus.registration ?? point?.runs[0][2] ?? 0;
  let scoped=[], cards=[], trace=data.focus.trace??[];
  let chosen=players[0]?.key, before=false, timer=null, hits=null;
  const moveKeys={prevSection:['part',-1],nextSection:['part',1],prevGroup:['tick',-1],nextGroup:['tick',1],
                  prevRow:['row',-1],nextRow:['row',1]};
  set('summary',fmt(s.sections)+' 섹션  ·  '+fmt(s.groups)+' 그룹  ·  '+fmt(s.records)+' 행');
  set('coverage','판독 프로필 '+s.profile+' · '+fmt(s.opcodes)+'개 코드, '+fmt(s.variants.length)+'개 코드·길이 조합. 현재 프로필에 판독 필드가 없는 행 '+
    fmt(s.opaque_records)+'개, 필드가 배정되지 않은 페이로드 '+fmt(s.residual_bytes)+'바이트, 프레임 밖 '+fmt(s.unframed)+'바이트.');
  if(data.verification && !s.state_blockers.length) {
    set('verified','순차 대조 완료 · '+fmt(data.verification.checked)+'행');
  }
  const warnings=[];
  if(s.state_blockers.length) warnings.push('기록 구조만 표시합니다. '+why(s.state_blockers));
  else if(s.hud_blockers.length)warnings.push('화면 대응 보류 · '+why(s.hud_blockers));
  if(s.reference_hold)warnings.push('개체 연결 보류 · '+why([s.reference_hold]));
  if(s.gaps.length)warnings.push('기록 공백 '+s.gaps.length+'곳');
  if(s.reversals)warnings.push('투영 시계 역행 '+s.reversals+'곳. 원본 순서를 유지합니다.');
  if(warnings.length){$('warning').hidden=false;set('warning',warnings.join(' · '))}
  for(const [a,b] of s.missing) pair($('issues'),'누락 섹션',a+'–'+b);
  for(const entry of s.incomplete) pair($('issues'),'섹션 '+entry.section,'+'+entry.offset+' · '+entry.reason);
  $('slider').max=last;
  for(const [v,f] of s.variants.entries()) {
    const o=element('option',f.opcode+' / '+f.width+' B  ·  '+fmt(f.count)+'행');
    o.value=v;$('variant').append(o);
  }
  function stop() {
    if(timer!==null)clearInterval(timer);
    timer=null;set('auto','자동 진행');$('auto').setAttribute('aria-pressed','false');
  }
  function go(n,manual=true) {
    if(manual)stop();
    if(n===null||n<0||n>last){stop();return}
    i=n; paint();
  }
  function button(label,action,tip,cls='link') {
    const b=element('button',label,cls);
    b.type='button';b.onclick=()=>{stop();action()};
    if(tip){b.title=tip;b.setAttribute('aria-label',tip)}
    return b;
  }
  function jump(n,label) {
    if(n===null||n===undefined)return element('span','연결 보류','muted');
    return button(label||'#'+n,()=>{before=false;go(n)},'행 '+n+' 직후 열기');
  }
  function showWindows(list) {
    const box=$('windows');box.replaceChildren();
    scoped=list.flatMap(w=>w.runs);
    cards=[];
    $('limit').disabled=!list.length;
    $('limit').checked=!!list.length;
    const count=list.reduce((v,w)=>v+w.records,0);
    const groups=list.reduce((v,w)=>v+w.groups,0);
    const status=list===focus&&data.focus.selected_coverage;
    set('selection', !list.length?'':('검색 구간 · '+fmt(groups)+'그룹 · '+fmt(count)+'행'+
      (status?' · '+fmt(status.framed_bytes)+' B · 판독 필드 없는 행 '+fmt(status.opaque_records)+'개':'') ) );
    $('restore').hidden=!focus.length||list===focus;
    for(const w of list) {
      const row=element('div',undefined,'window');
      row.append(element('strong',(w.axis==='projected'?'투영 ':'기록 ')+time(w.second,false)),
        element('span',fmt(w.groups)+'그룹 · '+fmt(w.records)+'행'));
      if(w.reasons.length) row.append(element('span','대응 보류 · '+why(w.reasons),'warn'));
      else if(w.prefixes!==null) row.append(element('span','검토할 순서 경계 '+fmt(w.prefixes)+'개','green'));
      if(w.carry!==null)row.append(jump(w.carry,'이월 #'+w.carry));
      for(const [a,b,l,r] of w.runs) {
        const block=element('span');
        block.append(jump(l,'첫 행 #'+l),' – ',jump(r-1,'끝 #'+(r-1)));row.append(block);
      }
      cards.push([row,w.runs]);box.append(row);
    }
    set('feedback',scoped.length?'행 범위를 선택해 둘러보세요. 첫 행이 화면 시점으로 확정되지는 않습니다.':
      (list.length?'해당 시각의 기록이 없습니다. 현재 행은 유지합니다.':''));
    filter();
  }
  function neighborhood(pos) {
    const strip=$('strip');
    for(const [row,runs] of cards)row.className='window'+(runs.some(r=>r[2]<=i&&i<r[3])?' inside':'');
    const size=globalThis.innerWidth<=540?5:globalThis.innerWidth<=740?7:13;
    const a=Math.max(0,Math.min(s.groups-size,pos.g-Math.floor(size/2)));
    const z=Math.min(a+size,s.groups);
    set('stripTitle','앞뒤 그룹 · #'+a+'–'+(z-1)+' · 현재 '+fmt(pos.end-pos.first)+'행');
    strip.replaceChildren();
    for(let g=a;g<z;g++) {
      const v=api.group(g);
      const tip='그룹 '+g+' · '+(v.end-v.first)+'행 · 기록 '+time(v.r)+' · 투영 '+time(v.p);
      const btn=button(g,()=>{go(v.first);$('strip').querySelector('[aria-pressed=true]')?.focus()},tip,
        data.breaks[v.first]?'edge':'');
      btn.setAttribute('aria-pressed',String(g===pos.g));
      btn.append(element('span',fmt(v.end-v.first)+'행'));
      strip.append(btn);
    }
  }
  function showResearch(pos) {
    const pane=$('research');
    pane.replaceChildren();
    const short=data.short[i], check=data.checks[i], sample=data.samples[i], tags=data.tags[i];
    if(!short&&!sample&&!check&&!tags)return;
    pane.append(element('h3','추가 단서'));
    const labels={single:'첫 등록만 관측',pair:'등록 두 개',sides:'진영 또는 중복 충돌',
      first:'초기 등록',reassigned:'조건부 재할당',sentinel:'예약값',missing:'미관측',multiple:'복수 후보 보류',equal:'두 참조 일치',different:'두 번째 불일치',
      unresolved:'등록 불명',width:'길이 미지원',flag:'구조 불일치',withheld:'보류',unbound:'등록 미확인',
      ambiguous:'태그 충돌',retired:'제거 요청 이후',first_kind:'첫 등록 형식 불일치'};
    if(tags) {
      for(const [offset,status,n] of tags){
        pair(pane,'태그 +'+offset,labels[status]||status,' ',n===null?'':jump(n));
      }
      pane.append(element('p','태그는 등장 행과 수치로 연결됩니다. 이동 및 실제 적중은 미확정입니다.'));
    }
    if(short) {
      const [status,x,y]=short;
      pair(pane,'압축 참조 후보',labels[status]||status);
      if(x!==null)pair(pane,'첫 등록',jump(x));
      if(y!==null)pair(pane,'둘째 등록',jump(y));
      if(status==='pair'&&(pos.end-1!==i||before)){
        pair(pane,'사후 대조',button('그룹 끝에서 보기',()=>{before=false;go(pos.end-1)}));
      }
      pane.append(element('p','등록 이후에 읽힌 숫자입니다. 실제 행동과 대상은 미확정입니다.'));
    }
    if(sample?.grant){
      const g=sample.grant;
      pair(pane,'성장 선택자',g.player+' · '+g.selector+' → 열 '+g.column);
      pair(pane,'앞선 헤더',jump(g.source));
      pane.append(element('p','선택자만 일치합니다. 스킬 사용이나 적용은 미확정입니다.'));
    }
    if(sample?.triple){
      pair(pane,'헤더 성분',sample.triple.player+' · '+sample.triple.components.map(fmt).join(' / '));
      pane.append(element('p','이 행의 수치입니다. 실제 위치와 이동은 미확정입니다.'));
    }
    if(check) {
      if(before)pane.append(element('p','행 직후를 선택하면 그룹의 사후 대조를 볼 수 있습니다.'));
      else for(const [seq,status,other] of check){
        pair(pane,'그룹 끝 대조',jump(seq),' · '+(labels[status]||status)+' ',other===null?'':jump(other));
      }
    }
  }
  function trail() {
    $('trail').hidden=!trace.length;
    if(!trace.length)return;
    const a=api.upper(trace,i-1), b=api.upper(trace,i);
    set('trailTitle','등록 #'+trace[0]+' · 관련 '+fmt(trace.length)+'행'+
        (a===b?' · 현재 행은 목록 밖':' · '+fmt(b)+'번째'));
    $('trailOrigin').onclick=()=>go(trace[0]);
    $('trailPrev').disabled=a===0;$('trailPrev').onclick=()=>go(trace[a-1]);
    $('trailNext').disabled=b===trace.length;$('trailNext').onclick=()=>go(trace[b]);
    $('trailClose').onclick=()=>{stop();trace=[];trail()};
  }
  function refDetails(pos, active) {
    const d=$('detail'), a=$('anchors'), b=$('relation');
    d.replaceChildren();a.replaceChildren();b.replaceChildren();
    const f=pos.form, part=api.valid[pos.part];
    set('op','0x'+f.opcode+' / '+f.width+' B');
    pair(d,'형식',f.kind||'미해독');
    pair(d,'섹션 내 행 · 바이트',pos.index+' · +'+pos.offset);
    if(part.file_start!==undefined) pair(d,'단일 파일 바이트',String(part.file_start+pos.offset));
    pair(d,'그룹 내 순번',pos.tie+' / '+(pos.end-pos.first-1)+' (0부터)');
    pair(d,'그룹 양끝',jump(pos.first),' – ',jump(pos.end-1));
    pair(d,'판독 필드 · 잔여',f.typed_fields+'개 · '+f.residual_bytes+' B');
    if(f.unparsed.length)pair(d,'페이로드 미해독',f.unparsed.map(r=>'['+r.join(', ')+')').join(' '));
    for(const [key,reason] of data.notes[i]||[])pair(d,fields[key]||key,why([reason]));
    if(data.breaks[i])d.append(element('p',data.breaks[i]==='gap'?'공백 뒤 새 기준이 필요합니다.':data.breaks[i]==='pool_cut'?'자원 계산의 근거가 끊겼습니다.':'새 섹션의 첫 행입니다.','warn'));
    const ref=data.refs[i];
    if(ref) {
      const [kind,x,y]=ref;
      pair(b,'관측',roles[kind]);
      if(kind==='register') {
        pair(b,'등록 위치',jump(i));
        if(f.opcode==='03f2')pair(b,'+112 앞선 참조',jump(y));
      } else {
        pair(b,'앞선 등록',jump(x));
        if(kind==='signal'||kind==='pair')pair(b,'두 번째 참조',jump(y));
      }
      if(x!==null&&active.has(x))pair(b,'등록 또는 최근 신호',jump(active.get(x)));
    } else if(!data.short[i]&&!data.tags[i])b.append(element('p','이 행에 연결된 등록 근거가 없습니다.'));
    const related=api.links(i);
    if(related.length) {
      pair(b,'관련 행 보기',...related.map(n=>button('등록 #'+n,()=>{
        trace=api.trace(n);trail();$('trailOrigin').focus();
      },'등록 #'+n+'의 같은 섹션 참조 목록 열기')));
    }
    let count=0;
    for(const k of active.keys()) if(typeof k==='number') count++;
    pair(b,'연결 가능한 등록',s.state_blockers.length||s.reference_hold?'보류':fmt(count));
    b.append(element('p','참조는 동일 섹션의 기록 관계입니다. 실제 소유자와 피해 관계는 미확정입니다.'));
    if(part.anchor)pair(a,'기록 → 투영',time(part.anchor[0])+' → '+time(part.anchor[1]));
    else a.append(element('p','시계 매핑을 보류합니다.','warn'));
    if(part.offset_step!==undefined)pair(a,'경계의 기준 변화',fmt(part.offset_step*1000)+' ms');
    if(part.hazards.length)a.append(element('p','섹션 시작 · '+why(part.hazards),'warn'));
    if(pos.p!==null){
      const g=api.windowAt('projected',Math.floor(pos.p));
      if(g.reasons.length)a.append(element('p','해당 초 대조 보류 · '+why(g.reasons),'warn'));
    }
    a.append(element('p','시각은 ms 아래를 잘라 표시합니다. 그룹은 원래 정밀도로 구분합니다.'));
  }

  function playerTable(active) {
    const table=$('roster'), detail=$('traits');
    table.replaceChildren();detail.replaceChildren();
    const changes=Object.entries(data.rows[i]||{});
    const edits=changes.map(([key,row])=>{
      const [p,f]=key.split('.');
      return p+' '+fields[f]+' '+(relations[row[3]]||row[3]);
    });
    set('editStatus',edits.length?'이 행 · '+edits.join('  /  '):
      (s.state_blockers.length?'선수 상태 보류':'이 행에 새 선수 관측 없음'));
    function read(k) {
      const seen=active.get(k);
      if(seen===undefined)return null;
      const [source,value,op,relation]=data.rows[seen][k];
      return {seen,source,value,op,relation};
    }
    function cell(key,field) {
      const r=read(key+'.'+field);
      if(!r)return element('span','—','muted');
      const tip=key+' '+fields[field]+' · 출처 #'+r.source+' · '+r.op+' · '+(relations[r.relation]||r.relation);
      return button(fmt(r.value),()=>{chosen=key;before=false;go(r.source)},tip,
        'link'+(r.source===i&&!before&&r.value!==null?' fresh':''));
    }
    for(const p of players){
      const k=p.key,row=element('tr',undefined,k===chosen?'active':'');
      const label=element('td');
      label.append(element('span','','lineage side'+p.team),button(k+' '+(p.hero||'미확인'),()=>{chosen=k;paint()}));
      row.append(label);
      const kda=element('td');
      kda.append(cell(k,'kills'),' / ',cell(k,'deaths'),' / ',cell(k,'assists'));row.append(kda);
      for(const f of ['minion_kills','gold_balance','net_worth','level_candidate']){
        const td=element('td');td.append(cell(k,f));row.append(td);
      }
      table.append(row);
    }
    if(!players.length){set('chosen','선수 연결 미확인');return}
    set('chosen',chosen+' 관측 근거');
    const items=read(chosen+'.items');
    const sample=read(chosen+'.header_primary');
    if(items?.value) {
      const names=items.value.map(v=>(v.name||'이름 미확인')+' ×'+v.quantity);
      pair(detail,'보유 목록',names.join(' · ')||'빈 목록');
    } else pair(detail,'보유 목록','미확인');
    if(sample?.value) {
      pair(detail,'헤더 체력 후보',fmt(sample.value[0])+' / '+fmt(sample.value[1]),' ',jump(sample.source));
    } else pair(detail,'헤더 체력 후보','미확인');
    if(s.profile==='combat'){
      const pool=read(chosen+'.pool_candidate');
      if(pool?.value){
        pair(detail,'계산 경로 · 체력 후보',fmt(pool.value[0])+' / '+fmt(pool.value[3]),' ',jump(pool.seen));
        pair(detail,'보조 수치 4 · 5',fmt(pool.value[1])+' · '+fmt(pool.value[2]));
      } else pair(detail,'계산 경로','보류');
    }
    detail.append(element('p','헤더에서 읽은 값과 이후 수치 계산을 구분합니다. 실제 체력·피해량·보호막·아이템 구매는 미확정입니다.'));
    for(const [key,name] of Object.entries(fields)) {
      const path=chosen+'.'+key,reading=read(path);
      const jumpRows=api.jumps.get(path)||[],idx=api.upper(jumpRows,i-(before?1:0));
      const cells=[];
      if(reading) {
        cells.push(element('span',(relations[reading.relation]||reading.relation)+' · '+reading.op+' ','muted'),jump(reading.source));
        if(reading.source!==reading.seen)cells.push(jump(reading.seen,(key==='pool_candidate'?'입력 #':'연결 #')+reading.seen));
      } else cells.push('미확인');
      const prior=api.upper(jumpRows,i-1)-1;
      if(prior>=0&&(!reading||reading.seen!==jumpRows[prior]))cells.push(jump(jumpRows[prior],'이전'));
      if(idx<jumpRows.length)cells.push(jump(jumpRows[idx],jumpRows[idx]===i?'이 행':'다음'));
      pair(detail,name,...cells);
    }
  }
  function filter() {
    stop();
    const variant=$('variant').value, scope=$('query').value;
    hits=null;
    if(variant!=='all'||scope!=='all'||$('limit').checked){
      hits=[];
      const spans=$('limit').checked?scoped.slice().sort((a,b)=>a[2]-b[2]):[[0,0,0,last+1]];
      for(const [,,lo,hi] of spans)for(let n=lo;n<hi;n++) if(api.find(n,scope,variant))hits.push(n);
    }
    paint();
  }
  function listing() {
    const box=$('rows'),count=hits?hits.length:last+1;
    const lower=hits?api.upper(hits,i-1):i,upper=hits?api.upper(hits,i):i+1;
    const first=Math.max(0,Math.min(count-9,lower-4));
    box.replaceChildren();set('found',fmt(count)+'행'+(lower===upper?' · 현재 행은 필터 밖':''));
    $('firstHit').disabled=$('lastHit').disabled=!count;
    $('firstHit').onclick=()=>go(hits?hits[0]:0);
    $('lastHit').onclick=()=>go(hits?hits[count-1]:last);
    $('prevHit').disabled=lower===0;$('nextHit').disabled=upper>=count;
    $('prevHit').onclick=()=>go(hits?hits[lower-1]:i-1);
    $('nextHit').onclick=()=>go(hits?hits[upper]:i+1);
    for(let k=first;k<Math.min(first+9,count);k++){
      const n=hits?hits[k]:k,pos=api.locate(n),f=pos.form;
      const tr=element('tr',undefined,n===i?'active':'');
      const cell=element('td');cell.append(jump(n));
      const detail=data.rows[n]?Object.keys(data.rows[n]).map(x=>x.split('.')[0]):[];
      const aliases=[...new Set(detail)];
      tr.append(cell,element('td',pos.g+' · '+pos.tie),element('td',time(pos.r)),element('td',time(pos.p)),
        element('td',f.opcode+' / '+f.width),element('td',(f.kind||'미해독')+(aliases.length?' · '+aliases.join(', '):'')));
      box.append(tr);
    }
    if(!count){
      const tr=element('tr'),td=element('td','조건에 맞는 행이 없습니다. 코드나 범위를 바꿔 보세요.');
      td.colSpan=6;tr.append(td);box.append(tr);
    }
  }
  function paint() {
    const pos=api.locate(i), active=api.state(i,before);
    $('slider').value=i;set('fraction',(100*i/Math.max(1,last)).toFixed(2)+'%');
    set('record',time(pos.r));set('projected',time(pos.p));set('section',pos.section);
    set('group',fmt(pos.g));set('position',fmt(i));
    $('record').title=String(pos.r); $('projected').title=String(pos.p??'미확인');
    $('before').setAttribute('aria-pressed',String(before));
    $('after').setAttribute('aria-pressed',String(!before));
    for (const [name,[key,dir]] of Object.entries(moveKeys))$(name).disabled=api.step(i,key,dir)===null;
    trail();playerTable(active);refDetails(pos,active);showResearch(pos);neighborhood(pos);listing();
  }
  function seek(event) {
    event.preventDefault();stop();
    const raw=$('target').value.trim(),axis=$('axis').value;
    const clock=axis==='record'||axis==='projected';
    const stamp=clock&&/^(\d+):([0-5]\d)$/.exec(raw);
    const number=stamp?Number(stamp[1])*60+Number(stamp[2]):/^\d+$/.test(raw)?Number(raw):NaN;
    if(clock&&Number.isSafeInteger(number)&&number>=0&&number<2**31) {
      showWindows([api.windowAt(axis,number)]);return;
    }
    const address=api.address(axis,raw);
    if(address!==null){set('feedback','');go(address);return}
    set('feedback','읽을 수 있는 번호나 시각을 입력하세요. 위치는 바뀌지 않았습니다.');
  }
  for(const [name,[kind,dir]] of Object.entries(moveKeys))$(name).onclick=()=>go(api.step(i,kind,dir));
  $('slider').oninput=()=>go(Number($('slider').value));
  $('before').onclick=()=>{stop();before=true;paint()};
  $('after').onclick=()=>{stop();before=false;paint()};
  $('query').onchange=filter;$('variant').onchange=filter;$('limit').onchange=filter;
  $('restore').onclick=()=>{
    if(focus.length){
      $('axis').value=focus[0].axis;
      $('target').value=time(focus[0].second,false);
      showWindows(focus);
      if(point)go(point.runs[0][2]);
    }
  };
  $('auto').onclick=()=>{
    if(timer!==null){stop();return}
    $('auto').setAttribute('aria-pressed','true');set('auto','정지');
    timer=setInterval(()=>go(api.step(i,$('rate').value,1),false),400);
  };
  $('jump').onsubmit=seek;
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'){stop();return}
    if(e.ctrlKey||e.metaKey||['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName))return;
    if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
    e.preventDefault();
    go(api.step(i,e.altKey?'part':e.shiftKey?'tick':'row',e.key==='ArrowLeft'?-1:1));
  });
  if(focus.length){
    $('axis').value=focus[0].axis;$('target').value=time(focus[0].second,false);
  }
  showWindows(focus);
  $('ready').hidden=true;$('app').hidden=false;
}
async function openPack() {
  const packed=atob($('pack').textContent.trim());
  const bytes=Uint8Array.from(packed,c=>c.charCodeAt(0));
  const z=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  startReader(await new Response(z).json());
}
if(typeof module==='object' && module.exports) module.exports={readIndex};
else openPack().catch(()=>set('ready','열기에 실패했습니다. gzip 압축 해제와 JavaScript를 지원하는 최신 브라우저에서 원본 HTML을 다시 열어 주세요.'));
