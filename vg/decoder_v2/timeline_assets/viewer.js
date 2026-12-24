// One offline report. A tick is the end of an equal-time group within one section.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const data = JSON.parse($('timeline').textContent);
  const {players, changes, team_series: series} = data;
  const {ticks} = data.clock;
  const last = ticks.length - 1;
  const available = !!(ticks.length && players.length);
  const mapped = data.clock.status === 'accepted';
  const byPlayer = new Map(players.map(p => [p.key, p]));
  const history = new Map(players.map(p => [p.key, []]));
  const amount = new Intl.NumberFormat('en', {maximumFractionDigits: 2});
  const fmt = n => n == null ? '—' : amount.format(n);
  const signed = n => (n > 0 ? '+' : '') + fmt(n);
  const label = p => p.key + (p.hero ? ' · ' + p.hero : '');
  const itemName = item => item.name + (item.quantity === 1 ? '' : ' ×' + item.quantity);
  const lang = (ko, en) => document.documentElement.lang === 'ko' ? ko : en;
  const names = () => ({
    kills: lang('킬', 'Kills'), deaths: lang('데스', 'Deaths'), assists: lang('도움', 'Assists'),
    minion_kills: 'CS', gold_balance: lang('잔액', 'Balance'), net_worth: lang('누적 골드', 'Net worth')
  });
  const teamName = id => id == null ? lang('팀 미확정', 'Team unknown') : lang('팀 ', 'Team ') + id;
  const pad = n => String(n).padStart(2, '0');
  function time(value, precise = true) {
    if (value == null) return lang('미확정', 'Unavailable');
    const s = Math.abs(value);
    const part = precise ? '.' + pad(Math.floor(s * 100) % 100) : '';
    return (value < 0 ? '−' : '') + Math.floor(s / 60) + ':' + pad(Math.floor(s % 60)) + part;
  }
  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
  }
  function button(text, click) {
    const el = node('button', text);
    el.type = 'button';
    el.addEventListener('click', click);
    return el;
  }
  // Last inclusive prefix. Apply binary search only to monotone sequences.
  function through(rows, limit, value = row => row.tick) {
    let lo = 0, hi = rows.length;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (value(rows[mid]) <= limit) lo = mid + 1;
      else hi = mid;
    }
    return lo - 1;
  }
  const record = tick => ticks[tick][1];
  const atRecord = second => Math.max(0, through(ticks, second, t => t[1]));
  const valuesAt = (key, tick) => {
    const rows = history.get(key);
    return rows[through(rows, tick)]?.after || {};
  };
  const totalsAt = tick => series[through(series, tick)] || {};
  const log = [];
  for (const change of changes) {
    if (!change.player) {
      log.push(change);
      continue;
    }
    const list = history.get(change.player);
    const before = list.at(-1)?.after || {};
    const entry = {...change, before, after: {...before, ...change.values}};
    list.push(entry);
    if (change.kind !== 'baseline') log.push(entry);
  }

  const kills = log.filter(e => e.values?.kills > e.before?.kills);
  let cursor = last, metric = 'net_worth', events = [], selected = -1, request = null;
  const rows = new Map();
  function filter(preserve = false) {
    const category = $('category').value, player = $('player').value;
    events = log.filter(e => {
      if (player && e.player !== player) return false;
      const kill = e.values?.kills != null;
      if (category === 'key') return kill || e.kind === 'items';
      if (category === 'kills') return kill;
      return category === 'all' || category === e.kind;
    });
    seek(cursor, preserve === true ? selected : undefined);
  }
  function describe(e) {
    if (e.kind === 'end_request') return lang('종료 요청 기록', 'Recorded end request');
    if (e.kind === 'items') {
      // Compare multisets, including repeated instances. No purchases are inferred.
      const remaining = e.before.items.map(itemName);
      const added = [];
      for (const item of e.after.items.map(itemName)) {
        const ix = remaining.indexOf(item);
        if (ix < 0) added.push('+ ' + item);
        else remaining.splice(ix, 1);
      }
      return [...remaining.map(item => '− ' + item), ...added].join(' · ')
        || lang('보유 순서 변경', 'Inventory order changed');
    }
    return Object.keys(e.values).map(field => {
      const n = e.after[field], old = e.before[field];
      const change = e.kind === 'gold' ? signed(n - old) : fmt(old) + ' → ' + fmt(n);
      return names()[field] + ' ' + change;
    }).join(' · ');
  }
  function feed() {
    const previousFocus = $('feed').contains(document.activeElement);
    const from = Math.max(0, Math.min(events.length - 6, selected - 3));
    $('count').textContent = fmt(selected + 1) + ' / ' + fmt(events.length);
    $('prev').disabled = prevIndex() < 0;
    $('next').disabled = selected + 1 >= events.length;
    $('feed').replaceChildren();
    if (!events.length) $('feed').append(node('li', lang('선택한 변화가 없습니다.', 'No matching changes.'), 'note'));
    events.slice(from, from + 6).forEach((event, n) => {
      const index = from + n;
      const row = node('li');
      const jump = button(null, () => seek(event.tick, index));
      const player = byPlayer.get(event.player);
      const heading = node('span', null, 'entry');
      heading.append(node('span', player ? label(player) : 'VGR', ['','one','two'][player?.team]),
                     node('small', time(record(event.tick))));
      jump.append(heading, node('b', describe(event)));
      jump.setAttribute('aria-current', String(index === selected));
      row.append(jump);
      $('feed').append(row);
    });
    if (previousFocus) $('feed').querySelector('[aria-current="true"]')?.focus({preventScroll: true});
  }
  function prevIndex() {
    return selected >= 0 && events[selected].tick < cursor ? selected : selected - 1;
  }
  function choose(index) {
    if (events[index]) seek(events[index].tick, index);
  }
  function makeTables() {
    rows.clear();
    $('tables').replaceChildren();
    for (const team of [1, 2, null]) {
      const members = players.filter(p => p.team === team);
      if (!members.length) continue;
      const card = node('section', null, 'panel ' + (['','one','two'][team] || ''));
      const title = node('h3', teamName(team), 'club');
      const total = node('small');
      total.id = 'total' + team;
      title.append(total);
      const table = node('table');
      table.setAttribute('aria-label', teamName(team));
      const head = table.createTHead().insertRow();
      for (const name of [lang('선수', 'Player'), 'K/D/A', 'CS', names().net_worth, names().gold_balance]) {
        head.append(node('th', name));
      }
      for (const p of members) {
        const body = table.createTBody();
        const line = body.insertRow();
        const selector = button(label(p), () => {
          $('player').value = $('player').value === p.key ? '' : p.key;
          filter();
        });
        const titleCell = node('th');
        titleCell.scope = 'row';
        titleCell.append(selector);
        line.append(titleCell);
        const cells = Array.from({length: 4}, () => line.insertCell());
        const items = body.insertRow().insertCell();
        items.colSpan = 5;
        items.className = 'items';
        rows.set(p.key, {body, selector, cells, items});
      }
      card.append(title, table);
      $('tables').append(card);
    }
  }
  function updateTables(totals) {
    $('clear').hidden = !$('player').value;
    for (const id of [1, 2]) {
      const el = $('total' + id);
      if (el) el.textContent = names().kills + ' ' + fmt(totals.kills?.[id - 1])
        + ' · ' + names().net_worth + ' ' + fmt(totals.net_worth?.[id - 1]);
    }
    for (const p of players) {
      const {body, selector, cells, items} = rows.get(p.key);
      const chosen = $('player').value === p.key;
      body.classList.toggle('selected', chosen);
      selector.setAttribute('aria-pressed', String(chosen));
      const v = valuesAt(p.key, cursor);
      const stats = [v.kills, v.deaths, v.assists].map(fmt).join('/');
      const values = [stats, fmt(v.minion_kills), fmt(v.net_worth), fmt(v.gold_balance)];
      cells.forEach((cell, i) => { cell.textContent = values[i]; });
      let inventory = p.support.items === 'supported'
        ? lang('기준값 전', 'Before baseline') : lang('판독 불가', 'Unavailable');
      if (v.items) inventory = v.items.map(itemName).join('  ·  ') || lang('없음', 'None');
      items.textContent = lang('보유  ', 'Held  ') + inventory;
    }
  }

  // The horizontal scale is always record time. Draw steps only after a known
  // total exists. Moving the cursor never rebuilds thousands of path segments.
  let moveMarker = () => {};
  function plot() {
    const chart = $('chart');
    const w = chart.clientWidth, h = chart.clientHeight;
    if (!w || !h || !available) return;
    chart.replaceChildren();
    chart.setAttribute('viewBox', [0, 0, w, h].join(' '));
    const start = record(0), span = record(last) - start;
    const showLanes = data.team_status === 'supported' && kills.length > 0;
    const left = 47, right = w - 12, bottom = h - (showLanes ? 63 : 26), top = 14;
    const x = t => span ? left + (record(t) - start) * (right - left) / span : left;
    let max = 0, known = false;
    for (const point of series) {
      for (const value of point[metric]) {
        if (value != null) { known = true; max = Math.max(max, value); }
      }
    }
    const unit = 10 ** Math.floor(Math.log10(Math.max(1, max / 4)));
    const step = [1, 2, 2.5, 5, 10].map(n => n * unit)
      .find(n => n * 4 >= max && (metric !== 'kills' || Number.isInteger(n)));
    const ceiling = step * 4;
    const y = n => bottom - n * (bottom - top) / ceiling;
    const draw = (tag, attrs, text) => {
      const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
      if (text != null) el.textContent = text;
      chart.append(el);
      return el;
    };
    if (known) {
      for (let i = 0; i <= 4; i++) {
        const n = i * step, a = y(n);
        draw('line', {x1: left, x2: right, y1: a, y2: a, class: 'grid'});
        const title = n >= 1000 ? fmt(n / 1000) + 'k' : fmt(n);
        draw('text', {x: left - 8, y: a + 4, 'text-anchor': 'end'}, title);
      }
    }
    $('no-series').hidden = known;
    $('no-series').textContent = lang('팀 합계를 확인할 수 없습니다.', 'Team totals unavailable.');
    const divisions = span > 0 ? Math.max(1, Math.min(Math.floor(span), w < 540 ? 3 : 6)) : 0;
    for (let i = 0; i <= divisions; i++) {
      const part = divisions ? i / divisions : 0;
      draw('text', {x: left + part * (right - left), y: h - 5,
        'text-anchor': i === divisions ? 'end' : 'middle'}, time(start + span * part, span < 5));
    }
    for (const side of [0, 1]) {
      let path = '', previous = null;
      for (let i = 0; i < series.length; i++) {
        const point = series[i];
        if (i + 1 < series.length && record(point.tick) === record(series[i + 1].tick)) continue;
        const value = point[metric][side];
        if (value === previous) continue;
        const px = x(point.tick).toFixed(2);
        if (value == null) path += 'H' + px;
        else path += (previous == null ? 'M' + px + ' ' : 'H' + px + 'V') + y(value).toFixed(2);
        previous = value;
      }
      if (previous != null) path += 'H' + right;
      if (path && span) draw('path', {d: path, fill: 'none', stroke: side ? 'var(--b)' : 'var(--a)',
        'stroke-width': 2.1, 'stroke-dasharray': side ? '7 4' : 'none'});
    }
    $('lane-note').hidden = !showLanes;
    const hits = [];
    if (showLanes) {
      for (const team of [1, 2]) {
        const color = team === 1 ? 'var(--a)' : 'var(--b)';
        const py = bottom + 15 + 16 * (team - 1);
        draw('line', {x1: left, x2: right, y1: py, y2: py, class: 'grid'});
        draw('text', {x: left - 8, y: py + 4, 'text-anchor': 'end'}, 'K' + team);
        let marks = '';
        for (const event of kills) {
          if (byPlayer.get(event.player).team !== team) continue;
          const px = x(event.tick);
          hits.push({px, py, event});
          marks += 'M' + px.toFixed(2) + ' ' + (py - 5) + 'v10';
        }
        draw('path', {d: marks, 'data-lane': team, stroke: color, 'stroke-width': 2.5});
      }
    }
    const rule = draw('line', {y1: top, y2: showLanes ? bottom + 37 : bottom,
      stroke: 'var(--ink)', 'stroke-opacity': .78, 'stroke-width': 1.4});
    const dots = [draw('circle', {r: 5, fill: 'var(--a)', stroke: 'var(--bg)'}),
                   draw('rect', {width: 8, height: 8, fill: 'var(--b)', stroke: 'var(--bg)'})];
    moveMarker = totals => {
      const px = x(cursor);
      rule.setAttribute('x1', px);
      rule.setAttribute('x2', px);
      dots.forEach((dot, side) => {
        const n = totals[metric]?.[side];
        dot.setAttribute('visibility', n == null ? 'hidden' : 'visible');
        if (n != null) {
          dot.setAttribute(side ? 'x' : 'cx', px - 4 * side);
          dot.setAttribute(side ? 'y' : 'cy', y(n) - 4 * side);
        }
      });
    };
    moveMarker(totalsAt(cursor));
    chart.onclick = e => {
      const box = chart.getBoundingClientRect();
      const px = e.clientX - box.left, py = e.clientY - box.top;
      let closest = null, distance = 11;
      for (const hit of hits) {
        const d = Math.hypot(hit.px - px, hit.py - py);
        if (d < distance) { closest = hit.event; distance = d; }
      }
      if (closest) {
        const index = events.indexOf(closest);
        return seek(closest.tick, index < 0 ? undefined : index);
      }
      const ratio = (px - left) / (right - left);
      seek(atRecord(start + span * Math.max(0, Math.min(1, ratio))));
    };
  }

  function seek(tick, index, cutoff) {
    if (!available) return;
    if (tick !== cursor || cutoff) request = cutoff;
    $('request').textContent = request ?
      (request.basis === 1 ? lang('요청 기록 시각 ', 'Requested record time ') :
        lang('요청한 추정 경기 시각 ', 'Requested projected game time ')) + time(request.t) +
      lang(' · 적용한 마지막 기록 ', ' · Last applied tick ') + time(ticks[tick][request.basis]) : '';
    cursor = Math.max(0, Math.min(last, tick));
    selected = index ?? through(events, cursor);
    const totals = totalsAt(cursor);
    const [a, b] = totals[metric] || [null, null];
    $('score1').textContent = fmt(a);
    $('score2').textContent = fmt(b);
    $('gap').textContent = a == null || b == null ? '—' : a === b ? lang('동일', 'Even') :
      teamName(a > b ? 1 : 2) + ' +' + fmt(Math.abs(a - b));
    $('record').textContent = time(record(cursor));
    $('projected').textContent = time(ticks[cursor][2]);
    $('seek').value = record(cursor);
    const clocks = lang('기록 ', 'Record ') + $('record').textContent
      + lang(' · 추정 경기 ', ' · Projected game ') + $('projected').textContent;
    $('seek').setAttribute('aria-valuetext', clocks);
    $('table-time').textContent = lang('기록 ', 'Record ') + $('record').textContent;
    $('feed-time').textContent = clocks;
    $('summary').textContent = clocks + ' · ' + names()[metric] + ' · ' +
      teamName(1) + ' ' + fmt(a) + ' · ' + teamName(2) + ' ' + fmt(b);
    $('error').textContent = '';
    $('start').disabled = $('back').disabled = cursor === 0;
    $('end').disabled = $('forward').disabled = cursor === last;
    moveMarker(totals);
    updateTables(totals);
    feed();
    // @flow:seek
  }
  function shift(seconds) {
    let target = atRecord(record(cursor) + seconds);
    // Large gaps must not trap keyboard users on the same recorded instant.
    if (seconds > 0 && target <= cursor && cursor < last) target = atRecord(record(cursor + 1));
    seek(target);
  }
  function jump(event) {
    event.preventDefault();
    const raw = $('target').value.trim();
    const basis = Number($('basis').value);
    const match = /^(?:(\d+):([0-5]\d(?:\.\d+)?)|(\d+(?:\.\d+)?))$/.exec(raw);
    const fail = message => {
      request = null;
      $('request').textContent = '';
      $('error').textContent = message;
    };
    if (!match) return fail(lang('분:초 또는 초를 입력하세요.', 'Use minutes:seconds or seconds.'));
    const t = match[3] == null ? Number(match[1]) * 60 + Number(match[2]) : Number(match[3]);
    if (basis === 2 && !mapped) return fail(lang('기록 시각만 사용 가능합니다.', 'Record time only.'));
    if (!Number.isFinite(t) || t < ticks[0][basis] || t > ticks[last][basis]) {
      return fail(lang('기록 범위를 벗어났습니다.', 'Outside recorded coverage.'));
    }
    if (basis === 1) return seek(atRecord(t), undefined, {basis, t});
    // Same predicate as NativeQuery. A game-time cutoff after a clock
    // reversal can select a non-prefix, which must be refused.
    let end = -1;
    for (let i = 0; i <= last; i++) {
      if (ticks[i][2] <= t) {
        if (i !== end + 1) return fail(lang('추정 시각이 겹칩니다. 기록 시각을 선택하세요.',
          'Ambiguous projected time. Choose record time.'));
        end = i;
      }
    }
    seek(end, undefined, {basis, t});
  }

  const translated = Array.from(document.querySelectorAll('[data-en]'), el => [el, el.textContent]);
  function render() {
    const korean = document.documentElement.lang === 'ko';
    for (const [el, ko] of translated) el.textContent = lang(ko, el.dataset.en);
    document.title = 'VGR · ' + document.querySelector('h1').textContent;
    $('locale').textContent = lang('English', '한국어');
    $('locale').lang = korean ? 'en' : 'ko';
    $('mode').textContent = data.team_size ? data.team_size + 'v' + data.team_size : lang('모드 미확정', 'Unknown mode');
    const terminal = data.end_request.status;
    const notices = [];
    const terminalLabel = {
      missing: lang('종료 요청 없음', 'No end request'),
      multiple: lang('종료 기록이 여러 건입니다.', 'Multiple end records.'),
      unavailable: lang('종료 요청 판독 불가', 'End request unavailable'),
      unsupported_layout: lang('지원하지 않는 종료 기록', 'Unsupported end record'),
      no_op: lang('적용되지 않는 종료 기록', 'No-op end record'),
      validation_error: lang('종료 요청 검증 오류', 'End request validation error')
    }[terminal] || lang('종료 요청 기록', 'Recorded end request');
    if (!available) {
      notices.push(lang('표시할 수 있는 상태가 없습니다.', 'No supported timeline.') + ' (' + data.support_status + ')');
    } else {
      if (data.support_status !== 'supported') notices.push(lang('일부 필드를 판독할 수 없습니다.', 'Some fields unavailable.'));
      if (data.team_status !== 'supported') notices.push(lang('팀 구성을 확인할 수 없어 합계를 생략했습니다.',
        'Team grouping is incomplete. Totals withheld.'));
      if (!mapped) notices.push(lang('경기 시각은 환산할 수 없어 기록 시각만 표시합니다.',
        'Only record time is available.'));
      if (terminal !== 'queued_request') notices.push(terminalLabel);
    }
    $('notice').textContent = notices.join(' ');
    const end = log.find(e => e.kind === 'end_request');
    const boundary = data.end_request.boundary;
    const caption = end ? terminalLabel + ' ' + time(record(end.tick)) +
      lang(' · 같은 시각 후속 기록 ', ' · Later records at that time ') + boundary.following_same_time +
      lang(' · 이후 기록 ', ' · Later timestamps ') + boundary.following_later_time : terminalLabel;
    $('evidence').replaceChildren(
      node('span', lang('기록 조각 ', 'Sections ') + data.coverage.section_count),
      node('span', caption),
      node('span', lang('승리 팀과 실제 종료 시각은 미확정입니다.', 'Winner and actual end time are unverified.'))
    );
    $('notes').replaceChildren(...[
      lang('가로축은 기록 시각입니다. 각 값은 선택 시점까지 마지막으로 확인된 상태이며, 기록이 없는 구간은 보간하지 않습니다.',
           'The horizontal axis uses record time. Each value reflects the last recorded state through the selection. No interpolation.'),
      lang('추정 경기 시각은 구간별 기준 시계로 환산합니다. 경기 시각이 되돌아가 한 시점이 여러 구간에 걸치면 이동을 보류합니다.',
           'Projected game time uses section anchors. A game-time selection that includes later records after a gap is refused.'),
      lang('같은 조각에서 시각이 같은 기록은 입력 순서대로 적용합니다. 변화 한 건을 선택해도 표는 그 묶음 전체를 반영합니다.',
           'Equal-time records in one section are applied in order. Selecting a change shows the entire tick.'),
      lang('킬은 카운터 증감입니다. 첫 수치를 킬로 세지 않으며, 희생자나 처치 원인을 추정하지 않습니다.',
           'Kills are counter changes. Initial values do not count as events. Victims and causes are unknown.'),
      lang('누적 골드와 잔액은 기록된 자원 7과 6입니다. 소수 둘째 자리까지 표시하며, 결과 화면의 골드 문구와 다를 수 있습니다.',
           'Net worth and spendable balance are recorded resources 7 and 6, shown to two decimals. Scoreboard labels may differ.'),
      lang('아이템은 표시 가능한 보유 상태입니다. 슬롯 순서나 구매·판매·사용 여부는 확인되지 않습니다.',
           'Items represent HUD-eligible possessions. Slot order, purchases, sales and usage are unverified.'),
      lang('팀 1과 2는 일관된 원본 팀 값입니다. 화면 방향은 알 수 없습니다. — 표시는 기준값이 없거나 필드를 판독할 수 없다는 뜻입니다.',
           'Teams 1 and 2 use consistent recorded team bytes. Screen orientation is unknown. A dash means missing or unsupported.'),
      lang('판독 실패가 있는 선수의 해당 항목은 전체 구간에서 보류합니다. 원본 클라이언트와 경기 완료는 확인되지 않았습니다. 파일은 비공개로 보관하세요.',
           'If a field fails validation, that player’s affected history is withheld. Client build and match completion are unverified. Keep this report private.')
    ].map(text => node('li', text)));
    if (!available) return;
    for (const [id, ko, en] of [
      ['seek', '기록 시각 이동', 'Seek by record time'], ['basis', '이동 기준', 'Time basis'],
      ['target', '분과 초 또는 초 입력', 'Minutes and seconds, or seconds'],
      ['category', '변화 유형', 'Change type'], ['player', '선수 선택', 'Select player']
    ]) $(id).setAttribute('aria-label', lang(ko, en));
    $('timing-note').textContent = lang(
      '가로축은 기록 시각입니다. 골드는 원본 자원 값이며 마지막 기록은 경기 종료를 보장하지 않습니다.',
      'Record-time axis. Gold uses raw resources. The last record does not establish match completion.');
    const player = $('player').value;
    $('player').replaceChildren(new Option(lang('전체 선수', 'All players'), ''),
      ...players.map(p => new Option(label(p), p.key)));
    $('player').value = player;
    $('basis').options[1].disabled = !mapped;
    $('workspace').hidden = false;
    makeTables();
    filter(events.length > 0);
    plot();
  }

  $('locale').onclick = () => {
    document.documentElement.lang = lang('en', 'ko');
    render();
  };
  if (available) {
    for (const button of document.querySelectorAll('[data-focus]')) {
      button.onclick = () => {
        const target = $(button.dataset.focus);
        target.tabIndex = -1;
        target.focus({preventScroll: true});
        target.scrollIntoView({block: 'start'});
      };
    }
    const slider = $('seek');
    slider.min = record(0);
    slider.max = record(last);
    slider.step = 'any';
    slider.disabled = record(last) === record(0);
    slider.oninput = () => seek(atRecord(Number(slider.value)));
    slider.onkeydown = e => {
      const step = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: 1, ArrowDown: -1, PageDown: -10, PageUp: 10}[e.key];
      if (step || e.key === 'Home' || e.key === 'End') {
        e.preventDefault();
        if (step) shift(step);
        else seek(e.key === 'Home' ? 0 : last);
      }
    };
    $('start').onclick = () => seek(0);
    $('end').onclick = () => seek(last);
    $('back').onclick = () => shift(-10);
    $('forward').onclick = () => shift(10);
    $('jump').onsubmit = jump;
    $('category').onchange = $('player').onchange = () => filter();
    $('prev').onclick = () => choose(prevIndex());
    $('next').onclick = () => choose(selected + 1);
    $('clear').onclick = () => { $('player').value = ''; filter(); $('player').focus(); };
    const buttons = document.querySelectorAll('[data-metric]');
    buttons.forEach(b => b.onclick = () => {
      metric = b.dataset.metric;
      buttons.forEach(el => el.setAttribute('aria-pressed', String(el === b)));
      plot();
      seek(cursor, selected);
    });
    new ResizeObserver(plot).observe($('plot'));
  }
  // @flow:init
  render();
})();
