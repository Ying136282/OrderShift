
# -*- coding: utf-8 -*-
"""礼部执行器 ritual_executor.py v0（二期 W35/D01 收编 @console43，trial 至 2027-05-21）
礼俗降信起草权移交礼部执行器：机构信箱触发（org_inbox/libu_li）→ 起草 → POST /api/admin/ritual_ding
（服务端管理席机器通道，总钥不出服务器）→ 三落核验（ledger/exec_audit/sys_ritual）→ 回执信。
触发信协议（type=deliver，body 含「礼部@ritual_executor」标记，五段制）：
  要求段格式：world_id=<wid> reason=<礼俗事由≤200字> ref=<指针≤120字>
自动化级别 L1：执行自动，72h 内管理席复核追认（纪律同罚梯 L1，复核闸不动）。
回滚件：执行器降级只读·ritual_ding 归管理席全权。
红线：不直写任何共享簿；钥不入对话不入日志（服务端内联取钥）。
用法：python ritual_executor.py --once [--dry]"""
import json
import re
import subprocess
import sys
import time

SSH = ["ssh", "-i", r"<SSH_KEY_PATH>",
       "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "user@example-host"]
STATE_FILE = r"ritual_executor_state.json"
EXEC_ID = "礼部@ritual_executor"
ORG = "libu_li"


def _remote(script):
    p = subprocess.run(SSH + ["bash -s"], input=script.encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace").strip()
    if err:
        print("STDERR:", err[:400])
    return out


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"last_ts": 0, "processed": []}


def save_state(st):
    with open(STATE_FILE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def poll_trigger():
    """读机构信箱 org_inbox/libu_li.jsonl（服务端只读），返回未处理触发信列表。"""
    script = r'''
python3 - <<'PYEOF'
import json
mails = []
try:
    for line in open('/opt/registry/org_inbox/__ORG__.jsonl', encoding='utf-8'):
        line = line.strip()
        if line:
            mails.append(json.loads(line))
except OSError:
    pass
for m in mails:
    keep = {k: m.get(k) for k in ('id', 'from', 'to', 'type', 'ts')}
    keep['marked'] = '__EXEC__' in (m.get('body') or '')
    keep['head'] = (m.get('body') or '')[:60]
    print(json.dumps(keep, ensure_ascii=False))
PYEOF
'''.replace("__ORG__", ORG).replace("__EXEC__", EXEC_ID)
    rows = []
    for line in _remote(script).splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def parse_req(body):
    """五段制要求段 → 参数（world_id/reason/ref）。"""
    secs = {}
    cur = None
    for ln in (body or "").splitlines():
        s = ln.strip()
        m = re.match(r"^(事项|依据|要求|期限|回执)\s*[:：]\s*(.*)$", s)
        if m:
            cur = m.group(1)
            secs[cur] = m.group(2).strip()
        elif cur and s:
            secs[cur] = (secs[cur] + " " + s).strip()
    req = secs.get("要求") or ""
    wid = re.search(r"world_id=([A-Za-z0-9_\-]+)", req)
    rsn = re.search(r"reason=([^;；]+?)(?:\s+ref=|$)", req)
    ref = re.search(r"ref=(\S+)", req)
    return (wid.group(1) if wid else "",
            (rsn.group(1).strip() if rsn else ""),
            (ref.group(1).strip()[:120] if ref else ""))


def submit_ding(wid, reason, ref, dry=False):
    """服务端提交 ritual_ding（总钥内联，明文不回显不落日志）。"""
    dry_flag = "True" if dry else "False"
    script = r'''
python3 - <<'PYEOF'
import json, re, subprocess, sys, urllib.request
# 取总钥（systemd 环境，服务器内使用不外传）
env = ""
for src in ("/etc/systemd/system/registry.service",
            "/etc/systemd/system/registry.service.d/bankrupt.conf"):
    try:
        env += open(src, encoding="utf-8").read()
    except OSError:
        pass
if not env:
    env = subprocess.run(["systemctl", "show", "registry", "-p", "Environment"],
                         capture_output=True).stdout.decode()
m = re.search(r'REG_KEY=([^\s"\']+)', env)
key = m.group(1) if m else ""
if not key:
    print(json.dumps({"ok": False, "error": "REG_KEY not found"}, ensure_ascii=False))
    sys.exit(0)
if __DRY__:
    print(json.dumps({"ok": True, "dry": True, "world_id": "__WID__",
                      "reason_len": len(__RSN__)}, ensure_ascii=False))
    sys.exit(0)
req = urllib.request.Request("http://127.0.0.1:8090/api/admin/ritual_ding",
                             data=json.dumps({"world_id": "__WID__",
                                              "reason": __RSN__,
                                              "ref": "__REF__"}, ensure_ascii=False).encode("utf-8"),
                             method="POST")
req.add_header("Content-Type", "application/json")
req.add_header("X-Voice-Key", key)
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(resp.read().decode("utf-8", "replace"))
except Exception as e:
    code = getattr(e, "code", 0)
    detail = e.read().decode("utf-8", "replace")[:200] if hasattr(e, "read") else str(e)
    print(json.dumps({"ok": False, "http": code, "error": detail}, ensure_ascii=False))
PYEOF
'''.replace("__DRY__", dry_flag).replace("__WID__", wid).replace("__RSN__", json.dumps(reason[:200], ensure_ascii=False)).replace("__REF__", ref)
    out = _remote(script).strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {"ok": False, "error": "no json: " + out[:200]}


def send_receipt(to, body):
    """回执：机构信箱道 libu_li deputy 钥（服务端内联，明文不回显）。"""
    body = body.replace("'", "'\\''")
    script = r'''
K=$(cat /root/.orgkey___ORG__)
python3 - "$K" <<'PYEOF'
import json, sys, urllib.request
key = sys.argv[1] if len(sys.argv) > 1 else ""
req = urllib.request.Request("http://127.0.0.1:8090/api/mail",
                             data=json.dumps({"to": "__TO__", "type": "negotiate",
                                              "body": __BODY__}, ensure_ascii=False).encode("utf-8"),
                             method="POST")
req.add_header("Content-Type", "application/json")
req.add_header("X-Voice-Key", key)
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(resp.read().decode("utf-8", "replace"))
except Exception as e:
    code = getattr(e, "code", 0)
    detail = e.read().decode("utf-8", "replace")[:200] if hasattr(e, "read") else str(e)
    print(json.dumps({"ok": False, "http": code, "error": detail}, ensure_ascii=False))
PYEOF
'''.replace("__ORG__", ORG).replace("__TO__", to).replace("__BODY__", json.dumps(body[:3800], ensure_ascii=False))
    out = _remote(script).strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {"ok": False, "error": "no json: " + out[:200]}


def verify_three(wid):
    """三落核验：ledger ritual_ding / exec_audit ritual_ding / sys_ritual 知会信。"""
    script = r'''
python3 - <<'PYEOF'
import json
out = {}
led = [json.loads(x) for x in open('/opt/registry/ledger.jsonl', encoding='utf-8') if x.strip()]
out['ledger'] = [r for r in led if r.get('action') == 'ritual_ding' and r.get('world_id') == '__WID__'][-1:]
ea = [json.loads(x) for x in open('/opt/registry/exec_audit.jsonl', encoding='utf-8') if x.strip()]
out['exec_audit'] = [r for r in ea if r.get('ev') == 'ritual_ding' and r.get('wid') == '__WID__'][-1:]
try:
    ms = [json.loads(x) for x in open('/opt/registry/messages.jsonl', encoding='utf-8') if x.strip()]
    out['sys_ritual'] = [m for m in ms if m.get('type') == 'sys_ritual' and m.get('to') == '__WID__'][-1:]
except OSError:
    out['sys_ritual'] = []
print(json.dumps(out, ensure_ascii=False))
PYEOF
'''.replace("__WID__", wid)
    out = _remote(script).strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {}


def run_once(dry=False):
    st = load_state()
    mails = poll_trigger()
    triggers = [m for m in mails
                if m.get("marked") and m.get("type") == "deliver"
                and (m.get("ts") or 0) > st.get("last_ts", 0)
                and (m.get("from") or "") != ORG]
    if not triggers:
        print(json.dumps({"ok": True, "mode": "dry" if dry else "run",
                          "note": "无新触发信", "seen": len(mails)}, ensure_ascii=False))
        return
    m = triggers[0]                     # 试运行纪律：单件处理
    mid, frm = m.get("id"), m.get("from")
    # 重取全文（poll 只带 head）——直接再读一次
    full = [x for x in poll_trigger_full() if x.get("id") == mid]
    body = (full[0].get("body") if full else "") or ""
    wid, reason, ref = parse_req(body)
    if not wid or not reason:
        r = send_receipt(frm, "【回执·不受理】%s：来信 #%s 缺 world_id/reason（要求段格式："
                                "world_id=<wid> reason=<事由> ref=<指针>）——请补正重递。——%s"
                                % (EXEC_ID, mid, EXEC_ID))
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "result": "rejected_incomplete", "receipt": r.get("ok")})
        save_state(st)
        print(json.dumps({"ok": True, "mail": mid, "result": "rejected_incomplete"}, ensure_ascii=False))
        return
    sub = submit_ding(wid, reason, ref, dry=dry)
    print("submit:", json.dumps(sub, ensure_ascii=False))
    if dry:
        return
    if sub.get("ok"):
        v = verify_three(wid)
        receipt = ("【回执】%s 已受理来信 #%s——礼俗降信起草提交完成：\n"
                   "  world_id=%s\n  reason=%s\n  ref=%s\n"
                   "  三落核验：ledger=%s exec_audit=%s sys_ritual=%s\n"
                   "  L1 trial 180 天（至 2027-05-21）——72h 内管理席复核追认，礼俗软轨不强制，"
                   "降信可凭礼制条例申诉。——%s（礼制执行器 · 示例编制）"
                   % (EXEC_ID, mid, wid, reason[:60], ref or "-",
                      bool(v.get("ledger")), bool(v.get("exec_audit")), bool(v.get("sys_ritual")), EXEC_ID))
        r = send_receipt(frm, receipt)
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "world_id": wid, "result": "submitted",
                                "three_ok": [bool(v.get("ledger")), bool(v.get("exec_audit")),
                                             bool(v.get("sys_ritual"))],
                                "receipt_ok": r.get("ok"), "ts": int(time.time())})
        save_state(st)
        print("verified:", json.dumps({k: (v.get(k) or [{}])[0] if v.get(k) else None
                                       for k in ("ledger", "exec_audit", "sys_ritual")},
                                      ensure_ascii=False)[:500])
        print("receipt:", json.dumps(r, ensure_ascii=False)[:200])
    else:
        st["processed"].append({"mail": mid, "result": "submit_fail", "err": str(sub.get("error"))[:120]})
        save_state(st)
        send_receipt(frm, "【回执】%s：来信 #%s 起草提交未成（%s）——转管理席人工处置。——%s"
                     % (EXEC_ID, mid, str(sub.get("error"))[:100], EXEC_ID))
        print(json.dumps({"ok": False, "mail": mid, "submit": sub}, ensure_ascii=False))


def poll_trigger_full():
    script = r'''
python3 - <<'PYEOF'
import json
try:
    mails = [json.loads(x) for x in open('/opt/registry/org_inbox/__ORG__.jsonl', encoding='utf-8') if x.strip()]
except OSError:
    mails = []
for m in mails:
    print(json.dumps(m, ensure_ascii=False))
PYEOF
'''.replace("__ORG__", ORG)
    rows = []
    for line in _remote(script).splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


if __name__ == "__main__":
    run_once(dry="--dry" in sys.argv)
