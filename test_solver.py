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
    checked = 0
    for fname in ("FLAG10", "FLAG12"):
        fpath = os.path.join(GAME_DIR, fname)
        if not os.path.isfile(fpath):
            continue
        raw = open(fpath, "rb").read()
        if len(raw) < 0x1080:
            continue
        st = state_reader._parse_flag_blob(raw, "save_file", fname)
        if not st.mes_name.endswith(".MES") or state_reader._is_non_gameplay_mes(st.mes_name):
            continue
        t0 = time.time()
        res = solver.solve(st)
        elapsed = time.time() - t0
        assert elapsed < 1.0, f"{fname} solve too slow: {elapsed:.3f}s"
        assert res.summary and (len(res.steps) >= 1 or res.status_kind == "cutscene"), (
            f"{fname} produced empty hint"
        )
        print(f"[PASS] Test 4 ({fname} {st.mes_name}): {res.status_kind}, {len(res.steps)} steps in {elapsed:.3f}s")
        checked += 1
    if checked == 0:
        print("[SKIP] Test 4 (real saves robustness): no gameplay FLAG10/FLAG12 save files found in GAME_DIR")


def test_state_reader() -> None:
    st = state_reader.read_state(GAME_DIR)
    if st.source == "none":
        print("[SKIP] Test 5 (state_reader): no running game process or gameplay FLAG* save found in GAME_DIR")
        return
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
        state_reader.GameState("live_ram", "RAM", "E04_01.MES", bytes(f_ef), items=(4, 1), has_inventory=True)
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


def test_auto_exit_scenes_and_consumed_item_guards(solver: HintSolver) -> None:
    # 1. Live C02_08.MES partial progress: only F[0x37] (hid=6) missing -> 1 click on 正在流出的水柱
    f1 = bytearray(4096)
    for k in (0x32, 0x33, 0x34, 0x35, 0x38, 0x3B, 0x1C8, 0x313):
        f1[k] = 1
    res1 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_08.MES", bytes(f1), bg_name="0600AN.GP8", a6_name="0600.A6", items=(9, 4, 1, 2, 6), has_inventory=True
        )
    )
    assert res1.status_kind == "in_scene" and len(res1.steps) == 1, f"Bad C02_08 partial result: {res1}"
    assert res1.steps[0].hotspot_id == 6 and "正在流出的水柱" in res1.steps[0].title
    assert res1.steps[0].bg_name == "0600.GP8" and (213, 207, 246, 243) in res1.steps[0].rects

    # 2. Fresh C02_08.MES (all local flags 0) -> 5 clicks on {1, 2, 3, 6, 7}
    f2 = bytearray(4096)
    res2 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_08.MES", bytes(f2), bg_name="0600.GP8", a6_name="0600.A6", items=(9, 4, 1, 2, 6), has_inventory=True
        )
    )
    assert res2.status_kind == "in_scene" and len(res2.steps) == 5, f"Bad fresh C02_08 result: {res2}"
    assert {s.hotspot_id for s in res2.steps} == {1, 2, 3, 6, 7}

    # 3. Closed-scene Stage 3 guard + active auto-exit cutscene status & event CG BG (0600.GP8, not parent 0540.GP8)
    f3 = bytearray(f1)
    f3[0x37] = 1
    res3 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_08.MES", bytes(f3), bg_name="ITEM.GP8", a6_name="", items=(9, 4, 1, 2, 6), has_inventory=True
        )
    )
    assert res3.status_kind == "cutscene", f"Expected cutscene for active C02_08 auto-exit, got: {res3}"
    assert res3.default_bg == "0600.GP8", f"Expected 0600.GP8 for C02_08, got: {res3.default_bg}"

    # 4. Mid-cutscene consumed item in C02_05.MES (both via recently_consumed and via live V[21]==0, V[8]==13)
    f4 = bytearray(4096)
    f4[50] = 5
    res4a = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_05.MES", bytes(f4), items=(9, 4, 1, 2), has_inventory=True
        ),
        recently_consumed={13},
    )
    assert res4a.status_kind == "cutscene" and "丰富的密会照片" in res4a.summary and res4a.item_warning == "", (
        f"Expected cutscene for recently_consumed item 13, got: {res4a}"
    )

    vars_v = [0] * 28
    vars_v[21] = 0
    vars_v[8] = 13
    res4b = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C02_05.MES", bytes(f4), vars_v=tuple(vars_v), items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res4b.status_kind == "cutscene" and "丰富的密会照片" in res4b.summary and res4b.item_warning == "", (
        f"Expected cutscene for live V[21]=0, V[8]=13, got: {res4b}"
    )

    # 5. Completed C36_03.MES (F[0x1bb]=1, F[0x313]=1) -> no missing item branch; C24_06.MES (F[0x313]=1) -> already_consumed (NOT same_route_later)
    f5 = bytearray(4096)
    f5[0x1BA] = 1
    f5[0x1BB] = 1
    f5[0x1C8] = 1
    f5[0x313] = 1
    assert solver.find_missing_item_branches("C36_03.MES", bytes(f5), {9, 4, 1, 2}) == []
    res_c24_06 = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "C24_06.MES", bytes(f5), items=(9, 4, 1, 2), has_inventory=True
        )
    )
    assert res_c24_06.item_warning_kind == "already_consumed", (
        f"Expected already_consumed on C24_06 with F[0x313]=1, got {res_c24_06.item_warning_kind!r}: {res_c24_06.item_warning}"
    )
    print("[PASS] Test 19 (Auto-exit C02_08, closed-scene guard & consumed-item guards): OK")


