// The direction of a navigation link does not change an exported prefix.
const encounterPanel = {rows: new Map(), filters: new Map(), later: new Map()};
const encounterNames = {
  'encounter-multi': '복수 발신', 'encounter-result': '카운터 대조', 'encounter-held': '판정 보류',
  'encounter-baseline': '기존 비교군', 'encounter-unresolved': '기존 경계 미확인',
  'encounter-friendly': '자기·아군', 'encounter-unit': '비영웅', 'encounter-unbound': '참조 미확인',
  'encounter-open': '전체 0430', 'encounter-review': '참조 불일치',
  'launch-open': '040D 후보', 'launch-check': '첫 후속 입력', 'launch-scale': '비율 대조',
  'launch-held': '후속 보류', 'launch-review': '후속 불일치'
};
const encounterRelations = {
  opponent:'상대', self:'자기', ally:'아군', unit:'비영웅', structure_candidate:'구조물 후보',
  same_stamp:'같은 시각에 생성', inactive:'비활성', unbound:'연결 미확인', sentinel:'예약 참조', zero:'빈 참조'
};
const encounterStatus = {true:'일치', false:'불일치', withheld:'보류', unknown:'미확인'};
const encounterReason = {
  no_zero:'확인된 0 경계 없음', no_model:'앞선 자원 상태 미지원', width:'미지원 길이',
  multiple_zero:'여러 번 0에 도달', target_unbound:'수신자 연결 중단', nonfinite:'유한하지 않은 수',
  unresolved_sender:'발신자 미확인', lost_sender:'발신자 연결 중단', hp_restore:'체력 재설정',
  capacity:'최대치 또는 기준 변경', other_hp_writer:'체력 직접 변경', overflow:'기록 상한 초과',
  limit:'시간 경계', overlap:'다른 동작과 겹침', section:'조각 경계', lifetime:'연결 구간 종료',
  gap:'기록 공백', duplicate_tag:'중복 태그', timeout:'2초 초과', simultaneous:'동일 시각',
  counter:'다음 카운터', first_not_d:'첫 변경이 해당 D와 다름', second_not_k:'두 번째 변경이 K와 다름',
  duplicate_counter:'중복 슬롯', same_side_counter:'같은 편 카운터', unsupported_counter:'미지원 카운터',
  counter_capacity:'팀 인원 초과', unbound:'연결 미확인'
};

async function loadEncounters() {
  const {rows, groups} = await unpack(data.encounters);
  delete data.encounters;
  encounterPanel.rows = new Map(rows);
  for (const [k, ids] of Object.entries(groups)) {
    encounterPanel.filters.set(k, new Set(ids));
    $('group').add(new Option(encounterNames[k] + ' · ' + number(ids.length), k));
  }
  for (const [n, row] of rows) {
    const link = (i, label) => {
      if (i == null || i >= n) return;
      if (!encounterPanel.later.has(i)) encounterPanel.later.set(i, new Map());
      const links = encounterPanel.later.get(i);
      const prior = links.get(n);
      links.set(n, prior && prior !== label ? prior + ' · ' + label : label);
    };
    link(row.result?.opening, '뒤 카운터 대조');
    link(row.baseline?.opening, '기존 비교군 확인');
    link(row.launch_check?.opening, '첫 후속 입력');
    for (const s of row.launch_stops || []) link(s.opening, '대조 중단');
    for (const v of row.opening?.inputs || []) {
      link(v.seq, '0430 기준 행');
      link(v.selector?.seq, '발신 입력 대조');
    }
    for (const v of row.result?.counters || []) link(v.seq, '카운터 묶음');
  }
  const tabButton = el('button', '전투 구간');
  tabButton.dataset.tab = 'encounters';
  tabButton.type = 'button';
  $('tabs').prepend(tabButton);
  combat.first = groups['encounter-multi'][0] ?? groups['encounter-open'][0] ??
    groups['launch-check'][0] ?? rows[0]?.[0] ?? combat.first;
}

