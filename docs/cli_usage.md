# 使用手册（晶胞掺杂构型枚举器）

本文是**枚举引擎**的完整使用说明：参数、两种掺杂输入模式、超胞选择、
输出文件与 `configurations.csv` 列字典、截断策略、退出码/错误码和故障排查。算法原理见
[docs/algorithm.md](algorithm.md)；桌面版界面见 [docs/desktop_usage.md](desktop_usage.md)；
可选旧版 Web 界面见 [docs/web_ui.md](web_ui.md)。

- 项目根目录（下文命令均在此运行）：`D:\CellDopeEnum_Project\02_Source_Code`
- 引擎入口：`python run_enum.py`
- 版本：`python run_enum.py --version` → `dopenum 1.3.0`

---

## 桌面版 vs CLI（先读）

本产品**桌面优先**：日常使用推荐桌面版（便携版 `CellDopeEnum.exe` 双击即用，或源码版
双击 `start_desktop.bat` / `python run_desktop.py`）。桌面版是原生 Tkinter 窗口，不打开
浏览器、不启动本地服务器、不联网；它调用与本文完全相同的引擎，界面上的高级选项对应
下文的 `--max-output`、`--max-combinations`、`--symprec`、`--cn-cutoff`、`--formats`、
`--jobs`、`--geometry-only`、`--allow-sr2sio4`、`--allow-extra` 等参数。

注意：`--truncation-strategy` 与 `--strict-fingerprints` 目前**只提供 CLI 参数**；
桌面版固定使用默认 `auto` 截断策略（空间过大时自动切类分布骨架，界面/报告会提示），
也没有严格的指纹冲突开关。

完整桌面版说明（界面、操作步骤、便携版、故障排查）见 **[docs/desktop_usage.md](desktop_usage.md)**。

CLI（`python run_enum.py`）适合批处理、脚本、论文复现和服务器环境，是本文档的主体。
桌面版与 CLI 使用同一引擎、同一份 `summary.json` 契约和同一套输出文件，结果一致。

---

## 1. 环境与安装

**桌面版便携包无需 Python/pip**：解压 `CellDopeEnum_Portable_v1.0.zip` 后双击
`CellDopeEnum.exe` 即可（详见 [docs/desktop_usage.md](desktop_usage.md)）。以下安装步骤只用于
**源码运行/命令行运行**。

要求 Python 3.14（Python ≥3.10 的 64 位版本一般也可），仅需引擎依赖：

```bat
cd /d D:\CellDopeEnum_Project\02_Source_Code
python -m pip install -r requirements.txt
python run_enum.py --help
```

`requirements.txt`：

```
numpy>=1.26
pymatgen>=2024.1.1
spglib>=2.1
```

不需要 Materials Studio、Perl、COM、网络或 AI 服务。Web 界面可选依赖见
`webapp/requirements-web.txt`。

**关于 `.xsd` 与 Materials Studio（重要）**：程序**从不调用 Materials Studio 的 GUI
或 COM 接口**，`.xsd` 只是作为 XML 容器被直接读/写。程序生成的 `.xsd` 遵循 MS 23.1
的 XML 容器格式，并已由程序自带的 xsd 解析器与 XML 解析器**回读验证**；但**未做 MS
真机验证**（未在真实 Materials Studio 安装中打开/导入核对）。若 MS 导入生成的 `.xsd`
失败，请直接使用同构型的 `.cif`——CIF 通用、MS 可直接打开，内容等价。

---

## 2. 快速开始

```bat
:: 结构文件方式
python run_enum.py --structure examples/input_synthetic\Sr3SiO5_synthetic.xsd ^
    --supercell 1 1 1 --dopant Eu3+=2 --out runs/demo

:: 目录自动发现方式（目录里只有一个未掺杂 .xsd）
python run_enum.py --structure examples/input_synthetic --supercell 1 1 1 ^
    --dopant Eu3+=2 --out runs/demo
```

运行成功后查看：`runs/demo/report.md`（先读这个）、`runs/demo/configurations.csv`、
`runs/demo/structures/`、`runs/demo/summary.json`、`runs/demo/run.log`。

常用完整参数示例：

```bat
python run_enum.py --structure .\my_input --supercell 2 2 2 ^
    --dopant Eu3+=2 --dopant Ba2+=2 --compensation vacancy ^
    --max-output 50 --max-combinations 2e9 --symprec 1e-3 ^
    --formats cif,xsd,poscar --jobs 0 ^
    --out runs\eu2ba2_2x2x2 --json-summary runs\eu2ba2_2x2x2\summary.json
```

---

## 3. 参数表

