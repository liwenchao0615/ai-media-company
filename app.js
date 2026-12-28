'use strict'
/* The server owns all operations. Only relative paths are used for data requests. */
const $=q=>document.querySelector(q), all=q=>Array.from(document.querySelectorAll(q))
const dialog=$('#pop'), panel=$('#panel'), nav=$('#nav')
const pages={home:'运营总览',topics:'热点选题',edit:'创作审校',library:'作品库',post:'发布中心',ledger:'经营账本',activity:'运行记录',settings:'设置'}
const icons={
 home:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 topics:'M2 17l7-7 4 4 8-9m-7 0h7v7M3 21h18',
 edit:'M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-9M9 15l1-4 9-9 3 3-9 9-4 1z',
 library:'M5 3h14m-16 4h18v14H3zm7 4 5 3-5 3z',
 post:'M3 10 21 3 15 21 11 13zM11 13 21 3',
 ledger:'M4 5h16v16H4a1 1 0 0 1-1-1V5a2 2 0 0 1 2-2h12m4 9h-6a2 2 0 0 0 0 4h6z',
 activity:'M2 12h5l3-8 4 16 3-8h5',
 settings:'M3 6h4m4 0h10M3 12h11m4 0h3M3 18h5m4 0h9M7 4h4v4H7zm7 6h4v4h-4zm-6 6h4v4H8z',
 plus:'M12 5v14M5 12h14',chev:'m9 6 6 6-6 6',arrow:'M4 12h16m-6-6 6 6-6 6',up:'M7 17 18 6M8 6h10v10',
 refresh:'M4 3v6h6m10 12v-6h-6M4 9a8.5 8.5 0 0 1 16-1M20 15a8.5 8.5 0 0 1-16 1',
 close:'M5 5l14 14M19 5 5 19',play:'M7 4 20 12 7 20Z',pause:'M8 5v14M16 5v14',
 video:'M3 5h13v14H3zM16 10 22 6v12l-6-4z',
 calendar:'M4 5h16v16H4zM8 3v4m8-4v4M4 10h16',
 ai:'M10 4q0 8 8 8-8 0-8 9 0-9-8-9 8 0 8-8zM19 2v6m-3-3h6m-3 11v5m-2.5-2.5h5',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
 tick:'m4 12 5 5L20 6',warn:'M12 3 2 21h20ZM12 10v4m0 3v.1',
 info:'M12 21a9 9 0 1 0 0-18 9 9 0 1 0 0 18zM12 11v5m0-9v.5',
 search:'M10 17a7 7 0 1 0 0-14 7 7 0 1 0 0 14zm5-2 6 6',
 download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 scan:'M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M7 12h10',
 chip:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
 娱乐:'M3 9h18v11H3zm0 0-1-4 18-3 1 4zM6 4l3 4m5-5 3 4',
 体育:'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zm-7-3L19 5M5 5l14 14M2 11q11 0 11-9M11 22q0-11 11-11',
 科技:'m13 2-9 12h7l-1 8 10-13h-8z'
}
const ic=(key,size=17)=>'<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" fill="'+(key==='play'?'currentColor':'none')+'"><path d="'+(icons[key]||icons.info)+'"/></svg>'
const e=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]))
const safeId=id=>encodeURIComponent(id)
const file=(j,name)=>'/media/'+safeId(j.id)+'/'+name
const dl=(j,name,label)=>'<a class="download" href="'+file(j,name)+'" download>'+ic('download',14)+label+'</a>'
function link(name,url){
 try{const u=new URL(url);if(u.protocol==='https:'&&!u.username&&!u.password)return '<a class="ext" target="_blank" rel="noopener noreferrer" href="'+e(u.href)+'">'+e(name)+' '+ic('up',13)+'</a>'}catch{}
 return e(name)
}
const num=(n,blank='—')=>n==null||n===''||!Number.isFinite(+n)?blank:(+n).toLocaleString('zh-CN',{maximumFractionDigits:2})
const titleText=t=>e(t).replace(/J-cut\s*(?:与|和|\/)\s*L-cut|[JL]-cut/gi,'<span class="no-break">$&</span>')
const hourly=v=>v==null?'—':'<span class="no-break" title="'+e(v)+' 次/小时">'+num(Math.round(Number(v)))+'</span>'
const visualLabels={
 lens:'观察 · 放大镜',example:'案例 · 图形示例',compare:'比较 · 并排对照',summary:'总结 · 检查清单',
 cut_room:'室内场景',cut_coast:'海岸场景',cut_j:'声音先行 · J-cut',cut_l:'声音延续 · L-cut',cut_pair:'音画双轨切点对照',
 fps_camera:'手机拍摄界面',fps_samples:'每秒采集的画面数',fps_speech:'口播与麦克风',fps_motion:'篮球运动轨迹',fps_slow:'逐帧慢放时间轴',
 fg_intro:'两组投篮分布',fg_rate:'命中率对比',fg_two:'两分球得分',fg_three:'三分球得分',fg_compare:'得分条形图',
 score:'篮球比分牌',shoot:'出手投篮',possession:'球权变化',clock:'比赛倒计时',recap:'赛况回顾',
 clapper:'场记板',eyes:'视线方向',split:'分屏对照',together:'同框示意',endcut:'收尾剪辑',
 phone_screen:'手机屏幕',phone_album:'本地相册',phone_wifi:'网络连接',phone_apps:'应用切换',phone_recap:'排查清单',
 coin:'六元成本示例',income:'千次收益示例',chart:'三千次回本示例',zero:'收益未开通',formula:'回本计算公式'
}
const cash=(n,blank='待回传')=>n==null?blank:Number(n).toLocaleString('zh-CN',{style:'currency',currency:'CNY',minimumFractionDigits:2,maximumFractionDigits:4})
const pct=n=>n==null?'—':num(n)+'%'
const sum=(a,f=x=>x)=>a.reduce((s,v)=>s+(+f(v)||0),0)
const total=(a,f)=>a.length&&a.every(x=>f(x)!=null)?sum(a,f):null
const stamp=t=>t&&!isNaN(Date.parse(t))?new Date(t).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'—'
const day=t=>e(String(t||'').slice(0,10))
const btn=(txt,act,v='',cls='',icon='',blocked='')=>'<button type="button" class="'+cls+'" data-act="'+act+'" data-v="'+e(v)+'"'+(blocked?' disabled title="'+e(blocked)+'"':'')+'>'+(icon?ic(icon):'')+e(txt)+'</button>'
const submit=(txt,icon='tick')=>'<button class="primary" type="submit">'+ic(icon)+e(txt)+'</button>'
const more=(txt,act,v='')=>btn(txt,act,v,'link') 
const chip=(t,c='')=>'<span class="tag '+c+'">'+e(t)+'</span>'
const cats=['娱乐','体育','科技'],plats=['YouTube','TikTok','X']
const swatch=c=>'c'+cats.indexOf(c)
const category=c=>chip(c,swatch(c))
const insignia=c=>'<span class="insignia '+swatch(c)+'">'+ic(c,21)+'</span>'
const row=(l,r='')=>'<div class="between"><div>'+l+'</div><div class="actions">'+r+'</div></div>'
const cap=(t,r='',p='')=>'<div class="cap">'+row('<h2>'+e(t)+'</h2>'+(p?'<p>'+e(p)+'</p>':''),r)+'</div>'
const hint=(s,type='')=>'<div class="hint '+type+'">'+ic(type==='warn'?'warn':'info')+'<span>'+e(s)+'</span></div>'
const empty=(msg,opts='')=>'<div class="empty">'+ic('scan',29)+'<p>'+e(msg)+'</p>'+opts+'</div>'
function table(cols,rows,msg='当前筛选下没有记录'){
 return rows.length?'<div class="scroll"><table><thead><tr>'+cols.map(c=>'<th>'+e(c)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>':empty(msg)
}
function select(name,label,choices,value,blank=''){
 const opts=choices.map(opt=>Array.isArray(opt)?opt:[opt,opt])
 if(blank)opts.unshift(['',blank])
 return '<select name="'+e(name)+'" aria-label="'+e(label)+'">'+opts.map(([k,v])=>'<option value="'+e(k)+'"'+(String(k)===String(value)?' selected':'')+'>'+e(v)+'</option>').join('')+'</select>'
}
function input(name,label,val='',type='text',attr=''){
 return '<label>'+e(label)+'<input name="'+e(name)+'" type="'+type+'" value="'+e(val)+'" '+attr+'></label>'
}
const area=(name,label,value='',extra='')=>'<label>'+e(label)+'<textarea name="'+name+'" rows="3" '+extra+'>'+e(value)+'</textarea></label>'
const check=(name,label,on=false,req=false)=>'<label class="check"><input type="checkbox" name="'+name+'"'+(on?' checked':'')+(req?' required':'')+'>'+e(label)+'</label>'
const nf=(k,t,v,a='')=>input(k,t,v,'number','min="0" step="any" '+a)
const statusNames={draft:'待修订',review:'待审校',approved:'已核准',rendering:'渲染中',ready:'已成片',failed:'失败',blocked:'待修改',paused:'已暂停',planning:'选角度',rehearsal:'预演中',writing:'写稿中',checking:'检查中',queued:'排队中',rejected:'已退稿',uploaded:'已上传',published:'已公开',private:'私享',unknown:'待对账',pending:'等待回执',preview:'离线预演'}
const isBusy=j=>['planning','writing','rendering','checking','approved','queued','rehearsal'].includes(j.status)
const issue=j=>['failed','blocked','rejected','paused'].includes(j.status)
const badge=j=>chip(statusNames[j.status]||j.status||'待确认',j.ready?'good':issue(j)?'warn':isBusy(j)?'blue':'pending')
const sourceTag=j=>j.demo?chip('示例','gray'):''
const version=j=>'v'+num(j.revision)
// Keep the version visible at decision time, even if a background poll replaces S.
const versionAttrs=j=>' data-id="'+e(j.id)+'" data-rev="'+e(j.revision)+'"'
const conflictText='稿件版本已更新。本次更改未提交，请先复制需要保留的内容，再关闭窗口查看最新版本。'
function sameRevision(id,rev){
 const current=find(id)
 return !!current&&/^\d+$/.test(rev)&&Number.isSafeInteger(Number(rev))&&String(current.revision)===rev
}
const alias=c=>S.profiles.find(p=>p.category===c)?.name||c
const find=id=>S.jobs.find(j=>j.id===id)
const completed=()=>S.jobs.filter(x=>x.ready)
const recent=arr=>[...arr].sort((a,b)=>(Date.parse(b.updated||b.created||b.time)||0)-(Date.parse(a.updated||a.created||a.time)||0))
const usage=id=>S.usage.filter(x=>!id||x.uid===id)
const tokenCount=id=>sum(usage(id),x=>(+x.input||0)+(+x.output||0))
const blocking=()=>S.task?.busy?'请等待当前任务完成':''
let S=null, route='home', filters={}, selected='', platform='YouTube', editor=null, toastTimer, sending=false, timer, pending=null, refreshNeeded=false, recovering=false, lastVersion='', editDirty=false, lastRow=null
const tempPosts=new Map()
const weekdays=['周日','周一','周二','周三','周四','周五','周六']
function notice(msg,bad=false){
 const n=$('#notice')
 n.textContent=msg
 n.className='visible'+(bad?' error':'')
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>n.className='',bad?8000:3500)
}
function error(msg){
 if(dialog.open){
  const err=$('#pop-error')
  err.innerHTML=hint(msg,'warn')
  err.scrollIntoView({block:'nearest'})
 }else notice(msg,true)
}
function modal(title,html,wide=false){
 dialog.className=wide?'wide':''
 $('#dialog-content').innerHTML='<div class="modal-title"><h2 id="pop-title">'+titleText(title)+'</h2><button type="button" aria-label="关闭" class="icon" data-act="close">'+ic('close',20)+'</button></div><div class="modal-body"><div id="pop-error" role="alert"></div>'+html+'</div>'
 if(!dialog.open)dialog.showModal()
 editDirty=false
 dialog.scrollTop=0
}
function canClose(){return !editDirty||confirm('当前内容还没有保存，确定放弃修改？')}
dialog.addEventListener('cancel',ev=>{if(!canClose())ev.preventDefault()})
dialog.addEventListener('close',()=>{if(!dialog.open){$('#dialog-content').replaceChildren();editDirty=false;if(refreshNeeded)draw()}})
function normalize(d){
 d.jobs=recent(d.jobs||[]).map(x=>({...x,scenes:x.scenes||[],posts:x.posts||{},previews:x.previews||{},receipts:x.receipts||[],metrics:x.metrics||{},history:x.history||[],cost:x.cost||{},finance:x.finance||{},checks:x.checks||[],versions:x.versions||[]}))
 d.topics=d.topics||{};d.topics.rows=d.topics.rows||[]
 for(const k of ['profiles','logs','usage','advice','costKeys'])d[k]=d[k]||[]
 d.config=d.config||{};d.task=d.task||{}
 return d
}
async function api(op='',data){
 const res=await fetch(op?'/api/'+op:'/state',op?{method:'POST',headers:{'Content-Type':'application/json','X-Local':'studio'},body:JSON.stringify(data||{})}:{cache:'no-store'})
 const json=await res.json().catch(()=>null)
 if(!res.ok||!json||json.ok===false)throw Error(json?.error||'本地服务没有返回预期结果，请重读数据再试。')
 return json
}

