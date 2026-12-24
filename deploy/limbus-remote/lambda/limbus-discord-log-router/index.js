'use strict';
const {SSMClient,GetParameterCommand}=require('@aws-sdk/client-ssm');
const {EC2Client,DescribeInstancesCommand}=require('@aws-sdk/client-ec2');
const {DynamoDBClient,UpdateItemCommand,PutItemCommand,QueryCommand}=require('@aws-sdk/client-dynamodb');
const crypto=require('node:crypto');
const ssm=new SSMClient({});
const ec2=new EC2Client({}), db=new DynamoDBClient({});
const env=process.env;
const guild=env.GUILD, bot=env.BOT, dash=env.DASHBOARD, log=env.LOG_CHANNEL;
const parent=env.CATEGORY, endpoint='https://discord.com/api/v10';
const id=/^[0-9]{17,20}$/;
function acl(c){
 return JSON.stringify((c.permission_overwrites??[]).filter(x=>!(x.id===bot&&Number(x.type)===1))
 .map(({id,type,allow,deny})=>({id,type:Number(type),allow:String(allow),deny:String(deny)})).sort((a,b)=>a.id.localeCompare(b.id)));
}
async function api(token,path,method='GET',body,file){
 let payload=body?JSON.stringify(body):undefined;
 if(file){payload=new FormData();payload.append('payload_json',JSON.stringify(body));payload.append('files[0]',new Blob([file],{type:'text/plain'}),'session-log.txt');}
 const r=await fetch(endpoint+path,{method,redirect:'error',signal:AbortSignal.timeout(5000),headers:{Authorization:'Bot '+token,...(file?{}:{'content-type':'application/json'}),'user-agent':'DiscordBot (https://discord.com/developers/applications/'+bot+', 1.0.0)'},...(body?{body:payload}:{})});
 if(!r.ok){await r.body?.cancel();throw Error('DiscordHTTP'+r.status)}
 return r.json();
}
async function destinations(){
 if(![guild,bot,dash,log,parent].every(x=>id.test(x))||new Set([dash,log]).size!==2)throw Error('Bad configuration');
 const p=await ssm.send(new GetParameterCommand({Name:env.TOKEN_PARAMETER,WithDecryption:true}));
 if(p.Parameter?.Type!=='SecureString'||!p.Parameter.Value)throw Error('Bot credential unavailable');
 const token=p.Parameter.Value;
 const [me,d,l]=await Promise.all([api(token,'/users/@me'),...([dash,log].map(i=>api(token,'/channels/'+i)))]);
 if(me.id!==bot)throw Error('Bot identity mismatch');
 const match=(c,expect)=>c.id===expect&&c.guild_id===guild&&Number(c.type)===0&&c.parent_id===parent;
 if(!match(d,dash)||!match(l,log))throw Error('Channel identity mismatch');
 const checks={log:acl(d)===acl(l),alert:acl(d)===acl(l)};
 return {token,checks};
}
const states={pending:'启动中',running:'运行中',stopping:'关机中',stopped:'已关机','shutting-down':'终止中',terminated:'已终止'};
const rank={pending:0,running:1,stopping:2,'shutting-down':2,stopped:3,terminated:3};
const hash=x=>crypto.createHash('sha256').update(x).digest('hex');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const ttl=()=>({N:String(Math.floor(Date.now()/1000)+30*86400)});
const key=(pk,sk)=>({pk:{S:pk},sk:{S:sk}});
async function lock(pk,owner){
 for(let attempt=0;attempt<12;attempt++){
  try{
   const r=await db.send(new UpdateItemCommand({TableName:env.SESSION_TABLE,Key:key(pk,'meta'),UpdateExpression:'SET holder=:owner, lease=:lease, expires=:ttl',ConditionExpression:'attribute_not_exists(holder) OR lease < :now',ExpressionAttributeValues:{':owner':{S:owner},':lease':{N:String(Date.now()+25000)},':now':{N:String(Date.now())},':ttl':ttl()},ReturnValues:'ALL_NEW'}));
   return r.Attributes;
  }catch(e){if(e.name!=='ConditionalCheckFailedException')throw e;await sleep(350+Math.random()*100);}
 }
 throw Error('Session busy');
}
async function release(pk,owner,mid){
 try{await db.send(new UpdateItemCommand({TableName:env.SESSION_TABLE,Key:key(pk,'meta'),ConditionExpression:'holder=:owner',UpdateExpression:mid?'SET mid=:mid REMOVE holder, lease':'REMOVE holder, lease',ExpressionAttributeValues:{':owner':{S:owner},...(mid?{':mid':{S:mid}}:{})}}));}
 catch(e){if(e.name!=='ConditionalCheckFailedException')throw e;}
}
async function events(pk){
 let last, rows=[];
 do{
  const r=await db.send(new QueryCommand({TableName:env.SESSION_TABLE,KeyConditionExpression:'pk=:pk AND begins_with(sk,:prefix)',ExpressionAttributeValues:{':pk':{S:pk},':prefix':{S:'event#'}},ConsistentRead:true,...(last?{ExclusiveStartKey:last}:{})}));
  rows.push(...(r.Items??[]).map(i=>JSON.parse(i.payload.S)));last=r.LastEvaluatedKey;
 }while(last);
 return rows.sort((a,b)=>a.at-b.at||a.id.localeCompare(b.id));
}
function render(rows,launch,current,nonce){
 let state=current;
 for(const r of rows)if(r.state&&rank[r.state]>rank[state])state=r.state;
 const errors=rows.filter(r=>r.important).length;
 const header='## Limbus Company · 运行日志\n**'+(rank[state]===3?'⚫':errors?'🟠':'🟢')+' '+states[state]+'**  ·  '+rows.length+' 条事件'+(errors?'  ·  ⚠️ '+errors+' 异常':'')+'\n启动 <t:'+Math.floor(launch/1000)+':f>\n更新 <t:'+Math.floor(rows.at(-1).at/1000)+':R>';
 const lines=rows.map(r=>'<t:'+Math.floor(r.at/1000)+':T> '+(r.important?'⚠️ ':'')+r.content);
 let shown=[],length=0;
 for(let i=lines.length-1;i>=0;i--){if(length+lines[i].length+2>3300)break;shown.unshift(lines[i]);length+=lines[i].length+2;}
 const overflow=shown.length!==lines.length;
 const components=[{type:10,content:header},{type:14,divider:true,spacing:1},{type:10,content:(overflow?'*较早的 '+(lines.length-shown.length)+' 条事件见完整日志附件。*\n\n':'')+shown.join('\n\n')}];
 const file=overflow?rows.map(r=>new Date(r.at).toISOString()+' '+(r.important?'[WARNING] ':'')+r.content).join('\n\n'):null;
 if(file)components.push({type:13,file:{url:'attachment://session-log.txt'}});
 return {body:{flags:32768,allowed_mentions:{parse:[]},components:[{type:17,accent_color:rank[state]===3?0x747F8D:errors?0xF0B232:0x57F287,components}],...(file?{attachments:[{id:0,filename:'session-log.txt'}]}:{attachments:[]}),...(nonce?{nonce,enforce_nonce:true}:{})},file};
}
exports.render=render;
exports.handler=async function(e){
 try{
  if(e?.instanceId!==env.HOST_INSTANCE)throw Error('Unexpected host');
  const {token,checks}=await destinations();
  if(e.kind==='verify')return {ready:checks.log,...checks};
  if(e.kind!=='report'||typeof e.eventId!=='string'||!/^[A-Za-z0-9:_#.-]{1,160}$/.test(e.eventId)||typeof e.content!=='string'||!e.content.trim()||e.content.length>1900)throw Error('Invalid report');
  if(!checks.log)throw Error('Audience mismatch');
  const d=await ec2.send(new DescribeInstancesCommand({InstanceIds:[env.HOST_INSTANCE]}));
  const host=d.Reservations?.[0]?.Instances?.[0],launch=new Date(host?.LaunchTime).getTime(),current=host?.State?.Name;
  if(!Number.isFinite(launch)||!(current in states))throw Error('Host session unavailable');
  const at=Number.isSafeInteger(e.at)?e.at:Date.now();
  if(at<launch-10000)return {ready:true,delivered:true,channel:log,ignored:'stale-session'};
  const pk=env.HOST_INSTANCE+'#'+launch, owner=crypto.randomUUID();
  const meta=await lock(pk,owner);let mid=meta?.mid?.S;
  try{
   const event={id:e.eventId,at,content:e.content,important:e.eventId.startsWith('alert:'),...(e.state in states?{state:e.state}:{})};
   try{await db.send(new PutItemCommand({TableName:env.SESSION_TABLE,Item:{...key(pk,'event#'+hash(e.eventId)),payload:{S:JSON.stringify(event)},expires:ttl()},ConditionExpression:'attribute_not_exists(pk)'}));}
   catch(err){if(err.name!=='ConditionalCheckFailedException')throw err;}
   const rows=await events(pk),path='/channels/'+log+'/messages';
   const {body,file}=render(rows,launch,current,mid?null:hash(pk).slice(0,24));
   const msg=await api(token,path+(mid?'/'+mid:''),mid?'PATCH':'POST',body,file);
   if(msg.channel_id!==log||!id.test(msg.id??'')||(mid&&msg.id!==mid))throw Error('Unexpected delivery acknowledgement');
   mid=msg.id;
   return {ready:true,delivered:true,channel:log,messageId:mid,eventCount:rows.length};
  }finally{await release(pk,owner,mid);}
 }catch(e){const reason=/^[A-Za-z0-9 ]{1,65}$/.test(e.message)?e.message:'Delivery failed';console.warn('REPORT_FAILED',reason);return {ready:false,reason}}
}
