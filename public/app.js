/* FieldPulse browser client. Server authorization is authoritative; UI is only convenience. */
"use strict";
const $ = (selector, scope = document) => scope.querySelector(selector);
const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));
const state = {user:null, page:"overview", tickets:[], sites:[], acts:[], report:null, selected:null, timeline:[], suggestions:[], filter:"", ticketStatus:"", ticketPriority:"", ticketSort:"newest", ticketPage:1, ticketPageSize:20, ticketData:{items:[],total:0,page:1,pages:0}, ticketViews:[], activeViewId:"", ticketRequestId:0, ticketMode:"offset", ticketCursors:[], board:null, siteFilter:"", eventStream:null, localTasks:[]};
const UI_PREFS_KEY = "FieldPulseUIPreferencesV4";
const prefs = (() => {try{return JSON.parse(localStorage.getItem(UI_PREFS_KEY)||"{}");}catch{return {};}})();
const ui = {theme:prefs.theme==="dark"?"dark":"light", density:prefs.density==="compact"?"compact":"comfortable"};
function savePrefs(){try{localStorage.setItem(UI_PREFS_KEY,JSON.stringify(ui));}catch{}}
function applyAppearance(){
  document.documentElement.dataset.theme=ui.theme;
  document.documentElement.classList.toggle("density-compact",ui.density==="compact");
  document.querySelectorAll("[data-theme]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.theme===ui.theme)));
  document.querySelectorAll("[data-density]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.density===ui.density)));
}
const ICON_PATH = {
 overview:'<rect x="3" y="3" width="7" height="9" rx="1.4"/><rect x="14" y="3" width="7" height="5" rx="1.4"/><rect x="14" y="12" width="7" height="9" rx="1.4"/><rect x="3" y="16" width="7" height="5" rx="1.4"/>',
 tickets:'<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01" stroke-width="3" stroke-linecap="round"/>',
 sites:'<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 7h2m2 0h2M9 11h2m2 0h2M9 15h6m-5 6v-4h4v4"/>',
 mobile:'<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
 acts:'<path d="M7 3h8l4 4v14H5V3h2"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
 reports:'<path d="M4 20V11m6 9V5m6 15v-9m4 9V8"/><path d="M2 20h20"/>',
 inbox:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 14h5l2 3h4l2-3h5"/>',
 security:'<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5z"/><path d="m9 12 2 2 4-4"/>',
 admin:'<circle cx="12" cy="12" r="3"/><path d="m19 13 2-1-2-1-.5-2 1-2-2-2-2 1-2-.5-1-2-1 2-2 .5-2-1-2 2 1 2-.5 2-2 1 2 1 .5 2-1 2 2 2 2-1 2 .5 1 2 1-2 2-.5 2 1 2-2-1-2z"/>'
};
const glyph = name => '<svg class="nav-glyph" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+ICON_PATH[name]+'</svg>';

const ROLE = {admin:"Администратор",manager:"Руководитель",dispatcher:"Диспетчер",engineer:"Инженер",client:"Клиент"};
const STATUS = {new:"Новая",triage:"Триаж",assigned:"Назначена",accepted:"Принята",in_progress:"В работе",approval:"Согласование",returned:"Возврат",closed:"Закрыта",cancelled:"Отменена"};
const TITLE = {overview:"Обзор",tickets:"Заявки",sites:"Объекты",mobile:"Мобильное рабочее место",acts:"Акты выполненных работ",reports:"Аналитика",inbox:"Уведомления",admin:"Администрирование",security:"Безопасность"};
const CHECKS = {electrical:["isolation","voltage","result"],hvac:["filter","pressure","result"],low_voltage:["connection","signal","result"]};
const CHECK_LABEL = {isolation:"Безопасное отключение",voltage:"Проверка напряжения",result:"Проверка результата",filter:"Состояние фильтра",pressure:"Давление системы",connection:"Подключение",signal:"Проверка сигнала",inspection:"Осмотр"};
const safe = value => String(value == null ? "" : value).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const short = id => safe(String(id || "").slice(0,8).toUpperCase());
const date = (v,zone) => {if(!v) return "—";try{return new Intl.DateTimeFormat("ru-RU",{dateStyle:"short",timeStyle:"short",timeZone:zone||"Europe/Moscow"}).format(new Date(v));}catch{return "—";}};
const status = s => '<span class="status '+safe(s)+'">'+safe(STATUS[s]||s)+'</span>';
const priority = p => '<span class="priority '+safe((p||"").toLowerCase())+'">'+safe(p)+'</span>';
const toast = (message,error=false) => {const el=$("#toast");el.textContent=message;el.className="toast visible"+(error?" error":"");clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>el.classList.remove("visible"),4200);};
const csrf = () => {const entry=document.cookie.split("; ").find(x=>x.startsWith("fp_csrf="));return entry?decodeURIComponent(entry.slice(8)):"";};
async function api(path, options={}){
  const headers={...options.headers};
  if(options.body && !(options.body instanceof FormData)){headers["Content-Type"]="application/json";if(typeof options.body!=="string") options.body=JSON.stringify(options.body);}
  if(options.method && !["GET","HEAD"].includes(options.method.toUpperCase()))headers["X-CSRF-Token"]=csrf();
  const response=await fetch("/api/v1"+path,{...options,headers,credentials:"same-origin"});
  const payload=await response.json().catch(()=>null);
  if(!response.ok){const detail=payload&&payload.details;const message=(detail && detail.code?detail.code+": ":"")+(payload&&payload.message||"Ошибка соединения");const error=new Error(message);error.detail=detail;error.status=response.status;if(response.status===401&&state.user&&!path.startsWith("/auth/"))lockLocal();throw error;}
  return payload;
}
function viewAuth(){const logged=Boolean(state.user);$("#login").hidden=logged;$("#shell").hidden=!logged;}
const fullScope=()=>state.user?.scope?.mode==="all";
const canManage=()=>!["manager","dispatcher"].includes(state.user?.role)||state.user.scope?.permissions==="manage";
function navItems(){
  if(state.user.role==="engineer")return ["overview","tickets","mobile","acts","security"];
  if(state.user.role==="client")return ["overview","tickets","sites","acts","security"];
  return ["overview","tickets","sites","reports","acts",...(fullScope()?["inbox"]:[]),
    ...(state.user.role==="admin"?["admin"]:[]),"security"];
}
function setIdentity(){
  $("#user-name").textContent=state.user.name;$("#user-role").textContent=ROLE[state.user.role]||state.user.role;
  $("#user-avatar").textContent=state.user.name.split(" ").map(v=>v[0]).slice(0,2).join("").toUpperCase();
  $("#today-label").textContent=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric"}).format(new Date());
  $("#navigation").innerHTML=navItems().map(p=>'<button type="button" class="nav-item '+(p===state.page?"active":"")+'" data-page="'+p+'" '+(p===state.page?'aria-current="page"':"")+'><span class="nav-icon">'+glyph(p)+'</span>'+TITLE[p]+'</button>').join("");
  $("#breadcrumb-current").textContent=TITLE[state.page];
  applyAppearance();
}
function pageHead(kicker,title,description,actions=""){
  return '<div class="page-head"><div><div class="section-kicker">'+kicker+'</div><h1>'+title+'</h1><p>'+description+'</p></div><div class="page-actions">'+actions+'</div></div>';
}
function stat(label,val,foot,icon,highlight=false){
  return '<div class="stat-card '+(highlight?"highlight":"")+'"><div class="stat-top"><span class="stat-label">'+label+'</span><span class="stat-icon">'+icon+'</span></div><div class="stat-value">'+safe(val)+'</div><div class="stat-foot">'+foot+'</div></div>';
}
function panel(title,sub,body,extra=""){
  return '<div class="panel"><div class="panel-header"><div><h2>'+title+'</h2>'+(sub?'<p>'+sub+'</p>':"")+'</div>'+extra+'</div>'+body+'</div>';
}
function slaDeadline(t){
  if(["closed","cancelled"].includes(t.status))return '<span class="sla-state">Завершена</span>';
  if(!t.resolution_deadline)return '<span class="muted">Срок не указан</span>';
  const diff=new Date(t.resolution_deadline).getTime()-Date.now();
  const level=diff<0?"overdue":diff<=60*60*1000?"due-soon":"";
  const label=diff<0?"Просрочена":diff<=60*60*1000?"Срок близко":"В пределах SLA";
  return '<span class="sla-state '+level+'">'+label+'</span>';
}
function table(items){
  if(!items.length)return '<div class="empty"><div class="empty-icon">◇</div><strong>Заявки не найдены</strong><span>Попробуйте изменить фильтры или поисковый запрос.</span></div>';
  return '<div class="table-wrap"><table class="table"><thead><tr><th scope="col">ЗАЯВКА</th><th scope="col">ОБЪЕКТ / ОБОРУДОВАНИЕ</th><th scope="col">ПРИОРИТЕТ</th><th scope="col">СТАТУС</th><th scope="col">ИСПОЛНИТЕЛЬ</th><th scope="col">СРОК SLA</th></tr></thead><tbody>'+
    items.map(t=>'<tr><td><button type="button" class="ticket-cell" data-ticket="'+safe(t.id)+'" aria-label="Открыть заявку '+short(t.id)+'">#'+short(t.id)+'</button><div class="id-cell">'+date(t.created_at,t.timezone)+'</div></td>'+
    '<td><div class="title-cell">'+safe(t.site)+'</div><small class="muted">'+safe(t.asset)+'</small></td><td>'+priority(t.priority)+'</td><td>'+status(t.status)+'</td>'+
    '<td>'+safe(t.assignee||"Не назначен")+'</td><td>'+date(t.resolution_deadline,t.timezone)+
    '<div class="sla-digest">'+slaDeadline(t)+'</div></td></tr>').join("")+'</tbody></table></div>';
}

function overview(){
  const b=state.board||{total:0,open:0,closed:0,unassigned:0,overdue:0,due_soon:0,by_status:{},recent:[],upcoming:[]};
  const mine=state.user.role==="engineer";
  const headline=state.user.role==="client"?"Контроль обслуживания":mine?"Мои выездные задачи":"Сервис под контролем";
  const header=pageHead("ОПЕРАЦИОННЫЙ ОБЗОР",headline,
    "Вся доступная вашей роли база, а не ограниченная выборка последних заявок.",
    mine?'<button class="btn btn-primary" data-page="mobile">↗ Перейти к заданиям</button>':!canManage()?"":
    '<button class="btn btn-primary" data-create-ticket>＋ Создать заявку</button>');
  const summary='<div class="stats">'+
    stat("Всего заявок",b.total,"По вашей учётной записи","▣")+
    stat("Открытые",b.open,"Требуют выполнения","◷")+
    stat("Завершены",b.closed,"Работы подтверждены","✓")+
    stat("Просрочено",b.overdue,"Активных, без паузы SLA","↗",true)+'</div>';
  const watchlist=panel("Под контролем","Ближайшие сроки по всей доступной базе, исключая активные паузы",
    '<div class="watchlist">'+(b.upcoming.length?b.upcoming.map(t=>
    '<button type="button" class="watchlist-row" data-ticket="'+safe(t.id)+'"><span class="watchlist-head"><b>#'+short(t.id)+'</b>'+
    priority(t.priority)+'</span><span class="watchlist-description">'+safe(t.site)+' · '+safe(t.asset)+'</span>'+
    '<span class="watchlist-date">'+date(t.resolution_deadline,t.timezone)+' · '+slaDeadline(t)+'</span></button>').join(""):
    '<div class="empty">Нет активных заявок со сроком SLA.</div>')+'</div>');
  const recent=panel("Последние обращения","Семь последних заявок из полной выборки",table(b.recent||[]),
    '<button class="btn btn-outline" data-page="tickets">Весь реестр ↗</button>');
  const steps=["new","triage","assigned","accepted","in_progress","approval","returned","closed","cancelled"];
  const denominator=Math.max(1,b.total);
  const distribution=panel("Этапы обслуживания","Агрегация всех доступных заявок в PostgreSQL",
    '<div class="panel-body"><div class="activity">'+steps.map(key=>{
      const count=b.by_status?.[key]||0;
      return '<div class="activity-item"><span class="activity-dot">◦</span><div><b>'+STATUS[key]+'<span class="activity-total">'+count+'</span></b>'+
      '<div class="progress-meter" role="progressbar" aria-label="'+STATUS[key]+'" aria-valuemin="0" aria-valuemax="'+b.total+'" aria-valuenow="'+count+'"><span style="width:'+Math.round(count/denominator*100)+'%"></span></div></div></div>';
    }).join("")+'</div></div>');
  return header+summary+
    '<div class="intro-banner"><div><span class="eyebrow">FIELD OPERATIONS / V0.6</span><h2>Вся работа — в едином потоке</h2>'+
    '<p>Ближайшие дедлайны, назначения и выполнение SLA теперь вычисляются сервером по всей доступной базе.</p>'+
    '<p class="board-facts">P1 в работе: '+b.open_p1+' · Без исполнителя: '+b.unassigned+' · Истекают за час: '+b.due_soon+'</p></div>'+
    '<button class="btn btn-primary" data-page="'+(mine?"mobile":"tickets")+'">Открыть рабочий список ↗</button></div>'+
    '<div class="layout-two">'+recent+watchlist+'</div>'+distribution;
}
function ticketQuery(){
  const query=new URLSearchParams({page_size:String(state.ticketPageSize),sort:state.ticketSort});
  if(state.filter.trim())query.set("q",state.filter.trim());
  if(state.ticketStatus)query.set("status",state.ticketStatus);
  if(state.ticketPriority)query.set("priority",state.ticketPriority);
  if(state.ticketMode==="seek"){
    const token=state.ticketCursors[state.ticketCursors.length-1];
    if(token)query.set("cursor",token);
    return "/tickets/seek?"+query.toString();
  }
  query.set("page",String(state.ticketPage));
  return "/tickets/search?"+query.toString();
}
async function loadTicketPage(){
  const token=++state.ticketRequestId;
  const data=await api(ticketQuery());
  if(token!==state.ticketRequestId)return;
  state.ticketData=data;
  if(state.ticketMode==="seek")state.ticketPage=state.ticketCursors.length+1;
  if(state.page==="tickets")updateTicketResults();
}
function ticketResults(){
  const data=state.ticketData||{items:[],total:0,pages:0};
  const seek=state.ticketMode==="seek";
  const total=data.total||0;
  const pages=Math.max(1,data.pages||1);
  const from=(state.ticketPage-1)*state.ticketPageSize;
  const label=seek
    ?"Страница "+state.ticketPage+" · "+(data.items||[]).length+" записей · без COUNT"
    :(total?from+1:0)+"–"+Math.min(total,from+state.ticketPageSize)+" из "+total+" в доступной выборке";
  const pagesControl=seek
    ?'<button type="button" class="btn btn-outline" data-seek-dir="prev" '+(state.ticketCursors.length===0?"disabled":"")+' aria-label="Назад по курсору">‹</button>'+
     '<span class="result-count">Шаг '+state.ticketPage+'</span>'+
     '<button type="button" class="btn btn-outline" data-seek-dir="next" '+(!data.has_more?"disabled":"")+' aria-label="Следующие заявки">›</button>'
    :'<button type="button" class="btn btn-outline" data-ticket-page="'+(state.ticketPage-1)+'" '+(state.ticketPage<=1?"disabled":"")+' aria-label="Предыдущая страница">‹</button>'+
     '<span class="result-count">'+state.ticketPage+' / '+pages+'</span>'+
     '<button type="button" class="btn btn-outline" data-ticket-page="'+(state.ticketPage+1)+'" '+(state.ticketPage>=pages?"disabled":"")+' aria-label="Следующая страница">›</button>';
  const toolbar='<div class="table-toolbar"><div class="table-group"><span class="result-count">'+label+'</span>'+
    '<span class="muted">· '+(seek?"курсорная выдача":"нумерованные страницы")+'</span></div><div class="toolbar-actions">'+
    '<button type="button" class="btn btn-ghost" data-density="comfortable" aria-pressed="'+(ui.density==="comfortable")+'" title="Обычная плотность">Обычно</button>'+
    '<button type="button" class="btn btn-ghost" data-density="compact" aria-pressed="'+(ui.density==="compact")+'" title="Компактная таблица">Плотно</button>'+
    pagesControl+'</div></div>';
  return table(data.items||[])+toolbar;
}
function updateTicketResults(){
  const element=$("#ticket-table");if(!element)return;
  element.innerHTML=ticketResults();
  const count=$("#ticket-result-count");if(count)count.textContent=state.ticketMode==="seek"?"Быстрая выдача":(state.ticketData?.total||0)+" найдено";
  applyAppearance();
}
async function changeTicketQuery(){
  state.ticketPage=1;state.ticketCursors=[];state.activeViewId="";
  const chips=$(".saved-views");if(chips)chips.outerHTML=viewOptions();
  const box=$("#ticket-table");if(box)box.innerHTML='<div class="registry-loading" role="status">Загрузка отфильтрованных заявок…</div>';
  try{await loadTicketPage();}
  catch(err){
    const current=$("#ticket-table");if(current)current.innerHTML='<div class="empty">Не удалось загрузить заявки. Измените фильтр или попробуйте снова.</div>';
    toast(err.message,true);
  }
}
function viewOptions(){
  return '<div class="saved-views"><span>Представления:</span>'+
    '<button type="button" class="view-chip '+(!state.activeViewId?"selected":"")+'" data-ticket-view="">Все заявки</button>'+
    (state.ticketViews||[]).map(view=>
      '<div class="view-chip-group"><button type="button" class="view-chip '+(view.id===state.activeViewId?"selected":"")+
      '" data-ticket-view="'+safe(view.id)+'">'+safe(view.name)+'</button>'+
      '<button type="button" class="view-chip-delete" data-delete-ticket-view="'+safe(view.id)+'" aria-label="Удалить представление '+safe(view.name)+'" title="Удалить">×</button></div>').join("")+
    '<button type="button" class="btn btn-outline btn-sm" data-save-ticket-view>＋ Сохранить фильтры</button></div>';
}
function ticketsPage(){
  return pageHead("УПРАВЛЕНИЕ ЗАЯВКАМИ","Реестр обращений","Полный поиск и фильтрация по доступным заявкам — без ограничения в 500 записей.",
    state.user.role==="engineer"?"":'<button class="btn btn-primary" data-create-ticket>＋ Создать заявку</button>')+
    '<div class="panel"><div class="filters"><input class="search" id="ticket-search" type="search" maxlength="100" aria-label="Поиск заявок" placeholder="Номер, объект, оборудование, описание" value="'+safe(state.filter)+'">'+
    '<select id="ticket-status-filter" aria-label="Статус заявки"><option value="">Все статусы</option>'+Object.keys(STATUS).map(s=>
    '<option value="'+s+'" '+(s===state.ticketStatus?"selected":"")+'>'+STATUS[s]+'</option>').join("")+'</select>'+
    '<select id="ticket-priority-filter" aria-label="Приоритет"><option value="">Все приоритеты</option>'+["P1","P2","P3","P4"].map(s=>
    '<option value="'+s+'" '+(s===state.ticketPriority?"selected":"")+'>'+s+'</option>').join("")+'</select>'+
    '<select id="ticket-sort" aria-label="Порядок сортировки">'+[
    ["newest","Сначала новые"],["deadline","Ближайший SLA"],["priority","Сначала P1"]
    ].map(([value,label])=>'<option value="'+value+'" '+(state.ticketSort===value?"selected":"")+'>'+label+'</option>').join("")+'</select>'+
    '<select id="ticket-page-size" aria-label="Записей на странице">'+[20,50,100].map(n=>
    '<option value="'+n+'" '+(state.ticketPageSize===n?"selected":"")+'>'+n+' на странице</option>').join("")+'</select>'+
    '<span id="ticket-result-count" class="result-count">'+(state.ticketMode==="seek"?"Быстрая выдача":(state.ticketData?.total||0)+" найдено")+'</span></div>'+
    '<div class="registry-modes" role="group" aria-label="Режим навигации"><span>Навигация:</span>'+
    '<button type="button" data-ticket-mode="offset" aria-pressed="'+(state.ticketMode==="offset")+'">Номера страниц</button>'+
    '<button type="button" data-ticket-mode="seek" aria-pressed="'+(state.ticketMode==="seek")+'">Быстрый просмотр</button>'+
    '<small>'+(state.ticketMode==="seek"?"Без глубоких OFFSET; количество страниц не подсчитывается":"Прямой переход по номерам страниц")+'</small></div>'+
    viewOptions()+
    '<div id="ticket-table">'+ticketResults()+'</div></div>';
}
async function openSaveTicketView(){
  if((state.ticketViews||[]).length>=12)return toast("Не более 12 представлений",true);
  modal("Сохранить представление",'<form id="ticket-view-form" class="form-stack">'+
    '<label>Название фильтра<input name="name" maxlength="60" minlength="1" required placeholder="Например, просроченные P1"></label>'+
    '<p class="muted">В аккаунте сохраняются поиск, статус, приоритет, сортировка и размер страницы. Настройки доступны только вам.</p>'+
    '<button class="btn btn-primary btn-wide" type="submit">Сохранить параметры</button></form>');
}
async function applyTicketView(id){
  const selected=(state.ticketViews||[]).find(view=>view.id===id);
  if(!selected&&id)return toast("Представление не найдено",true);
  const filters=selected?.filters||{};
  state.activeViewId=id;
  state.filter=filters.q||"";
  state.ticketStatus=filters.status||"";
  state.ticketPriority=filters.priority||"";
  state.ticketSort=filters.sort||"newest";
  state.ticketPageSize=Number(filters.page_size||20);
  state.ticketPage=1;state.ticketCursors=[];
  const content=$("#content");if(content)content.innerHTML=ticketsPage();
  try{await loadTicketPage();}catch(err){toast(err.message,true);}
}

function siteCards(){
  const query=state.siteFilter.trim().toLocaleLowerCase("ru");
  const sites=state.sites.filter(s=>!query||[s.name,s.city,s.area,s.timezone].some(x=>String(x||"").toLocaleLowerCase("ru").includes(query)));
  return (sites.length?sites.map(s=>
    '<article class="site-card"><div class="site-card-icon">'+glyph("sites")+'</div><h3>'+safe(s.name)+'</h3><p>'+safe(s.city)+' / '+safe(s.area)+'</p>'+
    '<div class="site-card-foot"><span>'+safe(s.timezone)+'</span><span>Объект обслуживания</span></div></article>').join(""):
    '<div class="empty"><div class="empty-icon">⌕</div><strong>Объекты не найдены</strong><span>Измените поисковый запрос.</span></div>');
}
function sitesPage(){
  return pageHead("ОБЪЕКТЫ И ОБОРУДОВАНИЕ","Обслуживаемые объекты","Все доступные вашей роли объекты, районы и рабочие часовые пояса.")+
    '<div class="panel site-filters"><div class="filters">'+
    '<input id="site-search" class="search" type="search" aria-label="Поиск объектов" value="'+safe(state.siteFilter)+'" placeholder="Найти объект, город или район">'+
    '<span class="result-count" id="site-count">'+state.sites.length+' объектов загружено</span></div></div>'+
    '<div class="site-grid" id="site-grid">'+siteCards()+'</div>';
}

function actsPage(){
  const records=state.acts;
  const pending=records.filter(x=>x.status==="pending");
  const accepted=records.filter(x=>x.status==="accepted");
  const rejected=records.filter(x=>x.status==="rejected");
  const drafts=records.filter(x=>x.status==="draft");
  const summary='<div class="stats">'+
    stat("Всего редакций",records.length,"Доступные вашей роли акты","▣")+
    stat("На согласовании",pending.length,"Ожидают решения","◷",true)+
    stat("Принято",accepted.length,"Подтверждённые акты","✓")+
    stat("Возвращено",rejected.length,"Для повторной доработки","↶")+'</div>';
  const note='<div class="intro-banner"><div><h2>Каждое решение имеет историю</h2>'+
    '<p>Возврат создаёт новую редакцию акта. Доступ к документам разграничен по ролям и организациям.</p></div>'+
    '<span class="mobile-state">'+drafts.length+' черновиков</span></div>';
  const listing=records.length?'<div class="table-wrap"><table class="table"><thead><tr><th>АКТ</th><th>ЗАЯВКА</th><th>РЕДАКЦИЯ</th><th>СТАТУС</th><th>ДАТА</th><th>ДЕЙСТВИЕ</th></tr></thead><tbody>'+
    records.map(x=>'<tr><td class="title-cell">#'+short(x.id)+'</td><td><button class="ticket-cell" data-ticket="'+safe(x.ticket_id)+'">#'+short(x.ticket_id)+'</button></td>'+
    '<td>v'+x.version+'</td><td>'+status(x.status)+'</td><td>'+date(x.created_at)+'</td>'+
    '<td><button class="btn btn-outline" data-act="'+safe(x.id)+'">Открыть акт ↗</button></td></tr>').join("")+'</tbody></table></div>':
    '<div class="empty"><div class="empty-icon">▣</div><strong>Акты пока не созданы</strong><span>После выполнения работ они появятся здесь.</span></div>';
  return pageHead("ДОКУМЕНТООБОРОТ","Акты и согласование","Редакции, результаты работ и история согласования.")+
    summary+note+panel("Журнал актов",records.length+" доступных редакций",listing);
}

function workerMonitor(status){
  const w=status||{};
  const state=w.state||"unknown";
  const labels={healthy:"Работает",stale:"Нет свежих циклов",error:"Ошибка обработки",unknown:"Нет данных"};
  const tone=state==="healthy"?"worker-status-ok":"worker-status-alert";
  return '<div class="worker-monitor" id="worker-monitor" role="status" aria-live="polite">'+
    '<div class="worker-status"><span class="status '+(state==="healthy"?"accepted":"cancelled")+'">'+safe(labels[state]||state)+'</span>'+
    '<strong class="'+tone+'">'+(w.seconds_since_success==null?"Нет подтверждённого прохода":
      "Последний успех "+safe(w.seconds_since_success)+" сек назад")+'</strong></div>'+
    '<div class="worker-measures">'+[
      ["Успешный цикл",w.last_success_at?date(w.last_success_at):"Не было"],
      ["Продолжительность",w.last_duration_ms==null?"—":w.last_duration_ms+" мс"],
      ["Всего циклов",w.cycles??0],
      ["Ошибок с момента запуска схемы",w.failures??0],
      ["Порог устаревания",w.stale_after_seconds==null?"—":w.stale_after_seconds+" сек"],
      ["Последняя ошибка",w.last_error_type||"Нет"],
    ].map(x=>'<div><small>'+x[0]+'</small><b>'+safe(x[1])+'</b></div>').join("")+'</div>'+
    '<button type="button" class="btn btn-outline btn-sm" data-refresh-worker>↻ Обновить состояние</button></div>';
}
function incidentCenter(){
  const summary=state.incidentSummary||{};
  const active=Number(summary.active_incidents||0);
  const unack=Number(summary.unacknowledged||0);
  const monitor=summary.monitor||{state:"unknown"};
  const monitorLabel={healthy:"Наблюдение работает",stale:"Наблюдение остановилось",unknown:"Нет данных от наблюдения"};
  const entries=(state.incidents||[]).slice(0,20);
  return '<div id="incident-center" class="incident-center" aria-live="polite">'+
    '<div class="incident-topline"><div><strong class="'+(active?"incident-alert":"incident-calm")+'">'+
    (active?active+" активных инцидента(ов)":"Нет активных инцидентов")+'</strong>'+
    '<small>'+unack+' неподтверждённых · '+safe(monitorLabel[monitor.state]||monitor.state)+
    (monitor.seconds_since_success==null?"":" · "+monitor.seconds_since_success+" сек назад")+'</small></div>'+
    '<button type="button" class="btn btn-outline btn-sm" data-refresh-worker>↻ Проверить</button></div>'+
    '<div class="incident-delivery"><span>Вебхуки в очереди: <b>'+Number(summary.pending_webhook_deliveries||0)+'</b></span>'+
    '<span>Повторные попытки: <b>'+Number(summary.retrying_webhook_deliveries||0)+'</b></span>'+
    '<span>Подтверждённая отправка: <b>'+Number(summary.sent_webhook_deliveries||0)+'</b></span></div>'+
    '<div class="incident-history">'+(entries.length?entries.map(item=>{
      const closed=!!item.recovered_at;
      const label=closed?"Восстановлен":({error:"Ошибка worker",stale:"Нет свежего цикла",unknown:"Worker не запускался"}[item.state]||item.state);
      return '<div class="incident-entry"><div><div class="incident-entry-title">'+
        '<span class="status '+(closed?"accepted":"cancelled")+'">'+safe(label)+'</span>'+
        '<b>'+date(item.opened_at)+'</b></div>'+
        '<small>'+safe(closed?"Восстановлен "+date(item.recovered_at):
          "Нарушение работы SLA-worker")+
        ' · '+(item.acknowledged?"Подтверждён оператором":"Ожидает подтверждения")+'</small></div>'+
        (!item.acknowledged?'<button class="btn btn-outline btn-sm" type="button" data-ack-incident="'+
         safe(item.id)+'">Подтвердить</button>':'')+'</div>';
    }).join(""):'<div class="empty">Инцидентов пока нет. История появится после срабатывания наблюдения.</div>')+
    '</div><p class="muted">Подтверждение фиксирует, что оператор увидел инцидент; оно не устраняет причину сбоя.</p>'+
    '</div>';
}
async function refreshWorkerMonitor(){
  if(!state.user||!["admin","dispatcher","manager"].includes(state.user.role))return;
  const [worker,incidents,summary]=await Promise.all([
    api("/reports/worker-health"),
    api("/operations/incidents?limit=20"),
    api("/operations/summary")
  ]);
  state.operations=Object.assign({},state.operations||{},{worker});
  state.incidents=incidents;
  state.incidentSummary=summary;
  const widget=$("#worker-monitor");if(widget)widget.outerHTML=workerMonitor(worker);
  const center=$("#incident-center");if(center)center.outerHTML=incidentCenter();
}

function reportsPage(){
  const r=state.report||{total:0,open:0,breached_percent:0,repeat_percent:0,load:[]};
  const load=[...(r.load||[])].sort((a,b)=>b.count-a.count).slice(0,18);const max=Math.max(...load.map(a=>a.count),1);
  const sites=[...(state.siteReport?.sites||[])].sort((a,b)=>b.breach_count-a.breach_count||b.total-a.total).slice(0,30);
  const ops=state.operations||{};
  return pageHead("СЕРВИСНАЯ АНАЛИТИКА","Качество под контролем","Реальные показатели заявок, нарушений и текущей загрузки.")+
    '<div class="stats">'+stat("Время реакции p50",r.reaction_p50_minutes??"—","минут","◷")+
    stat("Время реакции p95",r.reaction_p95_minutes??"—","минут","◴")+
    stat("Нарушения SLA",r.breached_percent+"%","Доля обращений","↯",true)+
    stat("Повторные заявки",r.repeat_percent+"%","За последние 24 часа","↻")+'</div>'+
    '<div class="layout-two">'+panel("Нагрузка на инженеров","Текущие незакрытые назначения",
    '<div class="panel-body"><div class="responsive-chart">'+load.map(x=>
    '<div class="chart-col" title="'+safe(x.name)+': '+x.count+'"><div class="chart-bar" style="--h:'+Math.max(3,Math.round(x.count/max*160))+'px"></div><label>'+safe(x.name.replace("Инженер ","#"))+'</label></div>').join("")+'</div></div>')+
    panel("Состояние данных","Показатели, рассчитанные по базе",
    '<div class="panel-body"><div class="activity">'+[
      ["Обращений всего",r.total],["Активных заявок",r.open],["С нарушениями",r.breached_count],["Повторных обращений",r.repeat_count]
    ].map(x=>'<div class="activity-item"><span class="activity-dot">↗</span><div><b>'+x[0]+'</b><small>'+x[1]+'</small></div></div>').join("")+'</div></div>')+'</div>'+
    panel("SLA по объектам","Список приоритетных объектов с нарушениями",'<div class="table-wrap"><table class="table"><thead><tr><th>ОБЪЕКТ</th><th>ЗАЯВКИ</th><th>НАРУШЕНИЯ</th><th>РЕАКЦИЯ P95</th></tr></thead><tbody>'+
      sites.map(s=>'<tr><td>'+safe(s.site)+'</td><td>'+s.total+'</td><td>'+s.breach_count+' ('+s.breach_percent+'%)</td><td>'+safe(s.reaction_p95_minutes??"—")+' мин</td></tr>').join("")+'</tbody></table></div>')+
    (fullScope()?panel("Операционное состояние","Исторические события и локальный mock inbox",'<div class="panel-body"><div class="activity">'+
      [["Активные паузы SLA",ops.active_sla_pauses],
       ["Незавершённые заявки",ops.open_tickets],
       ["Без назначенного инженера",ops.unassigned_open_tickets],
       ["Активные заявки P1",ops.open_p1_tickets],
       ["Зарегистрированные нарушения",ops.recorded_breach_events],
       ["Сообщения без внешней доставки",ops.pending_mock_notifications],
       ["Возраст самой старой записи mock inbox",ops.oldest_pending_mock_age_seconds==null?"Очередь пуста":ops.oldest_pending_mock_age_seconds+" сек"],
       ["Последнее зафиксированное событие",ops.last_event_at?date(ops.last_event_at):"Нет событий"]
      ].map(x=>
      '<div class="activity-item"><span class="activity-dot">◉</span><div><b>'+x[0]+'</b><small>'+safe(x[1]??"—")+'</small></div></div>').join("")+'</div></div>')+
    panel("SLA worker","Подтверждённые проходы и ошибки отдельно от событий SLA",
      '<div class="panel-body">'+workerMonitor(ops.worker)+'</div>')+
    panel("Инциденты и оповещения","Журнал независимого наблюдения и состояния HTTPS-доставки",
      '<div class="panel-body">'+incidentCenter()+'</div>'):'');
}
function inboxPage(){
  const notifications=state.notifications||[];
  return pageHead("МОНИТОРИНГ И ЭСКАЛАЦИИ","Центр уведомлений","Локальный mock inbox для предупреждений и нарушений SLA.")+
    panel("Журнал отправки",notifications.length+" сообщений",
    '<div class="panel-body"><div class="activity">'+(notifications.length?
      notifications.map(n=>'<div class="activity-item"><span class="activity-dot">◉</span><div><b>'+safe(n.subject)+'</b><small>'+date(n.at)+' / '+safe(n.recipient)+'</small><p style="font-size:11px">'+safe(n.body)+'</p></div></div>').join(""):
      '<div class="empty">Новые уведомления появятся по мере приближения SLA.</div>')+'</div></div>');
}
let previousModalFocus=null;
function modal(title,body,foot="",small=false){
  if(!$("#modal-root").querySelector(".modal"))previousModalFocus=document.activeElement;
  $("#modal-root").innerHTML='<div class="modal-overlay" id="overlay"><section class="modal '+(small?"sm":"")+'" role="dialog" aria-modal="true" aria-labelledby="modal-title">'+
  '<header class="modal-head"><div><div class="section-kicker">FIELD PULSE / WORKSPACE</div><h2 id="modal-title">'+safe(title)+'</h2></div><button type="button" class="modal-close" data-close aria-label="Закрыть окно">×</button></header>'+
  '<div class="modal-content">'+body+'</div>'+(foot?'<div class="modal-foot">'+foot+'</div>':"")+'</section></div>';
  document.body.classList.add("modal-open");
  $("#modal-root .modal-close").focus();
}
function closeModal(){
  const wasOpen=Boolean($("#modal-root .modal"));
  $("#modal-root").innerHTML="";
  document.body.classList.remove("modal-open");
  if(wasOpen&&previousModalFocus?.isConnected)previousModalFocus.focus();
  previousModalFocus=null;
}
async function createTicketModal(){
  if(!state.sites.length)state.sites=await api("/sites");
  if(!state.sites.length)return toast("Нет доступных объектов",true);
  const body='<form id="create-ticket-form" class="form-grid">'+
    '<div class="field span"><label>Объект<select id="new-site" name="site_id" required>'+state.sites.map(s=>'<option value="'+safe(s.id)+'">'+safe(s.name)+'</option>').join("")+'</select></label></div>'+
    '<div class="field"><label>Оборудование<select id="new-asset" name="asset_id" required></select></label></div>'+
    '<div class="field"><label>Приоритет<select name="priority"><option>P1</option><option>P2</option><option selected>P3</option><option>P4</option></select></label></div>'+
    '<div class="field span"><label>Тип обращения<input name="kind" value="repair" minlength="2" maxlength="40" required></label></div>'+
    '<div class="field span"><label>Описание проблемы<textarea name="description" minlength="8" maxlength="2000" required placeholder="Опишите неисправность, симптомы и доступ к оборудованию"></textarea></label></div>'+
    '<div class="field span"><label>Фотография (необязательно, до 10 МБ)<input name="photo" type="file" accept="image/png,image/jpeg,image/webp"></label></div>'+
    '<div class="field span"><button class="btn btn-primary btn-wide" type="submit">Создать заявку <span>↗</span></button></div></form>';
  modal("Новая заявка",body);
  await loadAssets();
}
async function loadAssets(){
  const select=$("#new-asset");if(!select)return;
  try{const items=await api("/assets?site_id="+encodeURIComponent($("#new-site").value));
    select.innerHTML=items.map(x=>'<option value="'+safe(x.id)+'">'+safe(x.name)+' · '+safe(x.kind)+'</option>').join("");}
  catch(err){toast(err.message,true);}
}
async function details(id){
  const t=await api("/tickets/"+encodeURIComponent(id));state.selected=t;
  const [history,photos,logs,checklist]=await Promise.all([
    api("/tickets/"+encodeURIComponent(id)+"/timeline"),
    api("/tickets/"+encodeURIComponent(id)+"/attachments"),
    api("/tickets/"+encodeURIComponent(id)+"/worklogs"),
    api("/tickets/"+encodeURIComponent(id)+"/checklist"),
  ]);
  state.timeline=history;
  const canStaff=["admin","dispatcher","manager"].includes(state.user.role)&&canManage();
  const isEngineer=state.user.role==="engineer";
  const actions=[];
  function action(label,key,style="btn-outline"){actions.push('<button type="button" class="btn '+style+'" data-task-action="'+key+'">'+label+'</button>');}
  if(canStaff&&t.status==="new")action("Взять в триаж","triage");
  if(canStaff&&["new","triage","returned"].includes(t.status))action("Назначить инженера","assign","btn-primary");
  if(canStaff)action("Сверить SLA","reconcile");
  if(isEngineer&&t.status==="assigned")action("Принять заявку","accept","btn-primary");
  if(isEngineer&&["accepted","returned"].includes(t.status))action("Начать работы","start","btn-primary");
  if(canStaff&&["assigned","accepted","in_progress"].includes(t.status))action("Пауза SLA","pause");
  if(canStaff&&["assigned","accepted","in_progress"].includes(t.status))action("Возобновить SLA","resume");
  if(canStaff&&["new","triage","assigned","accepted","in_progress","returned"].includes(t.status))action("Отменить","cancel","btn-red");
  if(isEngineer&&t.status==="in_progress")action("Оформить акт","submit","btn-primary");
  const gallery=photos.length?
    '<div class="photo-grid">'+photos.map(p=>
      '<a class="photo-frame" target="_blank" rel="noopener noreferrer" href="/api/v1/attachments/'+encodeURIComponent(p.id)+'" aria-label="Открыть фото '+short(p.id)+'">'+
      '<img loading="lazy" alt="Фотография заявки '+short(t.id)+'" src="/api/v1/attachments/'+encodeURIComponent(p.id)+'?thumb=true">'+
      '<span>Фото '+short(p.id)+' · '+Math.round(p.size/1024)+' КиБ</span></a>').join("")+'</div>':
    '<div class="empty empty-compact">Фотографии пока не добавлены.</div>';
  const completedChecks=Object.create(null);
  for(const record of logs)for(const [key,value] of Object.entries(record.checklist||{}))
    if(value===true)completedChecks[key]=true;
  const requiredChecks=checklist.required||[];
  const checksDone=requiredChecks.filter(key=>completedChecks[key]===true).length;
  const checklistView='<div class="checklist-progress" aria-label="Проверок выполнено '+checksDone+' из '+requiredChecks.length+'"><strong>'+
    checksDone+' / '+requiredChecks.length+'</strong><span>проверок подтверждено</span></div>'+
    '<div class="detail-checklist">'+requiredChecks.map(key=>
      '<div class="check-row"><span class="check-mark '+(completedChecks[key]===true?"done":"")+'">'+
      (completedChecks[key]===true?"✓":"○")+'</span><span>'+safe(CHECK_LABEL[key]||key)+'</span></div>').join("")+'</div>';
  const chronology=history.length?history.map(e=>
    '<div class="timeline-entry"><b>'+safe(e.type.replaceAll("_"," "))+'</b><small>'+date(e.at,t.timezone)+'</small>'+
    (e.data&&(e.data.text||e.data.reason)?'<p>'+safe(e.data.text||e.data.reason)+'</p>':"")+'</div>').join(""):
    '<div class="muted">Событий пока нет.</div>';
  const work=logs.length?logs.map(w=>
    '<div class="worklog-entry"><strong>'+safe(w.summary||"Запись о выполненных работах")+'</strong><small>'+date(w.server_at,t.timezone)+
    ' · '+(w.materials||[]).length+' материалов</small></div>').join(""):
    '<p class="muted">Записей о выполненных работах ещё нет.</p>';
  const body='<div class="detail-summary"><div class="sla-digest">'+priority(t.priority)+status(t.status)+
    '<span class="muted">Редакция '+t.version+'</span></div>'+
    '<h3>'+safe(t.description)+'</h3><p>'+safe(t.site)+' · '+safe(t.asset)+'</p>'+
    '<div class="sla-digest">'+slaDeadline(t)+' <small>· Политика '+safe(t.sla.policy_name)+'</small></div></div>'+
    '<div class="detail-meta"><div><small>Создана</small><strong>'+date(t.created_at,t.timezone)+'</strong></div>'+
    '<div><small>Реакция до</small><strong>'+date(t.reaction_deadline,t.timezone)+'</strong></div>'+
    '<div><small>Решение до</small><strong>'+date(t.resolution_deadline,t.timezone)+'</strong></div></div>'+
    '<p class="muted" style="font-size:11px">Часовой пояс: '+safe(t.timezone)+' · Исполнитель: '+safe(t.assignee||"Не назначен")+'</p>'+
    '<div class="detail-buttons">'+actions.join("")+'</div>'+
    '<div class="detail-subgrid"><section><h3 class="subheading">Хронология событий <span>'+history.length+'</span></h3>'+
    '<div class="timeline">'+chronology+'</div></section>'+
    '<section><h3 class="subheading">Фотографии <span>'+photos.length+'</span></h3>'+gallery+
    '<h3 class="subheading">Проверки <span>'+checksDone+'/'+requiredChecks.length+'</span></h3>'+checklistView+
    '<h3 class="subheading">Выполненные работы <span>'+logs.length+'</span></h3>'+work+'</section></div>'+
    '<div class="detail-comment field"><label>Комментарий<textarea id="new-comment" rows="2" maxlength="2000" placeholder="Добавить запись в историю"></textarea></label>'+
    (state.user.role!=="client"?'<label class="checklist-row"><input type="checkbox" id="comment-internal"> Внутренний комментарий</label>':"")+
    '<button type="button" class="btn btn-outline" data-comment>Добавить комментарий</button></div>';
  modal("Заявка #"+short(t.id),body);
}

async function assignment(){
  const t=state.selected;const candidates=await api("/engineers/suggestions?ticket_id="+t.id);
  state.suggestions=candidates;
  modal("Назначение инженера",
    '<p class="muted">Алгоритм: компетенция 50, смена 25, район 15, загрузка до 10 баллов. Недопустимые кандидаты блокируются сервером.</p>'+
    candidates.slice(0,16).map(c=>'<div class="candidate"><div><b>'+safe(c.name)+'</b><small>'+
      safe(c.reason)+' · '+safe(c.area)+' · '+c.load+' активных задач · '+c.score+' баллов</small>'+
      '<div class="score-bar"><span style="width:'+c.score+'%"></span></div></div>'+
      '<button class="btn '+(c.eligible?"btn-primary":"btn-outline")+'" data-choose-engineer="'+safe(c.id)+'" '+(c.eligible?"":"disabled")+'>Назначить ↗</button></div>').join(""));
}
async function actModal(id){
  const a=await api("/acts/"+id);
  let c=a.content||{};
  const canReview=["client","manager"].includes(state.user.role)&&canManage()&&a.status==="pending";
  const body='<div>'+status(a.status)+' <span class="muted">Редакция '+a.version+'</span></div>'+
    '<div class="detail-meta"><div><small>Заявка</small><strong>#'+short(a.ticket_id)+'</strong></div>'+
    '<div><small>Начало</small><strong>'+date(c.started_at)+'</strong></div>'+
    '<div><small>Завершение</small><strong>'+date(c.finished_at)+'</strong></div></div>'+
    '<h3 class="subheading">ВЫПОЛНЕННЫЕ РАБОТЫ</h3>'+
    (c.work||[]).map(x=>'<p>'+safe(x.summary||"Запись о работах")+'</p>').join("")+
    '<h3 class="subheading">МАТЕРИАЛЫ</h3><p>'+safe((c.materials||[]).map(x=>x.name+" — "+x.quantity).join(", ")||"Не указаны")+'</p>'+
    '<p class="muted">Исполнитель: '+short(c.engineer_id)+' · Прикреплено фотографий: '+safe(c.attachment_count||0)+'</p>'+
    (a.reason?'<p style="color:#bd6556">Причина возврата: '+safe(a.reason)+'</p>':"")+
    (canReview?'<div class="field"><label>Причина возврата (обязательна при отклонении)<textarea id="reject-reason" maxlength="1000"></textarea></label></div>':"");
  const foot=canReview?'<button class="btn btn-red" data-act-decision="rejected" data-act-id="'+safe(a.id)+'" data-version="'+a.version+'">Вернуть на доработку</button>'+
    '<button class="btn btn-primary" data-act-decision="accepted" data-act-id="'+safe(a.id)+'" data-version="'+a.version+'">Принять акт ✓</button>':"";
  modal("Акт #"+short(id),body,foot);
}
function offlineNotice(){
  const offline=!navigator.onLine;
  return '<div class="intro-banner mobile-banner"><div><span class="mobile-state '+(offline?"offline":"")+'">'+
  (offline?"● Нет соединения":"● Соединение активно")+'</span>'+
  '<h2>Мобильная работа без остановок</h2><p>Карточки и черновики сохраняются на устройстве. Сервер подтверждает каждую отправку.</p>'+
  '<p class="last-sync">Последняя загрузка заданий: '+safe(state.lastCached?date(state.lastCached):"ещё не выполнялась")+'</p></div>'+
  '<button type="button" class="btn btn-primary" data-sync>↻ Синхронизировать</button></div>';
}
async function mobilePage(){
  const local=await dbAll("tasks");state.localTasks=local;
  const pending=await dbAll("queue");state.queue=pending;
  const items=local.filter(x=>x.assignee_id===state.user.id&&["assigned","accepted","in_progress","returned"].includes(x.status));
  let out=pageHead("ПОЛЕВОЙ МОДУЛЬ","Рабочее место инженера","Офлайн-карточки, чек-листы и подтверждённые сервером действия.",
    '<button class="btn btn-outline" data-sync>↻ Обновить данные</button>')+
    offlineNotice()+'<div class="stats">'+stat("Карточки на устройстве",items.length,"Сохранённые задания","▤")+
    stat("В очереди",pending.filter(x=>!x.conflict).length,"Ещё не доставлены","◷")+
    stat("Конфликты",pending.filter(x=>x.conflict).length,"Нужна проверка инженера","⚠",true)+
    stat("Соединение",navigator.onLine?"Онлайн":"Офлайн","Состояние сети устройства","◉")+'</div>';
  out+='<div class="section-divider"><h2>Мои задания</h2><span>'+items.length+' доступно локально</span></div>';
  out+='<div class="mobile-grid">'+(items.length?items.map(t=>
    '<article class="offline-card"><div class="offline-kicker">'+safe(t.priority)+' / #'+short(t.id)+'</div>'+
    '<h3>'+safe(t.site)+'</h3><p>'+safe(t.description)+'</p>'+
    '<div class="offline-meta">'+status(t.status)+' <span>'+safe(t.asset)+'</span></div>'+
    '<button type="button" class="btn btn-dark" data-work-ticket="'+safe(t.id)+'">Открыть чек-лист ↗</button></article>').join(""):
    '<div class="empty">На этом устройстве нет доступных заданий. Подключитесь к сети и обновите данные.</div>')+'</div>';
  out+=panel("Очередь синхронизации","Записи остаются на устройстве до подтверждения сервера",
    '<div class="panel-body" id="queue-content"><p class="sync-progress" id="sync-progress" role="status" aria-live="polite"></p>'+
    (pending.length?pending.map(x=>
      '<div class="queue-row"><div><b>#'+short(x.uuid)+'</b><div>'+safe(x.summary||"Запись о работах")+'</div>'+
      '<small class="'+(x.conflict?"warning":"muted")+'">'+(x.conflict?"Требует проверки: "+safe(x.conflict):"Ожидает отправки")+'</small></div>'+
      (x.conflict?'<button class="btn btn-outline" data-review-conflict="'+safe(x.uuid)+'">Разобрать ↗</button>':"")+
      '</div>').join(""):'<div class="empty empty-compact">Очередь пуста. Все действия подтверждены.</div>')+'</div>');
  return out;
}

async function workTicket(id){
  const t=(await dbAll("tasks")).find(x=>x.id===id);
  if(!t)return toast("Карточка не найдена в локальном хранилище",true);
  const required=t.required||CHECKS[t.asset_kind]||["inspection","result"];
  if(t.status==="assigned")return toast("Сначала примите заявку при наличии сети",true);
  modal("Рабочий чек-лист",
    '<div>'+priority(t.priority)+' '+status(t.status)+'</div><h3 style="margin-top:15px">'+safe(t.site)+'</h3>'+
    '<p class="muted">'+safe(t.asset)+' · версия '+t.version+'</p>'+
    '<form id="work-form" data-id="'+safe(t.id)+'" data-version="'+t.version+'"><h3 class="subheading">ПРОВЕРКИ</h3>'+
    required.map(c=>'<label class="checklist-row"><input type="checkbox" name="check" value="'+safe(c)+'"><span>'+safe(CHECK_LABEL[c]||c)+'</span></label>').join("")+
    '<div class="form-stack" style="margin-top:20px"><label>Описание выполненных работ<textarea name="summary" rows="3" maxlength="2000" required placeholder="Фактические действия и результат"></textarea></label>'+
    '<label>Использованные материалы (по одному в строке, название:количество)<textarea name="materials" rows="2" placeholder="Кабель:2"></textarea></label>'+
    '<label>Фотографии (до 5 файлов по 10 МБ)<input type="file" name="photos" accept="image/jpeg,image/png,image/webp" multiple></label>'+
    '<button type="submit" class="btn btn-primary btn-wide">Сохранить локально <span>↗</span></button></div></form>');
}
const verifyFields=()=>'<label>Текущий пароль<input name="password" type="password" autocomplete="current-password" required></label><label>Код 2FA (если включена)<input name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code"></label>';
function securityPage(){
  const sessions=state.sessions||[];
  return pageHead("УЧЁТНАЯ ЗАПИСЬ","Безопасность","Управление активными сеансами, паролем и двухфакторной аутентификацией.")+
    '<div class="layout-two">'+panel("Двухфакторная защита",state.user.mfa_enabled?"TOTP включена":"Дополнительный фактор входа",
    '<div class="panel-body"><button type="button" class="btn btn-primary" data-mfa="'+(state.user.mfa_enabled?"disable":"start")+'">'+(state.user.mfa_enabled?"Отключить 2FA":"Настроить 2FA")+'</button><p>Приложение-аутентификатор создаёт одноразовые коды. После изменения настроек войдите снова.</p></div>')+
    panel("Пароль","После смены все сеансы будут завершены",'<div class="panel-body"><button class="btn btn-outline" data-password-change>Изменить пароль</button></div>')+'</div>'+
    panel("Активные сеансы","Можно завершить любую свою серверную сессию",'<div class="panel-body">'+
      sessions.map(x=>'<div class="activity-item"><span class="activity-dot">◉</span><div><b>'+safe(x.current?"Текущая сессия":"Другое устройство")+'</b><small>'+safe(x.user_agent||"Браузер")+'</small><small>Создана '+date(x.created_at)+' · до '+date(x.expires_at)+'</small><button class="btn btn-outline" data-revoke-session="'+safe(x.id)+'" data-current="'+x.current+'">Завершить</button></div></div>').join("")+'</div>')+
    panel("Офлайн-данные","История и черновики сохраняются на доверенном устройстве",'<div class="panel-body"><p>Отзыв сессии блокирует API, но не может удалить данные с отключённого устройства. Используйте отдельный профиль браузера, шифрование диска и блокировку экрана.</p></div>');
}
function accessPanel(){
  return panel("Управление доступом","Области доступа и статус сотрудников; изменения отзывают сессии",'<div class="panel-body"><div class="form-stack"><label>Пользователь<select id="access-user">'+(state.users||[]).filter(u=>u.role!=="admin").map(u=>'<option value="'+safe(u.id)+'">'+safe(u.name+" · "+ROLE[u.role]+" · "+(u.active?"активен":"заблокирован"))+'</option>').join("")+'</select></label><button class="btn btn-primary" data-create-account>Создать пользователя</button><button class="btn btn-outline" data-access-user>Изменить права</button><button class="btn btn-outline" data-issue-reset>Создать код сброса пароля</button><label>Объект<select id="department-site">'+state.sites.map(s=>'<option value="'+safe(s.id)+'">'+safe(s.name+" · "+(s.department||"без отдела"))+'</option>').join("")+'</select></label><button class="btn btn-outline" data-department>Назначить отдел</button></div></div>')+
    panel("Журнал безопасности","Входы, выходы, отзывы сеансов и изменения доступа",'<div class="panel-body">'+(state.securityAudit||[]).map(x=>'<div class="activity-item"><span class="activity-dot">◉</span><div><b>'+safe(x.action)+'</b><small>'+date(x.created_at)+' · '+short(x.target)+'</small></div></div>').join("")+'</div>');
}
function accessModal(){
  const u=(state.users||[]).find(x=>x.id===$("#access-user").value);if(!u)return;
  const sc=u.scope||{},staff=["manager","dispatcher"].includes(u.role);
  const options=(values,selected)=>values.map(x=>'<option '+(x===selected?"selected ":"")+'value="'+x+'">'+({all:"Все объекты",restricted:"Отделы / территории",none:"Нет доступа",read:"Только чтение",manage:"Управление"}[x])+'</option>').join("");
  modal("Доступ: "+u.name,'<form class="form-stack" id="access-form" data-id="'+safe(u.id)+'"><label><input type="checkbox" name="active" '+(u.active?"checked":"")+'> Учётная запись активна</label>'+
    (staff?'<label>Область<select name="mode">'+options(["none","all","restricted"],sc.mode)+'</select></label><label>Разрешения<select name="permissions">'+options(["read","manage"],sc.permissions)+'</select></label><label>Территории (через ;)<input name="areas" value="'+safe((sc.areas||[]).join(";"))+'"></label><label>Отделы (через ;)<input name="departments" value="'+safe((sc.departments||[]).join(";"))+'"></label>':'')+
    verifyFields()+'<button class="btn btn-primary" type="submit">Сохранить и отозвать сессии</button></form>');
}
function adminPage(){
  const summary=state.adminSummary||{sites:0,assets:0,contracts:0,policies:0,engineers:0};
  const staff=state.engineers||[];
  const sites=state.sites||[];
  return pageHead("СИСТЕМНОЕ УПРАВЛЕНИЕ","Администрирование","Справочники объектов, договорные SLA, персонал и импорт данных.")+
    '<div class="stats">'+stat("Объекты",summary.sites,"Подключённые здания","▦")+
    stat("Оборудование",summary.assets,"Активы в реестре","▣")+
    stat("Договоры",summary.contracts,"Рабочие календари","◷")+
    stat("Инженеры",summary.engineers,"Профили специалистов","⬡",true)+'</div>'+
    '<div class="layout-two">'+
      panel("Импорт данных из CSV","Проверка до сохранения · ограничение 2 МиБ",
        '<div class="panel-body"><form id="admin-import-form" class="form-stack">'+
        '<label>Тип данных<select name="kind"><option value="sites">Объекты</option><option value="assets">Оборудование</option><option value="contracts">Договоры и SLA</option></select></label>'+
        '<label>CSV в UTF-8<input name="file" type="file" accept=".csv,text/csv" required></label>'+
        '<label style="display:flex;align-items:center;gap:9px"><input type="checkbox" name="dry_run" checked> Только проверить (без записи в БД)</label>'+
        '<button class="btn btn-primary" type="submit">Проверить / импортировать ↗</button></form>'+
        '<p class="muted" id="admin-import-result" style="font-size:11px;margin-top:12px">Сначала загрузите объекты, затем оборудование и договоры.</p></div>')+
      panel("Договорные политики","Новые версии не меняют старые SLA-снимки",
        '<div class="panel-body"><div class="form-stack"><label>Объект<select id="admin-site-select">'+
        sites.map(x=>'<option value="'+safe(x.id)+'" '+(x.id===state.adminSite?"selected":"")+'>'+safe(x.name)+'</option>').join("")+
        '</select></label><button class="btn btn-dark" data-edit-policy>Настроить SLA и календарь ↗</button>'+
        '<p class="muted" style="font-size:11px">Изменение договора применяется к новым обращениям. События прежних заявок остаются неизменными.</p></div></div>')+
    '</div>'+
    panel("Команда инженеров","Навыки, доступность и рабочие смены",
      '<div class="table-wrap"><table class="table"><thead><tr><th>ИНЖЕНЕР</th><th>КОМПЕТЕНЦИИ</th><th>РАЙОН</th><th>ДОСТУПНОСТЬ</th><th>НАСТРОЙКА</th></tr></thead><tbody>'+
      staff.map(x=>'<tr><td class="title-cell">'+safe(x.name)+'</td><td>'+safe(x.skills.join(", "))+'</td><td>'+safe(x.area)+'</td><td>'+
      (x.active?'<span class="status closed">Активен</span>':'<span class="status cancelled">Отключён</span>')+'</td>'+
      '<td><button class="btn btn-outline" data-edit-engineer="'+safe(x.id)+'">Редактировать ↗</button></td></tr>').join("")+
      '</tbody></table></div>')+
    accessPanel()+
    panel("Административный журнал","История изменения политик, персонала и импорта",
      '<div class="panel-body"><div class="activity">'+(state.adminAudit||[]).map(a=>
      '<div class="activity-item"><span class="activity-dot">◉</span><div><b>'+safe(a.action)+' / '+safe(a.target)+'</b>'+
      '<small>'+date(a.created_at)+'</small></div></div>').join("")+
      '</div></div>');
}
async function adminPolicyModal(){
  const siteId=$("#admin-site-select")?.value||state.adminSite||state.sites[0]?.id;
  if(!siteId)return toast("Сначала добавьте объект",true);
  state.adminSite=siteId;
  const existing=await api("/admin/contracts/"+encodeURIComponent(siteId));
  const week=existing.calendar?.week||Object.fromEntries(Array.from({length:5},(_,i)=>[String(i),[["09:00","18:00"]]]));
  const policy=existing.policies?.P1||{reaction_minutes:30,resolution_minutes:240,allowed_pauses:["awaiting_access"]};
  state.adminContract=existing;
  const dayNames=["Понедельник","Вторник","Среда","Четверг","Пятница","Суббота","Воскресенье"];
  const form='<form id="admin-policy-form" data-site="'+safe(siteId)+'" class="form-stack">'+
    '<label>Приоритет<select name="priority" id="admin-priority-select">'+["P1","P2","P3","P4"].map(x=>
      '<option value="'+x+'">'+x+'</option>').join("")+'</select></label>'+
    '<div class="form-grid"><div class="field"><label>Реакция, рабочих минут<input type="number" name="reaction_minutes" min="1" max="100800" value="'+policy.reaction_minutes+'" required></label></div>'+
    '<div class="field"><label>Решение, рабочих минут<input type="number" name="resolution_minutes" min="1" max="100800" value="'+policy.resolution_minutes+'" required></label></div></div>'+
    '<h3 class="subheading">РАБОЧИЙ КАЛЕНДАРЬ · '+safe(existing.timezone)+'</h3>'+
    dayNames.map((name,index)=>{const entries=week[String(index)]||[];
      return '<label>'+name+'<input name="intervals-'+index+'" value="'+safe(entries.map(x=>x.join("-")).join(", "))+'" placeholder="09:00-12:00, 13:00-18:00"></label>';}).join("")+
    '<label>Выходные и праздники (YYYY-MM-DD через запятую)<textarea name="holidays" rows="2">'+safe((existing.calendar?.holidays||[]).join(", "))+'</textarea></label>'+
    '<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" name="awaiting_access" checked> Разрешить паузу «ожидание доступа»</label>'+
    '<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" name="awaiting_parts"> Разрешить паузу «ожидание деталей»</label>'+
    '<p class="muted" style="font-size:11px">Можно указать несколько интервалов через запятую, например 09:00-12:00, 13:00-18:00. Пустой день — выходной.</p>'+
    '<button class="btn btn-primary btn-wide" type="submit">Сохранить новую редакцию SLA ↗</button></form>';
  modal("Редактор политики SLA",form);
}
function adminEngineerModal(id){
  const e=(state.engineers||[]).find(x=>x.id===id);
  if(!e)return;
  const skills=["electrical","hvac","low_voltage"];
  const body='<div class="section-kicker">'+safe(e.name)+'</div><form id="admin-profile-form" data-id="'+safe(id)+'" class="form-stack">'+
    '<label>Район обслуживания<input name="area" value="'+safe(e.area)+'" required maxlength="80"></label>'+
    '<div><div class="overline">КОМПЕТЕНЦИИ</div>'+skills.map(s=>
      '<label class="checklist-row"><input name="skill" type="checkbox" value="'+s+'" '+(e.skills.includes(s)?"checked":"")+'> '+s+'</label>').join("")+'</div>'+
    '<label style="display:flex;gap:8px;align-items:center"><input name="active" type="checkbox" '+(e.active?"checked":"")+'> Активен</label>'+
    '<button class="btn btn-primary" type="submit">Сохранить профиль</button></form>'+
    '<h3 class="subheading">ДОБАВИТЬ СМЕНУ</h3>'+
    '<form id="admin-shift-form" data-id="'+safe(id)+'" class="form-stack"><label>Начало смены<input type="datetime-local" name="starts_at" required></label>'+
    '<label>Конец смены<input type="datetime-local" name="ends_at" required></label><button class="btn btn-dark" type="submit">Добавить смену ↗</button></form>'+
    '<h3 class="subheading">ПОСЛЕДНИЕ СМЕНЫ</h3>'+e.shifts.map(x=>
      '<p class="muted" style="font-size:11px">'+date(x.starts_at)+' — '+date(x.ends_at)+'</p>').join("");
  modal("Профиль инженера",body);
}
function updateNetwork(){
  const online=navigator.onLine;
  $("#network-led").classList.toggle("offline",!online);
  $("#network-label").textContent=online?"Соединение активно":"Нет соединения";
  const indicator=$("#live-state");
  if(indicator){indicator.innerHTML="<i></i> "+(online?"ONLINE":"OFFLINE");indicator.classList.toggle("offline",!online);
    indicator.setAttribute("aria-label",online?"Система подключена":"Нет подключения к сети");}
}
async function dbOpen(databaseName){
  if(!databaseName&&!state.user?.id)throw new Error("Требуется вход для локального хранилища");
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open(databaseName||("FieldPulseOfflineV2-"+state.user.id),1);
    request.onupgradeneeded=()=>{const db=request.result;db.createObjectStore("tasks",{keyPath:"id"});db.createObjectStore("queue",{keyPath:"uuid"});};
    request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);
  });
}
async function storeOp(name,mode,op,databaseName){
  const db=await dbOpen(databaseName);return new Promise((resolve,reject)=>{
    const tx=db.transaction(name,mode),obj=tx.objectStore(name),request=op(obj);
    let value;
    request.onsuccess=()=>{value=request.result;};
    tx.oncomplete=()=>{db.close();resolve(value);};
    tx.onabort=()=>{db.close();reject(tx.error||new Error("Локальная транзакция отклонена"));};
    tx.onerror=()=>{};
  });
}
const dbAll=(name,databaseName)=>storeOp(name,"readonly",o=>o.getAll(),databaseName);
const dbPut=(name,value,databaseName)=>storeOp(name,"readwrite",o=>o.put(value),databaseName);
const dbDel=(name,key,databaseName)=>storeOp(name,"readwrite",o=>o.delete(key),databaseName);
const SYNC_TARGET_BYTES=16*1024*1024, SYNC_MAX_BYTES=72*1024*1024;
const actionPayload=({conflict,server_version,server_status,queue_order,...action})=>action;
const byQueueOrder=(a,b)=>String(a.client_at).localeCompare(String(b.client_at)) ||
  (a.queue_order||0)-(b.queue_order||0) || a.uuid.localeCompare(b.uuid);
