const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const {JSDOM}=require('jsdom');
const jsonResponse=(data,status=200)=>({ok:status<400,status,headers:{get:()=> 'application/json'},json:async()=>data});
const code=fs.readFileSync(__dirname+'/static/admin-match-updates.js','utf8');const tick=()=>new Promise(r=>setImmediate(r));
async function setup(t,html){
 const dom=new JSDOM(html||'<section id="matches"><div class="match-card"><form action="/match/1/timing" method="post"><input name="csrf_token" value="csrf"><button name="action" value="start">Start</button></form></div></section>',{url:'https://tournament.test/tournament/1',runScripts:'outside-only'});t.after(()=>dom.window.close());const w=dom.window;let requests=[],refreshes=[];
 w.TournamentEvents={refresh:async opts=>refreshes.push(opts)};w.fetch=async(url,opts)=>{if(url==='/language/csrf')return jsonResponse({csrf_token:'fresh-csrf'});requests.push({url,opts});return jsonResponse({ok:true,messages:['Zapisano czas meczu.']});};w.eval(code);
 async function submit(){const form=w.document.querySelector('form');const event=new w.SubmitEvent('submit',{cancelable:true,bubbles:true,submitter:form.querySelector('button')});assert.equal(form.dispatchEvent(event),false);await tick();return form;}
 return {w,requests,refreshes,submit};
}
test('Admin actions request JSON and refresh entity deltas, without HTML navigation',async t=>{const {w,requests,refreshes,submit}=await setup(t);const form=await submit();assert.equal(requests.length,1);assert.equal(requests[0].opts.headers['X-Tournament-Action'],'1');assert.equal(requests[0].opts.body.get('action'),'start');assert.equal(requests[0].opts.body.get('csrf_token'),'fresh-csrf');assert.equal(refreshes[0].submitted,form);assert.equal(form.elements[0].disabled,false);assert.equal(w.location.pathname,'/tournament/1');});
test('Validation failure keeps inputs and does not request a page',async t=>{const {w,refreshes,submit}=await setup(t);w.fetch=async url=>url==='/language/csrf'?jsonResponse({csrf_token:'fresh-csrf'}):jsonResponse({ok:false,messages:['Błędna godzina']},422);await submit();assert.equal(refreshes.length,0);assert.equal(w.document.querySelector('input').value,'csrf');assert.match(w.document.querySelector('.match-save-notice').textContent,/Błędna/);});
test('A failed connection is not replayed automatically',async t=>{const {w,refreshes,submit}=await setup(t);let calls=0;w.fetch=async()=>{calls++;throw new Error('Offline');};await submit();assert.equal(calls,1);assert.equal(refreshes.length,0);assert.equal(w.document.querySelector('button').disabled,false);});
test('One phase-rules submit sends all phases and final together without navigation',async t=>{const {w,requests,refreshes,submit}=await setup(t,'<form id="phase-rules-form" action="/tournament/1/rules" method="post"><input name="csrf_token" value="csrf"><input name="phase_id" value="1"><input name="phase_id" value="2"><input name="phase_1_best_of" value="3"><input name="phase_2_best_of" value="3"><input name="final_best_of" value="5"><input name="final_points_to" value="21"><button>Save</button></form>');await submit();assert.equal(requests.length,1);assert.deepEqual(requests[0].opts.body.getAll('phase_id'),['1','2']);assert.equal(requests[0].opts.body.get('final_best_of'),'5');assert.equal(requests[0].opts.body.get('final_points_to'),'21');assert.equal(refreshes.length,1);assert.equal(w.location.pathname,'/tournament/1');});

test('Completed match results can still be corrected in place',async t=>{const {requests,refreshes,submit}=await setup(t,'<section id="completed-matches"><form action="/match/1/result" method="post"><input name="csrf_token" value="csrf"><input name="set_1_p1" value="3"><button>Save</button></form></section>');await submit();assert.equal(requests.length,1);assert.equal(requests[0].opts.body.get('set_1_p1'),'3');assert.equal(refreshes.length,1);});

