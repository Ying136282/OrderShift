#
#  origin: winner234/tools/查政.py · washed per OS-2026-12-23-01 §8
#  wash notes: comments mechanism-only; real paths/identifiers -> placeholders; demo-world fakes; fresh commit, no history
#
# -*- coding: utf-8 -*-
"""查政：四格查询口（纯只读·M-ref 双工具查执分离·批次五单1 G-ref）。
query(room) → {身份格, 法度格, 资源格, 器械格}；query(room, 格) 返回单格。
口径（承家督三件照准②）：法度格只返索引行（amend_id/article/state），
全文一律走既有附卷五通道（proxy _fetch_* 家族），本模块零全文零钥值零写口。
判据：M-ref 双工具查执操作手册 · law_load_mode=index · QY-04~06 读口窗口契约。"""

import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import cockpit_write_gate as wgate

四格 = ('身份', '法度', '资源', '器械')
五格 = 四格 + ('技能',)  # 技能格=第五格（G-ref 件6·M-ref）：按需查询不并入默认四格
六格 = 五格 + ('草稿',)  # 草稿格=第六格（G-ref 件B·M-ref）：文书册索引按登记房与状态过滤
七格 = 六格 + ('劳动力',)  # 劳动力格=第七格（G-ref 件2·M-ref）：劳动力属性格（妖/怪计数·逐屋）
八格 = 七格 + ('册面',)  # 册面格=第八格（G-ref 件2·《查政总口升级细则》v1.0）：通用册面索引＋本房注册段
九格 = 八格 + ('时',)  # 时格=第九格（同上）：当前日期时间唯一正源（时区+册面日期比对·读口不可用如实报）


def _rows(fp):
    """jsonl 只读载入（坏行跳过·缺文件返空）。"""
    try:
        return [json.loads(l) for l in open(fp, encoding='utf-8') if l.strip()]
    except Exception:
        return []


def _劳动力格(room=None):
    """劳动力格（第七格·G-ref 件2·M-ref 劳动力格判分口径·放行清单首个消费器）：
    怪册面（分类计数+怪名索引·读 tools/自动劳动力册.jsonl）＋妖面（编制册在册计数）＋判分面
    （放行清单在挂判点·引释锚点文+卡B 规则文）；口径目=册在即判（编制册=妖·怪册=怪·
    两册均不在=未立籍候核）；控制流级扫描判据（卡B）供边界案随单人工/机判调用，
    本格不自动跑代码扫描。按需查询不并入默认四格（承技能格/草稿格先例）·零钥值零写口。"""
    from collections import Counter
    怪 = [j for j in _rows(os.path.join(DIR, '自动劳动力册.jsonl'))
          if j.get('怪名') and j.get('行型') not in ('册说明', '格式行')]
    分类 = dict(Counter(str(j.get('状态') or '缺目') for j in 怪))
    妖count = sum(1 for j in _rows(os.path.join(DIR, '编制册.jsonl')) if j.get('状态') == '在编')
    释 = {j.get('释义号'): j.get('释义文', '') for j in _rows(os.path.join(DIR, '释义册.jsonl'))}
    判分面 = []
    for j in _rows(os.path.join(DIR, 'gate_roster.jsonl')):
        if j.get('状态') != '在挂':
            continue
        m = None
        import re as _re
        m = _re.search(r'释-[\d-]+', str(j.get('锚点条款') or ''))
        判分面.append({'判点名': j.get('判点名', ''), '锚点条款': j.get('锚点条款', ''),
                       '机判规则': j.get('机判规则', ''),
                       '释义锚点文': 释.get(m.group(0), '') if m else ''})
    return {'怪册面': {'实体行合计': len(怪), '分类计数': 分类,
                       '怪名索引': [j.get('怪名', '') for j in 怪]},
            '妖面': {'编制册在册计数': 妖count},
            '判分面': {'在挂判点数': len(判分面), '判点': 判分面},
            '口径': 'M-ref 劳动力格（第七格·G-ref 件2）·册在即判'
                    '（编制册=妖·怪册=怪·两册均不在=未立籍候核）；控制流级扫描判据（卡B）'
                    '供边界案随单人工/机判调用，本格不自动跑代码扫描；'
                    '劳动力两分承 第二条·触发方式不改变分类（两册各记各的）·零钥值零写口'}


