// OrderShift 桌面壳库入口（v0.4.5）：装载 src/ui 静态界面 + LLM 连通命令 + 世界数据层（立法生效口）+ 服务钥托管（world_key 独立 key 名·v0.4 加段）+ 公署接线（get_world_key/os_call · P15-W3/W5 只加段）
// 涉钥纪律：API Key 零明文零日志零上传——凭据管理器优先，DPAPI 加密文件回退；界面只显尾四位
// 对话纪律：对话内容仅进内存不上台账（v0.2 口径家主已裁）
use serde::{Deserialize, Serialize};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            save_api_key,
            save_world_key,
            delete_world_key,
            get_world_key,
            os_call,
            test_llm,
            llm_chat,
            list_models,
            world_status,
            world_read,
            world_apply_rule,
            lawpack_mount,
            lawpack_unmount,
            lawpack_status
        ])
        .setup(|_app| {
            let _ = ensure_world(); // 首启动自建：无用户世界→默认三件落 world\ 为初稿
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

/* ---------- Key 存储：凭据管理器优先 · DPAPI 加密文件回退 ---------- */

const KEY_SERVICE: &str = "OrderShift";
const KEY_USER: &str = "llm_api_key";

#[cfg(windows)]
fn dpapi_protect(data: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Security::Cryptography::{CryptProtectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB};
    use windows_sys::Win32::Foundation::LocalFree;
    use std::ptr;
    unsafe {
        let mut in_blob = CRYPT_INTEGER_BLOB {
            cbData: data.len() as u32,
            pbData: data.as_ptr() as *mut u8,
        };
        let mut out_blob: CRYPT_INTEGER_BLOB = std::mem::zeroed();
        let ok = CryptProtectData(
            &mut in_blob,
            ptr::null(),
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        );
        if ok == 0 { return Err("DPAPI 加密失败".into()); }
        let slice = std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize);
        let mut out = Vec::with_capacity(out_blob.cbData as usize);
        out.extend_from_slice(slice);
        LocalFree(out_blob.pbData as _);
        Ok(out)
    }
}

#[cfg(windows)]
fn dpapi_unprotect(data: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Security::Cryptography::{CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB};
    use windows_sys::Win32::Foundation::LocalFree;
    use std::ptr;
    unsafe {
        let mut in_blob = CRYPT_INTEGER_BLOB {
            cbData: data.len() as u32,
            pbData: data.as_ptr() as *mut u8,
        };
        let mut out_blob: CRYPT_INTEGER_BLOB = std::mem::zeroed();
        let ok = CryptUnprotectData(
            &mut in_blob,
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        );
        if ok == 0 { return Err("DPAPI 解密失败".into()); }
        let slice = std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize);
        let mut out = Vec::with_capacity(out_blob.cbData as usize);
        out.extend_from_slice(slice);
        LocalFree(out_blob.pbData as _);
        Ok(out)
    }
}

fn dpapi_file() -> Result<std::path::PathBuf, String> {
    let base = std::env::var("APPDATA").map_err(|_| "APPDATA 未设置".to_string())?;
    let dir = std::path::Path::new(&base).join("OrderShift");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    Ok(dir.join("key.dpapi"))
}

fn store_key(key: &str) -> Result<(), String> {
    // 主路径：Windows 凭据管理器
    if let Ok(entry) = keyring::Entry::new(KEY_SERVICE, KEY_USER) {
        match entry.set_password(key) {
            Ok(()) => return Ok(()),
            Err(_e) => { /* 回退 DPAPI */ }
        }
    }
    // 回退：DPAPI 加密文件（当前用户绑定·他机不可解）
    let plain = key.as_bytes();
    let enc = dpapi_protect(plain)?;
    let path = dpapi_file()?;
    std::fs::write(path, enc).map_err(|e| e.to_string())
}

fn load_key() -> Result<Option<String>, String> {
    if let Ok(entry) = keyring::Entry::new(KEY_SERVICE, KEY_USER) {
        if let Ok(pw) = entry.get_password() {
            return Ok(Some(pw));
        }
    }
    let path = dpapi_file()?;
    if !path.exists() { return Ok(None); }
    let enc = std::fs::read(path).map_err(|e| e.to_string())?;
    let plain = dpapi_unprotect(&enc)?;
    Ok(Some(String::from_utf8_lossy(&plain).into_owned()))
}

