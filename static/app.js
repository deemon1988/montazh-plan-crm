'use strict';
const hostedDemo=document.documentElement.dataset.hostedDemo==='true';
const app=document.querySelector('#app'), dialog=document.querySelector('#dialog');
const dbody=document.querySelector('#dialog-body'), toast=document.querySelector('#toast');
const statusNames={planned:'Запланирован',in_progress:'В работе',accepted:'Принят',done:'Завершён',cancelled:'Отменён'};
const viewsIcons={leads:'kanban',calendar:'calendar-days',clients:'users'};
const stageIcons=['inbox','ruler','hammer','circle-check','circle-x'];
const typeIcons={survey:'ruler',install:'hammer',service:'wrench'};
const statusIcons={planned:'clock',in_progress:'activity',accepted:'badge-check',done:'circle-check',cancelled:'circle-x'};
const svg=name=>'<svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-'+name+'"/></svg>';
const actionIcons={
  'new-lead':'file-plus','new-client':'user-round-plus','new-visit':'calendar-check','new-site':'map-pin','new-service':'wrench',
  'lead-visit':'calendar-check','assign-survey':'ruler','assign-install':'hammer',client:'folder-open',lead:'folder-open',visit:'calendar',
  'edit-lead':'pencil','reload':'refresh-cw','reload-lead':'refresh-cw','refresh-visit':'refresh-cw','demo-roles':'users','logout':'log-out',
  'reset-search':'x',today:'calendar-days','accept-survey':'badge-check','accept-install':'badge-check','close-visit-lead':'circle-check',
  'cancel-lead-dispatch':'circle-x','cancel-lead-visit':'circle-x',cancel:'circle-minus',move:'calendar-clock',close:'x'
};
const fieldIcons={login:'user-round',password:'lock-keyhole',q:'search',name:'user-round',contact:'users',address:'map-pin',title:'file-text',
  site_id:'map-pin',lead_id:'clipboard-list',assignee:'hard-hat',kind:'tag',worker:'hard-hat',kindFilter:'tag',statusFilter:'filter',
  needs_survey:'ruler',start:'calendar-clock',end:'calendar-clock',notes:'notebook-pen',reason:'file-text',result:'file-check'};
