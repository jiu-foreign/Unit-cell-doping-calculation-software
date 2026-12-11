# 晶胞掺杂构型枚举器 —— 桌面版使用说明

本程序是 `晶胞掺杂构型枚举器` 的原生 Windows 桌面前端。它把现有的科学计算引擎
（`run_enum.py` / `dopenum`）包装成一个真正的桌面应用：

- 原生 Tkinter 窗口，**不使用浏览器、不启动本地服务器、不开端口、不联网**；
- 不依赖 Microsoft Office / COM / ActiveX；
- 引擎在独立子进程中运行，界面实时显示日志，不会因为引擎报错而卡死。

> 旧的 Flask 网页界面（`run_web.py` + `webapp/`）仍然保留，作为可选的备选界面，
> 但日常使用推荐直接使用**便携版 exe**（见下节）或双击 `start_desktop.bat`。

---

## 便携版 exe（免 Python，推荐）

发行包：**`..\05_Archives\CellDopeEnum_Portable_v1.0.zip`**。解压后得到
`CellDopeEnum_Portable\` 文件夹，**无需安装 Python / pip**：

```text
CellDopeEnum_Portable\
  CellDopeEnum.exe               # 桌面界面（双击启动）
  engine\
    CellDopeEnum_Engine.exe         # 枚举引擎（GUI 自动调用，不要单独删/移）
  examples\                      # 示例结构（含 input_synthetic、ICSD-18151）
  docs\                          # 本说明与 USAGE/ALGORITHM/UI
  README_PORTABLE.txt            # 快速上手说明
```

使用步骤：

1. 把 zip 解压到任意**可写目录**（不要只解压其中的 exe；`engine\` 必须与 exe 同目录）；
2. 双击 **`CellDopeEnum.exe`**；
3. 首次运行若 Windows SmartScreen 提示「Windows 已保护你的电脑」：点
   **更多信息 → 仍要运行**（本地未签名 exe；不联网、不写注册表、不修改系统设置）；
4. 左侧选择未掺杂结构（用自带 `examples\input_synthetic` 可先试跑）；
5. 设置超胞、掺杂元素、电荷补偿后点 **▶ 开始运行**；
6. 默认输出到**绿色包目录下** `runs\desktop_<时间戳>\`（界面中显示完整路径，可修改）；
   运行结束后用底部按钮打开输出目录、报告或 CSV。

说明：

- **引擎解析（冻结模式）**：打包后的 GUI 从
  `<CellDopeEnum.exe 所在目录>\engine\CellDopeEnum_Engine.exe` 解析引擎，并以该目录为
  工作目录。若 `engine\CellDopeEnum_Engine.exe` 缺失，会弹出中文错误提示（请重新解压
  完整发行包）；仍可用 `--engine-cmd "D:\path\CellDopeEnum_Engine.exe"` 手动指定引擎。
- 便携版文件夹可整体移动/复制；`examples\`、`docs\` 与 `README_PORTABLE.txt` 均为
  随包资料，不影响运行。
- 全程本地运行：不需要 Python、不需要联网、不调用 Materials Studio/COM/Automation。
- 生成的 `.xsd` 按 MS 23.1 XML 容器格式构造，并已由程序自身解析器与 XML 解析器回读
  验证，但**未做 MS 真机验证**；如 MS 导入失败请使用 `.cif`（通用、MS 可直接打开）。
- `.xsd` 会为**每个原子**写入 `AnnotationProperty Values="ElementSymbol"`，打开后即按
  Materials Studio 的 Label → ElementSymbol 效果显示元素符号（掺杂原子显示 Ce/Eu/Ba 等，
  与示例 `.xsd` 的标注方式一致）；`.cif` 使用标准 `_atom_site_label`。

---

## 1. 源码方式启动（已安装 Python）

### 方式 A：双击启动器（源码版推荐）

双击项目根目录下的 **`start_desktop.bat`**。

- 启动器会 `cd /d "%~dp0"` 切到项目根目录；
- 检查 `pythonw` 是否存在（找不到会给出中文/英文错误提示并暂停）；
- 用 `pythonw run_desktop.py` 启动，因此**不会出现黑色控制台窗口**；
- 如果想让程序接收启动参数，可在命令行里执行：
  `start_desktop.bat --engine-cmd "D:\tools\engine\CellDopeEnum_Engine.exe"`。

### 方式 B：带控制台调试启动

```bat
cd /d D:\CellDopeEnum_Project\02_Source_Code
python run_desktop.py
```

适合排查问题（能看到 Python 启动阶段的输出）。正常使用时请用 `pythonw`。

### 方式 C：pythonw 直接启动

```bat
cd /d D:\CellDopeEnum_Project\02_Source_Code
pythonw run_desktop.py
```

### 可选启动参数

```text
--engine-cmd COMMAND   覆盖引擎命令，例如：
                       "python D:\path\run_enum.py"
                       "D:\tools\engine\CellDopeEnum_Engine.exe"
