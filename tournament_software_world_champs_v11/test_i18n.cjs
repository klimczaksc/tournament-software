const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const {JSDOM}=require('jsdom');
const catalog=JSON.parse(fs.readFileSync(__dirname+'/translations/ui.json','utf8'));
const i18n=fs.readFileSync(__dirname+'/static/i18n.js','utf8');const events=fs.readFileSync(__dirname+'/static/tournament-events.js','utf8');const tick=()=>new Promise(r=>setImmediate(r));
test('All catalogue entries provide the four languages and preserve interpolation fields',()=>{
 for(const [key,values] of Object.entries(catalog))for(const lang of ['pl','en','de','fr']){
  assert.equal(typeof values[lang],'string',key+' / '+lang);assert.ok(values[lang].length,key+' / '+lang);
  const fields=s=>(s.match(/\{\d+\}/g)||[]).sort();assert.deepEqual(fields(values[lang]),fields(key),key+' / '+lang);
 }
});
test('Live language changes translate only marked UI, preserve names and dirty scores, and use the new language in list controls',async t=>{
 const card=(status)=>`<article data-event-key="match:1" data-player1="1" data-player2="2"><strong class="player-name">Final</strong><span>${status}</span><form action="/match/1/result"><input name="set_1_p1" value="0"></form></article>`;
 const dom=new JSDOM(`<html lang="pl"><body><div id="tournament-events" data-url="/updates/token" data-public="1"></div><div data-event-key="language" id="tournament-language" data-language="pl" hidden></div><h2 data-ui-key="Najbliższe mecze">Najbliższe mecze</h2><input id="search" data-ui-attrs="{&quot;placeholder&quot;:&quot;Szukaj drużyny / zawodnika&quot;}" placeholder="Szukaj drużyny / zawodnika"><div data-event-list="next">${card('W trakcie')}</div><details id="more-upcoming"><summary></summary><div data-event-list="more"></div></details><details id="results"><summary></summary><div data-event-list="completed"></div></details></body></html>`,{url:'https://tournament.test/t/cup',runScripts:'outside-only',pretendToBeVisual:true});
 t.after(()=>dom.window.close());const w=dom.window;w.UITranslations={catalog,patterns:[]};w.setInterval=()=>{};w.scrollTo=()=>{};let patch=null;w.fetch=async()=>patch?{ok:true,status:200,headers:{get:()=> 'application/json'},json:async()=>patch}:{status:304};
 w.eval(i18n);w.eval(events);await tick();
 const old=w.document.querySelector('article'),input=old.querySelector('input');input.value='99';input.dispatchEvent(new w.Event('input',{bubbles:true}));
 patch={cursor:'fr-cursor',reset:false,removed:[],entities:{language:'<div data-event-key="language" id="tournament-language" data-language="fr" hidden></div>','match:1':card('En cours')},layout:{upcoming:['match:1'],completed:[]}};
 await w.TournamentEvents.refresh();
 assert.equal(w.document.documentElement.lang,'fr');assert.equal(w.uiLocale,'fr-FR');
 assert.equal(w.document.querySelector('h2').textContent,'Prochains matchs');assert.equal(w.document.getElementById('search').placeholder,'Chercher une équipe / un joueur');
 assert.equal(w.document.querySelector('article'),old);assert.equal(old.querySelector('input'),input);assert.equal(input.value,'99');assert.equal(old.querySelector('.player-name').textContent,'Final');
 assert.match(w.document.querySelector('#results>summary').textContent,/Résultats des matchs/);
 assert.equal(w.location.href,'https://tournament.test/t/cup');
 w.TournamentI18n.setLanguage('de');assert.equal(w.document.querySelector('h2').textContent,'Nächste Spiele');assert.equal(old.querySelector('.player-name').textContent,'Final');
});

test('Language flags refresh expired CSRF and save in place without touching drafts',async t=>{
 const dom=new JSDOM('<html lang="pl"><body><div id="tournament-language" data-language="pl"></div><nav><form class="language-flags" action="/language" method="post"><input name="csrf_token" value="expired"><input name="tournament_id" value="9"><button name="language" value="pl" aria-pressed="true">PL</button><button name="language" value="fr">FR</button></form></nav><h2 data-ui-key="Najbliższe mecze">Najbliższe mecze</h2><input name="score-draft" value="99"></body></html>',{url:'https://tournament.test/tournament/9',runScripts:'outside-only'});t.after(()=>dom.window.close());
 const w=dom.window;w.UITranslations={catalog,patterns:[]};let calls=[],updated=null,refreshes=0;
 w.updateCsrfToken=value=>{updated=value;};w.TournamentEvents={refresh:async()=>{refreshes++;}};
 w.fetch=async(url,opts)=>{calls.push({url,opts});return {ok:true,json:async()=>url==='/language/csrf'?{csrf_token:'fresh-token'}:{ok:true,language:'fr'}};};w.eval(i18n);
 const form=w.document.querySelector('form'),flag=w.document.querySelector('[value="fr"]');const event=new w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:flag});assert.equal(form.dispatchEvent(event),false);await tick();await tick();
 assert.equal(calls.length,2);assert.equal(calls[0].url,'/language/csrf');assert.equal(calls[0].opts.cache,'no-store');assert.equal(updated,'fresh-token');assert.equal(calls[1].opts.body.get('csrf_token'),'fresh-token');assert.equal(calls[1].opts.body.get('language'),'fr');assert.equal(calls[1].opts.body.get('tournament_id'),'9');assert.equal(refreshes,1);
 assert.equal(w.document.documentElement.lang,'fr');assert.equal(w.document.querySelector('h2').textContent,'Prochains matchs');assert.equal(w.document.querySelector('[name="score-draft"]').value,'99');assert.equal(flag.disabled,false);assert.equal(w.location.pathname,'/tournament/9');
});

test('Failed language refresh leaves the current language and flags usable',async t=>{
 const dom=new JSDOM('<html lang="pl"><body><nav><form class="language-flags" action="/language"><button value="fr">FR</button></form></nav></body></html>',{url:'https://tournament.test/',runScripts:'outside-only'});t.after(()=>dom.window.close());const w=dom.window;w.UITranslations={catalog,patterns:[]};let calls=0;w.fetch=async()=>{calls++;throw new Error('offline');};w.eval(i18n);
 const form=w.document.querySelector('form'),button=w.document.querySelector('button');form.dispatchEvent(new w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:button}));await tick();
 assert.equal(calls,1);assert.equal(button.disabled,false);assert.equal(w.document.documentElement.lang,'pl');assert.match(w.document.querySelector('[role="status"]').textContent,/Nie udało/);
});

test('Fresh CSRF replaces both form tokens and the fetch header used by referee actions',async t=>{
 const template=fs.readFileSync(__dirname+'/templates/base.html','utf8');const script=template.match(/<script>\s*(const csrfToken=[\s\S]*?)<\/script>/)[1].replace('{{ csrf_token()|tojson }}',JSON.stringify('expired-token'));
 const dom=new JSDOM('<form method="post"><input name="csrf_token" value="expired-token"></form>',{url:'https://tournament.test/',runScripts:'outside-only'});t.after(()=>dom.window.close());const w=dom.window;w.Headers=Headers;let request=null;w.fetch=async(input,init)=>{request=init;return {ok:true};};w.eval(script);
 w.updateCsrfToken('renewed');await w.fetch('/referee/1/action',{method:'POST',body:'{}'});
 assert.equal(request.headers.get('X-CSRFToken'),'renewed');assert.equal(w.document.querySelector('input').value,'renewed');
});
