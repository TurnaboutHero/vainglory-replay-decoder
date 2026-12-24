  // Show the current observed inventory independently of retrospective
  // filtering. A held state never supplies a value back to an earlier tick.
  function growthJournal() {
    const mode = $('g-filter'), who = $('g-person'), search = $('g-search');
    const list = $('g-list'), prev = $('g-prev'), next = $('g-next');
    let pair, entries, start;
    const badge = i => node('b', i ? 'B' : 'A', 'g-pill ' + (i ? 'gb' : 'ga'));
    const kind = s => ({
      change: lang('빌드 변화', 'Build difference'),
      baseline: lang('첫 기준', 'Baseline'),
      resumed: lang('관측 재개', 'Fresh baseline'),
      return: lang('직전 구성으로 복귀', 'Returned to prior state'),
      brief: lang('짧은 관측', 'Brief observation'),
      edge: lang('추가 기록 부족', 'Insufficient follow-up')
    })[s.kind];
    const slots = n => lang(n + '칸', n + (n === 1 ? ' slot' : ' slots'));
    const amounts = qs => slots(qs.length) + (qs.every(q => q === 1) ? '' :
      lang(' · 수량 ', ' · qty ') + qs.join('/'));
    const itemText = it => it.name + (it.quantities.length === 1 && it.quantities[0] === 1 ?
      '' : ' (' + amounts(it.quantities) + ')');
    const diffText = d => d.name + ' ' + amounts(d.before) + ' → ' + amounts(d.after);
    const reason = s => kind(s) + (s.held_by ?
      lang(' · 유지 확인 ', ' · Held by ') + time(s.held_by.record_time) : '');

    function holdings() {
      $('g-build-time').textContent = lang('기록 ', 'Record ') + time(record(cursor));
      $('g-holdings').replaceChildren(...pair.map((p, i) => {
        const card = node('div', null, 'g-holding');
        const head = node('div', null, 'g-hold-head');
        const states = p.builds.states;
        const s = states[through(states, cursor, row => row.start.tick)];
        const current = s && s.through.tick >= cursor && cursor === atRecord(record(cursor));
        const items = current ? s.items : null;
        const n = items?.reduce((total, it) => total + it.quantities.length, 0);
        head.append(node('b', (i ? 'B' : 'A') + ' · ' + label(p), i ? 'gb' : 'ga'),
          node('span', items ? slots(n) : '—'));
        const chips = node('div', null, 'g-chips');
        if (n) chips.append(...items.map(it => node('span', itemText(it))));
        else chips.textContent = items ? lang('빈 상태 관측', 'Observed empty') :
          lang('현재 비교 가능한 관측 없음', 'No comparable observation here');
        card.append(head, chips);
        if (current) card.append(node('small', time(s.start.record_time) + ' · ' + reason(s)));
        return card;
      }));
    }

    function rebuild() {
      entries = [];
      const filter = mode.value;
      const build = filter === 'build' || filter === 'items';
      search.disabled = !build;
      const query = search.value.trim().toLowerCase();
      for (const [i, p] of pair.entries()) {
        if (who.value !== '' && Number(who.value) !== i) continue;
        if (build) {
          for (const s of p.builds.states) {
            const onlyChanges = filter === 'build';
            if (onlyChanges && s.kind !== 'change') continue;
            const items = onlyChanges ? s.difference : s.items;
            if (query && !items.some(it => it.name.toLowerCase().includes(query))) continue;
            const text = items.map(onlyChanges ? diffText : itemText).join(' · ');
            entries.push({i, tick: s.start.tick, text: text || lang('빈 상태', 'Empty'), note: reason(s)});
          }
        } else {
          const fields = filter === 'combat' ? ['kills', 'deaths', 'assists'] : [filter];
          for (const key of fields) {
            for (const {points} of p.series[key].spans) {
              // The first point of a new span is never an increase.
              for (let k = 1; k < points.length; k++) {
                const [tick, , , value] = points[k];
                entries.push({i, tick, key, value, old: points[k - 1][3]});
              }
            }
          }
        }
      }
      entries.sort((a, b) => a.tick - b.tick || a.i - b.i);
      $('g-empty').textContent = entries.length ? '' : lang('이 조건의 변화가 없습니다.', 'No matching changes.');
      start = null;
      show();
    }

    function row(e, position) {
      const li = node('li');
      const jump = button('', () => seek(e.tick));
      jump.dataset.tick = e.tick;
      jump.dataset.position = position;
      const text = e.key ? names()[e.key] + ' ' + fmt(e.old) + ' → ' + fmt(e.value) +
        ' (' + signed(e.value - e.old) + ')' : e.text;
      const desc = node('span', text);
      desc.append(node('small', pair[e.i].key + (e.note ? ' · ' + e.note : '')));
      jump.append(node('time', time(record(e.tick))), badge(e.i), desc);
      li.append(jump);
      return li;
    }
    function show() {
      const index = through(entries, cursor);
      let before = index;
      while (before >= 0 && entries[before].tick === cursor) before--;
      prev.disabled = before < 0;
      next.disabled = index + 1 >= entries.length;
      prev.onclick = () => seek(entries[before].tick);
      next.onclick = () => seek(entries[index + 1].tick);
      const size = 7;
      const from = Math.max(0, Math.min(before + 1, index - 3, entries.length - size));
      if (start !== from) {
        const focus = list.contains(document.activeElement) ? document.activeElement.dataset.position : null;
        start = from;
        const page = entries.slice(start, start + size);
        list.replaceChildren(...page.map((e, i) => row(e, start + i)));
        if (focus != null) list.querySelector('[data-position="' + focus + '"]')?.focus({preventScroll: true});
        $('g-count').textContent = (page.length ? (start + 1) + '–' + (start + page.length) + ' / ' : '') +
          fmt(entries.length);
      }
      for (const b of list.querySelectorAll('button')) {
        if (Number(b.dataset.tick) === cursor) b.setAttribute('aria-current', 'time');
        else b.removeAttribute('aria-current');
      }
    }
    mode.onchange = who.onchange = search.oninput = rebuild;
    return (selection, reset) => {
      pair = selection;
      if (reset) {
        const value = who.value;
        who.replaceChildren(new Option(lang('두 선수', 'Both'), ''),
          ...pair.map((p, i) => new Option((i ? 'B' : 'A') + ' · ' + p.key, String(i))));
        who.value = value;
        search.placeholder = lang('아이템 이름 검색', 'Find an item');
        rebuild();
      } else show();
      holdings();
    };
  }