--engine-cwd DIR       引擎进程的工作目录（默认项目根目录）
--structure PATH       启动时预填未掺杂结构文件/目录路径
--version              显示版本号后退出
```

> **便携版（免 Python）见上一节**：打包后的 GUI 从
> `<CellDopeEnum.exe 所在目录>\engine\CellDopeEnum_Engine.exe` 解析引擎；若该引擎缺失，
> 程序会弹出明确的中文提示。源码方式下默认使用当前 Python 运行 `run_enum.py`；
> 两种方式都可用 `--engine-cmd` 手动指定引擎。

---

## 2. 首次运行检查清单

> **便携版**（`CellDopeEnum.exe`，见上文）无需 Python 环境，可直接跳过本清单第 1–2 步，
> 从第 3 步开始即可。

1. 已安装 Python 3.10+，且安装时勾选了 `tcl/tk and IDLE`；
2. 在项目目录执行过：

   ```bat
   python -m pip install -r requirements.txt
   ```

   依赖包括 `numpy`、`pymatgen`、`spglib`；
3. 准备一个**未掺杂**的 Sr3SiO5 结构：Materials Studio `.xsd` 或 `.cif`；
4. 双击 `start_desktop.bat`；
5. 左侧选择一个结构文件或目录 → 设置超晶胞 → 填写掺杂元素 → 点击底部 **“▶ 开始运行”**；
6. 运行结束后在右侧 **“结果 / Sr 位点 / 构型列表”** 三个标签页查看结果，
   用底部按钮打开输出目录、报告或 CSV。

如果启动时缺少 `numpy` / `pymatgen` / `spglib`，程序会弹出提示框，并给出上面这条
`pip install` 命令，而不是直接闪退（`pythonw` 下也不会静默退出）。

---

## 3. 界面结构

```
┌────────────────────────────────────────────────────────────────────┐
│ 深蓝色标题栏：晶胞掺杂构型枚举器        对称性穷举 · 本地桌面版 │
├───────────────────────┬────────────────────────────────────────────┤
│ 左侧设置面板（可滚动） │ 右侧标签页：运行日志 / 结果 / Sr 位点 / 构型列表 │
│  1. 未掺杂结构         │                                            │
│  2. 超晶胞             │  ┌ 运行日志（实时，等宽深色文本框）        │
│  3. 掺杂元素（动态行） │  ├ 结果（统计卡片 + 截断/错误提示）        │
│  4. 电荷补偿           │  ├ Sr 位点（Treeview 表格）                │
│  5. 高级选项（可折叠） │  └ 构型列表（Treeview 表格，可双击定位）   │
│  输出目录              │                                            │
├───────────────────────┴────────────────────────────────────────────┤
│ ▶ 开始运行  ■ 取消  进度条  计时  │ 打开输出目录 报告 CSV 复制命令 日志 │
│ 状态栏                                                             │
└────────────────────────────────────────────────────────────────────┘
```

左右面板之间的分隔条可以拖动，窗口可自由缩放（最小约 1180×800）。

### 3.1 未掺杂结构

- **浏览文件…**：选择 `.xsd` 或 `.cif` 文件；
- **浏览目录…**：选择包含结构文件的目录。目录中只有一个 `.xsd` 时引擎会自动识别；
  若只有一个 `.cif` 也可以；有多个 `.xsd` 时会报错 `MULTIPLE_XSD`，请直接选文件；
- 输入框也可以直接输入或粘贴路径；相对路径按“启动程序时的当前目录”解析，
  因此建议始终使用 `start_desktop.bat` 启动（会自动切到项目根目录）。

### 3.2 超晶胞（两种模式）

- **手动模式**（默认）：三个数字框分别是 a / b / c 方向的扩胞倍数，默认 `1 1 1`，范围 1–20；
  此时掺杂量可填“个数”或“at%”。
- **按浓度自动扩胞**：勾选本节复选框后，a/b/c 输入框禁用，程序只根据掺杂元素的 at% 浓度搜索
  合适超胞（规则同 CLI：容差 0.05 at% 内取单胞数最少者，报告实际浓度偏差）。适用于“只给
  掺杂元素和浓度、让程序自己扩胞”的场景。
- 超胞越大，原始组合数增长越快。大超胞请先设置 **“最大输出构型数”** 截断，
  或先用小超胞试跑。

### 3.3 掺杂元素（动态表格）

默认有两行：`Eu 3 2 个数` 与 `Ba 2 2 个数`。

| 列 | 说明 |
| --- | --- |
| 元素 | 元素符号，如 `Eu`、`Ba`、`Gd`；不能是母体元素（由插件决定，如 Sr/Si/O 或 Y/Al/O）；每行唯一 |
| 价态 | 1–7 的整数（如 Eu³⁺ 填 3，Ba²⁺ 填 2） |
| 掺杂量 | 非负数字；单位为“个数”时必须是整数；单位为 at% 时不能超过 100 |
| 单位 | **个数**（绝对原子数）或 **at%（相对可替代位点）**（相对超胞内全部可替代位点，按四舍五入取整） |

- **＋ 添加掺杂元素**：追加一行；**－ 移除末行** 或行尾 **✕**：删除一行；
- 完全不填的空白行会被忽略；
- 引擎侧写法的对应关系：个数 `Eu3+=2`，浓度 `Eu3+=6.25at%`。

### 3.4 电荷补偿

下拉框（中文标签）：

| 选项 | 引擎参数 | 说明 |
| --- | --- | --- |
| 空位补偿 | `--compensation vacancy` | 2 个 +1 价掺杂剂 : 1 个 Sr 空位（默认） |
| Li⁺ 共掺 / Na⁺ 共掺 / K⁺ 共掺 | `Li` / `Na` / `K` | 用 +1 价离子按 1:1 补偿正电荷 |
| 不补偿（仅几何模型） | `none` | 允许非中性纯几何构型 |

选择“不补偿”但未勾选高级选项中的 **“仅几何(geometry-only)”** 时，界面会显示红色
行内警告并自动展开高级选项；此时点击运行会被输入校验拦截。这是有意设计：
不补偿会产生非中性模型，必须显式确认。

### 3.5 高级选项（可折叠）

点击“▾/▸ 高级选项”展开/收起。**只有与引擎默认值不同的选项才会传给引擎**。

| 字段 | 留空时（默认） | 说明 |
| --- | --- | --- |
| 最大输出构型数 | 全量输出 | 对应 `--max-output N`；超出时报告/CSV 会标注“截断” |
| 类骨架每向量结构数 | 3 | 对应 `--skeleton-variants N`；只影响 `class-skeleton`，1=旧版每向量一套 |
| 最大组合数 | 1e7 | 对应 `--max-combinations X` |
| 对称性容差 symprec | 1e-3 Å | 对应 `--symprec X` |
| Sr-O 配位数截断 | 3.05 Å | 对应 `--cn-cutoff X` |
| 输出格式 | 全部（cif/xsd/poscar） | 全部勾选时不传 `--formats`；部分勾选时传如 `--formats cif,xsd` |
| 线程数 | 自动 | 对应 `--jobs N`（0 视同默认，不传） |
| 仅几何（允许非中性模型） | 关 | 对应 `--geometry-only` |
| 允许 Sr2SiO4 基体 | 关 | 对应 `--allow-sr2sio4` |
| 忽略输入中的额外元素 | 关 | 对应 `--allow-extra` |

### 3.6 输出目录

- 默认：`<程序所在目录>\runs\desktop_YYYYmmdd_HHMMSS`（源码版即项目根目录；便携版即
  绿色包解压目录）；界面会显示完整路径；
- 可直接编辑，或点 **浏览…** 选择；
- 若目录已存在且非空，会弹出选择：
  - **是**：清空并覆盖该目录（对应 `--overwrite`，不可恢复）；
  - **否**（推荐）：自动改用 `目录名_2`、`目录名_3`… 新目录，**不会删除已有结果**；
- 为安全起见，程序拒绝把盘符根目录、项目根目录或其上级目录作为输出目录。

---

## 4. 运行与结果

### 4.1 运行过程

点击 **▶ 开始运行** 后：

- 按钮变为不可用，**■ 取消** 可用，进度条滚动，右侧显示已运行时间；
- “运行日志”标签页实时显示引擎 stdout + stderr（命令行、进度、警告、错误）；
- 完整日志同时写入 `<输出目录>/desktop.log`；
- 引擎在独立进程树中运行，点击 **■ 取消** 会执行
  `taskkill /PID <pid> /T /F` 终止整个进程树，界面随即恢复可用；
- 运行期间关闭窗口会先询问，确认后终止引擎再退出。

### 4.2 结果标签页

成功时显示 10 张统计卡片：

| 卡片 | 含义 |
| --- | --- |
| 基体 | 识别出的基体（如 Sr3SiO5） |
| 空间群 | spglib 识别空间群及国际表编号 |
| 超晶胞 | 如 `1 × 1 × 1` |
| Sr 位点数 | 超胞内可被取代的 Sr 位点总数 |
| 原始组合数 | 未去对称前的组合数量 |
| 对称唯一构型 | Burnside/对称去重后的唯一构型数 |
| 输出套数 | 实际写出的结构套数 |
| 指纹合并组 | 指纹相同被自动合并的组数与减少的套数 |
| 简并度范围 | 已枚举构型的简并度最小–最大值 |
| 引擎耗时 | 引擎内部计时 |

若本次输出被 **`--max-output` 截断**，结果页顶部会出现**红色截断警告**，
说明这不是全量穷举，请勿据此声称完整枚举。

### 4.3 Sr 位点标签页

表格列：位点类别、Wyckoff 符号、多重度、配位数、平均/最短/最长 Sr–O 键长（Å）。

### 4.4 构型列表标签页

表格列：ID、构型签名、化学式、剩余对称性、净电荷、简并度。

**双击任意一行**，会用资源管理器定位该构型的结构文件（`explorer /select,<file>`）；
若结构文件已被删除，则改为打开本次运行输出目录。

### 4.5 底部操作按钮

运行结束后（无论成功或报错）均可使用：

- **打开输出目录**：打开本次 `--out` 目录；
- **打开报告**：打开 `<输出目录>/report.md`；
- **打开 configurations.csv**：打开 `<输出目录>/configurations.csv`；
- **复制运行命令**：把本次完整命令行复制到剪贴板（便于命令行复现/写论文附录）；
- **打开运行日志**：打开 `<输出目录>/desktop.log`（若没有则退回到引擎 `run.log`）；
- **清空日志**：清空日志文本框（不影响磁盘日志）。

### 4.6 输出目录内容

```text
<输出目录>\
  summary.json          # 引擎结构化结果（桌面端据此填充结果页）
  report.md             # 中文报告（含对称性、电荷、构型说明）
  configurations.csv    # 构型表
  run.log               # 引擎自身日志
  desktop.log           # 桌面端运行日志（命令、实时输出、退出码）
  structures\
    conf_0001.cif / .xsd / .poscar ...
