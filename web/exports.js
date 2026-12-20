'use strict';

// Keep numbers numeric in Excel. Escape text separately, including custom item
// and tab names that can otherwise be interpreted as spreadsheet formulas.
function downloadItemsCsv(items, filename='Atlas Ledger.csv') {
  if(!items.length) return notify('Choose at least one item to export.',true);
  const field=value=>{
    if(typeof value==='number') return Number.isFinite(value)?String(value):'';
    const text=String(value??'');
    const safe=/^[\s\x00-\x1f]*[=+\-@＝＋－＠]|^[\t\r\n]/u.test(text)?"'"+text:text;
    return '"'+safe.replaceAll('"','""')+'"';
  };
  const rows=[['Name','Tab','Quantity','Unit price (div)','Total (div)']];
  for(const item of items) {
    const location=item.kind?stashName(item.kind)||item.kind:'';
    rows.push([item.name,location,item.quantity,item.price,item.value]);
  }
  const csv=rows.map(row=>row.map(field).join(',')).join('\r\n');
  const blob=new Blob(['\ufeff',csv,'\r\n'],{type:'text/csv;charset=utf-8'});
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);
  link.download=filename;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}

function openSale(items,test=false) {
  const priced=items.filter(i=>i.quantity>0 && Number.isFinite(i.price) && i.price>0);
  if(!priced.length) return notify('Select items with a positive price to prepare a sale.',true);
  const total=priced.reduce((sum,i)=>sum+i.price*i.quantity,0);
  const skipped=items.length-priced.length;
  modal('Sell selected items',
    '<div class="ledgerExport">'+
    '<p>'+(test?'Test scans · ':'')+'Prepare a local sale list. Nothing is listed in the game.'+
    (skipped?' Skipped '+num(skipped)+' rows without a positive price.':'')+'</p>'+
    '<div class="tradeFields"><div>Selected total<strong>'+num(total,6)+' div</strong></div>'+
    '<label>Discount (%)<input type="number" id="saleDiscount" min="0" max="100" step="any" value="0" required></label>'+
    '<div>Asking price<strong id="askTotal" class="good"></strong></div></div>'+
    '<textarea id="saleList" readonly spellcheck="false" aria-label="Sale list" rows="'+Math.min(11,priced.length+2)+'"></textarea>'+
    '<div role="status" id="saleStatus"></div><div class="line exportActions">'+
    '<button id="saleCsv">Download CSV</button><button class="primary" id="copySale">Copy sale list</button></div></div>');
  const input=$('#saleDiscount'), area=$('#saleList'), copy=$('#copySale'), csv=$('#saleCsv'), status=$('#saleStatus');
  let offer;
  function update() {
    const valid=input.checkValidity();
    status.textContent=valid?'':'Enter a discount from 0 to 100%.';
    csv.disabled=copy.disabled=!valid;
    $('#askTotal').textContent=valid?num(total*(1-input.valueAsNumber/100),6)+' div':'—';
    area.value='';
    if(!valid) return;
    const factor=1-input.valueAsNumber/100;
    offer=priced.map(i=>({...i,price:i.price*factor,value:i.quantity*i.price*factor}));
    area.value=offer.map(i=>num(i.quantity,0)+' × '+i.name+' · '+compactDiv(i.value)).join('\n')+
      '\n\nBulk total · '+num(total*factor,6)+' div'+(factor===1?'':' ('+input.value+'% off)');
  }
  input.oninput=update;
  update();
  csv.onclick=()=>downloadItemsCsv(offer,'Atlas Ledger sale.csv');
  copy.onclick=async()=>{
    try {
      await navigator.clipboard.writeText(area.value);
      status.textContent='Sale list copied.';
    } catch {
      area.focus();
      area.select();
      status.textContent='Press Ctrl+C to copy the selected list.';
    }
  };
}

// A draft only lives for the lifetime of this exact comparison. Replacing
// either side, resetting, or saving automatically drops the private rates.
function strategyDraft() {
  const draft=pair[0]?.draft;
  return draft && draft===pair[1]?.draft ? draft : null;
}
function farmRate(item) {
  const draft=strategyDraft();
  return draft?.rates.has(item.id)?draft.rates.get(item.id):rate(item);
}
function farmPriceInput(item) {
  if(!strategyDraft()) return priceInput(item);
  if(item.name==='Divine Orb' && farmRate(item)===1) return '1';
  return '<input type="number" step="any" min="0" max="1000000000000" placeholder="Set rate" '+
    'data-strategy-price data-price="'+esc(item.id)+'" value="'+esc(farmRate(item)??'')+'" '+
    'aria-label="'+esc(item.name)+' div per item" title="Price for this Farming draft only">';
}
function changeStrategyPrice(input) {
  const draft=strategyDraft();
  if(!draft) return;
  if(!input.checkValidity()) {
    notify('Enter a non-negative rate.',true);
    input.value=draft.rates.get(input.dataset.price)??'';
    return;
  }
  draft.rates.set(input.dataset.price,input.value===''?null:input.valueAsNumber);
  recalc();
}

