# AGENTS.md — AI Agent 技术排错与版本适配指南

> **项目状态**：原作者已完成全流程通关并归档本项目（停止维护）。本文档保留完整底层规格与排错经验，供后续 Fork 维护者与 AI Coding Agent 直接接手。

本文档面向后续接手维护、排错或做跨版本适配的 AI Coding Agent 与开发者，系统梳理了 **YU-NO 实时攻略提示助手（`yuno-hint-helper`）** 的架构、AI5WIN/AI5CHS 底层数据约定、开发过程中踩过的全部真实坑点，以及适配其他版本游戏的操作清单。

---

## 1. 核心约束（红线）

1. **严格只读**：绝不对游戏目录内的任何文件执行写入/修改操作，也绝不对游戏进程调用 `WriteProcessMemory`。
2. **零第三方依赖**：保持纯 Python 3.10+ 标准库（`tkinter` + `ctypes` + `struct` + `re` + `json`），避免引入需要 `pip install` 的外部包。
3. **不泄露个人路径与本地记录**：不要在代码中硬编码本地游戏路径（统一走 `config.json` 或环境变量 `YUNO_GAME_DIR`）；本地会话记录如 `SESSION_SUMMARY.md` 必须保留在 `.gitignore` 中。
4. **任何逻辑修改后必须跑回归测试**：使用带 `tkinter` 的系统 Python 运行 `python test_solver.py`，确保全部 35 项测试通过后再交付。

---

## 2. 模块架构与数据流

```text
state_reader.py (实时内存 AI5CHS.EXE / 回退最新 FLAG* 存档)
       │  输出 GameState(mes_name, flags[4096], vars_v[28], sysvars[64], items, bg_name, a6_name)
       ▼
hint_solver.py (HintSolver.solve)
  ├── ai5_engine.py   : ArcArchive(.ARC) / LZSS / .GP8(+立绘合成) / .A6 / .MES AST & JZ 块
  ├── yuno_data.py    : 路线/房间/道具中文映射、ITEM_JP_TO_ID、ITEM_SOURCES、ROOM_HOTSPOT_OVERRIDES
  ├── Stage 1         : solve_current_scene() 场景内 BFS 求解（支持 V[16] 计数与多套 A6 门控）
  ├── Stage 2 / 2.5   : _solve_world_graph() 全地图可达房间遍历 + 局部 Flag 解锁出口
  ├── Stage 3         : 前置 Flag 因果溯源（支持等值 DNF 与 >= 递增下界求解）
  ├── 道具子系统       : find_missing_item_branches() + classify_missing_item() + find_obtainable_items_now()
  └── branch_guide.py : detect_branch_alerts()（静态策划预警 + 动态分支/跨线检测 + 主动防漏拿道具提醒）
       │  输出 HintResult(steps, branch_alerts, item_warning, item_warning_kind, item_warning_light, ...)
       ▼
app.py (Tkinter 悬浮窗, 500ms 轮询 + _ui_signature 防抖 + 384x216 预览红框绘制)
```

---

## 3. AI5WIN / `AI5CHS.EXE` 底层技术规格

### 3.1 实时内存布局（`state_reader.py`）
当前已验证目标为特定中文移植版 **`AI5CHS.EXE`**（32-bit）：

| 常量 | 偏移 / 地址 | 含义 |
| --- | --- | --- |
| `ENGINE_OBJ_PTR_VA` | `0x004688C4` | 指向全局引擎主对象 `obj_addr` 的 4 字节指针 |
| `LIVE_BG_OFFSET` | `obj + 0x0A58` | 当前背景 `.GP8` ASCII 字符串（32B） |
| `LIVE_A6_OFFSET` | `obj + 0x0AD8` | 当前热区 `.A6` ASCII 字符串（32B） |
| `LIVE_STATE_OFFSET` | `obj + 0xAB78` | 与 `FLAG*` 存档一致的 `0x2000` 字节状态块（`state_addr`） |
| 自指针校验 | `raw[0x1154:0x1158]` | 必须满足 `unpack("<I") == state_addr`，用于防止读错版本/无效指针 |

