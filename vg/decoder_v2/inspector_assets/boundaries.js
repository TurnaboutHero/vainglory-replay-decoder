// UI navigation only. Keep future links out of the serialized observation.
const boundaryPanel = {rows:new Map(), filters:new Map(), links:new Map()};
const boundaryFilters = {
  'boundary-gain':'발신 전 개선', 'boundary-loss':'발신 전 악화', 'boundary-miss':'계속 불일치',
  'boundary-clock-gain':'고정 시점 개선', 'boundary-clock-loss':'고정 시점 악화',
  'boundary-pool-gain':'자원 계산 개선', 'boundary-pool-loss':'자원 계산 악화',
  'boundary-clock-change':'고정 시점 계수 변화', 'boundary-residual':'자원 차이',
  'boundary-pair':'연속 두 행', 'boundary-words':'다음 기준값', 'boundary-adjusted':'발신 전 계산',
  'boundary-check':'첫 입력', 'boundary-clock':'고정 시점', 'boundary-held':'일부 보류',
  'boundary-alert':'0 도달 후보', 'boundary-follow':'후속 0430 대조'
};

async function loadBoundaries() {
  const {rows, groups} = await unpack(data.boundaries);
  delete data.boundaries;
  const panel = boundaryPanel;
  panel.rows = new Map(rows);
  for (const [k, list] of Object.entries(groups)) {
    panel.filters.set(k, new Set(list));
    $('group').add(new Option(boundaryFilters[k] + ' · ' + number(list.length), k));
  }
  for (const [n, r] of rows) {
    const after = (from, title) => {
      if (from == null || from >= n) return;
      if (!panel.links.has(from)) panel.links.set(from, new Map());
      panel.links.get(from).set(n, title);
    };
    after(r.result?.opening, '첫 입력');
    after(r.result?.checkpoint, '첫 입력');
    after(r.write?.request, '041C 기록');
    after(r.anchor?.check?.pair, '다음 기준값');
    for (const c of r.checkpoints || []) after(c.opening, '고정 시점');
    for (const f of r.follow || []) after(f.opening, '후속 대조');
    for (const i of r.opening?.columns?.writes || []) after(i, '연결 발신');
  }
  const b = el('button', '변화 근거');
  b.type = 'button';
  b.dataset.tab = 'boundaries';
  $('tabs').prepend(b);
  combat.first = groups['boundary-gain'][0] ?? groups['boundary-clock-change'][0] ??
    groups['boundary-residual'][0] ?? groups['boundary-pair'][0] ?? groups['boundary-check'][0] ??
    rows[0]?.[0] ?? combat.first;
}

function boundaryChoices(parent) {
  const rail = el('div', null, 'mag-rail');
  rail.setAttribute('aria-label', '변화 근거 필터');
  for (const [key, label] of Object.entries(boundaryFilters)) {
    const size = boundaryPanel.filters.get(key).size;
    const active = $('group').value === key;
    const b = button(label + ' · ' + number(size), () => {
      clearInputs();
      $('group').value = active ? '' : key;
      $('detail').focus({preventScroll:true});
      applyFilters(active);
    }, 'subtle');
    b.dataset.boundaryFilter = key;
    b.disabled = !size;
    b.setAttribute('aria-pressed', String(active));
    rail.append(b);
  }
  parent.append(rail);
}