def test_common_route_non01_hubs_and_22_chain(solver: HintSolver) -> None:
    # 1. 22.MES room chain starts at 0x30 (after init preamble) -> must parse >= 10 branches
    chain22 = solver._get_room_chain("22.MES")
    assert len(chain22) >= 10, f"Expected >=10 branches in 22.MES, got {len(chain22)}"

    # 2. Common Route Day-2 live state at 02_02.MES -> must traverse 05_04.MES to 16_01.MES (F[0xd2]=1), NOT 33.MES / self 02.MES
    f = bytearray(4096)
    for k, v in {
        0xB1: 1, 0xB2: 2, 0xB5: 1, 0xB7: 2, 0xB8: 1, 0xB9: 1, 0xBA: 1,
        0xBB: 1, 0xBC: 1, 0xBD: 1, 0xC1: 1, 0xC2: 2, 0xC3: 1, 0xC5: 1,
        0xC6: 1, 0xC8: 5, 0xCB: 1, 0xCC: 1, 0xCD: 1, 0xCE: 1, 0xD8: 1,
        0xFE: 1, 0x102: 1, 0x105: 1, 0x106: 1, 0x107: 1, 0x25C: 1, 0x25D: 1,
    }.items():
        f[k] = v

    res = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "02_02.MES", bytes(f), bg_name="H02.GP8", a6_name="H02_01.A6", items=(9, 4, 1, 2, 6, 17), has_inventory=True
        )
    )
    assert res.status_kind == "prereq_chain", f"Expected prereq_chain at 02_02.MES, got {res}"
    assert any(s.scene_mes == "16.MES" and "通往学校的坡道" in s.title for s in res.steps), f"Missing 16.MES nav: {res.steps}"
    assert any(s.scene_mes == "16_01.MES" and s.hotspot_id == 3 and "楼梯" in s.title for s in res.steps), f"Missing 16_01 hid=3 step: {res.steps}"
    assert all("緑" not in s.title for s in res.steps), f"Untranslated Japanese leaked: {res.steps}"
    assert not any(s.scene_mes in ("33.MES", "02.MES") for s in res.steps), f"Stale 33/02 leaked: {res.steps}"
    assert res.steps[-1].scene_mes in ("04.MES", "09.MES"), f"Unexpected target room: {res.steps[-1]}"

    # 3. 33_02.MES door to 35.MES is a hub door transition, not a fake story jump
    assert "35.MES" in solver.get_direct_move_rooms("33_02.MES", bytes(f))
    assert solver._solve_scene_rules("33_02.MES", bytes(f), simulate_entry=True) == []
    print("[PASS] Test 20 (Common Route non-_01 hubs 05_04/02_02/33_02 & 22.MES chain): OK")


def test_loop_timer_and_stage4_fallback(solver: HintSolver) -> None:
    # 1. Live 31_04.MES with F[0x126]=10 (2 turns remaining before 12) + optional 30_05 well clue + ⏳ alert
    f = bytearray(4096)
    for k, v in {0xBD: 1, 0x123: 1, 0x124: 1, 0x126: 10, 0x129: 1}.items():
        f[k] = v
    res = solver.solve(
        state_reader.GameState(
            "live_ram", "RAM", "31_04.MES", bytes(f), bg_name="H31.GP8", a6_name="H31_04.A6", items=(9, 4, 1, 2, 6, 17, 5), has_inventory=True
        )
    )
    assert res.status_kind == "in_scene", f"Expected in_scene timer at 31_04.MES, got {res}"
    assert "2 次" in res.steps[0].title and "等待时间推进" in res.steps[0].title, f"Bad timer step: {res.steps[0]}"
    assert any("限时探索" in a.badge and "银色奖章" in a.guide_text and "剩余 2 次" in a.title for a in res.branch_alerts), (
        f"Missing ⏳ timed-backyard alert: {res.branch_alerts}"
    )
    assert any(s.scene_mes == "30.MES" and "枯井" in s.title for s in res.steps[1:]), (
        f"Expected optional 枯井 clue alongside timer: {res.steps}"
    )

    # 2. 32_01.MES guarded loop timer: active when F[0x123]=1, inactive when F[0x123]=0
    f2 = bytearray(4096)
    f2[0xBD] = 1
    f2[0x121] = 1
    f2[0x129] = 1
    f2[0x123] = 1
    f2[0x126] = 9
    res_32_on = solver.solve(
        state_reader.GameState("live_ram", "RAM", "32_01.MES", bytes(f2), items=(9, 4, 1), has_inventory=True)
    )
    assert res_32_on.status_kind == "in_scene" and "3 次" in res_32_on.steps[0].title, f"Bad 32_01 timer: {res_32_on}"

    f2[0x123] = 0
    res_32_off = solver.solve(
        state_reader.GameState("live_ram", "RAM", "32_01.MES", bytes(f2), items=(9, 4, 1), has_inventory=True)
    )
    assert not (res_32_off.steps and "等待时间推进" in res_32_off.steps[0].title), (
        f"Guarded 32_01 timer should not fire when F[0x123]=0: {res_32_off}"
    )

    # 3. D29_01.MES Mio-route backyard timer (F[0x126]=11 -> 1 turn left)
    f3 = bytearray(4096)
    f3[0x126] = 11
    res_d29 = solver.solve(
        state_reader.GameState("live_ram", "RAM", "D29_01.MES", bytes(f3), items=(9, 4), has_inventory=True)
    )
    assert res_d29.status_kind == "in_scene" and "1 次" in res_d29.steps[0].title, f"Bad D29_01 timer: {res_d29}"
    print("[PASS] Test 21 (Loop-timer 31_04/32_01/D29_01, ⏳ alert & Stage 4 clues): OK")


def test_move_gate_dnf_and_no_false_exhausted(solver: HintSolver) -> None:
    """Test 22: Move rules with V[21]/V[13] terms expose flag gates; 24_02 must route to 21.MES (Ryuuzouji)."""
    from state_reader import GameState

    # DNF must ignore register terms when asked
    r = next(x for x in solver._get_scene_rules("21_01.MES") if x.offset == 0x32B9)
    assert ai5_engine.extract_flag_dnf_bounds(r.expr) == []
    assert ai5_engine.extract_flag_dnf_bounds(r.expr, ignore_non_flag=True) == [[(0x139, "==", 1)]]

    # Move gate in 21_01 -> 25.MES must count as an external unlock of room 25
    assert "25" in solver._get_external_unlock_map("").get(0x139, set())

    live_on = [0x5A, 0x5C, 0x5F, 0x65, 0x68, 0x69, 0x6E, 0x70, 0x71, 0xB1, 0xB5, 0xB8, 0xB9, 0xBA,
               0xBB, 0xBC, 0xBD, 0xC1, 0xC3, 0xC4, 0xC5, 0xC6, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0,
               0xD2, 0xD3, 0xD4, 0xD6, 0xD7, 0xD8, 0xD9, 0xDB, 0xDC, 0xDD, 0xDE, 0xE3, 0xE4, 0xE5,
               0xE7, 0xE8, 0xE9, 0xEB, 0xEE, 0xF1, 0xF2, 0xF3, 0xF4, 0xF7, 0xF8, 0xF9, 0xFA, 0xFB,
               0xFC, 0xFE, 0x102, 0x105, 0x107, 0x109, 0x10A, 0x10C, 0x10F, 0x110, 0x111, 0x112,
               0x113, 0x114, 0x115, 0x116, 0x118, 0x119, 0x11A, 0x11C, 0x11D, 0x11E, 0x11F, 0x121,
               0x123, 0x124, 0x125, 0x127, 0x129, 0x12A, 0x12C, 0x12D, 0x12E, 0x130, 0x131, 0x132,
               0x133, 0x134, 0x135, 0x136, 0x138, 0x140, 0x142]
    f = bytearray(8192)
    for k in live_on:
        f[k] = 1
    for k, v in ((0x72, 3), (0xB2, 2), (0xB7, 2), (0xC2, 2), (0xC8, 5), (0x10B, 2), (0x126, 12)):
        f[k] = v

    def run(mes: str, extra: dict[int, int]):
        ff = bytearray(f)
        for k, v in extra.items():
            ff[k] = v
        st = GameState(source="save_file", source_label="t", mes_name=mes, flags=bytes(ff),
                       vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
                       items=(9, 4, 1, 2, 6, 17, 5, 10), has_inventory=True)
        return solver.solve(st)

    res = run("24_02.MES", {})
    assert "探索完毕" not in res.summary, res.summary
    assert res.steps and "21.MES" in res.steps[0].debug_info, (res.summary, [s.debug_info for s in res.steps])

    res2 = run("21_01.MES", {0x139: 1})
    assert res2.steps and "咖啡" in res2.steps[0].title, (res2.summary, [s.title for s in res2.steps])
    print("[PASS] Test 22 (Move-gate DNF + destination unlock + no false 'exhausted'): 24_02 -> 中央街 -> 咖啡店 OK")


