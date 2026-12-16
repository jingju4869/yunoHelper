"""Floating real-time YU-NO hint assistant GUI (pure Python + Tkinter)."""

from __future__ import annotations

import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox

from hint_solver import ActionStep, HintResult, HintSolver
from state_reader import GameState, read_state
import yuno_data

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
DEFAULT_GAME_DIR = os.environ.get("YUNO_GAME_DIR", "")

PREVIEW_W = 384
PREVIEW_H = 216
FULL_WIN_GEOM = "420x570"
MINI_WIN_GEOM = "420x250"

BG_MAIN = "#1e1e2e"
BG_PANEL = "#27273a"
BG_CARD = "#2f3046"
BG_CARD_SEL = "#3b3e5b"
BG_CANVAS = "#11111b"
FG_TEXT = "#cdd6f4"
FG_MUTED = "#a6adc8"
ACCENT_BLUE = "#89b4fa"
ACCENT_GREEN = "#a6e3a1"
ACCENT_YELLOW = "#f9e2af"
ACCENT_RED = "#f38ba8"
BORDER_DIM = "#45475a"

FONT_FAMILY = "Microsoft YaHei UI"


class YunoHintApp:
    """Always-on-top compact floating assistant that tracks live YU-NO progress."""

    def __init__(self, root: tk.Tk, poll_ms: int = 500) -> None:
        self.root = root
        self.poll_ms = poll_ms
        self._poll_job: str | None = None

        self.config = self._load_config()
        self.game_dir: str = self.config.get("game_dir", DEFAULT_GAME_DIR)
        self.spoiler_mode = tk.StringVar(value=self.config.get("spoiler_mode", "guide"))
        self.topmost_var = tk.BooleanVar(value=bool(self.config.get("topmost", True)))
        self.alpha_var = tk.DoubleVar(value=float(self.config.get("alpha", 0.95)))
        self.compact_var = tk.BooleanVar(value=bool(self.config.get("compact", False)))

        self.solver: HintSolver | None = None
        self.last_digest: tuple | None = None
        self._last_ui_sig: tuple | None = None
        self._last_preview_sig: tuple | None = None
        self.current_state: GameState | None = None
        self.current_result: HintResult | None = None
        self.selected_step_idx: int = 0
        self._scene_consumed_items: tuple[str, set[int]] = ("", set())
        self._photo_ref: tk.PhotoImage | None = None
        self._step_frames: list[tk.Widget] = []
        self._puzzle_revealed: bool = False
        self._puzzle_side: str = "L"  # "L" | "R"

        self._configure_window()
        self._build_ui()
        self._apply_compact_layout(initial=True)
        self._init_solver()
        self.refresh_now(force=True)
        self._schedule_poll()

    def _load_config(self) -> dict:
        if os.path.isfile(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_config(self) -> None:
        data = {
            "game_dir": self.game_dir,
            "spoiler_mode": self.spoiler_mode.get(),
            "topmost": bool(self.topmost_var.get()),
            "alpha": round(float(self.alpha_var.get()), 2),
            "compact": bool(self.compact_var.get()),
        }
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def _configure_window(self) -> None:
        self.root.title("YU-NO 实时攻略助手")
        self.root.geometry(MINI_WIN_GEOM if self.compact_var.get() else FULL_WIN_GEOM)
        self.root.minsize(400, 240)
        self.root.configure(bg=BG_MAIN)
        self.root.attributes("-topmost", self.topmost_var.get())
        self.root.attributes("-alpha", self.alpha_var.get())
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        # 1. Top Status & Toolbar
        top_frame = tk.Frame(self.root, bg=BG_PANEL, padx=8, pady=6)
        top_frame.pack(fill=tk.X, padx=6, pady=(6, 3))

        row1 = tk.Frame(top_frame, bg=BG_PANEL)
        row1.pack(fill=tk.X)

        self.status_badge = tk.Label(
            row1,
            text="⚪ 初始化",
            font=(FONT_FAMILY, 8, "bold"),
            fg=BG_CANVAS,
            bg=ACCENT_YELLOW,
            padx=6,
            pady=1,
        )
        self.status_badge.pack(side=tk.LEFT)

        self.scene_label = tk.Label(
            row1,
            text="等待连接游戏",
            font=(FONT_FAMILY, 9, "bold"),
            fg=FG_TEXT,
            bg=BG_PANEL,
            padx=6,
        )
        self.scene_label.pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="w")

        row2 = tk.Frame(top_frame, bg=BG_PANEL)
        row2.pack(fill=tk.X, pady=(4, 0))

        chk_top = tk.Checkbutton(
            row2,
            text="置顶",
            variable=self.topmost_var,
            command=self._on_topmost_change,
            font=(FONT_FAMILY, 8),
            fg=FG_TEXT,
            bg=BG_PANEL,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=FG_TEXT,
        )
        chk_top.pack(side=tk.LEFT)

        tk.Label(
            row2, text="透明", font=(FONT_FAMILY, 8), fg=FG_MUTED, bg=BG_PANEL
        ).pack(side=tk.LEFT, padx=(4, 2))
        tk.Scale(
            row2,
            from_=0.60,
            to=1.00,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.alpha_var,
            command=self._on_alpha_change,
            showvalue=False,
            length=60,
            bg=BG_PANEL,
            fg=FG_TEXT,
            highlightthickness=0,
            troughcolor=BG_CARD,
        ).pack(side=tk.LEFT)

        tk.Button(
            row2,
            text="目录",
            command=self._choose_dir,
            font=(FONT_FAMILY, 8),
            bg=BG_CARD,
            fg=FG_TEXT,
            relief=tk.FLAT,
            padx=6,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(3, 0))

        tk.Button(
            row2,
            text="刷新",
            command=lambda: self.refresh_now(force=True),
            font=(FONT_FAMILY, 8),
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            relief=tk.FLAT,
            padx=6,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(3, 0))

        self.compact_btn = tk.Button(
            row2,
            text="展开" if self.compact_var.get() else "迷你",
            command=self._toggle_compact,
            font=(FONT_FAMILY, 8, "bold"),
            bg=BG_CARD,
            fg=ACCENT_GREEN,
            relief=tk.FLAT,
            padx=7,
            pady=1,
            cursor="hand2",
        )
        self.compact_btn.pack(side=tk.RIGHT)

        # 2. Spoiler Level Selector
        mode_frame = tk.Frame(self.root, bg=BG_MAIN, padx=6, pady=2)
        mode_frame.pack(fill=tk.X)
        tk.Label(
            mode_frame, text="提示强度:", font=(FONT_FAMILY, 8), fg=FG_MUTED, bg=BG_MAIN
        ).pack(side=tk.LEFT, padx=(2, 4))

        for val, label in [
            ("light", "轻度提示"),
            ("guide", "操作指引"),
            ("debug", "详细调试"),
        ]:
            tk.Radiobutton(
                mode_frame,
                text=label,
                value=val,
                variable=self.spoiler_mode,
                command=self._on_mode_change,
                indicatoron=False,
                font=(FONT_FAMILY, 8),
                fg=FG_TEXT,
                bg=BG_CARD,
                selectcolor=ACCENT_BLUE,
                activebackground=BG_CARD_SEL,
                activeforeground=BG_CANVAS,
                relief=tk.FLAT,
                padx=8,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=2)

        # 3. Headline Summary Box
        self.summary_frame = tk.Frame(
            self.root,
            bg=BG_PANEL,
            padx=8,
            pady=6,
            highlightbackground=BORDER_DIM,
            highlightthickness=1,
        )
        self.summary_frame.pack(fill=tk.X, padx=6, pady=3)
        self.summary_label = tk.Label(
            self.summary_frame,
            text="正在扫描游戏进度...",
            font=(FONT_FAMILY, 9, "bold"),
            fg=ACCENT_GREEN,
            bg=BG_PANEL,
            justify=tk.LEFT,
            wraplength=390,
            anchor="w",
        )
        self.summary_label.pack(fill=tk.X)

        # 3.4 Collapsible Route-Branch & Choice Alert Panel
        self.branch_frame = tk.Frame(
            self.root,
            bg="#2d243b",
            padx=8,
            pady=5,
            highlightbackground="#cba6f7",
            highlightthickness=1,
        )
        self.branch_title_label = tk.Label(
            self.branch_frame,
            text="",
            font=(FONT_FAMILY, 9, "bold"),
            fg="#cba6f7",
            bg="#2d243b",
            justify=tk.LEFT,
            wraplength=390,
            anchor="w",
        )
        self.branch_title_label.pack(fill=tk.X)
        self.branch_body_label = tk.Label(
            self.branch_frame,
            text="",
            font=(FONT_FAMILY, 8),
            fg=FG_TEXT,
            bg="#2d243b",
            justify=tk.LEFT,
            wraplength=390,
            anchor="w",
        )
        self.branch_body_label.pack(fill=tk.X, pady=(2, 0))

        # 3.5 Collapsible Missing-Item Warning Banner
        self.warning_frame = tk.Frame(
            self.root,
            bg="#3b3220",
            padx=8,
            pady=5,
            highlightbackground=ACCENT_YELLOW,
            highlightthickness=1,
        )
        self.warning_label = tk.Label(
            self.warning_frame,
            text="",
            font=(FONT_FAMILY, 8, "bold"),
            fg=ACCENT_YELLOW,
            bg="#3b3220",
            justify=tk.LEFT,
            wraplength=390,
            anchor="w",
        )
        self.warning_label.pack(fill=tk.X)

        # 3.6 Spoiler-protected Collapsible Picross Answer Drawer (HIDDEN by default until user clicks)
        self.puzzle_frame = tk.Frame(
            self.root,
            bg=BG_PANEL,
            padx=6,
            pady=4,
            highlightbackground=ACCENT_BLUE,
            highlightthickness=1,
        )
        puzzle_hdr = tk.Frame(self.puzzle_frame, bg=BG_PANEL)
        puzzle_hdr.pack(fill=tk.X)
        self.puzzle_toggle_btn = tk.Button(
            puzzle_hdr,
            text="🔒 查看石棺数织答案（点击展开，默认隐藏）",
            command=self._toggle_puzzle_answer,
            font=(FONT_FAMILY, 8, "bold"),
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            activebackground=BG_CARD_SEL,
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=8,
            pady=2,
            cursor="hand2",
        )
        self.puzzle_toggle_btn.pack(fill=tk.X)

        self.puzzle_answer_box = tk.Frame(self.puzzle_frame, bg=BG_PANEL)
        side_bar = tk.Frame(self.puzzle_answer_box, bg=BG_PANEL)
        side_bar.pack(fill=tk.X, pady=(4, 2))
        self.puzzle_btn_l = tk.Button(
            side_bar,
            text="左侧石板 (左)",
            command=lambda: self._select_puzzle_side("L"),
            font=(FONT_FAMILY, 8, "bold"),
            bg=ACCENT_BLUE,
            fg=BG_CANVAS,
            relief=tk.FLAT,
            padx=10,
            pady=1,
            cursor="hand2",
        )
        self.puzzle_btn_l.pack(side=tk.LEFT, padx=(0, 4))
        self.puzzle_btn_r = tk.Button(
            side_bar,
            text="右侧石板 (右)",
            command=lambda: self._select_puzzle_side("R"),
            font=(FONT_FAMILY, 8, "bold"),
            bg=BG_CARD,
            fg=FG_TEXT,
            relief=tk.FLAT,
            padx=10,
            pady=1,
            cursor="hand2",
        )
        self.puzzle_btn_r.pack(side=tk.LEFT)
        tk.Label(
            side_bar,
            text="蓝格=按下，灰格=留空",
            font=(FONT_FAMILY, 8),
            fg=FG_MUTED,
            bg=BG_PANEL,
        ).pack(side=tk.RIGHT)

        self.puzzle_canvas = tk.Canvas(
            self.puzzle_answer_box,
            width=276,
            height=276,
            bg=BG_CANVAS,
            highlightthickness=1,
            highlightbackground=BORDER_DIM,
        )
        self.puzzle_canvas.pack(pady=(2, 2))

        # 4. Scaled 384x216 Scene Preview Container (collapsible in Mini mode)
        self.preview_container = tk.Frame(
            self.root, bg=BG_CANVAS, highlightbackground=BORDER_DIM, highlightthickness=1
        )
        self.preview_canvas = tk.Canvas(
            self.preview_container,
            width=PREVIEW_W,
            height=PREVIEW_H,
            bg=BG_CANVAS,
            highlightthickness=0,
        )
        self.preview_canvas.pack()

        self.caption_label = tk.Label(
            self.preview_container,
            text="",
            font=(FONT_FAMILY, 8),
            fg=ACCENT_YELLOW,
            bg=BG_PANEL,
            padx=6,
            pady=3,
            anchor="w",
        )
        self.caption_label.pack(fill=tk.X)

        # 5. Scrollable Step Cards Area
        self.list_container = tk.Frame(self.root, bg=BG_MAIN)
        self.list_container.pack(fill=tk.BOTH, expand=True, padx=6, pady=(3, 6))

        self.steps_canvas = tk.Canvas(
            self.list_container, bg=BG_MAIN, highlightthickness=0
        )
        self.scrollbar = tk.Scrollbar(
            self.list_container, orient=tk.VERTICAL, command=self.steps_canvas.yview
        )
        self.steps_inner = tk.Frame(self.steps_canvas, bg=BG_MAIN)

        self.steps_inner.bind(
            "<Configure>",
            lambda _e: self.steps_canvas.configure(
                scrollregion=self.steps_canvas.bbox("all")
            ),
        )
        self._inner_win = self.steps_canvas.create_window(
            (0, 0), window=self.steps_inner, anchor="nw"
        )
        self.steps_canvas.bind(
            "<Configure>",
            lambda e: self.steps_canvas.itemconfigure(self._inner_win, width=e.width),
        )
        self.steps_canvas.configure(yscrollcommand=self.scrollbar.set)

        self.steps_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.steps_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _on_mousewheel(self, event: tk.Event) -> None:
        if self.steps_canvas.winfo_exists():
            self.steps_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_topmost_change(self) -> None:
        self.root.attributes("-topmost", self.topmost_var.get())
        self._save_config()

    def _on_alpha_change(self, _val: str) -> None:
        self.root.attributes("-alpha", float(self.alpha_var.get()))
        self._save_config()

    def _on_mode_change(self) -> None:
        self._save_config()
        self._render_result(force=True)

    def _toggle_compact(self) -> None:
        self.compact_var.set(not self.compact_var.get())
        self._apply_compact_layout(initial=False)
        self._save_config()
        self._render_result(force=True)

    def _apply_compact_layout(self, initial: bool = False) -> None:
        compact = self.compact_var.get()
        self.compact_btn.configure(text="展开" if compact else "迷你")
        if compact or initial:
            self.preview_container.pack_forget()
        if not initial:
            self.root.geometry(MINI_WIN_GEOM if compact else FULL_WIN_GEOM)

    def _choose_dir(self) -> None:
        chosen = filedialog.askdirectory(
            initialdir=self.game_dir if os.path.isdir(self.game_dir) else DEFAULT_GAME_DIR,
            title="选择 YU-NO 游戏目录 (包含 vMES.ARC)",
        )
        if not chosen:
            return
        if not os.path.isfile(os.path.join(chosen, "vMES.ARC")):
            messagebox.showwarning(
                "目录无效", "所选目录中未找到 vMES.ARC，请重新选择 YU-NO 安装目录。"
            )
            return
        self.game_dir = chosen
        self._save_config()
        self._init_solver()
        self.refresh_now(force=True)

    def _init_solver(self) -> None:
        vmes = os.path.join(self.game_dir, "vMES.ARC")
        if os.path.isfile(vmes):
            try:
                self.solver = HintSolver(self.game_dir)
                return
            except Exception:
                self.solver = None
        else:
            self.solver = None

    def _schedule_poll(self) -> None:
        self._poll_job = self.root.after(self.poll_ms, self._poll_tick)

    def _poll_tick(self) -> None:
        self.refresh_now(force=False)
        self._schedule_poll()

    def refresh_now(self, force: bool = False) -> None:
        state = read_state(self.game_dir)
        digest = state.digest()
        if not force and digest == self.last_digest:
            return
        prev_state = self.current_state
        prev_mes = prev_state.mes_name if prev_state else ""
        self.last_digest = digest
        self.current_state = state

        cur_mes = state.mes_name.upper()
        if (
            prev_state is not None
            and prev_state.mes_name.upper() == cur_mes
            and prev_state.has_inventory
            and state.has_inventory
        ):
            prev_set = set(prev_state.items)
            cur_set = set(state.items)
            tracked = (
                set(self._scene_consumed_items[1])
                if self._scene_consumed_items[0] == cur_mes
                else set()
            )
            if cur_set < prev_set:
                tracked.update(prev_set - cur_set)
            elif cur_set - prev_set:
                tracked.difference_update(cur_set)
            self._scene_consumed_items = (cur_mes, tracked)
        else:
            self._scene_consumed_items = (cur_mes, set())

        if self.solver is None:
            self._init_solver()

        if self.solver is None:
            self.current_result = HintResult(
                route_label="未配置",
                scene_label="未找到游戏资源",
                summary=f"未在 {self.game_dir} 找到 vMES.ARC，请点击「目录」。",
                status_kind="unknown",
            )
        else:
            self.current_result = self.solver.solve(
                state, recently_consumed=self._scene_consumed_items[1]
            )

        steps_len = len(self.current_result.steps)
        if state.mes_name != prev_mes:
            self.selected_step_idx = 0
        elif steps_len > 0:
            self.selected_step_idx = max(0, min(self.selected_step_idx, steps_len - 1))
        else:
            self.selected_step_idx = 0

        self._render_result(force=force)

    def _ui_signature(
        self, st: GameState, res: HintResult, mode: str, sel_idx: int, compact: bool
    ) -> tuple:
        steps_sig = tuple(
            (s.title, s.detail, s.bg_name, s.overlay_bg, s.tag, s.tag_kind, s.hotspot_id, s.repeat, s.debug_info)
            for s in res.steps
        )
        alerts_sig = tuple(
            (a.kind, a.badge, a.title, a.light_text, a.guide_text, a.debug_text, a.jewel_recommended)
            for a in res.branch_alerts
        )
        return (
            st.source,
            st.source_label,
            st.mes_name,
            st.items,
            res.scene_label,
            res.status_kind,
            res.summary,
            res.item_warning,
            res.item_warning_kind,
            res.item_warning_light,
            res.default_bg,
            res.default_overlay,
            steps_sig,
            alerts_sig,
            mode,
            sel_idx,
            compact,
        )

    def _render_result(self, force: bool = False) -> None:
        st = self.current_state
        res = self.current_result
        if st is None or res is None:
            return

        mode = self.spoiler_mode.get()
        compact = self.compact_var.get()
        sig = self._ui_signature(st, res, mode, self.selected_step_idx, compact)
        if not force and sig == self._last_ui_sig:
            return
        self._last_ui_sig = sig

        # Status badge
        if st.source == "live_ram":
            self.status_badge.configure(text="🟢 实时内存", bg=ACCENT_GREEN, fg=BG_CANVAS)
        elif st.source == "save_file":
            self.status_badge.configure(
                text=f"🟡 {st.source_label}", bg=ACCENT_YELLOW, fg=BG_CANVAS
            )
        else:
            self.status_badge.configure(text="⚪ 未连接", bg=ACCENT_RED, fg=BG_CANVAS)

        mes_tag = f" ({st.mes_name})" if st.mes_name else ""
        self.scene_label.configure(text=f"{res.scene_label}{mes_tag}")

        if mode == "light":
            if res.status_kind == "in_scene":
                self.summary_label.configure(
                    text="当前场景还有未完成的调查/互动链路，留意画面中可互动的对象即可推进。"
                )
            elif res.status_kind == "prereq_chain" and res.steps:
                _, _, first_sc = yuno_data.parse_script_identity(res.steps[0].scene_mes)
                last_title = res.steps[-1].title
                self.summary_label.configure(
                    text=f"轻度提示：请先前往【{first_sc}】完成遗漏的互动，之后（{last_title}）。"
                )
            else:
                self.summary_label.configure(text=res.summary)
        elif mode == "debug" and (st.has_inventory or st.items):
            inv_names = (
                "、".join(yuno_data.ITEM_NAMES.get(i, f"#{i}") for i in st.items)
                if st.items
                else "空"
            )
            self.summary_label.configure(text=f"{res.summary}\n当前背包：{inv_names}")
        else:
            self.summary_label.configure(text=res.summary)

        step: ActionStep | None = (
            res.steps[self.selected_step_idx]
            if (res.steps and 0 <= self.selected_step_idx < len(res.steps))
            else None
        )
        show_preview = (
            not compact
            and mode != "light"
            and step is not None
            and bool(step.rects)
            and bool(step.bg_name or res.default_bg)
        )
        if show_preview:
            if self.preview_container.winfo_manager() != "pack":
                self.preview_container.pack(before=self.list_container, padx=6, pady=3)
        else:
            if self.preview_container.winfo_manager() == "pack":
                self.preview_container.pack_forget()
        anchor_target = self.preview_container if show_preview else self.list_container

        if res.branch_alerts:
            a = res.branch_alerts[0]
            if a.kind == "item_pickup":
                b_bg, b_border, b_title_fg = "#1e3330", "#94e2d5", "#94e2d5"
            else:
                b_bg, b_border, b_title_fg = "#2d243b", "#cba6f7", "#cba6f7"
            self.branch_frame.configure(bg=b_bg, highlightbackground=b_border)
            self.branch_title_label.configure(bg=b_bg, fg=b_title_fg)
            self.branch_body_label.configure(bg=b_bg)

            jewel_tag = "  [💎 建议宝玉存档]" if a.jewel_recommended else ""
            if mode == "light":
                extra_light = ""
                if len(res.branch_alerts) > 1:
                    extra_light = "\n" + "\n".join(
                        f"{x.badge}：{x.light_text}" for x in res.branch_alerts[1:]
                    )
                self.branch_title_label.configure(text=f"{a.badge}{jewel_tag}")
                self.branch_body_label.configure(text=f"{a.light_text}{extra_light}")
            elif mode == "debug":
                extra = ""
                if len(res.branch_alerts) > 1:
                    extra = "\n" + "\n".join(
                        f"{x.badge} {x.title} ({x.debug_text})"
                        for x in res.branch_alerts[1:]
                    )
                self.branch_title_label.configure(text=f"{a.badge} {a.title}{jewel_tag}")
                self.branch_body_label.configure(
                    text=f"{a.guide_text}\n[分支调试] {a.debug_text}{extra}"
                )
            else:
                extra = ""
                if len(res.branch_alerts) > 1:
                    extra = "\n" + "\n".join(
                        f"{x.badge} {x.title}\n{x.guide_text}"
                        for x in res.branch_alerts[1:]
                    )
                self.branch_title_label.configure(text=f"{a.badge} {a.title}{jewel_tag}")
                self.branch_body_label.configure(text=f"{a.guide_text}{extra}")
            self.branch_frame.pack(
                before=anchor_target, fill=tk.X, padx=6, pady=(0, 3)
            )
        else:
            self.branch_frame.pack_forget()

        warn_text = (
            res.item_warning_light
            if mode == "light"
            else res.item_warning
        )
        if warn_text:
            if res.item_warning_kind in ("now_reachable", "same_route_missed"):
                w_bg, w_fg = "#3d2428", ACCENT_RED
            else:
                w_bg, w_fg = "#3b3220", ACCENT_YELLOW
            self.warning_frame.configure(bg=w_bg, highlightbackground=w_fg)
            self.warning_label.configure(text=warn_text, bg=w_bg, fg=w_fg)
            self.warning_frame.pack(
                before=anchor_target, fill=tk.X, padx=6, pady=(0, 3)
            )
        else:
            self.warning_frame.pack_forget()

        # Spoiler-protected Picross answer toggle (auto-hidden outside puzzle scenes, answer always hidden until clicked)
        up_mes = (st.mes_name or "").upper()
        is_picross_scene = (
            not compact
            and up_mes in ("CROSS.MES", "CROSMAIN.MES", "CROS_L.MES", "CROS_R.MES", "D_A16_01.MES", "D_C16_01.MES")
            and self.solver is not None
            and self.solver.get_picross_answers() is not None
        )
        if is_picross_scene:
            if up_mes == "CROS_L.MES":
                self._puzzle_side = "L"
            elif up_mes == "CROS_R.MES":
                self._puzzle_side = "R"
            self.puzzle_frame.pack(before=anchor_target, fill=tk.X, padx=6, pady=(0, 3))
            self._sync_puzzle_drawer()
        else:
            self._puzzle_revealed = False
            self.puzzle_answer_box.pack_forget()
            self.puzzle_frame.pack_forget()

        # Rebuild step cards cleanly
        for w in self._step_frames:
            w.destroy()
        self._step_frames.clear()

        if mode == "light":
            info_lbl = tk.Label(
                self.steps_inner,
                text="当前为「轻度提示」模式，已隐藏红框标注与具体次数。\n切换上方「操作指引」可查看精确红框和步骤。",
                font=(FONT_FAMILY, 8),
                fg=FG_MUTED,
                bg=BG_CARD,
                padx=10,
                pady=10,
                justify=tk.LEFT,
            )
            info_lbl.pack(fill=tk.X, pady=3)
            self._step_frames.append(info_lbl)
        elif not res.steps:
            empty_lbl = tk.Label(
                self.steps_inner,
                text="暂无需要额外点击的解谜步骤。",
                font=(FONT_FAMILY, 8),
                fg=FG_MUTED,
                bg=BG_CARD,
                padx=10,
                pady=10,
            )
            empty_lbl.pack(fill=tk.X, pady=3)
            self._step_frames.append(empty_lbl)
        else:
            for idx, step in enumerate(res.steps):
                is_sel = idx == self.selected_step_idx
                card = tk.Frame(
                    self.steps_inner,
                    bg=BG_CARD_SEL if is_sel else BG_CARD,
                    padx=8,
                    pady=6,
                    highlightbackground=ACCENT_BLUE if is_sel else BORDER_DIM,
                    highlightthickness=2 if is_sel else 1,
                    cursor="hand2",
                )
                card.pack(fill=tk.X, pady=2)

                t_lbl = tk.Label(
                    card,
                    text=f"{idx + 1}. {step.title}",
                    font=(FONT_FAMILY, 9, "bold"),
                    fg=ACCENT_BLUE if is_sel else FG_TEXT,
                    bg=card["bg"],
                    anchor="w",
                    justify=tk.LEFT,
                    wraplength=368,
                )
                t_lbl.pack(fill=tk.X)

                tag_lbl = None
                if step.tag:
                    tag_palette = {
                        "cross": ("#3d2847", "#e5b8f4"),
                        "exclusive": ("#43341d", "#f9e2af"),
                        "main": ("#1e3a2f", "#a6e3a1"),
                        "side": ("#2b2d3c", "#a6adc8"),
                    }
                    t_bg, t_fg = tag_palette.get(step.tag_kind, (BG_PANEL, FG_TEXT))
                    tag_lbl = tk.Label(
                        card,
                        text=step.tag,
                        font=(FONT_FAMILY, 8, "bold"),
                        fg=t_fg,
                        bg=t_bg,
                        padx=6,
                        pady=1,
                        anchor="w",
                    )
                    tag_lbl.pack(anchor="w", pady=(2, 0))

                d_lbl = tk.Label(
                    card,
                    text=step.detail,
                    font=(FONT_FAMILY, 8),
                    fg=FG_MUTED,
                    bg=card["bg"],
                    anchor="w",
                    justify=tk.LEFT,
                    wraplength=368,
                )
                d_lbl.pack(fill=tk.X, pady=(2, 0))

                if mode == "debug":
                    dbg_text = step.debug_info
                    if step.quote:
                        dbg_text += f"\n台词线索：{step.quote}"
                    g_lbl = tk.Label(
                        card,
                        text=dbg_text,
                        font=("Consolas", 8),
                        fg=ACCENT_YELLOW,
                        bg=card["bg"],
                        anchor="w",
                        justify=tk.LEFT,
                        wraplength=368,
                    )
                    g_lbl.pack(fill=tk.X, pady=(3, 0))
                    g_lbl.bind("<Button-1>", lambda _e, i=idx: self._select_step(i))

                card.bind("<Button-1>", lambda _e, i=idx: self._select_step(i))
                t_lbl.bind("<Button-1>", lambda _e, i=idx: self._select_step(i))
                if tag_lbl is not None:
                    tag_lbl.bind("<Button-1>", lambda _e, i=idx: self._select_step(i))
                d_lbl.bind("<Button-1>", lambda _e, i=idx: self._select_step(i))
                self._step_frames.append(card)

        if show_preview:
            self._render_preview(force=force)

    def _select_step(self, idx: int) -> None:
        self.selected_step_idx = idx
        self._render_result(force=False)

    def _map_rects_to_canvas(
        self,
        rects: list[tuple[int, int, int, int]],
        gx: int,
        gy: int,
        orig_w: int,
        orig_h: int,
        out_w: int,
        out_h: int,
        ox: int,
        oy: int,
    ) -> list[tuple[int, int, int, int]]:
        """Map 640x400 A6 coordinates (+12 cursor center) to preview canvas coords."""
        sx = out_w / orig_w
        sy = out_h / orig_h
        mapped: list[tuple[int, int, int, int]] = []
        for x1, y1, x2, y2 in rects:
            cx1 = ox + max(0, min(out_w, int(round((x1 + 12 - gx) * sx))))
            cy1 = oy + max(0, min(out_h, int(round((y1 + 12 - gy) * sy))))
            cx2 = ox + max(0, min(out_w, int(round((x2 + 12 - gx) * sx))))
            cy2 = oy + max(0, min(out_h, int(round((y2 + 12 - gy) * sy))))
            if cx2 > cx1 and cy2 > cy1:
                mapped.append((cx1, cy1, cx2, cy2))
        return mapped

    def _render_preview(self, force: bool = False) -> None:
        res = self.current_result
        if res is None or self.solver is None:
            return

        mode = self.spoiler_mode.get()
        step: ActionStep | None = None
        if res.steps and 0 <= self.selected_step_idx < len(res.steps):
            step = res.steps[self.selected_step_idx]

        bg_name = step.bg_name if step and step.bg_name else res.default_bg
        overlay_name = (
            step.overlay_bg
            if step and step.overlay_bg
            else (
                res.default_overlay
                if step is None or not step.bg_name or step.bg_name == res.default_bg
                else ""
            )
        )
        preview_sig = (
            bg_name,
            overlay_name,
            mode,
            self.selected_step_idx,
            tuple((s.bg_name, s.overlay_bg, tuple(s.rects), s.repeat, s.title) for s in res.steps),
        )
        if not force and preview_sig == self._last_preview_sig:
            return
        self._last_preview_sig = preview_sig

        self.preview_canvas.delete("all")
        if step is not None and mode != "light":
            self.caption_label.configure(
                text=f"当前选中：步骤 {self.selected_step_idx + 1} · {step.title}"
            )
        else:
            self.caption_label.configure(text="")

        if not bg_name:
            self.preview_canvas.create_text(
                PREVIEW_W // 2,
                PREVIEW_H // 2,
                text="暂无当前场景预览图",
                fill=FG_MUTED,
                font=(FONT_FAMILY, 9),
            )
            return

        gp8 = self.solver.get_gp8_scaled_ppm(
            bg_name, target_w=PREVIEW_W, target_h=PREVIEW_H, overlay_name=overlay_name
        )
        if gp8 is None:
            self.preview_canvas.create_text(
                PREVIEW_W // 2,
                PREVIEW_H // 2,
                text=f"无法加载背景 {bg_name}",
                fill=FG_MUTED,
                font=(FONT_FAMILY, 9),
            )
            return

        gx, gy, orig_w, orig_h, out_w, out_h, ppm_bytes = gp8
        ox = (PREVIEW_W - out_w) // 2
        oy = (PREVIEW_H - out_h) // 2
        self._photo_ref = tk.PhotoImage(data=ppm_bytes)
        self.preview_canvas.create_image(ox, oy, anchor="nw", image=self._photo_ref)

        if mode == "light" or step is None:
            return

        # Draw other steps sharing the same BG softly so user sees multi-step context
        for idx, other in enumerate(res.steps):
            if idx == self.selected_step_idx or not other.rects:
                continue
            if (other.bg_name or res.default_bg) != bg_name:
                continue
            omapped = self._map_rects_to_canvas(
                other.rects, gx, gy, orig_w, orig_h, out_w, out_h, ox, oy
            )
            if omapped:
                ux1 = min(r[0] for r in omapped)
                uy1 = min(r[1] for r in omapped)
                ux2 = max(r[2] for r in omapped)
                uy2 = max(r[3] for r in omapped)
                self.preview_canvas.create_rectangle(
                    ux1, uy1, ux2, uy2, outline=ACCENT_BLUE, width=1, dash=(3, 2)
                )
                self.preview_canvas.create_text(
                    min(PREVIEW_W - 10, ux1 + 8),
                    max(10, uy1 + 8),
                    text=str(idx + 1),
                    fill=ACCENT_BLUE,
                    font=(FONT_FAMILY, 8, "bold"),
                )

        if not step.rects:
            return

        mapped = self._map_rects_to_canvas(
            step.rects, gx, gy, orig_w, orig_h, out_w, out_h, ox, oy
        )
        if not mapped:
            return

        if len(mapped) > 1:
            for cx1, cy1, cx2, cy2 in mapped:
                self.preview_canvas.create_rectangle(
                    cx1, cy1, cx2, cy2, outline=ACCENT_YELLOW, width=1, dash=(3, 2)
                )

        ux1 = min(r[0] for r in mapped)
        uy1 = min(r[1] for r in mapped)
        ux2 = max(r[2] for r in mapped)
        uy2 = max(r[3] for r in mapped)

        # Double-stroke high-contrast highlight box
        self.preview_canvas.create_rectangle(
            ux1, uy1, ux2, uy2, outline="#ffffff", width=4
        )
        self.preview_canvas.create_rectangle(
            ux1, uy1, ux2, uy2, outline="#ff3b5c", width=2
        )

        badge_text = f"步骤 {self.selected_step_idx + 1} · 点此 ×{step.repeat}"
        badge_w = 108
        bx = max(4, min(PREVIEW_W - badge_w - 4, ux1))
        by = uy1 - 21 if uy1 >= 23 else min(PREVIEW_H - 21, uy2 + 3)
        self.preview_canvas.create_rectangle(
            bx, by, bx + badge_w, by + 18, fill="#ff3b5c", outline="#ffffff", width=1
        )
        self.preview_canvas.create_text(
            bx + badge_w // 2,
            by + 9,
            text=badge_text,
            fill="#ffffff",
            font=(FONT_FAMILY, 8, "bold"),
        )

    def _toggle_puzzle_answer(self) -> None:
        self._puzzle_revealed = not self._puzzle_revealed
        self._sync_puzzle_drawer()

    def _select_puzzle_side(self, side: str) -> None:
        self._puzzle_side = "R" if side == "R" else "L"
        self._sync_puzzle_drawer()

    def _sync_puzzle_drawer(self) -> None:
        if self._puzzle_revealed:
            self.puzzle_toggle_btn.configure(
                text="🔓 收起石棺数织答案", fg=ACCENT_YELLOW
            )
            if self.puzzle_answer_box.winfo_manager() != "pack":
                self.puzzle_answer_box.pack(fill=tk.X)
            self.puzzle_btn_l.configure(
                bg=ACCENT_BLUE if self._puzzle_side == "L" else BG_CARD,
                fg=BG_CANVAS if self._puzzle_side == "L" else FG_TEXT,
            )
            self.puzzle_btn_r.configure(
                bg=ACCENT_BLUE if self._puzzle_side == "R" else BG_CARD,
                fg=BG_CANVAS if self._puzzle_side == "R" else FG_TEXT,
            )
            self._draw_picross_grid()
        else:
            self.puzzle_toggle_btn.configure(
                text="🔒 查看石棺数织答案（点击展开，默认隐藏）", fg=ACCENT_BLUE
            )
            if self.puzzle_answer_box.winfo_manager() == "pack":
                self.puzzle_answer_box.pack_forget()

    def _draw_picross_grid(self) -> None:
        self.puzzle_canvas.delete("all")
        if not self.solver:
            return
        ans = self.solver.get_picross_answers()
        if not ans:
            return
        grid = ans[0] if self._puzzle_side == "L" else ans[1]
        margin = 24
        cell = 20
        for c in range(12):
            cx = margin + c * cell + cell // 2
            self.puzzle_canvas.create_text(
                cx, margin // 2, text=str(c + 1), fill=FG_MUTED, font=(FONT_FAMILY, 7)
            )
        for r in range(12):
            cy = margin + r * cell + cell // 2
            self.puzzle_canvas.create_text(
                margin // 2, cy, text=str(r + 1), fill=FG_MUTED, font=(FONT_FAMILY, 7)
            )
            for c in range(12):
                x1 = margin + c * cell
                y1 = margin + r * cell
                x2 = x1 + cell
                y2 = y1 + cell
                fill = ACCENT_BLUE if grid[r][c] else "#1e1e2e"
                self.puzzle_canvas.create_rectangle(
                    x1, y1, x2, y2, fill=fill, outline=BORDER_DIM, width=1
                )
        # Bold 4x4 guide lines for effortless visual counting
        end = margin + 12 * cell
        for k in (0, 4, 8, 12):
            pos = margin + k * cell
            w = 2 if k in (0, 12) else 1
            col = ACCENT_YELLOW if k in (4, 8) else FG_MUTED
            self.puzzle_canvas.create_line(pos, margin, pos, end, fill=col, width=w)
            self.puzzle_canvas.create_line(margin, pos, end, pos, fill=col, width=w)

    def _on_close(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except Exception:
                pass
        self._save_config()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    YunoHintApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
