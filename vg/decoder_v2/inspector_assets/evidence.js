// Optional v2. The directory and tables are recording-local. No inference
// from identical tags in another section or from a later observation.
const linkLabels = {
  paired_key: '같은 조각에서 첫 키 일치', reserved_key: '예약된 키 값',
  conflicting_key: '반복된 키 값', unbound_key: '이 조각에 대응 키 없음',
  unbound_tag: '연결할 태그가 없습니다', ambiguous_tag: '태그가 겹칩니다',
  unsupported_layout: '길이 미지원', invalid_component: '유효하지 않은 성분',
  unmatched_snapshot: '같은 시각의 기준값 미확인', echo_pair: '앞 조각과 두 성분 일치',
  different_pair: '앞 조각과 두 성분 불일치', same_time_tag: '같은 시각의 태그 일치',
  unique_tag: '이 조각의 고유 태그 일치', unresolved_word: '참조값 미확인',
  no_same_time_pair: '같은 시각의 대응값 미확인', different_triple: '세 성분 불일치',
  echo_triple: '같은 시각의 세 성분 일치', unbound_status: '상태 키 미확인',
  conflicting_status: '상태 키 충돌', status_prefix: '상태 키와 첫 참조 일치'
};
function showLink(parent, link) {
  const line = el('div', linkLabels[link.status] || link.status, 'evidence-band');
  if (link.source != null) line.append(' · 선행 ', jumpLink(link.source));
  if (link.comparison != null) line.append(' · 대조 ', jumpLink(link.comparison));
  parent.append(line);
}
function turretAt(n) {
  const changes = research.changes;
  const [seq, status, a, b] = changes[Math.max(0, latest(changes, n))];
  return {status, since: seq < 0 ? null : seq, by_victim_team: a == null ? null : [a, b],
          candidate_by_team: a == null ? null : [b, a]};
}
function levelsAt(n) {
  const out = {};
  for (const [key, rows] of Object.entries(research.levels)) {
    const i = latest(rows, n);
    if (i < 0) continue;
    const [source, candidate, basis] = rows[i];
    out[key] = {source, candidate, basis};
  }
  return out;
}
function samplesAt(n) {
  const out = {};
  let floor = segment(n).start;
  for (const gap of clock.gaps_before) {
    if (gap > n) break;
    floor = Math.max(floor, gap);
  }
  for (const [key, rows] of Object.entries(research.vectors)) {
    const i = latest(rows, n);
    if (i < 0) continue;
    const [source, values] = rows[i];
    if (source >= floor && values) out[key] = {source, values};
  }
  return out;
}
function addEvidence(row, link) {
  const n = row.seq;
  if (link) row.link = link;
  if (research.intervals.has(n)) row.interval = research.intervals.get(n);
  if (actions.has(n)) row.turret_action = actions.get(n);
  row.level_before = levelsAt(n - 1);
  row.level_after = levelsAt(n);
  row.turret_before = turretAt(n - 1);
  row.turret_after = turretAt(n);
  row.vector_samples = samplesAt(n);
}
const sectionSamples = new Map();
function setupEvidence() {
  for (const column of Object.values(research.vectors)) {
    for (const [source, values] of column) {
      const segment = part[source];
      if (values && source > (sectionSamples.get(segment) ?? -1))
        sectionSamples.set(segment, source);
    }
  }
  const nav = $('evidenceNav');
  nav.hidden = false;
  nav.append(el('span', '근거 탐색'));
  const all = [...actions.keys()];
  const control = (label, fn, count) => {
    const b = button(label, () => {
      const n = fn();
      if (n == null) return note('해당 방향의 포탑 후보 동작이 없습니다.');
      tab = 'evidence';
      exact(n);
    }, 'subtle');
    b.disabled = !count;
    nav.append(b);
  };
  control('‹ 이전 포탑', () => [...all].reverse().find(n => n < cursor), all.length);
  control('다음 포탑 ›', () => all.find(n => n > cursor), all.length);
  nav.append(el('small', '전체 ' + all.length + '건'));
}
const turretReasons = {
  unavailable_clock: '시계 근거 부족', awaiting_map: '양쪽 포탑 구성 확인 전',
  awaiting_snapshot: '반복 상태 확인 중', awaiting_action: '같은 시각의 동작 대기 중',
  record_gap: '기록 공백', unsupported_mode: '지원하지 않는 모드',
  unconfirmed_zero: '0 값에 대응하는 동작 미확인', snapshot_disagreement: '반복 상태 불일치',
  incomplete_section: '관측 누락', ambiguous_map: '포탑 구성 중복 또는 불일치',
  uncertain_lifetime: '개체 연결 불확실', unmatched_snapshot: '이전 상태 미확인',
  unexpected_creation: '예상하지 않은 개체 생성', ambiguous_signature: '구조물 조합 불일치',
  duplicate_death: '사망 동작 중복', actor_reused: '참조 번호 재사용'
};
function showEvidence(row, parent) {
  const after = row.turret_after, before = row.turret_before;
  text(parent, '팀별 포탑 아이콘 후보', 'evidence-title');
  const grid = el('div', null, 'tower-grid');
  for (let i = 0; i < 2; i++) {
    const box = el('div', null, 'tower-count');
    const a = before.candidate_by_team?.[i], b = after.candidate_by_team?.[i];
    box.append(el('span', '팀 ' + (i + 1)), el('strong', (a ?? '–') + ' → ' + (b ?? '–')));
    grid.append(box);
  }
  parent.append(grid);
  const band = el('p', null, 'hint');
  if (after.status !== 'candidate') band.append('보류 · ' + (turretReasons[after.status] || after.status));
  else band.append('기록 직전 → 직후 · 상대 진영 포탑의 사망 동작 수');
  if (after.since != null) band.append(' · 근거 ', jumpLink(after.since));
  parent.append(band);
  if (row.turret_action) {
    const action = row.turret_action;
    const message = el('div', '팀 ' + action.victim_team + ' 포탑의 사망 동작 · 앞 상태 ', 'evidence-band');
    message.append(jumpLink(action.spawn));
    parent.append(message);
  }
  text(parent, '팀 번호는 원본 순서입니다. 화면 좌우, 보상 귀속과 승리 팀은 이 값으로 알 수 없습니다.');
  text(parent, '선수별 레벨 후보', 'evidence-title');
  const body = table(parent, ['선수', '직전', '직후', '근거 기록']);
  parent.lastElementChild.classList.add('level-table');
  for (const {key, team} of meta.players) {
    const tr = body(), at = row.level_after[key];
    cell(tr, (team ? team + '팀 · ' : '') + key);
    cell(tr, row.level_before[key]?.candidate ?? '–');
    cell(tr, at?.candidate ?? '–');
    cell(tr, at ? jumpLink(at.source) : '–');
  }
  text(parent, '– 는 미관측 또는 보류입니다. 반복 상태의 레벨·경험치·필요량이 계산과 다르면 그 선수의 이후 후보는 표시하지 않습니다.');
}

