# -*- coding: utf-8 -*-
"""demo@hall_mail_deliverer · 席间投递械（信箱投递执行器·demo world）
① 身份：席间投递器 v1 · EXEC_ID=工部@席间投递器 · 投递段——读分单路由判定行增量→按席准入写目标席信箱格→全程零模型裁量
② 触发：CLI（--投递|--演练）；判读正本=路由判定册（config 占位路径，行式见 demo_data 样例）
③ 级别：L1（信箱格只加行写口·口名「席间送达台账加行」房 r14；只投递不判读不裁决不改单据本体）
④ 回执：success:true+data{扫描行数,投递行数,投递明细} / success:false+error{code,message,fix,example}+retryable+tool+meta{tool,elapsed_ms}（统一回执契约）
⑤ 回滚：信箱行只加行·误投行由收件席签收注记后销账注记处置（历史行零触碰·不加删改）；械故障不丢判定行（路由判定册为兜底正本·重跑幂等去重）
⑥ 红线：零钥零钥值；台账只加行（指纹查重防重投·历史行零触碰）；投递械全程零模型裁量（只转录判读输出·不新增判断）；演练行口名=演练·落演练域·正册零残留
信箱格：DATA_DIR/hall_delivery_ledger.jsonl（信封四目行式 v1·只加行）；流水：DATA_DIR/write_gate_flow.jsonl（过闸道）
"""
import io, sys, os, json, re, time, datetime
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 路径 config 占位：数据目录可经环境变量覆盖，缺省落 repo demo_data（示例世界口径·真实部署由部署方配置）
DATA_DIR = os.environ.get('ORDERSHIFT_DATA_DIR') or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'demo_data')
ROUTE_FP = os.path.join(DATA_DIR, 'routing_judgments.jsonl')
TAI_FP = os.path.join(DATA_DIR, 'hall_delivery_ledger.jsonl')
TAI_YL_FP = os.path.join(DATA_DIR, 'demo_hall_delivery_ledger.jsonl')
LIU_FP = os.path.join(DATA_DIR, 'write_gate_flow.jsonl')
EXEC_ID = '工部@席间投递器'
TOOL = EXEC_ID
凭据 = 'OS-DEMO-CRED-01'

# ── 响应时限=关注面映射（零裁量纯映射）──
时限映射 = {'即办面': 5, '进度关注面': 15, '值守面': 60}


def _now():
    return datetime.datetime.now()


def _stamp():
    return _now().strftime('%Y-%m-%d %H:%M:%S')


def _回执(ok, data=None, err=None, retryable=False, t0=None):
    ms = int((time.time() - t0) * 1000) if t0 else 0
    if ok:
        return {'success': True, 'data': data, 'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': ms}}
    return {'success': False, 'error': err or {'code': 'UNKNOWN', 'message': '', 'fix': '', 'example': ''},
            'retryable': retryable, 'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': ms}}


def _读行(fp):
    if not os.path.exists(fp):
        return []
    out = []
    for l in open(fp, 'rb').read().decode('utf-8').split('\n'):
        l = l.strip()
        if not l:
            continue
        try:
            out.append(json.loads(l))
        except Exception:
            continue
    return out


def _加行(fp, row):
    raw = open(fp, 'rb').read().decode('utf-8') if os.path.exists(fp) else ''
    eol = '\r\n' if '\r\n' in raw else '\n'
    out = raw
    if out and not out.endswith('\n'):
        out += eol
    out += json.dumps(row, ensure_ascii=False) + eol
    open(fp, 'wb').write(out.encode('utf-8'))


