// The search directory is fixed width. Only two wire-value pages are retained.
const $ = id => document.getElementById(id);
const data = JSON.parse($('dataset').textContent);
$('dataset').remove();
const {meta, refs, page_size: pageSize} = data;
const {coverage: cover, variants, sections, clock} = meta;
const total = cover.records;
const extended = Boolean(data.research);
const stride = data.combat ? 32 : extended ? 24 : 16;
let combat;
let research, actions, advancement;
const physicalAt = n => meta.packed.section_offsets[part[n]] + offsets[n];
const gapSet = new Set(clock.gaps_before);
const mapped = clock.projected;
const number = n => n.toLocaleString('ko-KR');
const hex = n => '0x' + n.toString(16).toUpperCase().padStart(4, '0');
const fixed = t => t == null ? '미확인' : t.toFixed(3);
const el = (tag, label, css) => {
  const node = document.createElement(tag);
  if (label != null) node.textContent = String(label);
  if (css) node.className = css;
  return node;
};
const button = (label, run, css = 'link') => {
  const b = el('button', label, css);
  b.type = 'button';
  b.addEventListener('click', run);
  return b;
};
const titles = {
  paired_word: '투사체 키 후보', roster: '선수 연결', spawn: '생성 기록', hero_snapshot: '영웅 상태',
  buff_reference_words: '버프 참조값', clock_anchor: '시계 기준점', resource_operand: '자원 연산', attribute_operand: '능력치 연산',
  death_action: '사망 동작', impact_operand: '충격 연산값', conditional_state_request: '상태 요청',
  destroy_request: '제거 요청', grant_operand: '지급 연산', consume_operand: '차감 연산',
  stack_operand: '수량 연산', state_bits: '상태 비트', end_request: '종료 요청',
  activation_message: '활성화 메시지', activation_request: '활성화 요청', sell_request: '판매 요청',
  level_request: '레벨 증가 요청', cooldown_operand: '재사용 연산', charge_operand: '충전 연산',
  cooldown_sync_operand: '재사용 동기화',
  motion_pair: '태그 · 두 성분', motion_triple: '태그 · 세 성분', reference_triple: '참조 · 세 성분',
  stop_triple: '참조 · 세 성분 대조', ability_words: '능력 참조값', reference_word: '참조값 후보',
  status_words: '상태 참조 후보', status_update_words: '상태 키 대조'
};
const titleOf = v => titles[v.kind] || '필드 미판독';
const stateLabels = {kills: '킬', deaths: '데스', assists: '어시스트', minion_kills: 'CS',
                     gold_balance: '잔여 골드', net_worth: '누적 골드', items: '관측 보유'};
const names = {...stateLabels, component_1: '성분 1', component_2: '성분 2', component_3: '성분 3',
  snapshot_operand: '상태값', snapshot_flag: '상태 플래그', side_byte: '진영 바이트',
  status_key: '상태 키', motion_key: '짧은 태그', actor: '주체 참조', victim_ref: '사망 주체', source_ref: '출처 참조',
  first_ref: '첫 참조값', second_ref: '둘째 참조값', requested_delta: '요청 증가량', xp_progress: '레벨 내 XP', base_level: '기본 레벨',
  base_required: '기본 필요 XP', definition: '정의 번호', game_clock: '게임 시계',
  item_count: '아이템 수', index: '종류 번호', mode: '연산 모드', operand: '연산값',
  pair_key: '반복 키', layer: '층', gate: '복원 조건값', loop: '반복 경계', instance: '인스턴스', team_byte: '팀 바이트',
  requested_team: '요청 팀 값', reason: '사유 코드', slot: '슬롯', lookup: '조회 키'};
