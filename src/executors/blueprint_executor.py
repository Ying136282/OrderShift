
# -*- coding: utf-8 -*-
"""工部执行器 blueprint_executor.py v0（二期 W37/D03 收编 @console43，trial 至 2027-05-21）
蓝图预审机器起草：机构信箱触发（org_inbox/gongbu 五段信内嵌蓝图 JSON）→ 判分器体检出卡
（check_world_contract v0.7.0 --audit-file 快照路径——读口凭据闸走快照，W31 先例）→
组装 blueprint_review 提交（/api/gongbu 结构闸原样，gongbu deputy 机构钥服务端内联）→
blueprint_book 只增入册 → 回执信。
触发信协议（type=deliver，body 含「工部@blueprint_executor」标记，五段制）：
  要求段内嵌蓝图 JSON（{…}），可选 audit_snap=world_id（判分器体检对象，缺省 registry 本体）。
自动化级别 L1：review 段机器起草；管理席终审不变；assembly_supervise/probe_accept 段序闸原样。
回滚件：预审退回人工（blueprint_book 只增不删可溯）。
红线：不直写任何共享簿（blueprint_book 由 registry 端点写）；钥不入对话不入日志。
用法：python blueprint_executor.py --once"""
import json
import re
import subprocess
import sys
import time

