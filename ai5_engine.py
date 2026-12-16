"""Pure-Python AI5WIN engine archive, LZSS, GP8, A6, and MES bytecode parser."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import struct
from typing import Any


def lzss_decompress(src: bytes) -> bytes:
    """Decompress AI5WIN 12-bit LZSS stream (4096-byte ring buffer, initial pos 0xFEE)."""
    ring = bytearray(0x1000)
    r = 0xFEE
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        flags = src[i]
        i += 1
        for bit in range(8):
            if i >= n:
                break
            if flags & (1 << bit):
                b = src[i]
                i += 1
                out.append(b)
                ring[r] = b
                r = (r + 1) & 0xFFF
            else:
                if i + 1 >= n:
                    break
                b1 = src[i]
                b2 = src[i + 1]
                i += 2
                pos = b1 | ((b2 & 0xF0) << 4)
                length = (b2 & 0x0F) + 3
                for k in range(length):
                    b = ring[(pos + k) & 0xFFF]
                    out.append(b)
                    ring[r] = b
                    r = (r + 1) & 0xFFF
    return bytes(out)


class ArcArchive:
    """Read-only reader for AI5WIN .ARC archives (vMES.ARC, DATA.ARC, vBG.ARC)."""

    def __init__(self, path: str) -> None:
        self.path = path
        with open(path, "rb") as f:
            self._data = f.read()
        self.entries: dict[str, tuple[int, int]] = {}
        self._dec_cache: dict[str, bytes] = {}
        self._parse_index()

    def _parse_index(self) -> None:
        data = self._data
        if len(data) < 4:
            return
        cnt = struct.unpack_from("<I", data, 0)[0]
        if cnt == 0 or len(data) < 4 + cnt * 28:
            return

        name_xor = data[23]
        off_xor = 0x68820811
        sz_xor = 0x33656755
        if cnt >= 2:
            data_start = 4 + cnt * 28
            off0_enc = struct.unpack_from("<I", data, 4 + 24)[0]
            cand_off_xor = off0_enc ^ data_start
            off1_enc = struct.unpack_from("<I", data, 4 + 28 + 24)[0]
            sz0_real = (off1_enc ^ cand_off_xor) - data_start
            cand_sz_xor = struct.unpack_from("<I", data, 4 + 20)[0] ^ sz0_real
            if 0 < sz0_real < len(data):
                off_xor = cand_off_xor
                sz_xor = cand_sz_xor

        for i in range(cnt):
            off = 4 + i * 28
            raw_name = bytes(b ^ name_xor for b in data[off : off + 20])
            name = raw_name.split(b"\x00", 1)[0].decode("ascii", errors="ignore").upper()
            sz = struct.unpack_from("<I", data, off + 20)[0] ^ sz_xor
            pos = struct.unpack_from("<I", data, off + 24)[0] ^ off_xor
            if name and 0 <= pos <= len(data) and 0 <= sz <= len(data) - pos:
                self.entries[name] = (pos, sz)

    def has(self, name: str) -> bool:
        return name.upper() in self.entries

    def list_names(self) -> list[str]:
        return sorted(self.entries.keys())

    def read_raw(self, name: str) -> bytes:
        pos, sz = self.entries[name.upper()]
        return self._data[pos : pos + sz]

    def read_decompressed(self, name: str) -> bytes:
        key = name.upper()
        if key not in self._dec_cache:
            self._dec_cache[key] = lzss_decompress(self.read_raw(key))
        return self._dec_cache[key]


def get_gp8_info(raw: bytes) -> tuple[int, int, int, int]:
    """Read (x, y, width, height) from a GP8 header without pixel decompression."""
    if len(raw) < 8:
        raise ValueError("Invalid GP8 header")
    return struct.unpack_from("<HHHH", raw, 0)


def _decode_gp8_pixels(raw: bytes) -> tuple[int, int, int, int, list[bytes], bytes]:
    if len(raw) < 1032:
        raise ValueError("Invalid GP8 data")
    x, y, w, h = struct.unpack_from("<HHHH", raw, 0)
    if w == 0 or h == 0:
        raise ValueError("Empty GP8 dimensions")

    # Palette is 256 x BGRA (RGBQUAD)
    pal_rgb: list[bytes] = []
    for idx in range(256):
        b, g, r, _ = raw[8 + idx * 4 : 8 + idx * 4 + 4]
        pal_rgb.append(bytes((r, g, b)))

    pix = lzss_decompress(raw[1032:])
    expected = w * h
    if len(pix) < expected:
        pix = pix + bytes(expected - len(pix))
    elif len(pix) > expected:
        pix = pix[:expected]
    return x, y, w, h, pal_rgb, pix


def decode_gp8_to_ppm(raw: bytes) -> tuple[int, int, int, int, bytes]:
    """Decode a .GP8 image into (x, y, width, height, binary_ppm_bytes)."""
    x, y, w, h, pal_rgb, pix = _decode_gp8_pixels(raw)
    # GP8 pixel buffer is stored bottom-up (Windows DIB order); emit top-down for PPM
    header = f"P6\n{w} {h}\n255\n".encode("ascii")
    rows = [
        b"".join(pal_rgb[p] for p in pix[row * w : (row + 1) * w])
        for row in range(h - 1, -1, -1)
    ]
    return x, y, w, h, header + b"".join(rows)


def decode_gp8_scaled_ppm(
    raw: bytes, target_w: int = 384, target_h: int = 216
) -> tuple[int, int, int, int, int, int, bytes]:
    """
    Decode and downscale a .GP8 image into (gx, gy, orig_w, orig_h, out_w, out_h, ppm_bytes).
    Maintains aspect ratio within (target_w, target_h).
    """
    x, y, w, h, pal_rgb, pix = _decode_gp8_pixels(raw)
    if w <= target_w and h <= target_h:
        out_w, out_h = w, h
    else:
        scale = min(target_w / w, target_h / h)
        out_w = max(1, int(round(w * scale)))
        out_h = max(1, int(round(h * scale)))

    y_map = [h - 1 - (oy * h // out_h) for oy in range(out_h)]
    x_map = [ox * w // out_w for ox in range(out_w)]

    header = f"P6\n{out_w} {out_h}\n255\n".encode("ascii")
    rows = [
        b"".join(pal_rgb[pix[src_y * w + sx]] for sx in x_map)
        for src_y in y_map
    ]
    return x, y, w, h, out_w, out_h, header + b"".join(rows)


def decode_gp8_composite_scaled_ppm(
    bg_raw: bytes,
    overlay_raw: bytes | None = None,
    target_w: int = 384,
    target_h: int = 216,
) -> tuple[int, int, int, int, int, int, bytes]:
    """
    Decode a background .GP8, optionally composite a chroma-keyed portrait .GP8
    in 640x400 screen space, and downscale to (bx, by, bw, bh, out_w, out_h, ppm_bytes).
    """
    if overlay_raw is None:
        return decode_gp8_scaled_ppm(bg_raw, target_w=target_w, target_h=target_h)

    bx, by, bw, bh, bpal, bpix = _decode_gp8_pixels(bg_raw)
    ox, oy, ow, oh, opal, opix = _decode_gp8_pixels(overlay_raw)
    trans_idx = 8 if opal[8] == b"\x00\xff\x00" else opix[(oh - 1) * ow]

    if bw <= target_w and bh <= target_h:
        out_w, out_h = bw, bh
    else:
        scale = min(target_w / bw, target_h / bh)
        out_w = max(1, int(round(bw * scale)))
        out_h = max(1, int(round(bh * scale)))

    x_map = [i * bw // out_w for i in range(out_w)]
    y_map_top = [i * bh // out_h for i in range(out_h)]

    header = f"P6\n{out_w} {out_h}\n255\n".encode("ascii")
    rows: list[bytes] = []
    for sy_top in y_map_top:
        b_row_off = (bh - 1 - sy_top) * bw
        ly_top = (by + sy_top) - oy
        if 0 <= ly_top < oh:
            o_row_off = (oh - 1 - ly_top) * ow
            row = bytearray()
            for sx in x_map:
                lx = (bx + sx) - ox
                if 0 <= lx < ow:
                    p = opix[o_row_off + lx]
                    if p != trans_idx:
                        row.extend(opal[p])
                        continue
                row.extend(bpal[bpix[b_row_off + sx]])
            rows.append(bytes(row))
        else:
            rows.append(b"".join(bpal[bpix[b_row_off + sx]] for sx in x_map))
    return bx, by, bw, bh, out_w, out_h, header + b"".join(rows)


def parse_a6_hotspots(raw: bytes) -> dict[int, list[tuple[int, int, int, int, int]]]:
    """Parse an .A6 hotspot file into {hotspot_id: [(x1, y1, x2, y2, verb_hi), ...]}."""
    dec = lzss_decompress(raw)
    result: dict[int, list[tuple[int, int, int, int, int]]] = {}
    off = 0
    while off + 10 <= len(dec):
        rid, x1, y1, x2, y2 = struct.unpack_from("<HHHHH", dec, off)
        if rid == 0xFFFF:
            break
        hid = rid & 0xFF
        verb_hi = rid >> 8
        result.setdefault(hid, []).append((x1, y1, x2, y2, verb_hi))
        off += 10
    return result


# ---------------------------------------------------------------------------
# AI5WIN Expression AST & Parser
# ---------------------------------------------------------------------------

class ExprNode:
    """Base AST node for AI5WIN RPN expressions."""

    def eval_with(
        self,
        flags: bytes | bytearray,
        vars_v: dict[int, int] | None = None,
        sysvars: dict[int, int] | None = None,
    ) -> int | None:
        return None

    def ref_flags(self) -> set[int]:
        return set()

    def to_str(self) -> str:
        return "?"


@dataclass(frozen=True)
class ConstNode(ExprNode):
    value: int

    def eval_with(self, flags, vars_v=None, sysvars=None) -> int | None:
        return self.value

    def to_str(self) -> str:
        return f"0x{self.value:x}" if self.value >= 16 else str(self.value)


@dataclass(frozen=True)
class VarNode(ExprNode):
    kind: str  # "F", "V", "SV", "C0", "F4", "MEM"
    index: int

    def eval_with(self, flags, vars_v=None, sysvars=None) -> int | None:
        if self.kind == "F":
            return flags[self.index] if 0 <= self.index < len(flags) else 0
        if self.kind == "V" and vars_v is not None:
            return vars_v.get(self.index)
        if self.kind == "SV" and sysvars is not None:
            return sysvars.get(self.index)
        return None

    def ref_flags(self) -> set[int]:
        return {self.index} if self.kind == "F" else set()

    def to_str(self) -> str:
        if self.kind == "F":
            return f"F[0x{self.index:x}]"
        return f"{self.kind}[{self.index}]"


@dataclass(frozen=True)
class UnaryOpNode(ExprNode):
    op: str
    child: ExprNode

    def ref_flags(self) -> set[int]:
        return self.child.ref_flags()

    def to_str(self) -> str:
        return f"{self.op}({self.child.to_str()})"


@dataclass(frozen=True)
class BinOpNode(ExprNode):
    op: str
    left: ExprNode
    right: ExprNode

    def eval_with(self, flags, vars_v=None, sysvars=None) -> int | None:
        # Short-circuit boolean ops when possible
        if self.op == "&&":
            lv = self.left.eval_with(flags, vars_v, sysvars)
            if lv == 0:
                return 0
            rv = self.right.eval_with(flags, vars_v, sysvars)
            if rv == 0:
                return 0
            if lv is not None and rv is not None:
                return 1
            return None
        if self.op == "||":
            lv = self.left.eval_with(flags, vars_v, sysvars)
            if lv is not None and lv != 0:
                return 1
            rv = self.right.eval_with(flags, vars_v, sysvars)
            if rv is not None and rv != 0:
                return 1
            if lv == 0 and rv == 0:
                return 0
            return None

        lv = self.left.eval_with(flags, vars_v, sysvars)
        rv = self.right.eval_with(flags, vars_v, sysvars)
        if lv is None or rv is None:
            return None
        if self.op == "+":
            return lv + rv
        if self.op == "-":
            return lv - rv
        if self.op == "*":
            return lv * rv
        if self.op == "/":
            return lv // rv if rv != 0 else 0
        if self.op == "%":
            return lv % rv if rv != 0 else 0
        if self.op == "&":
            return lv & rv
        if self.op == "|":
            return lv | rv
        if self.op == "^":
            return lv ^ rv
        if self.op == "<":
            return int(lv < rv)
        if self.op == ">":
            return int(lv > rv)
        if self.op == "<=":
            return int(lv <= rv)
        if self.op == ">=":
            return int(lv >= rv)
        if self.op == "==":
            return int(lv == rv)
        if self.op == "!=":
            return int(lv != rv)
        return None

    def ref_flags(self) -> set[int]:
        return self.left.ref_flags() | self.right.ref_flags()

    def to_str(self) -> str:
        return f"({self.left.to_str()} {self.op} {self.right.to_str()})"


@dataclass(frozen=True)
class UnknownNode(ExprNode):
    label: str

    def to_str(self) -> str:
        return self.label


_BIN_OPS = {
    0xE0: "+",
    0xE1: "-",
    0xE2: "*",
    0xE3: "/",
    0xE4: "%",
    0xE6: "&&",
    0xE7: "||",
    0xE8: "&",
    0xE9: "|",
    0xEA: "^",
    0xEB: "<",
    0xEC: ">",
    0xED: "<=",
    0xEE: ">=",
    0xEF: "==",
    0xF0: "!=",
}


def parse_expr(buf: bytes, i: int) -> tuple[ExprNode, int]:
    """Parse an AI5WIN RPN expression starting at buf[i] until 0xFF."""
    stk: list[ExprNode] = []
    n = len(buf)
    while i < n:
        b = buf[i]
        i += 1
        if b == 0xFF:
            break
        if b < 0x80:
            stk.append(ConstNode(b))
        elif b == 0x80 and i < n:
            stk.append(VarNode("V", buf[i]))
            i += 1
        elif b == 0xA0 and i < n:
            stk.append(VarNode("SV", buf[i]))
            i += 1
        elif b == 0xC0 and i < n:
            stk.append(VarNode("C0", buf[i]))
            i += 1
        elif b == 0xE5:
            child = stk.pop() if stk else UnknownNode("?")
            stk.append(UnaryOpNode("rand", child))
        elif b in _BIN_OPS:
            right = stk.pop() if stk else UnknownNode("?")
            left = stk.pop() if stk else UnknownNode("?")
            stk.append(BinOpNode(_BIN_OPS[b], left, right))
        elif b == 0xF1 and i + 2 <= n:
            val = struct.unpack_from("<H", buf, i)[0]
            i += 2
            stk.append(ConstNode(val))
        elif b == 0xF2 and i + 4 <= n:
            val = struct.unpack_from("<I", buf, i)[0]
            i += 4
            stk.append(ConstNode(val))
        elif b == 0xF3 and i + 2 <= n:
            idx = struct.unpack_from("<H", buf, i)[0]
            i += 2
            stk.append(VarNode("F", idx))
        elif b == 0xF4 and i < n:
            stk.append(VarNode("F4", buf[i]))
            i += 1
        elif b == 0xF5 and i < n:
            stk.append(VarNode("MEM", buf[i]))
            i += 1
        elif b in (0xF6, 0xF7) and i < n:
            idx = buf[i]
            i += 1
            child = stk.pop() if stk else UnknownNode("?")
            stk.append(UnaryOpNode(f"{'BYTE' if b == 0xF6 else 'WORD'}(MEM[{idx}])", child))
        else:
            stk.append(UnknownNode(f"OP_{b:02x}"))

    return (stk[-1] if stk else UnknownNode("EMPTY")), i


def extract_expr_constraints(
    node: ExprNode,
) -> tuple[dict[int, int], list[tuple[int, int]]]:
    """
    Extract (var_V_eqs, flag_eqs) from an AND-conjunction condition.
    Also handles simple single-variable OR like `(F[a]==1)||(F[b]==1)`? No,
    for OR branches we extract separate alternatives via `extract_or_alternatives`.
    """
    v_eqs: dict[int, int] = {}
    f_eqs: list[tuple[int, int]] = []

    def walk(cur: ExprNode) -> bool:
        if isinstance(cur, BinOpNode):
            if cur.op == "&&":
                # Do NOT short-circuit: a non-eq sibling (e.g. `(V[13]==4)||(V[13]==5)`) must not hide `V[8]==14` or `F[...]==1`
                l_ok = walk(cur.left)
                r_ok = walk(cur.right)
                return l_ok and r_ok
            if cur.op == "||":
                # Handle same-hotspot OR like `(V[13]==4)||(V[13]==5)` by recording the first hotspot id
                def _v13_val(n: ExprNode) -> int | None:
                    if isinstance(n, BinOpNode) and n.op == "==":
                        if isinstance(n.left, VarNode) and n.left.kind == "V" and n.left.index == 13 and isinstance(n.right, ConstNode):
                            return n.right.value
                        if isinstance(n.right, VarNode) and n.right.kind == "V" and n.right.index == 13 and isinstance(n.left, ConstNode):
                            return n.left.value
                    return None
                lv, rv = _v13_val(cur.left), _v13_val(cur.right)
                if lv is not None and rv is not None:
                    v_eqs.setdefault(13, lv)
                    return True
                return False
            if cur.op == "==":
                if isinstance(cur.left, VarNode) and isinstance(cur.right, ConstNode):
                    if cur.left.kind == "V":
                        v_eqs[cur.left.index] = cur.right.value
                        return True
                    if cur.left.kind == "F":
                        f_eqs.append((cur.left.index, cur.right.value))
                        return True
                if isinstance(cur.right, VarNode) and isinstance(cur.left, ConstNode):
                    if cur.right.kind == "V":
                        v_eqs[cur.right.index] = cur.left.value
                        return True
                    if cur.right.kind == "F":
                        f_eqs.append((cur.right.index, cur.left.value))
                        return True
        return False

    walk(node)
    return v_eqs, f_eqs


def extract_flag_dnf(node: ExprNode) -> list[list[tuple[int, int]]]:
    """
    Convert a flag-comparison expression into DNF clauses:
    e.g. `((F[a]==1 || F[b]==1) && F[c]==1)` -> [[(a,1), (c,1)], [(b,1), (c,1)]].
    Returns [] if the expression contains unsupported operators/variables.
    """
    if isinstance(node, BinOpNode):
        if node.op == "==":
            if isinstance(node.left, VarNode) and node.left.kind == "F" and isinstance(node.right, ConstNode):
                return [[(node.left.index, node.right.value)]]
            if isinstance(node.right, VarNode) and node.right.kind == "F" and isinstance(node.left, ConstNode):
                return [[(node.right.index, node.left.value)]]
            return []
        if node.op == "&&":
            l_dnf = extract_flag_dnf(node.left)
            r_dnf = extract_flag_dnf(node.right)
            if not l_dnf or not r_dnf:
                return []
            out: list[list[tuple[int, int]]] = []
            for lc in l_dnf:
                for rc in r_dnf:
                    out.append(lc + rc)
                    if len(out) > 16:
                        return out
            return out
        if node.op == "||":
            l_dnf = extract_flag_dnf(node.left)
            r_dnf = extract_flag_dnf(node.right)
            if not l_dnf or not r_dnf:
                return []
            return (l_dnf + r_dnf)[:16]
    return []


def _is_non_flag_leaf(node: ExprNode) -> bool:
    """True for a comparison leaf that only involves V[]/C0[] registers and constants (no F[])."""
    if not isinstance(node, BinOpNode) or node.op in ("&&", "||"):
        return False
    sides = (node.left, node.right)
    has_reg = any(isinstance(s, VarNode) and s.kind != "F" for s in sides)
    has_flag = any(isinstance(s, VarNode) and s.kind == "F" for s in sides)
    return has_reg and not has_flag and all(isinstance(s, (VarNode, ConstNode)) for s in sides)


def extract_flag_dnf_bounds(
    node: ExprNode, ignore_non_flag: bool = False
) -> list[list[tuple[int, str, int]]]:
    """
    Convert a flag-comparison expression into DNF clauses of `(flag_idx, op, val)`
    supporting `==`, `>`, `>=`, `<`, `<=`, and `!= 0` (normalized to `==` or `>=`).
    With `ignore_non_flag=True`, register-only leaves (e.g. `V[21]==14`, `V[13]==231`)
    are treated as always-true so a Move/action rule's flag gate can still be extracted.
    """
    if ignore_non_flag and _is_non_flag_leaf(node):
        return [[]]
    if isinstance(node, BinOpNode):
        l, r = node.left, node.right
        if node.op == "==":
            if isinstance(l, VarNode) and l.kind == "F" and isinstance(r, ConstNode):
                return [[(l.index, "==", r.value)]]
            if isinstance(r, VarNode) and r.kind == "F" and isinstance(l, ConstNode):
                return [[(r.index, "==", l.value)]]
            return []
        if node.op == ">":
            if isinstance(l, VarNode) and l.kind == "F" and isinstance(r, ConstNode):
                return [[(l.index, ">=", r.value + 1)]]
            return []
        if node.op == ">=":
            if isinstance(l, VarNode) and l.kind == "F" and isinstance(r, ConstNode):
                return [[(l.index, ">=", r.value)]]
            return []
        if node.op == "<":
            if isinstance(r, VarNode) and r.kind == "F" and isinstance(l, ConstNode):
                return [[(r.index, ">=", l.value + 1)]]
            return []
        if node.op == "<=":
            if isinstance(r, VarNode) and r.kind == "F" and isinstance(l, ConstNode):
                return [[(r.index, ">=", l.value)]]
            return []
        if node.op == "!=":
            if isinstance(l, VarNode) and l.kind == "F" and isinstance(r, ConstNode) and r.value == 0:
                return [[(l.index, ">=", 1)]]
            if isinstance(r, VarNode) and r.kind == "F" and isinstance(l, ConstNode) and l.value == 0:
                return [[(r.index, ">=", 1)]]
            return []
        if node.op == "&&":
            l_dnf = extract_flag_dnf_bounds(l, ignore_non_flag)
            r_dnf = extract_flag_dnf_bounds(r, ignore_non_flag)
            if not l_dnf or not r_dnf:
                return []
            out: list[list[tuple[int, str, int]]] = []
            for lc in l_dnf:
                for rc in r_dnf:
                    out.append(lc + rc)
                    if len(out) > 16:
                        return out
            return out
        if node.op == "||":
            l_dnf = extract_flag_dnf_bounds(l, ignore_non_flag)
            r_dnf = extract_flag_dnf_bounds(r, ignore_non_flag)
            if not l_dnf or not r_dnf:
                return []
            return (l_dnf + r_dnf)[:16]
    return []


# ---------------------------------------------------------------------------
# MES Script High-Level Analyzer
# ---------------------------------------------------------------------------

_FILE_RE = re.compile(rb"[A-Za-z0-9_]+\.[A-Za-z0-9_]{2,4}")
_JP_RE = re.compile(r"[\u3000-\u9fff「」『』【】？！。、・ー～…]{2,}")


@dataclass
class JzBlock:
    offset: int
    target: int
    expr: ExprNode
    writes: list[tuple[int, int]] = field(default_factory=list)
    inc_writes: list[tuple[int, int]] = field(default_factory=list)
    mes_jumps: list[str] = field(default_factory=list)
    gp8_refs: list[str] = field(default_factory=list)
    a6_refs: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)


def scan_flag_writes(snippet: bytes) -> list[tuple[int, int]]:
    """Scan a bytecode slice for `03 <u16 idx> <const_expr> ff 00` flag writes."""
    writes: list[tuple[int, int]] = []
    k = 0
    n = len(snippet)
    while k + 5 < n:
        if snippet[k] == 0x03 and (k == 0 or snippet[k - 1] == 0x00):
            idx = struct.unpack_from("<H", snippet, k + 1)[0]
            if idx < 0x1000:
                val_node, j = parse_expr(snippet, k + 3)
                if (
                    j > k + 3
                    and j <= n
                    and snippet[j - 1] == 0xFF
                    and isinstance(val_node, ConstNode)
                    and val_node.value < 0x100
                    and (j == n or snippet[j] == 0x00)
                ):
                    writes.append((idx, val_node.value))
                    k = j + 1
                    continue
        k += 1
    return writes


def scan_flag_increments(snippet: bytes) -> list[tuple[int, int]]:
    """Scan a bytecode slice for `03 <u16 idx> (F[idx] + delta) ff 00` increment writes."""
    incs: list[tuple[int, int]] = []
    k = 0
    n = len(snippet)
    while k + 5 < n:
        if snippet[k] == 0x03 and (k == 0 or snippet[k - 1] == 0x00):
            idx = struct.unpack_from("<H", snippet, k + 1)[0]
            if idx < 0x1000:
                val_node, j = parse_expr(snippet, k + 3)
                if (
                    j > k + 3
                    and j <= n
                    and snippet[j - 1] == 0xFF
                    and isinstance(val_node, BinOpNode)
                    and val_node.op == "+"
                    and (j == n or snippet[j] == 0x00)
                ):
                    delta: int | None = None
                    if (
                        isinstance(val_node.left, VarNode)
                        and val_node.left.kind == "F"
                        and val_node.left.index == idx
                        and isinstance(val_node.right, ConstNode)
                    ):
                        delta = val_node.right.value
                    elif (
                        isinstance(val_node.right, VarNode)
                        and val_node.right.kind == "F"
                        and val_node.right.index == idx
                        and isinstance(val_node.left, ConstNode)
                    ):
                        delta = val_node.left.value
                    if delta is not None and 1 <= delta < 0x100:
                        incs.append((idx, delta))
                        k = j + 1
                        continue
        k += 1
    return incs


def scan_refs(snippet: bytes) -> tuple[list[str], list[str], list[str], list[str]]:
    """Extract referenced (.mes, .gp8, .a6, jp_texts) from a bytecode slice."""
    mes_jumps: list[str] = []
    gp8_refs: list[str] = []
    a6_refs: list[str] = []
    for m in _FILE_RE.finditer(snippet):
        fn = m.group().decode("ascii", errors="ignore").upper()
        if fn.endswith(".MES") and fn not in mes_jumps:
            mes_jumps.append(fn)
        elif fn.endswith(".GP8") and fn not in gp8_refs:
            gp8_refs.append(fn)
        elif fn.endswith(".A6") and fn not in a6_refs:
            a6_refs.append(fn)

    s = snippet.decode("cp932", errors="ignore")
    texts = [t for t in _JP_RE.findall(s) if len(t) >= 3][:8]
    return mes_jumps, gp8_refs, a6_refs, texts


def parse_jz_blocks(buf: bytes) -> list[JzBlock]:
    """Extract all valid JZ (`0x0B <expr> <u32 tgt>`) blocks from a MES script."""
    blocks: list[JzBlock] = []
    i = 0
    n = len(buf)
    while i < n - 7:
        if buf[i] == 0x0B and buf[i + 1] in (0xF3, 0x80, 0xA0, 0xF4, 0xF6, 0xF7):
            expr, j = parse_expr(buf, i + 1)
            if (
                j + 4 <= n
                and j > i + 2
                and buf[j - 1] == 0xFF
                and "OP_" not in expr.to_str()
                and "EMPTY" not in expr.to_str()
            ):
                tgt = struct.unpack_from("<I", buf, j)[0]
                if j + 4 < tgt <= n:
                    snippet = buf[j + 4 : tgt]
                    writes = scan_flag_writes(snippet)
                    inc_writes = scan_flag_increments(snippet)
                    mes_jumps, gp8_refs, a6_refs, texts = scan_refs(snippet)
                    blocks.append(
                        JzBlock(
                            offset=i,
                            target=tgt,
                            expr=expr,
                            writes=writes,
                            inc_writes=inc_writes,
                            mes_jumps=mes_jumps,
                            gp8_refs=gp8_refs,
                            a6_refs=a6_refs,
                            texts=texts,
                        )
                    )
        i += 1
    return blocks


def parse_top_level_room_chain(buf: bytes) -> list[JzBlock]:
    """
    Follow the top-level `if / else-if` chain starting at 0x0C in a room script (e.g., E21.MES).
    Skips leading `0x14` subroutine declarations used in P/Z routes.
    """
    chain: list[JzBlock] = []
    pos = 0x0C
    n = len(buf)
    seen: set[int] = set()
    while pos + 7 < n and buf[pos] == 0x14 and pos not in seen:
        seen.add(pos)
        _, j = parse_expr(buf, pos + 1)
        if j + 4 > n or buf[j - 1] != 0xFF:
            break
        nxt = struct.unpack_from("<I", buf, j)[0]
        if not (j + 4 <= nxt <= n):
            break
        pos = nxt

    if pos + 7 < n and buf[pos] != 0x0B:
        limit = min(n - 7, 0x80)
        for cand in range(pos, limit):
            if buf[cand] == 0x0B:
                _, j = parse_expr(buf, cand + 1)
                if j + 4 <= n and j > cand + 1 and buf[j - 1] == 0xFF:
                    tgt = struct.unpack_from("<I", buf, j)[0]
                    if j + 4 <= tgt <= n:
                        pos = cand
                        break

    while pos + 7 < n and buf[pos] == 0x0B and pos not in seen:
        seen.add(pos)
        expr, j = parse_expr(buf, pos + 1)
        if j + 4 > n or buf[j - 1] != 0xFF:
            break
        tgt = struct.unpack_from("<I", buf, j)[0]
        if not (j + 4 <= tgt <= n):
            break
        snippet = buf[j + 4 : tgt]
        writes = scan_flag_writes(snippet)
        inc_writes = scan_flag_increments(snippet)
        mes_jumps, gp8_refs, a6_refs, texts = scan_refs(snippet)
        chain.append(
            JzBlock(
                offset=pos,
                target=tgt,
                expr=expr,
                writes=writes,
                inc_writes=inc_writes,
                mes_jumps=mes_jumps,
                gp8_refs=gp8_refs,
                a6_refs=a6_refs,
                texts=texts,
            )
        )
        pos = tgt
    return chain


def parse_item_script_names(buf: bytes) -> dict[int, str]:
    """Parse `##I.MES` to map hotspot ID `V[13]==k` to its Japanese object name."""
    names: dict[int, str] = {}
    i = 0
    n = len(buf)
    while i < n - 10:
        if (
            buf[i] == 0x0B
            and buf[i + 1] == 0x80
            and buf[i + 2] == 13
            and buf[i + 4] == 0xEF
            and buf[i + 5] == 0xFF
        ):
            hid = buf[i + 3]
            tgt = struct.unpack_from("<I", buf, i + 6)[0]
            if i + 10 < tgt <= n:
                s = buf[i + 10 : tgt].decode("cp932", errors="ignore")
                txts = re.findall(
                    r"[\u3000-\u9fff\uff00-\uffefA-Za-z0-9・ー]{1,}", s
                )
                if txts:
                    names[hid] = txts[0]
        i += 1
    return names
