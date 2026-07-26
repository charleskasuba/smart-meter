import os
import json
import time
import threading
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)

# In-memory store (last 24 hours of readings)
readings = []
LOCK = threading.Lock()
MAX_READINGS = 28800  # 3s interval * 28800 = 24 hours

THRESHOLD_WARNING = 6.5
THRESHOLD_CRITICAL = 10.0


@app.route("/api/upload", methods=["POST"])
def upload():
    data = request.get_json(force=True)
    reading = {
        "voltage": data.get("primary_voltage", 0),
        "current": data.get("primary_current", 0),
        "power_kw": data.get("primary_power_kw", 0),
        "pf": data.get("primary_pf", 0),
        "relay3_tripped": data.get("relay3_tripped", False),
        "timestamp": datetime.utcnow().isoformat(),
    }
    with LOCK:
        readings.append(reading)
        if len(readings) > MAX_READINGS:
            readings.pop(0)
    return jsonify({"status": "ok"}), 200


@app.route("/api/readings", methods=["GET"])
def get_readings():
    with LOCK:
        return jsonify(readings[-500:])


@app.route("/api/latest", methods=["GET"])
def get_latest():
    with LOCK:
        if readings:
            return jsonify(readings[-1])
        return jsonify({})


@app.route("/")
def dashboard():
    return render_template_string(DASHBOARD_HTML)


@app.route("/health")
def health():
    return jsonify({"status": "healthy"})


