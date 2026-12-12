"""Static Chinese localization mappings and helpers for YU-NO."""

from __future__ import annotations
import re

ROUTE_NAMES: dict[str, str] = {
    "": "共通 / 美月·绘里子线",
    "P": "序章",
    "A": "异世界入口 / 真结局前置线",
    "B": "共通 / 支线",
    "C": "亚由美线",
    "D": "澪线",
    "E": "神奈线",
    "F": "香织线",
    "Z": "异世界篇",
}

ROOM_NAMES: dict[str, str] = {
    "00": "未知空间",
    "01": "主角房间",
    "02": "客厅",
    "03": "亚由美房间",
    "04": "自宅前",
    "05": "学校前",
    "06": "学校1楼大厅",
    "07": "学校2楼走廊",
    "08": "历史研究室",
    "09": "保健室 (医务室)",
    "10": "学校屋顶",
    "11": "学校屋顶 (夜)",
    "12": "澪家门前",
    "13": "澪的房间",
    "14": "神奈公寓前",
    "15": "神奈房间",
    "16": "通往学校的坡道",
    "17": "龙藏寺宅客厅",
    "18": "海岸 (剑之岬)",
    "19": "城市酒店前",
    "20": "城市酒店房间",
    "21": "中央街 (中心街)",
    "22": "三角山山麓 (神社)",
    "23": "神奈公寓走廊",
    "24": "ジオ・テクニクス前",
    "25": "咖啡店",
    "26": "ジオ・テクニクス走廊",
    "27": "高台",
    "28": "明云寺公园",
    "29": "龙藏寺宅中庭",
    "30": "枯井",
    "31": "土藏前",
    "32": "土藏内",
    "33": "书房门前",
    "34": "书房 (真结局线)",
    "35": "书房",
    "36": "亚由美办公室",
    "37": "剑之岬洞窟",
    "50": "异世界 · 边境 / 村落",
    "51": "异世界 · 边境地带",
    "52": "异世界 · 草原 / 休息处",
    "53": "异世界 · 自宅前",
    "54": "异世界 · 自宅内",
    "55": "异世界 · 卧室",
    "56": "异世界 · 沙漠 (昼)",
    "58": "异世界 · 沙漠 (夜)",
    "59": "异世界 · 圣域入口",
    "60": "异世界 · 神殿 / 设施",
    "61": "异世界 · 走廊",
    "64": "异世界 · 通道",
    "67": "异世界 · 大厅",
    "68": "异世界 · 帝都",
    "71": "异世界 · 地下入口",
    "72": "异世界 · 地下留置场",
    "73": "异世界 · 庭园",
    "74": "异世界 · 深处",
    "75": "异世界 · 祭坛",
    "77": "异世界 · 结局空间",
}

ITEM_NAMES: dict[int, str] = {
    1: "父亲的信",
    2: "磁卡",
    3: "银色奖章",
    4: "学生手册",
    5: "金色钥匙",
    6: "澪的记事本",
    7: "圆盘",
    8: "铁剑",
    9: "木刀",
    10: "绳子",
    11: "第20页文件",
    12: "机密文件",
    13: "丰富的密会照片",
    14: "白色奖章",
    15: "黑色奖章",
    16: "掌上电脑",
    17: "蓝色卡片",
    18: "超念石",
    20: "书房钥匙",
}

ITEM_JP_TO_ID: dict[str, int] = {
    "親父の手紙": 1,
    "磁気カード": 2,
    "銀のメダル": 3,
    "神奈の学生手帳": 4,
    "金色のカギ": 5,
    "澪のメモ帳": 6,
    "石の円盤": 7,
    "鉄の剣": 8,
    "木刀": 9,
    "ロープ": 10,
    "２０ページ目の書類": 11,
    "機密書類": 12,
    "豊富の密会写真": 13,
    "白いメダル": 14,
    "黒いメダル": 15,
    "ハンディコンピュータ": 16,
    "ブルーカード": 17,
    "超念石": 18,
    "書斎の鍵": 20,
    "書斎のカギ": 20,
}

