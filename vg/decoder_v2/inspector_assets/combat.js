// V4 keeps row details in the two-page wire cache. Only navigation and
// the sparse player columns are unpacked up front.
const combatNames = {
  'hp-observed': '상태 관측', 'hp-step': '체력·보호 계산', 'hp-change': '수치 변화',
  'hp-check': '다음 관측 대조', 'zero-crossing': '영점 도달', 'source-check': '사망 출처 대조',
  play: '능력 입력', projectile: '투사체 참조', 'impact-test': '충격 연결 반례 검사',
  'combat-review': '검토·계산 중단', 'hp-timing': '관측 경계 대조',
  'timing-distinct': '경계별 예측 차이', 'combat-mismatch': '상태·출처 불일치'
};
async function loadCombat() {
  combat = await unpack(data.combat);
  delete data.combat;
  combat.flags = new Map();
  for (const [bit, [key, count]] of combat.counts.entries()) {
    $('group').add(new Option(combatNames[key] + ' · ' + number(count), key));
    combat.flags.set(key, 1 << (bit + 1));
  }
  const control = el('button', '전투 검증');
  control.type = 'button';
  control.dataset.tab = 'combat';
  $('tabs').prepend(control);
  Object.assign(names, {
    health_word: '체력 후보', pool_4: '보호 수치 4', pool_4_mirror: '수치 4 사본', pool_5: '보호 수치 5',
    capacity_base: '기본 상한 후보', capacity_bonus: '추가 상한 후보', capacity_scale: '상한 배율 입력',
    alternate_pool: '추가 자원 입력', entity_control_word: '인접 대조값',
    ability_index: '능력 선택 번호', presentation_a: '표시 바이트 A', presentation_b: '표시 바이트 B',
    effect_key: '효과 키 후보', short_word: '짧은 코드', compact_tag_1: '참조 A', compact_tag_2: '참조 B',
    compact_tag_3: '참조 C', control_byte: '제어 바이트', target_ref: '대상 참조',
    original_slot: '기존 슬롯', replacement_slot: '교체 슬롯', override_control: '교체 제어 입력',
    request_flag: '요청 플래그'
  });
  titles.target_word = '대상 참조 요청';
}
function poolsAt(seq, before) {
  const out = {}, floor = combat.starts[latest(combat.starts, seq)]?.[0];
  for (const [key, steps] of Object.entries(combat.history)) {
    const v = steps[latest(steps, seq - Number(before))];
    if (v && v[0] >= floor && v[2] != null) {
      const [at, source, value, capacity] = v;
      out[key] = {at, source, value, capacity};
    }
  }
  return out;
}
function addCombat(row, item) {
  if (item[2]) row.combat = item[2];
  if (item[3]) row.pool_timing = item[3];
  row.combat_before = poolsAt(row.seq, true);
  row.combat_after = poolsAt(row.seq, false);
}
const poolCode = value => value == null ? '미확인' :
  Number.isInteger(value) ? exactPool(value) : Number(value.toFixed(4)).toString();
