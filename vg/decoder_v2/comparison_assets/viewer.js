// All controls operate on the embedded observations. No external dependencies.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const report = JSON.parse($('comparison').textContent);
  const linked = document.body.dataset.linked === 'yes';
  const games = new Map(report.games.map(g => [g.id, g]));
  const metric = {kills: '킬', deaths: '데스', assists: '도움', minion_kills: 'CS',
    net_worth: '누적 골드', gold_per_minute: '골드/분', cs_per_minute: 'CS/분', slots: '보유 칸'};
  const labels = {hero: '영웅', team: '팀', position: '포지션', role: '역할'};
  const stage = {final: '최종', mid: '중간', recorded: '기록 끝'};
  const terms = {lane: '레인', top: '탑', middle: '미드', bottom: '바텀', jungle: '정글',
    roam: '로밍', captain: '캡틴', carry: '캐리', jungler: '정글러'};
  const reasons = {missing_end: '종료 요청 없음', ambiguous_end: '불명확한 종료 기록',
    mixed_segments: '조각 혼합', replay_empty: '빈 조각', replay_gap: '조각 누락', missing_start: '시작 조각 없음',
    replay_ambiguous: '중복 번호', replay_malformed: '형식 오류', screen_mismatch: '화면 불일치',
    screen_missing: '확인할 화면 없음', invalid_evidence: '근거 형식 오류', not_reviewed: '대조 정보 없음',
    conflicting_observations: '서로 충돌하는 근거', same_recording: '같은 원본', same_match: '같은 경기 근거',
    same_observations: '관측 내용 동일 · 재검토', unresolved_roster: '명단 미확인', unsupported_clock: '시계 미지원',
    unmapped_time: '경기 시각 범위 밖', ambiguous_time: '모호한 경기 시각', unsupported_recording: '미지원 기록'};
  const amounts = new Intl.NumberFormat('ko-KR', {maximumFractionDigits: 2});
  const fmt = n => n == null ? '—' : amounts.format(n);
  const pct = r => fmt(r * 100) + '%';
  const letter = i => i ? 'B' : 'A';
  const tone = i => i ? 'b' : 'a';
  const clock = t => t == null ? '미확인' : Math.floor(t / 60) + ':' +
    String(Math.floor(t % 60)).padStart(2, '0') + '.' + String(Math.floor(t * 100) % 100).padStart(2, '0');
  const matchText = (text, term) => text.toLowerCase().includes(term.trim().toLowerCase());

  function el(tag, text, className) {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (className) n.className = className;
    return n;
  }
  function press(button, active) {
    button.setAttribute('aria-pressed', String(active));
  }
  function button(text, action, className) {
    const node = el('button', text, className);
    node.type = 'button';
    node.onclick = action;
    return node;
  }
  function bar(value, max) {
    const m = el('meter');
    m.max = max || 1;
    m.value = value;
    m.setAttribute('aria-hidden', 'true');
    return m;
  }
  function segment(id, selected) {
    for (const b of $(id).children) press(b, b === $(id).children[selected]);
  }
  function initialize() {
    const {total, included, duplicate, excluded, partial, unselected_annotations: unused} = report.counts;
    $('intro').append(el('strong', included), el('span', '경기 · 부분 ' + partial + ' 포함 · 중복 ' +
      duplicate + ' · 제외 ' + excluded));
    $('counts').textContent = '입력 ' + total + '묶음 · 집계 ' + included + ' · 일부 항목 보류 ' + partial +
      ' · 중복 ' + duplicate + ' · 제외 ' + excluded + ' · 사용하지 않은 주석 ' + unused;
    for (const row of report.inputs) {
      const state = {included: '포함', partial: '부분', duplicate: '중복', excluded: '제외'}[row.status];
      const p = el('p');
      p.append(el('b', row.id), state, row.reason ? ' · ' + (reasons[row.reason] || row.reason) : '',
        row.copy_of ? ' → ' + row.copy_of : '');
      $('decisions').append(p);
    }
    $('audit-link').onclick = () => {
      $('audit').open = true;
      $('audit').querySelector('summary').focus();
      $('audit').scrollIntoView();
    };
  }
  initialize();
  if (!report.cohorts.length) {
    $('work').hidden = true;
    $('scope').textContent = '비교 가능한 기록이 없습니다. 아래 입력 상태를 확인하세요.';
    $('audit').open = true;
    return;
  }

  let cohort, groups, pair, dimension = 'hero', method = 'mean', view = 'metrics', buildMode = 'items';
  let side = 0, subjects, selected;
  const unit = () => dimension === 'team' ? '팀' : '선수';
  function name(group) {
    if (group.value == null) return labels[dimension] + ' 미확인';
    if (dimension === 'team') return '팀 ' + group.value;
    return dimension === 'hero' ? group.value : terms[group.value];
  }
  function pickCohort(i) {
    cohort = report.cohorts[i];
    segment('cohorts', i);
    const {coverage: c, players: n, version: v, known_winners: w, recordings: r, partial} = cohort;
    const modeName = {GameMode_HF_Ranked: '할시온 협곡 경쟁전', GameMode_5v5_Ranked: '5v5 경쟁전',
      GameMode_HF_Casual: '할시온 협곡 일반전', GameMode_5v5_Casual: '5v5 일반전'};
    $('scope').textContent = [modeName[cohort.mode] || cohort.mode, '버전 ' + (v || '미확인'), '영웅 ' + c.hero + '/' + n,
      '포지션 ' + c.position + '/' + n, '역할 ' + c.role + '/' + n, '승리 진영 표기 ' + w + '/' + r + '경기',
      '부분 ' + partial + '경기'].join('  ·  ');
    pickDimension(dimension);
  }
  function pickDimension(key) {
    dimension = key;
    segment('dimensions', Object.keys(labels).indexOf(key));
    groups = cohort.groups[key];
    pair = groups.slice(0, 2);
    $('filter').value = $('item-filter').value = '';
    $('sort').value = 'n';
    side = 0;
    $('list-title').textContent = labels[key] + ' 선택';
    const known = cohort.coverage[key];
    $('coverage').textContent = key === 'team' ? '팀 번호는 경기별 진영이며 같은 구단을 뜻하지 않습니다.' :
      labels[key] + ' 확인 ' + known + '행 · 미확인 ' + (cohort.players - known) + '행' +
      (known ? '' : ' · 직접 근거가 없어 미확인 표본만 표시합니다.');
    refresh();
  }
  function choose(i, group) {
    if (group === pair[1 - i]) pair.reverse();
    else pair[i] = group;
    side = i;
    refresh();
  }
  function options() {
    const root = $('options'), key = $('sort').value;
    const value = g => key === 'n' ? g.n : g.metrics[key][method];
    const shown = groups.filter(g => matchText(name(g), $('filter').value));
    shown.sort((a, b) => (value(b) ?? -1) - (value(a) ?? -1));
    $('filtered').textContent = shown.length + ' / ' + groups.length;
    root.replaceChildren();
    if (!shown.length) root.append(el('p', '일치하는 대상이 없습니다.', 'note'));
    for (const g of shown) {
      const row = el('div', null, 'choice');
      const label = el('p');
      label.append(el('b', name(g)), el('span', fmt(value(g)) + (key === 'n' ? '행' : '')));
      const info = el('div');
      const sample = key === 'n' ? g.games + '경기' : '유효 ' + g.metrics[key].n + ' · 결측 ' + g.metrics[key].missing;
      info.append(label, el('small', sample));
      row.append(info);
      pair.forEach((current, i) => {
        const b = button(letter(i), () => {
          choose(i, g);
          const list = $('options').querySelectorAll('button');
          list[shown.indexOf(g) * pair.length + i]?.focus({preventScroll: true});
        }, tone(i));
        b.setAttribute('aria-label', name(g) + ' 선택 ' + letter(i));
        press(b, current === g);
        row.append(b);
      });
      root.append(row);
    }
  }
  function fillSide(i) {
    const select = $(i ? 'right' : 'left'), target = $('details-' + tone(i)), g = pair[i];
    select.disabled = !g;
    target.replaceChildren();
    if (!g) {
      select.replaceChildren(new Option('대상 없음'));
      target.append(el('p', '비교할 두 번째 분류가 없습니다.'));
      return;
    }
    select.replaceChildren(...groups.map((row, j) => new Option(name(row), j)));
    select.value = groups.indexOf(g);
    const n = el('p');
    n.append(el('strong', g.games + '경기 · ' + unit() + ' ' + g.n + '행'));
    if (g.games < 5) n.append(el('em', ' · 적은 표본'));
    const w = g.results;
    const result = w.known ? '입력 기준 승률 ' + pct(w.rate) + ' (' + w.wins + '/' + w.known + ')' : '승률 미표시';
    const p = el('p', result + ' · 산정 제외 ' + w.missing + '경기');
    if (w.known) {
      if (w.known < 5) p.append(el('em', ' · 소표본'));
      const source = button('결과 ' + w.known + '경기 보기 →', () => {
        const sides = new Set();
        for (const id of cohort.ids) {
          const game = games.get(id);
          const rows = dimension === 'team' ? game.teams : game.players;
          const teams = new Set(rows.filter(r => r[dimension] === g.value).map(r => r.team));
          if (teams.size === 1 && game.winner != null) sides.add(id);
        }
        explore(i, {label: '승률 분모 ' + w.known + '경기', test: (_, id) => sides.has(id)});
      }, 'result-source');
      p.append(source);
    }
    target.append(n, p);
  }
  function refresh() {
    $('swap').disabled = pair.length < 2;
    $('pick-source').lastElementChild.disabled = pair.length < 2;
    fillSide(0);
    fillSide(1);
    options();
    show(view);
    $('live').textContent = pair.map(name).join(' 및 ') + ' · ' + stage[cohort.stage];
  }
  function show(next, filter = null) {
    view = next;
    for (const b of $('views').children) {
      $(b.dataset.view).hidden = view !== b.dataset.view;
      press(b, !$(b.dataset.view).hidden);
    }
    if (view === 'metrics') numbers();
    if (view === 'inventory') inventory();
    if (view === 'evidence') showSources(side, filter);
  }
  function compareRow(title, content) {
    const row = el('div', null, 'metric');
    row.append(content[0], el('strong', title), content[1] || el('div'));
    return row;
  }
  function numberButton(i, max, value, text, counts, filter) {
    const b = button('', () => explore(i, filter), 'measure ' + tone(i));
    b.append(el('b', text), bar(value ?? 0, max), el('small', counts));
    b.disabled = !filter;
    if (filter) b.setAttribute('aria-label', name(pair[i]) + ' · ' + filter.label + ' · ' + text + ' · ' + counts + ' · 기록 보기');
    return b;
  }
  function numbers() {
    segment('stat', method === 'mean' ? 0 : 1);
    $('measure').textContent = '유효 · 결측 · 입력값 대조 순서입니다. ' + (dimension === 'team' ?
      '팀원 전원의 값이 있는 팀 합계만 포함합니다.' : '각 선수의 관측값을 한 행으로 셉니다.');
    $('rows').replaceChildren(...Object.entries(metric).map(([k, label]) => {
      const values = pair.map(g => g.metrics[k][method]);
      const max = Math.max(...values);
      return compareRow(label, pair.map((g, i) => {
        const f = g.metrics[k];
        return numberButton(i, max, values[i], fmt(values[i]),
          '유효 ' + f.n + ' · 결측 ' + f.missing + ' · 대조 ' + g.comparable[k],
          f.n && {label, test: r => r.metrics[k] != null});
      }));
    }));
  }
  function chips(items) {
    const panel = el('div', null, 'chips');
    if (!items?.length) panel.append(el('span', items ? '빈 구성' : '구성 미확인'));
    else for (const item of items) {
      const q = item.quantities, suffix = q.length === 1 && q[0] === 1 ? '' : ' [' + q.join(', ') + ']';
      panel.append(el('span', item.name + suffix));
    }
    return panel;
  }
  function bag(items) {
    if (!items) return null;
    return JSON.stringify(items.flatMap(x => x.quantities.map(q => [x.definition_id, q]))
      .sort((a, b) => a[0] - b[0] || a[1] - b[1]));
  }
  function inventory() {
    const byItem = buildMode === 'items', query = $('item-filter').value;
    segment('build-mode', byItem ? 0 : 1);
    $('build-info').textContent = pair.map((g, i) => {
      const inv = g.inventory;
      return letter(i) + ' 유효 ' + inv.known + ' · 결측 ' + inv.missing + ' · 유지 미확인 ' + inv.unconfirmed_hold;
    }).join('   /   ');
    $('item-info').textContent = (byItem ? '보유한 ' + unit() + ' 수 ÷ 구성이 확인된 ' + unit() + ' 수입니다. 중복 보유는 칸 수에만 더합니다.' :
      '칸별 수량은 대괄호 안에 표시합니다. 구성 순서는 무시하며, 1칸에 1개면 수량을 생략합니다.') +
      ' 관측점에 보인 구성은 2초 유지가 미확인이어도 포함합니다. 선택하면 기록으로 이동합니다.';
    const target = $('build-rows');
    target.replaceChildren();
    if (byItem) {
      const items = new Map();
      for (const g of pair) for (const item of g.inventory.items) {
        if (!matchText(item.name, query)) continue;
        const key = item.definition_id;
        const row = items.get(key) || {id: key, name: item.name, n: 0};
        row.n += item.holders;
        items.set(key, row);
      }
      for (const {name, id} of [...items.values()].sort((a, b) => b.n - a.n || a.id - b.id)) {
        target.append(compareRow(name, pair.map((g, i) => {
          const inv = g.inventory, item = inv.items.find(x => x.definition_id === id);
          const n = item?.holders ?? 0;
          const rate = inv.known ? n / inv.known : null;
          return numberButton(i, 1, rate, rate == null ? '—' : pct(rate),
            n + '/' + inv.known + ' · ' + (inv.known ? (item?.slots ?? 0) + '칸' : '미확인'),
            n && {label: name, test: r => r.items?.some(x => x.definition_id === id)});
        })));
      }
    } else {
      pair.forEach((g, i) => {
        for (const build of g.inventory.configurations) {
          if (query.trim() && !build.items.some(v => matchText(v.name, query))) continue;
          const key = bag(build.items);
          const b = button('', () => explore(i, {label: '같은 구성', test: r => bag(r.items) === key}),
            'build ' + tone(i));
          b.append(el('strong', letter(i) + ' · ' + name(g) + ' · ' + build.n + '/' + g.inventory.known + '행'),
            chips(build.items));
          target.append(b);
        }
      });
    }
    if (!target.childElementCount) target.append(el('p', '해당하는 관측 구성이 없습니다.', 'note'));
  }

  const marks = {observation: '관측 시점', window_start: '분당 변화 시작',
    peak_gold_start: '최대 골드 증가 시작', peak_gold_end: '최대 골드 증가 끝',
    peak_cs_start: '최대 CS 증가 시작', peak_cs_end: '최대 CS 증가 끝'};
  function explore(i, filter) {
    side = i;
    show('evidence', filter);
    $('source-title').focus({preventScroll: true});
    $('source-title').scrollIntoView({block: 'start'});
  }
  function showSources(i, filter = null) {
    side = i;
    segment('pick-source', side);
    const g = pair[i];
    subjects = [];
    let matches = 0;
    for (const id of cohort.ids) {
      const game = games.get(id);
      const team = dimension === 'team';
      for (const row of team ? game.teams : game.players) {
        if (row[dimension] !== g.value || (filter && !filter.test(row, id))) continue;
        matches++;
        for (const player of team ? game.players.filter(p => p.team === row.team) : [row]) {
          subjects.push({game, player, row});
        }
      }
    }
    const info = $('source-filter');
    info.replaceChildren(el('strong', letter(i) + ' · ' + name(g)), (filter?.label || '전체') +
      ' · ' + unit() + ' ' + matches + '/' + g.n + '행');
    if (filter) info.append(button('필터 해제', () => {
      showSources(i);
      $('subject').focus();
    }));
    if (dimension === 'team') info.append('이 항목에 해당하는 팀의 선수 전원을 봅니다.');
    $('subject').replaceChildren(...subjects.map(({game, player}, j) =>
      new Option([game.id, '팀 ' + player.team, player.key, player.hero || '영웅 미확인'].join(' · '), j)));
    pickSource(0);
  }
  function pickSource(j) {
    selected = subjects[j];
    const p = selected.player;
    $('mark').replaceChildren(...Object.entries(p.marks).map(([key, tick]) => new Option(marks[key] + ' · ' + tick, tick)));
    $('change-count').textContent = p.changes.length + '건';
    $('changes').replaceChildren(...p.changes.map(c => {
      const change = el('div', null, 'event');
      const beforeAfter = slots => slots.length ? '[' + slots.join(', ') + ']' : '없음';
      const label = c.difference.map(d => d.name + ' ' + beforeAfter(d.before) + ' → ' + beforeAfter(d.after)).join(' · ');
      const buttons = el('div');
      for (const [text, tick] of [['관측', c.tick], ['유지', c.held_tick]]) {
        const b = button(text + ' ' + tick, () => {
          jump(tick);
          $('point').scrollIntoView({block: 'nearest'});
        });
        b.dataset.tick = tick;
        buttons.append(b);
      }
      change.append(el('p', label), buttons);
      return change;
    }));
    if (!p.changes.length) $('changes').append(el('p', '유지 조건을 충족하는 변화가 없습니다.', 'note'));
    $('changes').scrollTop = 0;
    jump(p.marks.observation);
  }
  function jump(tick) {
    const {game, player: p, row} = selected;
    const root = $('point'), points = p.points;
    const index = points.findIndex(s => s.tick === tick), v = points[index];
    const mark = $('mark');
    mark.querySelector('[data-extra]')?.remove();
    mark.value = tick;
    if (mark.selectedIndex === -1) {
      const extra = new Option('보유 변화 · ' + tick, tick);
      extra.dataset.extra = '';
      mark.append(extra);
      mark.value = tick;
    }
    for (const b of $('changes').querySelectorAll('button')) press(b, Number(b.dataset.tick) === tick);
    root.dataset.tick = tick;
    root.className = tone(side);
    const header = el('div', null, 'clock');
    header.append(el('strong', game.id + ' · ' + p.key + ' · Tick ' + tick), el('b', '기록 ' + clock(v.record_time)),
      el('span', '추정 경기 ' + clock(v.projected_game_time)));
    const scores = el('div', null, 'reading');
    const kda = r => [r.kills, r.deaths, r.assists].map(fmt).join(' / ');
    for (const [k, value] of [['K / D / A', kda(v)], ['CS', fmt(v.minion_kills)], ['누적 골드', fmt(v.net_worth)]]) {
      const box = el('div');
      box.append(el('span', k), el('b', value));
      scores.append(box);
    }
    root.replaceChildren(header, scores, chips(v.items));
    if (v.item_state === 'edge' || v.item_state === 'brief')
      root.append(el('p', '이 구성은 기록상 2초 유지가 확인되지 않았습니다.', 'note warn'));
    const comparison = p.screen_fields.filter(k => p.metrics[k] != null).map(k => metric[k]);
    if (p.screen_fields.length && p.screen_fields.length > comparison.length)
      root.append(el('p', '공백 뒤 새 값이 없는 항목은 화면에 보여도 집계에서 보류합니다.', 'note warn'));
    let text = stage[game.stage] + ' 관측점 ' + game.at.tick +
      (game.stage === 'mid' ? ' · 요청 경기 시각 ' + clock(game.requested_game_time) : '') +
      ' · 관측점 입력값 대조 ' + (comparison.join(', ') || '없음') + ' · 승리 진영 표기 ' +
      (game.winner ? '팀 ' + game.winner : '미확인');
    if (game.gaps) text += ' · 공백 ' + game.gaps + '회';
    root.append(el('p', text, 'note'));
    if (dimension === 'team') {
      const r = row.metrics;
      root.append(el('p', '관측점 팀 합계 · K/D/A ' + kda(r) + ' · CS ' + fmt(r.minion_kills) +
        ' · 누적 골드 ' + fmt(r.net_worth) + ' · 보유 ' + fmt(r.slots) + '칸', 'note'));
    }
    for (const [key, field] of [['gold', 'net_worth'], ['cs', 'minion_kills']]) {
      const first = p.marks['peak_' + key + '_start'], last = p.marks['peak_' + key + '_end'];
      if (tick === first || tick === last) {
        const start = points.find(x => x.tick === first), end = points.find(x => x.tick === last);
        root.append(el('p', '최대 ' + metric[field] + ' 증가 · 기록 ' + clock(start.record_time) +
          ' → ' + clock(end.record_time) + ' · ' + fmt(end.record_time - start.record_time) + '초 동안 +' +
          fmt(end[field] - start[field]), 'interval'));
      }
    }
    const rates = p.metrics;
    root.append(el('p', '관측점 기준 분당 골드 ' + fmt(rates.gold_per_minute) + ' · 분당 CS ' + fmt(rates.cs_per_minute), 'note'));
    const actions = el('div', null, 'actions');
    for (const [title, diff] of [['이전 지점', -1], ['다음 지점', 1]]) {
      const n = button(title, () => {
        jump(points[index + diff].tick);
        const buttons = root.querySelectorAll('.actions button');
        const keep = buttons[diff === -1 ? 0 : 1];
        (keep.disabled ? buttons[diff === -1 ? 1 : 0] : keep).focus({preventScroll: true});
      });
      n.disabled = !points[index + diff];
      actions.append(n);
    }
    if (linked) {
      const link = el('a', '전체 타임라인 열기 ↗', 'open');
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.href = 'matches/' + game.id + '.html#tick=' + tick + '&player=' + p.key;
      actions.append(link);
    }
    root.append(actions);
    if (linked && game.stage === 'mid') root.append(el('p', '전체 타임라인에는 중간 화면 이후의 기록도 있습니다.', 'note'));
    $('live').textContent = header.textContent;
  }

  const modes = new Set(report.cohorts.map(c => c.mode));
  report.cohorts.forEach((c, i) => {
    const detail = [...modes].filter(m => report.cohorts.some(v => v.mode === m && v.size === c.size)).length > 1;
    const version = c.version ? ' · v' + c.version : report.cohorts.some(v => v.version) ? ' · 버전 미확인' : '';
    const label = c.size + 'v' + c.size + ' ' + stage[c.stage] + (detail ? ' · ' + c.mode : '') + version;
    const b = button(label, () => pickCohort(i));
    b.append(el('span', c.recordings + '경기'));
    $('cohorts').append(b);
  });
  for (const [key, title] of Object.entries(labels))
    $('dimensions').append(button(title, () => pickDimension(key)));
  $('sort').replaceChildren(new Option('표본 많은 순', 'n'),
    ...Object.entries(metric).map(([k, title]) => new Option(title + ' 높은 순', k)));
  $('sort').onchange = $('filter').oninput = options;
  $('left').onchange = () => choose(0, groups[Number($('left').value)]);
  $('right').onchange = () => choose(1, groups[Number($('right').value)]);
  $('swap').onclick = () => choose(0, pair[1]);
  for (const b of $('views').children) b.onclick = () => show(b.dataset.view);
  for (const b of $('stat').children) b.onclick = () => {
    method = b.dataset.stat;
    numbers();
    options();
  };
  for (const b of $('build-mode').children) b.onclick = () => {
    buildMode = b.dataset.build;
    inventory();
  };
  $('item-filter').oninput = inventory;
  for (const b of $('pick-source').children) b.onclick = () => showSources(Number(b.dataset.side));
  $('subject').onchange = () => pickSource(Number($('subject').value));
  $('mark').onchange = () => jump(Number($('mark').value));
  pickCohort(0);
})();
