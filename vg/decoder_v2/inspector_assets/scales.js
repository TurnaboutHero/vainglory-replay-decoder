// V10 navigation is separate from the frozen row objects used by export.
const scalePanel = {rows:new Map(), filters:new Map(), links:new Map()};
const scaleNames = {
  'scale-gain':'새로 일치', 'scale-loss':'새로 불일치', 'scale-miss':'계속 불일치',
  'scale-direction':'수신 불일치', 'scale-held':'보류', 'scale-transfer':'다른 수신자',
  'scale-transition':'시점 차이', 'scale-check':'첫 입력', 'scale-open':'사전 예측'
};
const scaleReasons = {
  no_history:'같은 수신자의 앞선 입력이 없습니다.', different_form:'두 기록의 형식 키가 다릅니다.',
  marker_hold:'상태 기록에 모순이나 공백이 있습니다.', tied_markers:'같은 시각에 여러 상태가 기록됐습니다.',
  unsupported_width:'기록 길이가 지원 범위를 벗어났습니다.', unsupported_timer:'시간값을 해석할 수 없습니다.',
  reused_key:'상태 키가 중복됩니다.', edited_key:'상태 키가 수정됐습니다.',
  insufficient:'비교할 다른 수신자 둘이 없습니다.', held_sample:'상태 기록을 구분하지 못했습니다.',
  tied_samples:'비교 입력 두 건의 기록 시각이 같습니다.', disagreement:'두 수신자의 비율이 다릅니다.'
};
const scaleNumber = v => v == null ? '—' : String(Number(v.toPrecision(8)));

async function loadScales() {
  const {rows, groups} = await unpack(data.scales);
  delete data.scales;
  scalePanel.rows = new Map(rows);
  for (const [k, ids] of Object.entries(groups)) {
    scalePanel.filters.set(k, new Set(ids));
    $('group').add(new Option(scaleNames[k] + ' · ' + number(ids.length), k));
  }
  for (const [n, r] of rows) {
    const link = (id, name) => {
      if (id == null || id >= n) return;
      if (!scalePanel.links.has(id)) scalePanel.links.set(id, new Map());
      scalePanel.links.get(id).set(n, name);
    };
    link(r.check?.opening, '첫 입력');
    link(r.opening?.source.marker, '관련 예측');
    link(r.check?.source.marker, '관련 입력');
    for (const i of r.opening?.transfer?.inputs || []) link(i, '다른 수신자 비교');
  }
  const tabButton = el('button', '입력 비교');
  tabButton.type = 'button';
  tabButton.dataset.tab = 'scales';
  $('tabs').prepend(tabButton);
  combat.first = groups['scale-gain'][0] ?? groups['scale-loss'][0] ?? groups['scale-miss'][0] ??
    groups['scale-transfer'][0] ?? groups['scale-check'][0] ?? rows[0]?.[0] ?? combat.first;
}

function scaleFilters(parent) {
  const rail = el('div', null, 'mag-rail');
  for (const [key, title] of Object.entries(scaleNames)) {
    const size = scalePanel.filters.get(key).size;
    const active = $('group').value === key;
    const b = button(title + ' · ' + number(size), () => {
      clearInputs();
      $('group').value = active ? '' : key;
      $('detail').focus({preventScroll:true});
      applyFilters(active);
    }, 'subtle');
    b.disabled = !size;
    b.dataset.scaleFilter = key;
    b.setAttribute('aria-pressed', String(active));
    rail.append(b);
  }
  parent.append(rail);
}

