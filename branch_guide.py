"""Curated + dynamic route-branching, key-choice, and death-trap alert detector."""

from __future__ import annotations

from dataclasses import dataclass
import re
import struct
from typing import TYPE_CHECKING

import ai5_engine
from state_reader import GameState
import yuno_data

if TYPE_CHECKING:
    from hint_solver import HintSolver


@dataclass
class BranchAlert:
    kind: str  # "route_split" | "key_choice" | "ending_split" | "death_trap"
    badge: str
    title: str
    light_text: str
    guide_text: str
    debug_text: str
    jewel_recommended: bool = False


_ROOM_DISPATCHER_RE = re.compile(r"^(D_[ABC]|A_|[A-FPZ]?)(\d{2})\.MES$")


def _yn(ok: bool) -> str:
    return "✅" if ok else "❌"


def _active_room_branch(
    solver: "HintSolver", room_mes: str, flags: bytes
) -> ai5_engine.JzBlock | None:
    """Return the first matching top-level JZ branch in a room-dispatcher script (`X##.MES`)."""
    for blk in solver._get_room_chain(room_mes.upper()):
        val = blk.expr.eval_with(flags)
        if val is not None and val != 0:
            return blk
    return None


def _detect_curated_alerts(
    state: GameState, solver: "HintSolver | None" = None
) -> list[BranchAlert]:
    up = state.mes_name.upper()
    flags = state.flags
    held = set(state.items)
    has_inv = state.has_inventory or state.source == "live_ram" or len(state.items) > 0
    alerts: list[BranchAlert] = []

    # 0. Protagonist room desk drawer hidden Jewel #4 (01_01 / 01_01C)
    if up == "01_01C.MES" and flags[0x0D] == 0:
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="💎 隐藏宝玉选项",
                title="主角房间抽屉 · 宝玉获取关键选项",
                light_text="此处的阅读选项会影响能否发现藏在抽屉深处的宝玉，选择前请留意。",
                guide_text=(
                    "• ❌ 尚未拿到此处【宝玉】：出现选项时务必选第 2 项【不读文件】，把文件塞回抽屉时会在最深处摸到一颗【宝玉】！\n"
                    "• 若选「阅读文件」会直接跳过抽屉深处，本时间线将错过这颗宝玉。"
                ),
                debug_text=f"01_01C.MES: F[0x0d]={flags[0x0d]} (choose V[21]=2 不读文件 -> Jewel #4)",
                jewel_recommended=False,
            )
        )
    if up == "01_01.MES" and flags[0x0D] == 0 and flags[0xB7] == 0:
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="💎 隐藏宝玉提示",
                title="主角房间 · 书桌抽屉藏有【宝玉】",
                light_text="当前房间书桌抽屉中藏有容易错过的隐藏宝玉，调查书桌出现选项时请留意。",
                guide_text=(
                    "• ❌ 尚未拿到此处【宝玉】：先在房间随便调查累计 6 次以上，再连续调查【书桌】拉出抽屉；\n"
                    "• 出现说明书选项时务必选【不读文件】（第 2 项），即可在抽屉最深处摸到【宝玉】！"
                ),
                debug_text=f"01_01.MES: F[0x0d]={flags[0x0d]}, F[0xb7]={flags[0xb7]} -> 01_01C.MES Jewel #4",
                jewel_recommended=False,
            )
        )

    # 1. Common -> Kanna route split (10_05 / 10 / 10_01)
    # Note: F[0xbd] is already 1 when reaching 10_05.MES in normal daytime progression!
    if up == "10_05.MES" or (
        up in ("10.MES", "10_01.MES")
        and (flags[0xBD] == 0 or (flags[0xCC] == 1 and flags[0xCD] == 1 and flags[0x25C] == 0))
    ):
        has_kanna_flag = flags[0xC0] == 1
        has_handbook = (4 in held) if has_inv else True
        if has_kanna_flag:
            kanna_guide = (
                "• ✅ 已归还【学生手册】、满足【神奈线】切入条件：继续与神奈对话即可直接切入【神奈线】！"
            )
        elif has_handbook:
            kanna_guide = (
                "• ❌ 尚未归还【学生手册】：想进【神奈线】必须先从道具栏对神奈使用【学生手册】，再继续对话！\n"
                "• 若不还【学生手册】直接把对话点完，则会留在【共通 / 美月·绘里子线】并错过神奈线。"
            )
        else:
            kanna_guide = (
                "• ❌ 当前未持有【学生手册】：想进【神奈线】需先持有并对神奈使用【学生手册】，否则对话结束后会留在【共通 / 美月·绘里子线】。"
            )
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="学校屋顶 · 神奈线进线分歧节点",
                light_text="此处决定是否切入神奈线（与某个随身物品有关），建议先留一个宝玉存档。",
                guide_text=kanna_guide,
                debug_text=f"{up}: F[0xc0]={flags[0xc0]}, F[0x25c]={flags[0x25c]}, item4={4 in held} (use item4 then talk -> E10_02.MES)",
                jewel_recommended=True,
            )
        )

    # 2a. Study Ayumi split (35_02 / 35_01)
    if up in ("35_02.MES", "35_01.MES"):
        has_ayumi_flag = flags[0xC1] == 2
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="书房剧情 · 亚由美线分歧节点",
                light_text="当前处于亚由美线的关键分歧节点，建议保留宝玉存档。",
                guide_text=(
                    f"• {_yn(has_ayumi_flag)} {'此前已触发保健室（遇上澪）等前置事件，对话结束后将正式进入【亚由美线】' if has_ayumi_flag else '尚未触发保健室（遇上澪）前置事件，对话结束后将返回主角房间并留在【共通 / 美月·绘里子线】'}。"
                ),
                debug_text=f"{up}: F[0xc1]={flags[0xc1]} (2 -> C35_01.MES/C01.MES)",
                jewel_recommended=True,
            )
        )

    # 2b. Infirmary Mio event (09.MES)
    if up == "09.MES" and flags[0xBD] == 0:
        blk_09 = _active_room_branch(solver, "09.MES", flags) if solver is not None else None
        if solver is None or (
            blk_09 is not None and "C09_01.MES" in [j.upper() for j in blk_09.mes_jumps]
        ):
            alerts.append(
                BranchAlert(
                    kind="route_split",
                    badge="🔀 路线分歧",
                    title="保健室 · 亚由美线关键条件",
                    light_text="这里会触发决定后续路线走向的关键事件，建议留一个宝玉存档。",
                    guide_text=(
                        "• 在保健室遇上澪的事件，会让后续书房剧情锁向【亚由美线】；\n"
                        "• 若想保留进入【共通 / 美月·绘里子线】的分支，建议先在此放置宝玉存档。"
                    ),
                    debug_text=f"09.MES: sets F[0xc1]=2 -> C09_01.MES (F[0xc1] currently {flags[0xc1]})",
                    jewel_recommended=True,
                )
            )

    # 3. Study door -> A route (Isekai / True route entry)
    if up in ("33_01.MES", "A33.MES"):
        has_key = (20 in held) if has_inv else (flags[0x2C7] == 1 or flags[0x2C8] == 1)
        if has_key or flags[0x2C7] == 1 or flags[0x2C8] == 1:
            alerts.append(
                BranchAlert(
                    kind="route_split",
                    badge="🔀 路线分歧",
                    title="书房门 · 通往真结局前置路线",
                    light_text="此处可开启通往隐藏主线的入口，建议先保存宝玉。",
                    guide_text=(
                        f"• {_yn(has_key)} {'已持有' if has_key else '未持有'}【书房钥匙】：打开书房门将进入隐藏的【异世界入口 / 真结局前置线】；\n"
                        "• 若暂不进入，可返回客厅继续常规路线。"
                    ),
                    debug_text=f"{up}: item20={20 in held}, F[0x2c7]={flags[0x2c7]}, F[0x2c8]={flags[0x2c8]} -> A34_01.MES",
                    jewel_recommended=True,
                )
            )

    # 3b. Father's Study grandfather clock hidden Jewel #3 (A34_01 / A34_02)
    if up in ("A34_01.MES", "A34_02.MES") and flags[0x0C] == 0:
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="💎 隐藏宝玉提示",
                title="父亲的书房 · 摆钟内藏有【宝玉】",
                light_text="书房摆钟的钟盘数字其实是可以按下的机关，打开钟盖后按对顺序即可取出宝玉。",
                guide_text=(
                    "• ❌ 尚未拿到此处【宝玉】：打开摆钟玻璃盖露出钟盘按钮后，依次点按【6 点钟（正下方）】→【3 点钟（正右方）】即可弹出【宝玉】！（若按到其他数字会重置顺序）"
                ),
                debug_text=f"{up}: F[0x0c]={flags[0x0c]} -> A34_02.MES V21=4 hid=12(6点) -> hid=11(3点) Jewel #3",
                jewel_recommended=False,
            )
        )

    # 4. 09_05.MES infirmary crisis death trap
    if up == "09_05.MES":
        has_weapon = (8 in held or 9 in held) if has_inv else True
        inv_line = (
            f"• {_yn(has_weapon)} 背包当前{'已持有' if has_weapon else '未持有'}【铁剑 / 木刀】"
            if has_inv
            else "• 需在背包中持有【铁剑】或【木刀】"
        )
        alerts.append(
            BranchAlert(
                kind="death_trap",
                badge="💀 死局预警",
                title="保健室危机 · 必须使用武器防身",
                light_text="当前处于高危剧情节点，请务必使用防身道具，避免直接进入坏结局。",
                guide_text=(
                    f"{inv_line}\n"
                    "• 危机时必须从道具栏使用【铁剑】或【木刀】自保，否则会直接触发坏结局！"
                ),
                debug_text=f"09_05.MES: item8(铁剑)={8 in held}, item9(木刀)={9 in held} -> 09.MES vs B2END.MES",
                jewel_recommended=True,
            )
        )

    # 5. 32_04.MES Eriko cave quiz & death trap
    if up == "32_04.MES":
        safe_flag = flags[0x154] >= 4
        alerts.append(
            BranchAlert(
                kind="death_trap",
                badge="⚖️ 关键选项 & 💀 死局预警",
                title="土藏内 · 绘里子对话与信任度判定",
                light_text="此处对话选项与前置调查会影响生死结局，建议先留宝玉存档。",
                guide_text=(
                    f"• {_yn(safe_flag)} 此前对绘里子的信任度调查（当前 {flags[0x154]}/4）：若未满 4 点将直接触发坏结局；\n"
                    "• 接下来的对话选项（「正常的绅士」与「不太寻常」）会决定后续走向。"
                ),
                debug_text=f"32_04.MES: F[0x154]={flags[0x154]} (<4 -> B2END.MES)",
                jewel_recommended=True,
            )
        )

    # 6. 08_04I / B08I handbook choice & 31_01 key choice
    if up in ("08_04I.MES", "B08I.MES"):
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="⚖️ 关键选项",
                title="是否交出【学生手册】",
                light_text="此处的道具选择会影响角色关系与分支。",
                guide_text="• 「交出学生手册」与「不交出」会影响后续角色关系和分支走向。",
                debug_text=f"{up}: choice V[21]=1 vs V[21]=2",
            )
        )
    if up == "31_01.MES":
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="⚖️ 关键选项",
                title="土藏前 · 是否交出钥匙",
                light_text="此处的选项会决定道具去留。",
                guide_text="• 「交出钥匙」与「不交出」将决定这把钥匙的去留。",
                debug_text="31_01.MES: choice V[21]=1 vs V[21]=2",
            )
        )
    if up in ("30_05.MES", "31_04.MES", "32_01.MES", "D29_01.MES", "D30_02.MES", "D32_01.MES"):
        if flags[0x126] < 12 and (up not in ("32_01.MES", "D32_01.MES") or flags[0x123] == 1):
            has_medal = (3 in held) if has_inv else (flags[0x12B] == 1)
            has_rope = (10 in held) if has_inv else False
            rem = 12 - flags[0x126]
            if has_medal:
                medal_guide = "✅ 【银色奖章】：已取得，直接任意调查/移动凑满 12 次即可离开后院推进主线。"
            elif has_rope:
                need_moves = 1 if up in ("30_05.MES", "D30_02.MES") else (3 if up in ("32_01.MES", "D32_01.MES") else 2)
                if rem <= need_moves:
                    medal_guide = (
                        "⚠️ 已持有【绳子】，但剩余行动次数不足以去枯井使用！请用宝玉读回【土藏前】重置计数，"
                        "带绳子直奔【枯井】直接对井口使用【绳子】即可捞出【银色奖章】（无需重看井底）。"
                    )
                else:
                    medal_guide = (
                        "✅ 已持有【绳子】！直接前往【枯井】对井口使用【绳子】即可捞出【银色奖章】（无需重看井底）。"
                    )
            elif flags[0x125] == 1:
                medal_guide = (
                    "⚠️ 【银色奖章】：尚未取得（已确认井底需要绳子 → 先回【土藏内】拿取墙上【绳子】，"
                    "再读回【土藏前】宝玉，带绳子直奔【枯井】对井口使用！单趟 12 次行动不够跑完整个来回）。"
                )
            else:
                medal_guide = (
                    "❌ 【银色奖章】：尚未取得（单趟 12 次行动不够跑完来回，必须配合宝玉！建议："
                    "①先在【土藏前】留宝玉 → ②去【枯井】看井口 3 次进特写，再点【井底闪光处】2 次确认需要绳子 → "
                    "③回【土藏内】拿墙上【绳子】 → ④读回【土藏前】宝玉，带绳子直奔【枯井】对井口使用即可捞出）。"
                )
            alerts.append(
                BranchAlert(
                    kind="route_split",
                    badge="⏳ 限时探索",
                    title=f"龙藏寺后院 · 限时行动计数（剩余 {rem} 次）",
                    light_text=f"当前场景存在行动次数限制（已行动 {flags[0x126]}/12 次），到次数后会强制推进主线；若还有未拿道具建议先留宝玉。",
                    guide_text=(
                        f"• 累计调查/移动满 12 次将自动触发后续主线离开后院（当前 {flags[0x126]}/12，剩余 {rem} 次）；\n"
                        f"• {medal_guide}"
                    ),
                    debug_text=(
                        f"{up}: F[0x126]={flags[0x126]}/12, F[0x123]={flags[0x123]}, "
                        f"F[0x125]={flags[0x125]}, F[0x12b]={flags[0x12b]}, rope={has_rope}, medal={3 in held}"
                    ),
                    jewel_recommended=(not has_medal),
                )
            )

    # 7. C-route (Ayumi) choices & split into D-route (Mio) & endings
    if up == "C05.MES":
        blk_c05 = _active_room_branch(solver, "C05.MES", flags) if solver is not None else None
        if solver is None or (
            blk_c05 is not None
            and (
                blk_c05.expr.to_str() == "(F[0x171] == 1)"
                or "C27.MES" in [j.upper() for j in blk_c05.mes_jumps]
            )
        ):
            alerts.append(
                BranchAlert(
                    kind="key_choice",
                    badge="⚖️ 关键选项",
                    title="亚由美线 · 学校前行动选择",
                    light_text="此处选项会影响接下来的同行对象与路线进程。",
                    guide_text="• 选择「由我代替结城去」或「由我送澪回家」，将切往不同的人物互动分支。",
                    debug_text="C05.MES (F[0x171]==1): choice V[21]=1 vs V[21]=2",
                )
            )
    if up == "C25_02.MES":
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="⚖️ 关键选项",
                title="咖啡店 · 香烟线索推理选择",
                light_text="此处需要做出推理选择，建议先思考已知线索。",
                guide_text="• 需从「绘里子 / 龙藏寺 / 自己」中选择推理答案。",
                debug_text="C25_02.MES: 3-way choice",
            )
        )
    if up in ("C08.MES", "C08_01.MES") and flags[0x16D] == 1:
        blk_c08 = _active_room_branch(solver, "C08.MES", flags) if solver is not None else None
        if solver is None or (
            blk_c08 is not None and "D08_02.MES" in [j.upper() for j in blk_c08.mes_jumps]
        ):
            alerts.append(
                BranchAlert(
                    kind="route_split",
                    badge="🔀 路线分歧",
                    title="亚由美线 → 切入【澪线】",
                    light_text="此事件会从当前路线切换至澪线，建议留宝玉存档。",
                    guide_text="• 在历史研究室遇上澪后继续推进，将会从【亚由美线】切换至【澪线】。",
                    debug_text=f"{up}: F[0x16d]={flags[0x16d]} -> D08_02.MES",
                    jewel_recommended=True,
                )
            )
    if up == "C27_02.MES":
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="高台 · 亚由美线 → 切入【澪线】分歧",
                light_text="此处移动选择会决定是否切入另一条路线，建议先留宝玉存档。",
                guide_text=(
                    "• 选择前往【澪家门前】→ 将从【亚由美线】正式切入【澪线】；\n"
                    "• 选择前往【明云寺公园】→ 继续留在【亚由美线】推进。"
                ),
                debug_text="C27_02.MES: move 澪家门前 -> D12B.MES | move 明云寺公园 -> C28.MES",
                jewel_recommended=True,
            )
        )
    if up == "C24_04.MES":
        has_card = (2 in held or 17 in held) if has_inv else True
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="公司入口 · 女守卫潜入分歧",
                light_text="此处与女守卫的互动方式会决定是否继续留在亚由美线主线，建议留一个宝玉存档。",
                guide_text=(
                    f"• {_yn(has_card)} 先与女守卫对话一次后，再次进入对其使用【磁卡 / 蓝色卡片】→ 潜入公司大楼，继续推进【亚由美线】主线；\n"
                    "• 若不展示卡片而反复与她对话 4 次 → 之后在海岸会触发龙藏寺事件（将切出亚由美线，甚至可能触发坏结局）。"
                ),
                debug_text=(
                    f"C24_04.MES: F[0x1ad]={flags[0x1ad]}, F[0x1ae]={flags[0x1ae]}, "
                    f"card={2 in held or 17 in held} -> B16I(C26.MES) vs F[0x1b4]=1(C22_02.MES)"
                ),
                jewel_recommended=True,
            )
        )
    if up == "C02_09.MES":
        has_z75 = flags[0x75] == 1
        alerts.append(
            BranchAlert(
                kind="ending_split",
                badge="🏁 结局分歧",
                title="亚由美线终盘 · 结局分歧选项",
                light_text="即将面临亚由美线的结局选择，强烈建议在此使用宝玉存档。",
                guide_text=(
                    "• 选择「去找亚由美」将直接进入【亚由美线结局】；\n"
                    f"• 选择「继续原本路线」则会延续后面的主线流程（{'已开启真路线条件' if has_z75 else '常规后续'}）。"
                ),
                debug_text=f"C02_09.MES: F[0x75]={flags[0x75]} -> C3_END.MES vs C_END.MES",
                jewel_recommended=True,
            )
        )

    # 8. D-route (Mio) companion split, choices & ending
    if up in ("D22_06.MES", "D22_06B.MES", "D22_06C.MES"):
        has_mio_jewel = flags[0x0F] != 0
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧 & 💎 宝玉点",
                title="澪线核心分支 · 同行伙伴选择",
                light_text="这里是澪线最重要的分歧点，选择不同同伴会走向完全不同的分支与奖励，强烈建议先留宝玉。",
                guide_text=(
                    f"• 选择「带结城一起去」→ {_yn(has_mio_jewel)} 澪线【宝玉】专属分支（{'已拿到该宝玉' if has_mio_jewel else '拿到白/黑奖章后去石门特写，结城会按出【宝玉】！'}），但此线进不去隐藏真结局；\n"
                    "• 选择「带美月一起去」→ 唯一能用【圆盘】打开隐藏通道进入【澪线真结局】的分支（但带美月拿不到澪线宝玉）。"
                ),
                debug_text=f"{up}: 结城 -> D_B01.MES (Jewel#6 F[0x0f]={flags[0x0f]}) | 美月 -> D_A01.MES (-> D_C -> D3_END)",
                jewel_recommended=True,
            )
        )
    if up in ("D_B12_01.MES", "D_B12_02.MES") and flags[0x0F] == 0:
        has_any_medal = (14 in held or 15 in held) if has_inv else (flags[0x243] == 1 or flags[0x245] == 1)
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="💎 隐藏宝玉提示",
                title="结城线石门 · 澪线专属【宝玉】触发点",
                light_text="此处有结城同行分支专属的隐藏宝玉，别忘了在拿到奖章后查看石门特写。",
                guide_text=(
                    f"• {_yn(has_any_medal)} 背包持有【白色奖章】或【黑色奖章】任意一枚后，在石门前点击调查石门进入石门特写；\n"
                    "• 进入特写会立刻触发结城按下凹槽隐藏按钮的事件，直接获得澪线【宝玉】！（带美月进洞时没有此事件）"
                ),
                debug_text=f"{up}: F[0x0f]={flags[0x0f]}, F[0x243]={flags[0x243]}, F[0x245]={flags[0x245]} -> D_B12_02.MES Jewel #6",
                jewel_recommended=False,
            )
        )
    if up == "D_B12_02.MES" and has_inv and (7 in held) and flags[0x25A] == 0:
        alerts.append(
            BranchAlert(
                kind="death_trap",
                badge="⚠️ 道具防坑",
                title="结城线石门 · 切勿在此使用【圆盘】",
                light_text="手里的某个特殊圆盘道具不适合在结城同行时使用，建议留给另一位同伴。",
                guide_text=(
                    "• 在结城线石门使用【圆盘】会直接消耗掉它，却无法开启隐藏真结局通道！\n"
                    "• 【圆盘】请务必留到带美月进洞窟时的石门特写再使用。"
                ),
                debug_text="D_B12_02.MES: item7(圆盘) consumed without unlocking D_C15.MES",
                jewel_recommended=False,
            )
        )
    if up == "D_A12_02.MES" and has_inv and (7 in held) and flags[0x25A] == 0:
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 隐藏通道",
                title="美月线石门 · 使用【圆盘】开启隐藏真结局线",
                light_text="你已持有开启隐藏通道的特殊道具，可在此开启澪线隐藏深层分支。",
                guide_text=(
                    "• 对石门使用【圆盘】即可开启通往【澪线隐藏真结局】的新通道（【圆盘】会消耗，其他路线不需要它；【铁剑】不会被消耗）。"
                ),
                debug_text="D_A12_02.MES: use item7(圆盘) -> F[0x25a]=1 -> D_C15.MES",
                jewel_recommended=True,
            )
        )
    if up in ("D_A12_02.MES", "D_B12_02.MES") and flags[0x243] == 0 and flags[0x244] == 0 and (14 not in held):
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="⚖️ 关键选项",
                title="遗迹洞窟 · 是否拿取【白色奖章】",
                light_text="此选项决定是否取得关键纪念物品。",
                guide_text="• 可选择「拿取白色奖章」或「保持原状不动」。",
                debug_text=f"{up}: choice take white medal",
            )
        )
    if up in ("D_A08_01.MES", "D_A12_01.MES", "D_A12_02.MES", "D_B08_01.MES", "D_B12_01.MES", "D_B12_02.MES") and flags[0x248] == 0:
        w_ok = flags[0x244] == 1
        b_ok = flags[0x246] == 1
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🏛️ 洞窟石门机关",
                title="开启深处石门 · 双奖章镶嵌谜题",
                light_text="深处大厅与左岔路尽头各有一块铭牌，需将两枚奖章分别嵌到正确的凹槽中才能打开石门。",
                guide_text=(
                    f"• {_yn(w_ok)} 【白色奖章】→ 嵌入【深处大厅】的王冠铭牌"
                    f"（{'已就位' if w_ok else '先退回深处大厅，调查【王冠铭牌】放大后，对凹槽使用【白色奖章】'}）；\n"
                    f"• {_yn(b_ok)} 【黑色奖章】→ 嵌入【左岔路尽头 (铭牌石室)】的铭牌"
                    f"（{'已就位' if b_ok else '从深处大厅后退 4 步到第一岔路口 → 左转 → 前进，调查铭牌放大后使用【黑色奖章】'}）；\n"
                    "• 两枚全部就位后石门会自动打开，回到【深处大厅】向前即可进入石室拿【铁剑】！"
                ),
                debug_text=f"{up}: F[0x244](white@12)={flags[0x244]}, F[0x246](black@08)={flags[0x246]}, F[0x248](door)={flags[0x248]}",
                jewel_recommended=False,
            )
        )
    if up in ("CROSS.MES", "CROSMAIN.MES", "CROS_L.MES", "CROS_R.MES", "D_A16_01.MES", "D_C16_01.MES") and flags[0x258] == 0:
        l_ok = flags[0x332] == 1
        r_ok = flags[0x333] == 1
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🧩 数织石棺机关",
                title="地下石棺 · 12×12 数织谜题（左/右两块）",
                light_text="石棺盖上有左右两块 12×12 数织（绘图方块）石板，两块都按边缘数字涂对即可打开石棺；需要答案可点下方折叠按钮查看。",
                guide_text=(
                    f"• {_yn(l_ok)} 左侧石板：{'已完成' if l_ok else '未完成'}　|　"
                    f"{_yn(r_ok)} 右侧石板：{'已完成' if r_ok else '未完成'}\n"
                    "• 规则：每行/列数字表示连续按下的格数，多组数字间至少空 1 格；\n"
                    "• 答案默认隐藏防剧透，如需照抄点阵图可点击下方「查看数织答案」展开。"
                ),
                debug_text=f"{up}: F[0x332](L)={flags[0x332]}, F[0x333](R)={flags[0x333]}, F[0x258]={flags[0x258]}",
                jewel_recommended=False,
            )
        )
    if up in ("D_A17_06.MES", "D_A17_07.MES"):
        has_disc = (7 in held) if has_inv else False
        disc_tip = (
            "• ✅ 已持有【圆盘】（可在带美月进洞的石门特写用来开启隐藏真结局通道）。"
            if has_disc
            else "• 🎒 离开前记得先调查出口石门中央拾取【圆盘】（用于带美月进洞时开启隐藏真结局通道）！"
        )
        alerts.append(
            BranchAlert(
                kind="death_trap",
                badge="⚖️ 关键选项 & 💀 死局预警",
                title="澪线出口 · 离去选择与【圆盘】提醒",
                light_text="此选项涉及死局分歧，且离开前可留意出口石门上的隐藏物品，建议留宝玉。",
                guide_text=(
                    "• 选择「与澪一起离开」→ 点亮澪线通关标志（注：此处不掉宝玉，澪线宝玉在带结城进洞的石门特写）；\n"
                    "• 选择「让澪独自离开」→ 会直接进入死局！\n"
                    f"{disc_tip}"
                ),
                debug_text=f"{up}: together -> F[0x6a]=1 (22_01B.MES) | alone -> dead end | item7={has_disc}",
                jewel_recommended=True,
            )
        )
    if up == "D_C17_02.MES":
        alerts.append(
            BranchAlert(
                kind="ending_split",
                badge="🏁 结局分歧",
                title="澪线终盘 · 真结局分歧选项",
                light_text="即将面临澪线的结局选择，建议留一个宝玉存档。",
                guide_text="• 选择「去找澪」将进入【澪真结局】；\n• 选择「继续原本路线」则会回到常规后续流程。",
                debug_text="D_C17_02.MES: D3_END.MES vs 22_01B.MES",
                jewel_recommended=True,
            )
        )

    # 9. E-route (Kanna) <-> F-route (Kaori) split & ending
    if up in ("E02.MES", "E02_01.MES", "E04_01.MES", "E05_01.MES", "E16_01.MES", "E18.MES", "E21_01.MES") and flags[0x283] == 1 and flags[0x288] == 0:
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="神奈线 ↔ 香织线 核心分歧",
                light_text="当前地图上存在通往另一条女主路线的重要分支入口，强烈建议留宝玉存档！",
                guide_text=(
                    "• 此时移动去【海岸】会直接切入【香织线】（可取得关键道具【超念石】与 1 颗【宝玉】）；\n"
                    "• 不去海岸、改去【中央街】则会继续留在【神奈线】推进。"
                ),
                debug_text=f"{up}: F[0x283]=1, F[0x288]=0 -> 海岸(E18) jumps to F18_02.MES",
                jewel_recommended=True,
            )
        )
    if up == "E28_05.MES":
        has_stone = (18 in held) if has_inv else False
        alerts.append(
            BranchAlert(
                kind="ending_split",
                badge="🏁 结局分歧",
                title="神奈线终盘 · 【超念石】双结局分歧",
                light_text="此处根据是否持有关键矿石道具分为两个完全不同的结局分支，建议在此留宝玉。",
                guide_text=(
                    f"• {_yn(has_stone)} 【超念石】{'已持有' if has_stone else '未持有'}：对神奈使用【超念石】可救下她并进入【神奈真结局】；\n"
                    "• 若未持有超念石，依次调查「鼻子」与「脸/眼睛」则会继续当前线后续剧情。"
                ),
                debug_text=f"E28_05.MES: item18(超念石)={has_stone} -> E3_END.MES vs E28_05B.MES",
                jewel_recommended=True,
            )
        )

    # 10. F-route (Kaori) <-> E-route (Kanna) & Super-thought Stone choice
    if up == "F20_02.MES":
        has_blue = (17 in held) if has_inv else False
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 路线分歧",
                title="香织线 · 酒店房间分歧（【蓝色卡片】）",
                light_text="此处的选择与特定卡片道具会决定留在当前路线还是回到神奈线，建议留宝玉。",
                guide_text=(
                    f"• {_yn(has_blue)} 对香织使用道具【蓝色卡片】→ 继续推进【香织线】（【蓝色卡片】全游戏仅在此处有用、其他路线不再需要，可放心交出；进入后面的公司走廊后记得先放宝玉！）；\n"
                    "• 若不交卡片直接连续与香织对话 3 次 → 会退回【神奈线】！"
                ),
                debug_text=f"F20_02.MES: item17(蓝色卡片)={has_blue} -> F20_03.MES vs E21_01.MES",
                jewel_recommended=True,
            )
        )
    if up == "F26_01.MES":
        v16 = state.vars_v[16] if len(state.vars_v) > 16 else 0
        deep_open = flags[0x55] == 1
        rem20 = max(1, 20 - v16)
        deep_line = (
            "• ✅ 深处的门（公司地下实验室 · 正路）：已自动打开！直接点「移动」进入地下实验室拿【超念石】与香织线【宝玉】！"
            if deep_open
            else f"• ⏳ 深处的门（公司地下实验室 · 正路）：尚未开启（当前已互动 {v16}/20 次）！刷卡打不开它，在走廊任意调查/互动累计满 20 次（还差 {rem20} 次）就会自动打开 → 进去拿【超念石】与香织线【宝玉】！"
        )
        alerts.append(
            BranchAlert(
                kind="route_split",
                badge="🔀 双门分歧 & 💎 宝玉点",
                title="公司走廊 · 切勿误进死路门（强烈建议先放宝玉）",
                light_text="走廊有两扇门，其中一扇是无出口的支线死路，另一扇需要耐心等待时机才会打开；进门前强烈建议先留宝玉！",
                guide_text=(
                    f"{deep_line}\n"
                    "• 💀 近处的门（亚由美办公室 · 密室死路）：刷【磁卡】+ 按左侧按钮可进，但进去后没有出口（仅点亮一条支线结局，拿不到【超念石】和【宝玉】）！"
                ),
                debug_text=f"F26_01.MES: V[16]={v16}/20, F[0x55]={flags[0x55]} -> F37_01.MES vs F[0x52]={flags[0x52]} -> F36_01.MES",
                jewel_recommended=True,
            )
        )
    if up == "F36_01.MES":
        done_end = flags[0x2BE] == 1 or flags[0x6C] == 1
        alerts.append(
            BranchAlert(
                kind="death_trap",
                badge="💀 密室死路结局",
                title="亚由美办公室 · 无出口支线结局",
                light_text="此房间属于没有出口的支线死路，需要用宝玉地图或读档跳出。",
                guide_text=(
                    "• ✅ 此处香织线支线结局已触发完毕！本房间无出口（拿不到【超念石】和【宝玉】），请直接用 A.D.M.S. 地图读宝玉或读档离开。\n"
                    "• 想拿【超念石】与香织线【宝玉】：回到【公司走廊】累计任意互动 20 次，等深处的门自动打开后进入【公司地下实验室】！"
                    if done_end
                    else "• ⚠️ 本房间为香织线密室支线结局（无出口，也拿不到【超念石】和【宝玉】）；\n"
                    "• 想拿【超念石】与香织线【宝玉】，请回到【公司走廊】累计互动 20 次，等深处的门自动打开后进入【公司地下实验室】！"
                ),
                debug_text=f"F36_01.MES: F[0x6c]={flags[0x6c]}, F[0x2be]={flags[0x2be]} (dead end room)",
                jewel_recommended=False,
            )
        )
    if up in ("F37_01.MES", "F37_02.MES", "F37_03.MES"):
        has_f_jewel = flags[0x10] != 0
        jewel_line = (
            f"• {_yn(has_f_jewel)} 香织线【宝玉】（{'已取得' if has_f_jewel else '连续「调查」画面最右侧下方 2 次即可拿到，别漏拿！'}）；\n"
            if up == "F37_01.MES"
            else ""
        )
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="⚖️ 关键选项 & 💎 宝玉点",
                title="公司地下实验室 · 【超念石】去留关键抉择",
                light_text="当前处于极其重要的道具去留分歧点！强烈建议在此放置宝玉存档。",
                guide_text=(
                    f"{jewel_line}"
                    "• 用「调查/看」答应协助香织 → 会交出并失去【超念石】，继续推进【香织线】；\n"
                    "• 用「对话」找香织拒绝协助 → 可保留【超念石】离开（可带回神奈线等其他路线使用）！"
                ),
                debug_text=f"{up}: F[0x10]={flags[0x10]} | V[21]=1 -> F37_02B/03B (lose stone) | V[21]=2 -> F26_02 (keep stone)",
                jewel_recommended=True,
            )
        )

    # 11. Finale / True Route special puzzles (CROS_IN keypad & A_13_03 A.D.M.S. meta-escape)
    if up == "CROS_IN.MES":
        alerts.append(
            BranchAlert(
                kind="key_choice",
                badge="🔑 王之名机关",
                title="石门符号键盘 · 22 格对称密码",
                light_text="需在下方 2 排×6 列符号键盘输入 22 格古代文字密码（每行左右对称，输满自动验证）。",
                guide_text=(
                    "• 键盘编号：上排从左到右为【上1~上6】，下排从左到右为【下1~下6】；\n"
                    "• 第 1 行(4 格)：上1 → 上2 → 上2 → 上1\n"
                    "• 第 2 行(6 格)：上4 → 上3 → 上6 → 上6 → 上3 → 上4\n"
                    "• 第 3 行(12 格)：上2 → 上1 → 上3 → 上4 → 上2 → 下4 → 下4 → 上2 → 上4 → 上3 → 上1 → 上2"
                ),
                debug_text="CROS_IN.MES: 22-symbol palindrome keypad -> F[0x2d8]=1 -> A_13_02.MES",
                jewel_recommended=False,
            )
        )
    if up == "A_13_03.MES":
        alerts.append(
            BranchAlert(
                kind="ending_split",
                badge="🏁 终盘特殊机关",
                title="封闭石室 · 用【A.D.M.S. 地图】突破密室",
                light_text="本石室没有任何物理出口，试着跳出常规调查思维，打开你的【宝玉地图】看看地图最前边发生了什么变化！",
                guide_text=(
                    "• 石室里的墙壁、地板和两个小按钮都不会开门，这里没有任何物理出口；\n"
                    "• 直接打开【A.D.M.S. 地图】，留意地图最前边多出的一颗系统自动放置的宝玉，点击「读取/跳转」即可进入最终真结局！"
                ),
                debug_text="A_13_03.MES: A_13.MES placed Jewel pointing to END.MES on A.D.M.S. map",
                jewel_recommended=False,
            )
        )

    return alerts


