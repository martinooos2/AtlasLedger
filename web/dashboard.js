'use strict';

// Values remain in Divine Orbs internally. Use Chaos for small amounts when
// the selected price list actually has a conversion rate.
function compactDiv(value, signedValue=false) {
  if(value==null || !Number.isFinite(value)) return '—';
  const base=rate({id:'chaos',name:'Chaos Orb'});
  const sign=value<0?'−':signedValue?'+':'';
  const small=base>0 && Math.abs(value)<1;
  const n=Math.abs(value)/(small?base:1);
  const digits=n>=100?1:n>=.1?2:4;
  return sign+(n>0&&n<.0001?'<0.0001':num(n,digits))+(small?'c':'d');
}

const {wireDashboard,renderStash,clearRowSelection,revealSnapshot}=(()=>{
  const paths={
    settings:'M3 6h9m4 0h5M3 12h2m4 0h12M3 18h12m4 0h2M12 4v4h4V4zM5 10v4h4v-4zM15 16v4h4v-4z',
    search:'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0Zm-2.5 5.5L22 22',
    filter:'M3 4h18v2l-7 8v5l-4 2v-7L3 6Z',
    refresh:'M3 4v6h6M3 10a9 9 0 0 1 17-2m1 12v-6h-6m6 0a9 9 0 0 1-17 2',
    more:'M5 12h.1m6.9 0h.1m6.9 0h.1',
    pencil:'M16 4l4 4M3 21l5-1L21 7a2 2 0 0 0 0-3l-1-1a2 2 0 0 0-3 0L4 16Z',
    bin:'M3 6h18M9 6V3h6v3m-9 0 1 15h10l1-15M10 10v7m4-7v7',
    pin:'m10 3 11 11m-2-2-6 4-1 4-8-8 4-1 4-6m-4 11-6 6',
    merge:'M5 21v-6c0-6 10-3 10-9V2m-5 5 5-5 5 5M15 12v9',
    clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
    check:'M9 5H5v15h14V5h-4M9 3h6v4H9Zm0 10 2 2 5-5',
    sell:'M17 6c-2-4-10-3-10 1 0 5 10 3 10 9 0 4-8 5-11 1M12 2v20',
    chart:'M3 3v18h18M6 16l5-6 4 3 6-8',
    summary:'M4 5h16M4 12h16M4 19h16',
    sort:'m8 9 4-4 4 4m-8 6 4 4 4-4',up:'m7 14 5-5 5 5',down:'m7 10 5 5 5-5'
  };
  const icon=k=>'<svg class="uiIcon '+k+'" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[k]+'"/></svg>';
  const colors={currency:'#966b19',fragments:'#77716a',abyss:'#495d1b',ritual:'#8d246e',runes:'#516c96',essence:'#692362',
    kalguuran:'#425781',soulcores:'#593f50',idols:'#3a6068',ancient:'#514872',
    delirium:'#58595e',breach:'#942070',expedition:'#59651d',gems:'#366859',inventory:'#3e6253',standard:'#474a36',quad:'#626b23',tablets:'#575556'};
  const glyphs={currency:'divine',fragments:'ancient-crisis-fragment',abyss:'preserved-cranium',ritual:'omen-of-amelioration',runes:'greater-desert-rune',
    kalguuran:'warding-rune-of-symbiosis',soulcores:'soul-core-of-azcapa',idols:'owl-idol',ancient:'raven-touched-shard',
    delirium:'ancient-liquid-envy',essence:'perfect-essence-of-the-body',breach:'flesh-catalyst',expedition:'verisium',gems:'uncut-skill-gem-20',inventory:'wisdom',tablets:'breach-splinter'};
  const groupedTabs=['fragments','breach','expedition','gems',...runePages];
  const category=i=>groupedTabs.includes(i.kind)?labels[i.kind]:db.categories?.[i.id]||'Other';
  const tabColor=k=>/^#[0-9a-f]{6}$/i.test(db.tab_colors?.[k])?db.tab_colors[k]:colors[k];
  const image=id=>catalog.has(id)?'<img alt="" src="/icon/'+encodeURIComponent(id)+'">':'<span class="blank">?</span>';
  const tabIcon=k=>image(glyphs[k]);
  const tone=n=>n==null?'muted':n<0?'loss':'gain';
  const total=list=>list.reduce((sum,i)=>sum+(i.value??0),0);
  const exact=n=>n==null?'No price':num(n,7)+' div';
  const signedQty=n=>(n<0?'−':'+')+num(Math.abs(n));
  const unit=i=>i.id==='divine'&&i.price===1&&rate({id:'chaos'})>0?num(1/rate({id:'chaos'}),2)+'c':compactDiv(i.price);
  let mode='tabs',percent=false,trend=false, snapshots=[], currentId=null, currentRow=null;
  let scanFilter='loot',viewWrite=Promise.resolve();
  let sort='value',descending=true,rows=[],visible=[],tabStats={},snapshotVersion=0,posting=false;
  const off=new Set();
  const isSnapshot=()=>mode==='snapshots';
  const clearRowSelection=()=>off.clear();
  const selectable=i=>valid(i)&&!i.belowMinimum;
  const choices=()=>visible.filter(i=>!off.has(i.key)&&selectable(i));
  const controls=['#filterPanel','#morePanel','#rowMenu'];
  const dateTitle=s=>new Date(s).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'medium'});
  function relative(time) {
    if(!time) return 'No scans yet';
    const sec=Math.max(0,Math.floor((Date.now()-Date.parse(time))/1000));
    if(sec<60)return 'Synced a few seconds ago';
    const [n,label]=sec<3600?[Math.floor(sec/60),'minute']:sec<86400?[Math.floor(sec/3600),'hour']:[Math.floor(sec/86400),'day'];
    return 'Synced '+n+' '+label+(n===1?'':'s')+' ago';
  }
  function age() {
    const test=$('#dataset').value!=='live', when=dataSet().at(-1)?.when;
    $('#syncAge').textContent=test?'Test scans':relative(when);
    $('#syncAge').title=test?'Examples only':when?dateTitle(when):'Press F8 in PoE 2 for stash tabs or import an inventory screenshot';
  }
  function prettyTime(s,withSeconds=false) {
    const when=new Date(s), now=new Date();
    const day=d=>Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
    const ago=(day(now)-day(when))/86400000;
    const label=ago===0?'Today':ago===1?'Yesterday':ago>1&&ago<7?when.toLocaleDateString('en-US',{weekday:'long'}):
      when.toLocaleDateString('en-US',{month:'short',day:'numeric',year:when.getFullYear()===now.getFullYear()?undefined:'numeric'});
    return label+' at '+when.toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',second:withSeconds?'2-digit':undefined});
  }
  function dismiss() {
    controls.forEach(s=>$(s).hidden=true);
    $$('#filters,#options').forEach(b=>b.setAttribute('aria-expanded','false'));
  }
  function pop(button,panel) {
    const open=panel.hidden;
    dismiss();
    button.setAttribute('aria-expanded',String(open));
    panel.hidden=!open;
  }
  function changeView(next) {
    dismiss();
    if(next===mode) return;
    mode=next;
    trend=false;
    clearFilters();
    sort='value'; descending=true;
    if(isSnapshot()&&$('#dataset').value!=='live'){
      $('#dataset').value='live';
      selected=new Set(wholeSet());
    }
    const snap=isSnapshot();
    $('#workspace').classList.toggle('snapshotMode',snap);
    $('#showTabs').setAttribute('aria-pressed',String(!snap));
    $('#showSnapshots').setAttribute('aria-pressed',String(snap));
    for(const id of ['#tabsPane','#groupChoice','#sell','#filter option[value=pending]']) $(id).hidden=snap;
    for(const id of ['#snapshotsPane','#directionLabel','#addSnapshotItem','#strategyExport','#viewTrend']) $(id).hidden=!snap;
    $('#holdings').scrollTop=0;
    renderStash();
  }

  function editTabs() {
    modal('Edit synced tabs','<form id="tabNames"><p>Use your in-game names and colours. Labels and colours only change this dashboard.</p>'+
      [...stashOrder(),'inventory'].map(k=>'<label><span>'+labels[k]+'</span>'+
        (k==='inventory'?'<span>Inventory</span>':'<input data-tab-name="'+k+'" maxlength="48" autocomplete="off" placeholder="'+labels[k]+'" value="'+esc(db.tabs?.[k])+'">')+
        '<input type="color" aria-label="'+labels[k]+' colour" data-color="'+k+'" value="'+tabColor(k)+'"></label>').join('')+
      '<div class="spread actions"><button type="button" class="link" id="defaultColors">Reset colours</button><button type="submit" class="primary" id="saveTabs">Save changes</button></div><p class="alert" role="alert"></p></form>');
    const form=$('#tabNames');
    $('#defaultColors').onclick=()=>$$('[data-color]').forEach(el=>el.value=colors[el.dataset.color]);
    form.onsubmit=async e=>{
      e.preventDefault();
      $('#saveTabs').disabled=true;
      try {
        db.tabs=await api('tabs',Object.fromEntries($$('[data-tab-name]').map(el=>[el.dataset.tabName,el.value.trim()])));
        db.tab_colors=await api('tab-colors',Object.fromEntries($$('[data-color]').map(el=>[el.dataset.color,el.value])));
        if(form.isConnected) $('#dialog').close();
        renderStash();notify('Stash tabs updated.');
      } catch(err) {form.querySelector('.alert').textContent=err.message;form.querySelector('.primary').disabled=false;}
    };
  }
  function panelRows(panel,kind) {
    const normal=new Map(), separate=[];
    for(const item of panel.items) {
      if(!valid(item)){
        // A missing stack count does not invalidate a known unit quote.
        const price=item.id&&item.quantity==null?rate(item):null;
        separate.push({...item,kind,price,value:null,key:kind+'?'+separate.length});
        continue;
      }
      if(belowSocketMinimum(item)){
        separate.push({...item,kind,price:rate(item),value:null,belowMinimum:true,key:kind+'!'+separate.length});
        continue;
      }
      if(!normal.has(item.id)) normal.set(item.id,{...item,kind,price:rate(item),quantity:0,key:kind+'|'+item.id});
      normal.get(item.id).quantity+=item.quantity;
    }
    return [...normal.values()].map(i=>({...i,value:i.price==null?null:i.price*i.quantity})).concat(separate);
  }
  function drawTabs() {
    const loc=latest(), kinds=wholeSet(loc), test=$('#dataset').value!=='live';
    $('#all').checked=!!kinds.length&&selected.size===kinds.length;
    $('#all').indeterminate=selected.size>0&&selected.size<kinds.length;
    $('#all').disabled=!kinds.length;
    $('#selection').textContent=selected.size+' / '+kinds.length;
    $('#editTabs').hidden=false;
    $('#fix').hidden=test||!kinds.length;
    const saved=kinds.filter(k=>k!=='inventory').length;
    $('#savedStash').hidden=test||!saved;
    $('#savedStash').textContent=saved+' stash page'+(saved===1?'':'s')+' saved · F8 to update';
    $('#clearStash').hidden=test||!Object.keys(loc).some(k=>k!=='inventory');
    tabStats={}; const allRows=[];
    const newest=dataSet().at(-1)?.id;
    const pages=kinds.filter(k=>runePages.includes(k));
    const tabs=new Map(kinds.map(k=>{
      const items=panelRows(loc[k],k), n=items.filter(i=>!valid(i)).length;
      tabStats[k]={total:total(items),review:n};
      allRows.push(...items);
      const older=!test&&loc[k].scanId!==newest;
      const title=labels[k]+' · '+exact(total(items))+(loc[k].when?' · '+dateTitle(loc[k].fileModified||loc[k].when):'')+(older?' · Earlier reading':'');
      return [k,'<div class="tab'+(selected.has(k)?' enabled':'')+'" data-location="'+k+'" title="'+esc(title)+'">'+
        '<button data-only="'+k+'" aria-label="Show only '+esc(stashName(k))+'">'+tabIcon(k)+
        '<span class="tabText"><b>'+esc(stashName(k))+'</b><small>'+esc(labels[k]===stashName(k)?'':labels[k])+(n?' · '+n+' to check':'')+'</small></span>'+
        '<span class="tabAmount">'+(!items.length&&runePages.includes(k)?'Empty':compactDiv(total(items)))+'</span></button>'+
        '<input type="checkbox" data-tab="'+k+'" aria-label="Include '+esc(stashName(k))+'" '+(selected.has(k)?'checked':'')+'></div>'];
    }));
    // The parent is a selection shortcut only. Never add a sixth balance.
    const balance=pages.reduce((sum,k)=>sum+tabStats[k].total,0);
    const group='<div class="runeGroup"><button id="showRunes" title="Show all scanned RUNE pages" aria-label="Show all scanned RUNE pages">'+
      '<b>RUNE</b><span>'+pages.length+'/'+runePages.length+' scanned</span><strong>'+compactDiv(balance)+'</strong></button>'+
      runePages.map(k=>tabs.get(k)??'<div class="unscanned">'+tabIcon(k)+esc(labels[k])+'<small>Not scanned</small></div>').join('')+'</div>';
    $('#tabList').innerHTML=kinds.map(k=>k===pages[0]?group:runePages.includes(k)?'':tabs.get(k)).join('');
    for(const el of $$('#tabList .tab')) {
      const color=tabColor(el.dataset.location);
      el.style.backgroundColor=color;
      const [r,g,b]=color.slice(1).match(/../g).map(s=>parseInt(s,16)/255).map(x=>x<=.04?x/12.92:((x+.055)/1.055)**2.4);
      el.style.color=.2126*r+.7152*g+.0722*b>.18?'#131313':'#fff';
    }
    $('#sideHelp').innerHTML=(!kinds.length?'<p>Press F8 on a stash tab in PoE 2. Auto-scan and screenshot imports read inventory only.</p>':'')+
      stashOrder().filter(k=>loc[k]&&!loc[k].items).map(k=>'<div class="layoutOnly" title="'+esc(loc[k].detail)+'">'+esc(stashName(k))+' · Layout only</div>').join('')+
      (selected.has('inventory')?ignoredSummary(loc.inventory):'');
    rows=allRows.filter(i=>selected.has(i.kind));
    renderItems();
  }
  function renderStash() {
    reviewBadge();
    age();
    $('#audit').disabled=!dataSet().length&&!db.capture?.inventory_check;
    if(isSnapshot()) refreshSnapshots(); else drawTabs();
  }

  function clearFilters() {
    $('#query').value=$('#category').value=$('#minPrice').value='';
    $('#filter').value='all';$('#direction').value='any';
  }
  function matcher() {
    const query=$('#query').value.toLowerCase().trim(), filter=$('#filter').value, group=$('#category').value;
    const direction=$('#direction').value, min=Math.max(0,$('#minPrice').valueAsNumber||0);
    const count=[group,filter!=='all',direction!=='any',min].filter(Boolean).length;
    $('#filterCount').textContent=count||'';
    $('#filters').classList.toggle('active',!!count);
    return i=>(!query||i.name.toLowerCase().includes(query))&&(!group||group===category(i))&&
      (!min||Math.abs(i.value??0)>=min)&&(direction==='any'||(direction==='loss'?i.quantity<0:i.quantity>0))&&
      (filter==='all'||(filter==='pending'?!valid(i):valid(i)&&(filter==='priced'?i.price!=null:i.price==null)));
  }
  function balanceHistory(scans,matches,session=null) {
    const points=[], balances=new Map();
    const minimums=socketRates()?.minimums, socketsByPanel=new Map(), socketChanges=new Map();
    function adjust(stacks,sign) {
      for(const row of stacks) {
        const change=socketChanges.get(row.id)??{quantity:0,value:0};
        change.quantity+=sign*row.quantity;
        if(row.value!=null&&matches(row)) change.value+=sign*row.value;
        socketChanges.set(row.id,change);
      }
    }
    function value(panel,kind) {
      const items=panelRows(panel,kind);
      if(minimums) {
        const stacks=items.filter(i=>valid(i)&&minimums[i.id]>1&&!Object.hasOwn(prices,i.id)&&!off.has(kind+'|'+i.id));
        if(socketsByPanel.has(kind)) {
          adjust(socketsByPanel.get(kind),-1);
          adjust(stacks,1);
        }
        socketsByPanel.set(kind,stacks);
      }
      return total(items.filter(i=>matches(i)&&!off.has(i.key)));
    }
    const start=session ? Date.parse(session.started_at) : -Infinity;
    if(session) {
      for(const [k,p] of Object.entries(session.before)) {
        if(selected.has(k)) balances.set(k,value(p,k));
      }
      if(!balances.size) return [];
      points.push({time:start,value:[...balances.values()].reduce((a,b)=>a+b,0),growth:0});
    }
    let growth=0;
    for(const s of scans) {
      const time=Date.parse(s.when);
      if(!Number.isFinite(time)||time<=start) continue;
      let changed=false;
      for(const p of [s.tab,s.inventory]) {
        if(!p?.items||!selected.has(p.kind)||(session&&!balances.has(p.kind))) continue;
        // A failed read is not an empty panel. Keep the last usable balance.
        if(p.items.length&&!p.items.some(valid)) continue;
        const next=value(p,p.kind);
        if(balances.has(p.kind)) growth+=next-balances.get(p.kind);
        balances.set(p.kind,next);
        changed=true;
      }
      if(changed) {
        // As in wealth comparisons, splitting or depositing unchanged quantities
        // can cross the cutoff and change the visible balance without earning loot.
        let net=growth;
        for(const change of socketChanges.values()) if(!change.quantity) net-=change.value;
        points.push({time,growth:net,value:[...balances.values()].reduce((a,b)=>a+b,0)});
      }
    }
    return points;
  }

  function drawTrend(matches) {
    const snap=isSnapshot();
    $('#snapshotStats').hidden=!snap||trend;
    $('#wealthChart').hidden=snap&&!trend;
    $('#viewTrend').textContent=trend?'Show snapshot summary':'Show loot graph';
    if(snap&&!trend) return;
    let points=[],sessionPoints=null;
    if(snap) {
      let sum=0;
      for(const row of snapshots.slice().reverse()) {
        if(!row.map_loot)continue;
        sum+=total(row.items.filter(matches));
        points.push({time:Date.parse(row.when),value:sum});
      }
    } else {
      const scans=dataSet().slice().sort((a,b)=>Date.parse(a.when)-Date.parse(b.when));
      points=balanceHistory(scans,matches);
      if($('#dataset').value==='live' && activeWealth)
        sessionPoints=balanceHistory(scans,matches,activeWealth);
    }
    const query=$('#query').value.trim();
    const label=query?(visible.length&&visible.every(i=>i.id===visible[0].id)?visible[0].name:query):snap?'Loot':'Wealth';
    drawWealthChart(points.filter(p=>Number.isFinite(p.time)).sort((a,b)=>a.time-b.time),compactDiv,label,sessionPoints,snap);
    $('#wealthChart .wc-values strong').title=snap?'Cumulative loot from the displayed snapshot history':'Latest tracked value at selected rates. Fully unreadable panels keep their last readable balance.';
  }

  function breakdown(items) {
    const by=new Map();
    for(const i of items){
      if(i.value==null) continue;
      const key=category(i);
      if(!by.has(key))by.set(key,{name:key,art:i,value:0});
      const g=by.get(key);
      g.value+=i.value;
      if(Math.abs(i.value)>Math.abs(g.art.value))g.art=i;
    }
    const groups=[...by.values()].sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
    const sum=groups.reduce((s,g)=>s+Math.abs(g.value),0);
    $('#breakdownItems').innerHTML=groups.map(g=>'<button data-group-filter="'+esc(g.name)+'" title="'+
      esc(g.name+' · '+exact(g.value)+(percent?' · Share of absolute category totals':''))+'">'+image(g.art.id)+'<span>'+esc(g.name)+'</span><b class="'+
      (g.value<0?'loss':'')+'">'+(percent?num(sum?g.value*100/sum:0,1)+'%':compactDiv(g.value))+'</b></button>').join('')||
      '<p>No priced items in this selection.</p>';
  }
  function updateChoice(matches=matcher()) {
    const yes=choices(), snap=isSnapshot(), available=visible.filter(selectable);
    const totalTag=$('#selectedTotal');
    totalTag.innerHTML='Selected total <b class="'+(snap?tone(total(yes)):'')+'">'+
      (yes.length&&!yes.some(i=>i.value!=null)?'—':compactDiv(total(yes),snap))+'</b>';
    totalTag.title=exact(total(yes))+' · '+yes.length+' selected rows';
    $('#sell').disabled=!yes.some(i=>i.price>0);
    $('#strategyExport').disabled=$('#download').disabled=!yes.length;
    $('#addSnapshotItem').disabled=!currentRow;
    $('#viewTrend').disabled=!snapshots.length;
    const all=$('#checkAll');
    if(all) {
      all.disabled=!available.length; all.checked=!!yes.length&&yes.length===available.length;
      all.indeterminate=yes.length>0&&yes.length<available.length;
    }
    const missing=yes.filter(i=>i.price==null).length;
    const review=visible.filter(i=>!valid(i)).length;
    $('#stats').innerHTML='<span>'+yes.length+' of '+available.length+' items selected'+(missing?' · '+missing+' unpriced':'')+
      (review?' · '+review+' need review':'')+'</span><span>Priced subtotal · '+num(total(yes))+' div</span>';
    breakdown(yes);
    drawTrend(matches);
  }
  function renderItems() {
    const matches=matcher(), snap=isSnapshot();
    visible=rows.filter(matches);
    const field=(i,k)=>k==='kind'?stashName(i.kind):k==='value'&&i.value!=null?Math.abs(i.value):i[k];
    visible.sort((a,b)=>{
      const x=field(a,sort),y=field(b,sort);
      if(x==null||y==null)return (x==null)-(y==null)||a.name.localeCompare(b.name);
      return (descending?-1:1)*(typeof x==='string'?x.localeCompare(y):x-y)||a.name.localeCompare(b.name);
    });
    const head=(key,title)=>'<th aria-sort="'+(key===sort?descending?'descending':'ascending':'none')+'"><button data-sort="'+key+
      '" title="'+(key==='value'&&snap?'Sort by size of change':'Sort by '+title)+'">'+title+icon(key===sort?descending?'down':'up':'sort')+'</button></th>';
    const headings=(snap?'':'<th class="boxCol"><input id="checkAll" type="checkbox" aria-label="Select all visible items"></th>')+
      head('name','Name')+(snap?'':head('kind','Tab'))+head('quantity','Quantity')+head('price','Price')+head('value',snap?'Change':'Total')+
      (snap?'<th class="actCol">Actions</th>':'');
    const line=(i,n)=>{
      const ok=valid(i), text=i.name==='Unknown'&&i.review_reason?i.review_reason:i.name;
      const mark=i.id==='mark-of-silas'&&market&&!Object.hasOwn(prices,i.id)&&db.market.drops?.mark;
      const estimate=i.price===rate(i)&&(mark?
        'PoE2Economy · '+date(mark.as_of)+' · Volume '+num(mark.volume)+'. Check the exchange before selling.':
        heartQuote(i.id)!=null?heartHint:'');
      const needsCount=!ok&&i.id&&i.quantity==null;
      const unitHtml=i.price==null?(ok||needsCount?'<span class="muted">Unpriced</span>':'Review'):unit(i)+
        (estimate?'<small class="estimate" title="'+esc(estimate)+'">'+(mark&&mark.volume<5?' low volume':' est.')+'</small>':'');
      const action=ok?'focus':'correct';
      const totalCell=i.belowMinimum?
        '<td class="muted" title="Stack below 3 Chaos. Click the unit price to override.">Below 3c</td>':
        '<td title="'+(needsCount?'Confirm the stack count to include this value':exact(i.value))+'" class="'+(snap?tone(i.value):'')+'">'+compactDiv(i.value,snap)+'</td>';
      return '<tr data-index="'+n+'">'+(snap?'':'<td class="boxCol"><input type="checkbox" aria-label="Select '+esc(text)+'" data-pick="'+n+'" '+
        (!selectable(i)?'disabled':off.has(i.key)?'':'checked')+'></td>')+
        '<td><button class="itemName" data-action="'+action+'" title="'+esc(ok?'See values for '+text:'Review this tab')+'">'+
        image(i.id)+'<span>'+esc(text)+'</span></button></td>'+
        (snap?'':'<td><button class="tabCell" data-action="tab" title="'+esc(labels[i.kind])+'">'+tabIcon(i.kind)+esc(stashName(i.kind))+'</button></td>')+
        '<td class="'+(snap?tone(i.quantity):'')+'">'+(needsCount?'<button class="link" data-action="correct" title="Check stack count">Review</button>':snap?signedQty(i.quantity):num(i.quantity))+'</td>'+
        '<td title="'+esc(exact(i.price)+' per item')+'">'+(snap||i.name==='Divine Orb'?unitHtml:
        '<button class="rateCell'+(Object.hasOwn(prices,i.id)?' manual':'')+'" data-action="'+(ok?'price':'correct')+'">'+unitHtml+'</button>')+'</td>'+
        totalCell+
        (snap?'<td class="actCol"><button data-action="edit" aria-label="Edit '+esc(text)+'" title="Edit item">'+icon('pencil')+'</button>'+
          '<button data-action="remove" aria-label="Delete '+esc(text)+'" title="Delete item">'+icon('bin')+'</button></td>':'')+'</tr>';
    };
    const grouped=!snap&&$('#groupRows').checked;
    let body='';
    if(grouped){
      for(const k of wholeSet()){
        const group=visible.filter(i=>i.kind===k);
        if(!group.length)continue;
        body+='<tr class="group" data-group="'+k+'"><td colspan="6">'+esc(stashName(k))+' · '+labels[k]+' · '+compactDiv(total(group))+'</td></tr>'+
          group.map(i=>line(i,visible.indexOf(i))).join('');
      }
    } else body=visible.map(line).join('');
    const onlyPage=selected.size===1?[...selected][0]:null;
    const message=rows.length?'No items match these filters.':snap?
      currentRow?'No new loot in this reading.':'With Auto-scan on, open your stash in the hideout after a map to record your inventory.':
      !dataSet().length?'Press F8 on a stash tab in PoE 2 or drop an inventory screenshot here.':
      runePages.includes(onlyPage)?'No stacks found on the '+labels[onlyPage]+' page.':
      selected.size?'The selected tabs are empty.':'Select a tab to see items.';
    $('#holdings').innerHTML='<table aria-label="'+(snap?'Snapshot items':'Holdings')+'"><thead><tr>'+headings+
      '</tr></thead><tbody>'+(body||empty(message,6))+'</tbody></table>';
    updateChoice(matches);
    if(!snap) {
      const small=rows.filter(i=>i.belowMinimum).length;
      const unpriced=rows.filter(i=>selectable(i)&&i.price==null).length;
      const needs=rows.filter(i=>!valid(i)).length;
      const link=(key,text)=>'<button class="link" data-status="'+key+'">'+text+'</button>';
      const notes=[needs?link('pending',needs+' to review'):'',unpriced?link('unpriced',unpriced+' unpriced'):'',
        small?small+' socket '+(small===1?'stack':'stacks')+' below 3c':''].filter(Boolean);
      $('#scanNotes').innerHTML=notes.length?'Excluded from wealth · '+notes.join(' · '):'';
      $$('[data-status]').forEach(b=>b.onclick=()=>{
        const active=$('#filter').value===b.dataset.status;
        clearFilters();
        if(!active)$('#filter').value=b.dataset.status;
        renderItems();
      });
    }
  }

  function showRate(i) {
    modal('Set unit price','<form id="rateForm">'+cell(i)+'<p>Set a price in Divine Orbs per item. Leave it blank to restore the saved rate. Your override applies to this item across tabs.</p>'+
      (db.market?.sockets?.heart?.id===i.id?'<p>'+esc(heartHint)+'</p>':'')+
      (db.market?.sockets?.minimums?.[i.id]?'<p>A manual price includes stacks below the 3 Chaos minimum.</p>':'')+
      '<label>Div per item<input id="onePrice" type="number" step="any" min="0" max="1000000000000" value="'+(i.price??'')+'"></label>'+
      '<div class="line actions"><button type="button" class="link" id="clearPrice">Restore rate</button><button type="submit" class="primary">Save price</button></div></form>');
    const input=$('#onePrice');
    const commit=()=>{input.dataset.price=i.id;$('#dialog').close();changePrice(input);};
    $('#clearPrice').onclick=()=>{input.value='';commit();};
    $('#rateForm').onsubmit=e=>{e.preventDefault();commit();};
    input.select();
  }

  function splitMoney(number) {
    if(number==null)return '—';
    const chaos=rate({id:'chaos'}), v=Math.abs(number), d=Math.floor(v), c=(v-d)/chaos;
    if(!chaos||!d||c<.01)return compactDiv(number);
    return (number<0?'−':'')+num(d)+'d '+num(c,1)+'c';
  }
  function summary(s) {
    const stamp=t=>t?new Date(t).toLocaleString('en-US',{weekday:'short',hour:'numeric',minute:'2-digit',second:'2-digit'}):'—';
    const elapsed=s?.seconds!=null?s.seconds*1000:s&&s.start?Date.parse(s.when)-Date.parse(s.start):0;
    const seconds=Math.floor(elapsed/1000);
    const time=elapsed<=0?'—':seconds<1?'<1s':seconds<60?seconds+'s':
      seconds<3600?Math.floor(seconds/60)+'m '+seconds%60+'s':Math.floor(seconds/3600)+'h '+Math.floor(seconds%3600/60)+'m';
    const net=s?.inventory_div;
    const hour=net!=null&&elapsed>=1000?net*3600000/elapsed:null;
    const metricRow=(label,value,cls='')=>'<div><dt>'+label+'</dt><dd class="'+cls+'">'+esc(value)+'</dd></div>';
    const title=esc(s?.name||s?.map_name||s?.method||'Snapshot');
    $('#snapshotStats').innerHTML='<div class="summaryTop"><h2 title="'+title+'">'+title+'</h2>'+
      '<button class="trendToggle" title="Show loot graph" aria-label="Show loot graph">'+icon('chart')+'</button>'+
      '<strong title="Estimated rate over the displayed duration" class="'+tone(hour)+'">'+(hour==null?'—':compactDiv(hour,true)+'/hr')+'</strong></div>'+
      '<div class="rangeGrid"><dl>'+metricRow('Start',stamp(s?.start))+metricRow('End',stamp(s?.map_end||s?.when))+
      metricRow('Duration',time)+'</dl><dl>'+metricRow('Revenue',splitMoney(s?.revenue_div))+metricRow('Cost',splitMoney(s?.cost_div))+
      metricRow('Net',splitMoney(net),tone(net))+'</dl></div>';
    $('.trendToggle').onclick=toggleTrend;
    const details=[];
    if(s) {
      if(s.merged>1)details.push(s.merged+' snapshots merged');
      else if(s.readings?.length>1)details.push(s.readings.length+' readings combined');
      if(s.duplicate_of)details.push('<button id="linkedSnapshot" class="link">Included in another snapshot</button>');
      if(s.unlinked)details.push(({after_dump:'Stash reopened after unloading',late_repeat:'Late repeat opening',
        no_return:'Inventory saved · No matching map return in Client.txt'})[s.link_reason]||'Outside map loot');
      if(s.estimated)details.push('Estimated run · Client.txt unavailable');
      if(s.unloadedAt)details.push('After dump · '+esc(stamp(s.unloadedAt)));
      const ids=s.readings||[s.id];
      const candidates=db.scans.filter(c=>ids.includes(c.id)&&c.inventory);
      const flags=candidates.reduce((n,c)=>n+c.inventory.items.filter(checkMatch).length,0);
      if(candidates.length)details.push('<button id="reviewSnapshot" class="link">'+(flags?flags+' to check':'Review matches')+'</button>');
      else if(s.unresolved)details.push(s.unresolved+' unresolved');
      if(s.unpriced)details.push(s.unpriced+' unpriced');
      if(s.unverified)details.push('Check image scale');
      if(s.carried.length)details.push('<button id="carried" class="link">'+s.carried.length+' carried stacks excluded</button>');
      if(s.seconds!=null)details.push('In-map time');
      else if(s.start) details.push('<span title="Includes time outside the map">Timing between scans</span>');
      if(trend)details.push('<button id="backSummary" class="link">Show snapshot summary</button>');
    }
    $('#scanNotes').innerHTML=details.join(' <span>·</span> ');
    if($('#reviewSnapshot'))$('#reviewSnapshot').onclick=()=>openReview(s.readings||[s.id]);
    if($('#linkedSnapshot'))$('#linkedSnapshot').onclick=()=>revealSnapshot(s.duplicate_of);
    if($('#backSummary'))$('#backSummary').onclick=toggleTrend;
    if($('#carried'))$('#carried').onclick=()=>modal('Excluded stacks','<p>Carried quantities stayed in the same slot. Permanent exclusions apply in every slot.</p><div class="scroll"><table><thead><tr><th>Item</th><th>Quantity</th><th>Slot</th><th>Reason</th></tr></thead><tbody>'+
      s.carried.map(i=>'<tr><td>'+cell(i)+'</td><td>'+num(i.quantity)+'</td><td>'+(i.row!=null?'R'+(i.row+1)+' C'+(i.col+1):'—')+'</td><td>'+(i.permanent?'Permanent':'Carried')+'</td></tr>').join('')+'</tbody></table></div>');
  }

  function toggleTrend() {
    trend=!trend;
    summary(currentRow);
    renderItems();
    dismiss();
  }
  function chooseView(key,id=null) {
    scanFilter=key;
    currentId=id;trend=false;
    drawSnapshots();
    $('#holdings').scrollTop=0;
    $('#snapshotList .picked')?.scrollIntoView({block:'nearest'});
    viewWrite=viewWrite.then(()=>api('snapshot-view',key)).catch(()=>notify('Could not save your snapshot view.',true));
  }
  function drawSnapshots() {
    const views={all:snapshots,loot:snapshots.filter(s=>s.map_loot),changed:snapshots.filter(s=>s.changed)};
    for(const button of $$('#scanFilter button')){
      const key=button.dataset.scanView;
      button.setAttribute('aria-pressed',String(scanFilter===key));
      button.querySelector('span').textContent=num(views[key].length,0);
    }
    const list=[...views[scanFilter]];
    const latest=list[0];
    const hidden=snapshots.slice(0,latest?snapshots.indexOf(latest):snapshots.length)
      .filter(s=>s.method==='Stash open'&&!s.duplicate_of&&s.link_reason!=='after_dump');
    const more=$('#newerScans');
    more.hidden=!hidden.length;
    more.textContent='Show '+num(hidden.length)+(latest?' newer':'')+' stash opening'+(hidden.length===1?'':'s')+' →';
    more.onclick=()=>chooseView('all',hidden[0]?.id);
    currentRow=list.find(r=>r.id===currentId)||latest;
    if(!currentRow||currentRow===latest)currentId=null;
    const holder=$('#snapshotList');
    const prevScroll=holder.scrollTop;
    list.sort((a,b)=>Number(b.pinned)-Number(a.pinned));
    const minutes=new Map();
    for(const s of list) {
      const key=s.when.slice(0,16);
      minutes.set(key,(minutes.get(key)||0)+1);
    }
    holder.innerHTML=list.map(s=>{
      const time=prettyTime(s.when,minutes.get(s.when.slice(0,16))>1);
      const label=s.name||s.map_name||(s.duplicate_of?'Combined scan':s.estimated?'Estimated run':s.method);
      return '<div class="snapLine'+(s===currentRow?' picked':'')+'">'+
        '<button data-snapshot="'+esc(s.id)+'" aria-pressed="'+(s===currentRow)+'" title="'+esc(dateTitle(s.when)+' · '+s.method+' · '+exact(s.inventory_div))+'">'+
        (s.pinned?icon('pin'):'')+'<span><b>'+esc(label)+'</b><small>'+esc(time)+'</small></span>'+
        '<strong class="'+tone(s.inventory_div)+'">'+compactDiv(s.inventory_div,true)+'</strong></button>'+
        '<button class="snapMore" aria-label="Actions for '+esc(s.name||time)+'" data-more="'+esc(s.id)+'">'+icon('more')+'</button></div>';
    }).join('')||'<p class="empty">No snapshots in this view.</p>';
    holder.scrollTop=prevScroll;
    $('#latestScan').disabled=!latest;
    rows=(currentRow?.items||[]).map((i,index)=>({...i,key:index}));
    summary(currentRow);
    renderItems();
  }
  async function refreshSnapshots() {
    if(posting)return;
    const seq=++snapshotVersion;
    try{
      await priceQueue;
      const result=await api('snapshots');
      if(seq===snapshotVersion&&isSnapshot()) receive(result);
    } catch(e) {if(seq===snapshotVersion)notify('Could not refresh snapshots. '+e.message,true);}
  }
  function receive(result) {
    snapshots=result.snapshots;
    let lastDump=null;
    for(const s of snapshots) {
      if(s.method==='After dump')lastDump??=s.when;
      else {
        if(s.method==='Stash open')s.unloadedAt=lastDump;
        lastDump=null;
      }
    }
    drawSnapshots();
  }
  async function mutate(payload,select=payload.id) {
    if(posting)return;
    posting=true;
    ++snapshotVersion;
    try {
      const data=await api('snapshots',payload);
      $('#dialog').close();
      currentId=select;
      if(isSnapshot())receive(data);
      notify(({set:'Snapshot updated.',pin:'Pin updated.',merge:'Snapshots merged.',rename:'Snapshot renamed.',delete:'Snapshot deleted.'})[payload.action]);
    } catch(e){if($('#dialog').open&&$('#body .alert')) $('#body .alert').textContent=e.message; else notify(e.message,true);}
    finally{posting=false;}
  }
  function confirmAction(title,text,label,action) {
    modal(title,'<p>'+esc(text)+'</p><div class="line actions"><button id="cancelAction">Cancel</button><button id="okAction" class="primary">'+esc(label)+'</button></div><p class="alert" role="alert"></p>');
    $('#cancelAction').onclick=()=>$('#dialog').close();
    $('#okAction').onclick=action;
  }
  function snapshotMenu(btn,s) {
    const panel=$('#rowMenu'), same=!panel.hidden&&panel.dataset.id===s.id;
    dismiss(); if(same)return;
    panel.dataset.id=s.id;
    const line=(key,label,glyph)=>'<button data-action="'+key+'" '+(key==='merge'&&!s.previous_id?'disabled':'')+'>'+icon(glyph)+label+'</button>';
    panel.innerHTML=line('pin',s.pinned?'Unpin':'Pin','pin')+line('rename','Rename','pencil')+
      line('merge','Merge into previous','merge')+line('delete','Delete','bin');
    panel.hidden=false;
    const r=btn.getBoundingClientRect();
    panel.style.left=Math.max(8,Math.min(innerWidth-panel.offsetWidth-8,r.right-panel.offsetWidth))+'px';
    panel.style.top=(innerHeight-r.bottom>panel.offsetHeight+6?r.bottom:Math.max(4,r.top-panel.offsetHeight))+'px';
    panel.onclick=e=>{
      const action=e.target.closest('button')?.dataset.action;
      if(!action)return;
      const id=s.id;dismiss();
      if(action==='pin')mutate({action,id});
      if(action==='rename'){
        modal('Rename snapshot','<form id="renameForm"><p>'+esc(dateTitle(s.when))+'</p>'+
          '<input aria-label="Snapshot name" placeholder="Use date and time" maxlength="100" value="'+esc(s.name)+'">'+
          '<div class="line actions"><button class="primary">Save name</button></div><p class="alert" role="alert"></p></form>');
        $('#renameForm input').select();
        $('#renameForm').onsubmit=ev=>{ev.preventDefault();mutate({id,action,name:$('#renameForm input').value.trim()});};
      }
      if(action==='merge'){
        const previous=snapshots.find(r=>r.id===s.previous_id);
        if(previous) confirmAction('Merge into previous','Combine '+(s.name||prettyTime(s.when))+' with '+(previous.name||prettyTime(previous.when))+
          '? Both original scans stay in your scan log.','Merge',()=>mutate({id,action,previous_id:previous.id},previous.id));
      }
      if(action==='delete') confirmAction('Delete snapshot','Remove '+(s.name||prettyTime(s.when))+' and its edits? The original scan stays in your scan log.','Delete',()=>mutate({id,action},null));
    };
    panel.querySelector('button').focus({preventScroll:true});
  }

  function editItem(index=-1) {
    const s=currentRow, item=s.items[index];
    const items=s.items.map(({id,name,quantity,price})=>({id,name,quantity,price}));
    modal(item?'Edit item':'Add item','<form id="itemForm">'+
      '<p>Use a positive quantity for loot or a negative quantity for costs. Changes apply only to this snapshot.</p>'+
      '<label>Item name<input aria-label="Item name" id="snapName" list="catalog" maxlength="160" required autocomplete="off" placeholder="Search catalogue or enter a name" value="'+esc(item?.name)+'"></label>'+
      '<div class="line"><label>Quantity<input type="number" step="1" required id="snapQuantity" value="'+(item?.quantity??1)+'"></label>'+
      '<label>Price in div per item<input type="number" min="0" max="1000000000000" step="any" id="snapPrice" placeholder="Unpriced" value="'+(item?.price??'')+'"></label></div>'+
      '<p class="alert" role="alert"></p><div class="line actions"><button class="primary">'+(item?'Save item':'Add item')+'</button></div></form>');
    const name=$('#snapName'), price=$('#snapPrice'), qty=$('#snapQuantity');
    const lookup=()=>db.catalog.find(i=>i.name.toLowerCase()===name.value.trim().toLowerCase());
    name.oninput=()=>{const match=lookup();price.value=match?(rate(match)??''):'';};
    $('#itemForm').onsubmit=e=>{
      e.preventDefault();
      if(!name.value.trim()||!Number.isSafeInteger(qty.valueAsNumber)||!qty.valueAsNumber){
        $('#body .alert').textContent='Enter an item name and a nonzero whole quantity.'; return;
      }
      const entry=item?.name===name.value.trim()?item:lookup();
      const id=entry?.id||'manual-'+name.value.trim().toLowerCase();
      items[item?index:items.length]={name:entry?.name||name.value.trim(),id,quantity:qty.valueAsNumber,price:price.value===''?null:price.valueAsNumber};
      clearFilters();
      mutate({action:'set',id:s.id,items});
    };
  }
  function solo(k) {
    selected=new Set([k]);clearRowSelection();drawTabs();
  }
  function toggleAllRows(on) {
    for(const i of visible) if(selectable(i)) on?off.delete(i.key):off.add(i.key);
    $$('#holdings input[data-pick]:enabled').forEach(el=>el.checked=on);
    updateChoice();
  }
  function wireDashboard() {
    if(['all','changed'].includes(db.preferences?.snapshot_view))scanFilter=db.preferences.snapshot_view;
    $$('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
    document.body.insertAdjacentHTML('beforeend','<div id="rowMenu" class="popover" hidden></div>');
    const categories=new Set([...Object.values(db.categories),...groupedTabs.map(k=>labels[k]),'Other']);
    $('#category').append(...[...categories].sort().map(k=>new Option(k,k)));
    $('#viewTrend').hidden=$('#directionLabel').hidden=true;
    $('#showTabs').onclick=()=>changeView('tabs');
    $('#showSnapshots').onclick=()=>changeView('snapshots');
    $('#goSnapshots').onclick=()=>{navigate('stash');changeView('snapshots');};
    $('#dataset').onchange=()=>{
      if(isSnapshot()&&$('#dataset').value!=='live') changeView('tabs');
      clearFilters();selectAll();
    };
    $('#editTabs').onclick=editTabs;
    $('#fix').onclick=()=>{
      modal('Review a tab','<p>Correct your latest reading for a panel. Saved Farming runs stay unchanged.</p><div class="line">'+
        wholeSet().map(k=>'<button data-correct="'+k+'">'+esc(labels[k])+' · '+tabStats[k].review+' to check</button>').join('')+'</div>');
      $$('[data-correct]').forEach(b=>b.onclick=()=>reviewTab(b.dataset.correct));
    };
    $('#all').onchange=e=>{if(e.target.checked)selectAll();else{selected.clear();clearRowSelection();drawTabs();}};
    $('#tabList').onchange=e=>{
      const k=e.target.dataset.tab;
      if(e.target.checked)selected.add(k);else selected.delete(k);
      drawTabs();
    };
    $('#tabList').onclick=e=>{
      if(e.target.closest('#showRunes')){
        selected=new Set(wholeSet().filter(k=>runePages.includes(k)));
        clearRowSelection();drawTabs();return;
      }
      const btn=e.target.closest('[data-only]');if(btn)solo(btn.dataset.only);
    };
    $('#audit').onclick=log;
    $('#filters').onclick=()=>pop($('#filters'),$('#filterPanel'));
    $('#options').onclick=()=>pop($('#options'),$('#morePanel'));
    $('#doneFilters').onclick=dismiss;
    $('#resetFilters').onclick=()=>{clearFilters();$('#groupRows').checked=false;renderItems();};
    $('#morePanel').addEventListener('click',e=>{if(e.target.closest('button'))dismiss();});
    document.addEventListener('click',e=>{
      if(!e.target.closest('.popover,.popWrap,.snapMore')) dismiss();
    });
    document.addEventListener('keydown',e=>{if(e.key==='Escape')dismiss();});
    window.addEventListener('resize',()=>$('#rowMenu').hidden=true);
    window.addEventListener('scroll',e=>{if(e.target!==$('#rowMenu'))$('#rowMenu').hidden=true;},true);
    $('#query').oninput=$('#minPrice').oninput=renderItems;
    for(const key of ['#filter','#category','#direction','#groupRows']) $(key).onchange=renderItems;
    $('#breakdownItems').onclick=e=>{
      const b=e.target.closest('[data-group-filter]');
      if(b) {$('#category').value=$('#category').value===b.dataset.groupFilter?'':b.dataset.groupFilter;renderItems();}
    };
    $('#divines').onclick=$('#percent').onclick=e=>{
      percent=e.currentTarget.id==='percent';
      $('#divines').setAttribute('aria-pressed',String(!percent));$('#percent').setAttribute('aria-pressed',String(percent));
      breakdown(choices());
    };
    $('#viewTrend').onclick=toggleTrend;
    $('#holdings').onchange=e=>{
      if(e.target.id==='checkAll')toggleAllRows(e.target.checked);
      if(e.target.dataset.pick!=null){
        const i=visible[Number(e.target.dataset.pick)];
        e.target.checked?off.delete(i.key):off.add(i.key);
        updateChoice();
      }
    };
    $('#holdings').onclick=e=>{
      const btn=e.target.closest('button');
      if(!btn)return;
      const key=btn.dataset.sort;
      if(key){
        descending=key===sort?!descending:['quantity','value','price'].includes(key);
        sort=key;renderItems();return;
      }
      const i=visible[Number(btn.closest('tr').dataset.index)];
      switch(btn.dataset.action) {
        case 'price':showRate(i);break;
        case 'correct':if($('#dataset').value==='live')reviewTab(i.kind);else notify('Examples are read-only.'); break;
        case 'tab':solo(i.kind);break;
        case 'focus':
          $('#query').value=$('#query').value===i.name?'':i.name;
          if(isSnapshot()){trend=!!$('#query').value;summary(currentRow);}
          renderItems();break;
        case 'edit':editItem(i.key);break;
        case 'remove':{
          const s=currentRow;
          confirmAction('Delete item','Remove '+i.name+' from this snapshot? The original scan stays intact.','Delete',()=>
            mutate({action:'set',id:s.id,items:s.items.filter((_,n)=>n!==i.key)})); break;
        }
      }
    };
    $('#snapshotList').onclick=e=>{
      const menu=e.target.closest('[data-more]'), pick=e.target.closest('[data-snapshot]');
      if(menu)snapshotMenu(menu,snapshots.find(r=>r.id===menu.dataset.more));
      if(pick){
        currentId=pick.dataset.snapshot;trend=false;
        drawSnapshots();$('#holdings').scrollTop=0;
      }
    };
    $('#scanFilter').onclick=e=>{
      const button=e.target.closest('[data-scan-view]');
      if(button)chooseView(button.dataset.scanView);
    };
    $('#latestScan').onclick=()=>{
      currentId=null;trend=false;drawSnapshots();
      $('#snapshotList .picked')?.scrollIntoView({block:'nearest'});
    };
    $('#addSnapshotItem').onclick=()=>editItem();
    $('#strategyExport').onclick=()=>openStrategy(currentRow,choices());
    $('#sell').onclick=()=>openSale(choices(),$('#dataset').value!=='live');
    $('#download').onclick=()=>downloadItemsCsv(choices(),isSnapshot()?'Atlas Ledger snapshot.csv':'Atlas Ledger holdings.csv');
    $('#refresh').onclick=async()=>{
      setRefreshing(true);
      try{
        await priceQueue;
        const previous=db.scans;
        const fresh=await api('boot'), all=$('#all').checked||!wholeSet().length;
        if(previous!==db.scans)return;
        for(const k of ['tabs','scans','market','tab_colors','preferences'])db[k]=fresh[k];
        prices=Object.assign(Object.create(null),fresh.prices);
        market=!!db.market&&(db.preferences?.market??true);
        marketControls();
        selected=new Set(wholeSet().filter(k=>all||selected.has(k)));
        renderStash();
        notify('Done · Refreshed local readings.');
      }catch(err){notify(err.message,true);}
      finally{setRefreshing(false);}
    };
    setInterval(age,30000);
  }
  async function revealSnapshot(id) {
    currentId=id;trend=false;clearFilters();
    if(scanFilter==='changed')scanFilter='loot';
    navigate('stash');changeView('snapshots');
    await refreshSnapshots();
    $('#snapshotList .picked')?.scrollIntoView({block:'nearest'});
  }
  return {wireDashboard,renderStash,clearRowSelection,revealSnapshot};
})();