function showScales(row, parent) {
  const info = meta.scale_evidence;
  if (info.unavailable) {
    const reasons = {record_gap:'기록 공백', incomplete_framing:'조각 누락 또는 불완전한 기록',
                     invalid_record_order:'기록 순서 오류', unsupported_roster:'명단 미확인'};
    text(parent, (reasons[info.unavailable] || '자료 부족') + ' · 입력 비교를 보류했습니다.', 'warning');
    return;
  }
  const r = row.scale_evidence || {}, q = r.check;
  const index = q?.opening ?? row.seq;
  const o = scalePanel.rows.get(index)?.opening;
  const p = encounterPanel.rows.get(index)?.launch;
  const result = row.encounter_evidence?.launch_check;
  const box = el('section', null, 'mag-card');
  const note = s => text(box, s, 'event-note');
  const jumps = new Map();
  const jump = (i, name) => {
    if (i != null && i !== row.seq && !jumps.has(i)) jumps.set(i, name);
  };
  const state = {inside:'남은 시간 양수', elapsed:'시간 경계 지남', unseen:'표지 미관측', held:'보류'};
  const describe = (label, s) => {
    const extra = s.remaining == null ? '' : ' · ' + fixed(s.remaining) + '초';
    const tie = s.same_stamp ? ' · 같은 시각 ' + s.same_stamp + '건 제외' : '';
    note(label + '　' + state[s.state] + extra + tie + (s.reason ? ' · ' + (scaleReasons[s.reason] || '모호한 표지') : ''));
    jump(s.marker, label + ' 표지');
  };
  const label = {gain:'새로 일치', loss:'새로 불일치', retained:'두 예측 모두 일치', miss:'계속 불일치',
                 held:'표지 해석 보류', withheld:'첫 입력 보류', unknown:'같은 수신자 비교 불가'};
  const title = el('div', null, 'event-title');
  title.append(el('strong', q ? '첫 041E 입력' : o ? '040D 기록 시점' : '연결된 입력 탐색'));
  if (q) {
    const badge = q.direction === 'false' ? '수신 불일치' : label[q.change];
    title.append(el('span', badge, q.test === 'true' ? 'pass' : q.test === 'false' ? 'inspect' : ''));
  }
  box.append(title);
  if (o) {
    const strip = el('div', null, 'mag-strip');
    const metric = (title, v, status) => {
      const block = el('div');
      if (status) block.dataset.verdict = status;
      block.append(el('small', title), el('b', scaleNumber(v)));
      if (status) block.append(el('span', encounterStatus[status]));
      strip.append(block);
    };
    metric('기존 예측', p.expected, q?.baseline);
    metric('표지 반영', o.expected, q?.test);
    metric('기록 원값', result?.operand, q?.direction === 'false' ? 'false' : null);
    box.append(strip);
    note('예측은 크기입니다. 첫 041E가 같은 수신자의 음수일 때만 절댓값과 비교합니다. 실제 피해량·회복량·처치자는 미확정입니다.');
    if (o.reason) note(scaleReasons[o.reason]);
    if (q?.direction === 'false') note('첫 행의 수신자가 다릅니다. 뒤에 일치하는 행이 있어도 판정을 바꾸지 않습니다.');
    const prior = scalePanel.rows.get(o.prior_input)?.check;
    if (prior) describe('이전 입력의 발신자', prior.source);
    describe('예측 시점의 발신자', o.source);
    if (o.expected != null) {
      const weight = mark => mark.state === 'inside' ? '1.2' : '1';
      note('기존 예측 × ' + weight(o.source) + ' (이번 발신) ÷ ' + weight(prior.source) + ' (이전 입력)');
    }
    note('종류 217의 시간값이 양수로 남으면 배율 1.2를 시험합니다. 표지를 못 본 경우의 배율 1은 가정입니다.');
    jump(o.prior_input, '이전 입력');
    jump(q?.opening, '사전 예측');
    if (o.transfer) {
      const v = o.transfer;
      if (v.reason) note('다른 수신자 비교 보류 · ' + scaleReasons[v.reason]);
      else {
        note('별도 비교 · 다른 수신자 두 곳의 이전 비율로 구한 크기 ' + scaleNumber(v.expected) +
             (q ? ' · ' + encounterStatus[q.transfer_test] : ''));
        note('같은 수신자의 미확인 값은 그대로 유지합니다.');
      }
      for (const i of v.inputs) jump(i, '비교 표본');
    }
    if (q) {
      const d = el('details', null, 'mag-detail');
      d.append(el('summary', '시점 진단과 대조군'));
      text(d, '입력 직전까지 관측한 표지를 쓰면 ' + scaleNumber(q.diagnostic) + ' · ' +
           encounterStatus[q.diagnostic_test] + '. 사전 예측 점수에는 반영하지 않습니다.');
      const names = {reverse:'배율 반전', receiver:'수신자 표지', both_launch:'이전 발신 시점', stale:'시간 경계 무시'};
      for (const [k, answer] of Object.entries(q.controls))
        text(d, names[k] + '　' + scaleNumber(o.controls[k]) + ' · ' + encounterStatus[answer]);
      if (q.same_stamp_previous != null) {
        const name = q.different_sender == null ? '발신자 미확인' : q.different_sender ? '다른 발신자' : '같은 발신자';
        text(d, '앞선 동일 시각 입력 · ' + name);
      }
      if (q.step) {
        const line = xs => xs.map(scaleNumber).join(' / ');
        text(d, '첫 041E 수신자의 조건부 자원 계산 ' + (q.step.before.length === 3 ? '(0 / 4 / 5)' : '(단일 값)'));
        text(d, line(q.step.before) + ' → ' + line(q.step.predicted));
      }
      box.append(d);
      jump(q.source.marker, '입력 전 표지');
      jump(q.same_stamp_previous, '같은 시각 앞선 행');
      jump(q.step?.previous, '이전 자원 행');
    }
  } else {
    note('이 행에서는 크기를 예측하지 않습니다. 아래의 연결 행이나 필터에서 비교할 기록을 선택하세요.');
  }
  const links = scalePanel.links.get(row.seq);
  if (links) {
    for (const [n, name] of [...links].slice(0, 6)) jump(n, name);
    if (links.size > 6) note('연결된 후속 ' + number(links.size) + '건 중 처음 6건만 바로 표시합니다.');
  }
  const rail = el('div', null, 'event-steps');
  for (const [n, name] of jumps) {
    const b = button('', () => { $('detail').focus({preventScroll:true}); exact(n); }, 'subtle');
    b.dataset.scaleJump = n;
    b.append(el('span', name), el('small', '#' + n + ' · ' + fixed(timeAt(n)) + '초'));
    rail.append(b);
  }
  if (jumps.size) box.append(rail);
  parent.append(box);
  scaleFilters(parent);
}
