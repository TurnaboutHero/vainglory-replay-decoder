// All matching decisions come from the offline reader. These filters only
// narrow a completed row, which may contain several independent comparisons.
const transitionNames = {
  'key-switch': '키 예측 변경', 'timer-peer': '둘째 참조가 바뀐 신호',
  'transition-hurt': '기존 일치가 깨진 사례', 'transition-held': '추가 비교 보류'
};
const transitionReasons = {
  ...statusReasons, multiple_headers: '같은 첫 참조와 종류에 여러 헤더 키',
  header_signal: '헤더와 같은 시각에 추가 신호가 있음', signal_tie: '여러 신호가 같은 기록 시각에 겹침',
  variant_change: '신호 길이가 바뀜', timer_change: '신호의 시간값이 바뀜',
  quantity_change: '신호의 수량 후보가 바뀜', edited: '갱신이나 종료 표식이 섞임',
  contested: '키 충돌 또는 생성 근거가 불명확함', nonpositive: '양수 시간값을 확인할 수 없음',
  reserved_peer: '둘째 참조가 예약값임', edge: '교체 또는 재관측 경계 ±0.05초 안에 있음',
  no_later_signal: '비교할 다른 참조의 후속 신호가 없음'
};
function setupTransitions(first) {
  Object.assign(statusNames, transitionNames);
  Object.assign(names, {operand_18: '보조 수치 +18', operand_22: '보조 수치 +22'});
  lifetime.opening = first['timer-peer'] ?? first['key-switch'] ?? lifetime.opening;
}
function transitionScopes(row, scopes) {
  const map = new Map((row.transition_evidence || []).map(v => [v.opening, v]));
  const tests = {
    'key-switch': (k, t) => !k.reason && k.proposal !== k.v5,
    'timer-peer': (k, t) => t.candidate != null,
    'transition-hurt': (k, t) => (k.before && k.after === false) || (t.before && t.after === false),
    'transition-held': (k, t) => k.reason || (t.reason && t.reason !== 'no_later_signal')
  };
  for (const [name, test] of Object.entries(tests)) {
    scopes[name] = [transitionNames[name], q => {
      const pair = map.get(q.opening);
      return pair && test(pair.key, pair.timing);
    }];
  }
  return map;
}
function chooseTransitionScope(row, scope, groups, filter) {
  if (filter || lifetime.focus?.[0] === row.seq) return;
  for (const key of ['timer-peer', 'key-switch', 'status-renewal']) {
    if (groups.has(key)) { scope.value = key; break; }
  }
}
function transitionNumber(value) {
  if (value == null) return '미확인';
  return value && Math.abs(value) < .001 ? value.toExponential(4) : poolCode(value);
}
function showOperands(box, field) {
  if (field('operand_18') !== undefined) {
    text(box, '보조 수치  +18  ' + transitionNumber(field('operand_18')) + '   /   +22  ' +
      transitionNumber(field('operand_22')) + ' · 단위와 의미 미확인');
  }
}
function transitionReturn(box, n) {
  const back = lifetime.transitionBack;
  if (back?.target !== n) return;
  statusJump(box, 'transition-return', back.row, '이 대조로 돌아가기', back.index);
}
function transitionSummary(box) {
  const c = meta.transition_evidence.counts;
  if (!c.windows) {
    text(box, '연속된 두 구간에서 비교할 키와 신호를 찾지 못했습니다.');
    return;
  }
  const info = el('details', null, 'transition-summary');
  info.append(el('summary', '이 녹화본의 키·시간 대조  ·  ' + number(c.windows) + '개 조합'));
  const add = table(info, ['비교', '기존 일치', '추가 기준 적용', '대상']);
  function score(name, key, n) {
    add(name, number(c[key + '.before'] || 0), number(c[key + '.after'] || 0), number(n || 0));
  }
  score('키 집합', 'key', c.windows);
  score('첫 키 등장', 'presence', c.windows);
  score('시간값', 'time', c['time.checks']);
  text(info, '추가 기준을 적용한 곳은 키 ' + number(c['key.strict'] || 0) + '건, 시간값 ' +
    number(c['time.proposed'] || 0) + '건입니다. 보류한 곳은 기존 판정을 유지합니다.');
  text(info, '키 집합은 같은 두 참조와 종류에 속한 키 전체를 대조합니다. 시간값은 첫 키가 다시 보이고 ' +
    '수치를 읽을 수 있을 때만 비교합니다. 같은 구간에서 여러 건이 나올 수 있습니다.');
  if (c['key.strict']) {
    const n = number(c['key.strict']);
    text(info, '키를 추가 비교할 수 있었던 ' + n + '건만 보면 직전 신호를 쓰는 기준은 ' +
      number(c['strict.after'] || 0) + '건, 이전 신호 중 끝이 가장 늦은 값을 유지하면 ' +
      number(c['strict.longest'] || 0) + '건, 둘째 참조를 고정하면 ' +
      number(c['strict.narrow'] || 0) + '건이 맞았습니다.');
  }
  text(info, '키 집합 · 개선 ' + number(c['key.helped'] || 0) + '건, 악화 ' +
    number(c['key.hurt'] || 0) + '건   /   첫 키 시간값 · 개선 ' +
    number(c['time.helped'] || 0) + '건, 악화 ' + number(c['time.hurt'] || 0) + '건');
  text(info, '기록 안에서 반복된 수치로 확인한 결과입니다. 효과나 처치, 게임 화면의 시간은 확인할 수 없습니다.');
  box.append(info);
}
function showTransition(parent, v, row, index) {
  if (!v) return;
  const k = v.key, t = v.timing;
  const reason = code => transitionReasons[code] || '기록 근거가 충분하지 않음';
  const box = el('section', null, 'transition-comparison');
  box.dataset.opening = v.opening;
  const title = el('div', null, 'line pool-head');
  title.append(el('strong', '키와 시간값 대조'), el('small', v.widths.replace('-', ' → ') + '바이트'));
  box.append(title);
  const keyAt = n => n == null ? '없음' : refs[refAt(n, 2)];
  const jumps = el('div', null, 'line pool-jumps');
  const added = new Set();
  function jump(name, n, label) {
    if (n == null || added.has(n)) return;
    added.add(n);
    const b = button(label + ' ' + keyAt(n) + ' · #' + n, () => {
      lifetime.transitionBack = {target:n, row, index};
      $('detail').focus({preventScroll:true});
      exact(n);
    }, 'subtle');
    b.title = '기록 ' + n + ' · 틱 ' + tickOf[n] + ' · ' + poolCode(timeAt(n)) + '초';
    b.dataset.transitionJump = name;
    b.dataset.jump = n;
    jumps.append(b);
  }
  function result(name, a, b, held) {
    const line = el('div', null, 'transition-line');
    line.append(el('strong', name));
    const label = held || b == null ? '추가 비교 보류' :
      a === b ? (a ? '두 기준 모두 일치' : '두 기준 모두 불일치') :
      (b ? '불일치 → 일치' : '일치 → 불일치');
    line.append(el('span', label, !held && b != null ? b ? 'pass' : 'miss' : 'hold'));
    box.append(line);
  }
  function cells(old, value, seen) {
    const grid = el('div', null, 'transition-values');
    for (const [label, x] of [['기존 기준', old], ['추가 기준', value], ['재관측', seen]]) {
      const node = el('div');
      node.append(el('small', label), el('b', x));
      grid.append(node);
    }
    box.append(grid);
  }
  result('다음 구간의 키', k.before, k.after, k.reason);
  const observed = k.observed.map(keyAt).join(' · ') || '없음';
  cells(keyAt(k.v5), k.reason ? '보류' : keyAt(k.proposal), observed);
  if (k.reason) text(box, reason(k.reason) + '. 키를 연결하지 않았습니다.', 'warning');
  else {
    if (k.switches) {
      text(box, '교체 후보 ' + number(k.switches) + '회 · 마지막 경계에서 직전 시간값보다 신호 간격이 ' +
        poolCode(-k.margin) + '초 길었습니다.');
      jump('prior', k.prior, '경계 직전');
      jump('selected', k.selected, '교체 후보');
    } else text(box, '직전 시간값 안에 이어진 신호를 한 묶음으로 비교했습니다.');
    if (k.proposal == null) text(box, '같은 참조 조합의 키를 예상하지 않았습니다. 실제 제거 여부는 미확인입니다.');
  }
  result('첫 키의 시간값 · 기록 초', t.before, t.after, t.reason);
  cells(transitionNumber(t.v5), t.candidate == null ? '보류' : transitionNumber(t.estimate),
        transitionNumber(t.observed));
  if (t.observed != null) {
    const delta = value => (t.observed > value ? '+' : '') + transitionNumber(t.observed - value) + '초';
    const changed = t.candidate == null ? '' : ' → 추가 ' + delta(t.estimate);
    text(box, '재관측값에서 계산값을 뺀 차이 · 기존 ' + delta(t.v5) + changed);
    const details = el('details', null, 'transition-calculation');
    details.append(el('summary', '반올림 전 수치 보기'));
    for (const [label, value] of [['기존', t.v5], ['추가', t.candidate == null ? null : t.estimate],
                                  ['재관측', t.observed], ['허용차', meta.transition_evidence.tolerance]]) {
      if (value != null) text(details, label + '  ' + exactPool(value) + '초');
    }
    box.append(details);
  }
  if (t.candidate != null) {
    const dt = timeAt(t.candidate) - timeAt(v.last);
    text(box, '첫 참조와 종류가 같은 신호에서 둘째 참조가 바뀌었습니다. ' +
      transitionNumber(dt) + '초 뒤의 입력으로도 같은 첫 키를 대조했습니다. 허용차 ±0.05초.');
    const trail = el('div', null, 'transition-route');
    for (const [label, n] of [['기준 신호', v.last], ['후속 신호', t.candidate], ['다음 첫 틱', row - 1]]) {
      const item = el('div');
      item.append(el('small', label), el('b', '틱 ' + number(tickOf[n])), el('span', poolCode(timeAt(n)) + '초'));
      trail.append(item);
    }
    box.append(trail);
    if (t.prior_tie) text(box, '앞선 생성 시각의 겹침은 분리했습니다. 이후의 시간값만 비교했습니다.');
    if (t.header_issue) text(box, reason(t.header_issue) + '. 헤더의 직접 수치만 비교합니다.', 'warning');
    if (t.observed == null) text(box, '첫 키의 재관측값이 없어 시간 비교에서 제외했습니다.');
    jump('signal', v.last, '기준 신호');
    jump('candidate', t.candidate, '후속 신호');
  } else {
    text(box, reason(t.reason) + '. 기존 시간 계산을 유지했습니다.');
    jump('signal', v.last, '기준 신호');
  }
  jump('opening', v.opening, '첫 키');
  for (const n of k.observed) jump('observed', n, '헤더');
  box.append(jumps);
  text(box, '기록 시각을 사용했습니다. 실제 효과 지속 시간이나 상태 제거를 확정할 수 없습니다.');
  parent.append(box);
}
