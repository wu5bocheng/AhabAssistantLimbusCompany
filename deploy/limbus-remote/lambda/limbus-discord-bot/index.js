'use strict';

const crypto = require('node:crypto');
const DISCORD_ROOT = 'https://discord.com/api/v10';
const FLAGS_EPHEMERAL = 64;
const SPKI_ED25519 = Buffer.from('302a300506032b6570032100', 'hex');
const idPattern = /^\d{17,20}$/;
const tokenPattern = /^[A-Za-z0-9_.-]{20,300}$/;
const states = new Set(['pending', 'running', 'stopping', 'stopped', 'shutting-down', 'terminated']);
const ADMINISTRATOR = 1n << 3n;
const workflowTasks = new Map([
['xp','经验本'],['thread','纽本'],['pass-rewards','任务及通行证领奖'],
['mail-rewards','邮件领奖'],['lunacy','狂气换饼']
]);
const CONTROL_CHANNEL_PERMISSIONS = (1n << 10n) | (1n << 31n); // View Channel and Use Application Commands

const commands = [
{name:'host', description:'Check, start, or stop your Limbus EC2 host', type:1, options:[
{name:'action', description:'Host action', type:3, required:true,
choices:['status','start','stop'].map(x=>({name:x,value:x}))},
{name:'confirm', description:'Required to stop a running host', type:5}
]},
{name:'screen', description:'Open or close the private Linux desktop', type:1, options:[
{name:'action', description:'Screen action', type:3, required:true,
choices:['open','close','status'].map(x=>({name:x,value:x}))}
]}
];

function reply(type, content) {
const data = (type===4 || type===5) ? {flags:FLAGS_EPHEMERAL} : undefined;
if (type===4) Object.assign(data, {content,allowed_mentions:{parse:[]}});
return {statusCode:200,headers:{'content-type':'application/json'},body:JSON.stringify(data ? {type,data} : {type})};
}
const bad = (statusCode) => ({statusCode,body:''});
function canControl(member) {
const userId=member?.user?.id;
const permissions=member?.permissions;
if (typeof userId!=='string' || !idPattern.test(userId) ||
typeof permissions!=='string' || !/^\d{1,32}$/.test(permissions)) return false;
const effective=BigInt(permissions); // Discord includes channel overwrites in this signed field.
return (effective & ADMINISTRATOR)!==0n ||
(effective & CONTROL_CHANNEL_PERMISSIONS)===CONTROL_CHANNEL_PERMISSIONS;
}
function parseAction(body) {
const opts = new Map();
if (!Array.isArray(body.data?.options)) return null;
for (const o of body.data.options) {
if (!o || opts.has(o.name) || !['action','confirm'].includes(o.name)) return null;
if ((o.name==='action' && o.type!==3) || (o.name==='confirm' && o.type!==5)) return null;
opts.set(o.name,o.value);
}
const action=opts.get('action');
if (body.data.name==='host' && ['status','start','stop'].includes(action))
return {command:'host',action,confirm:opts.get('confirm')===true};
if (body.data.name==='screen' && ['open','close','status'].includes(action) && !opts.has('confirm'))
return {command:'screen',action};
return null;
}
function makeVerifier(publicKey) {
if (!/^[0-9a-f]{64}$/i.test(publicKey)) throw new Error('Invalid Discord public key');
const key = crypto.createPublicKey({key:Buffer.concat([SPKI_ED25519,Buffer.from(publicKey,'hex')]),format:'der',type:'spki'});
return (stamp, raw, signature) => /^[0-9a-f]{128}$/i.test(signature) &&
crypto.verify(null, Buffer.concat([Buffer.from(stamp),raw]), key, Buffer.from(signature,'hex'));
}
function controller(cfg, io) {
for (const key of ['appId','guildId','channelId']) if (!idPattern.test(cfg[key])) throw new Error(`Invalid ${key}`);
if (!/^i-[0-9a-f]{17}$/.test(cfg.instanceId)) throw new Error('Invalid instance ID');
const verify=makeVerifier(cfg.publicKey);
const now=()=>io.now?.() ?? Date.now();
const routed=linuxPanel(cfg,io,now);
function verifyRequest(ev) {
const h=Object.fromEntries(Object.entries(ev.headers??{}).map(([k,v])=>[k.toLowerCase(),v]));
const stamp=h['x-signature-timestamp'];
const signature=h['x-signature-ed25519'];
if (typeof ev.body!=='string' || ev.body.length>64000 || typeof stamp!=='string' ||
!/^\d{10}$/.test(stamp) || Math.abs(Math.floor(now()/1000)-Number(stamp))>300 || typeof signature!=='string') return {error:401};
const raw=Buffer.from(ev.body,ev.isBase64Encoded?'base64':'utf8');
if (!verify(stamp,raw,signature)) return {error:401};
let b; try { b=JSON.parse(raw); } catch {return {error:400};}
return {b,stamp,signature};
}
function canUseCommand(b) {
return b.application_id===cfg.appId && b.guild_id===cfg.guildId && b.channel_id===cfg.channelId && canControl(b.member);
}
async function inbound(ev) {
if (ev.requestContext?.http?.method!=='POST' || ev.rawPath!=='/interactions') return bad(404);
const {b,stamp,signature,error}=verifyRequest(ev);
if (error) return bad(error);
if (b?.type===1) return reply(1);
if (b?.type!==2 && b?.type!==3) return bad(400);
if (!canUseCommand(b))
return reply(4,'Use this command in the private control channel with permission to run application commands.');
if (!idPattern.test(b.id) || !tokenPattern.test(b.token)) return bad(400);
return routed.inbound(b,{body:ev.body,isBase64Encoded:ev.isBase64Encoded===true,
headers:{'x-signature-timestamp':stamp,'x-signature-ed25519':signature}});
}
async function runSigned(request) {
if (!request) return;
const {b,stamp,error}=verifyRequest(request);
if (error || !b || !canUseCommand(b)) return;
return routed.runSigned(b,stamp);
}
async function postWorkflowSummary(value, preview=false) {
const entry=aalcEvent(value, now());
if (!entry || !['starting','mirror-completed','task-ended','finished','needs-attention'].includes(entry.stage) || now()-entry.at*1000>24*60*60*1000)
return {accepted:false};
const {startedAt,task,atMs}=value;
const mirror=entry.stage==='mirror-completed';
if (mirror && (!Number.isSafeInteger(startedAt) || startedAt<1577836800 || startedAt>entry.at)) return {accepted:false};
const taskEnded=entry.stage==='task-ended';
if (taskEnded && (!workflowTasks.has(task) || !Number.isSafeInteger(atMs) || Math.floor(atMs/1000)!==entry.at)) return {accepted:false};
const message=workflowSummary(entry,value);
if (!message) return {accepted:false};
if (preview) return {accepted:true,preview:message};
const identity=mirror?`${startedAt}#${entry.runs}`:taskEnded?`${task}#${atMs}`:entry.at;
const key=`workflow#${entry.stage}#${identity}`;
if (!await io.claim(key)) return {accepted:true,duplicate:true};
try {
await io.recordProgress(entry);
await io.queueDashboard();
await routeNotice(message,entry.stage==='needs-attention',true,key,undefined,entry.at*1000);
} catch (error) {
await io.releaseSummary(key);
throw error;
}
return {accepted:true,delivered:true};
}
return async function handle(ev) {
if (ev.requestContext?.http) return inbound(ev);
if (ev.kind==='job') return runSigned(ev.request);
if (ev.kind==='dashboard-refresh') return io.refreshDashboard();
if (ev.kind==='discord-cleanup-preview') return cleanupDashboard(null);
if (ev.kind==='discord-cleanup-run' && typeof ev.confirmation==='string') return cleanupDashboard(ev.confirmation);
if (ev.kind==='verify-linux-admission') return routed.verifyAdmission();
if (ev.kind==='verify-notifications') return io.verifyNotifications();
if (ev.kind==='verify-linux-control') {
const host=await io.instance();
return {instanceId:cfg.instanceId,state:host.state,guest:host.state==='running'?await io.guest('status'):null};
}
if (ev.kind==='workflow-summary' && ev.instanceId===cfg.instanceId)
return postWorkflowSummary(ev.event,ev.preview===true);
if (ev.source==='aws.ec2' && ev['detail-type']==='EC2 Instance State-change Notification' && ev.detail?.['instance-id']===cfg.instanceId && states.has(ev.detail.state) && /^[0-9a-f-]{36}$/i.test(ev.id??'')) {
if (await io.claim('event#'+ev.id)) {
await io.queueDashboard();
}
await routeNotice(`Limbus Linux host is ${ev.detail.state}.`,ev.detail.state==='terminated',true,ev.id,ev.detail.state,Date.parse(ev.time));
return;
}
};
}