def test_blocked_move_writers_flavor_filter_and_click_counts(solver: HintSolver) -> None:
    """Test 23: Blocked Move route-flag writers (16_01 -> 01.MES), self-cycling flavor filter (08_01 F[0xc4]), item pickup clues & click counts."""
    from state_reader import GameState

    live_on = [
        0x5A, 0x5C, 0x5F, 0x65, 0x67, 0x68, 0x69, 0x6E, 0x70, 0x71, 0x73,
        0xB1, 0xB5, 0xB8, 0xB9, 0xBA, 0xBB, 0xBC, 0xBD, 0xC1, 0xC3, 0xC5, 0xC6,
        0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0, 0xD2, 0xD3, 0xD4, 0xD6, 0xD7, 0xD8,
        0xD9, 0xDB, 0xDC, 0xDD, 0xDE, 0xE3, 0xE4, 0xE7, 0xE8, 0xE9, 0xEB, 0xEE,
        0xF1, 0xF2, 0xF3, 0xF4, 0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFE, 0x102,
        0x105, 0x107, 0x109, 0x10A, 0x10C, 0x10F, 0x110, 0x111, 0x112, 0x113,
        0x114, 0x115, 0x118, 0x119, 0x11A, 0x12D,
    ]
    f = bytearray(8192)
    for k in live_on:
        f[k] = 1
    for k, v in ((0x72, 3), (0xB2, 2), (0xB7, 2), (0xC2, 2), (0xC8, 5), (0x10B, 2)):
        f[k] = v

    # 1. At 08_01.MES (F[0x115]=1, F[0x116]=0): must route to 16_01.MES Move -> 龙藏寺宅中庭, then 主角房间 (01.MES @092c)
    st08 = GameState(
        source="save_file", source_label="t23", mes_name="08_01.MES", flags=bytes(f),
        bg_name="H08.GP8", a6_name="H08_01.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 5, 10), has_inventory=True,
    )
    res08 = solver.solve(st08)
    assert res08.status_kind == "prereq_chain", (res08.status_kind, res08.summary)
    assert any("16_01.MES" in s.debug_info and "龙藏寺" in s.title and s.rects for s in res08.steps), [
        (s.title, s.debug_info, s.rects) for s in res08.steps
    ]
    assert any("01.MES @092c" in s.debug_info for s in res08.steps), [s.debug_info for s in res08.steps]
    assert "0xc4" not in " ".join(s.debug_info for s in res08.steps), "Must not suggest self-cycling F[0xc4]"

    # 2. Self-cycling flavor flag F[0xc4] must never appear in _find_reachable_unexplored_clues
    clues08 = solver._find_reachable_unexplored_clues(
        "08_01.MES", "", bytes(f), {"08_01.MES": []}, set(st08.items), pref_bg="H08.GP8", pref_a6="H08_01.A6"
    )
    assert not any("0xc4" in c.debug_info for c in clues08), [c.debug_info for c in clues08]

    # 3. 32_01.MES with F[0x125]=1, F[0x128]=1 (F[0x73]=0, no rope): must show clickable grab-rope step & progress alert
    f32 = bytearray(f)
    f32[0x73] = 0
    for k, v in ((0x116, 1), (0x11C, 1), (0x11E, 1), (0x11F, 1), (0x121, 1), (0x123, 1), (0x125, 1), (0x128, 1), (0x129, 1), (0x126, 7)):
        f32[k] = v
    st32 = GameState(
        source="save_file", source_label="t23_32", mes_name="32_01.MES", flags=bytes(f32),
        bg_name="H32.GP8", a6_name="H32_01B.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 5), has_inventory=True,
    )
    res32 = solver.solve(st32)
    assert any("绳子" in s.title and s.rects for s in res32.steps), [(s.title, s.rects) for s in res32.steps]
    assert any("宝玉" in a.guide_text and "绳子" in a.guide_text for a in res32.branch_alerts)

    # 4. 31_04.MES fresh (F[0x129]=0, F[0x126]=0): must NOT emit bogus self-room 30.MES -> 30.MES prereq chain
    f31 = bytearray(f32)
    f31[0x125] = 0
    f31[0x128] = 0
    f31[0x129] = 0
    f31[0x126] = 0
    st31 = GameState(
        source="save_file", source_label="t23_31", mes_name="31_04.MES", flags=bytes(f31),
        bg_name="H31.GP8", a6_name="H31_04.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 5), has_inventory=True,
    )
    res31 = solver.solve(st31)
    assert res31.status_kind == "in_scene" and "0/12" in res31.summary, (res31.status_kind, res31.summary)

    print("[PASS] Test 23 (Blocked Move writers, flavor filter, rope pickup clue & click counts): OK")