def _身份格(room):
    gates = wgate.load_gates().get(room or '', [])
    # 劳动力属性目（G-ref 件2）：本席=妖（智能劳动力·持械调用）——固定语义，
    # 读编制册席位行实证后输出；既有五键值零改动仅新增目（承 加目先例·G-ref A 案）。
    岗 = [{'编号': j.get('编号', ''), '岗名': j.get('岗名', ''), '形制': j.get('形制', ''),
          '事务分流': j.get('事务分流', ''), '写口': j.get('写口', ''),
          '劳动力属性': '妖'}
         for j in _rows(os.path.join(DIR, '编制册.jsonl'))
         if j.get('房号') == room and j.get('状态') == '在编']
    档 = next(({'模型号': j.get('模型号', ''), 'law_load_mode': j.get('law_load_mode', ''),
               '凭据': j.get('凭据', '')}
              for j in _rows(os.path.join(DIR, '档位分配表.jsonl')) if j.get('房号') == room), {})
    return {'在编岗': 岗, '写口白名单': gates, '模型档位': 档}


def _法度格(room=None):
    """索引行不返全文（家督 2026-12-17 口谕照准②）：只出 amend_id/article/state 三字段。"""
    idx = [{'amend_id': j.get('amend_id'), 'article': (j.get('article') or '')[:40],
            'state': j.get('state', '')}
           for j in _rows(os.path.join(DIR, 'ledger_mirror.jsonl'))
           if j.get('amend_id') is not None]
    idx.sort(key=lambda x: -int(x['amend_id']))
    return {'索引行数': len(idx), '索引行': idx[:30],
            '检索序': '乙档读法定向检索序（第六条·M-ref）：权限型先上级·口径型先下级·'
                      '跨界型先平级·本级模糊先本层·类型不明默认序本→上→下→平兜底（查到依法答并注引条款号·'
                      '查不到存疑标注候裁·全程留痕 label=法度检索）',
            '全文通道': '问句含议案号/契约号/条例名时由 proxy 附卷五通道按需拉取（QY-06）'}


def _资源格(room):
    import 名位礼政
    债 = []
    try:
        import 债政
        债 = 债政.load_rows()[-10:]
    except Exception:
        债 = []
    流水 = [j for j in _rows(os.path.join(DIR, '房间流水册_镜像.jsonl'))
           if j.get('凭据号') and (not room or str(j.get('房间标识', '')) == room or str(j.get('房间', '')) == room)]
    return {'名位簿': 名位礼政.load_mingwei_v2()[1][-10:],
            '礼遇名单册': 名位礼政.load_liyu()[1][-10:],
            '债簿末10行': 债, '房间流水（本房）': 流水[-10:],
            '口径': '资源格只读台账行；资金实批不在本口（写口凭工单过闸）'}


def _器械格(room, rows=None, 含退役=False):
    """器械格（第四格·细则 v1.1 第九条格面三态显式·G-ref 件2）：
    返全部已登记械（含候接态），逐械标三态（候接/在役/退役）；候接械显式标注
    「执行器未挂·不可调」（候接不算在役·格内零编造）；退役械默认不列，
    查询方明示要求时列（含退役=True·查询序落代码层）。零写口零钥值。"""
    gates = set(wgate.load_gates().get(room or '', []))
    out = []
    # 械行「版本」目（家督 A 案裁 2026-12-18·G-ref 件4）：《器械描述规约》第三条九目落地——
    # 版本要素自械册行「版本」目优先，缺则自描述正本指针注记文本提取；既有四键值零改动仅新增目。
    # 行型=描述正本指针注记 不独立列械行（指针非械行·消注记行状态空观感），其版本并入同械械行版本目。
    import re
    if rows is None:
        rows = _rows(os.path.join(DIR, '器械册.jsonl'))
    ver_map = {}
    for j in rows:
        nm = j.get('械名', '')
        if not nm:
            continue
        v = str(j.get('版本') or '')
        if not v:
            note = str(j.get('注记') or '')
            m = re.search(r'版本\s*(v[\d.]+)', note)
            v = m.group(1) if m else ''
            # 拆分名注记归并：注记文本载「承册行「X」」时版本并记册行械名 X（拆分名正本对应原册械行）
            if v:
                m2 = re.search(r'承册行「([^」]+)」', note)
                if m2 and m2.group(1) not in ver_map:
                    ver_map[m2.group(1)] = v
        if v and nm not in ver_map:
            ver_map[nm] = v
    for j in rows:
        if j.get('械名') and j.get('挂接写口') and j.get('行型') != '描述正本指针注记':
            口 = j['挂接写口']
            hit = any(p in 口 for p in gates) if gates else False
            st = str(j.get('状态') or '候接')
            # 三态判定（细则 v1.1 第九条）：候接/在役/退役·候接标「执行器未挂·不可调」·退役默认不列
            if st.startswith('退役'):
                if not 含退役:
                    continue
                三态, 注记 = '退役', '退役械·默认不列（查询方明示要求时列·细则第九条）'
            elif st.startswith('在役'):
                三态 = '在役'
                注记 = '' if hit else '在役但非本房闸层许可·本房不可调（写口许可唯一正本在闸层）'
            else:
                三态, 注记 = '候接', '执行器未挂·不可调（候接不算在役·细则第九条）'
            out.append({'械名': j.get('械名', ''), '版本': ver_map.get(j.get('械名', ''), ''),
                        '三态': 三态, '状态': st, '挂接写口': 口, '本房覆盖': hit,
                        '注记': 注记})
    return {'械行': out,
            '过滤口径': '三态显式（细则 v1.1 第九条）：全部已登记械逐械标三态·候接=执行器未挂·不可调·'
                        '退役默认不列（含退役=True 显式要求时列）；可调=三态在役∧本房覆盖'
                        '（cockpit_write_gates.json·写口许可唯一正本在闸层）',
            '版本口径': '械册行「版本」目→描述正本指针注记提取（第三条九目·M-ref）'}