test('Manual result moves immediately to completed despite a timing button named action',async t=>{
 const eventsCode=fs.readFileSync(__dirname+'/static/tournament-events.js','utf8');
 const match=(finished=false)=>`<article data-event-key="match:1" data-result-version="${finished?'1:15-9,15-9':':[]'}" data-event-complete="${finished?'1':'0'}" data-result-score="${finished?'15-9, 15-9':''}" data-match-number="1" data-player1="1" data-player2="2"><form action="/match/1/result"><input name="set_1_p1" value="${finished?'15':''}"><input name="set_1_p2" value="${finished?'9':''}"><button>Save result</button></form>${finished?'':'<form action="/match/1/timing"><button name="action" value="start">Start now</button></form>'}</article>`;
 const {w}=await setup(t,`<div id="tournament-events" data-url="/tournament/1/updates" data-public="0"></div><div id="refresh-status"></div><section id="matches"><div data-event-list="admin-upcoming">${match()}<article data-event-key="match:2"><form action="/match/2/timing"><input name="manual_start" value="10:00"><button name="action" value="start">Start now</button></form></article></div></section><details id="completed-matches"><summary>Completed (<span data-admin-completed-count>0</span>)</summary><div data-event-list="admin-completed"></div></details>`);
 w.setInterval=()=>{};w.scrollTo=()=>{};let saved=false,posts=0;
 w.fetch=async(url,opts={})=>{
  if(url==='/language/csrf')return jsonResponse({csrf_token:'fresh-csrf'});
  if(opts.method==='POST'){posts++;saved=true;return jsonResponse({ok:true,messages:['Saved']});}
  return saved?jsonResponse({cursor:'saved',entities:{'match:1':match(true)},removed:[],layout:{upcoming:['match:2'],completed:['match:1']}}):{status:304};
 };
 // Browsers expose a control named "action" in place of form.action. JSDOM does not.
 w.document.querySelectorAll('form').forEach(form=>{const action=form.querySelector('[name="action"]');if(action)Object.defineProperty(form,'action',{value:action});});
 w.eval(eventsCode);await tick();
 const card=w.document.querySelector('[data-event-key="match:1"]'),form=card.querySelector('form');
 const other=w.document.querySelector('[name="manual_start"]');other.value='12:34';other.dispatchEvent(new w.Event('input',{bubbles:true}));
 form.elements.namedItem('set_1_p1').value='15';form.elements.namedItem('set_1_p2').value='9';form.dispatchEvent(new w.Event('input',{bubbles:true}));
 form.dispatchEvent(new w.SubmitEvent('submit',{cancelable:true,bubbles:true,submitter:form.querySelector('button')}));await tick();
 assert.equal(posts,1);assert.equal(card.parentElement.dataset.eventList,'admin-completed');
 assert.equal(w.document.querySelector('[data-admin-completed-count]').textContent,'1');assert.equal(w.document.getElementById('completed-matches').open,false);
 assert.equal(w.document.querySelector('.match-save-notice').dataset.error,'false');assert.equal(w.document.querySelector('.match-save-notice').textContent,'Saved');
 assert.equal(other.value,'12:34');assert.equal(w.location.pathname,'/tournament/1');
});

test('Start now reads the URL attribute even when the action control shadows the form property',async t=>{
 const {w,requests,submit}=await setup(t);const form=w.document.querySelector('form');Object.defineProperty(form,'action',{value:form.querySelector('[name="action"]')});
 await submit();assert.equal(requests.length,1);assert.equal(requests[0].url,'https://tournament.test/match/1/timing');assert.equal(requests[0].opts.body.get('action'),'start');
});

test('A long-open page replaces stale form and header tokens before its only POST',async t=>{
 const {w,requests,submit}=await setup(t);let installed;
 w.updateCsrfToken=value=>{installed=value;};
 await submit();assert.equal(installed,'fresh-csrf');assert.equal(requests.length,1);
 assert.equal(requests[0].opts.body.get('csrf_token'),'fresh-csrf');assert.equal(requests[0].opts.headers['X-CSRFToken'],'fresh-csrf');
});

test('HTML errors keep entered scores without a JSON parser message or POST replay',async t=>{
 const {w,refreshes,submit}=await setup(t);let posts=0;
 w.fetch=async url=>{
  if(url==='/language/csrf')return jsonResponse({csrf_token:'fresh-csrf'});
  posts++;return {ok:false,status:400,headers:{get:()=> 'text/html'},json:async()=>{throw new Error('Unexpected token <');}};
 };
 await submit();assert.equal(posts,1);assert.equal(refreshes.length,0);assert.equal(w.document.querySelector('input').value,'csrf');
 const notice=w.document.querySelector('.match-save-notice');assert.equal(notice.dataset.error,'true');assert.match(notice.textContent,/sesję logowania/);assert.doesNotMatch(notice.textContent,/Unexpected token/);
});

test('A structured rejection displays its message and preserves the form',async t=>{
 const {w,submit}=await setup(t);let posts=0;
 w.fetch=async url=>url==='/language/csrf'?jsonResponse({csrf_token:'fresh-csrf'}):(posts++,jsonResponse({ok:false,messages:['Token bezpieczeństwa wygasł.']},400));
 await submit();assert.equal(posts,1);assert.equal(w.document.querySelector('.match-save-notice').textContent,'Token bezpieczeństwa wygasł.');assert.equal(w.document.querySelector('button').disabled,false);
});

test('Failed token refresh never sends or loses the result',async t=>{
 const {w,submit}=await setup(t);const urls=[];
 w.fetch=async url=>{urls.push(url);return {ok:false,status:502,headers:{get:()=> 'text/html'}};};
 await submit();assert.deepEqual(urls,['/language/csrf']);assert.equal(w.document.querySelector('input').value,'csrf');assert.equal(w.document.querySelector('button').disabled,false);
});
