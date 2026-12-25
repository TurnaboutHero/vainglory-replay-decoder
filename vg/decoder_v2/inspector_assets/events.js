// Source rows stay prefix-only. Navigation can link to later observations.
const eventPanel = {rows: new Map(), filters: new Map(), later: new Map()};
const eventLabels = {
  'contact-multi': '동시각 복수 입력', 'contact-check': '발신 후보 대조',
  'contact-change': '체력 0 기준 차이', 'relay-root': '첫 참조',
  'relay-chain': '세 참조 연결', 'relay-check': '후속 입력', 'relay-control': '비교용 93', 'same-side': '같은 진영 입력',
  'return-pair': '좌표 세 값 대조', 'return-vector': '좌표 후보',
  'return-health': '전후 체력 관측', 'health-window': '체력·보호량',
  'side-check': '같은 진영과 K·A', 'pool-window': '4·5번 직접 입력',
  'credit-window': '골드 입력', 'event-review': '불일치·효과 불분명', 'event-held': '대조 보류'
};
const eventReasons = {
  ...scoreReasons, overlap: '다른 입력과 겹침', edge: '관측 시작 경계', repeat_action: '동작 중복', repeat_marker: '중간 기록 중복',
  repeat_peer: '좌표 후보 중복', nonfinite: '유효하지 않은 수', timeout: '5초 내 관측 없음'
};
const eventVerdict = ok => ok == null ? '보류' : ok ? '일치' : '불일치';
const eventPeople = xs => xs == null ? '보류' : xs.join(' · ') || '없음';

async function loadEvents() {
  const {rows, groups} = await unpack(data.events);
  delete data.events;
  eventPanel.rows = new Map(rows);
  for (const [k, indices] of Object.entries(groups)) {
    eventPanel.filters.set(k, new Set(indices));
    $('group').add(new Option(eventLabels[k] + ' · ' + number(indices.length), k));
  }
  for (const [n, row] of rows) {
    function link(from, label) {
      if (from == null || from >= n) return;
      if (!eventPanel.later.has(from)) eventPanel.later.set(from, new Map());
      eventPanel.later.get(from).set(n, label);
    }
    link(row.contact_check?.opening, '수신자 확인');
    link(row.contact_hold?.opening, '보류 근거');
    for (const [i] of row.contact?.rows || []) link(i, '동시각 입력');
    if (row.contact) {
      link(row.contact.zero, '체력 0 비교');
      for (const [, i] of scorePanel.rows.get(n)?.context?.prior?.inputs || []) link(i, '직전 5초 비교');
    }
    for (const [, i] of row.contact_check?.recipients || []) link(i, '대조 결과');
    link(row.relay?.previous?.seq, '다음 연결');
    link(row.relay?.prior_input, '세 참조');
    for (const v of row.relay_checks || []) link(v.opening, '후속 입력');
    for (const v of row.relay_stops || []) link(v.opening, '검사 종료');
    const v = row.return_vector;
    for (const i of [v?.action, v?.death, v?.marker, v?.peer]) link(i, v?.code + ' 대조');
    link(row.return_check?.vector, '이후 체력');
    link(row.health_window?.input, '전후 체력');
    link(row.health_window?.opening, '전후 체력');
    for (const s of row.side_checks || []) {
      for (const i of [s.input, s.action, s.death]) link(i, '같은 진영 대조');
      for (const [, i] of s.writes) link(i, '같은 진영 대조');
    }
    for (const s of row.side_stops || []) link(s.input, '검사 종료');
    for (const w of row.pool_windows || []) {
      for (const i of [w.opening, w.first, w.last]) link(i, w.index + '번 자원 대조');
    }
    link(row.credit_window?.opening, '전후 골드');
    for (const [i] of row.credit_window?.markers || []) link(i, '전후 골드');
  }
  const tabButton = el('button', '이벤트 근거');
  tabButton.dataset.tab = 'events';
  tabButton.type = 'button';
  $('tabs').prepend(tabButton);
  combat.first = groups['side-check'][0] ?? groups['contact-change'][0] ?? groups['return-pair'][0] ??
    groups['health-window'][0] ?? rows[0]?.[0] ?? combat.first;
}

