'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const escapeMap = {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => escapeMap[c]);
const num = (x, decimals=4) => x == null ? '—' : x.toLocaleString('en-US',{maximumFractionDigits:decimals});
const date = s => new Date(s).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
const amount = x => num(x) + ' <small>div</small>';
const signed = n => (n>0?'+':'')+num(n);
const runeNames = {runes:'Runes',kalguuran:'Kalguuran Runes',soulcores:'Soul Cores',idols:'Idols',ancient:'Ancient Augments'};
const runePages = Object.keys(runeNames);
const labels = {inventory:'Inventory',currency:'Currency',fragments:'Fragments',abyss:'Abyss',delirium:'Delirium',ritual:'Ritual',...runeNames,essence:'Essence',breach:'Breach',expedition:'Expedition',gems:'GEM',tablets:'Tablets',quad:'Quad',standard:'Standard'};
const token = $('meta[name=atlas]').content;
let db, prices, catalog, selected = new Set(), toastTimeout;
let pair = [null,null], excluded=new Set(), saving=false, saved=false, busy=0, previewSeq=0, timer, startTime, importBusy=false;
const valid = r => r.id && !r.pending && r.quantity != null;
const pending = panel => panel.items.filter(r=>!valid(r)).length;
let market=false;
const crops=new Map();
const heartHint='poe.ninja lists a general Heart of the Well price. The unidentified value is an estimate.';
function heartQuote(id) {
  const ref=market&&db.market?.sockets?.heart;
  return ref&&ref.id===id&&!Object.hasOwn(prices,id)?ref.chaos:null;
}
const chaosRate = () => prices.chaos??(market?db.market.rates.chaos:null);
const socketRates = () => market&&chaosRate()>0?db.market.sockets:null;
// Test the physical stack before combining identical IDs in any view.
function belowSocketMinimum(item) {
  const minimum=socketRates()?.minimums?.[item.id];
  return minimum>0 && item.quantity<minimum && !Object.hasOwn(prices,item.id);
}
function rate(r) {
  if(r.name==='Divine Orb') return 1;
  if(Object.hasOwn(prices,r.id)) return prices[r.id];
  const quote=heartQuote(r.id)??(market?db.market.sockets?.chaos?.[r.id]:null);
  if(quote!=null) {
    const chaos=chaosRate();
    return chaos>0?quote*chaos:null;
  }
  return market?db.market.rates[r.id]??null:null;
}
function marketLabel() {
  if (!db.market) return 'Manual';
  const stamp = time => time?.replace('T',' ').replace(/(:00)?Z$/,' UTC');
  const {provider,title,as_of,forgemarks_as_of:forge,sockets}=db.market;
  const tabs=['abyss','fragments','expedition','essence'].filter(k=>db.market[k]).map(k=>{
    const name=k==='fragments'&&db.market.breach?'Fragments + Breach':labels[k];
    return name+' · poe.ninja · '+stamp(db.market[k].as_of);
  });
  const drops=db.market.drops;
  if(db.market.bundled_as_of)tabs.push('Bundled fallback · '+stamp(db.market.bundled_as_of));
  if(drops)tabs.push('GEM + Conquerors · poe.ninja · '+stamp(drops.as_of));
  if(drops?.mark)tabs.push('Mark of Silas · PoE2Economy · '+stamp(drops.mark.as_of));
  const jewel=sockets?.heart&&'Heart of the Well est. '+num(sockets.heart.chaos,2)+'c · '+stamp(sockets.heart.as_of);
  if(sockets && provider===sockets.provider && as_of===sockets.as_of && !forge)
    return [provider,title||sockets.league,stamp(as_of),'Sockets ≥3c per stack',jewel,...tabs].filter(Boolean).join(' · ');
  const socketLabel=sockets && ['Sockets',sockets.provider,stamp(sockets.as_of),'3c minimum per stack'].filter(Boolean).join(' · ');
  return [provider,title||sockets?.league,stamp(as_of),forge&&'Forgemarks '+stamp(forge),socketLabel,jewel,...tabs].filter(Boolean).join(' · ');
}
function setRefreshing(disabled) {
  for(const button of $$('#refresh,#refreshSockets,#refreshAbyss,#refreshDrops,#refreshFragments,#refreshExpedition,#refreshEssence'))button.disabled=disabled;
}
async function refreshPrices(button,key,endpoint) {
  const label=button.textContent, name=key==='drops'?'GEM + Conquerors':key==='fragments'?'Fragments + Breach':labels[key]||'socket and jewel';
  setRefreshing(true);
  button.textContent='Refreshing prices…';
  notify('Checking '+name+' prices…');
  try {
    const updated=await api(endpoint,{action:'refresh'});
    // Keep an explicit opt-out, including when there was no previous price list.
    if(!db.market) market=db.preferences?.market??true;
    db.market=updated;
    marketControls();
    renderStash();
    if(current()==='farm') recalc();
    if(current()==='history') {refreshWealth(); refreshActivity();}
    const hint=market?'':' Turn on Use saved prices to apply them.';
    if(key==='drops') {
      const drops=updated.drops;
      const warning=drops.mark_unavailable?' Mark of Silas unavailable. Any earlier estimate was kept.':'';
      notify(num(drops.count)+' GEM + Conquerors prices · '+date(drops.as_of)+warning+hint);
      return;
    }
    if(key!=='sockets') {
      const groups=key==='fragments'&&updated.breach?['fragments','breach']:[key];
      const counts=groups.map(k=>labels[k]+' '+num(updated[k].count)).join(' · ');
      notify('Prices · '+counts+' · '+date(updated[key].as_of)+hint);
      return;
    }
    const count=Object.keys(updated.sockets.chaos).length;
    const jewel=updated.sockets.heart_unavailable?' Heart of the Well estimate unavailable. Any previous quote was kept.':
      updated.sockets.heart?' Heart of the Well est. '+num(updated.sockets.heart.chaos,2)+'c.':'';
    notify('Updated '+num(count)+' socket prices.'+jewel+hint);
  } catch(error) {
    notify('Could not refresh prices. '+error.message,true);
  } finally {
    setRefreshing(false);
    button.textContent=label;
  }
}
function marketControls(){
  if(!db.market) return;
  for (const div of $$('.market')) {
    div.hidden=false;
    div.innerHTML='<label><input type="checkbox" '+(market?'checked':'')+'><span><strong>Use saved prices</strong> · '+esc(marketLabel())+' · Manual overrides take priority</span></label>';
    div.querySelector('input').onchange=async e=>{
      market=e.target.checked;
      marketControls();
      try{await api('market',market);}catch(err){market=!market;marketControls();notify(err.message,true);}
      if(current()==='farm')recalc();else renderStash();
    };
  }
}
const metric = (label,value,cls='') => '<div class="metric"><span>'+esc(label)+'</span><b class="'+cls+'">'+value+'</b></div>';
const empty = (s,n=7) => '<tr><td class="empty" colspan="'+n+'">'+esc(s)+'</td></tr>';
const cell = i => '<div class="cell">'+(catalog.has(i.id) ? '<img alt="" src="/icon/'+encodeURIComponent(i.id)+'">' : '<span class="blank">?</span>')+esc(i.name==='Unknown' && i.review_reason ? i.review_reason : i.name)+'</div>';
function priceInput(i) {
  if(i.name==='Divine Orb') return '1';
  const value=rate(i), custom=Object.hasOwn(prices,i.id);
  const hint=custom?'Manual override':
    value==null?'Set unit price':marketLabel();
  return '<input type="number" step="any" min="0" max="1000000000000" placeholder="Set rate" class="'+(custom?'editprice':'')+
    '" title="'+esc(hint)+'" aria-label="'+esc(i.name)+' div per item" data-price="'+esc(i.id)+'" value="'+
    (value==null?'':Number(value.toPrecision(6)))+'">';
}
const dataSet = () => ({live:db.scans, test:db.calibration, ...db.map_tests})[$('#dataset').value];
const mapSamples = () => Object.values(db.map_tests).flat();
const current = () => $('.page:not([hidden])').id;
function notify(msg,error=false) {
  clearTimeout(toastTimeout);
  $('#toast').textContent=msg; $('#toast').hidden=false; $('#toast').className=error?'bad':'';
  toastTimeout=setTimeout(()=>$('#toast').hidden=true,error?7000:3500);
}
async function api(url,body) {
  const options = {headers:{'X-Atlas':token}};
  if(body!==undefined) {
    options.method='POST';
    options.body=body instanceof Blob?body:JSON.stringify(body);
    options.headers['Content-Type']=body instanceof Blob?'application/octet-stream':'application/json';
    if(url==='import' && body instanceof File && body.lastModified>0) options.headers['X-Atlas-Modified']=String(body.lastModified);
  }
  const resp=await fetch('/api/'+url,options);
  const data=await resp.json();
  if(!resp.ok) throw new Error(data.error||'Local server unavailable.');
  return data;
}
function modal(title,html) {
  $('#dtitle').textContent=title;
  $('#body').innerHTML=html;
  $('#dialog').showModal(); $('#dialog').scrollTop=0;
}
function navigate(id) {
  $$('.page').forEach(el=>el.hidden=el.id!==id);
  $$('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===id));
  if (id==='stash') renderStash();
  if (id==='farm') {renderPair(); recalc();}
  if (id==='history') {history(); refreshWealth(); refreshActivity();}
  window.scrollTo(0,0);
}
function latestCaptures(scans) {
  const loc={};
  for (const scan of scans) {
    const tab=scan.tab;
    if (tab?.kind && tab.kind!=='unknown' && tab.kind!=='inventory' &&
        (tab.items || !loc[tab.kind]?.tab.items)) loc[tab.kind]=scan;
    // Stash-only scans leave the most recent inventory intact, even when empty.
    if (Array.isArray(scan.inventory?.items)) loc.inventory=scan;
  }
  return loc;
}
function retainedScans(scans) {
  if (scans.length<=100) return scans;
  // Match LocalData.append even while a multi-file import is in progress.
  const pinned=new Set(Object.values(latestCaptures(scans)));
  const inventory=scans.filter(s=>Array.isArray(s.inventory?.items)).slice(-100);
  for(const s of inventory) pinned.add(s);
  return scans.filter((s,i)=>pinned.has(s)||i>=scans.length-100);
}
function latest() {
  const loc={};
  for (const [kind,scan] of Object.entries(latestCaptures(dataSet()))) {
    loc[kind]={...(kind==='inventory'?scan.inventory:scan.tab),scanId:scan.id,when:scan.when,fileModified:scan.file_modified};
  }
  return loc;
}
function ignoredSummary(panel) {
  if (!panel?.ignored?.length) return '';
  const counts=new Map();
  for(const item of panel.ignored) counts.set(item.name,(counts.get(item.name)||0)+1);
  return '<details class="ignored"><summary>'+panel.ignored.length+' excluded from pricing</summary><ul>'+
    [...counts].map(([name,n])=>'<li>'+esc(name)+(n>1?' × '+n:'')+'</li>').join('')+'</ul></details>';
}
function stashOrder() {
  const keys=new Set([...Object.keys(db.tabs||{}),...Object.keys(labels)]);
  return [...keys].filter(k=>k!=='inventory'&&Object.hasOwn(labels,k));
}
function stashName(k) {
  return db.tabs?.[k]||labels[k];
}
function wholeSet(loc=latest()) {
  return [...stashOrder(),'inventory'].filter(k=>Array.isArray(loc[k]?.items));
}
function selectAll() {
  selected=new Set(wholeSet());
  clearRowSelection();
  renderStash();
}
async function importFiles(input,watching=false) {
  const files=Array.from(input);
  if (!files.length||importBusy) return;
  importBusy=true;
  const button=$('#import'), errors=[], allActive=$('#all').checked||!wholeSet().length;
  button.disabled=true;
  for (const [index,file] of files.entries()) {
    button.textContent='Importing '+(index+1)+' / '+files.length;
    try {
      if(file.size>33554432) throw new Error('Use files under 32 MiB.');
      const capture=await api('import',file);
      db.scans=retainedScans([...db.scans,capture]);
      try{
        const bitmap=await createImageBitmap(file,{imageOrientation:'none'});
        for(const panel of [capture.inventory,capture.tab]) {
          if(!panel?.items)continue;
          const canvas=document.createElement('canvas');
          drawCrop(canvas,bitmap,panel.rect);
          crops.set(panel.kind,{canvas,id:capture.id});
        }
        bitmap.close();
      }catch{ /* The structured reading is still available. */ }
    } catch (e) {errors.push(e.message);}
  }
  if (errors.length<files.length) {
    const alreadyLive=$('#dataset').value==='live' && db.scans.length>files.length-errors.length;
    $('#dataset').value='live';
    if(watching && alreadyLive && !allActive) {
      selected=new Set([...selected].filter(k=>wholeSet().includes(k)));renderStash();
    }else{
      $('#filter').value='all'; $('#query').value=''; selectAll();
    }
    if(current()==='farm') renderPair();
    if(current()==='history') {refreshWealth(); refreshActivity();}
  }
  importBusy=false;button.disabled=false; button.textContent='＋ Import scans';
  notify(errors.length?errors.length+' failed. '+errors[0]:'Done · Imported '+files.length+' inventory scan'+(files.length===1?'':'s')+'. No session was logged.',!!errors.length);
  return errors;
}
function gameCapture() {
  if (!db.capture) return;
  const toggle=$('#autoScan'), status=$('#captureStatus'), hint=$('#captureHint');
  let reading=false, posting=false, retry=false, timeout;
  let seen=db.scans.some(scan=>scan.id===db.capture.last_id)?db.capture.last_id:null;
  let seenStash=db.capture.stash_revision;
  $('#liveScan').hidden=false;
  const syncButton=$('#sync'), progress=$('#syncProgress');
  const possible=db.sync_tabs;
  async function sync(payload) {
    if(posting) return;
    posting=true;
    syncButton.disabled=toggle.disabled=true;
    try {
      display(await api('sync',payload));
      if($('#syncStart')) $('#dialog').close();
    } catch(e) {notify(e.message,true);}
    finally {posting=false;display(db.capture);refresh();}
  }
  syncButton.onclick=()=>{
    const batch=db.capture.sync;
    if(batch.phase==='active') {sync({action:'cancel'});return;}
    const choice=k=>'<label class="syncChoice"><input type="checkbox" data-sync-kind="'+k+'" '+(batch.targets.includes(k)?'checked':'')+'>'+
      '<strong>'+esc(stashName(k))+'</strong><small>'+esc(k==='breach'?'Catalysts':k==='gems'?'Level 20 · Uncut':stashName(k)===labels[k]?'':labels[k])+'</small></label>';
    modal('Sync checklist',
      '<p>Choose the stash pages you want to refresh. Atlas Ledger remembers your selection.</p>'+
      '<div class="syncGrid">'+possible.filter(k=>!runePages.includes(k)).map(choice).join('')+'</div>'+
      '<label class="syncChoice runeToggle"><input type="checkbox" id="syncRunes"><strong>RUNE · All five pages</strong><small id="runeCount"></small></label>'+
      '<div class="syncGrid">'+runePages.map(choice).join('')+'</div>'+
      '<p>Start sync, then open your stash in PoE 2. Press <kbd>F8</kbd> on each selected tab and each selected RUNE page, even if empty. Changing tabs alone won’t scan them.</p>'+
      '<p>Only new F8 readings count toward this checklist. Sync leaves inventory Auto-scan unchanged. If Atlas Ledger detects you leaving the hideout, it closes the checklist and keeps your scans.</p>'+
      '<div class="actions spread"><span class="muted" id="syncSelection"></span><button class="primary" id="syncStart">Start sync</button></div>');
    const selectedTabs=()=>$$('[data-sync-kind]:checked').map(el=>el.dataset.syncKind);
    const count=()=>{
      const checked=selectedTabs(), n=checked.length, runes=checked.filter(k=>runePages.includes(k)).length;
      $('#syncRunes').checked=runes===runePages.length;
      $('#syncRunes').indeterminate=runes>0&&runes<runePages.length;
      $('#runeCount').textContent=runes+' / '+runePages.length;
      $('#syncStart').disabled=n===0;
      $('#syncSelection').textContent=n+' selected';
    };
    $$('[data-sync-kind]').forEach(el=>el.onchange=count);
    $('#syncRunes').onchange=e=>{
      for(const el of $$('[data-sync-kind]')) if(runePages.includes(el.dataset.syncKind)) el.checked=e.target.checked;
      count();
    };
    count();
    $('#syncStart').onclick=()=>sync({action:'start',targets:selectedTabs()});
  };
  function displayBatch(s) {
    const batch=s.sync, active=batch?.phase==='active', done=batch?.phase==='done';
    syncButton.hidden=!s.available||!batch;
    syncButton.disabled=posting;
    syncButton.textContent=active?'Cancel sync':'Sync';
    syncButton.title=active?'Close the checklist and keep your scans':'Choose stash pages to scan with F8';
    progress.hidden=!active&&!done;
    const title='Atlas Ledger · Path of Exile 2';
    document.title=active?'F8 checklist '+batch.completed.length+'/'+batch.targets.length+' · Atlas Ledger':
      done?'Done syncing · Atlas Ledger':title;
    if(progress.hidden) return;
    const {completed,targets}=batch;
    progress.innerHTML='<strong class="'+(done?'good':'gold')+'">'+(done?'Done syncing':'F8 checklist')+' · '+completed.length+'/'+targets.length+'</strong>'+
      '<div class="line">'+targets.map(k=>'<span class="'+(completed.includes(k)?'good':'muted')+'">'+
        (completed.includes(k)?'✓ ':'○ ')+esc(stashName(k))+'</span>').join('')+'</div>'+
      (active?'<span>Press <kbd>F8</kbd> on each remaining page in PoE 2.</span>':'');
  }
  function display(s) {
    if (s.revision < db.capture.revision) return;
    db.capture=s;
    const syncing=s.sync?.phase==='active';
    const pauseReason=!s.available||!s.auto||s.scanning?'':
      !s.active?(s.hideout==null?'Focus PoE 2 and enter your hideout so Client.txt can confirm your area.':'Focus PoE 2 in your hideout to resume.'):
      s.hideout===false?'Return to your hideout to resume.':
      'Waiting for Client.txt to confirm your area. Re-enter your hideout to resume.';
    // The switch reflects the preference even while game capture is paused.
    toggle.setAttribute('aria-checked',String(s.auto));
    $('#autoState').textContent=!s.available?'Unavailable':!s.auto?'Off':s.scanning?'Active':'Paused';
    $('#autoState').classList.toggle('paused',!!pauseReason);
    toggle.title=!s.available?'Game capture unavailable':
      (s.auto?'Inventory Auto-scan is on. ':'Inventory Auto-scan is off. ')+
      (pauseReason||'Reads inventory on stash open and after unloading in a confirmed hideout.');
    $('#forceHint').hidden=!s.available;
    displayBatch(s);
    $('#liveMessage').hidden=!(s.state==='reading'||s.state==='error'||s.state==='ok'||s.message||pauseReason);
    toggle.disabled=posting||!s.available;
    status.className=({ok:'good',error:'bad',reading:'gold'})[s.state]||'';
    status.textContent=syncing&&s.state==='ok'?s.message.replace(/^Done · /,'Read · '):
      s.message||(pauseReason?'Inventory Auto-scan paused. '+pauseReason:
        !s.available?'Game capture unavailable':s.active?'PoE 2 detected':'Waiting for PoE 2');
    $('#captureCount').textContent=s.count?num(s.count)+' game scan'+(s.count===1?'':'s'):'';
    $('#captureCount').title='Includes automatic inventory readings and F8 stash scans. See Snapshots for the map count.';
    if(s.inventory_check&&$('#dataset').value==='live')$('#audit').disabled=false;
    hint.textContent=!s.available?'Use Import scans or Watch folder to read inventory from screenshots.':
      (syncing?'Press F8 on each selected stash page in PoE 2. ':'Press F8 in PoE 2 to scan the visible stash page. ')+
      (pauseReason?'Inventory Auto-scan paused. '+pauseReason:
       s.auto?'Auto-scan reads inventory when you open your stash in the hideout and again after you unload.':
       'Turn on Auto-scan for inventory snapshots in your hideout.');
  }
  function canRefresh() {
    return !importBusy && !busy && !saving && !$('#dialog').open &&
      !document.activeElement?.matches('[data-price],#pairs select');
  }
  async function fetchScans(id,stashRevision) {
    if (((!id || id===seen)&&stashRevision===seenStash) || !canRefresh()) return;
    const previous=db.scans, scans=await api('scans');
    // Imports and corrections replace the array. Retry if either completed
    // during the fetch so their newer data cannot be lost to a slow response.
    if (previous!==db.scans || !canRefresh()) return;
    const live=$('#dataset').value==='live';
    const includeAll=!live || !previous.length || !wholeSet().length || $('#all').checked;
    db.scans=scans;
    $('#dataset').value='live';
    if (!live||stashRevision!==seenStash) clearRowSelection();
    selected=new Set(wholeSet().filter(kind=>includeAll || selected.has(kind)));
    renderStash();
    if (current()==='farm') renderPair();
    if (current()==='history') {refreshWealth(); refreshActivity();}
    seen=id;
    seenStash=stashRevision;
  }
  async function refresh() {
    clearTimeout(timeout);
    if (reading || posting || document.hidden) return;
    reading=true;
    try {
      const state=await api('capture');
      if (posting || state.revision<db.capture.revision) return;
      if (retry || state.revision!==db.capture.revision) display(state);
      await fetchScans(state.last_id,state.stash_revision);
      retry=false;
    } catch {
      retry=true;
      status.className='bad';
      status.textContent='Cannot refresh scans. Reopen Atlas Ledger from the Windows tray or run the app again.';
    } finally {
      reading=false;
      if (!document.hidden && !posting) timeout=setTimeout(refresh,retry?4000:db.capture.scanning?250:1000);
    }
  }
  $('#clearStash').onclick=()=>{
    if(importBusy||busy||saving){notify('Finish your current import or save before clearing stash data.',true);return;}
    const profile=db.profiles?.profiles.find(p=>p.id===db.profiles.active);
    const target=profile?'“'+esc(profile.name)+'”':'this ledger';
    const dialog=$('#dialog');
    modal('Clear stash data?','<div id="confirmStashClear">'+
      '<p>Are you sure you want to delete all saved stash readings and their previews for '+target+'? This also resets your sync checklist.</p>'+
      '<p>Inventory, map loot, learned items, sessions, prices and settings will stay intact.</p>'+
      '<p><strong>This cannot be undone.</strong> Press F8 on each tab to record it again.</p>'+
      '<div class="line actions"><button id="cancelAction">Cancel</button><button id="okAction">Clear stash data</button></div>'+
      '<p class="alert" role="alert"></p></div>');
    const cancel=$('#cancelAction'), confirm=$('#okAction'), close=$('#close');
    cancel.onclick=()=>dialog.close();
    cancel.focus();
    confirm.onclick=async()=>{
      if(confirm.disabled)return;
      const block=e=>e.preventDefault();
      dialog.addEventListener('cancel',block);
      confirm.disabled=cancel.disabled=close.disabled=true;
      try{
        const result=await api('stash/clear',{confirm:true});
        db.scans=result.scans;
        seen=result.capture.last_id;
        seenStash=result.capture.stash_revision;
        display(result.capture);
        dialog.close();
        selectAll();
        notify('Stash data cleared. Press F8 on a tab to record it again.');
      }catch(err){
        $('#confirmStashClear .alert').textContent=err.message;
      }finally{
        dialog.removeEventListener('cancel',block);
        confirm.disabled=cancel.disabled=close.disabled=false;
      }
    };
  };
  display(db.capture);
  if (!db.capture.available) return;
  toggle.onclick=async()=>{
    posting=true;
    toggle.disabled=true;
    try {display(await api('capture',{auto:!db.capture.auto}));}
    catch(e){notify('Could not change auto-scan. '+e.message,true);}
    finally {posting=false;display(db.capture);refresh();}
  };
  document.addEventListener('visibilitychange',refresh);
  window.addEventListener('focus',refresh);
  refresh();
}
let watcher=null;
function stopWatching(){
  if(watcher) clearTimeout(watcher.timeout);
  watcher=null;
  $('#watch').textContent='Watch folder'; $('#watch').classList.remove('watching');
  $('#watchStatus').hidden=true; $('#foot').textContent='Scan history · scans.json';
}
async function listFiles(dir) {
  const files=[];
  for await (const entry of dir.values()) {
    if(entry.kind!=='file'||!/[.](png|jpe?g)$/i.test(entry.name)) continue;
    try {files.push(await entry.getFile());}
    catch(e){if(e.name!=='NotFoundError')throw e;}
  }
  return files;
}
function keyOf(file){return file.lastModified+'-'+file.size;}
async function checkFolder(state) {
  if(watcher!==state)return;
  try {
    if(!importBusy&&!$('#dialog').open&&!document.activeElement?.dataset.price&&!saving&&!busy){
      const files=await listFiles(state.dir);
      if(watcher!==state)return;
      const ready=[];
      for (const file of files) {
        const key=keyOf(file);
        if(state.seen.get(file.name)===key) continue;
        if(file.size>0 && state.pending.get(file.name)===key)ready.push(file);
        else state.pending.set(file.name,key);
      }
      if(ready.length&&!importBusy) {
        ready.sort((a,b)=>a.lastModified-b.lastModified);
        const errors=await importFiles(ready,true);
        if(watcher!==state)return;
        for(const file of ready){state.seen.set(file.name,keyOf(file));state.pending.delete(file.name);}
        state.count+=ready.length-errors.length;state.failed+=errors.length;
        watchStatus(state);
      }
    }
  }catch(e){
    if(watcher===state){stopWatching();notify('Folder access stopped. Choose your screenshots folder again.',true);}
    return;
  }
  if(watcher===state)state.timeout=setTimeout(()=>checkFolder(state),1800);
}
function watchStatus(state){
  $('#watchStatus').hidden=false;
  $('#watchStatus').textContent='Watching '+state.dir.name+' · '+state.count+' imported · '+state.failed+' skipped · Reading inventory only from new or updated PNGs and JPEGs. Closing this page stops imports.';
  $('#foot').textContent='Watching screenshots · '+state.count+' imported · '+state.failed+' skipped';
}
async function watchFolder(){
  if(watcher){stopWatching();return;}
  if(!window.showDirectoryPicker){
    notify('Open the local app in Edge or Chrome for folder access. You can also drop screenshots here.',true);
    return;
  }
  $('#watch').disabled=true;
  try {
    const dir=await window.showDirectoryPicker({id:'atlas-screenshots',mode:'read'});
    const seen=new Map((await listFiles(dir)).map(f=>[f.name,keyOf(f)]));
    watcher={dir,seen,pending:new Map(),count:0,failed:0};
    $('#watch').textContent='Stop watching';$('#watch').classList.add('watching');
    watchStatus(watcher);checkFolder(watcher);
  }catch(e){
    if(e.name!=='AbortError')notify('Could not read the selected folder. Use a dedicated game screenshot folder.',true);
  }finally{$('#watch').disabled=false;}
}
function log() {
  const list=dataSet();
  const check=$('#dataset').value==='live'&&db.capture?.inventory_check;
  modal('Scan log',(check?'<p><b>Last inventory check</b> · '+esc(date(check.when))+' · '+esc(check.text)+'</p>':'')+
    '<p>Each row is one capture. A dash means that panel was skipped. F8 reads the visible stash page. Auto-scan and screenshot imports read inventory only. See Stash → Snapshots → All inventory scans for readings outside a map.</p><div class="scroll"><table><thead><tr><th>Scan</th><th>Time</th><th>Method</th><th>Stash</th><th>Read / slots</th><th>Inventory</th><th>Inventory ms</th><th>Total ms</th></tr></thead><tbody>'+
    list.map((c,i)=>{
      const inv=c.inventory, tab=c.tab, items=inv?.items;
      const info=!items?'—':!items.length?'Empty':items.length===1&&valid(items[0])?
        num(items[0].quantity)+' '+esc(items[0].name):items.length+(items.length===1?' slot':' slots');
      const slots=!tab?'—':tab.items?(tab.items.length-pending(tab))+' / '+tab.items.length:'Layout only';
      return '<tr><td>'+(i+1)+'</td><td>'+esc(date(c.when))+'</td><td>'+esc(c.method||($('#dataset').value==='live'?'Import':'Sample'))+'</td><td>'+esc(tab?.name||'—')+'</td><td>'+slots+'</td><td>'+info+'</td><td>'+num(inv?.elapsed_ms,1)+'</td><td>'+num(c.elapsed_ms,1)+'</td></tr>';
    }).reverse().join('')+'</tbody></table></div><p>Read / slots shows stash matches out of occupied slots. Use Review a tab to correct the latest reading.</p>');
}
function panelOf(scan, kind=$('#source').value) {
  const panel=kind==='inventory'?scan?.inventory:scan?.tab?.kind===kind?scan.tab:null;
  return Array.isArray(panel?.items)?panel:null;
}
function options(pick) {
  let html='<option value="">Select a saved scan…</option>';
  for (const [label,scans] of [['My scans',db.scans],['Test scans',db.calibration],['Mixed loot',db.loot_test],['Sample maps',mapSamples()]]) {
    const rows=scans.map((scan,i)=>{
      const p=panelOf(scan);
      if (!p) return '';
      const description=scan.label||[scan.method,p.name||labels[p.kind]].filter(Boolean).join(' · ');
      return '<option value="'+esc(scan.id)+'" '+(pick?.scanId===scan.id?'selected':'')+'>'+label+' · '+(i+1)+' · '+esc(description)+' · '+p.items.length+' entries'+(label==='My scans'?' · '+esc(date(scan.when)):'')+'</option>';
    }).filter(Boolean);
    if(rows.length) html+='<optgroup label="'+label+'">'+rows.reverse().join('')+'</optgroup>';
  }
  return html;
}
function drawCrop(canvas,source,rect) {
  canvas.width=rect.width; canvas.height=rect.height;
  canvas.getContext('2d').drawImage(source,rect.left,rect.top,rect.width,rect.height,0,0,rect.width,rect.height);
}
function exampleScans(key) {
  const [mixed,rearranged,cleared]=db.loot_test;
  return ({value:[cleared,mixed],move:[mixed,rearranged],empty:[rearranged,cleared]})[key]
    || [cleared,db.map_tests[key]?.[0]];
}
function loadPanel(capture) {
  const panel=panelOf(capture);
  if (!panel) return null;
  const p={...structuredClone(panel),scanId:capture.id,test:!db.scans.includes(capture)};
  if (crops.get(p.kind)?.id===capture.id) p.canvas=crops.get(p.kind).canvas;
  return p;
}
function farmingItems(panel) {
  return panel.items.filter(item=>valid(item)&&(panel.draft||!belowSocketMinimum(item)));
}
function inventoryValue(p) {
  const known=farmingItems(p);
  const skipped=p.items.filter(valid).length-known.length;
  const priced=known.filter(item=>farmRate(item)!=null);
  const total=priced.reduce((sum,item)=>sum+item.quantity*farmRate(item),0);
  return '<span class="gold">'+num(total)+' div · '+priced.length+' priced stacks</span>'+
    (skipped?' · '+skipped+' socket '+(skipped===1?'stack':'stacks')+' below 3c excluded':'');
}
function renderPair() {
  const show=$('#source').value==='inventory' && db.loot_test.length===3;
  $('#examples').hidden=!show;
  $('#exampleNote').hidden=true;
  if(show) for(const b of $$('[data-example]')) {
    const scans=exampleScans(b.dataset.example);
    b.hidden=!scans.every(Boolean);
    if(b.hidden)continue;
    b.disabled=!!busy||saving||saved||!!timer||pair.some(p=>p&&!p.test);
    const active=scans.every((scan,i)=>pair[i]?.scanId===scan.id);
    b.classList.toggle('active',active);
    if(active && db.map_tests[b.dataset.example]) $('#exampleNote').hidden=false;
  }
  $('#pairs').innerHTML=pair.map((p,i)=>{
    const title=i?'After':'Before', count=p?.items.filter(valid).length;
    let summary='';
    if(p) {
      const first=p.items.find(valid);
      summary='<div class="readout">'+(p.canvas?'<canvas></canvas>':'')+'<b>'+
        (count===1?num(first.quantity)+' × '+esc(first.name):count?count+' recognized stacks':p.items.length?'Check each stack':'Empty panel')+
        '</b><div class="inventory-value">'+inventoryValue(p)+'</div><p>'+(p.test?'Test scan · ':'')+(p.draft?'Snapshot · Farming draft':p.width+' × '+p.height+' · '+num(p.elapsed_ms,1)+' ms')+
        (pending(p)?' · <span class="warn">'+pending(p)+' to review</span>':'')+
        (!p.validated?' · <span class="warn">Check scale</span>':'')+'</p>'+
        '<button class="link review">Review / edit stacks</button>'+ignoredSummary(p)+'</div>';
    } else {
      summary='<div class="dropzone"><b>＋ Drop a screenshot or browse</b><span>PNG, JPEG or paste with Ctrl+V</span></div>';
    }
    return '<section class="capture" data-index="'+i+'"><div class="spread"><h2><span>0'+(i+1)+'</span>'+title+'</h2><button class="link choose">'+(p?'Replace':'Browse')+'</button></div><input hidden type="file" accept="image/png,image/jpeg">'+summary+'<select aria-label="'+title+' saved scan">'+options(p)+'</select></section>';
  }).join('');
  $$('.capture').forEach((el,i)=>{
    const input=el.querySelector('input'), p=pair[i];
    if (p?.canvas) drawCrop(el.querySelector('canvas'),p.canvas,{left:0,top:0,width:p.canvas.width,height:p.canvas.height});
    el.querySelector('.choose').onclick=()=>input.click();
    if (p) el.querySelector('.review').onclick=()=>editor(i);
    else el.querySelector('.dropzone').onclick=()=>input.click();
    input.onchange=()=>read(i,input.files[0]);
    el.ondragover=e=>{e.preventDefault();el.classList.add('drag');};
    el.ondragleave=()=>el.classList.remove('drag');
    el.ondrop=e=>{e.preventDefault();e.stopPropagation();el.classList.remove('drag');read(i,e.dataTransfer.files[0]);};
    el.querySelector('select').onchange=e=>{
      if(busy||saving||saved) return renderPair();
      const id=e.target.value, capture=[...db.scans,...db.calibration,...db.loot_test,...mapSamples()].find(c=>c.id===id);
      pair[i]=loadPanel(capture);
      edited();
    };
  });
  $$('#pairs button,#pairs select').forEach(el=>el.disabled=!!busy||saving||saved);
  $('#recent').disabled=!!busy||saving||saved||db.scans.filter(c=>panelOf(c)).length<2;
}
function edited(omit=[]) {
  $('#partial').checked=false;
  excluded=new Set(omit); renderPair(); recalc();
}
async function read(i,file) {
  if (!file||busy||saving||saved) return;
  if(file.size>33554432) return notify('Choose a screenshot up to 32 MiB.',true);
  busy++; renderPair(); recalc();
  try {
    const panel=await api('read/'+$('#source').value,file);
    const image=await createImageBitmap(file,{imageOrientation:'none'});
    try {
      panel.canvas=document.createElement('canvas');
      drawCrop(panel.canvas,image,panel.rect);
    } finally {image.close();}
    pair[i]=panel;
    $('#partial').checked=false;
    excluded.clear();
  } catch(e) {notify(e.message,true);}
  finally {busy--;renderPair();recalc();}
}
function reviewTab(kind){
  const capture=latestCaptures(db.scans)[kind];
  const panel=structuredClone(panelOf(capture,kind));
  if(!panel) return notify('No saved reading is available for this panel.',true);
  panel.scanId=capture.id;
  if(crops.get(kind)?.id===capture.id)panel.canvas=crops.get(kind).canvas;
  $('#dialog').close();
  editor(null,panel);
}
function editor(i,panel=pair[i]) {
  modal((i==null?'My scans':i?'After':'Before')+' · '+labels[panel.kind],'<p>Check matches against your screenshot. Edit the item name and quantity or skip a slot. Amber rows must be resolved to save. You can enter names missing from the catalogue.</p><div id="rows"></div><div class="spread actions"><button id="add">＋ Add stack</button><span class="alert" role="alert"></span><button class="primary" id="apply">Apply changes</button></div>');
  const addRow=item=>{
    const row=document.createElement('div'), label=item.name==='Unknown'?'':item.name;
    row.className='editrow'+(!valid(item)?' pending':'');
    const span=item.span_cols?' · '+item.span_cols+'×'+item.span_rows:'';
    const where=item.rect?'x'+item.rect.left+' y'+item.rect.top:item.row!=null?'R'+(item.row+1)+' C'+(item.col+1)+span:'Manual';
    row.innerHTML='<small>'+esc(where)+'</small><input list="catalog" aria-label="Item name" maxlength="160" placeholder="Identify item" value="'+esc(label)+'"><input aria-label="Quantity" type="number" min="1" step="1" value="'+(item.quantity??'')+'"><button class="link">Skip</button>';
    if (panel.canvas && item.row!=null) {
      const canvas=document.createElement('canvas'), w=panel.rect.width/12,h=panel.rect.height/5;
      const rect=item.rect?{...item.rect,left:item.rect.left-panel.rect.left,top:item.rect.top-panel.rect.top}:
        {left:w*item.col,top:h*item.row,width:Math.round(w*(item.span_cols||1)),height:Math.round(h*(item.span_rows||1))};
      drawCrop(canvas,panel.canvas,rect);row.querySelector('small').prepend(canvas);
    }
    if(item.review_reason){
      const reason=document.createElement('div');reason.className='where';reason.textContent=item.review_reason;
      row.querySelector('small').append(reason);
    }
    row.item=item;
    row.querySelector('button').onclick=()=>row.remove();
    $('#rows').append(row);
    return row;
  };
  panel.items.forEach(addRow);
  $('#add').onclick=()=>addRow({quantity:1,name:''}).querySelector('input').focus();
  $('#apply').onclick=async()=>{
    const items=[];
    for (const row of $$('.editrow')) {
      const [input,qty]=row.querySelectorAll('input'), name=input.value.trim(), count=qty.valueAsNumber;
      if (!name || name.toLowerCase()==='unknown'||!Number.isSafeInteger(count)||count<=0) {
        $('#body .alert').textContent='Identify or skip this stack.';
        (!name||name.toLowerCase()==='unknown'?input:qty).focus(); return;
      }
      const entry=i!=null&&panel.draft&&row.item.name===name ? row.item : db.catalog.find(c=>c.name.toLowerCase()===name.toLowerCase());
      items.push({...row.item,name:entry?.name||name,id:entry?.id||'manual-'+name.toLowerCase(),quantity:count,pending:false});
    }
    if(i===null){
      $('#apply').disabled=true;
      try{
        const capture=await api('review',{scanId:panel.scanId,kind:panel.kind,items});
        db.scans=db.scans.map(c=>c.id===capture.id?capture:c);
        $('#dialog').close();renderStash();notify('Updated My scans. Reload any active comparison to use the corrections.');
      }catch(e){$('#body .alert').textContent=e.message; $('#apply').disabled=false;}
      return;
    }
    panel.items=items; panel.checked=true; $('#dialog').close(); edited();
  };
}
function payload() {
  const items=pair.map(p=>farmingItems(p).map(({id,name,quantity})=>({id,name,quantity})));
  const minimums=socketRates()?.minimums;
  if(minimums&&!pair.some(p=>p.draft)) {
    // As in wealth comparisons, don't earn loot just by combining small stacks.
    const change=new Map();
    pair.forEach((p,index)=>{
      for(const i of p.items) if(valid(i)&&minimums[i.id]>1&&!Object.hasOwn(prices,i.id))
        change.set(i.id,(change.get(i.id)||0)+(index?i.quantity:-i.quantity));
    });
    const unchanged=i=>change.get(i.id)===0;
    items[0]=items[0].filter(i=>!unchanged(i)).concat(items[1].filter(unchanged));
  }
  const rates=Object.create(null);
  for(const item of items.flat()) if(farmRate(item)!=null) rates[item.id]=farmRate(item);
  return {source:$('#source').value,strategy:$('#strategy').value.trim(),minutes:$('#minutes').valueAsNumber,
    maps:$('#maps').valueAsNumber,cost_div:$('#cost').valueAsNumber,prices:rates,before:items[0],after:items[1],
    unresolved_before:pending(pair[0]),unresolved_after:pending(pair[1])+(strategyDraft()?.unresolved||0),
    excluded:[...excluded],note:$('#note').value.trim(),price_source:strategyDraft()?'Snapshot · Farming draft':market?marketLabel()+' + manual overrides':'Manual'};
}
function showSummary(record,full=true) {
  const unknown=record?.partial;
  return '<div class="totals">'+metric('Priced revenue',record?amount(record.gross_div):'—')+
    metric('Costs',record?amount(record.cost_div):'—')+metric(unknown?'Net · partial':'Net profit',record?amount(record.net_div):'—',record?.net_div<0?'bad':'good')+
    metric(unknown?'Div / h · partial':'Div / h',record&&full?num(record.div_per_hour,2):'—','gold')+'</div>';
}
function positions(item) {
  if ($('#source').value!=='inventory') return '';
  const stacks=pair.map(p=>farmingItems(p).filter(i=>i.id===item.id));
  if(stacks.flat().some(i=>i.row==null))return '';
  const loc=stacks.map(list=>list.map(i=>'R'+(i.row+1)+' C'+(i.col+1)).join(', '));
  if (!loc[0] || !loc[1] || loc[0]===loc[1])return '';
  const desc=item.delta?'':stacks[0].length<stacks[1].length?'Split · ':stacks[0].length>stacks[1].length?'Merged · ':'Moved · ';
  return '<small class="movement'+(desc?' changed':'')+'">'+desc+esc(loc.join(' → '))+'</small>';
}
function coverage(record) {
  return 'Unresolved entries excluded from the estimate · '+record.unresolved_before+' before · '+record.unresolved_after+' after';
}
function explain(record,test,unknown) {
  const gains=record.items.filter(i=>i.delta>0).length;
  const removals=record.items.filter(i=>i.delta<0).length;
  const moves=record.items.filter(i=>i.delta===0&&positions(i)).length;
  const blank=pair[1].items.length===0&&pair[0].items.length>0;
  const msg=!record.items.length?'No recognized items to compare':
    blank?'Panel cleared · No new loot':
    gains===0 && removals===0?'Recognized quantities unchanged'+(moves?' · '+moves+' item types moved or regrouped':'')+' · No new loot':
    gains+' item types increased · '+removals+' decreased';
  $('.reconcile').hidden=false;
  $('#comparison').textContent=msg;
  $('#coverage').hidden=!unknown;
  $('#coverage').textContent=coverage(record)+'. A missed match can change the result.';
  $('#ack').hidden=test||!unknown;
}
async function recalc() {
  const seq=++previewSeq, report=$('#report'), save=$('#save');
  save.disabled=true;
  $('#source').disabled=!!busy||saving||saved;
  $('#reset').disabled=!!busy||saving;
  $('#save').textContent=saved?'Saved ✓':saving?'Saving…':'Save session';
  $('#changes tbody').innerHTML=empty(busy?'Reading screenshot…':'Choose a before and after screenshot to see changes.');
  $('#results').innerHTML=showSummary();
  $('.reconcile').hidden=true;
  $$('.capture').forEach((el,i)=>{
    if(pair[i])el.querySelector('.inventory-value').innerHTML=inventoryValue(pair[i]);
  });
  report.textContent='';
  if (!pair.every(Boolean)||busy) return;
  const body=payload(), unknown=body.unresolved_before+body.unresolved_after>0;
  const scale=pair.some(p=>!p.validated&&!p.checked), test=pair.some(p=>p.test);
  const needs=scale || (unknown&&!$('#partial').checked);
  const fields=body.strategy && body.minutes>0 && Number.isInteger(body.maps) && body.maps>=1 && body.cost_div!=null && body.cost_div>=0;
  try {
    const preview=await api('preview',{...body,minutes:body.minutes>0?body.minutes:1,strategy:body.strategy||'Preview',
      maps:Number.isInteger(body.maps)&&body.maps>=1?body.maps:1,cost_div:Math.max(body.cost_div||0,0)});
    if(seq!==previewSeq) return;
    if(!scale) $('#results').innerHTML=showSummary(preview,body.minutes>0);
    explain(preview,test,unknown);
    report.textContent=[test?'Test scans cannot be saved':'',scale?'Check image scale in Review':'',
      !fields&&!test?'Enter strategy, runs, minutes and costs':'',preview.unpriced?preview.unpriced+' gains without prices':'',
      timer?'Stop timer to save':''].filter(Boolean).join(' · ');
    const rows=preview.items.sort((a,b)=>b.delta-a.delta||a.name.localeCompare(b.name));
    $('#changes tbody').innerHTML=rows.map(item=>{
      const active=item.delta>0&&!item.excluded;
      return '<tr><td>'+cell(item)+positions(item)+'</td><td>'+num(item.before)+'</td><td>'+num(item.after)+'</td><td class="'+(active?'good':'muted')+'">'+signed(item.delta)+'</td><td>'+
        (item.delta>0&&!saved?farmPriceInput(item):num(item.price))+'</td><td>'+(active?num(item.value):'—')+'</td><td>'+
        (item.delta>0?'<input type="checkbox" aria-label="Count '+esc(item.name)+' as loot" data-loot="'+esc(item.id)+'" '+(active?'checked ':'')+(saved?'disabled':'')+'>':'—')+'</td></tr>';
    }).join('')||empty('No identified stacks.');
    save.disabled=!!(saved||saving||timer||test||needs||!fields);
  } catch(e){if(seq===previewSeq) report.textContent=e.message;}
}
function stopTimer() {
  if(timer)$('#minutes').value=Math.max(.01,(Date.now()-startTime)/60000).toFixed(2);
  clearInterval(timer); timer=null;
  $('#minutes').readOnly=false;
  $('#timer').textContent='Start timer';
}
function resetFarm() {
  stopTimer(); saved=false; pair=[null,null];
  $('#minutes').value='';$('#cost').value='0';$('#maps').value='1';$('#note').value='';
  $$('.setup input,#note,#timer').forEach(el=>el.disabled=false);
  marketControls();
  edited();
}
async function save() {
  if(saving||saved||$('#save').disabled||pair.some(p=>!p||p.test)) return;
  saving=true; $('#save').disabled=true; ++previewSeq;
  const data=payload();
  $$('#farm input,#farm select,#farm button').forEach(el=>el.disabled=true);
  try {
    const record=await api('save',data);
    db.history.unshift(record);saved=true;
    notify('Session saved to farming.jsonl');
  } catch(e){notify(e.message,true);}
  finally {
    saving=false;
    $$('.setup input,#note,#timer').forEach(el=>el.disabled=saved);
    $('#partial').disabled=false;
    if (saved) {navigate('history');resetFarm();}
    else {renderPair();recalc();}
  }
}
function history() {
  const q=$('#histquery').value.toLowerCase(), rows=db.history.filter(r=>r.strategy.toLowerCase().includes(q));
  const sum=k=>rows.reduce((s,r)=>s+r[k],0), minutes=sum('minutes');
  $('#histstats').innerHTML='<div class="totals">'+metric('Sessions',rows.length)+metric('Maps / runs',sum('maps'))+
    metric('Net from priced items',amount(sum('net_div')),'good')+metric('Weighted div / h',minutes?num(sum('net_div')*60/minutes,2):'—','gold')+'</div>';
  $('#export').disabled=!rows.length;
  $('#export').onclick=()=>{
    const blob=new Blob([rows.slice().reverse().map(r=>JSON.stringify(r)+'\n').join('')],{type:'application/x-ndjson'});
    const link=document.createElement('a'); link.href=URL.createObjectURL(blob); link.download='farming.jsonl'; link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  $('#entries tbody').innerHTML=rows.map((r,i)=>'<tr><td>'+esc(r.strategy)+(r.partial?' <small class="warn">partial</small>':'')+'</td><td>'+esc(date(r.saved_at))+'</td><td>'+r.maps+'</td><td>'+num(r.minutes,2)+'</td><td>'+num(r.cost_div)+'</td><td>'+num(r.net_div)+'</td><td class="gold">'+num(r.div_per_hour,2)+'</td><td><button class="link" data-detail="'+i+'">Details ↗</button></td></tr>').join('')||
    empty(q?'No matching session.':'Save your first comparison in Farming to see it here.',8);
  $$('[data-detail]').forEach(b=>b.onclick=()=>{
    const r=rows[Number(b.dataset.detail)];
    modal(r.strategy,showSummary(r)+'<p>'+esc(date(r.saved_at))+' · '+esc(labels[r.source]||r.source)+' · '+r.maps+' runs · '+num(r.minutes)+' min</p><p>'+esc(r.price_source)+'</p><p>'+esc(r.note)+'</p><div class="scroll"><table><thead><tr><th>Item</th><th>Before</th><th>After</th><th>Change</th><th>Div / item</th><th>Revenue</th></tr></thead><tbody>'+
      r.items.map(i=>'<tr><td>'+cell(i)+'</td><td>'+i.before+'</td><td>'+i.after+'</td><td>'+signed(i.delta)+'</td><td>'+num(i.price)+'</td><td>'+(i.excluded?'Excluded':i.delta>0?num(i.value):'—')+'</td></tr>').join('')+'</tbody></table></div>'+
      (r.unresolved_before+r.unresolved_after?'<p>'+coverage(r)+'</p>':''));
  });
}
let priceQueue=Promise.resolve();
function changePrice(input) {
  if(input.hasAttribute('data-strategy-price')) return changeStrategyPrice(input);
  const id=input.dataset.price;
  if (!input.checkValidity()) {notify('Enter a non-negative rate.',true);input.value=prices[id]??'';return;}
  if(input.value==='') delete prices[id];
  else prices[id]=input.valueAsNumber;
  const snapshot={...prices};
  priceQueue=priceQueue.then(()=>api('prices',snapshot)).catch(e=>notify('Could not save unit prices. '+e.message,true));
  if(current()==='farm') recalc(); else renderStash();
}
function closedDashboard() {
  window.close();
  document.body.innerHTML='<main class="single"><h1>Atlas Ledger has stopped</h1><p>You can close this window.</p></main>';
}
async function watchExit() {
  // Tray Exit should also dismiss any dashboards opened by this instance.
  try {
    while(!(await api('closing')).closing) { /* wait for the local server */ }
    closedDashboard();
  } catch { /* A closed or disconnected page needs no action. */ }
}
function wire() {
  wireActivity();
  $('#refreshSockets').onclick=e=>refreshPrices(e.currentTarget,'sockets','socket-prices');
  $('#refreshAbyss').onclick=e=>refreshPrices(e.currentTarget,'abyss','abyss-prices');
  $('#refreshFragments').onclick=e=>refreshPrices(e.currentTarget,'fragments','fragment-prices');
  $('#refreshDrops').onclick=e=>refreshPrices(e.currentTarget,'drops','drop-prices');
  $('#refreshExpedition').onclick=e=>refreshPrices(e.currentTarget,'expedition','expedition-prices');
  $('#refreshEssence').onclick=e=>refreshPrices(e.currentTarget,'essence','essence-prices');
  $('#tracking').onclick=openTracking;
  $('#reviewMatches').onclick=()=>openReview();
  $('#exitApp').hidden=!db.desktop;
  if(db.desktop) watchExit();
  $('#exitApp').onclick=async()=>{
    if(!confirm('Exit Atlas Ledger and stop scanning? Active wealth sessions are kept. Unsaved Farming edits will be lost.')) return;
    try {
      await priceQueue;
      await api('exit',{exit:true});
      closedDashboard();
    } catch {notify('Could not exit from this window. Use Exit Atlas Ledger in the Windows tray.',true);}
  };
  $$('nav button').forEach(button=>button.onclick=()=>navigate(button.dataset.view));
  wireDashboard();
  document.addEventListener('change',e=>{
    if(e.target.dataset.price) changePrice(e.target);
    if(e.target.dataset.loot) {
      if(e.target.checked) excluded.delete(e.target.dataset.loot); else excluded.add(e.target.dataset.loot);
      recalc();
    }
  });
  document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.dataset.price)e.target.blur();});
  $('#import').onclick=()=>$('#newfiles').click();
  $('#watch').onclick=watchFolder;
  $('#partial').onchange=recalc;
  $$('[data-example]').forEach(button=>button.onclick=()=>{
    if(timer||busy||saving||pair.some(p=>p&&!p.test))return;
    const key=button.dataset.example;
    pair=exampleScans(key).map(loadPanel);
    edited(db.map_tests[key]?['wisdom','omen-of-amelioration']:[]);
  });
  $('#recent').onclick=()=>{
    const last=db.scans.filter(c=>panelOf(c)).slice(-2);
    if(last.length<2) return;
    pair=last.map(loadPanel);edited();
    notify('Loaded the last two '+labels[$('#source').value].toLowerCase()+' scans. Check the timeframe before saving.');
  };
  $('#newfiles').onchange=e=>{importFiles(e.target.files);e.target.value='';};
  document.addEventListener('dragover',e=>e.preventDefault());
  document.addEventListener('drop',e=>{
    e.preventDefault();
    if(current()==='stash'&&!$('#dialog').open) importFiles(e.dataTransfer.files);
  });
  document.addEventListener('paste',e=>{
    if($('#dialog').open||!e.clipboardData.files.length) return;
    if (current()==='stash') importFiles(e.clipboardData.files);
    else if(current()==='farm') {
      const col=e.target.closest('.capture')?.dataset.index;
      read(col!=null?Number(col):pair[0]?1:0,e.clipboardData.files[0]);
    }
  });
  $('#source').onchange=()=>{pair=[null,null];edited();};
  $('#reset').onclick=resetFarm;$('#save').onclick=save;
  $$('.setup input').forEach(input=>input.oninput=recalc);
  $('#timer').onclick=()=>{
    if(timer){stopTimer();recalc();return;}
    startTime=Date.now();$('#minutes').readOnly=true;$('#timer').textContent='Stop timer';
    const tick=()=>{$('#minutes').value=Math.max(.01,(Date.now()-startTime)/60000).toFixed(2);if(!document.activeElement?.dataset.price && current()==='farm')recalc();};
    timer=setInterval(tick,2000);tick();
  };
  $('#histquery').oninput=history;
  $('#close').onclick=()=>$('#dialog').close();
  $('#help').onclick=()=>modal('Using Atlas Ledger',
    '<h3>1 · Scan your stash and inventory</h3><p>Clear the stash search and move the cursor away from items. Atlas Ledger keeps the latest reading per layout and counts inventory once.</p>'+
    (db.capture?.available?'<h3>Auto-scan your inventory</h3><p>The Auto-scan switch remembers your choice between launches. <b>Active</b> means PoE 2 is in focus and the game log (Client.txt) confirms you are in your hideout. <b>Paused</b> means the switch is still on. Scans resume automatically when both conditions are met. Hover over the switch to see why it paused.</p>'+
    '<p>Use windowed or borderless mode and the English game UI. Auto-scan reads only inventory when you open your stash in the hideout and again after you unload. Leave the stash open for about a second for the After dump scan. If your area is unknown, focus PoE 2 and re-enter your hideout to update the log.</p>'+
    '<h3>Refresh stash tabs with F8</h3><p>Press <kbd>F8</kbd> in PoE 2 to scan only the visible stash page, even outside your hideout or with Auto-scan paused or off. Changing tabs alone does not scan them. PoE 2 also receives F8, so check your key bindings.</p>'+
    '<p>For a checklist, choose pages in <b>Stash → Sync</b> and click <b>Start sync</b>. Press F8 on each selected page in PoE 2. Sync works independently of inventory Auto-scan and leaves its setting unchanged.</p>'+
    '<p>Closing the dashboard leaves the scanner running. Use Exit in the app or right-click the Atlas Ledger tray icon and choose Exit Atlas Ledger.</p>':'')+
    '<h3>Optional · Import inventory</h3><p>In Stash, use <b>Import scans</b>, drop a full-size screenshot or paste with Ctrl+V. These imports and <b>Watch folder</b> read inventory only.</p>'+
    '<p>To watch a folder in Edge or Chrome, select a dedicated game screenshot folder. Existing images are skipped. New or modified PNGs and JPEGs are processed locally while this page is open. Browser background throttling can delay imports. Use Stop watching to disconnect.</p>'+
    '<h3>2 · Review the subtotal</h3><p>Saved stash pages reopen automatically. Press F8 on each page that has changed. Use <b>Stash → Tabs → Clear stash data</b> to remove this profile’s stash readings and previews after confirming. Inventory, map loot, learned items, sessions, prices and settings stay intact.</p>'+
    '<p>Click a tab to show just that tab. Use checkboxes to combine tabs. Click a price to set a div override. The graph values captured quantities at the selected rates. Earlier totals can be lower if some tabs had not yet been scanned. One Divine Orb always counts as 1 div. If 50 Chaos buy 1 div, for example, enter 0.02 for each Chaos. The saved market snapshot has a fixed date and does not update automatically. Refresh both sides of any transfer or deselect one to avoid counting moved items twice.</p>'+
    '<p>For <b>GEM</b>, sort by <b>Gem Level</b> and scroll to the top. Clear the filters or select <b>Uncut</b>. Only visible level 20 (XX) Uncut Skill and Spirit Gems count. Use <b>Stash → … → Refresh GEM + Conquerors prices</b> for both gem types, Sanguar materials, Bloodvials, signets and other Conqueror drops.</p>'+
    '<p>Press F8 on each of the <b>Fragments</b>, <b>Breach</b> and <b>Expedition</b> tabs you want to scan. In Fragments, open the <b>Fragments</b> page. Tablets and Trials are excluded. In Breach, open <b>Catalysts</b>. This includes regular and refined catalysts and the three slots above them. Wombgifts are excluded.</p>'+
    '<p>Under <b>Stash → …</b>, choose <b>Refresh Fragments + Breach prices</b> to update both tabs together. Choose <b>Refresh Expedition prices</b> for Expedition and Verisium items. Choose <b>Refresh Essence prices</b> to update existing readings. If Quantity says Review, confirm the stack count to include its value.</p>'+
    '<p>Choose <b>Stash → … → Refresh Abyss prices</b> to check prices for bones, omens and Kulemak’s Invitation. Open your Abyss tab and press F8 to update the quantities. Click an unpriced item’s price cell to set a manual value.</p>'+
    '<p>In <b>Sync</b>, select <b>RUNE · All five pages</b>. Open each page in PoE 2 and press F8 on each one. In <b>Stash → Tabs</b>, click RUNE for the combined balance or a page name to see just that page. Scanning an empty page clears only that page.</p>'+
    '<p>Choose <b>Stash → … → Refresh socket &amp; jewel prices</b> to update quotes. '+esc(heartHint)+' Enable <b>Use saved prices</b> to apply them. Each socketable stack needs to be worth at least 3 Chaos before grouping. Smaller stacks stay visible in Tabs for price overrides and are excluded from totals, sales and exports. A manual item price includes every stack of that item.</p>'+
    '<h3>3 · Review your loot and wealth</h3><p>Map loot comes from inventory only. With Auto-scan on, open your stash within ten minutes of returning to the hideout. Sessions groups repeated visits to each map and ranks your biggest drops. Click a drop to see the snapshot. Map loot groups readings by map, including Expedition logbooks. All inventory scans includes repeats, deposits and unlinked visits. The app remembers your view.</p>'+
    '<p>The desktop app uses local game area times and the Windows idle timer. Tracking settings controls the idle threshold and supplies excluded from map loot. With no game log, timings are estimates. Waystones and tablets never incur automatic costs. Exit stops tracking.</p>'+
    '<p>In <b>Review matches</b>, compare the original slot and stack digits with the suggested icon and quantity. New inventory scans, inventory imports and F8 stash scans include previews. Scans from before 0.20 have none. Clear <b>Flagged only</b> to inspect other matches.</p>'+
    '<p><b>Save</b> corrects one reading. <b>Teach</b> also remembers a new icon signature locally. Counts are read again each time. Teach keeps a thumbnail when available, even after the scan expires. In <b>Learned items</b> you can view or disable the built-in examples, export your own library, import trusted examples or forget an item. Your own lessons take priority. Check custom labels before sharing.</p>'+
    '<p>Loot uses the previous inventory scan, even when hidden. Each stack counts once when first seen. Only increases count in the same slot. Deposits add nothing. Moving items between slots can make them look new. Open Excluded to check carried quantities.</p>'+
    '<p>For a wealth session, press F8 on each tracked stash page and refresh your inventory before starting. Repeat before saving to account for transfers. Totals include all tracked panels regardless of your sidebar filters.</p>'+
    '<p>Choose <b>Save &amp; end session</b> to finish before starting another. Confirm a partial save to keep the starting balances of pages you haven’t refreshed. With no new readings, only the opening balance and time are saved. Session files are in your sessions folder. Test scans stay separate.</p>'+
    '<h3>Manage snapshots</h3><p>Use the menu beside a snapshot to pin, rename, merge into the previous map or delete it from this list. These changes do not affect the original scans. Duration uses active map time where available. Export to strategy opens a Farming draft.</p>'+
    '<h3>4 · Measure a farming run</h3><p>In Farming, choose two saved scans or screenshots of the same inventory or specialist tab. Start the timer or enter minutes. Check the stacks, uncheck transfers and enter all map and tablet costs. Save one session to farming.jsonl. Test scans cannot be saved as income. Their rates share the local price list.</p>'+
    '<h3>Coverage and storage</h3><p>Recognition is experimental. Standard, quad and tablet views show layout estimates only. Other tabs can contain unrecognized items. The app keeps the latest 100 captures, the latest 100 inventory scans and the last usable reading per stash layout. File times reflect the last modification of the screenshot. No trade searches, account sign-in or game controls are used.</p>'+
    '<p>Atlas Ledger never saves full screenshots. Temporary previews up to 64 × 64 pixels expire when the scan leaves the history or the 16 MiB cache fills. Use <b>Forget</b> to remove a saved lesson and its thumbnail.</p>'+
    (db.profiles?'<p>Use <b>Stash → Profiles</b> to import an older installation or switch histories. All profiles share the learning library. Exit Atlas Ledger before backing up the entire folder at <b>'+esc(db.profiles.root)+'</b>.</p>':''));
}
async function boot() {
  db=await api('boot');prices=Object.assign(Object.create(null),db.prices);
  if(db.profiles){
    setupProfiles();
    if(db.profiles.pending){
      if(db.desktop)watchExit();
      return;
    }
  }
  catalog=new Map(db.catalog.map(i=>[i.id,i.name]));
  $('#catalog').innerHTML=db.catalog.map(i=>'<option value="'+esc(i.name)+'"></option>').join('');
  if(!db.calibration.length) $('#dataset option[value="test"]').remove();
  for (const [key,scans] of Object.entries(db.map_tests)) {
    if(scans.length) $('#dataset').add(new Option(scans[0].label,key));
  }
  // An empty profile (including after a clear) should always show its own balance.
  $('#dataset').value='live';
  market=!!db.market && (db.preferences?.market??true);
  marketControls();wire();selectAll();renderPair();recalc();gameCapture();
}
document.addEventListener('DOMContentLoaded',()=>boot().catch(e=>notify('Unable to load Atlas Ledger. '+e.message,true)));
