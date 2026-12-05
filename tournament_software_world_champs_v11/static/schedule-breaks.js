(() => {
 document.addEventListener('click',event=>{
  const button=event.target.closest('[data-break-add],[data-break-remove]');
  if(!button)return;
  const form=button.closest('#breaks-form');if(!form)return;
  const rows=form.querySelector('[data-break-rows]');
  if(button.hasAttribute('data-break-add')&&rows.children.length>=20)return;
  // Mark the form as a draft before inserting/removing rows during live updates.
  button.dispatchEvent(new Event('input',{bubbles:true}));
  if(button.hasAttribute('data-break-remove'))button.closest('.break-row').remove();
  else {
   rows.append(form.querySelector('template').content.cloneNode(true));
   rows.lastElementChild.querySelector('input').focus({preventScroll:true});
  }
 });
})();
