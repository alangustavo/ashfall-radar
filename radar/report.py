"""
Static, self-contained dashboard (no external scripts, fonts or calls): out/index.html

    python -m radar.report [out_dir]
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import analysis, macro, paper, turbulence
from .config import DATA


def _dominance_daily(data_dir):
    """Daily BTC dominance since 2013 (Coingecko), refreshed at most once a day."""
    f = data_dir / 'dominance_daily.csv'
    fresh = f.exists() and (datetime.now().timestamp() - f.stat().st_mtime) < 20 * 3600
    if not fresh:
        try:
            from . import coingecko
            coingecko.dominance_history().to_csv(f, index_label='date')
        except Exception:                               # noqa: BLE001 -- keep the old file if any
            pass
    if not f.exists():
        return []
    d = pd.read_csv(f)
    return [[r.date[:10], round(float(r.btc_dominance), 2)] for r in d.itertuples()]


def _clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (bool,)):
        return v
    if isinstance(v, float):
        return round(v, 3)
    return v


def build(data_dir=None, out_dir='site'):
    data_dir = Path(data_dir or DATA)
    m, g = analysis.load(data_dir)
    s = analysis.summary(m)
    rows = [{k: _clean(v) for k, v in r.items()} for r in s.to_dict('records')] if len(s) else []
    top = [r['symbol'] for r in rows if r['gap_avg24'] is not None][:6]
    payload = dict(
        generated=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'),
        first_hour=str(m.hour.min())[:16] if len(m) else None, last_hour=str(m.hour.max())[:16] if len(m) else None,
        hours=int(m.hour.nunique()) if len(m) else 0,
        markets=rows, history=analysis.gap_history(m, top) if len(m) else {},
        dominance=_dominance_daily(data_dir),
        global_now={k: _clean(v) for k, v in g.iloc[-1].to_dict().items()} if len(g) else {},
        turb=turbulence.VALIDATED,
        rules=dict(min_gap=analysis.MIN_GAP_APR, min_hours=analysis.OPP_MIN_HOURS,
                   max_payback=analysis.OPP_MAX_PAYBACK_DAYS, min_oi=analysis.OPP_MIN_OI_USD),
    )
    payload['global_now'].pop('hour', None)
    payload['macro'] = dict(next=macro.schedule(data_dir), stats=macro.EVENT_STATS)
    book = paper.load(data_dir)
    payload['paper'] = dict(
        started=(book['started'] or '')[:16].replace('T', ' '), notional=paper.NOTIONAL,
        exit_apr=paper.EXIT_CARRY_APR, exit_h=paper.EXIT_HOURS, max_days=paper.MAX_DAYS,
        open=[{k: _clean(v) for k, v in p.items()} for p in book['open'].values()],
        closed=book['closed'][::-1],
        equity=[[e[0][:16].replace('T', ' '), round(e[1] + e[2], 2)] for e in book['equity']])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html = TEMPLATE.replace('__DATA__', json.dumps(payload, default=str).replace('</', '<\\/'))
    (out / 'index.html').write_text(html, encoding='utf-8')
    return out / 'index.html'


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ashfall Funding Radar: Phoenix perps vs the market</title>
<style>
.viz-root{color-scheme:light;--surface-1:#ffffff;--surface-2:#f6f6f4;--text-primary:#191919;--text-secondary:#666666;
--grid:#e6e6e6;--series-1:#257de0;--good:#008a17;--warning:#b26b00;--critical:#d03b3b;--marker:#666666}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#191919;
--surface-2:#222222;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#333333;--series-1:#338ced;--good:#0aac23;--warning:#e2a03f;--critical:#eb6263;--marker:#9c9c9c}}
body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.viz-root{background:var(--surface-2);color:var(--text-primary);min-height:100vh;padding:28px 20px}
main{max-width:1100px;margin:0 auto}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:0 0 2px}h3{font-size:14px;margin:0}
.sub{color:var(--text-secondary);margin:0 0 18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin-bottom:18px}
.tile,.card{background:var(--surface-1);border-radius:10px;padding:14px 16px}
.tile .k{color:var(--text-secondary);font-size:13px}.tile .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}
.card{margin-bottom:16px}.note{color:var(--text-secondary);font-size:13px;margin:2px 0 10px}
.explain{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;font-size:14px}
.explain p{margin:4px 0 0}
svg{display:block;width:100%;height:auto;overflow:visible}
.axis text{fill:var(--text-secondary);font-size:11px}.grid line{stroke:var(--grid)}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);border:1px solid var(--grid);border-radius:8px;
padding:6px 10px;font-size:13px;box-shadow:0 2px 8px rgba(0,0,0,.15);display:none;z-index:5}
.tip b{font-variant-numeric:tabular-nums}
.tablewrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:5px 6px;border-bottom:1px solid var(--grid);white-space:nowrap}
th:first-child,td:first-child,th:nth-child(2),td:nth-child(2){text-align:left}
th{color:var(--text-secondary);font-weight:600}.pos{color:var(--good)}.neg{color:var(--critical)}.muted{color:var(--text-secondary)}
.badge{display:inline-block;border-radius:6px;padding:1px 7px;font-size:12px;font-weight:600}
.b-opp{background:color-mix(in srgb,var(--good) 15%,transparent);color:var(--good)}
.b-turb{background:color-mix(in srgb,var(--warning) 18%,transparent);color:var(--warning)}
.empty{color:var(--text-secondary);font-size:13px}
.fed-when{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums;margin:4px 0}
#fed-card.soon{box-shadow:inset 4px 0 0 var(--warning)}
.multiples{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
details summary{cursor:pointer;font-weight:600}
footer{color:var(--text-secondary);font-size:12px;margin-top:20px}
a{color:var(--series-1)}
</style></head>
<body><div class="viz-root"><main>
<h1>Ashfall Funding Radar</h1>
<p class="sub">Every Phoenix perp on Solana, compared with Binance and Hyperliquid every hour: funding gap, how long it has lasted,
what it costs to enter on the real Phoenix order book, and how many days until it pays back. Read-only: nothing here trades.</p>
<div class="tiles" id="tiles"></div>

<div class="card" id="fed-card"><h2>Scheduled turbulence: US releases that move crypto</h2>
<div id="fed"></div></div>

<div class="card"><h2>What is a funding gap?</h2>
<div class="explain">
<div><h3>Funding</h3><p>A perpetual contract never expires, so traders pay each other a small fee every hour (or 8h) to keep its price near the real price.
When most traders are <b>short</b>, shorts pay longs (negative funding). When most are <b>long</b>, longs pay shorts (positive).</p></div>
<div><h3>Why venues differ</h3><p>Each exchange is its own crowd. On a big venue buyers and sellers balance out; on a small Phoenix market a few large
sellers can push funding to −50% a year while Binance sits at +11% for the same coin.</p></div>
<div><h3>The trade</h3><p><b>Long on Phoenix, short the same amount elsewhere</b> (or the reverse). Price moves cancel out; you keep both funding payments.
Example: $1,000 long JTO on Phoenix at −57%/yr (longs receive) and $1,000 short on a venue at +11%/yr (shorts receive) earns ~68%/yr, about $1.86 a day.
It only pays if the gap <b>lasts</b> longer than the entry and exit costs take to repay, and only at a size the book can absorb.</p></div>
</div></div>

<div class="card"><h2>Opportunities now</h2>
<p class="note" id="opp-note"></p><div class="tablewrap" id="opp"></div></div>

<div class="card"><h2>Largest funding gaps (24h average)</h2>
<p class="note">Gap = Phoenix funding − median of Binance and Hyperliquid, % a year. Negative: shorts on Phoenix pay longs, so the trade is long Phoenix.
Pair earns = what Phoenix funding plus the best hedge venue's funding pay together, % a year.
Cost = measured round trip (open + close) on the live Phoenix book for $1k / $5k, plus the hedge venue's spread and taker fees on both legs.</p>
<div class="tablewrap" id="gaps"></div></div>

<div class="card"><h2>Paper carry book (simulated, no real money)</h2>
<p class="note" id="paper-note"></p><div class="tiles" id="paper-tiles"></div>
<div id="paper-eq"></div><h3 style="margin-top:12px">Open</h3><div class="tablewrap" id="paper-open"></div>
<h3 style="margin-top:12px">Closed</h3><div class="tablewrap" id="paper-closed"></div></div>

<div class="card"><h2>Can the hedge take the size?</h2>
<p class="note">For each candidate, Coingecko compares the same coin on Binance, Bybit, OKX, Bitget, Gate, MEXC, KuCoin and Hyperliquid
and picks the venue that pays the hedge leg the most. Open interest, volume and spread show whether that leg can absorb the trade;
spot depth is the money needed to move the price 2% on the five deepest spot markets (the route for someone who already holds the coin).</p>
<div class="tablewrap" id="hedge"></div></div>

<div class="card"><h2>How long do the gaps last?</h2>
<p class="note">Hourly funding gap (% a year) for the six largest. A gap that keeps its sign for days is tradeable; one that flips every few hours is not.</p>
<div class="multiples" id="hist"></div></div>

<div class="card"><h2>Turbulence alert</h2><p class="note" id="turb-note"></p><div class="tablewrap" id="turb"></div></div>

<div class="card"><h2>Bitcoin dominance since 2013</h2>
<p class="note">BTC market cap as a share of the whole crypto market (Coingecko). Rising dominance means altcoins are losing ground to Bitcoin.</p>
<div id="dom"></div></div>

<div class="card"><details><summary>All Phoenix markets</summary><div class="tablewrap" id="all" style="margin-top:10px"></div></details></div>

<div class="card"><h2>How the numbers are made</h2>
<ul class="note" style="margin:6px 0 0 18px;padding:0">
<li>Exact funding comes from each venue's own API (Phoenix, Binance, Hyperliquid), annualised with each contract's real interval. Coingecko's funding is rounded to 3 decimals, which for hourly venues is ~8.8% a year per step, so it is not used for the gap.</li>
<li>Open interest, 24h volume, basis and coverage come from the Coingecko API, matched by exact contract symbol (Phoenix kBONK = Binance 1000BONKUSDT).</li>
<li>An <b>opportunity</b> needs a gap of at least <span id="r1"></span>% a year in the same direction for <span id="r2"></span>+ hours, repaying the $1k round-trip cost within <span id="r3"></span> days at its 24h average, with at least $<span id="r4"></span> open interest on Phoenix.</li>
<li>Not modelled yet: margin on two venues, liquidation risk of one leg in a sharp move, withdrawal and transfer costs. This is a radar, not advice.</li>
</ul></div>
<footer>Data: <a href="https://www.coingecko.com/en/api">CoinGecko</a> (derivatives, global market, Solana onchain) ·
Phoenix, Binance and Hyperliquid public APIs. Updated hourly. <span id="gen"></span> ·
<a href="https://github.com/alangustavo/ashfall-radar">Source</a></footer>
<div class="tip" id="tip"></div>
</main></div>
<script>
const D=__DATA__;
const SVG_TAGS=new Set(['svg','g','line','path','rect','circle','text']);
function el(tag,attrs,parent,text){const e=SVG_TAGS.has(tag)?document.createElementNS('http://www.w3.org/2000/svg',tag):document.createElement(tag);
 for(const k in attrs||{})e.setAttribute(k,attrs[k]);if(text!==undefined)e.textContent=text;if(parent)parent.appendChild(e);return e}
const num=(v,d=1)=>v==null?'—':(+v).toFixed(d);
const apr=v=>v==null?{text:'—',cls:'muted'}:{text:(v>0?'+':'')+(+v).toFixed(1)+'%',cls:v>0.05?'pos':v<-0.05?'neg':''};
const usd=v=>v==null?'—':'$'+Math.round(+v).toLocaleString('en-US');
const pc=v=>v==null?{text:'too thin',cls:'muted'}:(+v).toFixed(2)+'%';
function niceTicks(a,b,n){const span=b-a,raw=span/n,mag=10**Math.floor(Math.log10(raw||1)),f=raw/mag;
 const step=(f<1.5?1:f<3?2:f<7?5:10)*mag,out=[];for(let v=Math.ceil(a/step)*step;v<=b+1e-9;v+=step)out.push(+v.toFixed(10));return out}
const opps=D.markets.filter(r=>r.opportunity), turbs=D.markets.filter(r=>r.turbulence);
function tiles(){const t=document.getElementById('tiles');const g=D.global_now||{};
 const items=[['Phoenix markets',D.markets.length],['Hours collected',D.hours],['Opportunities now',opps.length],
  ['Turbulence alerts',turbs.length],['BTC dominance',g.btc_dominance!=null?(+g.btc_dominance).toFixed(1)+'%':'—']];
 for(const [k,v] of items){const d=el('div',{class:'tile'},t);el('div',{class:'k'},d,k);el('div',{class:'v'},d,v)}}
function table(id,rows,cols,empty){const host=document.getElementById(id);if(!rows.length){el('p',{class:'empty'},host,empty||'None.');return}
 const t=el('table',{},host),h=el('tr',{},el('thead',{},t));for(const c of cols)el('th',{},h,c[0]);const b=el('tbody',{},t);
 for(const r of rows){const tr=el('tr',{},b);for(const c of cols){const v=c[1](r);const td=el('td',{},tr);
  if(v&&v.badge){el('span',{class:'badge '+v.badge},td,v.text)}else{td.textContent=(v&&v.text!==undefined)?v.text:v;if(v&&v.cls)td.className=v.cls}}}}
const status=r=>r.opportunity?{badge:'b-opp',text:'✓ opportunity'}:r.turbulence?{badge:'b-turb',text:'⚠ turbulence'}:
 (r.hours_open>0?{text:'open '+r.hours_open+'h',cls:'muted'}:{text:'',cls:''});
const hedgeTxt=r=>r.hedge_venue?(r.side==='Long Phoenix'?'short ':'long ')+r.hedge_venue+' '+apr(r.hedge_apr).text:'—';
const COLS=[['Market',r=>r.symbol],['Phoenix side',r=>r.side||'—'],['Phoenix funding',r=>apr(r.phoenix_apr)],
 ['Best hedge (Coingecko)',hedgeTxt],['Pair earns/yr (24h)',r=>r.carry_avg24==null?'—':{text:'+'+num(r.carry_avg24,1)+'%',cls:'pos'}],
 ['Hours open',r=>r.hours_open],
 ['Cost $1k',r=>r.cost_1k==null&&r.cost_5k==null?'—':pc(r.cost_1k)],['Cost $5k',r=>r.cost_1k==null&&r.cost_5k==null?'—':pc(r.cost_5k)],
 ['Pays back in',r=>r.payback_days==null?'—':num(r.payback_days,1)+' d'],['Phoenix OI',r=>usd(r.oi_usd)],['Status',status]];
function lineChart(host,pts,opts){if(pts.length<2){el('p',{class:'empty'},host,'Needs two hours of data.');return}
 const W=opts.w||520,H=opts.h||170,m={l:52,r:10,t:8,b:22};const xs=pts.map(p=>new Date(p[0].replace(' ','T')+(p[0].length>10?'Z':'T00:00:00Z')).getTime());
 const ys=pts.map(p=>p[1]);let y0=Math.min(...ys,opts.zero?0:Infinity),y1=Math.max(...ys,opts.zero?0:-Infinity);const pad=(y1-y0)*0.1||1;y0-=pad;y1+=pad;
 const X=t=>m.l+(t-xs[0])/(xs[xs.length-1]-xs[0]||1)*(W-m.l-m.r),Y=v=>m.t+(1-(v-y0)/(y1-y0))*(H-m.t-m.b);
 const svg=el('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':opts.label},host);const g=el('g',{class:'grid axis'},svg);
 for(const v of niceTicks(y0,y1,4)){el('line',{x1:m.l,x2:W-m.r,y1:Y(v),y2:Y(v)},g);el('text',{x:m.l-6,y:Y(v)+4,'text-anchor':'end'},g,v+opts.unit)}
 const fmt=t=>new Date(t).toLocaleString('en-US',opts.long?{year:'numeric',timeZone:'UTC'}:{month:'short',day:'numeric',hour:'2-digit',hourCycle:'h23',timeZone:'UTC'});
 const n=Math.min(4,xs.length-1),seen=new Set();for(let i=0;i<=n;i++){const t=xs[0]+(xs[xs.length-1]-xs[0])*i/n,lab=fmt(t)+(opts.long?'':'h');
  if(seen.has(lab))continue;seen.add(lab);el('text',{x:X(t),y:H-5,'text-anchor':i==0?'start':i==n?'end':'middle'},g,lab)}
 if(opts.zero&&y0<0&&y1>0)el('line',{x1:m.l,x2:W-m.r,y1:Y(0),y2:Y(0),stroke:'var(--marker)','stroke-dasharray':'3 4'},svg);
 el('path',{d:pts.map((p,i)=>(i?'L':'M')+X(xs[i]).toFixed(1)+','+Y(p[1]).toFixed(1)).join(''),fill:'none',stroke:'var(--series-1)','stroke-width':2,'stroke-linejoin':'round'},svg);
 const hair=el('line',{y1:m.t,y2:H-m.b,stroke:'var(--marker)',visibility:'hidden'},svg);
 const dot=el('circle',{r:4,fill:'var(--series-1)',stroke:'var(--surface-1)','stroke-width':2,visibility:'hidden'},svg);const tip=document.getElementById('tip');
 svg.addEventListener('pointermove',ev=>{const r=svg.getBoundingClientRect();const x=(ev.clientX-r.left)/r.width*W;let lo=0,hi=xs.length-1;
  const t=xs[0]+(x-m.l)/(W-m.l-m.r)*(xs[xs.length-1]-xs[0]);while(hi-lo>1){const mid=(lo+hi)>>1;if(xs[mid]<t)lo=mid;else hi=mid}
  const i=Math.abs(xs[lo]-t)<Math.abs(xs[hi]-t)?lo:hi;hair.setAttribute('x1',X(xs[i]));hair.setAttribute('x2',X(xs[i]));hair.setAttribute('visibility','visible');
  dot.setAttribute('cx',X(xs[i]));dot.setAttribute('cy',Y(pts[i][1]));dot.setAttribute('visibility','visible');
  tip.replaceChildren();el('b',{},tip,(opts.unit==='%'&&!opts.long&&pts[i][1]>0?'+':'')+pts[i][1].toFixed(opts.long?1:1)+opts.unit);
  const s=el('div',{},tip,pts[i][0]+(opts.long?'':' UTC'));s.style.color='var(--text-secondary)';
  tip.style.display='block';tip.style.left=(ev.clientX+14)+'px';tip.style.top=(ev.clientY-10)+'px'});
 svg.addEventListener('pointerleave',()=>{hair.setAttribute('visibility','hidden');dot.setAttribute('visibility','hidden');tip.style.display='none'})}
tiles();
{const M=D.macro,host=document.getElementById('fed'),fmt=t=>new Date(t).toLocaleString('en-US',{weekday:'short',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23',timeZone:'UTC'})+' UTC';
 const left=t=>{const ms=new Date(t)-Date.now(),h=Math.max(0,Math.floor(ms/3.6e6)),d=Math.floor(h/24);return ms<=0?'now':(d?d+' d ':'')+(h%24)+' h'};
 if(!M.next.length){el('p',{class:'empty'},host,'Release calendar unavailable right now.')}else{
  const n0=M.next[0],s0=M.stats[n0.event],soon=new Date(n0.time_utc)-Date.now()<48*3.6e6;
  if(soon)document.getElementById('fed-card').classList.add('soon');
  el('div',{class:'fed-when'},host,(soon?'⚠ ':'')+s0.label+' · '+fmt(n0.time_utc)+' · in '+left(n0.time_utc));
  el('p',{class:'note'},host,(n0.projections?'With economic projections (dot plot). ':'')+
   `Since 2022 the first hour after a ${s0.label.toLowerCase()} moved BTC ${s0.btc_x.toFixed(1)}× its usual for that hour (above usual in ${Math.round(s0.btc_share*100)}% of ${s0.n}), ETH ${s0.eth_x.toFixed(1)}×.`+
   (s0.note?' '+s0.note+'.':'')+' No reliable direction before or after. For a carry trade this is a margin warning: both legs cancel in price, but a sharp move can liquidate one of them.');
  table('fed',M.next.slice(0,8).map(e=>({e,s:M.stats[e.event]})),[['Release',r=>r.s.label+(r.e.projections?' + projections':'')],['When',r=>fmt(r.e.time_utc)],['In',r=>left(r.e.time_utc)],
   ['BTC 1st hour vs usual',r=>r.s.btc_x.toFixed(1)+'×'],['Above usual',r=>Math.round(r.s.btc_share*100)+'%'],['ETH 1st hour',r=>r.s.eth_x.toFixed(1)+'×']]);
  el('p',{class:'note'},host,'Sources: federalreserve.gov (Fed decisions, 14:00 New York) and FRED, St. Louis Fed (CPI, jobs, PCE, 08:30 New York). GDP releases showed no effect and are not listed.')}}
const R=D.rules;document.getElementById('opp-note').textContent=
 `A gap of at least ${R.min_gap}% a year, same direction for ${R.min_hours}+ hours, that repays its $1k round-trip cost within ${R.max_payback} days. `+
 (D.hours<R.min_hours?`The radar started ${D.first_hour} UTC: opportunities need ${R.min_hours} hours of history.`:'');
table('opp',opps,COLS,'None right now.');
table('gaps',D.markets.filter(r=>r.gap_avg24!=null).slice().sort((a,b)=>(b.carry_avg24??Math.abs(b.gap_avg24))-(a.carry_avg24??Math.abs(a.gap_avg24))).slice(0,20),COLS);
table('hedge',D.markets.filter(r=>r.cost_1k!=null||r.cost_5k!=null).slice(0,20),[['Market',r=>r.symbol],['Phoenix side',r=>r.side||'—'],
 ['Hedge venue',r=>r.hedge_venue||'—'],['Pays every',r=>r.hedge_interval_h?num(r.hedge_interval_h,0)+'h':'—'],
 ['Venues with this coin',r=>r.hedge_venues_n??'—'],['Hedge open interest',r=>usd(r.hedge_oi_usd)],['Hedge 24h volume',r=>usd(r.hedge_vol24_usd)],
 ['Hedge spread',r=>r.hedge_spread_pct==null?'—':num(r.hedge_spread_pct,3)+'%'],['Spot depth +2%',r=>usd(r.spot_up_usd)],['Spot depth −2%',r=>usd(r.spot_down_usd)],
 ['Phoenix open interest',r=>usd(r.oi_usd)]],'No candidates priced yet.');
const P=D.paper,money=v=>v==null?'—':{text:(v>=0?'+$':'−$')+Math.abs(v).toFixed(2),cls:v>0.005?'pos':v<-0.005?'neg':''};
document.getElementById('paper-note').textContent=`Every opportunity opens $${P.notional.toLocaleString('en-US')} on each leg: Phoenix and the hedge venue Coingecko ranks best at that hour. `+
 `It pays the measured round-trip cost (half in, half out), collects funding every hour at the live rates of both venues, marks both legs to market, `+
 `and exits when the pair earns under ${P.exit_apr}%/yr for ${P.exit_h} hours in a row (or after ${P.max_days} days). `+(P.started?`Running since ${P.started} UTC.`:'Starts with the first opportunity.');
{const pt=document.getElementById('paper-tiles'),real=P.closed.reduce((a,c)=>a+c.pnl,0),
 unreal=P.open.reduce((a,p)=>a+p.funding+p.price_pnl-p.entry_cost-p.exit_cost,0),wins=P.closed.filter(c=>c.pnl>0).length;
 for(const [k,v] of [['Open positions',P.open.length],['Closed trades',P.closed.length],['Winners',P.closed.length?wins+' of '+P.closed.length:'—'],
  ['Realised P&L',money(real).text],['Open P&L',money(unreal).text]]){const d=el('div',{class:'tile'},pt);el('div',{class:'k'},d,k);el('div',{class:'v'},d,v)}}
if(P.equity.length>1)lineChart(document.getElementById('paper-eq'),P.equity,{label:'Paper book P&L',unit:'$',zero:true,hourly:true,w:1040,h:200});
table('paper-open',P.open,[['Market',r=>r.symbol],['Phoenix side',r=>r.long_phoenix?'Long':'Short'],['Hedge',r=>r.hedge_venue],['Opened',r=>r.opened.slice(0,16).replace('T',' ')],
 ['Hours',r=>r.hours],['Pair earns now',r=>apr(r.carry_now)],['Funding',r=>money(r.funding)],['Price drift',r=>money(r.price_pnl)],
 ['Costs',r=>money(-(r.entry_cost+r.exit_cost))],['Net if closed now',r=>money(r.funding+r.price_pnl-r.entry_cost-r.exit_cost)]],'No open positions.');
table('paper-closed',P.closed,[['Market',r=>r.symbol],['Phoenix side',r=>r.long_phoenix?'Long':'Short'],['Hedge',r=>r.hedge_venue],['Hours',r=>r.hours],
 ['Funding',r=>money(r.funding)],['Price drift',r=>money(r.price_pnl)],['Costs',r=>money(-r.costs)],['Net',r=>money(r.pnl)],['Exit',r=>r.reason]],'No closed trades yet.');
const hh=document.getElementById('hist');for(const [sym,pts] of Object.entries(D.history)){const box=el('div',{},hh);el('h3',{},box,sym);lineChart(box,pts,{label:sym+' funding gap',unit:'%',zero:true,hourly:true})}
if(!Object.keys(D.history).length)el('p',{class:'empty'},hh,'No data yet.');
const T=D.turb;document.getElementById('turb-note').textContent=`When a market's hourly volume reaches ${T.threshold}× its 7-day median, a move of ${T.move_pct}%+ within ${T.horizon_h}h `+
 `followed ${Math.round(T.hit_after_spike*100)}% of the time vs ${Math.round(T.hit_matched*100)}% for comparable hours (${T.sample}, ${T.n_spikes} spikes). It warns of a big move, not its direction.`;
table('turb',D.markets.filter(r=>r.vol_ratio!=null).sort((a,b)=>b.vol_ratio-a.vol_ratio),[['Market',r=>r.symbol],['Last hour volume vs 7-day median',r=>num(r.vol_ratio,2)+'×'],
 ['Status',r=>r.turbulence?{badge:'b-turb',text:'⚠ turbulence'}:{text:'calm',cls:'muted'}]],'No liquid markets measured yet.');
lineChart(document.getElementById('dom'),D.dominance,{label:'Bitcoin dominance',unit:'%',long:true,w:1040,h:260});
table('all',D.markets.slice().sort((a,b)=>a.symbol.localeCompare(b.symbol)),[['Market',r=>r.symbol],['Class',r=>r.asset_class||''],
 ['Phoenix',r=>apr(r.phoenix_apr)],['Binance',r=>apr(r.binance_apr)],['Hyperliquid',r=>apr(r.hyperliquid_apr)],['Gap now',r=>apr(r.gap_now)],
 ['Basis',r=>r.basis_pct==null?'—':num(r.basis_pct,3)+'%'],['Phoenix OI',r=>usd(r.oi_usd)],['24h volume',r=>usd(r.vol24_usd)]]);
for(const [i,v] of [['r1',R.min_gap],['r2',R.min_hours],['r3',R.max_payback],['r4',R.min_oi.toLocaleString('en-US')]])document.getElementById(i).textContent=v;
document.getElementById('gen').textContent='Last update '+(D.last_hour||'—')+' UTC';
</script></body></html>
"""

if __name__ == '__main__':
    print('wrote', build(out_dir=sys.argv[1] if len(sys.argv) > 1 else 'site'))
