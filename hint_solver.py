"""Universal multi-route hint and state-machine solver for YU-NO."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import os
import re

import ai5_engine
from branch_guide import BranchAlert, detect_branch_alerts
from state_reader import GameState
import yuno_data


@dataclass
class ActionStep:
    title: str
    detail: str
    debug_info: str
    scene_mes: str
    bg_name: str = ""
    a6_name: str = ""
    hotspot_id: int | None = None
    rects: list[tuple[int, int, int, int]] = field(default_factory=list)
    verb_id: int | None = None
    repeat: int = 1
    item_id: int | None = None
    quote: str = ""
    overlay_bg: str = ""
    tag: str = ""
    tag_kind: str = ""  # "cross" | "exclusive" | "main" | "side" | ""


@dataclass
class HintResult:
    route_label: str
    scene_label: str
    summary: str
    status_kind: str  # "in_scene" | "go_room" | "prereq_chain" | "cutscene" | "unknown"
    steps: list[ActionStep] = field(default_factory=list)
    default_bg: str = ""
    default_a6: str = ""
    default_overlay: str = ""
    item_warning: str = ""
    item_warning_kind: str = ""  # "" | "now_reachable" | "same_route_missed" | "same_route_later" | "other_route_only"
    item_warning_light: str = ""
    branch_alerts: list[BranchAlert] = field(default_factory=list)


@dataclass
class SceneRule:
    offset: int
    expr: ai5_engine.ExprNode
    verb_id: int | None
    hotspot_id: int | None
    item_id: int | None
    writes: list[tuple[int, int]]
    mes_jumps: list[str]
    texts: list[str]
    a6_loads: list[str] = field(default_factory=list)
    inc_writes: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class FlagWriter:
    script_name: str
    rule: SceneRule | None  # None if written by room-entry branch
    room_branch_expr: ai5_engine.ExprNode | None = None
    target_val: int = 1
    is_increment: bool = False
    delta: int = 0


_ROOM_SCRIPT_RE = re.compile(r"^(D_[ABC]|A_|[A-FPZ]?)(\d{2})\.MES$")
_SUBSCENE_RE = re.compile(r"^(D_[ABC]|A_|[A-FPZ]?)(\d{2})_(.+)\.MES$")


def _is_same_route_idle(room_mes: str, dst_mes: str) -> bool:
    """True if `dst_mes` is `room_mes`'s own `_01.MES` OR a same-route bounce-back to another room's `_01.MES`."""
    up_rm = room_mes.upper()
    up_dst = dst_mes.upper()
    m_rm = _ROOM_SCRIPT_RE.match(up_rm)
    if m_rm and up_dst == f"{m_rm.group(1)}{m_rm.group(2)}_01.MES":
        return True
    m_dst = _SUBSCENE_RE.match(up_dst)
    if m_dst and m_dst.group(3) == "01":
        rm_pfx, _, _ = yuno_data.parse_script_identity(up_rm)
        dst_pfx, _, _ = yuno_data.parse_script_identity(up_dst)
        if rm_pfx == dst_pfx:
            return True
    return False


def _is_story_jump(
    target_mes: str,
    current_mes: str,
    verb_id: int | None = None,
    has_new_route_write: bool = False,
) -> bool:
    up = target_mes.upper()
    cur_up = current_mes.upper()
    if not up.endswith(".MES") or up == cur_up:
        return False
    if up in ("MAP.MES", "MENU.MES", "FLAGINI.MES", "KANJI.MES") or up.startswith("MAP"):
        return False
    if up.startswith("OMA") or up == "ONGAKU.MES":
        return False
    if re.match(r"^[A-Z]?\d+(?:_\d+)?I(?:_\d+)?\.MES$", up):
        return False
    if _ROOM_SCRIPT_RE.match(up):
        if verb_id == 14:
            return False
        # Non-Move jump to a room dispatcher (e.g. 35_02 -> C01.MES, 09_05 -> 09.MES, C24_01 -> C18.MES):
        # Story jump if leaving a non-_01 event scene, or if it writes a new route flag.
        m_sub = _SUBSCENE_RE.match(cur_up)
        in_event_subscene = m_sub is not None and m_sub.group(3) != "01"
        return in_event_subscene or has_new_route_write
    if verb_id == 14:
        if re.match(r"^D_[ABC]\.MES$", up):
            return False
        if _is_same_route_idle(cur_up, up) and not has_new_route_write:
            return False
    return True


def _is_room_bg(name: str) -> bool:
    up = name.upper()
    if not up.endswith(".GP8"):
        return False
    if up in ("FLAME.GP8", "FLAME1.GP8", "ITEM.GP8", "MAPFLAME.GP8", "SWAKU.GP8", "SWAKU2.GP8", "MNWAKU.GP8"):
        return False
    if re.match(r"^B\d+.*\.GP8$", up):
        return False
    return True


_PICKUP_NEEDLE_CP932 = "を手に入れました".encode("cp932")
_PICKUP_RE = re.compile(r"［([^］\x00-\x1f]{1,24})］を手に入れました")
_WARNING_KIND_PRIORITY = {
    "now_reachable": 4,
    "same_route_missed": 3,
    "same_route_later": 2,
    "other_route_only": 1,
    "": 0,
}


def _eval_route_flags_only(expr: ai5_engine.ExprNode, flags: bytes) -> bool:
    """Evaluate only route-level flag guards (`F[>=0x80]`), treating transient `V[*]` / local `F[<0x80]` as True."""
    if isinstance(expr, ai5_engine.BinOpNode):
        if expr.op == "&&":
            return _eval_route_flags_only(expr.left, flags) and _eval_route_flags_only(
                expr.right, flags
            )
        if expr.op == "||":
            return _eval_route_flags_only(expr.left, flags) or _eval_route_flags_only(
                expr.right, flags
            )
        if expr.op in ("==", "!=", "<", "<=", ">", ">="):
            # Only enforce comparison if it references at least one route flag (>= 0x80) and no V[*] / local flags
            rflags = expr.ref_flags()
            if not rflags or any(f < 0x80 for f in rflags):
                return True
            if isinstance(expr.left, ai5_engine.VarNode) and expr.left.kind != "F":
                return True
            if isinstance(expr.right, ai5_engine.VarNode) and expr.right.kind != "F":
                return True
            val = expr.eval_with(flags)
            return True if val is None else bool(val)
        return True
    if isinstance(expr, ai5_engine.UnaryOpNode):
        if expr.op == "!":
            rflags = expr.ref_flags()
            if not rflags or any(f < 0x80 for f in rflags):
                return True
            val = expr.eval_with(flags)
            return True if val is None else bool(val)
        return True
    return True


class HintSolver:
    """Indexes YU-NO archives and solves both in-scene and route-wide stalls."""

    def __init__(self, game_dir: str) -> None:
        self.game_dir = game_dir
        self.vmes = ai5_engine.ArcArchive(os.path.join(game_dir, "vMES.ARC"))
        self.data_arc = ai5_engine.ArcArchive(os.path.join(game_dir, "DATA.ARC"))
        self.vbg = ai5_engine.ArcArchive(os.path.join(game_dir, "vBG.ARC"))

        self._scene_rules_cache: dict[str, list[SceneRule]] = {}
        self._scene_refs_cache: dict[str, tuple[list[str], list[str]]] = {}
        self._room_chain_cache: dict[str, list[ai5_engine.JzBlock]] = {}
        self._item_names_cache: dict[str, dict[int, str]] = {}
        self._a6_cache: dict[str, dict[int, list[tuple[int, int, int, int, int]]]] = {}
        self._gp8_cache: dict[str, tuple[int, int, int, int, bytes]] = {}
        self._gp8_scaled_cache: dict[tuple[str, str, int, int], tuple[int, int, int, int, int, int, bytes]] = {}
        self._route_writers_cache: dict[str, dict[int, list[FlagWriter]]] = {}
        self._external_unlock_cache: dict[str, dict[int, set[str]]] = {}
        self._pickup_cache: dict[str, list[tuple[int, list[ai5_engine.ExprNode], int | None]]] = {}

    def _is_full_bg(self, bg_name: str) -> bool:
        """True if bg_name is a full room/CG image (>=400x200), not a tiny animation patch."""
        key = bg_name.upper()
        if not _is_room_bg(key) or not self.vbg.has(key):
            return False
        try:
            _, _, w, h = ai5_engine.get_gp8_info(self.vbg.read_raw(key))
            return w >= 400 and h >= 200
        except Exception:
            return False

    def get_gp8_ppm(self, bg_name: str) -> tuple[int, int, int, int, bytes] | None:
        key = bg_name.upper()
        if not key or not self.vbg.has(key):
            return None
        if key not in self._gp8_cache:
            try:
                self._gp8_cache[key] = ai5_engine.decode_gp8_to_ppm(self.vbg.read_raw(key))
            except Exception:
                return None
        return self._gp8_cache[key]

    def get_gp8_scaled_ppm(
        self, bg_name: str, target_w: int = 384, target_h: int = 216, overlay_name: str = ""
    ) -> tuple[int, int, int, int, int, int, bytes] | None:
        bg_key = bg_name.upper()
        ov_key = overlay_name.upper() if overlay_name else ""
        if ov_key and not self.vbg.has(ov_key):
            ov_key = ""
        key = (bg_key, ov_key, target_w, target_h)
        if not bg_key or not self.vbg.has(bg_key):
            return None
        if key not in self._gp8_scaled_cache:
            try:
                ov_raw = self.vbg.read_raw(ov_key) if ov_key else None
                self._gp8_scaled_cache[key] = ai5_engine.decode_gp8_composite_scaled_ppm(
                    self.vbg.read_raw(bg_key), ov_raw, target_w=target_w, target_h=target_h
                )
            except Exception:
                return None
        return self._gp8_scaled_cache[key]

    def _is_full_portrait(self, gp8_name: str) -> bool:
        """True if gp8_name is a full standing character portrait (B##.GP8, height >= 200)."""
        key = gp8_name.upper()
        if not re.match(r"^B\d+.*\.GP8$", key) or not self.vbg.has(key):
            return False
        try:
            _, _, _, h = ai5_engine.get_gp8_info(self.vbg.read_raw(key))
            return h >= 200
        except Exception:
            return False

    def resolve_portrait_overlay(self, mes_name: str, bg_name: str, a6_name: str) -> str:
        """Return matching full portrait B##.GP8 to composite onto a room H##.GP8 background."""
        up_bg = bg_name.upper()
        if not re.match(r"^H\d+.*\.GP8$", up_bg):
            return ""
        gp8s, _ = self._get_scene_refs(mes_name.upper())
        up_a6 = a6_name.upper()
        m = re.match(r"^(B\d+)", up_a6)
        if m:
            stem = m.group(1)
            exact = f"{stem}.GP8"
            if self._is_full_portrait(exact):
                return exact
            for g in gp8s:
                ug = g.upper()
                if ug.startswith(stem) and self._is_full_portrait(ug):
                    return ug
            return ""
        if not up_a6:
            for g in gp8s:
                if self._is_full_portrait(g):
                    return g.upper()
        return ""

    def get_a6_hotspots(self, a6_name: str) -> dict[int, list[tuple[int, int, int, int, int]]]:
        key = a6_name.upper()
        if not key or not self.data_arc.has(key):
            return {}
        if key not in self._a6_cache:
            try:
                self._a6_cache[key] = ai5_engine.parse_a6_hotspots(self.data_arc.read_raw(key))
            except Exception:
                self._a6_cache[key] = {}
        return self._a6_cache[key]

    def _get_scene_refs(self, mes_name: str) -> tuple[list[str], list[str]]:
        key = mes_name.upper()
        if key not in self._scene_refs_cache:
            if not self.vmes.has(key):
                self._scene_refs_cache[key] = ([], [])
            else:
                buf = self.vmes.read_decompressed(key)
                _, gp8s, a6s, _ = ai5_engine.scan_refs(buf)
                self._scene_refs_cache[key] = (gp8s, a6s)
        return self._scene_refs_cache[key]

    def resolve_scene_visuals(
        self,
        mes_name: str,
        pref_bg: str = "",
        hotspot_id: int | None = None,
        flags: bytes | None = None,
        pref_a6: str = "",
        verb_id: int | None = None,
    ) -> tuple[str, str, list[tuple[int, int, int, int]]]:
        """Find best (bg_name, a6_name, hotspot_rects) for mes_name."""
        up = mes_name.upper()
        gp8s, a6s = self._get_scene_refs(up)

        # Also inspect parent room script (e.g. E06.MES for E06_01.MES) as fallback
        m = _SUBSCENE_RE.match(up)
        parent_mes = ""
        parent_gp8s: list[str] = []
        parent_a6s: list[str] = []
        if m:
            parent_mes = f"{m.group(1)}{m.group(2)}.MES"
            if self.vmes.has(parent_mes):
                parent_gp8s, parent_a6s = self._get_scene_refs(parent_mes)

        chosen_a6 = ""
        rects: list[tuple[int, int, int, int]] = []
        raw_a6s = [a.upper() for a in (a6s + parent_a6s) if self.data_arc.has(a)]
        non_item_a6s = [a for a in raw_a6s if not a.endswith("I.A6")]
        cand_a6s = non_item_a6s if non_item_a6s else raw_a6s
        up_pref_a6 = pref_a6.upper() if pref_a6 else ""
        if up_pref_a6 and up_pref_a6 in cand_a6s:
            cand_a6s = [up_pref_a6] + [a for a in cand_a6s if a != up_pref_a6]

        if hotspot_id is not None:
            if verb_id in (1, 2, 3, 4, 5, 6, 14):
                for a in cand_a6s:
                    hmap = self.get_a6_hotspots(a)
                    vrects = [
                        (r[0], r[1], r[2], r[3])
                        for r in hmap.get(hotspot_id, [])
                        if r[4] + 1 == verb_id
                    ]
                    if vrects:
                        chosen_a6 = a
                        rects = vrects
                        break
            if not chosen_a6:
                for a in cand_a6s:
                    hmap = self.get_a6_hotspots(a)
                    if hotspot_id in hmap:
                        chosen_a6 = a
                        rects = [(r[0], r[1], r[2], r[3]) for r in hmap[hotspot_id]]
                        break
        if not chosen_a6 and cand_a6s:
            chosen_a6 = cand_a6s[0]
            if hotspot_id is not None:
                hmap = self.get_a6_hotspots(chosen_a6)
                rects = [(r[0], r[1], r[2], r[3]) for r in hmap.get(hotspot_id, [])]

        all_cand_bgs = gp8s + parent_gp8s
        valid_scene_bgs = {g.upper() for g in all_cand_bgs if self._is_full_bg(g)}
        chosen_bg = ""

        # 1. Live RAM background only if it actually belongs to this scene
        if pref_bg:
            up_pref = pref_bg.upper()
            if up_pref in valid_scene_bgs:
                chosen_bg = up_pref
            else:
                base_cand = re.sub(r"[A-Z]+\.GP8$", ".GP8", up_pref)
                if base_cand != up_pref and base_cand in valid_scene_bgs:
                    chosen_bg = base_cand

        # 2. Parent room script's currently-taken branch (e.g. day H01.GP8 vs night H01_2.GP8)
        if not chosen_bg and flags is not None and parent_mes and self.vmes.has(parent_mes):
            for blk in self._get_room_chain(parent_mes):
                val = blk.expr.eval_with(flags)
                if val is not None and val != 0:
                    for g in blk.gp8_refs:
                        if self._is_full_bg(g):
                            chosen_bg = g.upper()
                            break
                    break

        # 3. Match chosen_a6 stem (e.g. H01_01.A6 -> H01, 1110B.A6 -> 1110)
        if not chosen_bg and chosen_a6:
            a6_stem = re.sub(r"(?:_\d+|[A-Z]+)?\.A6$", "", chosen_a6)
            if a6_stem:
                for g in all_cand_bgs:
                    ug = g.upper()
                    if ug in valid_scene_bgs and ug.startswith(a6_stem):
                        chosen_bg = ug
                        break

        # 4. General fallback
        if not chosen_bg:
            for g in all_cand_bgs:
                ug = g.upper()
                if ug in valid_scene_bgs:
                    chosen_bg = ug
                    break

        return chosen_bg, chosen_a6, rects

    def _get_item_names(self, mes_name: str) -> dict[int, str]:
        _, room_num, _ = yuno_data.parse_script_identity(mes_name)
        if not room_num:
            return {}
        iname = f"{room_num}I.MES"
        if iname not in self._item_names_cache:
            if self.vmes.has(iname):
                self._item_names_cache[iname] = ai5_engine.parse_item_script_names(
                    self.vmes.read_decompressed(iname)
                )
            else:
                self._item_names_cache[iname] = {}
        return self._item_names_cache[iname]

    def _get_room_chain(self, room_mes: str) -> list[ai5_engine.JzBlock]:
        key = room_mes.upper()
        if key not in self._room_chain_cache:
            if not self.vmes.has(key):
                self._room_chain_cache[key] = []
            else:
                self._room_chain_cache[key] = ai5_engine.parse_top_level_room_chain(
                    self.vmes.read_decompressed(key)
                )
        return self._room_chain_cache[key]

    def _parse_item_script_rules(
        self, item_mes: str, caller_expr: ai5_engine.ExprNode
    ) -> list[SceneRule]:
        """Parse an external `*I.MES` item-use script into verb_id=0 SceneRules."""
        up = item_mes.upper()
        if not self.vmes.has(up):
            return []
        buf = self.vmes.read_decompressed(up)
        blocks = ai5_engine.parse_jz_blocks(buf)
        item_rules: list[SceneRule] = []
        stack: list[ai5_engine.JzBlock] = []
        skip_vars = ("V[3]", "V[18]", "V[2]", "V[17]", "V[6]", "V[1]", "V[21]", "C0[")
        for blk in blocks:
            while stack and not (stack[-1].offset < blk.offset < stack[-1].target):
                stack.pop()
            own_str = blk.expr.to_str()
            if any(k in own_str for k in skip_vars):
                stack.append(blk)
                continue
            own_has_item_or_flag = (
                "V[8]" in own_str
                or "V[13]" in own_str
                or any(idx >= 0x32 for idx in blk.expr.ref_flags())
            )
            if not own_has_item_or_flag:
                stack.append(blk)
                continue
            combined = blk.expr
            for parent in stack:
                pstr = parent.expr.to_str()
                if any(k in pstr for k in skip_vars):
                    continue
                if any(k in pstr for k in ("V[13]", "V[8]", "F[")):
                    combined = ai5_engine.BinOpNode("&&", parent.expr, combined)
            v_eqs, _ = ai5_engine.extract_expr_constraints(combined)
            if 8 in v_eqs:
                full_expr = ai5_engine.BinOpNode("&&", caller_expr, combined)
                item_rules.append(
                    SceneRule(
                        offset=blk.offset,
                        expr=full_expr,
                        verb_id=0,
                        hotspot_id=v_eqs.get(13),
                        item_id=v_eqs.get(8),
                        writes=blk.writes,
                        mes_jumps=blk.mes_jumps,
                        texts=blk.texts,
                        a6_loads=blk.a6_refs,
                        inc_writes=blk.inc_writes,
                    )
                )
            stack.append(blk)
        return item_rules

    def _get_scene_rules(self, mes_name: str) -> list[SceneRule]:
        key = mes_name.upper()
        if key in self._scene_rules_cache:
            return self._scene_rules_cache[key]
        if not self.vmes.has(key):
            self._scene_rules_cache[key] = []
            return []

        buf = self.vmes.read_decompressed(key)
        blocks = ai5_engine.parse_jz_blocks(buf)
        rules: list[SceneRule] = []
        # Maintain stack of enclosing blocks (offset < blk.offset < target)
        stack: list[ai5_engine.JzBlock] = []
        for blk in blocks:
            while stack and not (stack[-1].offset < blk.offset < stack[-1].target):
                stack.pop()

            own_str = blk.expr.to_str()
            # Skip internal animation/voice/timer/random checks
            if any(
                k in own_str
                for k in ("V[3]", "V[18]", "V[2]", "V[17]", "V[6]", "V[1]", "C0[")
            ):
                stack.append(blk)
                continue
            own_has_action_or_flag = (
                "V[21]" in own_str
                or "V[13]" in own_str
                or "V[8]" in own_str
                or any(idx >= 0x32 for idx in blk.expr.ref_flags())
            )
            if not own_has_action_or_flag:
                stack.append(blk)
                continue

            combined = blk.expr
            for parent in stack:
                pstr = parent.expr.to_str()
                if any(
                    k in pstr
                    for k in ("V[3]", "V[18]", "V[2]", "V[17]", "V[6]", "V[1]", "C0[")
                ):
                    continue
                if any(k in pstr for k in ("V[21]", "V[13]", "V[8]", "F[")):
                    combined = ai5_engine.BinOpNode("&&", parent.expr, combined)

            v_eqs, _ = ai5_engine.extract_expr_constraints(combined)
            if 21 in v_eqs:
                rules.append(
                    SceneRule(
                        offset=blk.offset,
                        expr=combined,
                        verb_id=v_eqs.get(21),
                        hotspot_id=v_eqs.get(13),
                        item_id=v_eqs.get(8),
                        writes=blk.writes,
                        mes_jumps=blk.mes_jumps,
                        texts=blk.texts,
                        a6_loads=blk.a6_refs,
                        inc_writes=blk.inc_writes,
                    )
                )
                if v_eqs.get(21) == 0 and 8 not in v_eqs:
                    for j in blk.mes_jumps:
                        jup = j.upper()
                        if (
                            re.match(r"^[A-Z]?\d+(?:_\d+)?I(?:_\d+)?\.MES$", jup)
                            and self.vmes.has(jup)
                        ):
                            rules.extend(self._parse_item_script_rules(jup, combined))
            stack.append(blk)

        self._scene_rules_cache[key] = rules
        return rules

    @staticmethod
    def _extract_v16_threshold(rules: list[SceneRule], flags: bytes | bytearray) -> int:
        """Find max needed click-counter V[16] threshold across `rules` (capped at 30)."""
        max_needed = 0

        def walk(node: ai5_engine.ExprNode) -> None:
            nonlocal max_needed
            if isinstance(node, ai5_engine.BinOpNode):
                l, r = node.left, node.right
                if isinstance(l, ai5_engine.VarNode) and l.kind == "V" and l.index == 16:
                    k: int | None = None
                    if isinstance(r, ai5_engine.ConstNode):
                        k = r.value
                    elif isinstance(r, ai5_engine.VarNode) and r.kind == "F":
                        k = flags[r.index] if 0 <= r.index < len(flags) else 0
                    if k is not None:
                        need = k + 1 if node.op == ">" else (k if node.op in (">=", "==") else 0)
                        if need > max_needed:
                            max_needed = need
                elif isinstance(r, ai5_engine.VarNode) and r.kind == "V" and r.index == 16:
                    k = None
                    if isinstance(l, ai5_engine.ConstNode):
                        k = l.value
                    elif isinstance(l, ai5_engine.VarNode) and l.kind == "F":
                        k = flags[l.index] if 0 <= l.index < len(flags) else 0
                    if k is not None:
                        need = k + 1 if node.op == "<" else (k if node.op in ("<=", "==") else 0)
                        if need > max_needed:
                            max_needed = need
                walk(l)
                walk(r)
            elif isinstance(node, ai5_engine.UnaryOpNode):
                walk(node.child)

        for r in rules:
            walk(r.expr)
        return min(30, max_needed)

    def _get_active_a6_pairs(
        self, mes_name: str, flags: bytes, pref_a6: str = ""
    ) -> set[tuple[int, int]] | None:
        """
        Determine active `(hotspot_id, verb_id)` pairs (`verb_id = verb_hi + 1`) on screen under `flags`.
        Uses live `.A6` register (`pref_a6`) when available, else evaluates header `.A6` loads.
        """
        up = mes_name.upper()
        if not self.vmes.has(up):
            return None

        up_pref = pref_a6.upper() if pref_a6 else ""
        if up_pref and not up_pref.endswith("I.A6") and self.data_arc.has(up_pref):
            _, a6s = self._get_scene_refs(up)
            if up_pref in {a.upper() for a in a6s}:
                hmap = self.get_a6_hotspots(up_pref)
                if hmap:
                    return {(hid, rec[4] + 1) for hid, recs in hmap.items() for rec in recs}

        buf = self.vmes.read_decompressed(up)
        rules = self._get_scene_rules(up)
        first_off = rules[0].offset if rules else len(buf)
        header = buf[:first_off]

        a6_matches = list(re.finditer(rb"[A-Za-z0-9_]+\.a6", header, re.I))
        if not a6_matches:
            return None

        hdr_jzs = [
            b
            for b in ai5_engine.parse_jz_blocks(header)
            if b.a6_refs and "V[3]" not in b.expr.to_str()
        ]
        active_pairs: set[tuple[int, int]] = set()
        loaded_any = False

        for m in a6_matches:
            pos = m.start()
            a6_name = m.group().decode("ascii", errors="ignore").upper()
            if a6_name.endswith("I.A6") or not self.data_arc.has(a6_name):
                continue
            enabled = True
            for b in hdr_jzs:
                if b.offset < pos < b.target:
                    val = b.expr.eval_with(flags)
                    if val == 0:
                        enabled = False
                        break
            if enabled:
                hmap = self.get_a6_hotspots(a6_name)
                if hmap:
                    for hid, recs in hmap.items():
                        for rec in recs:
                            active_pairs.add((hid, rec[4] + 1))
                    loaded_any = True

        return active_pairs if loaded_any else None

    def _get_route_room_scripts(self, route_key: str) -> list[str]:
        out: list[str] = []
        for name in self.vmes.list_names():
            m = _ROOM_SCRIPT_RE.match(name)
            if m and m.group(1) == route_key:
                out.append(name)
        return sorted(out)

    def _get_external_unlock_map(self, route_key: str) -> dict[int, set[str]]:
        """
        Causal dataflow index: map `flag_idx (>=0x80) -> set of room_stems ('C04', 'E21', ...)`
        where `flag_idx` gates a room-dispatcher branch, Move rule, or story-jump rule,
        closed transitively over rules that write already-relevant flags.
        """
        if route_key in self._external_unlock_cache:
            return self._external_unlock_cache[route_key]

        unlock_rooms: dict[int, set[str]] = {}
        route_scripts = [
            n for n in self.vmes.list_names() if yuno_data.parse_route_key(n) == route_key
        ]

        def room_stem_of(sc: str) -> str:
            rk = yuno_data.parse_route_key(sc)
            _, rnum, _ = yuno_data.parse_script_identity(sc)
            return f"{rk}{rnum}" if rnum else sc

        for name in route_scripts:
            rstem = room_stem_of(name)
            if _ROOM_SCRIPT_RE.match(name):
                for blk in self._get_room_chain(name):
                    # Skip cosmetic monologue-only branches jumping to same-route idle *_01 with zero route writes
                    has_blk_rw = any(
                        f >= 0x80 and f not in (0x1FF, 0x2FF)
                        for f, _ in (blk.writes + blk.inc_writes)
                    )
                    has_non_idle_jump = any(
                        not _is_same_route_idle(name, j.upper()) for j in blk.mes_jumps
                    )
                    if not has_blk_rw and not has_non_idle_jump:
                        continue
                    for fidx in blk.expr.ref_flags():
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            unlock_rooms.setdefault(fidx, set()).add(rstem)
            else:
                for r in self._get_scene_rules(name):
                    has_rw = any(
                        idx >= 0x80 and idx not in (0x1FF, 0x2FF)
                        for idx, _ in (r.writes + r.inc_writes)
                    )
                    is_move = r.verb_id == 14 and bool(r.mes_jumps)
                    is_sj = any(
                        _is_story_jump(j, name, r.verb_id, has_new_route_write=has_rw)
                        for j in r.mes_jumps
                    )
                    if is_move or is_sj:
                        for fidx in r.expr.ref_flags():
                            if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                                unlock_rooms.setdefault(fidx, set()).add(rstem)

        # Transitive backward closure over rules writing/incrementing already-relevant flags
        changed = True
        while changed:
            changed = False
            for name in route_scripts:
                if _ROOM_SCRIPT_RE.match(name):
                    continue
                for r in self._get_scene_rules(name):
                    downstream_rooms: set[str] = set()
                    for wf, _ in r.writes + r.inc_writes:
                        if wf in unlock_rooms:
                            downstream_rooms |= unlock_rooms[wf]
                    if not downstream_rooms:
                        continue
                    for fidx in r.expr.ref_flags():
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            cur_set = unlock_rooms.setdefault(fidx, set())
                            if not downstream_rooms.issubset(cur_set):
                                cur_set |= downstream_rooms
                                changed = True

        self._external_unlock_cache[route_key] = unlock_rooms
        return unlock_rooms

    def _is_external_unlock_flag(
        self, route_key: str, flag_idx: int, writer_script: str
    ) -> bool:
        """True if `flag_idx` causally unlocks a room/move/story-jump outside `writer_script`'s own room."""
        if flag_idx < 0x80 or flag_idx in (0x1FF, 0x2FF):
            return False
        unlock_map = self._get_external_unlock_map(route_key)
        rooms = unlock_map.get(flag_idx)
        if not rooms:
            return False
        rk = yuno_data.parse_route_key(writer_script)
        _, rnum, _ = yuno_data.parse_script_identity(writer_script)
        own_stem = f"{rk}{rnum}" if rnum else writer_script
        return any(rm != own_stem for rm in rooms)

    def _get_route_writers(self, route_key: str) -> dict[int, list[FlagWriter]]:
        if route_key in self._route_writers_cache:
            return self._route_writers_cache[route_key]

        writers: dict[int, list[FlagWriter]] = {}
        for name in self.vmes.list_names():
            if yuno_data.parse_route_key(name) != route_key:
                continue
            if _ROOM_SCRIPT_RE.match(name):
                for blk in self._get_room_chain(name):
                    for fidx, fval in blk.writes:
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            writers.setdefault(fidx, []).append(
                                FlagWriter(
                                    script_name=name,
                                    rule=None,
                                    room_branch_expr=blk.expr,
                                    target_val=fval,
                                )
                            )
                    for fidx, delta in blk.inc_writes:
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            writers.setdefault(fidx, []).append(
                                FlagWriter(
                                    script_name=name,
                                    rule=None,
                                    room_branch_expr=blk.expr,
                                    target_val=0,
                                    is_increment=True,
                                    delta=delta,
                                )
                            )
            else:
                for rule in self._get_scene_rules(name):
                    if rule.verb_id == 14:
                        continue
                    for fidx, fval in rule.writes:
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            writers.setdefault(fidx, []).append(
                                FlagWriter(
                                    script_name=name,
                                    rule=rule,
                                    target_val=fval,
                                )
                            )
                    for fidx, delta in rule.inc_writes:
                        if fidx >= 0x80 and fidx not in (0x1FF, 0x2FF):
                            writers.setdefault(fidx, []).append(
                                FlagWriter(
                                    script_name=name,
                                    rule=rule,
                                    target_val=0,
                                    is_increment=True,
                                    delta=delta,
                                )
                            )
        self._route_writers_cache[route_key] = writers
        return writers

    def _eval_rule_in_state(
        self,
        rule: SceneRule,
        base_flags: bytes,
        local_overrides: dict[int, int],
        v16: int | None = None,
    ) -> bool:
        # Build merged flags view for flagged indices
        flags_arr = bytearray(base_flags)
        for k, v in local_overrides.items():
            if 0 <= k < len(flags_arr):
                flags_arr[k] = v
        vars_v: dict[int, int] = {}
        if rule.verb_id is not None:
            vars_v[21] = rule.verb_id
        if rule.hotspot_id is not None:
            vars_v[13] = rule.hotspot_id
        if rule.item_id is not None:
            vars_v[8] = rule.item_id
        if v16 is not None:
            vars_v[16] = v16
        val = rule.expr.eval_with(flags_arr, vars_v=vars_v)
        return val is not None and val != 0

    def _solve_scene_rules(
        self,
        mes_name: str,
        flags: bytes,
        target_flag: tuple[int, int] | None = None,
        simulate_entry: bool = False,
        held_items: set[int] | None = None,
        pref_a6: str = "",
        init_v16: int = 0,
        target_min_flag: tuple[int, int] | None = None,
    ) -> list[SceneRule]:
        """Core bounded BFS returning raw SceneRule path reaching `target_flag`, `target_min_flag`, or a story jump."""
        up = mes_name.upper()
        is_direct_mode = target_flag is None and target_min_flag is None
        allowed_verbs = (0, 1, 2, 3, 4, 5, 6, 14) if is_direct_mode else (0, 1, 2, 3, 4, 5, 6)
        rules = [r for r in self._get_scene_rules(up) if r.verb_id in allowed_verbs]
        if not rules:
            return []

        base_f = bytearray(flags)
        if simulate_entry:
            for idx in range(0x32, 0x5A):
                base_f[idx] = 0

        if target_min_flag is not None:
            tm_idx, tm_val = target_min_flag
            if 0 <= tm_idx < len(base_f) and base_f[tm_idx] >= tm_val:
                return []

        def rule_has_new_route_write(r: SceneRule) -> bool:
            return any(
                idx >= 0x80 and idx not in (0x1FF, 0x2FF) and base_f[idx] != val
                for idx, val in r.writes
            ) or any(
                idx >= 0x80 and idx not in (0x1FF, 0x2FF)
                for idx, _ in r.inc_writes
            )

        def is_goal(r: SceneRule) -> bool:
            if target_min_flag is not None:
                return False
            if target_flag is not None:
                tf_idx, tf_val = target_flag
                return any(idx == tf_idx and val == tf_val for idx, val in r.writes)
            # Direct mode: ONLY actual story jumps exit/advance the scene directly.
            has_rw = rule_has_new_route_write(r)
            return any(
                _is_story_jump(j, up, r.verb_id, has_new_route_write=has_rw)
                for j in r.mes_jumps
            )

        # Backward-slice ANY flag written/incremented inside this scene that transitively enables a goal or .A6 swap
        scene_written = {
            idx
            for r in rules
            for idx, _ in (r.writes + r.inc_writes)
            if idx not in (0x1FF, 0x2FF)
        }
        useful_flags: set[int] = set()
        if target_min_flag is not None:
            tm_idx, _ = target_min_flag
            if tm_idx in scene_written:
                useful_flags.add(tm_idx)
            for r in rules:
                if any(idx == tm_idx for idx, _ in (r.writes + r.inc_writes)):
                    useful_flags.update(idx for idx in r.expr.ref_flags() if idx in scene_written)
        for r in rules:
            if is_goal(r) or any(not a.upper().endswith("I.A6") for a in r.a6_loads):
                useful_flags.update(idx for idx in r.expr.ref_flags() if idx in scene_written)
        changed = True
        while changed:
            changed = False
            for r in rules:
                if any(idx in useful_flags for idx, _ in (r.writes + r.inc_writes)):
                    for idx in r.expr.ref_flags():
                        if idx in scene_written and idx not in useful_flags:
                            useful_flags.add(idx)
                            changed = True
        sorted_flags = sorted(useful_flags)

        v16_cap = self._extract_v16_threshold(rules, base_f)
        start_v16 = 0 if simulate_entry else min(v16_cap, max(0, init_v16))

        post_goal = None
        if target_min_flag is not None:
            tm_idx, tm_val = target_min_flag
            post_goal = lambda fmap, _v16: fmap.get(tm_idx, base_f[tm_idx]) >= tm_val

        def goal_rank(r: SceneRule) -> int:
            forward = any(not _is_same_route_idle(up, j) for j in r.mes_jumps)
            if forward and r.verb_id == 0:
                return 0
            if forward:
                return 1
            return 2

        init_pairs_set = self._get_active_a6_pairs(
            up, base_f, pref_a6="" if simulate_entry else pref_a6
        )
        init_pairs = frozenset(init_pairs_set) if init_pairs_set is not None else None
        found_path = self._bfs_scene(
            rules,
            base_f,
            sorted_flags,
            is_goal,
            held_items=held_items,
            init_pairs=init_pairs,
            init_v16=start_v16,
            v16_cap=v16_cap,
            post_state_goal=post_goal,
            goal_rank=goal_rank if is_direct_mode else None,
        )
        return found_path or []

    def _solve_scene_to_unlock_move(
        self,
        mes_name: str,
        flags: bytes,
        move_rule: SceneRule,
        simulate_entry: bool = False,
        held_items: set[int] | None = None,
        pref_a6: str = "",
        init_v16: int = 0,
    ) -> list[SceneRule]:
        """Solve shortest click path in `mes_name` until blocked `move_rule` becomes enabled."""
        up = mes_name.upper()
        rules = [r for r in self._get_scene_rules(up) if r.verb_id in (0, 1, 2, 3, 4, 5, 6)]
        if not rules:
            return []

        base_f = bytearray(flags)
        if simulate_entry:
            for idx in range(0x32, 0x5A):
                base_f[idx] = 0

        scene_written = {
            idx
            for r in rules
            for idx, _ in r.writes
            if idx not in (0x1FF, 0x2FF)
        }
        useful_flags: set[int] = {
            idx for idx in move_rule.expr.ref_flags() if idx in scene_written
        }
        for r in rules:
            if any(not a.upper().endswith("I.A6") for a in r.a6_loads):
                useful_flags.update(idx for idx in r.expr.ref_flags() if idx in scene_written)
        changed = True
        while changed:
            changed = False
            for r in rules:
                if any(idx in useful_flags for idx, _ in r.writes):
                    for idx in r.expr.ref_flags():
                        if idx in scene_written and idx not in useful_flags:
                            useful_flags.add(idx)
                            changed = True
        sorted_flags = sorted(useful_flags)

        v16_cap = self._extract_v16_threshold(rules + [move_rule], base_f)
        if not sorted_flags and v16_cap == 0:
            return []
        start_v16 = 0 if simulate_entry else min(v16_cap, max(0, init_v16))

        init_map = {idx: base_f[idx] for idx in sorted_flags}

        def post_state_goal(fmap: dict[int, int], cur_v16: int) -> bool:
            eval_v16 = cur_v16 if v16_cap > 0 else None
            return self._eval_rule_in_state(move_rule, base_f, fmap, v16=eval_v16)

        if post_state_goal(init_map, start_v16):
            return []

        init_pairs_set = self._get_active_a6_pairs(
            up, base_f, pref_a6="" if simulate_entry else pref_a6
        )
        init_pairs = frozenset(init_pairs_set) if init_pairs_set is not None else None
        found_path = self._bfs_scene(
            rules,
            base_f,
            sorted_flags,
            is_goal=lambda _r: False,
            held_items=held_items,
            init_pairs=init_pairs,
            init_v16=start_v16,
            v16_cap=v16_cap,
            post_state_goal=post_state_goal,
        )
        return found_path or []

    def solve_current_scene(
        self,
        mes_name: str,
        flags: bytes,
        target_flag: tuple[int, int] | None = None,
        simulate_entry: bool = False,
        pref_bg: str = "",
        held_items: set[int] | None = None,
        pref_a6: str = "",
        init_v16: int = 0,
        target_min_flag: tuple[int, int] | None = None,
    ) -> list[ActionStep]:
        """
        Use bounded BFS over scene-mutated flags and click counter V[16] to find the shortest
        click sequence reaching `target_flag`, `target_min_flag`, or a direct story jump in `mes_name`.
        """
        found_path = self._solve_scene_rules(
            mes_name,
            flags,
            target_flag=target_flag,
            simulate_entry=simulate_entry,
            held_items=held_items,
            pref_a6=pref_a6,
            init_v16=init_v16,
            target_min_flag=target_min_flag,
        )
        if not found_path:
            return []
        return self._format_rule_path(
            mes_name.upper(), found_path, pref_bg=pref_bg, flags=flags, pref_a6=pref_a6
        )

    def _bfs_scene(
        self,
        rules: list[SceneRule],
        base_f: bytearray,
        sorted_flags: list[int],
        is_goal,
        held_items: set[int] | None = None,
        init_pairs: frozenset[tuple[int, int]] | None = None,
        init_v16: int = 0,
        v16_cap: int = 0,
        post_state_goal=None,
        goal_rank=None,
    ) -> list[SceneRule] | None:
        init_state = tuple(base_f[idx] for idx in sorted_flags)
        start_v16 = min(v16_cap, init_v16) if v16_cap > 0 else 0
        max_depth = 20 if v16_cap > 0 else 12
        max_visited = 2500 if v16_cap > 0 else 500

        queue: deque[
            tuple[tuple[int, ...], frozenset[tuple[int, int]] | None, int, list[SceneRule]]
        ] = deque([(init_state, init_pairs, start_v16, [])])
        visited: set[tuple[tuple[int, ...], frozenset[tuple[int, int]] | None, int]] = {
            (init_state, init_pairs, start_v16)
        }
        best_goal: tuple[int, int, list[SceneRule]] | None = None

        while queue and len(visited) < max_visited:
            cur_state, active_pairs, cur_v16, path = queue.popleft()
            if best_goal is not None and len(path) > best_goal[0]:
                break
            if len(path) >= max_depth:
                continue
            flag_map = dict(zip(sorted_flags, cur_state))
            eval_v16 = (cur_v16 + 1) if v16_cap > 0 else None

            # Evaluate rules in script order (first matching branch per (verb, hotspot, item))
            seen_actions: set[tuple[int | None, int | None, int | None]] = set()
            filler_candidates: list[SceneRule] = []
            for r in rules:
                if r.verb_id == 0 and r.item_id is None:
                    continue
                if (
                    held_items is not None
                    and r.verb_id == 0
                    and r.item_id is not None
                    and r.item_id not in held_items
                ):
                    continue
                if active_pairs is not None and r.hotspot_id is not None:
                    if r.verb_id == 0:
                        if not any(h == r.hotspot_id for h, _ in active_pairs):
                            continue
                    elif (r.hotspot_id, r.verb_id) not in active_pairs:
                        continue
                action_key = (r.verb_id, r.hotspot_id, r.item_id)
                if action_key in seen_actions:
                    continue
                if not self._eval_rule_in_state(r, base_f, flag_map, v16=eval_v16):
                    continue
                seen_actions.add(action_key)

                if is_goal(r):
                    if goal_rank is None:
                        return path + [r]
                    rk = goal_rank(r)
                    if best_goal is None or rk < best_goal[1]:
                        best_goal = (len(path), rk, path + [r])
                    continue

                # Jumping to another script exits this scene; do not continue BFS past a non-goal jump
                if r.mes_jumps:
                    continue

                if best_goal is not None:
                    continue

                next_map = dict(flag_map)
                state_changed = False
                for idx, val in r.writes:
                    if idx in next_map and next_map[idx] != val:
                        next_map[idx] = val
                        state_changed = True
                for idx, delta in r.inc_writes:
                    if idx in next_map:
                        nv = min(255, next_map[idx] + delta)
                        if nv != next_map[idx]:
                            next_map[idx] = nv
                            state_changed = True

                next_pairs = active_pairs
                if next_pairs is not None and r.a6_loads:
                    main_a6s = [
                        a.upper()
                        for a in r.a6_loads
                        if not a.upper().endswith("I.A6") and self.data_arc.has(a)
                    ]
                    if main_a6s:
                        new_pairs = frozenset(
                            (hid, rec[4] + 1)
                            for a6 in main_a6s
                            for hid, recs in self.get_a6_hotspots(a6).items()
                            for rec in recs
                        )
                        if new_pairs and new_pairs != next_pairs:
                            next_pairs = new_pairs
                            state_changed = True

                nxt_v16 = min(v16_cap, cur_v16 + 1) if v16_cap > 0 else 0
                if state_changed:
                    if post_state_goal is not None and post_state_goal(next_map, nxt_v16):
                        return path + [r]
                    nxt_state = tuple(next_map[idx] for idx in sorted_flags)
                    vkey = (nxt_state, next_pairs, nxt_v16)
                    if vkey not in visited:
                        visited.add(vkey)
                        queue.append((nxt_state, next_pairs, nxt_v16, path + [r]))
                elif v16_cap > 0 and nxt_v16 > cur_v16 and r.verb_id != 14:
                    filler_candidates.append(r)

            if best_goal is None and v16_cap > 0 and filler_candidates and cur_v16 < v16_cap:
                best_filler = None
                if path:
                    last = path[-1]
                    for fc in filler_candidates:
                        if (fc.verb_id, fc.hotspot_id) == (last.verb_id, last.hotspot_id):
                            best_filler = fc
                            break
                if best_filler is None:
                    for fc in filler_candidates:
                        if fc.verb_id == 2:
                            best_filler = fc
                            break
                if best_filler is None:
                    best_filler = filler_candidates[0]
                nxt_v16 = min(v16_cap, cur_v16 + 1)
                if post_state_goal is not None and post_state_goal(flag_map, nxt_v16):
                    return path + [best_filler]
                vkey = (cur_state, active_pairs, nxt_v16)
                if vkey not in visited:
                    visited.add(vkey)
                    queue.append((cur_state, active_pairs, nxt_v16, path + [best_filler]))
        return best_goal[2] if best_goal is not None else None

    def find_missing_item_branches(
        self, mes_name: str, flags: bytes, held_items: set[int]
    ) -> list[tuple[int, SceneRule]]:
        """Find goal rules whose flag conditions are already met except for an unowned item."""
        up = mes_name.upper()
        rules = [r for r in self._get_scene_rules(up) if r.verb_id == 0 and r.item_id is not None]
        owned_item_jumps: set[str] = set()
        for r in rules:
            if (
                r.item_id is not None
                and r.item_id in held_items
                and self._eval_rule_in_state(r, flags, {})
            ):
                owned_item_jumps.update(j.upper() for j in r.mes_jumps)
        found: list[tuple[int, SceneRule]] = []
        seen_items: set[int] = set()
        for r in rules:
            if r.item_id is None or r.item_id in held_items or r.item_id in seen_items:
                continue
            if r.mes_jumps and all(j.upper() in owned_item_jumps for j in r.mes_jumps):
                continue
            has_rw = any(
                idx >= 0x80 and idx not in (0x1FF, 0x2FF) and flags[idx] != val
                for idx, val in r.writes
            )
            is_story = any(
                _is_story_jump(j, up, r.verb_id, has_new_route_write=has_rw)
                for j in r.mes_jumps
            )
            if not is_story:
                continue
            if self._eval_rule_in_state(r, flags, {}):
                seen_items.add(r.item_id)
                found.append((r.item_id, r))
        return found

    def _parse_single_script_pickups(
        self, mes_name: str
    ) -> list[tuple[int, list[ai5_engine.ExprNode], int | None]]:
        up = mes_name.upper()
        if not self.vmes.has(up):
            return []
        buf = self.vmes.read_decompressed(up)
        if _PICKUP_NEEDLE_CP932 not in buf:
            return []
        jzs = ai5_engine.parse_jz_blocks(buf)
        results: list[tuple[int, list[ai5_engine.ExprNode], int | None]] = []
        seen_sig: set[tuple[int, int]] = set()
        for jp_name, iid in yuno_data.ITEM_JP_TO_ID.items():
            pat = f"［{jp_name}］を手に入れました".encode("cp932", errors="ignore")
            start = 0
            while True:
                pos = buf.find(pat, start)
                if pos == -1:
                    break
                start = pos + len(pat)
                enclosing = [blk for blk in jzs if blk.offset <= pos < blk.target]
                exprs = [blk.expr for blk in enclosing]
                req_item: int | None = None
                for blk in enclosing:
                    v_eqs, _ = ai5_engine.extract_expr_constraints(blk.expr)
                    if 8 in v_eqs:
                        req_item = v_eqs[8]
                sig = (iid, pos)
                if sig not in seen_sig:
                    seen_sig.add(sig)
                    results.append((iid, exprs, req_item))
        return results

    def get_script_item_pickups(
        self, mes_name: str
    ) -> list[tuple[int, list[ai5_engine.ExprNode], int | None]]:
        """Return cached `(item_id, enclosing_exprs, required_item_id)` entries for `mes_name`."""
        up = mes_name.upper()
        if up not in self._pickup_cache:
            items = self._parse_single_script_pickups(up)
            # Special case: 30_01.MES (Dry Well) delegates rope->silver medal pickup to 30I.MES
            if up == "30_01.MES":
                items = items + self._parse_single_script_pickups("30I.MES")
            self._pickup_cache[up] = items
        return self._pickup_cache[up]

    def is_item_pickup_active(
        self, mes_name: str, item_id: int, flags: bytes, held_items: set[int]
    ) -> bool:
        """True iff `item_id` is NOT yet held and at least one pickup branch in `mes_name` has its route flags met."""
        if item_id in held_items:
            return False
        for iid, exprs, req_item in self.get_script_item_pickups(mes_name):
            if iid != item_id:
                continue
            if req_item is not None and req_item not in held_items:
                continue
            if all(_eval_route_flags_only(ex, flags) for ex in exprs):
                return True
        return False

    def find_obtainable_items_now(
        self, current_mes: str, flags: bytes, held_items: set[int]
    ) -> tuple[list[tuple[int, str]], list[tuple[int, str, list[str]]]]:
        """Return `(in_current_scene, in_reachable_rooms)` for unheld items actively obtainable right now."""
        up = current_mes.upper()
        skip_ids: set[int] = {1}  # 父亲的信 is auto-handled by intro/cutscenes
        if 14 in held_items or 15 in held_items:
            skip_ids.update((14, 15))  # avoid spamming medal-swap pedestals once a medal is held

        in_current: list[tuple[int, str]] = []
        seen_ids: set[int] = set()
        for iid, _, _ in self.get_script_item_pickups(up):
            if iid in skip_ids or iid in seen_ids:
                continue
            if self.is_item_pickup_active(up, iid, flags, held_items):
                seen_ids.add(iid)
                in_current.append((iid, up))

        in_reachable: list[tuple[int, str, list[str]]] = []
        m_sub = _SUBSCENE_RE.match(up)
        in_locked_subscene = m_sub is not None and m_sub.group(3) != "01"
        if not in_locked_subscene and not _ROOM_SCRIPT_RE.match(up):
            _, reachable_scenes = self._build_reachable_world(up, flags)
            for sc, nav_path in reachable_scenes.items():
                if sc == up or not nav_path:
                    continue
                for iid, _, _ in self.get_script_item_pickups(sc):
                    if iid in skip_ids or iid in seen_ids:
                        continue
                    if self.is_item_pickup_active(sc, iid, flags, held_items):
                        seen_ids.add(iid)
                        in_reachable.append((iid, sc, nav_path))
            in_reachable.sort(key=lambda x: len(x[2]))

        return in_current, in_reachable

    def classify_missing_item(
        self,
        item_id: int,
        current_mes: str,
        flags: bytes,
        held_items: set[int],
    ) -> tuple[str, str, str]:
        """Classify a missing item into `(kind, guide_msg, light_msg)`."""
        up = current_mes.upper()
        name = yuno_data.ITEM_NAMES.get(item_id, f"道具#{item_id}")
        prefix, _, _ = yuno_data.parse_script_identity(up)
        src = yuno_data.ITEM_SOURCES.get(item_id)

        # 1. Actively obtainable right now (current scene or currently-reachable room)
        if self.is_item_pickup_active(up, item_id, flags, held_items):
            return (
                "now_reachable",
                f"【{name}】当前场景就能拿到，请留意调查/互动，别漏拿！",
                "当前缺少的道具本场景即可获取，请留意调查/互动。",
            )
        m_sub = _SUBSCENE_RE.match(up)
        in_locked = m_sub is not None and m_sub.group(3) != "01"
        if not in_locked and not _ROOM_SCRIPT_RE.match(up):
            _, reachable_scenes = self._build_reachable_world(up, flags)
            for sc, nav_path in reachable_scenes.items():
                if sc != up and nav_path and self.is_item_pickup_active(sc, item_id, flags, held_items):
                    _, _, r_cn = yuno_data.parse_script_identity(sc)
                    loc = r_cn.split(" · ")[-1]
                    return (
                        "now_reachable",
                        f"【{name}】当前路线现在就能拿到（前往：{loc}），别漏拿！",
                        "当前缺少的道具本路线现在就能拿到，建议先去搜寻取得。",
                    )

        if not src:
            return (
                "other_route_only",
                f"【{name}】当前背包未持有（可先留宝玉，去其他分支取得后再跳回使用）",
                "当前缺少某个关键道具，建议先放宝玉，拿到后再跳回。",
            )

        routes: dict = src.get("routes", {})
        cur_jumps = {j.upper() for r in self._get_scene_rules(up) for j in r.mes_jumps}

        # 2. Obtainable on the SAME route
        if prefix in routes:
            route_scripts, loc = routes[prefix]
            is_later = (
                any(s in cur_jumps for s in route_scripts)
                or up in src.get("later_after", ())
                or prefix in src.get("later_only_routes", ())
            )
            if is_later:
                return (
                    "same_route_later",
                    f"【{name}】本路线后续剧情才会拿到（并非前面漏拿！请先放宝玉，往后推至「{loc}」拿到后再跳回）",
                    "缺少的道具将在本路线后续剧情获得（并非前面漏拿），建议先放宝玉继续推进，拿到后再跳回。",
                )
            extra = "或已交出" if src.get("consumable") else ""
            return (
                "same_route_missed",
                f"【{name}】本路线此前有获取机会（可能前面漏拿{extra}；获取点：{loc}）",
                f"缺少的道具在本路线有获取机会（可能前面漏拿{extra}），可排查当前路线或回溯此前节点。",
            )

        # 3. Exclusive to OTHER route(s)
        summary = src.get("route_summary", "其他路线")
        return (
            "other_route_only",
            f"【{name}】当前分支不可获取（其他路线专属：需在【{summary}】拿到后，用宝玉跳回使用）",
            "缺少的道具属于其他路线专属（当前分支无法获取），建议先放宝玉，等以后走其他路线拿到后再跳回。",
        )

    def _format_missing_item_warnings(
        self,
        missing_branches: list[tuple[int, SceneRule]],
        mes_name: str,
        flags: bytes,
        held_items: set[int],
        *,
        is_optional: bool,
    ) -> tuple[str, str, str]:
        """Return `(guide_warning, warning_kind, light_warning)` for `missing_branches`."""
        if not missing_branches:
            return "", "", ""
        best_kind = ""
        guide_lines: list[str] = []
        light_lines: list[str] = []
        for iid, _ in missing_branches:
            kind, g_msg, l_msg = self.classify_missing_item(iid, mes_name, flags, held_items)
            if _WARNING_KIND_PRIORITY.get(kind, 0) > _WARNING_KIND_PRIORITY.get(best_kind, 0):
                best_kind = kind
            guide_lines.append(g_msg)
            if l_msg not in light_lines:
                light_lines.append(l_msg)
        prefix = "提示：此处另有需道具的特殊分支 — " if is_optional else "缺失道具说明："
        return (
            prefix + "；".join(guide_lines),
            best_kind,
            "；".join(light_lines),
        )

    def _format_rule_path(
        self,
        mes_name: str,
        path: list[SceneRule],
        pref_bg: str = "",
        flags: bytes | None = None,
        pref_a6: str = "",
    ) -> list[ActionStep]:
        """Collapse consecutive identical actions and attach Chinese labels & A6 rects."""
        grouped: list[tuple[SceneRule, int]] = []
        for r in path:
            if grouped:
                prev_r, cnt = grouped[-1]
                if (
                    prev_r.verb_id == r.verb_id
                    and prev_r.hotspot_id == r.hotspot_id
                    and prev_r.item_id == r.item_id
                ):
                    grouped[-1] = (r, cnt + 1)
                    continue
            grouped.append((r, 1))

        item_names = self._get_item_names(mes_name)
        _, room_num, scene_cn = yuno_data.parse_script_identity(mes_name)
        steps: list[ActionStep] = []

        for r, cnt in grouped:
            verb_key = r.verb_id if r.verb_id is not None else -1
            verb_cn = yuno_data.VERB_NAMES.get(verb_key, f"动作#{r.verb_id}")
            bg_name, a6_name, rects = self.resolve_scene_visuals(
                mes_name,
                pref_bg=pref_bg,
                hotspot_id=r.hotspot_id,
                flags=flags,
                pref_a6=pref_a6,
                verb_id=r.verb_id,
            )
            overlay_bg = self.resolve_portrait_overlay(mes_name, bg_name, a6_name)
            use_room_names = bool(room_num) and (
                not a6_name or a6_name.upper().startswith(f"H{room_num}")
            )
            raw_obj = (
                item_names.get(r.hotspot_id, "")
                if (use_room_names and r.hotspot_id is not None)
                else ""
            )
            pos_desc = yuno_data.describe_screen_position(rects)
            obj_cn = yuno_data.translate_object_name(
                raw_obj,
                mes_name,
                r.hotspot_id,
                texts=r.texts,
                verb_id=r.verb_id,
                pos_desc=pos_desc,
            )

            item_cn = ""
            if r.verb_id == 0 and r.item_id is not None:
                item_cn = yuno_data.ITEM_NAMES.get(r.item_id, f"道具#{r.item_id}")
                if r.hotspot_id is None:
                    title = f"使用道具【{item_cn}】"
                else:
                    title = f"对 [{obj_cn}] 使用道具【{item_cn}】"
            elif cnt > 1:
                title = f"连续{verb_cn} [{obj_cn}] {cnt} 次"
            else:
                title = f"{verb_cn} [{obj_cn}]"

            scene_short = scene_cn.split(" · ")[-1]
            detail_parts = [scene_short]
            if pos_desc:
                detail_parts.append(pos_desc)
            if r.verb_id == 0 and item_cn:
                if rects:
                    detail_parts.append(f"从底部道具栏选择【{item_cn}】后点击红框处")
                else:
                    detail_parts.append(f"从底部道具栏选择并使用【{item_cn}】")
            elif rects:
                detail_parts.append(f"移至红框处（出现「{verb_cn}」图标）点击 {cnt} 次")
            else:
                detail_parts.append(f"使用「{verb_cn}」点击 {cnt} 次")
            if r.mes_jumps:
                has_rw = bool(
                    flags is not None
                    and any(
                        idx >= 0x80 and idx not in (0x1FF, 0x2FF) and flags[idx] != val
                        for idx, val in r.writes
                    )
                )
                story_j = [
                    j
                    for j in r.mes_jumps
                    if _is_story_jump(j, mes_name, r.verb_id, has_new_route_write=has_rw)
                ]
                if story_j:
                    detail_parts.append("触发新剧情")

            writes_parts = [f"F[0x{i:x}]={v}" for i, v in r.writes] + [
                f"F[0x{i:x}]+={d}" for i, d in r.inc_writes
            ]
            writes_str = ", ".join(writes_parts)
            debug_parts = [f"{mes_name} @{r.offset:04x}"]
            debug_parts.append(f"V[21]={r.verb_id}, V[13]={r.hotspot_id}")
            if r.item_id is not None:
                debug_parts.append(f"V[8]={r.item_id}")
            if writes_str:
                debug_parts.append(f"writes({writes_str})")
            if r.mes_jumps:
                debug_parts.append(f"jump={r.mes_jumps}")

            steps.append(
                ActionStep(
                    title=title,
                    detail=" | ".join(detail_parts),
                    debug_info=" | ".join(debug_parts),
                    scene_mes=mes_name,
                    bg_name=bg_name,
                    a6_name=a6_name,
                    hotspot_id=r.hotspot_id,
                    rects=rects,
                    verb_id=r.verb_id,
                    repeat=cnt,
                    item_id=r.item_id,
                    quote=" / ".join(r.texts[:3]),
                    overlay_bg=overlay_bg,
                )
            )
        return steps

    def _is_writer_reachable(self, writer: FlagWriter, flags: bytes) -> bool:
        """Check whether all route-flag prerequisites (>=0x80) of a writer are currently met."""
        if writer.rule is not None:
            _, f_eqs = ai5_engine.extract_expr_constraints(writer.rule.expr)
            if f_eqs:
                for fidx, fval in f_eqs:
                    if fidx >= 0x80 and flags[fidx] != fval:
                        return False
                return True
            dnf = ai5_engine.extract_flag_dnf_bounds(writer.rule.expr)
            if dnf:
                for clause in dnf:
                    ok = True
                    for fidx, op, fval in clause:
                        if fidx >= 0x80:
                            if op == "==" and flags[fidx] != fval:
                                ok = False
                                break
                            if op == ">=" and flags[fidx] < fval:
                                ok = False
                                break
                    if ok:
                        return True
                return False
            for fidx in writer.rule.expr.ref_flags():
                if fidx >= 0x80 and flags[fidx] == 0:
                    return False
            return True

        if writer.room_branch_expr is not None:
            val = writer.room_branch_expr.eval_with(flags)
            return val is not None and val != 0
        return False

    def solve(self, state: GameState) -> HintResult:
        """Produce a complete hint result from current GameState, including branch alerts."""
        res = self._solve_core(state)
        if state.mes_name and state.source != "none":
            res.branch_alerts = detect_branch_alerts(self, state)
        return res

    def _solve_core(self, state: GameState) -> HintResult:
        """Core state-machine and route-progression solver."""
        mes_name = state.mes_name.upper()
        prefix, _, scene_label = yuno_data.parse_script_identity(mes_name)
        route_label = yuno_data.ROUTE_NAMES.get(prefix, "未知路线")
        def_bg, def_a6, _ = self.resolve_scene_visuals(
            mes_name, pref_bg=state.bg_name, flags=state.flags, pref_a6=state.a6_name
        )
        def_overlay = self.resolve_portrait_overlay(mes_name, def_bg, def_a6)

        if not mes_name or state.source == "none":
            return HintResult(
                route_label="未连接",
                scene_label="未检测到游戏",
                summary="请先启动 YU-NO 游戏，或在右上角选择正确的游戏目录。",
                status_kind="unknown",
            )

        # If currently in a room-entry script or a cutscene with no interactive rules,
        # keep the player focused on advancing dialogue instead of redirecting across the map.
        rules = self._get_scene_rules(mes_name)
        if _ROOM_SCRIPT_RE.match(mes_name) or not rules:
            room_short = scene_label.split(" · ")[-1]
            return HintResult(
                route_label=route_label,
                scene_label=scene_label,
                summary=f"当前正处于【{room_short}】剧情演出中，继续点击推进对话即可。",
                status_kind="cutscene",
                steps=[],
                default_bg=def_bg,
                default_a6=def_a6,
                default_overlay=def_overlay,
            )

        held_items: set[int] | None = (
            set(state.items)
            if (state.has_inventory or state.source == "live_ram" or len(state.items) > 0)
            else None
        )

        # Stage 1: Direct in-scene story jump (puzzle/dialogue inside current scene)
        init_v16 = state.vars_v[16] if len(state.vars_v) > 16 else 0
        in_scene_steps = self.solve_current_scene(
            mes_name,
            state.flags,
            simulate_entry=False,
            pref_bg=state.bg_name,
            held_items=held_items,
            pref_a6=state.a6_name,
            init_v16=init_v16,
        )
        missing_branches = (
            self.find_missing_item_branches(mes_name, state.flags, held_items)
            if held_items is not None
            else []
        )
        missing_item_names = "、".join(
            yuno_data.ITEM_NAMES.get(iid, f"道具#{iid}") for iid, _ in missing_branches
        )

        if in_scene_steps:
            warning, warning_kind, warning_light = (
                self._format_missing_item_warnings(
                    missing_branches, mes_name, state.flags, held_items, is_optional=True
                )
                if missing_branches and held_items is not None
                else ("", "", "")
            )
            return HintResult(
                route_label=route_label,
                scene_label=scene_label,
                summary=f"当前场景即可推进剧情！按下方 {len(in_scene_steps)} 步操作即可离开/触发下一段：",
                status_kind="in_scene",
                steps=in_scene_steps,
                default_bg=in_scene_steps[0].bg_name or def_bg,
                default_a6=in_scene_steps[0].a6_name or def_a6,
                default_overlay=in_scene_steps[0].overlay_bg or def_overlay,
                item_warning=warning,
                item_warning_kind=warning_kind,
                item_warning_light=warning_light,
            )

        # Stage 2 & Stage 3: Reachable World-Graph & Causal Prerequisite Solver
        route_key = yuno_data.parse_route_key(mes_name)
        world_plan = self._solve_world_graph(
            mes_name,
            route_key,
            state.flags,
            state.bg_name,
            state.a6_name,
            held_items,
            init_v16=init_v16,
        )

        if missing_branches and world_plan is None:
            locked_steps = self._format_rule_path(
                mes_name,
                [r for _, r in missing_branches],
                pref_bg=state.bg_name,
                flags=state.flags,
                pref_a6=state.a6_name,
            )
            warning, warning_kind, warning_light = (
                self._format_missing_item_warnings(
                    missing_branches, mes_name, state.flags, held_items, is_optional=False
                )
                if held_items is not None
                else (f"背包当前未持有【{missing_item_names}】", "", "")
            )
            return HintResult(
                route_label=route_label,
                scene_label=scene_label,
                summary=f"⚠️ 当前缺少道具【{missing_item_names}】（背包中尚未持有），需先取得对应道具后才能触发：",
                status_kind="in_scene",
                steps=locked_steps,
                default_bg=(locked_steps[0].bg_name if locked_steps else def_bg) or def_bg,
                default_a6=(locked_steps[0].a6_name if locked_steps else def_a6) or def_a6,
                default_overlay=(
                    (locked_steps[0].overlay_bg if locked_steps else def_overlay)
                    or def_overlay
                ),
                item_warning=warning,
                item_warning_kind=warning_kind,
                item_warning_light=warning_light,
            )

        if world_plan is not None:
            return world_plan

        return HintResult(
            route_label=route_label,
            scene_label=scene_label,
            summary="当前场景暂无未完成的直接主线事件，可尝试在可移动地点间探索或查看宝玉分支。",
            status_kind="unknown",
            steps=[],
            default_bg=def_bg,
            default_a6=def_a6,
            default_overlay=def_overlay,
        )

    def get_direct_move_rooms(self, scene_mes: str, flags: bytes) -> list[str]:
        """Return room-dispatcher scripts (`X##.MES`) directly reachable in 1 hop from `scene_mes`."""
        up = scene_mes.upper()
        out: list[str] = []
        rules = self._get_scene_rules(up)
        # 1. Standard Move verb (V[21] == 14): first matching rule per V[13] wins
        seen_hids: set[int | None] = set()
        for r in rules:
            if r.verb_id != 14:
                continue
            if r.hotspot_id in seen_hids:
                continue
            if self._eval_rule_in_state(r, flags, {}):
                seen_hids.add(r.hotspot_id)
                for j in r.mes_jumps:
                    jup = j.upper()
                    if _ROOM_SCRIPT_RE.match(jup) and jup not in out:
                        out.append(jup)

        # 2. Door / shop / Isekai directional transitions (non-14 verb jumping to room dispatcher without being a story jump)
        seen_non14: set[tuple[int | None, int | None]] = set()
        for r in rules:
            if r.verb_id not in (1, 2, 3, 4, 5, 6):
                continue
            key = (r.verb_id, r.hotspot_id)
            if key in seen_non14:
                continue
            if self._eval_rule_in_state(r, flags, {}):
                seen_non14.add(key)
                has_rw = any(
                    idx >= 0x80 and idx not in (0x1FF, 0x2FF) and flags[idx] != val
                    for idx, val in r.writes
                )
                for j in r.mes_jumps:
                    jup = j.upper()
                    if (
                        _ROOM_SCRIPT_RE.match(jup)
                        and not _is_story_jump(jup, up, r.verb_id, has_new_route_write=has_rw)
                        and jup not in out
                    ):
                        out.append(jup)
        return out

    def _build_reachable_world(
        self, start_mes: str, flags: bytes
    ) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
        """
        BFS from `start_mes` over currently-open Move/door transitions.
        Returns `(reachable_rooms, reachable_scenes)` mapping script -> shortest room path.
        """
        start_up = start_mes.upper()
        reachable_rooms: dict[str, list[str]] = {}
        reachable_scenes: dict[str, list[str]] = {start_up: []}
        queue: deque[tuple[str, list[str]]] = deque([(start_up, [])])

        while queue and len(reachable_scenes) < 80:
            cur_scene, path = queue.popleft()
            for nxt_room in self.get_direct_move_rooms(cur_scene, flags):
                if nxt_room in reachable_rooms:
                    continue
                npath = path + [nxt_room]
                reachable_rooms[nxt_room] = npath
                # Follow room dispatcher's currently-taken branch into its sub-scene
                for blk in self._get_room_chain(nxt_room):
                    val = blk.expr.eval_with(flags)
                    if val is not None and val != 0:
                        for dst in blk.mes_jumps:
                            dup = dst.upper()
                            if (
                                self.vmes.has(dup)
                                and not _ROOM_SCRIPT_RE.match(dup)
                                and dup not in reachable_scenes
                            ):
                                reachable_scenes[dup] = npath
                                # Only continue BFS expansion through idle _01 scenes (event subscenes lock movement until finished)
                                m_sub = _SUBSCENE_RE.match(dup)
                                if m_sub and m_sub.group(3) == "01":
                                    queue.append((dup, npath))
                        break
        return reachable_rooms, reachable_scenes

    @staticmethod
    def _format_nav_step(
        current_mes: str,
        nav_path: list[str],
        r_bg: str,
        r_a6: str,
        r_overlay: str = "",
        purpose: str = "直接触发剧情",
        debug_info: str = "",
        quote: str = "",
    ) -> ActionStep:
        target_room = nav_path[-1]
        _, _, cur_cn = yuno_data.parse_script_identity(current_mes)
        cur_short = cur_cn.split(" · ")[-1]
        _, _, target_cn = yuno_data.parse_script_identity(target_room)
        target_short = target_cn.split(" · ")[-1]
        hop_names = [
            yuno_data.parse_script_identity(rm)[2].split(" · ")[-1] for rm in nav_path
        ]
        if len(nav_path) == 1:
            title = f"移动前往 [{target_short}] {purpose}".strip()
            detail = f"在当前【{cur_short}】选择「移动」→【{target_short}】"
        else:
            route_str = " → ".join(hop_names)
            title = f"依次移动前往 [{target_short}] {purpose}".strip()
            detail = f"移动路线：{route_str}"
        return ActionStep(
            title=title,
            detail=detail,
            debug_info=debug_info or f"nav={nav_path}",
            scene_mes=target_room,
            bg_name=r_bg,
            a6_name=r_a6,
            overlay_bg=r_overlay,
            quote=quote,
        )

    def _evaluate_room_event(
        self,
        room_mes: str,
        route_key: str,
        flags: bytes,
        held_items: set[int] | None,
    ) -> tuple[ai5_engine.JzBlock, str, list[ActionStep], bool] | None:
        """
        State-transition invariance check: return `(blk, dst_mes, follow_steps, is_non_fallback)`
        iff entering `room_mes` under `flags` triggers a genuine state-advancing story event.
        """
        m_rm = _ROOM_SCRIPT_RE.match(room_mes.upper())
        if not m_rm:
            return None
        idle_mes = f"{m_rm.group(1)}{m_rm.group(2)}_01.MES"

        for blk in self._get_room_chain(room_mes):
            val = blk.expr.eval_with(flags)
            if val is None or val == 0:
                continue

            is_non_fallback = blk.expr.to_str() != "(F[0x0] == 0)"
            blk_new_writes = [
                (f, v)
                for f, v in blk.writes
                if f >= 0x80 and f not in (0x1FF, 0x2FF) and flags[f] != v
            ]
            post_flags = bytearray(flags)
            for f, v in blk.writes:
                if 0 <= f < len(post_flags):
                    post_flags[f] = v

            dst_mes = blk.mes_jumps[0].upper() if blk.mes_jumps else ""
            if not dst_mes:
                return None

            # 1. Ending script
            if "END" in dst_mes:
                return (blk, dst_mes, [], is_non_fallback)

            # 1b. Cross-route entry (e.g. E18.MES -> F18_02.MES, 09.MES -> C09_01.MES)
            cur_pfx, _, _ = yuno_data.parse_script_identity(room_mes)
            dst_pfx, _, _ = yuno_data.parse_script_identity(dst_mes)
            if (
                is_non_fallback
                and dst_pfx
                and dst_pfx != cur_pfx
                and not _ROOM_SCRIPT_RE.match(dst_mes)
                and self.vmes.has(dst_mes)
            ):
                t_jumps, _, _, _ = ai5_engine.scan_refs(self.vmes.read_decompressed(dst_mes))
                t_prefs = {
                    yuno_data.parse_script_identity(tj)[0]
                    for tj in t_jumps
                    if yuno_data.parse_script_identity(tj)[1]
                }
                if not (cur_pfx in t_prefs and dst_pfx not in t_prefs):
                    follow_steps: list[ActionStep] = []
                    if self._get_scene_rules(dst_mes):
                        rp = self._solve_scene_rules(
                            dst_mes, bytes(post_flags), simulate_entry=True, held_items=held_items
                        )
                        if rp:
                            follow_steps = self._format_rule_path(
                                dst_mes, rp, flags=bytes(post_flags)
                            )
                    return (blk, dst_mes, follow_steps, True)

            # 2. Bounce-back to another room dispatcher (e.g. E28.MES -> E27.MES): only if external unlock written
            if _ROOM_SCRIPT_RE.match(dst_mes):
                if any(
                    self._is_external_unlock_flag(route_key, f, room_mes)
                    for f, _ in blk_new_writes
                ):
                    return (blk, dst_mes, [], is_non_fallback)
                return None

            if not self.vmes.has(dst_mes):
                return None

            is_idle_dst = _is_same_route_idle(room_mes, dst_mes)

            # 3. Pure non-interactive cutscene script
            if not self._get_scene_rules(dst_mes):
                cut_writes = [
                    (f, v)
                    for f, v in ai5_engine.scan_flag_writes(self.vmes.read_decompressed(dst_mes))
                    if f >= 0x80 and f not in (0x1FF, 0x2FF) and post_flags[f] != v
                ]
                if not is_idle_dst and (blk_new_writes or cut_writes):
                    return (blk, dst_mes, [], is_non_fallback)
                if any(
                    self._is_external_unlock_flag(route_key, f, room_mes)
                    for f, _ in (blk_new_writes + cut_writes)
                ):
                    return (blk, dst_mes, [], is_non_fallback)
                return None

            # 4. Interactive sub-scene (e.g. C18_02.MES Toyotomi, 05_02.MES Kanna, 10_01.MES Eriko, C24.MES guard)
            rule_path = self._solve_scene_rules(
                dst_mes,
                bytes(post_flags),
                simulate_entry=True,
                held_items=held_items,
            )
            if rule_path:
                path_new_writes = [
                    (f, v)
                    for r in rule_path
                    for f, v in r.writes
                    if f >= 0x80 and f not in (0x1FF, 0x2FF) and post_flags[f] != v
                ]
                last_jumps = [j.upper() for j in rule_path[-1].mes_jumps]
                jumps_beyond_idle = any(not _is_same_route_idle(room_mes, j) for j in last_jumps)
                if blk_new_writes or path_new_writes or jumps_beyond_idle:
                    follow_steps = self._format_rule_path(
                        dst_mes, rule_path, flags=bytes(post_flags)
                    )
                    return (blk, dst_mes, follow_steps, is_non_fallback)

            # 5. Inline cutscene in X##.MES before landing in idle X##_01.MES (e.g. C24.MES setting F[0x15e]=1, 09.MES -> C09_01.MES)
            if not is_idle_dst and blk_new_writes:
                return (blk, dst_mes, [], is_non_fallback)
            if any(
                self._is_external_unlock_flag(route_key, f, room_mes)
                for f, _ in blk_new_writes
            ):
                return (blk, dst_mes, [], is_non_fallback)
            # 6. Safety net for non-idle interactive event subscenes whose exit depends on external unlocks
            if not is_idle_dst and self.vmes.has(dst_mes):
                sub_writes = ai5_engine.scan_flag_writes(self.vmes.read_decompressed(dst_mes))
                if any(
                    f >= 0x80
                    and f not in (0x1FF, 0x2FF)
                    and post_flags[f] != v
                    and self._is_external_unlock_flag(route_key, f, room_mes)
                    for f, v in sub_writes
                ):
                    return (blk, dst_mes, [], is_non_fallback)
            return None

        return None

    def _extract_event_writes_and_post_flags(
        self,
        blk: ai5_engine.JzBlock,
        dst_mes: str,
        flags: bytes,
        held_items: set[int] | None,
    ) -> tuple[list[tuple[int, int]], bytes]:
        """Collect all new route-flag writes (>=0x80) produced by entering `blk` + its sub-scene."""
        post_f = bytearray(flags)
        w_blk = [
            (f, v)
            for f, v in blk.writes
            if f >= 0x80 and f not in (0x1FF, 0x2FF) and flags[f] != v
        ]
        for f, v in blk.writes:
            if 0 <= f < len(post_f):
                post_f[f] = v

        w_sub: list[tuple[int, int]] = []
        if dst_mes and self.vmes.has(dst_mes):
            if self._get_scene_rules(dst_mes):
                rpath = self._solve_scene_rules(
                    dst_mes, bytes(post_f), simulate_entry=True, held_items=held_items
                )
                for r in rpath:
                    for f, v in r.writes:
                        if f >= 0x80 and f not in (0x1FF, 0x2FF) and post_f[f] != v:
                            w_sub.append((f, v))
                            post_f[f] = v
            else:
                for f, v in ai5_engine.scan_flag_writes(self.vmes.read_decompressed(dst_mes)):
                    if f >= 0x80 and f not in (0x1FF, 0x2FF) and post_f[f] != v:
                        w_sub.append((f, v))
                        post_f[f] = v

        return list(dict.fromkeys(w_blk + w_sub)), bytes(post_f)

    def _extract_event_character(
        self, room_mes: str, blk: ai5_engine.JzBlock, dst_mes: str
    ) -> str:
        if self.vmes.has(room_mes):
            buf = self.vmes.read_decompressed(room_mes)
            if 0 <= blk.offset < blk.target <= len(buf):
                ch = yuno_data.infer_character_name(buf[blk.offset : blk.target])
                if ch:
                    return ch
        if dst_mes and self.vmes.has(dst_mes):
            ch = yuno_data.infer_character_name(self.vmes.read_decompressed(dst_mes)[:8192])
            if ch:
                return ch
        return ""

    def _classify_multi_events(
        self,
        current_mes: str,
        event_hits: list[
            tuple[tuple[int, int], str, list[str], ai5_engine.JzBlock, str, list[ActionStep]]
        ],
        cur_prefix: str,
        route_key: str,
        flags: bytes,
        held_items: set[int] | None,
    ) -> tuple[str, list[ActionStep]]:
        """
        Analyze all concurrently active events for:
        - cross-route jumps,
        - forward-simulated mutual exclusivity,
        - downstream main-story vs optional side impact,
        - featured character name.
        """
        analyzed: list[dict] = []
        route_rooms = self._get_route_room_scripts(route_key)
        all_hits_info: list[tuple[str, list[str], ai5_engine.JzBlock, str, list[ActionStep], tuple[int, int]]] = [
            (rname, nav, blk, dst, follow, prio)
            for prio, rname, nav, blk, dst, follow in event_hits
        ]

        for rname, nav, blk, dst, follow, prio in all_hits_info:
            all_w, post_f = self._extract_event_writes_and_post_flags(
                blk, dst, flags, held_items
            )
            char_name = self._extract_event_character(rname, blk, dst)

            dst_pfx, _, _ = yuno_data.parse_script_identity(dst)
            direct_cross = ""
            if "END" in dst:
                direct_cross = "END"
            elif dst_pfx and dst_pfx != cur_prefix and self.vmes.has(dst):
                t_jumps, _, _, _ = ai5_engine.scan_refs(self.vmes.read_decompressed(dst))
                t_prefs = {
                    yuno_data.parse_script_identity(tj)[0]
                    for tj in t_jumps
                    if yuno_data.parse_script_identity(tj)[1]
                }
                if not (cur_prefix in t_prefs and dst_pfx not in t_prefs):
                    direct_cross = dst_pfx

            cancels: list[str] = []
            for rB, *_ in all_hits_info:
                if rB == rname:
                    continue
                if self._evaluate_room_event(rB, route_key, post_f, held_items) is None:
                    _, _, rB_cn = yuno_data.parse_script_identity(rB)
                    cancels.append(rB_cn.split(" · ")[-1])

            unlocks_same: list[str] = []
            unlocks_cross: set[str] = set()
            if direct_cross:
                unlocks_cross.add(direct_cross)
            for fidx, fval in all_w:
                for r2 in route_rooms:
                    if r2 == rname:
                        continue
                    for b2 in self._get_room_chain(r2):
                        if fidx not in b2.expr.ref_flags():
                            continue
                        dnf = ai5_engine.extract_flag_dnf(b2.expr)
                        if any((fidx, fval) in cl for cl in dnf):
                            if r2 not in unlocks_same:
                                unlocks_same.append(r2)
                            for j in b2.mes_jumps:
                                jp, _, _ = yuno_data.parse_script_identity(j)
                                if jp and jp != cur_prefix:
                                    unlocks_cross.add(jp)

            analyzed.append(
                {
                    "prio": prio,
                    "rname": rname,
                    "nav": nav,
                    "blk": blk,
                    "dst": dst,
                    "follow": follow,
                    "char": char_name,
                    "direct_cross": direct_cross,
                    "cancels": cancels,
                    "unlocks_same": unlocks_same,
                    "unlocks_cross": unlocks_cross,
                }
            )

        # Shared downstream convergence rooms (e.g. C24.MES requiring both C04 & C06)
        room_counts: dict[str, int] = {}
        for item in analyzed:
            if not item["cancels"] and not item["direct_cross"]:
                for r2 in item["unlocks_same"]:
                    room_counts[r2] = room_counts.get(r2, 0) + 1
        shared_targets = {r2 for r2, cnt in room_counts.items() if cnt >= 2}

        cur_route_full = yuno_data.ROUTE_NAMES.get(cur_prefix, "当前路线")
        cur_route_short = cur_route_full.split(" / ")[0]

        for item in analyzed:
            ch = item["char"]
            cancels = item["cancels"]
            direct_cross = item["direct_cross"]
            unlocks_same = item["unlocks_same"]
            unlocks_cross = item["unlocks_cross"]

            if direct_cross:
                rt_cn = (
                    "结局分支"
                    if direct_cross == "END"
                    else yuno_data.ROUTE_NAMES.get(direct_cross, f"{direct_cross}线")
                )
                item["tier"] = 0
                item["tag_kind"] = "cross"
                item["tag"] = f"🔀 切入【{rt_cn}】" + (" · 互斥" if cancels else "")
                who = f"遇上{ch}，" if ch else ""
                c_txt = f"并关闭【{' / '.join(cancels[:2])}】事件" if cancels else ""
                item["note"] = f"{who}触发后将切入【{rt_cn}】{c_txt}（建议先留宝玉）"
            elif cancels:
                item["tier"] = 0
                item["tag_kind"] = "exclusive"
                item["tag"] = f"⚠️ 留在【{cur_route_short}】· 互斥"
                who = f"遇上{ch}，" if ch else ""
                item["note"] = (
                    f"{who}留在【{cur_route_full}】，会关闭【{' / '.join(cancels[:2])}】事件（建议先留宝玉）"
                )
            elif unlocks_same or unlocks_cross:
                item["tier"] = 0
                item["tag_kind"] = "main"
                who = f"遇上{ch} · " if ch else ""
                shared_match = [r2 for r2 in unlocks_same if r2 in shared_targets]
                if shared_match:
                    sh_short = yuno_data.parse_script_identity(shared_match[0])[2].split(" · ")[-1]
                    item["shared_short"] = sh_short
                    item["tag"] = "📌 本线必经 · 不互斥"
                    item["note"] = f"{who}顺序不限，全部触发后推进【{sh_short}】主线"
                else:
                    u_short = (
                        yuno_data.parse_script_identity(unlocks_same[0])[2].split(" · ")[-1]
                        if unlocks_same
                        else "后续"
                    )
                    item["tag"] = "📌 本线主线 · 不互斥"
                    item["note"] = f"{who}推进【{cur_route_full}】后续（【{u_short}】），不影响其他事件"
            else:
                item["tier"] = 1
                item["tag_kind"] = "side"
                who = f"遇上{ch} · " if ch else ""
                item["tag"] = "⭐ 可选支线 · 不影响路线"
                item["note"] = f"{who}仅角色支线剧情，不影响主线与路线走向"

        analyzed.sort(key=lambda x: (x["tier"], x["prio"][0], x["prio"][1]))
        steps: list[ActionStep] = []
        for item in analyzed[:3]:
            rname = item["rname"]
            nav_path = item["nav"]
            blk = item["blk"]
            dst_mes = item["dst"]
            follow_steps = item["follow"]

            vis_scene = dst_mes if self.vmes.has(dst_mes) else rname
            r_bg, r_a6, _ = self.resolve_scene_visuals(vis_scene, flags=flags)
            r_ov = self.resolve_portrait_overlay(vis_scene, r_bg, r_a6)
            dbg = f"{rname} @{blk.offset:04x} cond={blk.expr.to_str()} -> {dst_mes} via {nav_path}"
            nav_step = self._format_nav_step(
                current_mes,
                nav_path,
                r_bg,
                r_a6,
                r_overlay=r_ov,
                purpose="触发事件",
                debug_info=dbg,
                quote=" / ".join(blk.texts[:3]),
            )
            nav_step.tag = item["tag"]
            nav_step.tag_kind = item["tag_kind"]
            nav_step.detail = f"{nav_step.detail} | {item['note']}"
            if follow_steps:
                nav_step.detail += f"（到达后：{follow_steps[0].title}）"
            steps.append(nav_step)

        has_split = any(s.tag_kind in ("cross", "exclusive") for s in steps)
        shared_shorts = [item["shared_short"] for item in analyzed[:3] if "shared_short" in item]
        if has_split:
            summary = "⚠️ 当前存在路线/互斥分歧（触发其一可能切线或关闭其他事件，建议先留宝玉）："
        elif shared_shorts and all(s.tag_kind == "main" for s in steps):
            summary = f"当前有 {len(steps)} 个并行的【{cur_route_full}】前置事件（不互斥、顺序不限，全部触发推进【{shared_shorts[0]}】）："
        else:
            summary = f"当前有 {len(steps)} 个可触发事件（不互斥，按下方标签区分主线与支线）："
        return summary, steps

    def _solve_world_graph(
        self,
        current_mes: str,
        route_key: str,
        flags: bytes,
        pref_bg: str = "",
        pref_a6: str = "",
        held_items: set[int] | None = None,
        init_v16: int = 0,
    ) -> HintResult | None:
        prefix, _, cur_scene_label = yuno_data.parse_script_identity(current_mes)
        route_label = yuno_data.ROUTE_NAMES.get(prefix, "共通线")

        reachable_rooms, reachable_scenes = self._build_reachable_world(current_mes, flags)

        # Stage 2: Check all physically reachable rooms for immediate story events
        event_hits: list[
            tuple[tuple[int, int], str, list[str], ai5_engine.JzBlock, str, list[ActionStep]]
        ] = []
        for rname, nav_path in reachable_rooms.items():
            ev = self._evaluate_room_event(rname, route_key, flags, held_items)
            if ev is not None:
                blk, dst_mes, follow_steps, is_non_fb = ev
                # Sort by shortest hop count first, then explicit condition before fallback
                prio = (len(nav_path), 0 if is_non_fb else 1)
                event_hits.append((prio, rname, nav_path, blk, dst_mes, follow_steps))

        if event_hits:
            event_hits.sort(key=lambda x: x[0])
            steps: list[ActionStep] = []
            if len(event_hits) == 1:
                _, rname, nav_path, blk, dst_mes, follow_steps = event_hits[0]
                _, _, r_cn = yuno_data.parse_script_identity(rname)
                r_short = r_cn.split(" · ")[-1]
                vis_scene = dst_mes if self.vmes.has(dst_mes) else rname
                r_bg, r_a6, _ = self.resolve_scene_visuals(vis_scene, flags=flags)
                r_ov = self.resolve_portrait_overlay(vis_scene, r_bg, r_a6)
                dbg = f"{rname} @{blk.offset:04x} cond={blk.expr.to_str()} -> {dst_mes} via {nav_path}"
                steps.append(
                    self._format_nav_step(
                        current_mes,
                        nav_path,
                        r_bg,
                        r_a6,
                        r_overlay=r_ov,
                        purpose="触发剧情",
                        debug_info=dbg,
                        quote=" / ".join(blk.texts[:3]),
                    )
                )
                steps.extend(follow_steps)
                summary = (
                    f"下一步主线在【{r_short}】！按下方路线移动并完成互动即可推进："
                    if follow_steps
                    else f"下一步主线在【{r_short}】！按下方路线移动即可触发剧情："
                )
            else:
                summary, steps = self._classify_multi_events(
                    current_mes, event_hits, prefix, route_key, flags, held_items
                )

            return HintResult(
                route_label=route_label,
                scene_label=cur_scene_label,
                summary=summary,
                status_kind="go_room",
                steps=steps,
                default_bg=steps[0].bg_name,
                default_a6=steps[0].a6_name,
                default_overlay=steps[0].overlay_bg,
            )

        # Stage 2.5: Local-flag / V[16] Move-Exit Unlock Solver (e.g. C21_01 Look Coffee Shop -> C27.MES)
        ordered_scenes = sorted(
            reachable_scenes.keys(),
            key=lambda sc: (0 if sc == current_mes else 1, len(reachable_scenes[sc]), sc),
        )
        for sc_name in ordered_scenes:
            mrules = [r for r in self._get_scene_rules(sc_name) if r.verb_id == 14]
            by_hid: dict[int | None, list[SceneRule]] = {}
            for r in mrules:
                by_hid.setdefault(r.hotspot_id, []).append(r)

            for hid, hrules in by_hid.items():
                taken_m = len(hrules)
                for idx, r in enumerate(hrules):
                    if self._eval_rule_in_state(
                        r,
                        flags,
                        {},
                        v16=(init_v16 if (sc_name == current_mes and "V[16]" in r.expr.to_str()) else None),
                    ):
                        taken_m = idx
                        break
                if taken_m < len(hrules) and hrules[taken_m].mes_jumps:
                    continue  # Already open in this direction

                for r_move in hrules[:taken_m]:
                    dsts = [
                        j.upper()
                        for j in r_move.mes_jumps
                        if not re.match(r"^[A-Z]?\d+(?:_\d+)?I(?:_\d+)?\.MES$", j.upper())
                        and not j.upper().startswith("MAP")
                        and j.upper() not in ("MENU.MES", "FLAGINI.MES", "KANJI.MES")
                    ]
                    target_dst = next(
                        (
                            d
                            for d in dsts
                            if d not in reachable_rooms or not _ROOM_SCRIPT_RE.match(d)
                        ),
                        "",
                    )
                    if not target_dst:
                        continue
                    refs = r_move.expr.ref_flags()
                    has_local_or_v16 = any(0x32 <= f <= 0x59 for f in refs) or (
                        "V[16]" in r_move.expr.to_str()
                    )
                    if not has_local_or_v16:
                        continue

                    sim_entry = sc_name != current_mes
                    rule_path = self._solve_scene_to_unlock_move(
                        sc_name,
                        flags,
                        r_move,
                        simulate_entry=sim_entry,
                        held_items=held_items,
                        pref_a6="" if sim_entry else pref_a6,
                        init_v16=0 if sim_entry else init_v16,
                    )
                    if not rule_path:
                        continue

                    steps: list[ActionStep] = []
                    sc_nav = reachable_scenes.get(sc_name, [])
                    _, _, sc_cn = yuno_data.parse_script_identity(sc_name)
                    sc_short = sc_cn.split(" · ")[-1]
                    if sim_entry and sc_nav:
                        nav_bg, nav_a6, _ = self.resolve_scene_visuals(sc_name, flags=flags)
                        nav_ov = self.resolve_portrait_overlay(sc_name, nav_bg, nav_a6)
                        steps.append(
                            self._format_nav_step(
                                current_mes,
                                sc_nav,
                                nav_bg,
                                nav_a6,
                                r_overlay=nav_ov,
                                purpose="解锁新出口",
                                debug_info=f"nav to {sc_name}: {sc_nav}",
                            )
                        )

                    steps.extend(
                        self._format_rule_path(
                            sc_name,
                            rule_path,
                            pref_bg="" if sim_entry else pref_bg,
                            flags=flags,
                            pref_a6="" if sim_entry else pref_a6,
                        )
                    )

                    post_f = bytearray(flags)
                    for pr in rule_path:
                        for f, v in pr.writes:
                            if 0 <= f < len(post_f):
                                post_f[f] = v
                    dst_bg, dst_a6, _ = self.resolve_scene_visuals(
                        target_dst, flags=bytes(post_f)
                    )
                    dst_ov = self.resolve_portrait_overlay(target_dst, dst_bg, dst_a6)
                    _, _, dst_cn = yuno_data.parse_script_identity(target_dst)
                    dst_short = dst_cn.split(" · ")[-1]
                    steps.append(
                        ActionStep(
                            title=f"移动前往 [{dst_short}] 触发主线剧情",
                            detail=f"完成上述操作后，在【{sc_short}】选择「移动」→【{dst_short}】即可解锁并推进剧情",
                            debug_info=f"Unlocks {sc_name} move @{r_move.offset:04x} -> {target_dst}",
                            scene_mes=target_dst,
                            bg_name=dst_bg,
                            a6_name=dst_a6,
                            overlay_bg=dst_ov,
                            quote=" / ".join(r_move.texts[:3]),
                        )
                    )

                    if sim_entry:
                        summary = f"需先前往【{sc_short}】完成前置互动，解锁前往【{dst_short}】的路线："
                    else:
                        summary = f"在当前场景完成以下操作即可解锁前往【{dst_short}】的剧情路线："
                    return HintResult(
                        route_label=route_label,
                        scene_label=cur_scene_label,
                        summary=summary,
                        status_kind="prereq_chain",
                        steps=steps,
                        default_bg=steps[0].bg_name,
                        default_a6=steps[0].a6_name,
                        default_overlay=steps[0].overlay_bg,
                    )

        # Stage 3: Causal prerequisite search across reachable rooms & blocked Move edges
        cand_rooms = (
            list(reachable_rooms.keys())
            if reachable_rooms
            else self._get_route_room_scripts(route_key)
        )
        if not cand_rooms:
            return None

        writers_map = self._get_route_writers(route_key)
        enforce_reachability = bool(reachable_rooms)
        valid_writer_scripts = set(reachable_scenes.keys()) | set(reachable_rooms.keys())

        candidates: list[
            tuple[
                tuple[int, int, int, int, int],
                str,
                str,
                list[tuple[int, str, int]],
                dict[tuple[int, str, int], FlagWriter],
            ]
        ] = []

        def collect_unmet_expr(
            target_room: str, expr: ai5_engine.ExprNode, debug_tag: str
        ) -> None:
            dnf = ai5_engine.extract_flag_dnf_bounds(expr)
            if not dnf:
                return
            for clause in dnf:
                route_conds = [(f, op, v) for f, op, v in clause if f >= 0x80]
                if not route_conds:
                    continue
                missing = list(
                    dict.fromkeys(
                        (f, op, v)
                        for f, op, v in route_conds
                        if (op == "==" and flags[f] != v) or (op == ">=" and flags[f] < v)
                    )
                )
                if not missing:
                    continue

                chosen_writers: dict[tuple[int, str, int], FlagWriter] = {}
                all_ok = True
                for mf, op, mv in missing:
                    exact_cands = [
                        w
                        for w in writers_map.get(mf, [])
                        if not w.is_increment
                        and ((op == "==" and w.target_val == mv) or (op == ">=" and w.target_val >= mv))
                        and self._is_writer_reachable(w, flags)
                        and (not enforce_reachability or w.script_name in valid_writer_scripts)
                    ]
                    if exact_cands:
                        exact_cands.sort(
                            key=lambda w: (
                                0 if w.script_name == current_mes else 1,
                                len(reachable_scenes.get(w.script_name, reachable_rooms.get(w.script_name, [w.script_name]))),
                                w.script_name,
                            )
                        )
                        chosen_writers[(mf, op, mv)] = exact_cands[0]
                        continue

                    # Check increment writers (e.g. F[0x1a0] += 1 by talking to workers in C18_01)
                    if flags[mf] < mv:
                        inc_cands = [
                            w
                            for w in writers_map.get(mf, [])
                            if w.is_increment
                            and self._is_writer_reachable(w, flags)
                            and (not enforce_reachability or w.script_name in valid_writer_scripts)
                        ]
                        by_sc: dict[str, list[FlagWriter]] = {}
                        for w in inc_cands:
                            by_sc.setdefault(w.script_name, []).append(w)
                        needed_delta = mv - flags[mf]
                        viable_scs = [
                            (sc, ws)
                            for sc, ws in by_sc.items()
                            if sum(w.delta for w in ws) >= needed_delta
                        ]
                        if viable_scs:
                            viable_scs.sort(
                                key=lambda pair: (
                                    0 if pair[0] == current_mes else 1,
                                    len(reachable_scenes.get(pair[0], reachable_rooms.get(pair[0], [pair[0]]))),
                                    pair[0],
                                )
                            )
                            chosen_writers[(mf, op, mv)] = viable_scs[0][1][0]
                            continue

                    all_ok = False
                    break

                if not all_ok:
                    continue

                already_met = len(route_conds) - len(missing)
                in_cur = 0 if any(w.script_name == current_mes for w in chosen_writers.values()) else 1
                nav_hops = len(reachable_rooms.get(target_room, [target_room]))
                avg_flag = sum(f for f, _, _ in missing) // len(missing)
                score = (in_cur, 0 if already_met > 0 else 1, len(missing), nav_hops, avg_flag)
                candidates.append((score, target_room, debug_tag, missing, chosen_writers))

        # 3a. Unmet higher-priority branches on reachable rooms (skip cosmetic idle-only monologue branches)
        for rname in cand_rooms:
            chain = self._get_room_chain(rname)
            taken_idx = len(chain)
            for idx, blk in enumerate(chain):
                val = blk.expr.eval_with(flags)
                if val is not None and val != 0:
                    taken_idx = idx
                    break
            for b_idx in range(taken_idx):
                blk = chain[b_idx]
                has_blk_rw = any(
                    f >= 0x80 and f not in (0x1FF, 0x2FF)
                    for f, _ in (blk.writes + blk.inc_writes)
                )
                has_non_idle_jump = any(
                    not _is_same_route_idle(rname, j.upper()) for j in blk.mes_jumps
                )
                if not has_blk_rw and not has_non_idle_jump:
                    continue
                collect_unmet_expr(rname, blk.expr, f"{rname} @{blk.offset:04x}")

        # 3b. Unmet Move rules in reachable scenes that are currently blocked
        for sc_name in reachable_scenes:
            mrules = [r for r in self._get_scene_rules(sc_name) if r.verb_id == 14]
            by_hid: dict[int | None, list[SceneRule]] = {}
            for r in mrules:
                by_hid.setdefault(r.hotspot_id, []).append(r)
            for hid, hrules in by_hid.items():
                taken_m = len(hrules)
                for idx, r in enumerate(hrules):
                    if self._eval_rule_in_state(r, flags, {}):
                        taken_m = idx
                        break
                if taken_m < len(hrules) and hrules[taken_m].mes_jumps:
                    continue  # Already open!
                for idx in range(taken_m):
                    r = hrules[idx]
                    for j in r.mes_jumps:
                        if _ROOM_SCRIPT_RE.match(j.upper()):
                            collect_unmet_expr(j.upper(), r.expr, f"{sc_name} move @{r.offset:04x}")

        if not candidates:
            return None

        candidates.sort(key=lambda c: c[0])
        _, target_room, debug_tag, missing, chosen_writers = candidates[0]
        _, _, target_room_cn = yuno_data.parse_script_identity(target_room)
        target_short = target_room_cn.split(" · ")[-1]

        steps = []
        by_script: dict[str, list[tuple[int, str, int, FlagWriter]]] = {}
        for mf, op, mv in missing:
            w = chosen_writers[(mf, op, mv)]
            by_script.setdefault(w.script_name, []).append((mf, op, mv, w))

        ordered_scripts = sorted(
            by_script.keys(),
            key=lambda s: (
                0 if s == current_mes else 1,
                len(reachable_scenes.get(s, reachable_rooms.get(s, [s]))),
                s,
            ),
        )

        for w_script in ordered_scripts:
            items = by_script[w_script]
            _, _, w_scene_cn = yuno_data.parse_script_identity(w_script)
            w_short = w_scene_cn.split(" · ")[-1]
            sim_entry = w_script != current_mes

            if _ROOM_SCRIPT_RE.match(w_script):
                r_bg, r_a6, _ = self.resolve_scene_visuals(w_script, flags=flags)
                w_nav = reachable_rooms.get(w_script, [w_script])
                steps.append(
                    self._format_nav_step(
                        current_mes,
                        w_nav,
                        r_bg,
                        r_a6,
                        purpose="触发前置事件",
                        debug_info=f"{w_script} sets {[f'F[0x{f:x}]{op}{v}' for f, op, v, _ in items]}",
                    )
                )
            else:
                w_nav = reachable_scenes.get(w_script, [])
                if sim_entry and w_nav:
                    r_bg, r_a6, _ = self.resolve_scene_visuals(w_script, flags=flags)
                    steps.append(
                        self._format_nav_step(
                            current_mes,
                            w_nav,
                            r_bg,
                            r_a6,
                            purpose="完成前置互动",
                            debug_info=f"nav to {w_script}: {w_nav}",
                        )
                    )
                seen_sf: set[int] = set()
                for mf, op, mv, w in items:
                    if mf in seen_sf:
                        continue
                    seen_sf.add(mf)
                    if w.is_increment or op == ">=":
                        solved = self.solve_current_scene(
                            w_script,
                            flags,
                            simulate_entry=sim_entry,
                            pref_bg=pref_bg if w_script == current_mes else "",
                            held_items=held_items,
                            pref_a6=pref_a6 if w_script == current_mes else "",
                            init_v16=0 if sim_entry else init_v16,
                            target_min_flag=(mf, mv),
                        )
                    else:
                        solved = self.solve_current_scene(
                            w_script,
                            flags,
                            target_flag=(mf, mv),
                            simulate_entry=sim_entry,
                            pref_bg=pref_bg if w_script == current_mes else "",
                            held_items=held_items,
                            pref_a6=pref_a6 if w_script == current_mes else "",
                            init_v16=0 if sim_entry else init_v16,
                        )
                    if solved:
                        steps.extend(solved)
                    else:
                        r_bg, r_a6, _ = self.resolve_scene_visuals(w_script, flags=flags)
                        steps.append(
                            ActionStep(
                                title=f"前往 [{w_short}] 调查互动",
                                detail=f"场景：{w_scene_cn} | 完成隐藏互动以推进前置条件",
                                debug_info=f"{w_script} target F[0x{mf:x}]{op}{mv}",
                                scene_mes=w_script,
                                bg_name=r_bg,
                                a6_name=r_a6,
                            )
                        )

        t_bg, t_a6, _ = self.resolve_scene_visuals(target_room, flags=flags)
        missing_dbg = ", ".join(f"F[0x{f:x}]{op}{v}" for f, op, v in missing)
        t_nav = reachable_rooms.get(target_room, [target_room])
        steps.append(
            ActionStep(
                title=f"前往 [{target_short}] 触发主线剧情",
                detail=(
                    f"完成上述前置互动后，移动至【{target_room_cn}】即可触发下一段剧情"
                ),
                debug_info=f"Unlocks {debug_tag} ({missing_dbg}) via {t_nav}",
                scene_mes=target_room,
                bg_name=t_bg,
                a6_name=t_a6,
            )
        )

        first_w_script = ordered_scripts[0]
        _, _, fw_cn = yuno_data.parse_script_identity(first_w_script)
        fw_short = fw_cn.split(" · ")[-1]
        interact_cnt = sum(1 for s in steps if s.hotspot_id is not None)
        if first_w_script == current_mes:
            summary = f"在当前场景完成 {max(1, interact_cnt)} 项前置互动后，前往【{target_short}】即可触发下一段剧情："
        else:
            summary = f"下一步主线在【{target_short}】，需先前往【{fw_short}】完成 {max(len(missing), interact_cnt)} 项前置互动："

        first_bg = next((s.bg_name for s in steps if s.bg_name), "")
        first_a6 = next((s.a6_name for s in steps if s.a6_name), "")
        first_ov = next((s.overlay_bg for s in steps if s.overlay_bg), "")
        return HintResult(
            route_label=route_label,
            scene_label=cur_scene_label,
            summary=summary,
            status_kind="prereq_chain",
            steps=steps,
            default_bg=first_bg,
            default_a6=first_a6,
            default_overlay=first_ov,
        )
