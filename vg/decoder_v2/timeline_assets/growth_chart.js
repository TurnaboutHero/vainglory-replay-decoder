  // Sparse steps use recorded time. Leave gaps empty until the field reappears.
  function growthChart() {
    const svg = $('g-chart');
    const origin = record(0), finish = record(last);
    const zoom = $('g-zoom');
    zoom.disabled = finish - origin <= 180;
    let pair, field, range, move, anchor;
    function add(tag, attrs, text) {
      const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [k, v] of Object.entries(attrs)) element.setAttribute(k, v);
      if (text != null) element.textContent = text;
      svg.append(element);
      return element;
    }
    function draw() {
      const w = svg.clientWidth, h = svg.clientHeight;
      if (!pair || !w || !h) return;
      const zoomed = zoom.getAttribute('aria-pressed') === 'true';
      const start = zoomed ? Math.max(origin, Math.min(finish - 180, record(cursor) - 90)) : origin;
      const end = zoomed ? start + 180 : finish;
      range = [start, end];
      const left = w < 420 ? 43 : 51, right = w - 6, top = 10, bottom = h - 69;
      const x = t => left + (t - start) / (end - start || 1) * (right - left);
      const parts = [];
      let high = 0;
      for (const [id, p] of pair.entries()) {
        for (const s of p.series[field].spans) {
          if (s.last_record_time < start || record(s.first_tick) > end) continue;
          const first = Math.max(0, through(s.points, start, v => v[1]));
          const points = [];
          for (let i = first; i < s.points.length && s.points[i][1] <= end; i++) {
            const [, t, , v] = s.points[i];
            high = Math.max(high, v);
            points.push([Math.max(t, start), v]);
          }
          parts.push({id, points, until: Math.min(end, s.last_record_time)});
        }
      }
      const unit = 10 ** Math.max(0, Math.floor(Math.log10(high || 1)) - 1);
      const step = Math.max(1, Math.ceil(high / (unit * 4))) * unit;
      const y = v => bottom - v * (bottom - top) / (step * 4);
      svg.replaceChildren();
      svg.setAttribute('viewBox', [0, 0, w, h].join(' '));
      const band = add('rect', {y: top, height: bottom - top, fill: '#91cbff', opacity: .1, class: 'g-marker'});
      for (let i = 0; i <= 4; i++) {
        const v = i * step;
        add('line', {x1: left, x2: right, y1: y(v), y2: y(v), class: 'grid'});
        add('text', {x: left - 8, y: y(v) + 4, 'text-anchor': 'end'}, v >= 1000 ? v / 1000 + 'k' : v);
      }
      const n = end === start ? 0 : w < 440 ? 2 : 4;
      for (let i = 0; i <= n; i++) {
        const t = start + (end - start) * i / (n || 1);
        add('text', {x: x(t), y: bottom + 18, 'text-anchor': i === 0 ? 'start' : i === n ? 'end' : 'middle'},
          time(t, end - start < 5));
      }
      const accent = ['ga', 'gb'];
      for (const {id, points, until} of parts) {
        const [t, v] = points[0];
        let d = 'M' + x(t) + ' ' + y(v);
        for (const [stamp, value] of points.slice(1)) d += 'H' + x(stamp) + 'V' + y(value);
        add('path', {d: d + 'H' + x(until), class: 'g-line ' + accent[id]});
        if (t === until) add('circle', {cx: x(t), cy: y(v), r: 3, class: accent[id]});
      }
      if (!parts.length) add('text', {x: (left + right) / 2, y: bottom / 2, 'text-anchor': 'middle'},
        lang('이 구간은 관측값이 없습니다.', 'No observations in view.'));
      for (const [i, player] of pair.entries()) {
        const row = bottom + 35 + 21 * i;
        add('text', {x: left - 18, y: row + 4, class: accent[i]}, i ? 'B' : 'A');
        add('line', {x1: left, x2: right, y1: row, y2: row, class: 'grid'});
        for (const s of player.builds.states) {
          const t = s.start.record_time;
          if (s.kind !== 'change' || t < start || t > end) continue;
          const attrs = {'data-tick': s.start.tick, class: 'g-mark ' + accent[i]};
          const dot = i ? add('rect', {...attrs, x: x(t) - 4, y: row - 4, width: 8, height: 8}) :
            add('circle', {...attrs, cx: x(t), cy: row, r: 4.5});
          const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
          title.textContent = player.key + ' · ' + time(t) + ' · ' + s.difference.map(d => d.name).join(', ');
          dot.append(title);
        }
      }
      svg.onclick = event => {
        if (event.target.hasAttribute('data-tick')) return seek(Number(event.target.dataset.tick));
        const px = event.clientX - svg.getBoundingClientRect().left;
        const ratio = Math.min(1, Math.max(0, (px - left) / (right - left)));
        seek(atRecord(start + ratio * (end - start)));
      };
      const line = add('line', {y1: top, y2: h - 5, stroke: '#e0eaf8', class: 'g-marker'});
      const markers = [add('circle', {r: 5, class: 'ga g-marker'}), add('rect', {width: 9, height: 9, class: 'gb g-marker'})];
      move = () => {
        const px = x(record(cursor));
        const fixed = anchor == null ? px : x(Math.max(start, Math.min(end, record(anchor))));
        band.setAttribute('x', Math.min(fixed, px));
        band.setAttribute('width', Math.abs(fixed - px));
        line.setAttribute('x1', px);
        line.setAttribute('x2', px);
        for (const [i, p] of pair.entries()) {
          const run = growthSpan(p.series[field]);
          const mark = markers[i];
          mark.setAttribute('visibility', run ? 'visible' : 'hidden');
          if (run) {
            mark.setAttribute(i ? 'x' : 'cx', px - (i ? 4.5 : 0));
            mark.setAttribute(i ? 'y' : 'cy', y(valuesAt(p.key, cursor)[field]) - (i ? 4.5 : 0));
          }
        }
      };
      move();
    }
    zoom.onclick = () => {
      zoom.setAttribute('aria-pressed', String(zoom.getAttribute('aria-pressed') !== 'true'));
      draw();
    };
    new ResizeObserver(draw).observe(svg);
    return (selection, name, reset, pin) => {
      anchor = pin;
      pair = selection;
      if (reset || field !== name || !range || record(cursor) < range[0] || record(cursor) > range[1]) {
        field = name;
        draw();
      } else move?.();
    };
  }
