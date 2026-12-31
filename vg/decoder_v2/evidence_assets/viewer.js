(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const data = JSON.parse($('evidence').textContent);
  const linked = document.body.dataset.linked === 'yes';
  const {counts, coverage, agreement, games} = data;
  const dict = {
    final: '최종', mid: '중간', victory: '승리', defeat: '패배', surrender: '항복', in_play: '진행 중',
    observed: '관측', ambiguous: '모호', not_covered: '자료 없음', matched: '일치', mismatch: '불일치',
    unavailable: '비교 불가', not_observed: '판정 보류', seek_excluded: '탐색 제외', insufficient: '자료 부족',
    included: '포함', partial: '일부 공백', excluded: '제외', duplicate: '중복', screen_mismatch: '화면 불일치',
    screen_conflict: '화면 근거 충돌', invalid_review: '라벨 모순', mixed_segments: '기록 혼합', missing_end: '종료 요청 없음',
    ambiguous_time: '요청 시점 불명확 (기록 공백·시계 중첩 등)', unmapped_time: '경기 시각 환산 불가',
    ambiguous_end: '종료 요청 모호', missing_start: '시작 누락', not_reviewed: '대조 자료 없음', screen_missing: '화면 누락',
    replay_empty: '빈 조각', replay_gap: '조각 누락', replay_malformed: '형식 오류', unresolved_roster: '명단 미확인',
    same_recording: '동일 기록', same_observations: '동일 관측', same_match: '동일 경기', conflicting_observations: '관측 충돌',
    layout_conflict: '경기 인원 불일치', unbound_clip: '명단 또는 시계 미확인', outside_prefix: '중간 범위 밖', mode_or_transition: '모드·변화 불일치',
    missing_frames: '전후 화면 누락', frame_conflict: '화면 재사용', label_conflict: '라벨 충돌', roster_conflict: '명단 충돌',
    frame_order: '순서 오류', manual_status: '직접 분류', discontinuous: '연속성 미확인', missing_end_cue: '종료 근거 부족',
    missing_objective_cue: '대상 표기 부족', missing_feed_or_counters: '알림·카운터 부족',
    kill: '킬 대상', objective: '오브젝트', ending: '종료 장면', other: '기타', winner_side: '승리 진영',
    banner: '결과 문구', end_cue: '종료 단서', exact_end: '정확한 종료 시각', server_result: '서버 판정',
    display_clock: '화면 시계', kills: '킬', deaths: '데스', unit: '1 증가', multiple_writes: '재기록', decrease: '감소', jump: '여러 칸 증가',
    same_tick: '킬·데스 각 1회', single: '한쪽 변화', complex: '복수·재기록', full: '전체 재생', seek: '탐색 재생',
    unknown: '재생 경로 미확인', kraken: '크라켄', gold_miner: '금광부', turret: '포탑', vain_crystal: '베인 수정',
    ghostwing: '고스트윙', blackclaw: '블랙클로', armory: '무기고', destroyed: '파괴', captured: '점령', defeated: '처치',
    crystal_shards: '수정 파편', surrender_message: '항복 메시지', bracketed: '시계 범위 확인', timing_mismatch: '시간 불일치',
    ambiguous_clock: '시계 중첩', out_of_range: '시간 범위 밖', missing_second: '표시 초 누락', unmapped: '환산 불가', gap: '기록 공백'
  };
  const tr = key => dict[key] || key || '—';
  const text = (id, s) => { $(id).textContent = s; };
  function node(tag, s, klass) {
    const n = document.createElement(tag);
    if (s != null) n.textContent = s;
    if (klass) n.className = klass;
    return n;
  }
  function time(v, fraction = false) {
    if (v == null) return '—';
    const n = Math.floor(v);
    return Math.floor(n / 60) + ':' + String(n % 60).padStart(2, '0') +
      (fraction ? '.' + String(Math.floor((v - n) * 1000)).padStart(3, '0') : '');
  }
  const team = n => n == null ? '미확인' : '팀 ' + n;
  const mode = g => g.size + 'v' + g.size;
  function badge(code, title) {
    const color = ['matched', 'observed'].includes(code) ? 'good' :
      ['mismatch', 'ambiguous', 'complex', 'timing_mismatch'].includes(code) ? 'warn' : '';
    return node('span', title || tr(code), 'badge ' + color);
  }
  function table(target, headers, rows) {
    const t = node('table');
    function make(values, tag) {
      const tr = node('tr');
      for (const value of values) tr.append(node(tag, value));
      return tr;
    }
    t.createTHead().append(make(headers, 'th'));
    const body = t.createTBody();
    for (const r of rows) body.append(make(r, 'td'));
    $(target).replaceChildren(t);
  }
  function overview() {
    text('scope', '전체 ' + counts.total + '묶음 · ' + counts.included + '경기 대조 · 제외 ' + counts.excluded + ' · 중복 ' + counts.duplicate);
    const a = agreement;
    function ratio(m) { return m.compared ? m.matched + '/' + m.compared : '비교 불가'; }
    function metric(label, top, total, note) {
      const item = node('div');
      item.append(node('b', label), node('strong', top), node('span', ' / ' + total), node('p', note));
      $('overview').append(item);
    }
    for (const key of ['kill', 'objective', 'winner_side']) {
      const m = coverage[key];
      metric(tr(key), m.observed, m.eligible, key === 'winner_side' ? '최종 승리 진영 표기 있음' : '장면 근거가 있는 경기');
    }
    metric('표시 시계 일치', a.display.matched, a.display.compared, '기존 배속 가정 적용 시 ' + ratio(a.scenario));
    const keys = ['kill','objective','ending','banner','winner_side','end_cue','display_clock','exact_end','server_result'];
    table('coverage', ['항목', '대상', '관측', '모호', '자료 없음'], keys.map(k => {
      const m = coverage[k];
      return [tr(k), m.eligible, m.observed, m.ambiguous, m.not_covered];
    }));
    text('scope-note', '종료 요청 팀과 검토자가 입력한 승리 진영의 일치 ' + ratio(a.queued_team) +
      ' · 배속을 입력한 경기만 비교한 표시 시계 일치 ' + ratio(a.supplied_speed_only) +
      ' · 관측 킬 장면과 기록 수치·시각의 일치 ' + ratio(a.counter_bracket) + '.');
    const c = data.window_counts;
    text('events-note', '카운터가 바뀐 ' + counts.counter_windows + '시점 중 각 1회 ' + c.same_tick + ' · 한쪽만 ' +
      c.single + ' · 복수 또는 재기록 ' + c.complex + '. 사건 총수는 알 수 없으며 킬 상대와 오브젝트 예측을 만들지 않아 정밀도는 계산하지 않습니다. 중복 장면 라벨 ' +
      counts.duplicate_labels + '건, 선택되지 않은 원본 주석 ' + counts.unselected_annotations + '건입니다.');
    table('sources', ['번호', '상태', '사유'], data.inputs.map(r =>
      [r.id, tr(r.status), tr(r.reason) + (r.copy_of ? ' · ' + r.copy_of : '')]));
  }

  let current, subset = [], windows = [], position = 0;
  const filters = {
    winner: g => g.documented_team != null,
    unknown: g => g.status.winner_side === 'ambiguous',
    delta: g => g.display?.status === 'mismatch',
    unmapped: g => g.clock !== 'accepted',
    cue: g => g.status.end_cue === 'observed',
    gap: g => g.gaps > 0,
    complex: g => g.windows.some(w => w.pattern === 'complex'),
    clips: g => g.events.length > 0
  };
  function options(id, list) {
    $(id).replaceChildren(...list.map(([v, s]) => new Option(s, v)));
  }
  function filter() {
    const focus = filters[$('focus').value];
    subset = games.filter(g => (!$('size').value || g.size === Number($('size').value)) &&
      (!$('stage').value || g.stage === $('stage').value) && (!focus || focus(g)));
    text('count', subset.length + ' / ' + games.length);
    $('list').replaceChildren();
    options('match', subset.map(g => [g.id, g.id + ' · ' + mode(g) + ' · ' + time(g.screen.display_seconds)]));
    $('match').disabled = !subset.length;
    for (const g of subset) {
      const b = node('button');
      b.append(node('b', g.id + '　' + mode(g) + ' · ' + tr(g.stage)),
        node('span', time(g.screen.display_seconds) + '　' +
          (g.stage === 'mid' ? '관측 시점까지' : '시계 ' + tr(g.display.status))));
      b.addEventListener('click', () => select(g));
      $('list').append(b);
    }
    select(subset.includes(current) ? current : subset[0]);
  }
  function select(g) {
    current = g;
    const i = subset.indexOf(g);
    $('prev').disabled = i <= 0;
    $('next').disabled = i < 0 || i >= subset.length - 1;
    $('detail').hidden = !g;
    if (!g) {
      text('match-title', '조건에 맞는 경기가 없습니다.');
      return;
    }
    $('match').value = g.id;
    [...$('list').children].forEach((b, j) => {
      if (i === j) b.setAttribute('aria-current', 'true');
      else b.removeAttribute('aria-current');
    });
    const list = $('list'), active = list.children[i];
    const y = active.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (y < 0 || y + active.offsetHeight > list.clientHeight) list.scrollTop += y - 5;
    text('match-title', g.id + '　' + mode(g) + ' · ' + tr(g.stage) + ' 화면');
    renderHeader(g);
    $('pattern').value = $('focus').value === 'complex' ? 'complex' : '';
    const actors = new Map(g.windows.flatMap(w => w.changes.map(c => [c.player, c.team])));
    options('actor', [['', '전체 선수'], ...[...actors].sort(([a], [b]) => Number(a.slice(1)) - Number(b.slice(1)))
      .map(([k, t]) => [k, k + ' · ' + team(t)])]);
    filterWindows();
    renderLabels(g);
  }
  function renderHeader(g) {
    const h = g.screen;
    function score(top, main, sub) {
      const box = node('div');
      box.append(node('b', top), node('strong', main), node('span', sub));
      return box;
    }
    const side = i => score((i ? '주황' : '파랑') + ' · ' + team(i ? g.team_by_side.orange : g.team_by_side.blue),
      h.team_kills?.[i] ?? '—', '킬　·　아이콘 ' + (h.outer_icons?.[i] ?? '—'));
    $('board').replaceChildren(side(0), score('화면 시계', time(h.display_seconds), tr(h.banner)), side(1));
    function row(a, b, c, d, heading = false) {
      const r = node('div', null, heading ? 'metric heading' : 'metric');
      for (const v of [a,b,c,d]) r.append(v instanceof Node ? v : node('span', v));
      $('results').append(r);
    }
    $('results').replaceChildren();
    row('항목', '검토자 입력', '기록·추정', '대조', true);
    if (g.stage === 'final') {
      const r = g.request;
      row('승리 진영', team(g.documented_team), '요청 ' + team(r.team), badge(g.side_check));
      const clockRow = (name, check) => row(name, time(h.display_seconds), time(check.seconds),
        badge(check.status, check.delta ? (check.delta > 0 ? '+' : '−') + Math.abs(check.delta) + '초 차이' : null));
      clockRow('표시 시계', g.display);
      if (g.conditional) clockRow(h.assumed_speed + '배 가정', g.conditional);
      row('종료 단서', h.banner === 'surrender' ? '항복 문구' : tr(h.banner),
        '요청 코드 ' + r.reason_code, badge(g.status.end_cue));
      text('boundary-data', '요청 tick ' + r.tick + ' · 기록 ' + time(r.record_time, true) + ' · 투영 ' +
        time(r.projected_game_time, true) + '. 이후 같은 기록 시각에 ' + r.following_same_time + '건, 더 늦게 ' +
        r.following_later_time + '건이 있습니다. 파일 끝 tick ' + g.at.tick + ' · 기록 ' + time(g.at.record_time, true) +
        ' · 투영 ' + time(g.at.projected_game_time, true) + '. 요청 코드는 종료 방식의 확정값이 아닙니다.');
    } else {
      row('조회 시점', time(g.requested_game_time), time(g.at.projected_game_time, true), 'tick ' + g.at.tick);
      row('기록 시각', '—', time(g.at.record_time, true), '중간만');
    }
    $('boundary').hidden = !g.request;
    const prefix = g.gaps ? '기록 공백 ' + g.gaps + '곳. 공백 뒤 다시 확인되지 않은 수치는 보류합니다. ' : '';
    text('clock-note', prefix + (g.request ? tr(h.playback) + ' · 시간 차이는 화면 시계에서 추정값의 정수 초를 뺀 값입니다. 승패 문구만으로 진영을 지정하지 않습니다.' :
      '중간 화면까지의 기록만 사용했습니다. 이후의 종료 요청과 최종 결과는 대조하지 않습니다.') +
      ' 양끝 아이콘의 숫자는 검토자가 입력한 값입니다.');
  }
  function filterWindows() {
    const kind = $('pattern').value, actor = $('actor').value;
    windows = current.windows.filter(w => (!kind || w.pattern === kind) &&
      (!actor || w.changes.some(c => c.player === actor)));
    position = 0;
    text('windows', windows.length + ' / ' + current.windows.length + '시점');
    $('counter-body').hidden = !windows.length;
    $('none').hidden = !!windows.length;
    $('step').max = Math.max(1, windows.length);
    $('step').disabled = windows.length <= 1;
    drawPoint();
  }
  function drawChart() {
    const svg = $('chart');
    const width = svg.clientWidth;
    if (!width || !current || !windows.length) return;
    const x = w => 7 + w.record_time * (width - 14) / Math.max(current.at.record_time, 1);
    svg.replaceChildren();
    function shape(name, props) {
      const el = document.createElementNS('http://www.w3.org/2000/svg', name);
      for (const [k, v] of Object.entries(props)) el.setAttribute(k, v);
      svg.append(el);
    }
    const line = (x1, x2, y1, y2, kind) => shape('line', {x1, x2, y1, y2, class: kind});
    line(4, width - 4, 42, 42, 'axis');
    for (const w of windows) {
      for (const [field, side, direction] of [['kills','k',-1],['deaths','d',1]]) {
        const n = w.changes.filter(c => c.field === field).length;
        if (n) line(x(w), x(w), 42 + 5 * direction, 42 + Math.min(34, 12 + n * 8) * direction, side);
      }
    }
    const cx = x(windows[position]);
    line(cx, cx, 2, 82, 'cursor');
    shape('circle', {cx, cy: 42, r: 5});
  }
  function drawPoint() {
    if (!windows.length) return;
    const w = windows[position];
    $('step').value = position + 1;
    $('back').disabled = position === 0;
    $('forward').disabled = position + 1 === windows.length;
    $('step').setAttribute('aria-valuetext', (position + 1) + '번째 기록 ' + time(w.record_time, true));
    text('range-note', '0:00 – ' + time(current.at.record_time) + ' · 기록 시각');
    $('instant').replaceChildren(
      node('b', position + 1 + ' / ' + windows.length), badge(w.pattern),
      node('span', 'tick ' + w.tick), node('span', '기록 ' + time(w.record_time, true)),
      node('span', '추정 경기 시각 ' + time(w.projected_game_time, true)));
    $('changes').replaceChildren();
    for (const c of w.changes) {
      const box = node('div', null, 'event');
      box.append(node('b', c.player + ' · ' + team(c.team)), node('b', tr(c.field), c.field === 'kills' ? 'k' : 'd'),
        node('span', c.before + ' → ' + c.after), node('span', tr(c.status), 'sub'));
      if (linked) {
        const link = node('a', '기록 열기 ↗');
        link.href = 'matches/' + current.id + '.html#tick=' + w.tick + '&player=' + c.player;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.setAttribute('aria-label', c.player + ' 성장 기록 새 창에서 열기');
        box.append(link);
      }
      $('changes').append(box);
    }
    text('hint', '막대 높이는 같은 기록 시각에 값이 바뀐 선수 수를 나타냅니다. ' +
      ($('actor').value ? '선택한 선수가 포함된 시점의 모든 변화를 표시합니다. ' : '') +
      (linked ? '기록 열기로 이 시점의 선수 상태를 확인하세요.' : '선수 상세 이동은 전체 ZIP에서 지원합니다.'));
    drawChart();
  }
  function renderLabels(g) {
    $('statuses').replaceChildren();
    for (const k of ['kill','objective','ending']) {
      const item = node('div');
      item.append(node('b', tr(k)), badge(g.status[k]));
      $('statuses').append(item);
    }
    const box = $('events');
    box.replaceChildren();
    if (!g.events.length) box.append(node('p', '연속된 전·중·후 화면 라벨이 없습니다. 사건이 없었다는 뜻은 아닙니다.'));
    for (const e of g.events) {
      const item = node('div');
      item.append(node('b', tr(e.kind) + '　'), badge(e.status));
      if (e.status === 'observed') {
        const label = e.kind === 'kill' ? e.killer + ' → ' + e.victim + ' · 킬·데스 대조 ' + tr(e.counter_check) :
          e.kind === 'objective' ? [tr(e.target), tr(e.transition), '획득·공격 ' + team(e.credited_team)].join(' · ') : tr(e.cue);
        item.append(node('p', '화면 관측　' + label),
          node('p', e.seconds.map(t => time(t)).join(' → ') + '　' + tr(e.alignment) +
            (e.ticks.length ? ' · tick ' + e.ticks.join(' / ') : '')));
      } else item.append(node('p', tr(e.reason)));
      box.append(item);
    }
    if (g.duplicates) box.append(node('p', '같은 라벨 ' + g.duplicates + '건 제외'));
  }

  ['size','stage','focus'].forEach(id => $(id).addEventListener('change', filter));
  $('match').addEventListener('change', () => select(subset[$('match').selectedIndex]));
  $('reset').addEventListener('click', () => {
    for (const id of ['size','stage','focus']) $(id).value = '';
    current = null;
    filter();
  });
  $('prev').onclick = () => select(subset[subset.indexOf(current) - 1]);
  $('next').onclick = () => select(subset[subset.indexOf(current) + 1]);
  for (const id of ['pattern','actor']) $(id).addEventListener('change', filterWindows);
  $('back').onclick = () => { position--; drawPoint(); };
  $('forward').onclick = () => { position++; drawPoint(); };
  $('step').oninput = () => { position = Number($('step').value) - 1; drawPoint(); };
  $('chart').onclick = e => {
    const rect = $('chart').getBoundingClientRect();
    const at = (e.clientX - rect.left - 7) * Math.max(current.at.record_time, 1) / (rect.width - 14);
    const distance = i => Math.abs(windows[i].record_time - at);
    position = windows.reduce((best, _, i) => distance(i) < distance(best) ? i : best, 0);
    drawPoint();
  };
  new ResizeObserver(drawChart).observe($('chart'));
  $('guide').addEventListener('toggle', () => {
    if ($('guide').open) $('guide').scrollIntoView({block:'nearest'});
  });
  document.querySelector('a[href="#guide"]').onclick = () => { $('guide').open = true; };
  if (linked) $('blank').hidden = false;
  else $('blank').remove();
  overview();
  filter();
})();