```

---

## 5. 交互与键盘说明

- **Tab / Shift+Tab**：在输入框、按钮、表格之间移动焦点；
- 下拉框可用方向键选择；
- 日志文本框支持鼠标选择与 **Ctrl+A** 全选、**Ctrl+C** 复制；
- 右侧表格支持列宽拖动（Treeview 默认行为）与滚轮滚动；
- 左侧设置面板可用鼠标滚轮滚动；
- 窗口可自由缩放，左右分栏拖动分隔条调整宽度；
- 程序支持高 DPI（启动时调用 `SetProcessDpiAwareness`），默认字体
  “Microsoft YaHei UI”，中文标签与日志均按 UTF-8 处理。

---

## 6. 故障排查

| 现象 | 原因 / 解决 |
| --- | --- |
| 双击 `start_desktop.bat` 闪退或提示找不到 Python | Python 未安装或未加入 PATH；安装 3.10+ 时勾选 “Add python.exe to PATH”，或改用 `python run_desktop.py` 查看错误 |
| 启动时提示缺少 `numpy` / `pymatgen` / `spglib` | 在项目目录执行 `python -m pip install -r requirements.txt`，然后重启程序 |
| `pythonw` 启动后无任何窗口 | 用 `python run_desktop.py` 在控制台启动查看异常；`%TEMP%\celldopeenum_desktop_crash.log` 也可能有启动错误日志 |
| 提示“请输入结构… / 路径不存在” | 左侧结构路径为空或输入错误；点“浏览文件…”重新选择 |
| 提示 `OUTPUT_NOT_EMPTY` | 输出目录非空且选择了不覆盖；换一个新目录，或重新运行时在弹窗选择“是”覆盖 |
| 提示 `OUTPUT_PATH` | 输出目录是盘符根目录/项目根目录等危险位置；改用 `runs\desktop_xxx` 子目录 |
| 提示 `MULTIPLE_XSD` | 所选目录里有多个 `.xsd`；请直接选择具体文件 |
| 提示 `STRUCTURE_READ` / `XSD_PARSE` | 结构文件损坏或不是受支持的格式；用 Materials Studio 重新导出未掺杂结构 |
| 提示 `HOST` / `HOST_STOICH` | 输入不是未掺杂 Sr3SiO5 基体；如确需其他基体，按提示勾选“允许 Sr2SiO4 基体”/“忽略额外元素” |
| 提示 `CHARGE_COMPENSATION` / `CHARGE_NONNEUTRAL` | 补偿方案与价态不匹配；改用 Li/Na/K 共掺，或选择“不补偿”并勾选“仅几何” |
| 提示 `TOO_MANY_DOPANTS` / `MAX_COMBINATIONS` | 掺杂量过大或组合数超上限；减小掺杂量、减小超胞，或提高“最大组合数”/设置“最大输出构型数” |
| 提示 `UNEXPECTED` | 引擎内部异常；打开运行日志查看 traceback，把日志与运行命令一起反馈 |
| 运行很久没有结果 | 大超胞枚举可能耗时较长；进度条与计时器会持续更新，可点“取消”；建议先用 `最大输出构型数` 截断试跑 |
| 取消后输出目录不完整 | “取消”会终止引擎，可能留下部分文件；如需要完整结果请重新运行 |
| 报告/CSV 按钮提示文件不存在 | 引擎在写出报告/CSV 之前失败；查看运行日志与 summary.json |
| 杀毒软件/SmartScreen 提示 | **便携版首次运行**：Windows SmartScreen 可能提示「Windows 已保护你的电脑」，点 **更多信息 → 仍要运行**；程序为本地未签名 exe，不联网、不写注册表、不修改系统设置。若企业环境禁止未签名 exe，可用源码版 `start_desktop.bat` |
| 便携版提示找不到枚举引擎（如 `ENGINE_MISSING`） | 确认 `engine\CellDopeEnum_Engine.exe` 与 `CellDopeEnum.exe` 一起解压、未被移动/删除；缺文件时请重新解压完整 `CellDopeEnum_Portable_v1.0.zip`，或用 `--engine-cmd` 指定引擎路径 |

### 常见引擎错误代码对照

`summary.json` 中 `error.code` 会在结果页红色面板与弹窗中显示，主要代码：

`STRUCTURE_NOT_FOUND`、`MULTIPLE_XSD`、`STRUCTURE_READ`、`XSD_PARSE`、
`HOST`、`HOST_STOICH`、`DOPANT_SYNTAX`、`DOPANT_ELEMENT`、`DOPANT_DUPLICATE`、
`DOPANT_VALENCE`、`DOPANT_COUNT`、`DOPANT_RATIO`、`TOO_MANY_DOPANTS`、
`CHARGE_COMPENSATION`、`CHARGE_NONNEUTRAL`、`NO_SR`、`NO_DOPANT`、
`OUTPUT_NOT_EMPTY`、`OUTPUT_PATH`、`MAX_COMBINATIONS`、`SYMMETRY`、`UNEXPECTED`。

界面会针对这些代码给出中文“建议”。引擎退出码约定：`0` 成功，`2` 用户/输入错误，
`1` 未预期错误。桌面端如果发现引擎未生成 `summary.json`，会显示
`ENGINE_NO_SUMMARY` 并附上退出码与日志末尾。

---

## 7. 测试

桌面端自带无头测试（会创建并立即销毁隐藏的 Tk 窗口，不弹窗、不启动真实引擎）：

```bat
cd /d D:\CellDopeEnum_Project\02_Source_Code
python -m pytest tests/test_desktop.py -q
```

测试覆盖：窗口构建、默认掺杂行、输入校验、命令拼装（个数/at%/高级选项/覆盖）、
输出目录后缀与覆盖、summary 解析与结果页填充、截断警告、真实 worker 线程 →
UI 路径（使用 `desktop/_stub_engine.py` 假引擎）、引擎报错、引擎崩溃无 summary、
取消时终止进程树、引擎命令解析（源码模式 + 冻结模式）。

手动冒烟（真实引擎，会写入 `runs/desktop_*`）：

```bat
python run_enum.py --structure examples\input_synthetic --supercell 1 1 1 ^
    --dopant Eu3+=2 --compensation vacancy --out runs\desktop_smoke ^
    --json-summary runs\desktop_smoke\summary.json --formats cif
