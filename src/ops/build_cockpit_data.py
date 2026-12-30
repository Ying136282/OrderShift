# -*- coding: utf-8 -*-
"""
build_cockpit_data.py — 公署驾驶舱真数据接入器（工部 · 机械岗）
真源 → 机读行 → 白话/表格双版 → 公署驾驶舱_data.js（window.COCKPIT_DATA）

真源清单（只读，不碰正本）：
  1. 缺口清收工作台.html        → 12-11/12-12 议事流 S-26~S-51（解析 step 块）
  2. 议事厅工作台_公署版_v3.4.html → 12-13 W 行 + #146/#147 证据链
  3. audit_reports/*.json       → 11-22~12-11 审计/速裁/回放报表
  4. audit_reporter_state.json  → 今晨探针（最新一日）
  5. clerk_report.jsonl         → 信箱宪法通报行

白话转写：
  基础=模板转写（只改说法不改事实，凭据必留）。
  升级槽=本地模型：设环境变量 COCKPIT_MODEL_URL（OpenAI 兼容 /v1/chat/completions，
  如 llmzhongzhuan http://192.168.10.17:5234），可选 COCKPIT_MODEL_KEY / COCKPIT_MODEL。
  调用失败自动回落模板，nl_src 标注 'tpl'/'model'。

纪律：本脚本只生成投影数据，不写任何真源；凭据从原文提取，缺失则留空不编造。
"""
import re, json, os, glob, sys, time, importlib
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.dirname(os.path.abspath(__file__))
TZ = timezone(timedelta(hours=8))
MODEL_URL = os.environ.get('COCKPIT_MODEL_URL', '').strip()
MODEL_KEY = os.environ.get('COCKPIT_MODEL_KEY', '').strip()
MODEL_NAME = os.environ.get('COCKPIT_MODEL', 'local')

# ── 敏感配置：授权后才读（--with-secrets 或 COCKPIT_SECRETS=1），文件内 allow=true 才生效；永不打印、不入册 ──
def load_secrets():
    if '--with-secrets' not in sys.argv and os.environ.get('COCKPIT_SECRETS') != '1':
        return {}
    fp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cockpit_secrets.local.json')
    try:
        j = json.load(open(fp, encoding='utf-8'))
        if not j.get('allow'):
            print('secrets: allow=false → 拒读（要启用请把 allow 改 true，即视为署长授权）')
            return {}
        print('secrets: loaded（内容不打印）')
        return j
    except Exception:
        print('secrets: cockpit_secrets.local.json 不存在 → 跳过（模板见 cockpit_secrets.template.json）')
        return {}

SEC = load_secrets()
if not MODEL_URL and SEC.get('model_url'):
    MODEL_URL = str(SEC['model_url']).strip()
if not MODEL_KEY and SEC.get('model_key'):
    MODEL_KEY = str(SEC['model_key']).strip()
if SEC.get('model'):
    MODEL_NAME = str(SEC['model']).strip()

ACTORS = ['家督', '议长', '总理', '监察', '巡检班', '库房', '管理席']
VERBS = ['落宪', '批红', '批准执行', '备案', '定谳', '销账', '归位', '递案', '开工', '立项',
         '对账', '发布', '入册', '拉起', '查出', '部署', '修复', '清零', '通报', '出具', '回放', '断案']


def pick_verb(text):
    for v in VERBS:
        if v in text:
            return v
    return '办结'


def pick_actor(*texts):
    t = ' '.join(x for x in texts if x)
    if '家主' in t or '署长' in t:
        return '家督'
    if '议会' in t or '递案' in t or '候批' in t or '议事' in t:
        return '议长'
    if '断案' in t or '监察' in t or '红卡' in t or '审计' in t or '比对' in t or '回放' in t:
        return '监察'
    if '对账' in t or '督办' in t:
        return '总理'
    if '巡检' in t or '探针' in t or 'cron' in t or '拉起' in t or '不可达' in t or '可达' in t:
        return '巡检班'
    if '销案' in t or '发布' in t or '入册' in t or '库藏' in t or '公报' in t or '信箱' in t:
        return '库房'
    return '管理席'


def pick_cred(*texts):
    t = ' '.join(x for x in texts if x)
    m = re.search(r'#\d{2,3}', t)
    if m:
        return m.group(0)
    m = re.search(r'(?:指纹|md5)\s*[0-9a-f]{6,8}', t)
    if m:
        return m.group(0).replace('  ', ' ')
    m = re.search(r'\b[0-9a-f]{8}\b', t)
    return m.group(0) if m else ''


def pick_fin(*texts):
    t = ' '.join(x for x in texts if x)
    if 'executed' in t or '落宪' in t or '已销账' in t or '✅' in t or '全绿' in t or '相符' in t:
        return ('已闭环', 0)
    if 'registered' in t or '备案' in t or '在册' in t:
        return ('在册/备案', 0)
    if '502' in t or '停摆' in t or '不可达' in t or '🔴' in t:
        return ('异常待巡', 2)
    if '候批' in t or '🟡' in t or '进行中' in t or '在途' in t or '挂起' in t:
        return ('在途/候办', 1)
    return ('留痕', 0)


def strip_html(s):
    s = re.sub(r'<[^>]+>', '', s)
    return re.sub(r'\s+', ' ', s).strip()


def short_obj(title):
    s = strip_html(title)
    s = re.sub(r'^[SWKYGDJ]-?\d+[a-z]?\s*', '', s)
    return s.split('（')[0].split('：')[0][:38]


def _calllog(器, 口, pb, rb, ms, ok, 回落=''):
    """模型调用元数据日志（GD-2026-12-20-02·r15 效能考成数据源）：只记元数据零正文零钥值·只加行。"""
    try:
        with open(os.path.join(DIR, '模型调用日志.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), '器': 器, '口': 口, 'prompt_bytes': pb,
                                '响应_bytes': rb, '时延ms': ms, '成败': ok, '回落': 回落}, ensure_ascii=False) + '\n')
    except Exception:
        pass

def nl_model(actor, verb, obj, fin):
    if not MODEL_URL:
        return None
    try:
        import urllib.request
        prompt = ('把治理台账行转写成一句自然中文白话：只改说法不改事实，凭据必须保留。'
                  f'主语={actor} 动词={verb} 对象={obj} 结果={fin}。只输出这一句。')
        body = json.dumps({'model': MODEL_NAME, 'temperature': 0.2,
                           'messages': [{'role': 'user', 'content': prompt}]}).encode('utf-8')
        t0 = time.time()
        try:
            req = urllib.request.Request(MODEL_URL.rstrip('/') + '/v1/chat/completions', data=body,
                                         headers={'Content-Type': 'application/json',
                                                  **({'Authorization': 'Bearer ' + MODEL_KEY} if MODEL_KEY else {})})
            r = json.loads(urllib.request.urlopen(req, timeout=20).read().decode('utf-8'))
        except Exception as e:
            _calllog('builder', '%s%s' % (actor, verb), len(body), 0, int((time.time() - t0) * 1000), False, type(e).__name__)
            return None
        ans = r['choices'][0]['message']['content'].strip()
        _calllog('builder', '%s%s' % (actor, verb), len(body), len(ans.encode('utf-8')), int((time.time() - t0) * 1000), True)
        return ans
    except Exception:
        return None


ROWS = []


def add(day, ts, actor, verb, obj, how, fin, cls, src, detail='', zone='fact'):
    obj = (obj or '').strip() or detail[:38]
    nl = nl_model(actor, verb, obj, fin) or f'{actor}{verb}{obj}{("，凭据 " + how) if how else ""}，{fin}。'
    ROWS.append({'day': day, 'ts': ts, 's': [actor, verb, obj, how or '', fin, cls],
                 'nl': nl, 'nl_src': 'model' if nl.startswith(actor + verb) and MODEL_URL else 'tpl',
                 'src': src, 'zone': zone})


# ── 真源 1：缺口清收工作台（议事流 step 块） ──
p1 = os.path.join(ROOT, '缺口清收工作台.html')
txt = open(p1, encoding='utf-8').read()
for m in re.finditer(r'<div class="t">([\d\-]+)\s*·\s*([^<]+)</div>\s*<div class="h">(.*?)</div>\s*'
                     r'<div class="d">(.*?)</div>\s*<div class="r">(.*?)</div>', txt, re.S):
    day, label, h, d, r = m.groups()
    day = '2026-' + day.strip()
    verb = pick_verb(strip_html(h) + ' ' + strip_html(d))
    actor = pick_actor(label, h, d)
    cred = pick_cred(h, d, r)
    fin, cls = pick_fin(h, r)
    add(day, '', actor, verb, short_obj(h), cred, fin, cls, '缺口清收工作台 S 流', strip_html(h)[:60])

# ── 真源 2：议事厅工作台 v3.4（12-13 W 行 + 证据链） ──
p2 = os.path.join(ROOT, '议事厅工作台_公署版_v3.4.html')
t34 = open(p2, encoding='utf-8').read()
for m in re.finditer(r'<tr><td>(W-\d)</td><td>(.*?)</td><td class="done">✅ 完成[^<]*</td><td>(.*?)</td></tr>', t34, re.S):
    wid, item, cred = m.groups()
    add('2026-12-13', '', pick_actor(item, cred), '办结' if '比对' in item or '议事录' in item else '发布',
        short_obj(item), pick_cred(cred), '已闭环', 0, '议事厅 v3.4 W 行', strip_html(item))
for m in re.finditer(r'#(14[67])：(.*?)(?:\n|$)', t34):
    num, rest = m.groups()
    add('2026-12-13', '', '家督', '落宪', f'{"程序法" if num == "146" else "宪法 v2.2"} #{num}',
        f'#{num}', '已落宪', 0, '议事厅 v3.4 段六证据链', strip_html(rest)[:60])

# ── 真源 3：audit_reports 报表 ──
def ts_day(ts):
    dt = datetime.fromtimestamp(int(ts), TZ)
    return dt.strftime('%Y-%m-%d'), dt.strftime('%H:%M')

for fp in sorted(glob.glob(os.path.join(ROOT, 'audit_reports', '*.json'))):
    try:
        j = json.load(open(fp, encoding='utf-8'))
    except Exception:
        continue
    ts = j.get('generated_ts') or j.get('ts')
    day, tm = ts_day(ts) if ts else ('', '')
    rep = j.get('report', os.path.basename(fp))
    if '速裁' in rep:
        fin = f"立案{j.get('立案数')}·速裁占比{j.get('速裁占比')}"
    elif '合规翼' in rep:
        fin = f"介入率{j.get('介入率')}·闸拦截{j.get('闸拦截(deny)')}"
    elif '经济翼' in rep:
        fin = f"民户消耗{j.get('表二_生态总消耗', {}).get('民户')}笔"
    elif '介入率' in rep:
        e = j.get('exec_audit', {})
        fin = f"执行{e.get('执行总笔数')}笔·介入率{e.get('介入率')}"
    elif '判例' in rep:
        pc = j.get('判例册', {})
        fin = f"判例转化率{pc.get('判例转化率')}（{pc.get('落地件数')}/{pc.get('判例件数')}）"
    elif '季检' in rep:
        led = j.get('表3_总账三表', {})
        fin = f"民户账{led.get('民户', {}).get('账笔数')}笔·设施账{led.get('设施', {}).get('账笔数')}笔"
    elif '回放' in rep:
        fin = '六规则核查' + (('零误伤' if '零误伤' in j.get('conclusion', '') else '有伤'))
    else:
        fin = '报表在册'
    verb = '回放' if '回放' in rep else '出具'
    add(day, tm, '监察', verb, rep + '（' + str(j.get('period', '')) + '）',
        os.path.splitext(os.path.basename(fp))[0], fin, 0, 'audit_reports', rep)

# ── 真源 4：今晨探针 audit_reporter_state.json ──
p4 = os.path.join(ROOT, 'audit_reporter_state.json')
if os.path.exists(p4):
    j = json.load(open(p4, encoding='utf-8'))
    day, tm = ts_day(j['intranet_scan']['ts'])
    for name, t in j.get('targets', {}).items():
        ok = t.get('verdict') == 'reported'
        add(day, tm, '巡检班', '探', name + ' 探针', t.get('detail', '')[:26],
            '全绿' if ok else '不可达', 0 if ok else 2, '今晨探针投影', name)
    rows = j['intranet_scan']['rows']
    ok = sum(1 for x in rows if '可达（' in x and '不可达' not in x)
    add(day, tm, '巡检班', '扫', f'内网 {len(rows)} 站', 'intranet_scan',
        f'{ok} 可达·{len(rows) - ok} 不可达', 1 if ok < len(rows) else 0, '今晨探针投影', '内网扫描')

# ── 真源 5：clerk 信箱宪法通报 ──
p5 = os.path.join(ROOT, 'clerk_report.jsonl')
if os.path.exists(p5):
    for line in open(p5, encoding='utf-8'):
        try:
            j = json.loads(line)
        except Exception:
            continue
        if '宪法' in j.get('detail', '') and '→' in j.get('detail', ''):
            day, tm = j['ts'].split(' ')[:2] if ' ' in j.get('ts', '') else (j['ts'], '')
            d0, t0 = day, tm[:5]
            add(d0, t0, '管理席', '通报', '宪法升版通告（信箱）', '', '已送达', 0,
                'clerk_report', strip_html(j['detail'])[:60])

# ── 真源 6：对话提取适配器 · 议事录逐字讨论（_work/p*_议事录.md → 议长席房间会话） ──
# 纪律：只抽取原文字段，不改写不概括到失真；裁决栏留白原样保留。
def extract_talk():
    conv = {}
    # 本地真源：_work/p*_议事录.md
    for fp in sorted(glob.glob(os.path.join(ROOT, '_work', 'p*_议事录.md'))):
        try:
            txt = open(fp, encoding='utf-8').read()
        except Exception:
            continue
        header = txt.splitlines()[0]
        m1 = re.findall(r'(P-\d{4}-\d{2}-\d{2}-\d+)', header)
        m2 = re.findall(r'(\d{4}-\d{2}-\d{2})', header)
        if not (m1 and m2):
            continue
        pid, day = m1[0], m2[-1]
        a = re.search(r'一、案要：(.+)', txt)
        c = re.search(r'六、裁决栏：（([^）]*)）', txt)
        s5 = re.search(r'五、参谋意见：(.+)', txt)
        body = '案要：' + (a.group(1).strip()[:180] if a else strip_html(txt.split('\n', 2)[1] if '\n' in txt else txt)[:180])
        if s5:
            body += '｜参谋：' + s5.group(1).strip()[:100]
        verdict = c.group(1).strip() if c else ''
        text = f'〔真实议事录 {day}〕{pid}｜{body}' + (f'｜裁决栏：{verdict}' if verdict else '')
        conv.setdefault('r1', []).append({'who': 'them', 'day': day, 't': text})
    # 服务端真源槽：设 COCKPIT_TALK_URL（如 http://127.0.0.1:8090/gov/议事厅/议事录.jsonl）即逐行取
    # 行格式约定：{"day":"2026-12-13","who":"them|me","room":"r1","text":"..."}
    talk_url = os.environ.get('COCKPIT_TALK_URL', '').strip()
    if talk_url:
        try:
            import urllib.request
            for line in urllib.request.urlopen(talk_url, timeout=10).read().decode('utf-8').splitlines():
                j = json.loads(line)
                if j.get('room'):
                    conv.setdefault(j['room'], []).append(
                        {'who': j.get('who', 'them'), 'day': j.get('day', ''), 't': j.get('text', '')})
        except Exception:
            pass
    for k in conv:
        conv[k].sort(key=lambda x: x.get('day', ''))
    return conv

# ── 真源 7：报告架（audit_reports + 各工作台版本 + K12，供大厅枢纽列表，历史即列表） ──
def extract_reports():
    reps = []
    for fp in sorted(glob.glob(os.path.join(ROOT, 'audit_reports', '*.json'))):
        try:
            j = json.load(open(fp, encoding='utf-8'))
        except Exception:
            continue
        ts = j.get('generated_ts') or j.get('ts')
        day = datetime.fromtimestamp(int(ts), TZ).strftime('%Y-%m-%d') if ts else ''
        reps.append({'t': j.get('report', os.path.basename(fp)), 'day': day,
                     'p': 'audit_reports/' + os.path.basename(fp)})
    for pat, label in [('议事厅工作台_公署版_v*.html', '议事厅工作台'),
                       ('缺口清收工作台*.html', '缺口清收工作台'),
                       ('governance-panorama-k12/*.html', '治理全景')]:
        for fp in glob.glob(os.path.join(ROOT, pat)):
            day = datetime.fromtimestamp(os.path.getmtime(fp), TZ).strftime('%Y-%m-%d')
            reps.append({'t': label + ' · ' + os.path.basename(fp), 'day': day,
                         'p': os.path.relpath(fp, ROOT).replace('\\', '/')})
    reps.sort(key=lambda x: x['day'], reverse=True)
    return reps

CONV_TALK = extract_talk()
REPORTS = extract_reports()

# ── 真源 8：递案稿裁决（已批红案件 → 大厅事实区） + 真源 11：递案稿目录（待议案件 → 建言区） ──
SIX_MARKS = '①②③④⑤⑥'
def six_check(txt):
    """《创世六问资格考试规约》软提醒（规约-2026-12-14-01）：只提醒不拒收。
    仅适用立项类递案（新世界/新组件/新行业包立项）；机构设立、视图类工部任务、实例配置变更、
    监察异常处置递案（"立项处置"字样）不适用。"""
    if not re.search(r'立项(?!处置)|新世界|新组件|新行业包', txt):
        return []
    if '创世六问' in txt and all(k in txt for k in SIX_MARKS):
        return []
    return ['六问缺答提醒']

# ── 时刻真源（#170《大厅时刻纪律条例》第三条 · GD-2026-12-15-10）──
def _load_amend_mirror():
    fp = os.path.join(ROOT, 'tools', '修正案册_镜像.jsonl')
    if not os.path.exists(fp):
        return []
    out = []
    for line in open(fp, encoding='utf-8'):
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out

AMEND_MIRROR = _load_amend_mirror()

def amend_decided(case):
    """已批红件真源：修正案册镜像行文本含递案号 → decided_ts；多案同号取最新；查无返回 None（标「—」）。"""
    best = None
    for r in AMEND_MIRROR:
        if case in json.dumps(r, ensure_ascii=False):
            ts = r.get('decided_ts')
            if ts and (best is None or ts > best):
                best = ts
    if not best:
        return None
    return datetime.fromtimestamp(best, TZ).strftime('%H:%M:%S')

