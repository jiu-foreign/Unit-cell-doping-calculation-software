"""Main Tkinter window for the CellDopeEnum doping-configuration enumerator.

Design goals
------------
* A real desktop application: header, resizable split panes, ttk widgets,
  Microsoft YaHei UI font, DPI awareness, Chinese labels, keyboard-friendly.
* Never blocks: the engine runs in a subprocess handled by
  :class:`desktop.runner.EngineRunner`; every long operation is threaded.
* Works with ``pythonw`` (no console) and in a frozen distribution: the engine
  is always a separate process and its output is captured through pipes.
* Testable head-less: construct with a withdrawn ``Tk`` root and inject
  ``engine_cmd`` (see ``tests/test_desktop.py`` and ``desktop/_stub_engine.py``).
"""

from __future__ import annotations

import ctypes
import os
import queue
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

from . import __version__
from .engine import (
    EngineNotFound,
    PROJECT_ROOT,
    default_engine_cmd,
    engine_command_problem,
    format_command,
    open_in_explorer,
    open_with_default_app,
)
from .runner import EngineRunner, RunResult
from .summary import (
    CARD_TITLES,
    card_values,
    class_rows,
    config_rows,
    error_info,
    format_duration,
    format_number,
    load_summary,
    output_dir_from_summary,
    truncation_message,
    warnings_list,
)
from .validation import (
    COMPENSATION_CHOICES,
    DEFAULT_FORMATS,
    DOPANT_UNIT_CHOICES,
    FORMAT_LABELS,
    FORMAT_TOKENS,
    MAX_DOPANT_ROWS,
    build_command,
    default_output_dir,
    format_dopant_spec,
    output_dir_nonempty,
    unique_output_dir,
    validate_form,
    validate_output_dir,
)

APP_TITLE = "晶胞掺杂构型枚举器"
FONT_CANDIDATES = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "TkDefaultFont")
MUTED = "#667085"
DANGER = "#b42318"
CARD_BACKGROUND = "#f8fafc"
CARD_BORDER = "#d0d5dd"
PANEL_BACKGROUND = "#f2f4f7"


