'use strict';
const $ = id => document.getElementById(id);
const ns = 'http://www.w3.org/2000/svg';
const states = {online:'Online', offline:'Offline', unconfirmed:'Unconfirmed', unknown:'Unknown'};
const scannerLabels = {running:'Scanner running',failed:'Scan failed',stale:'Scanner unavailable',waiting:'Waiting for scanner'};
const icons = {router:['M3 12h18v8H3z','M7 12V5m10 7V5','M7 16h.1m4 0h.1'],phone:['M7 2h10v20H7z','M11 19h2'],laptop:['M5 4h14v13H5z','M2 20h20'],tv:['M3 4h18v13H3z','M8 21h8m-4-4v4'],device:['M4 3h16v13H4z','M8 21h8m-4-5v5']};
let data = null, loading = false;
function node(tag, cls, text) { const n=document.createElement(tag); if(cls)n.className=cls; if(text!==undefined)n.textContent=text; return n; }
function svgNode(tag, attrs){const n=document.createElementNS(ns,tag); for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;}
function icon(d){const t=(d.name+' '+d.vendor).toLowerCase();const key=/router|gateway/.test(t)?'router':/iphone|android|phone/.test(t)?'phone':/laptop|macbook/.test(t)?'laptop':/\btv\b|television/.test(t)?'tv':'device';const w=node('span','device-icon');const s=svgNode('svg',{viewBox:'0 0 24 24','aria-hidden':'true'});for(const path of icons[key])s.append(svgNode('path',{d:path}));w.append(s);return w;}
function status(state){return node('span','status '+state,states[state]||'Unknown');}
function formatter(zone, options){return new Intl.DateTimeFormat('de-CH',{timeZone:zone,hourCycle:'h23',...options});}
function dateParts(ts){const parts=formatter(data.timezone,{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).formatToParts(new Date(ts*1000));return Object.fromEntries(parts.filter(p=>p.type!=='literal').map(p=>[p.type,p.value]));}
function stamp(ts, seconds=false){if(ts===null||ts===undefined)return '—';const p=dateParts(ts);return `${p.day}.${p.month}.${p.year}, ${p.hour}:${p.minute}${seconds?':'+p.second:''}`;}
function card(d){const el=node('article','device');const info=node('div','device-info');info.append(node('div','device-name',d.name),node('small','',d.ip+' · '+d.mac));el.append(icon(d),info,status(d.state));return el;}
function drawAxis(){const axis=$('axis');axis.replaceChildren();const intervals=window.innerWidth<620?4:8;for(let i=0;i<=intervals;i++){const ts=data.start+(data.end-data.start)*i/intervals;const p=dateParts(ts);const tick=node('div','tick');tick.append(node('span','',`${p.day}.${p.month}.`),node('span','',`${p.hour}:${p.minute}`));axis.append(tick);}}
function timeline(d){const s=svgNode('svg',{class:'timeline',viewBox:'0 0 1000 18',preserveAspectRatio:'none',role:'img','aria-label':'Presence timeline for '+d.name});s.append(svgNode('rect',{class:'track',x:0,y:0,width:1000,height:18,rx:3}));const clip=(v)=>Math.max(0,Math.min(1000,1000*(v-data.start)/(data.end-data.start)));function bar(start,end,cls){const x=clip(start),right=clip(end);const w=Math.min(1000,Math.max(cls==='presence'?2:0,right-x));if(w<=0)return;const r=svgNode('rect',{class:cls,x:Math.min(x,1000-w),y:0,width:w,height:18,rx:1});s.append(r);}for(const sess of d.sessions)bar(sess.start,sess.end,'presence');for(const [start,end] of data.unknown)bar(start,end,'gap');const ticks=window.innerWidth<620?4:8;for(let i=1;i<ticks;i++)s.append(svgNode('line',{x1:1000*i/ticks,x2:1000*i/ticks,y1:0,y2:18}));return s;}
function details(d){const el=node('div','details');const meta=node('div','meta');meta.append(node('span','',d.ip),node('span','',d.mac),node('span','',d.vendor),node('span','','Last detected: '+stamp(d.last_seen,true)));el.append(meta);const t=node('table','sessions');const h=node('thead');const tr=node('tr');tr.append(node('th','','First detected'),node('th','','Last detected / status'));h.append(tr);t.append(h);const b=node('tbody');for(const sess of d.sessions){const r=node('tr');r.append(node('td','',stamp(sess.start,true)+(sess.clipped?' or earlier':'')),node('td','',stamp(sess.end,true)+(sess.ongoing?' · '+(d.state==='online'?'Online':'Unconfirmed'):'')));b.append(r);}t.append(b);el.append(t);return el;}
function draw(){const open=new Set([...document.querySelectorAll('.history-item[open]')].map(n=>n.dataset.mac));$('demo').hidden=!data.demo;$('timezone').textContent=data.timezone;const online=data.devices.filter(d=>d.state==='online');const pending=data.devices.filter(d=>d.state==='unconfirmed');$('online-count').textContent=online.length;$('offline-count').textContent=data.devices.filter(d=>d.state==='offline').length;$('total-count').textContent=data.devices.length;$('scanner').className='status '+data.scanner;$('scanner').textContent=scannerLabels[data.scanner]||'Unknown';$('last-scan').textContent='Last scan: '+stamp(data.last_scan,true);$('current-caption').textContent=`${online.length} detected`+(pending.length?` · ${pending.length} unconfirmed`:'');$('online-list').replaceChildren();for(const d of [...online,...pending])$('online-list').append(card(d));if(!online.length&&!pending.length)$('online-list').append(node('p','empty',data.scanner==='running'?'No devices currently detected.':'Current device status unavailable.'));
$('range').textContent=stamp(data.start)+' – '+stamp(data.end);drawAxis();$('history').replaceChildren();for(const d of data.devices){const item=node('details','history-item');item.dataset.mac=d.mac;item.open=open.has(d.mac);const summary=node('summary');const label=node('div','history-label');label.append(icon(d),node('span','device-name',d.name),status(d.state),node('span','chevron','›'));summary.append(label,timeline(d));item.append(summary,details(d));$('history').append(item);}if(!data.devices.length)$('history').append(node('p','empty','No device history in this window yet.'));}
async function refresh() {
  if (loading) return;
  loading = true;
  $('refresh').disabled = true;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch('/api/dashboard', {cache: 'no-store', signal: controller.signal});
    if (response.status === 401) {
      window.location.replace('/login');
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    data = await response.json();
    draw();
    $('error').hidden = true;
  } catch {
    $('error').textContent = 'Could not refresh dashboard. ' + (data ? 'Previously loaded data is stale.' : 'Check the service and reload.');
    $('error').hidden = false;
    $('scanner').className = 'status stale';
    $('scanner').textContent = 'Dashboard unavailable';
  } finally {
    clearTimeout(timer);
    loading = false;
    $('refresh').disabled = false;
  }
}
$('refresh').addEventListener('click',refresh);let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(data)draw();},150);});document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});refresh();setInterval(()=>{if(!document.hidden)refresh();},30000);
