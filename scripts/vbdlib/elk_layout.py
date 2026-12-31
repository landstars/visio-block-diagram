# -*- coding: utf-8 -*-
"""ELK（Eclipse Layout Kernel）布局后端 —— layered + 正交布线。

把"对齐、层间距、正交通道分配、端口排序"这些全局优化交给 Eclipse Layout
Kernel（elkjs，Node 端运行），Python 端负责：
  1. 量字定框（沿用经典引擎 _measure_node，保证 Visio 不折行）；
  2. 固定模块（分组标 "data": {"fixed": true}，如 SoM）由 Python 预排内部
     堆叠（成员竖排、端口等距对称、内部连线 0/2 折直连），作为一个带边侧
     端口的"大节点"交给 ELK —— 分层算法天然排不好"竖向电源/存储链"，
     固定模块是工程框图的标准做法（模块内布局定死，模块间交给全局布局）；
  3. 外部连线接到固定模块的边框端口，ELK 只负责模块间的通道与对齐，
     边框 → 器件的一小段由 Python 按同 y/x 直线补齐；
  4. 结果映射回 Box / Route，复用现有渲染（vsdx/svg）与体检（lint）管线。

依赖：Node.js ≥16 + `npm i elkjs`（skill 根目录）。不可用时上层回退经典引擎。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from . import style as S
from .geom import Box
from .layout import LayoutResult, _merge_style, _measure_node
from .model import Spec
from .route import Route, simplify_polyline, _place_labels
from .text import line_height_pt, text_width_in

PX = 100.0                                  # ELK 坐标：1in = 100px
_SIDE = {"left": "WEST", "right": "EAST", "top": "NORTH", "bottom": "SOUTH"}
_DIR = {"LR": "RIGHT", "TB": "DOWN"}

_ROOT = Path(__file__).resolve().parents[2]         # skill 根目录
_BRIDGE = _ROOT / "scripts" / "elk" / "bridge.js"

PORT_MARGIN = 0.16
PORT_PITCH_MAX = 0.34


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for p in (r"C:/Program Files/nodejs/node.exe",
              "/usr/local/bin/node", "/usr/bin/node"):
        if os.path.exists(p):
            return p
    return None


def available() -> tuple[bool, str]:
    if not _node_bin():
        return False, "未找到 Node.js（需要 Node ≥16）"
    if not _BRIDGE.exists():
        return False, "缺少 scripts/elk/bridge.js"
    if not (_ROOT / "node_modules" / "elkjs").exists():
        return False, "未安装 elkjs（在 skill 根目录执行: npm i elkjs）"
    return True, "node + elkjs"


def _pos_on_side(side: str, posv: float, wp: float, hp: float) -> tuple:
    """沿边侧的 1D 位置 → 端口 (x, y)（相对框左上，像素）。"""
    if side == "WEST":
        return (0.0, posv)
    if side == "EAST":
        return (wp, posv)
    if side == "NORTH":
        return (posv, 0.0)
    return (posv, hp)


def _side_for(spec, e, is_src: bool, col: dict, row: dict, owner: dict) -> str | None:
    """端口边侧：显式 exit/enter 优先；否则按 col/row 推断（横向为主）。"""
    exp = e.exit if is_src else e.enter
    if exp in _SIDE:
        return _SIDE[exp]
    a = owner[(id(e), is_src)]
    b = owner[(id(e), not is_src)]
    ca, cb = col.get(a), col.get(b)
    ra, rb = row.get(a), row.get(b)
    if ca is not None and cb is not None and ca != cb:
        return "EAST" if cb > ca else "WEST"
    if ra is not None and rb is not None and abs(rb - ra) > 1e-9:
        return "SOUTH" if rb > ra else "NORTH"
    return "EAST" if is_src else "WEST"


def _distribute(n: int, length: float) -> list:
    """等间距、关于中心对称的 1D 位置序列（英寸）。"""
    usable = max(0.0, length - 2 * PORT_MARGIN)
    if n <= 1:
        return [length / 2.0]
    pitch = min(PORT_PITCH_MAX, usable / (n - 1)) if usable > 0 else 0.0
    start = length / 2.0 - pitch * (n - 1) / 2.0
    return [start + i * pitch for i in range(n)]


def _sort_key(side, other, col, row, ekey):
    r = row.get(other)
    c = col.get(other)
    if side in ("WEST", "EAST"):
        return ((r if r is not None else 0), (c if c is not None else 0), ekey)
    return ((c if c is not None else 0), (r if r is not None else 0), ekey)


# ---------------------------------------------------------------------------
# 固定模块（fixed 分组）的内部预排
# ---------------------------------------------------------------------------

class FixedModule:
    """成员竖排、内部连线自算的"预装配模块"。box 为模块外框（含标题带）。"""

    def __init__(self, gid, g, members, st, sizes, spec_edges):
        self.gid = gid
        self.g = g
        self.st = st
        self.sizes = sizes
        self.members = sorted(members, key=lambda n: ((n.row if n.row is not None else 0),
                                                      (n.col if n.col is not None else 0), n.id))
        pad = float(st["group_pad"])
        self.pad = pad
        self.title_h = float(st["group_title_h"])
        self.content_w = max(sizes[m.id][0] for m in self.members)
        self.w = self.content_w + 2 * pad
        gap_y = float(st["gap_y"])
        vpad = float(st.get("vert_gap_pad", 0.0) or 0.0)
        idset = {m.id for m in self.members}
        self.positions = {}
        y = self.title_h + 0.06
        for i, m in enumerate(self.members):
            w, h = sizes[m.id]
            self.positions[m.id] = ((self.w - w) / 2.0, y)
            y += h
            if i < len(self.members) - 1:
                nxt = self.members[i + 1]
                extra = 0.0
                for e in spec_edges:
                    pair = {e.src, e.dst}
                    if pair == {m.id, nxt.id} and e.label:
                        extra = max(extra, vpad)
                y += gap_y + extra
        self.h = y + pad
        self.content_x0 = min(self.positions[m.id][0] for m in self.members)
        self.content_x1 = max(self.positions[m.id][0] + sizes[m.id][0] for m in self.members)
        self.abs_origin = (0.0, 0.0)

    def member_ports(self, edges_here, col, row, owner, spec):
        """{(key,is_src): (side, (px,py))}：成员端口在模块坐标系里的位置。"""
        by_node_side = defaultdict(list)
        for (e, is_src, nid) in edges_here:
            side = _side_for(spec, e, is_src, col, row, owner)
            by_node_side[(nid, side)].append((e, is_src))
        out = {}
        for (nid, side), lst in by_node_side.items():
            m = next(x for x in self.members if x.id == nid)
            w, h = self.sizes[nid]
            mx, my = self.positions[nid]
            exp_pos = {}
            for (e, is_src) in lst:
                f = e.exit_at if is_src else e.enter_at
                if isinstance(f, (int, float)) and not isinstance(f, bool):
                    exp_pos[e.key] = max(0.0, min(1.0, float(f))) * (h if side in ("WEST", "EAST") else w)
            free = [x for x in lst if x[0].key not in exp_pos]
            free.sort(key=lambda item: _sort_key(side, owner[(id(item[0]), not item[1])],
                                                 col, row, item[0].key))
            dist = _distribute(len(free), h if side in ("WEST", "EAST") else w)
            for (e, is_src), posv in zip(free, dist):
                exp_pos[e.key] = posv
            for (e, is_src) in lst:
                posv = exp_pos[e.key]
                if side in ("WEST", "EAST"):
                    px = mx if side == "WEST" else mx + w
                    py = my + posv
                else:
                    px = mx + posv
                    py = my if side == "NORTH" else my + h
                out[(e.key, is_src)] = (side, (px, py))
        return out

    def _gap_band(self, a_id, b_id):
        ia = next(i for i, m in enumerate(self.members) if m.id == a_id)
        ib = next(i for i, m in enumerate(self.members) if m.id == b_id)
        lo, hi = min(ia, ib), max(ia, ib)
        y_top = self.positions[self.members[lo].id][1] + self.sizes[self.members[lo].id][1]
        y_bot = self.positions[self.members[hi].id][1]
        return (y_top + y_bot) / 2.0

    def _blocked_bands(self, skip):
        out = []
        for m in self.members:
            if m.id in skip:
                continue
            mx, my = self.positions[m.id]
            w, h = self.sizes[m.id]
            out.append((my, my + h, mx, mx + w))
        return out

    def internal_routes(self, int_edges, mports):
        """[(key, points_rel, label_xy)]；坐标相对模块左上（英寸）。"""
        res = []
        sizes = self.sizes
        for (e, s_id, t_id) in int_edges:
            s_side, (sx, sy) = mports[(e.key, True)]
            t_side, (tx, ty) = mports[(e.key, False)]
            pts = [(sx, sy)]
            if s_side in ("NORTH", "SOUTH") and t_side in ("NORTH", "SOUTH"):
                lo, hi = (min(sy, ty), max(sy, ty))
                blocked = [(b0, b1) for (b0, b1, _, _) in self._blocked_bands({s_id, t_id})
                           if b1 > lo + 1e-6 and b0 < hi - 1e-6]
                blocked_x = [(x0, x1) for (b0, b1, x0, x1) in self._blocked_bands({s_id, t_id})
                             if b1 > lo + 1e-6 and b0 < hi - 1e-6]
                clear = all(not (x0 - 0.06 <= sx <= x1 + 0.06) for (x0, x1) in blocked_x)
                if abs(sx - tx) < 0.02 and clear:
                    tx = sx                                   # 0 折直连（微差吸附）
                    pts.append((tx, ty))
                elif clear:
                    gap_y = self._gap_band(s_id, t_id)       # 两成员之间的缝里转 Z
                    pts.append((sx, gap_y))
                    pts.append((tx, gap_y))
                    pts.append((tx, ty))
                else:
                    chan = self._channel_x(blocked_x)        # 绕外侧车道
                    ym0, ym1 = min(sy, ty), max(sy, ty)
                    pts.append((chan, sy))
                    pts.append((chan, ty))
                    pts.append((tx, ty))
                    del ym0, ym1
            else:
                pts.append((tx, ty))
            clean = [pts[0]]
            for p in pts[1:]:
                if abs(p[0] - clean[-1][0]) > 1e-6 or abs(p[1] - clean[-1][1]) > 1e-6:
                    clean.append(p)
            res.append((e.key, clean, None))
        return res

    def _channel_x(self, blocked_x):
        cands = [self.content_x0 - 0.12, self.content_x1 + 0.12,
                 self.content_x0 - 0.24, self.content_x1 + 0.24]
        for c in cands:
            if all(not (x0 - 0.06 <= c <= x1 + 0.06) for (x0, x1) in blocked_x):
                return c
        return cands[0]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def build(spec: Spec):
    """返回 (LayoutResult, routes, warnings)。"""
    st = _merge_style(spec)
    S.reset_fonts()
    if spec.fonts:
        if spec.fonts.get("ascii"):
            S.FONT_ASCII = spec.fonts["ascii"]
        if spec.fonts.get("cjk"):
            S.FONT_CJK = spec.fonts["cjk"]
    if (spec.style or {}).get("font_ascii"):
        S.FONT_ASCII = spec.style["font_ascii"]
    if (spec.style or {}).get("font_cjk"):
        S.FONT_CJK = spec.style["font_cjk"]
    st.setdefault("font_size", S.SIZE_NODE)
    st.setdefault("sub_size", S.SIZE_NODE_SUB)
    st.setdefault("edge_size", S.SIZE_EDGE)
    st.setdefault("group_size", S.SIZE_GROUP)
    st["pad_x"] = float(st.get("pad_x", 0.24))
    st["pad_y"] = float(st.get("pad_y", 0.12))
    st["gap_x"] = float(st.get("gap_x", 0.50))
    st["gap_y"] = float(st.get("gap_y", 0.26))
    st["group_pad"] = float(st.get("group_pad", 0.14))
    st["group_title_h"] = float(st.get("group_title_h", 0.22))
    st["margin_x"] = float(st.get("margin_x", 0.40))
    st["margin_top"] = float(st.get("margin_top", 0.60))
    st["margin_bottom"] = float(st.get("margin_bottom", 0.44))

    sizes = {n.id: _measure_node(n, st) for n in spec.nodes}
    palette = S.get_palette(spec.palette)
    warnings: list[str] = []

    groups_by_id = {g.id: g for g in spec.groups}
    col = {n.id: (int(n.col) if n.col is not None else None) for n in spec.nodes}
    row = {n.id: (float(n.row) if n.row is not None else None) for n in spec.nodes}
    node_of = {n.id: n for n in spec.nodes}
    def _is_fixed(g):
        d = getattr(g, "data", {}) or {}
        return bool(d.get("fixed") or (d.get("data") or {}).get("fixed"))
    fixed_ids = {g.id for g in spec.groups if _is_fixed(g)}

    # ---- 端点归属：固定模块的成员端点 → 模块边框（对外）或成员（内部） ----
    owner = {}
    endpoint = {}                    # (key, is_src) -> (gnode, member or None, explicit_group)
    for e in spec.edges:
        for is_src in (True, False):
            nid0 = e.src if is_src else e.dst
            on_group = (e.exit_on == "group") if is_src else (e.enter_on == "group")
            gnode = nid0
            member = None
            explicit = False
            if on_group:
                n = node_of.get(nid0)
                if n is not None and n.group in groups_by_id:
                    gnode, member, explicit = n.group, None, True
            elif nid0 in fixed_ids or (node_of.get(nid0) and node_of[nid0].group in fixed_ids):
                gid = nid0 if nid0 in fixed_ids else node_of[nid0].group
                other = e.dst if is_src else e.src
                other_gid = other if other in fixed_ids else (
                    node_of[other].group if node_of.get(other) else None)
                if other_gid == gid:
                    gnode, member = nid0, nid0          # 内部边：端点保持成员本身
                else:
                    gnode, member = gid, nid0           # 隐式对外：边框端口对齐成员端口
            owner[(id(e), is_src)] = gnode
            endpoint[(e.key, is_src)] = (gnode, member, explicit)

    fixed_mods = {}
    for gid in fixed_ids:
        mem = [n for n in spec.nodes if n.group == gid]
        fixed_mods[gid] = FixedModule(gid, groups_by_id[gid], mem, st, sizes, spec.edges)

    # ---- 边分类 ----
    int_by_mod = defaultdict(list)
    ext_edges = []
    for e in spec.edges:
        (gs, ms, ex_s) = endpoint[(e.key, True)]
        (gt, mt, ex_t) = endpoint[(e.key, False)]
        if ms and mt and ms != mt and node_of[ms].group == node_of[mt].group \
                and node_of[ms].group in fixed_ids:
            int_by_mod[node_of[ms].group].append((e, ms, mt))
        else:
            ext_edges.append((e, gs, gt))

    # ---- 固定模块：成员端口 / 对外边框端口 ----
    mod_ports = {}
    fixed_port_defs = defaultdict(list)        # gid -> [(edge, is_src, side, (x,y)px)]
    for gid in fixed_ids:
        fm = fixed_mods[gid]
        here = []
        for (e, s_id, t_id) in int_by_mod[gid]:
            here.append((e, True, s_id))
            here.append((e, False, t_id))
        for (e, gs, gt) in ext_edges:
            (gn_s, mem_s, exp_s) = endpoint[(e.key, True)]
            (gn_t, mem_t, exp_t) = endpoint[(e.key, False)]
            if gs == gid and mem_s and not exp_s:
                here.append((e, True, mem_s))
            if gt == gid and mem_t and not exp_t:
                here.append((e, False, mem_t))
        mports = fm.member_ports(here, col, row, owner, spec)
        mod_ports[gid] = mports
        seen = set()
        # 显式 exit_on/enter_on="group"：端口在边框上（exit_at 按模块宽高分位），不连到成员
        for gid2 in ():
            pass
        for e in spec.edges:
            for is_src in (True, False):
                (gn, mem, exp) = endpoint[(e.key, is_src)]
                if gn == gid and exp:
                    side = _side_for(spec, e, is_src, col, row, owner)
                    f = e.exit_at if is_src else e.enter_at
                    if isinstance(f, (int, float)) and not isinstance(f, bool):
                        f = max(0.0, min(1.0, float(f)))
                    else:
                        f = 0.5
                    posv = f * (fm.w if side in ("NORTH", "SOUTH") else fm.h)
                    bpos = _pos_on_side(side, posv, fm.w * PX, fm.h * PX)
                    bpos = (bpos[0] / PX, bpos[1] / PX)
                    fixed_port_defs[gid].append((e, is_src, side, bpos))
        # 隐式对外：边框端口对齐成员端口
        for (e, is_src, nid) in here:
            k = (e.key, is_src)
            if k in seen or k not in mports:
                continue
            seen.add(k)
            (gs, ms, _) = endpoint[(e.key, True)]
            (gt, mt, _) = endpoint[(e.key, False)]
            internal = (ms and mt and node_of[ms].group == node_of[mt].group
                        and node_of[ms].group in fixed_ids)
            if internal:
                continue
            side, (px, py) = mports[k]
            bpos = ((0.0 if side == "WEST" else fm.w, py) if side in ("WEST", "EAST")
                    else (px, 0.0 if side == "NORTH" else fm.h))
            fixed_port_defs[gid].append((e, is_src, side, bpos))

    # ---- 图构建 ----
    members_of: dict[str, list] = {gid: [] for gid in groups_by_id}
    root_members: list = []
    for n in spec.nodes:
        if n.id in fixed_ids:
            continue
        (members_of[n.group] if n.group in groups_by_id else root_members).append(n)
    for gid, g in groups_by_id.items():
        parent = getattr(g, "parent", None)
        if parent and parent in groups_by_id:
            members_of[parent].append(g)
        else:
            root_members.append(g)

    def gpadding(gid: str) -> str:
        pad = float(st["group_pad"]) * PX
        top = float(st["group_title_h"]) * PX + 8.0
        return "[top=%.0f,left=%.0f,bottom=%.0f,right=%.0f]" % (top, pad, pad, pad)

    node_ports = defaultdict(list)
    node_port_id = {}
    node_side_list = defaultdict(list)
    for (e, gs, gt) in ext_edges:
        for is_src, gn in ((True, gs), (False, gt)):
            if gn in fixed_ids:
                continue
            side = _side_for(spec, e, is_src, col, row, owner)
            other = owner[(id(e), not is_src)]
            node_side_list[(gn, side)].append((e, is_src, other))
    for (nid, side), lst in node_side_list.items():
        w, h = sizes[nid]
        wp, hp = w * PX, h * PX
        length = (hp if side in ("WEST", "EAST") else wp) / PX
        lst2 = sorted(lst, key=lambda item: _sort_key(side, item[2], col, row, item[0].key))
        dist = _distribute(len(lst2), length)
        for (e, is_src, other), posv in zip(lst2, dist):
            x, y = _pos_on_side(side, posv * PX, wp, hp)
            pid = "p:%s:%s" % (e.key, "s" if is_src else "t")
            node_port_id[(e.key, is_src)] = pid
            node_ports[nid].append({"id": pid, "width": 1.0, "height": 1.0,
                                    "x": x, "y": y,
                                    "layoutOptions": {"elk.port.side": side}})

    def node_json(n) -> dict:
        w, h = sizes[n.id]
        d = {"id": n.id, "width": w * PX, "height": h * PX}
        ports = node_ports.get(n.id)
        if ports:
            d["ports"] = ports
            d["layoutOptions"] = {"elk.portConstraints": "FIXED_POS"}
        return d

    def fixed_json(gid: str) -> dict:
        fm = fixed_mods[gid]
        d = {"id": gid, "width": fm.w * PX, "height": fm.h * PX,
             "layoutOptions": {"elk.portConstraints": "FIXED_POS"}}
        ports = []
        for (e, is_src, bside, bpos) in fixed_port_defs[gid]:
            ports.append({"id": "p:%s:%s" % (e.key, "s" if is_src else "t"),
                          "width": 1.0, "height": 1.0,
                          "x": bpos[0] * PX, "y": bpos[1] * PX,
                          "layoutOptions": {"elk.port.side": bside}})
        d["ports"] = ports
        return d

    def group_json(gid: str) -> dict:
        g = groups_by_id[gid]
        d = {"id": gid, "layoutOptions": {"elk.padding": gpadding(gid)}}
        kids = []
        for m in members_of[gid]:
            if isinstance(m, str) or m.id in groups_by_id:
                mgid = m if isinstance(m, str) else m.id
                kids.append(fixed_json(mgid) if mgid in fixed_ids else group_json(mgid))
            else:
                kids.append(node_json(m))
        d["children"] = kids
        return d

    children = []
    for m in root_members:
        if isinstance(m, str) or m.id in groups_by_id:
            mgid = m if isinstance(m, str) else m.id
            children.append(fixed_json(mgid) if mgid in fixed_ids else group_json(mgid))
        else:
            children.append(node_json(m))

    def _near_col(e):
        """相邻列之间的横向边：层距必须容得下标签，否则标签没地方放。"""
        ca = col.get(e.src); cb = col.get(e.dst)
        if ca is None or cb is None or abs(cb - ca) != 1:
            return False
        return _side_for(spec, e, True, col, row, owner) in ("EAST", "WEST")

    edge_json = []
    for (e, gs, gt) in ext_edges:
        s_pid = ("p:%s:s" % e.key) if gs in fixed_ids else node_port_id[(e.key, True)]
        t_pid = ("p:%s:t" % e.key) if gt in fixed_ids else node_port_id[(e.key, False)]
        ej = {"id": e.key, "sources": [s_pid], "targets": [t_pid]}
        if False and e.label and _near_col(e):
            # 只有"相邻列之间的短横向边"才让 ELK 为标签预留层距；
            # 长边（跨多列/竖直）沿线处处可放标签，交给经典放置器，避免层距被撑宽。
            ew = text_width_in(e.label, st["edge_size"]) * PX + 10.0
            eh = line_height_pt(st["edge_size"]) / 72.0 * PX + 2.0
            ej["labels"] = [{"text": e.label, "width": ew, "height": eh}]
        edge_json.append(ej)

    graph = {"id": "root", "children": children, "edges": edge_json}

    between = float(st["gap_x"]) * PX
    opts = {
        "elk.algorithm": "layered",
        "elk.direction": _DIR.get(spec.direction, "RIGHT"),
        "elk.hierarchyHandling": "INCLUDE_CHILDREN",
        "elk.edgeRouting": "ORTHOGONAL",
        "elk.layered.spacing.nodeNodeBetweenLayers": "%.0f" % between,
        "elk.spacing.nodeNode": "%.0f" % (float(st["gap_y"]) * PX),
        "elk.layered.spacing.exteriorGroupNodeBetweenLayers": "16",
        "elk.spacing.edgeNode": "8",
        "elk.spacing.edgeEdge": "6",
        "elk.layered.nodePlacement.strategy": str(st.get("elk_nodePlacement", "BRANDES_KOEPF")),
        "elk.layered.compaction.postCompaction.strategy": "EDGE_LENGTH",
        "elk.padding": "[top=4,left=4,bottom=4,right=4]",
    }

    ok, info = available()
    if not ok:
        raise RuntimeError("ELK 后端不可用：%s" % info)
    payload = json.dumps({"graph": graph, "options": opts}).encode("utf-8")
    proc = subprocess.run([_node_bin(), str(_BRIDGE)], input=payload,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    try:
        res = json.loads(proc.stdout.decode("utf-8"))
    except Exception as ex:
        raise RuntimeError("ELK bridge 输出解析失败：%s / %s" % (ex, proc.stdout[:400]))
    if not res.get("ok"):
        raise RuntimeError("ELK 布局失败：%s" % res.get("error"))

    layout = res["layout"]
    boxes: dict[str, Box] = {}
    group_boxes: list[dict] = []
    abs_pos: dict[str, tuple] = {}

    def walk(n, ox, oy, depth):
        ax = ox + float(n.get("x", 0)) / PX
        ay = oy + float(n.get("y", 0)) / PX
        nid = n.get("id")
        abs_pos[nid] = (ax, ay)
        is_group = (nid in groups_by_id) or (nid in fixed_ids)
        if nid in fixed_ids:
            fm = fixed_mods[nid]
            fm.abs_origin = (ax, ay)
            for m in fm.members:
                mx, my = fm.positions[m.id]
                w0, h0 = sizes[m.id]
                boxes[m.id] = Box(x=ax + mx, y=ay + my, w=w0, h=h0, name=m.id,
                                  kind=m.kind, text=m.text, sub=m.sub, shape=m.shape,
                                  dashed=m.dashed, fill=m.fill, stroke=m.stroke,
                                  tcolor=m.tcolor, size=m.size, bold=m.bold,
                                  radius=m.radius, group=m.group, layer=m.layer,
                                  data=dict(m.data))
        elif nid in node_of:
            nn = node_of[nid]
            w = float(n.get("width", 0)) / PX
            h = float(n.get("height", 0)) / PX
            boxes[nid] = Box(x=ax, y=ay, w=w, h=h, name=nid, kind=nn.kind,
                             text=nn.text, sub=nn.sub, shape=nn.shape,
                             dashed=nn.dashed, fill=nn.fill, stroke=nn.stroke,
                             tcolor=nn.tcolor, size=nn.size, bold=nn.bold,
                             radius=nn.radius, group=nn.group, layer=nn.layer,
                             data=dict(nn.data))
        if nid in groups_by_id:
            g = groups_by_id[nid]
            w = float(n.get("width", 0)) / PX
            h = float(n.get("height", 0)) / PX
            group_boxes.append({"id": nid, "title": getattr(g, "title", ""),
                                "kind": getattr(g, "kind", "sub"),
                                "dashed": bool(getattr(g, "dashed", False)),
                                "parent": getattr(g, "parent", None),
                                "depth": depth, "box": Box(ax, ay, w, h, name=nid,
                                                           kind=getattr(g, "kind", "sub"),
                                                           text="", layer="group")})
        for c in n.get("children", []) or []:
            walk(c, ax, ay, depth + (1 if is_group else 0))

    walk(layout, 0.0, 0.0, 0)

    # ---- 边坐标：LCA 容器解析 ----
    def _chain(nid):
        chain = ["__root__"]
        cur = nid
        guard = 0
        while cur and guard < 20:
            chain.append(cur)
            if cur in groups_by_id:
                cur = getattr(groups_by_id[cur], "parent", None)
            elif cur in fixed_ids:
                cur = getattr(groups_by_id[cur], "parent", None) if cur in groups_by_id else None
                if cur is None:
                    # 固定模块作为叶子：其父分组
                    cur = getattr(groups_by_id[cur], "parent", None) if False else None
            elif node_of.get(cur) is not None:
                cur = node_of[cur].group
            else:
                cur = None
            guard += 1
        return chain

    def _lca(a, b):
        ca, cb = _chain(a)[::-1], _chain(b)[::-1]
        lca = "__root__"
        for x, y in zip(ca, cb):
            if x == y:
                lca = x
            else:
                break
        return lca

    edge_pts: dict[str, list] = {}
    edge_labels: dict[str, tuple] = {}
    for (e, gs, gt) in ext_edges:
        a = endpoint[(e.key, True)][0]
        b = endpoint[(e.key, False)][0]
        lca = _lca(a, b)
        cx, cy = (0.0, 0.0) if lca == "__root__" else abs_pos.get(lca, (0.0, 0.0))
        pts = []
        for sec in _find_edge(layout, e.key):
            pts.append((cx + float(sec["startPoint"]["x"]) / PX,
                        cy + float(sec["startPoint"]["y"]) / PX))
            for bp in sec.get("bendPoints", []) or []:
                pts.append((cx + float(bp["x"]) / PX, cy + float(bp["y"]) / PX))
            pts.append((cx + float(sec["endPoint"]["x"]) / PX,
                        cy + float(sec["endPoint"]["y"]) / PX))
        if not pts:
            warnings.append("边 %s 未获得布线" % e.key)
            continue
        # 固定模块：边框端口 → 成员端口的补线（同 y / 同 x 直线段）
        for is_src in (True, False):
            gid = gs if is_src else gt
            if gid in fixed_ids:
                member = endpoint[(e.key, is_src)][1]
                if member:
                    fm = fixed_mods[gid]
                    mox, moy = fm.abs_origin
                    mp = mod_ports[gid].get((e.key, is_src))
                    if mp:
                        _, (px, py) = mp
                        target_abs = (mox + px, moy + py)
                        if is_src:
                            pts = [target_abs] + pts
                        else:
                            pts = pts + [target_abs]
        edge_pts[e.key] = simplify_polyline(pts)
        for lb in _find_labels(layout, e.key):
            lx, ly = float(lb.get("x", 0)), float(lb.get("y", 0))
            lw = float(lb.get("width", 0)) / PX
            lh = float(lb.get("height", 0)) / PX
            if abs(lx) > 1e-6 or abs(ly) > 1e-6:
                edge_labels[e.key] = (cx + lx / PX + lw / 2.0, cy + ly / PX + lh / 2.0)

    # 内部连线（固定模块内）
    for gid, fm in fixed_mods.items():
        mox, moy = fm.abs_origin
        for (ekey, pts_rel, label_xy) in fm.internal_routes(int_by_mod.get(gid, []),
                                                            mod_ports[gid]):
            edge_pts[ekey] = simplify_polyline([(x + mox, y + moy) for (x, y) in pts_rel])
            if label_xy:
                edge_labels[ekey] = (mox + label_xy[0], moy + label_xy[1])

    def _dejitter(pts):
        if len(pts) < 3:
            return pts
        out = [pts[0]]
        _orig = list(pts)
        for p in pts[1:]:
            pa = out[-1]
            if abs(p[0] - pa[0]) < 0.03 and abs(p[1] - pa[1]) < 0.03:
                continue
            out.append(p)
        if len(out) < 2:
            return _orig
        # 共线合并
        i = 1
        while 2 <= len(out) and i < len(out) - 1:
            (x0, y0), (x1, y1), (x2, y2) = out[i - 1], out[i], out[i + 1]
            if (abs(x0 - x1) < 0.02 and abs(x1 - x2) < 0.02) or \
               (abs(y0 - y1) < 0.02 and abs(y1 - y2) < 0.02):
                out.pop(i)
                continue
            i += 1
        return out

    routes: list[Route] = []
    for e in spec.edges:
        pts = edge_pts.get(e.key)
        if not pts:
            continue
        pts = _dejitter(pts)
        color = S.edge_color(palette, e.kind)
        width = e.width or (S.LW_BUS if e.bus else S.LW_SIGNAL)
        routes.append(Route(edge=e, points=pts, color=color, width=width,
                            dashed=e.dashed, arrow=e.arrow))

    # ---- 标签：ELK 已放置的上移到水平段上方；未放置的回退经典放置器 ----
    internal_keys = {e.key for gid in fixed_ids for (e, _s, _t) in int_by_mod.get(gid, [])}
    missing = []
    placed_rects = []
    lab_h = line_height_pt(st["edge_size"]) / 72.0
    for r in routes:
        if not r.edge.label or r.edge.key in internal_keys:
            continue
        lab = edge_labels.get(r.edge.key)
        if lab:
            lx, ly = lab
            best = None
            for i in range(len(r.points) - 1):
                (xa, ya), (xb, yb) = r.points[i], r.points[i + 1]
                if abs(ya - yb) < 1e-6:
                    lo, hi = sorted((xa, xb))
                    d = max(0.0, lo - lx, lx - hi)
                    if best is None or d < best[0]:
                        best = (d, lo, hi, ya)
            if best and best[0] < 0.30:
                _, lo, hi, ya = best
                wlab = text_width_in(r.edge.label, st["edge_size"]) + 0.10
                cx2 = min(max(lx, lo + wlab / 2 + 0.12), max(hi - wlab / 2 - 0.12, lo + wlab / 2))
                r.label_xy = (cx2, ya - (lab_h / 2.0 + 0.045))
            else:
                r.label_xy = (lx, ly)
            placed_rects.append(Box(r.label_xy[0] - 0.3, r.label_xy[1] - lab_h / 2, 0.6, lab_h,
                                    name="__label__", layer="note"))
        else:
            missing.append(r)
    if missing:
        _place_labels(missing, boxes, st, keepouts=placed_rects, groups=group_boxes)

    def _fix_short_labels():
        for r in routes:
            if not r.edge.label or not r.label_xy or len(r.points) < 2:
                continue
            lab_w = text_width_in(r.edge.label, st["edge_size"]) + 0.10
            # 主水平段 = 最长水平段
            seg = None
            for i in range(len(r.points) - 1):
                (xa, ya), (xb, yb) = r.points[i], r.points[i + 1]
                if abs(ya - yb) < 1e-6 and (seg is None or abs(xb - xa) > abs(seg[1] - seg[0])):
                    seg = (xa, xb, ya)
            if not seg:
                continue
            xa, xb, ya = seg
            lo, hi = sorted((xa, xb))
            lx, ly = r.label_xy
            on_line = abs(ly - ya) < lab_h / 2 + 0.06 and lo - 0.05 <= lx <= hi + 0.05
            if on_line:
                continue                      # 已贴线，交给经典结果
            if lx < lo - 0.45 or lx > hi + 0.45 or abs(ly - ya) > 0.35:
                # fallback 跑远了：贴回线上方居中（允许越出线端 ≤ 每侧 0.12）
                cx2 = min(max((lo + hi) / 2.0, lo + lab_w / 2 - 0.12), hi - lab_w / 2 + 0.12)
                cy2 = ya - (lab_h / 2.0 + 0.045)
                # 压框检查：与相邻两框重叠则抬到框顶之上
                hits = [b for b in boxes.values()
                        if b.x < cx2 + lab_w / 2 and b.x + b.w > cx2 - lab_w / 2
                        and b.y < cy2 + lab_h / 2 and b.y + b.h > cy2 - lab_h / 2]
                if hits:
                    top = min(b.y for b in hits)
                    cy2 = top - lab_h / 2 - 0.05
                r.label_xy = (cx2, cy2)

    _fix_short_labels()

    # ---- 尺寸/比例/页面 ----
    all_boxes = list(boxes.values()) + [g["box"] for g in group_boxes]
    content_x0 = min(b.x for b in all_boxes)
    content_y0 = min(b.y for b in all_boxes)
    content_x1 = max(b.x + b.w for b in all_boxes)
    content_y1 = max(b.y + b.h for b in all_boxes)
    cw, ch = content_x1 - content_x0, content_y1 - content_y0

    def apply_scale(k: float) -> None:
        nonlocal cw, ch, content_x0, content_x1, content_y0, content_y1, st
        if abs(k - 1.0) <= 1e-3:
            return
        cx, cy = (content_x0 + content_x1) / 2.0, (content_y0 + content_y1) / 2.0
        for b in all_boxes:
            b.w *= k
            b.h *= k
            b.x = cx + (b.x - cx) * k
            b.y = cy + (b.y - cy) * k
            if b.size:
                b.size = max(6.0, b.size * k)
        for r in routes:
            r.points = [(cx + (x - cx) * k, cy + (y - cy) * k) for (x, y) in r.points]
            if r.label_xy:
                r.label_xy = (cx + (r.label_xy[0] - cx) * k, cy + (r.label_xy[1] - cy) * k)
        st = dict(st)
        st["_scale"] = k
        for key in ("font_size", "sub_size", "edge_size", "group_size",
                    "pad_x", "pad_y", "group_pad", "group_title_h"):
            if key in st:
                st[key] = max(0.02, float(st[key]) * k)

    target_ar = float(st.get("aspect", 1.62)) if spec.auto_page else None
    if target_ar and cw > 0 and ch > 0:
        cur = cw / ch
        sx = sy = 1.0
        if cur > target_ar:
            sy = min(1.30, target_ar / cur)
        elif cur < target_ar:
            sx = min(1.30, target_ar / cur)
        apply_scale(min(max(min(sx, sy), 0.88), 1.25))
    else:
        st = dict(st)

    show = spec.show or {}
    show_notes = bool(show.get("notes", True))
    show_legend = bool(show.get("legend", True))
    show_caption = bool(show.get("caption", False))
    from .render import legend_size, legend_items
    note_lh = line_height_pt(S.SIZE_NOTE) / 72.0
    note_h = note_lh * len(spec.notes) if (spec.notes and show_notes) else 0.0
    legend_h = legend_size(spec)[1] if (spec.legend and show_legend and legend_items(spec)) else 0.0
    bottom_gap = 0.20
    footer_h = bottom_gap + note_h + (0.06 if note_h else 0.0)
    if legend_h:
        footer_h += legend_h + (0.06 if note_h else 0.0)
    footer_h += 0.14
    margin_x = float(st["margin_x"])
    margin_top = float(st["margin_top"]) if bool(show.get("title", False)) else 0.34
    margin_bottom = max(float(st["margin_bottom"]) if show_caption else 0.30, footer_h)
    page_w = max(6.0, cw + 2 * margin_x)
    page_h = max(3.2, ch + margin_top + margin_bottom)
    off_x = (page_w - cw) / 2.0 - content_x0
    off_y = margin_top + max(0.0, (page_h - margin_top - margin_bottom - ch) / 2.0) - content_y0

    for b in boxes.values():
        b.x += off_x
        b.y += off_y
    for g in group_boxes:
        g["box"].x += off_x
        g["box"].y += off_y
    for r in routes:
        r.points = [(x + off_x, y + off_y) for (x, y) in r.points]
        if r.label_xy:
            r.label_xy = (r.label_xy[0] + off_x, r.label_xy[1] + off_y)

    # ---- 固定模块内部竖直边的标签：在最终坐标上找"无遮挡缝"（右侧优先、左侧兜底）----
    for gid, fm in fixed_mods.items():
        gbox = next((g["box"] for g in group_boxes if g["id"] == gid), None)
        if gbox is None:
            continue
        for (e, s_id, t_id) in int_by_mod.get(gid, []):
            r = next((x for x in routes if x.edge.key == e.key), None)
            if r is None or not e.label or len(r.points) < 2:
                continue
            best = None
            for i in range(len(r.points) - 1):
                (xa, ya), (xb, yb) = r.points[i], r.points[i + 1]
                if abs(xa - xb) < 0.02:
                    L2 = abs(yb - ya)
                    if best is None or L2 > best[0]:
                        best = (L2, (xa + xb) / 2.0, min(ya, yb), max(ya, yb))
            if not best:
                continue
            _, xtrunk, y_lo, y_hi = best
            wlab = text_width_in(e.label, st["edge_size"]) + 0.10
            lh = line_height_pt(st["edge_size"]) / 72.0 + 0.04

            def free_bands(x0, x1):
                bars = []
                for m in fm.members:
                    mb = boxes[m.id]
                    if x0 < mb.x + mb.w + 0.04 and x1 > mb.x - 0.04:
                        bars.append((mb.y, mb.y + mb.h))
                bars.sort()
                gaps, cursor = [], y_lo
                for (b0, b1) in bars:
                    b0c, b1c = max(b0, y_lo), min(b1, y_hi)
                    if b1c <= b0c:
                        continue
                    if b0c - cursor >= lh:
                        gaps.append((cursor, b0c))
                    cursor = max(cursor, b1c)
                if y_hi - cursor >= lh:
                    gaps.append((cursor, y_hi))
                return gaps

            target = (y_lo + y_hi) / 2.0
            for side_sign in (1, -1):
                x0 = xtrunk + side_sign * 0.10
                x1 = x0 + (wlab if side_sign > 0 else -wlab)
                if x0 < gbox.x + 0.04 or x1 > gbox.x + gbox.w - 0.04:
                    continue          # 足印出模块边框 → 该侧不可用
                gaps = free_bands(min(x0, x1), max(x0, x1))
                if gaps:
                    g = min(gaps, key=lambda g: abs((g[0] + g[1]) / 2.0 - target))
                    lx = xtrunk + side_sign * (0.10 + (text_width_in(e.label, st["edge_size"])) / 2.0)
                    r.label_xy = (lx, (g[0] + g[1]) / 2.0)
                    break
            if r.label_xy is None:
                # 两侧都放不下：贴线上（最后兜底，罕见）
                r.label_xy = (xtrunk + 0.10 + text_width_in(e.label, st["edge_size"]) / 2.0,
                              y_hi - lh / 2.0)

    legend_rect = None
    if spec.legend and show_legend and legend_items(spec):
        lw, lh = legend_size(spec)
        lx = float(st.get("side_margin", margin_x))
        base = page_h - bottom_gap - (0.24 if show_caption else 0.0) - note_h
        ly = base - (0.06 if note_h else 0.0) - lh
        legend_rect = (lx, ly, lw, lh)

    frame_out = None
    if spec.frame:
        fspec = spec.frame if isinstance(spec.frame, dict) else {}
        fpad = float(fspec.get("pad", float(st.get("frame_pad", 0.16))))
        ftitle = str(fspec.get("title", "") or "")
        fx0 = content_x0 + off_x - fpad
        fy0 = content_y0 + off_y - fpad - (0.30 if ftitle else 0.0)
        fx1 = content_x1 + off_x + fpad
        fy1 = content_y1 + off_y + fpad
        frame_out = {"box": Box(fx0, fy0, fx1 - fx0, fy1 - fy0, name="__frame__",
                                kind="frame", text=ftitle, layer="frame"),
                     "title": ftitle, "fill": None, "stroke": None}

    if spec.target_page:
        tw, th = spec.target_page
        inset = float(st.get("insert_inset", 0.6))
        avail_w, avail_h = tw - 2 * inset, th - 2 * inset
        k = min(avail_w / page_w, avail_h / page_h) if page_w > 0 and page_h > 0 else 1.0
        k = min(k, 1.0)
        st["_fit"] = {"target": (round(tw, 2), round(th, 2)),
                      "avail": (round(avail_w, 2), round(avail_h, 2)),
                      "scale": round(k, 3),
                      "node_pt": round(st["font_size"] * k, 2),
                      "sub_pt": round(st["sub_size"] * k, 2),
                      "edge_pt": round(st["edge_size"] * k, 2),
                      "group_pt": round(st["group_size"] * k, 2)}
        if st["_fit"]["node_pt"] < 6.5 or st["_fit"]["edge_pt"] < 6.0:
            warnings.append("插入目标页后主字号 %.1fpt 偏小" % st["_fit"]["node_pt"])

    lay = LayoutResult(
        page_w=round(page_w, 3), page_h=round(page_h, 3),
        nodes=boxes, groups=group_boxes,
        col_x=[], col_w=[], row_y=[], row_h=[],
        style=st, warnings=warnings, legend_rect=legend_rect, frame=frame_out,
    )
    return lay, routes, warnings


def _find_edge(node, key):
    out = []
    for e in node.get("edges", []) or []:
        if e.get("id") == key:
            out.extend(e.get("sections", []) or [])
    for c in node.get("children", []) or []:
        out.extend(_find_edge(c, key))
    return out


def _find_labels(node, key):
    out = []
    for e in node.get("edges", []) or []:
        if e.get("id") == key:
            out.extend(e.get("labels", []) or [])
    for c in node.get("children", []) or []:
        out.extend(_find_labels(c, key))
    return out
