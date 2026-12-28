#
#  origin: winner234/tools/cockpit_daemon.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""公署守护进程：定时器 + 事件驱动，房间自动运行、主动汇报、监察矛盾自动递案。
定时：按 cockpit_schedule.json 每房 every_min 自动执行 task（岗位卡取自 cockpit_rooms.json）；
事件：watch 目录变动 → 立即触发监察席巡检；
递案：监察席巡检发现异常句 → 自动起草递案稿（委员会制，裁决栏留白待家督批红）；
迟应：@句超 24h 未应答 → 机械岗标「迟应」上厅公示（大厅信息交换规约第三条）；
产出：公署驾驶舱_daemon.js（页面 ⟳ 刷新后各房间显示〔自动〕汇报）。
模型：secrets 授权（allow=true）走真模型；否则模板汇总。排程与 watch 热更新，无需重启。"""
import json, os, re, time, glob, sys, hashlib, urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import cockpit_write_gate as wgate  # 写口白名单闸（G-ref）：同闸同源，每次调用重读 gates 文件
from cockpit_case_drafter import scan_anomalies, draft_for
from cockpit_speaker_drafter import speaker_tick, scan_handovers
TZ = timezone(timedelta(hours=8))
WATCH_DEBOUNCE_S = 300  # watch 事件去抖窗（G-ref 件2）：窗内变动合并，窗口过后自动触发一次

def now(): return datetime.now(TZ)
def stamp(): return now().strftime('%Y-%m-%d %H:%M')

def secrets():
    try:
        j = json.load(open(os.path.join(DIR, 'cockpit_secrets.local.json'), encoding='utf-8'))
        return j if j.get('allow') else {}
    except Exception:
        return {}

def data():
    try:
        return json.load(open(os.path.join(ROOT, '公署驾驶舱_data.json'), encoding='utf-8'))
    except Exception:
        return {}

def schedule():
    try:
        return json.load(open(os.path.join(DIR, 'cockpit_schedule.json'), encoding='utf-8'))
    except Exception:
        return {'rooms': [{'room': 'r14', 'name': '秘书席', 'every_min': 60, 'task': '总结最新大厅动态'}],
                'watch': ['audit_reports/*.json']}

SYS_TPL = '你是公署%s（房间岗），只服务署长本人。全厅只读，禁批红禁执行禁代签。主动汇报简洁：先一句结论再列要点，带凭据。本次任务：%s'

def rooms():
    try:
        return json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8')).get('rooms', {})
    except Exception:
        return {}

def _gl():
    """_共律 读数（G-ref 件1·只换存放层）：读不到返回空串不阻断。"""
    try:
        return json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8')).get('_共律', '') or ''
    except Exception:
        return ''

def room_sys(rm):
    r = rooms().get(rm.get('room', ''), {})
    base = r.get('sys') or SYS_TPL % (rm.get('name', '席位'), rm.get('task', '主动汇报'))
    glc = _gl()
    return (glc + base) if glc else base

def room_rows(rm, d):
    """ctx 按房过滤（G-ref 件1·A2 房卡声明+A3 保底+字节预算折叠·G-ref 件4
    比例可配）：房卡 ctx_filter 关键词命中台账行，从最近命中往回收行，总字节不超基线 ctx
    （台账末 30 取前 25 行拼串）× 房卡顶层 _ctx_budget_pct（缺省 100=基线）；
    无声明房口径不变（台账末 30 行）；命中不足 8 行回落台账末 30 行（A3 保底防漏行失明）。
    匹配串取 s[0..4]（主语/动词/对象/凭据/结果），不含 nl 投影。只读不改台账。"""
    sents = d.get('sents', [])
    try:
        _all = json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8'))
    except Exception:
        _all = {}
    kws = (_all.get('rooms', {}).get(rm.get('room', ''), {}) or {}).get('ctx_filter') or []
    if not kws:
        return sents[-30:]
    hit = [r for r in sents if any(k in ' '.join(r.get('s', [])[:5]) for k in kws)]
    if len(hit) < 8:
        return sents[-30:]

    def _line(r):
        return '%s %s%s%s→%s %s' % (r['day'], r['s'][0], r['s'][1], r['s'][2], r['s'][3], r['s'][4])
    budget = len('\n'.join(_line(r) for r in sents[-30:][:25]).encode('utf-8'))
    budget = int(budget * (_all.get('_ctx_budget_pct', 100) or 100) / 100)
    out, used = [], 0
    for r in reversed(hit):
        b = len((_line(r) + '\n').encode('utf-8'))
        if used + b > budget or len(out) >= 25:
            break
        out.append(r)
        used += b
    return list(reversed(out))

def _calllog(器, 口, pb, rb, ms, ok,回落=''):
    """模型调用元数据日志（G-ref·r15 效能考成数据源）：只记元数据零正文零钥值·只加行。"""
    try:
        with open(os.path.join(DIR, '模型调用日志.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': stamp(), '器': 器, '口': 口, 'prompt_bytes': pb, '响应_bytes': rb,
                                '时延ms': ms, '成败': ok, '回落': 回落}, ensure_ascii=False) + '\n')
    except Exception:
        pass

def model_answer(sec, sysp, task, rows, room=''):
    ctx = '\n'.join('%s %s%s%s→%s %s' % (r['day'], r['s'][0], r['s'][1], r['s'][2], r['s'][3], r['s'][4])
                    for r in rows[:25]) or '（无台账行）'
    body = json.dumps({'model': sec.get('model') or 'local', 'temperature': 0.3, 'max_tokens': 400,
                       'messages': [{'role': 'system', 'content': sysp},
                                    {'role': 'user', 'content': '本次任务：%s\n最新台账行：\n%s\n\n请完成主动汇报任务。' % (task, ctx)}]}).encode()
    t0 = time.time()
    try:
        req = urllib.request.Request(sec['model_url'].rstrip('/') + '/v1/chat/completions', data=body,
                                     headers={'Content-Type': 'application/json',
                                              'Authorization': 'Bearer ' + str(sec.get('model_key') or '')})
        with urllib.request.urlopen(req, timeout=60) as resp:
            j = json.loads(resp.read().decode('utf-8'))
        ans = j['choices'][0]['message']['content'].strip()
    except Exception as e:
        _calllog('daemon', room, len(body), 0, int((time.time() - t0) * 1000), False, type(e).__name__)
        raise
    _calllog('daemon', room, len(body), len(ans.encode('utf-8')), int((time.time() - t0) * 1000), True)
    return ans

def tpl_answer(persona, d):
    sents = d.get('sents', [])
    days = sorted({r['day'] for r in sents})
    last = days[-1] if days else ''
    tod = [r for r in sents if r['day'] == last]
    od = [r for r in tod if r['s'][5] > 0]
    reps = [x for x in d.get('reports', []) if x.get('day')]
    out = '%s自动汇报（%s）：今日 %d 句，在途/异常 %d 条。' % (persona, last[5:] if last else '', len(tod), len(od))
    if od:
        out += '\n' + '\n'.join('· 需关注：%s%s%s（%s）' % (r['s'][0], r['s'][1], r['s'][2], r['s'][4]) for r in od[:3])
    elif tod:
        out += '\n' + '\n'.join('· %s%s%s 已闭环' % (r['s'][0], r['s'][1], r['s'][2]) for r in tod[:3])
    if reps:
        out += '\n· 最新报告：%s（%s）' % (reps[0]['t'], reps[0]['day'])
    return out + '〔模板〕'

def gate_ok(room, port, action):
    """席位写口过闸（G-ref，同闸同源热生效）：拒绝留痕（wgate 落流水）并跳过该动作。
    闸管席位身分的写口调用；守护进程机械投影道（emit 大厅句·三账滞单）不属席位写口，不过闸。"""
    if wgate.pass_gate(room, port):
        return True
    print('[%s] 写口被闸拒绝：%s×%s（口不在白名单），%s 跳过' % (stamp(), room, port, action))
    return False

# ── 停工令冻结（械·G-ref 件1）：daemon 读停工令册自限——该房最新行状态=停工中
# 则本轮跳过该房值守动作与写口（留痕「停工中候裁」）；只停不判；解封=家主令→监察岗代录追加解封行
# （加行不改行·每房取最新行定状态）；真册路径 tools/停工令册.jsonl；册缺或读失败不阻断值守（空真册行为零变化）。
停工令册_FP = os.path.join(DIR, '停工令册.jsonl')

def freeze_check(room, ledger_path):
    """读停工令册该房最新数据行：状态=停工中 → True（本轮跳过值守动作与写口）；
    册缺/无该房行/最新行=解封 → False（行为不变）。只读零写口。"""
    try:
        last = None
        for l in open(ledger_path, encoding='utf-8'):
            try:
                j = json.loads(l)
            except Exception:
                continue
            if j.get('行型') == '册说明':
                continue
            if j.get('房') == room:
                last = j
            if str(j.get('范围', '')) in ('全局', room):  # G-ref 件2：范围判读补行（承 G-ref freeze_gate 同款口径·（房==该房）或（范围∈{全局,该房}）取最新行·既有判读行逐字不动）
                last = j
        return bool(last) and str(last.get('状态', '')) == '停工中'
    except Exception:
        return False

def run_room(rm, d, sec):
    if sec.get('model_url'):
        try:
            return model_answer(sec, room_sys(rm), rm.get('task', '主动汇报'), room_rows(rm, d), rm.get('room', ''))
        except Exception as e:
            return tpl_answer(rm.get('name', '席位'), d) + '\n（模型不可达：%s）' % type(e).__name__
    return tpl_answer(rm.get('name', '席位'), d)

def guard_cases(d):
    """矛盾自动递案：异常句 → 自动起草递案稿，返回递案行列表。"""
    lines = []
    for r in scan_anomalies(d.get('sents', [])):
        fn = draft_for(r)
        if fn:
            lines.append('〔递案〕发现矛盾已自动起草递案稿：%s（裁决栏留白，候家督批红）' % fn)
    return lines

REG_ONT = 'http://example.com:8090/api/ontology'

def ontology_face_audit(j):
    """变更面对账钩子（蓝图单规约 第十二条·G-ref 件三）：验收中蓝图单拉 registry
    本体卡实体集与申报变更面文本比对出对账句上厅（打卡效果）；读口不可达出缺械句候人工对账；
    只读零写口，钥读文件不回显（同 builder _reg_get 惯例）。"""
    face = j.get('本体变更面') or {}
    declared = []
    for v in face.values():
        if isinstance(v, list):
            declared += [str(x) for x in v]
        elif isinstance(v, dict):
            declared += [str(x) for x in v.values()]
    try:
        with open(os.path.join(ROOT, 'keyfile.txt'), encoding='utf-8') as f:
            key = f.read().strip()
        req = urllib.request.Request(REG_ONT, headers={'X-Voice-Key': key})
        with urllib.request.urlopen(req, timeout=10) as resp:
            ents = [str(e.get('name', '')) for e in json.loads(resp.read().decode('utf-8')).get('entities', [])]
    except Exception as e:
        return '本体读口不可达（%s）·候人工对账' % type(e).__name__
    outside = [e for e in ents if e and e not in '|'.join(declared)]
    return '申报 %d 项·本体卡实体 %d（%s）·申报面外 %d（强判定归总回单判分器）' % (
        len(declared), len(ents), ' '.join(ents[:4]), len(outside))

def pudan_accounts():
    """四账之第四账（蓝图单规约 第十二条·G-ref 件三）：蓝图单超期未销 · 熔断未处置；
    另查懒账旗（预算未耗×判据未达×时限将超三条件齐自动打旗上厅·预算是上限不是目标）
    与变更面对账钩子（蓝图单状态=验收中时比对申报面与实际本体）。"""
    fp = os.path.join(DIR, '工单登记册.jsonl')
    over, fused, lazy, audit = [], [], [], []
    if not os.path.exists(fp):
        return over, fused, lazy, audit
    today = now().strftime('%Y-%m-%d')
    for line in open(fp, encoding='utf-8'):
        try:
            j = json.loads(line)
        except Exception:
            continue
        if j.get('行型') != '蓝图单' or j.get('定义行'):
            continue
        pid = j.get('蓝图单号', '?')
        st = j.get('状态', '')
        rb = j.get('资源边界') or {}
        deadline = str(rb.get('时限', ''))[:10]
        if st in ('已批红', '执行中') and deadline and deadline < today:
            over.append(pid)  # 四账·蓝图单超期未销（时限已过仍未销账）
        if st in ('停工候裁', '熔断') and '已处置' not in str(j.get('处置', '')):
            fused.append(pid)  # 四账·熔断未处置（停工≠终止·候裁处置缺）
        if st in ('已批红', '执行中'):
            try:
                unspent = float(str(rb.get('已耗', '') or 0)) < float(str(rb.get('预算上限', '') or 0))
            except ValueError:
                unspent = False
            not_reached = str(j.get('判据核验', '未达')) != '全PASS'
            try:
                left = (datetime.strptime(deadline, '%Y-%m-%d').date() - now().date()).days
            except ValueError:
                left = None
            if unspent and not_reached and left is not None and 0 <= left <= 2:
                lazy.append(pid)  # 懒账旗：三条件齐自动打旗上厅
        if st == '验收中':
            audit.append('%s：%s' % (pid, ontology_face_audit(j)))
    return over, fused, lazy, audit

def sanzhang(d, state, sch):
    """巡检单四账（《运行总纲》第六环+蓝图单规约 第十二条）：工单超期未销 · 值班单漏班 ·
    异常句未处置 · 蓝图单超期未销/熔断未处置，另查懒账旗与变更面对账，汇总一句上厅。"""
    # 一账：工单超期未销（开出超 24h 仍未销账）→ 机械岗标「滞单」写回登记册（《工单条》状态枚举）
    wo_fp = os.path.join(DIR, '工单登记册.jsonl')
    wo_over = []
    if os.path.exists(wo_fp):
        today = now().strftime('%Y-%m-%d')
        lines = open(wo_fp, encoding='utf-8').readlines()
        out_lines, changed = [], False
        for line in lines:
            try:
                j = json.loads(line)
            except Exception:
                out_lines.append(line)
                continue
            if j.get('状态') in ('开出', '执行中') and str(j.get('开出', ''))[:10] and str(j['开出'])[:10] < today:
                j['状态'] = '滞单'
                wo_over.append(j.get('单号', '?'))
                changed = True
                out_lines.append(json.dumps(j, ensure_ascii=False) + '\n')
            else:
                out_lines.append(line)
        if changed:
            open(wo_fp, 'w', encoding='utf-8').writelines(out_lines)
    # 二账：值班单漏班（已跑过班的席位，两倍周期无产出）
    late_rooms = []
    for rm in sch.get('rooms', []):
        key = rm['room']
        if key in state:
            if now().timestamp() - state[key] > rm.get('every_min', 60) * 60 * 2:
                late_rooms.append(rm.get('name', key))
    # 三账：异常句未处置（s[5]==2 且状态栏无处置标记）
    sents = d.get('sents', [])
    bad = [r for r in sents if len(r.get('s', [])) > 5 and r['s'][5] == 2
           and not any(k in r['s'][4] for k in ('已处置', '已闭环', '已销账', '已转办'))]
    p_over, p_fused, p_lazy, p_audit = pudan_accounts()
    if wo_over or late_rooms or bad or p_over or p_fused or p_lazy or p_audit:
        s = ('四单对账：工单超期未销 %d（%s）；值班单漏班 %d（%s）；异常句未处置 %d；'
             '蓝图单超期未销 %d（%s）；熔断未处置 %d（%s）。'
             % (len(wo_over), ' '.join(wo_over[:3]) or '—', len(late_rooms), ' '.join(late_rooms[:3]) or '—',
                len(bad), len(p_over), ' '.join(p_over[:3]) or '—',
                len(p_fused), ' '.join(p_fused[:3]) or '—'))
        if p_lazy:
            s += '\n懒账旗 %d（%s）：预算未耗×判据未达×时限将超三条件齐，预算是上限不是目标。' % (
                len(p_lazy), ' '.join(p_lazy[:3]))
        if p_audit:
            s += '\n变更面对账 %d（验收中蓝图单）：%s' % (len(p_audit), '；'.join(p_audit[:2]))
        return s
    return '四单对账：四账清（工单 0 · 值班单 0 · 异常 0 · 蓝图单 0）。'

def at_room_name(rid, sch):
    rm = next((x for x in sch.get('rooms', []) if x.get('room') == rid), None)
    if rm:
        return rm.get('name', rid)
    return {'r1': '议长', 'r2': '总理', 'r3': '户部', 'r4': '礼部', 'r5': '工部', 'r8': '监察',
            'r9': '库房', 'r14': '书房'}.get(rid, rid)  # r12 管理席撤格（《署长办公厅条》第五条）

def check_late(d, sch, state):
    """《大厅信息交换规约》第三条：被@房间 24h 内应答；超时机械岗标「迟应」上厅公示。
    应答判定=该房在 @ 句之后有产出句（actor/房名匹配或 daemon 汇报）。返回待公示行。"""
    late = state.setdefault('late', [])
    out = []
    sents = d.get('sents', [])
    for r in sents:
        ats = r.get('at') or []
        if not ats or not r.get('day') or not r.get('ts'):
            continue
        key = r['day'] + '|' + r['ts'] + '|' + '|'.join(ats)
        if key in late:
            continue
        # 24h 时限
        try:
            t0 = datetime.strptime(r['day'] + ' ' + r['ts'][:5], '%Y-%m-%d %H:%M').replace(tzinfo=TZ)
        except Exception:
            continue
        if (now() - t0).total_seconds() < 24 * 3600:
            continue
        for rid in ats:
            nm = at_room_name(rid, sch)
            names = {nm, nm.replace('席', '')}
            # 应答判定：只认该房自产句；机械岗代记销账句（【销账】头）不算应答
            answered = any(x['s'][0] in names and not x['s'][4].startswith('【销账】')
                           and (x['day'], x['ts']) > (r['day'], r['ts']) for x in sents)
            late.append(key)
            if not answered:
                out.append({'room': 'r8', 'name': '监察室', 'time': stamp(),
                            'text': '〔迟应〕大厅句 %s %s%s（%s）@%s（%s），超 24 小时未应答，公示并计入该房监察面。' % (
                                r['day'][5:], r['s'][0], r['s'][1], r['s'][3] or '凭据缺', nm, r['ts'][:5])})
    state['late'] = late[-500:]
    return out

def watch_sig(sch):
    sig = []
    for pat in sch.get('watch', []):
        for fp in glob.glob(os.path.join(ROOT, pat)):
            try:
                sig.append((fp, os.path.getmtime(fp)))
            except Exception:
                pass
    return sorted(sig)

# ── 候办巡检器（械·定时械·G-ref 件C·M-ref 契约）：每月首检一次机判行，
# 阈值命中 → 候办册该行加「触发」状态行＋大厅句〔候办触发〕＋流水 label=候办触发；
# 触发仅提醒不执行（处置仍走文书批红）；人判行不碰；未达阈值零动作零输出（安静运行）。
候办册_FP = os.path.join(DIR, '候办册.jsonl')
怪册_FP = os.path.join(DIR, '自动劳动力册.jsonl')
闸流水_FP = os.path.join(DIR, '写口闸流水.jsonl')
文书册_FP = os.path.join(DIR, '文书册.jsonl')

def _候办月计数():
    """机判月计数（M-ref）：卷宗库卷数=文书册卷宗卷指针行当月计数（org_file 正本同径·不强拉网络）；
    停工令流水=写口闸流水 口名=停工令 当月行数（放行与拒绝均计）。演练流水一律口名=演练，
    与停工令分开不计入司法负荷（M-ref 丙案口径·家督裁定 2026-12-19）。"""
    ym = now().strftime('%Y-%m')
    卷宗 = 停工 = 0
    try:
        for l in open(文书册_FP, encoding='utf-8'):
            try:
                j = json.loads(l)
            except Exception:
                continue
            if j.get('行型') == '收录' and j.get('行型名') == '卷宗卷' and str(j.get('收录时刻', '')).startswith(ym):
                卷宗 += 1
    except Exception:
        pass
    try:
        for l in open(闸流水_FP, encoding='utf-8'):
            try:
                j = json.loads(l)
            except Exception:
                continue
            if j.get('口名') == '停工令' and str(j.get('时刻', '')).startswith(ym):
                停工 += 1
    except Exception:
        pass
    return 卷宗, 停工

def 候办月检(state):
    """候办巡检器月检（M-ref）：每月首检一次；机判行阈值任一命中 → 触发三件套；
    同月同候办名已有触发行则跳过（双机在役防双发）；未达阈值零动作零输出。"""
    ym = now().strftime('%Y-%m')
    if state.get('_候办月检') == ym:
        return []
    state['_候办月检'] = ym
    try:
        rows = []
        for l in open(候办册_FP, encoding='utf-8'):
            try:
                rows.append(json.loads(l))
            except Exception:
                pass
    except Exception:
        return []
    msgs = []
    卷宗, 停工 = _候办月计数()
    for j in rows:
        if j.get('行型') != '候办登记' or not str(j.get('判定方式') or '').startswith('机判'):
            continue  # 人判行/随单行 daemon 不碰
        if j.get('状态') in ('已办', '已废'):
            continue
        m1 = re.search(r'卷宗库卷数\s*≥\s*(\d+)\s*/\s*月', str(j.get('阈值') or ''))
        m2 = re.search(r'停工令流水\s*≥\s*(\d+)\s*/\s*月', str(j.get('阈值') or ''))
        if not m1 and not m2:
            continue  # 无机判阈值目不碰（M-ref）
        hits = []
        if m1 and 卷宗 >= int(m1.group(1)):
            hits.append('卷宗库卷数=%d≥%s/月' % (卷宗, m1.group(1)))
        if m2 and 停工 >= int(m2.group(1)):
            hits.append('停工令流水=%d≥%s/月' % (停工, m2.group(1)))
        if not hits:
            continue
        nm = j.get('候办名', '?')
        if any(r.get('候办名') == nm and r.get('状态') == '触发'
               and str(r.get('触发时刻', '')).startswith(ym) for r in rows):
            continue  # 同月已触发（幂等防重·M-ref）
        why = '；'.join(hits)
        trow = {'行型': '触发', '候办名': nm, '状态': '触发', '触发时刻': stamp(),
                '处置凭据': '机判阈值命中：%s（候办巡检器·M-ref·触发仅提醒不执行，处置候文书批红）' % why}
        try:
            with open(候办册_FP, 'a', encoding='utf-8') as f:
                f.write(json.dumps(trow, ensure_ascii=False) + '\n')
        except Exception:
            continue
        wgate.log('r14', '候办触发', '放行', '', '候办名=%s %s（候办巡检器月检·M-ref）' % (nm, why))
        msgs.append({'room': 'r14', 'name': '书房', 'time': stamp(),
                     'text': '〔候办触发〕候办项「%s」机判阈值命中（%s）——仅提醒开讨论，处置候文书批红（M-ref）。' % (nm, why)})
    return msgs


# ── 册外扫描器（械·定时械·G-ref 件2·承候办巡检器同款「械由怪持」）：每月首检与
# 候办月检同轮：schtasks/systemd 原生管理器借道取非系统任务/服务名集合（排除 Microsoft/
# NVIDIA/Google/第三方软件类/更新类白名单前缀·第三方软件类承家督裁定 2026-12-19：与
# NVIDIA/Google 同类排除·PDFEngine/MasterPDF 除名在案·不自造管理进程），与怪册在役+停役怪名及别名目 diff——
# 差集>0 → 候办册加「册外怪扫描」触发状态行＋大厅句〔候办触发〕＋流水 label=候办触发；
# 差集=0 零输出（安静运行）。daemon 只报警不收编（人判处置：家督启动补收编，件1 模式）。
册外扫描_SKIP = ('\\microsoft', '\\nvprofile', '\\nvidia', '\\google', '\\onedrive',
                 '\\adobe', '\\mozilla', '\\user_feed', '\\microsoftedgeupdate',
                 '\\pdfengine')  # 第三方软件类（家督裁定 2026-12-19·GD-22 备注1 处置）

def _册外任务名():
    """OS 原生管理器任务/服务名集合（Windows=schtasks·Linux=systemctl 借道·失败零输出）。"""
    names = set()
    try:
        import subprocess
        r = subprocess.run(['schtasks', '/query', '/fo', 'csv', '/nh'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        raw = r.stdout
        try:
            txt = raw.decode('utf-8')  # 控制台 CP65001/UTF-8 环境
        except UnicodeDecodeError:
            txt = raw.decode('gbk', 'replace')  # pythonw 无控制台时为 ANSI/GBK
        for l in txt.strip().splitlines():
            nm = l.split(',')[0].strip().strip('"')
            if nm.startswith('\\') and not nm.lower().startswith(tuple(s.lower() for s in 册外扫描_SKIP)):
                names.add(nm.rsplit('\\', 1)[-1])
    except Exception:
        pass
    if not names and os.name != 'nt':
        try:
            import subprocess
            r = subprocess.run(['systemctl', 'list-units', '--type=service', '--no-legend', '--plain'],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            sys_pat = r'^(systemd|dbus|ssh|cron|network|getty|rsyslog|nginx|docker|chrony|polkit|udev|journal|resolv|user@|session|unattended|wpa_|logind|timesync|logrotate|man-db|fstrim|e2scrub|apt|dpkg|motd|update-notifier|multipathd|blk-|e2fsck)'
            for l in r.stdout.decode('utf-8', 'replace').strip().splitlines():
                nm = l.split('.service')[0].strip().split()[-1] if l.strip() else ''
                nm = nm.replace('.service', '')
                if nm and not re.match(sys_pat, nm):
                    names.add(nm)
        except Exception:
            pass
    return names

def 册外月检(state):
    """册外扫描器月检（G-ref 件2）：每月首检一次与候办月检同轮；差集>0 → 触发三件套；
    差集=0 零输出（安静运行）；同月幂等防双发（双机在役）；daemon 只报警不收编。"""
    ym = now().strftime('%Y-%m')
    if state.get('_册外月检') == ym:
        return []
    state['_册外月检'] = ym
    try:
        rows = [json.loads(l) for l in open(怪册_FP, encoding='utf-8') if l.strip()]
    except Exception:
        return []
    known = '\n'.join(json.dumps(r, ensure_ascii=False) for r in rows)
    scan = _册外任务名()
    unknown = sorted(nm for nm in scan if nm not in known)
    if not unknown:
        return []  # 差集=0 零输出
    why = '册外任务/服务 %d 个：%s%s' % (len(unknown), ' '.join(unknown[:10]), '…' if len(unknown) > 10 else '')
    trow = {'行型': '触发', '候办名': '册外怪扫描', '状态': '触发', '触发时刻': stamp(),
            '处置凭据': '%s（册外扫描器·G-ref 件2·daemon 只报警不收编，处置候家督补收编）' % why}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(trow, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '候办触发', '放行', '', '册外怪扫描 %s（册外扫描器月检·G-ref 件2）' % why)
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔候办触发〕册外怪扫描：%s——仅提醒，处置候家督补收编（G-ref 件1 模式）。' % why}]


# ── 值域月检（械·定时械·G-ref 件3 立制·G-ref 件2 扩口·卡D 怪册值域对照表）：
# 每月首检与候办月检同轮（state 月标记 _值域月检·同月幂等防双发）：怪册全部数据行九目+役龄止值域逐行核
# （类别/宿主/状态 枚举·役龄起形制 YYYY-MM-DD·「不详」承既册原文保留；册说明/格式行/注记行不核）
# ——法定域以 第四条为准（状态=在役|退役|占籍|停役|除名 五值收口·实证扩值清单清零删「待法收口」类）；
# 役龄止目校核（GD-26 件2 扩口）：可空=未定态怪，非空须 YYYY-MM-DD；
# 违例>0 → 触发三件套（候办册「值域月检」触发行+大厅句〔候办触发〕
# +流水 label=候办触发·同候办形制）；违例=0 零输出（安静运行）。
# daemon 只报警不修册（候办巡检器同构）；值域对照表随任务书附录卡D 固定，机械岗不改写。
值域_法定 = {'类别': ('扎根吏', '游走差役'), '宿主': ('本机', 'ECS', '双机'),
             '状态': ('在役', '退役', '占籍', '停役', '除名')}  # 第四条五值（G-ref 件2 扩口）

def 值域月检(state):
    """值域月检（G-ref 件3 立制·G-ref 件2 扩口·卡D）：每月首检一次与候办
    月检同轮；怪册数据行九目+役龄止值域逐行核；违例>0 触发三件套·零则零输出；daemon 只报警不修册。"""
    ym = now().strftime('%Y-%m')
    if state.get('_值域月检') == ym:
        return []
    state['_值域月检'] = ym
    try:
        rows = [json.loads(l) for l in open(怪册_FP, encoding='utf-8') if l.strip()]
    except Exception:
        return []
    违例 = []
    for j in rows:
        if j.get('行型') in ('册说明', '格式行') or not j.get('怪名') \
                or str(j.get('行型') or '').endswith('注记'):
            continue  # 数据行九目核·注记行不核（役龄止注记/归并注记等·承器械册描述正本指针注记先例）
        nm = str(j.get('怪名') or '')
        st = str(j.get('状态') or '缺目')
        if st == '缺目':
            违例.append('%s:状态缺目' % nm)
        elif st not in 值域_法定['状态']:
            违例.append('%s:状态=%s 超域' % (nm, st))
        cat = str(j.get('类别') or '缺目')
        if cat != '缺目' and cat not in 值域_法定['类别']:
            违例.append('%s:类别=%s 超域' % (nm, cat))
        host = str(j.get('宿主') or '缺目')
        if host != '缺目' and host not in 值域_法定['宿主']:
            违例.append('%s:宿主=%s 超域' % (nm, host))
        age = str(j.get('役龄起') or '')
        if age and age != '不详' and not re.match(r'^\d{4}-\d{2}-\d{2}$', age):
            违例.append('%s:役龄起=%s 形制违（应YYYY-MM-DD）' % (nm, age))
        end = str(j.get('役龄止') or '')
        if end and not re.match(r'^\d{4}-\d{2}-\d{2}$', end):
            违例.append('%s:役龄止=%s 形制违（非空应YYYY-MM-DD·可空=未定态怪）' % (nm, end))
    if not 违例:
        return []  # 违例=0 ·零输出（安静运行）
    why = '值域违例 %d 项：%s' % (len(违例), '；'.join(违例[:10]) + ('…' if len(违例) > 10 else ''))
    trow = {'行型': '触发', '候办名': '值域月检', '状态': '触发', '触发时刻': stamp(),
            '处置凭据': '%s（值域月检·G-ref 件2 扩口·卡D 对照·daemon 只报警不修册，处置候文书批红）' % why,
            '注记': '法定域五值（第四条·GD-26 扩口）'}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(trow, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '候办触发', '放行', '', '值域月检 %s（值域月检·G-ref 件2 扩口·卡D）' % why)
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔候办触发〕值域月检：%s——仅提醒开讨论，处置候文书批红（卡D 对照 第四条法定域五值）。' % why}]


# ── 格械对账月检（械·定时械·G-ref 件6·《查政总口升级细则》v1.0 第五条3·承值域月检
# 同构「械由怪持」）：每月首检与候办月检同轮（state 月标记 _格械月检·同月幂等防双发）：
# 三源核对（格面清单↔器械册↔闸层白名单）——
# ① 格↔册：查政器械格逐房输出械名集合 vs 器械册械行独立复算（同过滤口径：行型≠描述正本指针注记·
#    挂接写口非空·本房闸词命中）双源对账，抓格代码漂移；
# ② 册↔闸：在役械行（状态=在役起头）挂接写口非「无」起头者须命中至少一个闸层口（写口许可唯一正本在闸层）；
# ③ 三态如实：械行状态目须为候接/在役/退役（候接不算在役·细则第五条2）。
# 差集/违例>0 → 触发三件套（候办册「格械对账月检」触发行＋大厅句〔候办触发〕＋流水 label=候办触发）；
# 差集=0 零输出（安静运行）。差集报警不阻塞（daemon 只报警不修册不收编，处置候文书批红）。
格械_三态 = ('候接', '在役', '退役')

def _械册械行():
    """器械册械行载入（行型≠描述正本指针注记·械名+挂接写口在册者）。"""
    try:
        return [j for j in (json.loads(l) for l in open(os.path.join(DIR, '器械册.jsonl'), encoding='utf-8') if l.strip())
                if j.get('械名') and j.get('挂接写口') and j.get('行型') != '描述正本指针注记']
    except Exception:
        return []

def _格械月检_核(械行=None, gates_data=None):
    """三源核对核心（械行/闸层数据可注入供人为差集测试·缺省读真源）→ 差集清单列表。"""
    try:
        gd = gates_data if gates_data is not None else json.load(open(os.path.join(DIR, 'cockpit_write_gates.json'), encoding='utf-8'))
        gates = gd.get('gates') or {}
    except Exception:
        return ['闸层白名单读不可用（候核）']
    rows = 械行 if 械行 is not None else _械册械行()
    差集 = []
    # ① 格↔册（独立复算 vs 查政器械格逐房输出）
    try:
        import 查政 as _查政
    except Exception:
        return ['查政总口载入失败（格面源不可达·候核）']
    册面 = {}
    for room, gs in gates.items():
        册面[room] = {j.get('械名', '') for j in rows
                      if j.get('挂接写口') and any(g and g in str(j.get('挂接写口')) for g in gs)}
    # G-ref 件2（家主裁 2026-12-24·只加段零覆盖）：册面剔除退役行——真合并械行退役归并后
    # 挂接写口目仍在册（械册只加行不改行纪律·注记目加指针别名），退役行退出三源对账集（与查政格面在役口径对齐）。
    _退役械名 = {j.get('械名', '') for j in rows if str(j.get('状态') or '').startswith('退役')}
    for _room in 册面:
        册面[_room] -= _退役械名
    for room in sorted(gates):
        格面 = {r.get('械名', '') for r in _查政._器械格(room).get('械行', []) if r.get('本房覆盖')}
        for nm in sorted(格面 - 册面[room]):
            差集.append('格有册无：%s@%s' % (nm, room))
        for nm in sorted(册面[room] - 格面):
            差集.append('册有格无：%s@%s' % (nm, room))
    # ② 册↔闸（在役械行挂接写口非「无」起头须命中闸口）＋ ③ 三态如实
    allports = {g for gs in gates.values() for g in gs}
    for j in rows:
        nm = j.get('械名', '')
        st = str(j.get('状态') or '缺目')
        口 = str(j.get('挂接写口') or '')
        if st == '缺目' or not any(st.startswith(t) for t in 格械_三态):
            差集.append('三态违例：%s:状态=%s（应候接/在役/退役）' % (nm, st))
        if st.startswith('在役') and not 口.startswith('无') and '统一入口' not in 口 \
                and not any(g and g in 口 for g in allports):
            # 「无」起头=纯只读/自持械·「统一入口」=闸执行器本体（各口许可随闸层·proxy 先例）——均豁免
            差集.append('在役无闸口：%s（挂接写口=%s 不在闸层白名单）' % (nm, 口[:24]))
    return 差集

def 格械月检(state):
    """格械对账月检（G-ref 件6·细则第五条3）：每月首检一次与候办月检同轮；
    差集>0 触发三件套·差集=0 零输出（安静运行）；同月幂等防双发；daemon 只报警不修册。"""
    ym = now().strftime('%Y-%m')
    if state.get('_格械月检') == ym:
        return []
    state['_格械月检'] = ym
    差集 = _格械月检_核()
    if not 差集:
        return []  # 差集=0 ·零输出（安静运行·不阻塞）
    why = '格械差集 %d 项：%s' % (len(差集), '；'.join(差集[:10]) + ('…' if len(差集) > 10 else ''))
    trow = {'行型': '触发', '候办名': '格械对账月检', '状态': '触发', '触发时刻': stamp(),
            '处置凭据': '%s（格械对账月检·G-ref 件6·细则第五条3·daemon 只报警不修册，处置候文书批红）' % why,
            '注记': '三源核对：格面清单↔器械册↔闸层白名单·差集报警不阻塞'}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(trow, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '候办触发', '放行', '', '格械对账 %s（格械对账月检·G-ref 件6·细则第五条3）' % why)
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔候办触发〕格械对账月检：%s——仅提醒开讨论，处置候文书批红（三源核对·差集报警不阻塞）。' % why}]


# ── 械月检两核＋trial 到期提示＋degraded/broken 周期重检（械族与执行器形制制度细则 v1.3 第十五条·
#    第七条 4·G-ref 件3·P-2026-12-24-04 批红）：承格械月检同构每月首检同轮
#    （state 月标记 _械月检两核·同月幂等防双发）：
# ① 空族核：描述正本指针注记行械名（去空格比对）械册无对应械行（有类无械）→ 报警（细则第十五条 1）；
# ② 族指针失效核：注记行指针指向描述正本缺失，或正本械名/版本与注记文本不符（漂移）→ 报警；
# ③ trial 到期提示：械册行 trial 目载期日，期至未复核 → 警示（细则第十五条 2）；
# ④ 周期重检：械册行运行态目=degraded/broken 者重跑预检三查（①描述正本在位②械册六目齐＝依赖与配置
#    缺→degraded；③挂接写口闸层在册＝服务可达缺→broken；全过→ready·承细则第七条 1 判定式），
#    重检结果以加行落械册（行型=运行态重检·只加行零覆盖·械册勘误行先例·细则「重检结果更新械册行运行态目」）。
# 报警不阻塞（daemon 只报警不修册·重检加行除外·细则明文载明）；核函数数据可注入供样例测试。
械_运行态四值 = ('unknown', 'ready', 'degraded', 'broken')  # 细则第七条 1（照 Lead-X 摘录④）

def _械册全行():
    """器械册全行载入（含注记行·坏文件返空）。"""
    try:
        return [json.loads(l) for l in open(os.path.join(DIR, '器械册.jsonl'), encoding='utf-8') if l.strip()]
    except Exception:
        return []

def _械描述正本轻读(path):
    """描述正本顶层键轻读（只读·坏件返空·零写口）。"""
    out, 键 = {}, None
    try:
        for ln in open(path, encoding='utf-8'):
            s = ln.rstrip('\n')
            if not s.strip() or s.strip().startswith('#'):
                continue
            if not s.startswith((' ', '\t')):
                if ':' in s:
                    k, _, v = s.partition(':')
                    键 = k.strip()
                    out[键] = v.strip()
                else:
                    键 = None
            elif 键:
                out[键] = (out[键] + '；' + s.strip()) if out.get(键) else s.strip()
    except Exception:
        return {}
    return out

def _械预检三查(行, 注记map, allports):
    """预检三查（细则第七条 1 判定式·运行态四值判定）：①描述正本在位②械册六目齐（依赖/配置）
    ③挂接写口闸层在册（服务·「无」起头/「统一入口」豁免承格械月检同口径）。
    缺①②→degraded·缺③→broken·全过→ready。"""
    import re as _re
    六目 = ('械名', '类型', '参数要目', '挂接写口', '留痕道', '状态')
    if not all(str(行.get(k) or '').strip() for k in 六目):
        return 'degraded'  # 配置缺（械册六目不齐）
    m = _re.search(r'(tools/器械/[^\s·]+?/器械\.yaml)', str(注记map.get(str(行.get('械名') or '').replace(' ', '')) or ''))
    if m and not os.path.exists(os.path.join(ROOT, m.group(1).replace('/', os.sep))):
        return 'degraded'  # 依赖缺（描述正本指针失效）
    口 = str(行.get('挂接写口') or '')
    if not 口.startswith('无') and '统一入口' not in 口 and not any(g and g in 口 for g in allports):
        return 'broken'  # 服务不可达（写口不在闸层白名单）
    return 'ready'

def _械月检两核_核(械行=None, 注记行=None, gates_data=None, today=None):
    """两核＋trial 核心（械行/注记行/闸层数据/今日可注入供样例测试·缺省读真源）
    → (报警清单, 重检加行清单)。零写口（写只在 包装层 加行落册）。"""
    import re as _re
    try:
        gd = gates_data if gates_data is not None else json.load(open(os.path.join(DIR, 'cockpit_write_gates.json'), encoding='utf-8'))
        gates = gd.get('gates') or {}
    except Exception:
        return ['闸层白名单读不可用（候核）'], []
    rows = 械行 if 械行 is not None else _械册械行()
    注 = 注记行 if 注记行 is not None else [j for j in _械册全行() if j.get('行型') == '描述正本指针注记']
    allports = {g for gs in gates.values() for g in gs}
    械名n = {str(j.get('械名') or '').replace(' ', '') for j in rows}
    注记map = {}
    for j in 注:
        注记map.setdefault(str(j.get('械名') or '').replace(' ', ''), str(j.get('注记') or ''))
    报警 = []
    # ① 空族核 ＋ ② 族指针失效核（细则第十五条 1）
    for j in 注:
        nm = str(j.get('械名') or '')
        if not nm:
            continue
        if nm.replace(' ', '') not in 械名n:
            报警.append('空族·有类无械：%s（描述正本注记在而械册械行缺·械族细则第十五条1）' % nm)
        m = _re.search(r'(tools/器械/[^\s·]+?/器械\.yaml)', str(j.get('注记') or ''))
        if m:
            p = os.path.join(ROOT, m.group(1).replace('/', os.sep))
            if not os.path.exists(p):
                报警.append('族指针失效·正本缺失：%s（%s）' % (nm, m.group(1)))
            else:
                y = _械描述正本轻读(p)
                if y:
                    if str(y.get('械名') or '').replace(' ', '') != nm.replace(' ', ''):
                        报警.append('族指针失效·正本械名漂移：%s（正本械名=%s·械族细则第十五条1）' % (nm, y.get('械名', '')))
                    else:
                        mv = _re.search(r'版本\s*(v[\d.]+)', str(j.get('注记') or ''))
                        yv = str(y.get('版本') or '').strip()
                        if mv and yv and yv != mv.group(1):
                            报警.append('族指针失效·版本漂移：%s（注记=%s·正本=%s）' % (nm, mv.group(1), yv))
    # ③ trial 到期提示（细则第十五条 2）
    t = today or now().strftime('%Y-%m-%d')
    for j in rows:
        tr = j.get('trial')
        if isinstance(tr, dict):
            期 = str(tr.get('期日') or tr.get('到期日') or '')
            if 期 and 期 < t and str(tr.get('复核') or '') != '已复核':
                报警.append('trial 到期未复核：%s（期日=%s·械族细则第十五条2）' % (j.get('械名', ''), 期))
    # ④ 周期重检（细则第十五条 3·承第七条 4）：运行态 degraded/broken 者重跑预检三查
    加行 = []
    for j in rows:
        rt = str(j.get('运行态') or '')
        if rt in ('degraded', 'broken'):
            后 = _械预检三查(j, 注记map, allports)
            加行.append({'行型': '运行态重检', '械名': j.get('械名', ''), '时刻': stamp(),
                        '重检前': rt, '重检后': 后,
                        '预检三查': '①描述正本在位②械册六目齐③挂接写口闸层在册（缺①②→degraded·缺③→broken·全过→ready）',
                        '凭据': '械族细则第十五条3·第七条4·G-ref 件3（只加行零覆盖·重检复位 ready 即格面可调候复核）'})
    return 报警, 加行

def 械月检两核(state):
    """械月检两核（械族细则 v1.3 第十五条·G-ref 件3）：每月首检一次与格械月检同轮；
    报警>0 或重检加行>0 触发三件套（候办册触发行＋大厅句＋流水）；重检加行落械册（只加行零覆盖·
    细则第十五条 3 明文）；同月幂等防双发；报警不阻塞。"""
    ym = now().strftime('%Y-%m')
    if state.get('_械月检两核') == ym:
        return []
    state['_械月检两核'] = ym
    报警, 加行 = _械月检两核_核()
    if 加行:
        try:  # 重检加行落械册（只加行零覆盖·械册勘误行先例）
            with open(os.path.join(DIR, '器械册.jsonl'), 'a', encoding='utf-8') as f:
                for r in 加行:
                    f.write(json.dumps(r, ensure_ascii=False) + '\n')
        except Exception:
            加行 = []
    if not 报警 and not 加行:
        return []  # 零报警零加行·零输出（安静运行·不阻塞）
    why = '械月检两核报警 %d 项·重检加行 %d 行：%s' % (
        len(报警), len(加行), '；'.join(报警[:10]) + ('…' if len(报警) > 10 else ''))
    trow = {'行型': '触发', '候办名': '械月检两核', '状态': '触发', '触发时刻': stamp(),
            '处置凭据': '%s（械月检两核·械族细则第十五条·G-ref 件3·daemon 只报警不修册，处置候文书批红）' % why,
            '注记': '空族核＋族指针失效核＋trial 到期提示＋degraded/broken 周期重检（重检加行已落械册·只加行）'}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(trow, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '候办触发', '放行', '', '械月检两核 %s（械族细则第十五条·G-ref 件3）' % why)
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔候办触发〕械月检两核：%s——仅提醒开讨论，处置候文书批红（空族/指针失效报警不阻塞·重检加行已落械册）。' % why}]


# ── 失败预算累计核（械·定时械·械族与执行器形制制度细则 v1.4 第十五条 5·G-ref 件6 新目首跑·
#    P-2026-12-24-06 批红）：与械月检两核同构每月首检同轮（state 月标记 _失败预算核·同月幂等防双发）：
#    同一械（口名聚合）当日累计失败≥10 或滚动 7 日累计≥16 → 月检报警并出候裁标记（处置=停用候裁，
#    非自动停械· daemon 只报警不修册不停械）；数据源=写口闸流水失败行（放行/拒绝=拒绝 或 状态=驳回 或
#    状态目/原因/备注含错误码 PARAM_MISSING/PARAM_INVALID/NOT_FOUND/PERMISSION_DENIED/UNKNOWN 者计失败）；
#    本目为月检核目，不改变任务书「同一步失败三次停工候裁」纪律（细则 v1.4 第十五条 5 原文）。
#    报警不阻塞（零失败零输出安静运行）；核函数数据可注入供样例测试。
械_错误码 = ('PARAM_MISSING', 'PARAM_INVALID', 'NOT_FOUND', 'PERMISSION_DENIED', 'UNKNOWN')

# ── 失败预算核豁免名单（G-ref 件1·总统令准 2026-12-24·GD-06 回单发现单 2 裁决落字·
#    细则 v1.4 第十五条 5「阈值候月检数据积累后校准」预留授权内参数级校准·只加段零覆盖）：
#    口名前缀「械装载:」全豁免；口名含「月检/巡检/探针/投影重跑」者豁免；
#    模型决策口（对话执行口/MCP 执行口等岗位调用口）照常计数；阈值 10/16 零改动；
#    豁免只豁计数不豁留痕——失败行仍落写口闸流水，月检重检核与装载律零改动。
械_豁免前缀 = ('械装载:',)
械_豁免关键词 = ('月检', '巡检', '探针', '投影重跑')

def _械_豁免判定(kou):
    """豁免判定（校准口径四条之一：前缀「械装载:」全豁免·含「月检/巡检/探针/投影重跑」者豁免）。"""
    k = str(kou or '')
    return k.startswith(械_豁免前缀) or any(w in k for w in 械_豁免关键词)

def _失败预算核_核(流水行=None, today=None):
    """失败预算累计核核心（流水行/今日可注入供样例测试·缺省读写口闸流水真源）→ 报警清单。"""
    import datetime as _dt
    _失败预算核_核.豁免行 = 0  # G-ref 件1：豁免行计数（月检输出标注用·每次复跑清零）
    rows = 流水行 if 流水行 is not None else [json.loads(x) for x in open(wgate.LOG_FP, encoding='utf-8') if x.strip()]
    t = today or now().strftime('%Y-%m-%d')
    try:
        t0 = _dt.date.fromisoformat(t)
    except ValueError:
        return ['失败预算核：今日参数非法 %s（候核）' % t]
    计 = {}
    for r in rows:
        s = json.dumps(r, ensure_ascii=False)
        失败 = (r.get('放行/拒绝') == '拒绝') or (r.get('状态') == '驳回') \
            or any(c in s for c in 械_错误码)
        if not 失败:
            continue
        m = re.match(r'(\d{4}-\d{2}-\d{2})', str(r.get('时刻') or ''))
        if not m:
            continue
        d = _dt.date.fromisoformat(m.group(1))
        if not (t0 - _dt.timedelta(days=6) <= d <= t0):
            continue  # 滚动 7 日窗外（含当日）
        kou = str(r.get('口名') or '—')
        if _械_豁免判定(kou):  # G-ref 件1：豁免名单（只豁计数不豁留痕·失败行仍在流水）
            _失败预算核_核.豁免行 += 1
            continue
        c = 计.setdefault(kou, {'当日': 0, '7日': 0})
        c['7日'] += 1
        if d == t0:
            c['当日'] += 1
    报警 = []
    for kou, c in sorted(计.items()):
        if c['当日'] >= 10:
            报警.append('失败预算·当日≥10：%s（当日=%d·7日=%d·候裁标记=停用候裁非自动停械·械族细则 v1.4 第十五条5）'
                       % (kou, c['当日'], c['7日']))
        elif c['7日'] >= 16:
            报警.append('失败预算·滚动7日≥16：%s（7日=%d·当日=%d·候裁标记=停用候裁非自动停械·械族细则 v1.4 第十五条5）'
                       % (kou, c['7日'], c['当日']))
    return 报警

def 失败预算累计核(state):
    """失败预算累计核（械族细则 v1.4 第十五条 5·G-ref 件6 新目首跑）：每月首检一次与
    械月检两核同轮；报警>0 触发三件套（候办册触发行＋大厅句＋流水·候裁标记载明）；同月幂等防双发；
    报警不阻塞（非自动停械）。"""
    ym = now().strftime('%Y-%m')
    if state.get('_失败预算核') == ym:
        return []
    state['_失败预算核'] = ym
    报警 = _失败预算核_核()
    豁免行 = getattr(_失败预算核_核, '豁免行', 0)  # G-ref 件1：月检输出标注豁免 N 行
    标注 = '豁免 %d 行（系统装载/探针类·G-ref 校准口径·只豁计数不豁留痕）' % 豁免行
    if not 报警:
        if not 豁免行:
            return []  # 零命中·零输出（安静运行·不阻塞）
        return [{'room': 'r14', 'name': '书房', 'time': stamp(),
                 'text': '〔月检〕失败预算累计核：%s·零越限（阈值 10/16 零改动·模型决策口照常计数）。' % 标注}]
    why = '失败预算累计核报警 %d 项（%s）：%s' % (len(报警), 标注, '；'.join(报警[:10]) + ('…' if len(报警) > 10 else ''))
    trow = {'行型': '触发', '候办名': '失败预算累计核', '状态': '触发', '触发时刻': stamp(),
            '处置凭据': '%s（失败预算累计核·械族细则 v1.4 第十五条 5·G-ref 件6·'
                        '候裁标记=停用候裁非自动停械·daemon 只报警不停械，处置候文书批红）' % why,
            '注记': '数据源=写口闸流水失败行·当日≥10 或滚动 7 日≥16·双口径（连续+累计）承 Lead-X G1 累计防乒乓'}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(trow, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '候办触发', '放行', '', '失败预算累计核 %s（械族细则 v1.4 第十五条5·G-ref 件6）' % why)
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔候办触发〕失败预算累计核：%s——候裁标记出（处置=停用候裁，非自动停械），处置候文书批红。' % why}]


# ── 席间送达月检对账（候办月检回退率对账目·G-ref 件3）：
# 每月首检与候办月检同轮（state 月标记 _送达对账·同月幂等防双发）；四目=当月免批修正数/放行数/回退数/回退率，
# 落候办册对账行留痕（行型=送达对账·只加行）；数据源=席间送达台账（类目=A档修正件 到达行）＋送达免批清单
# （在役阈值目/生长期口径）＋写口闸流水（候件续跑放行行·拒绝行按关联单号机械匹配·零裁量）；
# 生长期（清单生效起 90 天或前 20 件·先到为准）只记不判硬编码；
# 在役期回退率超阈值目→大厅句提醒（仅提醒不执行·降档动作=清单状态改停用走修法程序候批·授权可被数据收回）。
# 路径 config 占位：数据目录可经环境变量覆盖，缺省落 repo demo_data（示例世界口径·真实部署由部署方配置）
_DATA_DIR = os.environ.get('ORDERSHIFT_DATA_DIR') or os.path.join(os.path.dirname(DIR), 'demo_data')
送达台账_FP = os.path.join(_DATA_DIR, 'hall_delivery_ledger.jsonl')
免批清单_FP = os.path.join(_DATA_DIR, 'delivery_exempt_list.jsonl')
送达生长期末日 = '2027-03-27'  # 清单生效+90 天（生长期口径·硬编码只记不判）
送达生长期件数 = 20            # 前 20 件（先到为准）
投递械_FP = os.path.join(DIR, '..', 'executors', 'hall_mail_deliverer.py')


def 席间送达月检对账(state):
    ym = now().strftime('%Y-%m')
    if state.get('_送达对账') == ym:
        return []
    state['_送达对账'] = ym
    try:
        rows = []
        for l in open(送达台账_FP, encoding='utf-8'):
            try:
                rows.append(json.loads(l))
            except Exception:
                pass
    except Exception:
        rows = []
    到达 = [r for r in rows if r.get('行型') == '信箱行' and r.get('类目') == 'A档修正件'
            and str(r.get('投递时刻', '')).startswith(ym)]
    单号集 = {r.get('关联单号') for r in 到达 if r.get('关联单号')}
    免批修正数 = len(到达)
    放行数 = 回退数 = 0
    try:
        for l in open(闸流水_FP, encoding='utf-8'):
            try:
                j = json.loads(l)
            except Exception:
                continue
            if not str(j.get('时刻', '')).startswith(ym):
                continue
            blob = str(j.get('备注', '')) + str(j.get('原因', '')) + str(j.get('凭据', ''))
            if j.get('口名') == '候件续跑' and any(号 and 号 in blob for 号 in 单号集):
                放行数 += 1
            if j.get('放行/拒绝') == '拒绝' and any(号 and 号 in blob for 号 in 单号集):
                回退数 += 1
    except Exception:
        pass
    回退率 = round(回退数 / 免批修正数, 4) if 免批修正数 else None
    生长期 = now().strftime('%Y-%m-%d') <= 送达生长期末日 and 免批修正数 < 送达生长期件数
    判定 = '生长期只记不判（90 天或前 20 件先到为准·硬编码）' if 生长期 else '在役期对账（阈值读送达免批清单在役行阈值目）'
    row = {'行型': '送达对账', '月份': ym, '免批修正数': 免批修正数, '放行数': 放行数,
           '回退数': 回退数, '回退率': '—' if 回退率 is None else 回退率, '判定': 判定,
           '时刻': stamp(), '数据源': '席间送达台账+送达免批清单+写口闸流水',
           '凭据': 'G-ref 件3（送达月检对账四目）'}
    try:
        with open(候办册_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception:
        return []
    wgate.log('r14', '送达对账', '放行', '', '月检四目=免批修正%d/放行%d/回退%d/回退率%s（%s）'
              % (免批修正数, 放行数, 回退数, '—' if 回退率 is None else 回退率, 判定))
    return [{'room': 'r14', 'name': '书房', 'time': stamp(),
             'text': '〔月检〕席间送达对账四目：免批修正 %d / 放行 %d / 回退 %d / 回退率 %s（%s）。'
                     % (免批修正数, 放行数, 回退数, '—' if 回退率 is None else 回退率, 判定)}]


# ── 变化驱动（G-ref 件6·《模型分层调度办法》第八条）：直通与巡检优先变化驱动，
#    状态无变化不动作、不落盘、不传帧。汇报签名=任务+台账尾窗（剔除 daemon 自产句〔值守〕/〔机器〕/
#    〔候办触发〕前缀行，防自产句自触发永转）；投影同步签名=daemon 大厅句文件 md5。
_DAEMON_HEADS = ('〔值守〕', '〔机器〕', '〔候办触发〕')

def _report_sig(rm, d):
    try:
        tail = [r for r in (d.get('sents') or [])[-60:]
                if not str(r['s'][2] if len(r['s']) > 2 else '').startswith(_DAEMON_HEADS)][-30:]
    except Exception:
        tail = []
    ctx = json.dumps({'task': rm.get('task', ''), 'tail': tail}, ensure_ascii=False, sort_keys=True)
    return hashlib.md5(ctx.encode('utf-8')).hexdigest()

def _hall_md5():
    try:
        return hashlib.md5(open(os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl'), 'rb').read()).hexdigest()
    except Exception:
        return ''

def emit(msgs, sch=None, state=None):
    jl = os.path.join(ROOT, '公署驾驶舱_daemon.jsonl')
    with open(jl, 'a', encoding='utf-8') as f:
        for m in msgs:
            f.write(json.dumps(m, ensure_ascii=False) + '\n')
    # 真源 9 投影：结论行入厅（builder 读此文件转写大厅句，自动值守在大厅可见）
    with open(os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl'), 'a', encoding='utf-8') as f:
        for m in msgs:
            # QY-03 契约口径（G-ref·前缀窗甲案加宽 G-refc）：〔〕括号
            # 配对取完整前缀判型（〕须在前 12 字内·〔候办触发〕6 字类不再误入兜底）——
            # daemon 产句兜底加〔值守〕，开头 markdown 星号清洗
            head = m['text'].split('\n')[0].lstrip('*').strip() or '(空句)'
            if head.startswith('〔'):
                if not (0 < head.find('〕') <= 12):
                    head = '〔值守〕' + head
            else:
                head = '〔值守〕' + head
            f.write(json.dumps({'day': m['time'][:10], 'ts': m['time'][11:19],
                                'room': m['room'], 'name': m['name'],
                                'head': head}, ensure_ascii=False) + '\n')
    hist = [json.loads(l) for l in open(jl, encoding='utf-8')][-200:]
    sch = sch or {'rooms': [], 'watch': []}
    with open(os.path.join(ROOT, '公署驾驶舱_daemon.js'), 'w', encoding='utf-8') as f:
        f.write('window.COCKPIT_DAEMON={generated:"%s",msgs:%s,schedule:%s,watch:%s,state:%s};\n' % (
            stamp(), json.dumps(hist, ensure_ascii=False),
            json.dumps(sch.get('rooms', []), ensure_ascii=False),
            json.dumps(sch.get('watch', []), ensure_ascii=False),
            json.dumps(state or {}, ensure_ascii=False)))

def main():
    # 单实例锁：已有活实例则本实例退出（开机自启与手动实例防叠加）
    import ctypes
    lock_fp = os.path.join(DIR, 'cockpit_daemon.lock')
    try:
        old = open(lock_fp).read().strip()
        if old.isdigit():
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(old))
            if h:
                k32.CloseHandle(h)
                print('已有守护进程在跑（pid %s），本实例退出' % old)
                return
    except Exception:
        pass
    open(lock_fp, 'w').write(str(os.getpid()))
    sch = schedule(); sec = secrets()
    state_fp = os.path.join(DIR, 'cockpit_daemon_state.json')
    state = json.load(open(state_fp, encoding='utf-8')) if os.path.exists(state_fp) else {}
    last_sig = watch_sig(sch)
    print('守护进程启动｜模型 %s｜定时 %d 项｜事件监听 %d 个' % (
        '真模型' if sec.get('model_url') else '模板', len(sch.get('rooms', [])), len(sch.get('watch', []))))
    emit([{'room': 'r14', 'name': '书房', 'time': stamp(),
           'text': '守护进程已启动：定时任务 %d 项、事件监听 %d 个，到点自动汇报，各房间可查。' % (
               len(sch.get('rooms', [])), len(sch.get('watch', [])))}], sch, state)
    while True:
        sch = schedule(); sec = secrets(); d = data()
        msgs = []
        for rm in sch.get('rooms', []):
            key = rm['room']; every = rm.get('every_min', 60) * 60
            if now().timestamp() - state.get(key, 0) >= every:
                if freeze_check(key, 停工令册_FP):  # 停工令冻结（G-ref 件1）：停工中→本轮跳过该房值守动作与写口
                    state[key] = now().timestamp()  # 值守钟照常推进，解封后按周期续跑不积压
                    if state.get('_freeze_' + key) != '停工中':  # 状态沿：入停首轮留痕「停工中候裁」，此后安静
                        state['_freeze_' + key] = '停工中'
                        msgs.append({'room': 'r14', 'name': '书房', 'time': stamp(),
                                     'text': '〔机器〕%s（%s）停工中候裁：停工令册该房最新行状态=停工中，daemon 本轮跳过该房值守动作与写口；解封经监察岗代录追加解封行。' % (key, rm.get('name', ''))})
                        print('[%s] %s 停工中候裁（停工令册·值守跳过）' % (stamp(), key))
                    continue
                if state.get('_freeze_' + key) == '停工中':
                    state['_freeze_' + key] = ''  # 解封沿清旗（加行解封后恢复值守·零额外动作）
                _sig = _report_sig(rm, d)  # 件6 变化驱动：签名无变化跳过生成（零模型调用零写盘零传帧）
                if state.get('_rptsig_' + key) == _sig:
                    continue
                text = run_room(rm, d, sec)
                if key == 'r8':
                    cl = guard_cases(d) if gate_ok('r8', '探针口', '矛盾自动递案') else []
                    if cl:
                        text += '\n' + '\n'.join(cl)
                    text += '\n' + sanzhang(d, state, sch)  # 巡检单四账（总纲第六环+蓝图单规约#209第十二）
                msgs.append({'room': key, 'name': rm.get('name', '席位'), 'time': stamp(), 'text': text})
                state['_rptsig_' + key] = _sig
                state[key] = now().timestamp()
        sig = watch_sig(sch)
        # 件2 去抖：窗内变动不重入不落 last_sig（下轮 sig 仍不等·窗口过后自动触发一次=合并语义·不漏巡）
        if sig != last_sig and now().timestamp() - state.get('_watch_run', 0) >= WATCH_DEBOUNCE_S:
            rm8 = next((x for x in sch.get('rooms', []) if x.get('room') == 'r8'),
                       {'room': 'r8', 'name': '监察室', 'task': '巡检台账与最新审计'})
            text = '〔事件〕审计报告目录变动（现有 %d 个文件），已自动巡检。\n' % len(sig) + run_room(rm8, d, sec)
            cl = guard_cases(d) if gate_ok('r8', '探针口', '矛盾自动递案') else []
            if cl:
                text += '\n' + '\n'.join(cl)
            text += '\n' + sanzhang(d, state, sch)  # 巡检单四账（总纲第六环+蓝图单规约#209第十二）
            msgs.append({'room': 'r8', 'name': '监察室', 'time': stamp(), 'text': text})
            state['_watch_run'] = now().timestamp()
            last_sig = sig
        n0 = len(state.get('late', []))
        msgs.extend(check_late(d, sch, state))
        # 议长器灵起草触发（第三条·开关 speaker_draft.enabled）——有命中件才过 r1 写口闸
        # （publish=递案稿新建·amend=递案提交；拒绝留痕跳过；无命中件不空过闸不刷流水）
        if scan_handovers() and gate_ok('r1', 'publish', '议长器灵起草') and gate_ok('r1', 'amend', '议长器灵递案'):
            msgs.extend(speaker_tick(sch, sec))
        # 候办巡检器月检（G-ref 件C·M-ref）：每月首检一次机判行，未达阈值零动作零输出
        msgs.extend(候办月检(state))
        # 册外扫描器月检（G-ref 件2）：与候办月检同轮，差集=0 零输出，只报警不收编
        msgs.extend(册外月检(state))
        # 值域月检（G-ref 件3 立制·G-ref 件2 扩口·卡D）：与候办月检同轮，违例=0 零输出，只报警不修册
        msgs.extend(值域月检(state))
        # 格械对账月检（G-ref 件6·细则第五条3）：与候办月检同轮，三源核对差集=0 零输出，差集报警不阻塞
        msgs.extend(格械月检(state))
        # 械月检两核（械族细则 v1.3 第十五条·G-ref 件3）：与格械月检同轮，空族/指针失效/trial/重检，报警不阻塞
        msgs.extend(械月检两核(state))
        # 失败预算累计核（械族细则 v1.4 第十五条 5·G-ref 件6 新目首跑）：与械月检两核同轮，报警出候裁标记不阻塞
        msgs.extend(失败预算累计核(state))
        # 席间送达月检对账（G-ref 件3）：与候办月检同轮，四目落候办册行留痕，生长期只记不判
        msgs.extend(席间送达月检对账(state))
        # 席间投递值守段（信使怪带跑·G-ref 件1）：五分钟节流静默跑投递械 --投递
        # （零新增进程·投递械内过闸留痕；值守带跑失败不阻塞主环·候件探针与月检口径不受影响）
        if now().timestamp() - state.get('_投递值守', 0) >= 300:
            state['_投递值守'] = now().timestamp()
            try:
                import subprocess as _sp
                _sp.run([sys.executable, 投递械_FP, '--投递'],
                        stdout=_sp.PIPE, stderr=_sp.STDOUT, timeout=60, cwd=DIR)
            except Exception as _e:
                print('[%s] 席间投递值守异常（不阻塞）：%s' % (stamp(), type(_e).__name__))
        if msgs:
            emit(msgs, sch, state)
            print('[%s] 发出 %d 条自动汇报' % (stamp(), len(msgs)))
        if msgs or len(state.get('late', [])) != n0 or state.get('_候办月检') \
                or state.get('_册外月检') or state.get('_值域月检') or state.get('_格械月检') \
                or state.get('_械月检两核') or state.get('_失败预算核') \
                or state.get('_送达对账') or state.get('_投递值守'):
            json.dump(state, open(state_fp, 'w', encoding='utf-8'))
        # 数据保鲜·驾驶舱上站同步（工单 G-ref 第4步·machine job·非席位任务）
        # schedule.site_sync.enabled 开关；every_min 间隔跑 tools/驾驶舱上站.py（builder 产出→镜像通道推上站）
        fs = sch.get('site_sync') or {}
        if fs.get('enabled') and now().timestamp() - state.get('_site_sync', 0) >= fs.get('every_min', 30) * 60:
            _hmd5 = _hall_md5()  # 件6 变化驱动：投影源无变化跳过生成不落盘不推站（办法第八条）
            if state.get('_syncsig') == _hmd5:
                pass
            else:
                try:
                    import subprocess as _sp
                    _r = _sp.run([sys.executable, os.path.join(DIR, '驾驶舱上站.py')],
                                 stdout=_sp.PIPE, stderr=_sp.STDOUT, timeout=600, cwd=DIR)
                    _tail = (_r.stdout or b'').decode('utf-8', 'replace').strip().splitlines()
                    _txt = _tail[-1] if _tail else '完成'
                except Exception as _e:
                    _txt = '失败：' + str(_e)[:100]
                state['_site_sync'] = now().timestamp()
                state['_syncsig'] = _hmd5
                json.dump(state, open(state_fp, 'w', encoding='utf-8'))
                emit([{'room': 'r14', 'name': '书房', 'time': stamp(),
                       'text': '〔机器〕' + _txt}], sch, state)
                print('[%s] 机务行：%s' % (stamp(), _txt))
        time.sleep(60)

if __name__ == '__main__':
    main()
