"""Automated verification suite for YU-NO hint assistant."""

from __future__ import annotations

import json
import os
import sys
import time
import tkinter as tk

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)

import ai5_engine
from app import YunoHintApp
from hint_solver import HintSolver
import state_reader


def _resolve_game_dir() -> str:
    env_dir = os.environ.get("YUNO_GAME_DIR", "").strip()
    if env_dir:
        return env_dir
    cfg_path = os.path.join(APP_DIR, "config.json")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                val = str(json.load(f).get("game_dir", "")).strip()
                if val:
                    return val
        except Exception:
            pass
    return ""


GAME_DIR = _resolve_game_dir()


def _make_e_route_flags() -> bytes:
    """Construct a deterministic Kanna (E) route flag buffer independent of live FLAG10."""
    f = bytearray(4096)
    for idx in (
        0x25D, 0x25E, 0x260, 0x263, 0x264, 0x265, 0x266, 0x267, 0x269, 0x26A,
        0x26B, 0x26C, 0x26D, 0x26F, 0x270, 0x271, 0x274, 0x275, 0x276, 0x278,
        0x279, 0x27A, 0x27B, 0x27E, 0x27F, 0x2C6, 0x300, 0x303,
    ):
        f[idx] = 1
    f[0x272] = 3
    f[0x273] = 2
    for idx in range(0x281, 0x2AF):
        f[idx] = 1
    return bytes(f)


def test_e06_to_e21_regression(solver: HintSolver, base_flags: bytes) -> None:
    flags = bytearray(base_flags)
    for idx in range(0x297, 0x2B5):
        flags[idx] = 0
    flags[0x29A] = 1

    st = state_reader.GameState("save_file", "Test E01_01", "E01_01.MES", bytes(flags))
    t0 = time.time()
    res = solver.solve(st)
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"Too slow: {elapsed:.3f}s"
    assert res.status_kind == "prereq_chain", f"Unexpected kind: {res.status_kind}"

    hids = {s.hotspot_id: s for s in res.steps if s.hotspot_id is not None}
    for hid in (10, 13, 16):
        assert hid in hids, f"Missing hotspot {hid} in {list(hids.keys())}"
        step = hids[hid]
        assert step.repeat == 2, f"Expected repeat=2 for hotspot {hid}, got {step.repeat}"
        assert len(step.rects) > 0, f"Empty rects for hotspot {hid}"
        gp8 = solver.get_gp8_scaled_ppm(step.bg_name)
        assert gp8 is not None and gp8[4] == 384 and gp8[5] == 216 and gp8[6].startswith(b"P6\n"), (
            f"Invalid scaled GP8 {step.bg_name}"
        )

    assert any(s.scene_mes == "E21.MES" for s in res.steps), "Missing final E21.MES step"
    print(f"[PASS] Test 1 (E06_01 -> E21 regression): {len(res.steps)} steps in {elapsed:.3f}s")


def test_e28_02_scene_regression(solver: HintSolver, base_flags: bytes) -> None:
    flags = bytearray(base_flags)
    for idx in (0x29F, 0x2A0, 0x2A1, 0x2AC):
        flags[idx] = 0
    flags[0x3A] = 2
    flags[0x32] = 1
    flags[0x34] = 3
    flags[0x3B] = 4

    st = state_reader.GameState("save_file", "Test E28_02", "E28_02.MES", bytes(flags))
    t0 = time.time()
    res = solver.solve(st)
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"Too slow: {elapsed:.3f}s"
    assert res.status_kind == "in_scene", f"Unexpected kind: {res.status_kind}"

    expected = [(9, 3), (1, 1), (10, 1), (1, 1)]
    actual = [(s.hotspot_id, s.repeat) for s in res.steps]
    assert actual == expected, f"Expected {expected}, got {actual}"
    for s in res.steps:
        assert len(s.rects) > 0, f"Missing A6 rects for step {s.title}"
        gp8 = solver.get_gp8_scaled_ppm(s.bg_name)
        assert gp8 is not None and gp8[6].startswith(b"P6\n"), f"Invalid GP8 {s.bg_name}"
    assert "E28_03.MES" in res.steps[-1].debug_info, "Last step should jump to E28_03.MES"
    print(f"[PASS] Test 2 (E28_02 in-scene regression): {actual} in {elapsed:.3f}s")


def test_e28_03_bg_and_naming(solver: HintSolver, base_flags: bytes) -> None:
    # 1. Verify partial patch 1110BAN.GP8 (96x64) is rejected and resolved to 1110.GP8 (512x288)
    bg_name, a6_name, rects = solver.resolve_scene_visuals(
        "E28_03.MES", pref_bg="1110BAN.GP8", hotspot_id=6
    )
    assert bg_name == "1110.GP8", f"Expected 1110.GP8, got {bg_name}"
    assert a6_name in ("1110.A6", "1110B.A6") and len(rects) > 0

    # 2. Verify E28_03.MES with F[0x32]=3, F[0x37]=3, F[0x38]=3 resolves [北条] x3 on 1110.GP8
    flags = bytearray(base_flags)
    flags[0x32] = 3
    flags[0x37] = 3
    flags[0x38] = 3
    flags[0x34] = 4
    st = state_reader.GameState(
        "live_ram", "实时内存 (AI5CHS.EXE)", "E28_03.MES", bytes(flags), bg_name="1110BAN.GP8"
    )
    res = solver.solve(st)
    assert res.status_kind == "in_scene" and len(res.steps) == 1
    step = res.steps[0]
    assert "北条" in step.title and "热点" not in step.title, f"Bad title: {step.title}"
    assert step.repeat == 3, f"Expected repeat=3, got {step.repeat}"
    assert step.bg_name == "1110.GP8", f"Expected 1110.GP8, got {step.bg_name}"

    # 3. Verify decode_gp8_scaled_ppm produces valid 384x216 P6 PPM
    raw_bg = solver.vbg.read_raw("1110.GP8")
    gx, gy, ow, oh, sw, sh, ppm = ai5_engine.decode_gp8_scaled_ppm(raw_bg, 384, 216)
    assert (gx, gy, ow, oh, sw, sh) == (64, 0, 512, 288, 384, 216)
    assert ppm.startswith(b"P6\n384 216\n255\n")

    # 4. Verify stale cross-scene RAM BG (1200AN.GP8 from E28_05) is rejected in 01_01.MES
    bg_01, a6_01, rects_01 = solver.resolve_scene_visuals(
        "01_01.MES", pref_bg="1200AN.GP8", hotspot_id=6, flags=base_flags
    )
    assert bg_01 in ("H01.GP8", "H01_2.GP8"), f"Expected H01/H01_2, got {bg_01}"
    assert a6_01 == "H01_01.A6" and len(rects_01) > 0
    print(f"[PASS] Test 3 (E28_03 full BG & stale cross-scene guard): '{step.title}' on {step.bg_name}, 01_01 -> {bg_01}")


