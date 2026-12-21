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
      '<div id="matchScans"><p>Scores measure icon similarity. Check flagged items and unreadable counts. Teach remembers the icon and reads the quantity again on future scans.</p>'+
      '<div class="line"><select id="reviewPanel" aria-label="Choose reading"></select>'+
      '<label><input type="checkbox" id="flaggedOnly"> Flagged only</label></div>'+
      '<div id="reviewRows"></div><small id="reviewInfo"></small></div><div id="learnedRows" hidden></div>'+
      '<p class="alert" role="alert"></p></div>');
    const picker=$('#reviewPanel'), flag=$('#flaggedOnly'), error=$('#matchDialog .alert');
    function panelText({s,p}){
      return [labels[p.kind],date(s.when),s.method||'Import',count(p)?count(p)+' flagged':''].filter(Boolean).join(' · ');
    }
    panels.forEach((entry,index)=>picker.add(new Option(panelText(entry),index)));
    picker.disabled=!panels.length;
    picker.selectedIndex=first;
    flag.checked=!!panels[first]&&count(panels[first].p)>0;
    const rows=$('#reviewRows');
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
        return '<form class="reviewRow" data-index="'+index+'"><div class="reviewLabel"><b>'+location(i)+'</b>'+
          '<span class="'+(checkMatch(i)?'warn':'muted')+'">'+esc(text)+(i.confirmed?'':' · '+score)+'</span></div>'+
          '<div class="reviewInput">'+(catalog.has(i.id)?'<img alt="" src="/icon/'+encodeURIComponent(i.id)+'">':'<span>?</span>')+
          '<input class="correctName" required list="catalog" aria-label="Item name" maxlength="160" placeholder="Item name" value="'+esc(i.id?i.name:'')+'"></div>'+
          '<input type="number" class="correctQty" min="1" step="1" required aria-label="Quantity" placeholder="Qty" value="'+(i.quantity??'')+'">'+
          '<button value="correct" title="Correct this scan only">Save</button>'+
          '<button value="teach" class="primary" '+(teach?'title="Save and teach future scans"':'disabled title="Teach from a new scan of a single item"')+'>Teach</button></form>';
      }).join('')||'<p>No flagged slots in this reading.</p>';
      $('#reviewInfo').textContent=p.items.some(i=>i.fingerprint)?
        'Save corrects this reading only. Teach also saves a local icon signature. Stash matches must be in the same slot.':
        'This reading has no icon signatures. You can save corrections now or teach from a new scan.';
    }
    function lessons(){
      $('#lessonCount').textContent=learned.entries.length+' saved examples';
      $('#learnedRows').innerHTML=learned.entries.map(e=>'<div class="line"><div>'+cell({id:e.item_id,name:e.name})+
        '<small>'+esc(labels[e.kind]+' · '+location(e)+' · '+date(e.when))+'</small></div><button data-forget="'+esc(e.id)+'">Forget</button></div>').join('')||
        '<p>Choose Teach on a scanned slot to save your first example.</p>';
    }
    function mode(teach){
      $('#viewReadings').setAttribute('aria-pressed',String(!teach));$('#viewLearned').setAttribute('aria-pressed',String(teach));
      $('#learnedRows').hidden=!teach;$('#matchScans').hidden=teach;error.textContent='';
    }
    $('#viewReadings').onclick=()=>mode(false);$('#viewLearned').onclick=()=>mode(true);
    $('#learnedRows').onclick=async e=>{
      if(!e.target.dataset.forget)return;
      try{learned=await api('learning',{action:'forget',id:e.target.dataset.forget});lessons();}
      catch(err){error.textContent=err.message;}
    };
    rows.onsubmit=async e=>{
      e.preventDefault();
      const f=e.target,n=picker.selectedIndex,entry=panels[n],{p,s}=entry;
      const i=p.items[Number(f.dataset.index)], action=e.submitter?.value||'correct';
      const correction={action,scan_id:s.id,kind:p.kind,row:i.row,col:i.col,
        quantity:f.querySelector('.correctQty').valueAsNumber,name:f.querySelector('.correctName').value};
      f.querySelectorAll('button').forEach(b=>b.disabled=true);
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
