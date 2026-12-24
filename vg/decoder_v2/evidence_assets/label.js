// Deliberately no decoder data or default event assertions in this document.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const frames = ['before', 'during', 'after'];
  const hashes = new Map(), urls = new Map();
  const groups = ['kill', 'objective', 'ending'];
  function control(box, id, label, options) {
    const field = document.createElement('label');
    field.textContent = label;
    const input = document.createElement(options ? 'select' : 'input');
    input.id = id;
    if (options) input.append(...options.map(([v, s]) => new Option(s, v)));
    field.append(input);
    box.append(field);
    return input;
  }
  function clear() {
    $('output').value = '';
    $('select-json').disabled = true;
    $('message').textContent = '';
    $('message').className = '';
  }
  function release(key) {
    hashes.delete(key);
    if (urls.has(key)) URL.revokeObjectURL(urls.get(key));
    urls.delete(key);
    const image = $(key + '-view');
    image.removeAttribute('src');
    image.hidden = true;
  }
  async function preview(key) {
    const input = $(key), file = input.files[0];
    release(key);
    $('continuous').checked = $('direct').checked = $('rosters').checked = false;
    if (!file) {
      $(key + '-msg').textContent = '';
      return;
    }
    const msg = $(key + '-msg');
    msg.textContent = '이미지 확인 중';
    try {
      const raw = await file.arrayBuffer();
      if (file !== input.files[0]) return;
      const magic = new Uint8Array(raw, 0, 4);
      const mime = magic[0] === 137 && magic[1] === 80 ? 'image/png' :
        (magic[0] === 255 && magic[1] === 216 ? 'image/jpeg' : null);
      if (!mime || !crypto.subtle) throw Error();
      const image = $(key + '-view');
      const url = URL.createObjectURL(new Blob([raw], {type:mime}));
      urls.set(key, url);
      image.src = url;
      const [sha] = await Promise.all([crypto.subtle.digest('SHA-256', raw), image.decode()]);
      if (file !== input.files[0] || url !== urls.get(key)) return;
      const hex = Array.from(new Uint8Array(sha), x => x.toString(16).padStart(2,'0')).join('');
      hashes.set(key, hex);
      image.hidden = false;
      msg.textContent = '읽기 완료 · ' + image.naturalWidth + ' × ' + image.naturalHeight;
    } catch {
      if (file !== input.files[0]) return;
      release(key);
      msg.textContent = '확인 실패 · 이미지 형식과 브라우저의 로컬 해시 지원을 확인하세요.';
    }
  }
  for (const [i, key] of frames.entries()) {
    const box = document.createElement('div');
    const label = ['직전', '장면', '직후'][i];
    const image = document.createElement('img');
    image.id = key + '-view';
    image.alt = label + ' 화면';
    image.hidden = true;
    const input = control(box, key, label + ' 화면');
    input.type = 'file';
    input.accept = 'image/png,image/jpeg';
    input.onchange = () => preview(key);
    const note = document.createElement('p');
    note.id = key + '-msg';
    note.setAttribute('role','status');
    box.append(image, note);
    const clock = control(box, key + '-time', '경기 시계 (분:초)');
    clock.placeholder = '00:00';
    $('images').append(box);
  }
  const unknown = ['', '확인 필요'];
  for (const [i, key] of ['killer', 'victim'].entries()) {
    const box = document.createElement('div');
    control(box, key, i ? '쓰러진 선수' : '처치한 선수', [unknown]);
    control(box, key + '-side', '화면 진영', [unknown, ['blue', '파랑'], ['orange', '주황']]);
    for (const edge of ['before','after']) {
      const input = control(box, key + '-' + edge, (edge === 'before' ? '직전 ' : '직후 ') + (i ? '데스' : '킬'));
      input.inputMode = 'numeric';
    }
    $('players').append(box);
  }
  const targets = {
    '': [],
    '3': [['gold_miner:captured','금광부 점령'], ['kraken:captured','크라켄 점령']],
    '5': [['armory:destroyed','무기고 파괴'], ['blackclaw:captured','블랙클로 점령'], ['ghostwing:defeated','고스트윙 처치']]
  };
  function layout() {
    const size = $('size').value;
    const observed = $('status').value === 'observed';
    $('full').hidden = !observed;
    $('size-label').hidden = !observed;
    for (const key of groups) $(key).hidden = key !== $('kind').value;
    for (const who of ['killer','victim']) {
      $(who).replaceChildren(new Option(unknown[1],''));
      for (let n = 1; n <= Number(size) * 2; n++) $(who).append(new Option('P' + n,'P' + n));
    }
    const list = size ? [...targets[size], ['turret:destroyed','포탑 파괴'], ['vain_crystal:destroyed','베인 수정 파괴']] : [];
    $('target').replaceChildren(...[unknown, ...list].map(([v,s]) => new Option(s,v)));
    $('direct').checked = $('rosters').checked = false;
    $('credit').value = $('cue').value = '';
  }
  function requireField(ok, message) { if (!ok) throw new Error(message); }
  function number(id) {
    requireField(/^\d{1,6}$/.test($(id).value.trim()), '직전·직후의 정수 카운터를 모두 입력하세요.');
    return Number($(id).value.trim());
  }
  function entry() {
    const e = {kind: $('kind').value, status: $('status').value};
    if (e.status !== 'observed') return e;
    requireField($('size').value, '실제 모드를 선택하세요.');
    e.team_size = Number($('size').value);
    e.frames = frames.map(k => hashes.get(k));
    requireField(e.frames.every(Boolean) && new Set(e.frames).size === 3, '서로 다른 세 장의 이미지를 확인하세요.');
    e.seconds = frames.map(k => {
      const match = /^(\d{1,4}):([0-5]\d)$/.exec($(k + '-time').value.trim());
      requireField(match, '경기 시계를 분:초 형식으로 입력하세요.');
      return Number(match[1]) * 60 + Number(match[2]);
    });
    requireField(e.seconds[0] < e.seconds[1] && e.seconds[1] < e.seconds[2], '세 시각의 순서와 구분을 확인하세요.');
    requireField($('continuous').checked && $('rosters').checked && $('direct').checked, '연속성·양 팀 명단·직접 관측을 확인하세요.');
    Object.assign(e, {clock_basis:'screen_seconds', continuous:true, both_rosters_checked:true});
    if (e.kind === 'kill') {
      e.cue = 'kill_feed';
      for (const k of ['killer','victim']) {
        e[k] = $(k).value;
        e[k + '_side'] = $(k + '-side').value;
        requireField(e[k] && e[k + '_side'], '두 선수와 진영을 모두 선택하세요.');
      }
      requireField(e.killer !== e.victim && e.killer_side !== e.victim_side, '다른 진영의 두 선수를 확인하세요.');
      for (const edge of ['before','after']) e[edge] = [number('killer-' + edge),number('victim-' + edge)];
      requireField(e.after.every((v,i) => v === e.before[i] + 1), '두 값이 각각 1 증가한 장면만 한 건으로 기록합니다.');
    } else if (e.kind === 'objective') {
      requireField($('target').value, '화면에서 보인 대상을 확인하세요.');
      e.cue = 'objective_label';
      [e.target,e.transition] = $('target').value.split(':');
      e.credited_side = $('credit').value || null;
    } else {
      e.cue = $('cue').value;
      requireField(e.cue, '확인한 종료 장면을 선택하세요.');
    }
    return e;
  }
  for (const id of ['kind','size','status']) $(id).onchange = layout;
  $('select-json').onclick = () => { $('output').focus(); $('output').select(); };
  $('lab').oninput = clear;
  $('lab').onchange = clear;
  $('lab').onreset = () => {
    clear();
    for (const key of frames) { release(key); $(key + '-msg').textContent = ''; }
    // A reset event fires before the browser restores initial values.
    $('status').value = 'not_covered';
    $('kind').value = 'kill';
    $('size').value = '';
    layout();
  };
  $('lab').onsubmit = event => {
    event.preventDefault();
    clear();
    try {
      $('output').value = JSON.stringify(entry(), null, 2);
      $('select-json').disabled = false;
      $('message').className = 'ready';
      $('message').textContent = '주석이 준비됐습니다. 창을 닫기 전에 별도로 보관하세요.';
    } catch (e) {
      $('message').textContent = e.message;
    }
  };
  layout();
})();
