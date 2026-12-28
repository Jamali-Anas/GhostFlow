"use strict";
(()=>{
const e=id=>document.getElementById(id), n=(tag,cls,text)=>{const x=document.createElement(tag);x.className=cls||"";x.textContent=text??"";return x};
let data={projects:[]}, project="", finishing=null;
const active=()=>data.projects.find(x=>x.id===project);
const status=s=>e("gpStatus").textContent=s;
const count=x=>Number(x).toLocaleString("fr-FR");
const budgetText=t=>t.budget?count(t.budget)+" tokens":"Aucun objectif";
const est=s=>Math.ceil(new TextEncoder().encode(s||"").length/4);
const roles={architecte:"Architecte",developpeur:"Développeur",testeur:"Testeur",reviewer:"Reviewer"};
async function call(action,extra={}){
  if(!csrf)csrf=(await(await fetch("/api/session")).json()).csrf;
  const r=await fetch("/api/ghostpro",{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify({action,project,...extra})});
  const value=await r.json();if(!r.ok)throw Error(value.error||"Action indisponible");return value;
}
function wrap(fn){return async()=>{try{await fn()}catch(err){status(err.message)}}}
function button(title,fn){const b=n("button","outline",title);b.onclick=wrap(fn);return b}
function apply(d){data=d;render()}
function render(){
  const sel=e("gpProject");sel.replaceChildren(new Option("Choisir un projet",""));
  for(const p of data.projects)sel.append(new Option(p.name,p.id));
  if(!active())project="";sel.value=project;e("gpWorkspace").hidden=!active();e("gpDelete").disabled=!active();if(!active())return;
  const p=active();e("gpMemory").value=p.memory;e("gpContextCount").textContent="≈ "+count(est(p.memory))+" tokens";
  const tasks=e("gpTasks");tasks.replaceChildren();
  const finished=p.tasks.filter(t=>t.state==="done");
  e("gpSummary").textContent=p.tasks.length+" tâche(s) · "+finished.length+" terminée(s)";
  for(const t of [...p.tasks].reverse()){
    const box=n("article","pro-task");box.append(n("span","caption",roles[t.role]+" / "+({planned:"Prévue",running:"En cours",done:"Terminée"}[t.state])));box.append(n("h4","",t.title),n("p","muted",t.goal),n("p","muted","Budget : "+budgetText(t)));
    if(t.state==="done"){
      const elapsed=t.started&&t.ended?Math.round((Date.parse(t.ended)-Date.parse(t.started))/1000):null;
      const source={observed:"journal Codex local sélectionné",estimate:"estimation manuelle",reported:"mesure déclarée"}[t.usageSource]||"inconnu";
      box.append(n("p","", "Tokens : "+(t.used==null?"non mesurés":count(t.used)+" ("+source+")")+" · Durée cockpit : "+(elapsed==null?"—":elapsed+" s")));
      if(t.observedId)box.append(n("p","muted","Mesure "+t.observedId+" · modèle "+(t.observedModel||"inconnu")+(t.observedDurationMs!=null?" · durée Codex : "+(t.observedDurationMs/1000).toFixed(1)+" s":"")));
      if(t.used!=null&&t.budget) box.append(n("p","muted",t.used>t.budget?"Objectif dépassé de "+count(t.used-t.budget)+" tokens":"Objectif restant : "+count(t.budget-t.used)+" tokens"));
      box.append(n("p","muted","Coût monétaire : non calculable sans tarif et type de facturation fiables."));
      if(t.result)box.append(n("p","",t.result));
    }
    box.append(button("Préparer le prompt",async()=>{
      const q=await call("task_prompt",{task:t.id});e("gpPreview").hidden=false;e("gpPreview").open=true;e("gpPrompt").value=q.prompt;
      const candidates=(state?.models||[]).filter(m=>m.efforts?.includes(q.effort));const model=candidates.find(m=>m.default)||candidates[0];
      e("gpPromptMeta").textContent="≈ "+count(q.estimate)+" tokens (prompt uniquement) · effort "+q.effort+(model?" · modèle disponible : "+model.name:" · catalogue indisponible/effort non confirmé")+(q.savingsEstimate!=null?" · économie indicative vs référence saisie : ≈ "+count(q.savingsEstimate):"")+(q.budget&&q.estimate>q.budget?" · prompt déjà au-dessus du budget":"");status("Prompt prêt à vérifier et copier.");
    }));
    if(t.state==="planned")box.append(button("Démarrer suivi",async()=>{apply(await call("task_start",{task:t.id}));status("Suivi démarré. Lance Codex toi-même.")}));
    if(t.state==="running")box.append(button("Terminer",async()=>{
      finishing=t.id;e("gpFinishPanel").hidden=false;const sel=e("gpObserved");sel.replaceChildren(new Option("Aucune mesure sélectionnée",""));
      for(const m of (state?.hourly?.tasks||[]))sel.append(new Option((m.project||"Projet")+" · "+count(m.tokens)+" tokens · "+(m.completed||""),m.id));
      e("gpUsed").value="";e("gpResult").value="";status("Choisis uniquement la mesure correspondant à cette tâche.");
    }));
    box.append(button("Supprimer",async()=>{if(confirm("Supprimer cette tâche locale ?")){apply(await call("task_delete",{task:t.id}));status("Tâche retirée.")}}));tasks.append(box);
  }
  if(!p.tasks.length)tasks.append(n("p","muted","Aucune tâche. Crée une mission ciblée."));
  const review=e("gpReview");review.replaceChildren();
  if(!p.review)review.append(n("p","muted","Aucun contrôle enregistré."));
  else{
    const r=p.review;review.append(n("p","insight",r.files+" fichiers analysés · "+r.findings.length+" signal(aux)"+(r.partial?" · couverture partielle":"")+" · "+r.at));
    review.append(n("p","muted",r.scope));for(const f of r.findings)review.append(n("div","pro-task",f.check+" · "+f.file+(f.line?":"+f.line:"")));
    if(!r.findings.length)review.append(n("p","muted","Aucun signal dans le périmètre couvert. Ce n’est pas une certification."));
  }
}
e("gpProject").onchange=()=>{project=e("gpProject").value;e("gpPreview").hidden=true;e("gpFinishPanel").hidden=true;render();status(active()?"Projet sélectionné. Données privées sur cet appareil.":"Sélectionne un projet.")};
e("gpCreate").onclick=wrap(async()=>{const d=await call("create",{name:e("gpName").value,path:e("gpPath").value});project=d.projects.at(-1).id;apply(d);e("gpName").value="";e("gpPath").value="";status("Projet ajouté.")});
e("gpDelete").onclick=wrap(async()=>{if(confirm("Supprimer le projet de GhostFlow et sa mémoire locale ? Les fichiers source ne sont pas modifiés.")){apply(await call("delete"));status("Projet retiré.")}});
e("gpSaveMemory").onclick=wrap(async()=>{const d=await call("memory",{memory:e("gpMemory").value});apply(d.data);status("Mémoire enregistrée. ≈ "+count(d.savedEstimate)+" tokens de doublons retirés.")});
e("gpTaskCreate").onclick=wrap(async()=>{apply(await call("task_create",{title:e("gpTitle").value,goal:e("gpGoal").value,role:e("gpRole").value,complexity:e("gpComplexity").value,budget:Number(e("gpBudget").value),baseline:Number(e("gpBaseline").value||0)}));e("gpTitle").value="";e("gpGoal").value="";status("Tâche créée.")});
e("gpCopy").onclick=wrap(async()=>{try{await navigator.clipboard.writeText(e("gpPrompt").value);status("Prompt copié. Colle-le dans Codex.")}catch{e("gpPrompt").focus();e("gpPrompt").select();status("Ctrl+C pour copier.")}});
e("gpFinish").onclick=wrap(async()=>{const match=(state?.hourly?.tasks||[]).find(m=>m.id===e("gpObserved").value);if(e("gpObserved").value&&!match)throw Error("Mesure expirée, sélectionne à nouveau.");const used=match?match.tokens:e("gpUsed").value===""?null:Number(e("gpUsed").value);apply(await call("task_finish",{task:finishing,used,usageSource:match?"observed":e("gpSource").value,observedId:match?.id,observedDurationMs:match?.durationMs,observedModel:match?.model,result:e("gpResult").value}));e("gpFinishPanel").hidden=true;status("Rapport enregistré.")});
e("gpCancelFinish").onclick=()=>{e("gpFinishPanel").hidden=true;finishing=null};
e("gpScan").onclick=wrap(async()=>{if(confirm("Analyser les sources du projet sélectionné, sans exécuter le code ?")){status("Analyse locale…");apply(await call("review"));status("Rapport de contrôle prêt.")}});
wrap(async()=>{apply(await call("list"))})();
})();
