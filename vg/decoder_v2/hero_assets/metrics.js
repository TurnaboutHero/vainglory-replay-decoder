  const plot=$('hh-plot');
  const signed=k=>k==='gold_gap'||k==='kill_gap';
  const formatValue=(k,v)=>signed(k) && v>0?'+'+num(v):num(v);
  const sampleText=m=>m.n+'/'+(m.n+m.missing);
  const valueOf=m=>m[center.value];
  function rect(svgNode,x,y,w,h,fill) {
    const node=document.createElementNS(svg,'rect');
    for (const [k,v] of Object.entries({x,y,width:w,height:h,rx:2,fill})) node.setAttribute(k,v);
    svgNode.append(node);
  }
  function chart(width,height) {
    const node=document.createElementNS(svg,'svg');
    node.setAttribute('viewBox','0 0 '+width+' '+height);
    node.setAttribute('preserveAspectRatio','none');
    node.setAttribute('aria-hidden','true');
    return node;
  }
  function meter(ratio) {
    const node=chart(100,6);
    rect(node,0,0,100,6,'#e7edf4');
    if (ratio>0) rect(node,0,0,ratio*100,6,'currentColor');
    return node;
  }
  function renderPanel(resetMembers) {
    if (!primary) return;
    if (resetMembers) {
      evidenceHero=primary;
      proofInput.value='';
      predicate=null;
    }
    for (const b of $('hh-tabs').children) active(b,b.dataset.pane===pane);
    bags.hidden=when.hidden=pane!=='items';
    center.hidden=pane==='items';
    measure.hidden=pane!=='growth';
    text('hh-question',{summary:'선수 한 행당 관측값',items:'같은 시점의 아이템',growth:'기록 시각별 변화'}[pane]);
    if (pane==='items' && when.value==='last') text('hh-question','각 녹화본의 마지막 보유');
    plot.replaceChildren();
    if (pane==='summary') summaryPlot();
    if (pane==='items') itemPlot();
    if (pane==='growth') growthPlot();
    renderEvidence();
  }

  function summaryPlot() {
    const table=el('table',null,'hh-matrix');
    const head=table.createTHead().insertRow(), body=table.createTBody();
    head.append(el('th','항목'));
    panels().forEach((h,i)=>{
      const col=el('th');
      col.scope='col';
      col.append(legend(h,i),el('small',h.rows+'행 · '+h.recordings+'/'+h.presence_denominator+'개 등장'));
      head.append(col);
    });
    for (const k of ['kills','deaths','assists','minion_kills','net_worth','slots']) {
      const tr=body.insertRow(), th=el('th',names[k]);
      th.scope='row';
      tr.append(th);
      const peak=Math.max(...panels().map(h=>h.metrics[k].maximum || 0),1);
      panels().forEach((h,i)=>{
        const m=h.metrics[k], v=valueOf(m), cell=tr.insertCell();
        const line=el('div',null,'bar');
        cell.className=i?'violet':'teal';
        cell.dataset.metric=k;
        line.append(el('strong',num(v)),el('small',sampleText(m)+'행'));
        cell.append(line,meter(v/peak),el('small',(m.n?num(m.minimum)+'–'+num(m.maximum):'범위 없음')+
          ' · '+(k==='net_worth'?'원본 자원':'대조 '+m.checked+'행')));
      });
    }
    plot.append(table);
    text('hh-method','항목별 관측 행 / 대상 행과 최솟값–최댓값을 표시합니다. 막대는 항목별 관측 최댓값 기준입니다. 대조는 검토자 입력과 기록이 일치한 행 수입니다. 골드는 누적 자원 7이며 결과 화면 표시액과 다를 수 있습니다.');
  }

  function currentItems(h) {
    return when.value==='last' ? h.inventory : h.mapped[Number(when.value)].inventory;
  }
  function bagSignature(rows) {
    const quantities=new Map();
    for (const item of rows) {
      if (!quantities.has(item.definition_id)) quantities.set(item.definition_id,[]);
      quantities.get(item.definition_id).push(...item.quantities);
    }
    return JSON.stringify([...quantities].sort(([a],[b])=>a-b).map(([k,q])=>[k,q.sort((a,b)=>a-b)]));
  }
  function validBag(p) {
    return p?.items!=null && ['baseline','resumed','return','change'].includes(p.item_state);
  }
  function groupItems(group, labels) {
    if (bags.value==='bags') return group.items;
    return (group.ids || [group.definition_id]).map(id=>({definition_id:id,name:labels.get(id),quantities:[1]}));
  }
  function itemChoice(h,group,parts,inv) {
    const ids=parts.map(x=>x.definition_id);
    const bag=bags.value==='bags';
    const key=bag?bagSignature(parts):ids.join(',');
    const titleText=parts.map(i=>(i.name||'#'+i.definition_id)+(bag?' ['+i.quantities.join(', ')+']':'')).join(' + ') || '보유 없음';
    const b=makeButton(null,'hh-item',()=>{
      const selected=evidenceHero===h && predicate?.key===key;
      predicate=selected?null:{key,title:titleText,test:p=>validBag(p) &&
        (bag?bagSignature(p.items)===key:ids.every(id=>p.items.some(i=>i.definition_id===id)))};
      evidenceHero=h;
      proofInput.value='';
      renderPanel(false);
      focusEvidence();
    });
    active(b,evidenceHero===h && predicate?.key===key);
    const info=el('span',null,'hh-itemtitle');
    for (const i of parts) info.append(itemIcon(i.name||''));
    info.append(el('span',titleText));
    const total=el('span',group.holders+'/'+inv.n,'hh-itemcount');
    if (bags.value==='items') total.append(el('small','총 '+group.slots+'칸'));
    b.append(info,total,meter(group.holders/inv.n));
    return b;
  }

  function itemPlot() {
    const list=el('div',null,'hh-items');
    panels().forEach((h,i)=>{
      const box=el('section',null,i?'violet':'teal'), inv=currentItems(h);
      const heading=el('div',null,'bar');
      heading.append(legend(h,i),el('strong','집계 '+inv.n+'/'+h.rows+'행'));
      box.append(heading);
      const gaps=[];
      if (when.value!=='last') {
        const snap=h.mapped[Number(when.value)];
        gaps.push('시계 대응 '+snap.mapped_recordings+'/'+h.recordings+'개');
        for (const [why,n] of Object.entries(snap.unavailable)) gaps.push(blocked[why]+' '+n+'행');
      }
      gaps.push('미관측 '+inv.missing+'행','유지 미확인 '+inv.unstable+'행','빈 가방 '+inv.empty+'행');
      box.append(el('p',gaps.join(' · '),'hh-note'));
      const choices=el('div',null,'hh-choices');
      const labels=new Map(inv.items.map(x=>[x.definition_id,x.name]));
      const rows=inv[bags.value];
      for (const group of rows) choices.append(itemChoice(h,group,groupItems(group,labels),inv));
      if (!rows.length) choices.append(el('p',inv.n?'해당 보유 구성이 없습니다.':'비교할 보유 근거가 없습니다.','hh-note'));
      box.append(choices);
      list.append(box);
    });
    plot.append(list);
    const how=when.value==='last'?'녹화별 시각이 다릅니다.':'추정 경기 시각 이하의 마지막 유효 tick을 사용합니다.';
    const unit=bags.value==='bags'?'대괄호는 각 칸의 수량입니다. 순서가 바뀌어도 같은 구성으로 셉니다.':
      '같은 종류를 두 칸에 보유해도 한 행입니다. 두 종류의 동시 보유는 여러 쌍에 포함될 수 있습니다.';
    text('hh-method',how+' 해당 시점까지 기록 2초 이상 유지한 구성만 셉니다. '+unit+' 항목을 누르면 보유 행만 봅니다. 구매 순서·성능·시너지는 알 수 없습니다.');
  }

  function growthPlot() {
    const k=measure.value, list=panels();
    const legendRow=el('div',null,'hh-legend');
    list.forEach((h,i)=>legendRow.append(legend(h,i)));
    const columns=el('div',null,'hh-columns');
    const extent=Math.max(1,...list.flatMap(h=>h.windows.map(w=>Math.abs(valueOf(w[k]) || 0))));
    const baseline=signed(k)?55:103;
    report.rules.targets.forEach((target,index)=>{
      const pick=makeButton(null,'hh-column',()=>{
        period=index;
        growthSelection();
        renderEvidence();
        warn('기록 '+clock(target)+' 선택');
      });
      const picture=chart(100,110);
      rect(picture,0,baseline,100,1,'#93a8c1');
      const labelBox=el('div',null,'hh-values');
      list.forEach((h,i)=>{
        const m=h.windows[index][k], value=valueOf(m);
        const height=Math.abs(value || 0)/extent*(baseline-4);
        const left=list.length===1?36:20+32*i;
        const color=i?'#7257bc':'#008579';
        if (value!=null) rect(picture,left,baseline-(value<0?0:height),27,height||1,color);
        const summary=el('span',formatValue(k,value),i?'violet':'teal');
        summary.append(el('small',sampleText(m)));
        summary.setAttribute('aria-label',label(h)+' '+formatValue(k,value)+' · '+sampleText(m));
        labelBox.append(summary);
      });
      pick.append(el('b',clock(target)),picture,labelBox);
      columns.append(pick);
    });
    plot.append(legendRow,columns);
    growthSelection();
    const unit=signed(k)?'해당 영웅이 있는 팀에서 상대 팀을 뺍니다. 같은 팀의 중복 등장은 한 번만 셉니다.':
      k.endsWith('_per_minute')?'직전 60초 경계를 기준으로 실제 기록 간격을 분으로 환산했습니다.':'해당 시점의 누적 관측입니다.';
    text('hh-method','기록 시각을 누르면 해당 tick을 봅니다. 값 아래는 관측 / 대상 '+(signed(k)?'팀':'행')+' 수입니다. '+unit+
      ' 시점별 표본이 달라질 수 있습니다. 게임 시계의 아이템 관측과 시각 기준이 다릅니다.');
  }
  function growthSelection() {
    document.querySelectorAll('.hh-column').forEach((b,i)=>active(b,i===period));
  }
