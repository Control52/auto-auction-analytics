const $ = id => document.getElementById(id);
const fmt = value => value == null ? '—' : Number(value).toLocaleString('ru-RU');
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const filterIds = ['auction_id','model_id','grade_id','country','brand','sale_status','is_anomaly','from_ts','to_ts','search','agg'];
let activeTab = 'status', lastRows = null, polling = false;
const latencies = [], rates = [];
async function api(path, options) {
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || 'Ошибка запроса');
  return result;
}
function pill(id, ok, label) { $(id).className = 'pill ' + (ok ? 'ok' : 'bad'); $(id).textContent = label; }
function chart(id, values) {
  if (!values.length) return;
  const max = Math.max(1, ...values);
  const points = values.map((v,i) => `${20+i*500/Math.max(1,values.length-1)},${160-140*v/max}`).join(' ');
  $(id).innerHTML = `<svg viewBox="0 0 540 180" style="width:100%;height:100%" role="img" aria-label="Последние ${values.length} опросов"><text x="5" y="14" fill="currentColor" font-size="12">${max.toFixed(1)}</text><path d="M20 20V160H525" fill="none" stroke="var(--border)"/><polyline points="${points}" fill="none" stroke="var(--teal)" stroke-width="2"/></svg>`;
}
async function status() {
  const s = await api('/api/status'), g = s.generator, d = s.data;
  pill('chPill',s.clickhouse.ok,s.clickhouse.ok?'Доступен':'Недоступен');
  pill('ssPill',s.superset.ok,s.superset.ok?'Доступен':'Недоступен');
  pill('genPill',g.ok,g.ok?'Работает':'Остановлен / ошибка');
  const labels = {init:'Инициализация',backfill:'Загрузка истории',realtime:'Текущие торги',stopped:'Остановлен',error:'Ошибка'};
  $('mode').textContent = labels[g.mode] || 'Нет связи';
  $('total').textContent = fmt(d.rows_total);
  $('auctions').textContent = 'Площадок в данных: ' + fmt(d.auctions);
  $('latency').textContent = s.clickhouse.ok ? `${s.clickhouse.latency_ms} мс` : '';
  $('latest').textContent = d.max_timestamp || '—';
  $('current').textContent = g.current_timestamp || '—';
  const progress = Math.max(0, Math.min(100, Number(g.progress_pct) || 0));
  $('progress').style.width = progress + '%';
  $('progressLabel').textContent = (labels[g.mode] || 'Нет связи') + ' · ' + progress.toFixed(1) + '%';
  if(document.activeElement !== $('batchSize') && g.batch_size) $('batchSize').value = g.batch_size;
  $('stopBtn').disabled = !g.ok;
  $('rateBtn').disabled = !g.ok;
  $('statusError').textContent = [s.clickhouse.error,g.error,s.superset.error].filter(Boolean).join('\n');
  if (s.clickhouse.ok) {latencies.push(s.clickhouse.latency_ms); if(latencies.length>60)latencies.shift();}
  if (d.rows_total != null) { if(lastRows != null)rates.push(Math.max(0,d.rows_total-lastRows)); lastRows=d.rows_total; if(rates.length>60)rates.shift(); }
  chart('latChart',latencies); chart('rateChart',rates);
  $('clock').textContent = 'Обновлено ' + new Date().toLocaleTimeString('ru-RU');
}
async function loadOptions() {
  const options = await api('/api/filter-options');
  ['auction_id','model_id','grade_id'].forEach(key => {
    $(key).innerHTML = '<option value="">Все</option>' + (options[key]||[]).map(v=>`<option value="${v.id}">${esc(v.label)}</option>`).join('');
  });
  ['country','brand'].forEach(key => {
    $(key).innerHTML = '<option value="">Все</option>' + (options[key]||[]).map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
  });
}
async function loadData() {
  try {
    const table = $('table').value, fact = ['lot_sales','fact_lot_sale'].includes(table);
    $('filters').hidden = !fact;
    const params = new URLSearchParams({table,limit:$('limit').value});
    if(fact)filterIds.forEach(key => {if($(key).value)params.set(key,$(key).value);});
    const r = await api('/api/data?' + params);
    $('dataMeta').textContent = `Показано: ${r.row_count} · Цены в USD · Время UTC`;
    $('dataTable').querySelector('thead').innerHTML='<tr>'+r.columns.map(c=>`<th>${esc(c)}</th>`).join('')+'</tr>';
    $('dataTable').querySelector('tbody').innerHTML=r.rows.map(row=>'<tr>'+row.map(v=>`<td>${esc(v)}</td>`).join('')+'</tr>').join('');
  } catch(e) { $('dataMeta').textContent=e.message; $('dataTable').querySelector('tbody').replaceChildren(); }
}
async function loadLogs() {
  try {
    if(!$('container').value) return;
    const r = await api('/api/logs?' + new URLSearchParams({name:$('container').value,tail:'300'}));
    $('logView').textContent = r.logs || '(пусто)';
  } catch(e) {$('logView').textContent=e.message;}
}
async function showTab(tab) {
  activeTab=tab;
  document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));
  ['status','data','logs'].forEach(t=>$(t+'View').hidden=t!==tab);
  try {
    if(tab==='data'){await loadOptions(); await loadData();}
    if(tab==='logs'){
      const r=await api('/api/containers');
      $('container').innerHTML=(r.containers||[]).map(c=>`<option value="${esc(c.name)}">${esc(c.name)} · ${esc(c.state)}</option>`).join('');
      if(r.error)$('logView').textContent=r.error; else await loadLogs();
    }
  } catch(e) {$(tab==='data'?'dataMeta':'logView').textContent=e.message;}
}
async function control(path, payload) {
  try {
    await api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload||{})});
    $('controlMessage').textContent=path.endsWith('stop')?'Остановка запрошена':'Размер пачки изменён';
    await status();
  } catch(e) {$('controlMessage').textContent=e.message;}
}
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>showTab(b.dataset.tab));
$('table').onchange=loadData; $('refreshBtn').onclick=loadData; $('applyBtn').onclick=loadData;
$('clearBtn').onclick=()=>{filterIds.forEach(id=>$(id).value='');loadData();};
$('logsBtn').onclick=loadLogs; $('container').onchange=loadLogs;
$('rateBtn').onclick=()=>control('/api/control',{batch_size:Number($('batchSize').value)});
$('stopBtn').onclick=()=>control('/api/control/stop');
let theme='dark';try{theme=localStorage.getItem('auction_theme')||'dark';}catch(e){}
document.documentElement.dataset.theme=theme;
$('themeBtn').onclick=()=>{theme=theme==='dark'?'light':'dark';document.documentElement.dataset.theme=theme;try{localStorage.setItem('auction_theme',theme);}catch(e){}};
async function poll(){
 if(polling)return;polling=true;
 try{await status();if(activeTab==='data'&&$('autoData').checked)await loadData();if(activeTab==='logs'&&$('autoLogs').checked)await loadLogs();}
 catch(e){$('clock').textContent='Нет связи: '+e.message;}finally{polling=false;}
}
poll();setInterval(poll,3000);
