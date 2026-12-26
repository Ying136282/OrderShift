# origin: winner234/tools/mcp查政server.py · washed per OS-2026-12-23-01 §8
# wash notes: no sensitive hits; mechanism unchanged

# -*- coding: utf-8 -*-
"""MCP 查政只读 server（stdio 型 · 零网络监听 · 零钥值 · 零写口）
法源：《器械描述规约（首部）》#199 第七条（MCP 闸后原则——只读械可封 MCP 供跨机消费·MCP 不是新闸门不得绕闸）
      · 契约口径 MT-06（yaml 九目）· MT-07（技能格索引口径）
凭据：GD-2026-12-18-13 件1 · 零密钥零钥值（规约第三条）
纪律：只读两工具（query_fourgrid / query_skillgrid）转发 tools/查政.py 既有只读口，零写口零 POST 零网络监听；
      每次调用追加工单登记册同目录 读口检索流水.jsonl 一行（label=MCP·只加行）；
      进程零常驻（stdio 随宿主起停）·本械不经 proxy 装载注册表（装载豁免·器械.yaml 状态目载明）。
"""
import datetime
import json
import os
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
if DIR not in sys.path:
    sys.path.insert(0, DIR)

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("mcp查政")


def _流水(房, 格, 工具):
    """落读口检索流水一行（label=MCP·只加行·零钥值）。"""
    row = {
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "label": "MCP",
        "械": "mcp查政",
        "工具": 工具,
        "房": 房,
        "格": 格,
        "凭据": "GD-2026-12-18-13",
    }
    with open(os.path.join(DIR, "读口检索流水.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


@mcp.tool()
def query_fourgrid(房: str, 格: str = "") -> dict:
    """查政四格只读查询（身份/法度/资源/器械）。格=身份|法度|资源|器械 返单格；缺省返全四格。法度格只返索引行，全文走附卷通道（QY-04~06）。"""
    import 查政

    _流水(房, 格 or "全四格", "query_fourgrid")
    return 查政.query(房, 格 or None)


@mcp.tool()
def query_skillgrid(房: str) -> dict:
    """查政技能格只读查询（技能册索引行·MT-07 口径·按需查询不并入四格）。"""
    import 查政

    _流水(房, "技能", "query_skillgrid")
    return 查政.query(房, "技能")


if __name__ == "__main__":
    mcp.run(transport="stdio")
