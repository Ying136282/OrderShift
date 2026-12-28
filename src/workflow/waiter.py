# -*- coding: utf-8 -*-
"""demo@waiter · 等待续跑械（候件等待三件套·demo world）
① 身份：waiter v1 · EXEC_ID=工部@waiter · 候件三问登记→探针/计划任务注册→ready 自动续跑→超时升级候裁
② 触发：CLI（--登记/--撤件/--列表/--注册任务）＋计划任务轨（schtasks waiter_probe 每 5 分钟 --probe）；
   候件三问（挂起前三问缺一不挂）：等什么（事由）/怎么知道等到了（唤醒探针 cmd:|file:|due:|送达:|resume:/超时分钟）—
   送达:<收件席>[:未读|签收|A档] 为探针型扩展（席间送达台账行·零新械·与停工令册互零写口）/
   等不到怎么办（超时分钟→自动升级候裁）
③ 级别：L1（候件登记/撤件/续跑派发落流水·探针轮询只读+留痕不写册）
④ 回执：success:true+data{候件号,状态,台账} / success:false+error{code,message,fix,example}+retryable+tool+meta{tool,elapsed_ms}
   （统一回执契约·候件中=WAIT_PENDING 态·fix=唤醒条件描述）；候件行=微单一种（单据级=候件·八列照填）
⑤ 回滚：--撤件（候件行加撤件行·台账只加行）；械故障不丢候件事由（状态外置·任何后续对话按候件台账人工接续）
⑥ 红线：零钥零钥值；台账只加行（末态=同候件号最后一行·历史行零触碰）；续跑只执行唤醒列 resume 命令（不绕闸不改法）；演练行口名一律=演练且不残留
候件台账：DATA_DIR/waiting_items_ledger.jsonl（新落位·只加行）；流水：DATA_DIR/write_gate_flow.jsonl（过闸道·轮询行口名=候件轮询）
"""
import io, sys, os, json, re, subprocess, datetime, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 路径 config 占位：数据目录可经环境变量覆盖，缺省落 repo demo_data（示例世界口径·真实部署由部署方配置）
DATA_DIR = os.environ.get('ORDERSHIFT_DATA_DIR') or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'demo_data')
TAI = os.path.join(DATA_DIR, 'waiting_items_ledger.jsonl')
SENT_TAI = os.path.join(DATA_DIR, 'hall_delivery_ledger.jsonl')  # 探针型（送达:）读口·只读
SENT_TAI_YL = os.path.join(DATA_DIR, 'demo_hall_delivery_ledger.jsonl')  # 送达探针演练域·零正册写
LIU = os.path.join(DATA_DIR, 'write_gate_flow.jsonl')
EXEC_ID = '工部@waiter'
TOOL = '工部@waiter'

def _now():
    return datetime.datetime.now()

def _回执(ok, data=None, err=None, retryable=False, t0=None):
    ms = int((time.time() - t0) * 1000) if t0 else 0
    if ok:
        return {'success': True, 'data': data, 'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': ms}}
    return {'success': False, 'error': err or {'code': 'UNKNOWN', 'message': '', 'fix': '', 'example': ''},
            'retryable': retryable, 'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': ms}}

def _流水行(口名, 状态, 凭据, 备注, 演练=False):
    """流水留痕（微单八列·序号自取当日最大+1）·演练行口名=演练"""
    if 演练:
        口名, 备注 = '演练', (备注 + '·演练') if 备注 else '演练'
    raw = open(LIU, 'rb').read().decode('utf-8')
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
    row = {"编号": xz, "时刻": _now().strftime('%Y-%m-%d %H:%M:%S'), "状态": "办结", "凭据": 凭据,
           "卷宗位": "demo_data/write_gate_flow.jsonl", "房号": "r14", "口名": 口名, "放行/拒绝": 状态,
           "原因": 备注, "备注": 备注, "微单号": wd, "单据级": "微单", "留痕道": "写口闸",
           "主体": "r14", "动作": 口名, "耗时": "—"}
    eol = '\r\n' if '\r\n' in raw else '\n'
    out = raw
    if not out.endswith('\n'):
        out += eol
    out += json.dumps(row, ensure_ascii=False) + eol
    open(LIU, 'wb').write(out.encode('utf-8'))
    return xz, wd