`FLAG*` 存档与 `LIVE_STATE_OFFSET` 内部布局（共 `0x2000` 字节）：
- `+0x0000 .. +0x0020`：当前脚本文件名 ASCII（如 `C02_05.MES`）
- `+0x0080 .. +0x1080`：`flags`（4096 字节，`F[0x00..0x7F]` 为当前场景局部临时 Flag，`F[0x80..0xFFF]` 为跨场景/路线持久 Flag）
- `+0x1080 .. +0x10B8`：`vars_v`（28 个 `uint16`，即 `V[0..27]`）
- `+0x10B8 .. +0x1138`：`sysvars`（64 个 `uint16`，即 `SV[0..63]`）
- 背包数组：`sv0 = sysvars[0]`；当 `0x1300 <= sv0 <= len(raw) - 20` 时，`raw[sv0 : sv0 + 20]` 中值在 `1..30` 范围内的字节即当前持有道具 ID 列表。

### 3.2 资源归档、图像与热区格式（`ai5_engine.py`）
- **`.ARC` 归档（`vMES.ARC` / `DATA.ARC` / `vBG.ARC`）**：
  - 头部 4 字节为文件数 `cnt`，紧跟 `cnt * 28` 字节索引项（20B 文件名 + 4B size + 4B offset）。
  - 文件名按 `data[23]` 单字节异或；size 与 offset 的 XOR 密钥通过第 0、1 项偏移与 `data_start = 4 + cnt * 28` **自动动态反推**（不写死单一版本密钥）。
- **LZSS 解压**：12-bit 滑动窗口（4096 字节环形缓冲，初始写指针 `r = 0xFEE`，匹配长度 `(b2 & 0x0F) + 3`）。
- **`.GP8` 图像**：8 字节头 `(x, y, w, h)` + 1024 字节 256 色 BGRA 调色板 + LZSS 压缩像素；像素按 **Windows DIB 倒序（bottom-up）** 存储。人物立绘叠加以 640×400 屏幕坐标合成，透明色索引优先取调色板索引 `8`（若为纯绿 `0x00FF00`），否则取左下角像素。
- **`.A6` 热区**：LZSS 解压后为 10 字节记录 `<HHHHH`（`rid, x1, y1, x2, y2`），遇 `rid == 0xFFFF` 结束。`hid = rid & 0xFF`，`verb_hi = rid >> 8`。映射到 640×400 屏幕显示时需加 **`+12` 像素光标中心偏移**（见 `app.py:_map_rects_to_canvas`）。

### 3.3 `.MES` 字节码与寄存器约定
- **房间调度链**：房间入口脚本（如 `E21.MES`、`C24.MES`）从偏移 `0x0C` 开始为顶层 `if / else-if` 链（`0x0B` JZ 块）；**注意 P 线和 Z 线开头可能存在 `0x14` 子程序声明块**，`parse_top_level_room_chain` 已自动跳过。
- **Flag 写入**：
  - 常量写：`03 <u16 idx> <ConstExpr> FF 00`（`scan_flag_writes`）
  - 递增写：`03 <u16 idx> (F[idx] + delta) FF 00`（`scan_flag_increments`）
- **核心 `V[*]` 寄存器**：
  - `V[21]`：动作动词（`0`=使用道具，`1`=调查/看，`2`=对话，`3`=互动，`4`=触摸，`5`=打开，`6`=互动，`8`=观察，`14`=移动）
  - `V[13]`：点击热区 ID（`hotspot_id`）
  - `V[8]`：使用的道具 ID（`1..20`）
  - `V[16]`：场景内顺序点击计数器（典型如 `C24_02.MES` 捡散落文件）
  - `V[18]`：背包检查指令的返回值（`V[18] == 0` 表示背包尚未持有该道具）
