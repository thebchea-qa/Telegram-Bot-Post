import {Miniflare, Response, convertV4MiniflareOptions} from 'miniflare';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const origin='http://127.0.0.1:8080';
const password='local-preview-only';
const sent=[];
const preview=process.argv.includes('--preview');
const mf=new Miniflare(convertV4MiniflareOptions({
  host:'127.0.0.1',port:preview?8787:0,
  modules:['worker.js','telegram.js'].map(path=>({type:'ESModule',path})),compatibilityDate:'2026-01-01',
  bindings:{BOT_TOKEN:'123:mock',ADMIN_PASSWORD:password,APP_ORIGIN:origin},
  d1Databases:['DB'],r2Buckets:['FILES'],
  async outboundService(req){
    const method=new URL(req.url).pathname.split('/').pop();
    const body=req.headers.get('Content-Type').includes('json')?await req.json():await req.formData();
    const id=Number(body.chat_id)||-42;
    let result;
    if(method==='getMe') result={username:'preview_bot'};
    else if(method==='getUpdates') result=[-1,-2,-3].map(id=>({message:{chat:{id}}}));
    else if(method==='getChat') result={id,type:id===-2?'group':'channel',
      title:({'-1':'សួស្តី កម្ពុជា','-2':'Team chat','-3':'Announcements'})[id] || 'Manual chat'};
    else if(method==='getChatMember') result={status:'administrator',can_post_messages:id!==-3};
    else if(method.startsWith('send')) {sent.push({method,body});result={message_id:1};}
    else throw new Error(method);
    return Response.json({ok:true,result});
  }
}));
try {
  await mf.ready;
  const db=await mf.getD1Database('DB');
  for(const statement of readFileSync('schema.sql','utf8').split(';'))
    if(statement.trim()) await db.prepare(statement).run();
  if(preview){
    console.log('Local preview with simulated Telegram ready');
    const worker=await mf.getWorker();
    setInterval(()=>worker.scheduled(),60000);
  } else {
    let session='';
    async function post(path,body={},status=200,extra={}) {
      const headers={Origin:origin,Authorization:`Bearer ${session}`,...extra};
      const r=await mf.dispatchFetch('http://localhost/'+path,{method:'POST',headers,
        body:typeof body==='string'?body:JSON.stringify(body)});
      const text=await r.text();
      assert.equal(r.status,status,text);
      assert(!text.includes('123:mock'));
      return text?JSON.parse(text):null;
    }
    await post('posts',{},401);
    await post('login',{password},403,{Origin:'https://other.example'});
    await post('login',{password:'no'},401);
    session=(await post('login',{password})).session;
    assert.equal((await post('chats')).chats.length,2);
    assert.equal((await post('chats',{chat:'@channel'})).added,'-42');
    const message='សួស្តី https://example.com';
    const due=Date.now()+60000;
    await post('queue',{targets:['-3'],message,due},400);
    await post('queue',{targets:['-1','-1','-2'],message,due});
    const rows=await post('posts');
    assert.equal(rows.length,2);
    await post('remove',{id:rows[0].id});
    const {key}=await post('upload','sample',200,{'X-Kind':'document','X-Filename':'sample.txt'});
    await post('queue',{targets:['-1'],message,due:null,media:key});
    const worker=await mf.getWorker();
    await worker.scheduled();
    assert.equal(sent[0].method,'sendDocument');
    assert.equal(sent[0].body.get('caption'),message);
    assert.equal(await sent[0].body.get('document').text(),'sample');
    await db.prepare("UPDATE posts SET due=0 WHERE status='Queued'").run();
    await Promise.all([worker.scheduled(),worker.scheduled()]);
    assert.equal(sent.length,2);
    assert.equal(sent[1].body.text,message);
    assert((await post('posts')).every(row=>row.status==='Sent'));
    await post('logout');
    await post('posts',{},401);
    for(let n=0;n<8;n++) await post('login',{password:'test'},401);
    await post('login',{password},429);
    console.log('PASS: origin, login, chat permissions, scheduling, cancellation, R2 upload, Khmer, concurrent dispatch, logout, throttling');
  }
}finally{
  if(!preview) await mf.dispose();
}
