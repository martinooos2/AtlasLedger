// The caller supplies timestamped valuations in divines for the current selection.
window.drawWealthChart = (() => {
  const hour = 3600000;
  let chart, readings, format, observer, hourly = false, growth = true, session, loot;

  function initialize(section) {
    chart = section;
    hourly = false;
    chart.innerHTML = `
      <div class="wc-heading">
        <h2>Wealth</h2>
        <div class="wc-controls">
          <div role="group" aria-label="Wealth display">
            <button type="button" aria-pressed="true" title="Cumulative change from the first reading">Growth</button>
            <button type="button" aria-pressed="false" title="Total value at each reading">Total</button>
            <button type="button" aria-pressed="false" title="Net changes recorded in each clock hour">Hourly</button>
          </div>
          <select aria-label="Wealth time range" title="Period ending at the latest reading">
            <option value="session" hidden>Session</option>
            <option value="0.25">15 Minutes</option>
            <option value="0.5">30 Minutes</option>
            <option value="1" selected>1 Hour</option>
            <option value="3">3 Hours</option>
            <option value="6">6 Hours</option>
            <option value="24">24 Hours</option>
            <option value="168">7 Days</option>
            <option value="720">30 Days</option>
            <option value="0">All time</option>
          </select>
        </div>
        <div class="wc-values"><span></span><strong></strong></div>
      </div>
      <div class="wc-plot"><svg aria-hidden="true"></svg><p></p></div>
      <div class="wc-caption"></div>
      <div class="wc-hours" hidden>
        <p class="hint">Changes are grouped by local scan hour. Gaps are skipped. The first and last hours may be partial.</p>
        <div class="scroll"><table aria-label="Hourly balance changes"><thead><tr>
          <th>Hour</th><th>Opening</th><th>Closing</th><th>Change</th>
        </tr></thead><tbody></tbody></table></div>
      </div>`;
    chart.querySelectorAll('button').forEach((button, index) => {
      button.onclick = () => {
        growth = index === 0;
        hourly = index === 2;
        chart.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === button));
        render();
      };
    });
    chart.querySelector('select').onchange = render;
    observer?.disconnect();
    observer = new ResizeObserver(render);
    observer.observe(chart.querySelector('.wc-plot'));
  }

  // Preserve the actual baseline and last observation per five-minute interval.
  function growthSeries(rows) {
    if(!rows.length) return [];
    const result=[{time:rows[0].time,value:0}];
    const base=rows[0].growth ?? rows[0].value;
    let previous;
    for(const row of rows.slice(1)) {
      const bucket=Math.floor(row.time/300000);
      if(bucket===previous) result.pop();
      const net=(row.growth ?? row.value)-base;
      result.push({time:row.time,value:Math.abs(net)<1e-10?0:net});
      previous=bucket;
    }
    return result;
  }

  function byHour(rows) {
    // Attribute each change to the hour it was observed. Do not invent values
    // for gaps between scans or count the initial balance as earnings.
    const hours = [];
    for (let i = 1; i < rows.length; i++) {
      const date = new Date(rows[i].time);
      const time = rows[i].time - (date.getMinutes()*60000 + date.getSeconds()*1000 + date.getMilliseconds());
      if (hours.at(-1)?.time !== time) hours.push({time, opening:rows[i-1].value});
      const bucket = hours.at(-1);
      bucket.closing = rows[i].value;
      bucket.value = (bucket.value || 0) + (rows[i].growth != null ?
        rows[i].growth - rows[i-1].growth : rows[i].value - rows[i-1].value);
    }
    return hours;
  }

  function render() {
    const find = sel => chart.querySelector(sel);
    const picker=find('select');
    find('option[value=session]').hidden=!session;
    if(!session && picker.value==='session') picker.value='1';
    const inSession=picker.value==='session';
    const range=Number(picker.value);
    const source=inSession?session:readings;
    const last=source.at(-1);
    const rows=range && last ? source.filter(r=>r.time>=last.time-range*hour) : source;
    const series=growthSeries(rows);
    const points=hourly ? byHour(rows) : growth ? series : rows;
    const caption=find('.wc-caption');
    caption.textContent=growth && rows.length ? (rows.length===1 ? 'Baseline set · Waiting for another scan' :
      (inSession?'Session start':'First scan')+' '+new Date(rows[0].time).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})+
      ' · 5 min intervals'+(loot?'':inSession?' · Starting tabs only':' · First tab balances excluded')) : '';
    caption.hidden=!caption.textContent;
    find('.wc-hours p').textContent='Local scan hours · Gaps skipped · Partial hours included.'+
      (loot?'':' Change excludes first balances of newly scanned tabs.');
    const breakdown = find('.wc-hours');
    breakdown.hidden = !hourly || !points.length;
    if (!breakdown.hidden) {
      const stamp = new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
      const body = find('tbody');
      body.replaceChildren();
      for (const p of points.slice().reverse()) {
        const row = body.insertRow();
        row.insertCell().textContent = stamp.format(p.time);
        row.insertCell().textContent = format(p.opening);
        row.insertCell().textContent = format(p.closing);
        const cell = row.insertCell();
        cell.textContent = format(p.value,true);
        cell.className = p.value > 0 ? 'wc-plus' : p.value < 0 ? 'wc-minus' : '';
      }
    }
    const delta = find('.wc-values span'), total = find('.wc-values strong');
    const gain = rows.length > 1 ? growth || hourly ? series.at(-1).value : last.value - rows[0].value : null;
    delta.textContent = gain === null ? '' : format(gain, true);
    delta.title = growth || hourly ? 'Change since the first scan, excluding new tab balances' : 'Difference in total balances, including newly scanned tabs';
    delta.className = gain < 0 ? 'wc-minus' : 'wc-plus';
    total.textContent = last ? format(last.value) : '—';
    total.title = 'Latest value';

    const plot = find('.wc-plot'), svg = find('svg'), note = find('.wc-plot p');
    const w = plot.clientWidth, h = plot.clientHeight;
    note.textContent = points.length ? '' : inSession && !last ? 'Select a tab scanned before the session started.' : last ? 'Hourly changes need two readings.' : 'No readings for this selection.';
    note.hidden = !!points.length;
    svg.replaceChildren();
    for (const attr of ['tabindex','role','aria-label','aria-valuemin','aria-valuemax','aria-valuenow','aria-valuetext']) {
      plot.removeAttribute(attr);
    }
    plot.onpointermove = plot.onkeydown = plot.onfocus = plot.onpointerleave = plot.onblur = null;
    if (!points.length || w < 100 || h < 60) return;

    const add = (name, attrs, text, parent=svg) => {
      const node = document.createElementNS('http://www.w3.org/2000/svg', name);
      for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
      if (text !== undefined) node.textContent = text;
      parent.appendChild(node);
      return node;
    };

    const values = points.map(p => p.value);
    const hi = Math.max(...values), lo = Math.min(...values);
    const pad = (hi-lo)*.12 || Math.abs(hi)*.1 || .01;
    const high = hi+pad, low = lo-pad;
    const first = points[0].time, span = points.at(-1).time-first;
    const left = Math.min(w*.32, Math.max(54, 15+8*Math.max(format(hi).length, format(lo).length)));
    const right = w-5, top = 10, bottom = h-25;
    const x = t => left+(right-left)*(span ? (t-first)/span : .5);
    const y = v => top+(bottom-top)*(high-v)/(high-low);
    add('path', {class:'wc-axis', d:`M${left} ${top}V${bottom}H${right}`});
    if ((growth && points.length>1) || (lo < 0 && hi > 0)) add('line',{class:'wc-zero', x1:left, x2:right, y1:y(0), y2:y(0)});
    for (const v of format(hi) === format(lo) ? [hi] : [hi,lo]) {
      add('text', {x:left-9, y:y(v)+4, 'text-anchor':'end'}, format(v));
    }

    const fullDate = new Intl.DateTimeFormat(undefined,{month:'short', day:'numeric', hour:'numeric',
      minute:'2-digit', ...(hourly ? {} : {second:'2-digit'})});
    const short = new Intl.DateTimeFormat(undefined,span >= 72*hour ? {month:'short',day:'numeric'} :
      {hour:'numeric',minute:'2-digit', ...(span < 600000 ? {second:'2-digit'} : {}),
        ...(span >= 12*hour ? {month:'short',day:'numeric'} : {})});
    // Keep ticks distinct at the displayed date/time precision, even if the
    // selected period contains only a few days or a burst of rapid scans.
    const precision = span < 600000 ? 1000 : 60000;
    const spacing = span >= 12*hour && span < 72*hour ? 151 : span < 600000 ? 105 : 84;
    const ticks = Math.min(7,1+Math.floor(span/precision),Math.floor((right-left)/spacing));
    if (ticks < 2) {
      add('text', {x:x(first+span/2), y:h-5, 'text-anchor':'middle'}, fullDate.format(first+span/2));
    } else if (span >= 72*hour) {
      // Start each date at local midnight and preserve the daylight saving offset.
      const date = new Date(first+span);
      date.setHours(0,0,0,0);
      const days = Math.ceil(span / (24*hour*ticks));
      for (; date >= first; date.setDate(date.getDate()-days)) {
        const px = x(date);
        add('text', {x:px, y:h-5, 'text-anchor':px<left+35?'start':px>right-35?'end':'middle'}, short.format(date));
      }
    } else {
      for (let i=0; i<ticks; i++) {
        const time = first+span*i/(ticks-1);
        add('text', {x:x(time), y:h-5, 'text-anchor':i===0?'start':i===ticks-1?'end':'middle'}, short.format(time));
      }
    }
    add('polyline',{class:'wc-series', points:points.map(p => x(p.time)+','+y(p.value)).join(' ')});
    if(growth && points.length<=36) {
      for(const p of points.slice(0,-1)) add('circle',{class:'wc-dot',cx:x(p.time),cy:y(p.value),r:2.7});
    }
    const latest = points.at(-1);
    add('circle',{class:'wc-dot', cx:x(latest.time), cy:y(latest.value), r:span?3:4});

    // Keep tooltips entirely inside the plot, including on narrow screens.
    const tip = add('g',{class:'wc-tip',visibility:'hidden'});
    const guide = add('line',{y1:top,y2:bottom},undefined,tip);
    const marker = add('circle',{class:'wc-dot',r:4},undefined,tip);
    const box = add('rect',{rx:4,height:49},undefined,tip);
    const date = add('text',{},'',tip), amount = add('text',{},'',tip);
    let index = points.length-1;
    function show(i) {
      index = Math.max(0, Math.min(points.length-1,i));
      const p = points[index], px = x(p.time), py = y(p.value);
      date.textContent = fullDate.format(p.time);
      amount.textContent = (growth ? 'Growth  ' : hourly ? 'Change  ' : 'Total  ') + format(p.value,growth || hourly);
      plot.setAttribute('aria-valuenow',index+1);
      plot.setAttribute('aria-valuetext',date.textContent+' · '+amount.textContent);
      tip.setAttribute('visibility','visible');
      guide.setAttribute('x1',px);
      guide.setAttribute('x2',px);
      marker.setAttribute('cx',px);
      marker.setAttribute('cy',py);
      const width = Math.max(date.getComputedTextLength(),amount.getComputedTextLength())+24;
      const tx = Math.max(0,Math.min(w-width,px+width+12 < w?px+12:px-width-12));
      const ty = Math.max(0,Math.min(bottom-49,py-23));
      box.setAttribute('width',width);
      box.setAttribute('x',tx);
      box.setAttribute('y',ty);
      for (const line of [date,amount]) {
        line.setAttribute('x',tx+12);
        line.setAttribute('y',ty+(line===date?19:37));
      }
    }
    plot.onpointermove = event => {
      const px = event.clientX - plot.getBoundingClientRect().left;
      let nearest = 0;
      points.forEach((p,i) => {
        if (Math.abs(x(p.time)-px) < Math.abs(x(points[nearest].time)-px)) nearest = i;
      });
      show(nearest);
    };
    plot.tabIndex = 0;
    plot.setAttribute('role','slider');
    plot.setAttribute('aria-label',find('h2').textContent+(growth?' growth':hourly?' hourly changes':' history'));
    plot.setAttribute('aria-valuemin',1);
    plot.setAttribute('aria-valuemax',points.length);
    plot.setAttribute('aria-valuenow',points.length);
    plot.onfocus = () => show(index);
    plot.onpointerleave = plot.onblur = () => tip.setAttribute('visibility','hidden');
    plot.onkeydown = event => {
      const next = {ArrowLeft:index-1, ArrowDown:index-1, ArrowRight:index+1, ArrowUp:index+1,
        Home:0, End:points.length-1}[event.key];
      if (next !== undefined) {
        event.preventDefault();
        show(next);
      } else if (event.key === 'Escape') tip.setAttribute('visibility','hidden');
    };
  }

  return function drawWealthChart(points, formatValue, title='Wealth', sessionPoints=null, isLoot=false) {
    const section = document.getElementById('wealthChart');
    if (!section) return;
    readings = points.filter(p => Number.isFinite(p.time) && Number.isFinite(p.value));
    format = formatValue;
    if (chart !== section) initialize(section);
    session=sessionPoints;
    if(loot!==isLoot) {
      loot=isLoot;
      growth=!loot;
      hourly=false;
      chart.querySelectorAll('button').forEach((b,i)=>b.setAttribute('aria-pressed',i===(loot?1:0)));
    }
    const heading = chart.querySelector('h2');
    heading.textContent = title;
    heading.title = title;
    chart.setAttribute('aria-label',title+' history');
    render();
  };
})();