const exactPool = value => Object.is(value, -0) ? '-0' : String(value);
const verdict = x => x == null ? '비교 보류' : (x ? '일치' : '불일치');
function poolJump(box, pairs) {
  const rail = el('div', null, 'line witness pool-jumps');
  for (const [label, n] of pairs) {
    if (n == null) continue;
    const b = button(label + ' #' + n, () => {
      $('detail').focus({preventScroll: true});
      exact(n);
    }, 'subtle');
    b.dataset.jump = n;
    rail.append(b);
  }
  if (rail.childElementCount) box.append(rail);
}
function poolCompare(parent, rows) {
  const multi = rows[0][1].length === 3;
  const add = table(parent, multi ? ['근거', '체력 후보', '보호 4', '보호 5'] : ['근거', '상태값 +36']);
  // Tiny differences must remain legible without hover on touch devices.
  const expand = rows[0][1].map((_, i) => {
    const column = rows.map(r => r[1][i]);
    return new Set(column.map(poolCode)).size < new Set(column.map(exactPool)).size;
  });
  for (const [title, values, match] of rows) {
    const line = add(title, ...values.map((v, i) => expand[i] ? exactPool(v) : poolCode(v)));
    values.forEach((v, i) => {
      line.cells[i + 1].title = exactPool(v);
      if (match === false && !Object.is(v, rows[0][1][i])) line.cells[i + 1].className = 'caution';
    });
    if (match === true) line.className = 'observed';
  }
}
function poolHeader(parent, label, test) {
  const head = el('div', null, 'line pool-head');
  head.append(el('strong', label));
  if (test !== undefined) head.append(el('span', verdict(test),
    test == null ? 'pool-tag' : test ? 'pool-tag good' : 'pool-tag miss'));
  parent.append(head);
}
function poolLinks(box) {
  const menu = el('div', null, 'line pool-filters');
  const counts = Object.fromEntries(combat.counts);
  for (const key of ['hp-change', 'hp-check', 'timing-distinct', 'source-check',
                     'play', 'projectile', 'impact-test', 'combat-mismatch']) {
    const b = button(combatNames[key] + ' ' + number(counts[key]), () => {
      clearInputs();
      $('group').value = key;
      $('detail').focus({preventScroll: true});
      applyFilters();
    }, 'subtle');
    b.disabled = !counts[key];
    b.dataset.poolFilter = key;
    b.setAttribute('aria-pressed', String($('group').value === key));
    menu.append(b);
  }
  box.append(menu);
}
function showTiming(parent, list) {
  for (const q of list) {
    const vote = q.candidate === 'tail' ? '묶음 끝' : q.candidate === 'row' ? '기록 순서' : '보류';
    poolHeader(parent, q.player + ' · 관측 시점 대조');
    text(parent, '시작 관측 전에 확인한 XP 기준의 후보는 ' + vote + '입니다. 이후 시각에 도달해 대조했습니다.');
    poolCompare(parent, [['직접 관측', q.observed], ['순서 · ' + verdict(q.matches[0]), q.row, q.matches[0]],
                         ['끝 · ' + verdict(q.matches[1]), q.tail, q.matches[1]]]);
    poolJump(parent, [['시작', q.from], ['직접 관측', q.source], ['묶음 끝', q.through]]);
  }
}