function navTo(key,opts={}){
 if(!Object.hasOwn(pages,key))key='home'
 if(dialog.open&&!canClose())return
 if(dialog.open)dialog.close()
 route=key;filters={...opts}
 history.replaceState(null,'','#'+key);draw()
 window.scrollTo(0,0)
 const el=nav.querySelector('[aria-current]')
 if(el&&innerWidth<950)el.scrollIntoView({inline:'nearest',block:'nearest'})
}
window.addEventListener('hashchange',()=>{if(S)navTo(location.hash.slice(1))})
function taskBar(){
 $('#run').innerHTML=S.task.busy?'<div class="working"><span class="loader"></span>'+e(S.task.text||'正在处理任务')+'<span class="grow"></span>'+more('查看任务','go','activity')+'</div>':S.task.error?hint(S.task.error,'warn'):''
}
function draw(){
 if(!S)return
 refreshNeeded=false
 const d=new Date(S.time||Date.now())
 document.title=pages[route]+' · 一人片场'
 $('#title').textContent=pages[route]
 $('#date').innerHTML=ic('calendar',14)+e((d.getMonth()+1)+' 月 '+d.getDate()+' 日　'+weekdays[d.getDay()])
 const waiting=S.jobs.filter(x=>!x.ready&&(!isBusy(x)||issue(x))).length
 nav.innerHTML=Object.entries(pages).map(([k,v],i)=>([0,4,7].includes(i)?'<span class="group">'+({0:'创作空间',4:'运营管理',7:'偏好'})[i]+'</span>':'')+'<button type="button" data-act="go" data-v="'+k+'"'+(k===route?' aria-current="page"':'')+'>'+ic(k,19)+e(v)+(k==='edit'&&waiting?'<b>'+num(waiting)+'</b>':'')+'</button>').join('')
 $('#rail').innerHTML='<div class="device">'+ic('chip',18)+'<div><strong>'+(S.model?'本地模型就绪':'手动创作模式')+'</strong><small>'+e(S.engine||(S.model?'本地推理':'模型未安装'))+'</small></div></div><div class="dry">'+ic('lock',15)+'仅限本地预演</div>'
 $('#tools').innerHTML='<span class="device-tag"><i></i>本机工作台</span>'+btn('更新数据','reload','','outline','refresh')+btn('新建作品','new','','primary','plus')
 taskBar()
 panel.innerHTML=({home,topics,edit:queue,library,post:publish,ledger,activity,settings})[route]()
 if(route==='ledger')calc()
}
async function load(force=false){
 clearTimeout(timer)
 try{
  const data=normalize(await api()), old=S
  if(sending&&!force)return
  S=data;recovering=false
  const signature=JSON.stringify([S.task,S.logs[0],S.jobs.map(j=>[j.id,j.revision,j.status,j.updated]),S.topics.checked,S.model])
  const changed=signature!==lastVersion
  lastVersion=signature
  if(force||!old)draw()
  else if(changed){
   taskBar()
   if(dialog.open||['settings','post','ledger'].includes(route)||panel.querySelector('video')||panel.contains(document.activeElement))refreshNeeded=true
   else draw()
  }
  if(!S.task.busy&&pending){
   const p=pending; pending=null
   const j=find(p.id||S.task.result)
   if(S.task.error)notice(S.task.error,true)
   else if(j&&!dialog.open&&route===p.route){
    if(j.ready)player(j)
    else if(!isBusy(j))review(j)
   }else notice('任务已完成，数据已更新')
  }
 }catch(err){
  if(!S)panel.innerHTML=empty('无法连接本机服务，请确认工作台正在运行。',btn('重新连接','reload','','primary','refresh'))
  else if(!recovering||force)notice('读取数据失败，请检查本机服务。'+err.message,true)
  recovering=true
 }finally{
  clearTimeout(timer);timer=setTimeout(()=>load(),recovering?9000:S?.task.busy?1400:15000)
 }
}
async function send(op,data,msg='已保存',after){
 if(sending)return
 sending=true;clearTimeout(timer)
 document.body.classList.add('sending')
 try{
  const res=await api(op,data)
  editDirty=false
  if(dialog.open)dialog.close()
  await load(true)
  const j=find(res.id||data.id||(res.async_task&&S.task.result))
  if(res.async_task&&S.task.busy){pending={route,id:res.id||data.id};notice('任务已开始，可在运行记录查看进度')}
  else if(res.async_task&&S.task.error)notice(S.task.error,true)
  else if(after)after(res,j)
  else notice(msg)
 }catch(err){
  const conflict=data.id&&['save','approve','reject'].includes(op)&&/版本|revision/i.test(err.message)
  error(conflict?conflictText:err.message)
  clearTimeout(timer);timer=setTimeout(()=>load(),conflict?0:7000)
 }
 finally{document.body.classList.remove('sending');sending=false}
}
function stat(label,value,detail,icon,tone=''){
 return '<article class="stat '+tone+'"><div><span>'+e(label)+'</span><i>'+ic(icon,17)+'</i></div><strong>'+e(value)+'</strong><small>'+e(detail)+'</small></article>'
}
function demoControls(){
 return '<div class="actions">'+select('demoCat','示例方向',['科技','娱乐','体育'],'科技')+btn('一键试跑示例','demo','','invert','play',blocking())+'</div>'
}
function topHero(j){
 const art='<svg class="arcs" aria-hidden="true" viewBox="0 0 520 360" preserveAspectRatio="xMidYMid slice">'+Array.from({length:22},(_,i)=>'<ellipse cx="420" cy="190" rx="'+(130+i*8)+'" ry="'+(225+i*2)+'" fill="none" stroke="white" stroke-width=".7" transform="rotate('+(i*3-40)+' 390 180)"/>').join('')+'</svg>'
 let cover=j?'<button type="button" data-act="play" data-v="'+e(j.id)+'" class="poster" aria-label="播放最新作品"><img src="'+file(j,'cover.jpg')+'" alt=""><b>'+ic('play',20)+'</b></button>':'<div class="story-art" aria-hidden="true">'+[0,1,2].map(i=>'<i>'+ic(cats[i],54)+'</i>').join('')+'</div>'
 return '<section class="hero">'+art+'<div class="hero-copy"><small><i></i>'+(j?'最新成片'+(j.demo?'　/　示例':''):'本地工作台　/　初次使用')+'</small><h2>'+titleText(j?.title||'从第一条短片开始')+'</h2><p>'+(j?e(alias(j.category))+'　·　'+(j.info?.duration?num(j.info.duration)+' 秒':'竖屏视频')+'　·　'+stamp(j.updated||j.created):'选一个方向，用内置原创脚本制作视频、生成字幕，并完成三平台离线预演。')+'</p>'+(j?'<div class="actions">'+btn('播放成片','play',j.id,'invert','play')+btn('发布预演','post',j.id,'ghost','post')+'</div>':demoControls())+'</div>'+cover+'</section>'
}
function nextRow(j){
 return '<button class="line-job" type="button" data-act="'+(j.ready?'play':'review')+'" data-v="'+e(j.id)+'">'+insignia(j.category)+'<span><strong>'+e(j.title||'未命名')+'</strong><small>'+e(alias(j.category))+' · '+stamp(j.updated||j.created)+'</small></span>'+badge(j)+ic('chev',15)+'</button>'
}
function home(){
 const ready=completed(), focus=ready.find(j=>!j.demo)||ready[0]
 const drafts=S.jobs.filter(j=>!j.ready)
 const recorded=S.jobs.filter(j=>j.finance.cost!=null&&!j.demo)
 const lead=S.topics.rows.length
 const stats='<div class="stats">'+stat('候选选题',num(lead),S.topics.checked?'采集于 '+stamp(S.topics.checked):'按博主独立筛选','topics')+stat('已生成作品',num(ready.length),'含 '+ready.filter(j=>j.demo).length+' 条本地示例','library','mint')+stat('待完成任务',num(drafts.length),drafts.filter(issue).length+' 条需要处理','edit','amber')+stat('已登记成本',recorded.length?cash(sum(recorded,j=>j.finance.cost)):'待登记','CNY · 不含内置示例','ledger','iris')+'</div>'
 const brands='<div class="brand-grid">'+S.profiles.map(p=>{
  const group=S.jobs.filter(j=>j.category===p.category)
  return '<section class="card brand-card">'+row('<div class="actions">'+insignia(p.category)+'<div><h3>'+e(p.name)+'</h3><small>'+e(p.category)+' · '+e(p.audience)+'</small></div></div>',btn('选题','brand',p.category,'link','arrow'))+'<div class="totals">'+[['候选题',S.topics.rows.filter(x=>x.category===p.category).length],['待完成',group.filter(x=>!x.ready).length],['成片',group.filter(x=>x.ready).length]].map(([k,n])=>'<div><small>'+k+'</small><b>'+num(n)+'</b></div>').join('')+'</div></section>'
 }).join('')+'</div>'
 const tasks=(drafts.length?drafts:S.jobs).slice(0,3)
 const quick=tasks.length?tasks.map(nextRow).join(''):'<div class="quick">'+[['试跑内置示例','制作 MP4 和字幕','demo','video'],['刷新选题','读取公开频道','refresh','topics'],['新建分镜','从原创脚本开始','new','edit']].map(([a,b,op,i])=>'<button type="button" class="line-job" data-act="'+op+'"><i class="insignia">'+ic(i,20)+'</i><span><strong>'+a+'</strong><small>'+b+'</small></span>'+ic('chev')+'</button>').join('')+'</div>'
 return stats+'<div class="feature">'+topHero(focus)+'<section class="card taskbox">'+cap(!tasks.length?'快速开始':drafts.length?'进行中的任务':'最近任务',more('查看全部','go',drafts.length?'edit':'activity'))+quick+'</section></div>'+cap('创作者概览',more('管理设置','go','settings'))+brands+'<section class="card gap">'+cap('运行动态',more('运行记录','go','activity'))+logsTable(S.logs.slice(0,5))+'</section>'
}
function categoryFilter(){return select('category','博主',cats.map(c=>[c,alias(c)+' · '+c]),filters.category,'全部博主')}
function platformFilter(){return select('platform','平台',plats,filters.platform,'全部平台')}
const dateFilter=()=>'<input title="按作品创建日筛选" type="date" name="day" aria-label="作品创建日" value="'+e(filters.day)+'">'
const filtersBar=inner=>'<div class="filters">'+inner+more('清空筛选','reset')+'</div>'
const searchBox=()=>'<form data-form="search" class="find"><input name="query" aria-label="关键字" placeholder="搜索标题或来源" value="'+e(filters.query)+'"><button aria-label="搜索" type="submit">'+ic('search')+'</button></form>'
const match=q=>!filters.query||String(q).toLowerCase().includes(filters.query.toLowerCase())
const filtered=()=>S.jobs.filter(j=>(!filters.category||filters.category===j.category)&&(!filters.day||day(j.created)===filters.day)&&match(j.title+j.id+j.source))
function topics(){
 const key=filters.order||'score'
 const rows=S.topics.rows.filter(r=>(!filters.category||filters.category===r.category)&&(!filters.platform||filters.platform===r.platform)&&match(r.title+r.source))
 const val=r=>key==='published'?Date.parse(r.published):key==='views'?r.views??r.impressions??-1:r[key]??-Infinity
 rows.sort((a,b)=>val(b)-val(a))
 const main=cap('候选选题 · '+rows.length,btn('手动导入','lead','','','plus')+btn('刷新选题','refresh','','primary','refresh',blocking()),'最近采集　'+stamp(S.topics.checked))
 const bar=filtersBar(categoryFilter()+platformFilter()+select('order','排序',[['score','综合优先'],['published','最新发布'],['views','总热度'],['growth','近期增长'],['speed','平均速度']],key)+searchBox())
 const notes=hint('公开频道采样、授权账号与手动线索的覆盖范围不同。总热度显示来源平台的播放或曝光，近期增长需连续快照，横线表示数据不足。')+(S.topics.warnings||[]).map(t=>hint(t,'warn')).join('')
 const chapters='<div class="actions recommend"><span>给下一条找灵感</span>'+cats.map(c=>btn(alias(c),'recommend',c,'plain',c)).join('')+'</div>'
 const idx=rows.map((r,i)=>{
  const code=S.topics.rows.indexOf(r)
  const unit=r.views!=null?'播放':r.impressions!=null?'曝光':''
  return ['<small>'+String(i+1).padStart(2,'0')+'</small>',category(r.category),'<div class="topic">'+link(r.title,r.url)+'<small>'+e(r.platform)+' · '+e(r.source)+(r.platform==='YouTube'&&r.group!=='import'?' · 频道样本':'')+(r.cached?' · 缓存':'')+'</small><details><summary>入选依据</summary><p>'+e(r.reason||'未记录理由')+'</p><p>采集于 '+stamp(r.collected)+'</p></details></div>',stamp(r.published),num(r.views??r.impressions)+'<small>'+unit+'</small>',hourly(r.speed),hourly(r.growth),'<b class="score">'+num(r.score)+'</b>',btn('写稿','pick',code,'compact','edit')]
 })
 return '<section class="card">'+main+bar+notes+chapters+table(['#','方向','选题与来源','发布时间','总热度','平均 / 时','增长 / 时','评分','操作'],idx,'暂无符合条件的选题。可刷新公开频道或手动导入。')+'</section>'
}
function chooseTopic(r,reason=''){
 lastRow=r
 modal('选择创作方式','<form data-form="draft"><div class="actions">'+category(r.category)+chip(r.platform)+'</div><h3>'+link(r.title,r.url)+'</h3><p>'+e(reason||r.reason||'请先查阅原始内容并核对事实。')+'</p>'+area('angle','想从哪个角度切入？','', 'placeholder="例如，设计一个观众能重复的小实验" maxlength="150"')+area('evidence','已核对的事实（可选）','','maxlength="420" placeholder="提供已经核实的事实，供编辑和编剧参考。"')+area('rights','素材与授权（可选）','','maxlength="500" placeholder="写清素材来源和允许用途，可在审校时补充。"')+hint(S.model?'模型按线索生成待审稿。请自行核对事实、素材权利和数字。':'未检测到本地模型，仍可手写分镜。安装方法见设置。')+'<div class="actions">'+btn('手写分镜','manual','','','edit')+(S.model?submit('AI 写稿','ai'):btn('AI 写稿','noop','','primary','ai','本地模型未安装'))+'</div></form>')
}
function lead(){
 modal('导入选题','<form data-form="lead"><div class="duo">'+select('category','分类',cats,filters.category||'科技')+select('platform','来源平台',plats,filters.platform||'YouTube')+'</div>'+input('title','原始标题','','text','required maxlength="300"')+input('url','原始链接','','url','placeholder="https://" required pattern="https://.+"')+input('published','发布时间（本地时间）','','datetime-local','required')+nf('views','原始播放或曝光（未知留空）','')+submit('添加线索','plus')+'</form>')
}