def _技能格(room=None):
    """技能格（第五格·G-ref 件6·M-ref）：按需查询不并入默认四格返回；
    只返索引行（技能名/版本/状态/依赖械/适用房/正本指针/区 七字段——「区」目承《技能市集上架规约》
    第六条市集索引生效·加目不改目承 G-ref A 案先例·私架行默认「私架」），
    全文一律走附卷通道按需拉取；索引窗口 30 行，窗外登记行不隐匿、标注「窗外存疑」。零全文零钥值零写口。
    视图级去重（G-ref 件1）：同名+同版本+同正本指针视为同一技能，公架行优先只返一行
    （首现位置保留·私架行被顶替不删册·册行零改动）；纯私架技能（无公架行）不受影响仍返原行。"""
    reg = [j for j in _rows(os.path.join(DIR, '技能册.jsonl'))
           if j.get('行型') == '技能登记' and j.get('技能名')]
    out, seen = [], {}
    for j in reg:
        键 = (j.get('技能名', ''), j.get('版本', ''), j.get('正本指针', ''))
        row = {'技能名': j.get('技能名', ''), '版本': j.get('版本', ''), '状态': j.get('状态', ''),
               '依赖械': j.get('依赖械', '无'), '适用房': j.get('适用房', '全房'),
               '正本指针': j.get('正本指针', ''), '区': j.get('区', '私架')}
        pos = seen.get(键)
        if pos is None:
            seen[键] = len(out)
            out.append(row)
        elif out[pos].get('区') != '公架（市集）' and row.get('区') == '公架（市集）':
            out[pos] = row  # 公架行优先顶替（G-ref 件1·视图级去重·册行零改动）
    for pos, row in enumerate(out):
        if pos >= 30:
            row['注记'] = '窗外存疑'
    return {'索引行数': len(out), '索引行': out,
            '口径': 'M-ref 技能格索引·按需查询不并入四格·全文走附卷通道（QY-06）；'
                    '视图级去重（G-ref 件1）：同名+同版本+同正本指针视为同一技能只返一行·'
                    '公架行（区=公架（市集））优先·册行零改动·纯私架技能不受影响'}


def _草稿格(room=None):
    """草稿格（第六格·G-ref 件B·M-ref 卷宗直行登记格式）：文书册收录行索引，
    按登记房与状态过滤（返查询房登记文书·状态目随行），零钥值零实体（文书册只存指针不搬家·
    承薄云指针路由公理）；形制承 M-ref 技能格同款（加目不改目承 G-ref A 案先例）。"""
    reg = [j for j in _rows(os.path.join(DIR, '文书册.jsonl'))
           if j.get('行型') == '收录' and j.get('文号')]
    out = []
    for j in reg:
        rf = str(j.get('登记房') or '')
        if rf != str(room or '') and (room or '') not in rf:
            continue
        out.append({'文号': j.get('文号', ''), '行型名': j.get('行型名', ''), '状态': j.get('状态', ''),
                    '登记房': rf, '正本指针': j.get('正本指针', '')})
    return {'索引行数': len(out), '索引行': out,
            '口径': 'M-ref 草稿格（文书册收录行·第六格）·按登记房与状态过滤·只存指针不搬家·'
                    '卷宗直行承 M-ref（直行注明「卷宗直行·引卷宗卷号」）·零钥值零实体'}