def test_e28_05_inventory_aware(solver: HintSolver, base_flags: bytes) -> None:
    flags = bytearray(base_flags)
    flags[0x32] = 6
    flags[0x33] = 0
    flags[0x3B] = 0

    # Without 超念石 (18): must pick actionable E28_05B path [(10, 1), (2, 2)] and warn about 超念石
    st_no_stone = state_reader.GameState(
        "live_ram",
        "实时内存 (AI5CHS.EXE)",
        "E28_05.MES",
        bytes(flags),
        bg_name="1200AN.GP8",
        items=(9, 4, 1),
        has_inventory=True,
    )
    res_no = solver.solve(st_no_stone)
    actual_no = [(s.hotspot_id, s.repeat) for s in res_no.steps]
    assert actual_no == [(10, 1), (2, 2)], f"Expected [(10, 1), (2, 2)], got {actual_no}"
    assert "E28_05B.MES" in res_no.steps[-1].debug_info
    assert "超念石" in res_no.item_warning, f"Expected 超念石 warning, got {res_no.item_warning!r}"

    # With 超念石 (18): must pick item step, fix verb_id=0 label (no "动作#0"), empty warning
    st_stone = state_reader.GameState(
        "live_ram",
        "实时内存 (AI5CHS.EXE)",
        "E28_05.MES",
        bytes(flags),
        bg_name="1200AN.GP8",
        items=(9, 4, 1, 18),
        has_inventory=True,
    )
    res_yes = solver.solve(st_stone)
    assert len(res_yes.steps) == 1
    s0 = res_yes.steps[0]
    assert "超念石" in s0.title and "神奈" in s0.title, f"Bad title: {s0.title}"
    assert "动作#0" not in s0.detail and "超念石" in s0.detail, f"Bad detail: {s0.detail}"
    assert res_yes.item_warning == "", f"Unexpected warning: {res_yes.item_warning!r}"
    print(f"[PASS] Test 7 (E28_05 inventory-aware): no-stone={actual_no} + warning; with-stone='{s0.title}'")


def test_real_saves_robustness(solver: HintSolver) -> None:
    for fname in ("FLAG10", "FLAG12"):
        raw = open(os.path.join(GAME_DIR, fname), "rb").read()
        st = state_reader._parse_flag_blob(raw, "save_file", fname)
        t0 = time.time()
        res = solver.solve(st)
        elapsed = time.time() - t0
        assert elapsed < 1.0, f"{fname} solve too slow: {elapsed:.3f}s"
        assert res.summary and (len(res.steps) >= 1 or res.status_kind == "cutscene"), (
            f"{fname} produced empty hint"
        )
        print(f"[PASS] Test 4 ({fname} {st.mes_name}): {res.status_kind}, {len(res.steps)} steps in {elapsed:.3f}s")


def test_state_reader() -> None:
    st = state_reader.read_state(GAME_DIR)
    assert st.source in ("live_ram", "save_file"), f"Unexpected source: {st.source}"
    assert st.mes_name.endswith(".MES"), f"Unexpected mes_name: {st.mes_name}"
    assert len(st.flags) == 4096
    print(f"[PASS] Test 5 (state_reader): source={st.source}, mes={st.mes_name}, items={st.items}, proc={st.process_running}")


def test_branch_alerts(solver: HintSolver, base_flags: bytes) -> None:
    # 1. E04_01.MES with F[0x283]=1, F[0x288]=0 -> Kaori (F) split via Coast
    flags_ef = bytearray(base_flags)
    flags_ef[0x283] = 1
    flags_ef[0x288] = 0
    res_ef = solver.solve(
        state_reader.GameState("save_file", "Test", "E04_01.MES", bytes(flags_ef))
    )
    assert res_ef.branch_alerts and res_ef.branch_alerts[0].badge == "🔀 路线分歧"
    assert "香织线" in res_ef.branch_alerts[0].guide_text and "海岸" in res_ef.branch_alerts[0].guide_text
    assert res_ef.branch_alerts[0].jewel_recommended

    # 2. F37_02.MES -> Super-thought Stone choice + Jewel Save
    res_f37 = solver.solve(
        state_reader.GameState("save_file", "Test", "F37_02.MES", base_flags)
    )
    assert res_f37.branch_alerts and "超念石" in res_f37.branch_alerts[0].title
    assert "香织线" in res_f37.branch_alerts[0].guide_text and "保留" in res_f37.branch_alerts[0].guide_text
    assert "F37_02B" in res_f37.branch_alerts[0].debug_text and "F26_02" in res_f37.branch_alerts[0].debug_text
    assert res_f37.branch_alerts[0].jewel_recommended

    # 3. 09_05.MES death trap with live inventory check (without vs with weapon)
    res_09_no = solver.solve(
        state_reader.GameState("live_ram", "RAM", "09_05.MES", base_flags, items=(1,), has_inventory=True)
    )
    res_09_yes = solver.solve(
        state_reader.GameState("live_ram", "RAM", "09_05.MES", base_flags, items=(9,), has_inventory=True)
    )
    assert res_09_no.branch_alerts and "❌" in res_09_no.branch_alerts[0].guide_text
    assert res_09_yes.branch_alerts and "✅" in res_09_yes.branch_alerts[0].guide_text

    # 4. E28_05.MES ending split
    flags_e28 = bytearray(base_flags)
    flags_e28[0x32] = 6
    res_e28 = solver.solve(
        state_reader.GameState("live_ram", "RAM", "E28_05.MES", bytes(flags_e28), items=(9, 4, 1), has_inventory=True)
    )
    assert res_e28.branch_alerts and res_e28.branch_alerts[0].kind == "ending_split"
    assert "神奈真结局" in res_e28.branch_alerts[0].guide_text and "后续剧情" in res_e28.branch_alerts[0].guide_text
    assert "E3_END" in res_e28.branch_alerts[0].debug_text and "E28_05B" in res_e28.branch_alerts[0].debug_text

    # 5. D22_06.MES companion choice
    res_d22 = solver.solve(
        state_reader.GameState("save_file", "Test", "D22_06.MES", base_flags)
    )
    assert res_d22.branch_alerts and "结城" in res_d22.branch_alerts[0].guide_text and "美月" in res_d22.branch_alerts[0].guide_text
    print("[PASS] Test 8 (Branch & choice alerts): E<->F, F37_02, 09_05 death trap, E28_05 ending, D22_06 OK")


