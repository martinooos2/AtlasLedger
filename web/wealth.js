'use strict';

// Keep sessions independent of the selected sample, displayed stash filters
// and the manual Farming comparison. The server owns the opening snapshot.
let activeWealth = null;
const refreshWealth = (() => {
  let version=0, posting=false;
  const tone=x=>x>0?'good':x<0?'bad':'';
  const change=x=>'<b class="'+tone(x)+'">'+signed(x)+' <small>div</small></b>';
  const locations=(kinds,names)=>kinds.map(k=>esc(names?.[k]||labels[k]||k)).join(' · ');
  const flag=r=>r.change_partial?' <small class="warn">Partial</small>':'';
  const clock=r=>r.minutes<1?'&lt;1 min':num(r.minutes,1)+' min';

  function perHour(r) {
    if (r.minutes < 1 || r.change_div == null) return '—';
    return change(r.change_div * 60 / r.minutes);
  }

  function summary(r,live) {
    const warnings=[];
    if(r.stale.length) warnings.push((live?'Scan again':'Unrefreshed')+' · '+locations(r.stale,r.tabs));
    if(r.new_tabs.length) warnings.push('No starting scan, omitted · '+locations(r.new_tabs,r.tabs));
    if(r.unverified.length) warnings.push('Unverified · '+locations(r.unverified,r.tabs));
    if(r.unresolved_before || r.unresolved_after)
      warnings.push('Unresolved stacks omitted · '+r.unresolved_before+' before, '+r.unresolved_after+' after');
    if(r.before_unpriced || r.after_unpriced)
      warnings.push('Items without prices · '+r.before_unpriced+' before, '+r.after_unpriced+' after, '+r.change_unpriced+' changed');
    const rows=r.items.filter(i=>i.delta).sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
    return '<div class="totals wealthStats">'+metric('Starting value',amount(r.before_div))+
      metric(live?'Current value':'Ending value',amount(r.after_div))+
      metric('Wealth change',signed(r.change_div)+' <small>div</small>',tone(r.change_div))+
      metric('Avg / hour',perHour(r))+metric('Duration',clock(r))+'</div>'+
      '<p class="wealthInfo">'+esc(date(r.started_at))+(live?'':' – '+esc(date(r.saved_at)))+
      ' &nbsp;·&nbsp; '+locations(Object.keys(r.before),r.tabs)+'</p>'+
      warnings.map(w=>'<p class="warn">'+w+'</p>').join('')+
      '<div class="scroll"><table><thead><tr><th>Changed item</th><th>Before</th><th>After</th><th>Quantity change</th><th>Div / item</th><th>Value change</th></tr></thead><tbody>'+
      (rows.map(i=>'<tr><td>'+cell(i)+'</td><td>'+num(i.before)+'</td><td>'+num(i.after)+
        '</td><td class="'+tone(i.delta)+'">'+signed(i.delta)+'</td><td>'+num(i.price)+'</td><td>'+
        (i.value==null?'<span class="warn">Unpriced</span>':change(i.value))+'</td></tr>').join('')||
        empty('No changes in tracked quantities.',6))+'</tbody></table></div>'+
      '<p class="hint">Prices · '+esc(r.price_source)+'</p>';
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
      const stale=r.stale.length>0, unchanged=r.stale.length===Object.keys(r.before).length;
      $('#wealthLive').innerHTML='<div class="line spread"><h2>'+esc(r.name)+flag(r)+'</h2>'+
        '<div class="line"><button id="wealthCancel">Discard</button><button class="primary" id="wealthEnd" '+
        (stale?'disabled':'')+'>Save session</button></div></div>'+
        summary(r,true)+(unchanged?'<p class="hint">Take a new scan to save this session.</p>':
        stale?'<label class="line hint"><input type="checkbox" id="allowStale">Save a partial comparison using the last readings for unrefreshed tabs</label>':'');
      const allow=$('#allowStale');
      if(allow) allow.onchange=()=>$('#wealthEnd').disabled=!allow.checked;
      $('#wealthEnd').onclick=()=>request({action:'finish',id:r.id,allow_partial:!!allow?.checked});
      $('#wealthCancel').onclick=()=>{
        if(confirm('Discard this session? Your scans and saved sessions will stay intact.'))
          request({action:'cancel',id:r.id});
      };
    } else $('#wealthLive').replaceChildren();
    $('#wealthList').innerHTML='<table><thead><tr><th>Session</th><th>Saved</th><th>Duration</th><th>Start</th><th>End</th><th>Wealth change</th><th>Avg / hour</th><th></th></tr></thead><tbody>'+
      (sessions.map((s,i)=>'<tr><td>'+esc(s.name)+flag(s)+'</td><td>'+esc(date(s.saved_at))+'</td><td>'+clock(s)+
        '</td><td>'+amount(s.before_div)+'</td><td>'+amount(s.after_div)+'</td><td>'+change(s.change_div)+'</td><td>'+perHour(s)+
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
      if(payload?.action==='finish') notify('Wealth session saved.');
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