let state, view='leads', boardStage='', worker='', kindFilter='', statusFilter='', query='', timer, dialogVersion=0, focusReturn=null;
const locDate=(d)=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
const monday=(d)=>{const a=new Date(d);a.setHours(12,0,0,0);a.setDate(a.getDate()-(a.getDay()+6)%7);return a;};
let week=monday(new Date());
const plus=(date,n)=>{const d=new Date(date);d.setDate(d.getDate()+n);return d;};
const ru=(s,opts)=>new Date(s.length===10?s+'T12:00':s).toLocaleDateString('ru-RU',opts);
const time=(s)=>s.slice(11,16);
const stamp=(s)=>ru(s,{day:'numeric',month:'short'})+', '+time(s);
const X=(val)=>String(val??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const admin=()=>state?.user.role==='dispatcher';
const btn=(label,action,id='',cls='secondary')=>{
  const plain=label.replace(/^\+ /,'');
  const roleIcon=String(id).startsWith('engineer')?'ruler':String(id).startsWith('crew')?'hard-hat':'clipboard-list';
  const moveInstall=action==='move-work-stage'&&String(id).endsWith('|Монтаж');
  const tones=['cancel','cancel-lead-dispatch','cancel-lead-visit'].includes(action)?' tone-danger':
    ['accept-survey','accept-install','close-visit-lead'].includes(action)?' tone-positive':
    action==='move-work-stage'?(moveInstall?' tone-install':' tone-survey'):
    ['assign-survey','assign-install','move','demo-roles','switch-demo'].includes(action)?' tone-utility':'';
  const glyph=action==='week'?(Number(id)<0?'arrow-left':'arrow-right'):
    action==='move-work-stage'?(moveInstall?'hammer':'ruler'):
    ['demo','switch-demo'].includes(action)?roleIcon:(actionIcons[action]||'arrow-up-right');
  // Keep the existing accessible names on labeled controls; expose names instead of arrows for week navigation.
  const compact=['reload','demo-roles','logout'].includes(action);
  const aria=action==='week'?' aria-label="'+(Number(id)<0?'Предыдущая неделя':'Следующая неделя')+'"':(label!==plain||compact?' aria-label="'+X(label)+'" title="'+X(plain)+'"':'');
  return '<button type="button" class="'+cls+tones+'" data-action="'+action+'" data-id="'+X(id)+'"'+aria+'>'+svg(glyph)+(action==='week'?'':'<span class="'+(compact?'account-action-label':'')+'">'+plain+'</span>')+'</button>';
};
const fieldLabel=(label,name)=>'<span class="field-label">'+svg(fieldIcons[name]||'file-text')+'<span>'+label+'</span></span>';
const badge=(label,style,glyph)=>'<span class="pill '+style+'">'+svg(glyph)+'<span>'+X(label)+'</span></span>';
const option=(id,text,ch='')=>'<option value="'+X(id)+'"'+(String(id)===String(ch)?' selected':'')+'>'+X(text)+'</option>';
const empty=(s)=>'<p class="empty">'+svg('inbox')+'<span>'+X(s)+'</span></p>';
const modalError=()=>'<p class="error" role="alert" hidden></p>';
const input=(label,name,val='',limit=120,required=true,type='text')=>'<label>'+fieldLabel(label,name)+'<input type="'+type+'" name="'+name+'" value="'+X(val)+'" maxlength="'+limit+'" '+(required?'required':'')+'></label>';
const area=(label,name,value='',required=false,limit=2000)=>'<label>'+fieldLabel(label,name)+'<textarea name="'+name+'" maxlength="'+limit+'" '+(required?'required':'')+'>'+X(value)+'</textarea></label>';
const select=(label,name,opts,required=true)=>'<label>'+fieldLabel(label,name)+'<select name="'+name+'" '+(required?'required':'')+'>'+opts+'</select></label>';
const siteLabel=(s)=>state.clients.find(c=>c.id===s.client_id)?.name+' · '+s.address;
const stagePill=s=>{const i=state.stages.indexOf(s);return badge(s,'stage'+i,stageIcons[i]||'tag');};
const typePill=k=>badge(state.kinds[k],k,typeIcons[k]||'tag');
const visitStatus=v=>v.status==='planned'?(v.started_at?'in_progress':v.accepted_at?'accepted':'planned'):v.status;
const statusPill=k=>badge(statusNames[k],k,statusIcons[k]||'tag');
function notify(msg,error=false){
  clearTimeout(timer);
  if(toast.matches(':popover-open'))toast.hidePopover();
  (dialog.open?dialog:document.body).append(toast);
  toast.replaceChildren();toast.insertAdjacentHTML('beforeend',svg(error?'circle-alert':'circle-check'));toast.append(document.createTextNode(msg));toast.className=error?'danger':'';toast.showPopover();
  timer=setTimeout(()=>{if(toast.matches(':popover-open'))toast.hidePopover();toast.textContent='';},3800);
}
async function api(path,body){
  let r;
  try{r=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}
  catch{throw Error('Нет связи с приложением. Проверьте, что сервер запущен.');}
  const out=await r.json();
  if(!r.ok){const e=Error(out.error||'Не удалось выполнить действие.');e.status=r.status;throw e;}return out;
}
async function refresh(){state=await api('state');if(!admin())view='calendar';render();}
function login(error=''){
  const credentials=hostedDemo
    ?select('Демо-роль','login',demoRoleList.map(([id,label])=>option(id,label)).join(''))+input('Пароль демо','password','',256,true,'password')
    :input('Логин','login','',40)+input('Пароль','password','',100,true,'password');
  const roleButtons=hostedDemo?'':('<hr><h3>Войти в демо</h3><div class="inline">'+btn('Диспетчер','demo','dispatcher')+btn('Инженер','demo','engineer')+btn('Бригадир','demo','crew')+'</div>');
  state=null;app.innerHTML=`<main id="main" class="login-layout"><section class="login-art"><span class="brand"><i>${svg('activity')}</i> Монтаж.План</span><div><span class="eyebrow">CRM ВЫЕЗДНЫХ РАБОТ</span><h1>От заявки<br>до монтажа</h1><p>Клиенты, замеры, монтажи и обслуживание в одном рабочем пространстве.</p></div><div class="art-cards"><span>${svg('clipboard-list')} Заявка</span><span>${svg('ruler')} Замер</span><span>${svg('hammer')} Монтаж</span></div></section><section class="login-side">${badge('Демонстрационная версия','neutral','shield-check')}<h2>Вход в систему</h2><form id="loginForm">${credentials}<p class="error" role="alert" ${error?'':'hidden'}>${X(error)}</p><button class="primary" type="submit">${svg('log-in')}<span>Войти</span></button></form>${roleButtons}<p class="muted small">Данные клиентов вымышлены.</p></section></main>`;
  app.querySelector('form').addEventListener('submit',async e=>{e.preventDefault();await signIn(Object.fromEntries(new FormData(e.target)),e.target);});
}
async function signIn(data,form){
  const button=form.querySelector('button[type=submit]');button.disabled=true;
  const error=form.querySelector('.error');error.hidden=true;
  try{await api('login',data);view='leads';week=monday(new Date());boardStage=worker=kindFilter=statusFilter=query='';await refresh();await route();}
  catch(e){error.textContent=e.message;error.hidden=false;}finally{button.disabled=false;}
}
const metricStyle={ 'Открытые заявки':['inbox','stage0'],'На замере':['ruler','stage1'],'На монтаже':['hammer','stage2'],'Завершены':['circle-check','stage3'] };
function stat(label,n,s){
  const [glyph,color]=metricStyle[label];
  return '<div class="metric '+color+'"><div class="metric-title"><i>'+svg(glyph)+'</i><span>'+X(label)+'</span></div><strong>'+n+'</strong><span class="small">'+X(s)+'</span></div>';
}

// Show only what the current session can already read from the server.
const demoRoleList=[['dispatcher','Диспетчер'],['engineer','Инженер Алексей'],['engineer2','Инженер Мария'],['crew','Бригада №1'],['crew2','Бригада №2']];
let switchingDemo=false;
function demoRoles(){
  open('Сменить демо-роль','<p>Выберите учётную запись. У каждой роли свой доступ к заявкам и выездам.</p><div class="stack">'+
    demoRoleList.map(([login,label])=>btn(X(label),'switch-demo',login)).join('')+'</div>');
}
async function switchDemo(account){
  if(switchingDemo||!demoRoleList.some(([name])=>name===account))return;
  switchingDemo=true;
  const buttons=[...dbody.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
  try{
    if(hostedDemo)await api('demo-role',{login:account});
    else{
      try{await api('logout',{});}catch(err){if(err.status!==401)throw err;}
      await api('login',{login:account,password:'demo1234'});
    }
    if(dialog.open)dialog.close();
    if(location.hash)history.replaceState(null,'',location.pathname+location.search);
    view='leads';week=monday(new Date());worker=kindFilter=statusFilter=query='';
    await refresh();
  }catch(err){
    if(dialog.open)dialog.close();
    login(err.message);
  }finally{switchingDemo=false;buttons.forEach(b=>b.disabled=false);}
}
function roleWork(){
  const planned=state.visits.filter(v=>v.status==='planned');
  const subtitle=state.user.role==='engineer'
    ?'Подтверди замер. Когда диспетчер переведёт заявку в «Замер», сможешь внести результат.'
    :'Подтверди монтаж. Когда диспетчер переведёт заявку в «Монтаж», сможешь внести результат. После последнего монтажа заявка закроется.';
  return '<section class="role-work" aria-labelledby="role-work-title"><h2 id="role-work-title">'+svg('clipboard-list')+'Задания к выполнению</h2><p class="muted">'+subtitle+'</p><div class="work-grid">'+
    (planned.length?planned.map(v=>'<article class="card"><div class="work-meta">'+typePill(v.kind)+statusPill(visitStatus(v))+'<span class="muted small work-time">'+svg('clock')+X(stamp(v.start))+'</span></div><h3 title="'+X(v.client)+'">'+X(v.client)+'</h3><p class="card-info muted" title="'+X(v.address)+'">'+svg('map-pin')+'<span>'+X(v.address)+'</span></p>'+btn('Открыть выезд','visit',v.id)+'</article>').join(''):empty('Пока нет назначенных выездов. Как только диспетчер назначит выезд на эту учётную запись, он появится здесь.'))+
    '</div></section>';
}
function activeSurvey(l){
  return state.visits.filter(v=>v.lead_id===l.id&&v.kind==='survey'&&v.id>(l.survey_after||0));
}
const acceptedSurvey=l=>activeSurvey(l).find(v=>v.status==='planned'&&v.accepted_at);
const canMoveToSurvey=l=>l.needs_survey===1&&!surveyResult(l)&&Boolean(acceptedSurvey(l))&&
  (l.stage==='Новая'||l.stage==='Монтаж'&&l.survey_after>0);
const isAccepted=v=>Boolean(v.accepted_at||v.started_at);
const acceptedInstall=l=>state.visits.find(v=>v.lead_id===l.id&&v.kind==='install'&&v.status==='planned'&&isAccepted(v));
const canMoveToInstall=l=>['Новая','Замер'].includes(l.stage)&&Boolean(acceptedInstall(l))&&
  (l.needs_survey===0||l.needs_survey===1&&Boolean(surveyResult(l))&&!activeSurvey(l).some(v=>v.status==='planned'));
const workStage=l=>canMoveToSurvey(l)?'Замер':canMoveToInstall(l)?'Монтаж':'';
const workMoveButton=l=>workStage(l)?btn('Перевести в «'+workStage(l)+'»','move-work-stage',l.id+'|'+workStage(l)):'';
const installBadge=l=>!['Завершена','Отменена'].includes(l.stage)&&acceptedInstall(l)?badge('Монтаж принят','install','badge-check'):'';
function surveyResult(l){
  return activeSurvey(l).filter(v=>v.status==='done').sort((a,b)=>b.id-a.id)[0];
}
function nextLead(l){
  const surveys=activeSurvey(l), done=surveyResult(l), installs=state.visits.filter(v=>v.lead_id===l.id&&v.kind==='install');
  const planned=acceptedSurvey(l)||surveys.find(v=>v.status==='planned');
  if(['Завершена','Отменена'].includes(l.stage))return '';
  let note, action='', result='';
  if(l.stage==='Монтаж'){
    const finished=installs.find(v=>v.status==='done'), install=installs.find(v=>v.status==='planned');
    if(l.needs_survey===1&&!done){
      note=planned?'Нужен повторный замер. После подтверждения переведите заявку в «Замер».':'Сначала нужен замер. Назначьте выезд инженеру.';
      action=planned?btn('Открыть назначенный замер','visit',planned.id):btn('Назначить замер','assign-survey',l.id,'primary');
    }
    else if(finished&&!install){note='Результат сохранён. Бригадир может закрыть заявку из карточки завершённого монтажа.';result=finished.result;action=btn('Открыть монтаж','visit',finished.id);}
    else if(install){note=isAccepted(install)?'Монтаж принят. Ждём результат.':'Монтаж назначен. Ждём подтверждения бригадира.';action=btn('Открыть назначенный монтаж','visit',install.id);}
    else {note='Заявка на этапе «Монтаж». Назначьте выезд бригаде.';action=btn('Назначить монтаж','assign-install',l.id,'primary');}
  }else if(done||l.needs_survey===0){
    note=done?'Замер выполнен. Следующий шаг: монтаж.':'По заявке замер не нужен. Можно сразу назначить монтаж.';
    result=done?.result||'';
    const install=installs.find(v=>v.status==='planned');
    if(install){note+=acceptedInstall(l)?' Бригадир подтвердил выезд. Переведите заявку в «Монтаж».':' Ждём подтверждения бригадира.';action=btn('Открыть назначенный монтаж','visit',install.id);}
    else action=btn('Назначить монтаж','assign-install',l.id,'primary');
  }else if(planned){note=planned.accepted_at?(l.stage==='Замер'?'Инженер принял замер. Ждём результат.':'Инженер принял замер. Переведите заявку в «Замер».'):'Инженер назначен. Ждём подтверждения выезда.';action=btn('Открыть назначенный замер','visit',planned.id);}
  else if(l.needs_survey===1){note='Назначьте замер выездному инженеру.';action=btn('Назначить замер','assign-survey',l.id,'primary');}
  else note='Уточните, нужен ли замер, и отредактируйте заявку.';
  return '<section class="next-step"><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-arrow-right"/></svg>Следующий шаг</h3><p>'+X(note)+'</p>'+(result?'<p class="note"><strong>Результат:</strong> '+X(result)+'</p>':'')+'<div class="inline">'+action+workMoveButton(l)+btn('Обновить заявку','reload-lead',l.id)+'</div></section>';
}
function assignLeadVisit(id,kind){
  const l=state.leads.find(l=>String(l.id)===id);
  if(l)visitForm({site:l.site_id,lead:l.id,kind});
}

function render(){
  const pages=admin()?{leads:'Заявки',calendar:'Календарь',clients:'Клиенты'}:{calendar:'Мои выезды'};
  const copy={leads:'Отслеживайте работу от первой заявки до завершения монтажа.',calendar:'Планируйте замеры, монтажи и обслуживание без пересечений.',clients:'Контакты, объекты и история выездов в одной карточке.'};
  const action={leads:btn('+ Новая заявка','new-lead','','primary'),calendar:btn('+ Назначить выезд','new-visit','','primary'),clients:btn('+ Новый клиент','new-client','','primary')};
  app.innerHTML=`<div class="shell"><aside><div class="brand"><i>${svg('activity')}</i> Монтаж.План</div><div class="side-label">РАБОЧЕЕ ПРОСТРАНСТВО</div><nav aria-label="Разделы">${Object.entries(pages).map(([v,n])=>'<button type="button" class="'+(v===view?'active':'')+'" '+(v===view?'aria-current="page"':'')+' data-action="view" data-id="'+v+'">'+svg(viewsIcons[v])+n+'</button>').join('')}</nav><div class="side-foot">${svg('shield-check')} Локальная демоверсия</div></aside><div class="workspace"><header class="top"><div class="breadcrumb"><span class="eyebrow">CRM / ${X(pages[view].toUpperCase())}</span></div><div class="account"><span class="account-name">${svg('user-round')}${X(state.user.name)}</span>${btn('Обновить данные','reload')}${btn('Сменить демо-роль','demo-roles')}${btn('Выйти','logout')}</div></header><main id="main"><div class="hero"><div><h1>${svg(viewsIcons[view])}${pages[view]}</h1><p>${admin()?copy[view]:'Просматривайте назначенные выезды и отмечайте результаты работ.'}</p></div>${admin()?action[view]:''}</div>${view==='leads'?board():view==='clients'?clientList():(admin()?'':roleWork())+calendar()}</main></div></div>`;
}
function board(){
  const all=state.leads, current=all.filter(l=>!['Завершена','Отменена'].includes(l.stage));
  const shown=all.filter(l=>[l.title,l.client,l.address].join(' ').toLowerCase().includes(query.toLowerCase()));
  const groups=Object.fromEntries(state.stages.map(stage=>[stage,shown.filter(l=>l.stage===stage)]));
  const active=state.stages.includes(boardStage)?boardStage:
    (state.stages.find(stage=>groups[stage].length)||state.stages[0]);
  const tabs='<div class="board-tabs" role="group" aria-label="Этапы заявок">'+state.stages.map((stage,i)=>
    '<button type="button" class="stage-tab stage'+i+'" data-action="pick-stage" data-id="'+X(stage)+'" aria-label="Показать этап: '+X(stage)+'" aria-pressed="'+(active===stage)+'">'+
    svg(stageIcons[i])+'<span>'+X(stage)+'</span><span class="count" aria-hidden="true">'+groups[stage].length+'</span></button>').join('')+'</div>';
  return `<div class="metrics">${stat('Открытые заявки',current.length,'Требуют работы')}${stat('На замере',all.filter(l=>l.stage==='Замер').length,'Заявки на этом этапе')}${stat('На монтаже',all.filter(l=>l.stage==='Монтаж').length,'Заявки на этом этапе')}${stat('Завершены',all.filter(l=>l.stage==='Завершена').length,'За всё время')}</div><form class="toolbar" id="searchform"><label>${fieldLabel('Поиск по заявкам','q')}<input name="q" value="${X(query)}" placeholder="Клиент, объект, заявка"></label><button class="secondary tone-utility" type="submit">${svg('search')}<span>Найти</span></button>${query?btn('Сбросить','reset-search'):''}</form>
  ${tabs}<div class="board">${state.stages.map((s,i)=>`<section class="lane stage${i}${s===active?' active-lane':''}" data-stage="${X(s)}"><h2><span class="lane-symbol">${svg(stageIcons[i])}</span><span>${s}</span><span class="count">${groups[s].length}</span></h2>${groups[s].map(l=>`<article class="card" data-lead-id="${l.id}" ${workStage(l)?'draggable="true" data-move-stage="'+X(workStage(l))+'"':''}><div class="card-top"><span class="eyebrow">${svg('file-text')} ЗАЯВКА #${l.id}</span>${workStage(l)?svg('grip-vertical'):''}</div><h3 title="${X(l.title)}">${btn(X(l.title),'lead',l.id,'text-button')}</h3><p class="card-info" title="${X(l.client)}">${svg('user-round')}<span>${X(l.client)}</span></p><p class="card-info muted small" title="${X(l.address)}">${svg('map-pin')}<span>${X(l.address)}</span></p><div class="card-badges">${surveyBadge(l)}${installBadge(l)}</div><div class="card-actions">${btn('Открыть заявку','lead',l.id)}${workMoveButton(l)}</div></article>`).join('')||empty('Нет заявок')}</section>`).join('')}</div>`;
}
function clientList(){
  const show=state.clients.filter(c=>[c.name,c.contact,...state.sites.filter(s=>s.client_id===c.id).map(s=>s.address)].join(' ').toLowerCase().includes(query.toLowerCase()));
  return `<form class="toolbar" id="searchform"><label>${fieldLabel('Поиск по клиентам','q')}<input name="q" value="${X(query)}" placeholder="Клиент, контакт, адрес"></label><button class="secondary tone-utility" type="submit">${svg('search')}<span>Найти</span></button>${query?btn('Сбросить','reset-search'):''}</form><div class="client-grid">${show.map(c=>`<article class="card"><span class="eyebrow">${svg('users')} КЛИЕНТ #${c.id}</span><h3 title="${X(c.name)}">${X(c.name)}</h3><p class="card-info muted" title="${X(c.contact)}">${svg('user-round')}<span>${X(c.contact)}</span></p><ul>${state.sites.filter(s=>s.client_id===c.id).map(s=>'<li>'+svg('map-pin')+X(s.address)+'</li>').join('')}</ul>${btn('Карточка и история','client',c.id)}</article>`).join('')||empty('Клиенты не найдены')}</div>`;
}
function calendar(){
  const a=locDate(week), z=locDate(plus(week,6));
  const visits=state.visits.filter(v=>(!worker||String(v.assignee)===worker)&&(!kindFilter||v.kind===kindFilter)&&(!statusFilter||visitStatus(v)===statusFilter));
  const days=Array.from({length:7},(_,i)=>locDate(plus(week,i)));
  return `<div class="cal-controls"><div class="inline">${btn('←','week','-1')}${btn('Сегодня','today')}${btn('→','week','1')}</div><h2>${svg('calendar-days')}${ru(a,{day:'numeric',month:'long'})} – ${ru(z,{day:'numeric',month:'long',year:'numeric'})}</h2></div><div class="filters">
  ${admin()?select('Исполнитель','worker',option('','Все исполнители',worker)+state.workers.map(w=>option(w.id,w.name,worker)).join(''),false):''}
  ${select('Тип','kindFilter',option('','Все виды',kindFilter)+Object.entries(state.kinds).map(([k,v])=>option(k,v,kindFilter)).join(''),false)}
  ${select('Статус','statusFilter',option('','Все статусы',statusFilter)+Object.entries(statusNames).map(([k,v])=>option(k,v,statusFilter)).join(''),false)}</div>
  <div class="calendar">${days.map(d=>{const dv=visits.filter(v=>v.start<locDate(plus(new Date(d+'T12:00'),1))+'T00:00' && v.end>d+'T00:00');return `<section class="day ${d===locDate(new Date())?'today':''}"><h3>${svg('calendar')}${ru(d,{weekday:'short'})}<span>${d.slice(-2)}</span></h3>${dv.map(v=>`<button class="event ${v.kind} ${v.status}" type="button" data-action="visit" data-id="${v.id}"><span class="event-time small">${svg('clock')}${v.start.slice(0,10)===d?time(v.start):'00:00'}–${v.end.slice(0,10)===d?time(v.end):'24:00'}</span><strong>${svg(typeIcons[v.kind])}${X(state.kinds[v.kind])}</strong><span>${X(v.client)}</span><span class="muted small">${X(v.worker)}</span>${statusPill(visitStatus(v))}</button>`).join('')||empty('Свободно')}</section>`}).join('')}</div>`;
}
function open(title,html){
  dialogVersion++;if(!dialog.open)focusReturn=document.activeElement;
  const heading=document.querySelector('#dialog-title');
  heading.innerHTML=svg(title.startsWith('Замер')?'ruler':title.startsWith('Монтаж')?'hammer':title.startsWith('Отменить')?'circle-x':'clipboard-list')+'<span>'+X(title)+'</span>';
  dbody.innerHTML=html;if(!dialog.open)dialog.showModal();
  (dbody.querySelector('input,select,textarea')||document.querySelector('#close')).focus();
}
function form(title,fields,submit,handler){
  open(title,`<form>${fields}${modalError()}<div class="actions">${btn('Отмена','close')}<button type="submit" class="primary ${/отмен/i.test(submit)?'tone-danger':''}">${svg(/отмен/i.test(submit)?'circle-x':/назначить/i.test(submit)?'calendar-check':'save')}<span>${submit}</span></button></div></form>`);
  const el=dbody.querySelector('form'), v=dialogVersion;
  el.addEventListener('submit',async e=>{
    e.preventDefault();const button=el.querySelector('[type=submit]'), err=el.querySelector('.error');
    button.disabled=true;err.hidden=true;
    try{const after=await handler(Object.fromEntries(new FormData(el)));if(v===dialogVersion){dialog.close();await refresh();if(after)await after();else notify('Изменения сохранены.');}}
    catch(e){if(e.status===401){dialog.close();login(e.message);return;}err.textContent=e.message;err.hidden=false;}
    finally{button.disabled=false;}
  });
  return el;
}
function newClient(){form('Новый клиент',input('Имя или название','name','',100)+input('Телефон, почта или другой контакт','contact','',130)+input('Адрес первого объекта','address','',200),'Создать',async b=>{const r=await api('clients',b);return ()=>showClient(r.id);});}
function newSite(id){form('Добавить объект',input('Адрес объекта','address','',200),'Добавить',async b=>{await api('sites',{...b,client_id:id});return ()=>showClient(id);});}
const surveyChoices=(current)=>select('Нужен замер?','needs_survey',
  option('','Выберите вариант',current)+option('yes','Да, нужен',current)+option('no','Нет, не нужен',current));
function surveyBadge(l){
  if(l.survey_done??Boolean(surveyResult(l)))return badge('Замер выполнен','done','circle-check');
  if(!['Завершена','Отменена'].includes(l.stage)&&acceptedSurvey(l))return badge('Замер принят','accepted','badge-check');
  const label=l.needs_survey===1?'Нужен замер':l.needs_survey===0?'Без замера':'Замер не уточнён';
  return badge(label,l.needs_survey===1?'stage1':'neutral',l.needs_survey===1?'ruler':l.needs_survey===0?'circle-minus':'circle-help');
}
function newLead(site=''){
  if(!state.sites.length){open('Новая заявка',empty('Сначала создайте клиента с объектом.')+btn('Создать клиента','new-client','','primary'));return;}
  form('Новая заявка',select('Клиент и объект','site_id',option('','Выберите объект')+state.sites.map(s=>option(s.id,siteLabel(s),site)).join(''))+input('Название заявки','title')+surveyChoices('')+area('Примечание','notes'),'Создать',async b=>{const r=await api('leads',b);view='leads';return ()=>showLead(r.id);});
}
async function showClient(id){
  const d=await api('clients/'+id),c=d.client;
  open(c.name,`<p class="muted">${X(c.contact)}</p><div class="inline">${btn('+ Добавить объект','new-site',c.id)}</div><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-map-pin"/></svg>Объекты</h3><div class="stack">${d.sites.map(s=>`<div class="row"><strong>${X(s.address)}</strong><div class="inline">${btn('+ Заявка','new-lead',s.id)}${btn('+ Сервисный выезд','new-service',s.id)}</div></div>`).join('')}</div><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-clipboard-list"/></svg>Заявки</h3><div class="stack">${d.leads.map(l=>`<div class="row">${btn(X(l.title),'lead',l.id,'text-button')}${stagePill(l.stage)}</div>`).join('')||empty('Заявок пока нет')}</div><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-calendar"/></svg>Выезды</h3><div class="stack">${d.visits.map(v=>`<div class="row">${btn(X(state.kinds[v.kind]+' · '+stamp(v.start)),'visit',v.id,'text-button')}${statusPill(visitStatus(v))}</div>`).join('')||empty('Выездов пока нет')}</div><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-clock"/></svg>История действий</h3><ol class="timeline">${d.history.map(h=>`<li><strong>${X(h.event)}</strong><p>${X(h.details)}</p><span class="muted small">${X(stamp(h.created)+' · '+h.actor)}</span></li>`).join('')}</ol>`);
}
async function editLead(id){
  const l=await api('leads/'+id);
  const completed=l.survey_done&&!['Отменена','Завершена'].includes(l.stage);
  const planned=state.visits.some(v=>v.lead_id===l.id&&v.kind==='install'&&v.status==='planned');
  const current=l.needs_survey===1?'yes':l.needs_survey===0?'no':'';
  const info=(planned?'<p class="note">Монтаж уже запланирован. При изменении требований проверьте его время в календаре: выезд не отменится сам.</p>':'')+
    (completed?'<label class="inline"><span>Отметить, что нужен повторный замер</span><input type="checkbox" name="repeat_survey" value="yes"></label>':'')+
    '<p class="muted small">Если замер больше не нужен, сначала отмените запланированный выезд. Этап изменит исполнитель из карточки выезда.</p>';
  const f=form('Редактировать заявку',input('Название заявки','title',l.title)+area('Примечание','notes',l.notes)+
    surveyChoices(current)+info+area('Причина изменения','reason','',false,300),'Сохранить заявку',async b=>{
      await api('leads/'+id+'/edit',b);return ()=>showLead(id);
    });
  const required=()=>{f.elements.reason.required=f.elements.needs_survey.value!==current||Boolean(f.elements.repeat_survey?.checked);};
  if(f.elements.repeat_survey)f.elements.repeat_survey.addEventListener('change',()=>{
    if(f.elements.repeat_survey.checked)f.elements.needs_survey.value='yes';
    required();
  });
  f.elements.needs_survey.addEventListener('change',required);
  required();
}
async function showLead(id){
  const l=await api('leads/'+id);
  const closed=['Завершена','Отменена'].includes(l.stage);
  const cancellation=closed?'':l.has_assignee
    ?'<p class="muted small">Отменить заявку может назначенный исполнитель из карточки выезда.</p>'
    :btn('Отменить заявку','cancel-lead-dispatch',l.id);
  open('Заявка #'+l.id,`<h3>${X(l.title)}</h3><p>${X(l.client)} · ${X(l.address)}</p><div class="inline">${surveyBadge(l)}${installBadge(l)}${btn('Редактировать заявку','edit-lead',l.id)}</div>${l.notes?'<p class="note">'+X(l.notes)+'</p>':''}${nextLead(l)}<p>Этап заявки: ${stagePill(l.stage)}</p>${cancellation}<h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-calendar-clock"/></svg>Выезды заявки</h3><div class="stack">${state.visits.filter(v=>v.lead_id===l.id).map(v=>`<div class="row"><div>${btn(X(state.kinds[v.kind]+' · '+stamp(v.start)),'visit',v.id,'text-button')}<p class="muted small">${X(v.worker)}${v.result?' · '+X(v.result):''}</p></div>${statusPill(visitStatus(v))}</div>`).join('')||empty('Выездов пока нет')}</div><div class="inline">${btn('Назначить выезд','lead-visit',l.id)}${btn('История клиента','client',l.client_id)}</div>`);

}
function visitForm({old,site='',lead='',kind='survey'}={}){
  if(!state.sites.length){open('Назначить выезд',empty('Сначала создайте клиента с объектом.')+btn('Создать клиента','new-client','','primary'));return;}
  const today=locDate(new Date());
  const fields=(old?'<p class="note">'+X(state.kinds[old.kind]+' · '+old.client+' · '+old.address)+'</p>':select('Тип выезда','kind',Object.entries(state.kinds).map(([k,v])=>option(k,v,kind)).join('')))+
  (old?'':select('Клиент и объект','site_id',option('','Выберите объект')+state.sites.map(s=>option(s.id,siteLabel(s),site)).join(''))+select('Связанная заявка','lead_id','',false))+
  select('Исполнитель','assignee','')+'<div class="two">'+input('Начало','start',old?.start||today+'T09:00',16,true,'datetime-local')+input('Окончание','end',old?.end||today+'T10:00',16,true,'datetime-local')+'</div>'+area('Примечание','notes',old?.notes);
  const el=form(old?'Перенести выезд':'Назначить выезд',fields,old?'Сохранить перенос':'Назначить',async b=>{
    const r=await api('visits'+(old?'/'+old.id:''),b);
    week=monday(new Date(b.start));view='calendar';return ()=>showVisit(r.id);
  });
  const a=el.elements.assignee;
  function choices(initial=false){
    const type=old?.kind||el.elements.kind.value, role={survey:'engineer',install:'crew'}[type];
    const v=initial?old?.assignee:a.value;
    a.innerHTML=option('','Выберите исполнителя')+state.workers.filter(w=>!role||w.role===role).map(w=>option(w.id,w.name,v)).join('');
    if(!old){const site=el.elements.site_id.value, ls=el.elements.lead_id;
      const previous=initial?lead:ls.value;ls.required=type!=='service';
      ls.innerHTML=option('',type==='service'?'Без заявки':'Выберите заявку')+state.leads.filter(l=>String(l.site_id)===site&&l.stage!=='Отменена'&&(type==='service'||l.stage!=='Завершена')).map(l=>option(l.id,'#'+l.id+' · '+l.title,previous)).join('');}
  }
  choices(true);if(!old){el.elements.kind.addEventListener('change',()=>choices());el.elements.site_id.addEventListener('change',()=>choices());}
}
function visitResult(v){
  if(v.status==='done')return '<section class="next-step"><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-circle-check"/></svg>Результат сохранён</h3>'+
    (v.result?'<p class="note">'+X(v.result)+'</p>':'<p class="muted">Комментарий не указан.</p>')+'</section>';
  if(v.status==='cancelled')return '<p class="note">Выезд отменён. Внести результат нельзя.</p>';
  if(['survey','install'].includes(v.kind)){
    if(['Завершена','Отменена'].includes(v.lead_stage))return '<p class="note">Заявка уже закрыта.</p>';
    if(admin())return '<p class="note">Результат внесёт назначенный исполнитель.</p>';
    if(v.kind==='survey'){
      if(!v.accepted_at)return '<section class="next-step"><h3>Подтверждение замера</h3><p>Сообщите диспетчеру, что берёте выезд.</p>'+btn('Подтвердить замер','accept-survey',v.id,'primary')+'</section>';
      if(v.lead_stage!=='Замер')return '<section class="next-step"><h3>Замер принят</h3><p>Дождитесь, пока диспетчер переведёт заявку в «Замер».</p>'+btn('Обновить выезд','refresh-visit',v.id)+'</section>';
    }else{
      if(!isAccepted(v))return '<section class="next-step"><h3>Подтверждение монтажа</h3><p>Сообщите диспетчеру, что бригада берёт выезд.</p>'+btn('Подтвердить монтаж','accept-install',v.id,'primary')+'</section>';
      if(v.lead_stage!=='Монтаж')return '<section class="next-step"><h3>Монтаж принят</h3><p>Дождитесь, пока диспетчер переведёт заявку в «Монтаж».</p>'+btn('Обновить выезд','refresh-visit',v.id)+'</section>';
    }
  }
  const labels={survey:'Результат замера',install:'Результат монтажа',service:'Результат обслуживания'};
  return '<section class="next-step"><h3><svg class="ui-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="#lucide-file-check"/></svg>Результат выезда</h3><form id="visit-result-form">'+
    area(labels[v.kind]||'Комментарий по выезду','result','',true)+modalError()+
    '<p class="muted small">'+(v.kind==='install'?'После сохранения результата последнего монтажа заявка закроется.':'После сохранения выезд завершится. Результат увидит диспетчер.')+'</p>'+
    '<div class="inline"><button class="primary tone-positive" type="submit">'+svg('file-check')+'<span>'+(v.last_install?'Сохранить результат и завершить заявку':'Сохранить результат и завершить выезд')+'</span></button></div></form></section>';
}
function bindVisitResult(v){
  const f=dbody.querySelector('#visit-result-form');
  if(!f)return;
  const version=dialogVersion;
  f.addEventListener('submit',async e=>{
    e.preventDefault();
    const error=f.querySelector('.error'), button=f.querySelector('[type=submit]');
    const value=f.elements.result.value.trim();
    if(!value){error.textContent='Укажите результат выезда.';error.hidden=false;f.elements.result.focus();return;}
    error.hidden=true;button.disabled=true;
    try{
      const outcome=await api('visits/'+v.id+'/finish',{result:value});
      if(!dialog.open||version!==dialogVersion)return;
      await refresh();
      if(dialog.open&&version===dialogVersion)await showVisit(v.id);
      notify(outcome.lead_closed?'Результат сохранён. Заявка завершена.':'Результат сохранён. Выезд завершён.');
    }catch(err){
      if(err.status===401){dialog.close();login(err.message);return;}
      if(dialog.open&&version===dialogVersion){
        error.textContent=err.message;error.hidden=false;
      }
    }finally{button.disabled=false;}
  });
}
async function showVisit(id){
  const v=await api('visits/'+id);
  open(state.kinds[v.kind]+' #'+v.id,`<div class="inline">${typePill(v.kind)}${statusPill(visitStatus(v))}${v.lead_stage&&!(v.lead_stage==='Отменена'&&v.status==='cancelled')?stagePill(v.lead_stage):''}</div><dl><dt>${svg('user-round')}Клиент</dt><dd>${X(v.client)} · ${X(v.contact)}</dd><dt>${svg('map-pin')}Объект</dt><dd>${X(v.address)}</dd><dt>${svg('calendar-clock')}Начало</dt><dd>${X(stamp(v.start))}</dd><dt>${svg('calendar-clock')}Окончание</dt><dd>${X(stamp(v.end))}</dd><dt>${svg('hard-hat')}Исполнитель</dt><dd>${X(v.worker)}</dd></dl>${v.notes?'<p class="note">'+X(v.notes)+'</p>':''}${visitResult(v)}<p><a href="#visit/${v.id}">${svg('link-2')}Прямая ссылка на выезд</a></p><div class="inline">${admin()&&v.status==='planned'&&!v.started_at?btn('Перенести','move',v.id)+btn('Снять назначение выезда','cancel',v.id):''}${!admin()&&v.status==='planned'&&v.lead_stage&&!['Завершена','Отменена'].includes(v.lead_stage)?btn('Отменить заявку','cancel-lead-visit',v.id):''}${!admin()&&v.can_close?btn('Завершить заявку','close-visit-lead',v.id,'primary'):''}${admin()?btn('История клиента','client',v.client_id):''}</div>`);
  bindVisitResult(v);
}
function cancelLeadForm(id,viaVisit){
  form('Отменить заявку?', '<p>Заявка будет закрыта, незавершённые выезды отменятся. Сохранённые результаты останутся в истории.</p>'+
    area('Причина отмены','reason','',true,300),'Подтвердить отмену заявки',async b=>{
      await api(viaVisit?'visits/'+id+'/cancel-lead':'leads/'+id+'/stage',{...b,stage:'Отменена'});
      return ()=>viaVisit?showVisit(id):showLead(id);
    });
}
async function moveWorkStage(id,stage){
  const wasOpen=dialog.open;
  await api('leads/'+id+'/stage',{stage});
  boardStage=stage;
  await refresh();
  if(wasOpen&&dialog.open)await showLead(id);
  notify('Заявка переведена в «'+stage+'».');
}
const actions={
 'pick-stage':stage=>{
   if(!state.stages.includes(stage))return;
   boardStage=stage;
   app.querySelectorAll('.stage-tab').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.id===stage)));
   app.querySelectorAll('.lane').forEach(lane=>lane.classList.toggle('active-lane',lane.dataset.stage===stage));
 },
 'move-work-stage':value=>moveWorkStage(...value.split('|')),
 'refresh-visit':async id=>{await refresh();await showVisit(id);},
 'accept-survey':async id=>{await api('visits/'+id+'/accept',{});await refresh();await showVisit(id);notify('Замер принят.');},
 'accept-install':async id=>{await api('visits/'+id+'/accept',{});await refresh();await showVisit(id);notify('Монтаж принят.');},
 'close-visit-lead':async id=>{await api('visits/'+id+'/close',{});await refresh();await showVisit(id);notify('Заявка завершена.');},
 'cancel-lead-visit':id=>cancelLeadForm(id,true),
 'cancel-lead-dispatch':id=>cancelLeadForm(id,false),
 view:id=>{view=id;query='';render();},'reset-search':()=>{query='';boardStage='';render();},
 demo:id=>{if(hostedDemo)return;const f=app.querySelector('#loginForm');f.elements.login.value=id;f.elements.password.value='demo1234';return signIn({login:id,password:'demo1234'},f);},
 logout:async()=>{await api('logout',{});login();},today:()=>{week=monday(new Date());render();},week:id=>{week=plus(week,7*Number(id));render();},
 'new-client':newClient,'new-site':newSite,'new-lead':newLead,'new-visit':()=>visitForm(),
 'new-service':site=>visitForm({site,kind:'service'}),
 'lead-visit':id=>{const l=state.leads.find(l=>String(l.id)===id);if(l)visitForm({site:l.site_id,lead:l.id,kind:l.needs_survey!==1||l.stage==='Монтаж'||surveyResult(l)?'install':'survey'});},
 client:showClient,lead:showLead,'edit-lead':editLead,visit:showVisit,move:async id=>visitForm({old:await api('visits/'+id)}),
 cancel:id=>form('Снять назначение выезда?', '<p>Запись о выезде останется в истории, время освободится. Этап заявки не изменится.</p>'+area('Причина отмены','reason','',false,300),'Подтвердить отмену',async b=>{await api('visits/'+id+'/cancel',b);return ()=>showVisit(id);}),
 'demo-roles':demoRoles,'switch-demo':switchDemo,reload:async()=>{await refresh();notify('Данные обновлены.');},
 'reload-lead':async id=>{await refresh();await showLead(id);notify('Заявка обновлена.');},

 'assign-survey':id=>assignLeadVisit(id,'survey'),'assign-install':id=>assignLeadVisit(id,'install'),
 close:()=>dialog.close(),
};
document.addEventListener('click',async e=>{const t=e.target.closest('[data-action]');if(!t||!actions[t.dataset.action])return;try{await actions[t.dataset.action](t.dataset.id);}catch(err){if(err.status===401){if(dialog.open)dialog.close();login(err.message);}else notify(err.message,true);}});
app.addEventListener('submit',e=>{if(e.target.id==='searchform'){e.preventDefault();query=new FormData(e.target).get('q').trim();boardStage='';render();}});
app.addEventListener('change',e=>{switch(e.target.name){case 'worker':worker=e.target.value;break;case 'kindFilter':kindFilter=e.target.value;break;case 'statusFilter':statusFilter=e.target.value;break;default:return;}render();});

