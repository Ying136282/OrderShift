// OrderShift 桌面壳库入口（v0.2.0）：装载 src/ui 静态界面 + LLM 连通命令
// 涉钥纪律：API Key 零明文零日志零上传——凭据管理器优先，DPAPI 加密文件回退；界面只显尾四位
// 对话纪律：对话内容仅进内存不上台账（v0.2 口径家主已裁）
use serde::{Deserialize, Serialize};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            save_api_key,
            test_llm,
            llm_chat,
            list_models
        ])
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
