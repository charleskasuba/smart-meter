import os
import json
import secrets
import functools
import threading
from collections import deque
from datetime import datetime
from flask import (Flask, request, jsonify, render_template_string,
                   session, redirect, url_for, flash, make_response)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")

# --- Login Credentials (set via environment variables) ---
USERNAME = os.environ.get("DASH_USER", "admin")
PASSWORD = os.environ.get("DASH_PASS", "admin123")

# --- State ---
readings = deque(maxlen=28800)
commands = deque(maxlen=50)
esp_status = {
    "relay1_on": True,
    "relay2_on": True,
    "latched_trip": False,
    "wifi_rssi": 0,
    "last_seen": None,
}
LOCK = threading.Lock()

THRESHOLD_WARNING = 7.0
THRESHOLD_CRITICAL = 10.0


# ─── AUTH ───
def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ─── ESP32 DATA UPLOAD ───
@app.route("/api/upload", methods=["POST"])
def upload():
    data = request.get_json(force=True)
    reading = {
        "voltage": data.get("primary_voltage", 0),
        "current": data.get("primary_current", 0),
        "power_kw": data.get("primary_power_kw", 0),
        "energy": data.get("primary_energy", 0),
        "relay1_on": data.get("relay1_on", True),
        "relay2_on": data.get("relay2_on", True),
        "latched_trip": data.get("latched_trip", False),
        "wifi_rssi": data.get("wifi_rssi", 0),
        "timestamp": datetime.utcnow().isoformat(),
    }
    with LOCK:
        readings.append(reading)
        esp_status["relay1_on"] = reading["relay1_on"]
        esp_status["relay2_on"] = reading["relay2_on"]
        esp_status["latched_trip"] = reading["latched_trip"]
        esp_status["wifi_rssi"] = reading["wifi_rssi"]
        esp_status["last_seen"] = reading["timestamp"]
    return jsonify({"status": "ok"}), 200


# ─── ESP32 STATUS UPDATE ───
@app.route("/api/status", methods=["POST"])
def update_status():
    data = request.get_json(force=True)
    with LOCK:
        for key in ["relay1_on", "relay2_on", "latched_trip", "wifi_rssi"]:
            if key in data:
                esp_status[key] = data[key]
        esp_status["last_seen"] = datetime.utcnow().isoformat()
    return jsonify({"status": "ok"}), 200


# ─── ESP32 COMMAND POLL ───
@app.route("/api/commands", methods=["GET"])
def get_commands():
    with LOCK:
        if commands:
            cmd = commands.popleft()
            return jsonify(cmd)
    return jsonify({"command": "none"}), 200


# ─── DASHBOARD COMMANDS ───
@app.route("/api/command", methods=["POST"])
@login_required
def send_command():
    data = request.get_json(force=True)
    cmd = data.get("command", "")
    if cmd == "reset":
        with LOCK:
            commands.append({"command": "reset"})
        return jsonify({"status": "ok", "message": "Reset command queued"})
    elif cmd == "relay":
        relay = data.get("relay", 0)
        state = data.get("state", "on")
        if relay in [1, 2]:
            with LOCK:
                commands.append({"command": "relay", "relay": relay, "state": state})
            return jsonify({"status": "ok", "message": f"Relay {relay} -> {state}"})
        return jsonify({"status": "error", "message": "Invalid relay"}), 400
    return jsonify({"status": "error", "message": "Unknown command"}), 400


@app.route("/api/readings", methods=["GET"])
@login_required
def get_readings():
    with LOCK:
        return jsonify(list(readings)[-500:])


@app.route("/api/latest", methods=["GET"])
@login_required
def get_latest():
    with LOCK:
        if readings:
            r = readings[-1]
            r["esp_status"] = dict(esp_status)
            return jsonify(r)
    return jsonify({})


@app.route("/api/esp-status", methods=["GET"])
@login_required
def get_esp_status():
    with LOCK:
        return jsonify(esp_status)