let workDrag=null;
app.addEventListener('dragstart',e=>{
  const card=e.target.closest('.board article[draggable="true"]');
  if(!card||e.target.closest('button,a')||!e.dataTransfer)return;
  workDrag={id:card.dataset.leadId,stage:card.dataset.moveStage};
  e.dataTransfer.effectAllowed='move';
  e.dataTransfer.setData('text/plain',workDrag.id);
});
const isWorkDrop=e=>workDrag&&e.target.closest('.board [data-stage]')?.dataset.stage===workDrag.stage;
app.addEventListener('dragover',e=>{if(isWorkDrop(e))e.preventDefault();});
app.addEventListener('dragend',()=>{workDrag=null;});
app.addEventListener('drop',async e=>{
  if(!isWorkDrop(e))return;
  e.preventDefault();
  const {id,stage}=workDrag;workDrag=null;
  try{await moveWorkStage(id,stage);}catch(err){notify(err.message,true);}
});
document.querySelector('#close').addEventListener('click',()=>dialog.close());
dialog.addEventListener('close',()=>{if(focusReturn?.isConnected)focusReturn.focus();});
async function route(){
  const target=location.hash.match(/^#visit\/([0-9]+)$/);
  if(!state||!target)return;
  try{await showVisit(target[1]);}catch(e){if(dialog.open)dialog.close();notify(e.message,true);}
}
window.addEventListener('hashchange',route);
refresh().then(route).catch(e=>login(e.status===401?'':e.message));