const combatStops = {
  record_gap: '기록 공백', spawn_width: '지원하지 않는 생성 길이', ambiguous_spawn: '생성 참조 중복 또는 예약값',
  unlinked_hero: '선수 연결 미확인', hero_layout: '지원하지 않는 영웅 상태',
  hero_values: '상한·보호 수치 조건 불충족', conflicting_kind: '개체 종류 충돌',
  entity_values: '다른 개체의 상태값 범위 초과', destroy: '개체 제거 요청',
  capacity_input: '상한을 바꿀 수 있는 입력', conditional_entity: '조건부 개체 상태 요청',
  entity_nonnegative: '다른 개체에 0 또는 양수 입력', entity_other_writer: '다른 종류의 입력',
  invalid_arithmetic: '계산 범위 초과', unsupported_width: '지원하지 않는 길이',
  projectile_width: '다른 투사체 길이', play_or_rank_width: '다른 능력 입력 길이'
};
function showCombat(row, parent) {
  const e = meta.combat_evidence, r = row.combat || {};
  const field = k => row.fields.find(x => x.name === k)?.value;
  const box = el('section', null, 'combat-section');
  parent.append(box);
  if (e.unavailable) {
    text(box, '기록 순서나 시계가 불완전해 계산을 보류했습니다. 필드 탭에서 읽을 수 있는 값만 확인하세요.', 'warning');
    return;
  }
  const who = r.player || (r.observation ? field('actor') : null);
  const label = who ? who + ' · ' : '';
  if (r.source_check) {
    const q = r.source_check;
    poolHeader(box, label + '사망 기록의 출처 대조', q.equal);
    text(box, '체력 후보가 처음 0이 된 입력의 출처를 잠그고, 뒤의 사망 기록에서 두 번째 참조값과 비교했습니다.');
    const add = table(box, ['검사', '결과']);
    add('사망 기록의 참조값', field('source_ref'));
    add('영점 도달 입력', verdict(q.equal));
    add('마지막 음수 입력', verdict(q.last_equal));
    poolJump(box, [['영점 도달', q.crossing], ['출처 생성', q.source_spawn], ['관측 시작', r.anchor]]);
    text(box, (q.same_time ? '기록 시각이 같고 순서가 다릅니다.' : '두 기록의 시각이 다릅니다.') +
      ' 이 대조만으로 킬을 받은 사람을 알 수 없습니다.', 'note');
  } else if (r.death_word) {
    poolHeader(box, label + '사망 기록의 출처', null);
    text(box, '이 구간에 대조할 수 있는 영점 도달 예측이 없습니다.');
    poolJump(box, [['관측 시작', r.anchor]]);
  }
  if (r.observation) {
    const q = r.check;
    poolHeader(box, label + (q ? '다음 관측 대조' : '직접 기록된 상태'), q?.equal);
    const values = [['직접 관측', r.observation, true]];
    if (q) values.push(['이전 예측', q.predicted, q.equal]);
    poolCompare(box, values);
    if (q) {
      const control = q.plain_equal == null ? '인접 수치로 계산 ' + verdict(q.control_equal) :
        '보호 분리 생략 ' + verdict(q.plain_equal);
      text(box, '이전 값 유지 ' + verdict(q.unchanged_equal) + ' · ' + control);
      poolJump(box, [['이전 관측', q.from], ['마지막 연산', q.last]]);
    }
    if (r.capacity != null) text(box, '체력 상한 후보 ' + poolCode(r.capacity));
    else text(box, '영웅 이외 개체의 +36 값입니다. 음수 입력만 있는 구간을 대조합니다.');
  }
  if (r.step) {
    const s = r.step;
    poolHeader(box, label + (r.crossing ? '체력 후보 영점 도달' : s.changed ? '상태 변화 후보' : '입력 후 수치 유지'));
    if (row.opcode === 0x041e) {
      text(box, '부호 있는 입력 ' + poolCode(field('operand')) + ' · 수신 참조 ' + field('actor') +
        ' · 출처 참조 ' + field('source_ref'), 'note');
    } else if (row.opcode === 0x041d) {
      text(box, '자원 ' + field('index') + (field('mode') ? ' 대입 ' : ' 가산 ') + poolCode(field('operand')));
    } else text(box, '재등장 요청 · 체력 상한을 적용한 가설');
    poolCompare(box, [['직전 후보', s.before], ['연산 후', s.predicted, true]]);
    poolJump(box, [['관측 시작', r.anchor], ['직전 값', s.previous], ['출처 생성', s.source_spawn],
                   ['후속 대조', combat.checks[row.seq]]]);
    if (r.crossing && r.crossing.source_spawn == null)
      text(box, '선행 생성 기록을 찾지 못해 출처 예측을 보류했습니다.');
  }
  if (r.play) {
    const q = r.play;
    poolHeader(box, label + '능력 입력 후보');
    const status = {positive:'단계 후보 ' + q.rank, zero:'단계 후보 0', unavailable:'단계 근거 부족',
      outside:'관측된 세 선택 번호에 없음', nonhero:'영웅 이외 개체', unresolved:'주체 연결 미확인'};
    text(box, '선택 번호 ' + q.index + ' · ' + status[q.status], 'note');
    text(box, row.opcode === 0x0415 ? '대상 참조 ' + field('second_ref') :
      '벡터 입력 · ' + [1, 2, 3].map(k => poolCode(field('component_' + k))).join(' / '));
    poolJump(box, [['주체 생성', r.anchor], ['대상 생성', q.second_spawn]]);
  }
  if (r.projectile) {
    const q = r.projectile;
    poolHeader(box, '투사체 참조 대조', q.equal);
    text(box, q.equal == null ? '비교할 수 있는 단일 선행 능력 입력이 없습니다.' :
      '같은 기록 시각의 앞선 능력 입력과 ' + (row.opcode === 0x040d ? '대상 번호' : '벡터 12바이트') + '를 비교했습니다.');
    poolJump(box, [['능력 입력', q.play_source], ...q.spawns.map((n, i) => ['참조 ' + 'ABC'[i], n])]);
    text(box, '연결된 생성 기록 ' + q.spawns.filter(n => n != null).length + ' / ' + q.spawns.length +
      ' · 재사용되거나 모호한 값은 보류합니다.');
  }
  if (r.challenge) {
    const q = r.challenge;
    poolHeader(box, '다음 충격 연결 가설 검사');
    text(box, '같은 개체의 다음 충격 기록만 비교했습니다. 실제 적중의 근거로 쓰지 않습니다.');
    text(box, '출처와 A ' + verdict(q.first_equal) + ' · 출처와 B ' + verdict(q.second_equal) +
      ' · 짧은 코드 ' + verdict(q.code_equal), 'note');
    poolJump(box, [['대조한 투사체', q.from]]);
  }
  if (r.review && combatStops[r.review]) {
    text(box, combatStops[r.review] + ' · 관련 검사를 보류합니다.', 'warning');
    poolJump(box, [['관측 시작', r.anchor]]);
  }
  if (row.pool_timing) {
    const list = row.pool_timing;
    // Surface differing predictions first while preserving order within each group.
    showTiming(box, list.filter(q => q.distinct));
    const ties = list.filter(q => !q.distinct);
    if (ties.length && ties.length < list.length) {
      const detail = el('details', null, 'pool-overview');
      detail.append(el('summary', '두 방식의 예측이 같은 선수 ' + ties.length + '명'));
      showTiming(detail, ties);
      box.append(detail);
    } else if (ties.length) showTiming(box, ties);
  }
  if (!box.childElementCount)
    text(box, '이 기록에는 표시할 전투 검사가 없습니다. 아래 항목으로 이동해 보세요.');
  text(box, '계산값은 다음 기록을 예측하는 후보입니다. 적중, 시전 성공, 킬 귀속, 실제 피해·회복량은 미확정입니다.', 'hint');
  poolLinks(box);
  poolDetails(box, row, e);
}