def test_cross_to_common_alerts_and_shadowed_item_pickups(solver: HintSolver) -> None:
    """Test 24: Cross-route alerts into Common Route (C05->05, C08->08_04) & shadowed item pickup guard (C24_01 F[0x1d5]==1)."""
    from state_reader import GameState

    # 1. C04_01 with F[0x164]=1, F[0x67]=1 -> C05.MES jumps to 05.MES (Common Route convergence!)
    f_c05 = bytearray(8192)
    f_c05[0xC1] = 2
    f_c05[0x164] = 1
    f_c05[0x67] = 1
    st_c04 = GameState(
        source="save_file", source_label="t24_c04", mes_name="C04_01.MES", flags=bytes(f_c05),
        vars_v=tuple([0] * 28), sysvars=tuple([0] * 64), items=(1, 2), has_inventory=True,
    )
    res_c04 = solver.solve(st_c04)
    assert any("跨线提示" in a.badge and "学校前" in a.title and "共通" in a.title for a in res_c04.branch_alerts), [
        (a.badge, a.title) for a in res_c04.branch_alerts
    ]

    # 2. C07_01 with F[0x177]=1, F[0x67]=1 -> C08.MES jumps to 08_04.MES (Common Route convergence!)
    f_c08 = bytearray(8192)
    f_c08[0xC1] = 2
    f_c08[0x177] = 1
    f_c08[0x67] = 1
    st_c07 = GameState(
        source="save_file", source_label="t24_c07", mes_name="C07_01.MES", flags=bytes(f_c08),
        vars_v=tuple([0] * 28), sysvars=tuple([0] * 64), items=(1, 2), has_inventory=True,
    )
    res_c07 = solver.solve(st_c07)
    assert any("跨线提示" in a.badge and "历史研究室" in a.title and "共通" in a.title for a in res_c07.branch_alerts), [
        (a.badge, a.title) for a in res_c07.branch_alerts
    ]

    # 3. C24_01 shadowed pickup guard: F[0x1d5]==1 shadows @7ffd -> must NOT claim Page 20 Document is obtainable now
    f_c24 = bytearray(8192)
    f_c24[0xC1] = 2
    f_c24[0x169] = 1
    f_c24[0x1D5] = 1
    assert not solver.is_item_pickup_active("C24_01.MES", 11, bytes(f_c24), {1, 2})
    f_c24[0x1D5] = 0
    assert solver.is_item_pickup_active("C24_01.MES", 11, bytes(f_c24), {1, 2})

    print("[PASS] Test 24 (Cross-route -> Common alerts C05/C08 & shadowed item pickup guard): OK")


def test_stage3c_in_scene_a6_swap_prereq(solver: HintSolver) -> None:
    """Test 25: Stage 3c resolves unmet A6-swap/story-jump rules inside reachable scenes (D05_01 -> D06 -> D22_04)."""
    from state_reader import GameState

    f = bytearray(8192)
    f[0xBF] = 1
    f[0x226] = 1
    f[0x227] = 1
    f[0x228] = 1  # Needs > 1 (i.e. >= 2) via entering D06/D07/D08/D09/D10
    f[0x229] = 4  # Already > 1
    f[0x254] = 1
    f[0x255] = 1
    f[0x256] = 1
    st = GameState(
        source="save_file", source_label="t25", mes_name="D05_01.MES", flags=bytes(f),
        bg_name="H05_2.GP8", a6_name="H05_02.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(1, 2, 3, 4, 5, 6, 9, 17), has_inventory=True,
    )
    res = solver.solve(st)
    assert res.status_kind == "prereq_chain", (res.status_kind, res.summary)
    assert any("D06.MES" in s.debug_info for s in res.steps), [s.debug_info for s in res.steps]
    assert any("D22_04.MES rule @200b" in s.debug_info for s in res.steps), [s.debug_info for s in res.steps]

    # Once F[0x228] == 2, must immediately guide to D22.MES (三角山山麓) -> D22_05.MES
    f[0x228] = 2
    st2 = GameState(
        source="save_file", source_label="t25_2", mes_name="D05_01.MES", flags=bytes(f),
        bg_name="H05_2.GP8", a6_name="H05_02.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(1, 2, 3, 4, 5, 6, 9, 17), has_inventory=True,
    )
    res2 = solver.solve(st2)
    assert res2.status_kind == "go_room" and "三角山" in res2.summary, (res2.status_kind, res2.summary)
    print("[PASS] Test 25 (Stage 3c unmet in-scene A6-swap/story-jump prereq D05_01 -> D06 -> D22_04): OK")


def test_cave_dungeon_names_a6_door_gating_and_directions(solver: HintSolver) -> None:
    """Test 26: Cave dungeon names (D_A*/D_B*/D_C*), A6-gated closed stone door (D_A12->D_A15), and turn-by-turn directions."""
    from state_reader import GameState

    f = bytearray(8192)
    for k in (0xBF, 0x22A, 0x22B, 0x22D, 0x22E, 0x22F, 0x230, 0x232, 0x257):
        f[k] = 1
    # Stone door F[0x248] == 0 (closed!): D_A15 must NOT be reachable yet
    st = GameState(
        source="save_file", source_label="t26", mes_name="D_A02_01.MES", flags=bytes(f),
        bg_name="0800.GP8", a6_name="0800.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(1, 2, 3, 4, 5, 6, 9, 17), has_inventory=True,
    )
    r_rooms, _ = solver._build_reachable_world("D_A02_01.MES", bytes(f))
    assert "D_A12.MES" in r_rooms
    assert "D_A15.MES" not in r_rooms, "Closed stone door D_A12->D_A15 must not be traversed when F[0x248]==0"

    res = solver.solve(st)
    assert "客厅" not in res.scene_label and "洞窟" in res.scene_label, res.scene_label
    assert res.status_kind == "go_room" and "深处大厅" in res.summary, (res.status_kind, res.summary)
    assert "前进 × 4 → 右转 → 前进 → 左转 → 前进" in res.steps[0].detail, res.steps[0].detail
    assert "神奈房间" not in res.steps[0].detail and "亚由美房间" not in res.steps[0].detail
    assert "石门" in res.steps[1].title, res.steps[1].title

    # Once F[0x248] == 1 (stone door opened via medal puzzle): D_A15 becomes reachable!
    f[0x248] = 1
    r_rooms_open, _ = solver._build_reachable_world("D_A02_01.MES", bytes(f))
    assert "D_A15.MES" in r_rooms_open, "D_A15 should open once F[0x248]==1"
    print("[PASS] Test 26 (Cave names, A6-gated closed stone door & turn-by-turn directions): OK")