| 参数 | 取值 | 默认 | 说明 |
|---|---|---|---|
| `--structure` | 文件或目录 | `.`（当前目录） | 未掺杂结构：`.xsd` 或 `.cif` 文件；或包含唯一 `*.xsd` 的目录（无 xsd 时接受唯一 `.cif`）。目录中有多个 `.xsd` 会报 `MULTIPLE_XSD`，不会猜。 |
| `--supercell NA NB NC` | 3 个正整数 | `1 1 1` | 对角超胞扩胞倍数；见第 4.3 节选择建议。 |
| `--dopant SPEC` | 可重复 | 无（必须至少一次） | 掺杂剂，价态必填。个数：`Eu3+=2`；浓度：`Eu3+=6.25at%`。只能取代插件声明的子晶格（Sr3SiO5 为 Sr，YAG 为 Y）；不能是母体元素，每种元素只能出现一次。 |
| `--compensation` | `vacancy` / `Li` / `Na` / `K` / `none` | `vacancy` | 电荷补偿方案，见第 4.2.3 节。 |
| `--out` | 目录路径 | `runs/run_<时间戳>` | 输出运行目录；会自动创建。 |
| `--json-summary` | 文件路径 | 无 | 另存 `summary.json`；无论是否指定，`<out>/summary.json` 都会尽量写出（指定路径与默认路径不同时两处都写）。 |
| `--max-combinations` | 浮点数 | `1e7` | **原始组合总数**上限（未对称约化的标签分配数）。超过则以 `COMBINATION_LIMIT` 退出。 |
| `--max-output` | 整数 | `0`（全量） | 最多枚举到 N 个对称轨道代表后停止写出，`0` = 全量。截断时 `summary.json` 的 `truncated=true`，报告顶部有醒目警告。注意：**指纹合并后最终 CSV 行数可能少于 N**（见第 5.2 节）；组合空间离奇大时的行为还受 `--truncation-strategy` 控制（见第 4.6 节）。 |
| `--skeleton-variants` | 整数 | `3` | 仅 `class-skeleton`：每个类占用向量最多输出 N 套结构（1=旧版每向量一套）。只增加输出，不改变原始组合数、Burnside 唯一数、电荷/补偿计算。 |
| `--plugin ID` | 字符串 | 自动匹配 | 强制指定具体晶胞插件（如 `sr3sio5` / `yag`）；不填则由组成+约化比+空间群自动匹配。 |
| `--list-plugins` | 开关 | — | 列出可用晶胞插件后退出。 |
| `--auto-supercell` | 开关 | 关闭 | 浓度模式自动扩胞（与 `--supercell` 互斥；只给 at% 浓度且省略 `--supercell` 时自动启用）。 |
| `--concentration-tolerance` | 浮点数 | `0.05` | 自动扩胞允许的浓度偏差（at%，0 = 必须精确）。 |
| `--auto-max-cells` | 整数 | `20` | 自动扩胞最多搜索的母体单胞数。 |
| `--auto-max-sites` | 整数 | `600` | 自动扩胞允许的最大可替代位点数。 |
| `--truncation-strategy` | `auto` / `prefix` / `class-skeleton` | `auto` | 超大组合空间的截断策略：`auto`=前缀枚举，单步 k-子集检查 > 5,000,000 时自动改类分布骨架；`prefix`=只用前缀枚举；`class-skeleton`=每个母体可替代位点类占用向量最多 N 套**确定性代表**（N=`--skeleton-variants`，默认 3；非随机、非全量穷举，会跳过 `--max-combinations` 检查）。详见第 4.6 节。 |
| `--symprec` | 浮点数（Å） | `1e-3` | spglib 对称性容差；同时用于位点分类、对称群构造和掺杂后剩余空间群判定。改变它会改变唯一构型数，报告/CSV 均以此参数为准。 |
| `--cn-cutoff` | 浮点数（Å） | `3.05` | Sr–O 配位距离截断；只影响 CN/键长等几何统计，不影响对称群与构型数。 |
| `--formats` | 逗号分隔 | `cif,xsd,poscar` | 每套构型写出的结构格式，可选任意组合；`poscar` 输出扩展名为 `.vasp`。 |
| `--jobs` | 整数 | `0`（自动） | 指纹计算与写文件的线程数；`0` = `min(8, CPU 核数)`。 |
| `--geometry-only` | 开关 | 关 | 允许输出非中性纯几何模型（主要配合 `--compensation none`）。 |
| `--allow-sr2sio4` | 开关 | 关 | 允许 Sr2SiO4 基体（Sr:Si:O = 2:1:4）；默认拒绝并提示。 |
| `--allow-extra` | 开关 | 关 | 忽略输入中的额外元素继续（不推荐；用于预处理/明确知道要忽略时）。 |
| `--strict-fingerprints` | 开关 | 关 | 关闭「指纹合并」：若不同 `canonical_signature` 的构型具有完全相同指纹，直接报 `FINGERPRINT_COLLISION`。默认（不加本开关）自动合并相同指纹的构型并保留一行。 |
| `--overwrite` | 开关 | 关 | 清空已存在的输出目录后重跑（清空该目录下所有内容，慎用）。 |
| `--version` | — | — | 打印版本并退出。 |

> `--dopant` 缺失 → `NO_DOPANT`；参数语法错误由 argparse 直接报错（退出码 2）。

---

## 4. 三个输入

### 4.1 结构：`--structure`

支持：

1. **完整晶胞** `.xsd`（P1 或已展开）：原子直接使用；
2. **不对称单元 + 空间群** `.xsd`：程序解析文件内 `Operators`（3×4 仿射矩阵，`:` 分隔），
   展开所有等价位置并去重，报告里 `读取方式` 会显示「不对称单元 + 空间群操作展开」；
3. `.cif`：用 pymatgen 读取第一个结构（`primitive=False`，保留文件晶胞）。

目录自动发现规则：

| 目录内容 | 行为 |
|---|---|
| 恰好 1 个 `*.xsd` | 使用它 |
| 0 个 `*.xsd`、恰好 1 个 `*.cif` | 使用该 CIF（日志提示） |
| 多个 `*.xsd` | `MULTIPLE_XSD`，请用 `--structure` 指定文件 |
| 没有 xsd 也没有唯一 cif | `STRUCTURE_NOT_FOUND` |

结构本身的要求：

- 能读取 `.xsd`（XML/格式错误报 `XSD_PARSE`）和 `.cif`；不支持的后缀或 CIF 解析失败报
  `STRUCTURE_READ`。两者都是退出码 2（运行目录已建立时 `summary.json` 中记录错误码）。
- 必须是**未掺杂母体**：约化后 Sr:Si:O 为 `3:1:5`（Sr3SiO5）或 `2:1:4`（Sr2SiO4，
  需 `--allow-sr2sio4`）。其他比例报 `STOICHIOMETRY`。
- 出现 Sr/Si/O 之外的元素报 `EXTRA_ELEMENTS`；**不要把上一次的输出结构当输入**。
  注意 `--allow-extra` 只是忽略额外元素，若这些元素替代了母体原子（例如一个 Sr 被 Eu
  替换），忽略后计量比仍会不符（如 Sr11Si4O20），不能修复输入。
- 程序不做弛豫、不做能量计算，也不判断结构是否物理合理；输入中的部分占据/无序/磁性
  信息不会被处理，请提前清理。

### 4.2 掺杂：`--dopant` 两种模式

#### 4.2.1 个数模式（count）

```
--dopant Eu3+=2
--dopant Eu3+=2 --dopant Ba2+=2
--dopant Eu3+=1 --compensation Na
```

- 数值是**超胞内**取代 Sr 的原子个数，必须是整数；
- 可重复传 `--dopant` 指定多种元素；每种元素只能出现一次，重复报 `DOPANT_DUPLICATE`；
- 价态必须显式写在元素后：`Eu3+`、`Ba2+`、`Li+`、`Na+`、`K+` 等；
- 掺杂剂总数不能超过超胞可替代位点总数，否则 `TOO_MANY_DOPANTS`。

#### 4.2.2 浓度模式（concentration）

```
--dopant Eu3+=6.25at%
--dopant Eu3+=6.25at% --dopant Ba2+=3.125at%
```

