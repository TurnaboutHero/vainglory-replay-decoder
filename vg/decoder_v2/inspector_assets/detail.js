let tab = 'fields', chosen = '', selectedRow;
const jumpLink = n => button('#' + n, () => exact(n));
const text = (parent, s, css = 'hint') => parent.appendChild(el('p', s, css));
const times = t => t == null ? '미확인' : fixed(t) + '초';
function cell(tr, value) {
  const td = el('td');
  if (value instanceof Node) td.append(value);
  else td.textContent = value ?? '미확인';
  tr.append(td);
  return td;
}
function table(parent, labels) {
  const t = el('table'), tr = el('tr');
  for (const key of labels) tr.append(el('th', key));
  t.createTHead().append(tr);
  const body = t.createTBody();
  parent.append(t);
  return (...values) => {
    const r = el('tr');
    for (const value of values) cell(r, value);
    body.append(r);
    return r;
  };
}
function refButton(label) {
  return button(label, () => {
    clearInputs();
    $('ref').value = label;
    applyFilters(true);
  }, 'token');
}
function showFields(row, parent) {
  const v = variant(row.seq);
  const key = row.fields.find(f => f.name === 'index')?.value;
  if (v.projection) text(parent, '후보 필드 포함 · 수치와 참조의 일치만 비교합니다. 효과와 인과관계는 미확인입니다.', 'note');
  if (row.link) showLink(parent, row.link);
  if (v.kind === 'paired_word')
    text(parent, '참고 클래스가 투사체와 연결됩니다. 발사·폭발의 실제 실행, 적중 대상과 피해량은 미확인입니다.');
  const variantText = v.reference_name ? ' · 참고 클래스 ' + v.reference_name : '';
  if (v.reference_family && !v.kind) text(parent, '참고 분류 ' + v.reference_family + ' · 실행 결과 미확인');
  text(parent, (v.source ? '근거 ' + v.source : '지원하는 필드 없음') + variantText);
  if (v.kind === 'attribute_operand' || v.kind === 'resource_operand') {
    const name = (v.kind === 'attribute_operand' ? attrNames : resourceNames)[key] || '종류 ' + key;
    const mode = row.fields.find(f => f.name === 'mode').value;
    const operand = row.fields.find(f => f.name === 'operand').value;
    text(parent, name + ' · ' + (mode ? '대입' : '가산') + ' ' + (operand ?? '미확인')
         + '  /  적용 전 연산값', 'note');
  }
  const limit = {death_action: '사망 동작의 출처 참조로 킬을 획득한 선수를 확정할 수 없습니다.',
    impact_operand: '기록된 연산값입니다. 실제 피해량과 회복량은 확인되지 않았습니다.',
    end_request: '종료를 요청한 기록입니다. 승리 팀과 종료 시각은 미확인입니다.',
    buff_reference_words: '두 참조값의 선행 생성 기록을 찾습니다. 시전자·대상·효과 적용과 지속 시간은 미확인입니다.',
    level_request: '레벨 증가 요청입니다. 처리 결과는 레벨 · XP에서 따로 검토하세요.',
    hero_snapshot: '반복 상태는 대조용입니다. 후속 관측으로 예측값을 덮어쓰지 않습니다.'};
  if (limit[v.kind]) text(parent, limit[v.kind], 'note');
  if (row.fields.length) {
    const add = table(parent, ['필드', '범위', '형식', '기록값']);
    for (const f of row.fields) {
      let value = typeof f.value === 'string' ? refButton(f.value) : f.value;
      if (f.prior_spawn != null) {
        const group = el('div', null, 'line');
        const link = jumpLink(f.prior_spawn);
        link.title = '같은 숫자가 처음 등장한 생성 기록';
        group.append(value, link);
        value = group;
      }
      const label = el('span', names[f.name] || f.name);
      if (names[f.name]) label.append(el('small', f.name));
      add(label, '[' + f.start + ', ' + f.end + ')', f.encoding, value);
    }
  } else {
    text(parent, '코드와 길이에 맞는 필드 판독 규칙이 없습니다. 기록 경계와 순서는 보존했습니다.', 'note');
  }
  if (row.fields.some(f => f.prior_spawn != null))
    text(parent, '#은 앞서 같은 개체 번호를 기록한 첫 생성 위치입니다. 현재 생존이나 개체의 연속성을 뜻하지 않습니다.');
  const residual = v.unparsed.map(([a, b]) => '[' + a + ', ' + b + ')').join('  ');
  text(parent, '미판독 구간  ' + (residual || '없음') + ' · 페이로드 시작 기준, 끝 바이트 제외');
  text(parent, '시각 비트  ' + hex(row.timestamp_bits).replace('0x', '').padStart(8, '0') +
       '  ·  기록 시각 ' + row.record_time + '초');
}
function display(v) {
  if (v == null) return '—';
  if (Array.isArray(v)) {
    if (!v.length) return '빈 목록';
    return v.map(item => (item.name || '정의 ' + item.definition_id) + ' ×' + item.quantity).join(' · ');
  }
  return String(v);
}
function playerChooser(parent, row, xp, subject) {
  let players = meta.players.filter(p => xp ? xpRows.has(p.key) : columns[p.key]);
  if (!players.length) {
    text(parent, '지금 열람할 수 있는 선수별 근거가 없습니다. 시계와 명단의 지원 범위를 확인하세요.', 'note');
    return null;
  }
  const ref = subject || refs[refAt(row.seq)];
  const active = players.find(p => p.key === chosen) || players.find(p => p.key === ref) || players[0];
  const box = el('div', null, 'line picker');
  const sel = el('select');
  sel.setAttribute('aria-label', '상태를 비교할 선수');
  sel.id = 'player';
  sel.add(new Option('기록에 따라 선택', ''));
  for (const p of players) sel.add(new Option(p.key + (p.hero ? ' · ' + p.hero : ''), p.key));
  sel.value = active.key === chosen ? chosen : '';
  sel.onchange = () => { chosen = sel.value; drawDetail(row); $('player')?.focus(); };
  box.append(sel, refButton(active.key), el('strong', active.hero || '영웅 미확인'));
  parent.append(box);
  return active.key;
}
function showState(row, parent) {
  const key = playerChooser(parent, row, false);
  if (!key) return;
  const a = row.before[key] || {}, b = row.after[key] || {};
  const add = table(parent, ['지표', '직전', '직후', '판독 · 근거']);
  for (const [name, label] of Object.entries(stateLabels)) {
    const r = b[name];
    const info = el('div');
    if (!r) info.append(el('small', '미관측'));
    else {
      const note = r.fresh ? {baseline:'기준', unchanged:'동일값', changed:'변화'}[r.relation] : '이전값';
      info.append(el('small', note + (r.operation === 'checkpoint' ? ' · 대조' : '')), jumpLink(r.source));
    }
    const line = add(label, display(a[name]?.value), display(r?.value), info);
    if (r?.fresh) line.className = 'observed';
  }
  text(parent, '근거 번호를 눌러 원래 관측으로 이동합니다. 미관측은 0으로 계산하지 않습니다.');
  text(parent, '골드는 기록 자원값입니다. 아이템은 관측 보유 상태이며 구매·판매·사용 시점을 증명하지 않습니다.');
}
const modelLabels = {seed:'초기 관측', check:'후속 관측 대조', stop:'검사 중단', delta_one:'레벨 증가 요청 반영',
  xp_progress_add:'XP 가산', xp_progress_set:'XP 대입', base_required_add:'필요 XP 가산',
  base_required_set:'필요 XP 대입', base_level_add:'기본 레벨 가산', base_level_set:'기본 레벨 대입'};