function queue(){
 const items=filtered().filter(j=>!j.ready)
 return '<section class="card">'+cap('审校队列 · '+items.length,btn('去选题','go','topics','','topics')+btn('手写分镜','new','','primary','edit'))+filtersBar(categoryFilter()+dateFilter()+searchBox())+
 table(['稿件','状态','版本','最近更新','处理'],items.map(j=>['<div class="topic"><strong>'+e(j.title)+'</strong><small>'+e(alias(j.category))+' · '+e(j.id)+'</small>'+(j.error?'<p class="red">'+e(j.error)+'</p>':'')+'</div>',badge(j)+sourceTag(j),version(j),stamp(j.updated||j.created),'<div class="actions">'+btn('查看','review',j.id,'compact')+taskActions(j)+'</div>']),'没有待处理的稿件。可从选题开始，也可以新建原创作品。')+'</section><section class="card gap">'+cap('本地试跑',chip('不上传','good'))+'<p>使用内置、已编写的原创示例生成成片和平台预演，不调用付费模型。示例与运营作品分开核算。</p><div class="gap">'+demoControls()+'</div></section>'
}
function taskActions(j){
 if(j.allowCloud&&['paused','failed'].includes(j.status))return chip('请先核对云端费用','warn')
 if(j.status==='paused')return btn('恢复','resume',j.id,'compact','play',blocking())
 if(j.status==='failed'&&j.attempts>=3)return chip('重试已达上限','warn')
 if(j.status==='failed')return btn('重试','retry',j.id,'compact','refresh',blocking())
 if(isBusy(j))return btn('暂停','pause',j.id,'compact','pause')
 return ''
}
const meta=j=>'<div class="actions">'+category(j.category)+badge(j)+sourceTag(j)+'<small>'+e(j.id)+' · '+version(j)+' · '+num(j.tokens??tokenCount(j.id))+' Token</small></div>'
function evidence(j){
 const urls=[...new Set([j.source,...(j.references||[])].filter(Boolean))]
 return '<div class="evidence"><h3>事实依据</h3><p>'+e(j.evidence||'待补充')+'</p><div class="actions">'+urls.map((u,i)=>link('来源 '+(i+1),u)).join('')+'</div><h3>素材与授权</h3><p>'+e(j.rights||'待补充')+'</p></div>'
}
const sceneList=j=>'<ol class="scene-list">'+j.scenes.map((s,i)=>'<li><small>'+String(i+1).padStart(2,'0')+'</small><div><strong>'+e(s.headline)+' · '+e(s.highlight)+'</strong><p>'+e(s.text)+'</p>'+(s.visual?'<small>画面 · '+e(visualLabels[s.visual]||'分镜图示')+'</small>':'')+'</div></li>').join('')+'</ol>'
function audit(j){
 const versions=j.versions.map(x=>'<p><a href="/version/'+safeId(j.id)+'/'+safeId(x.revision)+'" target="_blank" rel="noopener noreferrer">v'+num(x.revision)+' · '+e(x.title)+' ↗</a>　'+e(x.note)+'</p>').join('')
 return (j.checks.length?'<details><summary>检查记录 · '+j.checks.length+'</summary>'+j.checks.map(x=>'<p>'+e(x)+'</p>').join('')+'</details>':'')+(versions?'<details><summary>版本历史 · '+j.versions.length+'</summary>'+versions+'</details>':'')
}
function review(j){
 if(j.ready)return player(j)
 const canEdit=['draft','review','blocked','failed'].includes(j.status)
 const canApprove=j.status==='review'&&j.scenes.length&&!j.checks.length
 const reasons=(j.error?hint(j.error,'warn'):'')+(j.note?hint(j.note):'')+(j.checks.length?hint(j.checks.join('，')+'。请修改后再送审。','warn'):'')
 const buttons=(canEdit?btn('修改分镜','edit',j.id,'','edit')+(['review','draft'].includes(j.status)?btn('退回修改','reject',j.id):''):'')+taskActions(j)
 const box=canApprove?'<form data-form="approve"'+versionAttrs(j)+' class="approval">'+check('facts','我已核实事实依据、旁白和字幕',false,true)+check('rights','我已确认素材有权使用，同意本地渲染和离线预演',false,true)+submit('审核通过并制片','video')+'</form>':''
 modal(j.title,meta(j)+reasons+sceneList(j)+evidence(j)+audit(j)+'<div class="actions" data-reviewed="'+e(j.revision)+'">'+buttons+'</div>'+box)
}
function reject(j){
 const ok=S.model&&j.topic&&Number(j.rewrites||0)<2
 modal('退回修改 · '+version(j),'<form data-form="reject"'+versionAttrs(j)+'><h3>'+e(j.title)+'</h3>'+area('note','请指出具体问题和修改方向','','required maxlength="400"')+(ok?check('rewrite','按退稿原因调用本地模型重写'):hint('自动重写需要本地模型和选题上下文，最多两次。退稿后仍可人工修订。'))+submit('确认退稿','edit')+'</form>')
}
function sceneBlock(s={}){
 return '<fieldset class="scene"><legend>镜头</legend><div class="duo">'+input('headline','短标题',s.headline,'text','maxlength="40" required')+input('highlight','画面重点',s.highlight,'text','maxlength="40" required')+'</div>'+area('text','中文旁白',s.text,'required maxlength="100"')+'<label>画面示意'+select('visual','画面示意',Object.entries(visualLabels),s.visual||'','按镜头顺序自动选择')+'</label></fieldset>'
}
function renumber(){all('.scene legend').forEach((x,i)=>x.textContent='镜头 '+String(i+1).padStart(2,'0'))}
function edit(j={}){
 editor=j
 const fresh=!j.id||j.ready
 const name=fresh?(j.ready?'基于成片新建作品':'新建作品'):'修改稿件 · '+version(j)
 const group=j.category||filters.category||'科技'
 const fields='<div class="duo"><label>博主'+(fresh?select('category','博主',cats.map(c=>[c,alias(c)+' · '+c]),group):'<input name="category" value="'+e(group)+'" readonly>')+'</label>'+input('title','作品标题',j.title,'text','maxlength="100" required')+'</div>'+input('source','证据来源链接',j.source,'url','pattern="https://.+" placeholder="https://…"')+area('evidence','事实依据与核查过程',j.evidence,'placeholder="列出核实过的事实和出处，说明假设部分。"')+area('rights','素材来源与授权范围',j.rights,'placeholder="说明素材由谁创作，是否获得使用许可。"')
 const parts=j.scenes?.length?j.scenes:['开场','解释','结尾'].map(headline=>({headline}))
 modal(name,'<form data-form="save"'+(fresh?'':versionAttrs(j))+'>'+fields+'<div id="scenes">'+parts.map(sceneBlock).join('')+'</div>'+row(btn('添加镜头','append','','compact','plus')+btn('移除末镜','remove','','compact'),submit('保存并送审'))+'</form>',true)
 renumber()
}
function library(){
 const a=filtered().filter(j=>j.ready)
 return cap('本地成片 · '+a.length,'','点击封面播放，查看字幕、授权依据和版本历史。')+filtersBar(categoryFilter()+dateFilter()+searchBox())+(a.length?'<div class="shelf">'+a.map(j=>'<article class="movie"><button class="cover" type="button" data-act="play" data-v="'+e(j.id)+'" aria-label="播放 '+e(j.title)+'"><img loading="lazy" src="'+file(j,'cover.jpg')+'" alt=""><span>'+ic('play',17)+'</span><small>'+(j.info?.duration?num(j.info.duration)+' 秒':'MP4')+'</small></button><div class="film"><div class="actions">'+category(j.category)+sourceTag(j)+'<small>'+version(j)+'</small></div><h3>'+titleText(j.title)+'</h3>'+row('<small>'+stamp(j.updated||j.created)+'</small>',more('预演','post',j.id))+'</div></article>').join('')+'</div>':'<section class="card">'+empty('还没有符合条件的成片。',btn('去创作审校','go','edit','','edit'))+'</section>')
}
const video=j=>'<video controls preload="metadata" playsinline poster="'+file(j,'cover.jpg')+'" src="'+file(j,'video.mp4')+'"></video>'
function player(j){
 modal(j.title,'<div class="view"><div>'+video(j)+'<div class="downloads">'+dl(j,'video.mp4','MP4')+dl(j,'captions.srt','字幕')+dl(j,'cover.jpg','封面')+dl(j,'job.json','分镜')+'</div></div><div class="flow">'+meta(j)+'<div class="actions">'+btn('发布预演','post',j.id,'primary','post')+btn('另建作品','edit',j.id,'','edit')+btn('查看账目','details',j.id,'','ledger')+'</div>'+sceneList(j)+evidence(j)+audit(j)+'</div></div>',true)
}
const postKey=()=>JSON.stringify([selected,platform])
function publish(){
 const arr=completed(),j=arr.find(x=>x.id===selected)||arr[0]
 if(!j)return '<section class="card">'+empty('请先完成审校并生成一条视频。',btn('查看稿件','go','edit','','edit'))+'</section>'
 selected=j.id
 const previews=Object.entries(j.previews)
 const txt=tempPosts.get(postKey())??j.posts[platform]??''
 const labels={YouTube:'私享上传',TikTok:'发往创作者收件箱',X:'公开帖子'}
 const summary=cap('离线发布预演',chip('无网络写入','good'))+select('video','选择作品',arr.map(x=>[x.id,(x.demo?'[示例] ':'')+x.title]),selected)
 const tabs='<div class="tabs" role="group" aria-label="发布平台">'+plats.map(p=>btn(p,'platform',p,platform===p?'chosen':'')).join('')+'</div>'
 const form='<form data-form="preview">'+area('caption','平台文案',txt,'required maxlength="2000"')+hint('本地检查文件与文案，计划目标为'+labels[platform]+'。仅记录模拟结果，不会发帖、上传或生成线上草稿。')+submit('离线预演','scan')+'</form>'
 const table1=table(['平台','模式','计划','文件大小','上次预演'],previews.map(([p,r])=>[e(p),chip(r.mode||'本机预演'),e(typeof r.plan==='object'?JSON.stringify(r.plan):r.plan||'—'),num(r.bytes/1048576)+' MB',stamp(r.time)]),'当前作品尚无预演记录。')
 const table2=table(['作品','平台','状态','时间'],S.jobs.flatMap(x=>x.receipts.map(r=>[e(x.title),e(r.platform),link(statusNames[r.status]||r.status,r.url),stamp(r.at)])),'暂无真实平台回执。预演成功不代表作品已发布。')
 return '<section class="card"><div class="view post-view"><div>'+video(j)+'</div><div class="flow">'+summary+meta(j)+tabs+form+'<small>线上发布未启用。若有结果不明的历史回执，请先到对应平台核对，避免重复提交。</small></div></div></section><section class="card gap">'+cap('这条作品的本地预演',dl(j,'posts.json','平台文案'))+table1+'</section><section class="card gap">'+cap('真实平台回执')+table2+'</section>'
}