fn tail4(key: &str) -> String {
    let ch: Vec<char> = key.chars().collect();
    let n = ch.len();
    let start = n.saturating_sub(4);
    ch[start..].iter().collect()
}

#[tauri::command]
fn save_api_key(key: String, _prov: String) -> Result<String, String> {
    let k = key.trim().to_string();
    if k.is_empty() { return Err("Key 为空".into()); }
    store_key(&k)?;
    Ok(tail4(&k)) // 只回尾四位，零明文
}

/* ---------- LLM 连通：三协议 · reqwest blocking · 仅内存 ---------- */

#[derive(Serialize, Deserialize, Clone)]
struct ChatMsg { role: String, content: String }

fn normalize_base(base: &str, prov: &str) -> String {
    let b = base.trim().trim_end_matches('/').to_string();
    if prov == "ollama" { return b; }
    if prov == "anthropic" {
        return if b.ends_with("/v1") { b } else { format!("{}/v1", b) };
    }
    b // openai 兼容：base 自带 /v1
}

fn http_error(status: u16) -> String {
    match status {
        401 | 403 => format!("认证失败（HTTP {}，Key 无效或无权限）", status),
        404 => "接口地址或模型不存在（HTTP 404）".into(),
        429 => "限流（HTTP 429，稍后重试）".into(),
        s => format!("接口返回 HTTP {}", s),
    }
}

fn call_llm(prov: &str, base: &str, model: &str, msgs: &[ChatMsg]) -> Result<String, String> {
    let key = load_key()?.ok_or("未设置 API Key——请先在设置面板 LLM 册配置")?;
    let client = reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(60))
        .build().map_err(|e| e.to_string())?;
    let url: String; let mut req;
    match prov {
        "anthropic" => {
            url = format!("{}/messages", normalize_base(base, prov));
            req = client.post(&url)
                .header("x-api-key", &key)
                .header("anthropic-version", "2023-06-01")
                .header("content-type", "application/json")
                .json(&serde_json::json!({
                    "model": model, "max_tokens": 1024,
                    "messages": msgs.iter().map(|m| serde_json::json!({"role": m.role, "content": m.content})).collect::<Vec<_>>()
                }));
        }
        "ollama" => {
            url = format!("{}/api/chat", normalize_base(base, prov));
            req = client.post(&url)
                .json(&serde_json::json!({
                    "model": model, "stream": false,
                    "messages": msgs.iter().map(|m| serde_json::json!({"role": m.role, "content": m.content})).collect::<Vec<_>>()
                }));
        }
        _ => { // openai 兼容
            url = format!("{}/chat/completions", normalize_base(base, prov));
            req = client.post(&url)
                .bearer_auth(&key)
                .json(&serde_json::json!({
                    "model": model,
                    "messages": msgs.iter().map(|m| serde_json::json!({"role": m.role, "content": m.content})).collect::<Vec<_>>()
                }));
        }
    }
    let resp = req.send().map_err(|e| {
        if e.is_connect() { format!("无法连接 {}（检查地址/网络）", url) }
        else if e.is_timeout() { "请求超时（60s）".to_string() }
        else { e.to_string() }
    })?;
    let status = resp.status().as_u16();
    let body: serde_json::Value = resp.json().map_err(|e| format!("响应解析失败：{}", e))?;
    if status >= 400 { return Err(http_error(status)); }
    let text = match prov {
        "anthropic" => body["content"][0]["text"].as_str().unwrap_or("").to_string(),
        "ollama" => body["message"]["content"].as_str().unwrap_or("").to_string(),
        _ => body["choices"][0]["message"]["content"].as_str().unwrap_or("").to_string(),
    };
    if text.is_empty() { return Err("响应为空（如实回空）".into()); }
    Ok(text)
}