- at% 相对**超胞内全部可替代位点**（通用键 `n_sub_supercell`；Sr3SiO5 兼容保留 `n_sr_supercell`），不是相对全部原子；
- 换算：`n = round_half_up(at% / 100 × n_sr_supercell)`（四舍五入）；
  日志/报告会写出「精确值 → 取整 → 实际 at%」；
- 允许 `%` 或 `at%` 单位；浓度 0–100，负值/超 100% 报 `DOPANT_SYNTAX`；
- 实际 at% 与目标值的偏差会写进 CSV（`<El>_atpct`、`<El>_target_atpct`、
  `<El>_delta_atpct`）——小超胞/小浓度时取整偏差可能很大；
- 浓度换算后的原子数同样受组合数与枚举规模保护：大超胞 + 较高浓度很容易触发
  `COMBINATION_LIMIT` 或 `ENUMERATION_SCALE`，先用小超胞试跑。

> 同一元素不能在两种模式里各写一次（报 `DOPANT_DUPLICATE`）；不同元素可以混用两种
> 模式。最终采用的个数以日志消息、报告和 `summary.json` 的 `doping.counts` 为准。

#### 4.2.3 电荷补偿：`--compensation`

母体价态假设由插件提供（Sr3SiO5：Sr²⁺/Si⁴⁺/O²⁻；YAG：Y³⁺/Al³⁺/O²⁻）。只考虑插件声明的子晶格取代，Kröger–Vink 有效电荷：
`Eu_Sr^• = +1`、`Ba_Sr = 0`、`M_Sr^' = -1`（M = Li/Na/K）、`V_Sr'' = -2`。

| 方案 | 规则 | 示例 |
|---|---|---|
| `vacancy`（默认） | 空位补偿正有效电荷：`n_V_Sr = total_q / 2`，即 2 个 +1 电荷对应 1 个 V_Sr。要求 `total_q >= 0` 且为偶数；若为奇数，把**有效正电荷最大的掺杂剂个数上调 1**（日志说明），再计算空位。 | `Eu3+=2` → 1 个 V_Sr |
| `Li` / `Na` / `K` | 碱金属共掺提供 -1：`n_M = total_q`。要求 `total_q >= 0`；该元素不能同时作为独立 `--dopant` 输入。 | `Eu3+=2 --compensation Na` → 2 个 Na |
| `none` | 不补偿。`total_q == 0` 时正常；否则默认报 `CHARGE_NONNEUTRAL`，加 `--geometry-only` 才允许输出非中性几何模型（报告标记 NOT NEUTRAL）。 | `Eu3+=2 --compensation none --geometry-only` |

- 电荷在配置级再做一次独立校验：正常构型 `net_charge == 0`，否则不写出（`geometry-only`
  除外）；CSV 的 `net_charge` 列可直接筛选。
- 空位补偿只能补偿**正**有效电荷；若 `total_q < 0`（例如把 Li⁺ 当掺杂剂），只能改用
  `none --geometry-only` 或调整方案，否则报 `CHARGE_COMPENSATION`。
- 形式电荷是**建模假设**，不写入结构原子对象；做 CASTEP/DMol3/VASP 前须自行设置形式
  电荷与赝势。

### 4.3 超胞怎么选

超胞 Sr 位数：

```
n_sr_supercell = n_sr_parent × NA × NB × NC
```

`n_sr_parent` 是输入晶胞内的 Sr 数（Sr3SiO5 常规 P4/ncc / I4/mcm 晶胞为 12；
报告与 `summary.json` 的 `input.n_sr_parent` 会给出实际值）。掺杂浓度按
`n_sr_supercell` 换算。

原始组合数（未对称约化）：

```
raw = n_sr! / ( n_Sr_host! · n_Eu! · n_Ba! · … · n_V_Sr! )
```

以 12 Sr 的 Sr3SiO5 晶胞、`Eu3+=2`（空位补偿自动 1 个 V_Sr）为例：

| 超胞 | Sr 位数 | 原始组合数 | 备注 |
|---|---|---|---|
| 1×1×1 | 12 | 660 | 推荐先用它验证流程 |
| 2×2×1 | 48 | 51,888 | |
| 2×2×2 | 96 | 428,640 | 含 `--max-combinations` 默认 1e7 仍可通过 |
| 3×3×3 | 324 | 16,848,972 | 超过默认 1e7，需显式调高 |

再叠加第二个掺杂剂会乘性增长，例如 2×2×2、`Eu3+=2 Ba2+=2`（1 个 V_Sr）原始组合数约
**1.83×10⁹**，必须 `--max-combinations 2e9` 并配 `--max-output` 截断；更大浓度
（如 2×2×2、`Eu3+=6.25at%` → 6 Eu + 3 V_Sr）原始组合数约 1.1×10¹⁴，不要全量枚举。

选择建议：

1. **先 1×1×1 跑通**，核对位点类数、电荷、`summary.json` 的 Burnside 计数；
2. 稀释掺杂（≤2 个掺杂原子/晶胞）用 2×2×2 通常仍可全量；3×3×3 及以上先估算组合数；
3. 组合数接近或超过 `1e7` 时，显式提高 `--max-combinations` 并**务必**加
   `--max-output` 限制写出的结构数量（报告会自动标注「截断，非全量穷举」）；
4. 全量输出超过 20000 套时程序会以 `OUTPUT_TOO_LARGE` 停止，此时也需 `--max-output`；
5. 单个标签的「从剩余位点选 k 个」子集检查数有硬上限（`C(n,k) > 5,000,000`）：
   `auto` 会在此条件下自动改用 `class-skeleton`（见第 4.6 节）；`prefix` 若给了
   `--max-output` 可做惰性前缀枚举，否则报 `ENUMERATION_SCALE`；大浓度/大超胞应降低
   掺杂数或扩胞倍数；
6. `--max-output` 截断时只写前 N 套枚举代表，简并度/组合统计仍基于完整组合空间；
   「哪 N 套」由枚举顺序决定，不是按能量/物性排序；
7. 默认会把几何指纹完全相同的不同对称轨道合并为一行，因此 **CSV 行数可能少于
   `stats.unique_configurations`（Burnside 精确轨道数）**。需要逐轨道结果时加
   `--strict-fingerprints`。

### 4.4 两种超胞模式（手动 / 浓度自动）