def test_active_a6_and_cutscene_and_readability(solver: HintSolver, base_flags: bytes) -> None:
    import branch_guide

    # 1. Daytime 08_01.MES must NOT suggest nighttime locker (hid=101 in H08_03.A6)
    f08 = bytearray(4096)
    f08[0x100] = 1
    f08[0x38] = 0
    f08[0x133] = 0
    steps_08 = solver.solve_current_scene("08_01.MES", bytes(f08), simulate_entry=False)
    assert all(s.hotspot_id != 101 for s in steps_08), f"Phantom locker hid=101 in daytime 08_01: {steps_08}"

    # 2. Room-entry script 09.MES must return cutscene (NOT map redirect to 学校前) & accurate name 保健室
    f09 = bytearray(4096)
    f09[0xB8] = 1
    f09[0xBC] = 1
    f09[0x100] = 1
    res_09 = solver.solve(state_reader.GameState("live_ram", "RAM", "09.MES", bytes(f09)))
    assert res_09.status_kind == "cutscene", f"Expected cutscene for 09.MES, got {res_09.status_kind}"
    assert "保健室" in res_09.scene_label, f"Bad room name: {res_09.scene_label}"
    assert res_09.branch_alerts and "保健室" in res_09.branch_alerts[0].title

    # 3. Readability audit across ALL curated branch alerts: no raw flags/filenames in guide_text or title
    sample_scripts = [
        "10_05.MES", "35_02.MES", "09.MES", "33_01.MES", "09_05.MES", "32_04.MES",
        "08_04I.MES", "31_01.MES", "C05.MES", "C25_02.MES", "C08.MES", "C27_02.MES",
        "C02_09.MES", "D22_06.MES", "D_A12_02.MES", "D_A17_06.MES", "D_C17_02.MES",
        "E18.MES", "E28_05.MES", "F20_02.MES", "F37_02.MES",
    ]
    f_all = bytearray(base_flags)
    f_all[0x16D] = 1
    f_all[0x283] = 1
    f_all[0x288] = 0
    f_all[0x2C7] = 1
    f_all[0xBD] = 0
    for sc in sample_scripts:
        st_sc = state_reader.GameState("live_ram", "RAM", sc, bytes(f_all), items=(9, 18), has_inventory=True)
        for alert in branch_guide._detect_curated_alerts(st_sc):
            for text in (alert.title, alert.guide_text, alert.light_text):
                for bad in ("F[0x", ".MES", "B2END", "E28_05B", "F37_02B", "C3_END", "D3_END", "D_A ", "D_C "):
                    assert bad not in text, f"Unreadable token {bad!r} in {sc} alert: {text!r}"

    print("[PASS] Test 9 (Active A6 filter, cutscene priority & plain-Chinese readability): OK")


def test_c08_02_portrait_and_fixes(solver: HintSolver) -> None:
    # 1. C08_02.MES with F[0x33]=0: must NOT match B11I.MES item fallback; must require Talk [结城] x2 -> C08_01.MES
    f = bytearray(4096)
    f[0xC1] = 2
    f[0xC3] = 1
    f[0x156] = 1
    f[0x33] = 0
    st0 = state_reader.GameState(
        "live_ram", "RAM", "C08_02.MES", bytes(f), items=(9, 4, 1), has_inventory=True
    )
    res0 = solver.solve(st0)
    assert res0.status_kind == "in_scene" and len(res0.steps) == 1, f"Unexpected: {res0}"
    s0 = res0.steps[0]
    assert s0.verb_id == 2 and s0.hotspot_id == 2 and s0.repeat == 2, f"Bad step: {s0}"
    assert "结城" in s0.title and "そんな所" not in s0.title, f"Bad title: {s0.title}"
    assert "B11I.MES" not in s0.debug_info and "C08_01.MES" in s0.debug_info, f"Bad jump: {s0.debug_info}"
    assert s0.bg_name == "H08.GP8" and s0.overlay_bg == "B11.GP8", f"Bad visuals: {s0.bg_name} / {s0.overlay_bg}"
    assert res0.branch_alerts == [], f"Unexpected alert in C08_02: {res0.branch_alerts}"

    # 2. C08_02.MES with F[0x33]=1: repeat == 1, still Talk [结城]
    f[0x33] = 1
    st1 = state_reader.GameState(
        "live_ram", "RAM", "C08_02.MES", bytes(f), items=(9, 4, 1), has_inventory=True
    )
    res1 = solver.solve(st1)
    assert len(res1.steps) == 1
    assert res1.steps[0].repeat == 1 and "结城" in res1.steps[0].title and "そんな所" not in res1.steps[0].title

    # 3. C08_01.MES unlocked room must NOT emit bogus dynamic C22 -> D22_02 alert
    res_c08_01 = solver.solve(
        state_reader.GameState("live_ram", "RAM", "C08_01.MES", bytes(f), items=(9, 4, 1), has_inventory=True)
    )
    assert res_c08_01.branch_alerts == [], f"Unexpected C22->D22_02 alert in C08_01: {res_c08_01.branch_alerts}"

    # 4. Curated C27_02.MES alert for real C -> D split
    res_c27 = solver.solve(state_reader.GameState("save_file", "Test", "C27_02.MES", bytes(f)))
    assert res_c27.branch_alerts and "澪线" in res_c27.branch_alerts[0].guide_text and "明云寺公园" in res_c27.branch_alerts[0].guide_text

    # 5. Portrait chroma-key compositing on H08.GP8 + B11.GP8
    plain_ppm = solver.get_gp8_scaled_ppm("H08.GP8")[6]
    comp_ppm = solver.get_gp8_scaled_ppm("H08.GP8", overlay_name="B11.GP8")[6]
    assert comp_ppm.startswith(b"P6\n384 216\n255\n")
    assert len(comp_ppm) == len(plain_ppm) and comp_ppm != plain_ppm
    body = comp_ppm.split(b"\n255\n", 1)[1]
    assert all(body[i : i + 3] != b"\x00\xff\x00" for i in range(0, len(body), 3)), "Green chroma-key leaked"
    assert solver.resolve_portrait_overlay("D08_02.MES", "0677.GP8", "0677.A6") == ""
    print("[PASS] Test 10 (C08_02 B11I/Yuki/portrait compositing & C22/C27 alerts): OK")