def _extract_choice_options(buf: bytes, first_choice_off: int) -> list[str]:
    pre = buf[max(0, first_choice_off - 240) : first_choice_off].decode("cp932", errors="ignore")
    opts = re.findall(r"\u3000([\u3000-\u9fff「」『』A-Za-z0-9・ー]{2,20})", pre)
    if opts:
        return [o.strip() for o in opts[-4:]]
    lines = re.findall(r"[\u3000-\u9fff「」『』？！。、・ー～…]{2,}", pre)
    return [l.strip() for l in lines[-3:]]


def _detect_dynamic_alerts(solver: "HintSolver", state: GameState) -> list[BranchAlert]:
    up = state.mes_name.upper()
    if not up or not solver.vmes.has(up):
        return []
    alerts: list[BranchAlert] = []
    buf = solver.vmes.read_decompressed(up)

    # 1. Dynamic standalone choice menu detector (V[21]==1 vs V[21]==2 without V[13])
    # For room-dispatcher scripts (X##.MES), strictly scope scanning to the currently active branch!
    if _ROOM_DISPATCHER_RE.match(up):
        active_blk = _active_room_branch(solver, up, state.flags)
        scan_start, scan_end = (active_blk.offset, active_blk.target) if active_blk else (0, 0)
    else:
        scan_start, scan_end = 0, len(buf)
    if scan_end > scan_start and "見る・調べる".encode("cp932") not in buf[scan_start:scan_end]:
        p1 = buf.find(b"\x0b\x80\x15\x01\xef\xff", scan_start, scan_end)
        p2 = buf.find(b"\x0b\x80\x15\x02\xef\xff", scan_start, scan_end)
        if p1 != -1 and p2 != -1 and p1 + 10 <= scan_end and p2 + 10 <= scan_end:
            tgt1 = struct.unpack_from("<I", buf, p1 + 6)[0]
            tgt2 = struct.unpack_from("<I", buf, p2 + 6)[0]
            if p1 + 10 < tgt1 <= scan_end and p2 + 10 < tgt2 <= scan_end:
                s1 = buf[p1 + 10 : tgt1]
                s2 = buf[p2 + 10 : tgt2]
                j1, _, _, _ = ai5_engine.scan_refs(s1)
                j2, _, _, _ = ai5_engine.scan_refs(s2)
                w1 = {(f, v) for f, v in ai5_engine.scan_flag_writes(s1) if f >= 0x80 and f not in (0x1FF, 0x2FF)}
                w2 = {(f, v) for f, v in ai5_engine.scan_flag_writes(s2) if f >= 0x80 and f not in (0x1FF, 0x2FF)}
                j1_clean = [j for j in j1 if j not in ("MAP.MES", "MENU.MES")]
                j2_clean = [j for j in j2 if j not in ("MAP.MES", "MENU.MES")]
                if (j1_clean != j2_clean or w1 != w2) and (j1_clean or j2_clean or w1 or w2):
                    opts = _extract_choice_options(buf, p1)
                    opt_desc = " / ".join(opts) if opts else "选项 1 / 选项 2"
                    has_end = any("END" in j for j in j1_clean + j2_clean)
                    alerts.append(
                        BranchAlert(
                            kind="ending_split" if has_end else "key_choice",
                            badge="🏁 结局分歧" if has_end else "⚖️ 分支选项",
                            title="当前场景存在影响走向的选项",
                            light_text="当前场景的对话选项会影响剧情分支。",
                            guide_text=f"• 选项：{opt_desc}\n• 不同选择会触发不同的后续剧情发展。",
                            debug_text=f"{up}: opt1 jumps={j1_clean} flags={sorted(w1)} | opt2 jumps={j2_clean} flags={sorted(w2)}",
                            jewel_recommended=has_end or bool(j1_clean and j2_clean),
                        )
                    )

    # 2. Dynamic cross-route Move destination detector (ONLY rooms actually reachable from current scene!)
    prefix, _, _ = yuno_data.parse_script_identity(up)
    if solver._is_hub_scene(up, state.flags) and re.match(r"^[A-FPZ]?$", prefix):
        reachable_rooms, _ = solver._build_reachable_world(up, state.flags)
        cross_rooms: list[tuple[str, str, str, list[str]]] = []
        for rname, nav_path in reachable_rooms.items():
            for blk in solver._get_room_chain(rname):
                val = blk.expr.eval_with(state.flags)
                if val is not None and val != 0:
                    if blk.expr.to_str() == "(F[0x0] == 0)":
                        break
                    for dst in blk.mes_jumps:
                        dup = dst.upper()
                        if (
                            dup in ("MAP.MES", "MENU.MES", "FLAGINI.MES", "KANJI.MES")
                            or re.match(r"^[A-Z]?\d+(?:_\d+)?I(?:_\d+)?\.MES$", dup)
                        ):
                            continue
                        dst_prefix, dst_rnum, _ = yuno_data.parse_script_identity(dup)
                        is_end = "END" in dup
                        if is_end or (dst_rnum and dst_prefix != prefix):
                            if not is_end and solver.vmes.has(dup) and not re.match(r"^(?:D_[ABC]|A_|[A-FPZ]?)\d{2}\.MES$", dup):
                                t_jumps, _, _, _ = ai5_engine.scan_refs(
                                    solver.vmes.read_decompressed(dup)
                                )
                                t_prefs = {
                                    yuno_data.parse_script_identity(tj)[0]
                                    for tj in t_jumps
                                    if yuno_data.parse_script_identity(tj)[1]
                                }
                                if prefix in t_prefs and dst_prefix not in t_prefs:
                                    continue
                            cross_rooms.append((rname, dup, dst_prefix, nav_path))
                    break
        if cross_rooms:
            cross_rooms.sort(key=lambda x: len(x[3]))
            rname, dup, dp, _ = cross_rooms[0]
            _, _, r_cn = yuno_data.parse_script_identity(rname)
            r_short = r_cn.split(" · ")[-1]
            target_route_cn = (
                "结局分支"
                if "END" in dup
                else yuno_data.ROUTE_NAMES.get(dp, f"{dp}线" if dp else "共通线")
            )
            alerts.append(
                BranchAlert(
                    kind="route_split",
                    badge="🔀 跨线提示",
                    title=f"可移动分歧：前往【{r_short}】将切入【{target_route_cn}】",
                    light_text="当前可移动范围内存在通往其他路线或结局的地点入口，前往前建议留宝玉。",
                    guide_text=f"• 当前状态下移动前往【{r_cn}】，会自动触发进入【{target_route_cn}】。",
                    debug_text=f"Dynamic reachable cross-route: {rname} -> {dup}",
                    jewel_recommended=True,
                )
            )

    return alerts


