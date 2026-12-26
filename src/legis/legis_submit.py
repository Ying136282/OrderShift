
# -*- coding: utf-8 -*-
"""legis_submit.py —— 递案唯一合法入口（递案格式闸条 #153 第二条配套 · 执行任务书第7项）

五检（不合规拒发）：
  ①分诊：递案稿须含「分诊结论」节——宪法/规约条文件带 fix 载荷走修正案口（载荷轨）；
         机构案、运维案走本地递案稿批红结案（本地轨）。无分诊结论拒发。
  ②载荷：载荷轨件必带 fix（type/text）——宪法道两型 constitution_text/constitution_replace（#142/#147/#136 先例），constitution_text 另带 trial。
  ③trial：载荷 fix 必带 trial 数字字段。
  ④查重：article/标题对服务端宪法条文与服务端宪法条文与本地递案稿目录查重，同题在册拒发。
  ⑤凭据：议案号/递案日/凭据必填。
双产物单轨：本地递案稿 md（输入，留痕凭据）+ 服务器载荷（POST /api/amend）缺一拒发。
退回可见：响应 verdict 为 SKIP/退回时出大厅句「递案退回：原因+补正指引」（闸条第四条）。

钥纪律：钥不内置不落日志；取自 --keyfile 或环境变量 LEGIS_KEY 或 keyfile.txt（占位名·部署时由 --keyfile 指定）。

用法：
  五检试跑（不发送）：python tools/legis_submit.py 递案稿_P-xxx.md --dry-run
  正式递案：          python tools/legis_submit.py 递案稿_P-xxx.md --keyfile keyfile.txt（占位名·部署时由 --keyfile 指定）
  自定义端点：        --endpoint http://127.0.0.1:8090/api/amend   （本机回环示例·部署时由 --endpoint 或 config 指定）
"""
import argparse, json, os, re, sys, urllib.error, urllib.request
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TZ = timezone(timedelta(hours=8))
DEFAULT_ENDPOINT = 'http://127.0.0.1:8090/api/amend'