# ─── LOGIN / LOGOUT ROUTES ───
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = request.form.get("username", "")
        pw = request.form.get("password", "")
        if user == USERNAME and pw == PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("dashboard"))
        flash("Invalid username or password")
    if session.get("logged_in"):
        return redirect(url_for("dashboard"))
    return render_template_string(LOGIN_HTML)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    return render_template_string(DASHBOARD_HTML)


@app.route("/health")
def health():
    return jsonify({"status": "healthy"})


LOGIN_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Smart Adapter - Login</title>
<style>
  *{margin:0;padding:0;box-sizing:border-box}
  body{font-family:'Segoe UI',system-ui,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh;display:flex;align-items:center;justify-content:center}
  .login-box{background:#1e293b;border-radius:14px;padding:40px 36px;border:1px solid #334155;width:100%;max-width:360px;box-shadow:0 20px 50px rgba(0,0,0,.4)}
  .login-box h1{font-size:1.4rem;font-weight:700;color:#f1f5f9;margin-bottom:6px;text-align:center}
  .login-box .tag{font-size:.8rem;color:#64748b;text-align:center;margin-bottom:24px}
  .login-box form{display:flex;flex-direction:column;gap:14px}
  .login-box label{font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8}
  .login-box input{background:#0f172a;border:1px solid #334155;border-radius:8px;padding:12px;color:#e2e8f0;font-size:.9rem;outline:none}
  .login-box input:focus{border-color:#3b82f6}
  .login-btn{background:#3b82f6;color:#fff;border:none;border-radius:8px;padding:12px;font-size:.9rem;font-weight:600;cursor:pointer;transition:background .2s}
  .login-btn:hover{background:#2563eb}
  .error{background:#7f1d1d;color:#f87171;padding:10px;border-radius:8px;font-size:.8rem;text-align:center}
</style>
</head>
<body>
<div class="login-box">
  <h1>Smart Adapter</h1>
  <div class="tag">Sign in to view the dashboard</div>
  {% with messages = get_flashed_messages() %}
    {% if messages %}
      <div class="error">{{ messages[0] }}</div>
    {% endif %}
  {% endwith %}
  <form method="POST" action="/login">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" required autofocus autocomplete="username"/>
    <label for="password">Password</label>
    <input type="password" id="password" name="password" required autocomplete="current-password"/>
    <button type="submit" class="login-btn">Sign In</button>
  </form>
</div>
</body>
</html>
"""


DASHBOARD_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Smart Adapter</title>
<style>
  *{margin:0;padding:0;box-sizing:border-box}
  body{font-family:'Segoe UI',system-ui,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh}
  .header{background:linear-gradient(135deg,#1e293b,#0f172a);padding:16px 24px;border-bottom:1px solid #1e293b;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px}
  .header h1{font-size:1.4rem;font-weight:700;color:#f1f5f9}
  .header-right{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .status{font-size:.75rem;padding:4px 12px;border-radius:999px;font-weight:600}
  .status-ok{background:#064e3b;color:#34d399}
  .status-warn{background:#78350f;color:#fbbf24}
  .status-crit{background:#7f1d1d;color:#f87171}
  .status-off{background:#374151;color:#9ca3af}
  .reset-btn{background:#dc2626;color:#fff;border:none;padding:8px 20px;border-radius:8px;font-weight:600;cursor:pointer;font-size:.85rem;transition:background .2s}
  .reset-btn:hover{background:#b91c1c}
  .reset-btn:active{background:#991b1b;transform:scale(.97)}
  .logout-btn{background:#374151;color:#cbd5e1;text-decoration:none;padding:8px 16px;border-radius:8px;font-weight:600;font-size:.85rem;transition:background .2s}
  .logout-btn:hover{background:#4b5563}
  .section-title{padding:12px 24px 4px;font-size:.75rem;text-transform:uppercase;letter-spacing:.1em;color:#64748b;font-weight:600}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px;padding:12px 24px}
  .card{background:#1e293b;border-radius:12px;padding:20px;border:1px solid #334155;position:relative;overflow:hidden}
  .card::before{content:'';position:absolute;top:0;left:0;right:0;height:3px}
  .card.voltage::before{background:linear-gradient(90deg,#3b82f6,#60a5fa)}
  .card.current::before{background:linear-gradient(90deg,#f59e0b,#fbbf24)}
  .card.power::before{background:linear-gradient(90deg,#8b5cf6,#a78bfa)}
  .card.status-card::before{background:linear-gradient(90deg,#10b981,#34d399)}
  .card.status-card.trip::before{background:linear-gradient(90deg,#ef4444,#f87171)}
  .card.status-card.warn::before{background:linear-gradient(90deg,#f59e0b,#fbbf24)}
  .status-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px}
  .status-item{display:flex;justify-content:space-between;font-size:.72rem;padding:4px 8px;background:#0f172a;border-radius:5px}
  .status-item .slabel{color:#64748b}
  .status-item .sval{font-weight:600}
  .sval.on{color:#34d399}.sval.off{color:#f87171}.sval.warn{color:#fbbf24}
  .card .label{font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8;margin-bottom:6px}
  .card .value{font-size:1.8rem;font-weight:700;color:#f1f5f9}
  .card .unit{font-size:.8rem;color:#64748b;margin-left:2px;font-weight:400}
  .card .sub{font-size:.75rem;color:#64748b;margin-top:4px}

  .controls-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;padding:8px 24px 16px}
  .relay-ctrl{background:#1e293b;border-radius:12px;padding:20px;border:1px solid #334155}
  .relay-ctrl .relay-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
  .relay-ctrl .relay-name{font-weight:600;font-size:.95rem;color:#f1f5f9}
  .relay-ctrl .relay-status{font-size:.75rem;padding:3px 10px;border-radius:999px;font-weight:600}
  .relay-ctrl .relay-desc{font-size:.75rem;color:#64748b;margin-bottom:12px}
  .relay-ctrl .relay-info{font-size:.7rem;color:#94a3b8;margin-bottom:10px;padding:8px;background:#0f172a;border-radius:6px}
  .toggle-group{display:flex;gap:8px}
  .toggle-btn{flex:1;padding:10px;border:none;border-radius:8px;font-weight:600;cursor:pointer;font-size:.85rem;transition:all .2s;border:2px solid transparent}
  .toggle-btn.on{background:#064e3b;color:#34d399;border-color:#065f46}
  .toggle-btn.on:hover{background:#047857}
  .toggle-btn.off{background:#374151;color:#9ca3af;border-color:#4b5563}
  .toggle-btn.off:hover{background:#4b5563}
  .toggle-btn.sent{opacity:.6;pointer-events:none}

  .wifi-info{font-size:.7rem;color:#64748b;text-align:center;padding:4px 24px}

  .chart-section{padding:8px 24px 16px}
  .chart-box{background:#1e293b;border-radius:12px;border:1px solid #334155;padding:16px}
  .chart-box h3{font-size:.8rem;color:#94a3b8;margin-bottom:10px;text-transform:uppercase;letter-spacing:.05em}
  canvas{width:100%!important;height:180px!important}

  .table-section{padding:0 24px 24px}
  .table-box{background:#1e293b;border-radius:12px;border:1px solid #334155;overflow:hidden}
  .table-box h3{font-size:.8rem;color:#94a3b8;padding:14px 16px;text-transform:uppercase;letter-spacing:.05em;border-bottom:1px solid #334155}
  table{width:100%;border-collapse:collapse}
  th{text-align:left;padding:8px 16px;font-size:.65rem;text-transform:uppercase;letter-spacing:.08em;color:#64748b;border-bottom:1px solid #334155}
  td{padding:8px 16px;font-size:.8rem;color:#cbd5e1;border-bottom:1px solid #1e293b}
  tr:hover td{background:#334155}

  .alert-bar{padding:10px 24px;font-weight:600;text-align:center;font-size:.85rem}
  .alert-bar.warn{background:#78350f;color:#fbbf24}
  .alert-bar.crit{background:#7f1d1d;color:#f87171}
  .alert-bar.trip{background:#7f1d1d;color:#f87171;border-bottom:1px solid #991b1b}

  @media(max-width:600px){.grid{grid-template-columns:1fr 1fr;padding:12px}.card .value{font-size:1.3rem}}
</style>
</head>
<body>

<div class="header">
  <h1>Smart Adapter</h1>
  <div class="header-right">
    <span id="statusBadge" class="status status-off">OFFLINE</span>
    <button class="reset-btn" onclick="sendReset()">Reset System</button>
    <a class="logout-btn" href="/logout">Logout</a>
  </div>
</div>

<div id="alertBar" class="alert-bar" style="display:none"></div>

<div class="section-title">Power Readings</div>
<div class="grid">
  <div class="card voltage">
    <div class="label">Voltage</div>
    <div class="value" id="voltage">--<span class="unit">V</span></div>
    <div class="sub">Primary mains</div>
  </div>
  <div class="card current">
    <div class="label">Current</div>
    <div class="value" id="current">--<span class="unit">A</span></div>
    <div class="sub" id="currentSub">--</div>
  </div>
  <div class="card power">
    <div class="label">Power</div>
    <div class="value" id="power">--<span class="unit">kW</span></div>
    <div class="sub">Real-time load</div>
  </div>
  <div class="card status-card" id="statusCard">
    <div class="label">System Status</div>
    <div class="value" id="sysState">--</div>
    <div class="sub" id="sysSub">Waiting for data</div>
    <div class="status-grid">
      <div class="status-item"><span class="slabel">Non-Ess</span><span class="sval" id="sR1">--</span></div>
      <div class="status-item"><span class="slabel">Essent</span><span class="sval" id="sR2">--</span></div>
      <div class="status-item"><span class="slabel">Trip</span><span class="sval" id="sTrip">--</span></div>
    </div>
  </div>
</div>

<div class="section-title">Relay Controls</div>
<div class="controls-grid">
  <div class="relay-ctrl">
    <div class="relay-header">
      <span class="relay-name">R1 &mdash; Non-Essential Loads</span>
      <span class="relay-status" id="r1Badge">--</span>
    </div>
    <div class="relay-desc">Flexible loads (AC, heater). Auto-disconnects at &gt;10A.</div>
    <div class="relay-info">Auto: Trips on overcurrent. Can be toggled manually.</div>
    <div class="toggle-group">
      <button class="toggle-btn" id="r1On" onclick="setRelay(1,'on')">Turn ON</button>
      <button class="toggle-btn" id="r1Off" onclick="setRelay(1,'off')">Turn OFF</button>
    </div>
  </div>
  <div class="relay-ctrl">
    <div class="relay-header">
      <span class="relay-name">R2 &mdash; Essential Loads</span>
      <span class="relay-status" id="r2Badge">--</span>
    </div>
    <div class="relay-desc">Essential circuits (fridge, security, lights)</div>
    <div class="relay-info">Auto: Always ON. Can be toggled manually.</div>
    <div class="toggle-group">
      <button class="toggle-btn" id="r2On" onclick="setRelay(2,'on')">Turn ON</button>
      <button class="toggle-btn" id="r2Off" onclick="setRelay(2,'off')">Turn OFF</button>
    </div>
  </div>
</div>

<div class="wifi-info" id="wifiInfo">WiFi RSSI: --</div>

<div class="chart-section">
  <div class="chart-box">
    <h3>Current Trend</h3>
    <canvas id="chart"></canvas>
  </div>
</div>

<div class="table-section">
  <div class="table-box">
    <h3>Reading History</h3>
    <table>
      <thead><tr><th>Time (UTC)</th><th>V</th><th>I</th><th>P (kW)</th><th>Energy</th><th>R1 Non-Ess</th><th>R2 Ess</th><th>Trip</th></tr></thead>
      <tbody id="historyBody"></tbody>
    </table>
  </div>
</div>

<script>
const WARN=7.0, CRIT=10.0;
let lastData=null;

async function fetchData(){
  try{
    const [latestRes, readingsRes] = await Promise.all([
      fetch('/api/latest'),
      fetch('/api/readings')
    ]);
    const latest = await latestRes.json();
    const readings = await readingsRes.json();
    if(latest && latest.voltage!==undefined){
      lastData=latest;
      updateDashboard(latest);
    }
    updateTable(readings);
    drawChart(readings.slice(-80));
  }catch(e){console.error('Fetch error:',e)}
}

function updateDashboard(d){
  document.getElementById('voltage').innerHTML=d.voltage.toFixed(1)+'<span class="unit">V</span>';
  document.getElementById('current').innerHTML=d.current.toFixed(2)+'<span class="unit">A</span>';
  document.getElementById('power').innerHTML=d.power_kw.toFixed(3)+'<span class="unit">kW</span>';

  let es=d.esp_status||{};
  let badge=document.getElementById('statusBadge');
  let alertBar=document.getElementById('alertBar');
  let curSub=document.getElementById('currentSub');

  // System status card
  let sysCard=document.getElementById('statusCard');
  let sysState=document.getElementById('sysState');
  let sysSub=document.getElementById('sysSub');
  let sR1=document.getElementById('sR1');
  let sR2=document.getElementById('sR2');
  let sTrip=document.getElementById('sTrip');

  sR1.textContent=es.relay1_on?'ON':'OFF';sR1.className='sval '+(es.relay1_on?'on':'off');
  sR2.textContent=es.relay2_on?'ON':'OFF';sR2.className='sval '+(es.relay2_on?'on':'off');
  sTrip.textContent=d.latched_trip||es.latched_trip?'YES':'NO';
  sTrip.className='sval '+(d.latched_trip||es.latched_trip?'off':'on');

  // Status & alerts
  if(d.latched_trip||es.latched_trip){
    alertBar.style.display='block';
    alertBar.className='alert-bar trip';
    alertBar.textContent='TRIP: Overcurrent protection active (>10A). Non-essential load disconnected. Press Reset to restore.';
    badge.className='status status-crit';
    badge.textContent='TRIPPED';
    curSub.textContent='CRITICAL - Latched trip active';
    sysState.textContent='TRIPPED';sysState.style.color='#f87171';
    sysSub.textContent='Overcurrent trip active';
    sysCard.className='card status-card trip';
  }else if(d.current>=CRIT){
    alertBar.style.display='block';
    alertBar.className='alert-bar crit';
    alertBar.textContent='CRITICAL: Current >= 10.0A. Non-essential load disconnected.';
    badge.className='status status-crit';
    badge.textContent='CRITICAL';
    curSub.textContent='CRITICAL threshold exceeded';
    sysState.textContent='CRITICAL';sysState.style.color='#f87171';
    sysSub.textContent='Overcurrent detected';
    sysCard.className='card status-card trip';
  }else if(d.current>=WARN){
    alertBar.style.display='block';
    alertBar.className='alert-bar warn';
    alertBar.textContent='WARNING: High current detected (>= 7.0A). Monitor load.';
    badge.className='status status-warn';
    badge.textContent='WARNING';
    curSub.textContent='Warning range (7-10A)';
    sysState.textContent='WARNING';sysState.style.color='#fbbf24';
    sysSub.textContent='High load detected';
    sysCard.className='card status-card warn';
  }else{
    alertBar.style.display='none';
    badge.className='status status-ok';
    badge.textContent='ONLINE';
    curSub.textContent='Normal (< 7.0A)';
    sysState.textContent='NORMAL';sysState.style.color='#34d399';
    sysSub.textContent='All systems operational';
    sysCard.className='card status-card';
  }

  // Relay badges + toggle highlights
  updateRelayUI(1,es.relay1_on);
  updateRelayUI(2,es.relay2_on);

  // WiFi
  document.getElementById('wifiInfo').textContent='WiFi RSSI: '+(es.wifi_rssi||0)+' dBm | Last seen: '+(es.last_seen?new Date(es.last_seen).toLocaleTimeString():'--');
}

function updateRelayUI(num,on){
  let badge=document.getElementById('r'+num+'Badge');
  let onBtn=document.getElementById('r'+num+'On');
  let offBtn=document.getElementById('r'+num+'Off');
  if(on){
    badge.textContent='ON';
    badge.className='relay-status';
    badge.style.background='#064e3b';badge.style.color='#34d399';
    onBtn.className='toggle-btn on';
    offBtn.className='toggle-btn off';
  }else{
    badge.textContent='OFF';
    badge.className='relay-status';
    badge.style.background='#7f1d1d';badge.style.color='#f87171';
    onBtn.className='toggle-btn off';
    offBtn.className='toggle-btn off';offBtn.className='toggle-btn on';
  }
}

async function setRelay(num,state){
  let btn=document.getElementById('r'+num+(state==='on'?'On':'Off'));
  btn.classList.add('sent');
  try{
    await fetch('/api/command',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({command:'relay',relay:num,state:state})
    });
  }catch(e){console.error(e)}
  setTimeout(()=>{btn.classList.remove('sent');fetchData();},2000);
}

async function sendReset(){
  if(!confirm('Reset the system? This will clear the trip and restore all relays to default ON.'))return;
  try{
    await fetch('/api/command',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({command:'reset'})
    });
    setTimeout(fetchData,1500);
  }catch(e){console.error(e)}
}

function updateTable(data){
  let body=document.getElementById('historyBody');
  body.innerHTML='';
  data.slice().reverse().slice(0,25).forEach(r=>{
    let tr=document.createElement('tr');
    let t=new Date(r.timestamp);
    tr.innerHTML='<td>'+t.toLocaleTimeString()+'</td><td>'+r.voltage.toFixed(1)+'</td><td>'+r.current.toFixed(2)+'</td><td>'+r.power_kw.toFixed(3)+'</td><td>'+r.energy.toFixed(2)+'</td><td>'+(r.relay1_on?'ON':'OFF')+'</td><td>'+(r.relay2_on?'ON':'OFF')+'</td><td>'+(r.latched_trip?'YES':'NO')+'</td>';
    body.appendChild(tr);
  });
}

function drawChart(data){
  let canvas=document.getElementById('chart');
  let ctx=canvas.getContext('2d');
  let W=canvas.width=canvas.parentElement.clientWidth-32;
  let H=canvas.height=180;
  ctx.clearRect(0,0,W,H);
  if(!data.length){ctx.fillStyle='#64748b';ctx.font='13px sans-serif';ctx.fillText('Waiting for ESP32 data...',W/2-70,H/2);return}
  let maxI=Math.max(...data.map(d=>d.current),CRIT+2);
  let step=W/(data.length-1||1);

  ctx.strokeStyle='#334155';ctx.lineWidth=.5;
  for(let i=0;i<=4;i++){let y=H-i*(H/4);ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(W,y);ctx.stroke();ctx.fillStyle='#64748b';ctx.font='10px sans-serif';ctx.fillText((maxI*i/4).toFixed(1)+'A',2,y-3)}

  let warnY=H-(WARN/maxI)*H;
  ctx.strokeStyle='#eab308';ctx.lineWidth=1;ctx.setLineDash([4,4]);ctx.beginPath();ctx.moveTo(0,warnY);ctx.lineTo(W,warnY);ctx.stroke();ctx.setLineDash([]);

  let critY=H-(CRIT/maxI)*H;
  ctx.strokeStyle='#ef4444';ctx.lineWidth=1;ctx.setLineDash([4,4]);ctx.beginPath();ctx.moveTo(0,critY);ctx.lineTo(W,critY);ctx.stroke();ctx.setLineDash([]);

  ctx.beginPath();ctx.strokeStyle='#fbbf24';ctx.lineWidth=2;
  data.forEach((d,i)=>{let x=i*step,y=H-(d.current/maxI)*H;i===0?ctx.moveTo(x,y):ctx.lineTo(x,y)});
  ctx.stroke();
  ctx.lineTo((data.length-1)*step,H);ctx.lineTo(0,H);ctx.closePath();
  let g=ctx.createLinearGradient(0,0,0,H);g.addColorStop(0,'rgba(251,191,36,.25)');g.addColorStop(1,'rgba(251,191,36,0)');ctx.fillStyle=g;ctx.fill();
}

fetchData();
setInterval(fetchData,3000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
