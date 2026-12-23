import {Problem, botId, deliver, sync} from './telegram.js';

const hour = 3600000;
const query = (env,sql,...args) => env.DB.prepare(sql).bind(...args);
const encoder = new TextEncoder();
const hash = value => crypto.subtle.digest('SHA-256',encoder.encode(value));
const hex = bytes => Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2,'0')).join('');

async function login(request,env) {
  const now = Date.now();
  const ip = request.headers.get('CF-Connecting-IP') || 'local';
  const row = await query(env,`INSERT INTO attempts VALUES (?,1,?)
    ON CONFLICT(ip) DO UPDATE SET hits=CASE WHEN expires<=? THEN 1 ELSE hits+1 END,
    expires=CASE WHEN expires<=? THEN excluded.expires ELSE expires END RETURNING hits`,
    ip,now+600000,now,now).first();
  if (row.hits > 8) throw new Problem('Too many attempts. Try again in 10 minutes.',429);
  const {password} = await request.json();
  if (typeof password !== 'string' ||
      !crypto.subtle.timingSafeEqual(await hash(password), await hash(env.ADMIN_PASSWORD)))
    throw new Problem('Incorrect password.',401);
  const session = hex(crypto.getRandomValues(new Uint8Array(32)));
  await env.DB.batch([
    query(env,'DELETE FROM attempts WHERE ip=?',ip),
    query(env,'INSERT INTO sessions VALUES (?,?)',hex(await hash(session)),now+8*hour)
  ]);
  return {session};
}