def file_clock(fp):
    """文件 mtime → 真时刻 HH:MM:SS（递案回执时刻近似真源）；取不到标「—」。"""
    try:
        return datetime.fromtimestamp(os.path.getmtime(fp), TZ).strftime('%H:%M:%S')
    except Exception:
        return '—'

def clock_or_dash(v):
    """登记册/进度时刻字段闸：仅 HH:MM:SS 算真钟（日期串、空值一律「—」）。"""
    v = str(v or '').strip()
    return v if re.match(r'^\d{1,2}:\d{2}:\d{2}$', v) else '—'

def extract_cases():
    fact, pend = [], []
    for fp in sorted(glob.glob(os.path.join(ROOT, '递案稿_P-*.md'))):
        txt = open(fp, encoding='utf-8').read()
        m = re.search(r'议案号\*{0,2}[：:]\s*\*{0,2}(P-[\d-]+)', txt)
        if not m:
            continue
        case = m.group(1)
        t = re.search(r'#\s*递案稿\s*·\s*(.+?)（', txt)
        title = t.group(1) if t else '立案'
        d = re.search(r'递案日\*{0,2}[：:]\s*\*{0,2}(\d{4}-\d{2}-\d{2})', txt)
        day = d.group(1) if d else datetime.now(TZ).strftime('%Y-%m-%d')
        if '- [x] 准' in txt:
            m2 = re.search(r'\*\*执行去向\*\*[：:]\s*([^\n]+)', txt)
            fin = (m2.group(1).split('（')[0].strip() + '·准') if m2 else '准·试用期起算'
            fact.append({'day': day, 'ts': amend_decided(case) or '—',
                         's': ['家督', '批准', title + '（' + case + '）', '议案 ' + case, fin, 0],
                         'nl': '家督批准议案 ' + case + '（' + title + '）→ ' + fin + '，凭据 ' + case,
                         'nl_src': 'tpl', 'src': '递案稿裁决', 'zone': 'fact'})
        else:
            if '状态：已批红' in txt:
                continue  # 已批红生效件（与规约同案号）不再进待议清单，防双轨
            tags = six_check(txt)
            s4 = '待议·候裁断' + ('｜六问缺答提醒' if tags else '')
            pend.append({'day': day, 'ts': file_clock(fp),
                         's': ['议长', '递案', title + '（' + case + '）', '议案 ' + case, s4, 1],
                         'nl': '议案 ' + case + '（' + title + '）递案待议，候家督裁断。' +
                               ('〔六问缺答提醒：规约-2026-12-14-01〕' if tags else ''),
                         'nl_src': 'tpl', 'src': '递案稿目录', 'zone': 'jian', 'tags': tags})
    return fact, pend

CASE_FACT, CASE_PEND = extract_cases()
ROWS.extend(CASE_FACT)
ROWS.extend(CASE_PEND)

# ── 真源 11 续：规约目录（待议 → 建言区进议长待议清单；已批红生效 → 事实区核销句） ──
def extract_regs():
    pend, done = [], []
    for fp in sorted(glob.glob(os.path.join(ROOT, '规约_*.md'))):
        txt = open(fp, encoding='utf-8').read()
        m = re.search(r'案号[：:]\s*(规约-[\d-]+)', txt)
        if not m:
            continue
        rid = m.group(1)
        day = (re.search(r'(\d{4}-\d{2}-\d{2})', rid) or [None, datetime.now(TZ).strftime('%Y-%m-%d')])[1]
        title = re.sub(r'^规约_', '', os.path.splitext(os.path.basename(fp))[0])
        if '状态：待议' in txt:
            pend.append({'day': day, 'ts': file_clock(fp),
                         's': ['议长', '递案', title + '（' + rid + '）', '规约 ' + rid, '待议·候批红', 1],
                         'nl': '规约《' + title + '》（' + rid + '）已递待议，候家督三键批红。',
                         'nl_src': 'tpl', 'src': '规约待议目录', 'zone': 'jian'})
        elif '状态：已批红' in txt:
            done.append({'day': day, 'ts': file_clock(fp),
                         's': ['家督', '批准', '规约《' + title + '》（' + rid + '）', '规约 ' + rid, '已批红·生效', 0],
                         'nl': '家督批准规约《' + title + '》（' + rid + '）→ 生效，凭据 ' + rid,
                         'nl_src': 'tpl', 'src': '规约生效', 'zone': 'fact'})
    return pend, done

REG_PEND, REG_DONE = extract_regs()
ROWS.extend(REG_PEND)
ROWS.extend(REG_DONE)

# ── 真源 9：守护进程汇报投影（daemon_hall.jsonl → 自动值守结论入厅） ──
def extract_daemon_hall():
    fp = os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl')
    rows = []
    try:
        lines = open(fp, encoding='utf-8').read().strip().splitlines()
    except Exception:
        return rows
    for line in lines[-50:]:
        try:
            j = json.loads(line)
        except Exception:
            continue
        head = (j.get('head') or '').strip()
        zone = 'fact' if (head.startswith('【销账】') or j.get('name') == '家督') else 'jian'  # 销账与家督裁决=已定事实（规约-03 第四条）
        rows.append({'day': j.get('day', ''), 'ts': j.get('ts', '') or '00:00:00',
                     's': [j.get('name', '守护进程'), '自动', head[:28], 'daemon:' + j.get('room', '?'), head, 1],
                     'nl': head, 'nl_src': 'tpl', 'src': 'daemon 值守', 'zone': zone})
    return rows

ROWS.extend(extract_daemon_hall())

# ── 真源 10：mail 邮差事件全量投影（clerk_report.jsonl 收发留痕 → 大厅可见，mail 降为底层邮差） ──
KIND_CN = {'deliver': '交付信', 'negotiate': '洽谈信', 'accepted': '验收回执',
           'rejected': '拒收回执', 'dispute': '争议'}
def extract_mail_events():
    fp = os.path.join(ROOT, 'clerk_report.jsonl')
    rows = []
    try:
        lines = open(fp, encoding='utf-8').read().strip().splitlines()
    except Exception:
        return rows
    for line in lines[-100:]:
        try:
            j = json.loads(line)
        except Exception:
            continue
        kind = str(j.get('kind', ''))
        kind = KIND_CN.get(kind, '系统信' if kind.startswith('sys') else (kind or '信'))
        detail = str(j.get('detail', ''))[:60]
        rows.append({'day': j.get('ts', '')[:10], 'ts': j.get('ts', '')[11:19] or '00:00:00',
                     's': ['邮差', '转交', kind + '（' + j.get('world', 'clerk') + '）', 'clerk_report', detail, 0],
                     'nl': '邮差转交' + kind + '：' + detail, 'nl_src': 'tpl'})
    return rows

ROWS.extend(extract_mail_events())

# ── @字段机读识别（《大厅信息交换规约》第三条）：句带 @房间 → 触发对应房呼吸灯与 24h 应答时限 ──
ROOM_AT = {'议长': 'r1', '议长席': 'r1', '总理': 'r2', '总理席': 'r2', '户部': 'r3', '户部席': 'r3',
           '礼部': 'r4', '礼部席': 'r4', '工部': 'r5', '工部席': 'r5', '监察': 'r8', '监察席': 'r8',
           '库房': 'r9', '库房管理席': 'r9', '管理席': 'r12', '秘书': 'r14', '秘书席': 'r14'}
def detect_at(rows):
    for r in rows:
        t = ' '.join([r['s'][0], r['s'][2], r['s'][4], r.get('nl', '')])
        ats = set()
        for m in re.finditer(r'@([0-9a-zA-Z\u4e00-\u9fa5]{1,6})', t):
            w = m.group(1)
            if w in ROOM_AT:
                ats.add(ROOM_AT[w])
            elif re.fullmatch(r'r\d{1,2}', w):
                ats.add(w)
        r['at'] = sorted(ats)
    return rows

# ── 房卡提示词编译器（规约-2026-12-14-04）：五层法源 → 每房编译提示词 + 条款清单 + md5 版本落册 ──
# 纪律：正本只读机械提取，缺层如实留空不编造；闸词（写口/工具清单）不进提示词（第四条）。
import hashlib

def law_clauses(fp, limit=10):
    """机械提取条款标题行（#标题 / **第N条** / 第N条），不动正文。"""
    try:
        lines = open(fp, encoding='utf-8').read().splitlines()
    except Exception:
        return []
    out = []
    for ln in lines:
        s = ln.strip()
        if re.match(r'^#{1,3}\s', s) or re.match(r'^[-*]\s\*\*第', s) or re.match(r'^第.{1,8}条', s):
            out.append(re.sub(r'^#{1,3}\s*', '', s).rstrip('*')[:64])
            if len(out) >= limit:
                break
    return out

# ── 真源 17：编制册（工单 G-2026-12-16-01 户部两岗挂牌·一妖两皮）——只读投影，编制册只加行不改行 ──
def load_bianzhi():
    fp = os.path.join(ROOT, 'tools', '编制册.jsonl')
    rows = []
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('岗名'):
                rows.append(j)
    return rows

BIANZHI = load_bianzhi()

# ── 真源 19：心跳读数（工单 G-2026-12-16-02 第2步 心跳读账器落地行·层5 机械注入源）──
def load_heartbeat():
    fp = os.path.join(ROOT, 'tools', '心跳读数.jsonl')
    rows = []
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('编号') and j.get('注入幅'):
                rows.append(j)
    return rows

HEARTBEAT = load_heartbeat()

# ── 真源20：名位簿（工单 G-2026-12-16-03 第1步 名位上牌·层4 名位坐标行源）——只读投影，名位簿只加行 ──
MW_QUOTA = {'府': 1, '第': 3, '宅': 9, '院': 27, '舍': None}  # 公告 GG-2026-12-16-01 D 表
MW_LADDER = '居制五等：府＞第＞宅＞院＞舍（宫殿属公署不入居制）'  # #181 第三条·工单 G-03 第2步坐标行正字
def load_mingwei():
    fp = os.path.join(ROOT, 'tools', '名位簿.jsonl')
    head, rooms, titles = None, [], []
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('数据行字段'):
                head = j  # 簿头注记行（册务行）
            elif j.get('房间标识'):
                rooms.append(j)  # 房级行式 v1 数据行
            elif j.get('行式') == '爵段行式 v1':
                titles.append(j)  # 爵段行式 v2 数据行（红线校验分流见真源20b·工单 GD-2026-12-17-18）
    return head, rooms, titles

MW_HEAD, MW_ROOMS, MW_TITLES_RAW = load_mingwei()

def mw_line_for(rid):
    """层4 名位坐标行（承 #179 第十二条并列项·总幅≤40 字）：五等梯＋本房等·装修档。
    名位簿有本房行→照簿；无（公署席位房/未叙级）→宫殿域口径（#181 第三条宫、殿留空不入居制）。"""
    hit = [r for r in MW_ROOMS if r.get('房间标识') == rid]
    if hit:
        r = hit[-1]
        tail = '%s·%s' % (r.get('居制等', '舍'), r.get('装修档', '毛坯'))
    else:
        tail = '宫殿域·不入居制'
    return MW_LADDER + '｜本房：' + tail