```

---

## 8. 与网页版关系

- 桌面版是新的主界面；**不需要**启动 Flask、不打开浏览器、不占用端口；
- 旧网页版仍可使用：`python run_web.py`，作为局域网/远程使用的可选备选；
- 两套界面调用同一个引擎 `run_enum.py`，使用同一份 `summary.json` 契约，
  输出文件格式完全一致；
- 桌面版全程本地运行：不联网、不调用 MS/COM/ActiveX、不上传任何结构或结果。

---

## 附录：界面控件/属性清单（便于文档、打包与自动化集成）

主类：`desktop.app.DesktopApp`（`ttk.Frame` 子类），入口函数
`desktop.app.create_app(...)` 与根入口 `run_desktop.py`。

关键公开属性（供测试/自动化使用）：

| 属性 | 说明 |
| --- | --- |
| `tabs` | 右侧 `ttk.Notebook`（4 个标签页） |
| `log_tab` / `results_tab` / `classes_tab` / `configs_tab` | 四个标签页 Frame |
| `log_text` | 运行日志 `tk.Text`（tags: `error`/`warning`/`command`/`muted`/`success`） |
| `results_placeholder` | 未运行时的占位提示 |
| `results_body` / `cards_frame` | 结果主体 / 统计卡片容器 |
| `truncation_label` | 截断红色警告 `tk.Label` |
| `error_frame` / `error_code_label` / `error_message_label` / `error_hint_label` | 错误面板 |
| `warnings_frame` / `warnings_text` | 警告/提示区 |
| `classes_tree` | Sr 位点 `ttk.Treeview` |
| `configs_tree` | 构型列表 `ttk.Treeview`（双击绑定 `<Double-1>`） |
| `structure_entry` / `structure_var` | 结构路径 |
| `browse_file_button` / `browse_dir_button` | 浏览文件/目录 |
| `cell_vars` / `cell_spins` | 超胞 a/b/c |
| `dopant_rows_frame` / `add_dopant_button` / `remove_dopant_button` | 掺杂动态表格 |
| `compensation_combo` / `compensation_warning` | 电荷补偿下拉框与行内警告 |
| `advanced_frame` / `advanced_toggle_button` / `advanced_entries` | 高级选项 |
| `format_vars` / `format_checkbuttons` | 输出格式复选框 |
| `out_dir_var` / `out_dir_entry` / `browse_output_button` | 输出目录 |
| `run_button` / `cancel_button` / `progressbar` / `elapsed_label` | 运行控制区 |
| `action_buttons` | dict：`open_output`、`open_report`、`open_csv`、`copy_command`、`open_log` |
| `status_label` / `status_var` | 状态栏 |

关键公开方法：

- `collect_state() -> dict`：收集表单状态（可直接交给 `desktop.validation.validate_form`）；
- `validate_form() -> (params, errors)`：校验表单；
- `start_run() -> bool`：校验并启动引擎（线程 + 子进程）；
- `cancel_run()`：终止引擎进程树；
- `card_value(key) -> str`：读取结果卡片文本（`host`、`spacegroup`、`supercell`、
  `n_sr`、`raw`、`unique`、`output_rows`、`merged`、`degeneracy`、`elapsed`）；
- `add_dopant_row(element, valence, value, unit)` / `remove_dopant_row(row_or_index)`；
- `get_dopant_rows() -> list[dict]`；
- `set_compensation(value)` / `set_structure(path)`；
- `shutdown()`：停止后台任务并销毁界面（测试清理用）。

构造参数（测试注入用）：

```python
DesktopApp(
    root,
    engine_cmd=None,        # 默认源码模式: [sys.executable, <project>/run_enum.py]
    engine_cwd=None,        # 默认项目根目录
    project_root=None,
    ask_overwrite=None,     # callable(path) -> bool；测试可注入
    messagebox_module=None, # 注入假 messagebox
    filedialog_module=None, # 注入假 filedialog
)
```

打包集成约定（供发布流程参考）：

- 源码模式：`engine_cmd = [sys.executable, <project>/run_enum.py]`，cwd = 项目根目录；
- 冻结模式（`sys.frozen`）：`engine_cmd = [<exe目录>/engine/CellDopeEnum_Engine.exe]`，
  cwd = exe 目录；该 exe 缺失时界面会明确报错；
- 引擎进程使用 `CREATE_NO_WINDOW` 启动并管道捕获 stdout/stderr，不闪控制台；
- GUI 自身启动时**不 import** `numpy`/`pymatgen`/`spglib`/`dopenum`
  （依赖检查用 `importlib.util.find_spec`），因此可以在不含科学计算栈的
  Python 上启动并给出友好提示；
- 启动器 `start_desktop.bat` 仅依赖 `pythonw` + 项目文件，适合作为 exe 之外的
  “免安装源码版”入口。
