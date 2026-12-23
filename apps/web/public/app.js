import {api} from './config.js';

const $ = id => document.getElementById(id);
const selected = new Set();
let session, chats = [], posts = [], attachment, kind, timer;
const node = (tag,text) => {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
};

async function request(path, data={}, upload=false) {
  if (!api) throw new Error('Set the Worker URL in public/config.js before signing in.');
  const headers = upload ? {'X-Filename':encodeURIComponent(data.name),'X-Kind':kind}
                         : {'Content-Type':'application/json'};
  if (session) headers.Authorization = `Bearer ${session}`;
  const response = await fetch(api+path,{method:'POST',headers,redirect:'error',
    body:upload ? data : JSON.stringify(data)});
  if (response.status===401 && session) location.reload();
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function notify(text,error=false) {
  $('notice').textContent = text;
  $('notice').classList.toggle('error',error);
}

$('login').onsubmit = async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    ({session} = await request('/login',{password:$('password').value}));
    $('password').value='';
    $('login').hidden=true;
    $('workspace').hidden=$('logout').hidden=false;
    sync();
    refresh();
    timer=setInterval(()=>{ if (!document.hidden) refresh(); },30000);
  } catch (e) {
    $('loginError').textContent=e.message;
  } finally { button.disabled=false; }
};
$('logout').onclick = async () => {
  clearInterval(timer);
  try { await request('/logout'); } finally { location.reload(); }
};

async function sync(chat='') {
  $('sync').disabled=$('add').querySelector('button').disabled=true;
  $('info').textContent='Checking bot and chat permissions…';
  try {
    const result=await request('/chats',{chat});
    $('identity').textContent=result.username==='preview_bot' && api.startsWith('http://127.')
      ? 'Demo · simulated sends' : '@'+result.username;
    chats=result.chats;
    for (const id of selected) if (!chats.some(c=>c.id===id)) selected.delete(id);
    if (result.added) {
      selected.add(result.added);
      $('chat').value=$('search').value='';
    }
    $('info').textContent=result.notes.slice(0,2).join(' ') ||
      'Showing saved and recent chats. Add missing chats by ID or public username.';
    renderChats();
  } catch (e) {
    $('info').textContent=e.message;
  } finally { $('sync').disabled=$('add').querySelector('button').disabled=false; }
}
$('sync').onclick=()=>sync();
$('add').onsubmit=event=>{event.preventDefault();sync($('chat').value.trim());};
const visible=()=>chats.filter(c=>`${c.title} ${c.id}`.toLowerCase().includes($('search').value.trim().toLowerCase()));
$('search').oninput=renderChats;
$('all').onclick=()=>{for (const c of visible()) selected.add(c.id); renderChats();};
$('clear').onclick=()=>{selected.clear(); renderChats();};

function renderChats() {
  $('chats').replaceChildren();
  for (const chat of visible()) {
    const label=node('label','');
    const check=document.createElement('input');
    check.type='checkbox';
    check.checked=selected.has(chat.id);
    check.onchange=()=>{
      if (check.checked) selected.add(chat.id);
      else selected.delete(chat.id);
      preview();
    };
    const name=node('div',chat.title);
    name.append(node('span',`${chat.type} · ${chat.id}`));
    label.append(check,name);
    $('chats').append(label);
  }
  if (!$('chats').childElementCount) $('chats').append(node('p','No matching chats.'));
  preview();
}