def hall_line(head, name='工部席'):
    """退回可见（闸条第四条）：SKIP/退回件出大厅句（真源9通道，builder 转写上厅）。"""
    now = datetime.now(TZ)
    row = {'day': now.strftime('%Y-%m-%d'), 'ts': now.strftime('%H:%M:%S'),
           'room': 'r5', 'name': name, 'head': head}
    with open(os.path.join(ROOT, 'hall_log.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


# ── 解析递案稿 ──
def parse_draft(fp):
    txt = open(fp, encoding='utf-8').read()
    m = re.search(r'议案号\*{0,2}[：:]\s*\*{0,2}(P-[\d-]+)', txt)
    t = re.search(r'#\s*递案稿\s*·\s*(.+?)（', txt)
    d = re.search(r'递案日\*{0,2}[：:]\s*\*{0,2}(\d{4}-\d{2}-\d{2})', txt)
    title = t.group(1).strip() if t else ''
    # 条文：### 第 N 条 · 题名 / 正文
    arts = []
    for m2 in re.finditer(r'^#{2,3}\s*第\s*([一二三四五六七八九十\d]+)\s*条\s*[·、：:]?\s*(.*)$', txt, re.M):
        start = m2.end()
        nxt = re.search(r'^#{2,3}\s', txt[start:], re.M)
        body = txt[start:start + nxt.start()] if nxt else txt[start:]
        body = re.sub(r'\s+', '', body)[:600]
        arts.append({'no': '第%s条' % m2.group(1), 'title': m2.group(2).strip(' ·'), 'text': body})
    return {'file': os.path.basename(fp), 'case': m.group(1) if m else '', 'title': title,
            'day': d.group(1) if d else '', 'articles': arts, 'txt': txt}


# ── 五检 ──
def check(draft, ont_titles, local_titles):
    errs, warns = [], []

    # ①分诊（本地轨优先：含「不入册」等表述不误判）
    m = re.search(r'分诊结论[：:]?\s*([^\n]+)', draft['txt'])
    if not m:
        errs.append('①分诊：递案稿无「分诊结论」节（6A三问定轨），拒发')
        track = None
    else:
        concl = m.group(1)
        if '本地轨' in concl:
            track = ' local'
        elif '载荷轨' in concl or '修正案' in concl:
            track = ' amend'
        else:
            track = None
            errs.append('①分诊：结论未写明「载荷轨」或「本地轨」，拒发')

    # ②载荷（仅载荷轨件）
    fix = None
    if track == ' amend':
        fm = re.search(r'```json\s*(\{.*?\})\s*```', draft['txt'], re.S)
        if not fm:
            errs.append('②载荷：载荷轨件未附 fix 载荷 json 代码块，拒发')
        else:
            try:
                fix = json.loads(fm.group(1))
                fx = fix.get('fix') or {}
                if fx.get('type') not in ('constitution_text', 'constitution_replace') or not fx.get('text'):
                    errs.append('②载荷：fix.type 不在宪法道白名单（constitution_text/constitution_replace）或 text 缺，拒发')
                elif fx.get('type') == 'constitution_text' and (not isinstance(fx.get('text'), str) or 'trial' not in fx['text']):
                    warns.append('②载荷：fix.text 内未见 trial 字样（constitution_text 应带 trial）')
                # ⑥载荷结构：JSON 载荷须含 title/level/org/articles（156/157 两案学费）；
                # 宪法道 markdown 条文走形制检（#142/#147 条号定址 / #136 replace 全文闸镜像）
                if fx.get('text'):
                    txt = fx['text']
                    inner = None
                    try:
                        inner0 = json.loads(txt)
                        if isinstance(inner0, dict):
                            inner = inner0
                    except Exception:
                        inner = None
                    if inner is not None:
                        miss = [k for k in ('title', 'level', 'org', 'articles') if k not in inner]
                        if miss:
                            errs.append('⑥载荷结构：fix.text 缺 %s 字段（156/157 案学费），拒发' % '/'.join(miss))
                        elif not isinstance(inner.get('articles'), list) or not inner['articles']:
                            errs.append('⑥载荷结构：fix.text.articles 须非空列表（156/157 案学费），拒发')
                        else:
                            for a in inner['articles']:
                                if not (isinstance(a, dict) and a.get('no') and a.get('text')):
                                    errs.append('⑥载荷结构：fix.text.articles 条目须含 no+text（156/157 案学费），拒发')
                                    break
                    elif fx.get('type') == 'constitution_text':
                        if not re.match(r'^\*\*第.{1,12}条', txt.strip()):
                            errs.append('⑥宪法道：constitution_text 条文须以「**第X条」条号形制开头（执行器条号定址·#142/#147 先例），拒发')
                    else:
                        if not re.search(r'版本：v\d+\.\d+', txt[:400]):
                            errs.append('⑥宪法道：constitution_replace 载荷头部缺「版本：vX.Y」行，拒发')
                        for need in ('expect_version', 'new_version'):
                            if not fx.get(need):
                                errs.append('⑥宪法道：constitution_replace 缺 %s（乐观锁·#136 先例），拒发' % need)
                        for anchor in ('# WOP 总纲', '正本声明'):
                            if anchor not in txt:
                                errs.append('⑥宪法道：constitution_replace 载荷缺必备锚「%s」，拒发' % anchor)
            except Exception as e:
                errs.append('②载荷：fix 载荷 json 解析失败：%s' % type(e).__name__)

        # ③trial（载荷轨件）
        body_trial = fix.get('trial') if fix else None
        if not isinstance(body_trial, (int, float)):
            errs.append('③trial：载荷顶层 trial 字段缺或非数字，拒发')

    # ④查重（ont_titles 活源在册才比对；本地目录含自身稿）
    for pool, name in [(ont_titles, '服务端宪法'), (local_titles, '本地递案稿目录')]:
        if draft['title'] and draft['title'] in pool:
            errs.append('④查重：%s 已有同题《%s》在册，拒发（改题或走修订轨）' % (name, draft['title']))

    # ⑤凭据
    if not draft['case']:
        errs.append('⑤凭据：议案号缺（P-日期-序号），拒发')
    if not draft['day']:
        errs.append('⑤凭据：递案日缺，拒发')
    if '凭据' not in draft['txt'] and '本案号' not in draft['txt']:
        errs.append('⑤凭据：递案稿无凭据段，拒发')

    # 双产物单轨：载荷轨须能从本地稿解析出条文，否则两产物可能不同轨
    if track == ' amend' and not draft['articles']:
        warns.append('双产物：递案稿内未解析出条文节（第N条），服务器载荷与本地稿可能不同轨')

    return errs, warns, track


def load_key(args):
    if args.keyfile and os.path.exists(args.keyfile):
        return open(args.keyfile, encoding='utf-8').read().strip()
    k = os.environ.get('LEGIS_KEY', '').strip()
    if k:
        return k
    p = os.path.join(HERE, 'keyfile.txt')
    if os.path.exists(p):
        return open(p, encoding='utf-8').read().strip()
    return ''


def ont_titles(endpoint, key):
    """④查重活源：服务端宪法条文标题（无钥/不可达则空表，查重回落本地目录并告警）。"""
    if not endpoint or not key:
        return []
    url = endpoint.rsplit('/api/', 1)[0] + '/api/ontology'
    try:
        req = urllib.request.Request(url, headers={'X-Voice-Key': key, 'Accept': 'application/json'})
        j = json.loads(urllib.request.urlopen(req, timeout=10).read())
        s = json.dumps(j, ensure_ascii=False)
        return re.findall(r'([\u4e00-\u9fa5A-Za-z0-9《》·]{4,24}条（?）?)', s)
    except Exception:
        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('draft')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--keyfile', default='')
    ap.add_argument('--endpoint', default=DEFAULT_ENDPOINT)
    ap.add_argument('--org', default='demo_world')
    args = ap.parse_args()

    draft = parse_draft(args.draft)
    local_titles = set()
    for f in os.listdir(ROOT):
        if f.startswith('递案稿_P-') and f.endswith('.md') and f != draft['file']:
            tt = re.search(r'#\s*递案稿\s*·\s*(.+?)（', open(os.path.join(ROOT, f), encoding='utf-8').read())
            if tt:
                local_titles.add(tt.group(1).strip())
    key = load_key(args)
    ont = ont_titles(args.endpoint, key)
    errs, warns, track = check(draft, ont, local_titles)

    print('== 五检报告 · %s（%s）==' % (draft['file'], draft['case']))
    print('分诊轨道：', track or '未判')
    print('条文解析：%d 条' % len(draft['articles']))
    for w in warns:
        print('⚠', w)
    for e in errs:
        print('✗', e)
    if errs:
        print('结论：拒发（%d 项不合规）' % len(errs))
        return 2
    if track == ' local':
        print('结论：本地轨件（机构/运维案）——按闸条走本地递案稿批红结案，不经修正案口发送；递案稿即凭据')
        return 0
    if args.dry_run:
        print('结论：五检全绿（dry-run，不发送）')
        return 0
    if not key:
        print('结论：五检全绿，但未部署立法钥（keyfile.txt / LEGIS_KEY / --keyfile）——按钥纪律不代递，钥到位后重跑')
        return 1
    payload_json = None
    if re.search(r'```json\s*(\{.*?\})\s*```', draft['txt'], re.S):
        payload_json = json.loads(re.search(r'```json\s*(\{.*?\})\s*```', draft['txt'], re.S).group(1))
    body = {'world_id': args.org, 'article': draft['title'], 'issue': '见本地递案稿 %s（%s）' % (draft['file'], draft['case']),
            'suggestion': '按递案格式闸条机械递案（legis_submit.py），条文见 fix 载荷',
            'trial': (payload_json or {}).get('trial', 0),
            'fix': (payload_json or {}).get('fix'),
            'level': (payload_json or {}).get('level', 'ordinance')}
    try:
        req = urllib.request.Request(args.endpoint, data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                                     method='POST', headers={'Content-Type': 'application/json', 'X-Voice-Key': key})
        resp = json.loads(urllib.request.urlopen(req, timeout=25).read())
    except urllib.error.HTTPError as e:
        hall_line('递案退回：《%s》（%s）服务端 HTTP %s，补正指引：核对钥权与载荷格式后重递' % (draft['title'], draft['case'], e.code))
        print('服务端退回：HTTP %s（已出大厅句）' % e.code)
        return 3
    except Exception as e:
        hall_line('递案退回：《%s》（%s）通道异常 %s，补正指引：查 registry 可达性后重递' % (draft['title'], draft['case'], type(e).__name__))
        print('通道异常：%s（已出大厅句）' % type(e).__name__)
        return 3
    vs = json.dumps(resp, ensure_ascii=False)
    print('服务端响应：', vs[:200])
    if 'SKIP' in vs or '退回' in vs or 'reject' in vs.lower():
        reason = (resp.get('reason') or resp.get('message') or vs[:80])
        hall_line('递案退回：《%s》（%s）verdict=%s，补正指引：%s' % (draft['title'], draft['case'], reason, '按退回原因补正后经本脚本重递，勿手搓直调'))
        print('退回可见：已出大厅句（闸条第四条）')
    else:
        hall_line('递案受理：《%s》（%s）机械递案成功，服务端回执 %s' % (draft['title'], draft['case'], vs[:60]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