const attrNames = {39: '필요 XP', 40: '레벨', 41: '킬', 42: '데스'};
const resourceNames = {6: '잔여 골드', 7: '누적 골드', 8: '레벨 내 XP', 11: '어시스트', 14: 'CS'};
const binary = async payload => {
  const bytes = Uint8Array.from(atob(payload), c => c.charCodeAt(0));
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).arrayBuffer();
};
const unpack = async payload => JSON.parse(new TextDecoder().decode(await binary(payload)));
const cache = new Map();
function loadPage(id) {
  if (!cache.has(id)) {
    if (cache.size >= 2) cache.delete(cache.keys().next().value);
    cache.set(id, unpack(data.pages[id]));
  }
  return cache.get(id);
}
let dir, columns, model, xpRows, spawns, notes;
const ticks = [], part = new Uint32Array(total), offsets = new Float64Array(total);
const tickOf = new Uint32Array(total), flags = new Uint8Array(total);
const STATE = 1, SAME = 2, MODEL = 4, CHECK = 8;
const touched = new Uint8Array(total), same = new Uint8Array(total);
const bitFor = key => 1 << Object.keys(stateLabels).indexOf(key);
const codeAt = n => dir.getUint32(n * stride, true);
const timeAt = n => dir.getFloat32(n * stride + 4, true);
const refAt = (n, slot = 0) => dir.getUint32(n * stride + 8 + slot * 4, true);
const variant = n => variants[codeAt(n)];
const segment = n => sections[part[n]];
const endOfTick = tick => (ticks[tick + 1] ?? total) - 1;
function projected(n) {
  const anchor = segment(n).anchor;
  return anchor ? anchor[1] + timeAt(n) - anchor[0] : null;
}
function latest(rows, n) {
  let a = 0, b = rows.length;
  while (a < b) {
    const i = (a + b) >>> 1;
    if (rows[i][0] <= n) a = i + 1;
    else b = i;
  }
  return a - 1;
}
async function makeIndex() {
  dir = new DataView(await binary(data.directory));
  if (dir.byteLength !== total * stride) throw Error('index');
  if (extended) {
    research = await unpack(data.research);
    actions = new Map(research.actions);
    research.intervals = new Map(research.intervals);
    delete data.research;
    if (data.advancement) await loadAdvancement();
    if (data.combat) await loadCombat();
    if (data.status) await loadStatus(); // @status-only
    if (data.scores) await loadScores(); // @score-only
    if (data.events) await loadEvents(); // @events-only
    if (data.encounters) await loadEncounters(); // @encounters-only
    if (data.scales) await loadScales(); // @scales-only
    if (data.boundaries) await loadBoundaries(); // @boundary-only
  }
  for (const [i, s] of sections.entries()) {
    let offset = 0;
    for (let n = s.start; n < s.stop; n++) {
      if (n === s.start || timeAt(n) !== timeAt(n - 1)) ticks.push(n);
      tickOf[n] = ticks.length - 1;
      part[n] = i;
      offsets[n] = offset;
      offset += 10 + variant(n).payload_length;
    }
    if (offset !== s.framed) throw Error('offset');
  }
  if (ticks.length !== cover.ticks) throw Error('ticks');
  notes = new Map(await unpack(data.notes));
  delete data.notes;
  spawns = await unpack(data.spawns);
  delete data.spawns;
  columns = await unpack(data.columns);
  for (const fields of Object.values(columns)) for (const [key, column] of Object.entries(fields)) {
    const bit = bitFor(key);
    for (const r of column) {
      flags[r[0]] |= STATE | (r[4] === 'unchanged' ? SAME : 0);
      touched[r[0]] |= bit;
      if (r[4] === 'unchanged') same[r[0]] |= bit;
    }
  }
  model = new Map(await unpack(data.xp));
  xpRows = new Map();
  for (const [n, events] of model) for (const [id, op, row, extra] of events) {
    flags[n] |= MODEL | (op === 'check' ? CHECK : 0);
    if (!xpRows.has(id)) xpRows.set(id, []);
    xpRows.get(id).push([n, op, row, extra]);
  }
  delete data.xp;
  delete data.columns;
  delete data.directory;
}
function stateAt(n, before = false) {
  const out = {};
  let floor = 0;
  for (const gap of clock.gaps_before) {
    if (gap > n) break;
    floor = gap;
  }
  for (const [id, fields] of Object.entries(columns)) {
    for (const [key, col] of Object.entries(fields)) {
      const index = latest(col, n - Number(before));
      if (index < 0) continue;
      const [visible, source, value, operation, relation] = col[index];
      if (source < floor) continue;
      (out[id] ??= {})[key] = {visible, source, value, operation, relation, fresh: source === n};
    }
  }
  return out;
}
async function record(n) {
  const s = segment(n), v = variant(n), tick = tickOf[n];
  const item = (await loadPage(Math.floor(n / pageSize)))[n % pageSize];
  const packed = extended ? item[0] : item;
  const values = meta.private_bytes ? packed[0] : packed;
  const fields = v.fields.map((f, i) => ({...f, value: values[i]}));
  for (const f of fields) {
    if (f.encoding === 'actor' && Object.hasOwn(spawns, f.value) && spawns[f.value] < n)
      f.prior_spawn = spawns[f.value];
  }
  const after = stateAt(n), writes = [];
  for (const [id, items] of Object.entries(after)) for (const [key, r] of Object.entries(items)) {
    if (r.visible === n) writes.push([id, key, r.source, r.value, r.operation, r.relation]);
  }
  const result = {type: 'record', recording: meta.recording, seq: n, section: s.number,
    index: n - s.start, offset: offsets[n], length: v.payload_length + 10,
    opcode: v.opcode, payload_length: v.payload_length, timestamp_bits: dir.getUint32(n * stride + 4, true),
    record_time: timeAt(n), tick, tie: n - ticks[tick], projected_time: projected(n),
    variant: codeAt(n), kind: v.kind, fields, unparsed: v.unparsed, writes,
    notes: notes.get(n) || [], progression: model.get(n) || [], before: stateAt(n, true), after};
  if (meta.packed) result.file_offset = physicalAt(n);
  if (extended) addEvidence(result, item[1]);
  if (advancement) addAdvancement(result);
  if (combat) addCombat(result, item);
  if (meta.status_evidence) addStatus(result, item); // @status-only
  if (scorePanel.rows.has(n)) result.score_evidence = scorePanel.rows.get(n); // @score-only
  if (eventPanel.rows.has(n)) result.event_evidence = eventPanel.rows.get(n); // @events-only
  if (encounterPanel.rows.has(n)) result.encounter_evidence = encounterPanel.rows.get(n); // @encounters-only
  if (scalePanel.rows.has(n)) result.scale_evidence = scalePanel.rows.get(n); // @scales-only
  if (boundaryPanel.rows.has(n)) result.boundary_evidence = boundaryPanel.rows.get(n); // @boundary-only
  if (meta.private_bytes) result.wire_hex = packed[1];
  return result;
}
function timeSeek(target, game) {
  if (!['accepted', 'record_order_only'].includes(clock.status) || (game && !mapped))
    throw Error('이 시계는 사용할 수 없습니다.');
  const clockAt = game ? projected : timeAt;
  if (target < clockAt(0) || target > clockAt(total - 1)) throw Error('관측 범위를 벗어났습니다.');
  let last = -1, outside = false;
  for (const n of ticks) {
    const value = clockAt(n);
    if (value < 0) throw Error('시계의 유효 범위를 확인할 수 없습니다.');
    if (value > target) outside = true;
    else if (outside) throw Error('시계가 되돌아가 한 위치를 정할 수 없습니다.');
    else last = n;
  }
  if (last < 0) throw Error('해당 시각의 기록이 없습니다.');
  const end = endOfTick(tickOf[last]);
  if (end + 1 < total) {
    if (timeAt(end + 1) <= timeAt(end)) throw Error('같은 기록 시각의 경계를 정할 수 없습니다.');
    if (clockAt(last) !== target && gapSet.has(end + 1)) throw Error('기록 공백 안에 있는 위치입니다.');
  }
  return end;
}
// JSON.stringify(-0) drops the sign. Preserve it for exact operand checks
// in both downloads. Strings, keys and all other leaves use the JSON codec.
function recordJSON(v, pretty = false, depth = 0) {
  if (Object.is(v, -0)) return '-0.0';
  if (v === null || typeof v !== 'object') return JSON.stringify(v);
  const arr = Array.isArray(v);
  const space = pretty ? ' ' : '';
  const newline = n => pretty ? '\n' + '  '.repeat(n) : '';
  const parts = Object.entries(v).filter(([, value]) => value !== undefined).map(([key, value]) =>
    (arr ? '' : JSON.stringify(key) + ':' + space) + recordJSON(value, pretty, depth + 1));
  const inside = parts.length ? newline(depth + 1) + parts.join(',' + newline(depth + 1)) + newline(depth) : '';
  return arr ? '[' + inside + ']' : '{' + inside + '}';
}
function saveFile(file, content) {
  const link = el('a'), url = URL.createObjectURL(new Blob([content], {type: 'application/octet-stream'}));
  link.href = url;
  link.download = file;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