def build_prompt_pack():
    try:
        _rooms_all = json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8'))
        rooms_cfg = _rooms_all.get('rooms', {})
    except Exception:
        _rooms_all = {}
        rooms_cfg = {}
    try:
        sch = json.load(open(os.path.join(DIR, 'cockpit_schedule.json'), encoding='utf-8')).get('rooms', [])
    except Exception:
        sch = []
    sch_map = {x['room']: x.get('task', '') for x in sch}
    law3_fp = os.path.join(ROOT, '定案文书_gov与registry权域分案_v1.1_2026-11-23.md')
    law3 = law_clauses(law3_fp) if os.path.exists(law3_fp) else []
    law3_md5 = hashlib.md5(open(law3_fp, 'rb').read()).hexdigest()[:8] if os.path.exists(law3_fp) else ''
    # 层5 语料：在册规约 + 递案稿（条款标题行），按房任务关键词检索
    corpus = []
    for fp in glob.glob(os.path.join(ROOT, '规约_*.md')) + glob.glob(os.path.join(ROOT, '递案稿_P-*.md')):
        clauses = law_clauses(fp, 14)
        if clauses:
            corpus.append((os.path.basename(fp), clauses))
    MISSING_12 = ('宪法正本在库房 gov/公报/（md5 c8765dee…），本地未挂载——层留空待直挂，不编造')
    # 层1 宪法指针：《公署运行总纲》单件成文·宪法指针关联（不入宪正文）——总纲落盘即挂载
    zong_fp = os.path.join(ROOT, '公署运行总纲.md')
    if os.path.exists(zong_fp):
        zong_md5 = hashlib.md5(open(zong_fp, 'rb').read()).hexdigest()[:8]
        zong_txt = open(zong_fp, encoding='utf-8').read()
        rings = '·'.join(m.group(1) for m in re.finditer(r'\d+\.\s\*\*(.+?)\*\*——', zong_txt))
        LAYER1 = {'n': 1, 't': '宪法层（指针）', 'st': '在册（总纲指针关联·不入宪正文）', 'src': '公署运行总纲.md', 'md5': zong_md5,
                  'clauses': ['运行八环：' + rings,
                              '三单制：工单计件·班单常执·巡单三账（单据即凭据）',
                              '权力总纲：签发权仅人类家主；议长审议永无批复权；执行困于写口白名单；监察打回不裁量；办公厅主权直属不入四权序列']}
    else:
        zong_md5 = ''
        LAYER1 = {'n': 1, 't': '宪法层', 'st': '未挂载', 'note': MISSING_12}
    # 层2 岗制层：家字辈岗位条例正本投影（GD-2026-12-15-14 · 修正案册 #174 落地）——等级·红线·帽制三节摘编 ≤800 字
    rule2_fp = os.path.join(DIR, '家字辈岗位条例_镜像.md')
    if os.path.exists(rule2_fp):
        rule2_md5 = hashlib.md5(open(rule2_fp, 'rb').read()).hexdigest()
        rule2_arts = {}
        m2 = re.search(r'\{"title".*\}', open(rule2_fp, encoding='utf-8').read())
        if m2:
            try:
                for a in json.loads(m2.group(0)).get('articles', []):
                    rule2_arts[a['no']] = a['text']
            except Exception:
                rule2_arts = {}
        g2 = [rule2_arts.get(k, '') for k in ('第二条', '第四条', '第五条')]
        if rule2_arts.get('第三条'):
            g2.append('编制对位：' + rule2_arts['第三条'])
        g2 = [x for x in g2 if x]
        g2_txt = '\n'.join(g2)[:800]  # 条例第八条：层2 限 800 字
        LAYER2 = {'n': 2, 't': '岗制层', 'st': '在册·md5 可溯',
                  'src': 'tools/家字辈岗位条例_镜像.md（正本 gov/条例/lexfin_yao/家字辈岗位条例.md 投影·#174）',
                  'md5': rule2_md5[:8], 'clauses': g2}
    else:
        rule2_md5 = ''
        LAYER2 = {'n': 2, 't': '岗制层', 'st': '未挂载', 'note': '家字辈岗位条例正本未在本地成册——层留空，不编造'}
    state_fp = os.path.join(DIR, 'cockpit_prompt_pack_state.json')
    try:
        prev = json.load(open(state_fp, encoding='utf-8')).get('rooms', {})
    except Exception:
        prev = {}
    pack, updates = {}, []
    for rid, cfg in rooms_cfg.items():
        if not cfg.get('sys'):
            continue  # 撤格/废止房卡不编译（如 r12 待立席留痕条目）
        kw = re.findall(r'[\u4e00-\u9fa5]{2,}', sch_map.get(rid, ''))
        l5 = []
        for name, clauses in corpus:
            hit = [c for c in clauses if any(k in c for k in kw)]
            if hit:
                l5.append(name + '：' + '；'.join(hit[:4]))
            if len(''.join(l5)) > 1400:
                break
        # 层5 读数注入（工单 G-2026-12-16-02 第3步·承 #179 第十二条注入位）：心跳读账机械行。
        # 会话开始一次、会话内不重复由读数器会话去重保证；读数属动态数据，不进提示词正文
        # （层4 房卡零涉、不写入任何静态提示词文件）；全册读数挂户部席（r3·账房），单房读数挂本房。
        # 层5 房值读数注入（工单 GD-2026-12-18-06 件5·承 #179 第十二条注入位·GG-2026-12-18-01 H 表）：
        # 爵段行＋房级行两行机械形制、各不逾四十字（构建时机械校验）；名位房值全册读数挂礼部席
        # （r4·名位辖口，承心跳全册读数挂户部席 r3 先例）；读数属动态数据不进提示词正文
        # （层4 房卡零涉·静态房卡文件零改动）；每会话开始一行、会话内不重复由读数器会话去重保证。
        fz_jd, fz_fj = FZ_DUSU.get('爵段行', ''), FZ_DUSU.get('房级行', '')
        for _nm, _ln in (('爵段行', fz_jd), ('房级行', fz_fj)):
            if len(_ln) > 40:
                raise ValueError('%s超幅：%s（%d 字）' % (_nm, _ln, len(_ln)))
        hb_pool = [h for h in HEARTBEAT if h.get('房间') == rid]
        if rid == 'r3':
            hb_pool += [h for h in HEARTBEAT if h.get('房间') == '全册']
        hb = hb_pool[-1] if hb_pool else None
        # 层2 per-room：基础家字辈摘编 + 本房编制岗卡（工单 G-2026-12-16-01 附录原文照载，零改写）
        _bz_all = [b for b in BIANZHI if b.get('房号') == rid and b.get('岗卡')]
        bz_room = _bz_all[-1:]  # 同房取最新有岗卡行（GD-2026-12-20-01 件3·承 P-2026-12-19-10 取行指针：岗名随名后跨岗名取代·只加行纪律不变）
        layer2 = dict(LAYER2)
        if bz_room:
            layer2['clauses'] = list(LAYER2.get('clauses', [])) + \
                [b.get('岗名', '') + '：' + b.get('岗卡', '') for b in bz_room]
            layer2['st'] = (LAYER2.get('st') or '') + '+编制岗卡'
        # 层4 名位坐标行（工单 G-2026-12-16-03 第2步·承 #179 第十二条并列项）：与净流读数并列呈现，
        # 行幅≤40 字（构建时机械校验）；房卡静态文件零改动——名位行只进编译层4，不写 cockpit_rooms.json。
        mw = mw_line_for(rid)
        if len(mw) > 40:
            raise ValueError('名位坐标行超幅：%s（%d 字）' % (mw, len(mw)))
        layers = [
            LAYER1,
            layer2,
            {'n': 3, 't': '部门条例层', 'st': '在册（部分）' if law3 else '未挂载',
             'src': os.path.basename(law3_fp) if law3 else '', 'md5': law3_md5, 'clauses': law3[:8]},
            {'n': 4, 't': '房卡层', 'st': '在册', 'src': 'tools/cockpit_rooms.json（实例配置·现行房卡）', 'text': cfg.get('sys', ''),
             'clauses': ['名位坐标（层4并列行·#179 第十二条）：' + mw]},
            {'n': 5, 't': '任务层',
             'st': '读数注入' if (hb or fz_jd or fz_fj) else ('在册' if l5 else '本班无检索命中'),
             'clauses': (['【心跳读账】' + hb.get('注入幅', '')] if hb else []) + l5[:5]
                        + (['【爵段进度】' + fz_jd] if fz_jd else [])
                        + (['【房值读数】' + fz_fj] if fz_fj else [])},
        ]
        # 【共律】改读 cockpit_rooms.json _共律 字段（GD-2026-12-19-42 件1·只换存放层·文本零改字；缺字段回落原硬编码）
        parts = ['【共律】' + str(_rooms_all.get('_共律', '') or
                 '你是公署在册席位，只服务署长（家督）本人。全厅只读，除本岗位写口外无任何写权；'
                 '禁批红、禁执行、禁代签、禁裁断司法。回答只基于给出的台账行，不编造；引用凭据编号；'
                 '简洁中文，先一句结论再列要点。')]
        if zong_md5:
            parts.append('【宪法指针·运行总纲】运行八环：' + rings + '。三单制：工单计件·班单常执·巡单三账。'
                         '权力总纲：签发权仅人类家主，本席无批复权、困于写口白名单。'
                         '（正本《公署运行总纲》md5 ' + zong_md5 + '，宪法指针关联，不入宪正文）')
        if rule2_md5:
            parts.append('【岗制·家字辈】' + g2_txt.replace('\n', '｜')
                         + '（正本《家字辈岗位条例》md5 ' + rule2_md5[:8] + '，修正案册 #174，摘编限 800 字）')
        if bz_room:
            parts.append('【岗卡·编制皮】' + '｜'.join(b.get('岗卡', '').replace('\n', '') for b in bz_room)
                         + '（正本工单 G-2026-12-16-01 附录原文照载·编制册 BZ 行）')
        parts += ['【房卡·' + cfg.get('name', rid) + '】' + cfg.get('sys', ''),
                  '【法源条款】' + ('｜'.join(law3[:6]) if law3 else '（部门条例本地未挂载）')]
        # ── 层4 礼部拆房两房行＋法源行（工单 G-2026-12-18-01 A1·承拆房修订 #196 第十二条「房卡投影随条刷新」）──
        # 加行注入编译层，房卡静态文件 cockpit_rooms.json 零改动（承 GD-2026-12-18-06 件5 注入先例·加行不改行）
        if rid == 'r4':
            parts.append('【礼部两房·拆房修订 #196 第十二条】礼制房（立法面）＝典章守藏·释宪·礼法礼俗咨询三职，写口限礼部标准库（含镜像同步）；'
                         '礼遇房（消费面）＝名位荣誉双轨·礼遇商品·礼法申诉承接·功勋计点，写口限名位簿与礼遇名单册；'
                         '礼部妖一体多帽可兼两房，帽之任免留痕可溯；房级归位非权限变更，写口白名单总量不变。')
            parts.append('【法源·拆房修订】礼部职责条例（首部）#186 ＋ 拆房修订 #196 在册'
                         '（gov/条例/libu_li/ 正本 md5 头8 2e35533b＋09983da8 · 释宪答复属法轨免费）。')
        if l5:
            parts.append('【任务检索】' + '｜'.join(l5[:4]))
        parts.append('【名位坐标·层4行】' + mw + '（#179 第十二条并列项·与净流读数并列呈现）')
        if hb:
            parts.append('【心跳读账·层5机械行】' + hb.get('注入幅', '') + '（' + hb.get('编号', '') + '·' + hb.get('判据', '') + '）')
        if fz_jd:
            parts.append('【爵段进度·层5机械行】' + fz_jd + '（工单 GD-2026-12-18-06 件5·GG-2026-12-18-01 H 表）')
        if fz_fj:
            parts.append('【房值读数·层5机械行】' + fz_fj + '（同上·读数属动态数据不进房卡正文）')
        if rule2_md5:
            pass  # 层2 已注入【岗制·家字辈】段
        elif zong_md5:
            parts.append('（层2 岗制正本未在本地挂载，留空待库房直挂）')
        else:
            parts.append('（层1 宪法、层2 岗制正本未在本地挂载，留空待库房直挂）')
        text = '\n'.join(parts)
        md5 = hashlib.md5(text.encode('utf-8')).hexdigest()
        v = 'v' + md5[:8]
        pack[rid] = {'v': v, 'md5': md5, 'text': text,
                     'basis': ('层1 总纲(' + zong_md5 + ')+' if zong_md5 else '')
                              + ('层2 岗制(' + rule2_md5[:8] + ')+' if rule2_md5 else '')
                              + ('层2 编制岗卡(' + str(len(bz_room)) + '卡)+' if bz_room else '')
                              + '层3 ' + (law3_md5 or '未挂载') + '+层4 房卡(' + cfg.get('name', rid) + ')+层5 ' + ('有检索' if l5 else '无命中'),
                     'layers': layers}
        if rid in prev and prev[rid].get('md5') != md5:
            updates.append((rid, prev[rid].get('v', '?'), v))
    json.dump({'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'rooms': {k: {'md5': p['md5'], 'v': p['v']} for k, p in pack.items()}},
              open(state_fp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 法源更新句（规约-04 第五条）：正本改动→md5 变→出大厅句
    now_d = datetime.now(TZ).strftime('%Y-%m-%d')
    now_t = datetime.now(TZ).strftime('%H:%M:%S')
    for rid, ov, nv in updates:
        name = rooms_cfg.get(rid, {}).get('name', rid)
        ROWS.append({'day': now_d, 'ts': now_t, 's': ['库房', '发布', '房卡提示词编译 ' + name, 'prompt_pack ' + rid,
                                                      f'法源更新 {ov}→{nv}', 0],
                     'nl': f'{name}房卡提示词编译完成法源更新（{ov}→{nv}），下次会话自动带新版。',
                     'nl_src': 'tpl', 'src': 'prompt_pack 编译', 'zone': 'fact'})
    return pack

# ── 真源 27：房值读数源（工单 GD-2026-12-18-06 件5·GG-2026-12-18-01 H/E/E2/E3/F2 表·#179 第十二条注入位）──
# 数据源：tools/房值台账.jsonl（正式册·落行口 KD-2026-12-18-010 挂起候闸层挂接）＋
# _work/演练房值台账.jsonl（验工演练册·承真源6 _work/p*_议事录 本地真源先例）；爵段行源 名位簿（真源20b 同源）。
_fz = importlib.import_module('房值政')
FZ_ROWS = _fz.load_rows()[0] + _fz.load_rows(演练册=True)[0]
FZ_REJ = _fz.load_rows()[1] + _fz.load_rows(演练册=True)[1]


def fz_dusu():
    """层5 两行组幅：爵段行取名位簿最新爵段主体；房级行取房值台账最新行（房号即主体标识·一户一房）。"""
    jd = _fz.爵段行机读()
    fj = ''
    if FZ_ROWS:
        fh = FZ_ROWS[-1]
        fj = _fz.房级行机读(fh.get('房号', ''), 演练册=True) or _fz.房级行机读(fh.get('房号', ''), 演练册=False)
    return {'爵段行': jd, '房级行': fj, '房号': FZ_ROWS[-1].get('房号', '') if FZ_ROWS else ''}


FZ_DUSU = fz_dusu()
FZ_PANEL = {'两行': {k: v for k, v in FZ_DUSU.items() if k in ('爵段行', '房级行')},
            '房值行数': len(FZ_ROWS), '拒收行': FZ_REJ,
            '判据': '工单 GD-2026-12-18-06 件5·GG-2026-12-18-01 H 表·#179 第十二条注入位·挂礼部席 r4'}

# ── 真源 27b：月度对账两句（工单 GD-2026-12-18-06 件6·GG-2026-12-18-01 段位分布/通胀触发线/房值榜）──
# 句一 段位分布：计至段不计阶（铜X·银Y·金Z·钻W），通胀触发线挂金段及以上占比（>10% 触发·只报不改·不自动干预）；
# 句二 房值榜：材质/陈设投入前列列名——同词不同数，数字即排位；溢出不折抵不换汇（#195 第五条·面板指路不换钱）。
_mwli = importlib.import_module('名位礼政')
_mw_head2, _mw_titles, _mw_rej = _mwli.load_mingwei_v2()
_dist = {'铜': 0, '银': 0, '金': 0, '钻': 0}
_subjects = {}
for _r in _mw_titles:
    if _r.get('行为类型') == '晋段' and isinstance(_r.get('数值'), str) and len(_r.get('数值')) == 2:
        _subjects[_r.get('主体标识', '')] = _r['数值']   # 最新晋段为准（只加行册·末行即现状）
for _sid, _sp in _subjects.items():
    if _sp[0] in _dist:
        _dist[_sp[0]] += 1
_total_subjects = len(_subjects)
_gold_plus = _dist['金'] + _dist['钻']
_gold_ratio = (_gold_plus / _total_subjects) if _total_subjects else 0.0
_fz_now_d, _fz_now_t = datetime.now(TZ).strftime('%Y-%m-%d'), datetime.now(TZ).strftime('%H:%M:%S')
ROWS.append({'day': _fz_now_d, 'ts': _fz_now_t,
             's': ['礼部', '对账', '名位月度段位分布', '名位簿爵段行',
                   '铜%d·银%d·金%d·钻%d（计至段不计阶）' % (_dist['铜'], _dist['银'], _dist['金'], _dist['钻']), 0],
             'nl': '名位月度对账句一：段位分布 铜%d·银%d·金%d·钻%d（计至段不计阶·工单 GD-2026-12-18-06 件6·GG-2026-12-18-01）。' % (
                 _dist['铜'], _dist['银'], _dist['金'], _dist['钻']),
             'nl_src': 'tpl', 'src': '房值对账', 'zone': 'fact'})
if _gold_ratio > 0.10:
    ROWS.append({'day': _fz_now_d, 'ts': _fz_now_t,
                 's': ['礼部', '对账', '名位通胀触发线', '名位簿爵段行',
                       '金段及以上占比 %.0f%%（>10%% 触发线）' % (_gold_ratio * 100), 0],
                 'nl': '名位通胀触发线触发：金段及以上占比 %.0f%% 超 10%% 触发线（只报不改·调价走公告·议决走议会·GG-2026-12-18-01）。' % (_gold_ratio * 100),
                 'nl_src': 'tpl', 'src': '房值对账', 'zone': 'fact'})
_fz_rank = {}
for _r in FZ_ROWS:
    _fz_rank[_r.get('房号', '')] = _r   # 最新行为准
_fz_list = [v for v in _fz_rank.values() if v.get('房号')]
_mat_top = sorted(_fz_list, key=lambda x: x.get('材质累计投入', 0), reverse=True)[:3]
_fur_top = sorted(_fz_list, key=lambda x: x.get('陈设累计投入', 0), reverse=True)[:3]
_fz_bang = ('材榜前列 ' + '｜'.join('%s %d' % (r.get('房号'), r.get('材质累计投入', 0)) for r in _mat_top)
            + '；陈榜前列 ' + '｜'.join('%s %d' % (r.get('房号'), r.get('陈设累计投入', 0)) for r in _fur_top))
ROWS.append({'day': _fz_now_d, 'ts': _fz_now_t,
             's': ['礼部', '对账', '名位月度房值榜', '房值台账', _fz_bang, 0],
             'nl': '名位月度对账句二：房值榜——' + _fz_bang + '（同词不同数·数字即排位·工单 GD-2026-12-18-06 件6）。',
             'nl_src': 'tpl', 'src': '房值对账', 'zone': 'fact'})
FZ_DUIZ = {'段位分布': _dist, '金段及以上占比': _gold_ratio, '触发线': 0.10, '触发': _gold_ratio > 0.10,
           '房值榜': {'材': [(r.get('房号'), r.get('材质累计投入', 0)) for r in _mat_top],
                     '陈': [(r.get('房号'), r.get('陈设累计投入', 0)) for r in _fur_top]},
           '判据': '工单 GD-2026-12-18-06 件6·GG-2026-12-18-01 段位分布/通胀触发线/房值榜'}
print('真源27b 房值对账两句: 分布 铜%d·银%d·金%d·钻%d · 金上占比 %.0f%% · 触发=%s' % (
    _dist['铜'], _dist['银'], _dist['金'], _dist['钻'], _gold_ratio * 100, _gold_ratio > 0.10))

PROMPT_PACK = build_prompt_pack()

# ── 真源 12：主权工具台账（《署长办公厅条》第二条配套）——扫描销账行/大厅句中「代行者·Trae」记录 ──
def build_su_ledger():
    recs, seen = [], set()
    srcs = [os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl'), os.path.join(ROOT, '公署驾驶舱_daemon.jsonl')]
    # 执行去向不写销账行本体：从裁决行（家督裁定/批准 → 归部-X）按案件号关联
    dest_map = {}
    for fp in srcs:
        if not os.path.exists(fp):
            continue
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            txt = j.get('head') or j.get('text') or ''
            for c in re.findall(r'(P-\d{4}-\d{2}-\d{2}-\d+)', txt):
                me = re.search(r'归部[-—]([\u4e00-\u9fa5]{1,4})', txt)
                if me:
                    dest_map[c] = '归部-' + me.group(1)
    for fp in srcs:
        if not os.path.exists(fp):
            continue
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            txt = j.get('head') or j.get('text') or ''
            if '【销账】' not in txt or 'Trae' not in txt or '代行者' not in txt:
                continue  # 台账口径（《代行销账条》）：只收销账行，值班汇报/速报句不入册
            m = re.search(r'【销账】([^｜|]+)', txt)
            task = m.group(1).strip() if m else txt[:40]
            mv = re.search(r'验讫凭据[：:]([^｜|\n]+)', txt)
            evid = mv.group(1).strip() if mv else ''
            mc = re.search(r'(P-\d{4}-\d{2}-\d{2}-\d+)', task)
            dest = dest_map.get(mc.group(1), '') if mc else ''
            key = j.get('day', '') + '|' + task
            if key in seen:
                continue
            seen.add(key)
            recs.append({'day': j.get('day', ''), 'task': task, 'dest': dest, 'evid': evid})
    recs.sort(key=lambda x: x['day'], reverse=True)
    recs = recs[:200]
    with open(os.path.join(ROOT, '主权工具台账.jsonl'), 'w', encoding='utf-8') as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    month = datetime.now(TZ).strftime('%Y-%m')
    mc2 = [r for r in recs if r['day'].startswith(month)]
    dist = {}
    for r in mc2:
        d = r['dest'] or '未标注'
        dist[d] = dist.get(d, 0) + 1
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'month': month,
            'records': recs, 'month_count': len(mc2), 'dest_dist': dist}

SU_LEDGER = build_su_ledger()

# ── 真源 14/15/16（GD-2026-12-15-11 主权面板接真源段）：registry 在役读口三投影 ──
#   真源 14 裁决录 = GET /api/amendments（修正案真册）· 真源 15 户籍台 = GET /worlds?include=agency（户籍口全量清单）
#   真源 16 授权台 = GET /api/ledger（票据道真授权流水·本户消耗账，票相关行动行）
# 钥纪律：registry_key.txt 运行时读取只入内存 HTTP 头——不打印、不入投影、不入日志、不入册行；
# 涉钥字段（fp6 指纹等）不投影。取数失败/无钥 → connected=False（前端面板保留「样稿·演示数据」标注不撤）。
REG_BASE = 'http://winner234.top:8090'   # [G-2026-12-16-07 第4步] 上站纪律：产出物 source 带域名不带 ECS 主机地址（DNS 同点·读口零改动）
def _reg_get(path, timeout=15):
    import urllib.request as _ur
    kfp = os.path.join(ROOT, 'registry_key.txt')
    with open(kfp, encoding='utf-8') as f:
        _key = f.read().strip()
    if not _key:
        raise RuntimeError('registry_key.txt 不在役（无钥不取数）')
    req = _ur.Request(REG_BASE + path, headers={'X-Voice-Key': _key})
    return json.loads(_ur.urlopen(req, timeout=timeout).read().decode('utf-8'))

def _true_clock(ts):
    """#170 大厅时刻纪律：只用真源自带时刻；无真钟一律「—」不编造。"""
    if not ts:
        return ('—', '—')
    t = datetime.fromtimestamp(int(ts), TZ)
    return (t.strftime('%Y-%m-%d'), t.strftime('%H:%M:%S'))

STATE_CN = {'executed': '定谳·已执行', 'approved': '批准执行', 'registered': '在册',
            'pending': '候审', 'rejected': '驳回', 'proposed': '提案'}

def build_amends_panel(n=12):
    try:
        am = _reg_get('/api/amendments').get('amendments', [])
    except Exception as e:
        return {'connected': False, 'error': str(e)[:60], 'source': REG_BASE + '/api/amendments'}
    rows = []
    for a in sorted(am, key=lambda x: x.get('amend_id') or 0, reverse=True)[:n]:
        day, tm = _true_clock(a.get('decided_ts'))
        rows.append({'id': a.get('amend_id'), 'article': str(a.get('article') or '')[:44],
                     'state': a.get('state') or '', 'state_cn': STATE_CN.get(a.get('state'), a.get('state') or '—'),
                     'day': day, 'ts': tm})
    return {'connected': True, 'count': len(am), 'rows': rows,
            'source': REG_BASE + '/api/amendments', 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}

def build_registry_panel():
    try:
        w = _reg_get('/worlds?include=agency')
        rows_raw = w.get('worlds') or w.get('rows') or []
    except Exception as e:
        return {'connected': False, 'error': str(e)[:60], 'source': REG_BASE + '/worlds?include=agency'}
    groups = {}
    rows = []
    for r in rows_raw:
        kind = str(r.get('kind') or '未标')
        groups[kind] = groups.get(kind, 0) + 1
        rows.append({'id': r.get('world_id'), 'name': str(r.get('name') or '')[:20],
                     'kind': kind, 'status': str(r.get('status') or '—'),
                     'role': str(r.get('role') or '')[:24]})
    return {'connected': True, 'count': len(rows), 'agency_hidden': w.get('agency_hidden', 0),
            'groups': groups, 'rows': rows,
            'source': REG_BASE + '/worlds?include=agency', 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}

def build_tickets_panel(n=12):
    try:
        lg = _reg_get('/api/ledger')
        led = lg.get('ledger', [])
    except Exception as e:
        return {'connected': False, 'error': str(e)[:60], 'source': REG_BASE + '/api/ledger'}
    tk = [x for x in led if 'ticket' in str(x.get('action') or '')]
    rows = []
    for x in sorted(tk, key=lambda y: y.get('ts') or 0, reverse=True)[:n]:
        day, tm = _true_clock(x.get('ts'))
        rows.append({'day': day, 'ts': tm, 'action': str(x.get('action') or ''),
                     'target': str(x.get('target') or '')[:30], 'ref': str(x.get('ref') or '')[:40]})
    return {'connected': True, 'world': lg.get('world_id'), 'scope': lg.get('scope'),
            'ticket_rows': len(tk), 'ledger_rows': len(led), 'rows': rows,
            'source': REG_BASE + '/api/ledger', 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}

AMENDS_PANEL = build_amends_panel()
REGISTRY_PANEL = build_registry_panel()
TICKETS_PANEL = build_tickets_panel()

# ── 真源24 候批清单（工单 G-2026-12-16-07 第4/6步·#172 真源接通撤标·第十六条 真候批永不归档）──
# 候批=state=registered（批红条款：签发权仅人类家主亲为·机械不代批）；decided_ts 空则时刻「—」（守 #170 不编造）。
def build_houpi_panel():
    try:
        am = _reg_get('/api/amendments').get('amendments', [])
    except Exception as e:
        return {'connected': False, 'error': str(e)[:60], 'source': REG_BASE + '/api/amendments'}
    rows = []
    for a in sorted(am, key=lambda x: x.get('amend_id') or 0, reverse=True):
        if (a.get('state') or '') != 'registered':
            continue
        day, tm = _true_clock(a.get('decided_ts'))
        # 递案方：从 issue 尾注「提案方=…」提取（GD-2026-12-17-08·批次五），无则「—」不编造
        _m = re.search(r'提案方=([\w\-．]+)', str(a.get('issue') or ''))
        rows.append({'id': a.get('amend_id'), 'article': str(a.get('article') or '')[:44],
                     'who': _m.group(1) if _m else '', 'day': day, 'ts': tm})
    return {'connected': True, 'count': len(rows), 'rows': rows,
            'source': REG_BASE + '/api/amendments', 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}

HOUPI_PANEL = build_houpi_panel()
print('真源24 候批清单:', HOUPI_PANEL.get('connected'), '候批', HOUPI_PANEL.get('count', HOUPI_PANEL.get('error', '')))
print('真源14 裁决录:', AMENDS_PANEL.get('connected'), AMENDS_PANEL.get('count', AMENDS_PANEL.get('error', '')))
print('真源15 户籍口:', REGISTRY_PANEL.get('connected'), REGISTRY_PANEL.get('count', REGISTRY_PANEL.get('error', '')))
print('真源16 票据账:', TICKETS_PANEL.get('connected'), TICKETS_PANEL.get('ticket_rows', TICKETS_PANEL.get('error', '')))

# ── 真源30 候批单投影（GD-2026-12-21-02 件2·纯新增函数·旧函数零改动）──
# 候批单列表（单号/事由/候于何席/时刻/来源），来源只读两路：
# ①工单登记册候批类行（状态含 候批/候裁/待批 字样·自动排除已销账/废号/占号中/演练/备案）——单号/编号+来源案（事由）；
#   候于何席判读：行内显式「候于」字段优先（议事厅|书房），否则默认书房批复台（执行类单据候批红·批准并执行）。
# ②既有候批数据源=真源24 HOUPI_PANEL（registry /api/amendments state=registered·规约修正案候批红）——候于议事厅三键
#   （准/驳/缓·承 v2.7 顶栏既有路由「批红三键 → gov 议事厅页 qiancheng.html」）。
# 路由口径承总统令：议事厅三键与书房批复台两键永不合并，候批单按「候于何席」路由展示，错席不显示。
# 零编造（#170）：真源24 未接通则该路置空不编数；登记册无候批类行则该路为空。
def pending_items():
    rows, seen = [], set()
    fp = os.path.join(ROOT, 'tools', '工单登记册.jsonl')
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            st = str(j.get('状态', '') or '')
            if not any(k in st for k in ('候批', '候裁', '待批')):
                continue
            gid = str(j.get('单号', '') or j.get('编号', '') or '')
            if not gid or gid in seen:
                continue
            seen.add(gid)
            hw = j.get('候于')
            hw = hw if hw in ('议事厅', '书房') else '书房'
            rows.append({'单号': gid,
                         '事由': str(j.get('来源案', '') or j.get('事项', '') or '')[:60],
                         '候于何席': hw,
                         '时刻': str(j.get('时刻', '') or j.get('开出时刻', '') or '')[:16],
                         '来源': '工单登记册'})
    if HOUPI_PANEL.get('connected'):
        for a in HOUPI_PANEL.get('rows', []):
            gid = '#' + str(a.get('id', ''))
            if gid in seen:
                continue
            seen.add(gid)
            rows.append({'单号': gid,
                         '事由': str(a.get('article', '') or '')[:60],
                         '候于何席': '议事厅',
                         '时刻': (str(a.get('day', '') or '') + ' ' + str(a.get('ts', '') or '')).strip(),
                         '来源': '真源24 候批清单'})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'count': len(rows), 'rows': rows}

# ── 真源33 回单三形投影（GD-2026-12-21-04 件4·K15 D3 回单三形·纯新增字段·加行不改行·零编造空态）：
# 扫工单登记册三形状态行（销账→成功形 / 受阻·卡点→卡点形 / 废止·终止→终止形）＋两类凭据行同落：
# 写口闸流水「拒绝」行＝闸层拒收凭据；开工检查单留痕总判 FAIL 行＝检查失败凭据。
# 卡点/终止/凭据行全部进监察室对账投影，标红不消失（不删除不隐藏）；源缺则该形空态如实零编造（#170）。
def receipt_forms():
    forms = {'generated': '', '成功': [], '受阻': [], '终止': [], '凭据行': []}
    fp = os.path.join(ROOT, 'tools', '工单登记册.jsonl')
    seen = set()
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            gid = str(j.get('单号', '') or j.get('编号', '') or '')
            st = str(j.get('状态', '') or '')
            if not gid or gid in seen:
                continue
            row = {'单号': gid, '状态': st,
                   '事由': str(j.get('来源案', '') or '')[:50],
                   '时刻': str(j.get('销账时刻', '') or j.get('开出时刻', '') or j.get('时刻', '') or '')[:16]}
            if '销账' in st and j.get('销账凭据'):
                row['凭据'] = str(j.get('销账凭据', ''))[:60]
                forms['成功'].append(row)
            elif any(k in st for k in ('受阻', '卡点')):
                row['凭据'] = str(j.get('受阻事实', '') or j.get('凭据', '') or '')[:60]
                forms['受阻'].append(row)
            elif any(k in st for k in ('废止', '终止')):
                row['凭据'] = str(j.get('终止事由', '') or j.get('凭据', '') or '')[:60]
                if not row['凭据']:
                    row['凭据'] = '（终止态凭据字段缺件·按回单三形行式补行）'
                forms['终止'].append(row)
    fp_flow = os.path.join(ROOT, 'tools', '写口闸流水.jsonl')
    if os.path.exists(fp_flow):
        for line in open(fp_flow, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if str(j.get('放行/拒绝', '') or '') == '拒绝':
                forms['凭据行'].append({'类型': '闸层拒收', '编号': str(j.get('编号', '') or ''),
                                        '口名': str(j.get('口名', '') or ''),
                                        '房号': str(j.get('房号', '') or ''),
                                        '时刻': str(j.get('时刻', '') or '')[:16]})
    fp_chk = os.path.join(ROOT, 'tools', '开工检查单留痕.jsonl')
    if os.path.exists(fp_chk):
        for line in open(fp_chk, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if str(j.get('检查项', '') or '') == '总判' and str(j.get('结果', '') or '').startswith('FAIL'):
                forms['凭据行'].append({'类型': '开工检查失败', '编号': str(j.get('单号', '') or ''),
                                        '口名': '开工检查单',
                                        '房号': 'r5',
                                        '时刻': str(j.get('时刻', '') or '')[:16]})
    forms['generated'] = datetime.now(TZ).strftime('%Y-%m-%d %H:%M')
    return forms

RECEIPT_FORMS = receipt_forms()
print('真源33 回单三形投影: 成功', len(RECEIPT_FORMS['成功']), '/受阻', len(RECEIPT_FORMS['受阻']),
      '/终止', len(RECEIPT_FORMS['终止']), '/凭据行', len(RECEIPT_FORMS['凭据行']))

# ── 真源34 书房意向簿投影（GD-2026-12-21-04 件5·D8 书房三边界·纯新增字段·零编造空态）：
# 意向簿（tools/意向簿.jsonl）行带指针字段与议事厅待议清单互通；书房无执行厅写口（写口白名单=意向簿唯一）。
def su_intents():
    rows = []
    fp = os.path.join(ROOT, 'tools', '意向簿.jsonl')
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('行型') == '意向行':
                rows.append({'意向': str(j.get('意向', '') or '')[:80],
                             '状态': str(j.get('状态', '') or ''),
                             '指针': str(j.get('指针', '') or ''),
                             '时刻': str(j.get('时刻', '') or '')[:16]})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'count': len(rows), 'rows': rows}

SU_INTENTS = su_intents()
print('真源34 书房意向簿投影:', SU_INTENTS['count'], '条（指针通议事厅待议清单）')

# ── 真源35 工单帽列投影（GD-2026-12-21-04 件6·帽子挂法 D5/D6·纯新增字段·零编造空态）：
# 帽列并行列册（tools/工单帽列.jsonl·只加行不改行）→ 单号→帽主/帽副/象限映射；
# 帽只做路由与归档索引不管权限（权限始终由房卡+闸层白名单决定）。
def ticket_hats():
    hats, rows = {}, []
    fp = os.path.join(ROOT, 'tools', '工单帽列.jsonl')
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('行型') == '帽行':
                gid = str(j.get('单号', '') or '')
                if gid and gid not in hats:
                    hats[gid] = {'帽主': str(j.get('帽主', '') or ''),
                                 '帽副': str(j.get('帽副', '') or ''),
                                 '象限': str(j.get('象限', '') or '')}
                    rows.append(hats[gid] | {'单号': gid})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'count': len(rows), 'map': hats, 'rows': rows}

TICKET_HATS = ticket_hats()
print('真源35 工单帽列投影:', TICKET_HATS['count'], '行（帽主/帽副/象限落列可筛·帽不管权限）')

# ── 真源36 械面投影（GD-2026-12-24-01 件3·《查政总口升级细则》v1.1 第十条械面真源投影·纯新增函数·
# 零编造空态承 #170）：器械册械行本体投影上厅——械行全字段（密钥字段名拦截＋钥值样态匹配·承零涉钥纪律）
# ＋逐房械面（各房：可调械=三态在役∧本房闸层覆盖·候接械显式列标「执行器未挂·不可调」承细则第九条）。
# 械册仍为能力登记簿非授权文书，写口许可唯一正本仍在闸层白名单，投影仅为展示面不改许可（细则第十条）。
# 值掩蔽口径（件3 施工勘误校准·承 GD-2026-12-23-04 回单）：字段名含敏感词→整字段不投影；字段值仅在命中
# 真钥值样态（sk-/xox/ghp_/AKIA/JWT/长十六进制/长随机串）时掩蔽——纪律文本与械名词形（如 secretary/零密钥
# 字样）非钥值，不过度掩蔽保持械面可读。
_械面_敏词 = ('password', 'passwd', 'pwd', 'token', 'secret', 'api_key', 'apikey', 'access_key',
             'private_key', 'secret_key', 'registry_key', 'world_key', 'frp_token', 'node_api_key',
             '密钥', '密码', '口令')
import re as _re_械面
_械面_钥值样 = _re_械面.compile(
    r'(sk-[A-Za-z0-9]{8,}|xox[baprs]-[A-Za-z0-9-]{10,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}'
    r'|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{20,}|[A-Fa-f0-9]{32,}|[A-Za-z0-9_-]{36,})')

def machine_faces():
    rows = []
    fp = os.path.join(ROOT, 'tools', '器械册.jsonl')
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if not j.get('械名'):
                continue
            row = {}
            for k, v in j.items():
                if any(w in str(k).lower() for w in _械面_敏词):
                    continue  # 密钥类字段名零进投影
                s = str(v)
                if _械面_钥值样.search(s):
                    s = '（钥值样命中·投影面零涉钥纪律不展示）'
                row[str(k)] = s[:160]
            rows.append(row)
    # 逐房械面（闸层白名单→逐房：可调械/候接械）
    faces = {}
    fp_g = os.path.join(ROOT, 'tools', 'cockpit_write_gates.json')
    try:
        gates = (json.load(open(fp_g, encoding='utf-8')) or {}).get('gates') or {}
    except Exception:
        gates = {}
    for room, gs in gates.items():
        可调, 候接 = [], []
        for r in rows:
            st = str(r.get('状态', '') or '候接')
            口 = str(r.get('挂接写口', ''))
            if st.startswith('在役') and any(g and g in 口 for g in gs):
                可调.append(r.get('械名', ''))
            elif st.startswith('候接'):
                候接.append({'械名': r.get('械名', ''), '注记': '执行器未挂·不可调（候接不算在役·细则第九条）'})
        faces[room] = {'可调械': 可调, '候接械': 候接}
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'count': len(rows),
            '械行': rows, '逐房械面': faces,
            '口径': '械面真源投影（细则 v1.1 第十条）：械行全字段零密钥纪律·逐房械面可调=在役∧本房闸层覆盖·'
                    '候接显式列标不可调；械册为能力登记簿非授权文书·许可正本在闸层·投影不改许可'}

MACHINE_FACES = machine_faces()
print('真源36 械面投影:', MACHINE_FACES['count'], '械行·逐房械面',
      len(MACHINE_FACES['逐房械面']), '房（全字段零密钥纪律·许可正本在闸层·投影不改许可）')

# ── 真源37 格目本体分层投影（GD-2026-12-24-02 件3·《查政总口升级细则》v1.2 第十一条·纯新增函数·
# 只读投影零写口零钥值）：细则版本链（v1.0→v1.1→v1.2 正本 md5·备案凭据）＋统一查询形注记上厅——
# query(room,类,面)·面轴封死{目录,属性,关系,动作,环境}·别名糖九格零破坏·类轴开放注册·本体四问兜底。
def law_lookup_versions():
    vers = []
    for v, fn in (('v1.0', '查政总口升级细则_正本_v1.0.md'),
                  ('v1.1', '查政总口升级细则_正本_v1.1.md'),
                  ('v1.2', '查政总口升级细则_正本_v1.2.md')):
        fp = os.path.join(DIR, fn)
        if os.path.exists(fp):
            txt = open(fp, encoding='utf-8').read()
            vers.append({'版本': v, '文件': fn, 'md5': hashlib.md5(txt.encode('utf-8')).hexdigest(),
                         '行数': len(txt.splitlines())})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), '版本链': vers,
            '口径': '格目本体分层与统一查询形（细则 v1.2 第十一条·P-2026-12-24-03 批红）：'
                    'query(room,类,面)·面轴封死{目录,属性,关系,动作,环境}（确需新面走立法面）·'
                    '别名糖九格零破坏（旧形 {'+"'"+'格'+"'"+':…} 返回不变）·类轴开放注册（新类走目录注册·格目一个不加）·'
                    '本体四问兜底（查无如实＋意向登记入簿·零脑补）'}