function poolDetails(parent, row, evidence) {
  const detail = el('details', null, 'pool-overview');
  const c = evidence.counts, t = evidence.timing.counts;
  detail.append(el('summary', '전체 대조 수와 계산 기준'));
  const metric = table(detail, ['비교 대상', '일치 / 비교']);
  for (const [label, a, b] of [
    ['영웅 세 수치', 'hero.equal', 'hero.checks'],
    ['영웅 · 이전 값 유지', 'hero.unchanged_equal', 'hero.checks'],
    ['영웅 · 보호 분리 생략', 'hero.plain_equal', 'hero.checks'],
    ['다른 개체 상태값', 'entity.equal', 'entity.checks'],
    ['영웅 사망 출처', 'hero.source_equal', 'hero.source_checks'],
    ['영웅 · 마지막 음수 입력', 'hero.source_last_equal', 'hero.source_checks'],
    ['다른 개체 사망 출처', 'entity.source_equal', 'entity.source_checks'],
    ['대상 참조', 'shot.pair_equal', 'shot.pair_checks'],
    ['벡터 원시값', 'vector_shot.equal', 'vector_shot.checks']]) {
    metric(label, c[b] ? number(c[a] || 0) + ' / ' + number(c[b]) : '대조 없음');
  }
  text(detail, '출처 비교가 가능한 영웅 사망 기록 ' + number(c['hero.source_checks'] || 0) + ' / ' +
    number(c['hero.death_rows'] || 0) + '건 · 사망한 개체의 종류가 미확인인 기록 ' +
    number(c['unresolved.death_rows'] || 0) + '건');
  text(detail, '대조가 성립하지 않은 출처 예측 ' + number(evidence.unpaired.hero + evidence.unpaired.entity) +
     '건 · 시간 경계 비교 대기 ' + number(evidence.timing.pending) + '건');
  if (t.prior_checks) text(detail, '같은 ' + number(t.prior_checks) + '건 중 기록 순서로 ' +
     number(t.prior_row_equal || 0) + '건, 이전 XP 신호로 경계를 선택하면 ' + number(t.prior_equal || 0) + '건 일치합니다. 개선 ' +
     number(t.prior_helped || 0) + '건 · 악화 ' + number(t.prior_hurt || 0) + '건 · 선택 보류 ' +
     number(t.checks - t.prior_checks) + '건');
  text(detail, '숫자는 간단히 표시하며 일치 판정은 32비트 원래 값으로 합니다. 보호 4와 5를 순서대로 적용하고 상한이 바뀔 수 있으면 중단합니다. 묶음 끝은 같은 시각의 연산을 전부 포함한 별도 가설입니다.');
  const columns = Object.entries(row.combat_after);
  if (columns.length) {
    poolHeader(detail, '선수별 현재 후보와 근거');
    const add = table(detail, ['선수', '체력 후보', '최근 근거']);
    for (const [p, s] of columns) add(refButton(p), poolCode(s.value[0]), jumpLink(s.at));
  }
  parent.append(detail);
}
