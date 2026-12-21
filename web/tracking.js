'use strict';

const {openTracking,openReview,checkMatch,reviewBadge}=(()=>{
  const checkMatch=i=>!i.confirmed&&(!valid(i)||!!i.review_reason||i.count_uncertain||
      (Number.isFinite(i.confidence)&&i.confidence<.85));
  const location=i=>'R'+(i.row+1)+' C'+(i.col+1);
  function reviewBadge(){
    const latest=latestCaptures(db.scans);
    const count=Object.entries(latest).reduce((n,[k,s])=>n+((k==='inventory'?s.inventory:s.tab)?.items||[]).filter(checkMatch).length,0);
    $('#reviewCount').textContent=count||'';
    $('#reviewCount').title='Flagged slots in your latest inventory and stash tabs';
  }
  async function openTracking(){
    let info;
    try{info=await api('tracking');}catch(e){notify(e.message,true);return;}
    const exclusions=new Set(info.exclude);
    const choices=[...db.catalog,...Object.entries(info.custom).map(([id,name])=>({id,name}))];
    modal('Tracking settings','<form id="trackingForm">'+
      '<div class="trackHead"><div><h3>Automatic sessions</h3><span class="muted">'+(info.log?'PoE 2 area log connected':'Map timing estimated from inventory scans')+'</span></div>'+
      '<label>Pause after <input id="idleMinutes" aria-label="Idle minutes" type="number" min="1" max="180" required value="'+info.idle_minutes+'"> min idle</label></div>'+
      '<p>Active time covers the time inside each map. With Auto-scan on, open your stash within ten minutes of returning to the hideout to link your inventory to the map. F8 updates stash tabs only.</p>'+
      '<section><h3>Permanent inventory exclusions</h3>'+
      '<p>Skip these supplies in every slot when calculating map loot and biggest drops. Your stash and total wealth stay intact.</p>'+
      '<datalist id="supplyNames">'+choices.map(i=>'<option value="'+esc(i.name)+'"></option>').join('')+'</datalist>'+
      '<div id="excludedItems"></div><div class="line"><input id="excludeName" list="supplyNames" autocomplete="off" placeholder="Find an item to exclude" aria-label="Item to exclude">'+
      '<button id="excludeAdd" type="button">Exclude</button></div><p class="muted">Recognized waystones, tablets and equipment are skipped. There are no automatic map charges.</p></section>'+
      '<div class="actions line"><button type="submit" class="primary">Save settings</button><span class="alert" role="alert"></span></div></form>');
    const error=$('#trackingForm .alert');
    function exclusionsList(){
      $('#excludedItems').innerHTML=[...exclusions].map(id=>'<button type="button" data-include="'+esc(id)+'" title="Include this item in loot">'+
        cell({id,name:catalog.get(id)||info.custom[id]||id})+'<span>×</span></button>').join('');
    }
    exclusionsList();
    $('#excludedItems').onclick=e=>{
      const button=e.target.closest('button');
      if(button){exclusions.delete(button.dataset.include);exclusionsList();}
    };
    $('#excludeAdd').onclick=()=>{
      const name=$('#excludeName'), id=choices.find(i=>i.name.toLowerCase()===name.value.trim().toLowerCase())?.id;
      if(!id){error.textContent='Select an item from the catalogue.';return;}
      exclusions.add(id);name.value='';error.textContent='';exclusionsList();
    };
    $('#excludeName').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('#excludeAdd').click();}};
    $('#trackingForm').onsubmit=async e=>{
      e.preventDefault();
      if($('#excludeName').value.trim()){ $('#excludeAdd').click();if($('#excludeName').value.trim())return; }
      try{
        await api('tracking',{exclude:[...exclusions],idle_minutes:$('#idleMinutes').valueAsNumber});
        $('#dialog').close();
        if(current()==='history')refreshActivity();else renderStash();
        notify('Tracking settings saved.');
      }catch(err){error.textContent=err.message;}
    };
  }

  function slotImage(button,encoded,urls,key,description){
    if(!encoded)return;
    if(!urls.has(key)){
      try{
        const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
        urls.set(key,URL.createObjectURL(new Blob([bytes],{type:'image/jpeg'})));
      }catch{return;}
    }
    const image=new Image();
    image.alt=description;
    image.loading='lazy';
    image.onload=()=>{
      button.disabled=false;
      button.title='Click to enlarge the slot';
      button.removeAttribute('aria-label');
      button.setAttribute('aria-expanded','false');
    };
    image.onerror=()=>{button.textContent='—';};
    button.replaceChildren(image);
    image.src=urls.get(key);
  }

  // Keep images out of routine scan responses. Only the chosen reading owns
  // object URLs, and only visible rows need to decode their slot images.
  function reviewImages(rows){
    const dialog=$('#dialog'), guide=$('#reviewGuide');
    let active;
    function release(){
      if(active) for(const url of active.urls.values()) URL.revokeObjectURL(url);
      active=null;
    }
    dialog.addEventListener('close',release,{once:true});
    return async function display(entry){
      if(active?.entry!==entry){
        release();
        const request=active={entry,urls:new Map()};
        const {s,p}=entry;
        guide.textContent='Scores measure icon similarity.';
        const images=await api('review-images/'+encodeURIComponent(s.id)+'/'+encodeURIComponent(p.kind)).catch(()=>({}));
        if(request!==active||!dialog.open||!rows.isConnected)return;
        request.images=images;
        guide.textContent=(Object.keys(images).length?
          'Click a slot on the left to enlarge it. Compare it with the catalogue icon beside the name.':
          'No original slot images are available for this reading. Icons beside names come from the catalogue.')+
          ' Scores measure icon similarity.';
      }
      if(!active.images)return;
      // Fill the current rows in place so a late response never resets an edit.
      for(const button of rows.querySelectorAll('.reviewThumb')){
        const key=button.dataset.slot;
        slotImage(button,active.images[key],active.urls,key,'Original slot '+button.dataset.location);
      }
    };
  }

  const examples=n=>n+' example'+(n===1?'':'s');
  async function readLibrary(file){
    if(file.size>32*1024*1024)throw new Error('Choose a learning library of 32 MiB or less.');
    const text=await file.text();
    let payload;
    try{payload=JSON.parse(text);}
    catch{throw new Error('Invalid JSON. Choose a learning library exported by Atlas Ledger.');}
    if(payload?.format!=='atlas-ledger-learning'||!Array.isArray(payload.entries))
      throw new Error('Choose a learning library exported by Atlas Ledger.');
    if(payload.version!==1)throw new Error('This learning library version is unsupported. Update Atlas Ledger and try again.');
    return payload;
  }
  async function exportLibrary(){
    const payload=await api('learning/export');
    const blob=new Blob([JSON.stringify(payload)],{type:'application/json'});
    const link=document.createElement('a');
    link.download='Atlas Ledger learning.json';
    link.href=URL.createObjectURL(blob);
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    return payload.entries.length;
  }

  async function openReview(ids=null){
    let learned,scans;
    try{[learned,scans]=await Promise.all([api('learning'),api('scans')]);}
    catch(e){notify(e.message,true);return;}
    const panels=[];
    for(const s of scans.slice().reverse()){
      for(const p of [s.inventory,s.tab]){
        if(!p?.items?.length||ids&&(p!==s.inventory||!ids.includes(s.id)))continue;
        if(!p.items.some(i=>i.row!=null&&i.col!=null))continue;
        panels.push({s,p});
      }
    }
    const latest=new Set(), fresh=panels.filter(({p})=>!latest.has(p.kind)&&latest.add(p.kind));
    const count=p=>p.items.filter(checkMatch).length;
    const start=(ids?panels:fresh).findIndex(({p})=>count(p)>0);
    const first=start<0?0:panels.indexOf((ids?panels:fresh)[start]);
    modal('Review matches','<div id="matchDialog">'+
      '<div class="line spread"><div class="segment"><button id="viewReadings" aria-pressed="true">Scans</button>'+
      '<button id="viewLearned" aria-pressed="false">Learned items</button></div><span class="muted" id="lessonCount"></span></div>'+
      '<div id="matchScans"><p id="reviewGuide"></p>'+
      '<div class="line"><select id="reviewPanel" aria-label="Choose reading"></select>'+
      '<label><input type="checkbox" id="flaggedOnly"> Flagged only</label></div>'+
      '<div id="reviewRows"></div><small id="reviewInfo"></small></div>'+
      '<div id="learningLibrary" hidden>'+
      '<div id="starterLibrary" hidden><label><input id="useStarter" type="checkbox">Use built-in examples</label>'+
      '<details><summary id="starterCount"></summary><div id="starterRows"></div></details>'+
      '<p>These examples work automatically. Your own lessons take priority. You can turn off the built-in examples for all profiles.</p></div>'+
      '<h3>Your learning library</h3>'+
      '<p>All profiles share your lessons. Exports include only your own examples, with stack counts hidden. They exclude profile names, scan history and full screenshots.</p>'+
      '<div class="line"><button id="exportLearning">Export learning library</button>'+
      '<button id="importLearning">Import learning library</button><span class="muted">JSON · up to 32 MiB</span>'+
      '<input type="file" id="learningFile" hidden accept=".json,application/json" aria-label="Learning library JSON"></div>'+
      '<small id="learningStatus" role="status"></small><div id="learnedRows"></div></div>'+
      '<p class="alert" role="alert"></p></div>');
    const picker=$('#reviewPanel'), flag=$('#flaggedOnly'), error=$('#matchDialog .alert');
    function panelText({s,p}){
      return [labels[p.kind],date(s.when),s.method||'Import',count(p)?count(p)+' flagged':''].filter(Boolean).join(' · ');
    }
    panels.forEach((entry,index)=>picker.add(new Option(panelText(entry),index)));
    picker.disabled=!panels.length;
    picker.selectedIndex=first;
    flag.checked=!!panels[first]&&count(panels[first].p)>0;
    const rows=$('#reviewRows'), displayImages=reviewImages(rows);
    $('#matchDialog').addEventListener('click',e=>{
      const button=e.target.closest('.reviewThumb');
      if(!button||button.disabled)return;
      const expand=button.getAttribute('aria-expanded')!=='true';
      button.setAttribute('aria-expanded',String(expand));
      button.title=expand?'Click to shrink the slot':'Click to enlarge the slot';
      if(expand)button.scrollIntoView({block:'nearest'});
    });
    function show(){
      const entry=panels[picker.selectedIndex];
      error.textContent='';
      if(!entry){rows.innerHTML='<p>No recent slots to review. Press F8 on a stash tab in PoE 2. For inventory, open your stash in the hideout with Auto-scan on or import a screenshot.</p>';return;}
      const {p}=entry;
      const list=p.items.map((item,index)=>({item,index})).filter(({item:i})=>i.row!=null&&i.col!=null&&(!flag.checked||checkMatch(i)));
      rows.innerHTML=list.map(({item:i,index})=>{
        const score=Number.isFinite(i.confidence)?Math.round(i.confidence*100)+'%':'—';
        const text=i.confirmed?'Confirmed':i.count_uncertain?'Check count':i.review_reason||(!valid(i)?(i.id?'Check count':'Check item'):
          checkMatch(i)?'Low similarity':i.learned?'Learned':'Matched');
        const teach=i.fingerprint&&!i.ignored;
        return '<form class="reviewRow" data-index="'+index+'"><div class="reviewSlot">'+
          '<button type="button" class="reviewThumb" disabled data-slot="'+esc(i.row+':'+i.col)+'" data-location="'+esc(location(i))+'" '+
          'aria-label="Original slot unavailable" title="Original slot unavailable">—</button>'+
          '<div class="reviewLabel"><b>'+esc(location(i))+'</b>'+
          '<span class="'+(checkMatch(i)?'warn':'muted')+'">'+esc(text)+(i.confirmed?'':' · '+score)+'</span></div></div>'+
          '<div class="reviewInput">'+(catalog.has(i.id)?'<img alt="Catalogue match" title="Catalogue match" src="/icon/'+encodeURIComponent(i.id)+'">':'<span>?</span>')+
          '<input class="correctName" required list="catalog" aria-label="Item name" maxlength="160" placeholder="Item name" value="'+esc(i.id?i.name:'')+'"></div>'+
          '<input type="number" class="correctQty" min="1" step="1" required aria-label="Quantity" placeholder="Qty" value="'+(i.quantity??'')+'">'+
          '<button value="correct" title="Correct this scan only">Save</button>'+
          '<button value="teach" class="primary" '+(teach?'title="Save and teach future scans"':'disabled title="Teach from a new scan of a single item"')+'>Teach</button></form>';
      }).join('')||'<p>No flagged slots in this reading.</p>';
      displayImages(entry);
      $('#reviewInfo').textContent=p.items.some(i=>i.fingerprint)?
        'Save corrects this reading only. Teach also keeps the icon signature and any available thumbnail until you forget the example. Stash matches must be in the same slot.':
        'This reading has no icon signatures. You can save corrections now or teach from a new scan.';
    }
    const library=$('#learningLibrary'), lessonRows=$('#learnedRows'), status=$('#learningStatus');
    const input=$('#learningFile'), dialog=$('#dialog'), urls=new Map();
    const starter=$('#starterRows'), useStarter=$('#useStarter');
    function releaseLessons(){
      for(const url of urls.values())URL.revokeObjectURL(url);
      urls.clear();
      lessonRows.replaceChildren();
      starter.replaceChildren();
    }
    dialog.addEventListener('close',releaseLessons,{once:true});
    function lessons(){
      if(!dialog.open||!library.isConnected)return;
      const included=learned.starter||[];
      $('#lessonCount').textContent=learned.entries.length+' personal'+
        (included.length?' · '+included.length+' built in'+(learned.starter_enabled?'':' (off)'):'');
      if(library.hidden)return;
      releaseLessons();
      $('#starterLibrary').hidden=!included.length;
      useStarter.checked=!!learned.starter_enabled;
      $('#starterCount').textContent='View '+examples(included.length);
      starter.innerHTML=included.map(e=>'<div class="line"><button type="button" class="reviewThumb" disabled>—</button>'+
        '<div>'+esc(e.name)+'<small>'+esc(e.kind==='inventory'?'Inventory':labels[e.kind]+' · '+location(e))+'</small></div></div>').join('');
      starter.querySelectorAll('.reviewThumb').forEach((button,index)=>{
        const e=included[index];
        slotImage(button,e.thumbnail,urls,'starter-'+index,'Included example for '+e.name);
      });
      lessonRows.innerHTML=learned.entries.map(e=>'<div class="line">'+
        '<button type="button" class="reviewThumb" disabled aria-label="Saved thumbnail unavailable" title="Saved thumbnail unavailable">—</button>'+
        '<div>'+cell({id:e.item_id,name:e.name})+
        '<small>'+esc(labels[e.kind]+' · '+location(e)+' · '+date(e.when))+'</small></div>'+
        '<button data-forget="'+esc(e.id)+'" aria-label="Forget '+esc(e.name)+'">Forget</button></div>').join('')||
        '<p>Choose Teach on a scanned slot or import a learning library to add your first example.</p>';
      lessonRows.querySelectorAll('.reviewThumb').forEach((button,index)=>{
        const e=learned.entries[index];
        slotImage(button,e.thumbnail,urls,e.id,'Saved slot for '+e.name+' at '+location(e));
      });
    }
    function mode(teach){
      if(teach===!library.hidden)return;
      $('#viewReadings').setAttribute('aria-pressed',String(!teach));$('#viewLearned').setAttribute('aria-pressed',String(teach));
      library.hidden=!teach;$('#matchScans').hidden=teach;error.textContent='';
      if(teach)lessons();else releaseLessons();
    }
    $('#viewReadings').onclick=()=>mode(false);$('#viewLearned').onclick=()=>mode(true);
    async function libraryAction(action){
      const buttons=$$('#viewReadings, #viewLearned, #exportLearning, #importLearning, #useStarter, #learnedRows [data-forget]');
      buttons.forEach(b=>b.disabled=true);
      error.textContent=status.textContent='';
      try{await action();}
      catch(err){error.textContent=err.message;}
      finally{buttons.forEach(b=>b.disabled=false);}
    }
    useStarter.onchange=()=>libraryAction(async()=>{
      try{
        learned=await api('learning/starter',{enabled:useStarter.checked});
        status.textContent='Built-in examples '+(learned.starter_enabled?'enabled':'disabled')+' for future scans.';
        lessons();
      }finally{useStarter.checked=!!learned.starter_enabled;}
    });
    $('#exportLearning').onclick=()=>libraryAction(async()=>{
      const count=await exportLibrary();
      status.textContent='Download started for '+examples(count)+'.';
    });
    $('#importLearning').onclick=()=>input.click();
    input.onchange=()=>{
      const file=input.files[0];
      input.value='';
      if(!file)return;
      libraryAction(async()=>{
        const payload=await readLibrary(file);
        if(!dialog.open||!library.isConnected)return;
        if(!confirm('Import '+examples(payload.entries.length)+' from “'+file.name+'”? Existing examples will be kept. Only import files you trust.'))return;
        const {added,skipped,thumbnails}=await api('learning/import',payload);
        status.textContent=added+' added · '+skipped+' skipped · '+thumbnails+' thumbnail'+(thumbnails===1?'':'s')+' imported.';
        learned=await api('learning');
        lessons();
      });
    };
    lessonRows.onclick=e=>{
      const id=e.target.dataset.forget;
      if(id)libraryAction(async()=>{
        learned=await api('learning',{action:'forget',id});
        lessons();
      });
    };
    rows.onsubmit=async e=>{
      e.preventDefault();
      const f=e.target,n=picker.selectedIndex,entry=panels[n],{p,s}=entry;
      const i=p.items[Number(f.dataset.index)], action=e.submitter?.value||'correct';
      const correction={action,scan_id:s.id,kind:p.kind,row:i.row,col:i.col,
        quantity:f.querySelector('.correctQty').valueAsNumber,name:f.querySelector('.correctName').value};
      f.querySelectorAll('button[value]').forEach(b=>b.disabled=true);
      try{
        const result=await api('learning',correction);
        entry.p=p.kind==='inventory'?result.inventory:result.tab;
        picker.options[n].textContent=panelText(entry);
        db.scans=await api('scans');
        if(action==='teach')learned=await api('learning');
        renderStash();show();lessons();
        $('#reviewInfo').textContent=action==='teach'?'Saved and learned. Future matches will use this example.':'Correction saved to this scan.';
      }catch(err){show();error.textContent=err.message;}
    };
    picker.onchange=()=>{flag.checked=count(panels[picker.selectedIndex].p)>0;show();};
    flag.onchange=show;show();lessons();
  }
  return {openTracking,openReview,checkMatch,reviewBadge};
})();