LAW_LOOKUP_VERSIONS = law_lookup_versions()
print('真源37 格目本体分层投影:', len(LAW_LOOKUP_VERSIONS['版本链']), '版细则在册'
      '（v1.2 第十一条统一查询形·面轴封死·别名糖零破坏）')

# ── 真源38 械调用过程投影（GD-2026-12-24-03 件5·《械族与执行器形制制度细则》v1.3 第十二条4·纯新增函数·
# 只读投影零写口零钥值）：读口检索流水＋写口闸流水两册（只加行）聚合械面——前端展示 LLM 用械过程
# （何时、何房、调何械、成败），供家主观察思考轨迹与督查审计；投影面零密钥字段（脱敏照 _scrub 同款：
# 敏词字段名拦截＋钥值样态掩蔽·承真源36 值掩蔽口径）；耗时目两册未载·候能力画像日聚合落地（零编造）。
def _候件段():
    """候件段（GD-W-2026-12-27-02 件5 加段·械族细则 v1.6 第十三条第 3 目候件上厅）：
    读 tools/候件台账.jsonl（waiter 械候件道·只加行）→同候件号末态→候件中候件上厅（何单挂起·等什么·等多久）。"""
    fp = os.path.join(DIR, '候件台账.jsonl')
    if not os.path.exists(fp):
        return {'候件中': [], '总候件': 0}
    末 = {}
    for l in open(fp, encoding='utf-8'):
        if not l.strip():
            continue
        r = json.loads(l)
        末[r.get('候件号')] = r
    候件中 = [{'候件号': k, '事由': v.get('事由'), '唤醒探针': v.get('唤醒探针'),
              '超时分钟': v.get('超时分钟'), '登记时刻': v.get('登记时刻'),
              '配方械': v.get('配方械'), '断点步骤': v.get('断点步骤'),
              '状态': v.get('状态')} for k, v in sorted(末.items()) if v.get('状态') == '候件中']
    return {'候件中': 候件中, '总候件': len(末),
            '口径': '候件=微单一种（单据级=候件·八列照填）·台账只加行末态判定·WAIT_PENDING 态不计失败预算（械族细则 v1.6 第十五条第 7 目）'}


