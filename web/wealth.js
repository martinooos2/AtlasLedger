'use strict';

// Keep sessions independent of the selected sample, displayed stash filters
// and the manual Farming comparison. The server owns the opening snapshot.
let activeWealth = null;
const refreshWealth = (() => {
  let version=0, posting=false;
  const tone=x=>x>0?'good':x<0?'bad':'';
  const change=x=>x==null?'—':'<b class="'+tone(x)+'">'+signed(x)+' <small>div</small></b>';
  const balance=x=>x==null?'—':amount(x);
  const locations=(kinds,names)=>kinds.map(k=>esc(names?.[k]||labels[k]||k)).join(' · ');
  const noClosingScan=r=>r.stale.length===Object.keys(r.before).length;
  const flag=r=>r.change_partial?' <small class="warn">'+(noClosingScan(r)?'No closing scan':'Partial')+'</small>':'';
  const clock=r=>r.minutes<1?'&lt;1 min':num(r.minutes,1)+' min';

  function perHour(r) {
    if (r.minutes < 1 || r.change_div == null) return '—';
    return change(r.change_div * 60 / r.minutes);
  }

  function summary(r,live) {
    const warnings=[], openingOnly=noClosingScan(r);
    if(openingOnly) warnings.push(live?'Rescan at least one starting location to measure a change, or save just the starting balance and duration.':
      'No starting location was scanned again. Wealth change and hourly rate are unavailable.');
    else if(r.stale.length) warnings.push((live?'Rescan for a full comparison':'Unrefreshed')+' · '+locations(r.stale,r.tabs));
    if(r.new_tabs.length) warnings.push('No starting scan, omitted · '+locations(r.new_tabs,r.tabs));
    if(r.unverified.length) warnings.push('Unverified · '+locations(r.unverified,r.tabs));
    if(r.unresolved_before || r.unresolved_after)
      warnings.push('Unresolved stacks omitted · '+r.unresolved_before+' before'+(openingOnly?'':', '+r.unresolved_after+' after'));
    if(r.before_unpriced || r.after_unpriced)
      warnings.push('Items without prices · '+r.before_unpriced+' before'+(openingOnly?'':', '+r.after_unpriced+' after, '+r.change_unpriced+' changed'));
    const rows=r.items.filter(i=>i.delta).sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
    const header='<div class="totals wealthStats">'+metric('Starting value',amount(r.before_div))+
      metric(live?'Current value':'Ending value',openingOnly?'—':balance(r.after_div))+
      metric('Wealth change',openingOnly?'—':signed(r.change_div)+' <small>div</small>',openingOnly?'':tone(r.change_div))+
      metric('Avg / hour',openingOnly?'—':perHour(r))+metric('Duration',clock(r))+'</div>'+
      '<p class="wealthInfo">'+esc(date(r.started_at))+(live?'':' – '+esc(date(r.saved_at)))+
      ' &nbsp;·&nbsp; '+locations(Object.keys(r.before),r.tabs)+'</p>'+
      warnings.map(w=>'<p class="warn">'+w+'</p>').join('');
    const prices='<p class="hint">Prices · '+esc(r.price_source)+'</p>';
    if(openingOnly) return header+prices;
    return header+'<div class="scroll"><table><thead><tr><th>Changed item</th><th>Before</th><th>After</th><th>Quantity change</th><th>Div / item</th><th>Value change</th></tr></thead><tbody>'+
      (rows.map(i=>'<tr><td>'+cell(i)+'</td><td>'+num(i.before)+'</td><td>'+num(i.after)+
        '</td><td class="'+tone(i.delta)+'">'+signed(i.delta)+'</td><td>'+num(i.price)+'</td><td>'+
        (i.value==null?'<span class="warn">Unpriced</span>':change(i.value))+'</td></tr>').join('')||
        empty('No changes in tracked quantities.',6))+'</tbody></table></div>'+prices;
  }

  function finish(r) {
    if(posting) return;
    const payload={action:'finish',id:r.id};
    if(!r.stale.length) return request(payload);
    const openingOnly=noClosingScan(r);
    const message=openingOnly?
      'No starting location has a new scan. Save the starting balance and duration without a wealth change or hourly rate?':
      'Unscanned locations will keep their starting balances. Transfers can make the gain or loss inaccurate. You can keep the session open and rescan first.';
    modal(openingOnly?'Save without a closing scan?':'Save a partial session?',
      '<p>'+message+'</p>'+
      (openingOnly?'':'<p class="warn">Unrefreshed · '+locations(r.stale,r.tabs)+'</p>')+
      '<div class="line actions"><button id="keepWealth">Keep running</button>'+
      '<button class="primary" id="confirmWealthEnd">Save &amp; end</button></div>');
    $('#keepWealth').onclick=()=>$('#dialog').close();
    $('#confirmWealthEnd').onclick=()=>{
      $('#dialog').close();
      request({...payload,[openingOnly?'allow_no_scan':'allow_partial']:true});
    };
  }

  function draw({available,active:r,sessions}) {
    activeWealth = r;
    $('#wealthSetup').hidden=!!r;
    $('#wealthLive').hidden=!r;
    $('#wealthStart').disabled=!available.length;
    $('#wealthPanels').textContent=available.length?
      'Included · '+available.map(k=>db.tabs[k]||labels[k]||k).join(' · '):
      'No personal scans yet. Open the stash with Auto-scan enabled or import a screenshot.';
    if(r) {
      $('#wealthLive').innerHTML='<div class="line spread"><h2>'+esc(r.name)+flag(r)+'</h2>'+
        '<div class="line"><button id="wealthCancel">Discard</button>'+
        '<button class="primary" id="wealthEnd">Save &amp; end session</button></div></div>'+summary(r,true);
      $('#wealthEnd').onclick=()=>finish(r);
      $('#wealthCancel').onclick=()=>{
        if(confirm('Discard this session? Your scans and saved sessions will stay intact.'))
          request({action:'cancel',id:r.id});
      };
    } else $('#wealthLive').replaceChildren();
    $('#wealthList').innerHTML='<table><thead><tr><th>Session</th><th>Saved</th><th>Duration</th><th>Start</th><th>End</th><th>Wealth change</th><th>Avg / hour</th><th></th></tr></thead><tbody>'+
      (sessions.map((s,i)=>'<tr><td>'+esc(s.name)+flag(s)+'</td><td>'+esc(date(s.saved_at))+'</td><td>'+clock(s)+
        '</td><td>'+amount(s.before_div)+'</td><td>'+balance(s.after_div)+'</td><td>'+change(s.change_div)+'</td><td>'+perHour(s)+
        '</td><td><button class="link" data-wealth-detail="'+i+'">Details ↗</button></td></tr>').join('')||
        empty('Saved sessions will appear here with their gains and losses.',8))+'</tbody></table>';
    $$('[data-wealth-detail]').forEach(button=>button.onclick=()=>{
      const record=sessions[Number(button.dataset.wealthDetail)];
      modal(record.name,summary(record,false));
    });
  }

  async function request(payload) {
    if(posting) return;
    const order=++version;
    posting=!!payload;
    try {
      await priceQueue;
      const state=await api('wealth',payload);
      if(order!==version) return;
      draw(state);
      if(payload?.action==='start') $('#wealthName').value='';
      if(payload?.action==='finish') notify('Session saved. You can start a new one.');
      if(payload && !state.active && current()==='history') $('#wealthName').focus();
    } catch(e) {
      if(order===version) notify('Could not update sessions. '+e.message,true);
    } finally {if(payload) posting=false;}
  }
  $('#wealthStart').onclick=()=>request({action:'start',name:$('#wealthName').value.trim()});
  $('#wealthName').onkeydown=e=>{if(e.key==='Enter') $('#wealthStart').click();};
  window.addEventListener('focus',()=>{
    if(db && current()==='history' && !$('#dialog').open) request();
  });
  // Restore a running session when the app opens directly on Stash.
  window.addEventListener('load',async ()=>{
    const order=version;
    try {
      const state=await api('wealth');
      if(version!==order) return;
      activeWealth=state.active;
      if(activeWealth && db && current()==='stash') renderStash();
    } catch { /* Sessions can still be refreshed from History. */ }
  });
  return ()=>request();
})();