def _台账加行(row):
    raw = open(TAI, 'rb').read().decode('utf-8') if os.path.exists(TAI) else ''
    eol = '\r\n' if '\r\n' in raw else '\n'
    out = raw
    if out and not out.endswith('\n'):
        out += eol
    out += json.dumps(row, ensure_ascii=False) + eol
    open(TAI, 'wb').write(out.encode('utf-8'))

def _台账读():
    if not os.path.exists(TAI):
        return []
    return [json.loads(l) for l in open(TAI, 'rb').read().decode('utf-8').split('\n') if l.strip()]

def _末态(候件号):
    """同候件号最后一行状态（台账只加行·末态判定）"""
    st = None
    for r in _台账读():
        if r.get('候件号') == 候件号:
            st = r
    return st

def _下个候件号():
    nums = [r.get('候件号') for r in _台账读() if isinstance(r.get('候件号'), int)]
    return (max(nums) + 1) if nums else 1

def _送达台账读(演练):
    """席间送达台账读口（探针型·只读零写口）：实战读正册·演练读演练域（正册零残留）"""
    fp = SENT_TAI_YL if 演练 else SENT_TAI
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


def _送达探针(唤醒, 演练=False):
    """送达:<收件席>[:未读|签收|A档] 探针型（席间送达台账行）：
    未读=该席信箱格存在未读信箱行；签收=该席存在签收注记行；A档=该席存在未读且类目=A档修正件之行
    （A 档修正件到达·照既有唤醒口径续跑）。零新械·与停工令册互零写口（信到而手不动）。"""
    segs = 唤醒.split(':')
    if len(segs) < 2 or not segs[1].strip():
        raise ValueError('送达探针形制不符（须 送达:<收件席>[:未读|签收|A档]）')
    席名 = segs[1].strip()
    形态 = segs[2].strip() if len(segs) > 2 and segs[2].strip() else '未读'
    if 形态 not in ('未读', '签收', 'A档'):
        raise ValueError('送达探针形态未知：%s（须 未读|签收|A档）' % 形态)
    for r in _送达台账读(演练):
        if r.get('收件席') != 席名:
            continue
        if 形态 == '未读' and r.get('行型') == '信箱行' and r.get('状态') == '未读':
            return True
        if 形态 == '签收' and r.get('行型') == '签收注记':
            return True
        if 形态 == 'A档' and r.get('行型') == '信箱行' and r.get('状态') == '未读' \
                and r.get('类目') == 'A档修正件':
            return True
    return False


def _探针(唤醒, 演练=False):
    """唤醒条件判定：cmd:<命令>（rc=0 即 ready）|file:<路径>（存在即 ready）|due:<YYYY-MM-DD HH:MM>（到时即 ready）
    |送达:<收件席>[:未读|签收|A档]（席间送达台账行·探针型扩展）"""
    if 唤醒.startswith('cmd:'):
        r = subprocess.run(唤醒[4:].strip(), shell=True, capture_output=True, timeout=60)
        return r.returncode == 0
    if 唤醒.startswith('file:'):
        return os.path.exists(os.path.join(DATA_DIR, 唤醒[5:].strip().replace('/', os.sep)))
    if 唤醒.startswith('due:'):
        due = datetime.datetime.strptime(唤醒[4:].strip(), '%Y-%m-%d %H:%M')
        return _now() >= due
    if 唤醒.startswith('送达:'):
        return _送达探针(唤醒, 演练)
    raise ValueError('唤醒条件形制不符（须 cmd:|file:|due:|送达: 前缀）')

def _resume_cmd(唤醒):
    """续跑命令：唤醒列 resume: 前缀段（cmd/file/due 探针＋resume 续跑可并存·分号分隔）"""
    for seg in 唤醒.split(';'):
        seg = seg.strip()
        if seg.startswith('resume:'):
            return seg[7:].strip()
    return ''