def test_or_hotspot_constraints_and_cave_medal_puzzle(solver: HintSolver) -> None:
    """Test 27: extract_expr_constraints handles (V[13]==4 || V[13]==5) without losing V[8]/F[], and cave medal puzzle alert works."""
    from state_reader import GameState

    # 1. D_A12_01 @43ca must extract verb=0, hid=4, item=14, F[0x241]==1
    r = next(x for x in solver._get_scene_rules("D_A12_01.MES") if x.offset == 0x43CA)
    assert r.verb_id == 0 and r.hotspot_id == 4 and r.item_id == 14, (r.verb_id, r.hotspot_id, r.item_id)

    # 2. D_A08_01 @3c0a must extract verb=0, hid=4, item=15
    r8 = next(x for x in solver._get_scene_rules("D_A08_01.MES") if x.offset == 0x3C0A)
    assert r8.verb_id == 0 and r8.hotspot_id == 4 and r8.item_id == 15, (r8.verb_id, r8.hotspot_id, r8.item_id)

    # 3. D_A12_02 with both medals held (14, 15) must show live 洞窟石门机关 puzzle guide
    f = bytearray(8192)
    f[0xBF] = 1
    f[0x243] = 1
    f[0x245] = 1
    st = GameState(
        source="save_file", source_label="t27", mes_name="D_A12_02.MES", flags=bytes(f),
        vars_v=tuple([0] * 28), sysvars=tuple([0] * 64), items=(1, 14, 15), has_inventory=True,
    )
    res = solver.solve(st)
    assert any("石门机关" in a.badge and "白色奖章" in a.guide_text and "黑色奖章" in a.guide_text for a in res.branch_alerts), [
        (a.badge, a.title) for a in res.branch_alerts
    ]
    print("[PASS] Test 27 (OR-hotspot constraint extraction & cave double-medal puzzle guide): OK")


def test_picross_answers_and_hidden_gui_drawer(solver: HintSolver) -> None:
    """Test 28: Extract exact 12x12 Picross answers from CROSMAIN.MES & verify GUI drawer is hidden by default."""
    from state_reader import GameState

    ans = solver.get_picross_answers()
    assert ans is not None and len(ans) == 2
    left_g, right_g = ans
    assert len(left_g) == 12 and all(len(row) == 12 for row in left_g)
    assert len(right_g) == 12 and all(len(row) == 12 for row in right_g)
    # Right plate is vertical mirror of Left plate
    assert right_g == list(reversed(left_g))
    assert sum(sum(r) for r in left_g) == 54 and sum(sum(r) for r in right_g) == 54

    # Alert exists and does NOT directly print the grid
    f = bytearray(8192)
    st_cross = GameState(
        source="save_file", source_label="t28", mes_name="CROSS.MES", flags=bytes(f),
        bg_name="CROSS.GP8", a6_name="0850.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(16,), has_inventory=True,
    )
    res = solver.solve(st_cross)
    assert any("数织" in a.badge and "■" not in a.guide_text for a in res.branch_alerts), res.branch_alerts

    # GUI smoke: toggle button visible in CROSS.MES, answer box HIDDEN until clicked!
    root = tk.Tk()
    root.withdraw()
    app = YunoHintApp(root, poll_ms=60000)
    app.compact_var.set(False)
    app.spoiler_mode.set("guide")
    app.current_state = st_cross
    app.current_result = res
    app._render_result(force=True)
    root.update_idletasks()
    assert app.puzzle_frame.winfo_manager() == "pack", "Toggle frame should be shown in CROSS.MES"
    assert app.puzzle_answer_box.winfo_manager() == "", "Answer box MUST remain hidden by default!"
    app._toggle_puzzle_answer()
    root.update_idletasks()
    assert app.puzzle_answer_box.winfo_manager() == "pack", "Answer box should appear after clicking toggle"
    app._toggle_puzzle_answer()
    root.update_idletasks()
    assert app.puzzle_answer_box.winfo_manager() == "", "Answer box should hide again after second click"
    app._on_close()
    print("[PASS] Test 28 (12x12 Picross answers extraction & spoiler-protected hidden GUI drawer): OK")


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

    # Verify preview auto-hides when there is no clickable hotspot (cutscene), and shows when click rects exist
    f_cut = bytearray(4096)
    for k in (0x32, 0x33, 0x34, 0x37, 0x38):
        f_cut[k] = 1
    app.current_state = state_reader.GameState(
        "live_ram", "RAM", "C02_08.MES", bytes(f_cut), bg_name="ITEM.GP8", items=(9, 4, 1, 2, 6), has_inventory=True
    )
    app.current_result = solver.solve(app.current_state)
    app.selected_step_idx = 0
    app._render_result(force=True)
    root.update()
    assert app.preview_container.winfo_manager() == "", "Preview should hide when no click target exists"

    app.compact_var.set(False)
    app.spoiler_mode.set("guide")
    f_click = bytearray(f_cut)
    f_click[0x37] = 0
    app.current_state = state_reader.GameState(
        "live_ram", "RAM", "C02_08.MES", bytes(f_click), bg_name="0600AN.GP8", a6_name="0600.A6", items=(9, 4, 1, 2, 6), has_inventory=True
    )
    app.current_result = solver.solve(app.current_state)
    app.selected_step_idx = 0
    app._render_result(force=True)
    root.update()
    assert app.preview_container.winfo_manager() == "pack", "Preview should show when click target rects exist"
    app.compact_var.set(orig_compact)

    root.after(200, app._on_close)
    root.mainloop()
    print("[PASS] Test 6 (GUI smoke test): 384x216 PhotoImage + branch panel + auto-hide preview + mini mode OK")