# 册面格本房段注册（细则第三条：专业层按房号注册过滤·通用层全房同构零硬编码清单）。
# r14 书房段承 K-ref件5 D8① 书房只读白名单册面（G-ref 件3 并入总口本房段·席内清单退役改引此处）。
册面注册 = {
    'r14': [
        ('tools/工单登记册.jsonl', '工单登记册'),
        ('tools/写口闸流水.jsonl', '写口闸流水'),
        ('tools/开工检查单留痕.jsonl', '开工检查留痕'),
        ('tools/意向簿.jsonl', '意向簿'),
        ('tools/待议区归档台账.jsonl', '议事厅待议清单'),
    ],
}
# 通用册面索引（全房同构·只返索引与摘要·本体按需拉取）
通用册面 = [
    ('tools/器械册.jsonl', '器械册'),
    ('tools/技能册.jsonl', '技能册'),
    ('tools/文书册.jsonl', '文书册'),
    ('tools/ledger_mirror.jsonl', '法册镜像'),
    ('tools/编制册.jsonl', '编制册'),
]


def _册面格(room=None):
    """册面格（第八格·G-ref 件2·《查政总口升级细则》v1.0 第二条）：
    通用册面索引（全房同构）＋本房注册册面段（细则第三条按房号注册过滤）。
    只返索引与摘要（行数＋最新行时刻），本体按需拉取（薄云指针路由·两层结构纪律）；
    查无如实落码（细则第四条·零脑补）。零写口零钥值。"""
    def _摘要(rel, label):
        rows = _rows(os.path.join(ROOT, rel))
        last = rows[-1] if rows else {}
        return {'册面': label, '指针': rel, '行数': len(rows),
                '最新行时刻': str(last.get('时刻') or last.get('ts') or '')}
    通用 = [_摘要(rel, label) for rel, label in 通用册面]
    本房 = [_摘要(rel, label) for rel, label in 册面注册.get(str(room or ''), [])]
    if not 本房:
        本房 = [{'查无': '本房无注册册面段（如实·零脑补）'}]
    return {'通用段': 通用, '本房段': 本房,
            '口径': '册面格（第八格·细则第二条）：返索引与摘要，本体按需拉取；'
                    '本房段按房号注册过滤（细则第三条）；查无如实（细则第四条）·零写口零钥值'}


def _时格(room=None):
    """时格（第九格·G-ref 件2·《查政总口升级细则》第二条）：当前日期时间唯一正源
    （Asia/Shanghai +08:00·ISO 输出），附最新册面日期比对（工单登记册/写口闸流水最新时刻 vs 当前：
    滞后为常态提示·超前为异常候核）；读口不可用则如实报「时钟不可用」，不得以册面/工单日期推断
    当前日期（书房运行边界第二条修订句）。零写口零钥值。"""
    import re
    try:
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone(timedelta(hours=8)))
        iso = now.isoformat(timespec='seconds')
        today = now.strftime('%Y-%m-%d')
        面 = []
        for rel in ('tools/工单登记册.jsonl', 'tools/写口闸流水.jsonl'):
            rows = _rows(os.path.join(ROOT, rel))
            if rows:
                t = str(rows[-1].get('时刻') or rows[-1].get('ts') or '')
                m = re.search(r'\d{4}-\d{2}-\d{2}', t)
                if m:
                    面.append({'册面': rel, '最新日期': m.group(0)})
        面日期 = max((x['最新日期'] for x in 面), default='')
        if not 面日期:
            比对 = {'结论': '册面日期读不可用（如实·以时格为当前日期唯一正源）', '册面最新日期': ''}
        elif 面日期 < today:
            比对 = {'结论': '册面日期滞后于当前日期（常态·以时格为当前日期唯一正源·不得以册面日期推断）',
                    '册面最新日期': 面日期}
        elif 面日期 == today:
            比对 = {'结论': '册面日期与当前日期同日', '册面最新日期': 面日期}
        else:
            比对 = {'结论': '异常：册面日期超前于当前日期（候核·勿采）', '册面最新日期': 面日期}
        return {'当前时刻': iso, '时区': 'UTC+08:00（Asia/Shanghai）', '当前日期': today,
                '册面日期比对': 比对,
                '口径': '时格（第九格·细则第二条）：当前日期时间唯一正源；读口不可用如实报'
                        '「时钟不可用」·不得以册面日期推断（书房运行边界第二条修订句）·零写口零钥值'}
    except Exception:
        return {'当前时刻': '时钟不可用（如实·零脑补）', '口径': '读口不可用如实回报·不得以册面日期推断'}


