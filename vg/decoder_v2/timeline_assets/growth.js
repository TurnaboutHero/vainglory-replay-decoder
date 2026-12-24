  // One clock and one seek path for the pair, team flow, tables and original feed.
  function growthSpan(series) {
    const rows = series.spans;
    const run = rows[through(rows, cursor, s => s.first_tick)];
    if (run && cursor <= run.last_tick && cursor === atRecord(record(cursor))) return run;
  }

  const updateGrowth = (() => {
    const report = JSON.parse($('growth-data').textContent);
    if (report.status === 'unavailable') {
      $('g-scope').hidden = $('g-content').hidden = true;
      return () => {
        $('g-status').textContent = lang('비교 가능한 선수 기록이 없습니다.', 'No comparable player history.') +
          ' (' + report.reason + ')';
      };
    }
    const roster = report.players;
    const {window_seconds: windowSize, build_hold_seconds: hold, max_gap_seconds: gap} = report.rules;
    const plotPair = growthChart(), journal = growthJournal();
    const fields = ['net_worth', 'minion_kills', 'kills', 'deaths', 'assists'];
    const speed = fields.slice(0, 2);
    const stages = ['a', 'b'];
    let scope = 'other', pair = [roster.find(p => p.team === 1), roster.find(p => p.team === 2)];
    let field = fields[0], peak = field, locale, anchor = null;
    const pick = key => roster.find(p => p.key === key);
    const press = (el, active) => el.setAttribute('aria-pressed', String(active));

    function choosePair(first, second) {
      const choices = roster.filter(p => p !== first && (scope === 'all' || (p.team === first.team) === (scope === 'same')));
      pair = [first, choices.includes(second) ? second : choices[0]];
      const option = p => new Option(teamName(p.team) + ' · ' + label(p), p.key);
      $('g-a').replaceChildren(...roster.map(option));
      $('g-b').replaceChildren(...choices.map(option));
      for (const [i, side] of stages.entries()) {
        $('g-' + side).value = pair[i].key;
        $('g-name-' + side).textContent = side.toUpperCase() + ' · ' + label(pair[i]);
        $('g-col-' + side).textContent = side.toUpperCase() + ' · ' + pair[i].key;
      }
      for (const b of $('g-scope').children) press(b, b.dataset.scope === scope);
      best();
      refresh(true);
    }
    function setField(key) {
      field = key;
      if (speed.includes(key)) {
        peak = key;
        best();
      }
      refresh();
    }
    function best() {
      for (const b of $('g-peaks').children) press(b, b.dataset.peak === peak);
      $('g-best').replaceChildren(...pair.map((p, i) => {
        const row = node('div');
        row.append(node('b', i ? 'B' : 'A', 'g-pill ' + (i ? 'gb' : 'ga')));
        const series = p.series[peak], w = series.largest_gain;
        if (!w) {
          row.append(node('small', series.status !== 'supported' ? lang('미확정', 'Unavailable') :
            series.window_ready ? lang('증가 없음', 'No increase') : lang('연속 기록 부족', 'Insufficient coverage')));
          return row;
        }
        const value = node('b', '+' + fmt(w.gain));
        value.append(node('small', fmt(w.elapsed_seconds) + lang('초', ' s')));
        row.append(value);
        for (const [edge, name] of [['start', lang('시작', 'Start')], ['end', lang('끝', 'End')]]) {
          const point = w[edge], caption = time(point.record_time);
          const jump = button('', () => {
            field = peak;
            seek(point.tick);
          });
          jump.append(node('span', name), node('b', caption));
          jump.dataset.tick = point.tick;
          jump.setAttribute('aria-label', [label(p), names()[peak], name, caption].join(' · '));
          row.append(jump);
        }
        return row;
      }));
    }

    // Windows and pinned ranges may use only two addressable endpoints
    // inside the same run of this field. Never carry a point across a break.
    function observation(p, from, to) {
      const state = valuesAt(p.key, cursor);
      const row = {};
      for (const key of fields) {
        if (!growthSpan(p.series[key])) continue;
        row[key] = state[key];
      }
      const table = anchor == null ? {...row} : {};
      const seconds = from < 0 ? 0 : record(to) - record(from);
      if (seconds > 0 && atRecord(record(from)) === from && atRecord(record(to)) === to) {
        const a = valuesAt(p.key, from), b = valuesAt(p.key, to);
        for (const key of fields) {
          const run = growthSpan(p.series[key]);
          if (!run || from < run.first_tick || to > run.last_tick) continue;
          const change = b[key] - a[key];
          if (anchor != null) table[key] = change;
          if (speed.includes(key) && seconds >= windowSize) table[key + '_rate'] = change * 60 / seconds;
        }
      }
      return {row, table};
    }

    function comparison() {
      const pinned = anchor != null;
      const from = pinned ? Math.min(anchor, cursor) : through(ticks, record(cursor) - windowSize, t => t[1]);
      const to = pinned ? Math.max(anchor, cursor) : cursor;
      const [{row: first, table: a}, {row: second, table: b}] = pair.map(p => observation(p, from, to));
      const gapText = (key, x = a, y = b) => x[key] == null || y[key] == null ? '—' : signed(x[key] - y[key]);
      for (const btn of $('g-fields').children) press(btn, btn.dataset.field === field);
      $('g-value-a').textContent = fmt(first[field]);
      $('g-value-b').textContent = fmt(second[field]);
      $('g-gap').textContent = 'A − B  ' + gapText(field, first, second);
      $('g-desc').textContent = [names()[field], label(pair[0]), fmt(first[field]), label(pair[1]),
        fmt(second[field]), $('seek').getAttribute('aria-valuetext')].join(' · ');
      const titles = {...names(), net_worth_rate: lang('골드/분', 'Gold/min'), minion_kills_rate: lang('CS/분', 'CS/min')};
      $('g-body').replaceChildren(...[...fields, 'net_worth_rate', 'minion_kills_rate'].map(key => {
        const tr = node('tr', null, field === key ? 'current' : '');
        tr.dataset.field = key;
        const header = node('th', titles[key]);
        header.scope = 'row';
        tr.append(header, node('td', fmt(a[key]), 'ga'), node('td', fmt(b[key]), 'gb'), node('td', gapText(key)));
        return tr;
      }));
      const earlier = atRecord(record(cursor)) !== cursor;
      const missing = fields.some(k => a[k] == null || b[k] == null);
      const seconds = from < 0 ? 0 : record(to) - record(from);
      $('g-pin').disabled = anchor == null && earlier;
      $('g-pin').textContent = pinned ? lang('고정 해제', 'Unpin') : lang('시점 고정', 'Pin time');
      press($('g-pin'), pinned);
      $('g-anchor').hidden = !pinned;
      if (pinned) $('g-anchor').textContent = lang('기준 ', 'Pinned ') + time(record(anchor));
      $('g-current').textContent = pinned ? lang('구간 변화량', 'Interval gains') : lang('선택 시점', 'At selection');
      $('g-interval').textContent = pinned ? time(record(from)) + ' → ' + time(record(to)) +
        lang(' · 기록 ' + fmt(seconds) + '초', ' · ' + fmt(seconds) + ' recorded s') : '';
      $('g-coverage').textContent = earlier ? lang('같은 시각의 후속 기록이 있어 선수 비교를 보류합니다.',
        'Later ticks share this record time. Comparison withheld.') :
        pinned && !seconds ? lang('다른 시점으로 이동해 구간 변화량을 확인하세요.',
          'Move to a different time to compare the interval.') :
        missing ? lang('— 관측이나 연속 기록이 부족합니다. 아래 선수 표에는 공백 전 값이 남을 수 있습니다.',
          '— Insufficient observations or continuity. The original table may retain pre-gap values.') : '';
      const ready = speed.some(k => a[k + '_rate'] != null || b[k + '_rate'] != null);
      $('g-rate').textContent = (ready ? lang((pinned ? '고정 구간 ' : '직전 ') + fmt(seconds) + '초의 기록 기준 분당 증가량입니다.',
        'Per recorded minute over ' + fmt(seconds) + ' s.') :
        lang('분당 속도는 연속 기록 ' + windowSize + '초부터 계산합니다.',
          'Rates require ' + windowSize + ' s of continuous records.')) +
        lang(' 원본 누적 골드(자원 7)는 화면 표시값과 다를 수 있습니다.',
          ' Net worth uses raw resource 7. Cached UI labels may differ.');
      for (const b of $('g-best').querySelectorAll('button')) {
        if (Number(b.dataset.tick) === cursor) b.setAttribute('aria-current', 'time');
        else b.removeAttribute('aria-current');
      }
    }

    $('g-pin').onclick = () => {
      anchor = anchor == null ? cursor : null;
      refresh();
    };
    $('g-anchor').onclick = () => seek(anchor);
    const slider = $('g-seek');
    slider.min = record(0);
    slider.max = record(last);
    slider.step = 'any';
    slider.disabled = record(0) === record(last);
    slider.oninput = () => seek(atRecord(Number(slider.value)));
    slider.onkeydown = $('seek').onkeydown;
    for (const id of ['start', 'end', 'back', 'forward']) $('g-' + id).onclick = () => $(id).click();
    $('g-basis').options[1].disabled = !mapped;
    $('g-jump').onsubmit = e => {
      e.preventDefault();
      $('basis').value = $('g-basis').value;
      $('target').value = $('g-target').value;
      $('jump').requestSubmit();
    };
    // The original form also handles invalid cutoffs, which do not call seek.
    $('jump').addEventListener('submit', () => {
      $('g-target').value = $('target').value;
      $('g-basis').value = $('basis').value;
      $('g-error').textContent = $('error').textContent;
      $('g-request').textContent = $('request').textContent;
    });
    $('g-a').onchange = () => choosePair(pick($('g-a').value), pair[1]);
    $('g-b').onchange = () => choosePair(pair[0], pick($('g-b').value));
    $('g-swap').onclick = () => choosePair(pair[1], pair[0]);
    for (const b of $('g-scope').children) b.onclick = () => {
      scope = b.dataset.scope;
      choosePair(...pair);
    };
    for (const b of $('g-peaks').children) b.onclick = () => setField(b.dataset.peak);

    function translate() {
      locale = document.documentElement.lang;
      for (const [target, ko, en] of [
        ['g-title', '비교', 'Pair'], ['g-build-title', '빌드', 'Items'], ['flow-title', '구간', 'Flow'],
        ['chart-title', '팀', 'Teams'], ['feed-title', '기록', 'Log'], ['table-title', '선수', 'Roster']
      ]) document.querySelector('[data-focus="' + target + '"]').textContent = lang(ko, en);
      for (const [id, ko, en] of [
        ['a', '선수 A', 'Player A'], ['b', '선수 B', 'Player B'], ['swap', '두 선수 바꾸기', 'Swap players'],
        ['seek', '선수 비교 기록 시각', 'Player comparison time'], ['basis', '시각 기준', 'Time basis'],
        ['target', '이동할 분과 초 또는 초', 'Target minutes and seconds, or seconds'],
        ['filter', '변화 유형', 'Change type'], ['person', '변화가 있는 선수', 'Filter by player'],
        ['search', '아이템 이름 검색', 'Search by item name']
      ]) $('g-' + id).setAttribute('aria-label', lang(ko, en));
      $('g-fields').replaceChildren(...fields.map(key => {
        const b = button(names()[key], () => setField(key));
        b.dataset.field = key;
        return b;
      }));
      if (report.clock.long_gaps) $('g-status').textContent = lang(
        gap + '초 넘는 공백 뒤에는 항목별로 새 값부터 비교합니다.',
        'Each field needs a new value after record gaps over ' + gap + ' s.');
      $('g-peak-note').textContent = lang(
        '기록 ' + windowSize + '초 전까지의 마지막 값과 비교합니다. 시작과 끝을 눌러 해당 시점으로 이동하세요.',
        'Compared to the last tick at or before the ' + windowSize + ' s cutoff. Select either endpoint to jump.');
      $('g-inventory-note').textContent = lang('빌드 변화는 기록에서 ' + hold +
        '초 이상 유지된 구성끼리 비교합니다. 처음 보인 시각으로 이동하며 구매·판매·사용은 미확정입니다.',
        'Build differences compare states retained for at least ' + hold +
        ' recorded seconds. Jumps use first observation. Purchases, sales and use remain unknown.');
      $('g-method').replaceChildren(...[
        lang('두 선은 기록된 마지막 값을 계단식으로 보여 줍니다. 킬·데스·도움·CS는 선수 카운터입니다. 팀 내 비교에서도 A와 B는 선택 순서입니다.',
          'Steps show last recorded values. K/D/A and CS come from player counters. A and B always follow your selection.'),
        lang('기록 시각 기준 ' + windowSize + '초 전까지의 마지막 값을 시작점으로 잡고, 증가량에 60을 곱해 두 기록 사이의 초수로 나눕니다. 증가량이 같은 구간은 먼저 끝난 쪽을 표시합니다.',
          'Start at the last tick at or before the ' + windowSize + ' s cutoff. Rate is gain times 60 divided by actual elapsed record seconds. Equal gains favor the earliest end.'),
        lang('시점을 고정하면 선택 시점 표는 두 기록 중 앞선 값에서 이후 값까지의 변화량을 표시합니다. 그래프 위 수치와 아이템은 현재 시점을 유지합니다.',
          'When pinned, the table shows gains from the earlier to the later tick. The chart labels and inventory stay at the cursor.'),
        lang('누락·값 감소·' + gap + '초 초과 공백에서 구간을 끊습니다. 같은 기록 시각은 마지막 상태만 비교합니다. 추정 경기 시각은 위치 참고용입니다.',
          'Missing or decreasing values and gaps over ' + gap + ' s split runs. Only the last tick at equal record time is comparable. Projected times are annotations.'),
        lang('아이템은 표시 대상만 포함합니다. 순서를 무시하고 종류별 보유 칸 수와 각 칸의 수량을 구분합니다. 수량 0도 한 칸입니다.',
          'Only visible inventory entries count. Ignore order and compare slots and quantities separately. A zero-quantity entry still occupies a slot.'),
        lang('유지 여부는 이후 기록을 포함해 판정합니다. 뒤의 시각은 경과 시간만 보여 주며 별도의 아이템 관측을 뜻하지 않습니다. 짧은 상태와 기록 끝에서 판단할 수 없는 구성은 전체 관측에서 확인하세요.',
          'Retention is retrospective. Later ticks show elapsed time without implying another inventory sample. All item states includes brief and unresolved observations.')
      ].map(t => node('li', t)));
      choosePair(...pair);
    }
    function refresh(reset = false) {
      slider.value = record(cursor);
      slider.setAttribute('aria-valuetext', $('seek').getAttribute('aria-valuetext'));
      for (const id of ['record', 'projected', 'request', 'error']) $('g-' + id).textContent = $(id).textContent;
      for (const id of ['start', 'back', 'forward', 'end']) $('g-' + id).disabled = $(id).disabled;
      $('g-tick').textContent = 'Tick ' + cursor;
      comparison();
      journal(pair, reset);
      plotPair(pair, field, reset, anchor);
    }
    return () => locale === document.documentElement.lang ? refresh() : translate();
  })();