ITEM_SOURCES: dict[int, dict] = {
    1: {
        "routes": {
            "": (("01_01.MES",), "主角房间"),
            "E": (("E02.MES",), "客厅"),
            "F": (("F02.MES",), "客厅"),
        },
        "consumable": False,
        "route_summary": "序盘 / 客厅",
    },
    2: {
        "routes": {
            "C": (("C28_02.MES",), "明云寺公园"),
            "F": (("F26.MES",), "ジオ・テクニクス走廊"),
        },
        "consumable": True,
        "route_summary": "亚由美线(明云寺公园) / 香织线(公司走廊)",
    },
    3: {
        "routes": {
            "": (("30_01.MES", "30I.MES"), "枯井 (需绳子)"),
            "D": (("D30_02.MES",), "枯井 (需绳子)"),
        },
        "consumable": False,
        "route_summary": "共通线 / 澪线 · 枯井",
    },
    4: {
        "routes": {
            "": (("05_02.MES",), "学校前"),
            "E": (("E21.MES",), "中央街"),
            "F": (("F21.MES",), "中央街"),
        },
        "consumable": True,
        "route_summary": "共通线(学校前) / 神奈·香织线(中央街)",
    },
    5: {
        "routes": {
            "": (("31_01.MES",), "土藏前"),
        },
        "consumable": True,
        "route_summary": "共通 / 美月·绘里子线 · 土藏前",
    },
    6: {
        "routes": {
            "D": (("D22_02.MES",), "三角山山麓 (神社)"),
        },
        "consumable": False,
        "route_summary": "澪线 · 三角山山麓",
    },
    7: {
        "routes": {
            "D": (("D_A17_06.MES", "D_A17_07.MES"), "龙藏寺宅客厅"),
        },
        "consumable": True,
        "route_summary": "澪线(美月同行终盘) · 龙藏寺宅客厅",
        "later_only_routes": ("D",),
    },
    8: {
        "routes": {
            "D": (
                ("D_A15_01.MES", "D_A15_02.MES", "D_B15_01.MES", "D_B15_02.MES", "D_C15_01.MES"),
                "神奈房间",
            ),
        },
        "consumable": False,
        "route_summary": "澪线 · 神奈房间",
    },
    9: {
        "routes": {
            "": (("03_01B.MES",), "亚由美房间"),
            "D": (("D03_01B.MES", "D03_01C.MES"), "亚由美房间"),
            "E": (("E03_01B.MES",), "亚由美房间"),
            "F": (("F03_01B.MES",), "亚由美房间"),
        },
        "consumable": False,
        "route_summary": "共通/澪/神奈/香织线 · 亚由美房间",
    },
    10: {
        "routes": {
            "": (("32_01.MES", "32_04.MES"), "土藏内"),
            "D": (("D32_01.MES",), "土藏内"),
        },
        "consumable": True,
        "route_summary": "共通线 / 澪线 · 土藏内",
    },
    11: {
        "routes": {
            "": (("24_02.MES",), "ジオ・テクニクス前"),
            "C": (("C24_01.MES",), "ジオ・テクニクス前"),
            "D": (("D24_01.MES",), "ジオ・テクニクス前"),
            "E": (("E24_01.MES",), "ジオ・テクニクス前"),
            "F": (("F24_01.MES",), "ジオ・テクニクス前"),
        },
        "consumable": True,
        "route_summary": "各路线 · ジオ・テクニクス前",
    },
    12: {
        "routes": {
            "C": (("C36_05.MES",), "亚由美办公室"),
        },
        "consumable": True,
        "route_summary": "亚由美线 · 亚由美办公室",
    },
    13: {
        "routes": {
            "C": (("C20_02.MES",), "城市酒店房间"),
        },
        "consumable": False,
        "route_summary": "亚由美线 · 城市酒店房间",
        "later_after": ("C02_05.MES",),
    },
    14: {
        "routes": {
            "D": (
                ("D_A08_01.MES", "D_A12_01.MES", "D_A12_02.MES", "D_B08_01.MES", "D_B12_01.MES", "D_B12_02.MES"),
                "澪家门前 / 历史研究室",
            ),
        },
        "consumable": True,
        "route_summary": "澪线 · 澪家门前 / 历史研究室",
    },
    15: {
        "routes": {
            "D": (
                ("D_A08_01.MES", "D_A12_01.MES", "D_A12_02.MES", "D_B08_01.MES", "D_B12_01.MES", "D_B12_02.MES"),
                "澪家门前 / 历史研究室",
            ),
        },
        "consumable": True,
        "route_summary": "澪线 · 澪家门前 / 历史研究室",
    },
    16: {
        "routes": {
            "D": (("D_A16_02.MES", "D_C16_02.MES"), "通往学校的坡道"),
        },
        "consumable": False,
        "route_summary": "澪线(美月同行) · 通往学校的坡道",
    },
    17: {
        "routes": {
            "C": (("C_END.MES",), "亚由美线结局"),
        },
        "consumable": True,
        "route_summary": "亚由美线结局",
        "later_only_routes": ("C",),
    },
    18: {
        "routes": {
            "F": (("F37_02.MES", "F37_03.MES"), "剑之岬洞窟"),
        },
        "consumable": True,
        "route_summary": "香织线 · 剑之岬洞窟",
        "later_only_routes": ("F",),
    },
    20: {
        "routes": {
            "E": (("E28_05.MES",), "明云寺公园 (终盘)"),
            "F": (("F28_05.MES",), "明云寺公园 (终盘)"),
        },
        "consumable": False,
        "route_summary": "神奈线 / 香织线终盘 · 明云寺公园",
        "later_only_routes": ("E", "F"),
    },
}