def cmd_登记(args, 演练):
    t0 = time.time()
    事由 = args.get('事由') or ''
    唤醒 = args.get('唤醒探针') or ''
    超时 = args.get('超时分钟')
    # 候件三问缺一不挂
    if not 事由 or not 唤醒 or not 超时:
        return _回执(False, err={'code': 'PARAM_MISSING', 'message': '候件三问缺一不挂（事由/唤醒探针/超时分钟）',
                                 'fix': '补齐 --事由 --唤醒探针 --超时分钟 三键再挂',
                                 'example': '--登记 --事由 "示例装机任务" --唤醒探针 "cmd:cargo --version" --超时分钟 60'},
                     retryable=True, t0=t0)
    try:
        _探针(唤醒.split(';')[0].strip())
    except Exception as e:
        return _回执(False, err={'code': 'PARAM_INVALID', 'message': '唤醒条件形制不符：%s' % e,
                                 'fix': '唤醒须 cmd:<命令> | file:<路径> | due:<YYYY-MM-DD HH:MM> | 送达:<收件席>[:形态] 前缀形制',
                                 'example': '--唤醒探针 "cmd:cargo --version;resume:python build.py --start_step 4" 或 "送达:书房格:A档"'},
                     retryable=True, t0=t0)
    n = _下个候件号()
    row = {"微单号": 'HJ-%s-%03d' % (_now().strftime('%Y-%m-%d'), n), "单据级": "候件", "候件号": n,
           "留痕道": "demo_data/waiting_items_ledger.jsonl", "主体": "r14", "动作": "候件登记",
           "凭据": args.get('凭据') or 'OS-DEMO-CRED-02', "状态": "候件中", "耗时": "—",
           "事由": 事由, "唤醒探针": 唤醒, "超时分钟": int(超时),
           "登记时刻": _now().strftime('%Y-%m-%d %H:%M:%S'),
           "配方械": args.get('配方械') or '', "断点步骤": args.get('断点步骤') or '',
           "演练": bool(演练), "口径": "候件三问（等什么/怎么知道等到了/等不到怎么办）缺一不挂"}
    _台账加行(row)
    xz = ''
    if not 演练:
        xz, _ = _流水行('候件登记', '放行', row['凭据'], '候件号 %s·事由=%s' % (n, 事由[:40]))
    return _回执(True, {'候件号': n, '状态': '候件中', 'WAIT_PENDING': True,
                        'fix（唤醒条件）': 唤醒, '超时分钟': int(超时), '流水': xz or '演练零留痕',
                        '台账': 'demo_data/waiting_items_ledger.jsonl'}, t0=t0)

def cmd_probe(args, 演练):
    t0 = time.time()
    got = []
    seen = set()
    for r in _台账读():
        n = r.get('候件号')
        if n in seen or r.get('状态') != '候件中':
            continue
        seen.add(n)
        if r.get('演练') and not 演练:
            continue  # 演练候件不进实战轮询
        if not r.get('演练') and 演练:
            continue
        登 = datetime.datetime.strptime(r['登记时刻'], '%Y-%m-%d %H:%M:%S')
        超时已至 = (_now() - 登).total_seconds() > r['超时分钟'] * 60
        try:
            ready = _探针(r['唤醒探针'].split(';')[0].strip(), 演练=演练)
        except Exception as e:
            ready = False
            got.append({'候件号': n, '探针异常': str(e)[:120]})
        if 超时已至:
            upd = dict(r); upd.update({"动作": "超时升级", "状态": "超时候裁",
                                       "时刻": _now().strftime('%Y-%m-%d %H:%M:%S'),
                                       "口径": "超时未 ready 自动升级候裁（候件行超时目·此时人类才介入）"})
            _台账加行(upd)
            if not 演练:
                xz, _ = _流水行('候件超时升级', '候裁', r['凭据'],
                                '候件号 %s 超时未 ready（事由=%s）·升级候裁' % (n, r['事由'][:40]))
                upd['流水'] = xz
                _台账加行(upd)  # 补流水号（只加行·承末态判定）
            got.append({'候件号': n, '状态': '超时候裁', '事由': r['事由']})
        elif ready:
            rc = None
            resume = _resume_cmd(r['唤醒探针'])
            if resume and not 演练:
                rc = subprocess.run(resume, shell=True, capture_output=True, timeout=600).returncode
            elif resume and 演练:
                rc = 0  # 演练零执行·如实注记
            upd = dict(r); upd.update({"动作": "ready 续跑", "状态": "已续跑",
                                       "时刻": _now().strftime('%Y-%m-%d %H:%M:%S'),
                                       "续跑命令": resume, "续跑rc": rc,
                                       "口径": "探针 ready 自动调配方械/续跑命令续跑（断点步骤=%s）" % (r.get('断点步骤') or '—')})
            _台账加行(upd)
            if not 演练:
                xz, _ = _流水行('候件续跑', '放行', r['凭据'],
                                '候件号 %s ready 自动续跑 rc=%s' % (n, rc))
                upd['流水'] = xz
                _台账加行(upd)
            got.append({'候件号': n, '状态': '已续跑', '续跑rc': rc})
        else:
            if not 演练:
                # 轮询行落流水（只豁计数不豁留痕·口名=候件轮询）
                _流水行('候件轮询', '放行', r['凭据'],
                        '候件号 %s 探针未 ready·WAIT_PENDING 继续候' % n)
            got.append({'候件号': n, '状态': '候件中', '探针': '未 ready'})
    return _回执(True, {'轮询': got, '候件中': len([g for g in got if g.get('状态') == '候件中']),
                        '演练': bool(演练)}, t0=t0)

