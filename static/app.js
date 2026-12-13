const hues = {NAMER:210,LATAM:24,APAC:151,EMEA:92,Crypto:286};
const $ = id => document.getElementById(id);
let payload=null, charts=[], chartForMarket=new Map(), hiddenMarkets=new Set(), loadSequence=0;
let economyPayload=null;

function palette(){return document.documentElement.dataset.theme==="dark"
  ?{paper:"#171819",panel:"#1d1f21",ink:"#eeeae2",soft:"#d0cbc1",muted:"#aaa69d",grid:"#3d3e3e",blue:"#9bb4ff",series:[73,63,80,55,68,84,59,77,49]}
  :{paper:"#fbfaf7",panel:"#fbfaf7",ink:"#171717",soft:"#33312d",muted:"#6c6a65",grid:"#dedbd3",blue:"#1645df",series:[39,48,33,58,44,29,53,36,63]};}
function marketColor(m,i=0){const p=palette();return `hsl(${hues[m.region]??170} 66% ${p.series[i%p.series.length]}%)`;}
function params(){
  const period=$("period").value, p=new URLSearchParams({region:$("region").value,period});
  if(period==="custom"){
    const start=$("startDate").value,end=$("endDate").value;
    if(!start||!end)throw Error("Choose both dates.");
    if(start>=end)throw Error("Start date must be earlier than end date.");
    p.set("start",start);p.set("end",end);
  }
  return p;
}
function lineData(m){
  const origin=Date.parse(`${payload.start}T12:00:00Z`);
  return m.dates.map((d,i)=>({x:(Date.parse(`${d}T12:00:00Z`)-origin)/86400000,y:m.returns[i]}));
}
function commonOptions(){const p=palette();return {parsing:false,maintainAspectRatio:false,animation:false,
  interaction:{mode:"nearest",intersect:false,axis:"x"},
  plugins:{legend:{display:false},tooltip:{backgroundColor:p.panel,borderColor:p.blue,borderWidth:1,
    titleColor:p.ink,bodyColor:p.soft,callbacks:{label:c=>`${c.dataset.label}: ${c.parsed.y>=0?"+":""}${c.parsed.y.toFixed(2)}%`}}},
  scales:{x:{type:"linear",grid:{display:false},ticks:{color:p.muted,maxTicksLimit:7,callback:v=>new Date(Date.parse(`${payload.start}T12:00:00Z`)+v*86400000).toLocaleDateString(undefined,{month:"short",day:"numeric"})}},
    y:{grid:{color:p.grid},ticks:{color:p.muted,callback:v=>`${v>=0?"+":""}${v}%`}}}};}
