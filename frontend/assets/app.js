const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(p,o={}){const h={...(o.headers||{})};if(localStorage.gj)h.Authorization='Bearer '+localStorage.gj;
if(o.body&&!(o.body instanceof FormData)){h['Content-Type']='application/json';o.body=JSON.stringify(o.body)}
const r=await fetch('/api'+p,{...o,headers:h}),d=await r.json().catch(()=>({}));
if(!r.ok){if(r.status==401&&!p.startsWith('/auth/'))logout();throw new Error(typeof d.detail==='string'?d.detail:'Invalid input')}return d}
function logout(){localStorage.removeItem('gj');location='/'}
function applySiteLogo(url){if(url){let favicon=document.querySelector('link[rel~="icon"]');if(!favicon){favicon=document.createElement('link');favicon.rel='icon';document.head.append(favicon)}favicon.href=url}else{document.querySelectorAll('link[rel~="icon"]').forEach(link=>link.remove())}document.querySelectorAll('[data-site-logo]').forEach(mark=>{if(!url){mark.textContent=mark.dataset.siteLogoFallback||'M';mark.classList.remove('has-site-logo');return}const image=document.createElement('img');image.src=url;image.alt='Site logo';mark.replaceChildren(image);mark.classList.add('has-site-logo')})}
function notify(message,type='info'){let region=document.getElementById('app-toast-region');if(!region){region=document.createElement('div');region.id='app-toast-region';region.setAttribute('aria-live','polite');document.body.append(region)}const item=document.createElement('div');item.className='app-toast '+type;item.setAttribute('role',type==='error'?'alert':'status');item.textContent=String(message);region.append(item);setTimeout(()=>item.remove(),4500)}
function createPopup(title,message){const dialog=document.createElement('dialog');dialog.className='app-popup';const content=document.createElement('div');content.className='app-popup-content';const heading=document.createElement('h2');heading.textContent=title;const text=document.createElement('p');text.textContent=message;const actions=document.createElement('div');actions.className='app-popup-actions';content.append(heading,text,actions);dialog.append(content);document.body.append(dialog);return{dialog,content,actions}}
function popupButton(label,className){const button=document.createElement('button');button.type='button';button.className=className;button.textContent=label;return button}
function confirmInPage(message,title='Confirm action'){return new Promise(resolve=>{const{dialog,actions}=createPopup(title,message),cancel=popupButton('Cancel','app-popup-cancel'),confirm=popupButton('Confirm','p app-popup-confirm');let finished=false;const finish=value=>{if(finished)return;finished=true;dialog.close();dialog.remove();resolve(value)};cancel.addEventListener('click',()=>finish(false));confirm.addEventListener('click',()=>finish(true));dialog.addEventListener('cancel',event=>{event.preventDefault();finish(false)});actions.append(cancel,confirm);dialog.showModal();confirm.focus()})}
function promptInPage(message,options={}){return new Promise(resolve=>{const{dialog,content,actions}=createPopup(options.title||'Enter a value',message),input=document.createElement('input'),cancel=popupButton('Cancel','app-popup-cancel'),submit=popupButton(options.submitLabel||'Continue','p app-popup-confirm');input.className='app-popup-input';input.type=options.type||'text';input.value=options.value||'';input.placeholder=options.placeholder||'';input.autocomplete='off';input.setAttribute('aria-label',options.label||message);let finished=false;const finish=value=>{if(finished)return;finished=true;dialog.close();dialog.remove();resolve(value)};input.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();finish(input.value)}});cancel.addEventListener('click',()=>finish(null));submit.addEventListener('click',()=>finish(input.value));dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null)});content.insertBefore(input,actions);actions.append(cancel,submit);dialog.showModal();input.focus()})}
async function need(role){try{const u=await api('/auth/me');if(role&&u.role!==role)throw 0;return u}catch(e){location='/';throw e}}
function initSidebarToggle(storageKey,collapsedClass){const button=document.getElementById('sidebar-toggle'),label=button.querySelector('.toggle-label');const setCollapsed=collapsed=>{document.body.classList.toggle(collapsedClass,collapsed);button.classList.toggle('is-collapsed',collapsed);label.textContent=collapsed?'Expand sidebar':'Collapse sidebar';button.setAttribute('aria-label',collapsed?'Expand sidebar':'Collapse sidebar');button.setAttribute('aria-expanded',String(!collapsed));button.title=collapsed?'Expand sidebar':'Collapse sidebar';localStorage.setItem(storageKey,collapsed?'1':'0')};setCollapsed(localStorage.getItem(storageKey)==='1');button.addEventListener('click',()=>setCollapsed(!document.body.classList.contains(collapsedClass)))}
const tryit=f=>async(...a)=>{try{await f(...a)}catch(e){notify(e.message,'error')}};