- **手动模式**：显式给 `--supercell NA NB NC`，掺杂量可写个数或 at%（at% 相对该超胞的可替代位点）。
- **自动模式**：省略 `--supercell`，只给至少一个 `at%` 浓度；程序自动搜索合适超胞，并报告实际浓度偏差。
  规则：候选 = 整数对角超胞；先按目标 at% 换算整数计数并做电荷中性校验；在容差
  `--concentration-tolerance`（默认 0.05 at%）内取**单胞数最少**者；无候选满足容差时报
  `AUTOCELL_TOLERANCE`，不静默输出错误配比。

```powershell
# 手动：1x3x2，1 Eu + 8 Ba
python run_enum.py --structure examples/ICSD-18151-Sr3SiO5.cif ^
  --supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8 --out runs/manual

# 自动：只给 6.25 at% Eu3+（Sr3SiO5 + 空位补偿 → 2x2x2，6 Eu + 3 V，误差 0）
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% --out runs/auto

# 自动：YAG 5 at% Ce3+（同价，无补偿 → 1x1x5，6 Ce，误差 0）
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=5at% ^
  --compensation none --out runs/auto_yag
```

### 4.5 YAG 插件快速示例

```powershell
# YAG:Ce3+（同价取代 Y3+，无补偿）
python run_enum.py --structure plugins\yag\host.cif --supercell 1 1 1 ^
  --dopant Ce3+=1 --compensation none --out runs\yag_ce1

# 2 个 Ce3+：1x1x1 原始组合 276，对称唯一 8 套
python run_enum.py --structure plugins\yag\host.cif --supercell 1 1 1 ^
  --dopant Ce3+=2 --compensation none --out runs\yag_ce2

# 显式指定插件 / 查看可用插件
python run_enum.py --list-plugins
python run_enum.py --structure plugins\yag\host.cif --plugin yag --dopant Ce3+=1 ...
```

YAG 中 Ba²⁺ 等非等价价态默认会报 `CHARGE_NONNEUTRAL`（这是如实反映电荷模型）；
如确实需要非中性纯几何模型，可显式加 `--geometry-only`。

### 4.6 超大组合空间与截断策略

当组合空间大到无法逐轨道枚举（例如真实晶胞扩胞后掺入多个原子）时，用
`--truncation-strategy` 控制行为（默认 `auto`）：

| 策略 | 行为 |
|---|---|
| `auto`（默认） | 正常使用前缀枚举；枚举前若**第一个标签的单步 k-子集检查数 `C(n_sr,k) > 5,000,000`**，自动改用 `class-skeleton`（**不需要** `--max-output`；未给时骨架最多输出 5000 套） |
| `prefix` | 只用前缀枚举，不切换骨架；若某步 `C(n,k) > 5,000,000`：给了 `--max-output` 时按**惰性前缀枚举**（只生成前 N 个对称轨道代表后停止，`subset_guard_bypassed=true`）；没给 `--max-output` 时抛 `ENUMERATION_SCALE`（退出码 2） |
| `class-skeleton` | 强制使用类分布骨架：对**每个母体 Sr 位点类占用向量**生成最多 N 套代表构型（N=`--skeleton-variants`，默认 3；1=旧版每向量一套）。向量按字典序，`--max-output` 限制最终结构数（未给时最多 5000 套）。**会跳过 `--max-combinations` 检查**（因为不枚举原始组合；Burnside 唯一构型数仍精确计算）。**这是确定性代表，不是随机抽样，也不是全量穷举**；报告与 `summary.json` 会明确标注 |

`class-skeleton` 的要点：

- 「一个占用向量」= 每种掺杂/空位标签在母体 Sr 位点类（class）上分别占几个位点；
- 默认每个向量生成最多 3 套结构：首套按类的固定顺序填充（旧版行为），其余为同向量内
  确定性的旋转/反向填充变体；`--skeleton-variants 1` 可恢复“每向量一套”。结果是确定的
  （同一输入/参数可复现），但**不代表该类分布下的所有对称轨道**；
- 该模式**跳过 `--max-combinations` 检查**（原始组合数再大也能跑，因为不枚举原始组合），
  但仍会精确计算 Burnside 唯一构型数并写入 `summary.json`；`--max-output` 缺省时骨架
  最多输出 **5000** 套；
- 输出始终 `truncated=true`，不能据此声称「已枚举全部构型」；需要完整/逐轨道结果时
  请缩小超胞或掺杂量；
- 该模式下 Burnside 唯一构型数仍会计算并写入 `summary.json`，用于说明真实空间有多大。

相关 `summary.json` 字段：

| 字段 | 含义 |
|---|---|
| `stats.mode` | `prefix`（前缀枚举）或 `class-skeleton`（类分布骨架） |
| `stats.skeleton_variants` | `class-skeleton` 每向量最多输出的结构数（默认 3） |
| `stats.subset_guard_bypassed` | 是否绕过了常规单步子集上限（`class-skeleton` 恒为 `true`；惰性前缀枚举也为 `true`） |
| `stats.max_subset_combinations_seen` | 前缀枚举过程中见过的最大单步 `C(n,k)`；`class-skeleton` 为 `0` |

**真实超大空间示例**（`examples\ICSD-18151-Sr3SiO5.cif`，真实 ICSD 结构；超胞
`1 3 2` 共 72 个 Sr 位；1 个 Eu³⁺ + 8 个 Ba²⁺）：

- 原始组合数 **766,017,046,080**，Burnside 唯一构型数 **15,958,767,312**，全量枚举
  不可能完成；`class-skeleton` 会**跳过** `--max-combinations` 检查（默认 1e7 也不会
  拦截），但仍会在 `summary.json` 中精确给出 Burnside 唯一构型数；
- 精确组成（不补偿、仅几何，净电荷 +1）：

  ```bat
  python run_enum.py --structure examples\ICSD-18151-Sr3SiO5.cif --supercell 1 3 2 ^
      --dopant Eu3+=1 --dopant Ba2+=8 --compensation none --geometry-only ^
      --truncation-strategy class-skeleton ^
      --out runs\skeleton_exact
  ```

  → 默认 **51 套**结构（`stats.mode=class-skeleton`，`truncated=true`，净电荷 +1）；
    加 `--skeleton-variants 1` 则复现旧版 **18 套**；