const metricNames={impressions:'曝光',views:'播放',qualified:'有效播放',monetizable:'可变现播放',likes:'点赞',comments:'评论',shares:'分享',followers:'新增关注',completion:'完播率 %',revenue:'累计到账收入（元）'}
function allocationTargets(j){
 // An inbox upload, a private receipt or an uncertain submission is not a live channel.
 const observed=Object.entries(j.metrics).filter(([,m])=>Object.keys(metricNames).some(k=>m?.[k]!=null&&m[k]!=='' )).map(([p])=>p)
 const verified=j.receipts.filter(r=>r.public_verified===true).map(r=>r.platform)
 return [...new Set([...observed,...verified])]
}
function snapshotIncome(m,max){
 if(m.revenue==null)return '待回传'
 if(!Array.isArray(m.observed_fields)||!m.observed_fields.includes('revenue'))return cash(m.revenue)+'<small>沿用上次记录</small>'
 return cash(m.revenue)+'<div class="meter"><i style="width:'+Math.min(100,Math.max(0,100*m.revenue/max))+'%"></i></div>'
}
function scope(j,p){
 const targets=allocationTargets(j)
 if(!p)return {j,...j.finance}
 if(!targets.includes(p))return null
 const m=j.metrics[p]||{},cost=j.finance.cost==null?null:j.finance.cost/targets.length
 const profit=cost!=null&&m.revenue!=null?+m.revenue-cost:null
 return {j,cost,views:m.views,qualified:m.qualified,monetizable:m.monetizable,revenue:m.revenue,profit,roi:cost>0&&profit!=null?100*profit/cost:null,cpm:m.views>0&&cost!=null?1000*cost/m.views:null,breakEven:m.revenue>0&&m.qualified>0&&cost!=null?Math.ceil(cost*m.qualified/m.revenue):null}
}
function ledger(){
 const p=filters.platform,showDemo=filters.scope==='demo'
 const rows=filtered().filter(j=>!!j.demo===showDemo).map(j=>scope(j,p)).filter(Boolean)
 const cost=total(rows,r=>r.cost),rev=total(rows,r=>r.revenue),net=total(rows,r=>r.profit)
 const box=filtersBar(select('scope','作品范围',[['work','运营作品'],['demo','内置示例']],filters.scope||'work')+categoryFilter()+platformFilter()+dateFilter())
 const stats='<div class="stats">'+stat('制作成本',cash(cost,'待登记'),'登记 '+rows.filter(r=>r.cost!=null).length+' / '+rows.length+' 条','ledger')+stat('到账收入',cash(rev),'回传 '+rows.filter(r=>r.revenue!=null).length+' / '+rows.length+' 条','topics','mint')+stat('净利润',cash(net),'到账收入减制作成本','activity','amber')+stat('投资回报率',cost>0&&net!=null?pct(100*net/cost):'—','净利润 ÷ 制作成本','scan','iris')+'</div>'
 const intro=cap(showDemo?'示例账目':'运营账目',chip('人民币 · CNY'),'按作品创建日筛选，每个作品只计一次制作费。')+box
 const tab=table(['作品','播放 / 有效','可变现','成本','千次成本','收入','净利润','ROI','回本播放','管理'],rows.map(r=>['<div class="entry"><strong>'+e(r.j.title)+'</strong><small>'+e(alias(r.j.category))+' · '+day(r.j.created)+'</small></div>',num(r.views)+' / '+num(r.qualified),num(r.monetizable),cash(r.cost,'待登记'),cash(r.cpm,'—'),cash(r.revenue),cash(r.profit),pct(r.roi),num(r.breakEven),btn('明细','details',r.j.id,'compact')]),showDemo?'该筛选条件下无内置示例。':'没有符合条件的运营作品，内置示例可切换范围单独查看。')
 const history=recent(rows.flatMap(r=>r.j.history.filter(m=>!p||m.platform===p).map(m=>({...m,title:r.j.title})))).slice(0,40)
 const max=Math.max(1,...history.filter(m=>m.observed_fields?.includes('revenue')).map(m=>+m.revenue||0))
 const trend=table(['采集时间','作品 / 平台','曝光','累计播放','有效播放','可变现','完播率','累计收入'],history.map(m=>[stamp(m.observed_at||m.updated||m.time),'<div class="entry">'+e(m.title)+'<small>'+e(m.platform)+'</small></div>',num(m.impressions),num(m.views),num(m.qualified),num(m.monetizable),pct(m.completion),snapshotIncome(m,max)]),'暂无收入快照，真实数据回传后再对照趋势。')
 return intro+stats+'<section class="card gap">'+cap('逐条核算 · '+rows.length)+hint((showDemo?'本区仅看内置示例，未计入运营作品。':'未完整登记的汇总留空，空值不等于零。')+(p?'仅在已登记数值或已核实公开的平台间均摊制作费，属于分摊估算。单独的预演、私享、收件箱或待对账记录不参与分摊。':'各平台只使用最新累计值，快照之间不相加。'))+tab+'</section><section class="card gap">'+cap('收入趋势与表现快照',chip('最近 40 次','gray'))+trend+'</section><div class="duo panels gap"><section class="card">'+cap('回本试算',chip('假设 · 不入账','warn'))+'<div class="trio">'+nf('price','制作成本（元）',6)+nf('qualifiedCalc','有效播放（次）',4000)+nf('rpm','千次到手（元）',2)+'</div><div id="calc" aria-live="polite"></div><small>回本播放量 = 成本 ÷ 千次到手 × 1,000，向上取整。实际收益需以平台结算为准。</small></section><section class="card">'+cap('下一轮建议',chip('运营数据'))+(S.advice.length?S.advice.map(t=>'<p class="advice">'+e(t)+'</p>').join(''):empty('等到有可比较的运营样本后再调整选题。'))+'</section></div>'
}
function calc(){
 const nums=['price','qualifiedCalc','rpm'].map(k=>panel.querySelector('[name="'+k+'"]').value)
 if(nums.some(x=>x===''||+x<0)||!Number.isInteger(+nums[1])){$('#calc').textContent='请输入非负金额和整数播放量。';return}
 const [a,q,b]=nums.map(Number),rev=b*q/1000,net=rev-a
 $('#calc').innerHTML='<div class="formula">'+[['预计收入',cash(rev)],['预计净利润',cash(net)],['ROI',a?pct(100*net/a):'—'],['回本有效播放',a===0?'0 次':b?num(Math.ceil(a*1000/b))+' 次':'无法回本']].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('')+'</div>'
}
function details(j){
 const f=j.finance
 const info='<div class="formula">'+[['总成本',cash(f.cost,'待登记')],['到账收入',cash(f.revenue)],['净利润',cash(f.profit)],['ROI',pct(f.roi)]].map(([t,v])=>'<div><small>'+t+'</small><b>'+v+'</b></div>').join('')+'</div>'
 const rows=plats.map(p=>{const m=j.metrics[p]||{};return [link(p,m.url),num(m.impressions),num(m.views),num(m.qualified),num(m.monetizable),cash(m.revenue),stamp(m.updated),j.ready?btn('录入','metrics',p,'compact'):'待成片']})
 selected=j.id
 const keys=[...new Set([...S.costKeys,...Object.keys(j.cost)])]
 modal(j.title,meta(j)+info+cap('逐项成本',btn('登记成本','expense',j.id,'compact','ledger'))+'<div class="cost-lines">'+keys.map(k=>row(e(k),'<b>'+cash(j.cost[k],'—')+'</b>')).join('')+'</div>'+cap('平台累计数据')+table(['平台','曝光','播放','有效','可变现','收入','最近更新','操作'],rows)+hint('逐条明细显示全部平台，制作费按作品记一次。请只填真实已核对的累计数据。'),true)
}
function expense(j){
 modal('逐项成本 · '+j.title,'<form data-form="cost" data-id="'+e(j.id)+'">'+hint('按作品登记人民币金额，清空已登记项目会移除该项。云端推理按价表自动估算，已计入总额，请勿再次填入模型调用。')+'<div class="duo">'+S.costKeys.filter(k=>k!=='云端推理（价表估算）').map(k=>nf(k,k,j.cost[k]??'')).join('')+'</div>'+row(more('返回明细','details',j.id),submit('保存成本'))+'</form>')
}
function metrics(j,p){
 const m=j.metrics[p]||{}
 const fields=Object.entries(metricNames).map(([k,v])=>{
  const placeholder=m[k]==null?'尚未登记':'上次 '+m[k]
  return nf(k,v,'','placeholder="'+e(placeholder)+'" '+(k==='completion'?'max="100"':''))
 }).join('')
 const url=input('url','平台作品原始链接','','url','pattern="https://.+" placeholder="'+e(m.url||'https://…')+'"')
 modal(p+' · '+j.title,'<form data-form="metrics" data-id="'+e(j.id)+'"><input type="hidden" name="platform" value="'+e(p)+'">'+hint('请填写本次核对的累计值。灰字为历史参考，留空将保留旧值，不计为本次观测。若本次核对后数值未变，请重新填写。')+'<div class="duo">'+fields+'</div>'+url+row(more('返回明细','details',j.id),submit('保存快照'))+'</form>')
}
function changedCosts(form){
 const changed={}
 for(const input of form.querySelectorAll('input[type=number]')){
  const before=input.defaultValue,after=input.value
  if(before!==after&&(before===''||after===''||Number(before)!==Number(after)))changed[input.name]=after
 }
 return changed
}
function logsTable(logs){
 return table(['时间','责任角色','任务详情','关联作品','状态'],logs.map(l=>[stamp(l.time),'<b>'+e(l.role)+'</b>',e(l.text),find(l.uid)?more(l.uid,'review',l.uid):e(l.uid||'—'),chip(statusNames[l.flag]||l.flag,/异常|失败|failed|blocked/.test(l.flag)?'warn':'gray')]),'尚未执行任务。')
}
function activity(){
 const records=S.logs.filter(l=>(!filters.role||l.role===filters.role)&&match(l.uid+l.text))
 const usageRows=S.usage.filter(x=>match(x.uid+x.role+x.model))
 return '<section class="card">'+cap('协作记录 · '+records.length,btn('重新读取','reload','','refresh'))+filtersBar(select('role','角色',[...new Set(S.logs.map(x=>x.role))],filters.role,'全部角色')+searchBox())+logsTable(records)+'</section><section class="card gap">'+cap('模型调用明细',chip(num(sum(usageRows,x=>+x.input + +x.output))+' Token'))+table(['时间','模型','角色','作品','输入','输出'],usageRows.map(x=>[stamp(x.time),e(x.model),e(x.role),e(x.uid),num(x.input),num(x.output)]),'目前没有记录到模型消耗，内置脚本不需要调用模型。')+'</section>'
}
function settings(){
 const c=S.config
 const cards='<div class="brand-grid">'+S.profiles.map(p=>'<article class="card profile">'+row('<div class="actions">'+insignia(p.category)+'<h3>'+e(p.name)+'</h3></div>',category(p.category))+'<p>'+e(p.voice)+'</p><p>'+e(p.policy)+'</p><div class="rule"></div><small>'+e(p.timezone)+' · '+e(p.schedule)+' · 日预算 '+cash(p.budget)+'</small><small>'+e((p.targets||[]).join(' / '))+'</small></article>').join('')+'</div>'
 const cfg='<form data-form="config"><div class="trio">'+nf('daily','日预算（元）',c.daily,'required')+nf('per','单条预算（元）',c.per,'required')+input('tokens','每日 Token 上限',c.tokens,'number','required min="0" step="1"')+'</div>'+check('refresh','每小时刷新公开频道',c.refresh)+check('drafts','按博主排期生成待审草稿',c.drafts)+hint('已审稿自动合成。定时任务需要本机服务持续运行，自动写稿还需要本地模型。配置不会开启平台上传或授权。')+submit('保存设置')+'</form>'
 return cards+'<div class="duo panels gap"><section class="card">'+cap('预算与排期')+cfg+'</section><section class="card">'+cap('本地环境',chip(S.model?'模型就绪':'手写模式',S.model?'good':'gray'))+'<p>'+e(S.engine||'本地工作流')+'</p>'+(!S.model?hint('未检测到本地模型。按 README 安装模型后即可从选题生成初稿，当前仍可手写和试跑。'):'')+'<h3>发布权限</h3><p>工作台仅向本机服务发送请求，发布中心只做离线预演。真实平台需要单独的接入和审批流程。请勿把账号密钥填入文案、费用或任务说明。</p><h3>创作者配置</h3><p>编辑项目内的 profiles.json 可调整博主受众、时区、来源与排期。修改后重启本机服务。</p></section></div>'
}