// Scatter component 1 against component 3. Equal scale on both axes,
// no interpolation or map units. The adjacent table exposes every point.
function scatter(parent, rows) {
  const svgNode = (tag, attrs, s) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (s != null) node.textContent = s;
    return node;
  };
  const svg = svgNode('svg', {viewBox:'0 0 408 248', 'aria-hidden':true, class:'sample-chart'});
  const xs = rows.map(r => r.values[0]), ys = rows.map(r => r.values[2]);
  const center = a => (Math.min(...a) + Math.max(...a)) / 2;
  const extent = a => Math.max(...a) - Math.min(...a);
  const scale = Math.min(258 / Math.max(1, extent(xs)), 158 / Math.max(1, extent(ys)));
  const cx = center(xs), cy = center(ys);
  svg.append(svgNode('path', {d:'M58 24 V218 H350 M58 121 H350 M204 24 V218', class:'sample-grid'}));
  const axisText = (x, y, value, anchor='start') =>
    svg.append(svgNode('text', {x,y,'text-anchor':anchor,class:'scale-label'}, value));
  axisText(58, 15, '③ ' + Number((cy + 97 / scale).toPrecision(4)));
  axisText(58, 237, '① ' + Number((cx - 146 / scale).toPrecision(4)));
  axisText(350, 237, Number((cx + 146 / scale).toPrecision(4)), 'end');
  const points = rows.map(({key, team, values}) =>
    ({key, team, x:204 + (values[0] - cx) * scale, y:121 - (values[2] - cy) * scale}));
  // Two rails keep labels apart even when all values coincide. Only the
  // labels move. The marker and its numeric table stay at the actual sample.
  const groups = new Map();
  for (const left of [true, false]) {
    const rail = points.filter(p => (p.x < 204) === left).sort((a,b) => a.y - b.y);
    let last = 0;
    rail.forEach(({key, team, x, y}, i) => {
      const at = Math.min(211 - 20 * (rail.length - 1 - i), Math.max(y, last + 20));
      last = at;
      const group = svgNode('g', {class:team === 1 ? 'side-one' : 'side-two'});
      groups.set(key, group);
      group.append(svgNode('polyline', {points:(left ? '40,' : '368,') + at + ' ' +
                   (left ? '53,' : '355,') + at + ' ' + x + ',' + y}));
      group.append(svgNode('text', {x:left ? 35 : 373, y:at+4,'text-anchor':left ? 'end' : 'start'}, key));
      svg.append(group);
    });
  }
  for (const {key, team, x, y} of points) {
    const group = groups.get(key);
    group.append(team === 1 ? svgNode('circle', {cx:x, cy:y, r:4}) :
      svgNode('rect', {x:x-4, y:y-4, width:8, height:8}));
  }
  parent.append(svg);
  return key => {
    for (const [id, group] of groups) group.classList.toggle('dimmed', !!key && id !== key);
  };
}
function showVectors(row, parent) {
  const rows = meta.players.filter(p => row.vector_samples[p.key])
    .map(p => ({...p, ...row.vector_samples[p.key]}));
  text(parent, '이 조각에서 읽은 영웅 상태의 세 성분', 'evidence-title');
  const nav = el('div', null, 'line compare-links');
  for (const [direction, caption] of [[-1, '‹ 이전 조각'], [0, '이 조각'], [1, '다음 조각 ›']]) {
    const target = sectionSamples.get(part[row.seq] + direction);
    const jump = button(caption, () => exact(target));
    jump.disabled = target == null || row.seq === target;
    jump.dataset.step = direction;
    nav.append(jump);
  }
  parent.append(nav);
  text(parent, '조각 이동은 해당 조각의 마지막 벡터 관측으로 갑니다. 관측이 없으면 건너뛰지 않습니다.');
  text(parent, '현재 기록까지의 최근 관측입니다. 실제 위치·목적지·이동 경로와 단위는 미확인입니다.');
  if (!rows.length) {
    text(parent, '이 시점에 진영과 연결할 수 있는 관측이 없습니다.', 'note');
    return;
  }
  const highlight = scatter(parent, rows);
  text(parent, '● 1팀   ■ 2팀   ·   가로 ① / 세로 ③   ·   범위 자동 조절   ·   겹친 점은 표에서 확인');
  const body = table(parent, ['팀 · 선수', '①', '②', '③', '기록']);
  parent.lastElementChild.classList.add('sample-table');
  for (const {key, team, source, values} of rows) {
    const tr = body();
    cell(tr, team + ' · ' + key);
    for (const v of values) cell(tr, Number(v.toPrecision(5)));
    tr.onmouseenter = tr.onfocusin = () => highlight(key);
    tr.onmouseleave = tr.onfocusout = () => highlight(null);
    const sourceCell = cell(tr, jumpLink(source));
    sourceCell.append(el('small', times(timeAt(source))));
  }
  text(parent, '표는 유효 숫자 5자리입니다. 행에 마우스를 올리거나 기록 번호에 키보드 초점을 두면 해당 점이 강조됩니다. 번호를 누르면 원래 기록으로 이동합니다.');
}

function hasDrift(n) {
  const interval = research.intervals.get(n);
  return (interval && !interval.equal.every(Boolean)) ||
    model.get(n)?.some(([, op, , detail]) => op === 'check' && !detail.every(Boolean));
}
function showInterval(parent, windowRow) {
  const heading = el('p', '구간 대조 · 이 선수의 직전 직접 관측 ', 'evidence-title');
  heading.append(jumpLink(windowRow.source));
  parent.append(heading);
  const add = table(parent, ['항목', '구간 계산값', '현재 관측과 비교']);
  for (const [j, name] of meta.progression.fields.entries())
    add(names[name], windowRow.predicted[j], windowRow.equal[j] ? '일치' : '불일치');
  text(parent, '직전 관측부터 다시 계산한 값입니다. 여기서 일치해도 처음부터 쌓인 오차나 보류 상태는 유지됩니다.');
}
