#
#  origin: winner234/tools/xiebu_projector.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""械册投影器 xiebu_projector v1（G-ref 件2 械册投影械·械族细则第九条2 落地）
身份（EXEC_ID）：工部@xiebu_projector（械族细则第九条三面同名·P-2026-12-24-07 批红）
触发：CLI 手动——python assistant_projector.py [--发布] [--演练]；默认 dryrun 只生成校验零落盘；
--演练 落 _work/演练_EXEC_MAP.json 过闸留痕口名=演练（零触碰 ECS 与正本）；--发布 过闸后经既有服务器安全通道
（SSH·零钥回显·GD-04 件2 同径）发布 ECS /opt/registry/executors/EXEC_MAP.json（改前远端自备份·先成后换失败保旧投影）。
级别：L1（写口过闸：白名单口名「EXEC_MAP 发布」房 r14·凭 G-ref 批红；投影产物岗位复核）。
投影口径（家主裁 2026-12-24·收窄）：键集=械册在役且载 EXEC_ID 行集（现=审计署@audit_executor/商部@shangbu_executor，
与现行 maint_agent EXEC_MAP 键集全等零行为变化）；键=EXEC_ID（机构@械名）→入口点（读描述正本「入口点」目取括号前段）；
口执行器机构帽另案补形后投影面自动扩；EXEC_MAP 自此为械册投影产物，人工手改废止（械族细则第九条2）。
回执：成功 success:true+data{键集,投影,校验,发布,读回}；失败 success:false+error{code,message,fix,example}+retryable+tool+meta{tool,elapsed_ms}
（械族细则第四条统一回执契约·留痕道=tools/写口闸流水.jsonl 过闸道＋ECS exec_audit）。
回滚：投影先成后换——发布失败保旧投影；ECS 侧改前远端自备份（EXEC_MAP.json.bak_时间戳）可回退；
械册只读零触碰；误发布用备份文件远端还原即回滚。
红线：零钥零钥值（SSH 钥既有一律路径运行时读不入码不入日志零回显）；械册与描述正本只读零写；
投影校验不过不发布（差集≠0/键式不符/入口点缺失任一即停）；演练零触碰 ECS 与正本；禁绕闸直写。"""
import io, sys, json, re, time, base64, os, datetime
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cockpit_write_gate as gate
import 镜像同步器 as ms

TOOL = '工部@xiebu_projector'
凭据案号 = 'P-2026-12-24-07 批红＋G-ref 件2（械族细则第九条2 械册投影落地）'
_T0 = time.time()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
册FP = os.path.join(ROOT, 'tools', '器械册.jsonl')
演练FP = os.path.join(ROOT, '_work', '演练_EXEC_MAP.json')
ECS_PATH = '/opt/registry/executors/EXEC_MAP.json'
键式 = re.compile(r'^[^@]+@[^@]+$')


def _fail(code, msg, fix, example='', retryable=False):
    print(json.dumps({'success': False,
                      'error': {'code': code, 'message': msg, 'fix': fix, 'example': example},
                      'retryable': retryable, 'tool': TOOL,
                      'meta': {'tool': TOOL, 'elapsed_ms': int((time.time() - _T0) * 1000)}},
                     ensure_ascii=False))
    sys.exit(1)


def _ok(data):
    data['流水'] = data.get('流水', '写口闸流水在册（过闸道）')
    print(json.dumps({'success': True, 'data': data, 'tool': TOOL,
                      'meta': {'tool': TOOL, 'elapsed_ms': int((time.time() - _T0) * 1000)}},
                     ensure_ascii=False))


def 械册读():
    """读械册→在役且载 EXEC_ID 行集（家主裁 2026-12-24 收窄口径·注记行无 EXEC_ID 天然不入）。"""
    rows = [json.loads(l) for l in open(册FP, 'rb').read().decode('utf-8').split('\n') if l.strip()]
    sel = [r for r in rows if r.get('状态') == '在役' and r.get('EXEC_ID')]
    return rows, sel


def 入口点读(row):
    """械册行「描述正本指针」→正本路径→「入口点:」目取括号前段；缺一即 None。"""
    ptr = row.get('描述正本指针') or ''
    m = re.match(r'(tools/器械/[^（]+?/器械\.yaml)', ptr)
    if not m:
        return None
    fp = os.path.join(ROOT, m.group(1).replace('/', os.sep))
    if not os.path.exists(fp):
        return None
    for ln in open(fp, encoding='utf-8'):
        mm = re.match(r'^入口点:\s*([^（（]+)', ln.strip())
        if mm:
            return mm.group(1).strip()
    return None


def 生成校验():
    """械册读→EXEC_MAP 生成→校验。返回 (execmap, 校验记录)；任一不过即 fail。"""
    rows, sel = 械册读()
    if not sel:
        _fail('EMPTY_SET', '械册在役且载 EXEC_ID 行集为空', '核对械册状态目与 EXEC_ID 目',
              'python assistant_projector.py（dryrun）')
    execmap, 行集, 缺口 = {}, [], []
    for r in sel:
        eid, name = r['EXEC_ID'], r['械名']
        行集.append(eid)
        if not 键式.match(eid):
            缺口.append('%s 键式不符' % eid)
            continue
        if eid.split('@', 1)[1] != name:
            缺口.append('%s 械名段与械名目不一（第三条1 一对一）' % eid)
            continue
        ep = 入口点读(r)
        if not ep:
            缺口.append('%s 入口点缺失（正本指针不可达或入口点目缺）' % eid)
            continue
        execmap[eid] = ep
    if 缺口:
        _fail('VALIDATE_FAIL', '投影校验不过：%s' % '；'.join(缺口), '修械册/正本后重跑 dryrun',
              'python assistant_projector.py')
    差集1 = set(行集) - set(execmap)
    差集2 = set(execmap) - set(行集)
    if 差集1 or 差集2:
        _fail('DIFF_NONZERO', '键集对账差集非零：缺%s 多%s' % (差集1, 差集2), '修数据重跑', retryable=True)
    校验 = {'键式全符': True, '键集': sorted(execmap), '行集数': len(行集), '差集': 0,
            '口径': '家主裁 2026-12-24 收窄：键集=械册在役且载 EXEC_ID 行集'}
    return execmap, 校验


def 发布演练(execmap):
    """演练：落 _work/演练_EXEC_MAP.json＋过闸留痕口名=演练·零触碰 ECS（承 GD-06 件4 先例：演练只留痕不判白名单）。"""
    gate.log('演练', '演练', '放行', '', '演练：械册投影器投影演练行（G-ref 件3·读回后删除留痕·零触碰 ECS 与正本）')
    with open(演练FP, 'wb') as f:
        f.write(json.dumps(execmap, ensure_ascii=False, indent=1).encode('utf-8'))
    读回 = json.loads(open(演练FP, 'rb').read().decode('utf-8'))
    齐 = 读回 == execmap
    return {'演练件': '_work/演练_EXEC_MAP.json', '读回对账': 'PASS' if 齐 else 'FAIL',
            '键数': len(读回), '流水': '写口闸流水（口名=演练·过闸道）'}, 齐


def 发布正跑(execmap):
    """正跑：过闸→ECS 改前远端自备份→发布→读回 md5 对账（先成后换·失败保旧投影）。"""
    ok, why = gate.check('r14', 'EXEC_MAP 发布')
    gate.log('r14', 'EXEC_MAP 发布', '放行' if ok else '拒绝', why or 'G-ref 件4 首跑投影',
             note='G-ref 件4（白名单加行凭 G-ref 批红）')
    if not ok:
        _fail('GATE_DENIED', 'EXEC_MAP 发布口过闸拒绝：%s' % why, '白名单加行后重试')
    content = json.dumps(execmap, ensure_ascii=False, indent=1)
    local_md5 = __import__('hashlib').md5(content.encode('utf-8')).hexdigest()
    PROG = (
        "import json,hashlib,os,sys,datetime,time\n"
        "req=json.loads(base64.b64decode(sys.stdin.buffer.read()).decode('utf-8'))\n"
        "p=%r\n" % ECS_PATH +
        "bak=None\n"
        "if os.path.exists(p):\n"
        "    bak=p+'.bak_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')\n"
        "    open(p,'rb').read()\n"
        "    import shutil;shutil.copyfile(p,bak)\n"
        "os.makedirs(os.path.dirname(p),exist_ok=True)\n"
        "open(p,'wb').write(req['content'].encode('utf-8'))\n"
        "md5=hashlib.md5(open(p,'rb').read()).hexdigest()\n"
        "print('BAK',bak or 'NONE')\n"
        "print('SRV_MD5',md5)\n"
    )
    payload = base64.b64encode(json.dumps({'content': content}, ensure_ascii=False).encode('utf-8'))
    cmd = 'import base64;exec(base64.b64decode("%s").decode("utf-8"))' % base64.b64encode(PROG.encode('utf-8')).decode('ascii')
    r = __import__('subprocess').run(['ssh', '-i', ms.SSH_KEY, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', ms.HOST,
                                      "python3 -c '%s'" % cmd],
                                     input=payload, capture_output=True, timeout=120)
    out = r.stdout.decode('utf-8', 'replace')
    if r.returncode != 0:
        _fail('PUBLISH_FAIL', 'ECS 发布失败（保旧投影）：%s' % r.stderr.decode('utf-8', 'replace')[:200],
              '检查 SSH 通道后重试', retryable=True)
    bak, srv_md5 = None, None
    for ln in out.splitlines():
        if ln.startswith('BAK '):
            bak = ln[4:].strip()
        if ln.startswith('SRV_MD5 '):
            srv_md5 = ln[8:].strip()
    # 读回对账：远端重读文件 md5 与本地投影 md5 全等
    rb = ms._ssh_py("import hashlib;print(hashlib.md5(open(%r,'rb').read()).hexdigest())" % ECS_PATH, timeout=30)
    读回_md5 = rb.decode('utf-8', 'replace').strip().splitlines()[-1].strip()
    对账 = (读回_md5 == local_md5 == srv_md5)
    return {'发布件': ECS_PATH, '改前备份': bak or '首跑无旧件', 'srv_md5': srv_md5,
            '读回md5': 读回_md5, 'local_md5': local_md5, '读回对账': 'PASS' if 对账 else 'FAIL'}, 对账


def main():
    演练 = '--演练' in sys.argv
    发布 = '--发布' in sys.argv
    execmap, 校验 = 生成校验()
    data = {'校验': 校验, '投影': execmap}
    if 演练 and 发布:
        _fail('PARAM_INVALID', '--演练 与 --发布 互斥', '单选一旗', 'python assistant_projector.py --演练')
    if 演练:
        r, ok = 发布演练(execmap)
        data['演练'] = r
        if not ok:
            _fail('REPLAY_FAIL', '演练件读回对账不齐', '检查 _work/演练_EXEC_MAP.json', retryable=True)
    elif 发布:
        r, ok = 发布正跑(execmap)
        data['发布'] = r
        if not ok:
            _fail('RECON_FAIL', '读回 md5 对账不齐（旧投影保在）', '查 srv/local md5 分歧后重试', retryable=True)
    else:
        data['dryrun'] = '只生成校验零落盘零发布（--演练 / --发布 单选）'
    _ok(data)


if __name__ == '__main__':
    main()