function encounterFilters(parent) {
  const main = el('div', null, 'event-rail');
  const fold = el('details', null, 'event-more');
  const others = el('div', null, 'event-rail');
  fold.append(el('summary', '다른 구간 찾기'), others);
  const active = $('group').value;
  const primary = ['encounter-multi','encounter-result','encounter-unresolved','encounter-held',
                   'launch-scale','launch-review'];
  for (const [key, label] of Object.entries(encounterNames)) {
    const count = encounterPanel.filters.get(key).size;
    const b = button(label + ' · ' + number(count), () => {
      clearInputs();
      $('group').value = active === key ? '' : key;
      $('detail').focus({preventScroll: true});
      applyFilters(active === key);
    }, 'subtle');
    b.disabled = !count;
    b.dataset.encounterFilter = key;
    b.setAttribute('aria-pressed', String(key === active));
    (primary.includes(key) ? main : others).append(b);
    if (key === active && !primary.includes(key)) fold.open = true;
  }
  parent.append(main, fold);
}

function showEncounter(row, parent) {
  const info = meta.encounter_evidence;
  if (info.unavailable) {
    const reasons = {record_gap:'기록 공백', incomplete_framing:'조각 누락 또는 불완전한 기록',
                     invalid_record_order:'기록 순서 이상', unsupported_roster:'명단 미확인'};
    text(parent, (reasons[info.unavailable] || '자료 부족') + '으로 전투 구간 판정을 보류했습니다.', 'warning');
    return;
  }
  const e = row.encounter_evidence || {};
  const card = el('section', null, 'event-card enc-card');
  const jumps = new Map();
  const jump = (n, label) => {
    if (n != null && n !== row.seq && !jumps.has(n)) jumps.set(n, label);
  };
  const numeric = v => v == null ? '미확인' : String(Number(v.toPrecision(9)));
  const note = msg => text(card, msg, 'event-note');
  const tag = (label, badge, status) => {
    const heading = el('div', null, 'event-title');
    const tone = status === 'true' ? 'pass' : status === 'false' ? 'inspect' : '';
    heading.append(el('strong', label), el('span', badge, tone));
    card.append(heading);
  };
  const why = k => k.startsWith('cross_') ? '경계의 발신자 · ' + (encounterRelations[k.slice(6)] || '미확인') :
      encounterReason[k] || k;
  const name = r => [r.player, encounterRelations[r.relation]].filter(Boolean).join(' · ');
  const stats = (label, states) => {
    const more = el('details', null, 'enc-stats');
    more.append(el('summary', label + ' · 보유와 스킬 관측'));
    for (const [player, s] of Object.entries(states)) {
      const h = el('div', null, 'enc-slot');
      const tri = ['kills', 'deaths', 'assists'].map(k => s[k]?.value ?? '―').join(' / ');
      h.append(el('strong', player + '　K/D/A　' + tri));
      const items = s.items?.value?.map(v => (v.name || '정의 ' + v.definition_id) +
        (v.quantity > 1 ? ' ×' + v.quantity : '')).join(', ');
      text(h, '보유　' + (items == null ? '미확인' : items || '빈 슬롯'), 'event-note');
      text(h, '스킬 등급 관측　' + (s.skills?.observed.join(' / ') || '미확인'), 'event-note');
      for (const [label, n] of [['보유', s.items?.source], ['등급', s.skills?.source]]) {
        if (n == null) continue;
        const b = button(label + ' #' + n, () => { $('detail').focus({preventScroll: true}); exact(n); });
        b.dataset.encounterJump = n;
        h.append(b);
      }
      more.append(h);
    }
    text(more, '직전 유효 관측을 포함합니다. 구매·사용이나 스킬 준비 상태는 미확인입니다.', 'hint');
    card.append(more);
  };
  const o = e.opening;
  if (o) {
    tag(o.subject + ' 수신 · 상대 발신자 ' + o.competitors + '명',
        '0430 참조 ' + encounterStatus[o.action_test], o.action_test);
    note('기록 ' + fixed(row.record_time) + '초 · 추정 경기 ' +
      (row.projected_time == null ? '미확인' : fixed(row.projected_time) + '초') + ' · 화면 시각 미확인');
    note('캡처 요청 범위 ' + o.capture_record_seconds.map(fixed).join(' ~ ') + '초 · 기록 시계 기준');
    for (const v of o.inputs) {
      const part = el('div', null, v.seq === o.boundary ? 'enc-input enc-edge' : 'enc-input');
      part.append(el('strong', name(v) + '　' + numeric(v.operand)),
                  el('small', '#' + v.seq + ' · 순번 ' + (v.tie + 1) + ' · 코드 ' + v.code));
      if (v.before) {
        text(part, '체력 모델　' + numeric(v.before[0]) + ' → ' + numeric(v.after[0]) +
          (v.seq === o.boundary ? '　· 0 경계' : ''), 'event-note');
        text(part, '4번·5번 모델 변화　' + v.pool_delta.slice(1).map(numeric).join(' / '), 'event-note');
      } else {
        const reason = {hero_values:'초기 체력·용량 조건 미충족', capacity_input:'용량 관련 입력 감지',
                        invalid_arithmetic:'계산 범위 초과'};
        text(part, reason[v.model_stop?.reason] || '자원 상태 미지원', 'event-note');
        jump(v.model_stop?.seq, '모델 중단 근거');
      }
      if (v.selector) {
        const s = v.selector;
        const match = s.same_receiver == null ? '수신 비교 불가' : s.same_receiver ? '수신 참조 일치' : '수신 참조 다름';
        text(part, s.form + ' 선택값 ' + s.index + ' · ' + match + (s.same_time ? ' · 동일 시각 앞 행' : ''), 'event-note');
        const observed = s.rank != null ? '등급 ' + s.rank :
          s.status === 'outside' ? '관측한 세 슬롯 밖' : '등급 미확인';
        text(part, observed + ' · 시전과 사용 가능 여부 미확인', 'event-note');
        jump(s.seq, (v.player ? v.player + ' · ' : '') + s.form + ' 선택값');
      }
      card.append(part);
      jump(v.seq, name(v) + ' 입력');
      jump(v.spawn, name(v) + ' 생성');
    }
    if (o.reasons.length) note('보류 근거　' + o.reasons.map(why).join(' / '));
    if (o.inputs.some(v => v.after && v.operand !== v.pool_delta[0]))
      note('입력값과 체력 모델의 변화량이 다릅니다. 0에 도달한 뒤의 입력도 순서대로 남겼습니다.');
    note('경계 후보 ' + (o.candidate || '미확인') + '　·　0430 두 번째 참조 ' + name(o.action));
    if (!o.inputs.length) note('같은 시각에 연결할 앞선 입력이 없습니다.');
    for (const n of o.direct) jump(n, '직접 자원 입력');
    stats('입력 전', o.before);
  }
  const r = e.result;
  if (r) {
    tag('첫 D·K 기록과 발신 후보', 'K 대조 ' + encounterStatus[r.k_test], r.k_test);
    jump(r.opening, '0430 기준 행');
    for (const c of r.counters) {
      const p = el('div', null, 'enc-input');
      p.append(el('strong', c.player + ' · ' + c.kind + '　' + (c.before?.value ?? '―') + ' → ' +
        (c.after?.value ?? '―')), el('small', '#' + c.seq + ' · 순번 ' + (c.tie + 1)));
      card.append(p);
      jump(c.seq, c.player + ' · ' + c.kind);
    }
    if (!r.counters.length) note('연결 가능한 카운터가 없습니다.');
    note('확인한 마지막 행 #' + r.through.seq + ' · 기록 ' + fixed(r.through.record_time) + '초');
    note('종료 조건　' + why(r.stop) + (r.assist_status === 'withheld' ? ' · 어시스트 묶음 보류' : ''));
    note('첫 발신 ' + encounterStatus[r.controls.first] + '　·　마지막 ' + encounterStatus[r.controls.last] +
         '　·　분리 계산 생략 ' + encounterStatus[r.controls.no_split]);
    if (r.after_inputs.length) note('0430 뒤 같은 시각 입력 ' + (r.after_inputs.length + r.more_after) + '건은 후보에서 제외했습니다.');
    for (const i of r.after_inputs) jump(i, '동일 시각 후속 입력');
    stats('마지막 연결 행까지', r.after);
  }
  if (e.baseline) {
    const b = e.baseline;
    const names = {bound:'경계 연결', no_usable_boundary:'경계 판독 보류', outside_tied:'경계가 발신 집합 밖'};
    tag('기존 비교군', names[b.status], b.k_test);
    note('0430 대조 ' + encounterStatus[b.action_test] + ' · K 대조 ' + encounterStatus[b.k_test]);
    jump(b.opening, '기준 행');
    jump(b.boundary, '계산상 0');
  }
  const q = e.launch_check;
  const launch = q ? encounterPanel.rows.get(q.opening).launch : e.launch;
  if (launch) {
    const l = launch;
    tag('040D 비영웅 참조', l.structure_pattern ? '구조물 후보' : '종류 미확정');
    note('수신 후보 ' + (l.receiver_player || '비영웅') + ' · 원래 수치 ' + numeric(l.scalar));
    note('이전 비율 적용 ' + numeric(l.expected) + ' · 이전 크기 유지 ' + numeric(l.carry));
    jump(l.source_spawn, '발신 후보 생성');
    jump(l.receiver_spawn, '수신 후보 생성');
    jump(l.prior_launch, '이전 040D');
    jump(l.prior_input, '이전 041E');
    jump(l.control_input, '다른 대상 비교');
  }
  if (q) {
    tag('첫 041E · ' + fixed(q.elapsed) + '초 뒤', '수신 ' + encounterStatus[q.receiver_test], q.receiver_test);
    note('기록 연산값 ' + numeric(q.operand) + ' · 입력 코드 ' + q.input_code);
    note('반대 방향 ' + encounterStatus[q.swap_test] + ' · 직전 수신자 ' + encounterStatus[q.prior_peer_test] +
         ' · 같은 시각 다른 제안 ' + encounterStatus[q.concurrent_test]);
    note('비율 ' + encounterStatus[q.scale_test] + ' · 그대로 ' + encounterStatus[q.raw_test] +
         ' · 이전 크기 ' + encounterStatus[q.carry_test] + ' · 다른 대상 비율 ' + encounterStatus[q.wrong_scale_test]);
    if (q.stop) note('보류 근거　' + why(q.stop));
    jump(q.opening, '040D 참조');
    jump(q.first_input, '해당 대상의 첫 수신');
    jump(q.actual_spawn, '실제 입력의 수신 참조');
  }
  for (const stop of e.launch_stops || []) {
    tag('후속 입력 대조 보류', why(stop.reason));
    jump(stop.opening, '이전 040D');
  }
  for (const [n, label] of encounterPanel.later.get(row.seq) || []) jump(n, label);
  if (!card.childElementCount) tag(jumps.size ? '관련 관측' : '연결된 구간이 없습니다', '#' + row.seq);
  if (jumps.size) {
    const rail = el('div', null, 'event-steps');
    for (const [n, label] of [...jumps].sort(([i],[j]) => i-j)) {
      const b = button('', () => { $('detail').focus({preventScroll: true}); exact(n); }, 'subtle');
      b.dataset.encounterJump = n;
      b.append(el('span', label), el('small', '#' + n + ' · ' + fixed(timeAt(n)) + '초'));
      rail.append(b);
    }
    card.append(rail);
  }
  parent.append(card);
  text(parent, '기록과 계산의 대조입니다. 실제 공격 종류·피해·회복·보호막·처치 귀속은 미확정입니다.', 'hint');
  encounterFilters(parent);
}
