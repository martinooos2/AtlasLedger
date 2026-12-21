'use strict';

// First launch stops here before any timers, automatic scans or edits start.
function setupProfiles(){
  const button=$('#manageProfiles'), info=db.profiles;
  const active=info.profiles.find(p=>p.id===info.active);
  button.hidden=false;
  button.title='Manage profiles · '+active.name;
  $('#profileName').textContent=active.name;
  button.onclick=()=>openProfiles(db.profiles);
  if(info.pending)openProfiles(info);
  else {
    try {
      const result=sessionStorage.getItem('profileResult');
      sessionStorage.removeItem('profileResult');
      if(result)notify(result);
    } catch { /* The active profile is also visible in the sidebar. */ }
  }
}

function openProfiles(info){
  const first=info.pending, dialog=$('#dialog'), checked=new Set();
  if(first&&info.candidates.length===1)checked.add(info.candidates[0].id);
  modal(first?'Bring your history with you':'Profiles',
    '<div id="profiles"><p>'+(first?'Scanning will start after you choose a profile. ':'')+
    'Each profile keeps its own scans, prices and sessions. All profiles share your learned items.</p>'+
    '<div class="spread"><h3>Older installations</h3><button class="link" id="rescanProfiles">Check again</button></div>'+
    '<p>Exit older copies first. Select the folders to copy. Their originals stay untouched.</p>'+
    '<div id="profileFolders"></div>'+
    '<form id="findProfile"><input id="profilePath" type="text" required autocomplete="off" spellcheck="false" '+
    'aria-label="Older Atlas Ledger folder" placeholder="Paste an old Atlas Ledger or local folder path">'+
    '<button>Find folder</button></form>'+
    '<label for="openProfile">Profile to open</label><select id="openProfile"></select>'+
    '<p id="profileSource"></p><p id="profileHint">Existing lessons take priority. If two imports disagree, the profile you open is checked first.</p>'+
    '<div class="profileStorage"><span>Saved on this PC</span> <span>'+esc(info.root)+'</span></div>'+
    '<div class="profileActions"><p id="profileMessage" role="status"></p><div class="line">'+
    (first?'<button id="freshProfile">Start fresh</button>':'<button id="cancelProfiles">Cancel</button>')+
    '<button class="primary" id="applyProfiles"></button></div></div></div>');
  const folders=$('#profileFolders'), select=$('#openProfile'), path=$('#profilePath');
  const message=$('#profileMessage'), apply=$('#applyProfiles'), close=$('#close');
  let working=false;
  close.hidden=first;
  const prevent=e=>{if(first||working)e.preventDefault();};
  dialog.addEventListener('cancel',prevent);
  dialog.addEventListener('close',()=>{
    dialog.removeEventListener('cancel',prevent);
    close.hidden=false;
  },{once:true});
  if(!first)$('#cancelProfiles').onclick=()=>dialog.close();

  function selected(){
    const profile=[...info.profiles,...info.candidates].find(p=>p.id===select.value);
    $('#profileSource').hidden=!profile.source;
    $('#profileSource').textContent=profile.source?'Imported from '+profile.source:'';
    $('#profileHint').hidden=!checked.size;
    apply.disabled=working||(!checked.size&&select.value===info.active);
    apply.textContent=checked.size?'Import & open':'Open profile';
  }
  function options(preferred){
    const imports=info.candidates.filter(c=>checked.has(c.id));
    const choices=[...imports,...info.profiles];
    select.replaceChildren(...choices.map(p=>{
      const duplicate=choices.some(other=>other.id!==p.id&&other.name===p.name);
      const label=duplicate?(p.path||p.source||p.name):p.name;
      return new Option(label+(p.path?' · Import':p.id===info.active&&!first?' · Current':''),p.id);
    }));
    select.value=choices.some(p=>p.id===preferred)?preferred:imports[0]?.id||info.active;
    selected();
  }
  function showFolders(preferred){
    folders.innerHTML=info.candidates.map(c=>
      '<label><input type="checkbox" value="'+esc(c.id)+'" '+(checked.has(c.id)?'checked':'')+'>'+
      '<span><b>'+esc(c.name)+'</b><small>'+esc(c.path)+'</small></span></label>').join('')||
      '<p>No other folders found. You can enter a path below.</p>';
    options(preferred);
  }
  folders.onchange=e=>{
    const key=e.target.value, prefer=e.target.checked&&!checked.size;
    if(e.target.checked)checked.add(key);else checked.delete(key);
    options(prefer?key:select.value);
  };
  select.onchange=selected;
  function wait(busy,text){
    working=busy;
    for(const el of $$('#profiles button, #profiles input, #profiles select, #close'))el.disabled=busy;
    message.classList.remove('bad');
    message.textContent=text;
    selected();
  }
  function failure(error){
    wait(false,error.message);
    message.classList.add('bad');
  }
  async function discover(value){
    const preferred=select.value;
    wait(true,'Checking folders…');
    try{
      info=db.profiles=await api('profiles/discover',{path:value});
      for(const id of checked)if(!info.candidates.some(c=>c.id===id))checked.delete(id);
      if(info.found){checked.add(info.found);path.value='';}
      showFolders(info.found||preferred);
      wait(false,info.found?'Folder selected for import.':'Folders checked.');
    }catch(error){failure(error);}
  }
  $('#findProfile').onsubmit=e=>{e.preventDefault();discover(path.value.trim());};
  $('#rescanProfiles').onclick=()=>discover('');
  async function save(fresh){
    if(working)return;
    if(!first){
      if(importBusy||busy||saving){failure(new Error('Finish your current import or save before switching profiles.'));return;}
      if(!confirm('Reopen the dashboard with this profile? Unsaved Farming edits will be lost and folder watching will stop.'))return;
    }
    const active=fresh?info.active:select.value;
    const imports=fresh?[]:[...checked].sort((a,b)=>Number(b===active)-Number(a===active));
    wait(true,imports.length?'Copying profiles and merging learned items…':'Opening profile…');
    try{
      await priceQueue;
      const result=await api('profiles/apply',{active,imports});
      try{
        sessionStorage.setItem('profileResult',imports.length?
          'Imported '+imports.length+' profile'+(imports.length===1?'':'s')+'. Learned items · '+
          result.added+' added · '+result.skipped+' skipped · '+result.thumbnails+' thumbnails saved.':'Profile opened.');
      }catch{ /* Storage may be disabled in the browser. */ }
      location.reload();
    }catch(error){failure(error);}
  }
  apply.onclick=()=>save(false);
  if(first)$('#freshProfile').onclick=()=>save(true);
  showFolders();
}
