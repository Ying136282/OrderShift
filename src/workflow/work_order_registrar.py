#
#  origin: winner234/tools/gongdan_registrar.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""工单登记器 gongdan_registrar v1（G-ref 件2 械化三械之一·单据细则第五条候议械转正）
身份（EXEC_ID）：工部@gongdan_registrar（械族细则第九条三面同名·P-2026-12-24-06 批红）
触发：CLI 手动两子命令——「开出」python work_order_registrar.py 开出 --编号 GD-日期-序 --事项 "…" --凭据 "…" --卷宗位 "…" [--房 r14] [--备注 "…"]；
「销账」python work_order_registrar.py 销账 --编号 GD-日期-序 --销账凭据 回单文件名 --事项 "…" --凭据 "…" --卷宗位 "…" [--备注 "…"]。
通用旗：--演练（落 _work/演练工单登记册.jsonl·流水行口名=演练·零触碰正本）。
级别：L1（写口过闸：白名单口名「工单登记册加行」凭 G-ref 批红·产出行岗位复核；六目齐校验 #159《工单条》）。
回执：成功 success:true+data{编号,行,流水}；失败 success:false+error{code,message,fix,example}+retryable+tool+meta{tool,elapsed_ms}
（械族细则第四条统一回执契约·留痕道=tools/工单登记册.jsonl 只加行＋tools/写口闸流水.jsonl 过闸道）。
回滚：登记册只加行零删零改，误行凭工单法源走勘误注记行销正（不改历史行）。
红线：零钥零钥值；只加行零删行零改既有键值；销账=状态行式补记不改行；演练零触碰正本；禁绕闸直写。"""
import io, sys, json, argparse, time, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cockpit_write_gate as gate

REG_FP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '工单登记册.jsonl')
DRILL_FP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '_work', '演练工单登记册.jsonl')
TOOL = '工部@gongdan_registrar'
凭据案号 = 'P-2026-12-24-06 批红＋G-ref 件2（单据细则第五条候议械转正）'
六目 = ('编号', '时刻', '状态', '事项', '凭据', '卷宗位')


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


def _rows(fp):
    try:
        return [json.loads(x) for x in open(fp, encoding='utf-8') if x.strip()]
    except OSError:
        return []


def _append(fp, row):
    raw = open(fp, 'rb').read().decode('utf-8') if os.path.exists(fp) else ''
    eol = '\r\n' if '\r\n' in raw else '\n'
    out = raw + (eol if raw and not raw.endswith('\n') else '')
    out += json.dumps(row, ensure_ascii=False) + '\n'
    open(fp, 'wb').write(out.encode('utf-8'))


def _落行(args, row, 口名):
    for k in 六目:
        if not row.get(k):
            _fail('PARAM_MISSING', '六目缺目：%s' % k, '补齐 %s 后重试' % k,
                  'python work_order_registrar.py %s --编号 G-ref --事项 "…" --凭据 "…" --卷宗位 "…"' % args.cmd)
    rows = _rows(REG_FP if not args.演练 else DRILL_FP)
    if not args.演练:
        hit = [r for r in rows if r.get('编号') == args.编号]
        if args.cmd == '开出' and hit:
            _fail('PARAM_INVALID', '编号 %s 已在册（%d 行·状态=%s）' % (args.编号, len(hit), hit[-1].get('状态')),
                  '换新编号（领号顺延）或走销账子命令', 'python work_order_registrar.py 销账 --编号 %s …' % args.编号)
    note = '工单号=%s 凭据=%s%s' % (args.编号, 凭据案号, ' 演练' if args.演练 else '')
    if args.演练:
        gate.log('演练', '演练', '放行', '', '演练：工单登记器%s演练行（G-ref 件4·零触碰正本）' % args.cmd)
        _append(DRILL_FP, row)
        back = _rows(DRILL_FP)
        hit = [r for r in back if r.get('编号') == args.编号 and r.get('状态') == row['状态']]
        if not hit:
            _fail('UNKNOWN', '演练读回验证未命中', '查 _work/演练工单登记册.jsonl 行形制', '', retryable=True)
        return {'编号': args.编号, '行': hit[-1], '演练': True, '读回': '演练册读回命中', '流水': '写口闸流水口名=演练行在册'}
    if not gate.pass_gate(args.房, 口名, note):
        _fail('PERMISSION_DENIED', '闸层拒绝（口 %s 房 %s 不在白名单）' % (口名, args.房),
              '勿重试；走工单法源呈报或核对 cockpit_write_gates.json 白名单', '')
    _append(REG_FP, row)
    back = _rows(REG_FP)
    hit = [r for r in back if r.get('编号') == args.编号 and r.get('状态') == row['状态']]
    if not hit:
        _fail('UNKNOWN', '读回验证未命中', '查 tools/工单登记册.jsonl 行形制', '', retryable=True)
    return {'编号': args.编号, '行': hit[-1], '读回': '登记册读回命中'}


_T0 = time.time()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cmd', choices=['开出', '销账'])
    p.add_argument('--编号', required=True)
    p.add_argument('--事项', default='')
    p.add_argument('--凭据', default='')
    p.add_argument('--卷宗位', default='')
    p.add_argument('--销账凭据', default='')
    p.add_argument('--房', default='r14')
    p.add_argument('--备注', default='')
    p.add_argument('--演练', action='store_true')
    a = p.parse_args()
    today = time.strftime('%Y-%m-%d')
    if a.cmd == '开出':
        row = {'编号': a.编号, '时刻': today, '状态': '占号中', '事项': a.事项,
               '凭据': a.凭据, '卷宗位': a.卷宗位}
        if a.备注:
            row['备注'] = a.备注
        _ok(_落行(a, row, '工单登记册加行'))
    else:
        if not a.销账凭据:
            _fail('PARAM_MISSING', '销账缺销账凭据（回单文件名）', '补 --销账凭据 后重试',
                  'python work_order_registrar.py 销账 --编号 GD-x --销账凭据 施工回单_GD-x.md …')
        row = {'编号': a.编号, '时刻': today, '状态': '已销账', '事项': a.事项,
               '凭据': a.凭据, '卷宗位': a.卷宗位,
               '销账凭据': a.销账凭据, '销账时刻': today}
        if a.备注:
            row['备注'] = a.备注
        _ok(_落行(a, row, '工单登记册加行'))


if __name__ == '__main__':
    main()
