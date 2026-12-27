// The directory carries flags. Only the selected page has individual
// lifetime observations. Forward navigation is never serialized as evidence.
const statusNames = {
  'status-anchor': '기준·신호', 'status-edit': '갱신 후보', 'status-marker': '종료 표식',
  'status-check': '다음 구간 대조', 'status-renewal': '다른 키 신호', 'status-quantity': '수량 대조',
  'status-presence-miss': '재관측 예상 빗나감', 'status-marker-repeat': '표식 뒤 같은 번호',
  'status-mismatch': '수치 불일치', 'status-held': '연결 보류', 'source-input': '후속 음수 입력',
  'delayed-source': '지연 출처', 'source-singleton': '단일 후보', 'source-review': '출처 반례'
};
const statusRoles = {
  header: '반복 관측 후보', signal: '상태 신호', timer_word: '시간값 입력', quantity_word: '수량 입력',
  marker_445: '0445 표식', marker_446: '0446 표식', subtract_word: '차감 입력 후보', unknown: '지원 밖 형식'
};
const statusReasons = {
  unobserved: '앞선 기준 없음', lifetime: '생성 이후 수명 경계', identity: '동일한 개체의 반복 관측 미확인',
  reserved_key: '예약 키', reused_key: '같은 구간에서 키 재사용', earlier_update: '기준보다 이른 갱신',
  owner_conflict: '첫 참조 불일치', owner_missing: '첫 참조의 생성 기록 누락', peer_missing: '둘째 참조의 생성 기록 누락',
  outside_header: '첫 틱 밖의 반복 형식', same_tick: '같은 기록 시각의 순서 불확실', spawn_tie: '생성과 신호가 같은 틱',
  unsupported_width: '지원하지 않는 길이', unsupported_operand: '지원하지 않는 입력값 또는 꼬리',
  unsupported_prefix: '앞선 상태 기록의 형식 미확인', underflow: '차감 결과가 음수', after_marker: '표식 뒤 추가 기록',
  header_conflict: '다음 구간에서 키의 조합 충돌', contested_header: '다음 구간 첫 틱이 모호함',
  no_clean_header: '검증 가능한 다음 기준 없음', header_update: '다음 기준 전 갱신',
  marker_or_decrement: '표식 또는 차감 입력', signal_unavailable: '후속 신호의 시간값 없음',
  reset_unavailable: '분리 가능한 양수 갱신값 없음', initial_unavailable: '기준에 유효한 양수 시간값 없음',
  other_key: '첫 번째 키에 한해 비교', contested: '같은 조합에 충돌하는 키가 있음',
  ambiguous_signals: '같은 시각 또는 여러 연산이 섞인 신호',
  multiple: '여러 출처 후보', no_input: '같은 기록 시각에 앞선 음수 입력 없음',
  unbound: '개체 기준값 또는 수명 연결 미확인', singleton: '연결된 단일 참조'
};
const statusKinds = {plain: '입력 없음', edited: '갱신 입력', last445: '0445로 끝남', last446: '0446으로 끝남',
  after445: '0445 뒤 추가 입력', after446: '0446 뒤 추가 입력'};
