"""Read live YU-NO game state from AI5CHS.EXE memory or FLAG* save files."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import os
import struct
import time

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

ENGINE_OBJ_PTR_VA = 0x004688C4
LIVE_BG_OFFSET = 0x0A58
LIVE_A6_OFFSET = 0x0AD8
LIVE_STATE_OFFSET = 0xAB78
LIVE_SPRITE_OFFSET = 0xEF08
LIVE_BACKUP_MES_OFFSET = 0xF008
FLAG_STRUCT_SIZE = 0x2000

NON_GAMEPLAY_PREFIXES = ("MENU", "FLAGINI", "MAP", "SAV", "START", "OPENING", "LOAD")


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


@dataclass
class GameState:
    source: str  # "live_ram" | "save_file" | "none"
    source_label: str
    mes_name: str
    flags: bytes
    bg_name: str = ""
    a6_name: str = ""
    vars_v: tuple[int, ...] = field(default_factory=tuple)
    sysvars: tuple[int, ...] = field(default_factory=tuple)
    items: tuple[int, ...] = field(default_factory=tuple)
    has_inventory: bool = False
    timestamp: float = 0.0
    is_menu: bool = False
    process_running: bool = False
    error: str = ""

    def digest(self) -> tuple[str, str, str, str, bytes, tuple[int, ...], int]:
        v16 = self.vars_v[16] if len(self.vars_v) > 16 else 0
        return (self.source, self.mes_name, self.bg_name, self.a6_name, self.flags, self.items, v16)


def find_game_pid(exe_names: tuple[str, ...] = ("AI5CHS.EXE", "AI5WIN.EXE")) -> tuple[int | None, str]:
    """Find running YU-NO engine PID via Win32 Toolhelp32 snapshot (no console popup)."""
    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return None, ""
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not _kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return None, ""
        targets = {n.upper() for n in exe_names}
        while True:
            exe = entry.szExeFile.upper()
            if exe in targets:
                return int(entry.th32ProcessID), exe
            if not _kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        _kernel32.CloseHandle(snap)
    return None, ""


def _read_mem(hproc: int, addr: int, size: int) -> bytes | None:
    buf = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)
    ok = _kernel32.ReadProcessMemory(
        hproc, ctypes.c_void_p(addr), buf, size, ctypes.byref(read)
    )
    if not ok or read.value < size:
        return None
    return buf.raw[: read.value]


def _decode_cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()


def _is_non_gameplay_mes(mes_name: str) -> bool:
    if not mes_name:
        return True
    stem = mes_name.removesuffix(".MES")
    return any(stem.startswith(p) for p in NON_GAMEPLAY_PREFIXES)


def _parse_flag_blob(
    raw: bytes,
    source: str,
    label: str,
    bg_name: str = "",
    a6_name: str = "",
    timestamp: float | None = None,
    **extra,
) -> GameState:
    mes_name = _decode_cstr(raw[:32])
    flags = raw[0x80:0x1080]
    vars_v = struct.unpack_from("<28H", raw, 0x1080) if len(raw) >= 0x10B8 else ()
    sysvars = struct.unpack_from("<64H", raw, 0x10B8) if len(raw) >= 0x1138 else ()
    items: tuple[int, ...] = ()
    has_inventory = False
    if len(raw) >= 0x10BA:
        sv0 = struct.unpack_from("<H", raw, 0x10B8)[0]
        if 0x1300 <= sv0 <= len(raw) - 20:
            items = tuple(b for b in raw[sv0 : sv0 + 20] if 1 <= b <= 30)
            has_inventory = True
    return GameState(
        source=source,
        source_label=label,
        mes_name=mes_name,
        flags=flags,
        bg_name=bg_name,
        a6_name=a6_name,
        vars_v=vars_v,
        sysvars=sysvars,
        items=items,
        has_inventory=has_inventory,
        timestamp=timestamp if timestamp is not None else time.time(),
        **extra,
    )


def read_from_process() -> GameState | None:
    """Attempt read-only memory inspection of the running AI5CHS.EXE process."""
    pid, exe_name = find_game_pid()
    if pid is None:
        return None
    if exe_name != "AI5CHS.EXE":
        return GameState(
            source="none",
            source_label=f"检测到 {exe_name} (仅支持自动读取存档)",
            mes_name="",
            flags=bytes(4096),
            process_running=True,
        )

    hproc = _kernel32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not hproc:
        return GameState(
            source="none",
            source_label="无法读取进程内存 (请检查权限)",
            mes_name="",
            flags=bytes(4096),
            process_running=True,
            error="OpenProcess failed",
        )
    try:
        ptr_bytes = _read_mem(hproc, ENGINE_OBJ_PTR_VA, 4)
        if not ptr_bytes:
            return None
        obj_addr = struct.unpack("<I", ptr_bytes)[0]
        if obj_addr < 0x00010000:
            return None

        state_addr = obj_addr + LIVE_STATE_OFFSET
        raw = _read_mem(hproc, state_addr, FLAG_STRUCT_SIZE)
        if not raw:
            return None

        # Validate self-pointer at +0x1154 == obj + 0xAB78
        self_ptr = struct.unpack_from("<I", raw, 0x1154)[0]
        if self_ptr != state_addr:
            return None

        bg_raw = _read_mem(hproc, obj_addr + LIVE_BG_OFFSET, 32) or b""
        bg_name = _decode_cstr(bg_raw)
        if not bg_name.endswith(".GP8"):
            bg_name = ""

        a6_raw = _read_mem(hproc, obj_addr + LIVE_A6_OFFSET, 32) or b""
        a6_name = _decode_cstr(a6_raw)
        if not a6_name.endswith(".A6"):
            a6_name = ""

        mes_name = _decode_cstr(raw[:32])
        if _is_non_gameplay_mes(mes_name):
            # In menu/map screen: live RAM holds FLAG00; caller should fall back to save file
            return GameState(
                source="menu_ram",
                source_label="游戏菜单 / 地图界面",
                mes_name=mes_name,
                flags=raw[0x80:0x1080],
                bg_name=bg_name,
                a6_name=a6_name,
                is_menu=True,
                process_running=True,
                timestamp=time.time(),
            )

        return _parse_flag_blob(
            raw,
            source="live_ram",
            label="实时内存 (AI5CHS.EXE)",
            bg_name=bg_name,
            a6_name=a6_name,
            process_running=True,
        )
    finally:
        _kernel32.CloseHandle(hproc)


def read_from_save(game_dir: str, process_running: bool = False, is_menu: bool = False) -> GameState | None:
    """Read the most recently modified gameplay FLAG* save file in game_dir."""
    if not game_dir or not os.path.isdir(game_dir):
        return None

    candidates: list[tuple[float, str, bytes]] = []
    for fname in os.listdir(game_dir):
        up = fname.upper()
        if not up.startswith("FLAG") or up == "FLAG00":
            continue
        if len(up) > 8 or not up[4:].isdigit():
            continue
        fpath = os.path.join(game_dir, fname)
        if not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, "rb") as f:
                raw = f.read(FLAG_STRUCT_SIZE)
            if len(raw) < 0x1080:
                continue
            mes_name = _decode_cstr(raw[:32])
            if _is_non_gameplay_mes(mes_name):
                continue
            mtime = os.path.getmtime(fpath)
            candidates.append((mtime, up, raw))
        except OSError:
            continue

    if not candidates:
        return None

    candidates.sort(key=lambda x: x[0], reverse=True)
    mtime, fname, raw = candidates[0]
    suffix = " · 菜单中回退读取" if is_menu else ""
    return _parse_flag_blob(
        raw,
        source="save_file",
        label=f"存档文件 ({fname}{suffix})",
        timestamp=mtime,
        is_menu=is_menu,
        process_running=process_running,
    )


def read_state(game_dir: str) -> GameState:
    """Read live RAM first; fall back to latest FLAG* save file if in menu or closed."""
    ram_state = read_from_process()
    if ram_state is not None and ram_state.source == "live_ram":
        return ram_state

    is_menu = bool(ram_state and ram_state.is_menu)
    proc_running = bool(ram_state and ram_state.process_running)
    save_state = read_from_save(game_dir, process_running=proc_running, is_menu=is_menu)
    if save_state is not None:
        return save_state

    return GameState(
        source="none",
        source_label="未检测到游戏进程或有效存档",
        mes_name="",
        flags=bytes(4096),
        process_running=proc_running,
        is_menu=is_menu,
        timestamp=time.time(),
    )