function eventControls(parent) {
  const rail = el('div', null, 'event-rail');
  const more = el('details', null, 'event-more');
  const extra = el('div', null, 'event-rail');
  more.append(el('summary', '다른 대조 조건'), extra);
  const top = ['return-pair', 'contact-change', 'same-side', 'side-check', 'health-window', 'pool-window', 'credit-window', 'event-review'];
  const active = $('group').value;
  for (const [key, ids] of eventPanel.filters) {
    const b = button(eventLabels[key] + ' · ' + number(ids.size), () => {
      clearInputs();
      $('group').value = key === active ? '' : key;
      $('detail').focus({preventScroll: true});
      applyFilters(key === active);
    }, 'subtle');
    b.dataset.eventFilter = key;
    b.disabled = !ids.size;
    b.setAttribute('aria-pressed', String(key === active));
    (top.includes(key) ? rail : extra).append(b);
    if (key === active && !top.includes(key)) more.open = true;
  }
  parent.append(rail, more);
}

function showEvents(row, parent) {
  const e = row.event_evidence || {};
  if (meta.event_evidence.unavailable) {
    text(parent, '기록 순서나 양 팀 명단을 검증할 수 없어 이벤트 연결을 보류했습니다.', 'warning');
    return;
  }
  const card = el('section', null, 'event-card');
  const jumpBox = el('div', null, 'event-steps');
  const links = new Map();
  const jump = (n, label) => {
    if (n != null && n !== row.seq && !links.has(n)) links.set(n, label);
  };
  const header = (name, badge, tone) => {
    const h = el('div', null, 'event-title');
    h.append(el('strong', name), el('span', badge, tone || ''));
    card.append(h);
  };
  const status = ok => ok == null ? 'muted' : ok ? 'pass' : 'inspect';
  // Nine significant digits distinguish adjacent binary32 values.
  const numeric = values => values.map(n => Object.is(n, -0) ? '-0' : String(Number(n.toPrecision(9)))).join(' / ');
  const describe = s => text(card, s, 'event-note');
  const layout = (n, index) => {
    if (n == null) describe('시작 구간보다 앞선 명단에서 ' + index + '번 칸의 양수 값을 확인하지 못했습니다.');
    else {
      describe('시작 구간보다 앞선 명단에 ' + index + '번 칸의 양수 값이 있습니다. 다른 선수일 수 있습니다.');
      jump(n, index + '번 앞선 관측');
    }
  };
  const v = e.return_vector;
  if (v) {
    const message = v.equal != null ? eventVerdict(v.equal) :
      v.status === 'held' ? '보류' : v.status === 'paired' ? '앞선 D와 연결' : 'D 연결 미확인';
    header(v.player + ' · ' + v.code + ' 좌표 후보', message, status(v.equal));
    if (v.equal != null) {
      describe('0409와 0432의 세 성분을 바이트 단위로 비교했습니다. 실제 이동·부활 여부는 미확인입니다.');
    } else if (v.reason) {
      describe(eventReasons[v.reason] || '기록 순서를 확인할 수 없습니다.');
    } else if (v.code === '0432') {
      describe('앞선 D와 연결할 수 있는 0409가 하나로 정해지지 않았습니다.');
    }
    scoreStrip(card, [['시작 두 축', v.initial_xz == null ? '미확인' : eventVerdict(v.initial_xz)],
      ['D 이후 기록 시간', v.elapsed == null ? '—' : fixed(v.elapsed) + '초'],
      ['0431 순서', ({before: '0409 전', after: '0409 후', tied: '동시각', missing: '미관측'})[v.marker_order] || '—']]);
    jump(v.action, '0430'); jump(v.death, 'D +1'); jump(v.marker, '0431'); jump(v.peer, '0409'); jump(v.anchor, '상태 기준');
  }
  const state = e.return_check;
  if (state) {
    header(state.player + ' · 좌표 기록 전후', state.code);
    scoreStrip(card, [['앞 체력', numeric([state.before])], ['뒤 체력', numeric([state.after])],
      ['상한 후보', numeric([state.cap])]]);
    describe('두 관측 사이에 다른 체력 입력을 찾지 못했습니다. 지원 범위 밖의 쓰기, 변화 시각과 원인은 미확정입니다.');
    jump(state.opening, '앞 상태'); jump(state.vector, state.code);
  }
  for (const [label, w] of [['체력·보호량', e.health_window], ['골드 자원', e.credit_window]]) {
    if (!w) continue;
    header(w.player + ' · ' + label, w.omitted_equal && w.equal ? '두 계산 모두 일치' : eventVerdict(w.equal),
      w.omitted_equal ? 'inspect' : status(w.equal));
    if (w.input != null) {
      describe('체력 / 보호 후보 4 / 보호 후보 5 순서입니다. ' + (w.source || '미상') +
        ' 참조의 부호 입력 ' + numeric([w.signed]) + (w.same_side ? ' · 같은 진영' : '') +
        '을 한 번 제외했습니다. 전체 부호 입력은 ' + w.inputs + '건입니다.');
      jump(w.input, '제외한 입력');
    } else {
      describe('보유량 / 누적량 순서입니다. K·A 바로 앞의 표시된 자원 입력 ' + w.markers.length +
        '건을 함께 제외했습니다. 화면 표시와 실제 보상 근거는 별도로 확인해야 합니다.');
      for (const [i, kind] of w.markers) jump(i, kind + ' 직전 자원');
    }
    const list = el('dl', null, 'event-values');
    for (const [name, values, ok] of [['앞 관측', w.before], ['뒤 관측', w.after],
      ['전체 계산', w.predicted, w.equal], ['제외 계산', w.omitted, w.omitted_equal]]) {
      list.append(el('dt', name), el('dd', numeric(values) + (ok == null ? '' : ' · ' + eventVerdict(ok)), status(ok)));
    }
    card.append(list);
    const names = {hp: '체력', pool4: '4번', pool5: '5번', balance: '보유량', total: '누적량'};
    if (w.differences.length) {
      const lines = w.differences.map(d => names[d.field] + ' ' +
        (d.steps == null ? '부호 차이' : number(d.steps) + '칸 ' + (d.direction === 'higher' ? '높음' : '낮음')));
      describe('전체 계산 대비 뒤 관측 · ' + lines.join(', '));
      describe('칸 수는 32비트 실수로 표현할 수 있는 값 사이의 거리입니다. 게임 수치 단위와 다릅니다.');
    }
    if (w.near_edge) describe('시작 또는 끝 관측과 기록 시간 0.1초 이내에 입력이 있습니다.');
    if ('prior_pool5' in w) layout(w.prior_pool5, 5);
    if (w.omitted_equal) describe(w.equal ?
      '두 계산 모두 뒤 관측과 일치해 이 구간만으로 입력 효과를 구별할 수 없습니다.' :
      '입력을 제외한 계산만 뒤 관측과 일치합니다. 전체 계산의 반례입니다.');
    if (w.plain_equal != null) describe('보호 후보를 나누지 않은 계산 · ' + eventVerdict(w.plain_equal));
    jump(w.opening, '앞 상태');
  }
  for (const w of e.pool_windows || []) {
    header(w.player + ' · ' + w.index + '번 직접 입력', eventVerdict(w.equal), status(w.equal));
    scoreStrip(card, [['앞 관측', numeric([w.before])], ['계산', numeric([w.predicted])],
      ['뒤 관측', numeric([w.after])]]);
    describe('041e 입력이 없는 구간입니다. ' + w.count + '개의 직접 쓰기를 순서대로 적용했습니다.');
    describe('앞 관측을 그대로 유지한 계산 · ' + eventVerdict(w.unchanged));
    if (w.predicted > 0) layout(w.prior_positive, w.index);
    jump(w.opening, '앞 상태');
    jump(w.first, w.index + '번 첫 입력');
    jump(w.last, w.index + '번 끝 입력');
  }
  if (e.contact) {
    const c = e.contact;
    header(c.subject + ' · 동시각 입력', c.multiple ? '발신 후보 여럿' : '한 명');
    describe('직전 5초 · ' + eventPeople(c.earlier));
    describe('같은 시각, 기록 순서 · ' + c.rows.map(([, p]) => p).join(' → '));
    describe('계산 체력이 처음 0이 된 행까지 포함 · ' + eventPeople(c.through));
    describe('0 경계는 부호 입력으로 계산한 후보입니다. 이후 체력이나 실제 사망을 판정하지 않습니다.');
    jump(c.zero, '계산 체력 0');
    for (const [p, n] of row.score_evidence?.context?.prior?.inputs || []) jump(n, p + ' 직전');
    for (const [n, p] of c.rows) jump(n, p + ' 입력');
  }
  if (e.contact_check) {
    const c = e.contact_check, a = c.equal;
    header('동시각 입력과 K·A 칸', a.through == null ? '체력 0 기준 보류' :
      a.through === a.all ? '판정 유지' : a.through ? '체력 0 기준에서 개선' : '체력 0 기준에서 악화',
      a.through !== a.all ? 'inspect' : 'muted');
    const prior = eventPanel.rows.get(c.opening).contact;
    describe('여기서 대조를 마쳤습니다. #' + c.opening + '의 ' + prior.subject +
      ' 관련 입력과 K·A 칸에 기록된 선수 집합을 비교합니다.');
    describe('관측 수신자 · ' + eventPeople(c.recipients.map(([p]) => p)));
    describe('직전 5초 · ' + eventPeople(prior.earlier) + '  /  동시각 순서 · ' + prior.rows.map(([, p]) => p).join(' → '));
    scoreStrip(card, [['직전 5초', eventVerdict(a.earlier)], ['동시각 전부', eventVerdict(a.all)],
      ['체력 0까지', eventVerdict(a.through)]]);
    describe('직전 입력에 첫 행만 추가 · ' + eventVerdict(a.first) + ' / 마지막 행만 추가 · ' + eventVerdict(a.last));
    if (c.after_zero?.length) describe('계산 체력이 0이 된 뒤에만 등장 · ' + eventPeople(c.after_zero));
    if (c.missing.length) describe('동시각 입력을 전부 포함해도 누락 · ' + eventPeople(c.missing));
    if (c.surplus.length) describe('동시각 입력에만 있고 수신자에 없음 · ' + eventPeople(c.surplus));
    jump(c.opening, '동시각 근거');
    jump(prior.zero, '계산 체력 0');
    c.recipients.forEach(([p, n], j) => jump(n, p + (j ? ' A' : ' K')));
  }
  if (e.contact_hold) {
    header('수신자 대조 보류', eventReasons[e.contact_hold.reason] || '근거 부족');
    jump(e.contact_hold.opening, '입력 묶음');
  }
  if (e.same_side) {
    const r = e.same_side;
    header('같은 진영의 음수 입력', r.source === r.recipient ? '자기 참조' : '동료 참조', 'inspect');
    describe(r.source + ' → ' + r.recipient + ' · 코드 ' + r.code + '. 진영과 점수 수신자를 그대로 유지했습니다.');
  }
  for (const s of e.side_checks || []) {
    header('같은 진영과 K·A 칸', s.found ? '발신 참조 있음' : '발신 참조 없음', 'inspect');
    describe(s.source + ' → ' + s.subject + ' · 코드 ' + s.code +
      ' · 0430까지 기록 시각 차이 ' + fixed(s.elapsed) + '초');
    describe('관측된 칸 · ' + s.writes.map(([p], i) => (i ? 'A ' : 'K ') + p).join(' · '));
    describe('이 중 대상과 같은 진영 · ' + eventPeople(s.same));
    describe('기록 순서만 대조했습니다. 기존 진영·인원 제한과 점수 판정을 바꾸지 않습니다.');
    jump(s.input, '같은 진영 입력');
    jump(s.action, '0430');
    jump(s.death, 'D +1');
    s.writes.forEach(([p, n], i) => jump(n, p + (i ? ' A' : ' K')));
  }
  if (e.side_blocked) describe('같은 대상의 앞선 입력과 겹쳐 K·A 대조를 보류했습니다.');
  for (const s of e.side_stops || []) {
    header('같은 진영의 K·A 대조 종료', eventReasons[s.reason] || '관측 한계');
    jump(s.input, '같은 진영 입력');
  }
  if (e.relay) {
    const r = e.relay;
    header(({relay: '세 참조 연결', direct: '첫 참조', control: '비교용 93'})[r.kind], r.actors.join(' · '));
    describe('A · B · C는 항목 순서입니다. 아래 연결만으로 스킬 사용이나 피해 적용을 판정할 수 없습니다.');
    if (r.kind === 'control') describe('형식이 비슷한 코드 93의 대조군입니다. 코드 94의 짝으로 세지 않습니다.');
    else describe('직전 후보와의 관계 · ' + (r.previous ? eventVerdict(r.previous.equal) +
      (r.previous.tied ? ' · 같은 시각' : '') : '비교 불가'));
    jump(r.previous?.seq, '직전 후보'); jump(r.prior_input, '직전 입력');
  }
  const tests = {first: 'C로 간 첫 음수 입력', target: 'C로 간 코드 10', source: 'A의 코드 10', side: '같은 진영 발신'};
  for (const r of e.relay_checks || []) {
    header((r.kind === 'control' ? '비교용 93 · ' : '') + tests[r.name], eventVerdict(r.equal), status(r.equal));
    const [a, b, c] = eventPanel.rows.get(r.opening).relay.actors;
    describe('A ' + a + ' · B ' + b + ' · C ' + c + '  /  ' +
      (r.name === 'side' ? '발신 후보 B' : r.name === 'source' ? '수신 후보 C' : '발신 후보 A'));
    describe((r.source || '미상') + ' → ' + (r.recipient || '미상') + (r.tied ? ' · 같은 시각' : ' · 뒤 시각'));
    jump(r.opening, '참조 출발점');
  }
  for (const r of e.relay_stops || []) {
    header(r.kind === 'control' ? '비교용 93 종료' : '후속 입력 검사 종료', eventReasons[r.reason] || '관측 한계');
    describe(r.tests.map(k => tests[k]).join(' · '));
    jump(r.opening, '참조 출발점');
  }
  for (const [i, label] of eventPanel.later.get(row.seq) || []) jump(i, label);
  if (!card.childElementCount) {
    header(links.size ? '연결된 관측' : '이 기록에 연결된 비교가 없습니다', '기록 #' + row.seq);
    if (!links.size) describe('아래 조건에서 확인할 구간을 고르세요.');
  }
  for (const [n, label] of [...links].sort(([i], [j]) => i - j)) {
    const b = button('', () => { $('detail').focus({preventScroll: true}); exact(n); }, 'subtle');
    b.dataset.eventJump = n;
    b.append(el('span', label), el('small', '#' + n + ' · ' + fixed(timeAt(n)) + '초'));
    jumpBox.append(b);
  }
  if (links.size) card.append(jumpBox);
  parent.append(card);
  text(parent, '기록 간 대조입니다. 실제 피해·회복량, 보상, 처치 귀속은 미확정입니다. 이동 버튼은 기록 시각 기준입니다.', 'hint');
  eventControls(parent);
}
