/* UI-only translation. User names, form values and match data are never walked. */
(()=>{
 const data=window.UITranslations;if(!data)return;
 const {catalog,patterns}=data;let lang=document.documentElement.lang||'pl';
 const locales={pl:'pl-PL',en:'en-GB',de:'de-DE',fr:'fr-FR'};
 function text(value){const source=String(value??'');const trimmed=source.trim();if(source!==trimmed&&catalog[trimmed])return source.slice(0,source.length-source.trimStart().length)+(catalog[trimmed][lang]??trimmed)+source.slice(source.trimEnd().length);if(catalog[source])return catalog[source][lang]??source;
  for(const [pattern,key] of patterns){const match=source.match(new RegExp(pattern));if(match)return (catalog[key]?.[lang]||key).replace(/\{(\d+)\}/g,(_,i)=>match[Number(i)+1]??'');}
  return source;
 }
 function setLanguage(code){if(!locales[code]||(code===lang&&window.uiLocale===locales[code]))return;lang=code;document.documentElement.lang=code;window.uiLocale=locales[code];
  document.querySelectorAll('[data-ui-key]').forEach(el=>{el.textContent=text(el.dataset.uiKey);});
  document.querySelectorAll('[data-ui-attrs]').forEach(el=>{for(const [attr,key] of Object.entries(JSON.parse(el.dataset.uiAttrs)))el.setAttribute(attr,text(key));});
  document.querySelectorAll('.language-flag').forEach(el=>el.setAttribute('aria-pressed',String(el.value===code)));
 }
 window.uiText=text;window.uiLocale=locales[lang];window.TournamentI18n={text,setLanguage};
 document.addEventListener('tournament:updated',()=>{setLanguage(document.getElementById('tournament-language')?.dataset.language||lang);});
 document.addEventListener('DOMContentLoaded',()=>setLanguage(document.getElementById('tournament-language')?.dataset.language||lang));
 let changing=false;
 document.addEventListener('submit',async event=>{
  const form=event.target;if(!form.matches('form.language-flags'))return;
  event.preventDefault();if(changing)return;
  const code=event.submitter?.value||form.querySelector('[aria-pressed="true"]')?.value||lang;
  if(!locales[code])return;
  changing=true;const buttons=[...form.querySelectorAll('button')];buttons.forEach(button=>{button.disabled=true;});
  let notice=form.parentElement.querySelector('[data-language-notice]');
  if(!notice){notice=document.createElement('span');notice.dataset.languageNotice='';notice.className='small';notice.setAttribute('role','status');form.parentElement.append(notice);}
  notice.textContent='';
  try{
   // Fetch a freshly signed, session-bound token even after hours on this page.
   const tokenResponse=await fetch('/language/csrf',{cache:'no-store',credentials:'same-origin'});
   if(!tokenResponse.ok)throw new Error('csrf');
   const fresh=await tokenResponse.json();if(!fresh.csrf_token)throw new Error('csrf');
   window.updateCsrfToken?.(fresh.csrf_token);
   const body=new FormData(form);body.set('csrf_token',fresh.csrf_token);body.set('language',code);
   const response=await fetch(form.action,{method:'POST',body,credentials:'same-origin',headers:{'X-Language-Action':'1'}});
   if(!response.ok)throw new Error('language');
   const result=await response.json();if(!result.ok)throw new Error('language');
   const languageNode=document.getElementById('tournament-language');if(languageNode)languageNode.dataset.language=code;
   setLanguage(code);
   await window.TournamentEvents?.refresh({submitted:form});
  }catch(error){notice.textContent=text('Nie udało się zmienić języka. Spróbuj ponownie.');}
  finally{changing=false;buttons.forEach(button=>{button.disabled=false;});}
 });
})();