function openStrategy(snapshot,items) {
  if(!snapshot || !items.length) return notify('Choose snapshot items to export.',true);
  const gains=items.filter(i=>i.quantity>0), charges=items.filter(i=>i.quantity<0);
  const total=rows=>rows.reduce((sum,i)=>sum+i.quantity*(i.price??0),0);
  const cost=Math.abs(total(charges)), revenue=total(gains);
  const unpriced=items.filter(i=>i.price==null).length;
  const duration=snapshot.seconds!=null?snapshot.seconds/60:(Date.parse(snapshot.when)-Date.parse(snapshot.start))/60000;
  const name=(snapshot.name||snapshot.map_name||'Map loot').slice(0,100);
  const minutes=duration>0?Math.max(.01,Number(duration.toFixed(2))):'';
  modal('Export to strategy',
    '<form class="ledgerExport" id="strategyForm">'+
    '<p>'+esc(date(snapshot.when))+' · '+num(items.length)+' selected rows. Gains become loot and priced losses become costs. Review the draft in Farming before saving.</p>'+
    '<div class="tradeFields"><div>Revenue<strong class="good">'+compactDiv(revenue)+'</strong></div>'+
    '<div>Costs<strong>'+compactDiv(cost)+'</strong></div><div>Net<strong class="'+(revenue<cost?'bad':'good')+'">'+compactDiv(revenue-cost,true)+'</strong></div></div>'+
    '<div class="tradeFields"><label>Strategy<input id="draftStrategy" value="'+esc(name)+'" maxlength="100" required></label>'+
    '<label>Maps / runs<input id="draftMaps" type="number" min="1" max="9007199254740991" step="1" value="'+(snapshot.merged||1)+'" required></label>'+
    '<label>Minutes<input id="draftMinutes" type="number" min="0.01" step="any" value="'+minutes+'" placeholder="Set in Farming"></label></div>'+
    (minutes?'<p>'+(snapshot.seconds!=null?'Minutes use active map time.':'Minutes are estimated from the time between inventory scans.')+'</p>':'')+
    (unpriced||snapshot.unresolved?'<p class="warn">Partial estimate · '+num(unpriced)+' unpriced rows and '+num(snapshot.unresolved||0)+' unresolved stacks excluded from totals.</p>':'')+
    '<div class="alert" role="alert"></div><div class="line exportActions">'+
    '<button type="button" id="strategyCsv">Download CSV</button><button type="submit" class="primary">Open in Farming</button></div></form>');
  $('#strategyCsv').onclick=()=>downloadItemsCsv(items,'Atlas Ledger snapshot.csv');
  $('#strategyForm').onsubmit=e=>{
    e.preventDefault();
    const message=$('#strategyForm .alert');
    if(busy||saving) {
      message.textContent='Wait for the current Farming task to finish.';
      return;
    }
    const strategy=$('#draftStrategy').value.trim();
    if(!strategy) {
      message.textContent='Enter a strategy name.';
      return;
    }
    const hasEdits=timer||pair.some(Boolean)||['#strategy','#maps','#minutes','#cost','#note']
      .some(id=>$(id).value!==$(id).defaultValue);
    if(!saved && hasEdits && !confirm('Replace your current Farming draft? The timer will stop and unsaved edits will be lost.')) return;
    // The Farming ledger accepts one price per ID. Merged snapshots can
    // contain several lots of the same item, each at a different price.
    // Give only conflicting lots a draft-local ID to preserve each rate.
    const draft={rates:new Map(),unresolved:(snapshot.unresolved||0)+charges.filter(i=>i.price==null).length};
    const names=new Map(), reserved=new Set(items.map(i=>i.id));
    const lots=gains.map((item,index)=>{
      let id=item.id;
      if(draft.rates.has(id) && (draft.rates.get(id)!==item.price||names.get(id)!==item.name)) {
        id='snapshot-lot-'+index;
        while(reserved.has(id)) id+='-';
      }
      draft.rates.set(id,item.price);
      names.set(id,item.name);
      return {...item,id};
    });
    const panel=entries=>({kind:'inventory',validated:true,draft,items:entries.map(({id,name,quantity})=>({id,name,quantity}))});
    const note=['Snapshot '+date(snapshot.when),
      ...charges.map(i=>Math.abs(i.quantity)+' × '+i.name+' ('+(i.price==null?'unpriced':compactDiv(-i.quantity*i.price))+')')];
    if(unpriced||snapshot.unresolved) note.splice(1,0,'Partial estimate, '+unpriced+' unpriced rows and '+(snapshot.unresolved||0)+' unresolved stacks');
    resetFarm();
    $('#source').value='inventory';
    $('#strategy').value=strategy;
    $('#maps').value=$('#draftMaps').value;
    $('#minutes').value=$('#draftMinutes').value;
    $('#cost').value=Number(cost.toPrecision(14));
    $('#note').value=note.join(' · ').slice(0,2000);
    pair=[panel([]),panel(lots)];
    $('#dialog').close();
    navigate('farm');
    notify('Farming draft ready. Price changes stay in this draft until you replace a panel.');
  };
}