function collect(form){
 const rows=Array.from(form.querySelectorAll('.scene')).map(fs=>Object.fromEntries(Array.from(fs.querySelectorAll('input,textarea,select')).filter(i=>i.value.trim()).map(i=>[i.name,i.value.trim()])))
 const job={scenes:rows}
 for(const k of ['title','category','source','evidence','rights'])job[k]=form.elements[k].value.trim()
 if(job.source===editor.source&&editor.references)job.references=editor.references
 return job
}
function openResult(res,j){if(j)review(j);else notice('操作已完成，请查看工作台。')}
document.addEventListener('submit',ev=>{
 ev.preventDefault()
 if(sending)return
 const form=ev.target,k=form.dataset.form,id=form.dataset.id
 const v=Object.fromEntries(new FormData(form))
 const values=Object.fromEntries(Object.entries(v).filter(([,x])=>x!==''))
 if(['save','approve','reject'].includes(k)&&(id||k!=='save')&&!sameRevision(id,form.dataset.rev))return error(conflictText)
 const viewed=id?{id,revision:Number(form.dataset.rev)}:{}
 switch(k){
  case 'search':filters.query=v.query.trim();return draw()
  case 'lead':v.published=new Date(v.published).toISOString();return send(k,v,'已导入')
  case 'draft':return send('ai',{url:lastRow.url,angle:v.angle,evidence:v.evidence,rights:v.rights},'',openResult)
  case 'save':return send(k,{...viewed,job:collect(form)},'',openResult)
  case 'approve':return send(k,{...viewed,confirm:true},'',openResult)
  case 'reject':return send(k,{...viewed,note:v.note.trim(),rewrite:!!v.rewrite},'',openResult)
  case 'preview':{
   const key=postKey()
   return send(k,{id:selected,platform,text:v.caption},'',res=>{tempPosts.delete(key);notice('离线预演通过 · '+num(res.bytes/1048576)+' MB · 未上传')})
  }
  case 'cost':{
   const changed=changedCosts(form)
   if(!Object.keys(changed).length)return error('没有成本变动，无需重复保存。')
   return send(k,{id,...changed},'',(_,j)=>details(j))
  }
  case 'metrics':
   if(!Object.keys(metricNames).some(key=>Object.hasOwn(values,key)))return error('请至少填入一项本次核对的数值。')
   return send(k,{id,...values},'',(_,j)=>details(j))
  case 'config':return send(k,{...v,refresh:!!v.refresh,drafts:!!v.drafts},'设置已更新')
 }
})
document.addEventListener('input',ev=>{
 const el=ev.target
 if(dialog.contains(el))editDirty=true
 if(el.name==='caption')tempPosts.set(postKey(),el.value)
 if(['price','qualifiedCalc','rpm'].includes(el.name))calc()
})
document.addEventListener('change',ev=>{
 const el=ev.target
 if(!panel.contains(el)||el.closest('form'))return
 if(el.name==='video')selected=el.value
 else if(['category','day','order','platform','role','scope'].includes(el.name))filters[el.name]=el.value
 else return
 draw()
})
document.addEventListener('click',async ev=>{
 const el=ev.target.closest('button[data-act]')
 if(!el||sending)return
 const a=el.dataset.act,v=el.dataset.v
 if(a==='reload')return load(true)
 if(!S)return
 const j=find(v)
 const reviewed=el.closest('[data-reviewed]')?.dataset.reviewed
 if(['edit','reject'].includes(a)&&reviewed!==undefined&&!sameRevision(v,reviewed))return error(conflictText)
 if(dialog.open&&editDirty&&['close','details'].includes(a)&&!canClose())return
 try{
  switch(a){
   case 'go':return navTo(v)
   case 'close':return dialog.close()
   case 'brand':return navTo('topics',{category:v})
   case 'reset':filters={};return draw()
   case 'demo':return send('demo',{category:$('[name="demoCat"]')?.value||'科技'},'',openResult)
   case 'refresh':return send(a,{},'选题已刷新')
   case 'new':return edit()
   case 'lead':return lead()
   case 'pick':return chooseTopic(S.topics.rows[+v])
   case 'manual':return edit({evidence:$('[name=evidence]').value,rights:$('[name=rights]').value,source:lastRow.url,title:lastRow.title.slice(0,100),category:lastRow.category})
   case 'recommend':{
    el.disabled=true
    try{const r=await api(a,{category:v});if(r.row)chooseTopic(r.row,r.reason);else notice(r.reason||'暂时没有合适的新选题。')}
    finally{el.disabled=false}return
   }
   case 'review':return review(j)
   case 'edit':return edit(j)
   case 'reject':return reject(j)
   case 'append':if(all('.scene').length>=10)return error('最多添加十个镜头。')
    $('#scenes').insertAdjacentHTML('beforeend',sceneBlock());editDirty=true;renumber();$('#scenes').lastElementChild.querySelector('input').focus();return
   case 'remove':if(all('.scene').length<=1)return error('请至少保留一个镜头。')
    $('#scenes').lastElementChild.remove();editDirty=true;return
   case 'retry':case 'resume':case 'pause':return send(a,{id:v},'任务已更新')
   case 'play':return player(j)
   case 'post':selected=v;return navTo('post')
   case 'platform':platform=v;return draw()
   case 'details':return details(j)
   case 'expense':return expense(j)
   case 'metrics':return metrics(find(selected),v)
  }
 }catch(err){error(err.message)}
})
if(Object.hasOwn(pages,location.hash.slice(1)))route=location.hash.slice(1)
load(true)
