// The player.js export owns seek, step, relation and reset semantics.
(function () {
  const $ = id => document.getElementById(id);
  const put = (id, value) => { $(id).textContent = value; };
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function message(id, text) {
    put(id, text);
    $(id).hidden = !text;
  }
  function clock(t) {
    if (t === null) return '—';
    const ms = Math.floor(Math.abs(t) * 1000);
    const pad = (n, len = 2) => String(n).padStart(len, '0');
    if (!Number.isSafeInteger(ms)) return String(t) + '초';
    return (t < 0 ? '−' : '') + pad(Math.floor(ms / 60000)) + ':' +
      pad(Math.floor(ms / 1000) % 60) + '.' + pad(ms % 1000, 3);
  }

  const labels = {kills:'킬', deaths:'데스', assists:'도움', minion_kills:'CS',
    gold_balance:'보유 골드', net_worth:'순자산 후보', items:'아이템'};
  const category = {items:'items', gold_balance:'gold', net_worth:'gold'};
  const ops = {seed:'기준값', set:'지정', add:'증감', credit:'반영', linked:'명단 연결',
    checkpoint:'재확인', checkpoint_conflict:'검산 충돌', grant:'목록 추가',
    consume:'목록 갱신', modify_stack:'수량 갱신'};
  const why = {missing_baseline:'기준값 없음', identity_unproved:'선수 연결 미확인',
    unsupported_state:'판독 미지원', unsupported_configuration:'구성 미지원',
    boundary_mismatch:'기록 경계 불일치', missing_sections:'누락 섹션',
    invalid_order_or_clock:'기록 순서·시각 미지원', framing:'불완전한 기록',
    checkpoint_conflict:'검산 충돌', unavailable:'판독 불가', unbased_operation:'기준값 없음',
    checkpoint_disagreement:'검산 불일치'};
  const changes = {baseline:'기준 관측', counters:'계수 변화', items:'보유 목록 변화',
    gold:'골드 변화', end_request:'종료 요청'};
  const caption = key => why[key] || key;
  const fields = Object.keys(labels);

  function open(data) {
    const api = readIndex(data), s = data.summary, players = s.players;
    const last = s.records - 1, log = data.timeline, journal = new Map();
    if (log) for (const [n, kind, keys] of log.changes) journal.set(n, {kind, keys});
    const marks = Array.from(journal.keys());
    const stamps = data.groups.map(g => g[2]);
    const roster = new Map(players.map(p => [p.key, p]));
    const alias = key => data.synthetic && players.length === 2 ? ({P1:'A', P2:'B'}[key] || key) : key;
    const moves = {prevRow:['row', -1], nextRow:['row', 1], prevGroup:['tick', -1], nextGroup:['tick', 1]};
    const buttons = new Map(), cells = new Map();
    let i = data.focus.record, before = false;
    let chosen = players[0]?.key;
    let playing = false, timer = null, previous = 0, elapsed = 0;
    const byRow = () => $('pace').value === 'row';
    const groupAt = n => api.locate(n).g;
    const isBlocked = !!s.state_blockers.length;
    put('origin', data.synthetic ? '합성 예시' : '로컬 녹화');
    put('last', '끝 행 #' + last);
    put('playerCount', players.length + '명');
    $('slider').max = last;
    $('slider').disabled = !last;
    $('play').disabled = !last;
    $('selection').disabled = !players.length;
    $('follow').disabled = !players.length;
    // Reveal equal-stamp writes on the first play of a synthetic example.
    if (data.synthetic || isBlocked) $('pace').value = 'row';
    if (isBlocked) {
      $('pace').disabled = true;
      put('markerKey', '구조만 표시 · 가로축은 행 순서');
    }
    const notices = [];
    if (isBlocked) notices.push('구조만 표시 · ' + s.state_blockers.map(caption).join(' · '));
    if (!s.mapping) notices.push('경기 시각 투영 보류');
    if (s.reversals) notices.push('투영 시각 역행 ' + s.reversals + '곳 · 기록 순서 유지');
    if (s.gaps.length) notices.push('기록 공백 ' + s.gaps.length + '곳');
    if (log?.held) notices.push('타임라인의 ' + log.held + '개 필드는 재생 근거 부족으로 보류');
    message('warning', notices.join(' / '));
    put('scope', s.records + '행 · ' + s.groups + '그룹 · ' + s.sections + '섹션. ' +
      (log ? 'MATCH_TIMELINE v1의 변화 ' + log.changes.length + '건과 RECORD_PLAYBACK v1의 공통 필드 ' +
        log.compared + '개 대조. ' : '타임라인 판정 보류. ') +
      (data.verification ? '인덱스 순차 검산 ' + data.verification.checked + '행.' : '인덱스 순차 검산 미실행.'));

    // No value fallback from a different layer, prior section or later row.
    function cell(state, key, field) {
      const id = key + '.' + field;
      const support = roster.get(key).support[category[field] || 'counters'];
      if (isBlocked || support !== 'supported') {
        return {status:'withheld', reason:caption(s.state_blockers[0] || support)};
      }
      const visible = state.get(id);
      if (visible === undefined) return {status:'unknown'};
      const [source, value, op, relation] = data.rows[visible][id];
      const detail = {source, visible, op, relation, value};
      if (value === null || relation === 'unavailable') {
        return {...detail, status:'withheld', reason:caption(op)};
      }
      return {...detail, status:source === i ? 'fresh' : visible === i ? 'linked' : 'carry'};
    }
    function format(c) {
      if (c.status === 'unknown') return '—';
      if (c.status === 'withheld') return '보류';
      if (!Array.isArray(c.value)) return String(c.value);
      return c.value.map(a => (a.name || '정의 ' + a.definition_id) + ' ×' + a.quantity).join(' · ') || '없음';
    }
    function describe(c) {
      if (c.status === 'unknown') return '미관측';
      if (c.status === 'withheld') return '보류 · ' + c.reason;
      const action = c.status === 'carry' ? '이월' : c.relation === 'unchanged' ? '재관측' :
        c.status === 'linked' ? '연결' : '관측';
      return action + ' · ' + (ops[c.op] || c.op);
    }
    function paint(el, c) {
      el.dataset.status = c.status;
      el.textContent = format(c);
      el.title = describe(c) + (c.source === undefined ? '' : ' · 출처 #' + c.source + ' · 반영 #' + c.visible);
      if (c.status === 'unknown') el.setAttribute('aria-label', '미관측');
      else el.removeAttribute('aria-label');
    }
    function sourceButton(c) {
      const button = node('button', '출처 #' + c.source, 'source');
      button.onclick = () => {before = false; go(c.source);};
      return button;
    }
    function pick(key) {
      stop();
      $('follow').checked = false;
      chosen = key;
      render();
    }
    for (const p of players) {
      const row = node('tr'), head = node('th'), key = p.key;
      row.dataset.player = key;
      head.scope = 'row';
      const button = node('button', undefined, 'player');
      const info = node('span');
      info.append(node('b', p.hero || '영웅 미확인'), node('small', (p.team ? '팀 ' + p.team : '팀 미확인') +
        (alias(key) !== key ? ' · ' + key : '')));
      button.append(node('span', alias(key), 'avatar side' + p.team), info);
      button.onclick = () => pick(key);
      buttons.set(key, button);
      head.append(button);
      row.append(head);
      for (const [name, list] of [['K / D / A', fields.slice(0, 3)], ...fields.slice(3).map(f => [labels[f], [f]])]) {
        const td = node('td');
        td.dataset.label = name;
        for (const f of list) {
          const el = node('span');
          el.dataset.field = f;
          if (td.childNodes.length) td.append(node('span', ' / ', 'slash'));
          cells.set(key + '.' + f, el);
          td.append(el);
        }
        row.append(td);
      }
      $('players').append(row);
      const opt = node('option', alias(key) + ' · ' + (p.hero || '영웅 미확인'));
      opt.value = key;
      $('selection').append(opt);
    }
    $('noPlayers').hidden = !!players.length;

    function detail(left, right) {
      put('evidence', '');
      $('facts').hidden = !chosen;
      if (!chosen) {
        put('changeSummary', '선수별 상태를 표시할 근거가 없습니다.');
        return;
      }
      $('selection').value = chosen;
      for (const field of fields) {
        const a = cell(left, chosen, field), b = cell(right, chosen, field);
        const c = before ? a : b;
        const row = node('tr'), name = node('th', labels[field]);
        row.dataset.field = field;
        name.scope = 'row';
        row.append(name);
        for (const [phase, item] of [['before', a], ['after', b]]) {
          const td = node('td');
          td.dataset.phase = phase;
          paint(td, item);
          row.append(td);
        }
        const origin = node('td');
        origin.append(node('span', describe(c)));
        if (c.source !== undefined) {
          origin.append(sourceButton(c));
          if (c.source !== c.visible) origin.append(node('span', '반영 #' + c.visible));
        }
        row.append(origin);
        $('evidence').append(row);
      }
      const hits = Object.keys(data.rows[i] || {}).filter(k => k.startsWith(chosen + '.')).length;
      put('changeSummary', '#' + i + ' · ' + alias(chosen) + ' · ' +
        (hits ? hits + '개 항목 기록' : '새 관측 없음') + ' · 근거는 행 ' + (before ? '직전' : '직후') + ' 기준');
    }
    function eventText(n) {
      const entry = journal.get(n), writes = Object.entries(data.rows[n] || {});
      const section = data.breaks[n] === 'gap' ? '공백 뒤 · ' : data.breaks[n] === 'section' ? '섹션 시작 · ' : '';
      if (entry?.kind === 'end_request') return section + '종료 요청';
      if (!writes.length) {
        const notes = (data.notes[n] || []).map(v => caption(v[1]));
        return section + (entry ? '변화 판정 보류' : notes.join(' · ') || '상태 관측 없음');
      }
      const [key, field] = writes[0][0].split('.');
      if (writes.some(x => x[1][1] === null)) return section + alias(key) + ' · 일부 항목 보류';
      const relation = writes[0][1][3];
      const what = writes.length === 1 ? labels[field] + (field === 'items' ? '' : ' ' + writes[0][1][1]) :
        (changes[entry?.kind] || writes.length + '개 항목');
      return section + alias(key) + ' · ' + what + (relation === 'unchanged' ? ' · 재관측' : '');
    }
    function neighborhood(p) {
      const start = Math.max(0, Math.min(last - 4, i - 2));
      put('events', '');
      for (let n = start; n <= Math.min(last, start + 4); n++) {
        const row = node('li'), link = node('button'), pos = api.locate(n);
        link.dataset.record = n;
        if (n === i) link.setAttribute('aria-current', 'step');
        if (pos.g === p.g) link.className = 'same';
        link.append(node('b', '#' + n), node('span', clock(pos.r), 'stamp'), node('span', eventText(n)));
        link.onclick = () => go(n);
        row.append(link);
        $('events').append(row);
      }
      put('location', '그룹 ' + p.g + ' · #' + p.first + '–#' + (p.end - 1) +
        ' · 섹션 ' + p.section + ' +' + p.offset + ' B · 0x' + p.form.opcode);
      put('precision', '현재 행의 기록 시각 ' + p.r + '초 · 경기 시각 ' +
        (p.p === null ? '투영 보류' : p.p + '초') + '.');
    }
    // At most one long mark per screen bin. Navigation always uses exact rows.
    const binCount = Math.min(300, s.records);
    const dense = new Set(marks.map(n => Math.round(n / (last || 1) * (binCount - 1))));
    function line(x, top, cls) {
      const el = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      for (const [name, v] of Object.entries({x1:x, x2:x, y1:top, y2:31, class:cls})) el.setAttribute(name, v);
      $('strip').append(el);
      return el;
    }
    for (let n = 0; n < binCount; n++) {
      const high = dense.has(n);
      line(n * 1000 / (binCount - 1 || 1), high ? 9 : 23, high ? 'change' : 'mark');
    }
    const cursor = line(0, 0, 'cursor');
    function render() {
      const current = document.activeElement;
      const eventFocus = current?.dataset?.record;
      const sourceFocus = current?.closest('#evidence tr')?.dataset.field;
      if ($('follow').checked) {
        const updated = Object.keys(data.rows[i] || {})[0]?.split('.')[0];
        if (roster.has(updated)) chosen = updated;
      }
      const p = api.locate(i), left = api.state(i, true), right = api.state(i);
      put('recordClock', clock(p.r));
      put('gameClock', clock(p.p));
      put('section', p.section);
      put('group', p.g);
      put('tie', p.tie + ' · 총 ' + (p.end - p.first) + '행');
      put('record', i + ' / ' + last);
      $('slider').value = i;
      $('slider').setAttribute('aria-valuetext', i + '행 · 기록 시각 ' + clock(p.r));
      for (const attr of ['x1','x2']) cursor.setAttribute(attr, i * 1000 / (last || 1));
      for (const [key, button] of buttons) {
        button.setAttribute('aria-pressed', String(key === chosen));
        for (const field of fields) paint(cells.get(key + '.' + field), cell(before ? left : right, key, field));
      }
      $('before').setAttribute('aria-pressed', String(before));
      $('after').setAttribute('aria-pressed', String(!before));
      for (const [id, args] of Object.entries(moves)) $(id).disabled = api.step(i, ...args) === null;
      $('home').disabled = !i;
      $('end').disabled = i === last;
      $('prevChange').disabled = !api.upper(marks, i - 1);
      $('nextChange').disabled = api.upper(marks, i) === marks.length;
      detail(left, right);
      neighborhood(p);
      if (eventFocus !== undefined) {
        document.querySelector('#events [data-record="' + eventFocus + '"]')?.focus({preventScroll:true});
      } else if (sourceFocus) {
        const source = document.querySelector('#evidence [data-field="' + sourceFocus + '"] button');
        (source || $('selection')).focus({preventScroll:true});
      }
      if (!playing) put('announce', i + '행 ' + (before ? '직전' : '직후') + ' · ' + eventText(i));
    }
    function stop() {
      clearTimeout(timer);
      timer = null;
      playing = false;
      $('play').setAttribute('aria-pressed', 'false');
      $('playShape').setAttribute('d', 'M5 3l12 7-12 7z');
      put('playLabel', '재생');
    }
    function go(n) {
      stop();
      if (n === null || n === undefined) {
        message('feedback', '범위 밖의 주소입니다. 위치를 유지합니다.');
        return;
      }
      elapsed = 0;
      i = n;
      message('feedback', '');
      render();
    }
    function advance() {
      if (!playing) return;
      const now = performance.now(), speed = Number($('speed').value);
      elapsed += (now - previous) * speed;
      previous = now;
      let target = i;
      if (byRow()) {
        if (elapsed >= 500) {
          // One paint per record. Never collapse ties or catch up by skipping rows.
          target++;
          elapsed = Math.min(elapsed - 500, 499);
        }
      } else {
        const start = stamps[groupAt(i)];
        const group = api.upper(stamps, start + elapsed / 1000) - 1;
        target = api.group(group).end - 1;
        const gap = s.gaps[api.upper(s.gaps, i)];
        if (gap !== undefined && target >= gap - 1) {
          if (i === gap - 1 || target >= gap) {
            go(gap);
            message('feedback', '기록 공백을 건너뛰고 다음 관측에서 멈췄습니다.');
            return;
          }
          target = gap - 1;
        }
        elapsed = Math.max(0, elapsed - (stamps[groupAt(target)] - start) * 1000);
      }
      if (target !== i) {
        i = target;
        if (i === last) stop();
        render();
      }
      if (playing) timer = setTimeout(advance, 16);
    }
    function toggle() {
      if (!last) return;
      if (playing) {
        stop();
        put('announce', i + '행 · 일시정지');
        return;
      }
      if (i === last) go(0);
      message('feedback', '');
      playing = true;
      previous = performance.now();
      $('play').setAttribute('aria-pressed', 'true');
      $('playShape').setAttribute('d', 'M5 3h3v14H5zM12 3h3v14h-3z');
      put('playLabel', '일시정지');
      timer = setTimeout(advance, 16);
    }
    function hint() {
      put('modeHint', byRow() ? '1×에서 초당 두 행 · 같은 시각도 한 행씩 재생' :
        '같은 시각은 마지막 행까지 재생 · 개별 확인은 한 행씩');
    }
    $('play').onclick = toggle;
    $('pace').onchange = () => {stop(); elapsed = 0; hint();};
    $('home').onclick = () => go(0);
    $('end').onclick = () => go(last);
    $('prevChange').onclick = () => go(marks[api.upper(marks, i - 1) - 1]);
    $('nextChange').onclick = () => go(marks[api.upper(marks, i)]);
    $('slider').oninput = () => go(Number($('slider').value));
    $('slider').addEventListener('pointerdown', stop);
    $('selection').onchange = () => pick($('selection').value);
    $('follow').onchange = () => {stop(); render();};
    $('before').onclick = () => {stop(); before = true; render();};
    $('after').onclick = () => {stop(); before = false; render();};
    for (const [id, args] of Object.entries(moves)) $(id).onclick = () => go(api.step(i, ...args));
    $('unit').onchange = () => {
      $('address').value = '';
      $('address').placeholder = $('unit').value === 'row' ? '행 번호' : '그룹:순번';
    };
    $('jump').onsubmit = e => {
      e.preventDefault();
      go(api.address($('unit').value, $('address').value.trim()));
    };
    document.addEventListener('visibilitychange', () => {if (document.hidden) stop();});
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {stop(); return;}
      if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName) &&
          !(e.target === $('slider') && e.shiftKey)) return;
      if (e.key === ' ' && !e.target.closest('button,summary')) {
        e.preventDefault();
        if (!e.repeat) toggle();
      } else if (e.key === 'Home' || e.key === 'End') {
        e.preventDefault();
        go(e.key === 'Home' ? 0 : last);
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        go(api.step(i, e.shiftKey ? 'tick' : 'row', e.key === 'ArrowRight' ? 1 : -1));
      }
    });
    hint();
    render();
    $('loading').hidden = true;
    $('app').hidden = false;
  }
  try {
    open(JSON.parse($('data').textContent));
  } catch (error) {
    message('loading', '기록을 열 수 없습니다. 원래의 HTML과 브라우저 지원 여부를 확인하세요.');
  }
})();