def test_world_graph_and_causal_dataflow(solver: HintSolver) -> None:
    # 1. C05_01.MES after talking to Yuki (F[0x156]=1, F[0x159]=1, F[0xba]=1, F[0x15a]=0):
    #    Going home (C04/C02) and Geo-Technics (C24) are unreachable! Must route to 海岸 (C18 -> C18_02 Toyotomi x4).
    fc = bytearray(4096)
    for k, v in ((0xBA, 1), (0xB7, 2), (0xB8, 1), (0xC1, 2), (0xC3, 1), (0x156, 1), (0x157, 1), (0x159, 1), (0x272, 1)):
        fc[k] = v
    res_c05 = solver.solve(
        state_reader.GameState("live_ram", "RAM", "C05_01.MES", bytes(fc), bg_name="H05.GP8", a6_name="H05_01.A6", items=(9, 4, 1), has_inventory=True)
    )
    assert res_c05.status_kind == "go_room" and len(res_c05.steps) == 2, f"Bad C05_01 result: {res_c05}"
    assert "海岸" in res_c05.steps[0].title and "客厅" not in res_c05.summary
    assert "丰富" in res_c05.steps[1].title and res_c05.steps[1].repeat == 4
    assert res_c05.steps[1].overlay_bg == "B13.GP8"

    # 2. Flavor/gag counters in C08_01 (F[0xc4]) and C06_01 (F[0x272], F[0x162]) must NOT produce bogus in_scene hints
    for idle_sc in ("C08_01.MES", "C06_01.MES"):
        rx = solver.solve(
            state_reader.GameState("live_ram", "RAM", idle_sc, bytes(fc), items=(9, 4, 1), has_inventory=True)
        )
        assert rx.status_kind == "go_room" and "海岸" in rx.steps[0].title, f"Flavor leak in {idle_sc}: {rx}"

    # 3. Common-route 06_01.MES (synthetic): intro-only flags in 07.MES (F[0xc2]) and 08.MES (F[0x100]) must NOT be listed as events
    f_06 = bytearray(4096)
    f_06[0xB5] = 1
    f_06[0xB8] = 1
    f_06[0xBC] = 1
    f_06[0xBD] = 0
    st06 = state_reader.GameState("save_file", "Synthetic06", "06_01.MES", bytes(f_06))
    r12 = solver.solve(st06)
    step_scenes_12 = {s.scene_mes for s in r12.steps}
    assert "07.MES" not in step_scenes_12 and "08.MES" not in step_scenes_12, f"Intro room leaked: {step_scenes_12}"
    assert {"09.MES", "05.MES", "10.MES"}.issubset(step_scenes_12), f"Missing real events: {step_scenes_12}"

    # 4. Non-Move story jump to room dispatcher (09_05.MES + item 9 木刀 -> 09.MES)
    res_09_05 = solver.solve(
        state_reader.GameState("live_ram", "RAM", "09_05.MES", bytes(4096), items=(9,), has_inventory=True)
    )
    assert res_09_05.status_kind == "in_scene" and res_09_05.steps[0].title == "使用道具【木刀】"
    print("[PASS] Test 11 (Reachable World-Graph, causal flavor/intro immunity & 09_05 weapon jump): OK")


def test_multi_event_route_classification(solver: HintSolver, base_flags: bytes) -> None:
    # 1. Parallel non-exclusive main prerequisites in Ayumi route C05_01 (C04 Toyotomi + C06 Mitsuki -> C24)
    fc = bytearray(4096)
    for k, v in (
        (0xBA, 1), (0xB7, 2), (0xB8, 1), (0xC1, 2), (0xC3, 1),
        (0x156, 1), (0x157, 1), (0x158, 1), (0x159, 1), (0x15A, 1),
        (0x15E, 1), (0x15F, 1), (0x161, 1), (0x272, 1), (0x308, 1),
    ):
        fc[k] = v
    res_c = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C05_01.MES", bytes(fc), bg_name="H05.GP8", a6_name="H05_01.A6", items=(9, 4, 1), has_inventory=True
        )
    )
    assert res_c.status_kind == "go_room" and len(res_c.steps) == 2, f"Bad C05_01 steps: {res_c.steps}"
    by_mes_c = {s.scene_mes: s for s in res_c.steps}
    assert by_mes_c["C04.MES"].tag_kind == "main" and "不互斥" in by_mes_c["C04.MES"].tag
    assert by_mes_c["C06.MES"].tag_kind == "main" and "不互斥" in by_mes_c["C06.MES"].tag
    assert "丰富" in by_mes_c["C04.MES"].detail and "ジオ・テクニクス前" in by_mes_c["C04.MES"].detail
    assert "美月" in by_mes_c["C06.MES"].detail and "ジオ・テクニクス前" in res_c.summary

    # 2. Mutually exclusive 3-way route split in 06_01.MES (synthetic: 09 Mio->C, 05 Kanna, 10 Eriko)
    f_06_split = bytearray(4096)
    f_06_split[0xB5] = 1
    f_06_split[0xB8] = 1
    f_06_split[0xBC] = 1
    f_06_split[0xBD] = 0
    st12 = state_reader.GameState("save_file", "Synthetic06Split", "06_01.MES", bytes(f_06_split))
    r12 = solver.solve(st12)
    by_mes_12 = {s.scene_mes: s for s in r12.steps}
    assert by_mes_12["09.MES"].tag_kind == "cross" and "亚由美线" in by_mes_12["09.MES"].tag and "互斥" in by_mes_12["09.MES"].tag
    assert "澪" in by_mes_12["09.MES"].detail
    assert by_mes_12["05.MES"].tag_kind == "exclusive" and "互斥" in by_mes_12["05.MES"].tag and "神奈" in by_mes_12["05.MES"].detail
    assert by_mes_12["10.MES"].tag_kind == "exclusive" and "互斥" in by_mes_12["10.MES"].tag and "绘里子" in by_mes_12["10.MES"].detail
    assert "分歧" in r12.summary and "宝玉" in r12.summary

    # 3. Main + Cross-route + Optional side event in E04_01 (E18->Kaori F, E21->main, E03->optional side)
    f_ef = bytearray(base_flags)
    for i in range(0x284, 0x2B5):
        f_ef[i] = 0
    f_ef[0x283] = 1
    f_ef[0x288] = 0
    res_ef = solver.solve(
        state_reader.GameState("live_ram", "RAM", "E04_01.MES", bytes(f_ef), items=(9, 4, 1), has_inventory=True)
    )
    by_mes_ef = {s.scene_mes: s for s in res_ef.steps}
    assert by_mes_ef["E18.MES"].tag_kind == "cross" and "香织线" in by_mes_ef["E18.MES"].tag
    assert by_mes_ef["E21.MES"].tag_kind == "exclusive" and "神奈线" in by_mes_ef["E21.MES"].tag and "海岸" in by_mes_ef["E21.MES"].detail
    assert by_mes_ef["E03.MES"].tag_kind == "side" and "可选支线" in by_mes_ef["E03.MES"].tag
    assert res_ef.steps[-1].scene_mes == "E03.MES", f"Expected side event sorted last: {[s.scene_mes for s in res_ef.steps]}"
    print("[PASS] Test 12 (Multi-event route, character & mutual-exclusivity classifier): OK")


