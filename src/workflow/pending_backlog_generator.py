#
#  origin: winner234/tools/huidan_generator.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""施工回单生成器 huidan_generator v1（G-ref 件2 械化三械之一·单据细则第五条候议械转正）
身份（EXEC_ID）：工部@huidan_generator（械族细则第九条三面同名·P-2026-12-24-06 批红）
触发：CLI 手动——python pending_backlog_generator.py --工单号 GD-日期-序 --案名 "…" [--法源 "…"] [--岗位 "…"]
[--期限 "…"] [--凭据 "…"] [--out 路径] [--房 r14] [--演练]；骨架填实=已供实参的确定字段（工单号/案名/日期），
其余【占位】原样保留由岗位填（模板第五条口径：骨架生成内容岗位填）。通用旗 --演练 落 _work/演练_。
级别：L1（写口过闸：白名单口名「施工回单新建」凭 G-ref 批红；只新建不覆盖，目标已存即拒）。
回执：成功 success:true+data{out,五段在读回}；失败 success:false+error{code,message,fix,example}+retryable+tool
+meta{tool,elapsed_ms}（械族细则第四条统一回执契约·留痕道=tools/写口闸流水.jsonl 过闸道＋回单文件本体）。
回滚：误生成件删除留痕（回单为新建文件·不入册零引用即可废）；流水行只加行零改。
红线：零钥零钥值；只新建零覆盖（目标已存在拒）；模板蓝本 tools/模板/施工回单_模板_v1.0.md 零触碰；禁绕闸直写。"""
import io, sys, json, argparse, time, os, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cockpit_write_gate as gate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '模板', '施工回单_模板_v1.0.md')
TOOL = '工部@huidan_generator'
凭据案号 = 'P-2026-12-24-06 批红＋G-ref 件2（单据细则第五条候议械转正）'
五段 = ('## 一 · 销账凭据', '## 二 · 验收三判据逐项', '## 三 · 逐件施工记录',
       '## 四 · 发现单（候裁不阻塞）', '## 五 · 改前备份与施工纪律自检')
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
    p.add_argument('--工单号', required=True)
    p.add_argument('--案名', required=True)
    p.add_argument('--法源', default='')
    p.add_argument('--岗位', default='')
    p.add_argument('--期限', default='')
    p.add_argument('--凭据', default='')
    p.add_argument('--out', default='')
    p.add_argument('--房', default='r14')
    p.add_argument('--演练', action='store_true')
    a = p.parse_args()

    try:
        tpl = open(TPL, encoding='utf-8').read()
    except OSError:
        _fail('NOT_FOUND', '模板蓝本缺失 %s' % TPL, '核对 tools/模板/ 落位', '', retryable=True)
    today = time.strftime('%Y-%m-%d')
    text = tpl.replace('【GD-日期-序】', a.工单号).replace('【案名】', a.案名)
    if a.期限:
        text = text.replace('【日期】内完工', '%s 内完工' % a.期限)
    if a.凭据:
        text = text.replace('【验收锚点】落账', a.凭据)
    text = re.sub(r'【日期】', today, text)
    if a.法源:
        text = text.replace('【细则名+版本 md5】【条号】＋【上单回单/发现单号（如有）】', a.法源)
    if a.岗位:
        text = text.replace('【验收锚点】', a.岗位)
    text = text.replace('【工单号】', a.工单号)
    text = text.replace('【写口闸流水 XZ-…~… N行在册·读口检索流水 GDxxxx-Jx-xx 各行在册·候核清单/演练件路径在案】',
                        '【销账后由施工岗填流水区间】')
    if '<!--' in text:
        text = re.sub(r'<!--.*?-->\n\n?', '', text, flags=re.S)  # 模板使用注记·填毕删除

    if a.演练:
        out = a.out or os.path.join(ROOT, '_work', '演练_施工回单_%s.md' % a.工单号)
        gate.log('演练', '演练', '放行', '', '演练：回单生成器演练件（G-ref 件4·零触碰正本面）')
    else:
        out = a.out or os.path.join(ROOT, '施工回单_%s_%s.md' % (a.工单号, a.案名))
        note = '工单号=%s 凭据=%s' % (a.工单号, 凭据案号)
        if os.path.exists(out):
            _fail('PARAM_INVALID', '目标已存在（只新建零覆盖）：%s' % out,
                  '换 --out 或走工单法源处置旧件', '--out 路径')
        if not gate.pass_gate(a.房, '施工回单新建', note):
            _fail('PERMISSION_DENIED', '闸层拒绝（口 施工回单新建 房 %s 不在白名单）' % a.房,
                  '勿重试；走工单法源呈报或核对白名单', '')
    open(out, 'wb').write(text.encode('utf-8'))
    back = open(out, encoding='utf-8').read()  # 读回验证
    missing = [s for s in 五段 if s not in back]
    if missing:
        _fail('UNKNOWN', '读回验证缺段：%s' % '、'.join(missing), '查模板落位与替换逻辑', '', retryable=True)
    print(json.dumps({'success': True,
                      'data': {'out': out, '读回': '五段骨架齐·占位待岗位填',
                               '演练': bool(a.演练), '凭据': 凭据案号, '流水': '写口闸流水在册（过闸道）'},
                      'tool': TOOL, 'meta': {'tool': TOOL, 'elapsed_ms': int((time.time() - _T0) * 1000)}},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