// Serialize queue insertion with an IndexedDB transaction, including other tabs.
async function enqueueAction(action,databaseName){
  const db=await dbOpen(databaseName);
  return new Promise((resolve,reject)=>{
    const tx=db.transaction("queue","readwrite"),store=tx.objectStore("queue"),request=store.getAll();
    let failure;
    request.onsuccess=()=>{
      try{
      const entries=request.result.sort(byQueueOrder);
      const predecessor=entries.filter(x=>x.ticket_id===action.ticket_id && x.base_version===action.base_version).at(-1);
      if(predecessor)action.previous_uuid=predecessor.uuid;
      action.queue_order=Date.now();
      // Do not let clock reversal reorder a causal chain.
      if(predecessor && action.client_at<=predecessor.client_at)
        action.client_at=new Date(Date.parse(predecessor.client_at)+1).toISOString();
      store.put(action);
      }catch(err){failure=err;tx.abort();}
    };
    tx.oncomplete=()=>{db.close();resolve();};
    tx.onabort=()=>{db.close();reject(new Error("Не удалось сохранить черновик: "+((failure||tx.error)?.name==="QuotaExceededError"?"хранилище заполнено. Освободите место, не очищая данные FieldPulse.":((failure||tx.error)?.message||"локальное хранилище недоступно"))));};
    tx.onerror=()=>{};
  });
}
function splitQueue(entries){
  const batches=[];let batch=[],size=14;
  for(const item of entries){
    const bytes=new TextEncoder().encode(JSON.stringify(actionPayload(item))).length+1;
    if(bytes+14>SYNC_MAX_BYTES)throw new Error("Черновик "+item.uuid+" превышает допустимый размер. Он сохранён локально.");
    if(batch.length&&(batch.length>=5||size+bytes>SYNC_TARGET_BYTES)){
      batches.push(batch);batch=[];size=14;
    }
    batch.push(item);size+=bytes;
  }
  if(batch.length)batches.push(batch);
  return batches;
}
let syncInFlight=null;
const OFFLINE_IDENTITY="FieldPulseOfflineEngineerV2";
function rememberIdentity(user){
  sessionStorage.setItem("fieldpulse-current-user",JSON.stringify(user));
  try{
    if(user.role==="engineer"){localStorage.setItem(OFFLINE_IDENTITY,JSON.stringify(user));navigator.storage?.persist?.().catch(()=>{});}
    else localStorage.removeItem(OFFLINE_IDENTITY);
  }catch{}
}
function clearIdentity(){
  sessionStorage.removeItem("fieldpulse-current-user");
  try{localStorage.removeItem(OFFLINE_IDENTITY);}catch{}
}
async function migrateLegacy(){
  // Preserve offline work by migrating only records associated with the signed-in engineer.
  if(state.user?.role!=="engineer"||typeof indexedDB.databases!=="function")return;
  if(!(await indexedDB.databases()).some(x=>x.name==="FieldPulseOfflineV1"))return;
  const old=await dbOpen("FieldPulseOfflineV1");
  function readOld(name,mode,fn){
    return new Promise((resolve,reject)=>{
      const tx=old.transaction(name,mode),req=fn(tx.objectStore(name));
      let value;
      req.onsuccess=()=>{value=req.result;};
      tx.oncomplete=()=>resolve(value);
      tx.onabort=()=>reject(tx.error||new Error("Ошибка переноса старого черновика"));
    });
  }
  try{
    const tasks=await readOld("tasks","readonly",o=>o.getAll());
    const mine=tasks.filter(t=>t.assignee_id===state.user.id);
    const authorized=new Set(mine.map(t=>t.id));
    const queue=(await readOld("queue","readonly",o=>o.getAll())).filter(x=>authorized.has(x.ticket_id));
    for(const t of mine)await dbPut("tasks",t);
    for(const x of queue)await dbPut("queue",x);
    for(const t of mine)await readOld("tasks","readwrite",o=>o.delete(t.id));
    for(const x of queue)await readOld("queue","readwrite",o=>o.delete(x.uuid));
  }finally{old.close();}
}
async function cacheTasks(){
  if(!navigator.onLine)return;
  // Read the entire active engineer scope, not only the first 500 global tickets.
  // Do not modify the local cache until all pages have been fetched successfully.
  const rows=[];
  let page=1;
  while(true){
    const data=await api("/tickets/search?active=true&page_size=100&page="+page);
    rows.push(...data.items);
    if(page>=data.pages)break;
    page++;
  }
  const allowed=new Set(rows.filter(t=>t.assignee_id===state.user.id).map(t=>t.id));
  for(const saved of await dbAll("tasks"))if(!allowed.has(saved.id))await dbDel("tasks",saved.id);
  for(const t of rows)if(t.assignee_id===state.user.id){
    try{t.required=(await api("/tickets/"+t.id+"/checklist")).required;}catch{t.required=CHECKS[t.asset_kind]||[];}
    await dbPut("tasks",t);
  }
  state.lastCached=new Date().toISOString();
  try{localStorage.setItem("FieldPulseLastCached:"+state.user.id,state.lastCached);}catch{}
}
async function sync(){
  if(syncInFlight)return syncInFlight;
  const user=state.user;
  if(!user)return;
  const run=async()=>{
    if(!navigator.onLine){toast("Нет соединения. Черновики сохранены локально.",true);return;}
    const databaseName="FieldPulseOfflineV2-"+user.id;
    try{
      if(user.role==="engineer"){
        const pending=(await dbAll("queue",databaseName)).filter(x=>!x.conflict).sort(byQueueOrder);
        const batches=splitQueue(pending);let applied=0,processed=0;
        for(const batch of batches){
          if(state.user?.id!==user.id)return;
          const progress=$("#sync-progress");
          if(progress)progress.textContent="Передача действий: "+(processed+1)+"–"+(processed+batch.length)+" из "+pending.length;
          const result=await api("/mobile/sync",{method:"POST",body:{actions:batch.map(actionPayload)}});
          for(const r of result.results){
            const item=batch.find(x=>x.uuid===r.uuid);if(!item)continue;
            if(["applied","duplicate"].includes(r.status)){
              await dbDel("queue",item.uuid,databaseName);applied+=1;
            }else{
              item.conflict=r.reason||r.status;item.server_version=r.server_version;
              item.server_status=r.server_status;await dbPut("queue",item,databaseName);
            }
          }
          processed+=batch.length;
        }
        if(state.user?.id!==user.id)return;
        await cacheTasks();
        toast(pending.length?"Синхронизация завершена. Подтверждено: "+applied+" из "+pending.length:"Данные задач актуальны");
        if(state.page==="mobile")$("#content").innerHTML=await mobilePage();
      }else await refresh();
    }catch(err){
      if(state.user?.id!==user.id)return;
      if(err.status===401){
        toast("Сессия истекла. Войдите снова: черновики сохранены на устройстве.",true);
        if(state.eventStream)state.eventStream.close();
        lockLocal();
      }else toast("Синхронизация прервана. Неподтверждённые черновики сохранены: "+err.message,true);
    }
  };
  const task=navigator.locks?.request && user.role==="engineer"
    ? navigator.locks.request("fieldpulse-sync-"+user.id,run) : run();
  syncInFlight=task;
  try{await task;}finally{syncInFlight=null;}
}
async function conflictModal(id){
  const item=(await dbAll("queue")).find(x=>x.uuid===id);if(!item)return;
  modal("Конфликт синхронизации",
    '<p>Сервер отклонил операцию <strong>'+short(item.uuid)+'</strong>. Локальная запись сохранена.</p>'+
    '<div class="detail-meta"><div><small>Локальная версия</small><strong>'+item.base_version+'</strong></div>'+
    '<div><small>Версия сервера</small><strong>'+safe(item.server_version||"нет доступа")+'</strong></div>'+
    '<div><small>Причина</small><strong>'+safe(item.conflict)+'</strong></div></div>'+
    '<p class="muted">Сначала проверьте статус заявки и историю изменений. Повторную отправку отменённого задания выполнять нельзя.</p>'+
    '<p>Ваша запись: '+safe(item.summary)+'</p>',
    '<button class="btn btn-outline" data-close>Оставить в очереди</button>'+
    '<button class="btn btn-red" data-delete-conflict="'+safe(item.uuid)+'">Удалить черновик</button>');
}
async function fileBase64(file){
  return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(reader.error);reader.readAsDataURL(file);});
}
async function refresh(){
  try{
    const role=state.user.role;
    const listing=state.page==="tickets";
    const [sites,board]=await Promise.all([
      api("/sites"),state.page==="overview"?api("/board/summary"):Promise.resolve(null)
    ]);
    state.sites=sites;
    if(board)state.board=board;
    if(listing){
      const revision=state.ticketViewRevision||0;
      const [result,views]=await Promise.all([api(ticketQuery()),api("/tickets/views")]);
      state.ticketData=result;
      if((state.ticketViewRevision||0)===revision)state.ticketViews=views;
    }
    if(["admin","dispatcher","manager"].includes(role)){
      if(state.page==="reports")state.report=await api("/reports/overview");
      if(state.page==="inbox")state.notifications=await api("/notifications");
      if(state.page==="reports"){
        state.siteReport=await api("/reports/sites");
        if(fullScope())[state.operations,state.incidents,state.incidentSummary]=await Promise.all([
          api("/reports/operations"),api("/operations/incidents?limit=20"),api("/operations/summary")]);
      }
    }
    if(state.page==="acts")state.acts=await api("/acts");
    if(state.page==="admin" && role==="admin"){
      [state.adminSummary,state.engineers,state.adminAudit,state.users,state.securityAudit,state.organizations]=await Promise.all([
        api("/admin/summary"),api("/admin/engineers"),api("/admin/audit?limit=12"),api("/admin/users"),api("/admin/security-audit?limit=20"),api("/admin/organizations")]);
    }
    if(state.page==="security")state.sessions=await api("/auth/sessions");
    if(role==="engineer")await cacheTasks();
  }catch(err){
    if(state.page!=="mobile"&&!navigator.onLine){toast("Нет сети. Перейдите в мобильное рабочее место.",true);}
    else toast(err.message,true);
  }
  if(state.user)render();
}
async function setPage(page){
  if(!navItems().includes(page))page="overview";
  if(window.innerWidth<=800)closeSidebar();
  const content=$("#content");
  if(content&&!content.children.length){
    content.innerHTML='<div class="page-loading" role="status" aria-live="polite"><span class="section-kicker">ЗАГРУЗКА РАБОЧЕГО РАЗДЕЛА</span>'+
      '<div class="skeleton skeleton-title"></div><div class="skeleton skeleton-subtitle"></div>'+
      '<div class="skeleton-grid"><div class="skeleton skeleton-card"></div><div class="skeleton skeleton-card"></div>'+
      '<div class="skeleton skeleton-card"></div></div></div>';
  }
  state.page=page;
  setIdentity();
  if(page==="mobile"){try{$("#content").innerHTML=await mobilePage();}catch(err){toast(err.message,true);}}
  else {await refresh();}
}
function render(){
  setIdentity();const el=$("#content");
  if(state.page==="overview")el.innerHTML=overview();
  if(state.page==="tickets")el.innerHTML=ticketsPage();
  if(state.page==="sites")el.innerHTML=sitesPage();
  if(state.page==="acts")el.innerHTML=actsPage();
  if(state.page==="reports")el.innerHTML=reportsPage();
  if(state.page==="inbox")el.innerHTML=inboxPage();
  if(state.page==="admin")el.innerHTML=adminPage();
  if(state.page==="security")el.innerHTML=securityPage();
}
async function connectEvents(){
  if(state.eventStream)state.eventStream.close();
  if(!navigator.onLine||!state.user||state.user.role==="client")return;
  const stream=new EventSource("/api/v1/board/events");
  state.eventStream=stream;
  let last=0;
  stream.addEventListener("board",()=>{const time=Date.now();if(time-last<1100)return;last=time;
    // Refresh the registry data only: do not wipe active search focus or
    // temporarily replace a newly saved personal view with a stale list.
    if(state.page==="tickets")loadTicketPage().catch(()=>{});
    else if(!["mobile","security","admin"].includes(state.page))refresh().catch(()=>{});});
}
async function loginSubmit(form){
  const obj=Object.fromEntries(new FormData(form));
  const user=await api("/auth/login",{method:"POST",body:obj});
  lockLocal();state.user=user;rememberIdentity(user);
  try{localStorage.removeItem("FieldPulseLogoutPending");}catch{}
  form.reset();$("#login-error").textContent="";
  try{state.lastCached=localStorage.getItem("FieldPulseLastCached:"+user.id)||null;}catch{}
  state.page=user.role==="engineer"?"mobile":"overview";
  viewAuth();if(user.role==="engineer")await migrateLegacy();
  await setPage(state.page);connectEvents();
  if(user.role==="engineer")await sync();
}
function lockLocal(){
  if(state.eventStream)state.eventStream.close();
  state.user=null;state.eventStream=null;
  for(const key of ["tickets","sites","acts","timeline","suggestions","ticketViews","ticketCursors","localTasks","queue","notifications","users","securityAudit","engineers","adminAudit","sessions","incidents"])state[key]=[];
  for(const key of ["report","selected","board","siteReport","operations","incidentSummary","adminSummary","adminContract"])state[key]=null;
  state.ticketData={items:[],total:0,page:1,pages:0};state.activeViewId="";
  state.filter="";state.ticketStatus="";state.ticketPriority="";
  state.ticketSort="newest";state.ticketPage=1;state.ticketPageSize=20;state.ticketMode="offset";
  state.ticketRequestId++;clearIdentity();closeModal();$("#content").innerHTML="";viewAuth();
}
async function finalizeLogout(){
  try{await api("/auth/logout",{method:"POST"});}
  catch(err){if(err.status!==401)return false;}
  try{localStorage.removeItem("FieldPulseLogoutPending");}catch{}
  return true;
}
async function logout(){
  try{localStorage.setItem("FieldPulseLogoutPending","1");}catch{}
  lockLocal();
  if(!await finalizeLogout())toast("Устройство заблокировано. Серверная сессия будет завершена при подключении.",true);
}
async function checkSession(){
  if(!navigator.onLine||!state.user)return;
  const id=state.user.id;
  try{const fresh=await api("/auth/me");
    if(state.user?.id===id&&(fresh.id!==id||JSON.stringify(fresh.scope)!==JSON.stringify(state.user.scope))){
      lockLocal();toast("Права изменены. Войдите снова.",true);
    }
  }catch(err){if(err.status===401&&state.user?.id===id){lockLocal();toast("Сессия завершена. Войдите снова.",true);}}
}
async function init(){
  updateNetwork();
  try{const config=await api("/auth/config");$(".demo-accounts").hidden=!config.demo;}catch{}
  try{if(localStorage.getItem("FieldPulseLogoutPending")){await finalizeLogout();viewAuth();return;}}catch{}
  if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
  try{state.user=await api("/auth/me");rememberIdentity(state.user);}
  catch(err){
    if(!navigator.onLine){
      try{const cached=JSON.parse(localStorage.getItem(OFFLINE_IDENTITY)||sessionStorage.getItem("fieldpulse-current-user")||"null");
        if(cached?.role==="engineer")state.user=cached;}catch{}
    }else if(err.status===401)clearIdentity();
  }
  viewAuth();
  if(state.user){
    try{state.lastCached=localStorage.getItem("FieldPulseLastCached:"+state.user.id)||null;}catch{}
    state.page=state.user.role==="engineer"?"mobile":"overview";
    if(state.user.role==="engineer")await migrateLegacy();
    await setPage(state.page);connectEvents();}
}
document.addEventListener("click",async event=>{
  const el=event.target.closest("button,[data-ticket]");
  if(!el)return;
  try{
    if(el.matches("[data-page]")){await setPage(el.dataset.page);return;}
    if(el.matches("[data-theme]")){
      ui.theme=el.dataset.theme;savePrefs();applyAppearance();return;
    }
    if(el.matches("[data-density]")){
      ui.density=el.dataset.density;savePrefs();applyAppearance();return;
    }
    if(el.matches("[data-ticket-page]")){
      const previous=state.ticketPage;state.ticketPage=Number(el.dataset.ticketPage);
      try{await loadTicketPage();}catch(err){state.ticketPage=previous;toast(err.message,true);}
      return;
    }
    if(el.matches("[data-ticket-mode]")){
      state.ticketMode=el.dataset.ticketMode;
      state.ticketPage=1;state.ticketCursors=[];
      $("#content").innerHTML=ticketsPage();
      await loadTicketPage();return;
    }
    if(el.matches("[data-seek-dir]")){
      const previous=state.ticketCursors.slice();
      if(el.dataset.seekDir==="next"){
        const cursor=state.ticketData.next_cursor;
        if(!cursor)return;
        state.ticketCursors.push(cursor);
      }else if(state.ticketCursors.length){
        state.ticketCursors.pop();
      }else return;
      try{await loadTicketPage();}
      catch(err){
        state.ticketCursors=previous;
        await loadTicketPage().catch(()=>{});
        toast(err.message,true);
      }
      return;
    }
    if(el.matches("[data-save-ticket-view]")){await openSaveTicketView();return;}
    if(el.matches("[data-ticket-view]")){await applyTicketView(el.dataset.ticketView);return;}
    if(el.matches("[data-delete-ticket-view]")){
      const id=el.dataset.deleteTicketView;
      if(!confirm("Удалить сохранённое представление?"))return;
      await api("/tickets/views/"+encodeURIComponent(id),{method:"DELETE"});
      // Repaint immediately after a committed delete. A second GET may be
      // delayed by another registry/SSE request but must not revive this chip.
      state.ticketViewRevision=(state.ticketViewRevision||0)+1;
      state.ticketViews=state.ticketViews.filter(view=>view.id!==id);
      if(state.activeViewId===id){
        state.activeViewId="";state.ticketPage=1;state.ticketCursors=[];
      }
      const content=$("#content");if(content)content.innerHTML=ticketsPage();
      const fresh=await api("/tickets/views");
      state.ticketViews=fresh.filter(view=>view.id!==id);
      if(content&&state.page==="tickets")content.innerHTML=ticketsPage();
      await loadTicketPage();
      toast("Представление удалено");return;
    }
    if(el.matches("[data-refresh-worker]")){await refreshWorkerMonitor();return;}
    if(el.matches("[data-ack-incident]")){
      await api("/operations/incidents/"+encodeURIComponent(el.dataset.ackIncident)+"/ack",{method:"POST"});
      await refreshWorkerMonitor();
      toast("Инцидент отмечен как просмотренный");return;
    }
    if(el.matches("[data-reset-password]")){modal("Сброс пароля",'<form id="reset-form" class="form-stack"><label>Одноразовый код от администратора<input name="token" required autocomplete="off"></label><label>Новый пароль<input name="new_password" type="password" minlength="12" maxlength="256" autocomplete="new-password" required></label><label>Код 2FA (если включена)<input name="code" maxlength="6" inputmode="numeric"></label><button type="submit" class="btn btn-primary">Сбросить пароль</button></form>');return;}
    if(el.matches("[data-revoke-session]")){
      if(!confirm("Завершить эту сессию?"))return;
      await api("/auth/sessions/"+el.dataset.revokeSession,{method:"DELETE"});
      if(el.dataset.current==="true")lockLocal();else await refresh();return;
    }
    if(el.matches("[data-mfa]")){modal("Двухфакторная аутентификация",'<form id="mfa-form" data-action="'+el.dataset.mfa+'" class="form-stack">'+verifyFields()+'<button type="submit" class="btn btn-primary">Продолжить</button></form>');return;}
    if(el.matches("[data-password-change]")){modal("Изменение пароля",'<form id="password-form" class="form-stack">'+verifyFields()+'<label>Новый пароль<input name="new_password" type="password" minlength="12" maxlength="256" autocomplete="new-password" required></label><button type="submit" class="btn btn-primary">Изменить пароль</button></form>');return;}
    if(el.matches("[data-create-account]")){modal("Новый пользователь",'<form id="create-account-form" class="form-stack"><label>Имя<input name="name" maxlength="120" required></label><label>Email<input name="email" type="email" maxlength="200" required></label><label>Роль<select name="role">'+["client","engineer","dispatcher","manager"].map(x=>'<option value="'+x+'">'+ROLE[x]+'</option>').join("")+'</select></label><label>Организация<select name="org_id">'+(state.organizations||[]).map(x=>'<option value="'+safe(x.id)+'">'+safe(x.name)+'</option>').join("")+'</select></label>'+verifyFields()+'<button class="btn btn-primary" type="submit">Создать и выдать код</button></form>');return;}
    if(el.matches("[data-access-user]")){accessModal();return;}
    if(el.matches("[data-issue-reset]")){const id=$("#access-user").value;if(!id)return;modal("Выдать одноразовый код",'<form id="issue-reset-form" data-id="'+safe(id)+'" class="form-stack">'+verifyFields()+'<button type="submit" class="btn btn-primary">Создать код на 30 минут</button></form>');return;}
    if(el.matches("[data-department]")){const site=state.sites.find(s=>s.id===$("#department-site").value);if(!site)return;modal("Отдел объекта",'<form id="department-form" class="form-stack" data-id="'+safe(site.id)+'"><label>Название отдела<input name="department" maxlength="80" value="'+safe(site.department||"")+'"></label><button class="btn btn-primary" type="submit">Сохранить</button></form>');return;}
    if(el.matches("[data-close]")){closeModal();return;}
    if(el.matches("[data-create-ticket]")){await createTicketModal();return;}
    if(el.matches("[data-edit-policy]")){await adminPolicyModal();return;}
    if(el.matches("[data-edit-engineer]")){adminEngineerModal(el.dataset.editEngineer);return;}
    if(el.matches("[data-demo]")){$("#login-form [name=email]").value=el.dataset.demo;$("#login-form [name=password]").value="FieldPulseDemo!2026";return;}
    if(el.matches("[data-ticket]")){await details(el.dataset.ticket);return;}
    if(el.matches("[data-act]")){await actModal(el.dataset.act);return;}
    if(el.matches("[data-sync]")){await sync();return;}
    if(el.matches("[data-work-ticket]")){await workTicket(el.dataset.workTicket);return;}
    if(el.matches("[data-review-conflict]")){await conflictModal(el.dataset.reviewConflict);return;}
    if(el.matches("[data-delete-conflict]")){
      if(confirm("Удалить локальный черновик? Это действие нельзя отменить.")){
        await dbDel("queue",el.dataset.deleteConflict);closeModal();$("#content").innerHTML=await mobilePage();
      }return;
    }
    if(el.matches("[data-task-action]")){
      const action=el.dataset.taskAction,t=state.selected;
      if(action==="assign"){await assignment();return;}
      if(action==="reconcile"){
        const result=await api("/reports/tickets/"+t.id+"/reconcile");
        modal("Аудит SLA #"+short(t.id),'<div class="detail-meta"><div><small>Рабочие минуты реакции</small><strong>'+safe(result.reaction_minutes??"—")+'</strong></div>'+
          '<div><small>Рабочие минуты паузы</small><strong>'+safe(result.approved_pause_minutes)+'</strong></div>'+
          '<div><small>Нарушение</small><strong>'+safe(result.recorded_violations.join(", ")||"Не зарегистрировано")+'</strong></div></div>'+
          '<h3 class="subheading">ПОДТВЕРЖДЁННЫЕ ПАУЗЫ</h3>'+
          (result.pauses.map(p=>'<p>'+safe(p.reason)+': '+date(p.started_at)+' — '+date(p.ended_at)+' ('+safe(p.working_minutes)+' мин)</p>').join("")||'<p class="muted">Пауз не было</p>')+
          '<h3 class="subheading">ФАКТЫ</h3>'+result.timeline.map(x=>'<p><b>'+safe(x.type)+'</b> — '+date(x.at)+'</p>').join(""));
        return;
      }
      let body={version:t.version};
      if(action==="pause"){const reason=prompt("Причина паузы (awaiting_access / awaiting_parts)","awaiting_access");if(!reason)return;body.reason=reason;}
      if(action==="cancel"&&!confirm("Отменить заявку?"))return;
      await api("/tickets/"+t.id+"/"+action,{method:"POST",body});toast("Изменения сохранены");
      await refresh();await details(t.id);return;
    }
    if(el.matches("[data-choose-engineer]")){
      const t=state.selected;
      await api("/tickets/"+t.id+"/assign",{method:"POST",body:{version:t.version,engineer_id:el.dataset.chooseEngineer}});
      toast("Инженер назначен");await refresh();await details(t.id);return;
    }
    if(el.matches("[data-comment]")){
      const t=state.selected,txt=$("#new-comment").value;
      if(!txt.trim())return;
      await api("/tickets/"+t.id+"/comments",{method:"POST",body:{text:txt,internal:!!$("#comment-internal")?.checked}});
      await details(t.id);return;
    }
    if(el.matches("[data-act-decision]")){
      const reason=$("#reject-reason")?.value||"";
      if(el.dataset.actDecision==="rejected"&&!reason.trim())return toast("Укажите причину возврата",true);
      await api("/acts/"+el.dataset.actId+"/decision",{method:"POST",body:{version:Number(el.dataset.version),decision:el.dataset.actDecision,reason}});
      closeModal();toast("Решение по акту сохранено");await refresh();return;
    }
  }catch(err){toast(err.message,true);}
});
document.addEventListener("submit",async event=>{
  const form=event.target;
  if(!["login-form","create-ticket-form","work-form","admin-import-form","admin-policy-form","admin-profile-form","admin-shift-form","ticket-view-form","reset-form","mfa-form","password-form","access-form","issue-reset-form","department-form","create-account-form"].includes(form.id))return;
  event.preventDefault();
  try{
    if(form.id==="login-form"){await loginSubmit(form);return;}
    if(["reset-form","mfa-form","password-form","access-form","issue-reset-form","department-form","create-account-form"].includes(form.id)){
      const data=Object.fromEntries(new FormData(form));
      if(form.id==="reset-form"){await api("/auth/password/reset",{method:"POST",body:data});closeModal();toast("Пароль изменён. Войдите снова.");return;}
      if(form.id==="password-form"){await api("/auth/password/change",{method:"POST",body:data});lockLocal();toast("Пароль изменён. Войдите снова.");return;}
      if(form.id==="mfa-form"){
        const result=await api("/auth/mfa/"+form.dataset.action,{method:"POST",body:data});
        if(form.dataset.action==="start"){modal("Добавьте ключ в аутентификатор",'<p>Вручную введите ключ TOTP (SHA-1, 6 цифр, 30 секунд). Не передавайте его другим людям.</p><p><code>'+safe(result.secret)+'</code></p><form id="mfa-form" data-action="confirm" class="form-stack">'+verifyFields()+'<button class="btn btn-primary" type="submit">Подтвердить код</button></form>');}
        else{lockLocal();toast("Настройки 2FA изменены. Войдите снова.");}return;
      }
      if(form.id==="access-form"){
        const split=v=>String(v||"").split(";").map(x=>x.trim()).filter(Boolean);
        await api("/admin/users/"+form.dataset.id+"/access",{method:"PUT",body:{active:form.elements.active.checked,mode:data.mode||"none",permissions:data.permissions||"read",areas:split(data.areas),departments:split(data.departments),password:data.password,code:data.code}});
        closeModal();await refresh();toast("Права изменены, сессии отозваны");return;
      }
      if(form.id==="department-form"){await api("/admin/sites/"+form.dataset.id+"/department",{method:"PUT",body:data});closeModal();await refresh();return;}
      const result=await (form.id==="create-account-form"?api("/admin/users",{method:"POST",body:data}):api("/auth/password/reset/"+form.dataset.id,{method:"POST",body:data}));
      modal("Одноразовый код",'<p>Передайте владельцу учётной записи по проверенному защищённому каналу. Код действует 30 минут и показывается один раз.</p><label>Код<input readonly value="'+safe(result.token)+'"></label>');return;
    }
    if(form.id==="ticket-view-form"){
      const name=String(new FormData(form).get("name")||"").trim();
      if(!name)throw new Error("Укажите название");
      const result=await api("/tickets/views",{method:"POST",body:{
        name,filters:{q:state.filter,status:state.ticketStatus||null,
          priority:state.ticketPriority||null,sort:state.ticketSort,page_size:state.ticketPageSize}
      }});
      state.ticketViews=await api("/tickets/views");state.activeViewId=result.id;
      closeModal();$("#content").innerHTML=ticketsPage();toast("Представление сохранено");
      return;
    }
    if(form.id==="admin-import-form"){
      const fd=new FormData();fd.append("file",form.elements.file.files[0]);
      const kind=form.elements.kind.value;
      const dry=form.elements.dry_run.checked;
      const result=await api("/admin/import/"+kind+"?dry_run="+dry,{method:"POST",body:fd});
      const message=(dry?"Проверено, без изменений: ":"Импортировано: ")+result.created_or_updated;
      toast(message);await refresh();$("#admin-import-result").textContent=message;
      return;
    }
    if(form.id==="admin-policy-form"){
      const fd=new FormData(form),week={};
      const valid=/^([01]\d|2[0-3]):[0-5]\d$/;
      for(let i=0;i<7;i++){
        const raw=String(fd.get("intervals-"+i)||"").trim();
        if(!raw)continue;
        week[String(i)]=raw.split(",").map(part=>{
          const pair=part.trim().split("-").map(s=>s.trim());
          if(pair.length!==2||!pair.every(x=>valid.test(x)))throw new Error("Некорректный интервал для дня "+(i+1));
          return pair;
        });
      }
      const holidays=String(fd.get("holidays")||"").split(",").map(x=>x.trim()).filter(Boolean);
      const payload={reaction_minutes:Number(fd.get("reaction_minutes")),resolution_minutes:Number(fd.get("resolution_minutes")),
        week,holidays,allowed_pauses:["awaiting_access","awaiting_parts"].filter(x=>fd.has(x))};
      await api("/admin/contracts/"+form.dataset.site+"/policies/"+fd.get("priority"),{method:"PUT",body:payload});
      closeModal();toast("Новая редакция политики SLA создана");await refresh();return;
    }
    if(form.id==="admin-profile-form"){
      const fd=new FormData(form);
      await api("/admin/engineers/"+form.dataset.id+"/profile",{method:"PUT",
        body:{skills:fd.getAll("skill"),area:String(fd.get("area")),active:fd.has("active")}});
      closeModal();toast("Профиль обновлён");await refresh();return;
    }
    if(form.id==="admin-shift-form"){
      const fd=new FormData(form);
      const starts_at=new Date(String(fd.get("starts_at"))).toISOString();
      const ends_at=new Date(String(fd.get("ends_at"))).toISOString();
      await api("/admin/engineers/"+form.dataset.id+"/shifts",{method:"POST",body:{starts_at,ends_at}});
      closeModal();toast("Смена сохранена");await refresh();return;
    }
    if(form.id==="create-ticket-form"){
      const data=Object.fromEntries(new FormData(form));const photo=data.photo;delete data.photo;
      const t=await api("/tickets",{method:"POST",headers:{"Idempotency-Key":crypto.randomUUID()},body:data});
      if(photo&&photo.size){const fd=new FormData();fd.append("file",photo);
        try{await api("/tickets/"+t.id+"/attachments",{method:"POST",body:fd});}
        catch(err){toast("Заявка создана, но фото не загружено: "+err.message,true);}}
      closeModal();await refresh();await details(t.id);toast("Заявка зарегистрирована");return;
    }
    if(form.id==="work-form"){
      const owner=state.user?.id;
      if(form.dataset.saving)return;
      form.dataset.saving="1";
      const submit=form.querySelector("button[type=submit]");submit.disabled=true;
      try{
      const data=new FormData(form);const raw=String(data.get("materials")||"").split("\n").map(x=>x.trim()).filter(Boolean);
      const materials=raw.map(line=>{const parts=line.split(":");return {name:parts[0].trim(),quantity:Number(parts[1]||1)};});
      if(materials.some(x=>!x.name||!Number.isFinite(x.quantity)||x.quantity<0))throw new Error("Проверьте количество материалов");
      const files=Array.from($('input[name="photos"]',form).files);
      if(files.length>5||files.some(f=>f.size>10*1024*1024))throw new Error("Не более 5 фотографий по 10 МБ");
      const photos=await Promise.all(files.map(async f=>({name:f.name,data:await fileBase64(f)})));
      const checks={};for(const x of data.getAll("check"))checks[x]=true;
      const action={uuid:crypto.randomUUID(),ticket_id:form.dataset.id,base_version:Number(form.dataset.version),
        client_at:new Date().toISOString(),summary:String(data.get("summary")||""),checklist:checks,materials,photos};
      if(state.user?.id!==owner)throw new Error("Учётная запись изменилась. Черновик не отправлен.");
      await enqueueAction(action,"FieldPulseOfflineV2-"+owner);closeModal();toast("Черновик сохранён на устройстве");
      if(navigator.onLine)await sync();else $("#content").innerHTML=await mobilePage();
      }finally{delete form.dataset.saving;submit.disabled=false;}
    }
  }catch(err){$("#login-error").textContent=form.id==="login-form"?err.message:"";toast(err.message,true);}
});
document.addEventListener("change",e=>{
  if(e.target.id==="admin-priority-select"){
    const policy=state.adminContract?.policies?.[e.target.value];
    if(policy){
      $('input[name="reaction_minutes"]',e.target.form).value=policy.reaction_minutes;
      $('input[name="resolution_minutes"]',e.target.form).value=policy.resolution_minutes;
      ['awaiting_access','awaiting_parts'].forEach(k=>$('input[name="'+k+'"]',e.target.form).checked=policy.allowed_pauses.includes(k));
    }
  }
  if(e.target.id==="admin-site-select")state.adminSite=e.target.value;
  if(e.target.id==="new-site")loadAssets();
  if(e.target.id==="ticket-status-filter"){state.ticketStatus=e.target.value;changeTicketQuery();}
  if(e.target.id==="ticket-priority-filter"){state.ticketPriority=e.target.value;changeTicketQuery();}
  if(e.target.id==="ticket-sort"){state.ticketSort=e.target.value;changeTicketQuery();}
  if(e.target.id==="ticket-page-size"){state.ticketPageSize=Number(e.target.value);changeTicketQuery();}
});
document.addEventListener("input",e=>{
  if(e.target.id==="ticket-search"){
    state.filter=e.target.value;
    clearTimeout(window.ticketSearchTimer);
    window.ticketSearchTimer=setTimeout(()=>changeTicketQuery(),250);
  }
  if(e.target.id==="site-search"){
    state.siteFilter=e.target.value;
    const siteGrid=$("#site-grid");if(siteGrid)siteGrid.innerHTML=siteCards();
    const count=$("#site-count");if(count)count.textContent=state.sites.filter(s=>[s.name,s.city,s.area,s.timezone].some(x=>String(x||"").toLocaleLowerCase("ru").includes(state.siteFilter.trim().toLocaleLowerCase("ru")))).length+" найдено";
  }
});
function closeSidebar(){
  const sidebar=$(".sidebar"),backdrop=$("#sidebar-backdrop"),menu=$("#menu-toggle");
  sidebar.classList.remove("open");backdrop.hidden=true;
  menu.setAttribute("aria-expanded","false");menu.setAttribute("aria-label","Открыть меню");
}
function toggleSidebar(){
  const sidebar=$(".sidebar"),backdrop=$("#sidebar-backdrop"),menu=$("#menu-toggle");
  const opening=!sidebar.classList.contains("open");
  sidebar.classList.toggle("open",opening);backdrop.hidden=!opening;
  menu.setAttribute("aria-expanded",String(opening));
  menu.setAttribute("aria-label",opening?"Закрыть меню":"Открыть меню");
}
$("#logout").addEventListener("click",logout);
$("#menu-toggle").addEventListener("click",toggleSidebar);
$("#sidebar-backdrop").addEventListener("click",closeSidebar);
$("#global-search").addEventListener("click",async()=>{
  if(!state.user)return;
  await setPage("tickets");$("#ticket-search")?.focus();
});
window.addEventListener("online",async()=>{updateNetwork();try{if(localStorage.getItem("FieldPulseLogoutPending")){await finalizeLogout();return;}}catch{}await checkSession();if(state.user?.role==="engineer")sync();else if(state.user)refresh();connectEvents();});
setInterval(checkSession,30000);
window.addEventListener("offline",()=>{updateNetwork();if(state.eventStream)state.eventStream.close();});
document.addEventListener("keydown",e=>{
  const dialog=$("#modal-root .modal");
  if(e.key==="Escape"){
    if(dialog){e.preventDefault();closeModal();}
    else if($(".sidebar").classList.contains("open"))closeSidebar();
    return;
  }
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"&&state.user){
    e.preventDefault();$("#global-search").click();return;
  }
  if(e.key==="Tab"&&dialog){
    const focusable=Array.from(dialog.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'))
      .filter(el=>el.getClientRects().length>0);
    if(!focusable.length)return;
    const first=focusable[0],last=focusable[focusable.length-1];
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
  }
});
applyAppearance();
init().catch(err=>toast(err.message,true));
// This lightweight poll refreshes the health widget without disrupting tables or forms.
setInterval(()=>{
  if(state.page==="reports"&&state.user&&navigator.onLine&&!document.hidden)
    refreshWorkerMonitor().catch(()=>{});
},20000);