# ── 第十一条（v1.2·格目本体分层·统一查询形·G-ref 件2·P-2026-12-24-03 批红）──────
# 面∈{目录,属性,关系,动作,环境} 封死永不增；确需新面属本体层变更走立法面（封死≠焊死·加面门槛高于加类）。
面轴 = ('目录', '属性', '关系', '动作', '环境')

# 别名糖映射母表（第十一条3·附录）：现行九格名保留为别名（七格官方母表＋兼容注两目）。
# 值=类面二元组；册面→册·目录＋关系（母表双面）；时→环境（时格为语境常量非本体对象·
# 环境面唯一现役入口·不参与类轴注册·第四款）。现有调用零破坏。
别名糖 = {
    '身份': ('岗位', '属性'),
    '法度': ('法规', '目录'),
    '资源': ('房', '属性'),
    '器械': ('械', '目录'),  # 含三态属性与写口动作挂接（械·属性／械·动作另注册·母表括注）
    '技能': ('技能', '目录'),
    '册面': ('册', ('目录', '关系')),
    '时': ('时', '环境'),
    # 兼容注：v1.0 时代既有格名路由（不在批红母表七目·细则 v1.2 附录兼容注）
    '草稿': ('文书', '目录'),
    '劳动力': ('劳动力', '属性'),
}

# 类面注册表（开放枚举·按目录注册·新类走目录注册工单执行面·格目一个不加）：
# 目录返索引与指针、属性返本体固有属性、关系返本房关联段、动作返写口挂接可调性
# （薄云指针路由·本体按需拉取）；对账口径：_器械格 原样复用（格械月检消费器零破坏）。
类面注册 = {
    ('械', '目录'): lambda room: _器械格(room),
    ('械', '属性'): lambda room: {'械行': [{'械名': x['械名'], '版本': x['版本'], '三态': x['三态'],
                                       '状态': x['状态']} for x in _器械格(room)['械行']],
                              '口径': '械·属性面（细则 v1.2 第十一条1）：本体固有属性（械名/版本/三态/状态）；'
                                      '可调性见 械·动作（写口挂接）'},
    ('械', '动作'): lambda room: {'械行': [{'械名': x['械名'], '挂接写口': x['挂接写口'],
                                       '本房覆盖': x['本房覆盖'], '三态': x['三态']}
                                      for x in _器械格(room)['械行']],
                              '口径': '械·动作面（细则 v1.2 第十一条1）：写口挂接与本房可调性'
                                      '（写口许可唯一正本在闸层）'},
    ('法规', '目录'): lambda room: _法度格(room),
    ('岗位', '属性'): lambda room: _身份格(room),
    ('房', '属性'): lambda room: _资源格(room),
    ('技能', '目录'): lambda room: _技能格(room),
    ('文书', '目录'): lambda room: _草稿格(room),
    ('劳动力', '属性'): lambda room: _劳动力格(room),
    ('册', '目录'): lambda room: {'通用段': _册面格(room)['通用段'],
                              '口径': '册·目录面（细则 v1.2 第十一条1）：通用册面索引（全房同构·只返索引与摘要）'},
    ('册', '关系'): lambda room: {'本房段': _册面格(room)['本房段'],
                              '口径': '册·关系面（细则 v1.2 第十一条1）：本房注册册面关联段（细则第三条按房号注册）'},
    ('时', '环境'): lambda room: _时格(room),
}


# ── 第六条（械族与执行器形制制度细则 v1.3·list-detail 两态·G-ref 件2·P-2026-12-24-04 批红）──
# 护栏常量照 Lead-X SEARCH 护栏口径（T-2026-12-24 摘录①·形制为体权限拓扑按裁定改造）：
SEARCH_DETAIL_FULL_THRESHOLD = 5    # 命中数 ≤ 此值自动放行 full 详情
SEARCH_MAX_RESULTS_CAP = 20         # 服务端结果钳制上限
SEARCH_RESPONSE_CHAR_CAP = 16000    # 响应字符硬顶

统一回执样例串 = ('success:true+data ｜ success:false+error{code,message,fix[,example]}'
                  '+retryable+tool+meta{tool,elapsed_ms}（统一回执契约·械族细则第四条）')

