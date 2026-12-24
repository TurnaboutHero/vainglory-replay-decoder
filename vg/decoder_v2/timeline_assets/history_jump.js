  // Only a bounded tick, recording-local alias and named section are accepted.
  function openHistoryPoint() {
    const args = /^#tick=(0|[1-9][0-9]{0,8})&player=(P[1-9][0-9]?)&view=(timeline|flow|growth|items)$/.exec(location.hash);
    if (!args || !available) return;
    const [, value, key, section] = args, tick = Number(value), input = $('g-a');
    if (tick > last || atRecord(record(tick)) !== tick || !byPlayer.has(key) || !input.options.length) return;
    input.value = key;
    input.dispatchEvent(new Event('change'));
    seek(tick);
    const target = $({timeline:'chart-title', flow:'flow-title', growth:'g-title', items:'g-build-title'}[section]);
    target.tabIndex = -1;
    // A sandboxed child may scroll, but it must not move focus out of the dialog.
    if (window.self === window.top) target.focus({preventScroll:true});
    target.scrollIntoView({block:'start'});
  }
  openHistoryPoint();
  window.addEventListener('hashchange', openHistoryPoint);