def test_c24_02_v16_and_multia6_puzzle(solver: HintSolver) -> None:
    # 1. C02_01.MES at Ayumi route post-Mitsuki/post-Toyotomi hub must navigate to C24 -> C24_02 and solve it
    fc = bytearray(4096)
    for k, v in (
        (0xBA, 1), (0xB7, 2), (0xB8, 1), (0xBE, 1), (0xC1, 2), (0xC3, 1),
        (0x156, 1), (0x157, 1), (0x158, 1), (0x159, 1), (0x15A, 1),
        (0x15C, 1), (0x15E, 1), (0x15F, 1), (0x160, 1), (0x161, 1),
        (0x162, 1), (0x163, 1), (0x164, 1), (0x165, 1), (0x167, 1),
        (0x168, 1), (0x272, 1), (0x301, 1), (0x308, 1),
    ):
        fc[k] = v
    res_c02 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_01.MES", bytes(fc), bg_name="H02.GP8", a6_name="H02_01.A6", items=(9, 4, 1), has_inventory=True
        )
    )
    assert res_c02.status_kind == "go_room" and len(res_c02.steps) >= 8, f"Bad C02_01 result: {res_c02}"
    assert res_c02.steps[0].scene_mes == "C24.MES" and "ジオ・テクニクス前" in res_c02.steps[0].title
    assert "C24_01.MES" in res_c02.steps[-1].debug_info and "F[0x169]=1" in res_c02.steps[-1].debug_info

    # 2. Direct C24_02.MES entry must respect (hid=11, verb=1) before (hid=11, verb=6) and finish < 0.5s
    t0 = time.time()
    steps_entry = solver.solve_current_scene(
        "C24_02.MES", bytes(fc), simulate_entry=True, held_items={9, 4, 1}, init_v16=0
    )
    elapsed = time.time() - t0
    assert elapsed < 0.5, f"C24_02 too slow: {elapsed:.3f}s"
    assert len(steps_entry) >= 8, f"Expected full sequence, got {steps_entry}"
    # Verify hid=11 is Looked at (verb=1) BEFORE Picked up (verb=6)
    first_11_idx = next(i for i, s in enumerate(steps_entry) if s.hotspot_id == 11)
    assert steps_entry[first_11_idx].verb_id == 1, f"Must Look at hid=11 first, got {steps_entry[first_11_idx]}"
    assert any(s.hotspot_id == 11 and s.verb_id == 6 for s in steps_entry[first_11_idx + 1 :])
    assert steps_entry[-1].hotspot_id == 15 and steps_entry[-1].verb_id == 6

    # 3. Mid-scene C24_02.MES with V[16]=10 already reached solves in 1 final click on hid=15
    f_mid = bytearray(fc)
    f_mid[0xDF] = 6
    f_mid[0x101] = 1
    f_mid[0x38] = 1
    f_mid[0x33] = 2
    vars_v = [0] * 28
    vars_v[16] = 10
    res_mid = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C24_02.MES", bytes(f_mid),
            bg_name="0130E.GP8", a6_name="0130E.A6", vars_v=tuple(vars_v), items=(9, 4, 1), has_inventory=True
        )
    )
    assert res_mid.status_kind == "in_scene" and len(res_mid.steps) == 1
    assert res_mid.steps[0].hotspot_id == 15 and res_mid.steps[0].verb_id == 6
    assert "最后剩下的文件" in res_mid.steps[0].title and "C24_01.MES" in res_mid.steps[0].debug_info
    print(f"[PASS] Test 13 (C24_02 V[16] click-counter, (hid, verb) A6 gating & mid-scene): {len(steps_entry)} steps in {elapsed:.3f}s")


def test_c21_01_local_move_unlock(solver: HintSolver) -> None:
    # 1. C21_01.MES with F[0x3b]=1 (looked at coffee shop once): must suggest Look Coffee Shop (hid=231) x1 -> C27.MES 高台
    f = bytearray(4096)
    for k, v in (
        (0xBA, 1), (0xB7, 2), (0xB8, 1), (0xBE, 1), (0xC1, 2), (0xC3, 1),
        (0x12C, 1), (0x156, 1), (0x158, 1), (0x15F, 1), (0x160, 1),
        (0x163, 1), (0x169, 1), (0x171, 1), (0x17D, 1), (0x17E, 1),
        (0x181, 1), (0x183, 1), (0x3B, 1),
    ):
        f[k] = v
    res1 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C21_01.MES", bytes(f), bg_name="H21_2.GP8", a6_name="H21_01.A6", items=(9, 4, 1), has_inventory=True
        )
    )
    assert res1.status_kind == "prereq_chain" and len(res1.steps) == 2, f"Bad C21_01 result: {res1}"
    s0, s1 = res1.steps
    assert s0.hotspot_id == 231 and s0.verb_id == 1 and s0.repeat == 1
    assert "咖啡店" in s0.title and len(s0.rects) > 0 and s0.bg_name == "H21_2.GP8"
    assert s1.scene_mes == "C27.MES" and "高台" in s1.title

    # 2. C21_01.MES from F[0x3b]=0: repeat == 2 on Coffee Shop -> C27.MES
    f[0x3B] = 0
    res0 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C21_01.MES", bytes(f), bg_name="H21_2.GP8", a6_name="H21_01.A6", items=(9, 4, 1), has_inventory=True
        )
    )
    assert res0.status_kind == "prereq_chain" and len(res0.steps) == 2
    assert res0.steps[0].hotspot_id == 231 and res0.steps[0].verb_id == 1 and res0.steps[0].repeat == 2
    assert res0.steps[1].scene_mes == "C27.MES"
    print("[PASS] Test 14 (Stage 2.5 local-flag Move-exit unlock C21_01 Coffee Shop -> C27): OK")