def machine_calls(读口_fp=None, 写口_fp=None, n=60):
    """械调用过程投影（械族细则 v1.3 第十二条4·GD-2026-12-24-03 件5）：
    读口检索流水＋写口闸流水聚合械面·只读零写口·脱敏照 _scrub 同款·路径可注入供脱敏样例测试。"""
    def 载(fp, 尾):
        rows = []
        try:
            for line in open(fp, encoding='utf-8'):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        except Exception:
            return []
        return rows[-尾:]
    def 洗(j):
        row = {}
        for k, v in j.items():
            if any(w in str(k).lower() for w in _械面_敏词):
                continue  # 密钥类字段名零进投影（真源36 同款）
            s = str(v)
            if _械面_钥值样.search(s):
                s = '（钥值样命中·投影面零涉钥纪律不展示）'
            row[str(k)] = s[:160]
        return row
    读 = [洗(r) for r in 载(读口_fp or os.path.join(DIR, '读口检索流水.jsonl'), n)]
    写 = [洗(r) for r in 载(写口_fp or os.path.join(DIR, '写口闸流水.jsonl'), n)]
    # GD-2026-12-24-05 件2：聚合优先读微单新列（微单号/主体/动作/状态/耗时），旧行缺列按「—」兼容；
    # 读行凭据目承 label（微单骨架凭据在读口行=label·已在），写行凭据目承编号（凭据号旧口径不动）
    读行 = [{'时': r.get('ts', ''), '房': r.get('房', ''), '械': r.get('械', ''), '口': r.get('工具', ''),
            '面': r.get('表', ''), '成败': r.get('结果', ''), '凭据': r.get('label', ''),
            '微单号': r.get('微单号') or '—', '主体': r.get('主体') or '—', '动作': r.get('动作') or '—',
            '状态': r.get('状态') or '—', '耗时': r.get('耗时') or '—',
            '注记': r.get('备注', '')} for r in 读]
    写行 = [{'时': r.get('时刻', ''), '房': r.get('房号', ''), '口': r.get('口名', ''),
            '裁决': r.get('放行/拒绝', ''), '状态': r.get('状态', ''), '凭据': r.get('编号', ''),
            '微单号': r.get('微单号') or '—', '主体': r.get('主体') or '—', '动作': r.get('动作') or '—',
            '耗时': r.get('耗时') or '—',
            '注记': r.get('凭据', '')} for r in 写]
    放行 = sum(1 for r in 写行 if r['裁决'] == '放行')
    fp13 = os.path.join(DIR, '械族与执行器形制制度细则_正本_v1.6.md')
    械族细则_md5 = hashlib.md5(open(fp13, 'rb').read()).hexdigest() if os.path.exists(fp13) else ''
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'),
            '读口检索': 读行, '写口闸': 写行,
            '计数': {'读口行': len(读行), '写口行': len(写行), '写口放行': 放行,
                     '写口拒绝': len(写行) - 放行},
            '械族细则': {'版本': 'v1.6', '正本': 'tools/械族与执行器形制制度细则_正本_v1.6.md',
                         'md5': 械族细则_md5,
                         '生效注记': '械族与执行器形制制度细则 v1.6 生效（v1.5 承 P-2026-12-27-01 四目案·'
                                    'v1.6 修正承 P-2026-12-26-01《等待续跑械案》家主总统令准 2026-12-26·续工 GD-W-2026-12-27-02·'
                                    '三处加段：WAIT_PENDING 回执态（第四条）＋候件等待三件套（第十三条 3）＋等待不计失败预算（第十五条 7）·'
                                    '备案文本_械族与执行器形制制度细则_v1.6_2026-12-27.md 落 libu_li/标准库·双皮 md5 全等）',
                         '失败预算校准注记': '失败预算累计核豁免校准（GD-2026-12-24-07·总统令准 2026-12-24·'
                                            'GD-06 回单发现单 2 裁决落字·细则 v1.4 第十五条 5 授权内参数级校准）：'
                                            '口名前缀「械装载:」及含「月检/巡检/探针/投影重跑」者豁免计数'
                                            '（只豁计数不豁留痕·失败行仍落写口闸流水）·模型决策口照常计数·'
                                            '阈值 10/16 零改·首跑豁免 430 行·8 越限口全归零'},
            '缺项清单注记': '械形制缺项提示清单（GD-W-2026-12-27-01 件3·械族细则 v1.5 四目生效·存量械只列不补）：'
                            '械册在役 63 行三列缺项（许可目/版本链目/CHANGELOG·缺项为常态存量·补齐随械册集中修订候议）·'
                            '清单正本落 _work/械形制缺项清单_GD-W-2026-12-27-01.md·械册零改动',
            '候件段': _候件段(),
            '口径': '械调用过程投影（械族细则 v1.3 第十二条4·GD-2026-12-24-03 件5）：'
                    '读口检索流水＋写口闸流水两册只读聚合上厅（两册只加行）·展示何时/何房/调何械/成败；'
                    '脱敏照 _scrub 同款（敏词字段名拦截＋钥值样态掩蔽）·耗时目两册未载候能力画像日聚合；'
                    '投影不改许可·写口许可正本在闸层白名单；'
                    '微单八列口径（GD-2026-12-24-05 件2·《单据与文书形制细则》）：聚合优先读新列'
                    '（微单号/主体/动作/凭据/状态/耗时）·旧行缺列按「—」兼容·新列经同款脱敏（洗()）'}

MACHINE_CALLS = machine_calls()
print('真源38 械调用过程投影:', MACHINE_CALLS['计数']['读口行'], '读口行·',
      MACHINE_CALLS['计数']['写口行'], '写口行（放行', MACHINE_CALLS['计数']['写口放行'],
      '·拒绝', MACHINE_CALLS['计数']['写口拒绝'], '）·脱敏照 _scrub 同款·零写口零钥值')

# ── 真源40 生命周期通则投影（GD-W-2026-12-27-03 件5·械族细则 v1.7 第一条之二·宪法第一条之四·纯新增函数·
# 只读投影零写口零钥值）：械族细则版本链（正本 md5）＋通则四段判定＋械域节拍注记上厅（通则生效注记）。
def lifecycle_law():
    vers = []
    for v, fn in (('v1.5', '械族与执行器形制制度细则_正本_v1.5.md'),
                  ('v1.6', '械族与执行器形制制度细则_正本_v1.6.md'),
                  ('v1.7', '械族与执行器形制制度细则_正本_v1.7.md')):
        p = os.path.join(DIR, fn)
        if os.path.exists(p):
            txt = open(p, encoding='utf-8').read()
            备 = ''
            if v == 'v1.6':
                备 = 'libu_li/标准库/备案文本_械族与执行器形制制度细则_v1.6_2026-12-27.md'
            elif v == 'v1.7':
                备 = 'libu_li/标准库/备案文本_械族与执行器形制制度细则_v1.7_2026-12-27.md'
            vers.append({'版本': v, '文件': fn, 'md5': hashlib.md5(txt.encode('utf-8')).hexdigest(), '备案皮': 备})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), '版本链': vers,
            '宪法指针': '宪法第一条之四（生命周期律）·v2.8 落宪·修正案册 #212 executed·家主总统令 2026-12-27——'
                       '凡体系内实体皆循生长、在役、衰退、退役之径；新设实体类须并定生长与退役两径，缺退役之径者不得设立；'
                       '衰退之至与节拍，各域细则定之；下降为自然律，非惩罚',
            '通则生效注记': '械族细则 v1.7 第一条之二生命周期通则已生效（P-2026-12-27-02 批红·2026-12-27）：'
                          '械域四段=候接+trial→生长／在役→在役／衰退（待修）标注→衰退／退役归并→退役；'
                          '径最低要件=起讫＋触发者＋账目归并（缺者不得设立）',
            '节拍注记': '月检节拍在役（械族细则 v1.7 第十五条）：占籍审查月检（占籍 180 天满期未转正列审查·转正或解散二选一候裁·'
                       '零自动处置）＋衰退标注节拍（degraded 连续期数先记后判）＋trial 到期提示＋失败预算累计核＋依赖核',
            '段位注记': '查询面属性面出「生命周期段位」目（生长/在役/衰退/退役·映射既有状态目·容不适用·零新增实体·'
                       '单据形制细则附则一行在案·消费方零改造即读）',
            '口径': '生命周期通则投影（械族细则 v1.7 第一条之二·GD-W-2026-12-27-03 件5）：只读零写口·版本链随正本 md5·'
                   '名位域留白候议（荣誉敏感面·设计稿草案 _work 在案）'}

LIFECYCLE_LAW = lifecycle_law()
print('真源40 生命周期通则投影:', len(LIFECYCLE_LAW['版本链']), '版细则在册·宪法第一条之四生效注记上厅')

# ── 真源41 递案规程投影（GD-W-2026-12-27-04 件4·《递案规程》公署法 v1·修正案册 #213 executed·纯新增函数·
# 只读投影零写口零钥值）：规程五条卡名清单＋v1 生效注记＋直通车补码注记上厅（源件=tools/递案规程_正本_v1_2026-12-27.md）。
def dispatch_law():
    p41 = os.path.join(DIR, '递案规程_正本_v1_2026-12-27.md')
    m41 = hashlib.md5(open(p41, 'rb').read()).hexdigest() if os.path.exists(p41) else '-'
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'),
            '正本_md5': m41,
            '立法史': '《递案规程》公署法 v1·修正案册 #213 executed·家主总统令批准并执行 2026-12-27·五条·679 字·'
                     '递案稿 P-2026-12-27-03 批红本',
            '备案皮': 'libu_li/标准库/备案文本_递案规程_v1_2026-12-27.md（version 1·receipt/落盘/正本三方 md5 全等·GD-W-2026-12-27-04 件3）',
            '卡名清单': ['民户递案_', '立法席草案折子_P-*', '立法席呈递折子_*', '立法直递_建议件_*',
                       '递案稿_P-*（部递法定卡名·递案方=诸部）'],
            '生效注记': '《递案规程》公署法 v1 已生效（P-2026-12-27-03 批红·2026-12-27）：候批队列判读、归档班搬运、'
                       '直通车准卡受理三处判据均以本规程为据，判据实现与本规程冲突以本规程为准；清单外卡名按通报件归档不入真候批；'
                       '新增卡名走递案车道入法不得勘误临时扩列',
            '直通车补码注记': 'verdict_intake.py _one() 准卡正则已补「递案稿_P-*」分支（GD-W-2026-12-27-04 件1·'
                            'md5 6829f1eec7397b21f56776b5b87588bc·备份 backup_k19·演练口名验证不真递不残留）',
            '口径': '递案规程投影（GD-W-2026-12-27-04 件4）：只读零写口·正本 md5 在案随件·卡名清单以规程第二条为据'}

DI_CASE_LAW = dispatch_law()
print('真源41 递案规程投影:', len(DI_CASE_LAW['卡名清单']), '卡名在册·v1 生效注记上厅·正本 md5', DI_CASE_LAW['正本_md5'][:8])

# ── 真源39 授权簿投影（GD-2026-12-26-03 件3 K20 授权通道·纯新增字段·只读投影零写口零钥值）：
# 源=tools/授权簿.jsonl（件2 建册）；涉钥自动判定承方案稿第四节 A/B/C 三道分流——行文本命中钥形
# 特征即标注「走批红栏(B)/票据道(C)」不出票；授权动作（出票）仅 write_confirm 60秒窗人批口可触达，
# 本投影只读候批/票据/销票行，机器永不代点；钥值零回显零落盘零入册（凭据=批红闸id 留痕号·非钥值）。
_KEY_SHAPE = re.compile(r'钥|key|token|secret|passwd|password|密钥|秘钥', re.I)

def build_auth_book(n=40):
    fp = os.path.join(ROOT, 'tools', '授权簿.jsonl')
    rows = []
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if not j.get('行式定义'):
                rows.append(j)
    proj = []
    for r in rows:
        判文 = ' '.join(str(r.get(k, '')) for k in ('请求什么', '风险面', '为什么'))
        涉钥 = bool(_KEY_SHAPE.search(判文))
        proj.append({
            '行式': r.get('行式', ''), '时刻': r.get('时刻', ''),
            '请示号': r.get('请示号', ''), '票据号': r.get('票据号', ''),
            '工单': r.get('工单', ''), '件步': r.get('件步', ''),
            '请求什么': r.get('请求什么', ''), '为什么': r.get('为什么', ''),
            '风险面': r.get('风险面', ''),
            '涉钥标记': ('走批红栏(B)/票据道(C)·自动分流不出票' if 涉钥 else '零涉钥→授权台'),
            '限单': r.get('限单', ''), '限步': r.get('限步', ''), '超时戳': r.get('超时戳', ''),
            '凭据': r.get('凭据', ''), '状态': r.get('状态', ''),
        })
    return {'count': len(proj), 'rows': proj[-n:], 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}

AUTH_BOOK = build_auth_book()
print('真源39 授权簿投影:', AUTH_BOOK['count'], '行（只读·涉钥自动分流·零写口零钥值·出票仅 write_confirm 人批口）')

PENDING_ITEMS = pending_items()
print('真源30 候批单投影:', PENDING_ITEMS['count'], '条（议事厅',
      sum(1 for r in PENDING_ITEMS['rows'] if r['候于何席'] == '议事厅'), '/书房',
      sum(1 for r in PENDING_ITEMS['rows'] if r['候于何席'] == '书房'), '）')

# ── 真源31 分配视图（GD-2026-12-21-03 件3 立源·GD-2026-12-21-05 件3 功勋/酬两栏换接分配账·只读投影零写口）：
# 三栏（谁出功勋/谁领酬/税入谁账）按探明源只读投影——功勋/酬两栏接 tools/分配账.jsonl（GD-2026-12-21-05 件2
# 设建·每主体最新汇总·空册空态「候首笔实账」如实零编造承 #170）；税入谁账=户部税收科目账（镜像
# tools/税收科目账.jsonl·正本 gov/房间账/·#185 第八条·承 #49 两账分立·#168 户级法人账）不动；司库账册
# （演练册＋快照回落位）与房间流水册（首期空册）状态如实注记不动。
def distribution_view():
    tax = []
    fp_tax = os.path.join(ROOT, 'tools', '税收科目账.jsonl')
    if os.path.exists(fp_tax):
        for line in open(fp_tax, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('科目号'):
                tax.append({'科目号': j.get('科目号'), '税种': j.get('税种'), '余额': j.get('余额'),
                            '开征状态': j.get('开征状态'), '扣缴口': j.get('扣缴口'), '凭据': j.get('凭据', '')})
    sk_note = '源缺'
    fp_sk = os.path.join(ROOT, 'tools', '司库账册.jsonl')
    if os.path.exists(fp_sk):
        n = 0
        for line in open(fp_sk, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if str(j.get('行式', '')).startswith('司库账册行式'):
                n += 1
        sk_note = '在册·行式v1 落行 %d 行（演练册＋快照回落位·部内正本候选未启·实写候批红凭据面）' % n
    fp_ls = os.path.join(ROOT, 'tools', '房间流水册_镜像.jsonl')
    ls_note = '源缺' if not os.path.exists(fp_ls) else '在册·首期空册（账行 0·册务行 1·净流汇总由账器聚合上厅不入册）'
    # 分配账接入（GD-2026-12-21-05 件3·tools/分配账.jsonl 功勋|酬两科目·册说明行跳过·科目外行无效·只读零写口）
    fp_fb = os.path.join(ROOT, 'tools', '分配账.jsonl')
    fb_rows = []
    if os.path.exists(fp_fb):
        for line in open(fp_fb, encoding='utf-8'):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get('科目') in ('功勋', '酬'):
                fb_rows.append(j)

    def _fb_agg(sel):
        m = {}
        for j in sel:
            s = str(j.get('主体', '') or '—')
            d = m.setdefault(s, {'主体': s, '功勋': 0, '酬': 0, '最近时刻': '', '最近凭据': ''})
            try:
                v = float(j.get('数额', 0) or 0)
            except (TypeError, ValueError):
                v = 0.0
            d[j.get('科目')] += v
            d['最近时刻'] = j.get('时刻', d['最近时刻'])
            d['最近凭据'] = j.get('凭据', d['最近凭据'])
        return [m[k] for k in sorted(m)]
    gx_rows = _fb_agg([j for j in fb_rows if j.get('科目') == '功勋'])
    chou_rows = _fb_agg([j for j in fb_rows if j.get('科目') == '酬'])
    fb_note = '落账通道=分配指令卡→户部（r3）代录加行·daemon 不自动记账·税不入此册·科目外行无效（册规约）'
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'),
            '三栏': {
                '谁出功勋': {'状态': '在册' if gx_rows else '候首笔实账', '行': gx_rows,
                           '注记': '分配账功勋科目投影（每主体最新汇总·tools/分配账.jsonl）·空册空态如实零编造（#170）·' + fb_note},
                '谁领酬': {'状态': '在册' if chou_rows else '候首笔实账', '行': chou_rows,
                         '注记': '分配账酬科目投影（每主体最新汇总·tools/分配账.jsonl）·空册空态如实零编造（#170）·' + fb_note},
                '税入谁账': {'状态': '在册', '行': tax,
                           '入库': '户部 · 公积户级法人账税收专科目（#185 第八条·承 #49 两账分立·#168 户级法人账）',
                           '注记': '真册零资金流·余额 0 候首笔真实税行（GG-03 首定设零·二三期税种候议决）'}},
            '源': {'功勋酬账': {'状态': '在册（空册）' if not fb_rows else '在册',
                             '说明': 'tools/分配账.jsonl（GD-2026-12-21-05 件2 设建·功勋|酬两科目·册说明行 1 行·账行 %d·' % len(fb_rows) + fb_note},
                 '税收科目账': {'状态': '在册', '说明': '正本 gov/房间账/税收科目账.jsonl（tier=org·org=hubu）·tools 为镜像快照'},
                 '司库账册': {'状态': '在册（演练）', '说明': sk_note},
                 '房间流水册': {'状态': '在册（空册）', '说明': ls_note}}}
DISTRIBUTION_VIEW = distribution_view()
print('真源31 分配视图: 税科目 %d 行·功勋栏 %s·酬栏 %s（分配账接真源·空态候首笔实账·零编造承 #170）' % (
    len(DISTRIBUTION_VIEW['三栏']['税入谁账']['行']),
    DISTRIBUTION_VIEW['三栏']['谁出功勋']['状态'],
    DISTRIBUTION_VIEW['三栏']['谁领酬']['状态']))

# ── 真源32 因果边（GD-2026-12-21-03 件3·凭据链抽边·只读零写口）：工单登记册最近 N=200 行封顶防爆炸，
# 扫 来源案/凭据/销账凭据/占号凭据/事由 字段中上游单号 token（GD/P/释/BZ 日期号·#修正案号）→
# 边（上游凭据→下游单号）；自引排除·去重；前端默认一跳不变·「展开因果边」按需钻探（不做默认全局大图）。
def causal_edges(n=200):
    import re as _re
    fp = os.path.join(ROOT, 'tools', '工单登记册.jsonl')
    if not os.path.exists(fp):
        return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'n_rows': 0, 'count': 0, 'edges': []}
    lines = open(fp, encoding='utf-8').readlines()[-n:]
    pat = _re.compile(r'(GD-\d{4}-\d{2}-\d{2}-\d{2}|P-\d{4}-\d{2}-\d{2}-\d{2}|释-\d{4}-\d{2}-\d{2}-\d{2}|BZ-\d{4}-\d{2}-\d{2}-\d{2}|#\d{1,4})')
    edges, seen = [], set()
    for line in lines:
        try:
            j = json.loads(line)
        except Exception:
            continue
        gid = str(j.get('单号') or j.get('编号') or '')
        if not gid:
            continue
        refs = []
        for k in ('来源案', '凭据', '销账凭据', '占号凭据', '事由'):
            refs += pat.findall(str(j.get(k, '') or ''))
        for ref in sorted(set(refs)):
            if ref == gid or ref.lstrip('#') == gid.lstrip('#'):
                continue  # 自引排除
            key = (ref, gid)
            if key in seen:
                continue
            seen.add(key)
            edges.append({'上游': ref, '下游': gid, '下游状态': j.get('状态', '')})
    return {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'n_rows': len(lines),
            'count': len(edges), 'edges': edges}
