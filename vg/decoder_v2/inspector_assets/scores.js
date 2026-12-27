// Sparse comparison results. Forward jumps are display-only and never
// modify an earlier record or the JSON downloaded from that record.
const scorePanel = {rows: new Map(), filters: new Map(), links: new Map()};
const scoreLabels = {
  'amount-prior': '첫 A 직전 자원', 'amount-review': '자원식 불일치·모호',
  'score-source': '킬 칸 수신자', 'score-change': '두 후보가 갈린 기록',
  'actor-prior': '앞선 5초', 'actor-check': 'K·A 수신자 대조',
  'actor-difference': '선수 집합 차이', 'actor-held': '5초 대조 보류',
  'assist-prediction': '첫 보조값', 'assist-check': '어시스트 묶음',
  'score-unit': '점수 +1', 'score-pair': '직후 자원 대조', 'score-marker': '골드 입력 후보',
  'score-cs': 'CS 칸 수신자', 'score-mismatch': '불일치', 'score-held': '대조 보류'
};
const scoreReasons = {
  recipient: '팀 또는 수신자 중복', order: '카운터 순서', unresolved: '확인되지 않은 참조',
  no_k: 'K 입력 미확인', no_d: 'D 입력 미확인',
  gap: '시각 공백', section: '구간 경계', width: '지원 밖 길이', repeated: '수신자 중복',
  counter: '다른 점수 입력', subject: '사망 주체 불일치', overlap: '다른 사망 기록',
  team: '진영 충돌', capacity: '진영 인원 범위 밖', overflow: '인원 초과', roster: '명단 근거 부족',
  reused: '참조 재사용', unbound: '앞선 생성 미확인', identity: '생성 근거 충돌',
  action: '다른 사망 기록', lifetime: '개체 수명 경계', limit: '기록 시간 범위 끝', missing: '출처 또는 짝 누락',
  invalid_counter: '점수 연산 범위 밖', no_first_weight: '첫 보조값 미확인',
  no_marker: '선행 입력 없음', first_gold: '첫 골드 입력 조건 불충족',
  invalid_partner: '보조 입력 형식 불일치', invalid_gold: '골드 입력 형식 불일치'
};
async function loadScores() {
  const {rows, groups} = await unpack(data.scores);
  delete data.scores;
  const {links, filters} = scorePanel;
  scorePanel.rows = new Map(rows);
  for (const [key, list] of Object.entries(groups)) {
    filters.set(key, new Set(list));
    $('group').add(new Option(scoreLabels[key] + ' · ' + number(list.length), key));
  }
  function later(n, target, label) {
    if (n == null || n >= target) return;
    if (!links.has(n)) links.set(n, []);
    links.get(n).push([target, label]);
  }
  for (const [n, s] of rows) {
    later(s.amounts?.amount?.k_input, n, '첫 A로');
    later(s.amounts?.amount?.a_input, n, '첫 A로');
    later(s.amounts?.weight_check?.first, n, '보조값 확인');
    later(s.amounts?.count_check?.first, n, '개수 확인');
    for (const [, id] of s.context?.prior?.inputs || []) later(id, n, '이후 발신 후보');
    later(s.context?.check?.opening, n, 'K·A 대조');
    later(s.context?.hold?.opening, n, '5초 대조 보류');
    later(s.companion?.counter, n, '직후 대조');
    later(s.route?.action, n, '수신자 대조');
    later(s.route?.marker, n, '수신자 대조');
    later(s.subject?.action, n, '데스 입력');
    later(s.marker?.death, n, '골드 입력');
    later(s.share?.opening, n, '어시스트 대조');
    later(s.share?.first, n, '묶음 결과');
    later(s.route_hold?.action, n, '검사 중단');
    later(s.assist_hold?.opening, n, '묶음 보류');
  }
  const control = el('button', '점수 대조');
  control.type = 'button';
  control.dataset.tab = 'scores';
  $('tabs').prepend(control);
  combat.first = groups['score-change'][0] ?? groups['score-source'][0] ??
    groups['assist-check'][0] ?? groups['score-unit'][0] ?? combat.first;
}
function scoreJump(box, n, label) {
  if (n == null) return;
  const b = button(label + ' #' + n, () => {
    $('detail').focus({preventScroll: true});
    exact(n);
  }, 'subtle');
  b.dataset.scoreJump = n;
  box.append(b);
}
function scoreStrip(box, entries) {
  const line = el('dl', null, 'score-strip');
  for (const [label, value, tone] of entries) {
    const cell = el('div');
    cell.append(el('dt', label), el('dd', value, tone));
    line.append(cell);
  }
  box.append(line);
}
function scoreControls(box) {
  const rail = el('div', null, 'line score-filters');
  for (const [key, list] of scorePanel.filters) {
    const b = button(scoreLabels[key] + ' ' + number(list.size), () => {
      clearInputs();
      $('group').value = key;
      $('detail').focus({preventScroll: true});
      applyFilters();
    }, 'subtle');
    b.setAttribute('data-score-filter', key);
    b.disabled = !list.size;
    b.setAttribute('aria-pressed', String($('group').value === key));
    rail.append(b);
  }
  box.append(rail);
}
function showScores(row, parent) {
  const s = row.score_evidence || {}, c = meta.score_evidence.counts;
  if (meta.score_evidence.unavailable) {
    text(parent, '기록 시각을 검증하지 못해 점수 연결을 보류했습니다.', 'warning');
    return;
  }
  const jumps = el('div', null, 'line score-jumps');
  const card = el('section', null, 'score-card');
  const linked = new Set();
  const jump = (n, name) => {
    if (!linked.has(n)) scoreJump(jumps, n, name);
    linked.add(n);
  };
  const tone = v => v ? 'good' : 'caution';
  const check = v => v ? '일치' : '불일치';
  const header = (label, badge) => {
    const line = el('div', null, 'line score-title');
    line.append(el('strong', label), el('span', badge));
    card.append(line);
  };
  const calc = s.amounts || {};
  if (calc.amount) {
    const v = calc.amount;
    header('보조값을 읽기 전 · 첫 A', v.n == null ? '계산 보류' : 'n = ' + v.n);
    text(card, '첫 A 직전 자원이 K 직전 자원 ÷ (2 × n)과 같은지 확인합니다. ' +
      '한 번만 반올림하며 보상 규칙은 미확인입니다.');
    if (v.reason) text(card, v.reason === 'ambiguous' ? '여러 n이 들어맞습니다.' : '일치하는 n이 없습니다.', 'warning');
    jump(v.k_input, 'K 직전 자원'); jump(v.a_input, 'A 직전 자원');
  }
  for (const [label, v] of [['보조값의 n', calc.weight_check], ['구간 안 A 개수', calc.count_check]]) {
    if (!v) continue;
    header(label, v.equal == null ? '계산 보류' : check(v.equal));
    text(card, '앞선 두 자원값으로 계산한 n · ' + (v.n ?? '미확정') + ' / 관측 ' + v.actual);
    jump(v.first, '첫 A로');
  }
  const cx = s.context || {};
  const names = xs => xs.length ? xs.join(' · ') : '없음';
  if (cx.prior) {
    const p = cx.prior;
    header('앞선 5초의 발신 후보', '대상 ' + p.subject);
    text(card, '시각이 앞선 음수 입력 · ' + names(p.inputs.map(([who]) => who)));
    text(card, '같은 시각의 별도 입력 · ' + names(p.tied));
    text(card, '수신자 대조에는 앞선 시각만 씁니다. 같은 선수의 반복 입력은 한 번 셉니다.');
    for (const [who, n] of p.inputs) jump(n, who + ' 음수 입력');
  }
  if (cx.check) {
    const h = cx.check;
    const players = h.recipients.map(([p]) => p);
    const missed = players.filter(p => !h.expected.includes(p));
    const extra = h.expected.filter(p => !players.includes(p));
    header('앞선 5초와 K·A 수신자', check(h.equal));
    scoreStrip(card, [['후보', h.expected.length + '명'], ['관측', players.length + '명'],
      ['일치', players.length - missed.length + '명', tone(h.equal)]]);
    text(card, '발신 후보 · ' + names(h.expected));
    text(card, '구간 안 K·A 수신자 · ' + names(players));
    text(card, '대조 종료 · ' + scoreReasons[h.stop] + ' · 이 행부터 집계에서 제외했습니다.');
    if (h.stop === 'limit') {
      text(card, '사망 기록부터 다음 기록 시각까지 최대 0.1초만 비교합니다. 이후 입력이 더 있을 수 있습니다.');
      if (row.seq + 1 < total) jump(row.seq + 1, '범위 밖 다음 행');
    }
    if (!h.equal) text(card, '누락 ' + missed.length + '명 (' + names(missed) + ') · 추가 ' +
      extra.length + '명 (' + names(extra) + ')', 'warning');
    jump(h.opening, '앞선 근거'); jump(h.death, 'D 입력');
    h.recipients.forEach(([p, n], i) => jump(n, p + (i ? ' A +1' : ' K +1')));
  }
  if (cx.hold) {
    text(card, '앞선 5초 대조 보류 · ' + (scoreReasons[cx.hold.reason] || '판독 범위 밖'), 'warning');
    jump(cx.hold.opening, '앞선 근거');
  }
  const q = s.route;
  if (q && q.marker != null) {
    header('다음 킬 카운터를 받은 선수', q.later ? '다음 기록 시각' : '같은 기록 시각');
    scoreStrip(card, [['사망 기록 출처', q.source ?? '영웅 외', tone(q.raw_equal)],
      ['첫 골드 입력', q.marker_player, tone(q.marker_equal)], ['실제 K +1', s.score.player]]);
    text(card, '출처 ' + check(q.raw_equal) + ' · 골드 수신자 ' + check(q.marker_equal) +
      (q.immediate ? ' · 바로 다음 행' : ' · 사이에 다른 기록 있음'));
    jump(q.input, '앞선 음수 입력'); jump(q.action, '사망 기록');
    jump(q.death, '데스 입력'); jump(q.marker, '골드 입력');
  } else if (q) {
    header('CS 입력과 앞선 출처', check(q.raw_equal));
    text(card, '출처 ' + q.source + ' · 다음 CS +1 ' + s.score.player + ' · 대상 종류는 미확인');
    jump(q.action, '사망 기록');
  }
  if (s.share) {
    const h = s.share;
    header('어시스트 입력 수', check(h.equal));
    scoreStrip(card, [['첫 보조값', '1 / ' + h.predicted], ['예상', h.predicted + '건'],
      ['관측', h.observed + '건', tone(h.equal)]]);
    text(card, '첫 값 하나로 수를 예상했습니다. ' +
      (h.weights_complete ? '모든 보조값이 같습니다.' : '뒤따른 값이 다르거나 일부가 없습니다.'));
    jump(h.opening, '킬 입력'); jump(h.first, '첫 보조값');
    for (const [i, player] of h.members) jump(i, player + ' A +1');
  }
  if (s.action) {
    const a = s.action;
    header('사망 기록의 두 참조', '0430');
    text(card, '주체 ' + (a.subject ?? '영웅 외') + ' · 출처 ' +
      (a.source ?? (a.source_origin == null ? '미확인' : '영웅 외')));
    jump(a.origin, '주체 생성'); jump(a.source_origin, '출처 생성'); jump(a.input, '앞선 음수 입력');
  }
  if (s.marker) {
    header('첫 골드 수신자 · ' + s.marker.player, '확인 전 후보');
    text(card, '이 입력 이후 첫 킬 카운터의 수신자와 대조합니다.');
    jump(s.marker.action, '사망 기록'); jump(s.marker.death, '데스 입력');
  }
  if (s.score) {
    const p = s.score;
    text(card, p.player + ' · ' + p.kind + ' +1 · 다음 행에서 같은 선수의 자원 ' + p.expected + '을 검사합니다.');
    jump(p.origin, '기준 관측');
    if (s.subject) {
      text(card, '앞선 사망 주체와 ' + check(s.subject.equal));
      jump(s.subject.action, '사망 기록');
    }
  }
  if (s.companion) {
    const m = s.companion;
    header(m.player + ' · ' + m.kind + ' 직후 자원 ' + m.expected,
      m.status === 'late' ? '시간 범위 밖' : check(m.status === 'match'));
    if (m.status === 'late')
      text(card, '바로 다음 행이지만 비교 시한을 넘겨 보조값의 일치 여부를 판단하지 않았습니다.', 'warning');
    jump(m.counter, '점수 입력');
  }
  if (s.forecast) {
    text(card, '첫 보조값으로 예상한 전체 ' + s.forecast.total + '건 중 이후 ' + s.forecast.remaining + '건을 예상합니다.');
    jump(s.forecast.opening, '묶음 시작');
  }
  for (const p of [s.assist_hold, s.pair_hold, s.route_hold, s.held]) {
    if (!p) continue;
    text(card, '대조 보류 · ' + (scoreReasons[p.reason] || '판독 범위 밖'), 'warning');
    jump(p.opening ?? p.action ?? p.counter, '시작 기록');
  }
  for (const [n, name] of scorePanel.links.get(row.seq) || []) jump(n, name);
  if (!card.childElementCount) text(card, '이 행에는 점수 대조가 없습니다. 아래에서 이동할 기록을 고르세요.');
  if (jumps.childElementCount) card.append(jumps);
  parent.append(card);
  if (c['held.width']) text(parent, '지원하지 않는 길이의 입력이 섞여 있어 일부 대조를 보류했습니다.', 'warning');
  text(parent, '숫자 입력의 순서와 수신자를 대조합니다. 실제 킬·피해량·보상 배분은 미확정입니다.');
  scoreControls(parent);
  const all = el('details', null, 'score-notes');
  all.append(el('summary', '전체 대조 결과와 제외 기준'));
  const countAt = k => number(c[k] || 0);
  const frac = (v, n) => c[n] ? countAt(v) + ' / ' + countAt(n) : '대조 없음';
  text(all, '킬 칸 · 출처 ' + frac('K.raw_equal', 'K.paired') + ' → 골드 입력 ' +
    frac('K.marker_equal', 'K.paired') + ' · 개선 ' + countAt('K.help') + ' · 악화 ' + countAt('K.hurt'));
  text(all, '어시스트 개수 ' + frac('share.equal', 'share.checks') + ' · CS 수신자 ' +
    frac('CS.source_equal', 'CS.source_checks') + ' · 각 값은 비교 가능한 건수 기준입니다.');
  text(all, '같은 조각 안에서 시작 시각과 바로 다음 기록 시각만 봅니다. ' +
    '최대 0.1초이며 공백과 수명 경계를 넘지 않습니다. 보조 입력은 각각 직후 한 행만 봅니다.');
  const ac = meta.score_evidence.actor_context;
  const u = key => number(ac.counts[key] || 0);
  text(all, '앞선 5초 · 영웅 사망 기록 ' + u('actions') + '건 중 ' +
    u('checks') + '건 대조 · 발신 후보와 K·A 수신자 전체 일치 ' + u('earlier.exact') + '건');
  text(all, '관측 수신자 ' + u('recipients') + '명 중 ' + u('earlier.hit') +
    '명 포함 · 누락 ' + u('earlier.missing') + '명 · 추가 ' + u('earlier.extra') + '명 (구간별 합계)');
  text(all, '같은 시각도 포함할 때 전체 일치로 바뀐 구간 ' + u('plus_tied.helps') +
    '건 · 불일치로 바뀐 구간 ' + u('plus_tied.hurts') + '건');
  text(all, '5초 관측 부족 ' + u('skip.history') + '건 · 수명 근거 부족 ' + u('skip.lifetime') +
    '건 · 명단 근거 부족 ' + u('skip.roster') + '건 · 시작 후 미완료 ' +
    number((ac.counts.open || 0) - (ac.counts.checks || 0)) + '건');
  text(all, 'K +1 ' + countAt('K.unit') + '건 중 ' + countAt('K.paired') + '건만 출처와 골드 후보를 모두 대조했습니다. 영웅 외 출처 ' +
    countAt('K.nonhero.paired') + '건, 골드 입력의 기록 시각이 앞선 경우 ' + countAt('K.marker_earlier_stamp') + '건입니다.');
  if (c['held.width']) text(all, '지원하지 않는 길이 ' + countAt('held.width') + '건에서 대조를 중단했습니다.', 'warning');
  const audit = meta.score_evidence.amounts;
  const amount = k => number(audit.counts[k] || 0);
  text(all, '첫 A ' + amount('first') + '건 · 두 자원값을 대조한 경우 ' + amount('ready') +
    '건 · n을 하나로 계산한 경우 ' + amount('predicted') + '건');
  for (const [value, tag] of [['weight', '보조값'], ['count', '구간 안 실제 개수']]) {
    const compared = amount(value + '.checks');
    text(all, tag + '와 일치 ' + amount(value + '.equal') + ' / ' + compared +
      ' · 확인 가능한 기준 ' + amount(value + '.available') + '건');
  }
  text(all, '자원식 대조에서 개수 집계 보류 ' + amount('count.held') + '건 · 사유는 시작·종료 행에서 확인하세요.');
  const pending = meta.score_evidence.pending;
  if (audit.pending || ac.pending || Object.values(pending).some(Boolean))
    text(all, '마지막에 닫히지 않은 검사가 있어 분모에서 제외했습니다.', 'warning');
  parent.append(all);
}