- **辅助脚本**：
  - `##I.MES`：热区 ID 到日文物体名映射（`parse_item_script_names`）
  - `B##I.MES`（如 `B11I.MES`, `B16I.MES`, `30I.MES`）：外部道具交互子脚本，需内联解析

---

## 4. 开发过程中遇到的真实问题与排错手册

下列问题均已沉淀为 `test_solver.py` 中的 35 项回归测试，排查新 Bug 时请先对照下表：

| 现象 / 问题 | 根因 | 已实施的解决方案 | 对应测试 |
| --- | --- | --- | --- |
| 打开游戏菜单或大地图时助手显示空白或错乱 | 菜单/地图界面下 `LIVE_STATE_OFFSET` 中驻留的是 `FLAG00`，而非游戏进度 | `state_reader.py` 通过 `NON_GAMEPLAY_PREFIXES` 识别非游戏脚本并自动回退读取最新 `FLAG*` 存档 | Test 4, 5 |
| 预览图显示黑屏、小局部动画片，或人物消失 | 剧本引用的部分 `.GP8` 是局部动画补丁（`<400x200`）或人物立绘单独存放；跨场景切换时实时内存还残留上一场景的 `bg_name` | `_is_full_bg` 过滤小图；跨场景屏蔽陈旧 `bg_name`；`resolve_portrait_overlay` + `decode_gp8_composite_scaled_ppm` 自动绿幕叠加立绘 | Test 3, 10 |
| 像 `C24_02`（捡文件）这类多步骤场景找不到解或红框位置错位 | 场景内同时依赖 `V[16]` 递进计数，且同一场景中途会切换 `.A6` 热区表；部分热区受 `(hid, verb)` 双重门控 | BFS 状态纳入 `v16`（从实时内存 `vars_v[16]` 初始化），按当前活跃 `.A6` 的 `(hid, verb)` 门控可选动作 | Test 9, 13 |
| 正在看剧情过场或刚进房间时，助手错误提示玩家去别的地图 | 过场/无交互规则脚本被错误送入 Stage 2 全地图搜索 | `_solve_core` 优先识别 `_ROOM_SCRIPT_RE` 或无 `rules` 的过场脚本，直接返回 `status_kind="cutscene"` | Test 9 |
| 全地图溯源陷入死循环，或误把特典/闲逛脚本判成主线 | 1）某些房间如 `C28.MES` 会弹回 `C27.MES`；2）同路线回跳 `_01.MES`；3）误把 `OMA*` / `ONGAKU.MES` 当主线跳跃 | 引入 `_is_same_route_idle`、`_is_external_unlock_flag` 防弹回，`_is_story_jump` 明确排除 `OMA*`/`ONGAKU.MES`/`MAP*` | Test 11, 15, 16 |
| 像 `C21_01` 咖啡店这类需要先在本地改局部 Flag 才能开放新移动出口的场景卡死 | 仅遍历当前已开放的移动边会漏掉“点完本地热区才解锁的出口” | 引入 Stage 2.5 局部 Flag 解锁移动出口求解 | Test 14 |
| 像工地工人 `F[0x1a0] += 1` 或绘里子信任度 `F[0x154] >= 4` 无法溯源 | 早期仅支持 `F[idx] == const` 静态等值写入，无法求解累加型前置 | 新增 `scan_flag_increments`、`extract_flag_dnf_bounds` 与 `target_min_flag` 下界求解 | Test 15 |
| 对女守卫使用磁卡（`C24_04 -> B16I.MES`）或枯井用绳子（`30_01 -> 30I.MES`）识别不到 | 道具交互逻辑写在外部 `*I.MES` 脚本中，不在主场景脚本内 | `_parse_item_script_rules` 将外部道具脚本内联为 `verb_id=0` 规则；`get_script_item_pickups` 为 `30_01.MES` 补充 `30I.MES` | Test 10, 16 |
| 遇到缺失道具时笼统提示“去其他路线拿”，玩家分不清是自己漏拿还是本来就拿不到 | YU-NO 的 A.D.M.S. 机制存在“同线时间悖论”（如 `C02_05` 缺【丰富的密会照片】，实际在下一场景 `C20_02` 才拿到）与“他线专属道具”（如 `E28_05` 缺【超念石】） | 建立全 19 个道具的 `ITEM_SOURCES` 来源表与 `classify_missing_item` 4 类精准判别（`now_reachable` / `same_route_missed` / `same_route_later` / `other_route_only`），并红/黄配色区分 | Test 7, 17 |
| 主动防漏拿提醒在常态房间（如 `C24_01`）频繁误报 | 同一常态房间脚本里同时包含平时对话和特定剧情阶段的拾取分支，如果只看脚本名不检 Flag 就会一直误报 | 动态解析 `［...］を手に入れました` 的所有外层 `JzBlock`，通过 `_eval_route_flags_only` 严格校验 `F[>=0x80]`（如 `C24_01` 必须满足 `F[0x169]==1 && F[0x313]==0`），同时跳过序盘自动道具与已持有一枚时的白/黑奖章底座 | Test 17 |
| 入房调度脚本（如 `C05.MES`、`C08.MES`、`09.MES`）在后续阶段误报已过期的关键选项/切线预警 | 入房调度脚本 `X##.MES` 包含数十个顶层 `if/else-if` 分支；若只按文件名匹配或对整份 `buf` 扫描 `V[21]==1/2`，会把其他分支里的选项误报到当前剧情上 | `branch_guide.py` 新增 `_active_room_branch` 获取当前真正命中的首个顶层分支；策划预警与动态选项扫描均严格限定在 `[active_blk.offset, active_blk.target)` 范围内（保持文件绝对偏移 `tgt1/tgt2` 有效） | Test 18 |
| 500ms 轮询导致界面闪烁，或部分嵌入 Python 环境启动报 `No module named 'tkinter'` | 无状态签名对比会反复重绘；某些独立发行版 Python（如 Strata 内嵌 Python）未打包 Tcl/Tk | `app.py` 使用 `_ui_signature` / `_last_preview_sig` 防抖；无点击热区时自动隐藏预览图；运行与测试统一使用带 `tkinter` 的系统 Python | Test 6 |
| 部分场景（如 `31_04` / `F26_01`）需要反复点击凑满交互次数，早期误报“当前场景已探索完毕” | 仅靠单步 Flag 写入无法识别 `V[16]` 递进计时器，且未正确解析被阻止的 Move 写者或非 `_01` 枢纽房间 | 支持循环计数进度提示（如 `0/12`、`5/20`）、Stage 2b/3c 多跳外部解锁链、背包门控房间分支（如 `F03` 木刀检查）与跨线 BFS 隔离 | Test 19–25, 29–30, 32–34 |
| 剑之岬洞窟迷宫名称错乱、石门未开误穿、双奖章/数织谜题及终盘符文无指引 | `D_A*`/`D_B*`/`D_C*` 房间编号与普通房间重叠；石门由 `.A6` 门控；数织答案硬编码易剧透 | 新增洞窟专属房名与逐步转向导航、OR 热区约束提取、运行时从 `CROSMAIN.MES` 动态提取 12×12 数织答案（GUI 默认折叠隐藏），并补全隐藏宝玉预警、终盘 `CROS_IN.MES` 进度与 `A_13_03.MES` 真结局逃脱指引 | Test 26–28, 31, 35 |

