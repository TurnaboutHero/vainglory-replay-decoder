  // Only linked, local comparison pages accept a recording tick and roster alias.
  function openComparisonPoint() {
    const match = /^#tick=(0|[1-9][0-9]{0,8})&player=(P[1-9][0-9]?)$/.exec(location.hash);
    if (!match || !available) return;
    const tick = Number(match[1]), player = $('g-a');
    if (tick > last || atRecord(record(tick)) !== tick || !byPlayer.has(match[2]) ||
        !player.options.length) return;
    player.value = match[2];
    player.dispatchEvent(new Event('change'));
    seek(tick);
    player.focus({preventScroll: true});
    $('growth').scrollIntoView({block: 'start'});
  }
  openComparisonPoint();
  window.addEventListener('hashchange', openComparisonPoint);