const lifetime = {links: new WeakMap(), focus: null};
async function loadStatus() {
  const {counts, first} = await unpack(data.status);
  delete data.status;
  lifetime.counts = Object.fromEntries(counts);
  lifetime.opening = first['status-renewal'] ?? first['status-check'] ?? first['source-review']
    ?? first['status-anchor'] ?? first['delayed-source'];
  setupTransitions(first); // @transition-only
  combat.first = lifetime.opening ?? combat.first;
  for (const [key, count] of counts) {
    $('group').add(new Option(statusNames[key] + ' · ' + number(count), key));
    combat.flags.set(key, 1 << (1 + combat.flags.size));
  }
  const control = el('button', '상태·출처');
  control.type = 'button';
  control.dataset.tab = 'status';
  $('tabs').prepend(control);
  Object.assign(names, {timer_bits: '시간 후보 비트', type_word: '종류 후보', timer_operand: '시간 입력 후보',
    quantity_word: '수량 후보', marker_word: '표식 동반값', subtract_word: '차감 후보'});
}
function addStatus(row, values) {
  if (values[4]) row.status_evidence = values[4];
  if (values[5]) lifetime.links.set(row, values[5]);
  if (values[6]) row.transition_evidence = values[6]; // @transition-only
}
function statusJump(parent, role, target, label, focus) {
  if (target == null) return;
  const b = button(label + ' #' + target, () => {
    lifetime.focus = focus == null ? null : [target, focus];
    $('detail').focus({preventScroll: true});
    exact(target);
  }, 'subtle');
  b.dataset.statusJump = role;
  b.dataset.jump = target;
  parent.append(b);
}
function statusFilters(box) {
  const rail = el('div', null, 'line pool-filters');
  for (const [name, value] of Object.entries(lifetime.counts)) {
    const b = button(statusNames[name] + ' ' + number(value), () => {
      clearInputs();
      lifetime.focus = null;
      $('group').value = name;
      $('detail').focus({preventScroll: true});
      applyFilters();
    }, 'subtle');
    b.dataset.statusFilter = name;
    b.disabled = !value;
    b.setAttribute('aria-pressed', String($('group').value === name));
    rail.append(b);
  }
  box.append(rail);
}
function statusWord(box, row, word, route) {
  const field = key => row.fields.find(f => f.name === key)?.value;
  const headline = el('div', null, 'line pool-head');
  headline.append(el('strong', statusRoles[word.role]));
  for (const key of ['status_key', 'first_ref', 'second_ref']) {
    const v = field(key);
    if (v != null) headline.append(refButton(v));
  }
  box.append(headline);
  if (word.reason) text(box, '연결 보류 · ' + statusReasons[word.reason], 'warning');
  const feed = el('div', null, 'line pool-jumps');
  if (word.timer_kind) {
    const bits = '0x' + field('timer_bits').toString(16).padStart(4, '0');
    const timer = word.timer_kind === 'positive' ? poolCode(word.timer) :
      (word.timer == null ? '비유한 값' : poolCode(word.timer)) + ' · 계산 보류';
    text(box, '종류 후보 ' + field('type_word') + ' · 시간값 ' + timer + ' (' + bits + ') · 수량 ' + poolCode(word.quantity));
    showOperands(box, field); // @transition-only
    if (word.reserved_peer) text(box, '둘째 참조는 예약값입니다. 개체에 연결하지 않습니다.');
    statusJump(feed, 'owner', word.owner_spawn, '첫 참조 생성');
    statusJump(feed, 'peer', word.peer_spawn, '둘째 참조 생성');
    statusJump(feed, 'earlier', word.signature_prior, '같은 조합의 앞선 신호');
  } else if (word.role !== 'unknown') {
    text(box, '입력 +8 · ' + poolCode(row.fields.at(-1)?.value) +
      (word.owner_equal == null ? '' : ' · 첫 참조 ' + verdict(word.owner_equal)));
    if (word.quantity_before != null || word.quantity_after != null)
      text(box, '수량 후보 ' + poolCode(word.quantity_before) + ' → ' + poolCode(word.quantity_after));
    statusJump(feed, 'opening', word.opening, '앞선 기준');
    if (word.previous !== word.opening) statusJump(feed, 'previous', word.previous, '직전 기록');
  }
  statusJump(feed, 'next', route.next, '후속 기록');
  statusJump(feed, 'signal', route.signal, '같은 조합의 후속 신호');
  if (route.prior) statusJump(feed, 'prior', route.prior[0], '앞 구간과 비교', route.prior[1]);
  if (route.close) statusJump(feed, 'close', route.close[0], '다음 구간에서 대조', route.close[1]);
  if (feed.childElementCount) box.append(feed);
  text(box, '연결은 기록 순서를 따릅니다. 같은 번호가 다시 쓰일 수 있어 효과의 시작·끝은 미확정입니다.');
}
function statusSource(box, row, check) {
  poolHeader(box, '사망 기록의 출처 참조 · ' + statusReasons[check.status]);
  if (check.status === 'same_tick')
    text(box, '0 도달과 같은 기록 시각입니다. 지연 후보를 계산하지 않았습니다.');
  else text(box, '0 도달과의 기록 시차 ' + poolCode(check.delay) + '초 · 사망 틱의 선행 출처 ' +
    number(check.distinct) + '종');
  const word = n => refs[refAt(n, 1)];
  const add = table(box, ['기록', '출처 +4', '대조']);
  add('0430', refButton(word(row.seq)), '기준');
  add('0 도달', refButton(word(check.crossing)), verdict(check.original_equal));
  add('후속 후보', check.candidate_equal == null ? '보류' : refButton(word(check.first)), verdict(check.candidate_equal));
  if (check.status === 'multiple') text(box, '첫 값과 마지막 값은 대조군입니다. 후보를 선택하지 않았습니다.');
  if (check.member != null)
    text(box, '선행 집합에 ' + (check.member ? '포함' : '없음') + ' · 첫 값 ' + verdict(check.first_equal)
      + ' · 마지막 값 ' + verdict(check.last_equal));
  const links = el('div', null, 'line pool-jumps');
  statusJump(links, 'crossing', check.crossing, '0 도달');
  statusJump(links, 'input', check.first, '첫 입력');
  if (check.first !== check.last) statusJump(links, 'last', check.last, '마지막 입력');
  statusJump(links, 'candidate', check.candidate_spawn, '후보 생성');
  box.append(links);
  text(box, '기록의 참조값만 대조합니다. 실제 처치자·피해량과 같은 틱 안의 사건 순서는 미확인입니다.', 'warning');
}
function statusDetail(box, q) {
  const timer = q.timer, qty = q.quantity;
  const key = refs[refAt(q.opening, 2)];
  const keyHead = el('div', null, 'line pool-head');
  keyHead.append(refButton(key), el('strong', statusKinds[q.group]));
  box.append(keyHead);
  if (q.reason) {
    text(box, '비교 보류 · ' + statusReasons[q.reason], 'warning');
    if (q.repeat != null) text(box, '같은 번호와 조합은 보입니다. 같은 상태가 이어졌는지는 미확인입니다.');
  }
  else text(box, q.repeat == null ? '다음 구간 첫 틱에서 같은 키가 보이지 않습니다. 제거 여부는 미확정입니다.' :
    '다음 구간 첫 틱에서 같은 키·참조·종류를 다시 관측했습니다.');
  const trail = el('div', null, 'status-trail');
  function point(label, n, role) {
    const step = el('div');
    const tick = tickOf[n], tie = n - ticks[tick] + 1;
    step.append(el('small', label));
    statusJump(step, role, n, '기록');
    step.append(el('span', times(timeAt(n))), el('span', '틱 ' + tick + ' · ' + tie + '번째'));
    trail.append(step);
  }
  point('기준 키', q.opening, 'opening');
  if (timer && timer.from !== q.opening)
    point(timer.rule === 'renewal' ? '다른 키 신호' : '시간값 입력', timer.from, 'timer');
  if (q.previous !== q.opening && q.previous !== timer?.from) point('끝 입력', q.previous, 'previous');
  if (q.repeat != null) point('재관측', q.repeat, 'repeat');
  box.append(trail);
  if (timer) {
    const lead = timer.rule === 'renewal' ? '다른 키 시간값' : timer.rule === 'reset' ? '0441 입력' : '기준 시간값';
    poolHeader(box, lead + ' − 기록 경과 ' + poolCode(timer.elapsed) + '초', timer.close);
    const add = table(box, ['대조 방법', '예측', '관측', '결과']);
    add('경과 차감', poolCode(timer.projected), poolCode(timer.observed), verdict(timer.close));
    if (timer.observed != null) {
      if (timer.from !== q.opening) text(box, '초기값으로 계산 · ' + verdict(timer.initial_close));
      text(box, '입력값 유지 · ' + verdict(timer.hold_close) + ' · 허용차 ±0.05초');
    }
    const present = q.repeat != null;
    text(box, '재관측 예상 ' + (timer.predict_repeat ? '있음' : '없음') + ' · 실제 관측 ' +
      (present ? '있음' : '없음') + ' · ' + verdict(timer.predict_repeat === present),
      timer.predict_repeat === present ? 'hint' : 'warning');
    text(box, '양수 잔여값으로만 시험했습니다. 정확한 만료 시각은 알 수 없습니다.');
    if (timer.rule === 'renewal') text(box, '같은 참조·종류의 다른 키를 숫자 비교에만 썼습니다. 키는 합치지 않습니다.');
  } else if (q.timer_skip) text(box, '시간 비교 보류 · ' + statusReasons[q.timer_skip]);
  if (qty) {
    const label = qty.rule === 'assign' ? '0443 수량 대입' : '0447 차감 누계';
    poolHeader(box, label, qty.equal);
    text(box, '예측 ' + qty.projected + ' · 관측 ' + qty.observed + ' · 기준값 유지 ' + verdict(qty.unchanged));
    text(box, (qty.rule === 'assign' ? '입력에 1 더하기' : '마지막 입력만 차감') + ' · ' + verdict(qty.control_equal));
  }
}