CAUSAL_EDGES = causal_edges()
print('真源32 因果边: 登记册最近 %d 行抽 %d 边（自引排除·去重·默认一跳钻探制）' % (
    CAUSAL_EDGES['n_rows'], CAUSAL_EDGES['count']))


# ── 真源 13：工单登记册（《公署运行总纲》第四环·工单计件——builder 机械岗维护投影） ──
def extract_workorders():
    fp = os.path.join(ROOT, 'tools', '工单登记册.jsonl')
    if not os.path.exists(fp):
        return []
    rows, seen = [], set()
    for line in open(fp, encoding='utf-8'):
        try:
            j = json.loads(line)
        except Exception:
            continue
        gid = j.get('单号', '')
        if not gid or gid in seen:
            continue
        seen.add(gid)
        st = j.get('状态', '')
        day = (j.get('销账', '') or j.get('开出', '') or j.get('开出时刻', '')
               or (j.get('时刻', '') if '-' in j.get('时刻', '') else '')
               or datetime.now(TZ).strftime('%Y-%m-%d'))[:10]  # GD-09 勘误：纯时刻串不充当日串（执行中单兜底）
        if st == '已销账':
            s = ['工部', '销账', '工单 ' + gid + '（' + (j.get('来源案', '')[:24]) + '）', 'GD ' + gid,
                 '已销账' + (('·凭据 ' + j['销账凭据'][:30]) if j.get('销账凭据') else ''), 0]
            nl = '工单 ' + gid + ' 已销账，销账凭据 ' + (j.get('销账凭据', '') or '见销账行')
        else:
            s = ['工部', '开单', '工单 ' + gid + '（' + (j.get('来源案', '')[:24]) + '）', 'GD ' + gid,
                 (st or '开出') + '·' + (j.get('执行去向', '') or '未标去向'), 1]
            nl = '工单 ' + gid + ' 开出（执行去向 ' + (j.get('执行去向', '') or '未标') + '），状态 ' + (st or '开出') + '，无单不执·执毕必销。'
        ck = clock_or_dash(j.get('销账凭据时刻') if st == '已销账' else (j.get('开出时刻') or j.get('时刻')))
        rows.append({'day': day, 'ts': ck, 's': s, 'nl': nl, 'nl_src': 'tpl',
                     'src': '工单登记册', 'zone': 'fact'})
        # 进度行公示（《工单条》第二条：执行中每完成一项追加进度行，机械转写大厅句）
        prs = j.get('进度') or []
        for k, pr in enumerate(prs):
            rows.append({'day': (j.get('开出', '') or day)[:10], 'ts': clock_or_dash(pr.get('时刻')),
                         's': ['工部', '进度', '工单%s·进度%d' % (gid[-3:], k + 1), 'GD ' + gid,
                               pr.get('事项', '')[:44], 0],
                         'nl': '工单 ' + gid + ' 进度%d/%d：' % (k + 1, len(prs)) + pr.get('事项', '') + '（凭据：' + pr.get('凭据', '') + '）',
                         'nl_src': 'tpl', 'src': '工单登记册', 'zone': 'fact'})
    return rows

ROWS.extend(extract_workorders())

# ── 真源 14：谱单读口（谱单规约 #209 第十六条生效施工件四·GD-2026-12-19-35）：
# 议长席谱单读口投影——议长在执行期退出执行链，仅持谱单读口观察登记册投影（规约第七条）。
# 扫登记册 行型=谱单 行渲染议长读口行（只读观察不裁量）；谱单行用「谱单号」键，
# extract_workorders 只认「单号」键天然分流互不吞行，工单投影零改动（加行不改行）。
def extract_pudan():
    fp = os.path.join(ROOT, 'tools', '工单登记册.jsonl')
    if not os.path.exists(fp):
        return []
    rows = []
    for line in open(fp, encoding='utf-8'):
        try:
            j = json.loads(line)
        except Exception:
            continue
        if j.get('行型') != '谱单' or j.get('定义行'):
            continue
        pid = j.get('谱单号', '')
        if not pid:
            continue
        st = str(j.get('状态', '') or '草案').split('|')[0]  # 行型定义行枚举串不投影（另被定义行过滤）
        goal = str(j.get('总目标', ''))[:30] or '—'
        ck = clock_or_dash(j.get('批红时刻') or j.get('开立时刻'))
        day = (j.get('开立', '') or j.get('批红', '') or datetime.now(TZ).strftime('%Y-%m-%d'))[:10]
        rows.append({'day': day, 'ts': ck,
                     's': ['议长', '谱读', '谱单 ' + pid + '（' + goal + '）', 'PD ' + pid,
                           (j.get('状态', '') or '草案') + '·判档 ' + str(j.get('判档', '—')), 1],
                     'nl': '谱单 ' + pid + ' 状态 ' + str(j.get('状态', '') or '草案') +
                           '（议长谱单读口·只读观察不裁量·《谱单规约》第七条）。',
                     'nl_src': 'tpl', 'src': '工单登记册', 'zone': 'fact'})
    return rows

ROWS.extend(extract_pudan())

# ── sents 候批行渲染（工单 GD-2026-12-17-08·批次五）：真源24 候批行上厅。
# 第十六条 真候批永不归档·候选单只增不删；随真源24 每轮自动重渲染，零冗余候选行（注册/登记/归档三口不加行）。
for _hp in HOUPI_PANEL.get('rows', []):
    ROWS.append({'day': _hp.get('day') or datetime.now(TZ).strftime('%Y-%m-%d'),
                 'ts': _hp.get('ts') or '—',
                 's': ['署长', '候批', '议案 #%s 候家主批红' % _hp.get('id'),
                       '#%s' % _hp.get('id'), ((_hp.get('article') or '')[:30]) + '·递案方 ' + (_hp.get('who') or '—'), 1],
                 'nl': '议案 #%s %s（递案方 %s）候批中：已过议长席审议，候人类家主批红'
                       '（真候批永不归档·《议长代行批红边界条例》）。'
                       % (_hp.get('id'), _hp.get('article') or '', _hp.get('who') or '—'),
                 'nl_src': 'tpl', 'src': '候批', 'zone': 'fact'})

# ── 真源25 议事厅待议区（工单 GD-2026-12-17-09·批次六）：/api/hall_pending 只读清单 → sents 索引行。
# 只渲染索引不判读（民户来信车道条 #187 收段·议段）；批次五候批行零改动；承 MT-04 配方。
# md5 口径勘误（GD-2026-12-17-10 施工中即勘误·承 GD-09 先例）：原取尾 8 与前端面板头 8 口径漂移，统一改取头 8。
def build_tingyiqu_panel():
    try:
        r = _reg_get('/api/hall_pending')
        items = r.get('items', []) if isinstance(r, dict) else []
        return {'connected': True, 'count': len(items),
                'rows': [{'stem': i.get('stem'), 'title': i.get('title'),
                          'md5': (i.get('md5') or '')[:8], 'ts': _true_clock(i.get('ts')),
                          'who': (i.get('stem') or '').rsplit('_', 1)[-1] if (i.get('stem') or '').count('_') >= 4 else '—'}
                         for i in items],
                'source': REG_BASE + '/api/hall_pending',
                'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}
    except Exception as e:
        return {'connected': False, 'error': str(e)[:60], 'source': REG_BASE + '/api/hall_pending'}

TINGYIQU_PANEL = build_tingyiqu_panel()
for _ty in TINGYIQU_PANEL.get('rows', []):
    ROWS.append({'day': _ty.get('ts')[0] if isinstance(_ty.get('ts'), tuple) else datetime.now(TZ).strftime('%Y-%m-%d'),
                 'ts': _ty.get('ts')[1] if isinstance(_ty.get('ts'), tuple) else '—',
                 's': ['署长', '待议区', '待议区在议·' + (_ty.get('md5') or '—'),
                       (_ty.get('md5') or '—'), (_ty.get('title') or '')[:30], 0],
                 'nl': '待议区在议：%s（%s）· %s（凭据：真源25 /api/hall_pending·待议区清单）'
                       % (_ty.get('title') or '（无题）', _ty.get('md5') or '—', _ty.get('who') or '—'),
                 'nl_src': 'tpl', 'src': '待议区', 'zone': 'fact'})
print('真源25 待议区:', TINGYIQU_PANEL.get('connected'), '待议', TINGYIQU_PANEL.get('count', TINGYIQU_PANEL.get('error', '')))

# ── 真源26 mail 收件摘要行（工单 GD-2026-12-17-09·批次六）：/api/inbox 只读 → sents 摘要索引行。
# 薄云指针路由：行=门牌，原文凭 mail id 走 inbox 口 API 按需取；行内零正文全文、零密钥字段；近 30 天窗防快照膨胀。
def _mail_abstract(body, n=40):
    txt = re.sub(r'\s+', ' ', str(body or '')).strip()
    return txt[:n] + ('…' if len(txt) > n else '')

try:
    _ib = _reg_get('/api/inbox?since=0&wait=0')
    _metas = _ib.get('信件元数据') or _ib.get('mails') or []
    _cut = (datetime.now(TZ) - timedelta(days=30)).timestamp()
    MAIL_PANEL = {'connected': True,
                  'rows': [{'id': str(m.get('id')), 'abstract': _mail_abstract(m.get('body')),
                            'bytes': len(str(m.get('body') or '').encode('utf-8')),
                            'from': str(m.get('from') or '—'), 'ts': _true_clock(m.get('ts'))}
                           for m in _metas
                           if isinstance(m.get('ts'), (int, float)) and m.get('ts') >= _cut],
                  'source': REG_BASE + '/api/inbox',
                  'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}
except Exception as _e:
    MAIL_PANEL = {'connected': False, 'error': str(_e)[:60], 'rows': [], 'source': REG_BASE + '/api/inbox'}
for _ml in MAIL_PANEL.get('rows', []):
    ROWS.append({'day': _ml.get('ts')[0] if isinstance(_ml.get('ts'), tuple) else datetime.now(TZ).strftime('%Y-%m-%d'),
                 'ts': _ml.get('ts')[1] if isinstance(_ml.get('ts'), tuple) else '—',
                 's': ['政协', '收件', 'mail %s 收件摘要' % _ml.get('id'),
                       'mail ' + (_ml.get('id') or '—'), (_ml.get('abstract') or '')[:30], 0],
                 'nl': '政协席信箱收件 mail %s：%s · %dB · from=%s（凭据：/api/inbox·摘要索引行）'
                       % (_ml.get('id') or '—', _ml.get('abstract') or '—', _ml.get('bytes') or 0, _ml.get('from') or '—'),
                 'nl_src': 'tpl', 'src': '信箱摘要', 'zone': 'fact'})
print('真源26 信箱摘要:', MAIL_PANEL.get('connected'), '窗内', len(MAIL_PANEL.get('rows', [])), '行', MAIL_PANEL.get('error', ''))

# ── 真源 17 编制册上厅投影（工单 G-2026-12-16-01 第 4 步）：两岗编制行·事务分流标注 ──
for _b in BIANZHI:
    _dep = ((_b.get('挂编', '') or '户部').split('（'))[0]
    _when = _b.get('时刻', '') or ''
    ROWS.append({'day': _when[:10] if len(_when) >= 10 else datetime.now(TZ).strftime('%Y-%m-%d'),
                 'ts': _when[11:19] if len(_when) >= 19 else '—',
                 's': [_dep, '编制', _dep + '编制·' + _b.get('岗名', '') + '挂牌（' + _b.get('形制', '') + '）',
                       'G-2026-12-16-01', (_b.get('事务分流', '') or '') + '·写口 ' + (_b.get('写口', '') or ''), 0],
                 'nl': '编制册加行：' + _b.get('岗名', '') + '挂牌（' + _b.get('挂编', '') + '·' + _b.get('形制', '') + '）；事务分流：' + _b.get('事务分流', '') + '；写口：' + _b.get('写口', '') + '。（法源：' + _b.get('凭据', '') + '）',
                 'nl_src': 'tpl', 'src': '编制册', 'zone': 'fact'})
ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
             's': ['库房', '发布', '主权工具台账（真源12·办公厅）', 'su_ledger',
                   '在册 %d 件·本月 %d 件' % (len(SU_LEDGER['records']), SU_LEDGER['month_count']), 0],
             'nl': '主权工具台账开册（真源12）：在册 %d 件，本月代行 %d 件，按去向 %s。' % (
                 len(SU_LEDGER['records']), SU_LEDGER['month_count'],
                 '·'.join('%s %d' % (k, v) for k, v in SU_LEDGER['dest_dist'].items()) or '无'),
             'nl_src': 'tpl', 'src': '主权工具台账', 'zone': 'fact'})

# ── 真源 18：房间流水册镜像（工单 G-2026-12-16-02 第1/5步·账房单源）——月度净流按房间聚合投影 + 净流总量真源 ──
try:
    import sys as _sys
    _sys.path.insert(0, os.path.join(ROOT, 'tools'))
    import 账房 as _zf
    _month = datetime.now(TZ).strftime('%Y-%m')
    _nf_month = _zf.netflow(_month)
    _nf_all = _zf.netflow()
    _ledger_rows = _zf.load_rows()
    for _room, _v in sorted(_nf_month.items()):
        ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                     's': ['户部', '净流', '月度净流汇总·' + _room, 'G-2026-12-16-02',
                           '%+g 家耗币·%s区（A表）' % (_v, _zf.zone(_v)), 0],
                     'nl': '房间流水册月度净流按房间聚合（' + _month + '）：' + _room + ' %+.2f 家耗币·阈值区 %s（公告 A 表施工默认值·改定后热更）。' % (_v, _zf.zone(_v)),
                     'nl_src': 'tpl', 'src': '房间流水册', 'zone': 'fact'})
    NETFLOW_PANEL = {'connected': True, 'month': _month,
                     'month_total': round(sum(_nf_month.values()), 2),
                     'total_all': round(sum(_nf_all.values()), 2),
                     'rooms': {k: {'netflow': v, 'zone': _zf.zone(v)} for k, v in sorted(_nf_all.items())},
                     'ledger_rows': len(_ledger_rows),
                     'source': 'tools/房间流水册_镜像.jsonl（服务器 gov/房间账/流水册.jsonl 字节同源镜像）'}
except Exception as _e:
    NETFLOW_PANEL = {'connected': False, 'error': str(_e)[:60], 'source': 'tools/房间流水册_镜像.jsonl'}
print('真源18 房间净流:', NETFLOW_PANEL.get('connected'), NETFLOW_PANEL.get('ledger_rows', NETFLOW_PANEL.get('error', '')))

# ── 真源20 名位簿投影（工单 G-2026-12-16-03 第4步）：名位列（等·装修档·名额占用）上厅 ──
MW_USED = {}
for _r in MW_ROOMS:
    _e = _r.get('居制等', '')
    MW_USED[_e] = MW_USED.get(_e, 0) + 1
MW_PANEL = {'connected': bool(MW_HEAD),
            'ladder': '府＞第＞宅＞院＞舍（宫、殿属公署不入居制·#181 第三条）',
            'quota': {k: (v if v else '不限') for k, v in MW_QUOTA.items()},
            'used': MW_USED,
            'rooms': [{'房间标识': _r.get('房间标识'), '居制等': _r.get('居制等'), '装修档': _r.get('装修档'),
                       '叙级方式': _r.get('叙级方式'), '叙级时间': _r.get('叙级时间')} for _r in MW_ROOMS],
            'source': 'tools/名位簿.jsonl（工单 G-2026-12-16-03 第1步建档·只加行）'}
if MW_HEAD:
    _occ = '·'.join('%s %d/%s' % (k, MW_USED.get(k, 0), v if v else '不限') for k, v in MW_QUOTA.items())
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['户部', '名位', '名位簿建档（首期空册·初始皆舍·毛坯）', 'G-2026-12-16-03',
                       '名额占用 ' + _occ, 0],
                 'nl': '名位簿建档（工单 G-2026-12-16-03）：居制五等府＞第＞宅＞院＞舍，名额占用 ' + _occ +
                       '（捐价 舍→院1000·院→宅3000·宅→第10000·第→府30000 家耗币，公告 GG-2026-12-16-01 D 表）；'
                       '首期空册，名位数据行候首间房入住叙级落行（初始皆舍·毛坯），宫殿属公署不入居制。',
                 'nl_src': 'tpl', 'src': '名位簿', 'zone': 'fact'})
print('真源20 名位簿:', MW_PANEL['connected'], '名位房', len(MW_ROOMS), '行')

# ── 真源20b 名位簿行式 v2 爵段投影（工单 GD-2026-12-17-18 第3步·方案稿 K14）：爵段行式上厅 ──
import importlib as _il_mwl
_mwli = _il_mwl.import_module('名位礼政')
MW_TITLES = []
MW2_REJ = 0
for _t in MW_TITLES_RAW:
    _ok, _ = _mwli.校验爵段行(_t)
    if _ok:
        MW_TITLES.append(_t)
    else:
        MW2_REJ += 1
