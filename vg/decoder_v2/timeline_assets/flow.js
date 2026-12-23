  // This panel shares the timeline's single seek function and local team order.
  const updateFlow = (() => {
    const flow = JSON.parse($('flow-data').textContent);
    const metrics = flow.metrics;
    const {hold_seconds: hold, window_seconds: windowSize, max_gap_seconds: silence,
      max_windows_per_category: limit} = flow.rules;
    const usable = key => metrics[key]?.status === 'supported';
    const selector = key => document.querySelector('[data-metric="' + key + '"]');
    const controls = document.querySelectorAll('[data-flow-metric]');
    const chart = $('flow-chart');
    let field, kind, locale, groups, active;
    let mark = () => {};
    const gapLabel = gap => gap === 0 ? lang('동률', 'Even') :
      teamName(gap > 0 ? 1 : 2) + ' +' + fmt(Math.abs(gap));

    // Include the last write at an equal timestamp. Only draw the spans validated
    // by the analyzer. A line stops at the last actual tick before a break.
    function segments() {
      const parts = [];
      for (const {first_tick: start, last_tick: end} of metrics[field].spans) {
        const rows = [];
        let i = through(series, start);
        while (i >= 0 && i < series.length && series[i].tick <= end) {
          const {tick, [field]: pair} = series[i++];
          if (i < series.length && record(series[i].tick) === record(tick)) continue;
          const gap = pair[0] - pair[1];
          if (rows.at(-1)?.gap !== gap) rows.push({tick: Math.max(start, tick), gap});
        }
        if (rows.length) parts.push({rows, end});
      }
      return parts;
    }

    function draw() {
      const w = chart.clientWidth, h = chart.clientHeight;
      if (!w || !h || !field) return;
      const parts = segments();
      const start = record(0), duration = record(last) - start;
      const left = 42, right = w - 8, top = 36, bottom = h - 27, zero = (top + bottom) / 2;
      const x = i => left + (duration ? (record(i) - start) / duration : 0) * (right - left);
      let max = 1;
      for (const {rows} of parts) for (const row of rows) max = Math.max(max, Math.abs(row.gap));
      const step = 10 ** Math.max(0, Math.floor(Math.log10(max)) - 1);
      const ceiling = Math.ceil(max / step) * step;
      const y = gap => zero - (zero - top) * gap / ceiling;
      chart.replaceChildren();
      chart.setAttribute('viewBox', [0, 0, w, h].join(' '));
      function add(tag, attrs, text) {
        const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
        if (text != null) el.textContent = text;
        chart.append(el);
        return el;
      }
      // The top strip uses only qualifying spans. Neutral and unknown gaps stay blank.
      add('text', {x: left - 6, y: 18, 'text-anchor': 'end'}, hold + 's+');
      for (const lead of metrics[field].leads) {
        const from = x(lead.start.tick), length = x(lead.end.tick) - from;
        add('rect', {x: from, y: 5, width: length, height: 17, rx: Math.min(length / 3, 3),
          fill: lead.team === 1 ? 'var(--a)' : 'var(--b)', 'data-lead': lead.team});
        if (length > 15) add('text', {x: from + length / 2, y: 18, class: 'flow-team',
          'text-anchor': 'middle'}, lead.team);
      }
      for (const gap of [ceiling, 0, -ceiling]) {
        const n = Math.abs(gap);
        add('line', {x1: left, x2: right, y1: y(gap), y2: y(gap),
          stroke: n ? '#314458' : '#7b90a9', 'stroke-dasharray': n ? '4 4' : 'none'});
        const value = n >= 1000 ? fmt(n / 1000) + 'k' : fmt(n);
        add('text', {x: left - 6, y: y(gap) + 4, 'text-anchor': 'end'},
          (gap > 0 ? '+' : gap < 0 ? '−' : '') + value);
      }
      const divisions = duration ? Math.min(w < 440 ? 2 : 4, Math.ceil(duration)) : 0;
      for (let i = 0; i <= divisions; i++) {
        const t = divisions ? i / divisions : 0;
        add('text', {x: left + t * (right - left), y: h - 5,
          'text-anchor': i && i === divisions ? 'end' : 'middle'}, time(start + t * duration, duration < 5));
      }
      const highlight = add('rect', {y: top, height: bottom - top, fill: '#c7dfff', opacity: .13});
      for (const {rows, end} of parts) {
        for (const side of [1, -1]) {
          const color = side === 1 ? 'var(--a)' : 'var(--b)';
          let path = 'M' + x(rows[0].tick) + ' ' + zero;
          for (const {tick, gap} of rows) {
            path += 'H' + x(tick).toFixed(2) + 'V' + y(side * gap > 0 ? gap : 0).toFixed(2);
          }
          path += 'H' + x(end);
          add('path', {d: path + 'V' + zero + 'Z', fill: color, opacity: .25});
        }
        let line = '';
        for (const {tick, gap} of rows) {
          line += (line ? 'H' : 'M') + x(tick).toFixed(2) + (line ? 'V' : ' ') + y(gap).toFixed(2);
        }
        add('path', {d: line + 'H' + x(end), fill: 'none', stroke: '#e0ecf7', 'stroke-width': 1.4});
      }
      const rule = add('line', {y1: top - 3, y2: bottom + 3, stroke: 'var(--ink)', 'stroke-width': 1.4});
      const point = add('circle', {r: 4.5, stroke: 'var(--bg)', 'stroke-width': 1.4});
      mark = totals => {
        const px = x(cursor);
        rule.setAttribute('x1', px);
        rule.setAttribute('x2', px);
        const [a, b] = totals[field] || [];
        const finalAtTime = atRecord(record(cursor)) === cursor;
        point.setAttribute('visibility', !finalAtTime || a == null || b == null ? 'hidden' : 'visible');
        if (a != null && b != null) {
          point.setAttribute('cx', px);
          point.setAttribute('cy', y(a - b));
          point.setAttribute('fill', a > b ? 'var(--a)' : a < b ? 'var(--b)' : 'var(--ink)');
        }
        const selected = active && active.start.tick <= cursor && cursor <= active.end.tick;
        highlight.setAttribute('x', selected ? x(active.start.tick) : 0);
        highlight.setAttribute('width', selected ? x(active.end.tick) - x(active.start.tick) : 0);
      };
      mark(totalsAt(cursor));
      chart.onclick = event => {
        const px = event.clientX - chart.getBoundingClientRect().left;
        const ratio = Math.min(1, Math.max(0, (px - left) / (right - left)));
        const t = start + duration * ratio;
        const index = atRecord(t);
        if (!metrics[field].spans.some(s => s.first_tick <= index && t <= record(s.last_tick))) {
          $('flow-request').textContent = lang('비교할 수 없는 구간입니다.', 'No comparison in this gap.');
          return;
        }
        seek(index, undefined, {basis: 1, t});
      };
    }

    function showIntervals() {
      const m = metrics[field];
      const caption = {
        switches: lang('우세 전환', 'Switches'), leads: lang('지속 우세', 'Leads'),
        swings: lang('큰 변화', 'Swings'), recoveries: lang('격차 축소', 'Recoveries')
      };
      const margin = fmt(m.lead_margin);
      const criteria = lang(margin + ' 이상 앞선 상태를 ' + hold + '초 이상 유지',
        'Ahead by at least ' + margin + ' for ' + hold + 's or longer');
      const rules = {
        switches: criteria + lang(' · 직전 지속 우세와 다른 팀', ' · opposite previous sustained lead'),
        leads: criteria + lang(' · 전환 구간 포함', ' · includes switches'),
        swings: lang(windowSize + '초 사이 격차가 ' + fmt(m.swing_threshold) + ' 이상 변한 구간',
          'Gap moved by at least ' + fmt(m.swing_threshold) + ' in ' + windowSize + 's'),
        recoveries: lang(windowSize + '초 동안 뒤지던 팀이 ' + fmt(m.recovery_threshold) + ' 이상 따라붙은 구간',
          'Deficit narrowed by at least ' + fmt(m.recovery_threshold) + ' in ' + windowSize + 's')
      };
      const keys = $('flow-kinds');
      if (!keys.children.length) {
        for (const k of Object.keys(caption)) {
          const control = button('', () => {
            if (kind === k) return;
            kind = k;
            active = null;
            showIntervals();
            refresh(totalsAt(cursor));
          });
          control.dataset.kind = k;
          keys.append(control);
        }
      }
      for (const el of keys.children) {
        const k = el.dataset.kind;
        el.replaceChildren(caption[k], node('b', groups[k].length));
        el.setAttribute('aria-pressed', String(kind === k));
      }
      $('flow-rule').textContent = names()[field] + ' · ' + rules[kind];
      $('flow-empty').textContent = groups[kind].length ? '' :
        lang('기준을 충족한 구간이 없습니다.', 'No observed interval met these criteria.');
      const list = $('flow-list');
      list.replaceChildren();
      for (const item of groups[kind]) {
        const li = node('li');
        const line = node('div', null, 'interval-line');
        const title = item.confirmed ?
          {first: lang('첫 우세', 'First lead'), repeat: lang('우세 재개', 'Lead resumed'),
            switch: lang('우세 전환', 'Lead switch')}[item.kind] + ' · ' + time(item.seconds) + lang(' 유지', ' held') :
          (kind === 'swings' ? lang('쪽으로 ', 'swing ') : lang('추격 ', 'closed by ')) + fmt(item.change);
        line.append(node('strong', teamName(item.team) + ' ' + title, item.team === 1 ? 'one' : 'two'),
          node('span', gapLabel(item.start.gap) + ' → ' + gapLabel(item.end.gap)));
        const jumps = node('div', null, 'interval-jumps');
        for (const [key, label] of [['start', lang('시작', 'Start')], ['confirmed', lang('확인', 'Held')],
          ['end', lang('마지막', 'Last')]]) {
          const spot = item[key];
          if (!spot) continue;
          const requested = key === 'start' ? item.start_cutoff : undefined;
          const jumpTo = button(label + ' ' + time(spot.record_time), () => {
            if (metric !== field) selector(field).click();
            active = item;
            request = null;
            seek(spot.tick, undefined, requested == null ? undefined : {basis: 1, t: requested});
          });
          jumpTo.dataset.tick = spot.tick;
          jumpTo.dataset.jump = key;
          const full = teamName(item.team) + ' · ' + caption[kind] + ' · ' + label +
            lang(' · 기록 ', ' · Record ') + time(spot.record_time) +
            lang(' · 추정 경기 ', ' · Projected ') + time(spot.projected_game_time);
          jumpTo.title = full;
          jumpTo.setAttribute('aria-label', full);
          jumps.append(jumpTo);
        }
        li.append(line, jumps);
        list.append(li);
      }
      list.scrollTop = 0;
    }

    function configure(key) {
      const m = metrics[key];
      locale = document.documentElement.lang;
      const changed = field !== key;
      field = key;
      groups = {switches: m.leads.filter(v => v.kind === 'switch'), leads: m.leads,
        swings: m.swings, recoveries: m.recoveries};
      if (changed) {
        kind = ['switches', 'swings', 'recoveries', 'leads'].find(k => groups[k].length) || 'leads';
        active = null;
      }
      for (const control of controls) {
        control.disabled = !usable(control.dataset.flowMetric);
        control.setAttribute('aria-pressed', String(control.dataset.flowMetric === key));
        control.onclick = () => selector(control.dataset.flowMetric).click();
      }
      const notes = [];
      if (flow.clock.long_gaps) notes.push(lang('긴 기록 공백 ', 'Long gaps ') + flow.clock.long_gaps);
      if (m.missing_instants) notes.push(lang('양 팀 합계를 확인할 수 없는 시점 ', 'Instants without both totals ') +
        fmt(m.missing_instants) + lang('개 제외', ' excluded'));
      for (const name of Object.keys(metrics)) {
        if (!usable(name)) notes.push(names()[name] + lang(' 비교 불가', ' unavailable'));
      }
      const headline = $('flow-sequence');
      headline.replaceChildren();
      if (m.leads.length) {
        headline.append(lang('지속 우세 순서', 'Sustained leads'));
        for (const lead of m.leads) {
          if (lead.kind === 'repeat') continue;
          if (headline.childElementCount) headline.append(lead.kind === 'first' ? lang('공백 후', 'after gap') : '→');
          headline.append(node('strong', teamName(lead.team), lead.team === 1 ? 'one' : 'two'));
        }
      }
      $('flow-status').textContent = notes.join(' · ');
      $('flow-method').replaceChildren(...[
        lang('상단 띠의 숫자는 해당 구간에 앞선 팀입니다. 기준을 채운 뒤에 시작점까지 거슬러 표시합니다.',
          'The numbered strip identifies the leading team from the start of each qualifying run, in retrospect.'),
        lang('같은 기록 시각은 마지막 상태로 묶습니다. 필드가 없거나 기록이 ' + silence + '초 넘게 비면 연결을 끊습니다.',
          'Equal record times use the last state. Missing totals or a gap over ' + silence + 's break continuity.'),
        lang('동률이나 기준 미달이면 유지 시간을 다시 셉니다. 반대 팀이 기준을 채울 때만 전환으로 셉니다.',
          'A tie or a smaller lead resets the timer. Only a sustained lead by the other team counts as a switch.'),
        lang('시작은 기준에 든 첫 기록, 확인은 유지 시간을 채운 첫 기록, 마지막은 그 구간의 마지막 관측입니다.',
          'Start, Held and Last mark the first qualifying tick, first tick meeting the hold time and last supported tick.'),
        lang('변화와 축소는 각 시점에서 ' + windowSize + '초 전까지의 마지막 기록과 비교합니다. 각 목록에서 겹치지 않는 큰 구간을 최대 ' + limit + '개 고릅니다.',
          'Swings and recoveries compare against the last tick through ' + windowSize + 's earlier. Each list shows up to ' + limit + ' non-overlapping intervals ranked by size.'),
        lang('축소는 도중에 동률이나 역전이 없는 구간만 셉니다. 마지막 동률은 허용합니다. 전환은 지속 우세 목록에도 포함됩니다.',
          'Recoveries cannot pass through a tie or cross sides but can end tied. Switches are also listed under Leads.')
      ].map(s => node('li', s)));
      showIntervals();
      draw();
    }

    function refresh(totals) {
      const [a, b] = totals[field] || [];
      $('flow-one').textContent = fmt(a);
      $('flow-two').textContent = fmt(b);
      $('flow-gap').textContent = a == null || b == null ? '—' : gapLabel(a - b);
      $('flow-record').textContent = time(record(cursor));
      $('flow-game').textContent = time(ticks[cursor][2]);
      $('flow-tick').textContent = 'Tick ' + cursor;
      $('flow-desc').textContent = names()[field] + ' · ' + $('flow-gap').textContent +
        lang(' · 기록 ', ' · Record ') + time(record(cursor));
      $('flow-request').textContent = atRecord(record(cursor)) === cursor ? $('request').textContent :
        lang('같은 시각에 후속 기록이 있어 격차 점을 숨겼습니다.',
          'Later records share this time. The gap marker is hidden.');
      if (active && (cursor < active.start.tick || cursor > active.end.tick)) active = null;
      Array.from($('flow-list').children).forEach((row, i) => {
        const selected = active === groups[kind][i];
        row.classList.toggle('selected', selected);
        for (const b of row.querySelectorAll('button')) {
          if (selected && Number(b.dataset.tick) === cursor) b.setAttribute('aria-current', 'time');
          else b.removeAttribute('aria-current');
        }
      });
      mark(totals);
    }

    if (flow.status === 'unavailable') {
      $('flow-grid').hidden = $('flow-notes').hidden = $('flow-metrics').hidden = true;
      return () => {
        $('flow-status').textContent = lang('비교할 수 있는 양 팀 기록이 없습니다.', 'No comparable team history.') +
          ' (' + flow.reason + ')';
      };
    }
    // The ordinary viewer starts on net worth. An export with counters
    // only should open on its usable metric in both linked plots.
    if (!usable(metric)) {
      metric = 'kills';
      selector('net_worth').setAttribute('aria-pressed', 'false');
      selector(metric).setAttribute('aria-pressed', 'true');
    }
    new ResizeObserver(draw).observe(chart);
    return totals => {
      const key = usable(metric) ? metric : field;
      if (field !== key || locale !== document.documentElement.lang) configure(key);
      refresh(totals);
    };
  })();