DASHBOARD_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta http-equiv="refresh" content="5"/>
<title>Chikunji Smart Meter</title>
<style>
  *{margin:0;padding:0;box-sizing:border-box}
  body{font-family:'Segoe UI',system-ui,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh}
  .header{background:linear-gradient(135deg,#1e293b,#0f172a);padding:20px 32px;border-bottom:1px solid #1e293b;display:flex;align-items:center;justify-content:space-between}
  .header h1{font-size:1.5rem;font-weight:700;color:#f1f5f9}
  .header .status{font-size:.8rem;padding:4px 12px;border-radius:999px;font-weight:600}
  .status-ok{background:#064e3b;color:#34d399}
  .status-warn{background:#78350f;color:#fbbf24}
  .status-crit{background:#7f1d1d;color:#f87171}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:20px;padding:24px 32px}
  .card{background:#1e293b;border-radius:12px;padding:24px;border:1px solid #334155;position:relative;overflow:hidden}
  .card::before{content:'';position:absolute;top:0;left:0;right:0;height:3px}
  .card.voltage::before{background:linear-gradient(90deg,#3b82f6,#60a5fa)}
  .card.current::before{background:linear-gradient(90deg,#f59e0b,#fbbf24)}
  .card.power::before{background:linear-gradient(90deg,#8b5cf6,#a78bfa)}
  .card.pf::before{background:linear-gradient(90deg,#10b981,#34d399)}
  .card.relay::before{background:linear-gradient(90deg,#ef4444,#f87171)}
  .card .label{font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8;margin-bottom:8px}
  .card .value{font-size:2rem;font-weight:700;color:#f1f5f9}
  .card .unit{font-size:.85rem;color:#64748b;margin-left:4px;font-weight:400}
  .card .sub{font-size:.8rem;color:#64748b;margin-top:6px}
  .relay-ok{color:#34d399!important}
  .relay-trip{color:#f87171!important}
  .chart-section{padding:0 32px 24px}
  .chart-box{background:#1e293b;border-radius:12px;border:1px solid #334155;padding:20px}
  .chart-box h3{font-size:.9rem;color:#94a3b8;margin-bottom:12px;text-transform:uppercase;letter-spacing:.05em}
  canvas{width:100%!important;height:200px!important}
  .table-section{padding:0 32px 32px}
  .table-box{background:#1e293b;border-radius:12px;border:1px solid #334155;overflow:hidden}
  .table-box h3{font-size:.9rem;color:#94a3b8;padding:16px 20px;text-transform:uppercase;letter-spacing:.05em;border-bottom:1px solid #334155}
  table{width:100%;border-collapse:collapse}
  th{text-align:left;padding:10px 20px;font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:#64748b;border-bottom:1px solid #334155}
  td{padding:10px 20px;font-size:.85rem;color:#cbd5e1;border-bottom:1px solid #1e293b}
  tr:hover td{background:#334155}
  .alert-bar{padding:12px 32px;font-weight:600;text-align:center;display:none}
  .alert-bar.warn{display:block;background:#78350f;color:#fbbf24}
  .alert-bar.crit{display:block;background:#7f1d1d;color:#f87171}
  @media(max-width:600px){.grid{grid-template-columns:1fr 1fr;padding:16px}.card .value{font-size:1.4rem}}
</style>
</head>
<body>
<div class="header">
  <h1>Chikunji Smart Meter</h1>
  <span id="statusBadge" class="status status-ok">ONLINE</span>
</div>
<div id="alertBar" class="alert-bar"></div>
<div class="grid">
  <div class="card voltage">
    <div class="label">Voltage</div>
    <div class="value" id="voltage">--<span class="unit">V</span></div>
    <div class="sub">Primary mains</div>
  </div>
  <div class="card current">
    <div class="label">Current</div>
    <div class="value" id="current">--<span class="unit">A</span></div>
    <div class="sub" id="currentSub">Normal (&lt;6.5A)</div>
  </div>
  <div class="card power">
    <div class="label">Power</div>
    <div class="value" id="power">--<span class="unit">kW</span></div>
    <div class="sub">Real-time load</div>
  </div>
  <div class="card pf">
    <div class="label">Power Factor</div>
    <div class="value" id="pf">--</div>
    <div class="sub" id="pfSub">--</div>
  </div>
  <div class="card relay">
    <div class="label">Relay 3 (Load)</div>
    <div class="value" id="relay">--</div>
    <div class="sub" id="relaySub">--</div>
  </div>
</div>

<div class="chart-section">
  <div class="chart-box">
    <h3>Recent Readings</h3>
    <canvas id="chart"></canvas>
  </div>
</div>

<div class="table-section">
  <div class="table-box">
    <h3>Reading History</h3>
    <table>
      <thead><tr><th>Time (UTC)</th><th>Voltage</th><th>Current</th><th>Power</th><th>PF</th><th>Relay</th></tr></thead>
      <tbody id="historyBody"></tbody>
    </table>
  </div>
</div>

<script>
async function fetchData(){
  try{
    const [latestRes, readingsRes] = await Promise.all([
      fetch('/api/latest'),
      fetch('/api/readings')
    ]);
    const latest = await latestRes.json();
    const readings = await readingsRes.json();
    updateDashboard(latest);
    updateTable(readings);
    drawChart(readings.slice(-60));
  }catch(e){console.error(e)}
}

function updateDashboard(d){
  if(!d||!d.voltage&&d.voltage!==0){return}
  document.getElementById('voltage').innerHTML=d.voltage.toFixed(1)+'<span class="unit">V</span>';
  document.getElementById('current').innerHTML=d.current.toFixed(2)+'<span class="unit">A</span>';
  document.getElementById('power').innerHTML=d.power_kw.toFixed(3)+'<span class="unit">kW</span>';
  document.getElementById('pf').textContent=d.pf.toFixed(2);

  let pfSub=document.getElementById('pfSub');
  pfSub.textContent=d.pf>=0.9?'Good':'Poor power factor';

  let curSub=document.getElementById('currentSub');
  let alertBar=document.getElementById('alertBar');
  let badge=document.getElementById('statusBadge');
  let relayEl=document.getElementById('relay');
  let relaySub=document.getElementById('relaySub');

  if(d.relay3_tripped){
    relayEl.innerHTML='TRIPPED';
    relayEl.className='value relay-trip';
    relaySub.textContent='Overcurrent protection active';
  }else{
    relayEl.innerHTML='ACTIVE';
    relayEl.className='value relay-ok';
    relaySub.textContent='Load connected';
  }

  if(d.current>=10){
    curSub.textContent='CRITICAL - Relay tripped!';
    alertBar.className='alert-bar crit';
    alertBar.textContent='CRITICAL: Overcurrent detected (&ge;10A). Load disconnected.';
    badge.className='status status-crit';
    badge.textContent='CRITICAL';
  }else if(d.current>=6.5){
    curSub.textContent='WARNING - High load';
    alertBar.className='alert-bar warn';
    alertBar.textContent='WARNING: High current detected (&ge;6.5A).';
    badge.className='status status-warn';
    badge.textContent='WARNING';
  }else{
    curSub.textContent='Normal (<6.5A)';
    alertBar.className='alert-bar';
    alertBar.style.display='none';
    badge.className='status status-ok';
    badge.textContent='ONLINE';
  }
}

function updateTable(data){
  let body=document.getElementById('historyBody');
  body.innerHTML='';
  let rows=data.slice().reverse().slice(0,30);
  rows.forEach(r=>{
    let tr=document.createElement('tr');
    let t=new Date(r.timestamp);
    tr.innerHTML='<td>'+t.toLocaleString()+'</td><td>'+r.voltage.toFixed(1)+' V</td><td>'+r.current.toFixed(3)+' A</td><td>'+r.power_kw.toFixed(3)+' kW</td><td>'+r.pf.toFixed(2)+'</td><td>'+(r.relay3_tripped?'TRIPPED':'ACTIVE')+'</td>';
    body.appendChild(tr);
  });
}

function drawChart(data){
  let canvas=document.getElementById('chart');
  let ctx=canvas.getContext('2d');
  let W=canvas.width=canvas.parentElement.clientWidth-40;
  let H=canvas.height=200;
  ctx.clearRect(0,0,W,H);

  if(!data.length){ctx.fillStyle='#64748b';ctx.font='14px sans-serif';ctx.fillText('No data yet',W/2-30,H/2);return}

  let maxI=Math.max(...data.map(d=>d.current),10);
  let step=W/(data.length-1||1);

  // Draw grid
  ctx.strokeStyle='#334155';
  ctx.lineWidth=0.5;
  for(let i=0;i<=4;i++){
    let y=H-i*(H/4);
    ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(W,y);ctx.stroke();
    ctx.fillStyle='#64748b';ctx.font='10px sans-serif';
    ctx.fillText((maxI*i/4).toFixed(1)+'A',2,y-3);
  }

  // Warning threshold line
  let warnY=H-(CURRENT_WARNING/maxI)*H;
  ctx.strokeStyle='#fbbf24';ctx.lineWidth=1;ctx.setLineDash([5,5]);
  ctx.beginPath();ctx.moveTo(0,warnY);ctx.lineTo(W,warnY);ctx.stroke();
  ctx.setLineDash([]);

  // Critical threshold line
  let critY=H-(CURRENT_CRITICAL/maxI)*H;
  ctx.strokeStyle='#f87171';ctx.lineWidth=1;ctx.setLineDash([5,5]);
  ctx.beginPath();ctx.moveTo(0,critY);ctx.lineTo(W,critY);ctx.stroke();
  ctx.setLineDash([]);

  // Draw current line
  ctx.beginPath();
  ctx.strokeStyle='#fbbf24';ctx.lineWidth=2;
  data.forEach((d,i)=>{
    let x=i*step;
    let y=H-(d.current/maxI)*H;
    i===0?ctx.moveTo(x,y):ctx.lineTo(x,y);
  });
  ctx.stroke();

  // Fill
  ctx.lineTo((data.length-1)*step,H);ctx.lineTo(0,H);ctx.closePath();
  let grad=ctx.createLinearGradient(0,0,0,H);
  grad.addColorStop(0,'rgba(251,191,36,0.3)');grad.addColorStop(1,'rgba(251,191,36,0)');
  ctx.fillStyle=grad;ctx.fill();
}

const CURRENT_WARNING=6.5;
const CURRENT_CRITICAL=10;

fetchData();
setInterval(fetchData,5000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