def enable_dpi_awareness() -> None:
    """Best-effort per-monitor DPI awareness (must run before creating Tk)."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # pragma: no cover - very old Windows
        pass


def _system_background() -> str:
    return "#f2f4f7"


class DesktopApp(ttk.Frame):
    """The complete desktop application UI.

    Parameters
    ----------
    master:
        Tk root (or a toplevel); tests pass a withdrawn ``tk.Tk()``.
    engine_cmd / engine_cwd:
        Override the engine command and working directory (tests inject
        ``desktop/_stub_engine.py``).  ``None`` means "resolve at run time" so
        tests and frozen builds both work.
    ask_overwrite:
        Callable ``(out_dir: Path) -> bool`` used when the output directory is
        non-empty.  Returning True means "overwrite", False means "auto-pick a
        new suffixed directory".  Defaults to a messagebox.
    messagebox_module / filedialog_module:
        Injectable dialogs for tests (default: tkinter modules).
    """

    def __init__(
        self,
        master: tk.Misc,
        *,
        engine_cmd: list[str] | None = None,
        engine_cwd: Path | str | None = None,
        project_root: Path | str | None = None,
        ask_overwrite=None,
        messagebox_module=None,
        filedialog_module=None,
    ) -> None:
        super().__init__(master)
        self.root = master if isinstance(master, tk.Tk) else master.winfo_toplevel()
        self.master_window = self.root
        self.project_root = Path(project_root) if project_root else PROJECT_ROOT
        self.engine_cmd = list(engine_cmd) if engine_cmd else None
        self.engine_cwd = Path(engine_cwd) if engine_cwd else self.project_root
        self.messagebox = messagebox_module or messagebox
        self.filedialog = filedialog_module or filedialog
        self.ask_overwrite = ask_overwrite
        self._closing = False

        # run state
        self._run_active = False
        self._run_started_at = 0.0
        self._timer_after_id: str | None = None
        self._poll_after_id: str | None = None
        self._events: queue.Queue = queue.Queue()
        self.runner = EngineRunner(self._events)
        self.last_command: list[str] = []
        self.last_out_dir: Path | None = None
        self.last_summary_path: Path | None = None
        self.last_summary: dict | None = None
        self.last_result: RunResult | None = None
        self.last_validation_errors: list[str] = []
        self._config_files: dict[str, list[str]] = {}
        self._card_vars: dict[str, tk.StringVar] = {}
        self._dopant_rows: list[dict] = []
        self._compensation_display_to_value = {
            label: value for value, label in COMPENSATION_CHOICES
        }
        self._unit_display_to_value = {label: value for value, label in DOPANT_UNIT_CHOICES}
        self._unit_value_to_display = {value: label for value, label in DOPANT_UNIT_CHOICES}

        self.font_family = "Microsoft YaHei UI"
        self._configure_styles()
        self._create_variables()
        self._build_ui()
        self._init_defaults()
        self._schedule_poll()

    # ------------------------------------------------------------------
    # construction helpers
    # ------------------------------------------------------------------
    def _pick_font_family(self) -> str:
        try:
            available = set(tkfont.families(self.root))
        except tk.TclError:  # pragma: no cover
            return "TkDefaultFont"
        for candidate in FONT_CANDIDATES:
            if candidate in available:
                return candidate
        return "TkDefaultFont"

    def _configure_styles(self) -> None:
        family = self._pick_font_family()
        self.font_family = family
        for name in (
            "TkDefaultFont",
            "TkTextFont",
            "TkMenuFont",
            "TkHeadingFont",
            "TkCaptionFont",
            "TkSmallCaptionFont",
            "TkIconFont",
            "TkTooltipFont",
        ):
            try:
                tkfont.nametofont(name).configure(family=family)
            except tk.TclError:  # pragma: no cover
                pass
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:  # pragma: no cover - non-Windows
            try:
                style.theme_use("clam")
            except tk.TclError:  # pragma: no cover
                pass
        style.configure(".", font=(family, 10))
        style.configure("TButton", padding=(9, 4))
        style.configure("Small.TButton", padding=(6, 2), font=(family, 9))
        style.configure("Run.TButton", padding=(18, 7), font=(family, 11, "bold"))
        style.configure("TNotebook.Tab", padding=(16, 6), font=(family, 10))
        style.configure("Treeview", rowheight=25, font=(family, 9))
        style.configure("Treeview.Heading", font=(family, 9, "bold"))
        style.configure("TLabelframe", padding=6)
        style.configure("TLabelframe.Label", font=(family, 10, "bold"), foreground="#17365d")
        self.style = style

    def _create_variables(self) -> None:
        self.structure_var = tk.StringVar(value="")
        self.cell_vars = [tk.StringVar(value="1") for _ in range(3)]
        self.auto_supercell_var = tk.BooleanVar(value=False)
        self.compensation_display_var = tk.StringVar(value=COMPENSATION_CHOICES[0][1])
        self.compensation_value = COMPENSATION_CHOICES[0][0]
        self.geometry_only_var = tk.BooleanVar(value=False)
        self.allow_sr2sio4_var = tk.BooleanVar(value=False)
        self.allow_extra_var = tk.BooleanVar(value=False)
        self.advanced_toggle_text = tk.StringVar(value="▾ 高级选项（一般保持默认即可）")
        self._advanced_open = True

        self.adv_max_output_var = tk.StringVar(value="")
        self.adv_skeleton_variants_var = tk.StringVar(value="3")
        self.adv_max_combinations_var = tk.StringVar(value="")
        self.adv_symprec_var = tk.StringVar(value="")
        self.adv_cn_cutoff_var = tk.StringVar(value="")
        self.adv_jobs_var = tk.StringVar(value="")
        self.format_vars = {token: tk.BooleanVar(value=True) for token in FORMAT_TOKENS}

        self.out_dir_var = tk.StringVar(value=str(default_output_dir(self.project_root)))
        self.status_var = tk.StringVar(value="就绪。填写左侧参数后点击“开始运行”。")
        self.elapsed_var = tk.StringVar(value="")
        self.log_autoscroll_var = tk.BooleanVar(value=True)

    # -- layout --------------------------------------------------------
    def _build_ui(self) -> None:
        self._build_header()
        self._build_action_bar()  # packed to the bottom first
        self._build_body()  # fills the remaining space
        try:
            self.configure(style="TFrame")
        except tk.TclError:  # pragma: no cover
            pass

    def _build_header(self) -> None:
        header = tk.Frame(self, bg="#17365d")
        header.pack(side="top", fill="x")
        row = tk.Frame(header, bg="#17365d")
        row.pack(fill="x", padx=16, pady=(10, 10))
        tk.Label(
            row,
            text=APP_TITLE,
            bg="#17365d",
            fg="white",
            font=(self.font_family, 17, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            row,
            text="对称性穷举 · 本地桌面版 · 无需联网",
            bg="#17365d",
            fg="#c7d7f0",
            font=(self.font_family, 10),
            anchor="w",
        ).pack(side="left", padx=(16, 0), pady=(6, 0))
        tk.Label(
            row,
            text=f"v{__version__}",
            bg="#17365d",
            fg="#c7d7f0",
            font=(self.font_family, 9),
            anchor="e",
        ).pack(side="right")
        self.header_frame = header

    def _build_body(self) -> None:
        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.pack(side="top", fill="both", expand=True, padx=10, pady=8)
        self.main_paned = paned

        left = ttk.Frame(paned)
        right = ttk.Frame(paned)
        paned.add(left, weight=0)
        paned.add(right, weight=1)
        self.left_panel = left
        self._build_left_panel(left)
        self._build_right_panel(right)
        # width preference for the settings pane.  The window may still be
        # un-mapped / not yet maximized when this runs, in which case
        # ``sashpos`` is clamped and later reset; retry on <Configure> and at a
        # few delays until the panedwindow has its real width.
        self._sash_initialized = False
        try:
            left.configure(width=470)
            self.main_paned.bind("<Configure>", self._on_paned_configure, add="+")
            for delay in (80, 250, 600, 1200):
                self.root.after(delay, self._place_sash)
        except tk.TclError:  # pragma: no cover
            pass

    def _on_paned_configure(self, _event=None) -> None:
        if not getattr(self, "_sash_initialized", True):
            self._place_sash()

    def _place_sash(self) -> None:
        if self._closing or getattr(self, "_sash_initialized", False):
            return
        try:
            if self.main_paned.winfo_width() < 600:
                return
            self.main_paned.sashpos(0, 468)
            self._sash_initialized = True
        except tk.TclError:
            pass

    def _make_scrollable(self, parent: tk.Misc, *, background: str | None = None):
        """Return ``(canvas, inner_frame)`` for a vertically scrollable area."""
        bg = background or _system_background()
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True)
        canvas = tk.Canvas(
            container,
            borderwidth=0,
            highlightthickness=0,
            background=bg,
        )
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        inner = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _on_inner_configure(_event=None):
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
            except tk.TclError:
                pass

        def _on_canvas_configure(event):
            try:
                canvas.itemconfigure(window_id, width=event.width)
            except tk.TclError:
                pass

        inner.bind("<Configure>", _on_inner_configure)
        canvas.bind("<Configure>", _on_canvas_configure)

        def _on_mousewheel(event):
            if self._closing:
                return
            delta = int(-event.delta / 120) if abs(event.delta) >= 120 else (-1 if event.delta > 0 else 1)
            if delta:
                try:
                    canvas.yview_scroll(delta, "units")
                except tk.TclError:
                    pass

        def _bind_wheel(_event=None):
            canvas.bind_all("<MouseWheel>", _on_mousewheel)

        def _unbind_wheel(_event=None):
            canvas.unbind_all("<MouseWheel>")

        container.bind("<Enter>", _bind_wheel)
        container.bind("<Leave>", _unbind_wheel)
        return canvas, inner

    def _build_left_panel(self, parent: ttk.Frame) -> None:
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        canvas, inner = self._make_scrollable(parent)
        self.left_canvas = canvas
        self.left_inner = inner
        for build in (
            self._build_structure_section,
            self._build_supercell_section,
            self._build_dopant_section,
            self._build_compensation_section,
            self._build_advanced_section,
            self._build_output_section,
        ):
            build(inner)
        ttk.Frame(inner).pack(fill="both", expand=True, pady=(0, 6))

    # -- left: structure -------------------------------------------------
    def _build_structure_section(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text=" 1. 未掺杂结构 ", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        entry_row = ttk.Frame(frame)
        entry_row.pack(fill="x")
        self.structure_entry = ttk.Entry(entry_row, textvariable=self.structure_var)
        self.structure_entry.pack(side="left", fill="x", expand=True)
        button_row = ttk.Frame(frame)
        button_row.pack(fill="x", pady=(7, 0))
        self.browse_file_button = ttk.Button(
            button_row, text="浏览文件…", command=self.browse_structure_file
        )
        self.browse_file_button.pack(side="left")
        self.browse_dir_button = ttk.Button(
            button_row, text="浏览目录…", command=self.browse_structure_dir
        )
        self.browse_dir_button.pack(side="left", padx=(6, 0))
        ttk.Label(
            frame,
            text="支持 .xsd / .cif；选择目录时，引擎会自动使用目录中唯一的 .xsd（或唯一的 .cif）。",
            foreground=MUTED,
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(7, 0))

    # -- left: supercell -------------------------------------------------
    def _build_supercell_section(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text=" 2. 超晶胞 ", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        self.cell_spins: list[ttk.Spinbox] = []
        for index, axis in enumerate(("a", "b", "c")):
            ttk.Label(row, text=f"{axis}：").pack(side="left")
            spin = ttk.Spinbox(
                row,
                from_=1,
                to=20,
                width=6,
                textvariable=self.cell_vars[index],
            )
            spin.pack(side="left", padx=(4, 16))
            self.cell_spins.append(spin)
        self.auto_supercell_check = ttk.Checkbutton(
            frame,
            text="按输入浓度自动扩胞（只给 at% 时推荐；由引擎选择满足容差的最小超胞）",
            variable=self.auto_supercell_var,
            command=self._on_auto_supercell_toggle,
        )
        self.auto_supercell_check.pack(fill="x", pady=(7, 0))
        ttk.Label(
            frame,
            text=(
                "手动模式：直接指定 a/b/c 扩胞倍数与掺杂个数。\n"
                "自动模式：只填掺杂元素的 at% 浓度，程序自动搜索超胞并报告实际浓度偏差。\n"
                "扩胞倍数范围 1–20；大超胞建议设置“最大输出构型数”。"
            ),
            foreground=MUTED,
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(4, 0))

    def _on_auto_supercell_toggle(self) -> None:
        state = "disabled" if self.auto_supercell_var.get() else "normal"
        for spin in self.cell_spins:
            spin.configure(state=state)

    # -- left: dopants ---------------------------------------------------
    def _build_dopant_section(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text=" 3. 掺杂元素（替可替代位点） ", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        self.dopant_section = frame

        header = ttk.Frame(frame)
        header.pack(fill="x")
        header_columns = (("元素", 0, 1), ("价态", 1, 0), ("掺杂量", 2, 0), ("单位", 3, 0), ("", 4, 0))
        for text, column, weight in header_columns:
            header.columnconfigure(column, weight=weight)
            label = ttk.Label(header, text=text, foreground=MUTED, font=(self.font_family, 9))
            label.grid(row=0, column=column, sticky="w", padx=2)

        self.dopant_rows_frame = ttk.Frame(frame)
        self.dopant_rows_frame.pack(fill="x", pady=(4, 0))

        button_row = ttk.Frame(frame)
        button_row.pack(fill="x", pady=(8, 0))
        self.add_dopant_button = ttk.Button(
            button_row, text="＋ 添加掺杂元素", command=self.add_dopant_row_clicked
        )
        self.add_dopant_button.pack(side="left")
        self.remove_dopant_button = ttk.Button(
            button_row, text="－ 移除末行", command=self.remove_last_dopant_row
        )
        self.remove_dopant_button.pack(side="left", padx=(6, 0))
        ttk.Label(
            frame,
            text="个数模式：Eu3+=2 表示 2 个 Eu 替可替代位点；at% 模式：相对超胞内全部可替代位点取整换算。",
            foreground=MUTED,
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(7, 0))

    def add_dopant_row(
        self,
        element: str = "",
        valence: str = "",
        value: str = "",
        unit: str = "count",
    ) -> dict | None:
        """Create one dopant row and return its widget/state dict."""
        if len(self._dopant_rows) >= MAX_DOPANT_ROWS:
            self._error_dialog("参数过多", f"最多支持 {MAX_DOPANT_ROWS} 行掺杂设置。")
            return None
        unit = unit if unit in self._unit_value_to_display else "count"
        row_frame = ttk.Frame(self.dopant_rows_frame)
        row_frame.pack(fill="x", pady=2)
        row_frame.columnconfigure(0, weight=1)
        for column, minsize, weight in ((1, 46, 0), (2, 60, 0), (3, 138, 0), (4, 30, 0)):
            row_frame.columnconfigure(column, minsize=minsize, weight=weight)

        element_var = tk.StringVar(value=element)
        valence_var = tk.StringVar(value=valence)
        value_var = tk.StringVar(value=value)
        unit_var = tk.StringVar(value=self._unit_value_to_display[unit])

        element_entry = ttk.Entry(row_frame, textvariable=element_var, width=7)
        element_entry.grid(row=0, column=0, sticky="ew", padx=(2, 4))
        valence_entry = ttk.Entry(row_frame, textvariable=valence_var, width=4)
        valence_entry.grid(row=0, column=1, sticky="ew", padx=4)
        value_entry = ttk.Entry(row_frame, textvariable=value_var, width=7)
        value_entry.grid(row=0, column=2, sticky="ew", padx=4)
        unit_combo = ttk.Combobox(
            row_frame,
            textvariable=unit_var,
            values=[label for _value, label in DOPANT_UNIT_CHOICES],
            state="readonly",
            width=14,
        )
        unit_combo.grid(row=0, column=3, sticky="ew", padx=4)

        row: dict = {
            "frame": row_frame,
            "element_var": element_var,
            "valence_var": valence_var,
            "value_var": value_var,
            "unit_var": unit_var,
            "element_entry": element_entry,
            "valence_entry": valence_entry,
            "value_entry": value_entry,
            "unit_combo": unit_combo,
        }
        remove_button = ttk.Button(
            row_frame,
            text="✕",
            width=2,
            style="Small.TButton",
            command=lambda: self.remove_dopant_row(row),
        )
        remove_button.grid(row=0, column=4, padx=(4, 0))
        row["remove_button"] = remove_button
        self._dopant_rows.append(row)
        return row

    def add_dopant_row_clicked(self) -> None:
        self.add_dopant_row()

    def remove_dopant_row(self, row) -> None:
        """Remove a dopant row (dict or index); keeps at least one row."""
        if isinstance(row, int):
            if not (0 <= row < len(self._dopant_rows)):
                return
            row = self._dopant_rows[row]
        if row not in self._dopant_rows:
            return
        if len(self._dopant_rows) <= 1:
            for key in ("element_var", "valence_var", "value_var"):
                row[key].set("")
            row["unit_var"].set(self._unit_value_to_display["count"])
            return
        index = self._dopant_rows.index(row)
        row["frame"].destroy()
        self._dopant_rows.pop(index)
        self._relayout_dopant_rows()

    def remove_last_dopant_row(self) -> None:
        if self._dopant_rows:
            self.remove_dopant_row(self._dopant_rows[-1])

    def _relayout_dopant_rows(self) -> None:
        for row in self._dopant_rows:
            try:
                row["frame"].pack_forget()
                row["frame"].pack(fill="x", pady=2)
            except tk.TclError:  # pragma: no cover
                pass

    def get_dopant_rows(self) -> list[dict]:
        rows = []
        for row in self._dopant_rows:
            rows.append(
                {
                    "element": row["element_var"].get().strip(),
                    "valence": row["valence_var"].get().strip(),
                    "value": row["value_var"].get().strip(),
                    "unit": self._unit_display_to_value.get(
                        row["unit_var"].get(), "count"
                    ),
                }
            )
        return rows

    # -- left: compensation ----------------------------------------------
    def _build_compensation_section(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text=" 4. 电荷补偿 ", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        self.compensation_section = frame
        self.compensation_combo = ttk.Combobox(
            frame,
            textvariable=self.compensation_display_var,
            values=[label for _value, label in COMPENSATION_CHOICES],
            state="readonly",
        )
        self.compensation_combo.pack(fill="x")
        self.compensation_combo.bind("<<ComboboxSelected>>", self._on_compensation_changed)
        ttk.Label(
            frame,
            text="空位补偿按 2 个 +1 价掺杂剂 : 1 个 Sr 空位保持电中性；Li/Na/K 为 +1 共掺。",
            foreground=MUTED,
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(7, 0))
        self.compensation_warning = tk.Label(
            frame,
            text="",
            bg=PANEL_BACKGROUND,
            fg=DANGER,
            font=(self.font_family, 9),
            wraplength=400,
            justify="left",
        )

    def set_compensation(self, value: str) -> None:
        """Programmatically select a compensation scheme by internal value."""
        for candidate, label in COMPENSATION_CHOICES:
            if candidate == value:
                self.compensation_display_var.set(label)
                self.compensation_value = value
                self._update_compensation_warning()
                return
        raise ValueError(f"unknown compensation: {value}")

    def _on_compensation_changed(self, _event=None) -> None:
        display = self.compensation_display_var.get()
        self.compensation_value = self._compensation_display_to_value.get(display, "vacancy")
        self._update_compensation_warning()

    def _update_compensation_warning(self) -> None:
        warning = None
        if self.compensation_value == "none" and not self.geometry_only_var.get():
            warning = (
                "“不补偿”会产生非中性模型：必须同时在高级选项勾选“仅几何(geometry-only)”，"
                "否则本次运行会被拦截。若高级选项是收起状态，已为你展开。"
            )
            if not self._advanced_open:
                self.toggle_advanced(True)
        if warning:
            self.compensation_warning.configure(text=warning)
            self.compensation_warning.pack(fill="x", pady=(6, 0))
        else:
            self.compensation_warning.pack_forget()

    # -- left: advanced --------------------------------------------------
    def _build_advanced_section(self, parent: ttk.Frame) -> None:
        container = ttk.Frame(parent)
        container.pack(fill="x", pady=(0, 10))
        self.advanced_container = container
        self.advanced_toggle_button = ttk.Button(
            container,
            textvariable=self.advanced_toggle_text,
            command=lambda: self.toggle_advanced(not self._advanced_open),
            style="Small.TButton",
        )
        self.advanced_toggle_button.pack(fill="x")
        self.advanced_frame = ttk.LabelFrame(container, text=" 高级选项 ", padding=10)
        self.advanced_frame.pack(fill="x", pady=(4, 0))

        grid = self.advanced_frame
        grid.columnconfigure(0, weight=0)
        grid.columnconfigure(1, weight=1)
        self.advanced_entries: dict[str, ttk.Entry] = {}
        advanced_fields = (
            ("max_output", "最大输出构型数", "留空=全量输出"),
            ("skeleton_variants", "类骨架每向量结构数", "默认 3；1=旧行为"),
            ("max_combinations", "最大组合数", "留空=1e7"),
            ("symprec", "对称性容差 symprec", "留空=1e-3 Å"),
            ("cn_cutoff", "Sr-O 配位数截断", "留空=3.05 Å"),
            ("jobs", "线程数", "留空=自动"),
        )
        row_index = 0
        for key, label, hint in advanced_fields:
            ttk.Label(grid, text=label).grid(
                row=row_index, column=0, sticky="e", padx=(0, 8), pady=3
            )
            field_frame = ttk.Frame(grid)
            field_frame.grid(row=row_index, column=1, sticky="ew", pady=3)
            entry = ttk.Entry(field_frame, width=12)
            entry.pack(side="left")
            ttk.Label(
                field_frame, text=hint, foreground=MUTED, font=(self.font_family, 8)
            ).pack(side="left", padx=(6, 0))
            self.advanced_entries[key] = entry
            row_index += 1
        self.advanced_entries["max_output"].configure(textvariable=self.adv_max_output_var)
        self.advanced_entries["skeleton_variants"].configure(
            textvariable=self.adv_skeleton_variants_var
        )
        self.advanced_entries["max_combinations"].configure(
            textvariable=self.adv_max_combinations_var
        )
        self.advanced_entries["symprec"].configure(textvariable=self.adv_symprec_var)
        self.advanced_entries["cn_cutoff"].configure(textvariable=self.adv_cn_cutoff_var)
        self.advanced_entries["jobs"].configure(textvariable=self.adv_jobs_var)

        ttk.Label(grid, text="输出格式").grid(
            row=row_index, column=0, sticky="e", padx=(0, 8), pady=3
        )
        format_frame = ttk.Frame(grid)
        format_frame.grid(row=row_index, column=1, sticky="w", pady=3)
        self.format_checkbuttons: dict[str, ttk.Checkbutton] = {}
        for token in FORMAT_TOKENS:
            check = ttk.Checkbutton(
                format_frame,
                text=FORMAT_LABELS.get(token, token.upper()),
                variable=self.format_vars[token],
            )
            check.pack(side="left", padx=(0, 10))
            self.format_checkbuttons[token] = check
        row_index += 1

        flags_frame = ttk.Frame(grid)
        flags_frame.grid(row=row_index, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.geometry_only_check = ttk.Checkbutton(
            flags_frame,
            text="仅几何（允许非中性模型）",
            variable=self.geometry_only_var,
            command=self._update_compensation_warning,
        )
        self.geometry_only_check.pack(anchor="w")
        self.allow_sr2sio4_check = ttk.Checkbutton(
            flags_frame, text="允许 Sr2SiO4 基体", variable=self.allow_sr2sio4_var
        )
        self.allow_sr2sio4_check.pack(anchor="w")
        self.allow_extra_check = ttk.Checkbutton(
            flags_frame, text="忽略输入中的额外元素", variable=self.allow_extra_var
        )
        self.allow_extra_check.pack(anchor="w")
        ttk.Label(
            grid,
            text="只有与引擎默认值不同的选项才会传给引擎。",
            foreground=MUTED,
            font=(self.font_family, 8),
        ).grid(row=row_index + 1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        self.geometry_only_var.trace_add("write", lambda *_args: self._update_compensation_warning())

    def toggle_advanced(self, show: bool | None = None) -> None:
        if show is None:
            show = not self._advanced_open
        self._advanced_open = bool(show)
        if self._advanced_open:
            self.advanced_frame.pack(fill="x", pady=(4, 0))
            self.advanced_toggle_text.set("▾ 高级选项（一般保持默认即可）")
        else:
            self.advanced_frame.pack_forget()
            self.advanced_toggle_text.set("▸ 高级选项（一般保持默认即可）")

    # -- left: output dir ------------------------------------------------
    def _build_output_section(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text=" 5. 输出目录 ", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        self.output_section = frame
        row = ttk.Frame(frame)
        row.pack(fill="x")
        self.out_dir_entry = ttk.Entry(row, textvariable=self.out_dir_var)
        self.out_dir_entry.pack(side="left", fill="x", expand=True)
        self.browse_output_button = ttk.Button(
            row, text="浏览…", command=self.browse_output_dir
        )
        self.browse_output_button.pack(side="left", padx=(6, 0))
        ttk.Label(
            frame,
            text="默认 runs/desktop_<时间戳>。若目录已存在且非空，会询问覆盖或自动换用带序号的新目录，"
            "绝不静默删除已有结果。",
            foreground=MUTED,
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(7, 0))

    # -- right: notebook -------------------------------------------------
    def _build_right_panel(self, parent: ttk.Frame) -> None:
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        notebook = ttk.Notebook(parent)
        notebook.grid(row=0, column=0, sticky="nsew")
        self.tabs = notebook

        self.log_tab = ttk.Frame(notebook, padding=6)
        self.results_tab = ttk.Frame(notebook, padding=6)
        self.classes_tab = ttk.Frame(notebook, padding=6)
        self.configs_tab = ttk.Frame(notebook, padding=6)
        notebook.add(self.log_tab, text="运行日志")
        notebook.add(self.results_tab, text="结果")
        notebook.add(self.classes_tab, text="掺杂位点")
        notebook.add(self.configs_tab, text="构型列表")
        self._build_log_tab(self.log_tab)
        self._build_results_tab(self.results_tab)
        self._build_classes_tab(self.classes_tab)
        self._build_configs_tab(self.configs_tab)

    def _build_log_tab(self, parent: ttk.Frame) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill="x", pady=(0, 5))
        self.clear_log_button = ttk.Button(
            toolbar, text="清空日志", style="Small.TButton", command=self.clear_log
        )
        self.clear_log_button.pack(side="left")
        self.autoscroll_check = ttk.Checkbutton(
            toolbar, text="自动滚动", variable=self.log_autoscroll_var
        )
        self.autoscroll_check.pack(side="left", padx=(10, 0))
        ttk.Label(
            toolbar,
            text="引擎输出实时显示；完整日志同时写入 <输出目录>/desktop.log",
            foreground=MUTED,
            font=(self.font_family, 8),
        ).pack(side="right")

        text_frame = ttk.Frame(parent)
        text_frame.pack(fill="both", expand=True)
        text_frame.rowconfigure(0, weight=1)
        text_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            text_frame,
            wrap="none",
            state="disabled",
            font=(self.font_family, 9),
            background="#0f172a",
            foreground="#d6e0f0",
            insertbackground="#d6e0f0",
            relief="flat",
            borderwidth=0,
            padx=8,
            pady=6,
        )
        y_scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self.log_text.yview)
        x_scroll = ttk.Scrollbar(text_frame, orient="horizontal", command=self.log_text.xview)
        self.log_text.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.log_text.tag_configure("error", foreground="#ff8a80")
        self.log_text.tag_configure("warning", foreground="#ffd28a")
        self.log_text.tag_configure("command", foreground="#8ab4f8")
        self.log_text.tag_configure("muted", foreground="#9aa7bd")
        self.log_text.tag_configure("success", foreground="#8ce99a")

    def _build_results_tab(self, parent: ttk.Frame) -> None:
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        _canvas, inner = self._make_scrollable(parent, background=_system_background())
        self.results_canvas = _canvas
        inner.columnconfigure(0, weight=1)

        self.results_placeholder = ttk.Label(
            inner,
            text="尚未运行。\n\n在左侧选择未掺杂结构、调整掺杂元素与超晶胞，然后点击底部的“开始运行”。",
            foreground=MUTED,
            justify="center",
            font=(self.font_family, 11),
        )
        self.results_placeholder.grid(row=0, column=0, sticky="nsew", padx=24, pady=48)

        body = ttk.Frame(inner)
        body.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        body.columnconfigure(0, weight=1)
        body.grid_remove()
        self.results_body = body

        self.result_meta_label = ttk.Label(
            body,
            text="",
            foreground=MUTED,
            font=(self.font_family, 9),
            wraplength=860,
            justify="left",
        )
        self.result_meta_label.grid(row=0, column=0, sticky="ew", padx=6, pady=(2, 8))

        cards = ttk.Frame(body)
        cards.grid(row=1, column=0, sticky="ew", padx=2, pady=(0, 8))
        self.cards_frame = cards
        for index, (key, title) in enumerate(CARD_TITLES):
            cards.columnconfigure(index % 5, weight=1, uniform="cards")
            card = self._make_card(cards, key, title)
            card.grid(
                row=index // 5,
                column=index % 5,
                sticky="nsew",
                padx=4,
                pady=4,
            )

        self.truncation_label = tk.Label(
            body,
            text="",
            bg="#fef3f2",
            fg=DANGER,
            font=(self.font_family, 9, "bold"),
            wraplength=840,
            justify="left",
            anchor="w",
            padx=10,
            pady=8,
            highlightbackground="#fda29b",
            highlightthickness=1,
        )

        error_frame = tk.Frame(
            body,
            bg="#fef3f2",
            highlightbackground="#fda29b",
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        self.error_frame = error_frame
        self.error_code_label = tk.Label(
            error_frame,
            text="",
            bg="#fef3f2",
            fg=DANGER,
            font=(self.font_family, 11, "bold"),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        self.error_code_label.pack(fill="x")
        self.error_message_label = tk.Label(
            error_frame,
            text="",
            bg="#fef3f2",
            fg="#7a271a",
            font=(self.font_family, 9),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        self.error_message_label.pack(fill="x", pady=(4, 0))
        self.error_hint_label = tk.Label(
            error_frame,
            text="",
            bg="#fef3f2",
            fg=MUTED,
            font=(self.font_family, 9),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        self.error_hint_label.pack(fill="x", pady=(4, 0))

        warnings_frame = ttk.LabelFrame(body, text=" 警告 / 提示 ", padding=6)
        self.warnings_frame = warnings_frame
        self.warnings_text = tk.Text(
            warnings_frame,
            height=5,
            wrap="word",
            state="disabled",
            relief="flat",
            background="#fcfcfd",
            font=(self.font_family, 9),
        )
        self.warnings_text.pack(fill="both", expand=True)

    def _make_card(self, parent: ttk.Frame, key: str, title: str) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=CARD_BACKGROUND,
            highlightbackground=CARD_BORDER,
            highlightthickness=1,
            bd=0,
        )
        tk.Label(
            card,
            text=title,
            bg=CARD_BACKGROUND,
            fg=MUTED,
            font=(self.font_family, 9),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(7, 0))
        value_var = tk.StringVar(value="-")
        tk.Label(
            card,
            textvariable=value_var,
            bg=CARD_BACKGROUND,
            fg="#101828",
            font=(self.font_family, 14, "bold"),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(1, 8))
        self._card_vars[key] = value_var
        return card

    def _build_classes_tab(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="按 spglib 对称性识别出的母体可替代位点类别（配位数与母体–O 键长统计）。",
            foreground=MUTED,
            font=(self.font_family, 9),
        ).pack(fill="x", pady=(0, 5))
        tree_frame = ttk.Frame(parent)
        tree_frame.pack(fill="both", expand=True)
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        columns = ("class", "wyckoff", "multiplicity", "cn", "mean", "min", "max")
        self.classes_tree = ttk.Treeview(
            tree_frame, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "class": "位点类别",
            "wyckoff": "Wyckoff",
            "multiplicity": "多重度",
            "cn": "配位数",
            "mean": "平均 Sr–O (Å)",
            "min": "最短 (Å)",
            "max": "最长 (Å)",
        }
        widths = {
            "class": 100,
            "wyckoff": 110,
            "multiplicity": 100,
            "cn": 80,
            "mean": 140,
            "min": 110,
            "max": 110,
        }
        for column in columns:
            self.classes_tree.heading(column, text=headings[column])
            self.classes_tree.column(column, width=widths[column], anchor="center")
        y_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.classes_tree.yview)
        self.classes_tree.configure(yscrollcommand=y_scroll.set)
        self.classes_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")

    def _build_configs_tab(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="每行对应一套已写出的构型。双击一行可在资源管理器中定位该构型的结构文件。",
            foreground=MUTED,
            font=(self.font_family, 9),
        ).pack(fill="x", pady=(0, 5))
        tree_frame = ttk.Frame(parent)
        tree_frame.pack(fill="both", expand=True)
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        columns = ("id", "signature", "formula", "spacegroup", "net_charge", "degeneracy")
        self.configs_tree = ttk.Treeview(
            tree_frame, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "id": "ID",
            "signature": "构型签名",
            "formula": "化学式",
            "spacegroup": "剩余对称性",
            "net_charge": "净电荷",
            "degeneracy": "简并度",
        }
        widths = {
            "id": 70,
            "signature": 160,
            "formula": 180,
            "spacegroup": 150,
            "net_charge": 100,
            "degeneracy": 90,
        }
        for column in columns:
            self.configs_tree.heading(column, text=headings[column])
            self.configs_tree.column(column, width=widths[column], anchor="center")
        y_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.configs_tree.yview)
        self.configs_tree.configure(yscrollcommand=y_scroll.set)
        self.configs_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        self.configs_tree.bind("<Double-1>", self._on_config_double_click)

    # -- bottom action bar ----------------------------------------------
    def _build_action_bar(self) -> None:
        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x")
        ttk.Separator(bar, orient="horizontal").pack(fill="x")
        row = ttk.Frame(bar, padding=(12, 8, 12, 4))
        row.pack(fill="x")

        self.run_button = ttk.Button(
            row,
            text="▶ 开始运行",
            style="Run.TButton",
            command=self.start_run,
        )
        self.run_button.pack(side="left")
        self.cancel_button = ttk.Button(
            row,
            text="■ 取消",
            style="Small.TButton",
            command=self.cancel_run,
            state="disabled",
        )
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.progressbar = ttk.Progressbar(row, mode="indeterminate", length=130)
        self.progressbar.pack(side="left", padx=(14, 6))
        self.elapsed_label = ttk.Label(
            row, textvariable=self.elapsed_var, foreground=MUTED, width=16
        )
        self.elapsed_label.pack(side="left")

        ttk.Separator(row, orient="vertical").pack(side="left", fill="y", padx=10)
        self.action_buttons: dict[str, ttk.Button] = {}
        actions = (
            ("open_output", "打开输出目录", self.open_output_dir),
            ("open_report", "打开报告", self.open_report),
            ("open_csv", "打开 configurations.csv", self.open_csv),
            ("copy_command", "复制运行命令", self.copy_command),
            ("open_log", "打开运行日志", self.open_log),
        )
        for key, label, command in actions:
            button = ttk.Button(row, text=label, style="Small.TButton", command=command)
            button.pack(side="left", padx=(0, 5))
            button.state(["disabled"])
            self.action_buttons[key] = button
        self.clear_log_button_bottom = ttk.Button(
            row, text="清空日志", style="Small.TButton", command=self.clear_log
        )
        self.clear_log_button_bottom.pack(side="right")

        status_row = ttk.Frame(bar, padding=(12, 0, 12, 7))
        status_row.pack(fill="x")
        self.status_label = ttk.Label(
            status_row, textvariable=self.status_var, foreground=MUTED
        )
        self.status_label.pack(side="left")
        ttk.Label(
            status_row,
            text="提示：双击“构型列表”中的行可定位结构文件；Ctrl+A 可全选日志文本。",
            foreground="#98a2b3",
            font=(self.font_family, 8),
        ).pack(side="right")
        self.action_bar = bar

    # ------------------------------------------------------------------
    # defaults / dialogs
    # ------------------------------------------------------------------
    def _init_defaults(self) -> None:
        self.structure_var.set("")
        self.add_dopant_row("Eu", "3", "2", "count")
        self.add_dopant_row("Ba", "2", "2", "count")
        self._update_compensation_warning()
        self.toggle_advanced(True)
        self._append_log("欢迎使用 晶胞掺杂构型枚举器桌面版。")
        self._append_log("1) 选择未掺杂 .xsd/.cif 文件或目录  2) 设置超晶胞与掺杂  3) 点击“开始运行”。")
        self._append_log("提示：本程序完全本地运行，不使用浏览器、不联网、不依赖 MS/COM。")
        self._append_log("=" * 70)

    def _error_dialog(self, title: str, message: str) -> None:
        try:
            self.messagebox.showerror(title, message, parent=self.root)
        except tk.TclError:  # pragma: no cover
            pass

    def _info_dialog(self, title: str, message: str) -> None:
        try:
            self.messagebox.showinfo(title, message, parent=self.root)
        except tk.TclError:  # pragma: no cover
            pass

    def _ask_yes_no(self, title: str, message: str) -> bool:
        try:
            return bool(self.messagebox.askyesno(title, message, parent=self.root))
        except tk.TclError:  # pragma: no cover
            return False

    def _show_validation_errors(self, errors: list[str]) -> None:
        self.last_validation_errors = list(errors)
        text = "\n".join(f"• {item}" for item in errors[:10])
        if len(errors) > 10:
            text += f"\n… 其余 {len(errors) - 10} 条略。"
        self._append_log("[桌面端] 输入校验未通过：")
        for item in errors:
            self._append_log(f"  - {item}")
        self.status_var.set("输入校验未通过，请根据提示修改。")
        self._error_dialog("请检查输入", text)

    # ------------------------------------------------------------------
    # browse handlers
    # ------------------------------------------------------------------
    def browse_structure_file(self) -> None:
        try:
            filename = self.filedialog.askopenfilename(
                parent=self.root,
                title="选择未掺杂结构文件",
                initialdir=str(self.project_root),
                filetypes=(
                    ("结构文件", "*.xsd *.cif"),
                    ("Materials Studio (*.xsd)", "*.xsd"),
                    ("CIF (*.cif)", "*.cif"),
                    ("所有文件", "*.*"),
                ),
            )
        except tk.TclError:  # pragma: no cover
            return
        if filename:
            self.structure_var.set(filename)

    def browse_structure_dir(self) -> None:
        try:
            directory = self.filedialog.askdirectory(
                parent=self.root,
                title="选择包含未掺杂结构的目录",
                initialdir=str(self.project_root / "examples")
                if (self.project_root / "examples").is_dir()
                else str(self.project_root),
                mustexist=True,
            )
        except tk.TclError:  # pragma: no cover
            return
        if directory:
            self.structure_var.set(directory)

    def browse_output_dir(self) -> None:
        initial = self.project_root / "runs"
        try:
            directory = self.filedialog.askdirectory(
                parent=self.root,
                title="选择输出目录",
                initialdir=str(initial if initial.is_dir() else self.project_root),
                mustexist=False,
            )
        except tk.TclError:  # pragma: no cover
            return
        if directory:
            self.out_dir_var.set(directory)

    # ------------------------------------------------------------------
    # form state / validation
    # ------------------------------------------------------------------
    def collect_state(self) -> dict:
        return {
            "structure": self.structure_var.get(),
            "supercell": [var.get() for var in self.cell_vars],
            "auto_supercell": bool(self.auto_supercell_var.get()),
            "dopants": self.get_dopant_rows(),
            "compensation": self.compensation_value,
            "geometry_only": bool(self.geometry_only_var.get()),
            "advanced": {
                "max_output": self.adv_max_output_var.get(),
                "skeleton_variants": self.adv_skeleton_variants_var.get(),
                "max_combinations": self.adv_max_combinations_var.get(),
                "symprec": self.adv_symprec_var.get(),
                "cn_cutoff": self.adv_cn_cutoff_var.get(),
                "jobs": self.adv_jobs_var.get(),
                "formats": [
                    token for token in FORMAT_TOKENS if self.format_vars[token].get()
                ],
                "allow_sr2sio4": bool(self.allow_sr2sio4_var.get()),
                "allow_extra": bool(self.allow_extra_var.get()),
            },
        }

    def validate_form(self) -> tuple[dict | None, list[str]]:
        return validate_form(self.collect_state())

    @property
    def run_active(self) -> bool:
        """True while the engine subprocess is running."""
        return self._run_active

    def card_value(self, key: str) -> str:
        """Current text of a results stat card (e.g. ``"unique"``)."""
        var = self._card_vars.get(key)
        return var.get() if var is not None else ""

    def set_structure(self, path: str | Path) -> None:
        """Convenience setter used by tests and ``--structure``."""
        self.structure_var.set(str(path))

    # ------------------------------------------------------------------
    # run lifecycle
    # ------------------------------------------------------------------
    def _prepare_output_dir(self) -> tuple[Path, bool] | None:
        text = self.out_dir_var.get().strip()
        if not text:
            path = default_output_dir(self.project_root)
        else:
            path, error = validate_output_dir(text, self.project_root)
            if error:
                self._error_dialog("输出目录不合法", error)
                return None
            assert path is not None
        overwrite = False
        if output_dir_nonempty(path):
            if self.ask_overwrite is not None:
                wants_overwrite = bool(self.ask_overwrite(path))
            else:
                wants_overwrite = self._ask_yes_no(
                    "输出目录已存在",
                    f"输出目录已存在且非空：\n{path}\n\n"
                    "选择“是”：清空并覆盖该目录（不可恢复）。\n"
                    "选择“否”：自动换用带序号的新目录（推荐，不会删除已有结果）。",
                )
            if wants_overwrite:
                overwrite = True
                self._append_log(f"[桌面端] 已选择覆盖输出目录：{path}")
            else:
                original = path
                path = unique_output_dir(path)
                self.out_dir_var.set(str(path))
                self._append_log(
                    f"[桌面端] 输出目录已存在，自动改用新目录：{path}（原：{original}）"
                )
        self.out_dir_var.set(str(path))
        return path, overwrite

    def _resolve_engine(self) -> tuple[list[str], Path] | None:
        if self.engine_cmd:
            cmd = list(self.engine_cmd)
            cwd = Path(self.engine_cwd)
        else:
            try:
                cmd, cwd = default_engine_cmd(self.project_root)
            except EngineNotFound as exc:
                self._error_dialog("找不到枚举引擎", exc.message)
                self._append_log(f"[桌面端] {exc.message}")
                return None
            self.engine_cmd = list(cmd)
            self.engine_cwd = Path(cwd)
        problem = engine_command_problem(cmd, cwd)
        if problem:
            self._error_dialog("找不到枚举引擎", problem)
            self._append_log(f"[桌面端] {problem}")
            return None
        return cmd, cwd

    def start_run(self) -> bool:
        if self._run_active:
            return False
        params, errors = self.validate_form()
        if errors or params is None:
            self._show_validation_errors(errors or ["未知表单错误。"])
            return False
        prepared = self._prepare_output_dir()
        if prepared is None:
            return False
        out_dir, overwrite = prepared
        resolved = self._resolve_engine()
        if resolved is None:
            return False
        engine_cmd, engine_cwd = resolved

        summary_path = out_dir / "summary.json"
        log_path = out_dir / "desktop.log"
        command = build_command(
            engine_cmd, params, out_dir, summary_path, overwrite=overwrite
        )
        self.last_command = command
        self.last_out_dir = out_dir
        self.last_summary_path = summary_path
        self.last_summary = None
        self.last_result = None

        self._reset_results()
        self._append_log("")
        self._append_log("=" * 70)
        self._append_log(f"命令: {format_command(command)}")
        self._append_log(f"输出目录: {out_dir}")
        if overwrite:
            self._append_log("覆盖模式: 是（引擎会先清空该输出目录）")
        self._append_log("开始运行…")

        self._run_active = True
        self._run_started_at = time.time()
        self._set_run_controls(active=True)
        self.elapsed_var.set("已运行 00:00")
        self.status_var.set("正在运行枚举引擎…（输出会实时显示在“运行日志”标签页）")
        try:
            self.tabs.select(self.log_tab)
        except tk.TclError:  # pragma: no cover
            pass
        self._update_run_timer()
        try:
            self.runner.start(command, engine_cwd, out_dir, log_path)
        except Exception as exc:  # pragma: no cover - defensive
            self._run_active = False
            self._set_run_controls(active=False)
            self._error_dialog("无法启动引擎", f"{type(exc).__name__}: {exc}")
            return False
        return True

    def _set_run_controls(self, *, active: bool) -> None:
        if active:
            self.run_button.state(["disabled"])
            self.cancel_button.state(["!disabled"])
            try:
                self.progressbar.configure(mode="indeterminate")
                self.progressbar.start(12)
            except tk.TclError:  # pragma: no cover
                pass
            for button in self.action_buttons.values():
                button.state(["disabled"])
        else:
            self.run_button.state(["!disabled"])
            self.cancel_button.state(["disabled"])
            try:
                self.progressbar.stop()
                self.progressbar.configure(mode="determinate", value=0)
            except tk.TclError:  # pragma: no cover
                pass
            for button in self.action_buttons.values():
                button.state(["!disabled"])

    def cancel_run(self) -> None:
        if not self._run_active:
            return
        self.status_var.set("正在取消运行…")
        self._append_log("[桌面端] 用户请求取消运行，正在终止引擎进程树…")
        self.cancel_button.state(["disabled"])
        self.runner.cancel()

    def _update_run_timer(self) -> None:
        if not self._run_active or self._closing:
            return
        elapsed = max(0, int(time.time() - self._run_started_at))
        self.elapsed_var.set(f"已运行 {elapsed // 60:02d}:{elapsed % 60:02d}")
        try:
            self._timer_after_id = self.root.after(500, self._update_run_timer)
        except tk.TclError:  # pragma: no cover
            self._timer_after_id = None

    # -- queue polling ---------------------------------------------------
    def _schedule_poll(self) -> None:
        if self._closing:
            return
        try:
            self._poll_after_id = self.root.after(100, self._poll_events)
        except tk.TclError:  # pragma: no cover
            self._poll_after_id = None

    def _poll_events(self) -> None:
        if self._closing:
            return
        processed = 0
        done: RunResult | None = None
        while processed < 500:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._append_log(str(payload))
                processed += 1
            elif kind == "done":
                done = payload
        if done is not None:
            self._finish_run(done)
        self._schedule_poll()

    def _finish_run(self, result: RunResult) -> None:
        if not self._run_active:
            return
        self._run_active = False
        self.last_result = result
        if self._timer_after_id is not None:
            try:
                self.root.after_cancel(self._timer_after_id)
            except tk.TclError:  # pragma: no cover
                pass
            self._timer_after_id = None
        self._set_run_controls(active=False)
        self.elapsed_var.set(f"耗时 {format_duration(result.elapsed_seconds)}")
        self._append_log("=" * 70)
        self._append_log(f"引擎结束，退出码：{result.exit_code}，耗时 {format_duration(result.elapsed_seconds)}")

        if result.error:
            self._finish_without_summary(
                code="ENGINE_MISSING",
                message=result.error,
                hint="请检查引擎路径/权限；也可用 --engine-cmd 指定引擎命令。",
            )
            return
        if result.cancelled:
            self.status_var.set("运行已取消。输出目录中可能包含不完整的结果。")
            self._append_log("[桌面端] 运行已被用户取消。")
            self._show_results_body()
            self._fill_error_panel(
                code="CANCELLED",
                message="运行已被用户取消，未生成完整结果。",
                hint="可重新运行；如需完整结果请勿中途取消。",
            )
            try:
                self.tabs.select(self.log_tab)
            except tk.TclError:
                pass
            return

        summary_path = self.last_summary_path
        if summary_path is None:
            self._finish_without_summary(
                code="ENGINE_NO_SUMMARY",
                message="内部错误：没有记录本次运行的 summary.json 路径。",
                hint="请重试；若反复出现请反馈日志。",
            )
            return
        summary, problem = load_summary(summary_path)
        self.last_summary = summary
        if summary is None:
            message = (
                f"引擎结束（退出码：{result.exit_code}），但没有生成可用的 summary.json。"
                "这通常意味着引擎在启动/参数解析阶段就崩溃了（例如缺少依赖或路径错误）。"
            )
            if problem and problem != "missing":
                message += f"\n\n详情：{problem}"
            self._finish_without_summary(
                code="ENGINE_NO_SUMMARY",
                message=message,
                hint="请查看“运行日志”末尾的输出，并确认已安装 requirements.txt 中的依赖。",
            )
            return

        info = error_info(summary)
        self.last_out_dir = output_dir_from_summary(summary, self.last_out_dir or summary_path.parent)
        if info is not None:
            self.status_var.set(f"引擎报错：{info['code']}")
            self._append_log(f"[桌面端] 引擎错误 {info['code']}: {info['message']}")
            self._show_results_body()
            self._fill_error_panel(
                code=str(info["code"]),
                message=str(info["message"]),
                hint=str(info.get("hint") or ""),
            )
            try:
                self.tabs.select(self.results_tab)
            except tk.TclError:  # pragma: no cover
                pass
            self._error_dialog(
                "引擎运行失败",
                f"错误代码：{info['code']}\n\n{info['message']}"
                + (f"\n\n建议：{info['hint']}" if info.get("hint") else ""),
            )
            return
        if result.exit_code not in (0, None):
            self._finish_without_summary(
                code=f"ENGINE_EXIT_{result.exit_code}",
                message=f"引擎以非零退出码 {result.exit_code} 结束，但 summary.json 报告成功。",
                hint="请查看运行日志末尾。",
            )
            return

        self.status_var.set(
            f"完成：写出 {format_number((summary.get('stats') or {}).get('output_rows'))} 套构型，"
            f"耗时 {format_duration(summary.get('elapsed_seconds'))}。"
        )
        self._append_log("[桌面端] 结果已加载到“结果 / Sr 位点 / 构型列表”标签页。")
        self._populate_results(summary)
        try:
            self.tabs.select(self.results_tab)
        except tk.TclError:  # pragma: no cover
            pass

    def _finish_without_summary(self, *, code: str, message: str, hint: str = "") -> None:
        self.status_var.set(f"运行失败：{code}")
        self._append_log(f"[桌面端] {code}: {message}")
        tail = self._log_tail(20)
        if tail:
            self._append_log("[桌面端] 日志末尾：")
            for line in tail:
                self._append_log(f"  {line}")
            message = message + "\n\n日志末尾：\n" + "\n".join(tail[-5:])
        self._show_results_body()
        self._fill_error_panel(code=code, message=message, hint=hint)
        try:
            self.tabs.select(self.results_tab)
        except tk.TclError:  # pragma: no cover
            pass
        self._error_dialog("运行失败", f"错误代码：{code}\n\n{message}")

    def _log_tail(self, count: int) -> list[str]:
        try:
            text = self.log_text.get("1.0", "end-1c")
        except tk.TclError:  # pragma: no cover
            return []
        lines = [line for line in text.splitlines() if line.strip()]
        return lines[-count:]

    # ------------------------------------------------------------------
    # results rendering
    # ------------------------------------------------------------------
    def _show_results_body(self) -> None:
        try:
            self.results_placeholder.grid_remove()
            self.results_body.grid()
        except tk.TclError:  # pragma: no cover
            pass

    def _reset_results(self) -> None:
        for var in self._card_vars.values():
            var.set("-")
        try:
            self.results_placeholder.grid()
            self.results_body.grid_remove()
            self.truncation_label.grid_forget()
            self.error_frame.grid_forget()
            self.warnings_frame.grid_forget()
            self.cards_frame.grid()
        except tk.TclError:  # pragma: no cover
            pass
        self._clear_tree(self.classes_tree)
        self._clear_tree(self.configs_tree)
        self._config_files.clear()
        self.result_meta_label.configure(text="")
        self._set_warnings([])

    def _populate_results(self, summary: dict) -> None:
        self._show_results_body()
        self.cards_frame.grid()
        values = card_values(summary)
        for key, value in values.items():
            if key in self._card_vars:
                self._card_vars[key].set(value)

        out_dir = self.last_out_dir or Path(".")
        meta_lines = [f"输出目录：{out_dir}"]
        if self.last_command:
            meta_lines.append(f"运行命令：{format_command(self.last_command)}")
        self.result_meta_label.configure(text="\n".join(meta_lines))

        message = truncation_message(summary)
        if message:
            self.truncation_label.configure(text=message)
            self.truncation_label.grid(row=2, column=0, sticky="ew", padx=6, pady=(0, 8))
        else:
            self.truncation_label.grid_forget()

        self.error_frame.grid_forget()
        warnings = warnings_list(summary)
        self._set_warnings(warnings)
        self._fill_classes(summary)
        self._fill_configs(summary)

    def _fill_error_panel(self, *, code: str, message: str, hint: str = "") -> None:
        self.cards_frame.grid_remove()
        self.truncation_label.grid_forget()
        self._set_warnings([])
        self._clear_tree(self.classes_tree)
        self._clear_tree(self.configs_tree)
        self._config_files.clear()
        if self.last_out_dir:
            self.result_meta_label.configure(text=f"输出目录：{self.last_out_dir}")
        else:
            self.result_meta_label.configure(text="")
        self.error_code_label.configure(text=f"错误代码：{code}")
        self.error_message_label.configure(text=message)
        if hint:
            self.error_hint_label.configure(text=f"建议：{hint}")
            self.error_hint_label.pack(fill="x", pady=(4, 0))
        else:
            self.error_hint_label.pack_forget()
        self.error_frame.grid(row=3, column=0, sticky="ew", padx=6, pady=(0, 8))

    def _set_warnings(self, warnings: list[str]) -> None:
        try:
            if not warnings:
                self.warnings_frame.grid_forget()
                self.warnings_text.configure(state="normal")
                self.warnings_text.delete("1.0", "end")
                self.warnings_text.configure(state="disabled")
                return
            self.warnings_frame.grid(row=4, column=0, sticky="ew", padx=6, pady=(0, 8))
            self.warnings_text.configure(state="normal")
            self.warnings_text.delete("1.0", "end")
            for warning in warnings:
                self.warnings_text.insert("end", f"• {warning}\n")
            self.warnings_text.configure(state="disabled")
        except tk.TclError:  # pragma: no cover
            pass

    def _clear_tree(self, tree: ttk.Treeview) -> None:
        try:
            children = tree.get_children()
            if children:
                tree.delete(*children)
        except tk.TclError:  # pragma: no cover
            pass

    def _fill_classes(self, summary: dict) -> None:
        self._clear_tree(self.classes_tree)
        for row in class_rows(summary):
            self.classes_tree.insert(
                "",
                "end",
                values=(
                    row["id"] if row["id"] is not None else "-",
                    row["wyckoff"],
                    format_number(row["multiplicity"]),
                    format_number(row["cn"]),
                    f"{row['mean_bond']:.3f}" if isinstance(row["mean_bond"], (int, float)) else "-",
                    f"{row['min_bond']:.3f}" if isinstance(row["min_bond"], (int, float)) else "-",
                    f"{row['max_bond']:.3f}" if isinstance(row["max_bond"], (int, float)) else "-",
                ),
            )

    def _fill_configs(self, summary: dict) -> None:
        self._clear_tree(self.configs_tree)
        self._config_files.clear()
        for row in config_rows(summary):
            spacegroup = str(row["spacegroup"])
            if row["spacegroup_number"]:
                spacegroup = f"{spacegroup} (#{row['spacegroup_number']})"
            iid = self.configs_tree.insert(
                "",
                "end",
                values=(
                    row["id"] if row["id"] is not None else "-",
                    row["signature_short"],
                    row["formula"],
                    spacegroup,
                    format_number(row["net_charge"]),
                    format_number(row["degeneracy"]),
                ),
            )
            self._config_files[str(iid)] = row["files"]

    def _on_config_double_click(self, event) -> None:
        try:
            iid = self.configs_tree.identify_row(event.y)
        except tk.TclError:  # pragma: no cover
            return
        if not iid:
            return
        files = self._config_files.get(str(iid), [])
        base = self.last_out_dir
        if base is None:
            return
        target = None
        for rel in files:
            candidate = Path(rel)
            if not candidate.is_absolute():
                candidate = base / candidate
            if candidate.exists():
                target = candidate
                break
        try:
            if target is not None:
                open_in_explorer(target)
            else:
                open_with_default_app(base)
        except Exception as exc:  # pragma: no cover - OS dependent
            self._error_dialog("无法打开结构文件", f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def _artifact_path(self, summary_key: str, default_name: str) -> Path | None:
        base = self.last_out_dir
        if base is None:
            return None
        summary = self.last_summary or {}
        raw = summary.get(summary_key)
        if raw:
            candidate = Path(str(raw))
            if not candidate.is_absolute():
                candidate = base / candidate
            if candidate.exists():
                return candidate
        fallback = base / default_name
        return fallback if fallback.exists() else None

    def open_output_dir(self) -> None:
        base = self.last_out_dir
        if base is None or not base.exists():
            self._info_dialog("输出目录不存在", "本次运行还没有输出目录，或目录已被删除。")
            return
        try:
            open_with_default_app(base)
        except Exception as exc:  # pragma: no cover
            self._error_dialog("无法打开输出目录", str(exc))

    def open_report(self) -> None:
        path = self._artifact_path("report", "report.md")
        if path is None:
            self._info_dialog("报告不存在", "本次运行没有生成 report.md。")
            return
        try:
            open_with_default_app(path)
        except Exception as exc:  # pragma: no cover
            self._error_dialog("无法打开报告", str(exc))

    def open_csv(self) -> None:
        path = self._artifact_path("csv", "configurations.csv")
        if path is None:
            self._info_dialog("CSV 不存在", "本次运行没有生成 configurations.csv。")
            return
        try:
            open_with_default_app(path)
        except Exception as exc:  # pragma: no cover
            self._error_dialog("无法打开 CSV", str(exc))

    def open_log(self) -> None:
        path = None
        if self.last_out_dir is not None:
            candidate = self.last_out_dir / "desktop.log"
            if candidate.exists():
                path = candidate
            else:
                fallback = self._artifact_path("log", "run.log")
                if fallback is not None:
                    path = fallback
        if path is None:
            self._info_dialog("日志不存在", "本次运行还没有生成日志文件。")
            return
        try:
            open_with_default_app(path)
        except Exception as exc:  # pragma: no cover
            self._error_dialog("无法打开日志", str(exc))

    def copy_command(self) -> None:
        if not self.last_command:
            self._info_dialog("没有命令可复制", "请先运行一次。")
            return
        command = format_command(self.last_command)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(command)
            self.root.update_idletasks()
        except tk.TclError:  # pragma: no cover
            pass
        self.status_var.set("运行命令已复制到剪贴板。")
        self._append_log("[桌面端] 运行命令已复制到剪贴板。")

    # ------------------------------------------------------------------
    # logging
    # ------------------------------------------------------------------
    def _log_tag_for(self, line: str) -> str:
        lowered = line.lower()
        if line.startswith("[桌面端]"):
            return "muted"
        if "[error]" in lowered or "traceback" in lowered or "错误" in line:
            return "error"
        if "[warning]" in lowered or "警告" in line:
            return "warning"
        if line.startswith("命令:") or line.startswith("==="):
            return "command"
        if "完成" in line or "退出码: 0" in line:
            return "success"
        return ""

    def _append_log(self, line: str) -> None:
        try:
            self.log_text.configure(state="normal")
            tag = self._log_tag_for(line)
            if tag:
                self.log_text.insert("end", line + "\n", tag)
            else:
                self.log_text.insert("end", line + "\n")
            # Keep the widget bounded for extremely chatty engines.
            line_count = int(self.log_text.index("end-1c").split(".")[0])
            if line_count > 6000:
                self.log_text.delete("1.0", "1200.0")
            self.log_text.configure(state="disabled")
            if self.log_autoscroll_var.get():
                self.log_text.see("end")
        except tk.TclError:  # pragma: no cover
            pass

    def clear_log(self) -> None:
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")
        except tk.TclError:  # pragma: no cover
            pass

    # ------------------------------------------------------------------
    # window lifecycle
    # ------------------------------------------------------------------
    def report_callback_exception(self, exc, value, tb) -> None:
        """Tk callback safety net: log + dialog instead of a console traceback."""
        detail = "".join(traceback.format_exception(exc, value, tb))
        try:
            self._append_log("[桌面端] 界面回调异常：")
            for line in detail.splitlines():
                self._append_log(line)
        except Exception:  # pragma: no cover - logging must never raise
            pass
        try:
            self.messagebox.showerror(
                "界面错误",
                f"界面回调发生异常：{value}\n\n程序仍可继续操作，详细信息见运行日志。",
                parent=self.root,
            )
        except Exception:  # pragma: no cover
            pass

    def on_close(self) -> None:
        if self._run_active:
            if not self._ask_yes_no(
                "引擎正在运行",
                "枚举引擎仍在运行。\n确定要取消本次运行并退出程序吗？",
            ):
                return
            self.runner.cancel()
            self.runner.wait(5)
        self.shutdown()
        try:
            self.root.destroy()
        except tk.TclError:  # pragma: no cover
            pass

    def shutdown(self) -> None:
        """Stop background work and destroy the window (safe to call twice)."""
        if self._closing:
            return
        self._closing = True
        if self.runner.is_running:
            self.runner.cancel()
            self.runner.wait(5)
        for after_id in (self._timer_after_id, self._poll_after_id):
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:  # pragma: no cover
                    pass
        self._timer_after_id = None
        self._poll_after_id = None
        try:
            self.destroy()
        except tk.TclError:  # pragma: no cover
            pass


def create_app(
    *,
    engine_cmd: list[str] | None = None,
    engine_cwd: Path | str | None = None,
    withdraw: bool = False,
    **kwargs,
) -> tuple[tk.Tk, DesktopApp]:
    """Create a root window + :class:`DesktopApp` (used by tests too)."""
    root = tk.Tk()
    root.title(APP_TITLE)
    if withdraw:
        root.withdraw()
    app = DesktopApp(
        root, engine_cmd=engine_cmd, engine_cwd=engine_cwd, **kwargs
    )
    app.pack(fill="both", expand=True)
    return root, app
