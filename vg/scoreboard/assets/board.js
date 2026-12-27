'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const token = document.querySelector('meta[name="vgr-session"]').content;
  const choose = document.querySelector('#browse span');
  const controls = [...document.querySelectorAll('#setup input, #setup button, #demo')];
  const noTime = $('timing').textContent;
  const errors = {
    filename: '파일 이름을 확인해 주세요. 원래 이름을 유지한 .vgr 파일만 열 수 있습니다.',
    sequence: '조각 번호가 빠졌습니다. 0번부터 마지막 번호까지 한 번에 선택하세요.',
    duplicate: '번호가 겹치거나 같은 내용의 조각이 있습니다. 원본 한 벌만 선택하세요.',
    mixed: '조각의 이름, 명단, 팀 또는 기록 시각이 서로 맞지 않습니다. 같은 경기의 원본만 다시 선택하세요.',
    limit: '한 번에 1~256개, 파일 합계 32 MiB까지 열 수 있습니다.',
    complex: '기록 수나 명단 변경이 이 뷰어의 처리 한도를 넘습니다. 임의로 조각을 빼지 마세요.',
    malformed: '비어 있거나 중간에 끊긴 기록입니다. 저장이 끝난 원본 파일을 다시 선택하세요.',
    input: '파일 정보를 읽지 못했습니다. 다시 선택하거나 페이지를 새로 고쳐 주세요.',
    mode: '지원하는 3대3 또는 5대5 모드를 확인하지 못했습니다.',
    roster: '모든 선수의 팀과 영웅 기록을 연결하지 못했습니다. 조각을 전부 선택했는지 확인하세요.',
    no_roster: '첫 조각에 선수 명단이 없습니다. 0번이 포함된 원본을 선택하세요.',
    clock: '기록의 시계 기준을 맞출 수 없습니다. 시각을 지정했다면 마지막 기록으로 다시 시도하세요.',
    range: '지정한 시각이 저장된 구간 밖입니다. 마지막 기록을 보거나 다른 시각을 선택하세요.',
    gap: '지정한 시각은 기록 사이의 공백입니다. 다른 시각을 선택하세요.',
    ambiguous_time: '시계가 겹쳐 지정한 시점의 상태를 구분하기 어렵습니다. 다른 시각을 선택하세요.',
    ending: '종료 신호의 형식·횟수·위치 중 하나가 맞지 않습니다. 원본 조각 구성을 확인하세요.',
    time: '경기 시각은 0:00부터 999:59까지 분:초 형식으로 입력하세요. 예를 들면 10:00입니다.',
    session: '이 페이지의 연결이 만료되었습니다. 터미널에 표시된 주소로 다시 열어 주세요.',
    busy: '이 기기에서 다른 경기를 분석 중입니다. 잠시 뒤 다시 시도하세요.',
    timeout: '분석 시간이 2분을 넘어 중단했습니다. 기기에 여유가 있을 때 다시 시도하세요.',
    worker: '이 기록을 안전하게 처리하지 못했습니다. 원본과 설치 상태를 확인하세요.',
    connection: '로컬 뷰어와 연결하지 못했습니다. 터미널에서 vgr-web이 실행 중인지 확인하세요.'
  };
  let files = [];
  let active = null;

  function make(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function count(val) {
    return Number.isSafeInteger(val) && val >= 0 ? String(val) : '—';
  }

  function clock(seconds, precise = false) {
    if (!Number.isFinite(seconds) || seconds < 0 || !Number.isSafeInteger(Math.floor(seconds * 1000))) {
      return '미확인';
    }
    const ms = Math.floor(seconds * 1000);
    const minutes = String(Math.floor(ms / 60000)).padStart(2, '0');
    const rest = String(Math.floor(ms / 1000) % 60).padStart(2, '0');
    return minutes + ':' + rest + (precise ? '.' + String(ms % 1000).padStart(3, '0') : '');
  }

  function setTime() {
    const at = $('at').checked;
    $('timeBox').hidden = !at;
    $('timing').textContent = at ? '요청 시각까지의 마지막 관측을 표시합니다. 경기 시계가 확인되는 구간에서만 볼 수 있어요.' : noTime;
    $('time').removeAttribute('aria-invalid');
    $('time').removeAttribute('aria-describedby');
  }

  function warn(code) {
    $('error').textContent = Object.hasOwn(errors, code) ? errors[code] : errors.input;
    $('error').hidden = false;
    if (code === 'time') {
      $('time').setAttribute('aria-invalid', 'true');
      $('time').setAttribute('aria-describedby', 'error');
      $('time').focus();
      $('error').scrollIntoView({block: 'nearest'});
    } else {
      $('error').focus();
    }
  }

  function changed() {
    $('error').hidden = true;
    $('time').removeAttribute('aria-invalid');
    $('time').removeAttribute('aria-describedby');
  }

  function select(list) {
    if (active) return;
    changed();
    if (files.length || !list.length) $('names').checked = false;
    files = [];
    $('files').value = '';
    let error;
    if (list.length > 256) error = 'limit';
    else if (list.some(f => !/\.vgr$/i.test(f.name))) error = 'filename';
    else if (list.some(f => !f.size)) error = 'malformed';
    const bytes = list.reduce((n, f) => n + f.size, 0);
    if (bytes > 32 * 1024 * 1024) error = 'limit';
    if (!error) files = list;
    const ready = files.length > 0;
    $('drop').classList.toggle('ready', ready);
    $('selection').textContent = ready ? files.length + '개 파일 선택됨' : 'VGR 파일을 여기에 놓으세요';
    const size = bytes < 1024 * 1024 ? Math.ceil(bytes / 1024) + ' KiB' : (bytes / 1024 / 1024).toFixed(1) + ' MiB';
    $('hint').textContent = ready ? size + ' · 원래 순서로 정렬해 읽습니다.' : '조각이 여러 개라면 한 번에 모두 선택하세요.';
    $('remove').hidden = !ready;
    $('submit').disabled = !ready;
    choose.textContent = ready ? '다시 선택' : '파일 선택';
    $('live').textContent = ready ? $('selection').textContent : '';
    if (error) warn(error);
  }

  function envelope(seconds) {
    const meta = new TextEncoder().encode(JSON.stringify([
      seconds, $('names').checked, files.map(f => [f.name, f.size])
    ]));
    const length = new DataView(new ArrayBuffer(4));
    length.setUint32(0, meta.length);
    return new Blob([length, meta, ...files], {type: 'application/vnd.vgr.scoreboard'});
  }

  function playerRow(p) {
    const tr = make('tr');
    const th = make('th');
    th.scope = 'row';
    const tag = make('div', null, 'player');
    const identity = make('div');
    identity.append(make('span', p.hero || '영웅 미확인', 'hero'));
    if (p.name) identity.append(make('bdi', p.name, 'name'));
    tag.append(make('span', p.key, 'alias'), identity);
    th.append(tag);
    const kda = make('td', null, 'kda');
    kda.append(count(p.kills), make('span', ' / '), count(p.deaths), make('span', ' / '), count(p.assists));
    const gear = make('td', null, 'gear');
    if (!p.items || !p.items.length) {
      gear.append(make('span', p.items ? '보유 없음' : '— 미확인', 'unknown'));
    } else {
      const items = make('div', null, 'items');
      items.append(make('b', '보유 아이템 ', 'sr'));
      for (const item of p.items) {
        const amount = item.quantity > 1 ? ' ×' + item.quantity : '';
        items.append(make('span', item.name + amount));
      }
      gear.append(items);
    }
    tr.append(th, kda, make('td', count(p.cs), 'cs'), gear);
    return tr;
  }

  function teamTable(team) {
    const shell = make('div', null, 'table');
    shell.dataset.team = team.team;
    const table = make('table');
    const label = '팀 ' + team.team;
    table.setAttribute('aria-label', label + ' 선수별 기록');
    const header = table.createTHead().insertRow();
    for (const title of [label + ' · 선수와 영웅', 'K / D / A', 'CS', '보유 아이템']) {
      const th = make('th', title);
      th.scope = 'col';
      header.append(th);
    }
    const body = table.createTBody();
    for (const p of team.players) body.append(playerRow(p));
    shell.append(table);
    return shell;
  }

  function render(data, demo) {
    const at = data.requested_seconds != null;
    $('sample').hidden = !demo;
    $('change').hidden = demo;
    $('reset').textContent = demo ? '예시 닫기' : '다른 경기 열기';
    $('position').textContent = [
      at ? '요청 ' + clock(data.requested_seconds) : '마지막 기록',
      '추정 경기 시각 ' + clock(data.game_seconds, at),
      data.sections + '개 파일'
    ].join(' · ');
    $('mode').textContent = data.team_size + 'v' + data.team_size;
    $('left').textContent = count(data.teams[0].kills);
    $('right').textContent = count(data.teams[1].kills);
    $('tables').replaceChildren(...data.teams.map(teamTable));
    const notes = [];
    if (!data.numbered) notes.push('번호가 없는 단일 파일입니다. 첫 조각부터 저장됐는지 확인할 수 없습니다.');
    if (data.ending === 'missing') notes.push('종료 신호가 없어 일부 기록만 저장됐을 수 있습니다. 마지막으로 읽힌 상태를 표시합니다.');
    if (data.gap) notes.push('5초를 넘는 기록 공백이 있습니다. 공백 뒤 독립적으로 다시 확인되지 않은 수치는 숨겼습니다.');
    if (data.game_seconds == null) notes.push('경기 시계가 불연속적이어서 파일의 기록 순서만 사용했습니다.');
    $('warnings').replaceChildren(...notes.map(t => make('p', t)));
    $('warnings').hidden = !notes.length;
    $('facts').replaceChildren();
    for (const [label, value] of [
      ['기록 시각', clock(data.record_seconds, true)],
      ['추정 경기 시각', clock(data.game_seconds, true)],
      ['기록 위치', 'tick ' + data.tick + ' · 각 조각의 같은 시각을 묶어 0부터 센 순번']
    ]) {
      $('facts').append(make('dt', label), make('dd', value));
    }
    $('ending').textContent = at ? '요청한 시각까지의 관측만 표시합니다. 이 시점에서는 경기 종료나 녹화 완전성을 판단하지 않습니다.' :
      data.ending === 'request' ? '파일 끝에서 종료 요청을 읽었습니다. 실제 종료나 승리 팀을 확정할 근거는 부족합니다.' :
      '저장된 구간에서 종료 요청을 확인하지 못했습니다.';
    $('evidence').open = false;
    $('start').hidden = true;
    $('result').hidden = false;
    $('title').focus();
    window.scrollTo(0, 0);
  }

  function busy(on, demo = false) {
    $('setup').setAttribute('aria-busy', String(on));
    controls.forEach(c => { c.disabled = on; });
    $('submit').disabled = on || !files.length;
    $('waiting').hidden = !on;
    if (on) {
      $('activity').textContent = demo ? '예시를 열고 있어요' : '기록을 확인하고 있어요';
      $('waiting').focus();
    }
  }

  async function load(demo) {
    if (active || (!demo && !files.length)) return;
    changed();
    let seconds = null;
    if (!demo && $('at').checked) {
      const match = /^(\d{1,3}):([0-5]\d)$/.exec($('time').value.trim());
      if (!match) return warn('time');
      seconds = Number(match[1]) * 60 + Number(match[2]);
    }
    const controller = new AbortController();
    active = controller;
    busy(true, demo);
    try {
      const options = {
        credentials: 'omit', cache: 'no-store', mode: 'same-origin', redirect: 'error',
        referrerPolicy: 'same-origin', signal: controller.signal
      };
      if (!demo) {
        options.method = 'POST';
        options.headers = {'X-VGR-Session': token};
        options.body = envelope(seconds);
      }
      const response = await fetch(demo ? '/example.json' : '/api/scoreboard', options);
      const data = await response.json();
      if (active !== controller) return;
      if (!response.ok) return warn(data.error);
      if (data.schema !== 'vgr.scoreboard.v1') return warn('input');
      render(data, demo);
    } catch {
      if (active === controller) warn('connection');
    } finally {
      if (active === controller) {
        active = null;
        busy(false);
      }
    }
  }

  function reset(clear, focus = true) {
    if (active) active.abort();
    active = null;
    $('tables').replaceChildren();
    $('warnings').replaceChildren();
    $('facts').replaceChildren();
    for (const id of ['position', 'mode', 'left', 'right', 'ending', 'live']) $(id).textContent = '';
    $('result').hidden = true;
    $('start').hidden = false;
    if (clear) {
      $('setup').reset();
      select([]);
    }
    busy(false);
    changed();
    setTime();
    if (focus) {
      $('heading').focus();
      window.scrollTo(0, 0);
    }
  }

  $('browse').addEventListener('click', () => $('files').click());
  $('files').addEventListener('change', event => select(Array.from(event.target.files)));
  $('remove').addEventListener('click', () => { select([]); $('browse').focus(); });
  $('setup').addEventListener('submit', e => { e.preventDefault(); load(false); });
  $('demo').addEventListener('click', () => load(true));
  $('reset').addEventListener('click', () => reset($('sample').hidden));
  $('change').addEventListener('click', () => {
    reset(false);
    $('at').checked = true;
    setTime();
    $('time').focus();
    $('time').select();
  });
  for (const id of ['last', 'at']) $(id).addEventListener('change', () => { changed(); setTime(); });
  $('time').addEventListener('input', changed);
  document.addEventListener('dragover', e => {
    e.preventDefault();
    const allowed = !active && !$('start').hidden;
    $('drop').classList.toggle('over', allowed);
    if (e.dataTransfer) e.dataTransfer.dropEffect = allowed ? 'copy' : 'none';
  });
  document.addEventListener('dragleave', e => { if (!e.relatedTarget) $('drop').classList.remove('over'); });
  document.addEventListener('drop', e => {
    e.preventDefault();
    $('drop').classList.remove('over');
    if (!active && !$('start').hidden && e.dataTransfer) select(Array.from(e.dataTransfer.files));
  });
  window.addEventListener('pagehide', () => reset(true, false));
  reset(true, false);
})();
