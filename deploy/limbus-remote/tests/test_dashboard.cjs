const vm=require('node:vm'), fs=require('node:fs'), assert=require('node:assert/strict'), crypto=require('node:crypto');
const privateKey=crypto.generateKeyPairSync('ed25519').privateKey;
const publicKey=crypto.createPublicKey(privateKey).export({type:'spki',format:'der'}).subarray(-32).toString('hex');
const app='100000000000000001',guild='100000000000000002',channel='100000000000000003',actor='100000000000000004';
const env={DISCORD_PUBLIC_KEY:publicKey,DISCORD_APP_ID:app,DISCORD_GUILD_ID:guild,DISCORD_CHANNEL_ID:channel,HOST_INSTANCE:'i-0123456789abcdef0',STATE_TABLE:'test',BOT_TOKEN_PARAMETER:'/test/token',DAILY_WORKFLOW:'arn:aws:states:us-west-2:123456789012:stateMachine:Test',AWS_LAMBDA_FUNCTION_NAME:'test',SCREEN_DOCUMENT:'test'};
env.LOG_ROUTER_FUNCTION='test-log-router';
const noticeRequests=[];let routerAccepts=true;
const table=new Map(), messages=new Map(); const overwrites=[{id:guild,type:0,allow:'0',deny:'1024'}],channels=new Map([[channel,{id:channel,name:'control',guild_id:guild,type:0,parent_id:null,permission_overwrites:overwrites}]]);let noticeDest=[],channelCount=0; let host='stopped',flow='idle',created=0,edits=0,pins=0,mutations=0, identity=app, serial=10, jobs=[];
const fail=()=>Object.assign(new Error('conditional'),{name:'ConditionalCheckFailedException'});
class Command{constructor(input){this.input=input}}
const commands=new Map();
function command(name){if(!commands.has(name)){const c=class extends Command{};Object.defineProperty(c,'name',{value:name});commands.set(name,c)}return commands.get(name)}
const send=async cmd=>{
 const n=cmd.constructor.name,x=cmd.input;
 if(n==='GetParameterCommand')return {Parameter:{Type:'SecureString',Value:'fake-test-token'}};
 if(n==='DescribeInstancesCommand')return {Reservations:[{Instances:[{InstanceId:env.HOST_INSTANCE,State:{Name:host},InstanceType:'c8a.xlarge'}]}]};
 if(n==='SendCommandCommand'){if(x.Parameters.Operation[0]!=='status')mutations++; return {Command:{CommandId:'command'}}}
 if(n==='GetCommandInvocationCommand')return {Status:'Success',StandardOutputContent:JSON.stringify({flow,active:false})};
 if(n==='InvokeCommand'){
  const payload=JSON.parse(x.Payload);
  if(x.FunctionName===env.LOG_ROUTER_FUNCTION){
   assert.equal(x.InvocationType,'RequestResponse');
   noticeRequests.push(payload);
   return {StatusCode:200,Payload:Buffer.from(JSON.stringify({ready:routerAccepts,delivered:routerAccepts}))};
  }
  jobs.push(payload);return {StatusCode:202};
 }
 if(n==='StopInstancesCommand'||n==='StartExecutionCommand'){mutations++;return {}}
 const key=x.Key?.id.S??x.Item?.id.S,item=table.get(key),v=x.ExpressionAttributeValues??{};
 if(n==='GetItemCommand')return {Item:item};
 if(n==='PutItemCommand'){
  if(x.ConditionExpression&&item){
   if(x.ConditionExpression.includes('#exp') && !(+item.expires?.N < +(v[':n']??v[':now']).N))throw fail();
   if(x.ConditionExpression.includes('attribute_not_exists')&&!x.ConditionExpression.includes(' OR '))throw fail();
  }
  table.set(key,x.Item);return {};
 }
 if(n==='DeleteItemCommand'){if(v[':o']&&item?.owner?.S!==v[':o'].S)throw fail();table.delete(key);return {}}
 throw Error(n);
};
function sdk(name){return new Proxy({}, {get:(_,k)=>k.endsWith('Client')?class{send(c){return send(c)}}:command(k)})}
const res=(status,json)=>({status,ok:status>=200&&status<300,json:async()=>json,body:{cancel:async()=>{}}});
async function fetch(url,opts){
 const path=new URL(url).pathname.replace('/api/v10',''), b=opts.body&&JSON.parse(opts.body),m=opts.method;
 if(path==='/users/@me')return res(200,{id:identity,bot:true});
 if(path==='/guilds/'+guild+'/channels'&&m==='GET')return res(200,[...channels.values()]);
 if(path==='/guilds/'+guild+'/channels'&&m==='PATCH'){
  assert.equal(b.length,1);assert.equal('lock_permissions' in b[0],false);
  channels.get(b[0].id).parent_id=b[0].parent_id;return res(204,null);
 }
 if(path==='/guilds/'+guild+'/channels'&&m==='POST'){
  const id='1000000000000000'+String(80+channelCount++);const c={...b,id,guild_id:guild};channels.set(id,c);return res(200,c);
 }
 if(/^\/channels\/\d+$/.test(path)){
  const c=channels.get(path.split('/').at(-1));if(!c)return res(404,{});
  if(m==='PATCH')Object.assign(c,b);return res(200,c);
 }
 if(path.endsWith('/messages/pins')&&m==='GET')return res(200,{items:[...messages.values()].filter(x=>x.pinned).map(message=>({message}))});
 if(path.endsWith('/messages')&&m==='GET')return res(200,[...messages.values()].filter(x=>x.channel_id===path.split('/')[2]));
 if(path.endsWith('/messages')&&m==='POST'){
  const id='1000000000000000'+String(serial++),dest=path.split('/')[2]; 
  if(dest!==channel){noticeDest.push(dest);return res(200,{id,channel_id:dest});}
  const x={...b,id,author:{id:app},channel_id:channel,pinned:false}; messages.set(id,x);created++;return res(200,x);
 }
 if(path.includes('/messages/pins/')&&m==='PUT'){
  const x=messages.get(path.split('/').at(-1));x.pinned=true;pins++;return res(204,null);
 }
 if(path.endsWith('/messages/bulk-delete')&&m==='POST'){
  for(const id of b.messages){assert.equal(messages.get(id)?.channel_id,channel);messages.delete(id);}
  return res(204,null);
 }
 if(path.includes('/messages/')){
  if(path.includes('/webhooks/'))return res(200,{});
  const id=path.split('/').at(-1),x=messages.get(id);
  if(!x)return res(404,{});
  if(m==='PATCH'){edits++;Object.assign(x,b)}
  if(m==='DELETE'){assert.equal(x.channel_id,channel);messages.delete(id);return res(204,null);}
  return res(200,x);
 }
 throw Error('unexpected path '+path);
}
const c={Buffer,AbortSignal,URL,console,module:{exports:{}},process:{env},fetch,require:n=>n.startsWith('@aws-sdk/')?sdk(n):require(n)};
vm.createContext(c);vm.runInContext(fs.readFileSync(__dirname+'/../lambda/limbus-discord-bot/index.js','utf8')+'\nmodule.exports.test={dashPayload,io,routeNotice,privateDesktopUrl};',c);
const h=c.module.exports.handler,{dashPayload,routeNotice}=c.module.exports.test;
const req=(body)=>{
 const stamp=String(Math.floor(Date.now()/1000)),raw=JSON.stringify(body),sig=crypto.sign(null,Buffer.from(stamp+raw),privateKey).toString('hex');
 return {requestContext:{http:{method:'POST'}},rawPath:'/interactions',body:raw,headers:{'x-signature-timestamp':stamp,'x-signature-ed25519':sig}};
};
(async()=>{
 const tick=()=>h({kind:'dashboard-refresh'});
 let x=await tick();assert.equal(x.ready,true);const first=x.messageId;assert.equal(created,1);assert.equal(pins,1);
 x=await tick();assert.equal(x.messageId,first);assert.equal(created,1);assert.equal(edits,1);
 messages.delete(first);x=await tick();assert.equal(x.ready,true);assert.notEqual(x.messageId,first);assert.equal(created,2);
 const saved=created;identity='100000000000000099';x=await tick();assert.equal(x.ready,false);assert.equal(created,saved);identity=app;
 table.set('dashboard#lock',{id:{S:'dashboard#lock'},expires:{N:String(Math.floor(Date.now()/1000)+60)}});assert.equal((await tick()).busy,true);table.delete('dashboard#lock');
 let payload=dashPayload({state:'stopped',instanceType:'c8a.xlarge'},null,null,true);assert.equal(payload.components[0].components.every(b=>b.disabled),true);
 payload=dashPayload({state:'running',instanceType:'c8a.xlarge'},{flow:'running'},null,false);assert.equal(payload.components[0].components[0].disabled,true);assert.equal(payload.components[1].components[3].disabled,false);
 payload=dashPayload({state:'running',instanceType:'c8a.xlarge'},{flow:'idle'},null,false);assert.equal(payload.components[0].components[0].disabled,false);
 const b={type:3,id:'100000000000000123',application_id:app,guild_id:guild,channel_id:channel,token:'fake-test-interaction-token-1234',member:{user:{id:actor},permissions:String((1n<<10n)|(1n<<31n))},data:{component_type:2,custom_id:'limbus:v1:status'}};
 let reply=await h(req({...b,guild_id:'100000000000000099'}));assert.equal(JSON.parse(reply.body).type,4);assert.equal(jobs.length,0);
 reply=await h(req(b));assert.equal(JSON.parse(reply.body).type,5);assert.equal(jobs.length,1);await h(jobs.shift());assert.equal(jobs[0].kind,'dashboard-refresh');
 const panelId=table.get('dashboard#message').mid.S;
 const recent=(n)=>String((BigInt(Date.now()-1420070400000)<<22n)+BigInt(n));
 const add=(id,dest=channel)=>messages.set(id,{id,channel_id:dest,author:{id:actor},content:'old test message',pinned:false});
 add(recent(1));add(recent(2));add('100000000000000099');const other=recent(3),otherChannel='100000000000000080';add(other,otherChannel);
 let plan=await h({kind:'discord-cleanup-preview'});assert.equal(plan.ready,true);assert.equal(plan.count,3);assert.equal(plan.protected,panelId);assert.equal(messages.size,5);
 let invalid=await h({kind:'discord-cleanup-run',confirmation:'wrong'});assert.equal(invalid.ready,false);assert.equal(messages.size,5);
 const later=recent(4);add(later);
 let cleaned=await h({kind:'discord-cleanup-run',confirmation:plan.confirmation});assert.equal(cleaned.handled,3);assert.equal(cleaned.done,false);assert.equal(cleaned.remainingAtLeast,1);
 assert.equal(messages.has(panelId),true);assert.equal(messages.has(other),true);assert.equal(messages.has(later),true);
 plan=await h({kind:'discord-cleanup-preview'});assert.equal(plan.count,1);
 cleaned=await h({kind:'discord-cleanup-run',confirmation:plan.confirmation});assert.equal(cleaned.done,true);assert.equal(cleaned.handled,1);
 assert.equal(messages.has(panelId),true);assert.equal(messages.has(other),true);
 console.log('PASS: preview, wrong confirmation rejection, exact planned IDs only, bulk and individual deletes, panel and other channel preserved');
 // The dashboard verifies the log audience and sends notices through the router.
 const testId=n=>'1000000000000000'+String(n);
 const log=testId(90),parent=testId(92);
 channels.get(channel).parent_id=parent;
 channels.set(log,{id:log,guild_id:guild,type:0,parent_id:parent,permission_overwrites:overwrites});
 table.set('dashboard#channels',{id:{S:'dashboard#channels'},log:{S:log}});
 let verified=await h({kind:'verify-notifications'});assert.equal(verified.channelMatches,true);assert.equal(verified.log,true);
 await routeNotice('test log',false,true);await routeNotice('test alert',true,true);
 assert.deepEqual(noticeRequests.map(e=>[e.kind,e.instanceId,e.eventId.split(':')[0],e.content]),[
  ['report',env.HOST_INSTANCE,'notice','test log'],['report',env.HOST_INSTANCE,'alert','test alert'],
 ]);
 channels.get(log).permission_overwrites=[];verified=await h({kind:'verify-notifications'});assert.equal(verified.channelMatches,false);
 routerAccepts=false;
 await assert.rejects(()=>routeNotice('test denied',true,true));
 assert.equal(noticeDest.length,0);
 const {privateDesktopUrl}=c.module.exports.test;
 const example='http://test.example.ts.net:6082/vnc.html?autoconnect=1&resize=scale&reconnect=1';
 assert.equal(privateDesktopUrl(example),example);
 assert.equal(privateDesktopUrl('https://example.com:6082/vnc.html?autoconnect=1&resize=scale&reconnect=1'),null);
 console.log('PASS: log audience verification, router acknowledgement and private desktop URL');
 assert.equal(mutations,0);
 console.log('PASS: create/pin, same-message edit, delete-repair, bot mismatch, lock, button states, signed interaction routing, zero EC2/SSM mutation');
})().catch(e=>{console.error(e);process.exitCode=1});