function aalcEvent(value, now) {
if (!value || !Number.isSafeInteger(value.at) || value.at<1577836800 || value.at*1000>now+120000) return null;
const runs=Number.isSafeInteger(value.runs) && value.runs>=1 && value.runs<=9999 ? value.runs : null;
const floor=Number.isSafeInteger(value.floor) && value.floor>=1 && value.floor<=99 ? value.floor : null;
const text=new Map([
['starting','开始运行'],
['mirror-floor',floor && `镜牢第 ${floor} 层`],
['mirror-completed',runs && `已完成 ${runs} 次镜牢`],
['task-ended',workflowTasks.get(value.task)],
['mirror-rewards','正在领取镜牢奖励'],
['daily-rewards','正在领取任务奖励'],
['finished','整轮任务完成'],
['needs-attention','日志停在截图或模拟器问题，可能需要人工检查']
]).get(value.stage);
return text ? {stage:value.stage,at:value.at,runs,floor,text} : null;
}

function workflowSummary(entry, value) {
if (entry.stage==='starting')
return `\u25b6\ufe0f **AALC 已开始｜Linux \u00b7 limbus-linux**\n开始时间：<t:${entry.at}:t>。用 \`/host action:status\` 查看进度。`;
if (entry.stage==='mirror-completed')
return `\u2705 **镜牢第 ${entry.runs} 次完成**\n完成时间：<t:${entry.at}:t>`;
if (entry.stage==='task-ended')
return `\ud83d\udccb **${entry.text}任务结束**\n结束时间：<t:${entry.at}:t>`;
if (entry.stage==='needs-attention') {
const reason=new Map([
['workflow-error','AALC 日志记录了脚本执行失败。'],
['network-retry','游戏的服务器错误弹窗反复重试，仍未恢复。'],
['capture','游戏截图连续失败，AALC 未能继续。'],
['device','模拟器或游戏连接持续失败，AALC 未能继续。'],
['silence','运行中已 10 分钟没有新日志，可能卡住或被暂停。'],
['no-progress','运行中已 30 分钟没有识别到新进度，可能卡住。']
]).get(value.reason);
if (!reason) return null;
const context=[`发现时间：<t:${entry.at}:t>`];
if (entry.floor) context.push(`最后识别到镜牢第 ${entry.floor} 层`);
if (entry.runs) context.push(`已完成 ${entry.runs} 次镜牢`);
if (Number.isSafeInteger(value.lastProgressAt) && value.lastProgressAt>=1577836800 && value.lastProgressAt<=entry.at)
context.push(`上次进度：<t:${value.lastProgressAt}:t>`);
return `\u26a0\ufe0f **AALC 可能需要处理｜Linux \u00b7 limbus-linux**\n${reason}\n${context.join(' \u00b7 ')}\n用 \`/host action:status\` 看状态，或用 \`/screen action:open\` 查看画面。`;
}
const {startedAt}=value;
const details=[`完成时间：<t:${entry.at}:t>`];
if (entry.runs) details.push(`已完成 ${entry.runs} 次镜牢`);
if (Number.isSafeInteger(startedAt) && startedAt>=entry.at-72*3600 && startedAt<=entry.at) {
const seconds=entry.at-startedAt;
const hours=Math.floor(seconds/3600), minutes=Math.floor((seconds%3600)/60);
details.push(`用时 ${hours?hours+' 小时 ':''}${minutes?minutes+' 分钟':hours?'':(seconds%60)+' 秒'}`.trim());
}
return `\u2705 **AALC 已完成｜Linux \u00b7 limbus-linux**\n${details.join(' \u00b7 ')}`;
}

