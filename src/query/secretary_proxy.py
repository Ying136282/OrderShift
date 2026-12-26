#
#  origin: winner234/tools/cockpit_secretary_proxy.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""公署席位本机代理：驾驶舱页面 → 本代理(127.0.0.1:8096) → 本地模型网关。
按 POST 的 room 参数取 cockpit_rooms.json 对应岗位卡；无 room 回落秘书席。
纪律：key 只在代理侧读 cockpit_secrets.local.json（allow=true 即署长授权）；
key 不进前端、不留访问日志、不入册。无 secrets 或模型不可达时回落本地规则。"""
import json, re, os, sys, glob, time, urllib.request, urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.dirname(os.path.abspath(__file__))
PORT = 8096
sys.path.insert(0, DIR)
import cockpit_write_gate as wgate  # 写口白名单闸（G-ref）：同闸同源，每次调用重读 gates 文件

def secrets():
    try:
        j = json.load(open(os.path.join(DIR, 'cockpit_secrets.local.json'), encoding='utf-8'))
        return j if j.get('allow') else {}
    except Exception:
        return {}

def load_rows():
    try:
        return json.load(open(os.path.join(ROOT, '公署驾驶舱_data.json'), encoding='utf-8'))
    except Exception:
        return {}

TRACE_FP = os.path.join(DIR, '读口检索流水.jsonl')
_KEYISH = re.compile(r'(sk-[\w\-]{8,}|(?:key|token|secret|password)\s*[=:：]\s*\S+|[A-Za-z0-9_\-]{32,})', re.I)

def _scrub(q, n=120):
    """问句留痕脱敏：钥形样式一律替换〔脱敏〕（保密纪律：铭钥不入流水），再截 120 字。"""
    return _KEYISH.sub('〔脱敏〕', str(q or ''))[:n]

def _trace(room, q, label, matched, returned, extra_refs=None):
    """读口检索留痕（工单 G-ref 件2·GD-11 扩 extra 引用）：
    问答检索元数据落读口检索流水（extra 只记原文引用 ref 不记正文不记钥值）；
    写口分支不留痕（写口已走写口闸流水，两册分离）；留痕失败不阻断问答主链路。
    G-ref 件1：行接微单加列封装（只补缺列·旧键 ts/room/q/label/matched/
    returned 全保留·留痕道=读口检索·凭据承 label·动作承 label 零编造）。"""
    try:
        row = {'ts': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'room': room or 'r14',
               'q': _scrub(q), 'label': label, 'matched': matched, 'returned': returned}
        if extra_refs:
            row['extra'] = extra_refs
        row = wgate.微单加列(row, '读口检索', 主体=room or '—', 动作=label or '—',
                            凭据=label or '—', 状态='成功', fp=TRACE_FP)
        with open(TRACE_FP, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception:
        pass

def _match_rows(key, sents):
    return [r for r in sents if key in (r['s'][3] + ' ' + r['s'][2] + ' ' + r.get('nl', ''))]

# ── 原文按需附卷（工单 G-ref 件1）：薄云指针路由——行=门牌，问及详情时按需拉单件原文
# 注入当次问答上下文，不落册不上厅。钥运行时读文件（零落码零回显零入流水）：
#   折子正本读口（GD-11 探得）：/api/hall_pending?full=1 给 md5→path 映射 → /api/org_file?path= 取正文
#   （折子档位 org/guanlixi·钥道 keyfile.txt）；inbox 窗内信 → /api/inbox fetch（钥道 tools/keyfile.txt）。
_REG2 = 'http://example.com:8090'
_FOLD_KEY_FP = os.path.join(ROOT, 'keyfile.txt')
_INBOX_KEY_FP = os.path.join(DIR, 'keyfile.txt')
_INTENT_RE = re.compile(r'内容|评价|分析|审议|建议|意见|详情|详细|原文|正文|评论|观点|判断')

def _voice_get(path, key_fp, timeout=12):
    key = open(key_fp, encoding='utf-8').read().strip()
    req = urllib.request.Request(_REG2 + path, headers={'X-Voice-Key': key})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8'))

def _fetch_fold_original(md5head):
    try:
        hall = _voice_get('/api/hall_pending?full=1', _FOLD_KEY_FP)
        for it in hall.get('items', []):
            if ((it.get('md5') or '')[:8]) == md5head and it.get('path'):
                j = _voice_get('/api/org_file?path=' + urllib.parse.quote(it.get('path')), _FOLD_KEY_FP)
                return (j.get('content') or '')[:1500]
        return ''
    except Exception:
        return ''

def _fetch_mail_original(mail_id):
    try:
        for m in (_voice_get('/api/inbox', _INBOX_KEY_FP, timeout=15).get('mails') or []):
            if str(m.get('id')) == str(mail_id):
                return (str(m.get('body') or ''))[:1500]
        return ''
    except Exception:
        return ''

# ── 附卷通道③④⑤（工单 G-ref · 判据契约 QY-04/05/06）：指针与读口成对可达（第四条）
_PCASE_RE = re.compile(r'P-\d{4}-\d{2}-\d{2}-\d{2}')
_QY_RE = re.compile(r'QY-\d{2}(?!\d)')
_LAW_RE = re.compile(r'《([^《》]{2,24})》')
_LAW_ORGS = ('demo_world', 'libu_li', 'lifaxi', 'hubu', 'gongbu', 'libu', 'jiancha', 'zongli')
# ^ 后三名 G-ref 件2 增补：吏部(libu)·监察岗(jiancha)·总理岗(zongli) 正本首发布后附卷可达（org_book 在册 org_id）

def _read_local(fp):
    try:
        return open(fp, encoding='utf-8').read()[:1500]
    except Exception:
        return ''

def _fetch_case_original(case, prefer=''):
    """通道③（QY-06）：议案号 → 本地递案稿正本全文；prefer=题名提示（同案号多件时选对件）。"""
    hits = sorted(glob.glob(os.path.join(ROOT, '递案稿_%s_*.md' % case)))
    if prefer:
        hit2 = [h for h in hits if prefer in os.path.basename(h)]
        if hit2:
            hits = hit2
    return _read_local(hits[0]) if hits else ''

def _fetch_contract_original(qy):
    """通道④（QY-06）：契约号 → 备案文本正本全文（内文含该契约号件）。"""
    for fp in sorted(glob.glob(os.path.join(ROOT, '备案文本_*.md'))):
        txt = _read_local(fp)
        if qy in txt:
            return txt
    return ''

def _fetch_law_original(name):
    """通道⑤（QY-06）：条例名 → 礼部标准库正本（gov/条例/<org>/<名>.md），回落本地递案稿。"""
    for org in _LAW_ORGS:
        try:
            j = _voice_get('/api/org_file?path=' + urllib.parse.quote('gov/条例/%s/%s.md' % (org, name)),
                           _FOLD_KEY_FP, timeout=6)
            c = (j.get('content') or '').strip()
            if c:
                return str(c)[:1500]
        except Exception:
            pass
    hits = sorted(glob.glob(os.path.join(ROOT, '递案稿_*_%s_*.md' % name)))
    return _read_local(hits[0]) if hits else ''

def _row_text(r):
    """行指针全文：s[2]+s[3]+s[4]+nl（登记册销账凭据在 s[4]，含契约号/案号指针）。"""
    s = r.get('s') or ['', '', '', '']
    return ' '.join([s[2] if len(s) > 2 else '', s[3] if len(s) > 3 else '',
                     s[4] if len(s) > 4 else '', r.get('nl', '')])

def _gram_score(q, t):
    """问句 4 字片段在行文中的命中数（强相关度）。"""
    n = 0
    for run in re.findall(r'[\u4e00-\u9fa5]{4,}', q):
        for i in range(len(run) - 3):
            if run[i:i + 4] in t:
                n += 1
    return n

def _strong_rows(q, rows, n=10):
    """强命中行：行文含问句任一 ≥4 字连续片段；按片段数降序、新先行（抑制顺带命中挤窗·GD-16 勘误）。"""
    hit = [r for r in rows if _gram_score(q, _row_text(r)) > 0]
    hit.sort(key=lambda r: (r['day'], r.get('ts') or ''), reverse=True)
    hit.sort(key=lambda r: -_gram_score(q, _row_text(r)))
    return (hit or rows)[:n]

def _extra_pointer_copies(q, rows, seen):
    """通道③④⑤产出 [(ref, txt)]：问句指针优先、强命中行次之，按相关度降序取件；
    契约/议案/条例候选按问句意图加权；去重共用 seen（QY-06）。
    案号件选名：取指针前紧邻中文段作题名提示（同案号多件防串——P-2026-12-17-01 双件实例）。"""
    b_case = 1 if re.search(r'议案|案号|递案稿', q) else 0
    b_qy = 1 if '契约' in q else 0
    b_law = 1 if ('条例' in q or '宪法' in q) else 0
    cands = []
    texts = [(100, q)] + [(_gram_score(q, _row_text(r)), _row_text(r)) for r in _strong_rows(q, rows)]
    for score, t in texts:
        for c in _PCASE_RE.findall(t):
            ref = '议案 ' + c
            if ref in seen:
                continue
            seen.add(ref)
            head = t.split(c)[0]
            cn = re.findall(r'[\u4e00-\u9fa5]{2,}', head)
            cands.append((score + b_case, len(cands), ref, _fetch_case_original(c, cn[-1] if cn else '')))
        for y in _QY_RE.findall(t):
            ref = '契约 ' + y
            if ref in seen:
                continue
            seen.add(ref)
            cands.append((score + b_qy, len(cands), ref, _fetch_contract_original(y)))
        for name in _LAW_RE.findall(t):
            ref = '条例《' + name + '》'
            if ref in seen:
                continue
            seen.add(ref)
            cands.append((score + b_law, len(cands), ref, _fetch_law_original(name)))
    cands.sort(key=lambda x: (-x[0], x[1]))
    return [(ref, txt) for _, _, ref, txt in cands if txt]

# ── 四格查询口挂接（批次五单2·G-ref）：问句命中四格意图时先调查政.查询，
# 结果并入附卷上下文（不落册不上厅），label 记「四格查询」；查政纯只读零钥值（M-ref 查执分离）
# 技能意图词（G-ref 件6 联动 第三条）：问句含技能格/技能册→查政第五格按需返（不并入默认四格）
_FOURGRID_RE = re.compile(r'四格|身份格|法度格|资源格|器械格|技能格|技能册|编制|写口|白名单|档位|law_load_mode|'
                          r'修正案|名位|礼遇|器械|执行器|模型号|在编|草稿格|草稿')  # 草稿格/草稿=G-ref 单件扩目（候裁准扩）

def _fourgrid_extra(room, q=''):
    try:
        import 查政
        qn = q or ''
        g = ('草稿' if re.search(r'草稿格|草稿', qn)
             else '技能' if re.search(r'技能格|技能册', qn)
             else None)  # 草稿格路由=G-ref 单件（问句层入口·机读道不动·查政.query(房,"草稿")）
        res = 查政.query(room or 'r14', g)
        return '【四格查询·%s】\n%s' % (room or 'r14', json.dumps(res.get('格', {}), ensure_ascii=False)[:1500])
    except Exception:
        return ''

def retrieve(q, data, room=''):
    """问答检索（工单 G-ref 件1 改造）：
    ①结构化凭据优先（#议案号→mail 信件号→md5 尾8）②中文串整串+2字滑窗匹配
    ③命中行 (day,ts) 倒序取 20 ④零命中回落今日行（答席仍有真台账·共律不编造）。"""
    sents = data.get('sents', [])
    rows, label = [], ''
    m = re.search(r'#(\d{2,3})', q)
    if m:
        key = '#' + m.group(1)
        rows, label = _match_rows(key, sents), '查 ' + key
    if not rows:
        for key in set(re.findall(r'mail\s*(\d{2,6})', q, re.I)):
            rows += _match_rows('mail ' + key, sents)
        if rows:
            label = '查 mail 信件号'
    if not rows:
        for key in set(re.findall(r'(?<![\w\-])[0-9a-fA-F]{8}(?![\w\-])', q)):
            rows += _match_rows(key, sents)
        if rows:
            label = '查 md5头8'
    if not rows:
        days = sorted({r['day'] for r in sents})
        last = days[-1] if days else ''
        if re.search(r'总结|今天|大厅|日报|哪些|做了什么|干了|做了啥', q):
            rows, label = [r for r in sents if r['day'] == last], '今日（%s）' % last
        else:
            # 分词修复（工单 G-ref）：原实现把整句连续中文当单一词致长句必零命中；
            # 现整串保留并追加 2 字滑窗（去重），命中判据不变
            words = []
            for run in re.findall(r'[\u4e00-\u9fa5]{2,}', q):
                words.append(run)
                if len(run) > 2:
                    words += [run[i:i + 2] for i in range(len(run) - 1)]
            words = list(dict.fromkeys(words))
            rows = [r for r in sents if any(w in (r['s'][0] + r['s'][2] + r.get('nl', '')) for w in words)]
            label = '关键词检索'
    matched = len(rows)
    # 原文按需附卷（工单 G-ref 件1）：命中 mail/待议区行且问句含审议意图时拉至多 2 件原文
    extra, extra_refs, seen = '', [], set()
    if rows and _INTENT_RE.search(q):
        for r in rows[:40]:
            if len(extra_refs) >= 2:
                break
            src, s3 = r.get('src'), (r['s'][3] or '')
            ref = txt = ''
            if src == '待议区' and s3 and s3 != '—' and s3 not in seen:
                seen.add(s3)
                txt = _fetch_fold_original(s3)
                ref = '折子md5头8=' + s3
            elif src == '信箱摘要':
                mid = s3.replace('mail', '').strip()
                if mid and mid != '—' and mid not in seen:
                    seen.add(mid)
                    txt = _fetch_mail_original(mid)
                    ref = 'mail ' + mid
            if txt:
                extra += '\n【原文附卷·%s】\n%s' % (ref, txt)
                extra_refs.append(ref)
        # 通道③④⑤（G-ref·判据 QY-06）：议案号/契约号/条例名指针直取本体，窗口纪律同 QY-05
        for ref, txt in _extra_pointer_copies(q, rows, seen):
            if len(extra_refs) >= 2:
                break
            if txt:
                extra += '\n【原文附卷·%s】\n%s' % (ref, txt)
                extra_refs.append(ref)
        if extra:
            label += '+原文附卷（%s）' % '·'.join(extra_refs)
    if not matched:  # 零命中回落今日行：问答不断链，模型仍只基于台账行回答
        days = sorted({r['day'] for r in sents})
        last = days[-1] if days else ''
        rows = [r for r in sents if r['day'] == last]
        label += '+零命中回落今日（%s）' % last
    # 倒序取窗：新行不再被旧行挤出窗口（原 rows[:8] 时间正序截断为致盲缺陷之二）
    rows = sorted(rows, key=lambda r: (r['day'], r.get('ts') or ''), reverse=True)[:20]
    # 四格意图分流（批次五单2）：命中意图词时查政四格并入附卷，置于台账行之前
    if _FOURGRID_RE.search(q):
        fg = _fourgrid_extra(room, q)
        if fg:
            extra = fg + extra
            label += '+四格查询'
    _trace(room, q, label, matched, len(rows), extra_refs)
    return rows, label, extra

SYS = ('你是公署秘书席（尚家），只服务署长本人。全厅只读，禁批红禁执行禁代签。'
       '回答只基于给出的台账行，不编造；引用凭据编号；简洁中文，先一句结论再列要点。')

COMMON = ('你是公署在册席位，只服务署长（家督）本人。全厅只读，除本岗位写口外无任何写权；'
          '禁批红、禁执行、禁代签、禁裁断司法。回答只基于给出的台账行，不编造；'
          '引用凭据编号；简洁中文，先一句结论再列要点。')

def rooms():
    try:
        return json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8')).get('rooms', {})
    except Exception:
        return {}

def prompt_pack(room):
    """规约-2026-12-14-04：系统提示词=法源正本机械编译投影（builder 产出的 prompt_pack）。
    返回 (text, basis, version)；无 pack 回落 None。"""
    try:
        p = json.load(open(os.path.join(ROOT, '公署驾驶舱_data.json'), encoding='utf-8')).get('prompt_pack', {}).get(room)
        if p and p.get('text'):
            return p['text'], p.get('basis', ''), p.get('v', '')
    except Exception:
        pass
    return None, '', ''

def _gl():
    """_共律 读数（G-ref 件1·只换存放层）：读不到返回空串不阻断。"""
    try:
        return json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8')).get('_共律', '') or ''
    except Exception:
        return ''

def persona(room):
    txt, basis, v = prompt_pack(room or '')
    if txt:
        return txt, basis, v
    rm = rooms().get(room or '', {})
    if rm.get('sys'):
        glc = _gl()
        if glc:
            return glc + rm['sys'], '层4 房卡（cockpit_rooms.json·未编译·含_共律）', ''
        return rm['sys'], '层4 房卡（cockpit_rooms.json·未编译）', ''
    return SYS, '层4 秘书席默认房卡', ''

def _mail_exec(room, payload):
    """mail 口执行器：大厅句追加（daemon_hall 投影道，与守护进程同通道）。"""
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone(timedelta(hours=8)))
    name = rooms().get(room or '', {}).get('name', room or '秘书席')
    # QY-03 契约口径（G-ref）：大厅句 head 前缀一律 4 字〔〕制——mail 传语兜底加〔传语〕
    text = str((payload or {}).get('text', ''))[:200]
    if not (text.startswith('〔') and '〕' in text[:5]):
        text = '〔传语〕' + text
    row = {'day': now.strftime('%Y-%m-%d'), 'ts': now.strftime('%H:%M:%S'),
           'room': room or 'r14', 'name': name, 'head': text}
    with open(os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': 'mail 已落册（daemon_hall）', 'day': row['day'], 'ts': row['ts']}

# 债政认购扣款执行器挂接（工单 G-ref 第3步）：闸层放行后由 tools/债政.认购_exec 承接
# （妖/非户内账主体与币值岗一级禁令与超覆盖倍数三拦·红卡出监察席投影道；认购扣款全走户内账人格凭据）

def _debt_sub_exec(room, payload):
    import 债政
    return 债政.认购_exec(room, payload or {})

def _rate_exec(room, payload):
    import 利率会议
    return 利率会议.利率记账_exec(room, payload or {})

# r4 名位礼政执行器挂接（批次五单4·G-ref）：闸层放行后由 tools/名位礼政.add_row 承接
# （校验→wgate.check('r4',port)→只加行→落行流水；五条红线全在册内·零钥值）
def _mingwei_exec(room, payload):
    import 名位礼政
    p = payload or {}
    ok, reason = 名位礼政.add_row('名位簿', p.get('row') or {}, p.get('凭据签发方', ''))
    return {'exec': '名位簿落行' + ('成功' if ok else '拒绝'), 'reason': reason}

def _liyu_exec(room, payload):
    import 名位礼政
    p = payload or {}
    ok, reason = 名位礼政.add_row('礼遇名单册', p.get('row') or {}, p.get('凭据签发方', ''))
    return {'exec': '礼遇名单册落行' + ('成功' if ok else '拒绝'), 'reason': reason}

# ── r1 三口挂接（批次五单5·G-ref）：publish/amend/mail_legis（器械册三行候接→挂接后只加行注记）
def _publish_exec(room, payload):
    """publish 口：递案稿落盘（输入凭据留痕·builder 转写上厅）＋大厅句〔递案〕。"""
    from datetime import datetime, timezone, timedelta
    p = payload or {}
    case, title, body = str(p.get('case', '')).strip(), str(p.get('title', '')).strip(), str(p.get('body', ''))
    if not (case and title and body):
        return {'exec': 'publish 拒绝', 'reason': 'case/title/body 三件缺一'}
    fp = os.path.join(ROOT, '递案稿_%s_%s.md' % (case, title[:24]))
    with open(fp, 'w', encoding='utf-8') as f:
        f.write('# 递案稿 · %s（%s）\n\n%s\n' % (title, case, body))
    now = datetime.now(timezone(timedelta(hours=8)))
    name = rooms().get(room or '', {}).get('name', room or '')
    row = {'day': now.strftime('%Y-%m-%d'), 'ts': now.strftime('%H:%M:%S'), 'room': room, 'name': name,
           'head': '〔递案〕%s《%s》稿落盘待批' % (case, title[:14])}
    with open(os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': '递案稿落盘', 'file': os.path.basename(fp), 'day': row['day'], 'ts': row['ts']}

def _amend_exec(room, payload):
    """amend 口：复用 legis_submit.py 机械递案道（五检前置·双产物单轨）。
    默认 dry-run 只出五检报告不发送；payload.send=True 才实发（批红后凭据面）。"""
    import subprocess
    p = payload or {}
    case = str(p.get('case', '')).strip()
    hits = sorted(glob.glob(os.path.join(ROOT, '递案稿_%s_*.md' % case)))
    if not hits:
        return {'exec': 'amend 拒绝', 'reason': '本地递案稿未找到（case=%s）' % case}
    args = [sys.executable, os.path.join(DIR, 'legis_submit.py'), hits[0]] + ([] if p.get('send') else ['--dry-run'])
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           cwd=ROOT, timeout=90)
        rep = (r.stdout or '') + (('\n' + r.stderr) if r.stderr.strip() else '')
    except Exception as e:
        return {'exec': 'amend 异常', 'reason': type(e).__name__}
    return {'exec': '五检递案（%s）' % ('实发' if p.get('send') else 'dry-run'),
            'file': os.path.basename(hits[0]), 'code': r.returncode, 'report': rep[-900:]}

def _mail_legis_exec(room, payload):
    """mail_legis 口：立法钥道发信（registry /api/mail·明信片制 body 截 4096 字节）。
    钥运行时读 tools/keyfile.txt——不落码不回显不入日志；payload.send=True 才实发。"""
    p = payload or {}
    to, typ = str(p.get('to', '')).strip(), str(p.get('type', 'mail')).strip()
    body = str(p.get('body', ''))[:4096]
    if not (to and body):
        return {'exec': 'mail_legis 拒绝', 'reason': 'to/body 缺一'}
    if not p.get('send'):
        return {'exec': 'mail_legis dryrun（未实发）', 'to': to, 'type': typ, 'bytes': len(body.encode('utf-8'))}
    key = open(os.path.join(DIR, 'keyfile.txt'), encoding='utf-8').read().strip()
    req = urllib.request.Request(_INBOX_BASE + '/api/mail',
                                 data=json.dumps({'to': to, 'type': typ, 'trade_id': str(p.get('trade_id', '')),
                                                  'body': body}, ensure_ascii=False).encode('utf-8'),
                                 method='POST', headers={'Content-Type': 'application/json', 'X-Voice-Key': key})
    resp = json.loads(urllib.request.urlopen(req, timeout=25).read().decode('utf-8'))
    return {'exec': 'mail_legis 已发', 'to': to, 'resp': str(resp)[:200]}

# 政协席信箱读数执行器挂接（工单 G-ref）：真源 registry /api/inbox（#54 收信口条·立法钥道）。
# 钥从既有一律路径运行时读（tools/keyfile.txt）——不硬编码钥值、不落日志、不回显；
# 默认返回四格摘要（身份/法度/资源/器械）+信件元数据行（id/from/type/字节/正文首行），默认不返回全文；
# 全文凭 L3 读口按需拉取（payload 带 fetch=<信件id> 返回单封全文）。
_INBOX_BASE = 'http://127.0.0.1:8090'  # registry 端点（非钥，同 legis_submit.py 既有一律）

def _inbox_meta(m):
    body = str(m.get('body') or '')
    lines = body.strip().splitlines()
    return {'id': m.get('id'), 'from': m.get('from'), 'type': m.get('type'),
            'bytes': len(body.encode('utf-8')), 'first_line': (lines[0][:40] if lines else '')}

def _inbox_exec(room, payload):
    from datetime import datetime, timezone, timedelta
    p = payload or {}
    key = open(os.path.join(DIR, 'keyfile.txt'), encoding='utf-8').read().strip()
    req = urllib.request.Request(_INBOX_BASE + '/api/inbox', headers={'X-Voice-Key': key})
    mails = json.loads(urllib.request.urlopen(req, timeout=20).read().decode('utf-8')).get('mails') or []
    fetch = p.get('fetch')
    if fetch is not None:  # L3 全文拉取口：按需单封（窗口=近 50 封）
        for m in mails:
            if str(m.get('id')) == str(fetch):
                return {'格': '全文拉取（L3 读口）', **_inbox_meta(m), 'ts': m.get('ts'), 'body': m.get('body')}
        return {'格': '全文拉取（L3 读口）', 'error': '信件不在近 50 封窗口（id=%s）' % fetch}
    tz8 = timezone(timedelta(hours=8))
    today = datetime.now(tz8).strftime('%Y-%m-%d')
    n_today = sum(1 for m in mails
                  if datetime.fromtimestamp(int(m.get('ts') or 0), tz8).strftime('%Y-%m-%d') == today)
    return {'四格': {
                '身份': '%s·政协席信箱读口（立法钥道·钥不落对话不落日志不回显）' % (room or 'r1'),
                '法度': '信箱只增不删（messages.jsonl）·#54 收信口条·默认不返全文·全文凭 L3 读口 fetch=<id> 按需',
                '资源': '窗口内 %d 封·今日 %d 封' % (len(mails), n_today),
                '器械': 'inbox 口执行器（G-ref 挂接）·类型=真源读数·留痕道=写口闸流水'},
            '信件元数据': [_inbox_meta(m) for m in mails]}

# ── r3 户部两口挂接（阶段一·工单 G-ref·总任务书 ZRD-2026-12-18-01）：
# 税收征缴口承 税政.税行 现成本体（第二条 动作即记账·首期设零真册零资金流）；
# 司库账册口承 司库账册政.落行（第二十六条·凭据号必填/科目九类/只加行/零钥值）。
# 两口默认演练册，实写正本候选候批红凭据面（总任务书批红清单）。
def _tax_exec(room, payload):
    import 税政
    p = payload or {}
    if room != 'r3':
        return {'exec': '税收征缴拒绝', 'reason': '越权房（税收征缴口白名单仅 r3）'}
    税种 = str(p.get('税种', ''))
    if 税政.科目号(税种) == '':
        return {'exec': '税收征缴拒绝', 'reason': '税种不在科目表（SF-01 家耗附征/SF-02 市集交易税 第八条）'}
    try:
        税基, 税额 = float(p.get('税基', 0) or 0), float(p.get('税额', 0) or 0)
        if 税基 < 0 or 税额 < 0:
            return {'exec': '税收征缴拒绝', 'reason': '税基/税额须为非负数'}
    except (TypeError, ValueError):
        return {'exec': '税收征缴拒绝', 'reason': '税基/税额须为数值'}
    if not p.get('凭据'):
        return {'exec': '税收征缴拒绝', 'reason': '凭据缺失——无凭据不记行（第二十六条）'}
    row = 税政.税行(税种, 税基, p.get('税率', ''), 税额, str(p.get('扣缴口', '')),
                   str(p.get('凭据')), 演练=not p.get('send'))
    if p.get('send'):
        return {'exec': '税收征缴候选（未实写）', 'reason': '实写正本候选候批红凭据面（总任务书批红清单）', '行': row}
    fp = os.path.join(ROOT, '_work', '演练税册.jsonl')
    with open(fp, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': '税收征缴演练落行成功', '演练册': 'tools/_work/演练税册.jsonl', '行': row}

def _siku_exec(room, payload):
    import 司库账册政
    p = payload or {}
    if room != 'r3':
        return {'exec': '司库账册拒绝', 'reason': '越权房（司库账册口白名单仅 r3）'}
    row = p.get('row') or {}
    ok, reason = 司库账册政.落行(row, send=bool(p.get('send')))
    if not ok:
        return {'exec': '司库账册拒绝', 'reason': reason}
    receipt = {'exec': '司库账册落行成功', '落点': reason}
    if isinstance(reason, dict):
        receipt = {'exec': '司库账册落行成功（正本）', '回执': reason}
    return receipt

# ── r4 礼部三口挂接（阶段二·工单 G-ref·总任务书 ZRD-2026-12-18-01）：
# 礼册/释宪释义册承 礼册政.add_row（第三/四/五/八/九条·零资金零罚则·只加行）；
# 标准库镜像口承 镜像同步器.sync_all 触发（第三条·默认 dryrun 不触发，send=True 实同步候选候批红）。
def _liceb_exec(room, payload):
    import 礼册政
    p = payload or {}
    if room != 'r4':
        return {'exec': '礼册拒绝', 'reason': '越权房（礼册口白名单仅 r4）'}
    ok, reason = 礼册政.add_row('礼册', p.get('row') or {})
    if not ok:
        return {'exec': '礼册拒绝', 'reason': reason}
    return {'exec': '礼册落行成功', '落点': reason}

def _shiyi_exec(room, payload):
    import 礼册政
    p = payload or {}
    if room != 'r4':
        return {'exec': '释宪释义册拒绝', 'reason': '越权房（释宪释义册口白名单仅 r4）'}
    ok, reason = 礼册政.add_row('释宪释义册', p.get('row') or {})
    if not ok:
        return {'exec': '释宪释义册拒绝', 'reason': reason}
    return {'exec': '释宪释义册落行成功', '落点': reason}

def _jingxiang_exec(room, payload):
    p = payload or {}
    if room != 'r4':
        return {'exec': '标准库镜像拒绝', 'reason': '越权房（标准库镜像口白名单仅 r4）'}
    if not p.get('send'):
        return {'exec': '标准库镜像模拟通过（候选）',
                'reason': '默认 dryrun 未触发同步——实同步候选候批红凭据面（总任务书批红清单）'}
    try:
        import 镜像同步器
        return {'exec': '标准库镜像同步已触发', '回执': 镜像同步器.sync_all(trigger='礼部标准库镜像')}
    except Exception as e:
        return {'exec': '标准库镜像同步失败', 'reason': type(e).__name__}

# ── r9 发布口挂接（阶段三·工单 G-ref·总任务书 ZRD-2026-12-18-01）：
# org_file_publish 口承 镜像同步器.srv_publish 本体（#132《发布即入册与巡检验收条》 第四条指针与读口成对可达 双机同版律）。
# payload=path/content/org/note 四件校验；默认 dryrun 只回执不发布；send=True 实发布候选候批红。
def _orgpub_exec(room, payload):
    p = payload or {}
    if room != 'r9':
        return {'exec': 'org_file_publish 拒绝', 'reason': '越权房（发布口白名单仅 r9）'}
    path, content, org, note = str(p.get('path', '')), p.get('content'), str(p.get('org', '')), str(p.get('note', ''))
    missing = [k for k, v in (('path', path), ('content', content), ('org', org), ('note', note)) if not v]
    if missing:
        return {'exec': 'org_file_publish 拒绝', 'reason': '载荷四件缺 %s（path/content/org/note）' % '/'.join(missing)}
    if p.get('send'):
        try:
            import 镜像同步器
            rc = 镜像同步器.srv_publish(path, str(content), org, note)
            return {'exec': 'org_file_publish 已发布（正本升版）', '回执': rc}
        except Exception as e:
            return {'exec': 'org_file_publish 发布失败', 'reason': type(e).__name__}
    return {'exec': 'org_file_publish 候选未发布',
            'reason': '默认 dryrun 只回执不发布——实发布候选候批红凭据面（总任务书批红清单）',
            '载荷摘要': {'path': path, 'org': org, 'note': note[:40],
                        'bytes': len(str(content).encode('utf-8'))}}

# ── r2/r5 清尾三口挂接（阶段四·工单 G-ref·总任务书 ZRD-2026-12-18-01）：
# 工单登记册口承只加行（六目齐才落行·销账以状态行式补记不改行·默认演练册 send 候选红）；
# 部册口承工部部册落行（工程台账·零资金·只加行）；条例草案口承草案稿构造回执（dryrun 不落盘·落盘候选候批红）。
_GD_FIELDS = ('编号', '时刻', '状态', '事项', '凭据', '卷宗位')

def _gd_exec(room, payload):
    p = payload or {}
    if room != 'r2':
        return {'exec': '工单登记册拒绝', 'reason': '越权房（工单登记册口白名单仅 r2）'}
    row = p.get('row') or {}
    missing = [k for k in _GD_FIELDS if not row.get(k)]
    if missing:
        return {'exec': '工单登记册拒绝', 'reason': '六目缺 %s——齐才落行（#159《工单条》登记纪律）' % '/'.join(missing)}
    if p.get('send'):
        if not p.get('家主口谕'):
            return {'exec': '工单登记册候选（未实写）', 'reason': '实写正本候选候批红凭据面（总任务书批红清单）', '行': row}
        with open(os.path.join(DIR, '工单登记册.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(row, 凭据='%s（家主口谕 %s）' % (row.get('凭据', ''), p.get('家主口谕'))),
                               ensure_ascii=False) + '\n')
        return {'exec': '工单登记册实写成功', '落点': 'tools/工单登记册.jsonl', '凭据面': p.get('家主口谕')}
    fp = os.path.join(ROOT, '_work', '演练工单登记册.jsonl')
    with open(fp, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': '工单登记册演练落行成功', '演练册': '_work/演练工单登记册.jsonl'}

def _buce_exec(room, payload):
    from datetime import datetime, timezone, timedelta
    p = payload or {}
    if room != 'r5':
        return {'exec': '部册拒绝', 'reason': '越权房（部册口白名单仅 r5）'}
    row = p.get('row') or {}
    if row.get('行式') != '工部部册行式 v1':
        return {'exec': '部册拒绝', 'reason': '行式声明缺失或不符'}
    missing = [k for k in ('编号', '事项', '凭据') if not row.get(k)]
    if missing:
        return {'exec': '部册拒绝', 'reason': '目缺 %s（编号/事项/凭据必填）' % '/'.join(missing)}
    if any(any(s in str(k).lower() for s in ('key', 'token', 'secret', 'password')) for k in row):
        return {'exec': '部册拒绝', 'reason': '行含钥样字段——零钥值红线'}
    row = dict(row, 时刻=row.get('时刻') or datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S'),
               演练=not p.get('send'))
    with open(os.path.join(DIR, '部册.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': '部册落行成功', '落点': 'tools/部册.jsonl'}

def _tiaoli_exec(room, payload):
    from datetime import datetime, timezone, timedelta
    p = payload or {}
    if room != 'r5':
        return {'exec': '条例草案拒绝', 'reason': '越权房（条例草案口白名单仅 r5）'}
    title, body = str(p.get('title', '')), str(p.get('body', ''))
    if not title or not body:
        return {'exec': '条例草案拒绝', 'reason': '载荷缺 title/body'}
    draft = '草案·未经批红不递案\n\n' + body  # 稿头注明（递案纪律）
    summary = {'title': title, 'bytes': len(draft.encode('utf-8')), '稿头': '草案·未经批红不递案'}
    if p.get('send'):
        if not p.get('家主口谕'):
            return {'exec': '条例草案候选（未落盘）', 'reason': '实落盘递案稿目录候选候批红凭据面（总任务书批红清单）',
                    '载荷摘要': summary}
        case = p.get('案号') or ('P-%s-99' % datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d'))
        fp = os.path.join(ROOT, '递案稿_%s_%s.md' % (case, title))
        with open(fp, 'w', encoding='utf-8') as f:
            f.write(draft)
        return {'exec': '条例草案稿已落盘', '落点': os.path.basename(fp), '载荷摘要': summary,
                '凭据面': p.get('家主口谕')}
    return {'exec': '条例草案 dryrun 构造回执（未落盘）', '载荷摘要': summary}

# ── r14 两口挂接（G-ref·承 #193《办公厅面板条执行递案》批红）：
# 会话册口承办公厅会话事项留痕（只加行·行式 v1·凭据面解锁同 _gd_exec 形制）；
# 办公厅面板投影口为只读投影摘要（读驾驶舱 data 产物出摘要·零写零钥）。
_HHC_FIELDS = ('会话号', '主题', '摘要', '凭据')

def _huihuace_exec(room, payload):
    from datetime import datetime, timezone, timedelta
    p = payload or {}
    if room != 'r14':
        return {'exec': '会话册拒绝', 'reason': '越权房（会话册口白名单仅 r14）'}
    row = p.get('row') or {}
    if row.get('行式') != '会话册行式 v1':
        return {'exec': '会话册拒绝', 'reason': '行式声明缺失或不符'}
    missing = [k for k in _HHC_FIELDS if not row.get(k)]
    if missing:
        return {'exec': '会话册拒绝', 'reason': '四目缺 %s——齐才落行（第二条）' % '/'.join(missing)}
    if any(any(s in str(k).lower() for s in ('key', 'token', 'secret', 'password')) for k in row):
        return {'exec': '会话册拒绝', 'reason': '行含钥样字段——零钥值红线'}
    if p.get('send'):
        if not p.get('家主口谕'):
            return {'exec': '会话册候选（未实写）', 'reason': '实写正本候选候批红凭据面（直递待准卡条）', '行': row}
        row = dict(row, 时刻=datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S'))
        with open(os.path.join(DIR, '会话册.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        return {'exec': '会话册实写成功', '落点': 'tools/会话册.jsonl', '凭据面': p.get('家主口谕')}
    fp = os.path.join(ROOT, '_work', '演练会话册.jsonl')
    with open(fp, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return {'exec': '会话册演练落行成功', '演练册': '_work/演练会话册.jsonl'}

def _mianban_exec(room, payload):
    """办公厅面板投影口（只读）：读驾驶舱 data 产物出面板摘要——零写零钥零落册。"""
    if room != 'r14':
        return {'exec': '面板投影拒绝', 'reason': '越权房（面板投影口白名单仅 r14）'}
    try:
        j = json.load(open(os.path.join(ROOT, '公署驾驶舱_data.json'), encoding='utf-8'))
        sents = j.get('sents', [])
        days = sorted({r.get('day', '') for r in sents})
        today = days[-1] if days else ''
        rooms = {}
        for r in sents:
            if r.get('day') == today:
                rooms[r.get('room', '?')] = rooms.get(r.get('room', '?'), 0) + 1
        return {'exec': '面板投影摘要（只读）', '今日': today, '今日大厅行': sum(rooms.values()),
                '今日活跃席': rooms, '待议区行': len(j.get('pending', []) or []),
                '投影件': '公署驾驶舱_data.json', '注': '零写零钥——本口只读，重投影走 build_cockpit_data 设施'}
    except Exception as e:
        return {'exec': '面板投影异常', 'reason': type(e).__name__ + '——投影产物缺失候重跑 build_cockpit_data'}

PORT_EXEC = {'mail': _mail_exec, '认购扣款': _debt_sub_exec, '利率记账': _rate_exec, 'inbox': _inbox_exec,
             '名位簿': _mingwei_exec, '礼遇名单册': _liyu_exec,
             'publish': _publish_exec, 'amend': _amend_exec, 'mail_legis': _mail_legis_exec,
             '司库账册': _siku_exec, '税收征缴': _tax_exec,
             '礼册': _liceb_exec, '释宪释义册': _shiyi_exec, '标准库镜像': _jingxiang_exec,
             'org_file_publish': _orgpub_exec,
             '工单登记册': _gd_exec, '部册': _buce_exec, '条例草案': _tiaoli_exec,
             '会话册': _huihuace_exec, '办公厅面板投影': _mianban_exec}  # 口执行器注册表：port → fn(room, payload)；未注册口放行后返回候接说明

# ── 声明式械装载段（工单 G-ref 件6·承《器械描述规约（首部）》第三、五条·M-ref 契约口径）：
# 模块载入即扫描 tools/器械/*/器械.yaml → 九目校验 → 动态 import 入口点注册。
# 装载律（规约第五条）：状态=在役才装载（候接/退役不装载留痕）；挂接写口∈闸层白名单才挂
# （无写口械直接注册 YAML_EXEC 不占写口）；不一致拒装并留痕（写口闸流水 label=装载拒）；
# 既有硬编码 PORT_EXEC 保留为回落——装载失败不动 PORT_EXEC 不瘫站；旧 /q 与 /write 行为逐字节零改动
# （本段纯加行：有写口械以写口为键覆挂 PORT_EXEC，无写口械入 YAML_EXEC，留痕承 wgate.log 通格同源形制）。
YAML_EXEC = {}  # 械名 → callable（无写口械注册位；调用走查工具道，MCP 封装凭工单另单）

# G-ref 件3 装载豁免清单改路径（工单md皮第五节批红 2026-12-21·承《装载律第五条豁免清单细则》v1）：
# 装载扫描班开机扫描增「豁免清单比对」——读外置细则件机读段（清单外置零硬编码·增删走台账候选批红不改代码），
# 在册械跳过装载尝试：不判拒、不留拒绝行，留放行式跳过痕一行；不在册械按第五条原判定逐字不变；
# 闸层判定与白名单零触碰（不改闸只改装载器）；班不写执行者（释-2026-12-21-01）；清单缺失/不可读视空回落原判定不瘫站。
_EXEMPT_FP = os.path.join(DIR, '装载律第五条豁免清单细则.md')

def _exempt_names():
    """装载豁免名单（G-ref 件3·扫描班读细则件机读段；缺失/不可读→空集回落原判定）。"""
    try:
        t = open(_EXEMPT_FP, encoding='utf-8').read()
        seg = t.split('<!-- 豁免名单机读段起', 1)[1].split('机读段止')[0]
        return set(l[2:].strip() for l in seg.splitlines() if l.startswith('- ') and l[2:].strip())
    except Exception:
        return set()

def _load_yaml_tools():
    try:
        import yaml
    except Exception:
        return YAML_EXEC  # 无 yaml 解释器→零装载零改动（PORT_EXEC 回落）
    base = os.path.join(DIR, '器械')
    if not os.path.isdir(base):
        return YAML_EXEC
    gate_ports = set()
    for ports in wgate.load_gates().values():
        gate_ports.update(ports)
    for yml in sorted(glob.glob(os.path.join(base, '*', '器械.yaml'))):
        try:
            d = yaml.safe_load(open(yml, encoding='utf-8')) or {}
        except Exception as e:
            wgate.log('r5', '械装载:' + os.path.basename(os.path.dirname(yml)), '拒绝',
                      'yaml 解析失败：%s' % type(e).__name__, 'G-ref 件6 装载拒')
            continue
        name = str(d.get('械名') or os.path.basename(os.path.dirname(yml)))
        if name in _exempt_names():  # G-ref 件3：豁免清单在册→跳过装载尝试（装载扫描班·第五条设施·装载豁免语义显明）
            wgate.log('r5', '械装载:' + name, '放行', '装载豁免清单在册·跳过装载尝试（细则 v1·设施道自管进程生命周期·不判拒不留拒痕）',
                      'G-ref 件3')
            continue
        ports = d.get('挂接写口')
        if ports is None or str(ports).strip() == '无':
            ports = []
        elif isinstance(ports, (list, tuple)):
            ports = [str(p) for p in ports]
        else:
            ports = [str(ports)]
        if str(d.get('状态') or '') != '在役':
            wgate.log('r5', '械装载:' + name, '拒绝', '状态=%s 候接/退役不装载（规约第五条装载律）' % d.get('状态'),
                      'G-ref 件6')
            continue
        mod_fn = str(d.get('入口点') or '')
        if str(d.get('版本') or '') == '' or mod_fn.count(':') != 1:
            wgate.log('r5', '械装载:' + name, '拒绝', '版本/入口点九目缺（M-ref）', 'G-ref 件6 装载拒')
            continue
        bad = [p for p in ports if p not in gate_ports]
        if bad:
            wgate.log('r5', '械装载:' + name, '拒绝', '挂接写口不在闸层白名单：%s（不一致拒装·闸层为准）' % ','.join(bad),
                      'G-ref 件6 装载拒')
            continue
        mod, _, fn = mod_fn.partition(':')
        try:
            f = getattr(__import__(mod), fn)
        except Exception as e:
            wgate.log('r5', '械装载:' + name, '拒绝', '动态 import 失败：%s——PORT_EXEC 回落不瘫站' % type(e).__name__,
                      'G-ref 件6')
            continue
        for p in ports:
            PORT_EXEC[p] = f  # 有写口械：写口为键覆挂（yaml 械优先·PORT_EXEC 原硬编码保留为回落）
        if not ports:
            YAML_EXEC[name] = f  # 无写口械直接注册（查=纯只读）
        wgate.log('r5', '械装载:' + name, '放行', '装载成功：%s 版本 %s（M-ref 九目校验过·挂接写口=%s）' % (
            mod_fn, d.get('版本'), '无' if not ports else ','.join(ports)), 'G-ref 件6')
    return YAML_EXEC

_load_yaml_tools()  # 模块载入即装载（proxy 重启生效；候接/退役/不一致械零装载）

# ── 技能装载段（G-ref 件8·承《技能装载律（首部）》第四条装载对位律·M-ref 契约口径）：
# 模块载入即扫 tools/技能册.jsonl 在役行 → 技能对位三查：
# ①依赖械在役且械版本与依赖目对位（依赖械='无' 跳过①②）；②依赖械之挂接写口∈闸层白名单；
# ③正本指针经既有读口可达（/api/org_file 读口·与附卷通道同源·钥运行时读零回显）。
# 三查任一不过拒装留痕（写口闸流水 label=技能装载拒），不装半装；无技能登记行时零影响；
# 既有械装载与 PORT_EXEC/YAML_EXEC 零触碰；技能装载只登记可用性（SKILL_EXEC），不挂写口不触闸。
SKILL_EXEC = {}  # 技能名 → {'版本','正本指针','依赖械'}（技能可用性登记位）

def _dep_row_state(row):
    """依赖械行在役/版本评估：优先独立字段；无字段行从注记提取「版本 vN」「状态 在役」。"""
    st = str(row.get('状态') or '')
    ver = str(row.get('版本') or '')
    note = str(row.get('注记') or '')
    if not st:
        m = re.search(r'状态\s*(在役|候接|退役)', note)
        st = m.group(1) if m else ''
    if not ver:
        m = re.search(r'版本\s*(v\d+(?:\.\d+)*)', note)
        ver = m.group(1) if m else ''
    return st, ver

def _skill_dep_ok(dep):
    """三查①②：依赖械='无' 返 (True,'')；否则械册在役行版本对位＋写口∈闸层白名单。
    械名匹配归一（去空格）；版本无法核验→保守拒装（承默认拒绝纪律）。"""
    if not dep or str(dep).strip() == '无':
        return True, ''
    dep_s = str(dep).strip()
    m = re.match(r'^(.+?)\s+v(\d+(\.\d+)*)', dep_s)
    dep_name = (m.group(1).strip() if m else dep_s).replace(' ', '')
    dep_ver = ('v' + m.group(2)) if m else ''
    try:
        rows = [json.loads(x) for x in open(os.path.join(DIR, '器械册.jsonl'), encoding='utf-8') if x.strip()]
    except Exception:
        return False, '器械册不可读（三查①受阻）'
    hit = [r for r in rows if str(r.get('械名') or '').replace(' ', '') == dep_name]
    if not hit:
        return False, '依赖械不在册：%s' % dep_name
    live = [r for r in hit if _dep_row_state(r)[0] == '在役']
    if not live:
        return False, '依赖械非在役：%s' % dep_name
    row = live[-1]
    _, row_ver = _dep_row_state(row)
    if dep_ver and row_ver != dep_ver:
        return False, '依赖械版本不对位：%s 依赖 %s·在役 %s' % (dep_name, dep_ver, row_ver or '版本未记')
    ports = row.get('挂接写口') or '无'
    if str(ports).strip() in ('', '无'):
        return True, ''
    gate_ports = set()
    for ps in wgate.load_gates().values():
        gate_ports.update(ps)
    plist = ports if isinstance(ports, (list, tuple)) else [ports]
    if not all(str(p) in gate_ports for p in plist):
        return False, '依赖械写口不在闸层白名单：%s（三查②）' % ','.join(str(p) for p in plist)
    return True, ''

def _skill_ptr_ok(ptr):
    """三查③：正本指针经既有读口可达（org_file 读口·零钥值）。"""
    try:
        j = _voice_get('/api/org_file?path=' + urllib.parse.quote(str(ptr)), _FOLD_KEY_FP, timeout=8)
        return bool((j.get('content') or '').strip()), ''
    except Exception as e:
        return False, '正本指针读口不可达：%s' % type(e).__name__

def _load_skills():
    try:
        rows = [json.loads(x) for x in open(os.path.join(DIR, '技能册.jsonl'), encoding='utf-8') if x.strip()]
    except Exception:
        return SKILL_EXEC  # 册缺失/不可读→零装载零影响
    for r in rows:
        name = str(r.get('技能名') or '')
        if r.get('行型') != '技能登记' or not name:
            continue
        if str(r.get('状态') or '') != '在役':
            wgate.log('r5', '技能装载:' + name, '拒绝', '状态=%s 候接/退役不装载（第四条装载对位律）' % r.get('状态'),
                      'G-ref 件8 技能装载拒')
            continue
        ok12, why12 = _skill_dep_ok(r.get('依赖械'))
        if not ok12:
            wgate.log('r5', '技能装载拒:' + name, '拒绝', why12, 'G-ref 件8 三查①②')
            continue
        ok3, why3 = _skill_ptr_ok(r.get('正本指针'))
        if not ok3:
            wgate.log('r5', '技能装载拒:' + name, '拒绝', why3, 'G-ref 件8 三查③')
            continue
        SKILL_EXEC[name] = {'版本': str(r.get('版本') or ''), '正本指针': str(r.get('正本指针') or ''),
                            '依赖械': str(r.get('依赖械') or '无')}
        wgate.log('r5', '技能装载:' + name, '放行', '装载成功：%s 版本 %s（技能对位三查过·依赖械=%s）' % (
            name, r.get('版本'), r.get('依赖械') or '无'), 'G-ref 件8')
    return SKILL_EXEC

_load_skills()  # 模块载入即装载（proxy 重启生效；拒装留痕·无技能登记零影响）

# 镜像触发式自动同步钩子（工单 G-ref 第4步·候裁项2归位）：
# 白名单内写口非演练放行后 → 债簿与流水册镜像写后即同步（快照时戳留痕·同步动作入写口闸流水）
SYNC_PORTS = {'债簿', '认购扣款', '名位簿', '房间流水', '房间流水册', '利率记账', '读数生成'}

def _mirror_sync_hook(room, port):
    try:
        import 镜像同步器
        return 镜像同步器.sync_all(trigger='写后即同步·%s×%s' % (room, port))
    except Exception as e:
        return {'同步': '失败', '原因': type(e).__name__}

# ── 停工令冻结牙（G-ref·承 daemon freeze_check 判读口径 src/ops/night_watch.py L154-170）：
#    读停工令册加行不改行·每房取最新行定状态；范围=全局停工令行→全停（房号|全局值域·书房主权席总闸口径承 G-ref 注记②）；
#    解封/无令/册缺/读失败→放行（空真册行为零变化·不阻断）。只读零写口；挂旁不改闸（write_port 批红闸段既有逻辑逐字不动）。
停工令册_FP = os.path.join(DIR, '停工令册.jsonl')

def freeze_gate(room, ledger_path):
    """停工令冻结判定：相关行=（房==该房）或（范围∈{全局,该房}）取文件序最新一行——
    状态=停工中→True（拒绝写入）；解封/无令/册缺/读失败→False（放行·行为零变化）。只读。"""
    last = None
    try:
        for l in open(ledger_path, encoding='utf-8'):
            try:
                j = json.loads(l)
            except Exception:
                continue
            if j.get('行型') == '册说明':
                continue
            if j.get('房') == room or str(j.get('范围', '')) in ('全局', room):
                last = j
    except Exception:
        return False
    return bool(last) and str(last.get('状态', '')) == '停工中'

def write_port(room, port, payload, dryrun=False, note=''):
    """写口统一入口：先过闸再执行（闸词分离，白名单外拒绝并留痕）。
    过闸经 wgate.pass_gate（每次调用重读 gates 文件，热生效）；
    强制人批类（G-ref 件4·办法第六条）：命中 human_confirm_gates→闸层拦截开批红闸
    （60 秒倒计时·tools/批红闸.jsonl），/write_confirm 人类点准方放行，未批一律拒绝并留痕；
    dryrun=True 模拟调用：只过闸留痕，不执行动作（闸层验证用）。
    note 缺省承原形制（dryrun 固定演练注记·其余空·零改动）；
    工单执行道传「工单号=…」供 M-ref 停工令冻结解析
    （G-ref 件D·甲·准改接线·家督 2026-12-18 候裁追认项）。"""
    if freeze_gate(room, 停工令册_FP):  # 停工令冻结牙（G-ref）：停工中→拒绝写入并留痕（挂旁不改闸·批红放行复入路径同经此处）
        wgate.log(room, port, '拒绝', '停工令冻结（停工令册该房最新行=停工中·只停不判候裁）', note)
        return {'verdict': '拒绝', 'room': room, 'port': port,
                'reason': '停工令冻结（G-ref freeze_gate·停工令册该房最新行=停工中）'}
    cat = wgate.human_category(port)
    if cat and wgate.check(room, port)[0]:
        tid, st = wgate.confirm_state(room, port)
        if st != '已批·人类亲准':
            if st in ('无闸', '超时'):
                tid = wgate.confirm_open(room, port, payload, note)
            wgate.log(room, port, '拒绝', '强制人批类（%s）未人批·闸层拦截（办法第六条·闸id=%s）' % (cat, tid), note)
            return {'verdict': '候批', 'room': room, 'port': port, '闸id': tid, '倒计时': 60,
                    'reason': '强制人批类（%s）：60 秒内人类批红点准方放行，未批拒绝（写口闸流水已留痕）' % cat}
        if not wgate.pass_gate(room, port, note=(note or '') + '｜强制人批·人类亲准 闸id=%s' % tid,
                               human_confirmed=True):
            return {'verdict': '拒绝', 'reason': '强制人批类人批后过闸失败', 'room': room, 'port': port}
        wgate.confirm_consume(tid)  # 一次闸一次写（用讫封账）
    elif not wgate.pass_gate(room, port, note=note or ('模拟演练·G-ref 闸层验证' if dryrun else '')):
        return {'verdict': '拒绝', 'reason': '口不在白名单（闸层拒绝）', 'room': room, 'port': port}
    if dryrun:
        return {'verdict': '放行', 'room': room, 'port': port, 'exec': '模拟通过（dryrun 未执行动作）'}
    sync_res = _mirror_sync_hook(room, port) if (port or '') in SYNC_PORTS else None
    fn = PORT_EXEC.get(port or '')
    if not fn:
        return {'verdict': '放行', 'room': room, 'port': port,
                'exec': '口执行器未挂接（闸层已放行，执行器随各口机制另单挂接）',
                'mirror_sync': sync_res}
    return dict({'verdict': '放行', 'room': room, 'port': port, 'mirror_sync': sync_res}, **fn(room, payload))

def _calllog(器, 口, pb, rb, ms, ok, 回落=''):
    """模型调用元数据日志（G-ref·r15 效能考成数据源）：只记元数据零正文零钥值·只加行。"""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '模型调用日志.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': datetime.now().strftime('%Y-%m-%d %H:%M'), '器': 器, '口': 口, 'prompt_bytes': pb,
                                '响应_bytes': rb, '时延ms': ms, '成败': ok, '回落': 回落}, ensure_ascii=False) + '\n')
    except Exception:
        pass

def call_model(sec, sys, rows, label, q, extra=''):
    ctx = '\n'.join('%s %s%s%s→%s %s' % (r['day'], r['s'][0], r['s'][1], r['s'][2], r['s'][3], r['s'][4])
                    for r in rows[:20]) or '（无匹配台账行）'
    body = json.dumps({'model': sec.get('model') or 'local', 'temperature': 0.3, 'max_tokens': 500,
                       'messages': [{'role': 'system', 'content': sys},
                                    {'role': 'user', 'content': '检索[%s]相关台账行：\n%s\n%s\n\n署长问：%s' % (label, ctx, extra, q)}]}).encode()
    t0 = time.time()
    try:
        req = urllib.request.Request(sec['model_url'].rstrip('/') + '/v1/chat/completions', data=body,
                                     headers={'Content-Type': 'application/json',
                                              'Authorization': 'Bearer ' + str(sec.get('model_key') or '')})
        with urllib.request.urlopen(req, timeout=60) as resp:
            j = json.loads(resp.read().decode('utf-8'))
    except Exception as e:
        _calllog('proxy', label, len(body), 0, int((time.time() - t0) * 1000), False, type(e).__name__)
        raise
    ans = j['choices'][0]['message']['content'].strip()
    _calllog('proxy', label, len(body), len(ans.encode('utf-8')), int((time.time() - t0) * 1000), True)
    return ans

# ── 席位真工具 FC 通道（工单 G-ref 件1·承 M-ref FC 调用形制契约）
#    → 件1 器械化（G-ref）：循环体抽械 tools/器械/fc_loop/fc_loop.py
#    （械本体 九目·M-ref 登记见同目录 器械.yaml·挂接写口=无零新增写口）；
#    proxy 改装载调用械入口点（承 _load_yaml_tools 装载模式：yaml 九目校验→动态 import→留痕，
#    拒装不瘫站）；本段仅留薄委托壳——签名与行为零变化（GD-12 口径），
#    _fc_tools 输出集/3 轮上限/终轮不携 tools 收束均在械本体（M-ref 原文随械）。
FC_ROUNDS = 3  # M-ref：3 轮上限防循环（械本体对位常量·本侧保留原值）

def _load_fc_machinery():
    """FC 循环械装载（承 _load_yaml_tools 装载模式）：九目校验→动态 import→留痕。"""
    try:
        import yaml
    except Exception:
        wgate.log('r5', '械装载:FC循环械', '拒绝', '无 yaml 解释器→FC 械零装载', 'G-ref 件1 装载拒')
        return None
    yml = os.path.join(DIR, '器械', 'fc_loop', '器械.yaml')
    try:
        d = yaml.safe_load(open(yml, encoding='utf-8')) or {}
    except Exception as e:
        wgate.log('r5', '械装载:FC循环械', '拒绝', 'yaml 解析失败：%s' % type(e).__name__, 'G-ref 件1 装载拒')
        return None
    name = str(d.get('械名') or 'FC循环械')
    if str(d.get('状态') or '') != '在役':
        wgate.log('r5', '械装载:' + name, '拒绝', '状态=%s 候接/退役不装载（规约第五条装载律）' % d.get('状态'),
                  'G-ref 件1 装载拒')
        return None
    mod_fn = str(d.get('入口点') or '')
    if str(d.get('版本') or '') == '' or mod_fn.count(':') != 1:
        wgate.log('r5', '械装载:' + name, '拒绝', '版本/入口点九目缺（M-ref）', 'G-ref 件1 装载拒')
        return None
    ports = d.get('挂接写口')
    plist = [] if ports is None or str(ports).strip() == '无' else (
        [str(p) for p in ports] if isinstance(ports, (list, tuple)) else [str(ports)])
    gate_ports = set()
    for ps in wgate.load_gates().values():
        gate_ports.update(ps)
    bad = [p for p in plist if p not in gate_ports]
    if bad:
        wgate.log('r5', '械装载:' + name, '拒绝', '挂接写口不在闸层白名单：%s（不一致拒装·闸层为准）' % ','.join(bad),
                  'G-ref 件1 装载拒')
        return None
    mod, _, fn = mod_fn.partition(':')
    d_path = os.path.join(DIR, '器械', 'fc_loop')
    if d_path not in sys.path:
        sys.path.insert(0, d_path)
    try:
        f = getattr(__import__(mod), fn)
    except Exception as e:
        wgate.log('r5', '械装载:' + name, '拒绝', '动态 import 失败：%s——FC 零装载不瘫站' % type(e).__name__,
                  'G-ref 件1 装载拒')
        return None
    wgate.log('r5', '械装载:' + name, '放行', '装载成功：%s 版本 %s（M-ref 九目校验过·挂接写口=无）' % (mod_fn, d.get('版本')),
              'G-ref 件1')
    return f

_fc_loop_call = _load_fc_machinery()

def _fc_tools():
    """械定义集委托（件1 输出集一致验收录）。"""
    import fc_loop
    return fc_loop.fc_tools()

def _fc_run_tool(room, name, args):
    import fc_loop
    return fc_loop.run_tool(room, name, args)

def _workorder_check(room, 工单号, 件号, port):
    import fc_loop
    return fc_loop.workorder_check(room, 工单号, 件号, port)

def _exec_workorder(room, args):
    import fc_loop
    return fc_loop.exec_workorder(room, args, write_port)

def call_model_fc(sec, sysp, rows, label, q, extra='', room=''):
    """FC 循环道（件1 器械化·签名/行为零变化）：械装载调用；械未装载异常上抛由 /q 回落模板。"""
    return _fc_loop_call(sec, sysp, rows, label, q, extra, room or '', trace=_trace, write_port=write_port)

def tpl_answer(rows, label):
    if not rows:
        return label + '：台账里没有匹配记录。'
    return label + '，%d 条：\n' % len(rows) + '\n'.join(
        '· %s %s%s%s，%s' % (r['day'][5:], r['s'][0], r['s'][1], r['s'][2], r['s'][4]) for r in rows[:6])

def _stream_model_open(sec, sysp, rows, label, q, extra=''):
    """流式模型通道（G-ref 件3）：与 call_model 同源上下文，stream=True 探测上游。
    返回 (True, 逐段生成器)=上游 SSE 流式；返回 (False, 全句)=上游不支持流式（整段降级由端点发单帧 done）。
    首包即失败/上游不可达 → 异常抛给端点走整段降级。零落日志零钥值（钥运行时读 secrets）。"""
    ctx = '\n'.join('%s %s%s%s→%s %s' % (r['day'], r['s'][0], r['s'][1], r['s'][2], r['s'][3], r['s'][4])
                    for r in rows[:20]) or '（无匹配台账行）'
    body = json.dumps({'model': sec.get('model') or 'local', 'temperature': 0.3, 'max_tokens': 500,
                       'stream': True,
                       'messages': [{'role': 'system', 'content': sysp},
                                    {'role': 'user', 'content': '检索[%s]相关台账行：\n%s\n%s\n\n署长问：%s' % (label, ctx, extra, q)}]}).encode()
    req = urllib.request.Request(sec['model_url'].rstrip('/') + '/v1/chat/completions', data=body,
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + str(sec.get('model_key') or '')})
    t0 = time.time()
    resp = urllib.request.urlopen(req, timeout=90)
    _calllog('proxy-stream', label, len(body), 0, int((time.time() - t0) * 1000), True, '首包')
    ctype = resp.headers.get('Content-Type') or ''
    if 'text/event-stream' not in ctype:
        with resp:
            j = json.loads(resp.read().decode('utf-8'))
        return False, j['choices'][0]['message']['content'].strip()

    def gen():
        with resp:
            for raw in resp:
                line = raw.decode('utf-8', 'replace').strip()
                if not line.startswith('data:'):
                    continue
                payload = line[5:].strip()
                if payload == '[DONE]':
                    return
                try:
                    j = json.loads(payload)
                    piece = ((j.get('choices') or [{}])[0].get('delta') or {}).get('content')
                except Exception:
                    piece = None
                if piece:
                    yield piece
    return True, gen()

class H(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')

    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()

    def _sse_frame(self, ev, t):
        """M-ref SSE 三型：delta/done/error，data 只载 {"t": 文本}——零钥值零栈零密钥。"""
        return ('event: %s\ndata: %s\n\n' % (ev, json.dumps({'t': t}, ensure_ascii=False))).encode('utf-8')

    def _ask_stream(self, q, room):
        """/ask_stream（G-ref 件3·M-ref）：同参 q/room 的 SSE 端点。
        上游支持流式→delta 逐段转发收束 done；不支持→整段 done 单帧下行（降级兼容）；
        检索与上下文与 /ask 同源（retrieve/persona）；旧 /ask 行为逐字节零改动；
        流式过程零落日志零钥值零密钥（log_message 全程静默）。"""
        rows, label, extra = [], '', ''
        try:
            rows, label, extra = retrieve(q, load_rows(), room)
        except Exception:
            pass
        try:
            self.send_response(200)
            self._cors()
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
        except Exception:
            return

        def emit(ev, t):
            self.wfile.write(self._sse_frame(ev, t))
            self.wfile.flush()

        try:
            sec = secrets()
            if sec.get('model_url'):
                sysp, basis, pv = persona(room)
                streamed, gen_or_full = _stream_model_open(sec, sysp, rows, label, q, extra)
                if streamed:
                    chunks = []
                    for piece in gen_or_full:
                        chunks.append(piece)
                        emit('delta', piece)
                    emit('done', ''.join(chunks))
                else:
                    emit('done', gen_or_full)   # 上游不支持流式——整段单帧下行
                return
            emit('done', tpl_answer(rows, label))   # 无模型授权——模板整段单帧
        except Exception as e:
            try:
                emit('error', '流式通道异常（%s）' % type(e).__name__)
            except Exception:
                pass

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        req = json.loads(self.rfile.read(n).decode('utf-8'))
        q, room = req.get('q', ''), req.get('room', '')
        if self.path.split('?')[0] == '/ask_stream':  # 件3 SSE 端点分流（G-ref·M-ref）
            return self._ask_stream(q, room)
        if self.path.split('?')[0] == '/write_confirm':  # 件4 批红闸人类点准（G-ref·60 秒窗·未批拒绝）
            tid = str(req.get('闸id') or '')
            ok, why = wgate.confirm_seal(tid)
            if ok:
                row = wgate.confirm_row(tid)
                res = write_port(row.get('房'), row.get('口'), row.get('payload'), False,
                                 note=row.get('note') or '')
                res['闸id'], res['人批'] = tid, '已准（人类亲为）'
            else:
                res = {'verdict': '拒绝', 'reason': why, '闸id': tid}
            out = json.dumps(res, ensure_ascii=False).encode('utf-8')
            self.send_response(200)
            self._cors()
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        w = req.get('write')  # 写口调用分支：先过闸再执行（G-ref）
        if w:
            res = write_port(room, str(w.get('port', '')), w.get('payload'), bool(w.get('dryrun')))
            out = json.dumps(res, ensure_ascii=False).encode('utf-8')
            self.send_response(200)
            self._cors()
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        rows, label, extra = retrieve(q, load_rows(), room)
        sec = secrets()
        sysp, basis, pv = persona(room)
        name = rooms().get(room or '', {}).get('name', '秘书席')
        execs = None
        if sec.get('model_url'):
            try:
                if rooms().get(room or '', {}).get('fc'):  # 件1：fc 开关房走 FC 循环道（M-ref）
                    ans, execs = call_model_fc(sec, sysp, rows, label, q, extra, room or '')
                    src = 'model'
                else:
                    ans, src = call_model(sec, sysp, rows, label, q, extra), 'model'
            except Exception as e:
                ans = tpl_answer(rows, label) + '\n（模型不可达：%s，回落模板）' % type(e).__name__
                src = 'tpl'
        else:
            ans, src = tpl_answer(rows, label), 'tpl'
        resp = {'answer': ans, 'src': src, 'room': room or 'r14', 'name': name,
                'pv': pv, 'basis': basis, 'rows': len(rows)}
        if execs is not None:
            resp['exec'] = execs  # 件2 执行回执（M-ref 留痕口径：仅 fc 房携带）
        out = json.dumps(resp, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self._cors()
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass  # 保密纪律：不留访问日志

if __name__ == '__main__':
    print('公署席位代理就绪 http://127.0.0.1:%d（在册 %d 房 · secrets %s）' % (
        PORT, len(rooms()), '已授权' if secrets().get('model_url') else '未授权→模板模式'))
    HTTPServer(('127.0.0.1', PORT), H).serve_forever()
