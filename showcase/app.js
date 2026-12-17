"use strict";
const $ = selector => document.querySelector(selector);
const esc = s => String(s ?? "—").replace(/[&<>"']/g, v => "&#" + v.charCodeAt(0) + ";");
const {summary:s, pairs} = audit;
const arms = ["full","no_verifier"];
const nameOf = m => m === "full" ? "Full agent" : "Historical bypass";
const label = v => v === "positive" ? "Positive" : v === "negative_or_failed" ? "Negative / failed" : "No prediction";
const statusName = {VERIFIED:"Matched", PARTIALLY_VERIFIED:"Partial match", UNVERIFIED:"Unverified", SKIPPED:"Check skipped"};
const pilot = p => arms.some(m=>p[m].claims[0]?.pilot);
const partial = p => arms.some(m=>!p[m].complete);
const filters = {all:()=>true, pilot, partial, diff:p=>!partial(p) && p.full.label!==p.no_verifier.label,
  empty:p=>arms.some(m=>p[m].complete && !p[m].claims.length), both:p=>arms.every(m=>p[m].claims.length)};
const examples = ["0f3a4d1dcb0d3feb","3ab2a1d014ffd529","1f67590639394d16"];
const rank = p => examples.indexOf(p.id.slice(7))<0 ? 3 : examples.indexOf(p.id.slice(7));
const ordered = [...pairs].sort((a,b)=>rank(a)-rank(b)||a.drug.localeCompare(b.drug));
const metric = (body,title,caption)=>'<div><strong>'+body+'</strong><b>'+title+'</b><small>'+caption+'</small></div>';
const trace = s.full.trace;
$("#metrics").innerHTML = metric(s.total,"Drug–disease pairs","repoDB proxy labels") +
 metric(s.joint,"Both runs complete",s.bothClaims+" pairs with claims in both") +
 metric(s.full.paired.correct+' <i>vs</i> '+s.no_verifier.paired.correct,"Correct on "+s.joint+" shared pairs","Full agent vs historical bypass") +
 metric(trace.VERIFIED+' <i>/ '+s.full.claims+'</i>',"Full claims with all quotes matched",trace.PARTIALLY_VERIFIED+" partial · "+trace.UNVERIFIED+" unverified");
$("#explain").innerHTML = '<div class="grid">'+arms.map(m=>{
 const r=s[m];
 return '<div><b>'+nameOf(m)+'</b><p>'+r.all.n+' completed · '+r.partial+' incomplete · '+r.empty+' completed without claims. '+r.cited+' of '+r.claims+' claims cite a PMID.</p><p>F1 on own completions '+r.all.f1.toFixed(3)+' · paired F1 '+r.paired.f1.toFixed(3)+'</p></div>';
}).join("")+'</div><p>The historical bypass skipped quote checks, the quality gate and retries. Its '+s.no_verifier.claims+' unchecked claims have unknown support. This comparison cannot isolate the verifier. A matched quote may still be irrelevant.</p><p>Only '+s.wins.reduce((a,b)=>a+b)+' paired predictions differ. Exact two-sided McNemar p = '+s.exactP.toFixed(2)+'. Proxy agreement measures historical labels, not patient outcomes. The abstract pilot covers six first citations in three pairs, with one AI reviewer and no independent human validation.</p>';
let active, mode;
function list(){
 const q=$("#find").value.toLowerCase().trim();
 const rows=ordered.filter(p=>filters[$("#filter").value](p) && [p.drug,p.disease,p.id].join(" ").toLowerCase().includes(q));
 $("#count").textContent=rows.length;
 $("#list").innerHTML=rows.map(p=>'<a href="#'+p.id+'/full" '+(p===active?'aria-current="true"':'')+'><b>'+esc(p.drug)+'</b><small>'+esc(p.disease)+'</small>'+
 (rank(p)<3?'<span class="hint">'+["01 · Source match","02 · Evidence gap","03 · Incomplete"][rank(p)]+'</span>':'')+'</a>').join("") || "<p>No matches. Try another filter.</p>";
 return rows;
}
function filter(){
 const rows=list();
 if(!rows.length){$("#detail").innerHTML="<h2>No matching cases</h2>";return;}
 if(!rows.includes(active)) location.hash=rows[0].id+"/full";
 else detail();
}
function claim(c,i){
 const review=c.pilot;
 return '<section class="claim"><div class="row"><span class="kicker">Claim '+String(i+1).padStart(2,"0")+'</span><span class="badge '+c.trace+'">'+statusName[c.trace]+'</span></div><h3>'+esc(c.text)+'</h3>'+
 (review?'<div class="review"><b>AI abstract review · '+(review[1]==="SUPPORTED"?"Text supports claim":"Indeterminate")+'</b><p>'+esc(review[2])+'</p><small>First reference only · PMID '+esc(review[0])+' · No human adjudication</small></div>':'')+
 (c.citations.map((e,j)=>'<details class="ref" '+(!i&&!j?'open':'')+'><summary>PMID '+esc(e.pmid)+' &nbsp; · &nbsp; '+statusName[e.check]+'</summary>'+
 '<blockquote>'+esc(e.snippet||"No excerpt recorded.")+'</blockquote>'+
 (e.error?'<p>'+esc(e.error)+'</p>':'')+
 (/^[0-9]+$/.test(e.pmid)?'<a href="https://pubmed.ncbi.nlm.nih.gov/'+e.pmid+'/" target="_blank" rel="noopener">Read original abstract ↗</a>':'Invalid source identifier')+'</details>').join("")||'<p>No paper evidence attached.</p>')+'</section>';
}
function detail(){
 const p=active, run=p[mode];
 const src='https://github.com/Chelsea-19/OrphanCure-AI/blob/'+audit.source+'/eval_results/full_pipeline_scaled_50/reports/'+mode+'/'+p.id+'.md';
 $("#detail").innerHTML='<div class="row"><span class="kicker">'+esc(p.id)+'</span><a href="'+src+'" target="_blank" rel="noopener">Frozen report ↗</a></div><h2>'+esc(p.drug)+' <span> / </span> '+esc(p.disease)+'</h2><p>repoDB proxy · '+label(p.proxy)+'</p>'+
 '<div class="grid tabs">'+arms.map(m=>'<a href="#'+p.id+'/'+m+'" '+(m===mode?'aria-current="true"':'')+'>'+nameOf(m)+'<b>'+label(p[m].label)+'</b></a>').join("")+'</div>'+
 (run.complete?'<div class="flow"><span>Targets <b>'+esc(run.targets)+'</b></span><span>Papers <b>'+esc(run.retrieved)+'</b></span><span>Claims <b>'+run.claims.length+'</b></span><span>Retries <b>'+esc(run.reruns)+'</b></span><span>'+run.seconds.toFixed(1)+' s</span></div>':'')+
 (mode==="no_verifier"?'<p class="notice">Quote verification and quality checks were skipped in this historical run.</p>':'')+
 (run.claims.length?run.claims.map(claim).join(""):'<section class="claim"><h3>'+(run.complete?'Completed without claims':'Incomplete run')+'</h3><p>'+esc(run.error||"No claims to check. The report still counts toward completion.")+'</p><p>Quote match and semantic support rates are undefined.</p></section>');
}
function route(){
 const [id,m]=location.hash.slice(1).split("/");
 active=pairs.find(p=>p.id===id)||ordered[0]; mode=arms.includes(m)?m:"full";
 if(!list().includes(active)){$("#filter").value="all";$("#find").value="";list();}
 const a=$("#list [aria-current]");
 if(a)$("#list").scrollTop=a.offsetTop-$("#list").offsetTop-55;
 detail();
}
$("#find").oninput=filter;$("#filter").onchange=filter;
window.addEventListener("hashchange",route);route();