VERB_NAMES: dict[int, str] = {
    0: "使用道具",
    1: "调查/看",
    2: "对话",
    3: "调查/互动",
    4: "触摸/按",
    5: "打开/进入",
    6: "互动",
    8: "观察",
    14: "移动",
}

JP_OBJECT_TRANSLATIONS: dict[str, str] = {
    "電灯": "电灯",
    "間接照明": "间接照明灯",
    "照明": "照明灯",
    "カーテン": "窗帘",
    "植木": "盆栽",
    "観葉植物": "观叶植物",
    "ビデオテープ": "录像带",
    "写真": "照片",
    "ワイドテレビ": "宽屏电视",
    "ソファ": "沙发",
    "クッション": "抱枕",
    "イス": "椅子",
    "グラス": "玻璃杯",
    "冷蔵庫": "冰箱",
    "カレンダー": "日历",
    "装飾品": "装饰品",
    "階段": "楼梯",
    "電話機": "电话机",
    "カウンター": "吧台",
    "食器棚": "餐具柜",
    "灰皿": "烟灰缸",
    "オブジェ": "雕塑摆件",
    "壁画": "壁画",
    "天窓": "天窗",
    "掲示板": "公告栏",
    "女の子": "女学生",
    "女の子たち": "女学生",
    "男子学生": "男学生",
    "女学生": "女学生",
    "学生": "学生",
    "茂み": "灌木丛",
    "ゴミ箱": "垃圾桶",
    "ベンチ": "长椅",
    "噴水": "喷水池",
    "空": "夜空 / 天空",
    "マンション": "公寓楼",
    "民家": "民宅",
    "木々": "树木",
    "そこ": "该区域",
    "そんな所": "空地 / 其他位置",
    "んな所": "空地 / 其他位置",
    "ノブ": "门把手",
    "ドアノブ": "门把手",
    "コップ": "杯子",
    "スタンド": "台灯",
    "本": "书",
    "ボード": "白板 / 黑板",
    "時計": "时钟",
    "椅子": "椅子",
    "テーブル": "桌子",
    "蛍光灯": "日光灯",
    "通風口": "通风口",
    "スプリンクラー": "喷淋头",
    "ロッカー": "储物柜",
    "扉": "门",
    "壁": "墙壁",
    "床": "地板",
    "天井": "天花板",
    "引き出し": "抽屉",
    "電話": "电话",
    "ライト": "灯",
    "テレビ": "电视",
    "ソファー": "沙发",
    "ドア": "门",
    "玄関": "玄关",
    "呼び鈴": "门铃",
    "ベッド": "床",
    "机": "书桌",
    "本棚": "书架",
    "棚": "架子",
    "パソコン": "电脑",
    "鏡": "镜子",
    "窓": "窗户",
    "鍵穴": "钥匙孔",
    "ポスト": "信箱",
    "車": "汽车",
    "看板": "招牌",
    "自販機": "自动售货机",
    "公衆電話": "公用电话",
    "海": "大海",
    "空地": "空地",
    "ナイフ": "刀子",
    "カギ": "钥匙",
    "鍵": "钥匙",
    "手帳": "记事本",
    "指輪": "戒指",
    "メダル": "奖章",
    "薬": "药",
    "書類": "文件",
    "喫茶店": "咖啡店",
    "ブティック": "精品店",
    "植え込み": "花坛",
    "銀行": "银行",
    "工事の人に渡すものじゃないな": "工地工人",
}