统一回执样例 = {
    '成功形': {'success': True, 'data': '…'},
    '失败形': {'success': False,
              'error': {'code': 'PARAM_MISSING', 'message': '…', 'fix': '…', 'example': '…'},
              'retryable': True, 'tool': '械名', 'meta': {'tool': '械名', 'elapsed_ms': 0}},
    '口径': '统一回执契约形（械族与执行器形制制度细则第四条·非本械实回执·零编造）；'
            '错误码处置：PARAM_MISSING/PARAM_INVALID 按 fix+example 自纠·NOT_FOUND 先查再试·'
            'PERMISSION_DENIED 不重试走工单法源·UNKNOWN 读详情如实上报',
}


def _械描述正本索引():
    """械名→描述正本路径映射（械册行「描述正本指针注记」行提取·只读·零编造·零钥值）。"""
    import re
    idx = {}
    for j in _rows(os.path.join(DIR, '器械册.jsonl')):
        if j.get('行型') == '描述正本指针注记' and j.get('械名'):
            m = re.search(r'(tools/器械/[^\s·]+?/器械\.yaml)', str(j.get('注记') or ''))
            if m:
                idx[j['械名']] = os.path.join(ROOT, m.group(1).replace('/', os.sep))
    return idx


def _读描述正本(path):
    """描述正本轻量读（顶层 key: value＋缩进块并段·只读·坏件返空·零写口）。"""
    out, 键 = {}, None
    try:
        for ln in open(path, encoding='utf-8'):
            s = ln.rstrip('\n')
            if not s.strip() or s.strip().startswith('#'):
                continue
            if not s.startswith((' ', '\t')):
                if ':' in s:
                    k, _, v = s.partition(':')
                    键 = k.strip()
                    out[键] = v.strip()
                else:
                    键 = None
            elif 键:
                out[键] = (out[键] + '；' + s.strip()) if out.get(键) else s.strip()
    except Exception:
        return {}
    return out


def _械行compact(r, 参数名=''):
    """compact 行＝定位字段＋参数名（细则第六条1·宜浏览）。"""
    return {'械名': r.get('械名', ''), '版本': r.get('版本', ''), '三态': r.get('三态', ''),
            '挂接写口': r.get('挂接写口', ''), '本房覆盖': r.get('本房覆盖', False),
            '参数名': 参数名}


