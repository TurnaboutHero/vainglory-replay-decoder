// Exact sparse reconstruction, independent of wire pages. The results shown
// at n use only rows visible by n. Navigation may jump to a later receipt.
const profileLabels = {
  step32: '행 단위', wide_tick: '묶음 끝', ambiguous: '둘 다 일치',
  unobserved: '대조 전', unsupported: '해석 보류', contradiction: '모순'
};
const profileFilters = new Map([
  ['skills', ['스킬 · 관측과 입력', 'skill']],
  ['synchronous-xp', ['전원 동시 XP 입력', 'synchronous_xp']],
  ['profile', ['스킬 · XP 대조 완료', 'checks']],
  ['progression-review', ['스킬 · XP 모순·중단', 'review']],
  ['unexplained', ['관측 변화 · 대응 연산 미확인', 'unexplained']]
]);
const stopLabels = {
  record_gap: '기록 시각 공백', invalid_record_order: '정상 순서 미확인',
  no_corroborated_players: '선수 연결 근거 부족', incomplete_previous_section: '이전 조각의 관측 누락',
  unexpected_snapshot_sequence: '겹치거나 지원되지 않는 상태 관측',
  uncorroborated_snapshot_identity: '영웅 또는 진영 근거 충돌',
  unsupported_selectors_or_ranks: '선택 번호 또는 단계 범위 오류',
  unsupported_grant: '입력 너비 또는 순서 미지원', unsupported_snapshot: '상태 형식 미지원',
  rank_outside_model: '단계 값 범위 초과', unmapped_selector: '연결할 선택 번호 없음',
  uncertain_lifetime: '개체 연결 불확실', unresolved_grant_reference: '입력 주체 미확인'
};
const advancementNav = new Map();
let firstGrant;
async function loadAdvancement() {
  advancement = await unpack(data.advancement);
  delete data.advancement;
  advancement.rows = new Map(advancement.rows);
  titles.skill_grant = '스킬 강화 입력 후보';
  names.selector = '선택 번호';
  for (let i = 0; i < 3; i++) {
    names['rank_word_' + i] = '단계 값 ' + (i + 1);
    names['selector_' + i] = '선택 번호 ' + (i + 1);
  }
  for (const [key, [label]] of profileFilters) $('group').add(new Option(label, key));
  const control = el('button', '스킬 · XP 검증');
  control.type = 'button';
  control.dataset.tab = 'advancement';
  $('tabs').prepend(control);
  for (const [seq, row] of advancement.rows) {
    if (row.skill?.kind === 'grant_operand') {
      firstGrant ??= seq;
      links(row.skill.player).grants.push([seq]);
    }
    for (const check of row.checks || []) links(check.player).checks.push([seq, check]);
  }
  function links(player) {
    if (!advancementNav.has(player)) advancementNav.set(player, {grants: [], checks: []});
    return advancementNav.get(player);
  }
}
function advancementState(seq, before) {
  const end = seq - Number(before && seq !== advancement.barrier);
  const c = advancement.changes;
  const [, profile, rank_profile] = c[latest(c, end)] || [-1, 'unobserved', 'unobserved'];
  const skills = {};
  if (rank_profile !== 'unsupported') {
    for (const [id, column] of Object.entries(advancement.skills)) {
      const v = column[latest(column, end)];
      if (v) skills[id] = {source: v[0], selectors: v[1], observed: v[2]};
    }
  }
  return {profile, rank_profile, skills};
}
function addAdvancement(row) {
  if (advancement.rows.has(row.seq)) row.advancement = advancement.rows.get(row.seq);
  row.advancement_before = advancementState(row.seq, true);
  row.advancement_after = advancementState(row.seq, false);
}
function compareTriples(parent, check, label, headings) {
  text(parent, label, 'evidence-title');
  const add = table(parent, ['근거', ...headings]);
  add('직접 관측', ...check.observed).className = 'observed';
  for (const [i, key] of ['step', 'wide_tick'].entries()) {
    const tag = i ? '묶음 끝' : '행 단위';
    const row = add(tag + (check.matches[i] ? ' ✓' : ' ×'), ...check[key]);
    for (const [k, value] of check[key].entries())
      if (!Object.is(value, check.observed[k])) row.cells[k + 1].className = 'caution';
  }
  for (const [key, name] of [['step_sources', '행 단위'], ['wide_tick_sources', '묶음 끝']]) {
    if (!check[key]?.length) continue;
    const links = el('div', null, 'line witness');
    links.append(el('span', name + ' · 대조한 입력'));
    for (const n of check[key]) links.append(jumpLink(n));
    parent.append(links);
  }
}
function advancementSteps(parent, n, key, controls) {
  const line = el('div', null, 'line witness');
  for (const [items, title] of [[controls.grants, '입력'], [controls.checks, '대조']]) {
    const prior = items[latest(items, n - 1)]?.[0];
    const next = items[latest(items, n) + 1]?.[0];
    for (const [seq, label] of [[prior, '‹ 이전 ' + title], [next, '다음 ' + title + ' ›']]) {
      const b = button(label, () => {
        // A closure can carry checks for several players. Keep the one
        // selected by this jump, even when the wire belongs to another.
        chosen = key;
        $('detail').focus({preventScroll: true});
        exact(seq);
      }, 'subtle');
      b.disabled = seq == null;
      if (seq != null) b.title = '#' + seq;
      line.append(b);
    }
  }
  parent.append(line);
}
function showUnmatched(parent, check) {
  const report = check.without_operand;
  const desc = text(parent, '대응 연산이 확인되지 않은 관측 변화', 'evidence-title');
  desc.append(el('br'), '두 관측 시각을 모두 포함한 범위 ', jumpLink(report.from), ' – ', jumpLink(check.through));
  const add = table(parent, ['항목', '직전 관측', '이번 관측']);
  for (const [key, pair] of Object.entries(report.changes)) {
    add(key === 'rank_words' ? '스킬 단계' : names[key], ...pair.map(x => Array.isArray(x) ? x.join(' · ') : x));
  }
  text(parent, '현재 추적하는 해당 선수의 연산을 찾지 못했습니다. 기록 누락, 다른 동작, 킬 대상 등 원인은 미확정입니다.', 'warning');
}
function showSynchronousXP(parent, series) {
  for (const batch of series) {
    text(parent, '전원 동시 XP 입력 · +' + batch.operand, 'evidence-title');
    const time = text(parent, '관측 시각 ' + times(batch.record_time) + ' · ' + batch.sources.length + '명');
    if (batch.previous != null)
      time.append(' · 같은 양의 직전 묶음 ', jumpLink(batch.previous), ' 이후 ' + times(batch.interval));
    else time.append(' · 이 값의 첫 묶음');
    const links = el('div', null, 'line witness');
    for (const [key, seq] of batch.sources) {
      links.append(button(key + ' #' + seq, () => {
        chosen = key;
        tab = 'fields';
        exact(seq);
      }, 'subtle'));
    }
    parent.append(links);
  }
  text(parent, '같은 조각과 기록 시각에 선수마다 동일한 양의 더하기 입력이 한 번씩 있습니다. 자동 획득, 원인과 실제 지급 여부는 미확정입니다.', 'note');
}
function showAdvancement(row, parent) {
  const summary = meta.progression_evidence;
  const c = summary.counts;
  const res = row.advancement || {};
  const b = row.advancement_after;
  const grid = el('div', null, 'profile-grid');
  for (const [label, status] of [['현재까지 XP', b.profile], ['현재까지 스킬 단계', b.rank_profile]]) {
    const box = el('div', null, 'profile-status');
    box.append(el('span', label), el('strong', profileLabels[status]));
    if (['contradiction', 'unsupported'].includes(status)) box.classList.add('withheld');
    grid.append(box);
  }
  parent.append(grid);
  if (res.stop) text(parent, '이 기록에서 중단 · ' + (stopLabels[res.stop] || res.stop), 'warning');
  else if (res.review) text(parent, '이전 대조를 포함하면 두 계열을 함께 설명하는 규칙이 없습니다.', 'warning');
  if (res.synchronous_xp) showSynchronousXP(parent, res.synchronous_xp);
  const unexplained = res.checks?.filter(check => check.without_operand) || [];
  if (unexplained.length) {
    const pick = el('div', null, 'line witness');
    pick.append(el('span', '대응 연산 미확인'));
    for (const item of unexplained) {
      pick.append(button(item.player, () => {
        chosen = item.player;
        drawDetail(row);
        $('player')?.focus();
      }, 'subtle'));
    }
    parent.append(pick);
  }
  const focus = unexplained[0]?.player || res.skill?.player || res.checks?.[0]?.player;
  const key = playerChooser(parent, row, true, focus);
  if (key) {
    const links = advancementNav.get(key);
    if (links) advancementSteps(parent, row.seq, key, links);
    const observation = b.skills[key];
    if (observation) {
      const label = observation.source === row.seq ? '여기서 읽은 값' : '가장 최근에 읽은 값';
      const stamp = text(parent, key + ' · ' + label + '  ', 'evidence-title');
      stamp.append(jumpLink(observation.source));
      const slots = el('div', null, 'rank-slots');
      const skill = res.skill?.player === key && res.skill.kind === 'grant_operand' ? res.skill : null;
      for (const [i, selector] of observation.selectors.entries()) {
        const box = el('div', null, 'rank-slot');
        box.append(el('span', '번호 ' + selector), el('strong', observation.observed[i] + ' 단계'));
        if (i === skill?.column) {
          box.classList.add('target-slot');
          box.append(el('small', '입력 해당 열'));
        }
        slots.append(box);
      }
      parent.append(slots);
      if (skill) text(parent, '선택 번호 ' + skill.selector + ' → 관측표 ' + (skill.column + 1) +
        '번째 열. 적용 여부가 확인되지 않아 앞의 관측값을 유지합니다.', 'note');
    } else text(parent, '이 시점에는 연결 가능한 직접 관측이 없습니다.');
    const check = res.checks?.find(x => x.player === key);
    if (check) {
      const head = text(parent, '대조 직전 XP 규칙 · ' + profileLabels[res.prior_profile], 'evidence-title');
      head.append(el('br'), '직전 관측 ', jumpLink(check.previous), ' → 이번 관측 ',
                  jumpLink(check.source), ' · 같은 기록 시각의 끝 ', jumpLink(check.through));
      text(parent, '조각 경계의 기록 시각 차이 ' + times(check.prior_time_gap) +
        ' · 다음 기록을 읽고 대조했습니다. ✓는 세 값이 모두 일치할 때 표시합니다.');
      if (check.without_operand) showUnmatched(parent, check);
      compareTriples(parent, check.xp, '레벨 · 경험치', ['레벨', '현재 XP', '필요 XP']);
      if (check.ranks) compareTriples(parent, check.ranks, '스킬 단계 후보', ['첫 열', '둘째 열', '셋째 열']);
    } else if (res.checks || (res.skill && res.skill.player !== key)) {
      text(parent, '이 기록의 근거를 보려면 선수 선택을 ‘기록에 따라 선택’으로 바꾸세요.', 'note');
    }
  }
  text(parent, '선택 번호는 화면 버튼 순서와 다를 수 있습니다. 단계 변화로 사용·명중·포인트 소모를 판정하지 않습니다.');
  const details = el('details', null, 'profile-help');
  details.append(el('summary', '두 계산 규칙과 녹화본 전체 대조 수'));
  text(details, '행 단위는 XP를 연산마다 32비트로 반올림하고 해당 관측 행에서 읽습니다. 묶음 끝은 XP를 64비트로 누적한 뒤 같은 조각과 기록 시각의 마지막 행에서 32비트로 비교합니다.');
  text(details, '두 규칙 모두 처음 값에서 시작합니다. 이후의 관측으로 계산을 재설정하지 않습니다. 마지막 묶음이 닫히기 전에는 결과를 보류합니다.');
  const countOf = key => number(c[key] || 0);
  text(details, '전체 XP 대조 ' + countOf('xp_checks') + '건 · 스킬 단계 대조 ' + countOf('rank_checks') +
       '건 · 열린 관측 ' + number(summary.pending_snapshots) + '건');
  text(details, '앞선 XP 대조로 규칙이 하나로 좁혀진 구간의 일치 수 / 비교 수');
  text(details, 'XP ' + countOf('prior_xp_equal') + ' / ' + countOf('prior_xp_checks') +
       ' · 스킬 단계 ' + countOf('prior_rank_equal') + ' / ' + countOf('prior_rank_checks'), 'note');
  const batches = summary.synchronous_xp;
  text(details, batches.eligible_roster ? '전원 동시 XP 입력 ' + number(batches.groups) +
    '묶음 · 포함된 양수 입력 ' + number(batches.covered_operands) + ' / ' + number(batches.positive_operands) :
    '전원 동시 XP 대조에 필요한 양쪽 명단이 확인되지 않았습니다.');
  if (summary.rank_stop) text(details, '전체 스킬 분석 중단 · ' +
      (stopLabels[summary.rank_stop] || summary.rank_stop), 'warning');
  text(details, '내부 상태 비교 결과입니다. 서버 시각, 실제 화면 레벨과 게임 버전은 확인되지 않았습니다.');
  parent.append(details);
}
