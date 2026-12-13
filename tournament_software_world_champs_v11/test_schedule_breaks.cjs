const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const {JSDOM}=require('jsdom');
const tick=()=>new Promise(r=>setImmediate(r));
test('Break editor adds/removes repeatable fields, marks drafts and saves in place',async t=>{
 const dom=new JSDOM('<section id="timetable"><form id="breaks-form" action="/tournament/1/breaks" method="post"><input name="csrf_token" value="csrf"><div data-break-rows></div><template><div class="break-row"><input type="datetime-local" name="break_start"><input type="datetime-local" name="break_end"><button type="button" data-break-remove>Remove</button></div></template><button type="button" data-break-add>Add</button><button type="submit">Save</button></form></section>',{url:'https://tournament.test/tournament/1',runScripts:'outside-only'});t.after(()=>dom.window.close());
 const w=dom.window,d=w.document,form=d.querySelector('form');let dirty=0,request,submitted;
 d.addEventListener('input',e=>{if(e.target.form===form)dirty++;});
 w.TournamentEvents={refresh:async opts=>{submitted=opts.submitted;}};
 w.fetch=async(url,opts)=>{if(url==='/language/csrf')return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({csrf_token:'fresh'})};request={url,opts};return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true,messages:['Saved']})};};
 for(const name of ['schedule-breaks.js','admin-match-updates.js'])w.eval(fs.readFileSync(__dirname+'/static/'+name,'utf8'));
 d.querySelector('[data-break-add]').click();d.querySelector('[data-break-add]').click();assert.equal(form.querySelector('[data-break-rows]').children.length,2);assert.equal(dirty,2);
 form.querySelector('[data-break-remove]').click();assert.equal(form.querySelector('[data-break-rows]').children.length,1);assert.equal(dirty,3);
 form.elements.namedItem('break_start').value='2030-05-01T13:00';form.elements.namedItem('break_end').value='2030-05-01T14:00';
 const event=new w.SubmitEvent('submit',{cancelable:true,bubbles:true,submitter:form.querySelector('[type=submit]')});assert.equal(form.dispatchEvent(event),false);await tick();
 assert.equal(request.url,'https://tournament.test/tournament/1/breaks');assert.equal(request.opts.body.get('break_start'),'2030-05-01T13:00');assert.equal(request.opts.body.get('break_end'),'2030-05-01T14:00');assert.equal(submitted,form);assert.equal(w.location.pathname,'/tournament/1');assert.equal(form.querySelector('button').disabled,false);
});