function initMobileAppNavigation(){
 if(!matchMedia('(max-width:900px)').matches)return;
 const source=document.querySelector('.sidebar-nav');
 if(!source)return;

 const isAdmin=document.body.classList.contains('admin-shell');
 const overview=source.querySelector(isAdmin?'[data-nav="Overview"]':'[data-tab="ov"]');
 const primary=source.querySelector(isAdmin?'[data-nav="Messages"]':'[data-tab="bots"]');

 function trigger(sourceButton){
  if(sourceButton) sourceButton.click();
  closeMenu();
 }

 function actionButton(sourceButton,className){
  if(!sourceButton)return null;
  const button=document.createElement('button');
  button.type='button';
  button.className=className;
  const label=sourceButton.querySelector('.nav-label')?.textContent||sourceButton.textContent.trim();
  button.innerHTML=`<span class="mobile-nav-icon">${iconFor(label)}</span><span class="mobile-nav-label">${label}</span>`;
  button.addEventListener('click',()=>trigger(sourceButton));
  return button;
 }

 function iconFor(label){
  const icons={
   Overview:'▦',Branding:'◇',Users:'♙',Bots:'▣',Plans:'▤',Integrations:'⌁',
   Content:'≡',Logs:'☷',Messages:'✉','My bots':'▣','Create bot':'＋',Billing:'▤',
   Account:'◉',Admin:'⌘','Menu':'☰'
  };
  return icons[label]||'•';
 }

 const bottom=document.createElement('nav');
 bottom.className='mobile-bottom-nav';
 bottom.setAttribute('aria-label','Primary navigation');
 bottom.append(actionButton(overview,'mobile-bottom-action side'));

 const menu=document.createElement('button');
 menu.type='button';
 menu.className='mobile-menu-action';
 menu.innerHTML=`<span class="mobile-nav-icon">${iconFor('Menu')}</span><span class="mobile-nav-label">Menu</span>`;
 menu.setAttribute('aria-expanded','false');
 menu.addEventListener('click',()=>{
  const open=!document.body.classList.contains('mobile-menu-open');
  document.body.classList.toggle('mobile-menu-open',open);
  menu.setAttribute('aria-expanded',String(open));
 });
 bottom.append(menu);
 bottom.append(actionButton(primary,'mobile-bottom-action side'));

 const sheet=document.createElement('section');
 sheet.className='mobile-menu-sheet';
 sheet.setAttribute('aria-label',isAdmin?'Admin menu':'User menu');
 sheet.innerHTML=`<div class="mobile-menu-heading"><h2>${isAdmin?'Admin menu':'Menu'}</h2><button type="button" class="mobile-menu-close" aria-label="Close menu">×</button></div><div class="mobile-menu-grid"></div><div class="mobile-menu-footer"></div>`;
 const grid=sheet.querySelector('.mobile-menu-grid');
 [...source.querySelectorAll('button')].forEach(button=>{
  const label=button.querySelector('.nav-label')?.textContent||button.textContent.trim();
  if(button===overview||button===primary)return;
  const item=document.createElement('button');
  item.type='button';
  item.className='mobile-menu-item';
  item.innerHTML=`<span class="mobile-menu-icon">${iconFor(label)}</span><span>${label}</span>`;
  item.addEventListener('click',()=>trigger(button));
  grid.append(item);
 });
 const footer=sheet.querySelector('.mobile-menu-footer');
 const originalFooter=document.querySelector('.sidebar-footer');
 if(originalFooter){
  [...originalFooter.querySelectorAll('button,a')].forEach(control=>{
   const clone=control.cloneNode(true);
   clone.className='mobile-footer-action';
   clone.addEventListener('click',event=>{
    event.preventDefault();
    if(control.tagName==='A')location.href=control.href;
    else control.click();
   });
   footer.append(clone);
  });
 }
 sheet.querySelector('.mobile-menu-close').addEventListener('click',closeMenu);

 const backdrop=document.createElement('div');
 backdrop.className='mobile-menu-backdrop';
 backdrop.addEventListener('click',closeMenu);
 document.body.append(backdrop,sheet,bottom);

 function closeMenu(){
  document.body.classList.remove('mobile-menu-open');
  menu.setAttribute('aria-expanded','false');
 }
 window.closeMobileMenu=closeMenu;
}

initMobileAppNavigation();
