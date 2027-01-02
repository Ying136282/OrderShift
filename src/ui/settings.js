// OrderShift 设置面板逻辑（v0.4.0 · 服务册第六册+服务钥托管口随 v0.4 落）
// 纪律：API Key 零明文零日志——前端不落 localStorage，走 Tauri 桥（凭据管理器/DPAPI）
(function(){
'use strict';
var $ = function(id){ return document.getElementById(id); };

/* ---------- 册导航 ---------- */
var navs = document.querySelectorAll('.navitem');
navs.forEach(function(n){
  n.addEventListener('click', function(){
    navs.forEach(function(m){ m.classList.remove('on'); });
    n.classList.add('on');
    document.querySelectorAll('.book').forEach(function(b){ b.classList.remove('on'); });
    $('book-' + n.dataset.book).classList.add('on');
  });
});

/* ---------- Tauri 桥 ---------- */
function hasTauri(){ return !!(window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke); }
function invoke(cmd, args){
  if (!hasTauri()) return Promise.reject(new Error('NOTAURI'));
  return window.__TAURI__.core.invoke(cmd, args);
}
function setStatus(el, cls, txt){ el.className = 'status ' + cls; el.textContent = txt; }

/* ---------- ① LLM 册 ---------- */
var MODEL_PRESET = { openai:['gpt-4o-mini','gpt-4o','custom'], anthropic:['claude-sonnet-4-20250514','custom'], ollama:['llama3','custom'] };
var provRadios = document.getElementsByName('llmprov');
function currentProv(){ for (var i=0;i<provRadios.length;i++){ if (provRadios[i].checked) return provRadios[i].value; } return 'openai'; }
function refreshModels(){
  var prov = currentProv();
  var list = MODEL_PRESET[prov] || [];
  var sel = $('llmModel');
  sel.innerHTML = '';
  list.forEach(function(m){
    var o = document.createElement('option');
    o.value = m; o.textContent = m === 'custom' ? '自定义…' : m;
    sel.appendChild(o);
  });
  toggleCustom();
}
function toggleCustom(){
  var custom = $('llmModel').value === 'custom';
  $('llmModelCustom').style.display = custom ? 'block' : 'none';
  $('customModelLabel').style.display = custom ? 'block' : 'none';
}
provRadios.forEach(function(r){ r.addEventListener('change', refreshModels); });
$('llmModel').addEventListener('change', toggleCustom);

function loadLlm(){
  try {
    var cfg = JSON.parse(localStorage.getItem('os_llm') || '{}');
    if (cfg.prov) { var r = document.querySelector('input[name=llmprov][value=' + cfg.prov + ']'); if (r) r.checked = true; }
    refreshModels();
    if (cfg.base) $('llmBase').value = cfg.base;
    if (cfg.model) { var o = Array.prototype.find.call($('llmModel').options, function(x){ return x.value === cfg.model; }); if (o) $('llmModel').value = cfg.model; toggleCustom(); }
    if (cfg.modelCustom) $('llmModelCustom').value = cfg.modelCustom;
    $('keyMask').textContent = cfg.keyTail ? '已设置（尾四位 ' + cfg.keyTail + '）' : '未设置';
  } catch(e){}
}
loadLlm();

$('btnSaveLlm').addEventListener('click', function(){
  var st = $('llmStatus');
  var keyVal = $('llmKey').value.trim();
  var cfg = {
    prov: currentProv(),
    base: $('llmBase').value.trim(),
    model: $('llmModel').value === 'custom' ? ($('llmModelCustom').value.trim() || 'custom') : $('llmModel').value,
    keyTail: ''
  };
  if (!cfg.base) { setStatus(st,'err','✗ 请填接口地址'); return; }
  var finish = function(tail){
    cfg.keyTail = tail;
    localStorage.setItem('os_llm', JSON.stringify(cfg));
    $('keyMask').textContent = tail ? '已设置（尾四位 ' + tail + '）' : '未设置';
    $('llmKey').value = '';
    setStatus(st,'ok','✓ 已保存（Key 加密存放）');
  };
  if (keyVal) {
    if (!hasTauri()) { setStatus(st,'err','✗ 需在应用内保存 Key（浏览器页不托管密钥）'); return; }
    invoke('save_api_key', { key: keyVal, prov: cfg.prov })
      .then(function(tail){ finish(String(tail)); })
      .catch(function(e){ setStatus(st,'err','✗ Key 保存失败：' + e); });
  } else {
    var old = JSON.parse(localStorage.getItem('os_llm') || '{}');
    finish(old.keyTail || '');
  }
});

$('btnTestLlm').addEventListener('click', function(){
  var st = $('llmStatus');
  if (!hasTauri()) { setStatus(st,'err','✗ 需在应用内测试（浏览器页无安全桥）'); return; }
  setStatus(st,'wait','⟳ 连接测试中…');
  var cfg = JSON.parse(localStorage.getItem('os_llm') || '{}');
  invoke('test_llm', { prov: cfg.prov || currentProv(), base: $('llmBase').value.trim(), model: $('llmModel').value === 'custom' ? $('llmModelCustom').value.trim() : $('llmModel').value })
    .then(function(r){ setStatus(st,'ok','✓ ' + r); })
    .catch(function(e){ setStatus(st,'err','✗ ' + e); });
});

/* 拉取模型列表（家主口谕追加·G-ref-01 记档）：填 Key 后可拉取，双击下拉选模型 */
$('btnFetchModels').addEventListener('click', function(){
  var st = $('fmStatus');
  if (!hasTauri()) { setStatus(st,'err','✗ 需在应用内拉取'); return; }
  var cfg = JSON.parse(localStorage.getItem('os_llm') || '{}');
  if (!cfg.keyTail && !$('llmKey').value.trim()) { setStatus(st,'err','✗ 请先保存 API Key 再拉取'); return; }
  setStatus(st,'wait','⟳ 拉取中…');
  invoke('list_models', { prov: cfg.prov || currentProv(), base: $('llmBase').value.trim() })
    .then(function(names){
      var sel = $('llmModel');
      sel.innerHTML = '';
      names.forEach(function(m){
        var o = document.createElement('option');
        o.value = m; o.textContent = m;
        sel.appendChild(o);
      });
      var oc = document.createElement('option');
      oc.value = 'custom'; oc.textContent = '自定义…';
      sel.appendChild(oc);
      toggleCustom();
      setStatus(st,'ok','✓ 已拉取 ' + names.length + ' 个模型');
    })
    .catch(function(e){ setStatus(st,'err','✗ ' + e); });
});

/* ---------- ② 身份册 ---------- */
function bindSimple(bookId, lsKey, btnId, stId, fields){
  try { var saved = JSON.parse(localStorage.getItem(lsKey) || '{}');
    fields.forEach(function(f){ if (saved[f]) $(f).value = saved[f]; });
  } catch(e){}
  $(btnId).addEventListener('click', function(){
    var obj = {};
    fields.forEach(function(f){ obj[f] = $(f).value.trim(); });
    localStorage.setItem(lsKey, JSON.stringify(obj));
    setStatus($(stId),'ok','✓ 已保存');
    setTimeout(function(){ setStatus($(stId),'',''); }, 2000);
  });
}
bindSimple('book-identity','os_identity','btnSaveIdentity','idStatus',['ownerName','worldName']);

/* ---------- ③ 外观册 ---------- */
try { var ap = JSON.parse(localStorage.getItem('os_appearance') || '{}');
  if (ap.theme) { var t = document.querySelector('input[name=theme][value=' + ap.theme + ']'); if (t) t.checked = true; }
  if (typeof ap.badge === 'boolean') $('badgeToggle').checked = ap.badge;
} catch(e){}
$('btnSaveAppear').addEventListener('click', function(){
  localStorage.setItem('os_appearance', JSON.stringify({
    theme: (document.querySelector('input[name=theme]:checked')||{}).value || 'dark',
    badge: $('badgeToggle').checked
  }));
  setStatus($('apStatus'),'ok','✓ 已保存');
  setTimeout(function(){ setStatus($('apStatus'),'',''); }, 2000);
});

/* ---------- ④ 数据册 ---------- */
try { var da = JSON.parse(localStorage.getItem('os_data') || '{}');
  if (da.dir) $('dataDir').value = da.dir;
  if (typeof da.backup === 'boolean') $('backupToggle').checked = da.backup;
} catch(e){}
$('btnSaveData').addEventListener('click', function(){
  localStorage.setItem('os_data', JSON.stringify({ dir: $('dataDir').value.trim(), backup: $('backupToggle').checked }));
  setStatus($('daStatus'),'ok','✓ 已保存（目录改动重启生效）');
  setTimeout(function(){ setStatus($('daStatus'),'',''); }, 2000);
});

/* ── ⑥ 服务册（G-ref-05 件3 · 只加段 · 既有逻辑段零触碰 · 涉钥零明文零日志）──
   world_key 托管承 K17 同款：桌面壳走 Tauri 桥 save_world_key（独立 key 名·keyring/DPAPI·只回尾四位）；
   浏览器页不托管钥=演练态（假值 OS-DEMO·零落盘零日志·界面如实标注）。通道=A 单网关 /api/service/* 四路由（开源侧 example.com+OS-DEMO 占位）。
   三槽位卡数据驱动 · 开通道=批红确认卡（家规级动作·HR-06 部门开通持家主批红）。 */
(function(){
'use strict';
var SV_BASE_DEMO = 'https://example.com';   /* 开源演练口径占位 · 真址只落公署侧 · 永不进仓 */
var SV_SLOTS = [
  { key:'shichang', name:'市集 · 取工具', route:'/api/service/shichang/tools', desc:'工具件下载装本地 tools 域 · md5/SHA256 校验方准入 · 装前家规批红' },
  { key:'libu',     name:'礼部 · 取技能', route:'/api/service/libu/skills',    desc:'规程只读拉取 · 入民户本地技能册' },
  { key:'shangbu',  name:'商部 · 取行情', route:'/api/service/shangbu/market', desc:'只读订阅 · 真值经公署脱敏口径网关侧出' }
];
var $id = function(id){ return document.getElementById(id); };
var hasTauri = !!(window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke);
var LSKEY = 'os_service';

function svcCfg(){ try{ return JSON.parse(localStorage.getItem(LSKEY)||'{}'); }catch(e){ return {}; } }
function saveSvc(c){ localStorage.setItem(LSKEY, JSON.stringify(c)); }

/* 演练态标注（如实）：桌面壳=在役态（钥托管可用）· 浏览器页=演练态 */
var badge = $id('svMode'), note = $id('svModeNote');
if (badge){
  badge.textContent = hasTauri ? '在役态 · 桌面壳（钥托管可用）' : '演练态 · 浏览器页（不托管钥 · 假值演练）';
  badge.className = 'sv-badge ' + (hasTauri ? 'live' : 'demo');
}
if (note){
  note.textContent = hasTauri
    ? '在役态：world_key 经 Windows 凭据管理器/DPAPI 托管（零明文零日志）；开通道=家规级动作（HR-06 · 持家主批红）；调用一律落服务流水。'
    : '演练态：本页为浏览器页，不托管任何真钥——world_key 配置口仅演练假值 OS-DEMO（不落盘不落日志），通道请求发往 example.com 占位（真址只落公署侧）。批红确认卡流程与在役态同形演练。';
}
var baseEl = $id('svBase'); if (baseEl) baseEl.textContent = SV_BASE_DEMO;

/* 三槽位卡渲染（数据驱动 · 空槽渐进装配） */
function renderSlots(){
  var box = $id('svSlots'); if (!box) return;
  var cfg = svcCfg(); cfg.slots = cfg.slots || {};
  var wk = cfg.wkTail || (hasTauri ? '' : 'OS-DEMO');
  box.innerHTML = SV_SLOTS.map(function(s){
    var on = !!cfg.slots[s.key];
    return '<div class="sv-slot" data-slot="'+s.key+'">'
      + '<div class="st">'+s.name+' · '+(on?'<span style="color:var(--green)">已开通</span>':'<span class="empty">空槽 · 候批红开通</span>')+'</div>'
      + '<div class="sd">'+s.desc+'</div>'
      + '<div class="sr">通道：'+SV_BASE_DEMO+s.route+' · 钥：'+(wk?('尾四位 '+(hasTauri?(cfg.wkTail||'—'):'OS-DEMO 演练')):'未配置')+'</div>'
      + '<div style="margin-top:6px"><button class="btn '+(on?'':'primary')+' sv-toggle" data-key="'+s.key+'">'+(on?'关闭通道':'开通道（批红确认卡）')+'</button></div>'
      + '</div>';
  }).join('');
  box.querySelectorAll('.sv-toggle').forEach(function(b){
    b.addEventListener('click', function(){ toggleSlot(b.getAttribute('data-key')); });
  });
}

/* 批红确认卡（家规级动作 · 承批红指令卡先例 · 零写口 · 状态只落本机 localStorage） */
function toggleSlot(key){
  var cfg = svcCfg(); cfg.slots = cfg.slots || {};
  var s = SV_SLOTS.find(function(x){ return x.key===key; }); if (!s) return;
  if (cfg.slots[key]){ delete cfg.slots[key]; saveSvc(cfg); renderSlots(); return; }
  var msg = '〔开通通道 · 批红确认卡〕\n'
    + '槽位：' + s.name + '\n'
    + '通道：' + (hasTauri ? '公署服务网关' : '演练占位 example.com') + s.route + '\n'
    + '性质：家规级动作——部门开通持家主批红（HR-06）· 动作留痕（服务流水只加行）\n'
    + '只读纪律：三槽全只读 · 限流配额 · 涉钥零明文零日志\n'
    + (hasTauri ? '' : '\n⚠ 演练态：浏览器页不托管钥，本开通为演练态记录（假值 · 如实标注）。\n')
    + '\n确认开通？（本卡仅本机演练/记录 · 批红语义=家主亲为）';
  if (window.confirm(msg)){
    cfg.slots[key] = { on: true, ts: new Date().toISOString().slice(0,16).replace('T',' ') };
    saveSvc(cfg); renderSlots();
  }
}

/* world_key 配置口（桌面壳走 Tauri 桥独立命令 save_world_key · 浏览器页=演练假值不落盘） */
var btnSaveWk = $id('btnSaveWk'), btnClearWk = $id('btnClearWk');
if (btnSaveWk) btnSaveWk.addEventListener('click', function(){
  var st = $id('wkStatus'); var val = $id('wkKey').value.trim();
  if (!val){ setStatus(st,'err','✗ 请填 world_key'); return; }
  if (!hasTauri){
    /* 演练态：假值 OS-DEMO · 不落盘不落日志（localStorage 只记演练标记，不记钥值） */
    var c1 = svcCfg(); c1.wkTail = 'OS-DEMO'; c1.wkDemo = true; saveSvc(c1);
    $id('wkKey').value = '';
    $id('wkMask').textContent = '演练态（假值 OS-DEMO · 未托管）';
    setStatus(st,'wait','△ 演练态保存（假值零落盘 · 真钥需桌面壳）'); renderSlots(); return;
  }
  setStatus(st,'wait','⟳ 托管中…');
  window.__TAURI__.core.invoke('save_world_key', { key: val })
    .then(function(tail){
      var c2 = svcCfg(); c2.wkTail = String(tail); c2.wkDemo = false; saveSvc(c2);
      $id('wkKey').value = '';
      $id('wkMask').textContent = '已设置（尾四位 ' + c2.wkTail + '）';
      setStatus(st,'ok','✓ 已托管（keyring/DPAPI · 零明文）'); renderSlots();
    })
    .catch(function(e){ setStatus(st,'err','✗ 服务钥托管失败：' + e); });
});
if (btnClearWk) btnClearWk.addEventListener('click', function(){
  var st = $id('wkStatus');
  if (hasTauri){
    setStatus(st,'wait','⟳ 吊销中…');
    window.__TAURI__.core.invoke('delete_world_key')
      .catch(function(e){ setStatus(st,'err','✗ ' + e); });
  }
  var c3 = svcCfg(); delete c3.wkTail; delete c3.wkDemo; saveSvc(c3);
  $id('wkMask').textContent = '未设置';
  setStatus(st,'ok','✓ 已吊销本机钥（服务器侧吊销走公署台）'); renderSlots();
});

function loadSvc(){
  var cfg = svcCfg();
  var mask = $id('wkMask');
  if (mask) mask.textContent = cfg.wkTail ? ('已设置（尾四位 ' + cfg.wkTail + (cfg.wkDemo?' · 演练态':'') + '）') : '未设置';
  renderSlots();
}
loadSvc();

/* ---------- ⑦ 法源册（v0.4.3 件1 · 只加段 · 既有册零触碰）----------
   lawpack_status 投影在册包 · lawpack_mount/unmount 走 Tauri 桥（Rust 侧白名单+pack.yaml 校验兜底）· 操作全落 world 台账
   注意：本段在服务册 IIFE 作用域内——hasTauri 为布尔（L179）· invoke 封装在本段自备（lpInvoke） */
function lpInvoke(cmd, args){
  if (!hasTauri) return Promise.reject(new Error('NOTAURI'));
  return window.__TAURI__.core.invoke(cmd, args);
}
function nowTs(){
  var d = new Date();
  function p(n){ return (n<10?'0':'')+n; }
  return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds());
}
function lpRender(packs){
  var box = $id('lpList');
  if (!packs.length){ box.innerHTML = '<div class="sv-slot"><span class="empty">在册无包（world\\lawpacks\\ 为空）</span></div>'; return; }
  box.innerHTML = '';
  packs.forEach(function(p){
    var card = document.createElement('div');
    card.className = 'sv-slot';
    card.innerHTML = '<div class="st">📦 ' + p.replace(/</g,'&lt;') + '</div>' +
      '<div class="sd">挂载点：world\\lawpacks\\' + p.replace(/</g,'&lt;') + '\\（只读实法域）</div>' +
      '<div style="margin-top:6px"><button class="btn" data-lp-unmount="' + p + '">卸载出册</button></div>';
    box.appendChild(card);
  });
  box.querySelectorAll('[data-lp-unmount]').forEach(function(btn){
    btn.addEventListener('click', function(){
      var pack = btn.getAttribute('data-lp-unmount');
      if (!window.confirm('确认卸载包「' + pack + '」？整目录移除·账册留痕一行（append-only）。')) return;
      var st = $id('lpStatus');
      setStatus(st,'wait','⟳ 卸载中…');
      lpInvoke('lawpack_unmount', { pack: pack, ts: nowTs() })
        .then(function(msg){ setStatus(st,'ok','✓ ' + msg); loadLawpacks(); })
        .catch(function(e){ setStatus(st,'err','✗ ' + e); });
    });
  });
}
function loadLawpacks(){
  var st = $id('lpStatus');
  lpInvoke('lawpack_status')
    .then(function(packs){ setStatus(st,'','在册 ' + packs.length + ' 包'); lpRender(packs || []); })
    .catch(function(e){
      setStatus(st,'err','✗ ' + e);
      if (e && String(e).indexOf('NOTAURI') >= 0) lpRender([]);
    });
}
$id('btnLpRefresh').addEventListener('click', loadLawpacks);
loadLawpacks();

$id('btnLpMount').addEventListener('click', function(){
  var st = $id('lpMountStatus');
  var src = $id('lpSrc').value.trim();
  if (!src){ setStatus(st,'err','✗ 请填法源包源目录'); return; }
  if (!hasTauri){ setStatus(st,'err','✗ 需桌面壳（Tauri 桥未挂）'); return; }
  setStatus(st,'wait','⟳ 装载中…');
  lpInvoke('lawpack_mount', { srcDir: src, ts: nowTs() })
    .then(function(msg){ setStatus(st,'ok','✓ ' + msg); $id('lpSrc').value=''; loadLawpacks(); })
    .catch(function(e){ setStatus(st,'err','✗ ' + e); });
});

/* ── P1 增值服务面（P-2027-01-01-10 条例落地 · 只加段 · 既有逻辑段零触碰）──
   三件：①未入谱降级横幅+合一引导 ②LLM册家耗点计费区（定价口径册高毛利修正行 2027-01-02：挂牌28/活动14）③各册服务勾选区
   三小补（P1 发版件 · 只加段）：Ⅰ 公署引擎灰置预设（0.4.5 预留·真址不进仓）Ⅱ「入谱并充值」合一引导文案 Ⅲ BYO 用量台账（本机电表·只加行）
   纪律：演练态如实标注（余额/勾选均本机记录·真值候服务端对账挂链）；零 fetch 零写口；涉钥零明文零日志；商品描述零「保证更新」字样（条例第六条）。 */
(function(){
'use strict';
var $p = function(id){ return document.getElementById(id); };
var PRICE_LIST = 28, PRICE_ACT = 14;  /* 元/千点 · 定价口径册高毛利修正行 */
function nowStr(){ var d=new Date(); function p(n){ return (n<10?'0':'')+n; } return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes()); }

/* ① 注册态检测与降级横幅（有 world_key 且有世界名即视为已入籍） */
function regState(){ try{ var s=JSON.parse(localStorage.getItem('os_service')||'{}'); var i=JSON.parse(localStorage.getItem('os_identity')||'{}'); return !!(s.wkTail && i.worldName); }catch(e){ return false; } }
function banner(){ var b=$p('bizBanner'); if(!b) return; b.style.display = regState() ? 'none' : 'block'; }
var goReg = $p('bizGoRegister');
if (goReg) goReg.addEventListener('click', function(){ var n=document.querySelector('.navitem[data-book=identity]'); if(n) n.click(); });
banner();

/* ③ 各册服务勾选（演练态确认卡 · os_vas 本机记录） */
function vas(){ try{ return JSON.parse(localStorage.getItem('os_vas')||'{}'); }catch(e){ return {}; } }
function saveVas(v){ localStorage.setItem('os_vas', JSON.stringify(v)); }
function rowMark(t,on){ var r=t.closest('.svc-row'); if(r) r.classList.toggle('on', on); }
document.querySelectorAll('[data-vas]').forEach(function(t){
  var k=t.getAttribute('data-vas');
  var on0 = !!(vas()[k]); t.checked = on0; rowMark(t, on0);
  t.addEventListener('change', function(){
    var v = vas();
    if (t.checked){
      var msg='〔开通增值服务 · 演练态确认卡〕\n服务：'+(t.getAttribute('data-vas-name')||k)+'\n计费：按次扣家耗点（当前活动价 '+PRICE_ACT+' 元/千点 · 挂牌 '+PRICE_LIST+' 元/千点）\n纪律：调用一次扣一次 · 不用不扣 · 先充后用\n\n⚠ 演练态：勾选仅本机记录，真值以公署台账为准（候服务端对账挂链）。\n\n确认开通？';
      if (!window.confirm(msg)){ t.checked=false; return; }
      v[k]={on:true,ts:nowStr()}; saveVas(v); rowMark(t,true);
    } else { delete v[k]; saveVas(v); rowMark(t,false); }
  });
});

/* ② LLM册余额显示与充值引导卡（零写口 · 不发起任何扣款 · 「入谱并充值」合一口径） */
var balEl=$p('balValue');
if (balEl){ var b=vas().balance; balEl.textContent=(typeof b==='number'?b:0)+' 点（演示态 · 真值以公署台账为准）'; }
var btnPay=$p('btnPayGuide');
if (btnPay) btnPay.addEventListener('click', function(){
  window.confirm('〔入谱并充值 · 合一引导〕\n一条路，一次完成：\n· 入谱：起家主名/世界名（零开户费）＋ 领 world_key（明文只现一次）\n· 充值：¥19 / ¥99 / ¥299 三档，点数=金额÷充值时点适用单价（活动期 ¥19≈'+Math.round(19/PRICE_ACT*1000)+' 点）\n· 定价：挂牌 '+PRICE_LIST+' 元/千点 · 推广期活动价 '+PRICE_ACT+' 元/千点（五折）\n· 点数 0 起 · 先充后用 · 不垫付 · 零赠送；BYO 直连自己的模型免费，不经点数池\n· 公署引擎跑模型按次扣点，同一钱袋走所有增值服务；余额见底转只读提示，再充即恢复\n\n当前为演示态：真支付通道候充值接线单（起步期收款码+手动入账），本卡不发起任何扣款。');
});

/* Ⅲ BYO 用量台账（本机电表 · 只加行 · 数据仅存本机 · 零联网零上传） */
var MKEY='os_meter_log';
/* 内置价目表（元/百万 token · 入/出 · 官方页实勘口径 · 估算值非账单）· flash 规则先于通用规则 */
var PRICEBOOK=[
  { re:/glm[\s.\-]*5\.3[\s.\-]*flash/i, name:'GLM-5.3-Flash', pin:0.8, pout:2.8 },
  { re:/deepseek/i,                     name:'DeepSeek flash', pin:2,   pout:8 },
  { re:/glm/i,                          name:'GLM-5.3',        pin:8,   pout:28 }
];
function escHtml(s){ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function meterPrice(m){ for (var i=0;i<PRICEBOOK.length;i++){ if (PRICEBOOK[i].re.test(m)) return PRICEBOOK[i]; } return { name:'其他模型', pin:8, pout:28, fb:1 }; }
function meterRender(){
  var box=$p('meterBox'); if (!box) return;
  var log=[]; try{ log=JSON.parse(localStorage.getItem(MKEY)||'[]'); }catch(e){ log=[]; }
  var d=new Date(); function p2(n){ return (n<10?'0':'')+n; }
  var ym=d.getFullYear()+'-'+p2(d.getMonth()+1);
  var tin=0, tout=0, n=0, cost=0, per={};
  log.forEach(function(r){
    if ((r.ts||'').slice(0,7)!==ym) return;
    var pr=meterPrice(r.model), c=((r.in||0)*pr.pin+(r.out||0)*pr.pout)/1e6;
    tin+=(r.in||0); tout+=(r.out||0); n++; cost+=c;
    var k=pr.name; per[k]=per[k]||{ tin:0, tout:0, n:0, c:0, fb:pr.fb };
    per[k].tin+=(r.in||0); per[k].tout+=(r.out||0); per[k].n++; per[k].c+=c;
  });
  function yuan(x){ return '¥'+(Math.round(x*100)/100); }
  var u = window.__OSX_USAGE || null;  /* 公署消耗账月度投影（0.4.5 双栏右栏真源 · W5 点亮） */
  var col = function(v){ return v!==null && v!==undefined ? v : '<span style="color:var(--tx3)">— · 候接线</span>'; };
  var h='<div class="sv-slot" style="max-width:560px">'
    + '<div class="st">本月（'+ym+'）· 双栏对照（右栏=公署台账投影 · 0.4.5 点亮）</div>'
    + '<table style="width:100%;border-collapse:collapse;font-size:11px;margin-top:6px">'
    + '<tr style="color:var(--tx3)"><th style="text-align:left;font-weight:400">指标</th><th style="text-align:right;font-weight:400">BYO 本机电表</th><th style="text-align:right;font-weight:400">公署引擎</th></tr>'
    + '<tr><td>入 token</td><td style="text-align:right">'+tin.toLocaleString()+'</td><td style="text-align:right">'+col(u?u.in_tokens.toLocaleString():null)+'</td></tr>'
    + '<tr><td>出 token</td><td style="text-align:right">'+tout.toLocaleString()+'</td><td style="text-align:right">'+col(u?u.out_tokens.toLocaleString():null)+'</td></tr>'
    + '<tr><td>请求数</td><td style="text-align:right">'+n+'</td><td style="text-align:right">'+col(u?u.requests:null)+'</td></tr>'
    + '<tr><td>家耗点</td><td style="text-align:right;color:var(--tx3)">BYO 免扣点</td><td style="text-align:right;color:var(--amber)">'+col(u?u.points+' 点':null)+'</td></tr>'
    + '</table>';
  var keys=Object.keys(per);
  if (keys.length){
    keys.forEach(function(k){ var x=per[k];
      h+='<div class="hint">'+escHtml(k)+'（'+(x.fb?'按旗舰口径':'内置价目')+'估算）：入 '+x.tin.toLocaleString()+' · 出 '+x.tout.toLocaleString()+' · '+x.n+' 次 · '+yuan(x.c)+'</div>';
    });
  } else {
    h+='<div class="hint" style="margin-top:6px">本月暂无记录——在驾驶舱议长席/书房席用 BYO 直连对话后自动计入。</div>';
  }
  h+='<div class="hint" style="margin-top:6px">价目表（估算口径 · 元/百万 token，入/出）：GLM-5.3-Flash 0.8/2.8 · DeepSeek flash 2/8（入价 1–2 区间取上限）· GLM-5.3 8/28；未匹配模型按 8/28 估算。桥不回 usage 时按字符数折算——全部为估算值，非账单。BYO 直连自己的模型免费（不经点数池）；公署引擎走点数池，右栏=公署消耗账投影。</div></div>';
  box.innerHTML=h;
  setStatus($p('meterStatus'),'ok','✓ 台账 '+log.length+' 行（只加行 · 仅存本机）');
}
var btnMeter=$p('btnMeterRefresh');
if (btnMeter) btnMeter.addEventListener('click', meterRender);
meterRender();

/* ── v0.4.5 公署接线（P15-W3/W5 · 只加段）：①引擎预设转正 ②充值半实态（收款码+提交凭证）③余额真值 ④双栏右栏点亮 ──
   纪律：真址零进仓（真址由公署人页开通引导下发·落本机 os_engine）；world_key 走服务册托管口（桌面壳）/
   浏览器页粘贴不落盘；提交后状态「候核账」；核账=家主亲为（公署 admin 闸·AI 零代核）。 */
var EKEY='os_engine';
function eng(){ try{ return JSON.parse(localStorage.getItem(EKEY)||'{}'); }catch(e){ return {}; } }
function saveEng(v){ localStorage.setItem(EKEY, JSON.stringify(v)); }
var hasBridge = !!(window.__TAURI__ && window.__TAURI__.core);
function osRequest(base, path, bodyObj, wkPlain){
  if (hasBridge){
    return window.__TAURI__.core.invoke('os_call', { base: base, path: path, body: bodyObj?JSON.stringify(bodyObj):null });
  }
  var b = bodyObj||{};
  if (wkPlain) b.world_key = wkPlain;
  return fetch(String(base).replace(/\/+$/,'')+path, { method:'POST',
    headers:{'Content-Type':'application/json'}, body: JSON.stringify(b) })
    .then(function(r){ return r.json(); });
}
function getWk(){ return hasBridge ? window.__TAURI__.core.invoke('get_world_key') : Promise.resolve(null); }

/* ① 引擎预设转正（真址落本机 · 连通测试=余额投影 · 零模型调用不记耗） */
var engBase=$p('engineBase');
if (engBase) engBase.value = eng().base || '';
var btnEngSave=$p('btnEngineSave');
if (btnEngSave) btnEngSave.addEventListener('click', function(){
  var st=$p('engineStatus');
  var v=(engBase.value||'').trim();
  if (!/^https?:\/\//.test(v)){ setStatus(st,'err','✗ 真址需以 http(s):// 开头（公署人页「开通引导」下发）'); return; }
  saveEng({ base:v.replace(/\/+$/,''), ts:nowStr() });
  setStatus(st,'ok','✓ 引擎预设已存本机（真址不进仓）· 可连通测试');
});
var btnEngTest=$p('btnEngineTest');
if (btnEngTest) btnEngTest.addEventListener('click', function(){
  var st=$p('engineStatus');
  var v=(engBase.value||'').trim();
  if (!v){ setStatus(st,'err','✗ 请先填引擎真址'); return; }
  setStatus(st,'wait','⟳ 连通测试中（余额投影）…');
  osRequest(v,'/api/recharge/status',{})
    .then(function(j){
      if (j.balance!==undefined){
        setStatus(st,'ok','✓ 在役 · '+j.world_name+' · 余额 '+j.balance+' 点 · 本月家耗 '+j.usage.points+' 点');
        window.__OSX_USAGE=j.usage; applyBalance(j.balance); meterRender();
      } else setStatus(st,'err','✗ '+(j.error||'投影失败'));
    })
    .catch(function(e){ setStatus(st,'err','✗ '+(e&&e.toString?e.toString():e)); });
});

/* ② 充值半实态：引导卡开面板 · 三档收款码（公署下发 · 不入仓）· 提交单号 → 候核账 */
var TIER_PT={ 19:'≈1,357 点', 99:'≈7,071 点', 299:'≈21,357 点' };
var curTier=19;
var btnPay=$p('btnPayGuide');
if (btnPay) btnPay.addEventListener('click', function(){
  window.confirm('〔入谱并充值 · 合一引导〕\n一条路，一次完成：\n· 入谱：起家主名/世界名（零开户费）＋ 领 world_key（明文只现一次，公署人页领取）\n· 充值：¥19 / ¥99 / ¥299 三档，点数=金额÷充值时点适用单价（活动期 ¥19≈'+Math.round(19/PRICE_ACT*1000)+' 点）\n· 定价：挂牌 '+PRICE_LIST+' 元/千点 · 推广期活动价 '+PRICE_ACT+' 元/千点（五折）\n· 点数 0 起 · 先充后用 · 不垫付 · 零赠送；BYO 直连自己的模型免费，不经点数池\n· 公署引擎跑模型按次扣点，同一钱袋走所有增值服务；余额见底转只读提示，再充即恢复\n\n起步期流程：扫码转账 → 记单号 → 提交凭证 → 家主核账 → 点数入袋（候核账）。');
  var pn=$p('payPanel'); if (pn) pn.style.display='block';
  refreshQr(); applyBalance(null);
});
function refreshQr(){
  var img=$p('qrImg'); if (!img) return;
  var base=eng().base;
  img.src = base ? base+'/qr/'+curTier : '';
  img.onerror = function(){ img.removeAttribute('src'); };
  img.alt = base ? '收款码 ¥'+curTier : '收款码（先在下方公署引擎区填真址·公署下发）';
}
document.querySelectorAll('.tier-btn').forEach(function(t){
  t.addEventListener('click', function(){
    document.querySelectorAll('.tier-btn').forEach(function(x){ x.style.outline=''; });
    t.style.outline='2px solid var(--amber)';
    curTier=+t.getAttribute('data-tier');
    var sel=$p('tierSel'); if (sel) sel.textContent=curTier;
    refreshQr();
  });
});
var btnRc=$p('btnRcSubmit');
if (btnRc) btnRc.addEventListener('click', function(){
  var st=$p('rcStatus');
  var base=eng().base;
  if (!base){ setStatus(st,'err','✗ 请先在公署引擎区保存真址（收款码与提交口都走公署）'); return; }
  var order=($p('rcOrder')&&$p('rcOrder').value||'').trim();
  if (!order){ setStatus(st,'err','✗ 请填转账单号'); return; }
  setStatus(st,'wait','⟳ 提交中…');
  var wkP = hasBridge ? null : ($p('rcWk')&&$p('rcWk').value||'').trim();
  if (!hasBridge && !wkP){ setStatus(st,'err','✗ 浏览器页请粘贴 world_key（不落盘·仅本次提交用）'); return; }
  osRequest(base,'/api/recharge/submit',{tier:curTier,order_no:order},wkP)
    .then(function(j){
      if (j.ok){
        setStatus(st,'ok','✓ '+j.req_id+' · 候核账 · 核账通过约入 '+j.points_if_ok+' 点');
        if ($p('rcOrder')) $p('rcOrder').value='';
        applyBalance(null); refreshRecords(wkP);
      } else setStatus(st,'err','✗ '+(j.error||'提交失败'));
    })
    .catch(function(e){ setStatus(st,'err','✗ '+(e&&e.toString?e.toString():e)); });
});

/* ③ 余额真值（公署台账 /api/recharge/status 投影 · 替代演示态 0 点） */
function applyBalance(bal){
  var el=$p('balValue'); if (!el) return;
  var stEl=$p('balState');
  if (bal===null || bal===undefined){
    if (stEl) stEl.textContent='真值候接线（保存引擎真址后自动拉取）';
    return;
  }
  el.textContent=bal+' 点';
  if (stEl) stEl.textContent='公署台账真值 · '+nowStr();
}
function refreshRecords(wkP){
  var base=eng().base; var el=$p('rcRecords');
  if (!base || !el){ return; }
  osRequest(base,'/api/recharge/status',{},wkP)
    .then(function(j){
      if (j.balance!==undefined){
        applyBalance(j.balance);
        window.__OSX_USAGE=j.usage; meterRender();
        var rows=(j.records||[]).map(function(r){ return r.req_id+' ¥'+r.tier+' · '+(r.state==='approved'?'已入袋':(r.state==='rejected'?'已驳回':'候核账')); });
        el.textContent='充值记录：'+(rows.length?rows.join(' ｜ '):'暂无');
      } else if (el) el.textContent='充值记录：✗ '+(j.error||'查询失败');
    }).catch(function(e){ if (el) el.textContent='充值记录：✗ '+e; });
}
/* 启动即拉真值（有真址即接；桌面壳自动用托管 world_key · 浏览器页候提交时才带钥） */
if (eng().base) refreshRecords(null);
})();
})();
})();