function addLineChart(container,markets,title){
  const section=document.createElement("section");section.className="region-chart";
  const h=document.createElement("h3");h.textContent=title;section.append(h);
  const wrap=document.createElement("div");wrap.className="region-canvas";
  const canvas=document.createElement("canvas");wrap.append(canvas);section.append(wrap);container.append(section);
  const counts={};
  const datasets=markets.map(m=>{const i=counts[m.region]||0;counts[m.region]=i+1;
    chartForMarket.set(m.name,charts.length);
    return {label:m.name,data:lineData(m),borderColor:marketColor(m,i),backgroundColor:marketColor(m,i),borderWidth:1.6,pointRadius:0,pointHitRadius:5,tension:.12,spanGaps:true};});
  const opts=commonOptions();opts.scales.y.title={display:true,text:"Return (%)",color:palette().muted};
  const chartIndex=charts.length;
  charts.push(new Chart(canvas,{type:"line",data:{datasets},options:opts}));
  markets.forEach((m,i)=>{if(hiddenMarkets.has(m.name))charts[chartIndex].setDatasetVisibility(i,false);});
  charts[chartIndex].update();
}
function rankedChart(container){
  const p=palette();
  const ranked=[...payload.markets].sort((a,b)=>a.return-b.return);
  const canvas=document.createElement("canvas");container.append(canvas);
  charts.push(new Chart(canvas,{
    type:"bar",
    data:{labels:ranked.map(m=>m.name),datasets:[{
      data:ranked.map(m=>m.return),
      backgroundColor:ranked.map((m,i)=>marketColor(m,i)),borderRadius:3}]},
    options:{indexAxis:"y",maintainAspectRatio:false,animation:false,
      plugins:{legend:{display:false},tooltip:{backgroundColor:p.panel,borderColor:p.blue,borderWidth:1,titleColor:p.ink,bodyColor:p.soft,callbacks:{label:c=>` ${c.raw>=0?"+":""}${c.raw.toFixed(2)}%`}}},
      scales:{x:{grid:{color:p.grid},ticks:{color:p.muted,callback:v=>`${v}%`}},
        y:{grid:{display:false},ticks:{color:p.soft,font:{size:10}}}}}
  }));
}
function riskChart(container){
  const p=palette();
  const canvas=document.createElement("canvas");container.append(canvas);
  const points=payload.markets.map((m,i)=>({x:m.volatility,y:m.return,name:m.name,color:marketColor(m,i)}));
  charts.push(new Chart(canvas,{type:"scatter",data:{datasets:payload.markets.map((m,i)=>({label:m.name,data:[points[i]],backgroundColor:points[i].color,pointRadius:5}))},
    options:{...commonOptions(),plugins:{...commonOptions().plugins,tooltip:{...commonOptions().plugins.tooltip,callbacks:{label:c=>`${c.dataset.label}: ${c.parsed.y>=0?"+":""}${c.parsed.y.toFixed(1)}% return · ${c.parsed.x.toFixed(1)}% volatility`}}},
      scales:{x:{title:{display:true,text:"Annualised volatility (%)",color:p.muted},grid:{color:p.grid},ticks:{color:p.muted}},y:{title:{display:true,text:"Cumulative return (%)",color:p.muted},grid:{color:p.grid},ticks:{color:p.muted,callback:v=>`${v}%`}}}}}));
}
function draw(){
  charts.forEach(c=>c.destroy());charts=[];chartForMarket.clear();
  const box=$("chartPanels");box.replaceChildren();
  const type=$("chartType").value;
  if(type==="regions"){
    const groupOrder=["NAMER","LATAM","EMEA","APAC","Crypto"];
    const present=groupOrder.filter(r=>payload.markets.some(m=>m.region===r));
    present.forEach(r=>addLineChart(box,payload.markets.filter(m=>m.region===r),r));
    $("chartTitle").textContent="Cumulative return by region (%)";
    $("chartHelp").textContent="Hover for values. Use the market key below to show or hide individual lines.";
  } else if(type==="line"){
    addLineChart(box,payload.markets,"All markets");
    $("chartTitle").textContent="All markets · cumulative return (%)";
    $("chartHelp").textContent="Hover for values. Use the market key below to show or hide individual lines.";
  } else if(type==="bar"){
    rankedChart(box);$("chartTitle").textContent="Return ranking (%)";
    $("chartHelp").textContent="Total cumulative return over the selected period.";
  } else {
    riskChart(box);$("chartTitle").textContent="Risk vs. return";
    $("chartHelp").textContent="Hover over a point to identify the market.";
  }
  renderKey();$("snapshot").disabled=false;
}
function renderKey(){
  const list=$("marketList");list.replaceChildren();
  if($("chartType").value==="bar"||$("chartType").value==="risk"){
    list.innerHTML='<div class="empty">The market key is available for line charts.</div>';return;
  }
  const query=$("marketSearch").value.trim().toLowerCase();
  const regionIndex={};
  payload.markets.forEach(m=>{
    const colorIndex=regionIndex[m.region]||0;regionIndex[m.region]=colorIndex+1;
    if(query&&!m.name.toLowerCase().includes(query))return;
    const row=document.createElement("label");row.className="market-toggle";
    const check=document.createElement("input");check.type="checkbox";check.checked=!hiddenMarkets.has(m.name);
    const swatch=document.createElement("i");swatch.className="swatch";swatch.style.backgroundColor=marketColor(m,colorIndex);
    const name=document.createElement("span");name.className="market-name";name.textContent=m.name;
    const ret=document.createElement("span");ret.className=`market-return ${m.return>=0?"positive":"negative"}`;ret.textContent=`${m.return>=0?"+":""}${m.return.toFixed(1)}%`;
    check.addEventListener("change",()=>{if(check.checked)hiddenMarkets.delete(m.name);else hiddenMarkets.add(m.name);const ci=chartForMarket.get(m.name);if(ci!==undefined){const di=charts[ci].data.datasets.findIndex(d=>d.label===m.name);charts[ci].setDatasetVisibility(di,check.checked);charts[ci].update();}});
    row.append(check,swatch,name,ret);list.append(row);
  });
  if(!list.children.length)list.innerHTML='<div class="empty">No markets match that search.</div>';
}
function summary(){
  $("periodLabel").textContent=`${payload.start} → ${payload.end}`;
  $("marketCount").textContent=`${payload.markets.length} / ${payload.requested}`;
  const misses=[...payload.failed.map(x=>`${x.name}: ${x.reason}`),...payload.fx_failed.map(x=>`${x.currency} FX: ${x.reason}`)];
  $("failureNote").textContent=misses.length?`Unavailable (${misses.length}): ${misses.slice(0,8).join(" · ")}${misses.length>8?" …":""}`:"All requested market histories loaded.";
}
function money(value){
  if(value==null||!Number.isFinite(value))return "—";
  const abs=Math.abs(value);
  if(abs>=1e12)return `$${(value/1e12).toFixed(2)}T`;
  if(abs>=1e9)return `$${(value/1e9).toFixed(1)}B`;
  if(abs>=1e6)return `$${(value/1e6).toFixed(1)}M`;
  return `$${Math.round(value).toLocaleString()}`;
}
function percent(value){return value==null||!Number.isFinite(value)?"—":`${value>=0?"+":""}${value.toFixed(2)}%`;}
function renderCountryData(e){
  const rows=e?.countries||[],grid=$("countryData");
  const withGdp=rows.filter(row=>row.gdp_usd!=null).length;
  const withExports=rows.filter(row=>row.exports_usd!=null).length;
  const withImports=rows.filter(row=>row.imports_usd!=null).length;
  $("countryCount").textContent=rows.length?`${rows.length} tracked · GDP ${withGdp} · exports ${withExports} · imports ${withImports}`:"No country data for this selection";
  if(!rows.length){grid.innerHTML='<div class="empty">Country GDP and currency details are not available for this selection.</div>';return;}
  const sortKeys={exports:"exports_usd",export_growth:"export_growth_pct",imports:"imports_usd",
    import_growth:"import_growth_pct",trade_surplus:"trade_balance_usd",trade_deficit:"trade_balance_usd",gdp:"gdp_usd"};
  const key=sortKeys[$("countrySort")?.value]||"exports_usd";
  const direction=$("countrySort")?.value==="trade_deficit"?1:-1;
  const sorted=[...rows].sort((a,b)=>{
    const av=a[key],bv=b[key];
    if(av==null&&bv==null)return a.country.localeCompare(b.country);
    if(av==null)return 1;if(bv==null)return -1;
    return (av-bv)*direction;
  });
  grid.replaceChildren(...sorted.map(row=>{
    const card=document.createElement("article");card.className="country-card";
    const heading=document.createElement("div");heading.className="country-card-heading";
    const name=document.createElement("strong");name.textContent=row.country;
    const code=document.createElement("span");code.textContent=row.code;
    heading.append(name,code);
    const currency=document.createElement("div");currency.className="country-currency";
    currency.textContent=`${row.currency_name} · ${row.currency_code}`;
    const rateYear=row.exchange_year?` · ${row.exchange_year}`:"";
    const exchange=row.usd_exchange_rate==null?"—":`1 USD ≈ ${Number(row.usd_exchange_rate).toLocaleString(undefined,{maximumFractionDigits:4})} ${row.currency_code}${rateYear}`;
    const gdpYear=row.gdp_year?` · ${row.gdp_year}`:"";
    const balance=row.trade_balance_usd==null?"—":`${row.trade_balance_usd>=0?"Surplus":"Deficit"} ${money(Math.abs(row.trade_balance_usd))} · ${row.trade_year}`;
    const openness=row.trade_to_gdp_pct==null?"—":`${row.trade_to_gdp_pct.toFixed(1)}% · ${row.trade_to_gdp_year}`;
    const factGroup=(title,facts)=>{
      const group=document.createElement("div");group.className="country-fact-group";
      const label=document.createElement("h4");label.textContent=title;group.append(label);
      const metrics=document.createElement("div");metrics.className="country-metrics";
      facts.forEach(([name,value])=>{
        const fact=document.createElement("div");fact.className="country-fact";
        const keyLabel=document.createElement("span");keyLabel.textContent=name;
        const val=document.createElement("strong");val.textContent=value;
        fact.append(keyLabel,val);metrics.append(fact);
      });
      group.append(metrics);return group;
    };
    card.append(heading,currency,
      factGroup("Economy",[["GDP",row.gdp_usd==null?"—":`${money(row.gdp_usd)}${gdpYear}`],
        ["GDP growth",percent(row.gdp_growth_pct)],["GDP per capita",money(row.gdp_per_capita_usd)],
        ["Inflation",percent(row.inflation_pct)],["Official exchange rate",exchange]]),
      factGroup("Trade",[
        ["Exports",row.exports_usd==null?"—":`${money(row.exports_usd)} · ${row.exports_year}`],
        ["Export real growth",row.export_growth_pct==null?"—":`${percent(row.export_growth_pct)} · ${row.export_growth_year}`],
        ["Imports",row.imports_usd==null?"—":`${money(row.imports_usd)} · ${row.imports_year}`],
        ["Import real growth",row.import_growth_pct==null?"—":`${percent(row.import_growth_pct)} · ${row.import_growth_year}`],
        ["Trade balance",balance],["Trade / GDP",openness],
      ]));
    return card;
  }));
}
function renderEconomy(body){
  economyPayload=body;
  const e=body.economy, board=body.leaderboard, cards=$("economyCards");
  const regionLabels={world:"All markets",apac:"APAC",emea:"EMEA",namer:"NAMER",latam:"LATAM",crypto:"Crypto"};
  $("economyTitle").textContent=`${regionLabels[body.region]||"Selected region"} economy`;
  renderCountryData(e);
  if(!e?.available){
    cards.innerHTML=`<div class="empty">${e?.message||"Regional indicators are temporarily unavailable."}</div>`;
    $("economyPeriod").textContent="Annual indicators";
    $("economyNote").textContent="";
  }else{
    const values=[
      ["GDP",money(e.gdp_usd),"Current US dollars"],
      ["GDP growth",percent(e.gdp_growth_pct),"GDP weighted · annual"],
      ["GDP per capita",money(e.gdp_per_capita_usd),"Current US dollars"],
      ["Inflation",percent(e.inflation_pct),"GDP weighted · annual"],
      ["Regional MoM return",board?.available?percent(board.average_return):"—","Equal weight · USD"],
    ];
    cards.replaceChildren(...values.map(([label,value,detail])=>{
      const card=document.createElement("div");card.className="economy-card";
      const k=document.createElement("span");k.className="metric-label";k.textContent=label.toUpperCase();
      const v=document.createElement("strong");v.textContent=value;
      const d=document.createElement("small");d.textContent=detail;
      card.append(k,v,d);return card;
    }));
    const years=e.year_from&&e.year_to?(e.year_from===e.year_to?e.year_to:`${e.year_from}–${e.year_to}`):"latest available years";
    $("economyPeriod").textContent=`Annual indicators · ${years}`;
    const c=e.coverage||{};
    $("economyNote").textContent=`World Bank annual data · coverage among ${c.markets||0} tracked countries: GDP ${c.gdp||0}, export value ${c.exports||0}, import value ${c.imports||0}, trade growth ${c.export_growth||0}/${c.import_growth||0}. Growth is real year-over-year; values show each country’s data year. Trade balance uses matching export/import years.`;
  }
  if(!board?.available){
    $("leaderMonthTop").textContent="";$("leaderMonthBottom").textContent="";
    ["topCountries","bottomCountries"].forEach(id=>$(id).innerHTML=`<div class="empty">${board?.message||"Monthly country returns are unavailable."}</div>`);
    return;
  }
  const suffix=`· ${board.month}`;
  $("leaderMonthTop").textContent=suffix;$("leaderMonthBottom").textContent=suffix;
  for(const [id,items] of [["topCountries",board.top],["bottomCountries",board.bottom]]){
    const list=$(id);list.replaceChildren();
    if(!items?.length){list.innerHTML='<div class="empty">No country returns available for this month.</div>';continue;}
    items.forEach((item,index)=>{
      const row=document.createElement("div");row.className="leader-row";
      const rank=document.createElement("span");rank.className="leader-rank";rank.textContent=String(index+1).padStart(2,"0");
      const info=document.createElement("div");info.className="leader-info";
      const country=document.createElement("strong");country.textContent=item.country;
      const market=document.createElement("small");market.textContent=item.market;
      info.append(country,market);
      const result=document.createElement("b");result.className=item.return>=0?"positive":"negative";result.textContent=percent(item.return);
      row.append(rank,info,result);list.append(row);
    });
  }
  const covered=board.available, configured=board.configured;
  $("economyNote").textContent+=` Monthly index coverage: ${covered} of ${configured} tracked countries. Country returns compare the previous two month ends in USD.`;
}
async function load(forceRefresh=false){
  const sequence=++loadSequence;
  const status=$("status"),refresh=$("refresh");
  status.className="status";status.textContent=forceRefresh?"Refreshing market data…":"Loading market data…";
  refresh.disabled=true;refresh.classList.add("is-loading");refresh.setAttribute("aria-busy","true");
  $("refreshLabel").textContent=forceRefresh?"Refreshing…":"Loading…";
  $("snapshot").disabled=true;
  try{const query=params();if(forceRefresh)query.set("refresh","1");const region=$("region").value;const [marketResult,economyResult]=await Promise.allSettled([fetch(`/api/returns?${query}`).then(async r=>{const b=await r.json();if(!r.ok)throw Error(b.error||"Data request failed.");return b;}),fetch(`/api/economy?region=${encodeURIComponent(region)}${forceRefresh?"&refresh=1":""}`).then(async r=>{const b=await r.json();if(!r.ok)throw Error(b.error||"Economy request failed.");return b;})]);
    if(sequence!==loadSequence)return;
    if(marketResult.status==="rejected")throw marketResult.reason;
    const body=marketResult.value;if(!body.markets.length)throw Error("No market histories were available.");payload=body;summary();draw();
    if(economyResult.status==="fulfilled")renderEconomy(economyResult.value);else renderEconomy({economy:{available:false,message:"Regional indicators are temporarily unavailable."},leaderboard:{available:false,message:"Monthly country returns are temporarily unavailable."}});
    status.textContent=`Loaded ${body.markets.length} of ${body.requested} markets.`;}
  catch(e){if(sequence===loadSequence){status.className="status error";status.textContent=e.message;}}
  finally{if(sequence===loadSequence){refresh.disabled=false;refresh.classList.remove("is-loading");refresh.setAttribute("aria-busy","false");$("refreshLabel").textContent="Refresh data";}}
}
function snapshot(){
  if(!charts.length)return;
  const canvases=charts.map(c=>c.canvas), width=Math.max(...canvases.map(c=>c.width)), header=58, gap=14;
  const type=$("chartType").value;
  const labeledMarkets=type==="bar"?[]:payload.markets.filter(m=>!hiddenMarkets.has(m.name));
  const columns=3, rows=Math.ceil(labeledMarkets.length/columns);
  const keyHeight=labeledMarkets.length?34+rows*21:0;
  const height=header+canvases.reduce((n,c)=>n+c.height,0)+gap*(canvases.length-1)+keyHeight;
  const out=document.createElement("canvas");out.width=width;out.height=height;
  const p=palette();const ctx=out.getContext("2d");ctx.fillStyle=p.paper;ctx.fillRect(0,0,width,height);
  ctx.fillStyle=p.ink;ctx.font="600 18px Georgia, serif";ctx.fillText($("chartTitle").textContent,18,25);
  ctx.fillStyle=p.muted;ctx.font="12px 'Courier New', monospace";ctx.fillText(`${payload.start} to ${payload.end} · USD`,18,45);
  let y=header;canvases.forEach(c=>{ctx.drawImage(c,0,y,width,c.height);y+=c.height+gap;});
  if(labeledMarkets.length){
    y+=4;ctx.fillStyle=p.blue;ctx.font="600 12px 'Courier New', monospace";ctx.fillText("MARKET · RETURN AT END",18,y+12);
    const colWidth=(width-36)/columns, regionOrder={};
    labeledMarkets.forEach((m,i)=>{
      const colorIndex=type==="risk"?i:(regionOrder[m.region]||0);
      if(type!=="risk")regionOrder[m.region]=colorIndex+1;
      const x=18+(i%columns)*colWidth, yy=y+34+Math.floor(i/columns)*21;
      ctx.fillStyle=marketColor(m,colorIndex);ctx.fillRect(x,yy-8,8,8);
      ctx.fillStyle=p.soft;ctx.font="11px Georgia, serif";
      ctx.fillText(`${m.name}  ${m.return>=0?"+":""}${m.return.toFixed(1)}%`,x+14,yy);
    });
  }
  const a=document.createElement("a");a.download=`market-returns-${payload.start}-to-${payload.end}.png`;a.href=out.toDataURL("image/png");a.click();
}
$("period").addEventListener("change",()=>$("customDates").hidden=$("period").value!=="custom");
$("refresh").addEventListener("click",()=>load(true));$("chartType").addEventListener("change",()=>payload&&draw());
$("marketSearch").addEventListener("input",()=>payload&&renderKey());$("snapshot").addEventListener("click",snapshot);
$("region").addEventListener("change",()=>{hiddenMarkets.clear();load();});
$("countrySort").addEventListener("change",()=>economyPayload&&renderCountryData(economyPayload.economy));
function setTheme(theme){
  const dark=theme==="dark";
  document.documentElement.dataset.theme=dark?"dark":"light";
  const toggle=$("themeToggle");
  if(toggle){
    toggle.textContent=dark?"Light mode":"Dark mode";
    toggle.setAttribute("aria-pressed",String(dark));
  }
  const themeMeta=document.querySelector('meta[name="theme-color"]');
  if(themeMeta)themeMeta.content=dark?"#171819":"#fbfaf7";
  try{localStorage.setItem("market-returns-theme",dark?"dark":"light");}catch(_e){}
  if(payload)draw();
}
let savedTheme="light";
try{savedTheme=localStorage.getItem("market-returns-theme")||"light";}catch(_e){}
setTheme(savedTheme);
if($("themeToggle"))$("themeToggle").addEventListener("click",()=>setTheme(document.documentElement.dataset.theme==="dark"?"light":"dark"));
load();