function preview() {
  const message=$('message').value;
  $('count').textContent=`${selected.size} selected`;
  $('recipient').textContent=chats.find(c=>selected.has(c.id))?.title || 'Your channel';
  $('length').textContent=`${[...message].length} / ${attachment?1024:4096}`;
  $('copy').replaceChildren();
  for (const part of message.split(/(https?:\/\/\S+)/ig))
    $('copy').append(/^https?:\/\//i.test(part) ? node('u',part) : document.createTextNode(part));
  if (!message && !attachment) $('copy').append(node('span','Your message will appear here.'));
  const date=new Date($('when').value);
  $('time').textContent=isNaN(date)?'':date.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
}
function defaultTime() {
  const date=new Date(Date.now()+600000);
  $('when').value=new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
$('zone').textContent=Intl.DateTimeFormat().resolvedOptions().timeZone;
$('message').oninput=$('when').oninput=preview;
$('link').onclick=()=>{
  const value=prompt('Paste an HTTP or HTTPS link')?.trim();
  if (!value) return;
  if (!/^https?:\/\/\S+$/i.test(value) || !URL.canParse(value)) return notify('Enter a valid web address.',true);
  const input=$('message');
  input.setRangeText((input.selectionStart?'\n':'')+value+'\n',input.selectionStart,input.selectionEnd,'end');
  input.focus();
  preview();
};

function attach(file,mode) {
  if (file && (!file.size || file.size>(mode==='photo'?10:50)*1e6))
    return notify('Use an image up to 10 MB or file up to 50 MB.',true);
  if (mode==='photo' && !['image/jpeg','image/png'].includes(file.type))
    return notify('Choose a JPEG or PNG image.',true);
  URL.revokeObjectURL($('picture').src);
  $('picture').removeAttribute('src');
  attachment=file;
  kind=mode;
  $('attachment').hidden=!file;
  $('filename').textContent=file?.name || '';
  $('doc').textContent=mode==='document' ? file.name+'\n' : '';
  $('picture').hidden=mode!=='photo';
  if (mode==='photo') $('picture').src=URL.createObjectURL(file);
  preview();
}
for (const mode of ['photo','document']) $(mode).onclick=()=>{
  const picker=$('file');
  picker.accept=mode==='photo'?'image/jpeg,image/png':'';
  picker.value='';
  picker.onchange=()=>{if (picker.files.length) attach(picker.files[0],mode);};
  picker.click();
};
$('detach').onclick=()=>attach();

async function submit(now) {
  const targets=[...selected];
  const message=$('message').value;
  const due=now?null:new Date($('when').value).getTime();
  if (!targets.length || targets.length>30) return notify('Choose 1–30 destinations.',true);
  if ((!message.trim() && !attachment) || [...message].length>(attachment?1024:4096))
    return notify('Enter a message within the character limit or attach a file.',true);
  if (!now && !(due>Date.now())) return notify('Choose a future date and time.',true);
  if (now && !confirm(`Send immediately to ${targets.length} destination(s)?`)) return;
  const composer=$('message').parentElement;
  composer.inert=true;
  try {
    notify(attachment?'Uploading attachment…':'Submitting…');
    const media=attachment?(await request('/upload',attachment,true)).key:null;
    const {count}=await request('/queue',{targets,message,due,media});
    $('message').value='';
    defaultTime();
    attach();
    notify(`${count} ${count===1?'post':'posts'} queued. Check delivery below.`);
    refresh();
    if (now) setTimeout(refresh,3000);
  } catch (e) {
    notify(`${e.message} Check the queue before retrying.`,true);
  } finally {composer.inert=false;}
}
$('now').onclick=()=>submit(true);
$('later').onclick=()=>submit(false);
$('reload').onclick=refresh;
$('filter').onchange=renderPosts;
async function refresh() {
  try { posts=await request('/posts'); renderPosts(); }
  catch (e) {notify(e.message,true);}
}
function renderPosts() {
  $('posts').replaceChildren();
  for (const post of posts) {
    if ($('filter').selectedIndex && post.status!==$('filter').value) continue;
    const row=node('div','');
    row.className='post';
    const name=node('div',post.title);
    name.append(node('span',post.chat));
    const text=node('div',post.message.slice(0,140)+(post.message.length>140?'…':''));
    if (post.filename) text.append(node('span',post.filename));
    const status=node('div','');
    const badge=node('b',post.status);
    badge.className=post.status;
    status.append(badge);
    if (post.detail) status.append(node('span',post.detail));
    const remove=node('button',post.status==='Queued'?'Cancel':'Remove');
    remove.disabled=post.status==='Sending';
    remove.onclick=async()=>{
      if (!confirm(`${remove.textContent} this entry for ${post.title}?`)) return;
      try {await request('/remove',{id:post.id});} catch(e){notify(e.message,true);}
      refresh();
    };
    row.append(node('time',new Date(post.due).toLocaleString()),name,text,status,remove);
    $('posts').append(row);
  }
  if (!$('posts').childElementCount) $('posts').append(node('p','No posts to display.'));
}
defaultTime();
preview();
