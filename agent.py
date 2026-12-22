"""Read-only DevOps diagnostic agent for two public portfolio services."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from statistics import median
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
import argparse
import json
import os
import threading
import time

TARGETS = {
    "Live System Monitor": "https://live-system-monitor-23bg.onrender.com/health",
    "Incident Tracker API": "https://incident-tracker-api-ehh1.onrender.com/health",
}
COOLDOWN = 60
TIMEOUT = 65
SAMPLES = {name: deque(maxlen=20) for name in TARGETS}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def probe(url):
    start = time.monotonic()
    try:
        with build_opener(NoRedirect()).open(Request(url, headers={"Accept":"application/json","User-Agent":"PortfolioDevOpsAgent/1.0"}), timeout=TIMEOUT) as response:
            code = response.status
            body = response.read(4097)
            try:
                ready = len(body) <= 4096 and json.loads(body).get("status") == "ok"
            except (ValueError, AttributeError):
                ready = False
        return {"http":code,"latency_ms":round((time.monotonic()-start)*1000),"ok":ready,"reason":"Health endpoint confirmed" if ready else "Unexpected health response"}
    except HTTPError as e:
        return {"http":e.code,"latency_ms":round((time.monotonic()-start)*1000),"ok":False,"reason":"HTTP error"}
    except (OSError, URLError, TimeoutError):
        return {"http":None,"latency_ms":round((time.monotonic()-start)*1000),"ok":False,"reason":"Network or response timeout"}

def diagnose(observation, history):
    """Robust learned baseline: median and median absolute deviation."""
    ms=observation["latency_ms"]
    baseline=round(median(history)) if len(history)>=3 else None
    mad=median(abs(n-baseline) for n in history) if baseline is not None else None
    limit=round(max(2000, baseline*2, baseline+6*max(mad,100))) if baseline is not None else 8000
    if not observation["ok"]:
        state="unconfirmed"
        action="Retry after the free host has had time to wake. If failures persist, inspect Render deployment logs and /health configuration."
    elif ms>limit:
        state="slow"
        action="Check for cold starts, recent deploys, resource pressure and network latency. Compare another sample before escalating."
    else:
        state="healthy"
        action="No action required. Continue observing subsequent health checks."
    return {**observation,"state":state,"baseline_ms":baseline,"threshold_ms":limit,"sample_count":len(history),"recommendation":action}

LOCK=threading.Lock()
STATE={"running":False,"checked_at":None,"started_at":None,"results":[],"history":[]}
STARTED=0.0

def scan():
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(probe,TARGETS.values()))
    with LOCK:
        batch=[]
        for (name,url),obs in zip(TARGETS.items(),results):
            result=diagnose(obs,SAMPLES[name])
            if obs["ok"] and result["state"]=="healthy":
                SAMPLES[name].append(obs["latency_ms"])
            batch.append({"name":name,"endpoint":url,**result})
        now=time.time()
        STATE.update(running=False,checked_at=now,results=batch)
        STATE["history"]=([{"at":now,"states":[{"name":a["name"],"state":a["state"],"latency_ms":a["latency_ms"]} for a in batch]}]+STATE["history"])[:10]

def start_scan():
    global STARTED
    with LOCK:
        if STATE["running"] or time.monotonic()-STARTED<COOLDOWN and STARTED!=0:
            return False
        STARTED=time.monotonic()
        STATE.update(running=True,started_at=time.time())
    threading.Thread(target=scan, daemon=True).start()
    return True

PAGE="""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DevOps Agent | Service Health</title><meta name="color-scheme" content="dark"><style>
*{box-sizing:border-box}body{margin:0;background:#0c111d;color:#e6edf6;font-family:system-ui,sans-serif;line-height:1.5}main{max-width:1060px;margin:auto;padding:36px 24px}header{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap}h1{font-size:clamp(28px,4vw,44px);letter-spacing:-.045em;margin:0}p{color:#a7b5c8;margin:8px 0}button{background:#68d8b7;color:#06291e;border:0;padding:12px 20px;border-radius:8px;font-weight:750;font-size:15px;cursor:pointer}button:disabled{opacity:.55;cursor:wait}#status{margin:24px 0;border-bottom:1px solid #2a374a;padding-bottom:16px;font-size:14px;color:#a7b5c8}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:16px}.service{background:#141e2d;border:1px solid #2d3a4d;border-radius:12px;padding:22px;min-height:240px}.top{display:flex;justify-content:space-between;align-items:start;gap:10px}h2{margin:0;font-size:19px}h3{font-size:16px;margin:30px 0 10px}.pill{font-size:12px;border-radius:5px;padding:4px 8px;background:#28374b;color:#c0ccdb;white-space:nowrap}.healthy{color:#82e3bf;background:#164635}.slow{color:#ffd67a;background:#514122}.unconfirmed{color:#ffb8a9;background:#562e2c}.metrics{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:20px 0}.metric{border-left:2px solid #365472;padding-left:12px}.label{font-size:12px;color:#a7b5c8}.value{font-size:26px;font-weight:700}.note{font-size:13px;color:#a7b5c8}.action{border-top:1px solid #324154;padding-top:12px;font-size:14px}.tablewrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;text-align:left}th,td{padding:13px 10px;border-bottom:1px solid #29394b}th{color:#a7b5c8}footer{margin-top:28px;color:#a7b5c8;font-size:13px}a{color:#79dfc0}#status[aria-busy=true]{color:#79dfc0}
</style></head><body><main><header><div><h1>DevOps Agent</h1><p>Live service health, learned latency baselines and recommended next steps.</p></div><button id="run">Run health scan</button></header><div id="status" role="status">Loading agent state…</div><section class="grid" id="services" aria-label="Monitored services"></section><h3>Recent observations</h3><div class="tablewrap"><table><thead><tr><th>Time</th><th>Live System Monitor</th><th>Incident Tracker API</th></tr></thead><tbody id="history"></tbody></table></div><footer>Read-only portfolio agent • Checks two fixed public health endpoints on demand. Baselines learn from up to 20 successful observations in memory and reset on restart. No LLM, credentials or cloud write access. Free hosting cold starts may cause temporary slow or unconfirmed results.</footer></main><script>
const targets=["Live System Monitor","Incident Tracker API"], now=()=>Date.now()/1000;
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x};
const fmt=(n)=>n==null?"—":n+" ms";
const fmtTime=t=>new Date(t*1000).toLocaleTimeString();
function render(s){const st=document.getElementById("status"),run=document.getElementById("run");st.setAttribute("aria-busy",String(s.running));const wait=Math.max(0,Math.ceil(60-(now()-(s.started_at||0))));run.disabled=s.running||wait>0;run.textContent=s.running?"Scanning…":wait>0?"Scan again in "+wait+"s":"Run health scan";st.textContent=s.running?"Checking both services in parallel. Cold starts may take a minute.":s.checked_at?"Last scan: "+new Date(s.checked_at*1000).toLocaleString():"No observations recorded. Run a scan to check your services.";const box=document.getElementById("services");box.replaceChildren();for(const name of targets){let r=s.results.find(x=>x.name===name);const card=el("article",undefined,"service"),top=el("div",undefined,"top");top.append(el("h2",name),el("span",r?r.state.toUpperCase():"NOT CHECKED","pill "+(r?r.state:"")));card.append(top,el("p",r?r.reason:"Waiting for a health scan.","note"));const metrics=el("div",undefined,"metrics");for(const [label,value] of [["Response",r?fmt(r.latency_ms):"—"],["HTTP",r?.http??"—"],["Learned baseline",r?fmt(r.baseline_ms):"—"],["Baseline samples",r?.sample_count??"—"]]){const m=el("div",undefined,"metric");m.append(el("div",label,"label"),el("div",String(value),"value"));metrics.append(m)}card.append(metrics,el("p",r?r.recommendation:"Agent recommendations appear after a scan.","action"));box.append(card)}const history=document.getElementById("history");history.replaceChildren();for(const h of s.history){const row=el("tr");row.append(el("td",fmtTime(h.at)));for(const a of h.states)row.append(el("td",a.state+" · "+fmt(a.latency_ms)));history.append(row)}if(!s.history.length){const row=el("tr"),cell=el("td","No completed observations");cell.colSpan=3;row.append(cell);history.append(row)}}
let timer;async function load(){try{const r=await fetch("/api/state",{cache:"no-store"});if(!r.ok)throw Error();const s=await r.json();render(s);clearTimeout(timer);timer=setTimeout(load,s.running?1500:5000)}catch{document.getElementById("status").textContent="Unable to read agent state. Retrying…";timer=setTimeout(load,5000)}}
document.getElementById("run").onclick=async()=>{document.getElementById("run").disabled=true;try{await fetch("/api/scan",{method:"POST",headers:{"X-Portfolio-Scan":"1"}})}finally{load()}};load();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def reply(self, value, status=200, html=False):
        body=(value if html else json.dumps(value)).encode()
        self.send_response(status)
        self.send_header("Content-Type","text/html; charset=utf-8" if html else "application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path=="/": self.reply(PAGE,html=True)
        elif self.path=="/health": self.reply({"status":"ok"})
        elif self.path=="/api/state":
            with LOCK: data=json.loads(json.dumps(STATE))
            self.reply(data)
        else: self.reply({"error":"not found"},404)
    def do_POST(self):
        if self.path!="/api/scan": return self.reply({"error":"not found"},404)
        if self.headers.get("X-Portfolio-Scan")!="1" or self.headers.get("Sec-Fetch-Site")=="cross-site":
            return self.reply({"error":"invalid request"},403)
        if self.headers.get("Content-Length","0")!="0":
            return self.reply({"error":"body not accepted"},400)
        accepted=start_scan()
        self.reply({"accepted":accepted},202 if accepted else 429)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=int(os.getenv("PORT","8080")))
    args=parser.parse_args()
    ThreadingHTTPServer((args.host,args.port),Handler).serve_forever()
