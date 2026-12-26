#
#  origin: winner234/tools/jiaojieyu_generator.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""交接语生成器 jiaojieyu_generator v1（G-ref 件2 械化三械之一·单据细则第五条候议械转正）
身份（EXEC_ID）：工部@jiaojieyu_generator（械族细则第九条三面同名·P-2026-12-24-06 批红）
触发：CLI 手动——python handover_pack_generator.py --案名 "…" [--工单号 GD-日期-序] [--日期 YYYY-MM-DD]
[--对话主题 "…"] [--out 路径] [--房 r14] [--演练] [--填 "键=值" ...]；
--填 可迭加任意占位替换（如 --填 "一句单名=械族细则升 v1.4"），未供占位原样保留由岗位填（模板 v1.0 七格骨架）。
默认落 _work/交接语_【案名】_【日期】.md；通用旗 --演练 落 _work/演练_交接语_….md。
级别：L1（写口过闸：白名单口名「交接语新建」凭 G-ref 批红；只新建不覆盖，目标已存即拒）。
回执：成功 success:true+data{out,七格在读回}；失败 success:false+error{code,message,fix,example}+retryable+tool
+meta{tool,elapsed_ms}（械族细则第四条统一回执契约·留痕道=tools/写口闸流水.jsonl 过闸道＋交接语文件本体）。
回滚：误生成件删除留痕（新建文件不入册零引用即可废）；流水行只加行零改。
红线：零钥零涉密字段（模板口径）；只新建零覆盖；模板蓝本 tools/模板/交接语_模板_v1.0.md 零触碰；禁绕闸直写。"""
import io, sys, json, argparse, time, os, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cockpit_write_gate as gate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '模板', '交接语_模板_v1.0.md')
TOOL = '工部@jiaojieyu_generator'
凭据案号 = 'P-2026-12-24-06 批红＋G-ref 件2（单据细则第五条候议械转正）'
七格 = ('## 一 · 施工凭据（缺件即停）', '## 二 · 件序摘要', '## 三 · 施工纪律（全程有效）',
       '## 四 · 占号现状', '## 五 · 关键参考件', '## 六 · 开局指令', '## 七 · 两卡语句')
_T0 = time.time()


def _fail(code, msg, fix, example='', retryable=False):
    print(json.dumps({'success': False,
                      'error': {'code': code, 'message': msg, 'fix': fix, 'example': example},
                      'retryable': retryable, 'tool': TOOL,
                      'meta': {'tool': TOOL, 'elapsed_ms': int((time.time() - _T0) * 1000)}},
                     ensure_ascii=False))
    sys.exit(1)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--案名', required=True)
    p.add_argument('--工单号', default='【工单 GD-日期-序】')
    p.add_argument('--日期', default=time.strftime('%Y-%m-%d'))
    p.add_argument('--对话主题', default='施工对话')
    p.add_argument('--out', default='')
    p.add_argument('--房', default='r14')
    p.add_argument('--演练', action='store_true')
    p.add_argument('--填', nargs='*', default=[])
    a = p.parse_args()

    try:
        tpl = open(TPL, encoding='utf-8').read()
    except OSError:
        _fail('NOT_FOUND', '模板蓝本缺失 %s' % TPL, '核对 tools/模板/ 落位', '', retryable=True)
    text = (tpl.replace('【案名】', a.案名).replace('【工单 GD-日期-序】', a.工单号)
               .replace('【日期】', a.日期).replace('【对话主题】', a.对话主题)
               .replace('【XZ 写口流水顺延号】', '【销账后由施工岗填】'))
    for kv in a.填:
        if '=' not in kv:
            _fail('PARAM_INVALID', '--填 参数缺「=」：%s' % kv, '键=值 形式', '--填 "一句单名=械族细则升 v1.4"')
        k, v = kv.split('=', 1)
        text = text.replace('【%s】' % k, v)
    if '<!--' in text:
        text = re.sub(r'<!--.*?-->\n\n?', '', text, flags=re.S)  # 模板使用注记·填毕删除

    safe = re.sub(r'[\\/:*?"<>|]', '_', a.案名)
    if a.演练:
        out = a.out or os.path.join(ROOT, '_work', '演练_交接语_%s_%s.md' % (safe, a.日期))
        gate.log('演练', '演练', '放行', '', '演练：交接语生成器演练件（G-ref 件4·零涉密零钥·零触碰正本面）')
    else:
        out = a.out or os.path.join(ROOT, '_work', '交接语_%s_%s.md' % (safe, a.日期))
        note = '工单号=%s 凭据=%s' % (a.工单号, 凭据案号)
        if os.path.exists(out):
            _fail('PARAM_INVALID', '目标已存在（只新建零覆盖）：%s' % out,
                  '换 --out 或处置旧件', '--out 路径')
        if not gate.pass_gate(a.房, '交接语新建', note):
            _fail('PERMISSION_DENIED', '闸层拒绝（口 交接语新建 房 %s 不在白名单）' % a.房,
                  '勿重试；走工单法源呈报或核对白名单', '')
    open(out, 'wb').write(text.encode('utf-8'))
    back = open(out, encoding='utf-8').read()  # 读回验证
    missing = [s for s in 七格 if s not in back]
    if missing:
        _fail('UNKNOWN', '读回验证缺格：%s' % '、'.join(missing), '查模板落位与替换逻辑', '', retryable=True)
    print(json.dumps({'success': True,
                      'data': {'out': out, '读回': '七格骨架齐·占位待岗位填',
                               '演练': bool(a.演练), '凭据': 凭据案号, '流水': '写口闸流水在册（过闸道）'},
                      'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': int((time.time() - _T0) * 1000)}},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
