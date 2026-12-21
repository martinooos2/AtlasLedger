'use strict';

// These summaries use the saved inventory snapshots, independent of the
// selected stash tabs and the manual comparisons further down the page.
const {wireActivity,refreshActivity}=(()=>{
  let data, selectedId=null, period='today', version=0, poll;
  const visible=()=>!document.hidden && $('#history')?.hidden===false;
  const tone=n=>n>0?'gain':n<0?'loss':'';
  const shortDate=new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
  const stamp=t=>t?shortDate.format(new Date(t)):'';
  const elapsed=s=>{
    if(s==null)return '—';
    s=Math.max(0,Math.floor(s));
    if(s>=3600)return Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m';
    if(s>=60)return Math.floor(s/60)+'m '+s%60+'s';
    return s+'s';
  };

  // Leave the picker and scrollable lists intact during timer updates.
  const rendered=new Map();
  function update(id,html) {
    if(rendered.get(id)===html)return;
    $(id).innerHTML=html;
    rendered.set(id,html);
  }

  function runRow(r) {
    const name=(r.name||'Map')+(r.count>1?' · '+num(r.count)+' maps':'');
    const time=stamp(r.start||r.when);
    const value=r.inventory_div==null?'Unpriced':compactDiv(r.inventory_div,true);
    const missing=r.when?'No snapshot':'In map';
    const content='<span class="runTitle">'+esc(name)+(r.partial&&r.id!=null?' <small class="warn">Partial</small>':'')+'</span>'+
      '<span class="runWhen">'+esc(time)+'</span><span class="runTime">'+elapsed(r.seconds)+'</span>'+
      '<span class="runNet '+(r.id==null?'muted':tone(r.inventory_div))+'">'+(r.id==null?missing:value)+'</span>';
    const detail=esc(name)+' · '+esc(time)+' · Revenue '+compactDiv(r.revenue_div)+
      ' · Costs '+compactDiv(r.cost_div)+(r.partial?' · Partial estimate':'');
    if(r.id==null)return '<div class="runLine muted" title="'+detail+'">'+content+'</div>';
    return '<button class="runLine" data-open-scan="'+esc(r.id)+'" title="Open snapshot · '+detail+'">'+content+'</button>';
  }

  function sessions() {
    const {enabled,log,idle_minutes}=data;
    const latest=data.sessions[0];
    const session=data.sessions.find(s=>String(s.id)===selectedId)||latest;
    if(session===latest)selectedId=null;
    const state=!enabled?'Off':session?.status||'Waiting';
    if($('#activityStatus').textContent!==state)$('#activityStatus').textContent=state;
    $('#activityStatus').className=state==='Active'?'gain':state==='Paused'?'warn':'muted';
    const picker=$('#sessionPicker');
    picker.hidden=!session;
    update('#sessionPicker',data.sessions.map((s,i)=>'<option value="'+esc(s.id)+'">'+
      esc((i===0?'Latest · ':'')+s.name+' · '+stamp(s.start)+' · '+compactDiv(s.net_div,true))+'</option>').join(''));
    if(session&&picker.value!==String(session.id))picker.value=session.id;
    $('#activityNote').hidden=!enabled;
    $('#activityNote').textContent=(log?'Client log':'Estimated from scans')+' · Pauses after '+idle_minutes+' min idle';
    $('#activityPartial').hidden=!session?.partial;
    $('#activityRunHead').hidden=!session?.runs.length;
    $('#activityStats').hidden=!session;
    if(!session) {
      update('#activityRuns','<p class="activityEmpty">'+(enabled?
        (log?'Your first farming session will appear here when you start mapping.':
          'Focus PoE 2 and enter your hideout so the game log (Client.txt) can confirm your area.'):
        'Automatic sessions are off.')+'</p>');
      return;
    }
    const hourly=session.seconds>0&&session.net_div!=null?session.net_div*3600/session.seconds:null;
    update('#activityStats',metric('Maps',num(session.maps))+metric('Active time',elapsed(session.seconds))+
      metric('Net / hour',compactDiv(hourly,true),tone(hourly))+
      metric('Revenue',compactDiv(session.revenue_div))+metric('Costs',compactDiv(session.cost_div))+
      metric('Net',compactDiv(session.net_div,true),tone(session.net_div)));
    update('#activityRuns',session.runs.map(runRow).join('')||
      '<p class="activityEmpty">After a map, open your stash in the hideout with Auto-scan on to record your inventory.</p>');
  }

  function dropRow(d,index) {
    const item=catalog.has(d.item_id)?'<img alt="" src="/icon/'+encodeURIComponent(d.item_id)+'">':'<span class="blank">?</span>';
    const description=esc([d.source,stamp(d.when)].filter(Boolean).join(' · '));
    return '<button data-open-scan="'+esc(d.id)+'" title="Open snapshot · '+esc(d.name)+' · '+description+
      ' · '+compactDiv(d.price)+' each"><span class="dropRank">'+(index+1)+'</span>'+item+
      '<span class="dropText"><span>'+esc(d.name)+'</span><small>'+description+'</small></span>'+
      '<span class="dropQty">×'+num(d.quantity)+'</span><b>'+compactDiv(d.value)+'</b></button>';
  }

  function drops() {
    const now=Date.now(), start=new Date(now);
    start.setHours(0,0,0,0);
    if(period==='week')start.setDate(start.getDate()-(start.getDay()+6)%7);
    const min=period==='all'?-Infinity:start.getTime();
    const ranked=data.drops.filter(d=>{
      const t=Date.parse(d.when);
      return d.value>0 && d.quantity>0 && t>=min && t<=now;
    }).sort((a,b)=>b.value-a.value).slice(0,10);
    const ranges={today:'Since midnight',week:'Since Monday',all:'All saved snapshots'};
    $('#dropScope').textContent='Top 10 stacks by value · '+ranges[period];
    update('#activityDrops',ranked.map(dropRow).join('')||
      '<p class="activityEmpty">No priced loot in this period. New drops come from inventory snapshots.</p>');
  }

  async function refreshActivity() {
    clearTimeout(poll);
    const order=++version;
    if(!visible())return;
    try {
      await priceQueue;
      if(order!==version||!visible())return;
      const result=await api('activity');
      if(order!==version||!visible())return;
      data=result;
      sessions();
      drops();
      $('#activityError').hidden=true;
    } catch(e) {
      if(order!==version||!visible())return;
      $('#activityError').hidden=false;
      $('#activityError').textContent='Could not refresh automatic sessions and drops. '+e.message;
    } finally {
      if(order===version&&visible())poll=setTimeout(refreshActivity,10000);
    }
  }

  function wireActivity() {
    $('#activity').innerHTML=`
      <p class="warn" id="activityError" role="status" hidden></p>
      <section class="summaryBox" aria-label="Automatic sessions">
        <div class="summaryTop"><h2>Automatic sessions</h2><span id="activityStatus" role="status"></span>
          <button class="link" id="activitySettings">Tracking settings</button></div>
        <div class="activityLine"><select id="sessionPicker" aria-label="Choose a farming session" hidden></select></div>
        <div id="activityStats" hidden></div>
        <div id="activityTable">
          <div id="activityRunHead" class="runLine" hidden><span>Map</span><span class="runWhen">Started</span>
            <span class="runTime">Time</span><span class="runNet">Net</span></div>
          <div id="activityRuns"></div>
        </div>
        <div class="activityLine"><p id="activityNote"></p>
          <small id="activityPartial" class="warn" hidden>Partial estimate</small></div>
      </section>
      <section class="summaryBox" aria-label="Biggest drops">
        <div class="summaryTop"><h2>Biggest drops</h2>
          <div class="segment" role="group" aria-label="Drop period">
            <button data-period="today" aria-pressed="true">Today</button>
            <button data-period="week" aria-pressed="false">This week</button>
            <button data-period="all" aria-pressed="false">All time</button>
          </div>
        </div>
        <p id="dropScope"></p>
        <div id="activityDrops"></div>
      </section>`;
    $('#activitySettings').onclick=()=>openTracking();
    $('#sessionPicker').onchange=e=>{
      selectedId=e.target.value;
      sessions();
      $('#activityTable').scrollTop=0;
    };
    $('#activity').onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      if(button.hasAttribute('data-open-scan'))revealSnapshot(button.dataset.openScan);
      if(button.dataset.period) {
        period=button.dataset.period;
        for(const b of $$('#activity [data-period]'))b.setAttribute('aria-pressed',String(b===button));
        if(data)drops();
        $('#activityDrops').scrollTop=0;
      }
    };
    document.addEventListener('visibilitychange',refreshActivity);
    if(visible())refreshActivity();
  }
  return {wireActivity,refreshActivity};
})();