function showBoundaries(row, parent) {
  const info = meta.boundary_evidence;
  if (info.unavailable) {
    const reasons = {record_gap:'기록 공백', invalid_record_order:'기록 순서 오류',
      incomplete_framing:'조각 누락 또는 불완전한 기록', unsupported_roster:'명단 미확인'};
    text(parent, (reasons[info.unavailable] || '자료 부족') + ' · 시점 비교를 보류했습니다.', 'warning');
    return;
  }
  const r = row.boundary_evidence || {}, q = r.result;
  const start = q?.opening ?? row.seq;
  const opening = boundaryPanel.rows.get(start)?.opening;
  const box = el('section', null, 'mag-card boundary-card');
  const jumps = new Map(), note = s => text(box, s, 'event-note');
  const jump = (i, label) => {
    if (i != null && i !== row.seq && !jumps.has(i)) jumps.set(i, label);
  };
  const values = xs => xs.map(scaleNumber).join(' / ');
  const mark = v => v ? '일치' : '불일치';
  const verdict = k => encounterStatus[k] || '미확인';
  const title = el('div', null, 'event-title');
  title.append(el('strong', q ? '첫 입력 대조' : r.opening ? '발신 전 기록' :
    r.anchor ? '수치 기준값' : r.write ? '041C 갱신' : r.checkpoints ? '고정 시점' :
    r.follow ? '후속 기록 대조' : '관측 시점 탐색'));
  if (q) {
    const change = {gain:'새로 일치', loss:'새로 불일치', retained:'일치 유지', miss:'계속 불일치'};
    title.append(el('span', change[q.change] || '발신 전 비교 보류',
                    q.input_test === 'true' ? 'pass' : q.input_test === 'false' ? 'inspect' : ''));
  }
  box.append(title);
  if (q || opening) {
    jump(start, '발신');
    const launch = scalePanel.rows.get(start)?.opening;
    const first = row.encounter_evidence?.launch_check;
    const fixedRow = boundaryPanel.rows.get(q?.checkpoint)?.checkpoints.find(v => v.opening === start);
    const strip = el('div', null, 'mag-strip');
    function metric(label, v, proof) {
      const d = el('div');
      d.append(el('small', label), el('b', scaleNumber(v)));
      if (proof) {
        d.dataset.verdict = proof;
        d.append(el('span', verdict(proof)));
      }
      strip.append(d);
    }
    metric('발신 전 기준', launch?.expected, q?.baseline);
    metric('기준값 변화 반영', opening?.expected, q?.input_test);
    if (q) metric('첫 입력 원값', first.operand);
    box.append(strip);
    note('두 예측은 양의 크기입니다. 첫 041E의 수신자가 같고 입력이 음수일 때 절댓값과 대조합니다.');
    if (!opening) note('앞선 예측이 없어 새 비교도 보류했습니다.');
    if (first?.receiver_test === 'false') note('첫 수신자가 다릅니다. 후속 행으로 대체하지 않습니다.');
    jump(launch?.prior_input, '이전 표본');
    const c = opening?.columns;
    if (c?.status === 'changed') {
      note('결합값 차이 ' + scaleNumber(c.delta) + ' · 앞선 갱신 ' + c.writes.length + '건' +
           (c.pair ? ' · 종류 39 포함' : ''));
      jump(c.anchor, '기준 행');
      for (const i of c.writes) jump(i, '앞선 갱신');
      for (const i of c.learned || []) jump(i, '이전 증분 기준');
    } else if (c) {
      note(({no_prior_step:'이전에 확인한 증분이 없습니다.', prior_tie:'이전 표본의 시각과 갱신이 겹칩니다.',
             quiet:'두 기준 사이에 해당하는 갱신이 없습니다.'})[c.status] || '기준값 연결 보류');
    }
    if (fixedRow) {
      const lead = timeAt(row.seq) - timeAt(q.checkpoint);
      jump(q.checkpoint, '고정 시점');
      note('고정 시점 별도 예측 ' + scaleNumber(fixedRow.expected) + ' · ' + verdict(q.fixed_test) +
           (lead > 0 ? ' · 첫 입력 ' + fixed(lead) + '초 전' : ' · 첫 입력과 동시각'));
    }
    const step = q?.pool, pool = opening?.pool;
    if (pool || step) {
      const part = el('div', null, 'boundary-pool');
      part.append(el('strong', '첫 자원값 변화 비교'));
      if (pool) {
        text(part, '발신 전 ' + values(pool.seed) + ' → 예상 ' + values(pool.full));
        if (pool.alert) text(part, '명단 외 0 도달 후보 · 발신 뒤 2.2 기록 초 동안 0430의 첫 참조를 확인합니다.');
        jump(pool.seq, '자원 기준');
      }
      if (step) {
        const names = {floor:'0 하한', already_zero:'기존 0', linear:'입력 크기와 일치', remaining:'기타 차이'};
        const aux = /^aux(4|5|45)(_zero)?$/.exec(step.bucket);
        const why = aux ? '보조값 ' + aux[1].split('').join('·') + ' 변화' + (aux[2] ? ' 및 0 도달' : '') : names[step.bucket];
        text(part, '입력 직전부터 계산한 감소 ' + scaleNumber(step.decrease) + ' · ' + why);
        if (pool) {
          text(part, '크기만 ' + mark(step.scalar) + ' / 하한만 ' + mark(step.plain) + ' / 보조값 포함 ' + mark(step.full));
          if (!step.isolated) text(part, '발신 뒤 다른 자원 갱신이 끼어 있습니다.', 'warning');
        }
        jump(step.previous, '입력 직전 자원');
      }
      text(part, '기존 크기를 사용한 조건부 계산입니다. 화면 실측값은 없습니다.', 'event-note');
      box.append(part);
    }
    if (opening?.pool_hold) {
      const reason = {time_tie:'발신과 같은 시각의 갱신', unsupported_snapshot:'지원하지 않는 자원 기준 형식',
                      no_prior_pool:'유효한 이전 자원값 없음', arithmetic:'계산 불가'};
      note('발신 전 자원 예측 보류 · ' + reason[opening.pool_hold]);
    }
  }
  for (const c of r.checkpoints || []) {
    const age = timeAt(row.seq) - timeAt(c.opening);
    jump(c.opening, '발신');
    jump(c.marker, '직전 표지');
    note('#' + c.opening + ' 발신 ' + fixed(age) + '초 뒤 · 고정 시점 예측 ' +
         scaleNumber(c.expected) + (c.changed ? ' · 계수 변화' : ''));
  }
  if (r.checkpoints) note('0.25~0.35 기록 초 사이 첫 시각입니다. 같은 시각의 행은 예측에 쓰지 않습니다.');
  if (r.write && !r.write.reason) {
    note('+' + r.write.offset + ' 갱신 후보 ' + scaleNumber(r.write.value));
    if (r.write.request != null) note('같은 주체와 시각의 0434 바로 다음 041C 종류 39입니다. 효과 이름은 미확인입니다.');
    jump(r.write.request, '앞선 요청');
    jump(r.write.anchor, '기준 행');
  }
  if (r.anchor) {
    const c = r.anchor.check;
    note(r.anchor.player + ' · 현재 기록의 열별 수치');
    const dl = el('dl', null, 'event-values');
    info.offsets.forEach((v, i) => dl.append(el('dt', '+' + v), el('dd', scaleNumber(r.anchor.values[i]))));
    box.append(dl);
    if (c?.level_equal != null) {
      note('+294 ' + mark(c.level_equal) + ' · +322 ' + mark(c.companion_equal));
      for (const s of c.lanes)
        note('+' + s.offset + ' 갱신 ' + s.writes + '건 · 예상 ' + scaleNumber(s.predicted) +
             ' / 관측 ' + scaleNumber(s.observed) + ' · ' + mark(s.equal));
      if (c.pair != null) {
        note('+190, +202 증분 ' + values(c.seen_delta) + (c.expected_delta ?
             ' · 이전 증분 ' + values(c.expected_delta) + ' · 허용 오차 0.0001 내 ' + verdict(c.rate_test) +
             ' · 단정밀도 값 ' + mark(c.exact) : ' · 이전 증분 대조 보류'));
        for (const i of c.learned || []) jump(i, '증분 기준');
      }
      jump(c.pair, '앞선 종류 39');
      jump(c.anchor, '이전 기준 행');
    }
    if (c && c.status !== 'checked') note('조각 간 연결 보류 · 기준값 또는 갱신 횟수를 확인하세요.');
  }
  for (const f of r.follow || []) {
    const action = {tie:'동시각', end:'연결 종료', cut:'관측 중단', elapsed:'시간 초과', action:'0430 첫 참조 확인'};
    note('#' + f.opening + ' 후보 · ' + verdict(f.test) + ' · ' + action[f.reason]);
    jump(f.opening, '발신');
    jump(f.anchor, '명단 외 기준 행');
  }
  if (r.held) note('기록 연결 보류 · ' + r.held);
  if (!row.boundary_evidence) note('아래 연결 행이나 필터에서 발신과 응답을 찾아보세요.');
  note('시간 기준은 리플레이의 기록 초입니다. 실제 피해·회복·보호막·처치 귀속은 미확인입니다.');
  const next = boundaryPanel.links.get(row.seq);
  if (next) for (const [i, s] of next) jump(i, s);
  if (jumps.size) {
    const rail = el('div', null, 'event-steps');
    for (const [n, label] of Array.from(jumps).slice(0, 12)) {
      const b = button('', () => { $('detail').focus({preventScroll:true}); exact(n); }, 'subtle');
      b.dataset.boundaryJump = n;
      b.append(el('span', label), el('small', '#' + n + ' · ' + fixed(timeAt(n)) + '초'));
      rail.append(b);
    }
    if (jumps.size > 12) note(number(jumps.size) + '건 중 처음 12건만 표시합니다.');
    box.append(rail);
  }
  parent.append(box);
  boundaryChoices(parent);
}
