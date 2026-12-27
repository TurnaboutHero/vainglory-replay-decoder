  // Re-evaluate the same observed definition(s) against each independently
  // eligible time slice. Text search never changes this denominator.
  function itemTrack() {
    const track=$('hh-track');
    track.replaceChildren();
    track.hidden=pane!=='items'||!predicate;
    if (track.hidden) return;
    const h=evidenceHero;
    track.append(el('strong','같은 보유 조건 · 추정 경기 시각별'));
    const grid=el('div');
    h.mapped.forEach((sample,i)=>{
      const n=sample.inventory.n;
      const matches=h.members.filter(([id,key])=>{
        const entry=report.mapped[id][i].players.find(x=>x.key===key);
        return predicate.test(entry);
      }).length;
      const button=makeButton(null,'',()=>{
        when.value=String(i);
        proofInput.value='';
        renderPanel(false);
        $('hh-track').querySelector('[aria-pressed=true]').focus();
      });
      button.append(el('span',clock(sample.target)),el('b',n?matches+' / '+n:'— / 0'));
      active(button,when.value===String(i));
      grid.append(button);
    });
    track.append(grid,el('small','해당 조건을 만족한 행 / 유지 확인 행. 시점을 누르면 그때의 골드와 CS를 봅니다. 각 시점에 포함된 선수 행은 달라질 수 있습니다.'));
  }

  function playerPath(g,p) {
    const details=el('details',null,'hh-path');
    details.append(el('summary','이 선수의 시점별 보유 · 골드 · CS'));
    for (const sample of report.mapped[g.id]) {
      const step=el('div');
      step.append(el('strong','추정 '+clock(sample.target)));
      if (!sample.at) {
        step.append(el('span',blocked[sample.reason]+' · 비교 보류'));
      } else {
        const v=sample.players.find(r=>r.key===p.key);
        const state=el('div');
        state.append(el('b','누적 골드 '+num(v.net_worth)+' · CS '+num(v.minion_kills)),inventory(v,true));
        if (!validBag(v)) state.append(el('small',v.items==null?'보유 미관측':'유지 미확인 · 분포 제외'));
        state.append(el('small',observedTime(sample.at)));
        step.append(state,jump(g,p,sample.at,'items','tick '+sample.at.tick));
      }
      details.append(step);
    }
    return details;
  }
