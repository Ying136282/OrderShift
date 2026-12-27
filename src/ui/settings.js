// OrderShift 设置面板逻辑（v0.2.0）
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

/* 拉取模型列表（家主口谕追加·GD-2026-12-28-01 记档）：填 Key 后可拉取，双击下拉选模型 */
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
})();