JP_SPEAKER_TRANSLATIONS: dict[str, str] = {
    "北条": "北条",
    "神奈": "神奈",
    "亜由美": "亚由美",
    "澪": "澪",
    "美月": "美月",
    "絵里子": "绘里子",
    "香織": "香织",
    "龍蔵寺": "龙藏寺",
    "豊富": "丰富",
    "結城": "结城",
    "武田": "武田老师",
    "ユーノ": "悠诺",
    "男子学生": "男学生",
    "女学生": "女学生",
    "学生": "学生",
    "酔っぱらい": "醉汉",
    "警官": "警察",
    "店員": "店员",
    "作業者": "工地工人",
    "女守衛": "女守卫",
    "守衛": "守卫",
    "男": "男子",
    "女": "女子",
    "声": "说话人",
}

_DOC_PICKUP_OVERRIDES: dict[int, str] = {
    1: "亚由美",
    2: "亚由美",
    7: "亚由美怀里的文件",
    11: "散落在地上的文件 (第1叠)",
    12: "散落在地上的文件 (第2叠)",
    13: "散落在地上的文件 (第3叠)",
    14: "散落在地上的文件 (第4叠)",
    15: "最后剩下的文件",
}

# Explicit room-specific fallback hotspot labels when ##I.MES doesn't name an ID
# (e.g., E06_01.MES has empty V[13]==9/10 in 06I.MES, and E28_02.MES uses IDs 1..10)
ROOM_HOTSPOT_OVERRIDES: dict[str, dict[int, str]] = {
    "E06_01": {
        9: "男学生 (中右)",
        10: "女学生 (中右·男学生旁)",
        11: "女学生",
        12: "女学生 (最右侧下半身)",
        13: "女学生 (最右侧上半身)",
        16: "女学生 (正中偏下)",
    },
    "E28_02": {
        1: "灌木丛 (左中)",
        2: "长椅",
        3: "垃圾桶",
        4: "路灯",
        5: "树木",
        6: "神奈公寓",
        7: "旁边民宅",
        8: "喷水池",
        9: "夜空 / 天空 (上方)",
        10: "公园空地 / 地面",
    },
    "E28_05": {
        1: "神奈 (嘴/身体)",
        2: "神奈的脸/眼睛",
        10: "神奈的鼻子 (检查呼吸)",
    },
    "24_03": _DOC_PICKUP_OVERRIDES,
    "C24_02": _DOC_PICKUP_OVERRIDES,
    "E24_02": _DOC_PICKUP_OVERRIDES,
    "F24_02": _DOC_PICKUP_OVERRIDES,
    "C18_01": {
        5: "工地工人 (右)",
        6: "工地工人 (中)",
    },
    "C24_01": {
        230: "公司大楼入口",
    },
    "24_01": {
        230: "公司大楼入口",
    },
    "C24_04": {
        1: "女守卫",
    },
    "C24_06": {
        1: "香织",
    },
    "C36_02": {
        250: "机密文件 (缺页小册子)",
    },
    "C36_03": {
        1: "丰富",
    },
}


