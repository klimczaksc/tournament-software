/* Save match controls in place, without navigating to a redirected #match anchor. */
(() => {
 const T=window.uiText||((text)=>text);
  const dirtyForms = new Set();
  let saving = false;
  const notice = document.createElement('div');
  notice.className = 'match-save-notice';
  notice.setAttribute('role', 'status');
  notice.setAttribute('aria-live', 'polite');
  notice.hidden = true;
  document.body.append(notice);
  let noticeTimer;
  async function readResponse(response) {
    if (!(response.headers.get('Content-Type') || '').includes('application/json')) {
      throw new Error(T('Nie zapisano. Sprawdź wynik, godziny lub sesję logowania.'));
    }
    return response.json();
  }
  function inform(message, error = false) {
    clearTimeout(noticeTimer);
    notice.textContent = message;
    notice.dataset.error = String(error);
    notice.hidden = false;
    if (!error) noticeTimer = setTimeout(() => { notice.hidden = true; }, 5000);
  }
  document.addEventListener('input', e => {
    if (e.target.form) dirtyForms.add(e.target.form);
  });
  document.addEventListener('change', e => {
    if (e.target.form) dirtyForms.add(e.target.form);
  });

  document.addEventListener('submit', async e => {
    if(e.defaultPrevented)return;
    const form = e.target;
    if (!form.matches('#matches form, #completed-matches form, #timetable form, #referees form, #appearance-form, #phase-rules-form')) return;
    // Read the attribute: Start now has a button named "action", which shadows form.action.
    const action = new URL(form.getAttribute('action') || '', document.baseURI);
    if (!/\/(?:match\/\d+\/(?:result|timing|referee-assignment|referee-reset)|tournament\/\d+\/(?:schedule|timetable|breaks|referees|appearance|rules))$/.test(action.pathname)) return;
    e.preventDefault();
    if (saving) { inform(T('Trwa zapisywanie poprzedniego meczu. Poczekaj chwilę.')); return; }
    saving = true;
    const data = new FormData(form);
    // FormData(form) omits the clicked button (notably action=start).
    if (e.submitter?.name) data.set(e.submitter.name, e.submitter.value);
    const controls = [...form.elements].filter(el => !el.disabled);
    controls.forEach(el => { el.disabled = true; });
    form.setAttribute('aria-busy', 'true');
    inform(T('Zapisywanie…'));
    try {
      // Pages stay open for hours during tournaments; signed CSRF tokens expire.
      // Renew before the POST, preserving the captured scores and avoiding replay.
      const tokenResponse = await fetch('/language/csrf', {cache:'no-store', credentials:'same-origin'});
      const fresh = await readResponse(tokenResponse);
      if (!tokenResponse.ok || !fresh.csrf_token) throw new Error(T('Nie zapisano. Sprawdź wynik, godziny lub sesję logowania.'));
      window.updateCsrfToken?.(fresh.csrf_token);
      data.set('csrf_token', fresh.csrf_token);
      const response = await fetch(action.href, {method: 'POST', body: data, credentials:'same-origin', headers: {'X-Tournament-Action':'1', 'X-CSRFToken':fresh.csrf_token}});
      const result = await readResponse(response);
      if (!response.ok || !result.ok) throw new Error((result.messages || []).join(' ') || T('Nie zapisano. Sprawdź wynik, godziny lub sesję logowania.'));
      dirtyForms.delete(form);
      await window.TournamentEvents.refresh({submitted:form});
      if(form.id==='appearance-form')window.TournamentPalette?.saved();
      inform((result.messages || [T('Zapisano.')]).join(' '));
    } catch (error) {
      // A connection loss may happen after the server saved the result. Do not auto-retry.
      inform(error.message || T('Nie udało się potwierdzić zapisu. Sprawdź połączenie.'), true);
    } finally {
      controls.forEach(el => { el.disabled = false; });
      form.removeAttribute('aria-busy');
      saving = false;
    }
  });
  document.addEventListener('toggle', e => {
    if (e.target.matches('details') && typeof drawBracketConnectors === 'function') requestAnimationFrame(drawBracketConnectors);
  }, true);
})();
