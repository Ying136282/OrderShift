
# 批红即触发 · 开工令自动派发（K-ref 件3 · 档位 0 纯代码 · 零模型调用）
# 链路：扫工单登记册批红行 → 校验配套 yaml 件序皮 → 组装开工令（件序+法源+验证点+纪律）
#      → 写 _work/开工令_<单号>.md（执行会话唯一上下文载体）→ 落派发台账留痕
# 纪律：执行会话上下文只装开工令与法源，不带议事厅讨论内容；派发幂等（同单不重派）
import json, os, re, sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "tools", "工单登记册.jsonl")
LEDGER = os.path.join(ROOT, "tools", "开工令派发台账.jsonl")
WORK = os.path.join(ROOT, "_work")
CONV_SRC = os.path.join(ROOT, "cockpit_data.json")

def read_jsonl(p):
    rows = []
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows

def append_row(p, row):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

def extract_yaml_field(yaml_text, field):
    m = re.search(rf"^{field}:\s*(.+)$", yaml_text, re.M)
    return m.group(1).strip() if m else ""

def build_order(reg_row, yaml_path):
    """从 yaml 件序皮组装开工令（唯一来源=件序皮·天然不含议事厅讨论）"""
    with open(yaml_path, "r", encoding="utf-8") as f:
        yaml_text = f.read()
    # 分段提取
    sec = lambda a, b=None: (lambda m: m.group(1) if m else "")(
        re.search(rf"{a}:\s*\n(.*?)(?=\n{b}:|\Z)" if b else rf"{a}:\s*\n(.*)", yaml_text, re.S))
    fayuan = sec("前置法源核验", "件序")
    jianxu = sec("件序", "纪律")
    jilv = sec("纪律", "涉及械目")
    xiemu = sec("涉及械目")
    parts = [
        "# 开工令（机读注入包 · 执行会话唯一上下文载体）",
        "",
        "> 本文件由批红触发器自动生成（档位0纯代码）。新开执行会话上下文只装本令与其列法源，",
        "> 不装议事厅讨论内容；卡点即整会话弃档重开（D1·D7 会话拆分纪律）。零手工粘贴。",
        "",
        "## 工单头",
        "- 工单号：%s" % reg_row.get("单号", ""),
        "- 来源案（批红凭据）：%s" % reg_row.get("来源案", ""),
        "- 执行去向：%s" % reg_row.get("执行去向", ""),
        "- 开工令生成时刻：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "- 件序皮：%s" % os.path.relpath(yaml_path, ROOT),
        "",
        "## 前置法源核验（开工前逐项核对，缺任一件即停回报）",
        fayuan.strip(),
        "",
        "## 件序（按序施工，每件做完即跑该件验证点，同件失败三次停工候裁）",
        jianxu.strip(),
        "",
        "## 施工纪律",
        jilv.strip(),
        "",
        "## 涉及械目",
        xiemu.strip(),
        "",
        "---",
        "任务书名：%s · 工单号：%s" % (extract_yaml_field(yaml_text, "任务书名"), extract_yaml_field(yaml_text, "工单号")),
    ]
    return "\n".join(parts)

def discussion_fragments():
    """议事厅讨论正文片段（用于断言开工令零讨论内容）"""
    frags = []
    try:
        with open(CONV_SRC, "r", encoding="utf-8") as f:
            data = json.load(f)
        for c in (data.get("conv") or {}).get("r1", [])[:3]:
            t = (c.get("t") or "").strip()
            if len(t) >= 12:
                frags.append(t[:20])
    except Exception:
        pass
    return frags

def main():
    reg_rows = read_jsonl(REG)
    dispatched = {r.get("单号") for r in read_jsonl(LEDGER) if r.get("行型") == "派发行"}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    results = []
    for row in reg_rows:
        no = row.get("单号", "")
        src = row.get("来源案", "")
        st = row.get("状态", "")
        # 触发条件：批红凭据在案（来源案含「批红」）+ 状态=施工中 + 未派发
        if not no or no in dispatched or "批红" not in src or st != "施工中":
            continue
        # 配套 yaml：_work/ 下按单号或方案稿名匹配
        yaml_path = None
        m = re.search(r"《([\u4e00-\u9fffA-Za-z0-9_]+)\.md》", src)
        cands = []
        if m:
            cands.append(os.path.join(WORK, m.group(1) + "_件序皮.yaml"))
        cands.append(os.path.join(WORK, "four_grid_plan.yaml"))
        for c in cands:
            if os.path.exists(c):
                yaml_path = c
                break
        if not yaml_path:
            append_row(LEDGER, {"行型": "受阻行", "单号": no, "时刻": now,
                                "受阻事实": "配套 yaml 件序皮未检出，触发链路停不派发（D3 不无声消失）",
                                "凭据": "批红触发器档位0"})
            results.append((no, "受阻：无配套件序皮"))
            continue
        order_text = build_order(row, yaml_path)
        order_path = os.path.join(WORK, "开工令_%s.md" % no.replace("-", "-"))
        with open(order_path, "w", encoding="utf-8") as f:
            f.write(order_text)
        # 零讨论内容断言
        leaks = [fr for fr in discussion_fragments() if fr in order_text]
        append_row(LEDGER, {
            "行型": "派发行", "单号": no, "时刻": now,
            "开工令": os.path.relpath(order_path, ROOT),
            "件序皮": os.path.relpath(yaml_path, ROOT),
            "三步链路": "批红识别→开工令生成→新会话建立（注入包即会话上下文载体）",
            "上下文纪律": "执行会话只装开工令+法源清单·零议事厅讨论内容·零手工粘贴",
            "零讨论断言": "PASS" if not leaks else "FAIL 泄入讨论片段",
            "凭据": "工单登记册批红行（%s）" % src[:40],
        })
        results.append((no, "派发：%s%s" % (os.path.relpath(order_path, ROOT),
                        "（零讨论断言FAIL）" if leaks else "")))
    if not results:
        print("无新批红工单待派发（幂等·全部已派或未达触发条件）")
    for no, msg in results:
        print("[%s] %s" % (no, msg))
    # 零讨论断言若有 FAIL 以退出码示警
    return 1 if any("FAIL" in msg for _, msg in results) else 0

if __name__ == "__main__":
    sys.exit(main())