def parse_route_key(mes_name: str) -> str:
    """Return exact script-family prefix ('', 'P', 'A', 'A_', 'C', 'D', 'D_A', 'D_B', 'D_C', 'E', 'F', 'Z')."""
    upper = mes_name.strip().upper()
    stem = upper[:-4] if upper.endswith(".MES") else upper
    m = re.match(r"^(D_[ABC]|A_|[A-FPZ]?)(\d{2})(?:_.*)?$", stem)
    if m:
        return m.group(1)
    return ""


def parse_script_identity(mes_name: str) -> tuple[str, str, str]:
    """Return (route_prefix, room_num, chinese_scene_label) for a MES filename."""
    upper = mes_name.strip().upper()
    if not upper:
        return "", "", "未知场景"
    stem = upper[:-4] if upper.endswith(".MES") else upper

    m = re.match(r"^([A-FPZ]?)(\d{2})(?:_.*)?$", stem)
    if m:
        prefix, num = m.group(1), m.group(2)
        route = ROUTE_NAMES.get(prefix, f"{prefix}线" if prefix else "共通线")
        room = ROOM_NAMES.get(num, f"场景 {num}")
        return prefix, num, f"{route} · {room}"

    m_sub = re.match(r"^D_([ABC])(\d{2})(?:_.*)?$", stem)
    if m_sub:
        sub_label = {"A": "澪线(美月同行)", "B": "澪线(结城同行)", "C": "澪线(终章)"}[m_sub.group(1)]
        num = m_sub.group(2)
        room = ROOM_NAMES.get(num, f"场景 {num}")
        return "D", num, f"{sub_label} · {room}"

    m_a = re.match(r"^A_(\d{2})(?:_.*)?$", stem)
    if m_a:
        return "A", m_a.group(1), f"{ROUTE_NAMES['A']} · 场景 {m_a.group(1)}"

    if "END" in stem:
        return "", "", f"结局 ({stem})"
    if stem.startswith("MAP"):
        return "", "", "大地图"
    if stem == "MENU":
        return "", "", "系统菜单"
    if stem == "FLAGINI":
        return "", "", "初始状态"
    return "", "", stem


_GENERIC_SPEAKERS = {
    "声",
    "男",
    "女",
    "学生",
    "男子学生",
    "女学生",
    "店員",
    "警官",
    "酔っぱらい",
}


def infer_character_name(raw_slice: bytes) -> str:
    """Extract first recognizable Chinese character name from raw CP932 bytecode dialogue."""
    if not raw_slice:
        return ""
    text = raw_slice.decode("cp932", errors="ignore")
    tags = [m.group(1).strip() for m in re.finditer(r"【([^】]{1,12})】", text)]
    sorted_keys = sorted(JP_SPEAKER_TRANSLATIONS, key=len, reverse=True)

    # Pass 1: named character
    for tag in tags:
        if tag in JP_SPEAKER_TRANSLATIONS and tag not in _GENERIC_SPEAKERS:
            return JP_SPEAKER_TRANSLATIONS[tag]
        for k in sorted_keys:
            if k not in _GENERIC_SPEAKERS and k in tag:
                return JP_SPEAKER_TRANSLATIONS[k]

    # Pass 2: generic speaker (excluding vague '声')
    for tag in tags:
        if tag in JP_SPEAKER_TRANSLATIONS and tag != "声":
            return JP_SPEAKER_TRANSLATIONS[tag]
        for k in sorted_keys:
            if k != "声" and k in tag:
                return JP_SPEAKER_TRANSLATIONS[k]

    return ""