def test_worker_increment_prereq_and_c28_bounce_guard(solver: HintSolver) -> None:
    def make_c_flags(extra: dict[int, int]) -> bytearray:
        f = bytearray(4096)
        base = {
            0xB7: 2, 0xB8: 1, 0xBA: 1, 0xBE: 1, 0xC1: 2, 0xC3: 1,
            0x156: 1, 0x158: 1, 0x15F: 1, 0x160: 1, 0x163: 1, 0x169: 1,
            0x171: 1, 0x17D: 1, 0x17E: 1, 0x181: 1, 0x182: 1, 0x183: 1,
            0x184: 1, 0x185: 1, 0x186: 1, 0x187: 1, 0x189: 1, 0x18A: 1,
            0x18B: 1, 0x18C: 1, 0x18D: 1, 0x18F: 1, 0x190: 1, 0x191: 1,
            0x192: 1, 0x193: 1, 0x194: 1, 0x195: 1, 0x196: 1, 0x197: 1,
            0x198: 1, 0x199: 1, 0x19A: 1, 0x19B: 1, 0x19C: 1, 0x19D: 1,
            0x19E: 1, 0x19F: 1, 0x12C: 0,
        }
        base.update(extra)
        for k, v in base.items():
            f[k] = v
        return f

    # 1. Pre-worker at C04_01.MES: F[0x1a0]=0, F[0x19b]=1, F[0x19e]=1 -> must guide to C18 (both workers 5 & 6) then C24
    f1 = make_c_flags({0x19B: 1, 0x19E: 1, 0x1A0: 0, 0x1A1: 0, 0x1A2: 0})
    res1 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C04_01.MES", bytes(f1), bg_name="H04.GP8", a6_name="H04_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res1.status_kind == "prereq_chain", f"Expected prereq_chain for pre-worker C04_01, got: {res1}"
    assert any(s.scene_mes == "C18.MES" and "海岸" in s.title for s in res1.steps), f"Missing C18 nav: {res1.steps}"
    worker_steps = [s for s in res1.steps if s.hotspot_id in (5, 6)]
    assert {s.hotspot_id for s in worker_steps} == {5, 6}, f"Expected both workers 5 & 6, got: {res1.steps}"
    assert all("工地工人" in s.title and len(s.rects) > 0 for s in worker_steps), f"Bad worker step metadata: {worker_steps}"
    assert res1.steps[-1].scene_mes == "C24.MES" and "ジオ・テクニクス前" in res1.steps[-1].title, f"Bad final step: {res1.steps[-1]}"

    # 2. Halfway worker at C18_01.MES: F[0x1a0]=1, F[0x36]=1, F[0x37]=0 -> talk to worker 6, then C24
    f2 = make_c_flags({0x19B: 1, 0x19E: 1, 0x1A0: 1, 0x1A1: 0, 0x1A2: 0, 0x36: 1, 0x37: 0})
    res2 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C18_01.MES", bytes(f2), bg_name="H18.GP8", a6_name="H18_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res2.status_kind == "prereq_chain" and len(res2.steps) == 2, f"Bad halfway C18_01 result: {res2}"
    assert res2.steps[0].hotspot_id == 6 and "工地工人" in res2.steps[0].title and len(res2.steps[0].rects) > 0
    assert res2.steps[1].scene_mes == "C24.MES" and "ジオ・テクニクス前" in res2.steps[1].title

    # 3. Live C02_01.MES bounce-back guard: C28.MES -> C27_01.MES must NOT appear as an active event
    f3 = make_c_flags({0x19B: 1, 0x19E: 1, 0x1A0: 2, 0x1A1: 1, 0x1A2: 1, 0x1A5: 1, 0x1AA: 1, 0x1A6: 0})
    res3 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_01.MES", bytes(f3), bg_name="H02_2.GP8", a6_name="H02_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res3.status_kind == "go_room" and len(res3.steps) == 1, f"Expected single C03 event at C02_01, got: {res3}"
    assert res3.steps[0].scene_mes == "C03.MES" and "亚由美房间" in res3.steps[0].title
    assert not any(s.scene_mes == "C28.MES" for s in res3.steps)
    print("[PASS] Test 15 (Worker F[0x1a0]+=1 prereq & C28 bounce-back guard): OK")