def _械面两态(room, detail='compact'):
    """list-detail 两态（械族与执行器形制制度细则第六条·G-ref 件2）：
    compact＝定位字段＋参数名（宜浏览）；full＝九目全字段＋参数要目＋入口点＋回执样例
    （一跳取全·消除「查目录→翻册」第三跳）；命中≤5 自动 full；结果钳 20；
    响应字符硬顶 16K（超顶逐级降级 full→compact→纯目录·照 SEARCH「体积超硬顶自动降级」口径）。
    只读械册与描述正本·零写口零钥值。detail 形参缺省承旧形零破坏（细则第六条3 零改动条款优先），
    两态经显式 detail 激活·compact 为两态缺省档。"""
    import re
    base = _器械格(room)
    rows = list(base['械行'])
    命中 = len(rows)
    eff = 'full' if (detail == 'full' or 命中 <= SEARCH_DETAIL_FULL_THRESHOLD) else 'compact'
    钳注记 = ''
    if 命中 > SEARCH_MAX_RESULTS_CAP:
        rows = rows[:SEARCH_MAX_RESULTS_CAP]
        钳注记 = '结果钳 %d（命中 %d 行·超出 %d 行未列·照 SEARCH 服务端钳制口径）' % (
            SEARCH_MAX_RESULTS_CAP, 命中, 命中 - SEARCH_MAX_RESULTS_CAP)
    正本 = _械描述正本索引()
    册行map = {j.get('械名', ''): j for j in _rows(os.path.join(DIR, '器械册.jsonl'))
               if j.get('械名') and j.get('挂接写口') and j.get('行型') != '描述正本指针注记'}

    def _参数名(械名):
        p = 正本.get(械名)
        d = _读描述正本(p) if p else {}
        签 = str(d.get('参数要目') or '')
        if 签:
            m = re.search(r'签名[:：]\s*([^；\n]+)', 签)
            return (m.group(1).strip() if m else 签[:80])
        要 = str(册行map.get(械名, {}).get('参数要目') or '')
        return 要.split('；')[0][:80] if 要 else '未载（如实·零脑补）'

    if eff == 'compact':
        out = [_械行compact(r, _参数名(r.get('械名', ''))) for r in rows]
    else:
        out = []
        for r in rows:
            full = dict(r)  # 械面定位字段全带（械名/版本/三态/状态/挂接写口/本房覆盖/注记）
            册行 = 册行map.get(r.get('械名', ''), {})
            for k, v in 册行.items():  # 九目全字段（械册行全键·M-ref）
                full.setdefault(k, v)
            p = 正本.get(r.get('械名', ''))
            d = _读描述正本(p) if p else {}
            if d:
                full['入口点'] = d.get('入口点', '')
                full['描述正本参数要目'] = d.get('参数要目', '')
                full['描述正本指针'] = p
            else:
                full['入口点'] = ''
                full['描述正本参数要目'] = 册行.get('参数要目', '')
                full['描述正本指针'] = '械册未载描述正本指针注记（如实·零脑补）'
            full['回执样例'] = 统一回执样例串
            out.append(full)
    回执 = {'械行': out, 'detail': eff, '命中数': 命中, '返行数': len(out),
            '两态口径': 'list-detail 两态（械族细则第六条·G-ref 件2）：'
                        'compact=定位字段＋参数名·full=九目全字段＋参数要目＋入口点＋回执样例一跳取全；'
                        '命中≤%d 自动 full·结果钳 %d·响应硬顶 %d 字符（超顶逐级降级）' % (
                            SEARCH_DETAIL_FULL_THRESHOLD, SEARCH_MAX_RESULTS_CAP,
                            SEARCH_RESPONSE_CHAR_CAP)}
    if eff == 'full':
        回执['回执样例'] = 统一回执样例  # 契约级样例回执级一份·行内承契约串·消逐行冗余
    if 钳注记:
        回执['钳注记'] = 钳注记
    # 响应字符硬顶 16K（超顶逐级降级 full→compact→纯目录）
    for 级 in ('full', 'compact', '目录'):
        blob = json.dumps({'room': room, '类': '械', '面': '目录', '回执': 回执}, ensure_ascii=False)
        if len(blob) <= SEARCH_RESPONSE_CHAR_CAP:
            break
        if 级 == 'full':
            回执['械行'] = [_械行compact(r, _参数名(r.get('械名', '')))
                           for r in base['械行'][:SEARCH_MAX_RESULTS_CAP]]
            回执['detail'] = 'compact'
            回执['降级注记'] = '响应超 %d 字符·full 降级 compact（照 SEARCH 自动降级口径）' % SEARCH_RESPONSE_CHAR_CAP
        elif 级 == 'compact':
            回执['械行'] = [{'械名': r.get('械名', ''), '三态': r.get('三态', '')}
                           for r in base['械行'][:SEARCH_MAX_RESULTS_CAP]]
            回执['detail'] = '目录'
            回执['降级注记'] = '响应超 %d 字符·compact 降级纯目录（照 SEARCH「体积超硬顶自动降级」口径）' % SEARCH_RESPONSE_CHAR_CAP
    return 回执