#[tauri::command]
fn test_llm(prov: String, base: String, model: String) -> Result<String, String> {
    let msgs = vec![ChatMsg { role: "user".into(), content: "连接测试：请回复「连通」两个字。".into() }];
    let reply = call_llm(&prov, &base, &model, &msgs)?;
    let head: String = reply.chars().take(60).collect();
    Ok(format!("连通（模型回复：{}）", head.replace('\n', " ")))
}

#[tauri::command]
fn llm_chat(prov: String, base: String, model: String, messages: Vec<ChatMsg>) -> Result<String, String> {
    call_llm(&prov, &base, &model, &messages) // 仅内存往返·零落账
}

#[tauri::command]
fn list_models(prov: String, base: String) -> Result<Vec<String>, String> {
    let key = load_key()?.ok_or("未设置 API Key——请先粘贴并保存 Key，再拉取模型列表")?;
    let client = reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(30))
        .build().map_err(|e| e.to_string())?;
    let url: String; let mut req;
    match prov.as_str() {
        "anthropic" => {
            url = format!("{}/models", normalize_base(&base, &prov));
            req = client.get(&url).header("x-api-key", &key).header("anthropic-version", "2023-06-01");
        }
        "ollama" => {
            url = format!("{}/api/tags", normalize_base(&base, &prov));
            req = client.get(&url);
        }
        _ => {
            url = format!("{}/models", normalize_base(&base, &prov));
            req = client.get(&url).bearer_auth(&key);
        }
    }
    let resp = req.send().map_err(|e| {
        if e.is_connect() { format!("无法连接 {}（检查地址/网络）", url) }
        else if e.is_timeout() { "请求超时（30s）".to_string() }
        else { e.to_string() }
    })?;
    let status = resp.status().as_u16();
    let body: serde_json::Value = resp.json().map_err(|e| format!("响应解析失败：{}", e))?;
    if status >= 400 { return Err(http_error(status)); }
    let mut names: Vec<String> = match prov.as_str() {
        "anthropic" => body["data"].as_array().unwrap_or(&vec![]).iter()
            .filter_map(|m| m["id"].as_str().map(String::from)).collect(),
        "ollama" => body["models"].as_array().unwrap_or(&vec![]).iter()
            .filter_map(|m| m["name"].as_str().map(String::from)).collect(),
        _ => body["data"].as_array().unwrap_or(&vec![]).iter()
            .filter_map(|m| m["id"].as_str().map(String::from)).collect(),
    };
    names.sort();
    if names.is_empty() { return Err("模型列表为空（如实回空）".into()); }
    Ok(names)
}

/* ---------- 世界数据层 v0.3（G-ref）：默认基本法落盘 · 立法生效口 ----------
   数据目录：ORDERSHIFT_DATA_DIR 环境变量优先，缺省 D:\OrderShift-data；世界件=world\ 子目录。
   首启动自建：无用户世界→默认三件（宪法/家规/世界）写入 world\ 为用户世界初稿。
   立法红线（立法范围红线）：宪法公理层零编辑口——生效口只动 world.yaml 的 house_rules 段；
   一切批红动作（准/驳/缓）留痕立法流水.jsonl（AX-5 动作留痕·HR-01）。 */

const DEFAULT_CONSTITUTION: &str = include_str!("../../../default_world/default_constitution.yaml");
const DEFAULT_HOUSE_RULES: &str = include_str!("../../../default_world/default_house_rules.yaml");
const DEFAULT_WORLD: &str = include_str!("../../../default_world/world.yaml");

fn data_root() -> std::path::PathBuf {
    match std::env::var("ORDERSHIFT_DATA_DIR") {
        Ok(v) if !v.trim().is_empty() => std::path::PathBuf::from(v.trim()),
        _ => std::path::PathBuf::from("D:\\OrderShift-data"),
    }
}

fn world_dir() -> std::path::PathBuf {
    data_root().join("world")
}