function flowText(flow) {
return ({running:'app open',completed:'completed','needs-attention':'may need a check'})[flow]??'unknown';
}

module.exports={controller,commands,DISCORD_ROOT};
function stopConfirmationKey(id) { return 'choice#stop-v1#'+id; }

function privateDesktopUrl(value) {
try {
const u=new URL(value);
if (!['http:','https:'].includes(u.protocol)||!u.hostname.endsWith('.ts.net')||u.username||u.password||u.hash||u.pathname!=='/vnc.html'||u.port!=='6082') return null;
if(u.searchParams.get('autoconnect')!=='1'||u.searchParams.get('resize')!=='scale'||u.searchParams.get('reconnect')!=='1') return null;
return u.toString();
} catch { return null; }
}

function linuxPanel(cfg, io, now) {
const prefix = 'limbus:v1:';
// Private desktop URL is deployment configuration, not a repository constant.
const desktopUrl = privateDesktopUrl(cfg.desktopUrl);
const knownStates = {pending:'启动中', running:'运行中', stopping:'关机中', stopped:'已关机',
'shutting-down':'终止中', terminated:'已终止'};
const buttonActions = new Map([
['farm','farm'], ['daily','daily'], ['status','status'], ['desktop','open'], ['close','close'], ['power','power'], ['stop','stop-prompt']
]);
const button = (id, label, style) => ({type:2, custom_id:prefix+id, label, style});
const row = (...components) => ({type:1, components});
const message = (content, components, ephemeral=false, type=4) => ({
statusCode:200, headers:{'content-type':'application/json'},
body:JSON.stringify({type, data:{
content, components, allowed_mentions:{parse:[]}, ...(ephemeral?{flags:FLAGS_EPHEMERAL}:{})
}})
});

function panel(type=4) {
return message(
'**Limbus \u00b7 Linux 控制台**\n刷牢只在手动点选时开始。日常可定时或手动运行：1\u00d7 领取奖励、换体和合成模块。',
[row(button('farm','刷 10 次镜牢',1), button('daily','开机跑日常',1)),
row(button('status','查看状态',2), button('desktop','打开桌面',2), button('power','仅开机',2), button('stop','关机',4))],
false,type
);
}

function needsUpgrade(b) {
if (b.type!==3 || !Array.isArray(b.message?.components)) return false;
const ids=new Set(b.message.components.flatMap(
row=>Array.isArray(row?.components)?row.components.map(component=>component?.custom_id):[]
));
return ids.has(prefix+'farm') && ids.has(prefix+'status') && !ids.has(prefix+'daily');
}

function action(b) {
if (b.type===2) {
const a=parseAction(b);
if (!a) return null;
if (a.command==='screen') return {kind:a.action};
if (a.action==='start') return {kind:'panel'};
if (a.action==='stop') return {kind:'stop-prompt'};
return {kind:'status'};
}
if (b.type!==3 || b.data?.component_type!==2 || typeof b.data.custom_id!=='string' ||
!b.data.custom_id.startsWith(prefix)) return null;
const choice=b.data.custom_id.slice(prefix.length);
if (buttonActions.has(choice)) return {kind:buttonActions.get(choice)};
const stop=/^confirm-stop:(\d{17,20})$/.exec(choice);
return stop?{kind:'stop', confirmation:stop[1]}:null;
}

async function validStop(b, a) {
const confirmation=await io.readStop(a.confirmation);
return confirmation?.actor===b.member.user.id && Number.isSafeInteger(confirmation.expires) &&
confirmation.expires>Math.floor(now()/1000);
}

function failure(step, operation, error) {
const candidate = error?.name;
const type = typeof candidate==='string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(candidate) ? candidate : 'Error';
const status = error?.$metadata?.httpStatusCode;
const details = {step, operation, type, ...(Number.isInteger(status)?{status}:{})};
console.warn('LIMBUS_DISCORD_FAILURE',JSON.stringify(details));
return details;
}

async function inbound(b, request) {
let step='route', operation='unknown';
try {
const a=action(b);
if (!a) return reply(4,'这个入口已停用。用 /host action:start 打开新版面板。');
operation=a.kind;
if (a.kind==='panel') {
const link=await io.panelLink();
return link?reply(4,link):panel();
}
if (a.kind==='status' && needsUpgrade(b)) return panel(7);
if (a.kind==='stop-prompt') {
step='save-confirmation';
await io.saveStop(b.id,{actor:b.member.user.id,expires:Math.floor(now()/1000)+120});
return message('关机会中断正在运行的游戏或任务。需要继续时，请在两分钟内确认。',
[row(button('confirm-stop:'+b.id,'确认关机',4))],true);
}
if (a.kind==='stop') {
step='read-confirmation';
if (!await validStop(b,a)) return reply(4,'关机确认已失效或不属于你。');
}
step='enqueue';
await io.enqueue({kind:'job',request});
return reply(5);
} catch (error) {
failure(step,operation,error);
return reply(4,'控制器暂时没有受理，请重试。');
}
}

async function status(host) {
const shape=typeof host.instanceType==='string' && /^[a-z0-9]+\.[a-z0-9]+$/.test(host.instanceType)
? ' \u00b7 '+host.instanceType : '';
const title='**Linux**：'+knownStates[host.state]+shape;
if (host.state!=='running') return title;
try {
const d=await io.guest('status');
const flow={idle:'空闲',running:'正在执行',paused:'已暂停',completed:'本轮完成',
'needs-attention':'可能卡住',offline:'未就绪',stopped:'未运行'}[d.flow]??'未知';
const p=aalcEvent(d.progress,now());
const progress=p?'\n最后记录：'+p.text+
(p.runs && p.stage!=='mirror-completed'?' \u00b7 已完成 '+p.runs+' 次镜牢':'')+' \u00b7 <t:'+p.at+':R>':'';
return title+' \u00b7 AALC '+flow+' \u00b7 私有桌面'+(d.active===true?'已开放':'未开放')+progress;
} catch {
return title+' \u00b7 主机暂时未能返回 AALC 的状态。';
}
}

async function execute(a, id) {
const host=await io.instance();
if (!states.has(host.state)) throw new Error('Unknown EC2 state');
if (a.kind==='status') return status(host);
if (['power','daily','farm'].includes(a.kind) && host.state==='stopped' && !await io.reserveStart())
return '已有开机请求处理中，请等待状态更新。';
if (a.kind==='power' && host.state==='stopped') {
await io.startWorkflow('power',id);
return '已提交仅开机；不会自动开始任务。用「查看状态」确认机型和开机状态。';
}
if (a.kind==='stop' && host.state==='running') {
await io.stop();
return '已请求 Linux 正常关机。';
}
if (a.kind==='daily') {
if (host.state!=='stopped')
return 'Linux '+knownStates[host.state]+'。日常需要从关机启动；确认没有任务后，关机再点。';
await io.startWorkflow('daily',id);
return '已提交开机跑日常：1\u00d7 领取奖励、换体和合成模块，完成或达到 1 小时期限后关机。用「查看状态」确认进度。';
}
if (a.kind==='farm') {
if (host.state==='stopped') {
await io.startWorkflow('farm',id);
return '已提交开机并手动刷 10 次镜牢。用「查看状态」确认启动进度。';
}
if (host.state==='running') {
const d=await io.guest('farm');
return ({accepted:'AALC 已接收刷 10 次镜牢的请求。用「查看状态」看进度。',
busy:'AALC 已有任务在运行、暂停或启动；没有提交第二份任务。',
profile:'当前 AALC 设置不是单独刷 10 次镜牢。请在桌面切回刷牢设置后再试。',
unready:'AALC 尚未就绪。请稍后重试或打开桌面检查。',
uncertain:'未收到 AALC 的启动确认。请先点「查看状态」，避免重复提交。'})[d.result]??
'无法确认刷牢启动，请先查看状态。';
}
}
if ((a.kind==='open' || a.kind==='close') && host.state==='running') {
const d=await io.guest(a.kind);
if (a.kind==='close') return d.mode==='linux' && d.active===false
? '私有桌面入口已关闭；Linux 和 AALC 继续运行。' : '未能确认桌面入口已关闭。';
return desktopUrl && d.mode==='linux' && d.active===true && d.url===desktopUrl
? '[打开 Linux 桌面]('+desktopUrl+') \u00b7 设备需已连接 Tailscale。' : '私有桌面尚未就绪。';
}
return 'Linux '+knownStates[host.state]+'；无需或暂不能执行此操作。';
}

async function runSigned(b, stamp) {
if (!idPattern.test(b.id) || !tokenPattern.test(b.token) || now()>Number(stamp)*1000+300000) return;
const a=action(b);
if (!a || a.kind==='panel' || a.kind==='stop-prompt') return;
const response={id:b.id,token:b.token,appId:cfg.appId};
let content;
try {
if (!await io.claim('command#'+b.id)) return;
if (a.kind==='status' && b.type===3 && await io.panelLink()) {
content='已请求刷新常驻面板。';
} else if (a.kind==='stop' && (!await validStop(b,a) || !await io.claim('stop#'+a.confirmation))) {
content='关机确认已失效或已用过。';
} else {
content=await execute(a,b.id);
}
} catch (error) {
failure('work',a.kind,error);
content='未能确认操作成功。请先点「查看状态」，再决定是否重试。';
}
try { await io.answer(response,content); } finally { await io.queueDashboard(); }
}

async function verifyAdmission() {
const confirmation='probe-'+crypto.randomUUID();
const probes=[
['enqueue',()=>io.enqueue({kind:'linux-admission-check-noop'})],
['confirmation',async()=>{
const record={actor:cfg.appId,expires:Math.floor(now()/1000)+120};
await io.saveStop(confirmation,record);
const seen=await io.readStop(confirmation);
return seen?.actor===record.actor;
}]
];
return Object.fromEntries(await Promise.all(probes.map(async ([step,check])=>{
try {return [step,{passed:(await check())!==false}];}
catch (error) {return [step,{passed:false,...failure(step,'probe',error)}];}
})));
}
return {inbound,runSigned,verifyAdmission};
}
const {EC2Client, DescribeInstancesCommand, StopInstancesCommand} = require('@aws-sdk/client-ec2');
const {SSMClient, SendCommandCommand, GetCommandInvocationCommand, GetParameterCommand} = require('@aws-sdk/client-ssm');
const {DynamoDBClient, PutItemCommand, DeleteItemCommand, GetItemCommand} = require('@aws-sdk/client-dynamodb');
const {LambdaClient, InvokeCommand} = require('@aws-sdk/client-lambda');
const {setTimeout: wait} = require('node:timers/promises');