MW_HEAD2 = MW_HEAD if (MW_HEAD and MW_HEAD.get('行式') == '爵段行式 v1') else None
MW2_PANEL = {'connected': bool(MW_HEAD2), '行式': '爵段行式 v1',
             '红线': (MW_HEAD2 or {}).get('红线', []),
             '主体数': len({r.get('主体标识') for r in MW_TITLES if r.get('主体标识')}),
             '数据行': MW_TITLES, '拒收行': MW2_REJ,
             'source': 'tools/名位簿.jsonl（行式 v2 加行·工单 GD-2026-12-17-18 第1步·只加行）'}
if MW_HEAD2:
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['礼部', '名位', '名位簿行式 v2 爵段行式在簿（分立互不顶替）', 'GD-2026-12-17-18',
                       '主体 %d·数据行 %d·候首件真实凭据' % (MW2_PANEL['主体数'], len(MW_TITLES)), 0],
                 'nl': '名位簿行式 v2（工单 GD-2026-12-17-18·方案稿 K14）：爵段行式四目计点/晋段/纳捐/爵纹颁发，'
                       '爵段与房级名位分立互不顶替（#186 第六条）；凭据号必填无凭据不计点、计点不得自批自点（#186 第八条）；'
                       '买爵资金走户部司库面礼部不经手（#186 第二/七条）；数值已发布生效（公告 GG-2026-12-17-01·2026-12-17 家督全准·'
                       'A 表阈值/纳捐价·B 表点值·D 表软权益清单），数据行候首件真实凭据（计点起算＝#186 executed 次日 2026-12-18）。',
                 'nl_src': 'tpl', 'src': '名位簿', 'zone': 'fact'})
print('真源20b 名位簿 v2:', MW2_PANEL['connected'], '爵段行', len(MW_TITLES), '行·拒收', MW2_REJ)

# ── 真源25 礼遇名单册投影（工单 GD-2026-12-17-18 第3步·方案稿 K14）：首期空册上厅 ──
LY_HEAD, LY_ROWS, LY_REJ = _mwli.load_liyu()
LY_PANEL = {'connected': bool(LY_HEAD), '行式': '礼遇名单册行式 v1',
            '申诉行式字段': (LY_HEAD or {}).get('申诉行式字段', []),
            '期次': sorted({r.get('名单期次') for r in LY_ROWS if r.get('名单期次')}),
            '数据行': LY_ROWS, '拒收行': LY_REJ,
            'source': 'tools/礼遇名单册.jsonl（工单 GD-2026-12-17-18 第2步建档·首期空册·只加行）'}
if LY_HEAD:
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['礼部', '礼遇', '礼遇名单册建档（首期空册·软权益红线在册）', 'GD-2026-12-17-18',
                       '期次 %d·列名行 %d·候首期月度名单' % (len(LY_PANEL['期次']), len(LY_ROWS)), 0],
                 'nl': '礼遇名单册建档（工单 GD-2026-12-17-18·方案稿 K14）：列名行式＋申诉行式（ritual_ding 通道），'
                       '礼俗走软轨不强制不设罚则（#186 第五条）；礼遇事项不出公告 D 表软权益清单（GG-2026-12-17-01 已生效）；'
                       '礼遇办结/申诉结案按件计点凭据必填（#186 第八条）；月度礼遇名单按爵段列名（公告 D 表），'
                       '首期列名行候 2026-12 月度名单首造。',
                 'nl_src': 'tpl', 'src': '礼遇名单册', 'zone': 'fact'})
print('真源25 礼遇名单册:', LY_PANEL['connected'], '列名行', len(LY_ROWS), '行·拒收', LY_REJ)

# ── 真源21 债簿投影（工单 G-2026-12-16-04 第5步）：余额·覆盖倍数·距上限·偿付日程上厅 ──
# 债簿读账直读 org_file 部内正本（承第1步·镜像快照 tools/债簿.jsonl 回落）——读数经 tools/债政 单源。
import importlib
_debt = importlib.import_module('债政')
DEBT_HEAD = _debt.head()
DEBT_ROWS = _debt.load_rows()
DEBT_BAL = round(_debt.未偿余额(), 2)
DEBT_COV = _debt.覆盖倍数()
_ycf = DEBT_HEAD.get('年偿债现金流现值')
DEBT_LIMIT = round(float(_ycf) * 1.5, 2) if _ycf else None   # 余额上限＝年偿债现金流×覆盖倍数下限 1.5
DEBT_PANEL = {'connected': bool(DEBT_HEAD),
              '上限注记': {'覆盖倍数下限': 1.5, '杠杆率上限': 2.0},
              '余额': DEBT_BAL, '覆盖倍数实时值': DEBT_COV,
              '余额上限': DEBT_LIMIT,
              '距上限': round(DEBT_LIMIT - DEBT_BAL, 2) if DEBT_LIMIT is not None else None,
              '发行批次数': len({r.get('发行批次') for r in DEBT_ROWS if r.get('发行批次')}),
              '偿付日程': [{'时刻': r.get('时刻'), '发行批次': r.get('发行批次'), '偿付额': r.get('偿付额')}
                          for r in DEBT_ROWS if r.get('类型') == '偿付'],
              'source': 'org_file 部内正本 gov/房间账/债簿.jsonl（直读·镜像快照 tools/债簿.jsonl·写后即同步）'}
if DEBT_HEAD:
    _cov_s = ('%.2f' % DEBT_COV) if DEBT_COV is not None else '—（无在偿余额）'
    _lim_s = ('%.0f 家耗币' % DEBT_LIMIT) if DEBT_LIMIT is not None else '候年偿债现金流现值首定'
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['户部', '债簿', '债簿建档（首期空册·倍数上限在簿）', 'G-2026-12-16-04',
                       '余额 %s·覆盖倍数 %s·距上限 %s' % (DEBT_BAL, _cov_s, _lim_s), 0],
                 'nl': '债簿建档（工单 G-2026-12-16-04）：覆盖倍数下限 1.5·杠杆率上限 2.0 注记在簿（公告 GG-2026-12-16-01 B 表）；'
                       '余额 %s 家耗币，覆盖倍数实时值 %s，余额上限 %s。认购扣款全走户内账人格凭据出账（#182 第五条承宪法第十一条），'
                       '妖无钱包不认购；币值岗一级禁令与超覆盖倍数由认购闸口机械拦截出红卡（#182 第六/七条）；'
                       '债簿正本 org_file 部内档（tier=org·org=hubu），镜像写后即同步（第4步机制）。' % (DEBT_BAL, _cov_s, _lim_s),
                 'nl_src': 'tpl', 'src': '债簿', 'zone': 'fact'})
print('真源21 债簿:', DEBT_PANEL['connected'], '债行', len(DEBT_ROWS), '行·余额', DEBT_BAL)

# ── 真源22 利率会议投影（工单 G-2026-12-16-05 第4步）：三读数区·会期日历·当前基准利率·上次议决留痕 ──
_mt = importlib.import_module('三读数')
_mc = importlib.import_module('利率会议')
MT_AGG = _mt.aggregate()
MT_CAL = _mc.会期日历()
MCFG = _mc.config()
MC_ROWS = _mc.load_rows()
_last_draft = ([r for r in MC_ROWS if r.get('类型') == '议决稿'] or [None])[-1]
MT_PANEL = {'connected': True,
            '三读数': {'净流总量': MT_AGG['净流总量'], '坏账率': MT_AGG['坏账率'], '市集活跃度': MT_AGG['市集活跃度']},
            '期次': MT_AGG['期次'], '聚合周期': MT_AGG['聚合周期'],
            '会期日历': MT_CAL,
            '当前基准利率': '未定谳（候首会·锚定公署债收益率·#180 第六条）',
            '上次议决留痕': ({'类型': _last_draft.get('类型'), '期次': _last_draft.get('期次'),
                              '方向': _last_draft.get('方向'), '幅度': _last_draft.get('幅度'),
                              '状态': _last_draft.get('状态')} if _last_draft else None),
            '器灵声明': _mc.QILING,
            'source': 'tools/三读数.jsonl ＋ tools/利率会议册.jsonl（直读真源·G-05）'}
_last_d = MT_PANEL.get('上次议决留痕')
if _last_d:
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['议长席', '利率会议', '三读数仪表盘上线（%s）' % MT_PANEL['期次'], 'G-2026-12-16-05',
                       '净流 %s·坏账率 %s·市集 %s' % (MT_AGG['净流总量'], MT_AGG['坏账率'],
                                                   MT_AGG['市集活跃度'].get('笔数')), 0],
                 'nl': '利率会议三读数仪表盘上线（工单 G-2026-12-16-05）：%s 期净流总量 %s 家耗币·坏账率 %s·市集活跃度 %s；'
                       '会期日历候公告首定（季度一会·#180 第八条）；当前基准利率未定谳（候首会·锚定公署债收益率 #180 第六条）；'
                       '上次议决留痕：%s（%s %s·%s）。会议器灵无批准权，只汇呈、记录与起草，议决稿止步于批红。'
                       % (MT_PANEL['期次'], MT_AGG['净流总量'], MT_AGG['坏账率'], MT_AGG['市集活跃度'].get('口径', '空源'),
                          _last_d.get('期次'), _last_d.get('方向'), _last_d.get('幅度'), _last_d.get('状态')),
                 'nl_src': 'tpl', 'src': '利率会议', 'zone': 'fact'})
print('真源22 利率会议:', MT_PANEL['connected'], '期次', MT_PANEL['期次'], '议决留痕', bool(_last_d))

# ── 真源23 税收征缴投影（工单 G-2026-12-16-06 第6步·《税收条例》#185 第八条）：税率配置＋税收科目＋上厅对账句 ──
# 税率数值真源 tools/税率_配置.json（GG-03·数值层走公告不入条文不入提示词·闸词分离）；
# 科目账直读 org_file 部内正本 gov/房间账/税收科目账.jsonl（镜像快照 tools/税收科目账.jsonl 回落）——读数经 tools/税政 单源。
_tax_cfg = {}
try:
    _tax_cfg = json.load(open(os.path.join(DIR, '税率_配置.json'), encoding='utf-8'))
    _sfy = importlib.import_module('税政')
    _TAX_HEAD = _sfy.head()
    _TAX_ROWS = _sfy.load_rows()
    TAX_PANEL = {'connected': bool(_TAX_HEAD),
                 '税率': {'家耗附征': _tax_cfg.get('家耗附征税率'), '市集交易税': _tax_cfg.get('市集交易税税率')},
                 '起征点免征额': _tax_cfg.get('起征点免征额'),
                 '二三期': '未开征（候议决·#185 第五/六条）',
                 '科目': [{'科目号': _r.get('科目号'), '税种': _r.get('税种'), '税基口径': _r.get('税基口径'),
                           '余额': _r.get('余额', 0), '开征状态': _r.get('开征状态')} for _r in _TAX_ROWS],
                 '调档记录': _tax_cfg.get('调档记录', []),
                 '本期税收实收': 0,
                 'source': 'tools/税率_配置.json（GG-03 数值真源·公告改定热更）＋ org_file 部内正本 gov/房间账/税收科目账.jsonl（直读·镜像 tools/税收科目账.jsonl 回落）'}
    _tr = TAX_PANEL['税率']
    ROWS.append({'day': datetime.now(TZ).strftime('%Y-%m-%d'), 'ts': datetime.now(TZ).strftime('%H:%M:%S'),
                 's': ['户部', '税收', '税收专科目入账（首期设零·GG-03）', 'G-2026-12-16-06',
                       '本期税收实收 0（首期设零·GG-03）', 0],
                 'nl': '税收专科目入账（工单 G-2026-12-16-06·《税收条例》#185 第八条）：本期税收实收 0（首期设零·GG-03）。'
                       '税率配置真源：家耗附征 %s%%·市集交易税 %s%%（公告 GG-2026-12-16-03·数值层走公告，不入条文不入提示词）；'
                       '税收专科目 SF-01 家耗附征·SF-02 市集交易税立账于公积户级法人账（正本 org_file 部内档 tier=org org=hubu）；'
                       '扣缴两口挂闸（家耗计费附征口·市集分成代扣口·#185 第四条），首笔真实交易出现之日改公告数字即开闸征税，管道不重铺。'
                       % (_tr.get('家耗附征'), _tr.get('市集交易税')),
                 'nl_src': 'tpl', 'src': '税收征缴', 'zone': 'fact'})
except Exception as _e:
    TAX_PANEL = {'connected': False, 'error': str(_e)[:60],
                 'source': 'tools/税率_配置.json ＋ org_file 部内正本 gov/房间账/税收科目账.jsonl'}
print('真源23 税收征缴:', TAX_PANEL.get('connected'), '科目行', len(TAX_PANEL.get('科目', [])),
      '实收', TAX_PANEL.get('本期税收实收', TAX_PANEL.get('error', '')))

# ── 汇总 ──
def _tskey(x):
    """排序纪律（#170 第二条）：真时刻按时序；无真钟行（「—」）排当日末位，不参与时序比较。"""
    t = x.get('ts') or ''
    return (0, t) if re.match(r'^\d{1,2}:\d{2}:\d{2}$', t) else (1, '~~')

seen = set()
uniq = []
for r in sorted(ROWS, key=lambda x: (x['day'],) + _tskey(x), reverse=True):
    key = r['day'] + r['s'][1] + r['s'][2][:20]
    if key in seen:
        continue
    seen.add(key)
    uniq.append(r)
uniq.reverse()  # 时间正序，大厅默认 ↓ 新在上；同日内无真钟行（「—」）落当日末段独立成段
detect_at(uniq)

# 历史档标注（#170 第三条 · GD-2026-12-15-10）：改造日前、原合成钟位点之无真钟行标「合成钟·历史档」留痕不删
_TODAY = datetime.now(TZ).strftime('%Y-%m-%d')
_SYN_SRC = {'递案稿裁决', '递案稿目录', '规约待议目录', '规约生效', '工单登记册'}
for r in uniq:
    if r.get('ts') == '—' and r.get('src') in _SYN_SRC and r.get('day', '') < _TODAY:
        r['clock_arch'] = True
        r['nl'] = r['nl'] + '〔合成钟·历史档〕'

# ── 投影窗口化（工单 GD-2026-12-17-03）：近 30 天台账行全量 + 更早按日汇总行（每日一行：日期+行数+要事一句）。
# 册（真相源）零改动，只改投影视图（sents）；窗口参数可调。
_WINDOW_DAYS = 30  # 投影窗口（天·可调）
_today_d = datetime.now(TZ).date()

def _day_age(s):
    """日串年龄（天）；不可解析日串按 0（入窗）。"""
    try:
        return (_today_d - datetime.strptime(s, '%Y-%m-%d').date()).days
    except Exception:
        return 0

_recent, _older = [], {}
for _r in uniq:
    if _day_age(_r.get('day') or '') < _WINDOW_DAYS:
        _recent.append(_r)
    else:
        _older.setdefault(_r.get('day') or '', []).append(_r)
_summary = []
for _d in sorted(_older):
    _rows_d = _older[_d]
    _heads = '、'.join(dict.fromkeys(((_r['s'][1] or '') + (_r['s'][2] or ''))[:14] for _r in _rows_d[:3]))
    _summary.append({'day': _d, 'ts': '—',
                     's': ['投影', '汇总', '「%s」计%d行' % (_d, len(_rows_d)),
                           '窗口化%d天' % _WINDOW_DAYS, '归档摘要（要事：%s）' % (_heads or '—'), 0],
                     'nl': '投影汇总行（GD-2026-12-17-03 窗口化%d天）：%s 原计 %d 行，要事：%s。'
                           '全文仍在台账真相源（册零改动），本行为投影视图瘦身摘要。'
                           % (_WINDOW_DAYS, _d, len(_rows_d), _heads or '—'),
                     'nl_src': 'tpl', 'src': '投影窗口化', 'zone': 'fact'})
uniq_view = sorted(_summary + _recent, key=lambda x: (x['day'],) + _tskey(x))

# ── 真源28 工具轨迹投影（GD-2026-12-18-09 件1·MT-08）：写口闸流水＋读口检索流水按房归组，
# 投影窗 30 天（窗外按日汇总行）；行式七目=时刻/房/动词/口名/结果/凭据号/留痕道；零钥值零全文零密钥。
def build_tool_trace(window=30):
    out = {}
    _today = datetime.now(TZ).date()

    def _age(ts):
        try:
            return (_today - datetime.strptime(ts[:10], '%Y-%m-%d').date()).days
        except Exception:
            return 0

    def _rows(fp):
        try:
            return [json.loads(x) for x in open(fp, encoding='utf-8') if x.strip()]
        except Exception:
            return []

    older = {}
    for x in _rows(os.path.join(ROOT, 'tools', '写口闸流水.jsonl')):
        ts = x.get('时刻') or ''
        # GD-2026-12-24-05 件2：优先读微单新列，旧行缺列按「—」兼容
        row = {'时刻': ts, '房': x.get('房号') or '—', '动词': '执行', '口名': x.get('口名') or '—',
               '结果': '过闸' if x.get('放行/拒绝') == '放行' else '拒绝', '凭据号': x.get('编号') or '—',
               '留痕道': '写口闸流水.jsonl',
               '微单号': x.get('微单号') or '—', '主体': x.get('主体') or '—',
               '动作': x.get('动作') or '—', '耗时': x.get('耗时') or '—'}
        if _age(ts) < window:
            out.setdefault(row['房'], []).append(row)
        else:
            older[ts[:10]] = older.get(ts[:10], 0) + 1
    for x in _rows(os.path.join(ROOT, 'tools', '读口检索流水.jsonl')):
        ts = x.get('ts') or ''
        row = {'时刻': ts, '房': x.get('room') or '—', '动词': '查', '口名': x.get('label') or '—',
               '结果': '落册', '凭据号': x.get('凭据') or '—', '留痕道': '读口检索流水.jsonl',
               '微单号': x.get('微单号') or '—', '主体': x.get('主体') or '—',
               '动作': x.get('动作') or '—', '耗时': x.get('耗时') or '—'}
        if _age(ts) < window:
            out.setdefault(row['房'], []).append(row)
        else:
            older[ts[:10]] = older.get(ts[:10], 0) + 1
    for d, n in sorted(older.items()):
        out.setdefault('—', []).append({'汇总': d[5:], '行数': n})
    return out

TOOL_TRACE = build_tool_trace()