fn ensure_world() -> Result<std::path::PathBuf, String> {
    let dir = world_dir();
    std::fs::create_dir_all(&dir).map_err(|e| format!("数据目录创建失败（{}）：{}", dir.display(), e))?;
    let w = dir.join("world.yaml");
    if !w.exists() {
        // 首启动：复制默认世界三件为用户世界初稿（宪法零改写·逐字落盘）
        std::fs::write(&w, DEFAULT_WORLD).map_err(|e| e.to_string())?;
        std::fs::write(dir.join("default_constitution.yaml"), DEFAULT_CONSTITUTION).map_err(|e| e.to_string())?;
        std::fs::write(dir.join("default_house_rules.yaml"), DEFAULT_HOUSE_RULES).map_err(|e| e.to_string())?;
    }
    Ok(dir)
}

#[derive(Serialize)]
struct WorldStatus {
    data_root: String,
    world_dir: String,
    initialized: bool,
    files: Vec<String>,
}

#[tauri::command]
fn world_status() -> Result<WorldStatus, String> {
    let dir = ensure_world()?;
    let mut files: Vec<String> = vec![];
    if let Ok(rd) = std::fs::read_dir(&dir) {
        for e in rd.flatten() {
            if let Ok(ft) = e.file_type() {
                if ft.is_file() {
                    files.push(e.file_name().to_string_lossy().into_owned());
                }
            }
        }
    }
    files.sort();
    Ok(WorldStatus {
        data_root: data_root().to_string_lossy().into_owned(),
        world_dir: dir.to_string_lossy().into_owned(),
        initialized: true,
        files,
    })
}

/// 世界件只读取（白名单三件·宪法只读展示零写口）
#[tauri::command]
fn world_read(name: String) -> Result<String, String> {
    let dir = ensure_world()?;
    let file = match name.as_str() {
        "constitution" => "default_constitution.yaml",
        "house_rules" => "default_house_rules.yaml",
        "world" => "world.yaml",
        _ => return Err("非法世界件名（白名单外·闸门当场拒绝）".into()),
    };
    let p = dir.join(file);
    if !p.exists() { return Ok(String::new()); }
    std::fs::read_to_string(&p).map_err(|e| e.to_string())
}

/// 立法生效口（批红三动作落盘）：准=写 world.yaml house_rules 段；驳/缓=只留痕不改法。
/// 纪律：动作字白名单（准/驳/缓）外当场拒绝；条款号 HR-xx 形检；宪法件零触碰；每次调用留痕立法流水.jsonl。
#[tauri::command]
fn world_apply_rule(action: String, rule_id: String, text: String, note: String, ts: String) -> Result<String, String> {
    let dir = ensure_world()?; // 随生效即建目录
    // 动作字白名单（闸门口径：白名单外当场拒绝·HR-04）
    if action != "准" && action != "驳" && action != "缓" {
        let msg = format!("非法动作字「{}」（白名单外·闸门当场拒绝）", action);
        let _ = _leg_log(&dir, &ts, &action, &rule_id, &text, &note, &format!("拒绝·{}", msg));
        return Err(msg);
    }
    // 条款号形检：仅家规/条款级 HR-xx（宪法公理层零立法口·立法范围红线）
    let rid = rule_id.trim().to_uppercase();
    let ok_shape = rid.len() == 5 && rid.starts_with("HR-") && rid[3..].chars().all(|c| c.is_ascii_digit());
    if !ok_shape {
        let msg = format!("非法条款号「{}」（仅家规级 HR-xx·公理层不开放立法口）", rule_id);
        let _ = _leg_log(&dir, &ts, &action, &rule_id, &text, &note, &format!("拒绝·{}", msg));
        return Err(msg);
    }
    let outcome;
    if action == "准" {
        // 生效：写用户世界 world.yaml 的 house_rules 段（宪法件零触碰）
        let wp = dir.join("world.yaml");
        let raw = std::fs::read_to_string(&wp).map_err(|e| format!("world.yaml 读取失败：{}", e))?;
        let mut v: serde_yaml::Value = serde_yaml::from_str(&raw).map_err(|e| format!("world.yaml 解析失败：{}", e))?;
        let rules = v.get_mut("house_rules").and_then(|h| h.as_sequence_mut())
            .ok_or("world.yaml 缺 house_rules 段（拒绝落盘）")?;
        let mut replaced = false;
        for it in rules.iter_mut() {
            if it.get("id").and_then(|x| x.as_str()) == Some(rid.as_str()) {
                if let Some(mp) = it.as_mapping_mut() {
                    mp.insert(serde_yaml::Value::String("text".into()), serde_yaml::Value::String(text.clone()));
                    replaced = true;
                }
                break;
            }
        }
        if !replaced {
            let mut m = serde_yaml::Mapping::new();
            m.insert(serde_yaml::Value::String("id".into()), serde_yaml::Value::String(rid.clone()));
            m.insert(serde_yaml::Value::String("text".into()), serde_yaml::Value::String(text.clone()));
            rules.push(serde_yaml::Value::Mapping(m));
        }
        let out = serde_yaml::to_string(&v).map_err(|e| format!("world.yaml 序列化失败：{}", e))?;
        std::fs::write(&wp, out).map_err(|e| format!("world.yaml 写盘失败：{}", e))?;
        outcome = format!("生效已落盘（{} {}·world.yaml house_rules 段）", rid, if replaced { "修订" } else { "新增" });
    } else {
        // 驳/缓：只留痕不改法（批红唯一·本口即家主亲为）
        outcome = format!("{}·留痕不改法", action);
    }
    _leg_log(&dir, &ts, &action, &rid, &text, &note, &outcome)?;
    Ok(outcome)
}