def detect_item_pickup_alerts(
    solver: "HintSolver",
    state: GameState,
    existing_alerts: list[BranchAlert],
) -> list[BranchAlert]:
    """Emit proactive alerts when an unheld item is actively obtainable now (in scene or reachable rooms)."""
    if not state.mes_name or state.source == "none":
        return []
    has_inv = state.has_inventory or state.source == "live_ram" or len(state.items) > 0
    if not has_inv:
        return []

    up = state.mes_name.upper()
    held = set(state.items)
    in_current, in_reachable = solver.find_obtainable_items_now(up, state.flags, held)
    existing_titles = " ".join(a.title for a in existing_alerts)

    alerts: list[BranchAlert] = []
    cur_filtered = [
        (iid, sc)
        for iid, sc in in_current
        if yuno_data.ITEM_NAMES.get(iid, "") not in existing_titles
    ]
    if cur_filtered:
        names = "、".join(yuno_data.ITEM_NAMES.get(iid, f"道具#{iid}") for iid, _ in cur_filtered)
        guide_lines = [
            f"• 【{yuno_data.ITEM_NAMES.get(iid, f'道具#{iid}')}】尚未持有且当前场景即可取得，离开前请留意别漏拿！"
            for iid, _ in cur_filtered
        ]
        alerts.append(
            BranchAlert(
                kind="item_pickup",
                badge="🎒 本场景可拿道具",
                title=f"当前场景可获取【{names}】（尚未持有）",
                light_text="当前场景内有尚未持有的可获取道具，离开前请留意调查/互动，避免漏掉。",
                guide_text="\n".join(guide_lines),
                debug_text=f"In-scene active pickups in {up}: {[(iid, yuno_data.ITEM_NAMES.get(iid)) for iid, _ in cur_filtered]}",
                jewel_recommended=False,
            )
        )

    reach_filtered = [
        (iid, sc, nav)
        for iid, sc, nav in in_reachable
        if yuno_data.ITEM_NAMES.get(iid, "") not in existing_titles
    ]
    if reach_filtered:
        names = "、".join(
            yuno_data.ITEM_NAMES.get(iid, f"道具#{iid}") for iid, _, _ in reach_filtered
        )
        guide_lines = []
        for iid, sc, nav in reach_filtered:
            iname = yuno_data.ITEM_NAMES.get(iid, f"道具#{iid}")
            _, _, r_cn = yuno_data.parse_script_identity(sc)
            room_short = r_cn.split(" · ")[-1]
            hop_names = [
                yuno_data.parse_script_identity(rm)[2].split(" · ")[-1] for rm in nav
            ]
            route_str = " → ".join(hop_names)
            guide_lines.append(
                f"• 【{iname}】→ 前往【{room_short}】（路线：{route_str}），推进时间线前可顺路拿取"
            )
        alerts.append(
            BranchAlert(
                kind="item_pickup",
                badge="🎒 防漏拿提醒",
                title=f"当前地图可先去拿【{names}】（尚未持有）",
                light_text="当前可移动范围内有尚未持有的道具可以顺路拿取，推进主线前建议先去拿，避免错过。",
                guide_text="\n".join(guide_lines),
                debug_text=f"Reachable pickups: {[(iid, sc, nav) for iid, sc, nav in reach_filtered]}",
                jewel_recommended=False,
            )
        )

    return alerts


def detect_branch_alerts(solver: "HintSolver", state: GameState) -> list[BranchAlert]:
    """Return curated or dynamic route-branch / key-choice alerts plus proactive item-pickup alerts."""
    if not state.mes_name or state.source == "none":
        return []
    curated = _detect_curated_alerts(state, solver)
    base = curated if curated else _detect_dynamic_alerts(solver, state)
    item_alerts = detect_item_pickup_alerts(solver, state, base)
    return base + item_alerts