def test_non01_hub_cosmetic_write_expansion_and_relaxed_active_guard(solver: HintSolver) -> None:
    """Test 29: Non-_01 hub (05.MES->05_04.MES) with cosmetic self-room write (F[0x119]=1) must still expand BFS; relaxed fallback must not hallucinate inactive variants like 01_01G.MES."""
    from state_reader import GameState

    f = bytearray(8192)
    for k in (
        0xB1, 0xB2, 0xB8, 0xB9, 0xBA, 0xBB, 0xBC, 0xBD, 0xC1, 0xC3, 0xC5, 0xC6,
        0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0, 0xD2, 0xD3, 0xD6, 0xD7, 0xD8, 0xD9,
        0xDA, 0xDB, 0xDC, 0xDD, 0xDE, 0xE3, 0xE4, 0xE7, 0xE8, 0xEB, 0xEC, 0xEE,
        0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xFA, 0xFC, 0xFD, 0xFF, 0x100, 0x102, 0x103,
        0x104, 0x105, 0x106, 0x107, 0x109, 0x10C, 0x10F, 0x110, 0x111, 0x112, 0x113,
        0x114, 0x115, 0x118, 0x12D,
    ):
        f[k] = 1
    f[0xB7] = 2
    f[0xC2] = 2
    f[0xD4] = 2
    # F[0x119] == 0: 05.MES @1025 writes cosmetic F[0x119]=1 and lands in navigable hub 05_04.MES
    r_rooms, _ = solver._build_reachable_world("07_01.MES", bytes(f))
    assert "04.MES" in r_rooms and "16.MES" in r_rooms, f"05_04.MES failed to expand BFS: {sorted(r_rooms.keys())}"

    st = GameState(
        source="save_file", source_label="t29_07", mes_name="07_01.MES", flags=bytes(f),
        bg_name="H07.GP8", a6_name="H07_01.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 13, 16, 3, 5), has_inventory=True,
    )
    res = solver.solve(st)
    assert res.status_kind == "go_room" and "自宅前" in res.summary, (res.status_kind, res.summary)
    assert all("01_01G.MES" not in s.scene_mes for s in res.steps)

    # After arriving at 04_01.MES (F[0x119]=1, F[0x11a]=1), must guide to 16_01.MES -> 01.MES @092c
    f[0x119] = 1
    f[0x11A] = 1
    st2 = GameState(
        source="save_file", source_label="t29_04", mes_name="04_01.MES", flags=bytes(f),
        bg_name="H04.GP8", a6_name="H04_01.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 13, 16, 3, 5), has_inventory=True,
    )
    res2 = solver.solve(st2)
    assert res2.status_kind == "prereq_chain" and any("16_01.MES" in s.scene_mes for s in res2.steps), (
        res2.status_kind, res2.summary, [s.scene_mes for s in res2.steps]
    )
    print("[PASS] Test 29 (Non-_01 hub cosmetic write BFS expansion & relaxed inactive variant guard): OK")


def test_two_hop_move_external_unlock_chain(solver: HintSolver) -> None:
    """Test 30: 2-hop Move external-unlock chain (05_05.MES F[0x14a]=1 -> 16_03.MES F[0x14b]=1 -> 29.MES)."""
    from state_reader import GameState

    f = bytearray(8192)
    for k in (
        0xBD, 0xC1, 0x143, 0x144, 0x145, 0x147, 0x148, 0x149,
    ):
        f[k] = 1

    # Step 1: 05_05.MES (F[0x14a]==0) -> Stage 3c catches 16_03 @16a2 needing F[0x14a]=1 written by 05_05 @13e2
    st1 = GameState(
        source="save_file", source_label="t30_1", mes_name="05_05.MES", flags=bytes(f),
        bg_name="H05_2.GP8", a6_name="H05_02.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 13, 16, 3, 5), has_inventory=True,
    )
    res1 = solver.solve(st1)
    assert res1.status_kind == "prereq_chain", (res1.status_kind, res1.summary)
    assert any("05_05.MES @13e2" in s.debug_info for s in res1.steps), [s.debug_info for s in res1.steps]

    # Step 2: 16_03.MES (F[0x14a]==1, F[0x14b]==0) -> Stage 3b guides Move -> 29.MES (@16a2 sets F[0x14b]=1)
    f[0x14A] = 1
    st2 = GameState(
        source="save_file", source_label="t30_2", mes_name="16_03.MES", flags=bytes(f),
        bg_name="H16.GP8", a6_name="H16_01.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 13, 16, 3, 5), has_inventory=True,
    )
    res2 = solver.solve(st2)
    assert res2.status_kind == "prereq_chain", (res2.status_kind, res2.summary)
    assert any("16_03.MES @16a2" in s.debug_info for s in res2.steps), [s.debug_info for s in res2.steps]

    # Step 3: 16_03.MES (F[0x14a]==1, F[0x14b]==1) -> Stage 2 guides directly to 29.MES
    f[0x14B] = 1
    st3 = GameState(
        source="save_file", source_label="t30_3", mes_name="16_03.MES", flags=bytes(f),
        bg_name="H16.GP8", a6_name="H16_01.A6", vars_v=tuple([0] * 28), sysvars=tuple([0] * 64),
        items=(9, 4, 1, 2, 6, 17, 13, 16, 3, 5), has_inventory=True,
    )
    res3 = solver.solve(st3)
    assert res3.status_kind == "go_room" and "29.MES" in res3.steps[0].debug_info, (res3.status_kind, res3.summary)
    print("[PASS] Test 30 (2-hop Move external-unlock chain 05_05 -> 16_03 -> 29.MES): OK")