async function upload(request,env) {
  const kind = request.headers.get('X-Kind');
  const size = Number(request.headers.get('Content-Length'));
  const type = request.headers.get('Content-Type');
  const name = decodeURIComponent(request.headers.get('X-Filename') || '');
  if (!name || name.length>255 || /[\\/"\0\r\n]/.test(name)) throw new Problem('Rename this file and retry.');
  if (!['photo','document'].includes(kind) || !(size > 0 && size <= (kind==='photo'?10:50)*1e6))
    throw new Problem('Choose a nonempty image up to 10 MB or file up to 50 MB.');
  if (kind==='photo' && !['image/jpeg','image/png'].includes(type)) throw new Problem('Use JPEG or PNG.');
  const key = crypto.randomUUID();
  await env.FILES.put(key,request.body,{customMetadata:{kind},httpMetadata:{contentType:type || 'application/octet-stream'}});
  try {
    await query(env,'INSERT INTO uploads VALUES (?,?,?,?,?)',key,botId(env),name,kind,Date.now()).run();
  } catch (e) {
    await env.FILES.delete(key);
    throw e;
  }
  return {key};
}

async function enqueue(env,body,ctx) {
  const {targets,message,due,media} = body;
  const bot = botId(env);
  if (!Array.isArray(targets) || !targets.length || targets.length>30 || targets.some(id=>typeof id!=='string'))
    throw new Problem('Choose 1–30 destinations.');
  if (due !== null && (!Number.isSafeInteger(due) || due<=Date.now())) throw new Problem('Choose a future date.');
  const file = media && await query(env,'SELECT * FROM uploads WHERE key=? AND bot=? AND created>?',
    media,bot,Date.now()-hour).first();
  if (media && !file) throw new Problem('Upload expired. Attach the file again.');
  if (typeof message!=='string' || (!file && !message.trim()) || [...message].length>(file?1024:4096))
    throw new Problem('Check message length.');
  const saved = (await query(env,'SELECT * FROM chats WHERE bot=?',bot).all()).results;
  const time = due ?? Date.now();
  const rows = [...new Set(targets)].map(id => {
    const chat = saved.find(c=>c.id===id);
    if (!chat?.rights.split(',').includes(file?.kind || 'text'))
      throw new Problem(`Check posting permissions for ${chat?.title || id}.`);
    return query(env,`INSERT INTO posts(bot,chat,title,message,due,media,filename)
      VALUES(?,?,?,?,?,?,?)`,bot,id,chat.title,message,time,file?.key??null,file?.name??null);
  });
  await env.DB.batch(rows);
  if (due===null) ctx.waitUntil(dispatch(env));
  return {count:rows.length};
}

export async function dispatch(env) {
  const bot = botId(env);
  // Claim before contacting Telegram. Never blindly retry an ambiguous delivery.
  for (let i=0;i<8;i++) {
    const now = Date.now();
    const post = await query(env,`UPDATE posts SET status='Sending',started=? WHERE id=(
      SELECT id FROM posts WHERE bot=? AND status='Queued' AND due<=? ORDER BY due,id LIMIT 1
    ) AND status='Queued' RETURNING *`,now,bot,now).first();
    if (!post) break;
    let status='Sent', detail=null;
    try {
      await deliver(env,post);
    } catch (error) {
      status = error instanceof Problem ? 'Rejected' : 'Unknown';
      detail = status==='Unknown' ? 'Check Telegram before resending.' : error.message;
    }
    await query(env,'UPDATE posts SET status=?,detail=? WHERE id=?',status,detail,post.id).run();
  }
}

async function cleanup(env) {
  const now=Date.now();
  await env.DB.batch([
    query(env,'DELETE FROM sessions WHERE expires<=?',now),
    query(env,'DELETE FROM attempts WHERE expires<=?',now),
    query(env,`UPDATE posts SET status='Unknown',detail='Check Telegram before resending.'
      WHERE status='Sending' AND started<?`,now-10*60000)
  ]);
  const stale = await query(env,`SELECT key FROM uploads WHERE created<? AND NOT EXISTS
    (SELECT 1 FROM posts WHERE media=uploads.key AND status IN ('Queued','Sending')) LIMIT 10`,now-2*hour).all();
  if (stale.results.length) {
    await env.FILES.delete(stale.results.map(r=>r.key));
    await env.DB.batch(stale.results.map(r=>query(env,'DELETE FROM uploads WHERE key=?',r.key)));
  }
}

async function route(request,env,ctx) {
  const path = new URL(request.url).pathname;
  if (!env.ADMIN_PASSWORD || env.ADMIN_PASSWORD.length<16 || !/^\d+:[\w-]+$/.test(env.BOT_TOKEN))
    throw new Problem('Configure Worker secrets before signing in.',503);
  if (request.method!=='POST') throw new Problem('POST required.',405);
  if (path!=='/upload' && Number(request.headers.get('Content-Length'))>65536)
    throw new Problem('Request too large.',413);
  if (path==='/login') return login(request,env);
  const bearer = request.headers.get('Authorization')?.match(/^Bearer ([a-f0-9]{64})$/);
  const digest = bearer && hex(await hash(bearer[1]));
  if (!digest || !await query(env,'SELECT 1 FROM sessions WHERE digest=? AND expires>?',digest,Date.now()).first())
    throw new Problem('Sign in again.',401);
  const bot = botId(env);
  switch (path) {
    case '/logout':
      await query(env,'DELETE FROM sessions WHERE digest=?',digest).run();
      return {};
    case '/chats': return sync(env,(await request.json()).chat);
    case '/upload': return upload(request,env);
    case '/queue': return enqueue(env,await request.json(),ctx);
    case '/posts':
      return (await query(env,`SELECT id,chat,title,message,due,filename,status,detail FROM posts
        WHERE bot=? ORDER BY CASE WHEN status IN ('Queued','Sending') THEN due ELSE -id+1e15 END LIMIT 500`,bot).all()).results;
    case '/remove': {
      const {id}=await request.json();
      const result=await query(env,"DELETE FROM posts WHERE id=? AND bot=? AND status!='Sending'",id,bot).run();
      if (!result.meta.changes) throw new Problem('Already sending or removed. Refresh the list.');
      return {};
    }
    default: throw new Problem('Unknown route.',404);
  }
}

export default {
  async fetch(request,env,ctx) {
    if (!env.APP_ORIGIN || request.headers.get('Origin')!==env.APP_ORIGIN) return new Response(null,{status:403});
    const headers = {'Access-Control-Allow-Origin':env.APP_ORIGIN,'Vary':'Origin','Cache-Control':'no-store',
      'Access-Control-Allow-Methods':'POST, OPTIONS',
      'Access-Control-Allow-Headers':'Authorization, Content-Type, X-Filename, X-Kind'};
    if (request.method==='OPTIONS') return new Response(null,{status:204,headers});
    try {
      return Response.json(await route(request,env,ctx),{headers});
    } catch (e) {
      const safe = e instanceof Problem;
      return Response.json({error:safe ? e.message : 'Request failed. Check the queue before retrying.'},
        {headers,status:safe ? e.status : 500});
    }
  },
  async scheduled(event,env) {
    if (!/^\d+:[\w-]+$/.test(env.BOT_TOKEN)) return;
    await dispatch(env);
    await cleanup(env);
  }
};