---

## 5. 其他版本 / 语言的快速适配清单

当用户使用**日文原版 `AI5WIN.EXE`**、**其他汉化补丁版**或**其他移植版本**时，按以下顺序逐项核对即可完成适配：

### 5.1 进程名与内存偏移适配（`state_reader.py`）
1. 在 `find_game_pid()` 与 `read_from_process()` 中确认目标可执行文件名（当前仅对 `AI5CHS.EXE` 启用实时内存读取，`AI5WIN.EXE` 会自动回退到 `FLAG*` 存档模式）。
2. 若要为新 EXE 启用实时内存读取：
   - 用调试器 / Cheat Engine 在游戏内存中搜索当前场景名（如 `01_01.MES`）定位 `state_addr`；
   - 验证 `*(uint32*)(state_addr + 0x1154) == state_addr` 是否成立；
   - 通过指针扫描找到静态全局指针 `ENGINE_OBJ_PTR_VA` 与相对偏移 `LIVE_STATE_OFFSET`、`LIVE_BG_OFFSET`、`LIVE_A6_OFFSET`。
3. 如暂不逆向内存偏移，**只要 `FLAG*` 存档格式一致**，直接回退存档模式即可正常使用全部求解功能。

### 5.2 资源归档与编码适配（`ai5_engine.py` / `hint_solver.py` / `yuno_data.py`）
1. **归档文件名**：检查游戏目录下是 `vMES.ARC`/`vBG.ARC` 还是 `MES.ARC`/`BG.ARC`（`HintSolver.__init__` 目前读取 `vMES.ARC`、`DATA.ARC`、`vBG.ARC`）。`ArcArchive` 已支持动态 XOR 密钥反推，一般无需改解密逻辑。
2. **剧本文字编码**：当前 `ai5_engine.py`、`branch_guide.py`、`hint_solver.py` 默认使用 `cp932`（Shift-JIS，适用于外挂/字库替换式汉化或日文原版）。若目标汉化版直接将 `.MES` 文本重编码为 `gbk` / `gb18030`：
   - 需同步调整 `.decode("cp932")` 与 `.encode("cp932")`；
   - **重点检查** `hint_solver.py` 中的 `_PICKUP_NEEDLE_CP932`（`を手に入れました`）与 `yuno_data.py` 中的 `ITEM_JP_TO_ID`、`JP_OBJECT_TRANSLATIONS`、`JP_SPEAKER_TRANSLATIONS`，替换为该版本剧本实际的道具获取提示文本与名词；
   - 检查 `branch_guide.py` 第 399 行的 `"見る・調べる".encode("cp932")` 选项菜单识别特征串。