- Li 中性变体（`--compensation Li`，Li 补 1 个正电荷，净电荷 0）：

  ```bat
  python run_enum.py --structure examples\ICSD-18151-Sr3SiO5.cif --supercell 1 3 2 ^
      --dopant Eu3+=1 --dopant Ba2+=8 --compensation Li ^
      --truncation-strategy class-skeleton ^
      --out runs\skeleton_li
  ```

  → 默认 **107 套**结构（Li 的加入使类占用向量数增加；`truncated=true`）；
    加 `--skeleton-variants 1` 则复现旧版 **36 套**。

> 再次强调：即使 51/107 套也仍是**骨架代表**，远少于真实唯一构型数（15,958,767,312），
> 不代表全量穷举结果，也不能用于统计构型分布或声称「已覆盖所有掺杂位点组合」。

---

## 5. 输出文件与 CSV 列字典

### 5.1 运行目录

```
<out>/
├─ configurations.csv      # UTF-8(BOM)，每套写出的不等价构型一行
├─ report.md               # 中文报告（建议先读）
├─ run.log                 # 带时间戳日志
├─ summary.json            # 始终尽量写出；--json-summary 可另存一份
└─ structures/             # 每套构型：.cif / .xsd / .vasp（由 --formats 决定）
```

结构文件名规则：

```
cfg_<编号4位>_<元素计数>_<超胞>_<签名短码>.<ext>
例：cfg_0001_Eu2_Va1_1x1x1_62cd89c4e8.cif
```

`Va` 表示 Sr 空位；`<超胞>` 形如 `2x2x2`；签名短码是 `canonical_signature` 的
SHA-1 前 10 位。

注意：

- `--max-output` 截断时最多枚举/写出前 N 个代表（`structures/` 与 CSV 行数一致；
  若随后发生指纹合并，CSV/结构文件只保留合并后的代表，行数会更少）；
- **默认指纹合并**：不同 `canonical_signature` 但几何指纹完全相同的构型会被合并为
  一行（保留 `config_id` 最小者，`degeneracy` 为该组各轨道简并度之和），被合并构型
  不写结构文件；`summary.json` 的 `stats.output_rows` / `merged_fingerprint_groups` /
  `merged_removed` 记录合并情况。加 `--strict-fingerprints` 可关闭合并（遇到指纹冲突
  直接报 `FINGERPRINT_COLLISION`）；
- 因此 `config_id` 在发生合并时**可能不连续**（被合并构型的编号不出现），这是正常的；
- 运行目录建立后的错误会写 `summary.json` 的 `status="error"`；而初始化阶段错误
  （`OUTPUT_PATH` / `OUTPUT_NOT_EMPTY`）在建立目录前就以退出码 2 结束，**不写**
  `summary.json`/`run.log`（详见第 6 节）；
- 生成的 `.xsd` 是 MS 23.1 XML 容器格式，已由程序自身解析器与 XML 解析器回读校验，
  但**未在真实 Materials Studio 中做真机导入验证**；MS 导入失败时请用 `.cif`。

### 5.2 `configurations.csv` 列字典

列顺序如下（`<El>` 为各掺杂元素符号，如 `Eu`、`Ba`）：

| 列名 | 含义 |
|---|---|
| `config_id` | 构型编号（从 1 开始，按枚举顺序；**不是**能量排序；指纹合并时编号可能不连续） |
| `supercell` | 超胞倍数，如 `2x2x2` |
| `n_sub_sites` | 超胞内可替代位点总数（Sr3SiO5 即 Sr 位数，YAG 即 Y 位数） |
| `substitution_element` | 该运行的可替代子晶格元素（`Sr` / `Y`） |
| `n_<El>` | 该掺杂元素的原子个数，如 `n_Eu`、`n_Ba` |
| `n_Va` | Sr 空位数（`V_Sr`）；无空位时不出现该列 |
| `formula_norm` | 按母体化学式单位（Z）归一化的化学式，空位记 `Va`，例如 `Sr2.25Eu0.5SiO5Va0.25` |
| `spacegroup_remaining` | 掺杂后结构用 spglib（同一 `symprec`）识别出的空间群符号 |
| `spacegroup_remaining_number` | 上述空间群编号（1–230） |
| `occupancy_by_class` | 按**母体可替代位点类**统计的占位，格式 `Y[18,6];Ce[1,0]` 或 Sr3SiO5 的 `Sr[5,4];Eu[2,0];Va[1,0]`：分号分隔各标签，方括号内按位点类顺序给出该标签在各类的个数；标签顺序为母体元素 → 各掺杂元素 → 补偿元素 → Va |
| `defect_geometry` | 缺陷/掺杂**团簇几何**（含空位）：对全部缺陷位点两两取周期最小镜像，按距离升序输出 `d.ddd(cos_a,cos_b,cos_c)`，分号分隔。`d` 为两缺陷位点距离（Å），括号内为位移矢量在三个晶格轴方向上的投影绝对值（除以轴长，0–1）；用于区分「距离相同但相对晶格取向不同」的构型。无缺陷或只有 1 个缺陷位点时为空 |
| `net_charge` | 该构型的净有效电荷；正常构型恒为 `0`，`--geometry-only` 下可能非 0 |
| `n_atoms_total` | 输出结构原子数（已扣除 Sr 空位） |
| `n_removed_atoms` | 因 Sr 空位删除的原子数（= V_Sr 数） |
| `dmin_<A>_<B>` | 两个标签（元素或空位 `Va`）间**最小周期距离**（Å，最小镜像），如 `dmin_Eu_Eu`、`dmin_Eu_Ba`、`dmin_Eu_Va`、`dmin_Ba_Va`、`dmin_Va_Va`。同标签对取**不同位点**间的最小距离（排除自配对）；异标签对取两组坐标的最小距离。某标签不足 2 个或该对不存在时该列缺省/留空 |
| `cn_<El>` | 掺杂元素位点的 Sr–O 平均配位数（按 `--cn-cutoff`，对每个掺杂位算 CN 后取平均，保留 3 位） |
| `mean_bond_<El>_O` | 掺杂元素位点的平均 Sr–O 键长（Å） |
| `<El>_atpct` | 该元素实际浓度：`n_<El> / n_Sr_sites × 100` |
| `<El>_target_atpct` | 浓度模式下请求的目标 at%；计数模式为空 |
| `<El>_delta_atpct` | 实际 − 目标 at%；计数模式为空 |
| `canonical_signature` | 规范签名：对超胞内每个 Sr 位按标签（`0`=Sr 母体，其余按「掺杂剂→补偿元素→空位」顺序取 1,2,…）组成的字符串，取对称群下字典序最小的像；相同签名 ⇔ 对称等价 |
| `signature_short` | 规范签名的 SHA-1 前 10 位（结构文件名后缀；仅作可读标识） |
| `degeneracy` | 简并度：未发生指纹合并时 = 该构型在对称群 G 下的轨道大小（`|G| / |稳定子|`）；若该行是多个指纹相同轨道的合并代表，则为组内各轨道简并度之和（可能大于 `stats.degeneracy_max`，后者按单个轨道统计） |
| `truncated_output` | 本次运行是否截断输出（`True`/`False`） |
| `files` | 该构型结构文件的相对**正斜杠**路径（相对于运行目录），分号分隔，如 `structures/cfg_0001_...cif` |