SSH = ["ssh", "-i", r"<SSH_KEY_PATH>",
       "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "user@example-host"]
LOCAL_CHECKER = r"D:\AIpython\标准世界\check_world_contract.py"
STATE_FILE = r"blueprint_executor_state.json"
EXEC_ID = "工部@blueprint_executor"
ORG = "gongbu"


def _remote(script):
    p = subprocess.run(SSH + ["bash -s"], input=script.encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace").strip()
    if err:
        print("STDERR:", err[:300])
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


def poll_full():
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


def extract_bp(body):
    """括号配平提取首个含 blueprint_id 的 JSON 对象（蓝图含嵌套 {}，非贪婪正则会截断）。"""
    s = body or ""
    for start in [m.start() for m in re.finditer(r"\{", s)]:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(s)):
            c = s[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    frag = s[start:i + 1]
                    try:
                        d = json.loads(frag)
                    except ValueError:
                        break           # 该起点不是合法 JSON——换下一个起点
                    if isinstance(d, dict) and d.get("blueprint_id"):
                        return d
                    break
    return None


def checker_run():
    """判分器快照体检（服务端）：gov 钥拉本体快照 → --audit-file 出卡。返回 (exit, card, err)。"""
    script = r'''
set +e
K=$(cat $HOME/.keys/example_key)
TS=$(date +%Y%m%d_%H%M%S)
curl -s -H "X-Voice-Key: $K" http://127.0.0.1:8090/api/ontology > /tmp/bp_snap_$TS.json
BYTES=$(wc -c < /tmp/bp_snap_$TS.json)
if [ "$BYTES" -lt 100 ]; then echo "SNAPFAIL bytes=$BYTES"; exit 0; fi
python3 /opt/registry/executors/check_world_contract.py --audit-file /tmp/bp_snap_$TS.json --out /tmp/bp_card_$TS.json > /tmp/bp_out_$TS.txt 2>&1
EC=$?
echo "CHECKER_EXIT=$EC SNAP=/tmp/bp_snap_$TS.json CARD=/tmp/bp_card_$TS.json BYTES=$BYTES"
cat /tmp/bp_card_$TS.json 2>/dev/null
'''
    out = _remote(script)
    m = re.search(r"CHECKER_EXIT=(-?\d+)", out)
    ec = int(m.group(1)) if m else 99
    card = None
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and '"checker_version"' in line:
            try:
                card = json.loads(line)
            except ValueError:
                pass
            break
    return ec, card, out[:300]


def submit_review(bp):
    payload = json.dumps({"action": "blueprint_review", "blueprint": bp}, ensure_ascii=False)
    payload = payload.replace("'", "'\\''")
    script = r'''
python3 - <<'PYEOF'
import json, sys, urllib.request
key = open('/root/.orgkey_gongbu', encoding='utf-8').read().strip()
req = urllib.request.Request("http://127.0.0.1:8090/api/gongbu",
                             data='__PAYLOAD__'.encode('utf-8'), method="POST")
req.add_header("Content-Type", "application/json")
req.add_header("X-Voice-Key", key)
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(resp.read().decode("utf-8", "replace"))
except Exception as e:
    code = getattr(e, "code", 0)
    detail = e.read().decode("utf-8", "replace")[:250] if hasattr(e, "read") else str(e)
    print(json.dumps({"ok": False, "http": code, "error": detail}, ensure_ascii=False))
PYEOF
'''.replace("__PAYLOAD__", payload)
    out = _remote(script).strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {"ok": False, "error": "no json: " + out[:200]}


def verify_book(bp_id):
    script = r'''
python3 - <<'PYEOF'
import json
rows = []
try:
    rows = [json.loads(x) for x in open('/opt/registry/blueprint_book.jsonl', encoding='utf-8') if x.strip()]
except OSError:
    pass
hit = [r for r in rows if r.get('blueprint_id') == '__BPID__' and r.get('kind') == 'blueprint_review']
print(json.dumps(hit[-1] if hit else {}, ensure_ascii=False))
PYEOF
'''.replace("__BPID__", bp_id)
    out = _remote(script).strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {}


def send_receipt(to, body):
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


def run_once():
    st = load_state()
    mails = poll_full()
    triggers = [m for m in mails
                if m.get("type") == "deliver"
                and EXEC_ID in (m.get("body") or "")
                and (m.get("ts") or 0) > st.get("last_ts", 0)
                and (m.get("from") or "") != ORG]
    if not triggers:
        print(json.dumps({"ok": True, "note": "无新触发信", "seen": len(mails)}, ensure_ascii=False))
        return
    m = triggers[0]
    mid, frm = m.get("id"), m.get("from")
    bp = extract_bp(m.get("body") or "")
    if not bp:
        r = send_receipt(frm, "【回执·不受理】%s：来信 #%s 未解析出蓝图 JSON（要求段内嵌 {…} 含 blueprint_id）"
                                "——请补正重递。——%s" % (EXEC_ID, mid, EXEC_ID))
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "result": "no_blueprint", "receipt": r.get("ok")})
        save_state(st)
        return
    ec, card, raw = checker_run()
    cv = (card or {}).get("checker_version", "?")
    print("checker exit=%s version=%s" % (ec, cv))
    if ec != 0 or not card:
        r = send_receipt(frm, "【回执·不受理】%s：来信 #%s 蓝图 %s 判分器体检未过（exit=%s）——"
                                "预审退回人工核处（回滚件：blueprint_book 只增不删可溯）。——%s"
                                % (EXEC_ID, mid, bp.get("blueprint_id"), ec, EXEC_ID))
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "bp": bp.get("blueprint_id"), "result": "checker_fail", "exit": ec})
        save_state(st)
        return
    sub = submit_review(bp)
    print("submit:", json.dumps(sub, ensure_ascii=False)[:400])
    if sub.get("ok"):
        rv = sub.get("review") or {}
        book = verify_book(bp.get("blueprint_id") or "")
        receipt = ("【回执】%s 已受理来信 #%s——蓝图预审机器起草完成：\n"
                   "  blueprint_id=%s 户名=%s\n"
                   "  判分器 v%s --audit-file 快照体检 exit=0\n"
                   "  结构闸 verdict=%s findings=%s\n"
                   "  blueprint_book 入册=%s（只增不删）\n"
                   "  review 段序闸原样——管理席终审不变；assembly_supervise/probe_accept 依序。"
                   "——%s（蓝图执行器 · 示例编制）"
                   % (EXEC_ID, mid, rv.get("blueprint_id"), rv.get("户名"),
                      cv, rv.get("verdict"),
                      json.dumps(rv.get("findings") or [], ensure_ascii=False)[:160],
                      bool(book), EXEC_ID))
        r = send_receipt(frm, receipt)
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "bp": bp.get("blueprint_id"),
                                "verdict": rv.get("verdict"), "checker": cv,
                                "receipt_ok": r.get("ok"), "ts": int(time.time())})
        save_state(st)
        print("book:", json.dumps(book, ensure_ascii=False)[:300])
    else:
        st["last_ts"] = m.get("ts") or int(time.time())
        st["processed"].append({"mail": mid, "bp": bp.get("blueprint_id"),
                                "result": "submit_fail", "err": str(sub.get("error"))[:150]})
        save_state(st)
        send_receipt(frm, "【回执】%s：来信 #%s 提交未成（%s）——转人工。——%s"
                     % (EXEC_ID, mid, str(sub.get("error"))[:120], EXEC_ID))


if __name__ == "__main__":
    run_once()