def test_move_subscene_and_external_item_scripts(solver: HintSolver) -> None:
    def make_c_flags(extra: dict[int, int]) -> bytearray:
        f = bytearray(4096)
        base = {
            0xB7: 2, 0xB8: 1, 0xBA: 1, 0xBE: 1, 0xC1: 2, 0xC3: 1,
            0x156: 1, 0x158: 1, 0x15F: 1, 0x160: 1, 0x163: 1, 0x169: 1,
            0x171: 1, 0x17D: 1, 0x17E: 1, 0x181: 1, 0x182: 1, 0x183: 1,
            0x184: 1, 0x185: 1, 0x186: 1, 0x187: 1, 0x189: 1, 0x18A: 1,
            0x18B: 1, 0x18C: 1, 0x18D: 1, 0x18F: 1, 0x190: 1, 0x191: 1,
            0x192: 1, 0x193: 1, 0x194: 1, 0x195: 1, 0x196: 1, 0x197: 1,
            0x198: 1, 0x199: 1, 0x19A: 1, 0x19B: 1, 0x19C: 1, 0x19D: 1,
            0x19E: 1, 0x19F: 1, 0x1A0: 2, 0x1A1: 1, 0x1A2: 1, 0x1A3: 1,
            0x1A5: 1, 0x1A6: 1, 0x1A7: 1, 0x1A8: 1, 0x1A9: 1, 0x1AA: 1,
            0x1AB: 1, 0x1AF: 1, 0x1D2: 1, 0x1D3: 1,
        }
        base.update(extra)
        for k, v in base.items():
            f[k] = v
        return f

    # 1. Live stall at C18_01.MES -> must guide to C24.MES then Move [公司大楼入口] (hid=230, verb=14)
    f1 = make_c_flags({0x312: 0, 0x1AD: 0, 0x1AE: 0})
    res1 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C18_01.MES", bytes(f1), bg_name="H18.GP8", a6_name="H18_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res1.status_kind == "go_room" and len(res1.steps) >= 2, f"Bad C18_01 result: {res1}"
    assert res1.steps[0].scene_mes == "C24.MES" and "ジオ・テクニクス前" in res1.steps[0].title
    assert res1.steps[1].scene_mes == "C24_01.MES" and res1.steps[1].verb_id == 14 and res1.steps[1].hotspot_id == 230
    assert "公司大楼入口" in res1.steps[1].title and (264, 98, 326, 128) in res1.steps[1].rects

    # 2. Inside C24_01.MES both first entry (F[0x312]=0) and re-entry (F[0x312]=1, F[0x1ad]=1)
    for extra in ({0x312: 0}, {0x312: 1, 0x1AD: 1, 0x1AE: 1}):
        f2 = make_c_flags(extra)
        res2 = solver.solve(
            state_reader.GameState(
                "live_ram", "RAM", "C24_01.MES", bytes(f2), bg_name="H24.GP8", a6_name="H24_01.A6", items=(9, 4, 1, 2), has_inventory=True
            )
        )
        assert res2.status_kind == "in_scene" and len(res2.steps) == 1, f"Bad C24_01 result ({extra}): {res2}"
        assert res2.steps[0].verb_id == 14 and res2.steps[0].hotspot_id == 230 and len(res2.steps[0].rects) > 0

    # 3. C24_04.MES Visit 1 (F[0x1ad]=0) -> talk to 女守卫; Visit 2 (F[0x1ad]=1, holding 磁卡) -> use 磁卡 (B16I.MES)
    f3a = make_c_flags({0x312: 1, 0x1AD: 0, 0x1AE: 0})
    res3a = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C24_04.MES", bytes(f3a), bg_name="H24.GP8", a6_name="B16_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res3a.status_kind == "in_scene" and res3a.steps[0].verb_id == 2 and res3a.steps[0].hotspot_id == 1
    assert "女守卫" in res3a.steps[0].title
    assert any("女守卫" in a.title for a in res3a.branch_alerts)

    f3b = make_c_flags({0x312: 1, 0x1AD: 1, 0x1AE: 1})
    res3b = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C24_04.MES", bytes(f3b), bg_name="H24.GP8", a6_name="B16_01.A6", items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res3b.status_kind == "in_scene" and res3b.steps[0].verb_id == 0 and res3b.steps[0].hotspot_id == 1 and res3b.steps[0].item_id == 2
    assert "女守卫" in res3b.steps[0].title and "磁卡" in res3b.steps[0].title
    assert res3b.item_warning == "", f"Unexpected redundant item warning: {res3b.item_warning}"
    assert any("女守卫" in a.title for a in res3b.branch_alerts)

    # 4. Omake guard: 18_01.MES with F[0x80]=1 must NOT treat OMA05.MES as a story jump
    f4 = bytearray(4096)
    f4[0x80] = 1
    oma_steps = solver.solve_current_scene("18_01.MES", bytes(f4), simulate_entry=False)
    assert not any("OMA05" in s.debug_info for s in oma_steps), f"OMA05 leaked as story jump: {oma_steps}"
    print("[PASS] Test 16 (Move-to-subscene C24_01->C24_04, B16I.MES item inlining & OMA guard): OK")


def test_item_provenance_and_pickup_alerts(solver: HintSolver, base_flags: bytes) -> None:
    # 1. C02_05.MES without 丰富的密会照片 (13) -> same_route_later (NOT missed!)
    f_c02 = bytearray(4096)
    f_c02[50] = 5
    res_c02 = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C02_05.MES", bytes(f_c02), items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res_c02.item_warning_kind == "same_route_later", f"Got {res_c02.item_warning_kind!r}: {res_c02.item_warning}"
    assert "并非前面漏拿" in res_c02.item_warning and "丰富的密会照片" in res_c02.item_warning
    assert "并非前面漏拿" in res_c02.item_warning_light

    # 2. E28_05.MES without 超念石 (18) -> other_route_only (香织线专属)
    f_e28 = bytearray(base_flags)
    f_e28[0x32] = 6
    f_e28[0x33] = 0
    f_e28[0x3B] = 0
    res_e28 = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "E28_05.MES", bytes(f_e28), items=(9, 4), has_inventory=True
        )
    )
    assert res_e28.item_warning_kind == "other_route_only", f"Got {res_e28.item_warning_kind!r}"
    assert "当前分支不可获取" in res_e28.item_warning and "香织线" in res_e28.item_warning

    # 3. C24_04.MES without 磁卡 (2) -> same_route_missed (本路线此前有获取机会)
    f_c24_04 = bytearray(4096)
    f_c24_04[0x1AD] = 1
    f_c24_04[0x1AE] = 0
    res_c24_04 = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C24_04.MES", bytes(f_c24_04), items=(9, 4, 1), has_inventory=True
        )
    )
    assert res_c24_04.item_warning_kind == "same_route_missed", f"Got {res_c24_04.item_warning_kind!r}: {res_c24_04.item_warning}"
    assert "本路线此前有获取机会" in res_c24_04.item_warning and "明云寺公园" in res_c24_04.item_warning

    # 4. C20_02.MES proactive in-scene pickup alert for 丰富的密会照片 (13)
    res_c20_no = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C20_02.MES", bytes(4096), items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert any(a.kind == "item_pickup" and "丰富的密会照片" in a.title for a in res_c20_no.branch_alerts), (
        f"Expected in-scene pickup alert for 丰富的密会照片, got {res_c20_no.branch_alerts}"
    )
    res_c20_yes = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C20_02.MES", bytes(4096), items=(9, 4, 1, 2, 13), has_inventory=True
        )
    )
    assert not any(a.kind == "item_pickup" and "丰富的密会照片" in a.title for a in res_c20_yes.branch_alerts)

    # 5. E02_01.MES reachable-room missable pickup alert for 木刀 (9) when E03->E03_01B is open
    f_mokuto = bytearray(4096)
    f_mokuto[0x27A] = 1
    res_m_no = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "E02_01.MES", bytes(f_mokuto), items=(1,), has_inventory=True
        )
    )
    assert any(a.kind == "item_pickup" and "木刀" in a.title and "亚由美房间" in a.guide_text for a in res_m_no.branch_alerts), (
        f"Expected reachable pickup alert for 木刀, got {res_m_no.branch_alerts}"
    )
    res_m_yes = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "E02_01.MES", bytes(f_mokuto), items=(1, 9), has_inventory=True
        )
    )
    assert not any(a.kind == "item_pickup" and "木刀" in a.title for a in res_m_yes.branch_alerts)

    # 6. C24_01.MES flag-gated pickup for 第20页文件 (11): active when F[0x169]=1 & F[0x313]=0, silent when F[0x313]=1
    f_p20 = bytearray(4096)
    f_p20[0x169] = 1
    f_p20[0x313] = 0
    res_p20_on = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C24_01.MES", bytes(f_p20), items=(1,), has_inventory=True
        )
    )
    assert any(a.kind == "item_pickup" and "第20页文件" in a.title for a in res_p20_on.branch_alerts), (
        f"Expected pickup alert for 第20页文件, got {res_p20_on.branch_alerts}"
    )
    f_p20[0x313] = 1
    res_p20_off = solver.solve(
        state_reader.GameState(
            "live_ram", "Test", "C24_01.MES", bytes(f_p20), items=(1,), has_inventory=True
        )
    )
    assert not any(a.kind == "item_pickup" and "第20页文件" in a.title for a in res_p20_off.branch_alerts)

    print("[PASS] Test 17 (Item provenance classification & proactive pickup alerts): OK")