说明：

- 浮点列统一按不多于 3 位小数写出（如距离、键长、at%）；空值为空字符串。
- 未出现在文件中的元素（未掺杂）就没有对应 `n_`/`cn_`/`atpct` 列。
- `cn_`/`mean_bond_` 中的 CN 与键长只统计 Sr–O；掺杂位点也是按 Sr 位几何计算的
  模型量，不改变结构。
- 默认会把指纹相同（但规范签名不同）的构型合并为一行；指纹是粗粒化描述，
  合并可能把几何上仍有差异的对称轨道并入同一行，**不代表物理等价**。需要逐轨道
  输出时加 `--strict-fingerprints`（出现指纹冲突会报 `FINGERPRINT_COLLISION`）。
- `n_atoms_total`/`n_removed_atoms` 对同一占位方案的所有构型相同（原子数只由
  空位数决定）。

### 5.3 `summary.json`

始终尽量写出：默认 `<out>/summary.json`；`--json-summary` 指定其他路径时两处都写。
成功（`status="ok"`）：

| 字段 | 含义 |
|---|---|
| `status` / `error` | `"ok"` / `null`；失败时 `"error"` + `{code,message}` |
| `run_dir` / `command` | 输出目录 / 实际命令行 |
| `input` | `structure`、`supercell`、`host`、`formula`、`spacegroup`、`it_number`、`declared_spacegroup`、`n_atoms`、`n_asymmetric_atoms`、`expanded_from_asymmetric`、`n_sr_parent`、`n_sr_supercell`、`supercell_atoms`、`lattice`、`angles` |
| `doping` | `compensation`、`requested`、`counts`、`compensator`、`compensator_count`、`vacancies`、`net_charge`、`messages` |
| `stats` | `raw_combinations`、`unique_configurations`（Burnside 精确轨道数）、`enumerated`（枚举轨道数）、`output_rows`（最终 CSV 行数）、`merged_fingerprint_groups`、`merged_removed`、`truncated`、`max_output`、`max_combinations`、`sum_degeneracy_enumerated`、`degeneracy_min/max`、`degeneracy_histogram`、`mode`（`prefix`/`class-skeleton`）、`subset_guard_bypassed`、`max_subset_combinations_seen` |
| `classes` | 每个 Sr 位点类：`id`（从 1 开始）、`wyckoff`、`multiplicity`、`cn`、`mean_bond`、`min_bond`、`max_bond` |
| `configs` | 每套**最终写出**的构型（已合并）：`id`、`signature_short`、`degeneracy`、`formula`、`spacegroup`、`spacegroup_number`、`net_charge`、`files`、`occupancy_by_class` |
| `warnings` | 输入/对称性警告列表 |
| `report` / `csv` / `log` / `summary` | 各输出文件路径 |
| `elapsed_seconds` | 总耗时（秒） |

失败时通常只含 `status`、`error`、`run_dir`、`command`。
注意：若失败属于初始化阶段（`OUTPUT_PATH` / `OUTPUT_NOT_EMPTY`），程序不会写
`summary.json`（也不写 `run.log`），只在 stderr 打印 `[ERROR] CODE: message`。
建议程序化调用时**以 `status` 和 `error.code` 判断**，而不是解析 `run.log`。

### 5.4 `report.md`

包含：输入与母体判别、Sr 位点类表（Wyckoff/位数/CN/键长）、掺杂与电荷补偿明细、对称群与
组合穷举统计（含 Burnside 唯一构型数、枚举轨道数、指纹合并后写出数、简并度分布）、
完备性/去重/净电荷/结构回读校验（PASS/FAIL/SKIP）、前 15 套指纹摘要、输出文件说明、
`symprec`/`cn-cutoff` 等默认值与 **5 条边界声明**。截断输出时报告顶部有醒目警告。

---

## 6. 退出码与错误码

| 退出码 | 含义 |
|---|---|
| `0` | 成功 |
| `2` | 输入/用户错误（结构读取、掺杂、补偿、组合数上限、格式、输出目录等），如发生在运行目录建立之后，`summary.json` 中 `status="error"` |
| `1` | 未预期错误或内部错误（`UNEXPECTED` / `INTERNAL`），请把输入、命令、`run.log` 一并反馈 |

常见错误码（`summary.json` → `error.code`；标 * 的初始化阶段错误不写 `summary.json`，只在 stderr 打印）：