function statusWindow(box, row, list) {
  const mismatch = q => q.timer?.close === false || q.quantity?.equal === false;
  const renewal = q => q.timer?.rule === 'renewal';
  const scopes = {
    all: ['모든 키', () => true],
    'status-renewal': ['다른 키 신호', renewal],
    'status-quantity': ['수량 대조', q => q.quantity],
    'status-mismatch': ['수치 불일치', mismatch],
    'status-held': ['비교 보류', q => q.reason],
    'status-presence-miss': ['재관측 예상 빗나감', q => q.timer && q.timer.predict_repeat !== (q.repeat != null)],
    'status-marker-repeat': ['표식 뒤 같은 번호', q => q.repeat != null && !['plain', 'edited'].includes(q.group)],
    'status-marker': ['표식이 있는 키', q => !['plain', 'edited'].includes(q.group)]
  };
  const comparisons = transitionScopes(row, scopes); // @transition-only
  const head = el('div', null, 'line pool-head');
  head.append(el('strong', '다음 구간 대조 · ' + number(list.length) + '개 키'));
  box.append(head);
  text(box, '새 구간의 첫 틱이 닫힌 뒤 확인한 결과입니다. 위 기록 번호는 대조가 가능해진 시점입니다.');
  const scope = el('select', null, 'status-scope');
  scope.setAttribute('aria-label', '구간에서 대조 항목 좁히기');
  const groups = new Map();
  for (const [key, [label, test]] of Object.entries(scopes)) {
    const indices = [];
    for (let i = 0; i < list.length; ++i) if (test(list[i])) indices.push(i);
    if (!indices.length) continue;
    groups.set(key, indices);
    scope.add(new Option(label + ' · ' + number(indices.length), key));
  }
  const menu = el('div', null, 'status-picker'), picker = el('select');
  picker.setAttribute('aria-label', '대조할 상태 키');
  const panel = el('div', null, 'status-observation');
  panel.setAttribute('aria-live', 'polite');
  const back = button('이전', () => move(-1)), next = button('다음', () => move(1));
  back.setAttribute('aria-label', '이전 키');
  next.setAttribute('aria-label', '다음 키');
  function move(delta) {
    picker.selectedIndex += delta;
    const i = Number(picker.value);
    lifetime.focus = [row.seq, i];
    back.disabled = !picker.selectedIndex;
    next.disabled = picker.selectedIndex === picker.length - 1;
    panel.replaceChildren();
    showTransition(panel, comparisons.get(list[i].opening), row.seq, i); // @transition-only
    statusDetail(panel, list[i]);
  }
  function populate(target) {
    const indices = groups.get(scope.value);
    picker.replaceChildren();
    for (const i of indices) {
      const q = list[i];
      const label = q.reason ? '보류' : mismatch(q) ? '수치 불일치' : q.quantity ? '수량' :
        renewal(q) ? '다른 키 신호' : statusKinds[q.group];
      picker.add(new Option((i + 1) + ' · ' + refs[refAt(q.opening, 2)] + ' · ' + label, i));
    }
    if (!indices.includes(target)) target = indices.find(i => renewal(list[i]) && list[i].repeat != null);
    if (target == null) target = indices.find(i => list[i].quantity || list[i].timer?.observed != null);
    picker.value = String(target ?? indices[0]);
    move(0);
  }
  const filter = $('group').value;
  chooseTransitionScope(row, scope, groups, filter); // @transition-only
  if (groups.has(filter)) scope.value = filter;
  scope.onchange = () => populate(null);
  picker.onchange = () => move(0);
  populate(lifetime.focus?.[0] === row.seq ? lifetime.focus[1] : null);
  menu.append(back, picker, next);
  box.append(scope, menu, panel);
}