function showModel(row, parent) {
  const key = playerChooser(parent, row, true);
  if (!key) return;
  const rows = xpRows.get(key);
  const i = latest(rows, row.seq);
  const nav = el('div', null, 'line compare-links');
  let prior, future;
  for (const [n, op] of rows) if (op === 'check') {
    if (n < row.seq) prior = n;
    if (n > row.seq) { future = n; break; }
  }
  if (prior != null) nav.append(button('← 이전 대조 #' + prior, () => { chosen = key; exact(prior); }));
  if (future != null) nav.append(button('다음 대조 #' + future + ' →', () => { chosen = key; exact(future); }));
  if (i < 0) text(parent, '이 위치까지 사용할 수 있는 초기 관측이 없습니다.', 'note');
  else {
    const [n, op, values, extra] = rows[i];
    const heading = el('p', null, 'note');
    heading.append(jumpLink(n), ' · ' + (modelLabels[op] || op) + (n !== row.seq ? ' · 이전 기록' : ''));
    parent.append(heading);
    if (op === 'stop') text(parent, '이후 예측 보류 · ' + extra);
    else {
      const isCheck = op === 'check' && n === row.seq;
      const add = table(parent, ['항목', op === 'seed' ? '초기값' : '계산값', '대조 관측', '일치']);
      for (const [k, f] of meta.progression.fields.entries()) {
        const field = row.fields.find(v => v.name === f);
        add(names[f], values[k], isCheck ? field?.value : '—', isCheck ? (extra[k] ? '일치' : '불일치') : '—');
      }
    }
  }
  if (row.interval?.player === key) showInterval(parent, row.interval);
  parent.append(nav);
  const m = meta.progression;
  text(parent, '전체 선수 후속 대조 ' + number(m.comparisons_per_field) + '건 · 불일치가 있는 지점 ' +
       number(m.counts.drift || 0) + '건');
  text(parent, '첫 상태와 기록 연산으로 계산한 제한적 모델입니다. 이후 관측값으로 보정하지 않습니다. 실제 레벨·경험치 표시와 패치는 미검증입니다.');
}
function drawDetail(row) {
  selectedRow = row;
  $('seq').textContent = '#' + row.seq;
  $('selected').textContent = hex(row.opcode) + '  ' + titleOf(variant(row.seq));
  const facts = $('facts');
  facts.replaceChildren();
  for (const [name, value] of [
    ['기록 시각', times(row.record_time)], ['추정 경기 시각', times(row.projected_time)],
    ['틱 · 순번', row.tick + ' · ' + (row.tie + 1) + '/' + (endOfTick(row.tick) - ticks[row.tick] + 1)],
    ['조각 · 내부 번호', row.section + ' · ' + row.index],
    ['조각 내 오프셋', number(row.offset) + ' B'], ['전체 · 페이로드', row.length + ' · ' + row.payload_length + ' B']
  ]) {
    const box = el('div');
    box.append(el('dt', name), el('dd', value));
    facts.append(box);
  }
  if (row.file_offset != null) {
    const coordinate = el('div');
    coordinate.append(el('dt', '파일 내 오프셋'), el('dd', number(row.file_offset) + ' B'));
    facts.append(coordinate);
  }
  const parent = $('body');
  parent.replaceChildren();
  for (const t of document.querySelectorAll('[data-tab]')) t.setAttribute('aria-pressed', t.dataset.tab === tab);
  if (gapSet.has(row.seq)) text(parent, '공백 이후 첫 기록입니다. 이전 상태를 이어 붙이지 않았습니다.', 'warning');
  const reasons = {inventory_gate:'보유 상태의 복원 조건 미충족', inventory_order:'같은 보유 항목의 순서 차이',
    inventory_count:'보유 항목 수 차이 또는 범위 초과', inventory_entries:'아이템 종류·인스턴스·수량 중 차이',
    unbased_operation:'연산 기준값 미확인', checkpoint_disagreement:'반복 관측과 기존 상태의 값 차이'};
  for (const [field, reason] of row.notes)
    text(parent, (names[field] || field) + ' · ' + reasons[reason] + ' · 새 기준값으로 사용하지 않았습니다.', 'warning');
  if (tab === 'scores') showScores(row, parent); // @score-only
  if (tab === 'events') showEvents(row, parent); // @events-only
  if (tab === 'encounters') showEncounter(row, parent); // @encounters-only
  if (tab === 'scales') showScales(row, parent); // @scales-only
  if (tab === 'boundaries') showBoundaries(row, parent); // @boundary-only
  if (tab === 'combat' && combat) showCombat(row, parent);
  if (tab === 'status' && meta.status_evidence) showStatus(row, parent); // @status-only
  if (tab === 'advancement' && advancement) showAdvancement(row, parent);
  if (tab === 'fields') showFields(row, parent);
  if (tab === 'state') showState(row, parent);
  if (tab === 'xp') showModel(row, parent);
  if (tab === 'evidence' && extended) showEvidence(row, parent);
  if (tab === 'vectors' && extended) showVectors(row, parent);
  if (tab === 'raw' && meta.private_bytes) {
    text(parent, '비공개 · 헤더를 포함한 원본입니다. 공유하지 마세요.', 'warning');
    const bytes = row.wire_hex.match(/.{2}/g);
    const lines = [];
    for (let i = 0; i < bytes.length; i += 16)
      lines.push((row.offset + i).toString(16).padStart(8, '0') + '   ' + bytes.slice(i, i + 16).join(' '));
    parent.append(el('pre', lines.join('\n')));
  }
  $('detail').setAttribute('data-record', row.seq);
}