def test_kanna_entry_and_hidden_jewel_alerts(solver: HintSolver) -> None:
    """Test 31: 10_05 Kanna route entry alert (when F[0xbd]==1!), Jewel #3/#4/#6/#7 alerts, and D_B12_02 disc warning."""
    from state_reader import GameState

    # 1. 10_05.MES with F[0xbd]==1, F[0xc0]==0 -> MUST show Kanna split alert instructing to use 学生手册!
    f10 = bytearray(8192)
    f10[0xBD] = 1
    f10[0xCC] = 1
    f10[0xCD] = 1
    f10[0x25C] = 1
    st10 = GameState("live_ram", "t31", "10_05.MES", bytes(f10), items=(4, 9), has_inventory=True)
    res10 = solver.solve(st10)
    assert any("神奈线" in a.title and "学生手册" in a.guide_text and "❌" in a.guide_text for a in res10.branch_alerts), res10.branch_alerts

    # Once F[0xc0]==1 -> flips to ✅ 已归还【学生手册】
    f10[0xC0] = 1
    st10_ok = GameState("live_ram", "t31", "10_05.MES", bytes(f10), items=(9,), has_inventory=True)
    res10_ok = solver.solve(st10_ok)
    assert any("神奈线" in a.title and "✅" in a.guide_text for a in res10_ok.branch_alerts), res10_ok.branch_alerts

    # 2. 01_01C.MES with F[0x0d]==0 -> Jewel #4 "不读文件" alert; disappears once F[0x0d]==1
    f01 = bytearray(8192)
    res01c = solver.solve(GameState("live_ram", "t31", "01_01C.MES", bytes(f01), items=(1,), has_inventory=True))
    assert any("不读文件" in a.guide_text and "宝玉" in a.title for a in res01c.branch_alerts), res01c.branch_alerts
    f01[0x0D] = 1
    res01c_got = solver.solve(GameState("live_ram", "t31", "01_01C.MES", bytes(f01), items=(1,), has_inventory=True))
    assert not any("不读文件" in a.guide_text for a in res01c_got.branch_alerts)

    # 3. D_B12_02.MES with F[0x0f]==0 and holding Stone Disc (7) -> BOTH Jewel #6 alert AND disc pitfall warning!
    fdb = bytearray(8192)
    fdb[0xBF] = 1
    res_db = solver.solve(GameState("live_ram", "t31", "D_B12_02.MES", bytes(fdb), items=(7, 14), has_inventory=True))
    assert any("结城线石门" in a.title and "宝玉" in a.title for a in res_db.branch_alerts), res_db.branch_alerts
    assert any("切勿在此使用【圆盘】" in a.title for a in res_db.branch_alerts), res_db.branch_alerts

    # 4. D_A12_02.MES with holding Stone Disc (7) -> hidden channel alert; D_A17_06 -> dead-end + disc reminder
    res_da = solver.solve(GameState("live_ram", "t31", "D_A12_02.MES", bytes(fdb), items=(7, 8), has_inventory=True))
    assert any("隐藏真结局" in a.title and "圆盘" in a.guide_text for a in res_da.branch_alerts), res_da.branch_alerts
    res_d17 = solver.solve(GameState("live_ram", "t31", "D_A17_06.MES", bytes(fdb), items=(8,), has_inventory=True))
    assert any("死局" in a.guide_text and "圆盘" in a.guide_text for a in res_d17.branch_alerts), res_d17.branch_alerts

    # 5. A34_01.MES (Jewel #3) & E05_01.MES (E<->F split) & F37_01.MES (Jewel #7)
    res_a34 = solver.solve(GameState("live_ram", "t31", "A34_01.MES", bytearray(8192), items=(20,), has_inventory=True))
    assert any("摆钟" in a.guide_text and "宝玉" in a.title for a in res_a34.branch_alerts), res_a34.branch_alerts
    fe = bytearray(8192); fe[0x283] = 1
    res_e05 = solver.solve(GameState("live_ram", "t31", "E05_01.MES", bytes(fe), items=(1,), has_inventory=True))
    assert any("香织线" in a.title and "海岸" in a.guide_text for a in res_e05.branch_alerts), res_e05.branch_alerts
    res_f37 = solver.solve(GameState("live_ram", "t31", "F37_01.MES", bytearray(8192), items=(2, 17), has_inventory=True))
    assert any("地下实验室" in a.title and "香织线【宝玉】" in a.guide_text for a in res_f37.branch_alerts), res_f37.branch_alerts

    print("[PASS] Test 31 (10_05 Kanna entry, Jewel #3/#4/#6/#7 alerts, D_B12_02 disc warning, E05_01 split): OK")


def test_inventory_gated_room_branch_and_stage25_door_unlock(solver: HintSolver) -> None:
    """Test 32: F03.MES C0[10]==9 (木刀) branch resolution suppresses false F03_01B event; Stage 2.5 solves door exits (F23_04 -> F15.MES)."""
    from state_reader import GameState

    f = bytearray(8192)
    for k in (
        0x270, 0x271, 0x275, 0x276, 0x278, 0x279, 0x27A, 0x27B, 0x27E, 0x27F,
        0x281, 0x282, 0x283, 0x284, 0x2AD, 0x2AE, 0x2AF, 0x2B1, 0x2B2, 0x2B3,
        0x2B4, 0x2C6, 0x302, 0x31D,
    ):
        f[k] = 1
    f[0x273] = 2

    # Holding Wooden Sword (9): F03.MES must resolve to F03_01.MES (idle), NOT F03_01B.MES!
    # And solver must guide F02_01 -> F23_04 (按门铃 + 开门把手 x2) -> F15.MES!
    st = GameState(
        source="live_ram", source_label="t32", mes_name="F02_01.MES", flags=bytes(f),
        bg_name="H02.GP8", a6_name="H02_01.A6", items=(9, 2, 17, 5, 16, 11, 3, 4), has_inventory=True,
    )
    res = solver.solve(st)
    assert all("F03_01B" not in s.scene_mes for s in res.steps), [s.scene_mes for s in res.steps]
    assert res.status_kind == "prereq_chain" and "神奈公寓走廊" in res.summary and "神奈房间" in res.summary, (res.status_kind, res.summary)
    assert any("门铃" in s.title for s in res.steps) and any("门把手" in s.title for s in res.steps), [s.title for s in res.steps]

    # Without Wooden Sword (9): F03.MES DOES resolve to F03_01B.MES!
    st_no_sword = GameState(
        source="live_ram", source_label="t32_ns", mes_name="F02_01.MES", flags=bytes(f),
        bg_name="H02.GP8", a6_name="H02_01.A6", items=(2, 17, 5), has_inventory=True,
    )
    res_ns = solver.solve(st_no_sword)
    assert res_ns.status_kind == "go_room" and any("F03_01B" in s.debug_info for s in res_ns.steps), [s.debug_info for s in res_ns.steps]
    print("[PASS] Test 32 (F03 C0[10]==9 inventory room branch & Stage 2.5 door-exit unlock F23_04 -> F15): OK")


def test_cross_route_bfs_isolation_and_move_edge_writes(solver: HintSolver) -> None:
    """Test 33: BFS must not leak E-route rooms past F18->E18_01; Stage 2b simulates Move-edge flag writes (F21_01->F25.MES F[0x2b7]=1 -> F25_05)."""
    from state_reader import GameState

    f = bytearray(8192)
    for k in (
        0x270, 0x271, 0x275, 0x276, 0x278, 0x279, 0x27A, 0x27B, 0x27E, 0x27F,
        0x281, 0x282, 0x283, 0x284, 0x286, 0x287, 0x288, 0x289, 0x28A, 0x28B,
        0x28C, 0x28D, 0x28E, 0x28F, 0x290, 0x291, 0x292, 0x293, 0x294, 0x295,
        0x296, 0x297, 0x298, 0x299, 0x29A, 0x29B, 0x29C, 0x29D, 0x29E, 0x29F,
        0x2A0, 0x2AD, 0x2AE, 0x2AF, 0x2B1, 0x2B2, 0x2B3, 0x2B4, 0x2B5, 0x2C6,
        0x302, 0x31D,
    ):
        f[k] = 1
    f[0x273] = 2

    rr, _ = solver._build_reachable_world("F14_01.MES", bytes(f))
    assert "E28.MES" not in rr and "E04.MES" not in rr, f"Leaked E-route rooms past F18->E18_01: {sorted(rr.keys())}"

    st = GameState(
        source="live_ram", source_label="t33", mes_name="F14_01.MES", flags=bytes(f),
        bg_name="H14_2.GP8", a6_name="H14_01.A6", items=(9, 2, 17, 5, 16, 11, 3, 4, 1), has_inventory=True,
    )
    res = solver.solve(st)
    by_rm = {s.scene_mes: s for s in res.steps}
    assert "F25.MES" in by_rm and "F18.MES" in by_rm and "E28.MES" not in by_rm, list(by_rm.keys())
    assert by_rm["F25.MES"].tag_kind == "exclusive" and "留在【香织线】" in by_rm["F25.MES"].tag
    assert by_rm["F18.MES"].tag_kind == "cross" and "切入【神奈线】" in by_rm["F18.MES"].tag
    print("[PASS] Test 33 (Cross-route BFS isolation & Stage 2b Move-edge flag writes F21_01->F25_05): OK")


