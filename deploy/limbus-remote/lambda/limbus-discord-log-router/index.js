'use strict';
const {SSMClient,GetParameterCommand}=require('@aws-sdk/client-ssm');
const crypto=require('node:crypto');
const ssm=new SSMClient({});
const env=process.env;
const guild=env.GUILD, bot=env.BOT, dash=env.DASHBOARD, log=env.LOG_CHANNEL, alert=env.ALERT_CHANNEL;
const parent=env.CATEGORY, endpoint='https://discord.com/api/v10';
const id=/^[0-9]{17,20}$/;
function acl(c){
 return JSON.stringify((c.permission_overwrites??[]).filter(x=>!(x.id===bot&&Number(x.type)===1))
 .map(({id,type,allow,deny})=>({id,type:Number(type),allow:String(allow),deny:String(deny)})).sort((a,b)=>a.id.localeCompare(b.id)));
}
async function api(token,path,method='GET',body){
 const r=await fetch(endpoint+path,{method,redirect:'error',signal:AbortSignal.timeout(5000),headers:{Authorization:'Bot '+token,'content-type':'application/json','user-agent':'DiscordBot (https://discord.com/developers/applications/'+bot+', 1.0.0)'},...(body?{body:JSON.stringify(body)}:{})});
 if(!r.ok){await r.body?.cancel();throw Error('DiscordHTTP'+r.status)}
 return r.json();
}
async function destinations(){
 if(![guild,bot,dash,log,alert,parent].every(x=>id.test(x))||new Set([dash,log,alert]).size!==3)throw Error('Bad configuration');
 const p=await ssm.send(new GetParameterCommand({Name:env.TOKEN_PARAMETER,WithDecryption:true}));
 if(p.Parameter?.Type!=='SecureString'||!p.Parameter.Value)throw Error('Bot credential unavailable');
 const token=p.Parameter.Value;
 const [me,d,l,a]=await Promise.all([api(token,'/users/@me'),...([dash,log,alert].map(i=>api(token,'/channels/'+i)))]);
 if(me.id!==bot)throw Error('Bot identity mismatch');
 const match=(c,expect)=>c.id===expect&&c.guild_id===guild&&Number(c.type)===0&&c.parent_id===parent;
 if(!match(d,dash)||!match(l,log)||!match(a,alert))throw Error('Channel identity mismatch');
 const checks={log:acl(d)===acl(l),alert:acl(d)===acl(a)};
 return {token,checks};
}
exports.handler=async function(e){
 try{
  if(e?.instanceId!==env.HOST_INSTANCE)throw Error('Unexpected host');
  const {token,checks}=await destinations();
  if(e.kind==='verify')return {ready:checks.log&&checks.alert,...checks};
  if(e.kind!=='report'||typeof e.eventId!=='string'||!/^[A-Za-z0-9:_#.-]{1,160}$/.test(e.eventId)||typeof e.content!=='string'||!e.content.trim()||e.content.length>1900)throw Error('Invalid report');
  const important=e.eventId.startsWith('alert:');
  const channel=important?alert:log;
  if(!checks[important?'alert':'log'])throw Error('Audience mismatch');
  let allowed={parse:[]},content=e.content;
  if(important&&typeof e.recipient==='string'&&id.test(e.recipient)&&/^alert:(silence|no-progress|network-retry|capture|device):[0-9]+$/.test(e.eventId)){
   content='<@'+e.recipient+'>\n'+content; allowed.users=[e.recipient];
  }
  const nonce=crypto.createHash('sha256').update(env.HOST_INSTANCE+'|'+e.eventId).digest('hex').slice(0,24);
  const msg=await api(token,'/channels/'+channel+'/messages','POST',{content,allowed_mentions:allowed,nonce,enforce_nonce:true});
  if(msg.channel_id!==channel||!id.test(msg.id??''))throw Error('Unexpected delivery acknowledgement');
  return {ready:true,delivered:true,channel,messageId:msg.id};
 }catch(e){const reason=/^[A-Za-z0-9 ]{1,65}$/.test(e.message)?e.message:'Delivery failed';console.warn('REPORT_FAILED',reason);return {ready:false,reason}}
}
