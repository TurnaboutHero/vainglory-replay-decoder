const perPage = 12;
let result = null, focusIndex = 0, cursor = 0, revision = 0;
const count = () => result === null ? total : result.length;
const at = i => result === null ? i : result[i];
const firstOnPage = () => Math.floor(focusIndex / perPage) * perPage;
const note = message => { $('notice').textContent = message; };
function rememberRecord(n) {
  try { history.replaceState(null, '', '#record=' + n); } catch { /* optional file URL bookmark */ }
}
function clearInputs() {
  for (const id of ['group', 'variant', 'ref', 'metric', 'family']) $(id).value = '';
}
function filterMatches(n, group) {
  if (scorePanel.filters.has(group)) return scorePanel.filters.get(group).has(n); // @score-only
  if (eventPanel.filters.has(group)) return eventPanel.filters.get(group).has(n); // @events-only
  if (encounterPanel.filters.has(group)) return encounterPanel.filters.get(group).has(n); // @encounters-only
  if (scalePanel.filters.has(group)) return scalePanel.filters.get(group).has(n); // @scales-only
  if (boundaryPanel.filters.has(group)) return boundaryPanel.filters.get(group).has(n); // @boundary-only
  if (combat && combat.flags.has(group))
    return dir.getUint32(n * stride + 28, true) & combat.flags.get(group);
  if (advancement && profileFilters.has(group))
    return Boolean(advancement.rows.get(n)?.[profileFilters.get(group)[1]]);
  switch (group) {
    case 'drift': return hasDrift(n);
    case 'turret': return actions?.has(n);
    case 'linked': return extended && (dir.getUint32(n * stride + stride - 4, true) & 1);
    case 'opaque': return !variant(n).fields.length;
    case 'typed': return !!variant(n).fields.length;
    case 'residual': return !!variant(n).unparsed.length;
    case 'state': return flags[n] & STATE;
    case 'unchanged': return flags[n] & SAME;
    case 'xp': return flags[n] & MODEL;
    case 'check': return flags[n] & CHECK;
    case 'gap': return gapSet.has(n);
    case 'review': return notes.has(n);
    default: return true;
  }
}
function applyFilters(keep = false) {
  const group = $('group').value, variantId = $('variant').value;
  if (scorePanel.filters.has(group)) tab = 'scores'; // @score-only
  if (eventPanel.filters.has(group)) tab = 'events'; // @events-only
  if (encounterPanel.filters.has(group)) tab = 'encounters'; // @encounters-only
  if (scalePanel.filters.has(group)) tab = 'scales'; // @scales-only
  if (boundaryPanel.filters.has(group)) tab = 'boundaries'; // @boundary-only
  if (advancement && profileFilters.has(group)) tab = 'advancement';
  if (combat && combat.flags.has(group)) tab = 'combat';
  if (meta.status_evidence && Object.hasOwn(statusNames, group)) tab = 'status'; // @status-only
  const family = $('family').value, key = $('metric').value;
  const metric = key ? bitFor(key) : 0;
  const query = $('ref').value.trim().toUpperCase();
  const refId = query ? refs.findIndex(k => k.toUpperCase() === query) : 0;
  result = null;
  let index = 0;
  if (group || query || variantId || family || metric) {
    const selected = new Uint32Array(total);
    let found = 0;
    if (refId >= 0) for (let n = 0; n < total; n++) {
      if (variantId && codeAt(n) !== Number(variantId)) continue;
      if (family && variant(n).reference_family !== family) continue;
      if (metric && group === 'review') {
        if (!notes.get(n)?.some(([f]) => f === key)) continue;
      } else if (metric && !((group === 'unchanged' ? same[n] : touched[n]) & metric)) continue;
      if (refId && refAt(n) !== refId && refAt(n, 1) !== refId && (!extended || refAt(n, 2) !== refId)
          && (!combat || (refAt(n, 3) !== refId && refAt(n, 4) !== refId))) continue;
      if (filterMatches(n, group)) {
        if (keep && n === cursor) index = found;
        selected[found++] = n;
      }
    }
    result = selected.subarray(0, found);
  } else if (keep) index = cursor;
  for (const b of $('legend').children) b.setAttribute('aria-pressed', b.dataset.group === group);
  show(index);
}
function exact(n) {
  if (!Number.isInteger(n) || n < 0 || n >= total) return note('기록 번호가 범위를 벗어났습니다.');
  clearInputs();
  cursor = n;
  applyFilters(true);
}
function drawList() {
  const list = $('list');
  list.replaceChildren();
  const size = count(), start = firstOnPage();
  $('matches').textContent = number(size) + '건';
  $('page').textContent = size ? number(1 + Math.floor(start / perPage)) + ' / ' + number(Math.ceil(size / perPage)) : '0 / 0';
  $('back').disabled = start === 0;
  $('forward').disabled = start + perPage >= size;
  $('prev').disabled = $('first').disabled = !focusIndex;
  $('next').disabled = $('lastBtn').disabled = focusIndex + 1 >= size;
  for (const id of ['exportPage', 'tickFirst', 'tickLast', 'save']) $(id).disabled = !size;
  if (!size) {
    text(list, '조건에 맞는 기록이 없습니다. 코드·길이 또는 참조 별칭을 확인하세요.', 'note');
    return;
  }
  for (let i = start; i < Math.min(size, start + perPage); i++) {
    const n = at(i), v = variant(n);
    const b = button('', () => {
      show(i);
      if (matchMedia('(max-width: 820px)').matches) $('detail').focus();
      else list.querySelector('[aria-current="true"]')?.focus({preventScroll: true});
    }, 'entry');
    b.dataset.row = n;
    b.setAttribute('aria-current', i === focusIndex);
    const label = el('span', null, 'op');
    const marker = flags[n] & MODEL ? 'xp' : flags[n] & STATE ? 'state' : v.kind ? 'typed' : 'unknown';
    label.append(el('i', hex(v.opcode).slice(2), marker), el('span', titleOf(v)));
    b.append(el('span', n), el('span', fixed(timeAt(n))), label, el('span', refs[refAt(n)] || '–'));
    list.append(b);
  }
}
function fail(error) {
  note('기록을 읽을 수 없습니다. 파일 무결성과 브라우저 지원을 확인하세요.');
  $('detail').hidden = true;
  $('save').disabled = true;
}
function show(i) {
  const ticket = ++revision;
  focusIndex = Math.max(0, Math.min(count() - 1, i));
  note('');
  drawList();
  $('detail').hidden = !count();
  if (!count()) {
    $('cursor').textContent = '필터 결과 없음';
    return;
  }
  const n = cursor = at(focusIndex);
  $('cursor').textContent = '#' + n + '  ·  틱 ' + tickOf[n] + '  ·  ' + times(timeAt(n));
  $('scrub').value = n;
  $('scrub').setAttribute('aria-valuetext', $('cursor').textContent);
  $('save').disabled = true;
  $('detail').setAttribute('aria-busy', 'true');
  $('detail').removeAttribute('data-record');
  record(n).then(row => {
    if (ticket !== revision) return;
    drawDetail(row);
    $('save').disabled = false;
    $('detail').removeAttribute('aria-busy');
    rememberRecord(n);
  }).catch(fail);
}
function jump(e) {
  e.preventDefault();
  const q = $('where').value.trim(), axis = $('axis').value;
  try {
    let n;
    if (axis === 'physical' && meta.packed) {
      if (!/^\d+$/.test(q) || !Number.isSafeInteger(Number(q))) throw Error('바이트 번호를 입력하세요.');
      const offset = Number(q);
      let low = 0, high = total;
      while (low < high) {
        const mid = Math.floor((low + high) / 2);
        if (physicalAt(mid) < offset) low = mid + 1;
        else high = mid;
      }
      if (low === total || physicalAt(low) !== offset) throw Error('파일 내 기록 시작 위치가 아닙니다.');
      n = low;
    } else if (axis === 'offset') {
      const match = /^(\d+)\s*[/,:]\s*(\d+)$/.exec(q);
      if (!match) throw Error('조각 번호와 오프셋을 0/120 형식으로 입력하세요.');
      const s = sections.find(p => p.number === match[1]);
      const offset = Number(match[2]);
      if (!s) throw Error('조각이 없습니다.');
      let low = s.start, high = s.stop;
      while (low < high) {
        const mid = Math.floor((low + high) / 2);
        if (offsets[mid] < offset) low = mid + 1;
        else high = mid;
      }
      if (low === s.stop || offsets[low] !== offset) throw Error('기록 시작 오프셋이 아닙니다.');
      n = low;
    } else if (axis === 'time' || axis === 'game') {
      if (!/^\d+(\.\d+)?$/.test(q) || !Number.isFinite(Number(q))) throw Error('유효한 초 단위 값을 입력하세요.');
      n = timeSeek(Number(q), axis === 'game');
    } else {
      if (!/^\d+$/.test(q)) throw Error('0 이상의 번호를 입력하세요.');
      n = axis === 'tick' ? ticks[Number(q)] : Number(q);
      if (n === undefined) throw Error('틱 번호가 범위를 벗어났습니다.');
    }
    exact(n);
    if (axis === 'time' || axis === 'game')
      note('요청 ' + q + '초 · 적용 ' + (axis === 'time' ? timeAt(n) : projected(n)) + '초 · 기록 #' + n);
  } catch (error) {
    note(error.message);
  }
}
function density() {
  const svg = $('density'), chunks = 160, width = Math.ceil(total / chunks);
  const colors = ['#bac7d5', '#5d85d8', '#138474', '#b8771b'];
  for (let i = 0; i < chunks; i++) {
    const start = i * width, end = Math.min(start + width, total);
    if (start === end || start >= total) break;
    const bins = [0, 0, 0, 0];
    for (let n = start; n < end; n++) bins[flags[n] & MODEL ? 3 : flags[n] & STATE ? 2 : variant(n).kind ? 1 : 0]++;
    let top = 46;
    bins.forEach((value, k) => {
      if (!value) return;
      const h = value * 46 / (end - start);
      const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
      top -= h;
      for (const [attr, v] of Object.entries({x: 1000 * start / total, y: top,
        width: Math.max(.2, 1000 * (end - start) / total - 1), height: h, fill: colors[k]})) rect.setAttribute(attr, v);
      svg.append(rect);
    });
  }
  svg.setAttribute('aria-label', '전체 기록의 순서별 구성');
}
function help(audit) {
  const p = $('help');
  p.replaceChildren();
  $('help-title').textContent = audit ? '바이트 검산' : '판독 기준';
  if (extended) {
    text(p, '수치 후보 포함 · 한 필드만 읽어도 한 건으로 셉니다. 게임 사건의 해석률이나 정확도를 뜻하지 않습니다.', 'note');
    text(p, 'T는 짧은 태그, B는 상태 키, E는 투사체 키 후보입니다. 같은 별칭이 다시 나와도 연결 근거는 각 기록에서 별도로 확인하세요.');
    text(p, '포탑 숫자는 상대 구조물의 사망 동작을 센 후보입니다. 벡터는 같은 조각에서 읽은 값이며 실제 이동 경로는 미확인입니다.');
    if (audit) {
      const usage = table(p, ['근거', '관측 수']);
      usage('후보 포함 기록 / 전체', number(cover.typed_records) + ' / ' + number(total));
      usage('경험치 구간 대조', number(meta.interval_checks.comparisons_per_field));
      usage('영웅 벡터', number(meta.hero_vectors.checks.observed || 0));
      for (const [key, value] of Object.entries(meta.wire_checks?.counts || {}))
        usage(linkLabels[key] || key, number(value));
    }
  }
  if (audit) {
    const add = table(p, ['범위', '바이트']);
    for (const [k, v] of [['전체 입력', cover.bytes], ['헤더와 코드', cover.header_and_opcode_bytes],
                         ['형식이 있는 필드', cover.typed_payload_bytes], ['남은 페이로드', cover.unparsed_payload_bytes],
                         ['경계를 읽지 못한 부분', cover.unframed]]) add(k, number(v));
    text(p, '상태 근거를 갱신하지 않은 연산 ' + number(cover.state_fields.nonrefreshing_operation || 0) + '건');
    text(p, '시계 판정 ' + clock.status + ' · ' + clock.detail);
    text(p, '시간 공백 ' + gapSet.size + '개 · 추정 시각 역행 ' + (mapped ? clock.reversals + '회' : '미확인'));
    for (const n of gapSet) p.append(button('공백 뒤 #' + n, () => { $('info').close(); exact(n); }));
    for (const pair of meta.missing_sections) text(p, '누락 조각 ' + pair.join('–'), 'warning');
    for (const issue of meta.framing_issues) {
      text(p, '조각 ' + issue.section + ' · 오프셋 ' + issue.offset + ' · ' + issue.reason + ' · ' + issue.length + ' B', 'warning');
      if (Object.hasOwn(data.tails, issue.section)) {
        p.append(button('비공개 잔여 바이트 저장', async () => {
          const value = await unpack(data.tails[issue.section]);
          saveFile('tail-' + issue.section + '.hex', value);
        }));
      }
    }
  } else {
    text(p, '기록 번호와 틱 번호는 0부터 시작합니다. 방향키로 현재 필터의 이전·다음 기록을 선택하세요.');
    text(p, '막대는 전체 기록 순서에 따른 구성입니다. 한 기록이 겹치면 XP, 상태, 필드, 미판독 순서로 색을 정합니다. 필터 건수는 중복될 수 있습니다.');
    text(p, '틱은 같은 조각 안에서 기록 시각이 같은 묶음입니다. 초 단위 이동은 요청 시각까지 읽은 마지막 기록을 선택합니다. 공백과 모호한 경계는 보류합니다.');
    text(p, '동일값 재관측은 직접 대입 또는 전체 항목 대조가 근거입니다. 값이 그대로인 상대 연산과 표시 보유 목록에 변화가 없는 연산은 이전 근거를 유지합니다.');
    text(p, 'P는 확인된 선수 연결, A는 기록 내부 주체 참조, I는 아이템, K는 조회 키입니다. 다른 녹화본의 같은 별칭은 같은 사람을 뜻하지 않습니다.');
    text(p, '기록 시각은 파일에 저장된 값입니다. 추정 경기 시각은 조각 기준점에 경과 기록 시간을 더한 값입니다. 승패·킬 대상·정확한 종료·버전은 자동 판정하지 않습니다.');
    text(p, '미판독 범위는 이 도구가 값을 붙이지 않은 페이로드입니다. 참고 클래스와 형식 판독만으로 실행 결과를 알 수 없습니다.');
    text(p, 'JSON에는 현재 표시 중인 자료가 포함됩니다. 개인 보관용입니다.', 'note');
  }
  $('info').showModal();
}
async function init() {
  await makeIndex();
  $('total').textContent = number(total);
  $('scope').textContent = number(cover.sections) + '조각  /  ' + number(cover.ticks) + '틱  /  ' +
    cover.opcodes + '코드  /  ' + cover.variants + '형식';
  $('clock').textContent = mapped ? '시각 투영 가능' : clock.status === 'record_order_only' ? '기록 순서만' : '시계 보류';
  $('clock').className = mapped ? 'good' : 'caution';
  const issues = [];
  if (meta.packed) {
    $('axis').add(new Option('파일 오프셋', 'physical'));
    issues.push('한 파일의 논리 조각 · 종료 요청 ' + meta.packed.end_requests + '건 · 경기 완결 미확인');
  }
  if (extended) {
    $('group').add(new Option('포탑 후보 동작', 'turret'));
    $('group').add(new Option('경험치 · 기준값 불일치', 'drift'));
    $('group').add(new Option('선행 근거 연결', 'linked'));
    $('ref').placeholder = 'P1, T1, B1';
    for (const item of document.querySelectorAll('[data-research]')) item.hidden = false;
  }
  if (meta.private_bytes) issues.push('비공개 원본 바이트 포함 · 공유 금지');
  if (meta.framing_issues.length || meta.missing_sections.length) issues.push('조각 누락 또는 손상 · 바이트 검산을 확인하세요.');
  if (!['accepted', 'record_order_only'].includes(clock.status)) issues.push('시계 근거 부족 · 선수 상태와 경기 시각 보류');
  if (gapSet.size) issues.push('기록 공백 ' + gapSet.size + '개');
  if (issues.length) {
    $('warning').textContent = issues.join('   /   ');
    $('warning').hidden = false;
  }
  $('about').onclick = () => help(false);
  $('audit').onclick = () => help(true);
  $('close').onclick = () => $('info').close();
  $('app').hidden = false;
  $('loading').hidden = true;
  if (!total) {
    $('panels').hidden = true;
    $('empty').hidden = false;
    for (const n of document.querySelectorAll('.toolbar, .track, .scale')) n.hidden = true;
    return;
  }
  for (const [name, group, n] of [[extended ? '필드 · 후보 포함' : '필드 판독', 'typed', cover.typed_records], ['필드 미판독', 'opaque', cover.opaque_records],
                                 ['선수 상태', 'state', cover.state_records], ['레벨 · XP', 'xp', model.size]]) {
    const b = button(name + '  ' + number(n), () => {
      const reset = $('group').value === group;
      clearInputs();
      $('group').value = reset ? '' : group;
      applyFilters();
    }, 'legend-btn');
    b.dataset.group = group;
    $('legend').append(b);
  }
  if (extended) setupEvidence();
  $('last').textContent = '#' + (total - 1) + ' 끝';
  $('scrub').max = total - 1;
  $('scrub').oninput = e => exact(Number(e.target.value));
  $('axis').onchange = () => { $('where').placeholder = $('axis').value === 'offset' ? '예: 0/120' : '예: 1200'; };
  for (const [v, i] of variants.map((v, i) => [v, i]).sort(([a], [b]) => a.opcode - b.opcode || a.payload_length - b.payload_length))
    $('variant').add(new Option(hex(v.opcode) + ' · ' + v.payload_length + 'B · ' +
      (v.kind ? titleOf(v) : v.reference_name || '미판독') + ' (' + number(v.count) + ')', String(i)));
  const families = new Set(variants.map(v => v.reference_family).filter(Boolean));
  for (const family of [...families].sort()) $('family').add(new Option(family, family));
  for (const [k, text] of Object.entries(stateLabels)) $('metric').add(new Option(text, k));
  for (const p of meta.players) $('players').append(new Option(p.hero || p.key, p.key));
  for (const id of ['group', 'variant', 'ref', 'metric', 'family']) $(id).oninput = () => applyFilters();
  $('clear').onclick = () => exact(cursor);
  $('jump').onsubmit = jump;
  $('first').onclick = () => show(0);
  $('lastBtn').onclick = () => show(count() - 1);
  $('prev').onclick = () => show(focusIndex - 1);
  $('next').onclick = () => show(focusIndex + 1);
  $('tickFirst').onclick = () => exact(ticks[tickOf[cursor]]);
  $('tickLast').onclick = () => exact(endOfTick(tickOf[cursor]));
  $('back').onclick = () => show(firstOnPage() - perPage);
  $('forward').onclick = () => show(firstOnPage() + perPage);
  $('save').onclick = () => saveFile('record-' + cursor + '.json', recordJSON(selectedRow, true));
  $('exportPage').onclick = async () => {
    const start = firstOnPage();
    const jobs = [];
    for (let i = start; i < Math.min(count(), start + perPage); i++) jobs.push(record(at(i)));
    const rows = await Promise.all(jobs);
    saveFile('records-' + rows[0].seq + '.jsonl', rows.map(r => recordJSON(r)).join('\n') + '\n');
  };
  for (const t of document.querySelectorAll('[data-tab]')) {
    if (t.dataset.tab === 'raw') t.hidden = !meta.private_bytes;
    t.onclick = () => { tab = t.dataset.tab; if (selectedRow?.seq === cursor) drawDetail(selectedRow); };
  }
  document.addEventListener('keydown', e => {
    if (e.altKey || e.metaKey || e.ctrlKey || $('info').open || !count() ||
        ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      show(focusIndex + (e.key === 'ArrowLeft' ? -1 : 1));
    }
  });
  density();
  const bookmark = /^#record=(\d+)$/;
  const fromUrl = bookmark.exec(location.hash);
  // Opening a second bookmark of this file need not reload the document.
  // replaceState in show() does not itself dispatch a hashchange.
  window.addEventListener('hashchange', event => {
    const hash = new URL(event.newURL).hash;
    if (!hash.startsWith('#record=')) return;
    const request = bookmark.exec(hash);
    const n = request ? Number(request[1]) : NaN;
    if (!Number.isSafeInteger(n) || n >= total) {
      rememberRecord(cursor);
      note('기록 번호가 범위를 벗어났습니다.');
      return;
    }
    exact(n);
  });
  if (advancement) tab = 'advancement';
  if (combat) tab = 'combat';
  if (meta.status_evidence) tab = 'status'; // @status-only
  if (meta.score_evidence) tab = 'scores'; // @score-only
  if (meta.event_evidence) tab = 'events'; // @events-only
  if (meta.encounter_evidence) tab = 'encounters'; // @encounters-only
  if (meta.scale_evidence) tab = 'scales'; // @scales-only
  if (meta.boundary_evidence) tab = 'boundaries'; // @boundary-only
  const opening = combat?.first ?? (advancement ? firstGrant : undefined);
  const initial = fromUrl ? Number(fromUrl[1]) : opening ?? flags.findIndex(f => f & STATE);
  exact(initial >= 0 && initial < total ? initial : 0);
}
init().catch(() => {
  $('loading').hidden = false;
  $('loading').textContent = '색인을 열 수 없습니다. 파일 무결성과 브라우저의 gzip 지원을 확인하세요.';
});