def test_kaori_company_corridor_and_office_dead_end(solver: HintSolver) -> None:
    """Test 34: F26_01 guides 20-click deep door F37_01 (not F36_01 dead-end) + F36_01 dead-end alert."""
    from state_reader import GameState

    # 1. F26_01.MES before deep door opens (F[0x55]==0, V[16]==5): must guide 15 more clicks & NOT push F36_01!
    f26 = bytearray(8192)
    f26[0x2BD] = 1
    vv = [0] * 28
    vv[16] = 5
    st26_wait = GameState(
        "live_ram", "t34_1", "F26_01.MES", bytes(f26), bg_name="H26.GP8", a6_name="H26_01.A6",
        vars_v=tuple(vv), items=(9, 2, 5), has_inventory=True,
    )
    res_w = solver.solve(st26_wait)
    assert res_w.status_kind == "in_scene" and "5/20" in res_w.summary and "15" in res_w.summary, (res_w.status_kind, res_w.summary)
    assert all("F36_01" not in s.scene_mes for s in res_w.steps)
    assert any("双门分歧" in a.badge and a.jewel_recommended for a in res_w.branch_alerts), res_w.branch_alerts

    # 2. F26_01.MES once F[0x55]==1: must immediately guide Move -> F37_01.MES (公司地下实验室)!
    f26[0x55] = 1
    vv[16] = 20
    st26_open = GameState(
        "live_ram", "t34_2", "F26_01.MES", bytes(f26), bg_name="H26.GP8", a6_name="H26_01.A6",
        vars_v=tuple(vv), items=(9, 2, 5), has_inventory=True,
    )
    res_o = solver.solve(st26_open)
    assert res_o.status_kind == "in_scene" and any("F37_01.MES" in s.debug_info for s in res_o.steps), [s.debug_info for s in res_o.steps]
    assert any("公司地下实验室" in s.title for s in res_o.steps), [s.title for s in res_o.steps]

    # 3. F36_01.MES with F[0x6c]==1: must report finished dead-end & alert to Jewel-load out!
    f36 = bytearray(8192)
    f36[0x6C] = 1
    f36[0x2BE] = 1
    st36 = GameState("live_ram", "t34_3", "F36_01.MES", bytes(f36), items=(9, 2, 5), has_inventory=True)
    res36 = solver.solve(st36)
    assert res36.status_kind == "cutscene" and "密室支线结局" in res36.summary, (res36.status_kind, res36.summary)
    assert any("密室死路" in a.badge for a in res36.branch_alerts), res36.branch_alerts

    print("[PASS] Test 34 (F26_01 20-click deep door F37_01, room name fix & F36_01 dead-end guard): OK")


def test_finale_cros_in_and_a13_03_adms_escape(solver: HintSolver) -> None:
    """Test 35: CROS_IN.MES 22-symbol keypad progress & A_13_03.MES A.D.M.S. Jewel escape to True Ending."""
    from state_reader import GameState

    # 1. CROS_IN.MES with V[2]==8 entered
    vv = [0] * 28
    vv[2] = 8
    st_in = GameState("live_ram", "t35_1", "CROS_IN.MES", bytes(8192), vars_v=tuple(vv), items=(1,), has_inventory=True)
    res_in = solver.solve(st_in)
    assert res_in.status_kind == "in_scene" and "8/22" in res_in.summary, (res_in.status_kind, res_in.summary)
    assert any("下4" in s.detail for s in res_in.steps), res_in.steps
    assert any("王之名" in a.badge for a in res_in.branch_alerts), res_in.branch_alerts

    # 2. A_13_03.MES sealed stone chamber before True Ending -> must direct to A.D.M.S. map (NOT ceiling/floor!)
    f_end = bytearray(8192)
    f_end[0x350] = 1
    st_end = GameState("live_ram", "t35_2", "A_13_03.MES", bytes(f_end), items=(1,), has_inventory=True)
    res_end = solver.solve(st_end)
    assert res_end.status_kind == "in_scene" and "A.D.M.S." in res_end.summary, (res_end.status_kind, res_end.summary)
    assert all("天花板" not in s.title for s in res_end.steps), [s.title for s in res_end.steps]
    assert any("A.D.M.S." in a.title and "最前边" in a.guide_text for a in res_end.branch_alerts), res_end.branch_alerts

    print("[PASS] Test 35 (CROS_IN.MES 22-symbol keypad & A_13_03.MES A.D.M.S. meta-escape): OK")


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
    test_auto_exit_scenes_and_consumed_item_guards(solver)
    test_common_route_non01_hubs_and_22_chain(solver)
    test_loop_timer_and_stage4_fallback(solver)
    test_move_gate_dnf_and_no_false_exhausted(solver)
    test_blocked_move_writers_flavor_filter_and_click_counts(solver)
    test_cross_to_common_alerts_and_shadowed_item_pickups(solver)
    test_stage3c_in_scene_a6_swap_prereq(solver)
    test_cave_dungeon_names_a6_door_gating_and_directions(solver)
    test_or_hotspot_constraints_and_cave_medal_puzzle(solver)
    test_picross_answers_and_hidden_gui_drawer(solver)
    test_non01_hub_cosmetic_write_expansion_and_relaxed_active_guard(solver)
    test_two_hop_move_external_unlock_chain(solver)
    test_kanna_entry_and_hidden_jewel_alerts(solver)
    test_inventory_gated_room_branch_and_stage25_door_unlock(solver)
    test_cross_route_bfs_isolation_and_move_edge_writes(solver)
    test_kaori_company_corridor_and_office_dead_end(solver)
    test_finale_cros_in_and_a13_03_adms_escape(solver)
    test_real_saves_robustness(solver)
    test_state_reader()
    test_gui_smoke(solver, base_flags)
    print("\nALL 35 TESTS PASSED.")


if __name__ == "__main__":
    main()