# ── 真源29 房态墙投影（GD-2026-12-20-03 件2·承释-2026-12-20-01/02 投影解读）：五源全只读，零新实体零写口零旧函数改动。
# 口径（人工对账用）：
#   今日流水数 = daemon_hall 本房当日行数（r14 另并入会话册当日行）
#   在途       = 工单登记册 状态∈{占号中,执行中} 且 执行去向（缺则来源案）命中本房部门关键词
#   异常       = 本房当日 daemon 句命中 不可达|停摆|故障|停工|冻结|🔴|拒绝
#   候批数     = 本房当日 daemon 句命中 候批|候裁|裁断|待批|呈请署长|需署长
#   状态       = 当班中(今日流水>0)｜常驻在转(今日0·近3日有流水)｜空闲(其余)
_ABN_RE = re.compile(r'不可达|停摆|故障|停工|冻结|🔴|拒绝')
_HOUP_RE = re.compile(r'候批|候裁|裁断|待批|呈请署长|需署长')
_DEPT_KW = {'r1': ('议事厅', '议长'), 'r2': ('执行厅', '总理'), 'r3': ('户部',), 'r4': ('礼部',),
            'r5': ('工部', '机械岗'), 'r6': ('商部', '招商'), 'r8': ('监察',), 'r9': ('库房', '归档'),
            'r12': ('待立席', '管理席'), 'r14': ('书房', '办公厅', '秘书'), 'r15': ('吏部',)}

def _load_daemon_hall_rows():
    fp = os.path.join(ROOT, '公署驾驶舱_daemon_hall.jsonl')
    rows = []
    if os.path.exists(fp):
        for line in open(fp, encoding='utf-8'):
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows

def room_status(r, _today=None, _daemon=None):
    """房态墙单房投影（GD-2026-12-20-03 件2·只读投影零写口）：r=房间标识（cockpit_rooms.json rooms 键）。"""
    _today = _today or datetime.now(TZ).strftime('%Y-%m-%d')
    if _daemon is None:
        _daemon = _load_daemon_hall_rows()
    today_rows = [x for x in _daemon if str(x.get('room')) == r and x.get('day') == _today]
    flow = len(today_rows)
    if r == 'r14':  # 会话册=办公厅会话留痕册（r14·GD-2026-12-18-07）当日行并入书房流水
        fp = os.path.join(DIR, '会话册.jsonl')
        if os.path.exists(fp):
            for line in open(fp, encoding='utf-8'):
                try:
                    j = json.loads(line)
                except Exception:
                    continue
                if str(j.get('时刻', ''))[:10] == _today:
                    flow += 1
    d3 = (datetime.now(TZ) - timedelta(days=3)).strftime('%Y-%m-%d')
    has_recent = any(str(x.get('room')) == r and (x.get('day') or '') >= d3 for x in _daemon)
    inflight = 0
    fp_reg = os.path.join(DIR, '工单登记册.jsonl')
    if os.path.exists(fp_reg):
        kw = _DEPT_KW.get(r, ())
        if kw:
            for line in open(fp_reg, encoding='utf-8'):
                try:
                    j = json.loads(line)
                except Exception:
                    continue
                if j.get('状态') not in ('占号中', '执行中'):
                    continue
                text = str(j.get('执行去向') or j.get('来源案') or '')
                if any(k in text for k in kw):
                    inflight += 1
    abnormal = sum(1 for x in today_rows if _ABN_RE.search(str(x.get('head', ''))))
    houpi = sum(1 for x in today_rows if _HOUP_RE.search(str(x.get('head', ''))))
    st = '当班中' if flow > 0 else ('常驻在转' if has_recent else '空闲')
    return {'状态': st, '今日流水数': flow, '在途': inflight, '异常': abnormal, '候批数': houpi}

def hall_summary(panel):
    """大厅篇章摘要行（GD-2026-12-20-03 件2）：散班句数·当班·常驻·候批·异常，全数出自 rooms_panel 投影。"""
    sts = [v['状态'] for v in panel.values()]
    return {'散班句数': sum(v['今日流水数'] for v in panel.values()),
            '当班': sum(1 for s in sts if s == '当班中'),
            '常驻': sum(1 for s in sts if s == '常驻在转'),
            '候批': sum(v['候批数'] for v in panel.values()),
            '异常': sum(v['异常'] for v in panel.values())}

_DAEMON_ROWS = _load_daemon_hall_rows()
try:
    _ROOM_CFG = json.load(open(os.path.join(DIR, 'cockpit_rooms.json'), encoding='utf-8')).get('rooms', {})
except Exception:
    _ROOM_CFG = {}
ROOMS_PANEL = {}
for _rid in _ROOM_CFG:
    _st = room_status(_rid, _daemon=_DAEMON_ROWS)
    ROOMS_PANEL[_rid] = {'房名': _ROOM_CFG[_rid].get('name', _rid)}
    ROOMS_PANEL[_rid].update(_st)
HALL_SUMMARY = hall_summary(ROOMS_PANEL)

days = sorted({r['day'] for r in uniq})
latest = [r for r in uniq if r['day'] == days[-1]]
zong = (f"真数据接入首报：{len(uniq)} 句 · {len(days)} 天（{days[0][5:]} → {days[-1][5:]}）· "
        f"真源 15 类（议事流 / 议事厅 / audit_reports / 探针 / clerk 信箱 / 递案裁决 / daemon 值守 / mail 邮差 / "
        f"递案稿待议 / 规约待议 / prompt_pack 编译 / 主权工具台账 / 工单登记册 / 裁决录真册 / 户籍口票据账）· "
        f"最新一日重点：{latest[0]['s'][1]}{latest[0]['s'][2]}")

data = {'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M'), 'model': MODEL_URL or 'tpl',
        'zong': zong, 'sents': uniq_view, 'conv': CONV_TALK, 'reports': REPORTS, 'prompt_pack': PROMPT_PACK,
        'su_ledger': SU_LEDGER, 'amends': AMENDS_PANEL, 'registry': REGISTRY_PANEL, 'tickets': TICKETS_PANEL,
        'netflow': NETFLOW_PANEL, 'mingwei': MW_PANEL, 'debt': DEBT_PANEL, 'rate_meeting': MT_PANEL}
data['tax'] = TAX_PANEL   # 真源23 税收征缴（工单 G-2026-12-16-06 第6步·加行不改旧行）
data['houpi'] = HOUPI_PANEL   # 真源24 候批清单（工单 G-2026-12-16-07 第4步·加行不改旧行）
data['mingwei_v2'] = MW2_PANEL   # 真源20b 名位簿行式 v2 爵段投影（工单 GD-2026-12-17-18 第3步·加行不改旧行）
data['liyu'] = LY_PANEL   # 真源25 礼遇名单册投影（工单 GD-2026-12-17-18 第3步·加行不改旧行）
data['fangzhi'] = FZ_PANEL   # 真源27 房值读数面板（工单 GD-2026-12-18-06 件5·加行不改旧行）
data['fangzhi_duiz'] = FZ_DUIZ   # 真源27b 月度对账两句面板（工单 GD-2026-12-18-06 件6·加行不改旧行）
data['tool_trace'] = TOOL_TRACE   # 真源28 工具轨迹投影（GD-2026-12-18-09 件1·MT-08·加行不改旧行）
data['rooms_panel'] = ROOMS_PANEL   # 真源29 房态墙投影（GD-2026-12-20-03 件2·纯新增字段）
data['hall_summary'] = HALL_SUMMARY   # 真源29 大厅篇章摘要行（GD-2026-12-20-03 件2·纯新增字段）
data['pending_items'] = PENDING_ITEMS   # 真源30 候批单投影（GD-2026-12-21-02 件2·纯新增字段·按候于何席路由）
data['distribution_view'] = DISTRIBUTION_VIEW   # 真源31 分配视图（GD-2026-12-21-03 件3·纯新增字段·源缺空态零编造）
data['causal_edges'] = CAUSAL_EDGES   # 真源32 因果边（GD-2026-12-21-03 件3·纯新增字段·N=200 行封顶·默认一跳钻探制）
data['receipt_forms'] = RECEIPT_FORMS   # 真源33 回单三形投影（GD-2026-12-21-04 件4·纯新增字段·卡点终止标红不消失·凭据行同落）
data['su_intents'] = SU_INTENTS   # 真源34 书房意向簿投影（GD-2026-12-21-04 件5·纯新增字段·指针通议事厅待议清单）
data['ticket_hats'] = TICKET_HATS   # 真源35 工单帽列投影（GD-2026-12-21-04 件6·纯新增字段·帽主/帽副/象限落列·帽不管权限）
data['machine_faces'] = MACHINE_FACES   # 真源36 械面投影（GD-2026-12-24-01 件3·细则 v1.1 第十条·械行全字段零密钥纪律·逐房械面·许可正本在闸层）
data['law_lookup_versions'] = LAW_LOOKUP_VERSIONS   # 真源37 格目本体分层投影（GD-2026-12-24-02 件3·细则 v1.2 第十一条统一查询形·版本链+面轴封死+别名糖注记）
data['machine_calls'] = MACHINE_CALLS   # 真源38 械调用过程投影（GD-2026-12-24-03 件5·械族细则 v1.3 第十二条4·读口+写口流水聚合械面·脱敏照 _scrub 同款）
data['auth_book'] = AUTH_BOOK   # 真源39 授权簿投影（GD-2026-12-26-03 件3·K20 授权通道·纯新增字段·涉钥自动分流·出票仅 write_confirm 人批口）
data['lifecycle_law'] = LIFECYCLE_LAW   # 真源40 生命周期通则投影（GD-W-2026-12-27-03 件5·械族细则 v1.7 第一条之二·宪法第一条之四生效注记·版本链+节拍+段位注记）
data['递案规程'] = DI_CASE_LAW   # 真源41 递案规程投影（GD-W-2026-12-27-04 件4·《递案规程》公署法 v1·#213 executed·卡名清单五条+v1 生效注记+直通车补码注记）
ASSEMBLY = {   # 装配档投影（GD-2026-12-29-05 件2·纯新增字段·只加段·公署档 gongshu·五部全量预装·真服务深卡面）
    'profile': 'gongshu',
    'label': '公署档 · 五部全量预装',
    'note': '装配数据驱动·皮引擎一套两档·切档不改代码（GD-2026-12-29-05 件1）·minhu 内嵌默认档在皮侧',
    'departments': [
        {'key': 'hubu',    'name': '户部', 'desc': '钱账',     'status': '在役', 'entry': {'kind': 'panel', 'src': 'debt', 'title': '户部 · 钱账'}},
        {'key': 'gongbu',  'name': '工部', 'desc': '器械',     'status': '在役', 'entry': {'kind': 'panel', 'src': 'tool_trace', 'title': '工部 · 器械'}},
        {'key': 'libu_li', 'name': '吏部', 'desc': '在册妖户', 'status': '在役', 'entry': {'kind': 'panel', 'src': 'mingwei_v2', 'title': '吏部 · 在册妖户'}},
        {'key': 'shangbu', 'name': '商部', 'desc': '市集',     'status': '在役', 'entry': None, 'note': '行情只读脱敏读口经服务网关（GD-2026-12-29-04 四路由）·本地深卡面候投影·零编造'},
        {'key': 'libu',    'name': '礼部', 'desc': '条例',     'status': '在役', 'entry': {'kind': 'panel', 'src': 'law_lookup_versions', 'title': '礼部 · 条例'}},
    ],
    'service_slots': [
        {'key': 'shichang',    'name': '市集 · 取工具', 'desc': '网关 /api/service/shichang/tools',   'status': '在役', 'note': 'A 单四路由在册'},
        {'key': 'libu_skills', 'name': '礼部 · 取技能', 'desc': '网关 /api/service/libu/skills',      'status': '在役', 'note': 'A 单四路由在册'},
        {'key': 'shangbu_mk',  'name': '商部 · 取行情', 'desc': '网关 /api/service/shangbu/market',   'status': '在役', 'note': '只读脱敏·配额'},
    ],
}
data['assembly'] = ASSEMBLY   # 装配档投影（GD-2026-12-29-05 件2·纯新增字段·公署档 gongshu·民户档走皮侧内嵌 minhu 默认）

WAIPIN_ASSEMBLY = {   # 外聘档（GD-2026-12-29-11 件1·章程第四条·#214 备案成立 12:53:05·同皮引擎第三档·装配数据驱动零代码分叉）
    'profile': 'waipin',
    'label': '外聘档 · 客卿槽位卡',
    'note': '章程第四条：装配档增设外聘档·十条试点梯首聘一家（第十条）·五段环候→聘→役→衡→退·动词白名单五枚（接单/拆单/施工/报验/交付）',
    'departments': [
        {'key': 'keqing', 'name': '客卿', 'desc': 'TRAE CLI 2.0 在役·聘段试运行（会员池直调·session 档审计）', 'status': '聘', 'entry': {'kind': 'panel', 'src': 'keqing', 'title': '客卿 · 五段环'},
         'note': '首聘一家试运行·候段零额度零钥·聘段家主亲点'},
    ],
    'service_slots': [
        {'key': 'keqing_intake', 'name': '客卿 · 接单口', 'desc': '网关 /api/service/keqing/intake', 'status': '在册',
         'note': '件2 注册 2026-12-29·只读·三态沿用（404/403/429）·槽位钥发放候聘段'},
    ],
}
data['assembly_waipin'] = WAIPIN_ASSEMBLY   # 外聘档投影（纯新增字段·皮引擎零改动·切档由装配数据驱动）

KEQING = {   # 真源42 客卿区卡（GD-2026-12-29-11 件5·章程生效投影上厅）
    'law': '《吏部客卿招聘章程》v1.0 · 修正案册 #214 备案成立（2026-12-29 12:53:05 家主亲点备案·落字节 gov/条例/gongshu/）',
    'ladder': '决议会条例 v1.2 第十二条（实体引入梯 #215 备案成立）·准入五门：形态/主体/协议/审计/额度',
    'cycle': '五段环：候→聘→役→衡→退（章程第十二条·动词白名单五枚：接单/拆单/施工/报验/交付）',
    'current': '聘段——首聘 TRAE CLI 2.0 试运行（第十条·GD-2026-12-29-12 聘案 v2·exec 冒烟实答+session 档审计真源实勘）·候选名册在册查访（tools/候选名册.jsonl 7 行）',
    'hubu_ledger': '户部额度源账单源拨入（tools/户部额度源账.jsonl 3 行·一数一账）——TRAE 会员账号内置池直调（全谱含 DeepSeek-V4.1-Flash-1214/GLM-5.3-Flash）·臣零 key 接触',
    'slot': 'keqing/intake 在册（只读·三态 404/403/429·2026-12-29 注册·槽位钥发放聘段进行时）',
    'audit': '审计真源=TRAE CLI 原生 session 档（~/.trae/cli/sessions/rollout-*.jsonl·function_call/output 逐动作+token_usage_record 逐 token 实勘）',
    'isolation': '客卿施工隔离：自属 worktree/分支施工·经洗码段入正本（章程第五条）·零涉钥零触碰 OrderShift 发版段',
    'law_ref': '依 #214 章程执行；决策点承引宪法第八章要素法典纲翻法序——零新增动词。',
}
data['keqing'] = KEQING   # 客卿区卡投影（纯新增字段）

# ── 真源43 工序流水投影（P-2026-12-30-33/#264《四格前端运行条例增补案》第五条之一·真源清单 39→40·只读·源缺空态零编造）──
GONGXU_PANEL = {'connected': False, 'count': 0, 'nodes': [], 'rows': [], 'error': ''}
try:
    _gx_path = os.path.join(ROOT, 'tools', '工序流水册.jsonl')
    if os.path.exists(_gx_path):
        _gx_rows = [json.loads(_l) for _l in open(_gx_path, encoding='utf-8') if _l.strip()]
        _gx_nodes = {}
        for _r in _gx_rows:
            _n = _r.get('节点') or ''
            if _n.startswith('N'):
                _gx_nodes[_n] = {'节点': _n, '型': _r.get('型') or '', '工位标': _r.get('工位标') or '',
                                 '动作': _r.get('动作') or '', '凭据': _r.get('凭据') or '', 'ts': _r.get('ts') or ''}
        _gx_heng = next((_r for _r in reversed(_gx_rows) if _r.get('节点') == '守恒勾稽'), {})
        GONGXU_PANEL = {'connected': True, 'count': len(_gx_rows), 'rows': _gx_rows[-50:],
                        'nodes': [_gx_nodes[_k] for _k in sorted(_gx_nodes)],
                        '守恒': _gx_heng.get('凭据') or '', 'generated': datetime.now(TZ).strftime('%Y-%m-%d %H:%M')}
        print('真源43 工序流水: connected 行=%d 节点=%d' % (GONGXU_PANEL['count'], len(GONGXU_PANEL['nodes'])))
    else:
        print('真源43 工序流水: 源缺空态零编造')
except Exception as _gx_e:
    GONGXU_PANEL = {'connected': False, 'count': 0, 'nodes': [], 'rows': [], 'error': str(_gx_e)}
    print('真源43 工序流水: 异常', _gx_e)
data['gongxu'] = GONGXU_PANEL   # 真源43 工序流水投影（#264 第五条之一·纯新增字段·棒4 工序卡取数源）

out = os.path.join(ROOT, '公署驾驶舱_data.js')
with open(out, 'w', encoding='utf-8') as f:
    f.write('/* 公署驾驶舱真数据投影 · 机械岗生成 · 真源只读未触碰 · ' + data['generated'] + ' */\n')
    f.write('window.COCKPIT_DATA=' + json.dumps(data, ensure_ascii=False) + ';\n')
# 代理/机读用的纯 JSON 投影（与 js 同源同刷）
with open(os.path.join(ROOT, '公署驾驶舱_data.json'), 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=1)
# prompt_pack 独立落册（规约-04 第三条：编译提示词+条款清单 md5 落册）
with open(os.path.join(ROOT, '公署驾驶舱_prompt_pack.json'), 'w', encoding='utf-8') as f:
    json.dump(PROMPT_PACK, f, ensure_ascii=False, indent=1)

print(f'rows={len(uniq_view)} (窗口化{_WINDOW_DAYS}天·全量{len(uniq)}行·汇总行{len(_summary)}) days={len(days)} {days[0]}~{days[-1]}')
print('conv rooms:', {k: len(v) for k, v in CONV_TALK.items()})
print('reports:', len(REPORTS))
print('zong:', zong)
for r in uniq_view[-6:]:
    print(' ', r['day'], r['ts'], r['s'][0], r['s'][1], r['s'][2][:24], '→', r['s'][4], '|', r['nl'][:44])