def test_room_dispatcher_active_branch_alerts(solver: HintSolver) -> None:
    # 1. C05.MES Branch[12] (F[0x1b2]=1 overrides F[0x171]=1): talking to Eriko, NO choice!
    f_c05_b12 = bytearray(4096)
    f_c05_b12[0x171] = 1
    f_c05_b12[0x1B2] = 1
    res_b12 = solver.solve(
        state_reader.GameState("live_ram", "Test", "C05.MES", bytes(f_c05_b12), items=(9, 4, 1, 2), has_inventory=True)
    )
    assert not any(a.kind == "key_choice" for a in res_b12.branch_alerts), (
        f"Stale choice alert leaked on C05 Branch[12]: {res_b12.branch_alerts}"
    )

    # 2. C05.MES Branch[19] (only F[0x171]=1): MUST emit Yuki/Mio choice alert
    f_c05_b19 = bytearray(4096)
    f_c05_b19[0x171] = 1
    res_b19 = solver.solve(
        state_reader.GameState("live_ram", "Test", "C05.MES", bytes(f_c05_b19), items=(9, 4, 1), has_inventory=True)
    )
    assert any(a.kind == "key_choice" and "学校前行动选择" in a.title for a in res_b19.branch_alerts), (
        f"Expected C05 choice alert on Branch[19], got {res_b19.branch_alerts}"
    )

    # 3. C08.MES: F[0x16d]=1 alone -> D08_02 alert; F[0x16d]=1 + F[0x19b]=1 -> overridden, NO alert
    f_c08_on = bytearray(4096)
    f_c08_on[0x16D] = 1
    res_c08_on = solver.solve(state_reader.GameState("live_ram", "Test", "C08.MES", bytes(f_c08_on)))
    assert any("澪线" in a.title for a in res_c08_on.branch_alerts), (
        f"Expected C08->D08_02 alert, got {res_c08_on.branch_alerts}"
    )
    f_c08_off = bytearray(f_c08_on)
    f_c08_off[0x19B] = 1
    res_c08_off = solver.solve(state_reader.GameState("live_ram", "Test", "C08.MES", bytes(f_c08_off)))
    assert not any("澪线" in a.title for a in res_c08_off.branch_alerts), (
        f"Stale C08->D08_02 alert leaked when F[0x19b]=1: {res_c08_off.branch_alerts}"
    )
    print("[PASS] Test 18 (Room-dispatcher active-branch alert scoping C05/C08): OK")


def test_gui_smoke(solver: HintSolver, base_flags: bytes) -> None:
    root = tk.Tk()
    app = YunoHintApp(root, poll_ms=5000)
    root.update()
    # Inject a state with an active BranchAlert and verify all 3 modes + compact mode
    app.current_state = state_reader.GameState(
        "live_ram", "实时内存 (AI5CHS.EXE)", "F37_02.MES", base_flags, items=(18,), has_inventory=True
    )
    app.current_result = solver.solve(app.current_state)
    for mode in ("light", "guide", "debug", "guide"):
        app.spoiler_mode.set(mode)
        app._on_mode_change()
        root.update()
        assert app.branch_frame.winfo_manager() == "pack"
    orig_compact = app.compact_var.get()
    app._toggle_compact()
    root.update()
    assert app.compact_var.get() != orig_compact
    assert app.branch_frame.winfo_manager() == "pack"
    app._toggle_compact()
    root.update()
    assert app.compact_var.get() == orig_compact
    if app.current_result and len(app.current_result.steps) > 1:
        app._select_step(1)
        root.update()
    root.after(200, app._on_close)
    root.mainloop()
    print("[PASS] Test 6 (GUI smoke test): 384x216 PhotoImage + branch panel + mini mode OK")


def main() -> None:
    if not GAME_DIR or not os.path.isfile(os.path.join(GAME_DIR, "vMES.ARC")):
        print("请先配置 config.json 或设置环境变量 YUNO_GAME_DIR 指向包含 vMES.ARC 的 YU-NO 游戏目录。")
        sys.exit(1)
    solver = HintSolver(GAME_DIR)
    base_flags = _make_e_route_flags()

    test_e06_to_e21_regression(solver, base_flags)
    test_e28_02_scene_regression(solver, base_flags)
    test_e28_03_bg_and_naming(solver, base_flags)
    test_e28_05_inventory_aware(solver, base_flags)
    test_branch_alerts(solver, base_flags)
    test_active_a6_and_cutscene_and_readability(solver, base_flags)
    test_c08_02_portrait_and_fixes(solver)
    test_world_graph_and_causal_dataflow(solver)
    test_multi_event_route_classification(solver, base_flags)
    test_c24_02_v16_and_multia6_puzzle(solver)
    test_c21_01_local_move_unlock(solver)
    test_worker_increment_prereq_and_c28_bounce_guard(solver)
    test_move_subscene_and_external_item_scripts(solver)
    test_item_provenance_and_pickup_alerts(solver, base_flags)
    test_room_dispatcher_active_branch_alerts(solver)
    test_real_saves_robustness(solver)
    test_state_reader()
    test_gui_smoke(solver, base_flags)
    print("\nALL 18 TESTS PASSED.")


if __name__ == "__main__":
    main()