fn _leg_log(dir: &std::path::Path, ts: &str, action: &str, rule_id: &str, text: &str, note: &str, outcome: &str) -> Result<(), String> {
    use std::io::Write;
    let rec = serde_json::json!({"ts": ts, "action": action, "rule_id": rule_id, "text": text, "note": note, "outcome": outcome});
    let mut f = std::fs::OpenOptions::new()
        .create(true).append(true)
        .open(dir.join("立法流水.jsonl")).map_err(|e| e.to_string())?;
    writeln!(f, "{}", rec).map_err(|e| e.to_string())
}

/* ---------- 法源包装载口 v0.2（GD-2026-12-31-09 · 最小实现）----------
   装载=整包复制入 world\lawpacks\<pack>\（实法域只读挂载·本口零写口）+账册留痕一行；
   卸载=整目录移除+留痕一行（append-only 账不删货撤走）。
   纪律：包名白名单形检（字母/数字/下划线/连字符）外当场拒绝；包形检（缺 pack.yaml 拒收）；
   在册包重复装载拒绝（先卸载再装载）；流水走 lawpack流水.jsonl（append-only）。 */

fn _pack_log(dir: &std::path::Path, ts: &str, action: &str, pack: &str, version: &str, outcome: &str) -> Result<(), String> {
    use std::io::Write;
    let rec = serde_json::json!({"ts": ts, "action": action, "pack": pack, "version": version, "outcome": outcome});
    let mut f = std::fs::OpenOptions::new()
        .create(true).append(true)
        .open(dir.join("lawpack流水.jsonl")).map_err(|e| e.to_string())?;
    writeln!(f, "{}", rec).map_err(|e| e.to_string())
}

fn _copy_dir(src: &std::path::Path, dst: &std::path::Path) -> Result<(), String> {
    std::fs::create_dir_all(dst).map_err(|e| format!("目录创建失败（{}）：{}", dst.display(), e))?;
    for e in std::fs::read_dir(src).map_err(|e| e.to_string())?.flatten() {
        let t = dst.join(e.file_name());
        if e.file_type().map_err(|e| e.to_string())?.is_dir() {
            _copy_dir(&e.path(), &t)?;
        } else {
            let name = e.file_name();
            std::fs::copy(e.path(), &t)
                .map_err(|err| format!("复制失败（{}）：{}", name.to_string_lossy(), err))?;
        }
    }
    Ok(())
}