function showStatus(row, parent) {
  const evidence = meta.status_evidence;
  const box = el('section', null, 'combat-section status-section');
  parent.append(box);
  if (evidence.unavailable) {
    text(box, '기록 순서나 시계가 불완전해 비교를 보류했습니다. 필드 탭에서 원래 값을 확인하세요.', 'warning');
    return;
  }
  const r = row.status_evidence || {}, route = lifetime.links.get(row) || {};
  if (r.source) statusSource(box, row, r.source);
  if (r.input || row.combat?.crossing) {
    poolHeader(box, r.input ? '0 도달 후 음수 입력' : '0 도달 후보');
    text(box, '후속 입력이 사망을 뜻하지는 않습니다. 출처와 실제 효과는 미확인입니다.');
    const rail = el('div', null, 'line pool-jumps');
    statusJump(rail, 'crossing', r.input?.crossing, '0 도달');
    statusJump(rail, 'later', route.later ?? combat.checks[row.seq], '후속 출처 대조');
    box.append(rail);
  }
  transitionReturn(box, row.seq); // @transition-only
  if (r.status) statusWord(box, row, r.status, route);
  if (r.window) statusWindow(box, row, r.window);
  if (!row.status_evidence && !row.combat?.crossing) text(box, '이 기록에서 연결된 상태 근거가 없습니다. 아래 필터로 대조할 구간을 선택하세요.');
  transitionSummary(box); // @transition-only
  statusFilters(box);
  text(box, '필터 숫자는 기록 수입니다. 구간 대조 기록 하나에 여러 키가 포함될 수 있습니다.');
}