| 错误码 | 触发条件 |
|---|---|
| `STRUCTURE_NOT_FOUND` | 结构路径不存在；目录中没有 xsd 也没有唯一 cif |
| `STRUCTURE_READ` | 结构文件无法读取：CIF 损坏/解析失败、不支持的文件后缀（不是 `.xsd`/`.cif`）等，退出码 2 |
| `MULTIPLE_XSD` | 输入目录中有多个 `.xsd` |
| `EXTRA_ELEMENTS` | 结构中出现 Sr/Si/O 以外元素（多为误把输出结构当输入） |
| `STOICHIOMETRY` | 约化后 Sr:Si:O 不是 3:1:5 或 2:1:4 |
| `HOST_DISABLED` | 检测到 Sr2SiO4 但未加 `--allow-sr2sio4` |
| `DOPANT_SYNTAX` | 掺杂输入无法解析、缺整数/单位错误、负数、>100 at% |
| `DOPANT_VALENCE` | 缺少价态（如只写 `Eu=2`） |
| `DOPANT_ELEMENT` | 未知元素，或把 Sr/Si/O 当掺杂剂 |
| `DOPANT_DUPLICATE` | 同一元素重复声明（或补偿元素同时作为掺杂剂） |
| `TOO_MANY_DOPANTS` | 掺杂总数（含奇数上调后）超过 Sr 位总数 |
| `NO_DOPANT` / `NO_SR` | 未给 `--dopant` / 结构中没有 Sr |
| `COMPENSATION` / `CHARGE_COMPENSATION` | 补偿方案非法，或该方案无法补偿当前电荷组合 |
| `CHARGE_NONNEUTRAL` | 净电荷不为 0（`none` 未加 `--geometry-only`，或内部校验失败） |
| `COMBINATION_LIMIT` | 原始组合总数 > `--max-combinations` |
| `ENUMERATION_SCALE` | 前缀枚举（`prefix`，或 `auto` 未切换骨架时）单标签子集检查数 > 5,000,000 且未给 `--max-output`；可给 `--max-output` 启用惰性前缀枚举，或直接用 `--truncation-strategy class-skeleton`（见第 4.6 节） |
| `OUTPUT_TOO_LARGE` | 未截断的完整输出 > 20000 套 |
| `NO_CONFIGURATIONS` | 枚举结果为空（检查掺杂输入） |
| `FORMAT` | `--formats` 含未知格式（只允许 cif/xsd/poscar） |
| `FINGERPRINT_COLLISION` | 不同签名构型指纹相同（**仅在加 `--strict-fingerprints` 时**报错；默认自动合并） |
| `SYMMETRY_REDUCTION` | 枚举出重复规范签名（对称群/枚举不自洽，拒绝输出） |
| `OUTPUT_PATH` * | 拒绝危险/不可用的 `--out` 目标（盘符根目录、当前工作目录、项目根目录或其上级目录，或无法创建/清理的目录）；请改用 `runs/xxx` 这类子目录，退出码 2 |
| `OUTPUT_NOT_EMPTY` * | 输出目录已存在且非空（加 `--overwrite` 或换目录）；发生在运行目录建立之前，退出码 2 |
| `INTERNAL` / `UNEXPECTED` | 内部/未预期错误（退出码 1） |
| `XSD_PARSE` | `.xsd` 解析失败（XML 错误、缺少 `<SymmetrySystem>`/空间群、无原子、重叠原子、晶格奇异等），退出码 2 |
| `SYMMETRY` | 对称群构造/校验失败（映射偏差过大、非双射、群不封闭、Burnside 不整除等），退出码 2 |
| `HOST` / `DOPING` | `HostError`/`DopingError` 在缺少具体错误码时的兜底码（正常输入错误会给出更具体的码，如 `EXTRA_ELEMENTS`） |
| `ERROR` | 其他无专用错误码的异常（一般不应出现；以消息正文为准） |

> **初始化阶段错误**（`OUTPUT_PATH`、`OUTPUT_NOT_EMPTY`）发生在运行目录/日志建立之前：
> 程序只在 stderr 打印一行 `[ERROR] CODE: message` 并以退出码 2 结束，**不打印 traceback**，
> 也**不写 `summary.json`/`run.log`**；若该目录里已有上一次运行的旧文件，它们保持原样，
> 不要误读为本次结果。其余错误（运行目录已建立后）会写 `summary.json` 的
> `status="error"` + `error.code`。

---

## 7. 故障排查

| 现象/消息 | 可能原因 | 处理 |
|---|---|---|
| **`EXTRA_ELEMENTS`: 检测到额外元素 …** | 输入不是未掺杂母体；最常见是把上一次输出结构（含 Eu/Ba/空位）又当输入 | 换回原始未掺杂结构。`--allow-extra` 会忽略这些元素（不推荐），且若额外元素替代了母体原子，忽略后计量比仍会不符、无法修复 |
| **`STOICHIOMETRY`: 基体计量比不符** | 输入可能是别的结构、只存了不对称单元但无算符、或晶胞不完整 | 核对 Sr:Si:O 约化比应为 3:1:5；对无空间群信息的文件先在 MS 中转换为 P1 完整晶胞或用 CIF；检查是否选错文件 |
| **`HOST_DISABLED`（Sr2SiO4）** | 检测到 2:1:4 基体 | 确需 Sr2SiO4 时加 `--allow-sr2sio4`，否则换 Sr3SiO5 输入 |
| **`.xsd` 解析失败**（错误码 `XSD_PARSE`，消息如 `XML parse error` / `no <SymmetrySystem> element` / `no atoms found` / `overlapping atom(s)`） | 文件不是周期性 3D xsd、XML 损坏、坐标重叠、P1 文件重复原子 | 用 MS 重新导出 xsd；或改存 `.cif`；确认文件是 Periodic 3D 结构而非分子/表面文档 |
| **不支持的文件类型 / CIF 解析失败**（错误码 `STRUCTURE_READ`，退出码 2；消息 `unsupported structure file type` / `failed to parse CIF`） | 传入了 `.car`、`.msi`、`.pdb` 等；或 CIF 损坏 | 只用有效的 `.xsd` 或 `.cif`；`.xsd` 无法解析时改存 `.cif` |
| **`COMBINATION_LIMIT`** | 原始组合数超过 `--max-combinations`（默认 1e7） | 减小超胞、降低掺杂个数/浓度；确需大算力时显式调高该值，并配 `--max-output` |
| **`ENUMERATION_SCALE`** | 单标签子集检查数超过内核硬上限（5,000,000），且未启用截断 | 加 `--max-output N`（惰性前缀枚举）或 `--truncation-strategy class-skeleton`（确定性骨架，非全量）；或减小超胞/掺杂数。超大但只有部分结果的需求见第 4.6 节真实示例 |
| **`CHARGE_NONNEUTRAL`** | `--compensation none` 且净电荷非 0 | 改用 `vacancy`/`Li`/`Na`/`K`；或确实只需几何模型时加 `--geometry-only` |
| **`CHARGE_COMPENSATION`** | 空位/碱金属方案无法补偿（例如总有效电荷为负） | 调整掺杂剂/价态/方案；负电荷组合只能 `none --geometry-only` 或重新设计掺杂 |
| **对称约化异常**（错误码 `SYMMETRY` 或 `SYMMETRY_REDUCTION`）：消息含 `symmetry group construction is inconsistent` / `does not map the selected sites` / `not a bijection` / `not divisible by the group order` | 结构不完整/坐标容差与 `--symprec` 不匹配；或对称群构造与结构不自洽 | 检查结构是否有重叠/缺失原子；尝试不同 `--symprec`（如 1e-2 / 1e-4）；看 `run.log` 完整消息；确认输入是理想母体结构 |
| **MS 无法导入输出 `.xsd`** | MS 版本/模板差异；程序未做 MS 真机验证 | 直接使用同构型的 `.cif`（或 `.vasp`）导入 MS；CIF 通用、MS 可直接打开，内容等价 |
| **目录里多个 `.xsd`：`MULTIPLE_XSD`** | 程序不猜文件 | 用 `--structure <具体文件>` 指定；或整理目录只留一个未掺杂 xsd |
| **需要 Materials Studio GUI / Perl 吗？** | 不需要 | `.xsd` 按 XML 直接读写，所有计算（展开、对称群、枚举）都是纯 Python + spglib，无需 MS 安装、GUI/COM 或 Perl 脚本接口。输出的 `.xsd` 遵循 MS 23.1 XML 容器格式且经程序自检回读，但**未做 MS 真机验证**；导入失败请用 `.cif` |
| **`FINGERPRINT_COLLISION`（仅 `--strict-fingerprints`）** | 不同对称不等价构型的指纹（剩余空间群/类占位/距离/CN/键长/化学式/电荷）完全相同 | 去掉 `--strict-fingerprints` 即默认自动合并（CSV 行数减少、`merged_*` 记录在 `summary.json`）；合并属粗粒化，可能把几何上仍有差异的轨道并入一行，需要逐轨道结果时应评估指纹粒度 |
| **`OUTPUT_TOO_LARGE`** | 全量输出超过 20000 套 | 加 `--max-output N` 截断（报告会标注非全量穷举）；或增大 `--max-combinations` 不再需要时降低超胞 |
| **`OUTPUT_NOT_EMPTY`**（退出码 2） | `--out` 目录非空 | 换新目录，或加 `--overwrite` 清空（会删除该目录下全部内容）。该错误在建立运行目录前发生：只在 stderr 打印一行错误、不写 `summary.json`/`run.log`、无 traceback |
| **`OUTPUT_PATH`**（退出码 2） | `--out` 指向盘符根目录、当前目录、项目根目录或其上级目录，或目录无法创建/清理（被占用等） | 使用 `runs/xxx` 这类项目内子目录；同样不写 `summary.json`、无 traceback |
| **运行很慢** | 枚举/指纹/写结构开销随构型数增长 | 先用 `--max-output` 小样本试跑；减少 `--formats`；增大 `--jobs`；缩小超胞 |