fn _pack_ok_name(pack: &str) -> bool {
    !pack.is_empty() && pack != "." && pack != ".."
        && pack.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// 法源包装载：整包复制入 world\lawpacks\<pack>\（实法域只读挂载）+账册留痕一行
#[tauri::command]
fn lawpack_mount(src_dir: String, ts: String) -> Result<String, String> {
    let dir = ensure_world()?;
    let src = std::path::PathBuf::from(src_dir.trim());
    let mf = src.join("pack.yaml");
    if !mf.exists() { return Err("源目录缺 pack.yaml（非法包形·闸门当场拒绝）".into()); }
    let raw = std::fs::read_to_string(&mf).map_err(|e| e.to_string())?;
    let v: serde_yaml::Value = serde_yaml::from_str(&raw).map_err(|e| format!("pack.yaml 解析失败：{}", e))?;
    let pack = v.get("pack").and_then(|x| x.as_str()).unwrap_or("").to_string();
    let version = v.get("version").and_then(|x| x.as_str()).unwrap_or("").to_string();
    if !_pack_ok_name(&pack) {
        let msg = format!("非法包名「{}」（白名单形制外·当场拒绝）", pack);
        let _ = _pack_log(&dir, &ts, "装载", &pack, &version, &format!("拒绝·{}", msg));
        return Err(msg);
    }
    let dst = dir.join("lawpacks").join(&pack);
    if dst.exists() {
        let msg = format!("包「{}」已在册（先卸载再装载）", pack);
        let _ = _pack_log(&dir, &ts, "装载", &pack, &version, &format!("拒绝·{}", msg));
        return Err(msg);
    }
    _copy_dir(&src, &dst)?;
    let _ = _pack_log(&dir, &ts, "装载", &pack, &version, &format!("落盘 {}", dst.display()));
    Ok(format!("包「{}」v{} 装载在册（{}）", pack, version, dst.display()))
}

/// 法源包卸载：整目录移除+账册留痕一行（append-only·账不删货撤走）
#[tauri::command]
fn lawpack_unmount(pack: String, ts: String) -> Result<String, String> {
    let dir = ensure_world()?;
    if !_pack_ok_name(&pack) {
        let msg = format!("非法包名「{}」（白名单形制外·当场拒绝）", pack);
        let _ = _pack_log(&dir, &ts, "卸载", &pack, "", &format!("拒绝·{}", msg));
        return Err(msg);
    }
    let dst = dir.join("lawpacks").join(&pack);
    if !dst.exists() { return Err(format!("包「{}」不在册（无货可撤）", pack)); }
    std::fs::remove_dir_all(&dst).map_err(|e| e.to_string())?;
    let _ = _pack_log(&dir, &ts, "卸载", &pack, "", "整目录移除·账留痕一行（货撤走账不删）");
    Ok(format!("包「{}」卸载出册（账册留痕在案）", pack))
}

/// 在册法源包列表（world\lawpacks\ 目录投影·零写口）
#[tauri::command]
fn lawpack_status() -> Result<Vec<String>, String> {
    let dir = ensure_world()?;
    let lp = dir.join("lawpacks");
    let mut packs: Vec<String> = vec![];
    if lp.exists() {
        if let Ok(rd) = std::fs::read_dir(&lp) {
            for e in rd.flatten() {
                if e.file_type().map(|t| t.is_dir()).unwrap_or(false) {
                    packs.push(e.file_name().to_string_lossy().into_owned());
                }
            }
        }
    }
    packs.sort();
    Ok(packs)
}

/* ---------- 服务钥托管 v0.4（G-ref 件5 · 只加段 · 承 K17 save_api_key 同款通道 · 独立 key 名）----------
   world_key=per-户 服务钥（设置·服务册配置口）：keyring 凭据管理器优先（独立 user=world_key）· DPAPI 加密文件回退
   （独立文件 key_world.dpapi·与 LLM Key 物理隔离）；只回尾四位·零明文零日志零上传。
   纪律：真钥只在本机托管层，服务器侧只存哈希（公署侧 A 单网关在册）；吊销=本机清除+公署台吊销双口径。 */

const WORLD_KEY_USER: &str = "world_key";

#[cfg(windows)]
fn dpapi_file_world() -> Result<std::path::PathBuf, String> {
    let base = std::env::var("APPDATA").map_err(|_| "APPDATA 未设置".to_string())?;
    let dir = std::path::Path::new(&base).join("OrderShift");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    Ok(dir.join("key_world.dpapi"))
}

fn store_world_key(key: &str) -> Result<(), String> {
    if let Ok(entry) = keyring::Entry::new(KEY_SERVICE, WORLD_KEY_USER) {
        match entry.set_password(key) {
            Ok(()) => return Ok(()),
            Err(_e) => { /* 回退 DPAPI */ }
        }
    }
    #[cfg(windows)]
    {
        let enc = dpapi_protect(key.as_bytes())?;
        let path = dpapi_file_world()?;
        std::fs::write(path, enc).map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    Err("当前平台仅支持凭据管理器托管 world_key".into())
}

fn delete_world_key_local() -> Result<bool, String> {
    let mut removed = false;
    if let Ok(entry) = keyring::Entry::new(KEY_SERVICE, WORLD_KEY_USER) {
        if entry.delete_credential().is_ok() { removed = true; }
    }
    #[cfg(windows)]
    {
        if let Ok(path) = dpapi_file_world() {
            if path.exists() {
                std::fs::remove_file(path).map_err(|e| e.to_string())?;
                removed = true;
            }
        }
    }
    Ok(removed)
}

#[tauri::command]
fn save_world_key(key: String) -> Result<String, String> {
    let k = key.trim().to_string();
    if k.is_empty() { return Err("world_key 为空".into()); }
    store_world_key(&k)?;
    Ok(tail4(&k)) // 只回尾四位，零明文
}

#[tauri::command]
fn delete_world_key() -> Result<String, String> {
    let removed = delete_world_key_local()?;
    Ok(if removed { "本机 world_key 已吊销（服务器侧吊销走公署台）".into() } else { "本机无 world_key（零动作）".into() })
}

/* ---------- 公署接线 v0.4.5（P15-W3/W5 · 只加段）----------
   get_world_key：本机托管层读回 world_key（明文仅内存直传公署 · 零日志零落盘零显示）——
   充值提交/引擎鉴权用；真址零进仓（os_engine 落本机 localStorage，由公署人页下发）。
   os_call：公署面 POST 桥（Bearer=托管 world_key）——充值三口/引擎投影统一走此口，
   零 CORS 面 · 上游钥永不回传客户端。 */
fn load_world_key() -> Result<Option<String>, String> {
    if let Ok(entry) = keyring::Entry::new(KEY_SERVICE, WORLD_KEY_USER) {
        if let Ok(pw) = entry.get_password() {
            return Ok(Some(pw));
        }
    }
    #[cfg(windows)]
    {
        let path = dpapi_file_world()?;
        if path.exists() {
            let enc = std::fs::read(path).map_err(|e| e.to_string())?;
            let plain = dpapi_unprotect(&enc)?;
            return Ok(Some(String::from_utf8_lossy(&plain).into_owned()));
        }
    }
    Ok(None)
}

#[tauri::command]
fn get_world_key() -> Result<String, String> {
    match load_world_key()? {
        Some(k) if !k.is_empty() => Ok(k),
        _ => Err("本机未托管 world_key——请先在服务册配置口保存（入谱领取 · 明文只现一次）".into()),
    }
}

#[tauri::command]
fn os_call(base: String, path: String, body: Option<String>) -> Result<String, String> {
    let url = format!("{}/{}", base.trim().trim_end_matches('/'), path.trim_start_matches('/'));
    if !url.starts_with("http://") && !url.starts_with("https://") {
        return Err("真址需以 http(s):// 开头".into());
    }
    let key = load_world_key()?.unwrap_or_default();
    let client = reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(30))
        .build().map_err(|e| e.to_string())?;
    let mut req = client.post(&url).header("Content-Type", "application/json");
    if !key.is_empty() { req = req.bearer_auth(&key); }
    if let Some(b) = body {
        req = req.body(b);
    } else {
        req = req.body("{}");
    }
    let resp = req.send().map_err(|e| {
        if e.is_connect() { format!("无法连接 {}（检查真址/网络）", url) }
        else if e.is_timeout() { "请求超时（30s）".to_string() }
        else { e.to_string() }
    })?;
    let status = resp.status().as_u16();
    let text = resp.text().map_err(|e| e.to_string())?;
    if status >= 500 { return Err(format!("公署面异常（HTTP {}）", status)); }
    Ok(text)
}