def infer_object_name_from_texts(
    texts: list[str],
    verb_id: int | None = None,
    hotspot_id: int | None = None,
    pos_desc: str = "",
) -> str:
    """Infer a readable Chinese target name from script dialogue/cues when ##I.MES lacks one."""
    joined = " ".join(texts)
    # 1. Look for Japanese speaker tags like 【北条】 or 【神奈】
    for m in re.finditer(r"【([^】]{1,12})】", joined):
        spk = m.group(1).strip()
        if spk in JP_SPEAKER_TRANSLATIONS:
            return JP_SPEAKER_TRANSLATIONS[spk]
        for k in sorted(JP_SPEAKER_TRANSLATIONS, key=len, reverse=True):
            if k in spk:
                return JP_SPEAKER_TRANSLATIONS[k]

    # 2. Look for known character names when verb is Talk (2)
    if verb_id == 2:
        for k in sorted(JP_SPEAKER_TRANSLATIONS, key=len, reverse=True):
            if k in joined:
                return JP_SPEAKER_TRANSLATIONS[k]

    # 3. Look for known object keywords in descriptive lines
    for k in sorted(JP_OBJECT_TRANSLATIONS, key=len, reverse=True):
        if len(k) >= 2 and k in joined:
            return JP_OBJECT_TRANSLATIONS[k]

    if pos_desc:
        return f"{pos_desc}的互动点"
    if hotspot_id is not None:
        return f"互动点 #{hotspot_id}"
    return "未知目标"


def translate_object_name(
    raw_name: str,
    script_name: str = "",
    hotspot_id: int | None = None,
    texts: list[str] | None = None,
    verb_id: int | None = None,
    pos_desc: str = "",
) -> str:
    """Translate a Japanese hotspot/object name to readable Chinese."""
    stem = script_name.upper().removesuffix(".MES")
    if hotspot_id is not None and stem in ROOM_HOTSPOT_OVERRIDES:
        ov = ROOM_HOTSPOT_OVERRIDES[stem].get(hotspot_id)
        if ov:
            return ov

    cleaned = raw_name.strip()
    generic_placeholders = {"そんな所", "んな所", "そこ", "ここ", "あそこ"}
    if cleaned in generic_placeholders and texts:
        inferred = infer_object_name_from_texts(texts, verb_id, hotspot_id, pos_desc)
        if (
            inferred
            and not inferred.endswith("的互动点")
            and not inferred.startswith("互动点 #")
            and inferred != "未知目标"
        ):
            return inferred
    if cleaned in JP_OBJECT_TRANSLATIONS:
        return JP_OBJECT_TRANSLATIONS[cleaned]
    if cleaned:
        return cleaned
    if texts:
        return infer_object_name_from_texts(texts, verb_id, hotspot_id, pos_desc)
    if pos_desc:
        return f"{pos_desc}的互动点"
    if hotspot_id is not None:
        return f"互动点 #{hotspot_id}"
    return "未知目标"


def describe_screen_position(rects: list[tuple[int, int, int, int]]) -> str:
    """Describe approximate screen location from 640x400 hotspot rectangles (+12 cursor center)."""
    if not rects:
        return ""
    xs = [(r[0] + r[2]) / 2.0 + 12.0 for r in rects]
    ys = [(r[1] + r[3]) / 2.0 + 12.0 for r in rects]
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)

    # Game viewport sits roughly x in [64, 576], y in [0, 288]
    if cx < 200:
        hx = "左侧"
    elif cx < 280:
        hx = "偏左"
    elif cx <= 360:
        hx = "正中"
    elif cx <= 450:
        hx = "偏右"
    else:
        hx = "最右侧"

    if cy < 90:
        vy = "上方"
    elif cy < 170:
        vy = "中部"
    else:
        vy = "下方"

    return f"画面{hx}{vy}"