### 5.3 场景热点与分支规则扩充（`yuno_data.py` / `branch_guide.py`）
- 若某个场景的热区名称显示为泛化名（如 `热区#N`），在 `yuno_data.py` 的 `ROOM_HOTSPOT_OVERRIDES` 中按 `MES` 文件名（不含 `.MES`）补充 `{hotspot_id: "中文名"}`。
- 若新增关键分歧/死局提醒，在 `branch_guide.py:_detect_curated_alerts` 中按 `mes_name` 与 `flags`/`items` 添加 `BranchAlert`（并保持 `light_text` 严格无剧透）。

---

## 6. Agent 标准排错工作流

当用户报告「某场景提示不对 / 卡关 / 误报」时，建议按以下 4 步快速定位：

1. **先跑基线测试**：`python test_solver.py`（< 1 秒），确认现有 35 项回归全绿。
2. **抓取现场快照**：调用 `state_reader.read_state(game_dir)` 打印 `mes_name`、`bg_name`、`a6_name`、`items`、`vars_v[16]` 以及 `solver.solve(st)` 的完整输出。
3. **直读目标剧本字节码**：用 `ai5_engine.ArcArchive(vMES.ARC).read_decompressed(mes_name)` 配合 `parse_jz_blocks` / `parse_top_level_room_chain` / `scan_refs` 检查真实触发条件，不要凭记忆猜剧情或 Flag。
4. **修复并固化回归用例**：在 `test_solver.py` 中用合成的 `bytearray(4096)` 构造确定性测试（避免依赖会随游玩变化的 `FLAG10`），确保老测试与新测试全部通过后再重启用户的 `app.py` 悬浮窗。