def _流水行(口名, 状态, 凭据目, 备注, 演练=False):
    """流水留痕（微单八列·序号自取当日最大+1）·演练行口名=演练零残留语义"""
    if 演练:
        口名, 备注 = '演练', (备注 + '·演练') if 备注 else '演练'
    raw = open(LIU_FP, 'rb').read().decode('utf-8')
    rows = [json.loads(l) for l in raw.split('\n') if l.strip()]
    day = _now().strftime('%Y-%m-%d')
    pat = re.compile(r'XZ-%s-(\d+)' % re.escape(day))
    vals = [int(m.group(1)) for r in rows for k in ('编号', '微单号')
            for m in [pat.fullmatch(str(r.get(k) or ''))] if m]
    wd_pat = re.compile(r'WD-%s-(\d+)' % re.escape(day))
    wd_vals = [int(m.group(1)) for r in rows for k in ('编号', '微单号')
               for m in [wd_pat.fullmatch(str(r.get(k) or ''))] if m]
    xz = 'XZ-%s-%d' % (day, (max(vals) + 1) if vals else 1)
    wd = 'WD-%s-%03d' % (day, (max(wd_vals) + 1) if wd_vals else 1)
    row = {"编号": xz, "时刻": _stamp(), "状态": "办结", "凭据": 凭据目,
           "卷宗位": "demo_data/write_gate_flow.jsonl", "房号": "r14", "口名": 口名, "放行/拒绝": 状态,
           "原因": 备注, "备注": 备注, "微单号": wd, "单据级": "微单", "留痕道": "写口闸",
           "主体": "r14", "动作": 口名, "耗时": "—"}
    eol = '\r\n' if '\r\n' in raw else '\n'
    out = raw
    if not out.endswith('\n'):
        out += eol
    out += json.dumps(row, ensure_ascii=False) + eol
    open(LIU_FP, 'wb').write(out.encode('utf-8'))
    return xz, wd


def _指纹(判):
    """判定行指纹（幂等去重键·零裁量机械拼接）"""
    return '|'.join(str(判.get(k, '')) for k in ('单号', '可见级', '部门队列', '关注面', '时刻'))


def 投递(演练=False):
    """读判定行增量→按席准入写目标席信箱格（只加行·指纹查重防重投·零裁量）"""
    t0 = time.time()
    判行 = _读行(ROUTE_FP)
    台账 = _读行(TAI_FP if not 演练 else TAI_YL_FP)
    已投 = {r.get('指纹') for r in 台账 if r.get('行型') == '信箱行'}
    投递明细 = []
    for 判 in 判行:
        fp = _指纹(判)
        if not str(判.get('单号', '')).strip():
            continue
        for 席名, 席判 in (判.get('席') or {}).items():
            if not 席判.get('准入'):
                continue
            键 = fp + '|' + 席名
            if 键 in 已投:
                continue  # 幂等：同判定行同席已投不重投（历史行零触碰）
            关注面 = str(判.get('关注面', '值守面'))
            时限 = next((v for k, v in 时限映射.items() if 关注面.startswith(k)), 60)
            row = {"行型": "信箱行", "收件席": 席名, "关联单号": 判.get('单号', ''),
                   "可见级": 判.get('可见级', ''), "响应时限": 时限,
                   "判定依据": 判.get('判定依据', ''), "部门队列": 判.get('部门队列', ''),
                   "关注面": 关注面, "类目": 判.get('类目', ''),
                   "单据本体指针": 判.get('单据本体指针', ''),
                   "指纹": 键, "状态": "未读", "投递时刻": _stamp(),
                   "投递凭据": 凭据, "投递械": EXEC_ID}
            _加行(TAI_FP if not 演练 else TAI_YL_FP, row)
            已投.add(键)
            投递明细.append({'收件席': 席名, '关联单号': row['关联单号'], '可见级': row['可见级'],
                             '响应时限': 时限, '台账': '正册' if not 演练 else '演练域'})
    xz = ''
    if 投递明细 and not 演练:
        xz, _ = _流水行('席间送达台账加行', '放行', 凭据,
                        '投递 %d 行：%s' % (len(投递明细), '；'.join('%s←%s' % (d['收件席'], d['关联单号']) for d in 投递明细)[:120]))
    elif 投递明细 and 演练:
        xz, _ = _流水行('演练', '放行', 凭据, '演练投递 %d 行·正册零残留' % len(投递明细), 演练=True)
    return _回执(True, {'扫描判定行': len(判行), '投递行数': len(投递明细),
                        '投递明细': 投递明细, '流水': xz or '零投递零留痕',
                        '台账': 'demo_data/hall_delivery_ledger.jsonl' if not 演练 else 'demo_data/demo_hall_delivery_ledger.jsonl',
                        '演练': bool(演练)}, t0=t0)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    t0 = time.time()
    if '--演练' in argv:
        out = 投递(演练=True)
    elif '--投递' in argv or not argv:
        out = 投递(演练=False)
    else:
        out = _回执(False, err={'code': 'PARAM_INVALID', 'message': '未知参数 %s' % ' '.join(argv),
                                'fix': '用 --投递|--演练', 'example': 'python hall_mail_deliverer.py --投递'},
                    retryable=True, t0=t0)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