---

## 8. 常用命令模板

```bat
:: 1) 单个 Eu 掺杂，默认空位补偿
python run_enum.py --structure .\input --supercell 1 1 1 --dopant Eu3+=2 --out runs\eu2

:: 2) 浓度模式：6.25 at% Eu（1x1x1 的 12 个 Sr -> 0.75 -> 取整 1 -> 空位补偿上调为 2 Eu）
python run_enum.py --structure .\input --supercell 1 1 1 --dopant Eu3+=6.25at% --out runs\eu625
::    注意：2x2x2 的 6.25at% = 6 Eu（+3 V_Sr），原始组合数约 1.09e14，默认会被
::    COMBINATION_LIMIT 拒绝；即使调高 --max-combinations 还会触发 ENUMERATION_SCALE，
::    因此大超胞+高浓度请先用 1x1x1 或减小浓度。

:: 3) Eu + Ba 共掺，空位补偿（2 个 Eu 产生 1 个 V_Sr）
python run_enum.py --structure .\input --supercell 2 2 2 ^
    --dopant Eu3+=2 --dopant Ba2+=2 --max-combinations 2e9 --max-output 100 ^
    --out runs\eu2ba2

:: 4) 碱金属共掺补偿
python run_enum.py --structure .\input --supercell 1 1 1 --dopant Eu3+=2 ^
    --compensation Na --out runs\eu2na2

:: 5) 非中性纯几何模型（仅结构枚举，不用于电荷相关分析）
python run_enum.py --structure .\input --supercell 1 1 1 --dopant Eu3+=2 ^
    --compensation none --geometry-only --out runs\eu2_geom

:: 6) 只出 CIF、限制线程
python run_enum.py --structure .\input --supercell 2 2 2 --dopant Eu3+=2 ^
    --formats cif --jobs 4 --out runs\eu2_cif

:: 7) 只计算并查看统计、不写 20000+ 结构
python run_enum.py --structure .\input --supercell 2 2 2 --dopant Eu3+=2 ^
    --max-output 10 --out runs\eu2_preview

:: 8) 组合空间极大：类分布骨架（确定性代表，非随机、非全量穷举）
python run_enum.py --structure examples\ICSD-18151-Sr3SiO5.cif --supercell 1 3 2 ^
    --dopant Eu3+=1 --dopant Ba2+=8 --compensation none --geometry-only ^
    --truncation-strategy class-skeleton --out runs\skeleton_exact
```

---

## 9. 使用边界与假设

1. 只枚举 Sr 位的取代/空位；不处理间隙、反位、团簇、表面/界面等缺陷。
2. 母体价态与形式电荷是建模假设（Sr2+/Si4+/O2-/Eu3+/Ba2+/M+），**不写入原子对象**；
   做 CASTEP/DMol3/VASP 前须自行设置形式电荷与赝势。
3. 电荷补偿是结构模型假设，不代表缺陷热力学；不同方案应比较形成能后再定。
4. 对称约化按所选 `symprec` 与空间群判定，容差不同会改变唯一构型数；报告里写明 `symprec`。
5. 结构对称不等价且局域几何不同 ≠ 带隙/发光/形成能一定不同；最终物性差异需后续 DFT
   或实验验证，程序不得谎称「保证物性不同」。
6. 扩胞越大组合数爆炸越快，上量子计算前先评估算力与构型数量。
7. 不做几何弛豫与能量计算；输入结构不判断物理合理性；部分占据/无序/磁性信息需在输入前清理。
8. 只支持对角超胞 `(NA, NB, NC)`，不支持任意非对角超胞矩阵。
9. `class-skeleton` 只按母体 Sr 位点类占用向量给出**确定性代表骨架**：不是随机抽样，
   也不是全量穷举，不能据此声称「已覆盖所有构型」或统计构型分布；需要完整结果请缩小
   超胞/掺杂量或增大 `--max-combinations` 后用 `prefix`/`auto` 枚举。
