#
#  origin: winner234/tools/cockpit_write_gate.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""写口白名单闸（G-ref 施工件）：房→写口白名单，默认拒绝，动作留痕。
同闸同源：secretary_proxy.py 与 night_watch.py 共读本模块与 gates 文件
（tools/cockpit_write_gates.json），不复制两份白名单；每次调用重读 gates 文件（热生效，不重启）。
纪律（承《房卡提示词编译规约》第四条「闸词分离」）：白名单只进闸层不进任何提示词；
默认拒绝（白名单外一律拒）；拒绝必留痕附原因；流水只加行不改行。"""
import json, os, re
from datetime import datetime, timezone, timedelta

DIR = os.path.dirname(os.path.abspath(__file__))
GATES_FP = os.path.join(DIR, 'cockpit_write_gates.json')
LOG_FP = os.path.join(DIR, '写口闸流水.jsonl')
HOLDS_FP = os.path.join(DIR, '闸层停工标记.jsonl')  # M-ref 候裁标记（独立于白名单结构·只加不删·零标记零影响）
SUPERVISOR_ROOM = 'r8'  # 监察席（按 rooms 实际核·G-ref 件B）
TZ = timezone(timedelta(hours=8))

def load_gates():
    """每次调用重读 gates 文件（热生效，不重启）。文件缺失/损坏→空表（默认拒绝）。"""
    try:
        return json.load(open(GATES_FP, encoding='utf-8')).get('gates', {})
    except Exception:
        return {}

# ── 强制人批类层（G-ref 件4·《模型分层调度办法》第六条）：四类高危写口
#    （对外发消息/删文件/付款/输密码）闸层拦截→批红闸倒计时60秒→人类点准方放行；
#    未批一律拒绝并留痕。硬约束归闸层不托付模型层（办法第五条）；每次调用重读热生效。
CONFIRM_FP = os.path.join(DIR, '批红闸.jsonl')  # 批红闸台账（只加行状态机：候批→已批·人类亲准→已用）
CONFIRM_WINDOW = 60  # 批红闸倒计时（秒·办法第六条）
ESC_FLAG_FP = os.path.join(DIR, '急停旗.flag')  # 急停旗（G-ref 件5·办法第七条：旗在位全口拒绝·撤旗仅人类亲为）

def esc_flag_up():
    """急停旗在位判定（每次调用现读文件）：旗在→True。"""
    return os.path.exists(ESC_FLAG_FP)

def human_category(port):
    """口名命中强制人批类→类目名；未命中→''（每次调用重读 gates 文件热生效）。"""
    try:
        hcg = json.load(open(GATES_FP, encoding='utf-8')).get('human_confirm_gates', {})
    except Exception:
        return ''
    p = port or ''
    for cat, ports in hcg.items():
        if cat.startswith('_'):
            continue
        if isinstance(ports, list) and p in ports:
            return cat
    return ''

def _confirm_rows():
    try:
        return [json.loads(x) for x in open(CONFIRM_FP, encoding='utf-8') if x.strip()]
    except Exception:
        return []

def _confirm_alive(row, now):
    if row.get('状态') != '候批':
        return False
    try:
        exp = datetime.strptime(row['超时时刻'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ)
        return exp > now
    except Exception:
        return False

def confirm_state(room, port):
    """该房口最新批红闸状态：(闸id, 状态)。状态∈无闸|候批|超时|已批·人类亲准。"""
    now = datetime.now(TZ)
    hits = [r for r in _confirm_rows()
            if r.get('房') == (room or '') and r.get('口') == (port or '')]
    if not hits:
        return '', '无闸'
    r = hits[-1]
    st = r.get('状态')
    if st == '已批·人类亲准':
        return r.get('闸id'), st
    if st == '候批':
        return r.get('闸id'), ('候批' if _confirm_alive(r, now) else '超时')
    return '', '无闸'  # 已用/超时等历史终态→新写需新闸

def confirm_open(room, port, payload=None, note=''):
    """开批红闸（60 秒倒计时）：候批行入账（只加行）；同房口候批窗内重复开闸复用现闸。返回闸id。"""
    tid, st = confirm_state(room, port)
    if st == '候批':
        return tid
    now = datetime.now(TZ)
    try:
        seq = sum(1 for x in open(CONFIRM_FP, encoding='utf-8') if x.strip()) + 1
    except OSError:
        seq = 1
    tid = 'PH-%s-%04d' % (now.strftime('%Y%m%d%H%M%S'), seq)
    row = {'闸id': tid, '房': room or '', '口': port or '', '状态': '候批',
           '开闸时刻': now.strftime('%Y-%m-%d %H:%M:%S'),
           '超时时刻': (now + timedelta(seconds=CONFIRM_WINDOW)).strftime('%Y-%m-%d %H:%M:%S'),
           '倒计时秒': CONFIRM_WINDOW,
           'payload': payload if isinstance(payload, (dict, list, str, int, float)) else None,
           'note': note or '', '凭据': 'G-ref 件4 强制人批类批红闸（办法第六条）'}
    with open(CONFIRM_FP, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return tid

def confirm_row(闸id):
    hits = [r for r in _confirm_rows() if r.get('闸id') == 闸id]
    return hits[-1] if hits else None

def confirm_seal(闸id):
    """人类点准封闸（仅经 proxy /write_confirm 人类亲为准入）：候批窗内→状态=已批·人类亲准；
    超时/无闸→拒绝留痕。返回 (True,'')/(False,拒由)。"""
    now = datetime.now(TZ)
    row = confirm_row(闸id)
    if not row:
        log('人类', '批红闸确认', '拒绝', '闸id不存在', '闸id=%s' % 闸id)
        return False, '闸id不存在'
    if row.get('状态') == '已批·人类亲准':
        return True, ''
    if row.get('状态') != '候批' or not _confirm_alive(row, now):
        log(row.get('房'), '批红闸确认', '拒绝', '批红闸已超时（60 秒未点准·未批拒绝）', '闸id=%s' % 闸id)
        return False, '批红闸已超时（60 秒窗·未批拒绝）'
    row['状态'] = '已批·人类亲准'
    row['批准时刻'] = now.strftime('%Y-%m-%d %H:%M:%S')
    with open(CONFIRM_FP, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')  # 状态机只加行：新行承载新状态
    return True, ''

def confirm_consume(闸id):
    """闸用讫封账（一次闸一次写）：状态=已用。"""
    now = datetime.now(TZ)
    row = confirm_row(闸id)
    if row and row.get('状态') == '已批·人类亲准':
        row['状态'] = '已用'
        row['用讫时刻'] = now.strftime('%Y-%m-%d %H:%M:%S')
        with open(CONFIRM_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')

def check(room, port):
    """过闸判定：放行 (True, '')；拒绝 (False, '口不在白名单')。"""
    ok = (port or '') in load_gates().get(room or '', [])
    return ok, ('' if ok else '口不在白名单')

def log(room, port, verdict, reason='', note=''):
    """写口动作留痕：原四格（时刻、房号、口名、放行/拒绝）+ 通格五核心列
    （G-ref 件1：编号/时刻/状态/凭据/卷宗位，新行起照通格，旧行零追改）。
    状态承词表映射：放行→办结、拒绝→驳回；编号=写闸族-日期-全局行序（册器行内部编号，
    非文书族表成员，形制仍照通格第三条「族前缀-日期-序号」）。只加行不改行。"""
    now = datetime.now(TZ)
    try:
        seq = sum(1 for x in open(LOG_FP, encoding='utf-8') if x.strip()) + 1
    except OSError:
        seq = 1
    row = {'编号': 'XZ-%s-%02d' % (now.strftime('%Y-%m-%d'), seq),
           '时刻': now.strftime('%Y-%m-%d %H:%M:%S'),
           '状态': '办结' if verdict == '放行' else '驳回',
           '凭据': note or reason or '闸层留痕（过闸判定本行即凭据）',
           '卷宗位': 'tools/写口闸流水.jsonl',
           '房号': room or '', '口名': port or '', '放行/拒绝': verdict}
    if reason:
        row['原因'] = reason
    if note:
        row['备注'] = note
    row = 微单加列(row, '写口闸', 主体=room or '—', 动作=port or '—')  # G-ref 件1：旧键 凭据/状态 已在·封装只补缺列零覆盖
    with open(LOG_FP, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row

# ── 微单骨架统一加列封装（G-ref 件1·《单据与文书形制细则案》批红 2026-12-24）：
#    一次械调用＝一行微单（句：主谓宾定状补六格齐）。八列骨架：微单号（WD-日期-序）/
#    单据级（=微单）/留痕道（读口检索/写口闸）/主体（岗位名·缺省「—」零编造）/
#    动作（械名@CAPIDX·读口行以 label 代、写口行以口名代·零编造）/凭据（工单号/案号/法源·
#    无则「—」）/状态（成功/拒绝/失败+错误码）/耗时（ms·可测则填·缺「—」）。
#    加列纪律：只补缺列零覆盖既有键（写口通格旧键 编号/时刻/状态/凭据/卷宗位/房号/口名/
#    放行/拒绝 原样保留·历史行零触碰）；微单号 WD-日期-序按册内当日序独立连续
#    （读口册/写口册各计各册），序号取该册当日已有 WD 行最大序+1。
微单八列 = ('微单号', '单据级', '留痕道', '主体', '动作', '凭据', '状态', '耗时')

def _wd_next_seq(fp):
    """该册当日已有 WD 行最大序+1（无 WD 行→1；文件缺失→1）。"""
    try:
        today = datetime.now(TZ).strftime('%Y-%m-%d')
        mx = 0
        for x in open(fp, encoding='utf-8'):
            m = re.search(r'"WD-%s-(\d+)"' % today, x)
            if m:
                mx = max(mx, int(m.group(1)))
        return mx + 1
    except OSError:
        return 1

def 微单加列(row, 留痕道, 主体='—', 动作='—', 凭据='—', 状态='—', 耗时='—', fp=None):
    """对单行补微单八列（只补缺列·零覆盖既有键）。fp 缺省=写口闸流水（本册）。"""
    if '微单号' not in row:
        row['微单号'] = 'WD-%s-%03d' % (datetime.now(TZ).strftime('%Y-%m-%d'),
                                       _wd_next_seq(fp or LOG_FP))
    for k, v in (('单据级', '微单'), ('留痕道', 留痕道 or '—'),
                 ('主体', 主体 or '—'), ('动作', 动作 or '—'),
                 ('凭据', 凭据 or '—'), ('状态', 状态 or '—'),
                 ('耗时', 耗时 if 耗时 else '—')):
        if k not in row:
            row[k] = v
    return row

# ── M-ref 候裁标记层（G-ref 件B 专项授权 第五/六条·只停不判）：

def _holds_rows():
    """标记行全量（文件缺失/损坏→空·零标记零影响）。"""
    try:
        return [json.loads(x) for x in open(HOLDS_FP, encoding='utf-8') if x.strip()]
    except Exception:
        return []

def hold_frozen(工单号):
    """工单最后一行标记状态=冻结 → True；无标记/已解封 → False（默认零影响）。"""
    hits = [r for r in _holds_rows() if str(r.get('对象工单号') or '') == str(工单号 or '')]
    return bool(hits) and hits[-1].get('状态') == '冻结'

def hold_set(房, 工单号, 凭据, 事实='', 条文='第五条'):
    """停工令置标记（M-ref 第五/六条·四目齐）：只停不判，解封权在署长。
    ①房=监察席（非监察房一律拒）②对象工单号∈工单登记册（不在册拒）；
    过→标记行+流水 label=停工令+文书册加行（讨论纪要·已归档·四目入注记）；
    拒→流水 label=停工令 verdict=拒绝。返回 (True,'')/(False,拒由)。"""
    if (房 or '') != SUPERVISOR_ROOM:
        log(房 or '', '停工令', '拒绝', '非监察席房不可置停工令标记（第五条·监察席=%s）' % SUPERVISOR_ROOM,
            '对象工单号=%s' % 工单号)
        return False, '非监察席房不可置停工令标记'
    try:
        reg = [json.loads(x).get('编号') for x in open(os.path.join(DIR, '工单登记册.jsonl'), encoding='utf-8') if x.strip()]
    except Exception:
        reg = []
    if str(工单号 or '') not in {str(x) for x in reg if x}:
        log(房, '停工令', '拒绝', '对象工单号不在登记册', '对象工单号=%s' % 工单号)
        return False, '对象工单号不在登记册'
    now = datetime.now(TZ)
    row = {'对象工单号': 工单号, '状态': '冻结', '置令房': 房,
           '越规事实': 事实 or '（候载）', '依据条文': 条文 or '第五条',
           '时刻': now.strftime('%Y-%m-%d %H:%M:%S'), '凭据': 凭据 or ''}
    with open(HOLDS_FP, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    log(房, '停工令', '放行', '', '对象工单号=%s 越规事实=%s 依据=%s 凭据=%s'
        % (工单号, row['越规事实'], row['依据条文'], row['凭据']))
    try:  # 第六条：文书册加行（行型=讨论纪要·状态=已归档）
        w = {'行型': '收录', '行型名': '讨论纪要', '文号': '停工令-%s' % 工单号, '状态': '已归档',
             '登记房': 房, '正本指针': 'tools/闸层停工标记.jsonl',
             '凭据': '停工令四目：对象工单号=%s｜越规事实=%s｜依据条文=%s｜时刻=%s（M-ref 第六条）'
                     % (工单号, row['越规事实'], row['依据条文'], row['时刻']),
             '收录时刻': now.strftime('%Y-%m-%d'), '注记': '监察停工令（只停不判·解封权在署长）'}
        with open(os.path.join(DIR, '文书册.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(w, ensure_ascii=False) + '\n')
    except Exception:
        pass
    return True, ''

def hold_clear(房, 工单号, 凭据):
    """署长解封（M-ref 第六条：解封一裁终局）：标记行状态=解封+流水 label=解封。"""
    now = datetime.now(TZ)
    row = {'对象工单号': 工单号, '状态': '解封', '解封房': 房 or '署长直连',
           '时刻': now.strftime('%Y-%m-%d %H:%M:%S'), '凭据': 凭据 or ''}
    with open(HOLDS_FP, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    log(房 or 'r8', '解封', '放行', '', '对象工单号=%s 凭据=%s' % (工单号, row['凭据']))
    return True, ''

def pass_gate(room, port, note='', human_confirmed=False):
    """写口调用统一闸口：先过闸（判定+留痕），返回 True 后调用方方可执行动作。
    强制人批类（G-ref 件4·办法第六条）：命中 human_confirm_gates 且未 human_confirmed
    → 一律拒绝留痕（闸层拦截）；human_confirmed=True 仅由批红闸人类点准道传入。
    M-ref：note 载「工单号=X」且该单被停工令冻结 → 一律冻结拒绝（label=停工令冻结 第五条）；
    零标记且未命中强制人批类时行为与原逐字节一致。"""
    ok, reason = check(room, port)
    if ok and esc_flag_up():  # 急停旗在位→全口拒绝（件5·办法第七条·压过一切放行道含人批闸）
        log(room, port, '拒绝', '急停旗在位·闸层全口拒绝（《模型分层调度办法》第七条·撤旗仅人类亲为）', note)
        return False
    if ok and human_category(port) and not human_confirmed:
        log(room, port, '拒绝', '强制人批类（%s）未人批·闸层拦截（《模型分层调度办法》第六条·G-ref 件4）'
            % human_category(port), note)
        return False
    if ok:
        m = re.search(r'工单号=([^：\s｜]+)', note or '')
        if m and hold_frozen(m.group(1)):
            log(room, '停工令冻结', '拒绝', '工单被停工令冻结候裁（第五条·只停不判）', note)
            return False
    log(room, port, '放行' if ok else '拒绝', reason, note)
    return ok