def cmd_撤件(args, 演练):
    t0 = time.time()
    n = args.get('候件号')
    凭据 = args.get('凭据') or 'OS-DEMO-CRED-02'
    if not n:
        return _回执(False, err={'code': 'PARAM_MISSING', 'message': '缺 --候件号',
                                 'fix': '补 --候件号 N', 'example': '--撤件 --候件号 1'}, retryable=True, t0=t0)
    st = _末态(int(n))
    if not st:
        return _回执(False, err={'code': 'NOT_FOUND', 'message': '候件号 %s 不在台账' % n,
                                 'fix': '先 --列表 查候件号', 'example': '--列表'}, retryable=False, t0=t0)
    upd = dict(st); upd.update({"动作": "撤件", "状态": "撤件", "时刻": _now().strftime('%Y-%m-%d %H:%M:%S'),
                                "凭据": 凭据, "口径": "撤件（候件行加行式·历史行零触碰）"})
    _台账加行(upd)
    xz = ''
    if not 演练:
        xz, _ = _流水行('候件撤件', '放行', 凭据, '候件号 %s 撤件' % n)
    return _回执(True, {'候件号': int(n), '状态': '撤件', '流水': xz or '演练零留痕'}, t0=t0)

def cmd_列表(args, 演练):
    t0 = time.time()
    末 = {}
    for r in _台账读():
        末[r['候件号']] = r
    out = [{'候件号': k, '状态': v.get('状态'), '事由': v.get('事由'), '唤醒探针': v.get('唤醒探针'),
            '超时分钟': v.get('超时分钟'), '登记时刻': v.get('登记时刻'), '演练': v.get('演练', False)}
           for k, v in sorted(末.items())]
    return _回执(True, {'候件': out, '候件中': len([o for o in out if o['状态'] == '候件中'])}, t0=t0)

def cmd_注册任务(args, 演练):
    t0 = time.time()
    self = os.path.abspath(__file__)
    r = subprocess.run(['schtasks', '/Create', '/F', '/TN', 'waiter_probe', '/SC', 'MINUTE', '/MO', '5',
                        '/TR', 'python %s --probe' % self],
                       capture_output=True, timeout=60)
    ok = r.returncode == 0
    return _回执(ok, {'任务名': 'waiter_probe', '周期': '每 5 分钟 --probe', 'rc': r.returncode,
                      'stderr': r.stderr.decode('gbk', 'replace')[:200] if not ok else ''}, t0=t0)

def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    t0 = time.time()
    演练 = '--演练' in argv
    args = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith('--') and a != '--演练':
            key = a[2:]
            val = True
            if i + 1 < len(argv) and not argv[i + 1].startswith('--'):
                val = argv[i + 1]; i += 1
            args[key] = val
        i += 1
    if args.get('登记'):
        out = cmd_登记(args, 演练)
    elif args.get('probe') is True or args.get('探针') is True:
        out = cmd_probe(args, 演练)
    elif args.get('撤件'):
        out = cmd_撤件(args, 演练)
    elif args.get('列表') is True:
        out = cmd_列表(args, 演练)
    elif args.get('注册任务') is True:
        out = cmd_注册任务(args, 演练)
    else:
        out = _回执(False, err={'code': 'PARAM_MISSING', 'message': '缺子命令',
                                'fix': '用 --登记|--probe|--撤件|--列表|--注册任务',
                                'example': 'python waiter.py --登记 --事由 X --唤醒探针 "cmd:cargo --version" --超时分钟 60'},
                    retryable=True, t0=t0)
    print(json.dumps(out, ensure_ascii=False))

if __name__ == '__main__':
    main()