def _本体兜底(room, 类, 面):
    """本体四问兜底（第十一条2）：类/面查无如实回「查无」＋意向登记入簿（零脑补·细则第四条）。
    意向登记承书房唯一写口先例（K-ref件5 D8①·意向簿.jsonl 行型=意向行·只加行零覆盖）。"""
    from datetime import datetime, timezone, timedelta
    行 = {'行型': '意向行',
          '时刻': datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S'),
          '意向': '查政统一形查无：类=%s·面=%s' % (类, 面),
          '登记席': '查政总口·本体四问兜底（细则 v1.2 第十一条2）',
          '指针': 'tools/待议区归档台账.jsonl（议事厅待议清单·指针互通候议）',
          '状态': '查无意向',
          '凭据': '查政总口兜底纪律（细则 v1.2 第十一条·G-ref 件2）'}
    try:
        with open(os.path.join(DIR, '意向簿.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(行, ensure_ascii=False) + '\n')
        在簿 = True
    except Exception:
        在簿 = False
    return {'room': room, '类': 类, '面': 面,
            '查无': '本体类未注册（如实·零脑补·细则第四条）',
            '本体四问': '先答查的是哪类实体、取哪个面——多为新类旧面，新类走目录注册（工单执行面），格目一个不加',
            '现役注册类': sorted({k[0] for k in 类面注册}),
            '面轴': list(面轴),
            '意向登记': '已入簿 tools/意向簿.jsonl（行型=意向行·状态=查无意向）' if 在簿
                    else '入簿失败（如实回报·候人工核）'}


def query(room, 类=None, 面=None, detail=None):
    """统一查询形（细则 v1.2 第十一条）＋别名糖旧形零破坏兼容＋list-detail 两态（械族细则 v1.3 第六条·G-ref 件2）：
    query(room)＝旧形默认四格；query(room,格)（格∈九格别名·面缺省）＝旧形返 {'room','格':{...}}
    （书房/MCP 既有二参位置调用零破坏）；query(room,类,面)＝统一形返 {'room','类','面','回执'}；
    query(room,类,面,detail∈{compact,full})＝械·目录面两态（compact=定位字段＋参数名·full=九目全字段
    ＋参数要目＋入口点＋回执样例一跳取全·命中≤5 自动 full·结果钳 20·响应硬顶 16K）。
    detail 形参缺省承旧形零破坏（械族细则第六条3 零改动条款优先·两态经显式 detail 激活）；
    类已知面缺省→'目录'（目录返指针·本体按需拉取）。面轴∈{目录,属性,关系,动作,环境} 封死
    （面轴外报错·确需新面走立法面）；类未知走本体四问兜底（如实查无＋意向登记入簿·零脑补）。
    零写口零钥值（唯一写＝意向登记通道·承 D8① 先例）。"""
    room = room or 'r14'
    if 类 is None:
        fn = {'身份': _身份格, '法度': _法度格, '资源': _资源格, '器械': _器械格}
        return {'room': room, '格': {k: fn[k](room) for k in 四格}}
    if 面 is None and 类 in 九格:
        fn = {'身份': _身份格, '法度': _法度格, '资源': _资源格, '器械': _器械格,
              '技能': _技能格, '草稿': _草稿格, '劳动力': _劳动力格,
              '册面': _册面格, '时': _时格}
        return {'room': room, '格': {类: fn[类](room)}}
    # 统一形：别名糖解包 → 类面二元组（显式面优先于母表缺省面）
    if 类 in 别名糖:
        tgt, tgt面 = 别名糖[类]
        if 面 is None and isinstance(tgt面, tuple):
            # 册面→册·目录＋关系（母表双面别名·一次返两段）
            full = _册面格(room)
            return {'room': room, '类': tgt, '面': '目录＋关系',
                    '回执': {'通用段': full['通用段'], '本房段': full['本房段']},
                    '口径': '别名糖「册面」＝册·目录＋关系（细则 v1.2 附录母表）'}
        if 面 is None:
            类, 面 = tgt, tgt面
        else:
            类 = tgt
    if 类 == '环境':
        类, 面 = '时', '环境'  # 环境面唯一现役入口＝时格（第四款·不参与类轴注册）
    if 面 is not None and 面 not in 面轴:
        return {'room': room, '类': 类, '面': 面,
                'error': '面轴封死（细则 v1.2 第十一条1）：面 ∈ {目录,属性,关系,动作,环境}，'
                         '「%s」不在面轴；确需新面属本体层变更走立法面' % 面}
    if 面 is None:
        面 = '目录'
    if 类 == '时' and 面 != '环境':
        return {'room': room, '类': 类, '面': 面,
                'error': '时格为语境常量非本体对象（第四款）：环境面唯一现役入口，面=%s 不适用' % 面}
    键 = (类, 面)
    if 键 in 类面注册:
        if detail is not None and 键 == ('械', '目录'):
            if detail not in ('compact', 'full'):
                return {'room': room, '类': 类, '面': 面,
                        'error': 'detail 参数非法（械族细则第六条）：detail ∈ {compact, full}；'
                                 '缺省承旧形零破坏（械族细则第六条3）'}
            return {'room': room, '类': 类, '面': 面, '回执': _械面两态(room, detail)}
        回执 = 类面注册[键](room)
        if detail is not None and isinstance(回执, dict):
            回执['两态注记'] = '两态现役面仅 械·目录（械族细则第六条·本面承旧形）'
        return {'room': room, '类': 类, '面': 面, '回执': 回执}
    return _本体兜底(room, 类, 面)


if __name__ == '__main__':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    r = sys.argv[1] if len(sys.argv) > 1 else 'r4'
    g = sys.argv[2] if len(sys.argv) > 2 else None
    m = sys.argv[3] if len(sys.argv) > 3 else None
    d = sys.argv[4] if len(sys.argv) > 4 else None
    print(json.dumps(query(r, g, m, d), ensure_ascii=False, indent=1))