const env=process.env;
const sdk={region:env.AWS_REGION,maxAttempts:2};
const ec2=new EC2Client(sdk), ssm=new SSMClient(sdk), db=new DynamoDBClient(sdk), lambda=new LambdaClient({...sdk,maxAttempts:1});
const cfg={publicKey:env.DISCORD_PUBLIC_KEY,appId:env.DISCORD_APP_ID,guildId:env.DISCORD_GUILD_ID,
channelId:env.DISCORD_CHANNEL_ID,instanceId:env.HOST_INSTANCE,desktopUrl:env.LIMBUS_DESKTOP_URL};
const discordAgent=`DiscordBot (https://discord.com/developers/applications/${cfg.appId}, 1.0.0)`;

async function discord(url,method,content) {
let response;
try { response=await fetch(url,{method,redirect:'error',signal:AbortSignal.timeout(4500),headers:{'content-type':'application/json',
'user-agent':discordAgent},
body:JSON.stringify({content,allowed_mentions:{parse:[]}})}); }
catch { throw new Error('Discord connection failed'); }
try { if(!response.ok) throw new Error('Discord delivery failed'); }
finally { await response.body?.cancel(); }
}

const io={
async queueDashboard() {
try { await io.enqueue({kind:'dashboard-refresh'}); } catch { console.warn('DASHBOARD_QUEUE_FAILED'); }
},
async panelLink() {
try { const a=await dashGet('message'); return a?.pinned?.BOOL && idPattern.test(a.mid?.S)?'常驻面板：https://discord.com/channels/'+cfg.guildId+'/'+cfg.channelId+'/'+a.mid.S:null; } catch { return null; }
},
reserveStart() { return dashReserve('start',90); },
async recordProgress(entry) {
try { await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{id:{S:'dashboard#recent'},at:{N:String(entry.at)},text:{S:entry.text},runs:{N:String(entry.runs??0)}},ConditionExpression:'attribute_not_exists(id) OR #a <= :a',ExpressionAttributeNames:{'#a':'at'},ExpressionAttributeValues:{':a':{N:String(entry.at)}}})); } catch(e) { if(e.name!=='ConditionalCheckFailedException') console.warn('DASHBOARD_PROGRESS_FAILED'); }
},
refreshDashboard() { return reconcileDashboard(io); },
async enqueue(payload) {
const out=await lambda.send(new InvokeCommand({FunctionName:env.AWS_LAMBDA_FUNCTION_NAME,InvocationType:'Event',Payload:Buffer.from(JSON.stringify(payload))}),{abortSignal:AbortSignal.timeout(1200)});
if(out.StatusCode!==202) throw new Error('Command was not accepted');
},
async claim(key) {
try {
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{id:{S:key},expires:{N:String(Math.floor(Date.now()/1000)+7*86400)}},ConditionExpression:'attribute_not_exists(#id) OR #expires < :now',ExpressionAttributeNames:{'#id':'id','#expires':'expires'},ExpressionAttributeValues:{':now':{N:String(Math.floor(Date.now()/1000))}}}));
return true;
} catch(e) { if(e.name==='ConditionalCheckFailedException') return false; throw e; }
},
async saveStop(id,confirmation) {
try {
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{id:{S:stopConfirmationKey(id)},
expires:{N:String(confirmation.expires)},actor:{S:confirmation.actor}},
ConditionExpression:'attribute_not_exists(id)'}),{abortSignal:AbortSignal.timeout(1100)});
} catch(e) {if(e.name!=='ConditionalCheckFailedException') throw e;}
},
async readStop(id) {
const v=await db.send(new GetItemCommand({TableName:env.STATE_TABLE,Key:{id:{S:stopConfirmationKey(id)}},ConsistentRead:true}),
{abortSignal:AbortSignal.timeout(1100)});
return v.Item?{actor:v.Item.actor?.S,expires:Number(v.Item.expires?.N)}:null;
},
async releaseSummary(key) {
if (!/^workflow#(?:(?:starting|finished|needs-attention)#[0-9]{10}|mirror-completed#[0-9]{10}#[1-9][0-9]{0,3}|task-ended#(?:xp|thread|pass-rewards|mail-rewards|lunacy)#[0-9]{13})$/.test(key)) throw new Error('Invalid workflow summary key');
await db.send(new DeleteItemCommand({TableName:env.STATE_TABLE,Key:{id:{S:key}}}));
},
async instance() {
const instance=cfg.instanceId;
const out=await ec2.send(new DescribeInstancesCommand({InstanceIds:[instance]}));
const host=out.Reservations?.flatMap(r=>r.Instances??[]).find(i=>i.InstanceId===instance);
if(!host) throw new Error('Configured instance not found');
return {state:host.State.Name,instanceType:host.InstanceType,launchedAt:host.LaunchTime?.getTime()??Number.POSITIVE_INFINITY};
},
async startWorkflow(mode, id) {
if(!['daily','farm','power'].includes(mode) || !idPattern.test(id) || !/^arn:[a-z0-9-]+:states:[a-z0-9-]+:[0-9]{12}:stateMachine:[A-Za-z0-9_-]+$/.test(env.DAILY_WORKFLOW??''))
throw new Error('AALC workflow is not configured');
const {SFNClient,StartExecutionCommand}=require('@aws-sdk/client-sfn');
const sfn=new SFNClient(sdk);
await sfn.send(new StartExecutionCommand({stateMachineArn:env.DAILY_WORKFLOW,
name:'discord-'+mode+'-'+id,input:JSON.stringify({mode})}));
},
async stop() { await ec2.send(new StopInstancesCommand({InstanceIds:[cfg.instanceId],Force:false})); },
async guest(op) {
if(!['open','close','status','farm'].includes(op)) throw new Error('Unsupported guest operation');
const instance=cfg.instanceId, document=env.SCREEN_DOCUMENT;
const out=await ssm.send(new SendCommandCommand({InstanceIds:[instance],DocumentName:document,Parameters:{Operation:[op]},TimeoutSeconds:30,Comment:'Limbus private Discord controller: '+op}));
const target={CommandId:out.Command?.CommandId,InstanceId:instance};
for(let i=0;i<(op==='farm'?13:10);i++) {
try {
const r=await ssm.send(new GetCommandInvocationCommand(target));
if(r.Status==='Success') return JSON.parse(r.StandardOutputContent.trim());
if(!['Pending','InProgress','Delayed'].includes(r.Status)) throw new Error('Guest helper failed');
} catch(e) { if(e.name!=='InvocationDoesNotExist') throw e; }
await wait(1400);
}
throw new Error('Guest has not confirmed the operation');
},
answer(j,message) {
return discord(`${DISCORD_ROOT}/webhooks/${j.appId}/${j.token}/messages/@original`,'PATCH',message);
},
async verifyNotifications() {
return verifyNoticeDestinations();
}
};
module.exports.handler=controller(cfg,io);
const dashHeader='**Limbus \u00b7 Linux \u5e38\u9a7b\u63a7\u5236\u53f0**';
const dashKey=k=>({id:{S:'dashboard#'+k}});
async function dashGet(k) {
return (await db.send(new GetItemCommand({TableName:env.STATE_TABLE,Key:dashKey(k),ConsistentRead:true}))).Item;
}
async function dashReserve(k,seconds,owner=crypto.randomUUID()) {
const now=Math.floor(Date.now()/1000);
try {
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{...dashKey(k),owner:{S:owner},expires:{N:String(now+seconds)}},ConditionExpression:'attribute_not_exists(#id) OR #exp < :n',ExpressionAttributeNames:{'#id':'id','#exp':'expires'},ExpressionAttributeValues:{':n':{N:String(now)}}}));
return true;
} catch(e) { if(e.name==='ConditionalCheckFailedException') return false; throw e; }
}
async function dashRelease(owner) {
try { await db.send(new DeleteItemCommand({TableName:env.STATE_TABLE,Key:dashKey('lock'),ConditionExpression:'#owner = :o',ExpressionAttributeNames:{'#owner':'owner'},ExpressionAttributeValues:{':o':{S:owner}}})); }
catch(e) { if(e.name!=='ConditionalCheckFailedException') console.warn('DASHBOARD_LOCK_RELEASE_FAILED'); }
}
async function dashSave(mid,pinned) {
if(!idPattern.test(mid)) throw new Error('Invalid panel ID');
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{...dashKey('message'),mid:{S:mid},pinned:{BOOL:!!pinned}}}));
}
function dashPayload(host,d,recent,reserved,now=Date.now()) {
const state=host.state;
const ready=state==='running', off=state==='stopped', queued=off&&reserved;
const stateText={stopped:'⚫ 已关机',pending:'🟡 启动中',running:'🟢 运行中',stopping:'🟡 关机中','shutting-down':'🔴 终止中',terminated:'🔴 已终止'}[state]??'❔ 未知';
const flow={idle:'空闲',running:'正在执行',paused:'已暂停',completed:'本轮完成','needs-attention':'⚠️ 可能卡住',offline:'未就绪',stopped:'未运行'}[d?.flow]??'暂不可用';
const p=ready?aalcEvent(d?.progress,now):null;
const prev=recent?.text?.S, at=Number(recent?.at?.N);
const progress=p?p.text+(p.runs&&p.stage!=='mirror-completed'?' · 已完成 '+p.runs+' 次':'')+' · <t:'+p.at+':R>':prev&&Number.isSafeInteger(at)?'上次：'+prev+' · <t:'+at+':R>':'暂无';
const canFarm=(off&&!queued)||(ready&&['idle','completed','stopped'].includes(d?.flow));
const b=(id,label,style,disabled=false)=>({type:2,custom_id:'limbus:v1:'+id,label,style,disabled});
const row=(...components)=>({type:1,components});
return {content:dashHeader+'\n'+stateText+' · '+host.instanceType+(queued?' · 启动请求处理中':'')+'\nAALC：'+(ready?flow:'—')+'｜桌面：'+(ready&&d?.active===true?'已开放':'未开放')+'\n进度：'+progress+'\n更新：<t:'+Math.floor(now/1000)+':R>',
allowed_mentions:{parse:[]},components:[
row(b('farm','刷 10 次镜牢',1,!canFarm),b('daily','开机跑日常',1,!off||queued),b('power','仅开机',2,!off||queued)),
row(b('status','刷新状态',2),b('desktop','打开桌面',2,!ready),b('close','关闭桌面',2,!ready),b('stop','安全关机',4,!ready))
]};
}
async function botApi(token,path,method='GET',body,missing=false) {
const res=await fetch(DISCORD_ROOT+path,{method,redirect:'error',signal:AbortSignal.timeout(3500),headers:{Authorization:'Bot '+token,'content-type':'application/json','user-agent':discordAgent},...(body?{body:JSON.stringify(body)}:{})});
if(missing&&res.status===404){await res.body?.cancel();return null;}
if(!res.ok){await res.body?.cancel();const e=new Error('Discord API status '+res.status);e.name='DiscordHTTP'+res.status;throw e;}
return res.status===204?null:res.json();
}
async function reconcileDashboard(io) {
const owner=crypto.randomUUID();
if(!await dashReserve('lock',60,owner)) return {busy:true};
let step='token';
try {
const param=await ssm.send(new GetParameterCommand({Name:env.BOT_TOKEN_PARAMETER,WithDecryption:true}));
const token=param.Parameter?.Value;
if(!token||param.Parameter?.Type!=='SecureString') throw new Error('Token must be SecureString');
const api=(...a)=>botApi(token,...a), ch='/channels/'+cfg.channelId;
step='verify';
const [bot,channel,host,recent,start,record]=await Promise.all([api('/users/@me'),api(ch),io.instance(),dashGet('recent'),dashGet('start'),dashGet('message')]);
if(bot.id!==cfg.appId||!bot.bot||channel.guild_id!==cfg.guildId||channel.id!==cfg.channelId) throw new Error('Discord identity or channel mismatch');
step='status';let guest=null;
if(host.state==='running') {try{guest=await io.guest('status');}catch{}}
const payload=dashPayload(host,guest,recent,Number(start?.expires?.N)>Math.floor(Date.now()/1000));
const own=m=>m?.author?.id===bot.id&&m.channel_id===cfg.channelId&&m.content?.startsWith(dashHeader)&&idPattern.test(m.id);
step='locate';
let m=idPattern.test(record?.mid?.S??'')?await api(ch+'/messages/'+record.mid.S,'GET',undefined,true):null;
if(m&&!own(m)) throw new Error('Dashboard pointer mismatch');
if(!m) {
const pins=await api(ch+'/messages/pins?limit=50');
m=pins.items?.map(x=>x.message).find(own);
if(!m) m=(await api(ch+'/messages?limit=50')).find(own);
}
step='write';
if(m) {
m=await api(ch+'/messages/'+m.id,'PATCH',payload);
} else {
m=await api(ch+'/messages','POST',{...payload,nonce:'limbus-dashboard-v1',enforce_nonce:true,flags:4096});
}
if(!own(m)) throw new Error('Unexpected dashboard message');
await dashSave(m.id,m.pinned);
step='pin';
if(!m.pinned) await api(ch+'/messages/pins/'+m.id,'PUT');
await dashSave(m.id,true);
console.log('DASHBOARD_READY',JSON.stringify({messageId:m.id,state:host.state}));
return {ready:true,messageId:m.id};
} catch(e) {
console.warn('DASHBOARD_FAILED',JSON.stringify({step,type:/^[A-Za-z0-9]+$/.test(e.name)?e.name:'Error'}));
return {ready:false,step};
} finally { await dashRelease(owner); }
}
async function splitApi() {
const p=await ssm.send(new GetParameterCommand({Name:env.BOT_TOKEN_PARAMETER,WithDecryption:true}));
if(p.Parameter?.Type!=='SecureString'||!p.Parameter.Value)throw Error('Invalid bot token');
const api=(...a)=>botApi(p.Parameter.Value,...a);
if((await api('/users/@me')).id!==cfg.appId)throw Error('Bot identity mismatch');
return api;
}
const acl=c=>JSON.stringify((c.permission_overwrites??[]).map(({id,type,allow,deny})=>({id,type:Number(type),allow:String(allow),deny:String(deny)})).sort((a,b)=>a.id.localeCompare(b.id)));
// Verify all destinations against the dashboard's effective audience before posting.
async function noticeDestination(api,id) {
if(!idPattern.test(id??'')||id===cfg.channelId)throw Error('Notice destination unavailable');
const path='/channels/'+id;
const [c,src]=await Promise.all([api(path),api('/channels/'+cfg.channelId)]);
const audience=x=>acl({...x,permission_overwrites:(x.permission_overwrites??[]).filter(o=>!(o.id===cfg.appId&&Number(o.type)===1))});
if(c.id!==id||c.guild_id!==cfg.guildId||c.type!==0||src.guild_id!==cfg.guildId||src.type!==0||c.parent_id!==src.parent_id||audience(c)!==audience(src))throw Error('Notice channel mismatch');
return path;
}
async function verifyNoticeDestinations() {
try {
const split=await dashGet('channels');
const log=split?.log?.S;
if(!idPattern.test(log??''))return {configured:false,channelMatches:false,log:false,alert:false};
const api=await splitApi();
await noticeDestination(api,log);
return {configured:true,channelMatches:true,log:true,alert:true};
} catch { return {configured:false,channelMatches:false,log:false,alert:false}; }
}
async function routeNotice(message,important,required=false,identity='',state,at=Date.now()) {
try{
const eventId=(important?'alert:':'notice:')+crypto.createHash('sha256').update(identity||message).digest('hex');
const result=await lambda.send(new InvokeCommand({FunctionName:env.LOG_ROUTER_FUNCTION,InvocationType:'RequestResponse',Payload:Buffer.from(JSON.stringify({kind:'report',instanceId:cfg.instanceId,eventId,content:message,state,at}))}));
const ack=JSON.parse(Buffer.from(result.Payload).toString());
if(result.FunctionError||!ack.delivered||!ack.ready)throw Error('Notice delivery deferred');
}catch(e){
console.warn('SESSION_NOTICE_FAILED',JSON.stringify({important,type:e.name}));
if(required)throw Error('Notice delivery deferred');
}
}
async function cleanupDashboard(confirm) {
const owner=crypto.randomUUID();
if(!await dashReserve('lock',60,owner))return {busy:true};
let step='verify',handled=0;
try {
const api=await splitApi(),ch='/channels/'+cfg.channelId,base=ch+'/messages';
const [channel,record]=await Promise.all([api(ch),dashGet('message')]);
const mid=record?.mid?.S;
if(channel.id!==cfg.channelId||channel.guild_id!==cfg.guildId||channel.type!==0||!idPattern.test(mid??'')||record.pinned?.BOOL!==true)throw Error('Dashboard unavailable');
step='verify-panel';
const panel=await api(base+'/'+mid);
if(panel.id!==mid||panel.channel_id!==cfg.channelId||panel.author?.id!==cfg.appId||!panel.pinned||!panel.content?.startsWith(dashHeader))throw Error('Protected dashboard verification failed');
if(!confirm){
step='preview';let ids=[],before='';
for(let i=0;i<5;i++){
const page=await api(base+'?limit=100'+(before?'&before='+before:''));
if(!Array.isArray(page)||page.some(m=>!idPattern.test(m.id)||m.channel_id!==cfg.channelId))throw Error('Message list mismatch');
ids.push(...page.filter(m=>m.id!==mid).map(m=>m.id));
if(page.length<100)break;before=page.at(-1).id;
}
ids=[...new Set(ids)];
const nonce=crypto.randomUUID();
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{...dashKey('cleanup-plan'),mid:{S:mid},nonce:{S:nonce},ids:{S:JSON.stringify(ids)},expires:{N:String(Math.floor(Date.now()/1000)+600)}}}));
return {ready:true,preview:true,protected:mid,count:ids.length,confirmation:nonce};
}
step='plan';
const plan=await dashGet('cleanup-plan'),ids=JSON.parse(plan?.ids?.S??'[]');
if(plan?.nonce?.S!==confirm||plan?.mid?.S!==mid||Number(plan?.expires?.N)<=Math.floor(Date.now()/1000)||!Array.isArray(ids)||ids.some(id=>!idPattern.test(id)||id===mid)||new Set(ids).size!==ids.length||ids.length>500)throw Error('Cleanup plan invalid or expired');
const recent=id=>Number((BigInt(id)>>22n)+1420070400000n)>Date.now()-13.9*86400000;
const young=ids.filter(recent).slice(0,400),old=ids.filter(id=>!recent(id)).slice(0,6);
step='delete';
for(let i=0;i<young.length;i+=100){
const batch=young.slice(i,i+100);
if(batch.length===1)await api(base+'/'+batch[0],'DELETE',undefined,true);
else await api(base+'/bulk-delete','POST',{messages:batch});
handled+=batch.length;
}
for(const id of old){await api(base+'/'+id,'DELETE',undefined,true);handled++;}
await db.send(new PutItemCommand({TableName:env.STATE_TABLE,Item:{...dashKey('cleanup-plan'),expires:{N:'0'}}}));
step='verify-after';
const [left,saved]=await Promise.all([api(base+'?limit=100'),api(base+'/'+mid)]);
if(saved.id!==mid||!saved.pinned||saved.author?.id!==cfg.appId||!saved.content?.startsWith(dashHeader))throw Error('Dashboard after cleanup mismatch');
const remaining=left.filter(m=>m.id!==mid).length;
console.log('CLEANUP_RESULT',JSON.stringify({handled,remaining,protected:mid}));
return {ready:true,handled,remainingAtLeast:remaining,done:remaining===0&&left.some(m=>m.id===mid),protected:mid};
}catch(e){console.warn('CLEANUP_FAILED',JSON.stringify({step,handled,type:/^[A-Za-z0-9]+$/.test(e.name)?e.name:'Error'}));return {ready:false,step,handled};}
finally{await dashRelease(owner);}
}
