# 晶胞插件（Cell Plugins）

本工具采用「**内核 + 具体晶胞插件**」架构：

- **内核**（`dopenum/`）只做与材料无关的事：结构读写、超胞、空间群/置换群、对称轨道枚举、Burnside 计数、指纹、输出、CLI/UI。
- **插件**（`plugins/<id>/`）描述**一个具体晶胞**：母体结构、可替代子晶格、位点分类参数、形式价态、允许的电荷补偿方案、报告文案与选样策略。
- 当前内置两个插件：`sr3sio5`（Sr3SiO5, P4/ncc, ICSD-18151，替 Sr 位）与 `yag`（YAG:Y3Al5O12, Ia-3d，替 Y 位）。

## 1. 目录结构

```
plugins/
  sr3sio5/
    plugin.toml      # 该晶胞的全部规则
    host.cif         # 该晶胞的未掺杂母体（单胞即可，原子可为 P1 全胞）
  yag/
    plugin.toml
    host.cif
```

> 一个具体晶胞 = 一个插件目录。同一化学成分的不同多晶型（如 Sr3SiO5 的 P4/ncc 与 I4/mcm）、不同晶格常数的结构，应各自建一个插件；用户输入结构时按「元素组成 + 约化计量比 + 空间群」自动匹配最接近的插件。

## 2. 发现、匹配与选择

- 自动匹配：CLI/桌面版读取输入结构后，内核计算元素重叠、约化计量比与 spglib 空间群，选择得分最高的插件。
- 显式指定：`--plugin yag`（CLI）。桌面版默认自动匹配。
- 列出插件：`python run_enum.py --list-plugins`。
- 扫描目录（优先级从高到低）：环境变量 `DOPENUM_PLUGIN_PATH`（多个用 `;` 分隔）、便携版 `<exe目录>/plugins`、源码 `<项目根>/plugins`、当前目录 `./plugins`。
- 插件来源可用环境变量扩展，便于把自定义晶胞插件放在项目外。

## 3. `plugin.toml` 字段说明

```toml
id = "yag"                          # 唯一 id（匹配/日志/输出中使用）
name = "Y3Al5O12"                   # 宿主化学式（summary.input.host）
display_name = "YAG (Y3Al5O12, Ia-3d)"
version = "1.0.0"

[host]
file = "host.cif"                    # 相对插件目录的母体结构文件（cif/xsd 均可，需可被读取）
cell_formula = "Y24Al40O96"          # 单胞完整化学式（校验/报告用）
spacegroup = "Ia-3d"                 # 文献空间群（仅展示；实际以 spglib 识别为准）
it_number = 230

[substitution]
element = "Y"                        # 可替代子晶格元素
label = "Y"                          # 报告/界面显示名（如 "Sr"）

[site_classes]
cutoff_A = 2.80                      # 母体-氧配位截断（A）
expected = [                         # 该晶胞应识别出的位点类（可选但推荐）
  { wyckoff = "c", multiplicity = 24, cn = 8 },
]

[charge]
compensations = ["none"]            # 允许的补偿方案：vacancy / Li / Na / K / none
default = "none"                    # CLI 未给 --compensation 时的默认值
[charge.valences]                   # 母体元素与补偿元素的价态（掺杂剂价态由用户输入指定）
Y = 3
Al = 3
O = -2

[[host.reject]]                     # 可选：明确拒绝的计量比（如 Sr2SiO4）
ratio = { Sr = 2, Si = 1, O = 4 }
code = "HOST_DISABLED"
message = "该基体默认停用；如确需使用请加 --allow-sr2sio4。"
allow_flag = "allow_sr2sio4"        # 对应 CLI --allow-sr2sio4

[report]
literature_note = "仅注释，不参与建模……"
boundary_statements = [             # 报告末尾必须原样保留的边界声明
  "……",
  "……",
]

[selection]
strategy = "class-skeleton"         # 默认：每个母体位点类占用向量最多 3 套代表
```

### 关键语义

- **子晶格**：目前每个插件只支持一个可替代子晶格元素（Sr 或 Y）。骨架元素（Si/O、Al/O）不动。
- **位点分类**：spglib 等价原子得到 Wyckoff 类，再以母体-氧 CN/键长交叉核对。`expected` 用于校验类数/多重度；CN 不一致只给警告（允许同一晶胞的弛豫后结构/相近晶胞），类数或多重度不一致会报错 `HOST_CLASSES`。
- **价态模型**：掺杂剂价态由用户输入（如 `Ce3+=1`）；有效电荷 = 掺杂价态 − 母体子晶格价态。`compensations` 决定可用方案：
  - `vacancy`：母体子晶格空位 V（有效电荷 −z_host），按中性要求配比；正电荷不足整除时自动上调施主数目（如 2 Eu³⁺ : 1 V_Sr，YAG 下为 z_host 个 +1 : 1 V_Y）。
  - `Li/Na/K`：共掺补偿（有效电荷 = z_comp − z_host）。
  - `none`：不补偿；净电荷必须是 0，否则报 `CHARGE_NONNEUTRAL`，除非显式 `--geometry-only`。
- **报告**：`report.literature_note` 与 `boundary_statements` 由插件提供，内核只渲染通用部分。
- **代表集**：`selection.strategy` 目前为 `class-skeleton`（按母体类占用向量的确定性代表），后续可在插件中声明分层/多样性选样参数。

## 4. 使用示例

```powershell
# 列出插件
python run_enum.py --list-plugins

# Sr3SiO5：1 个 Eu3+（自动匹配 sr3sio5，默认空位补偿）
python run_enum.py --structure examples/input_synthetic --supercell 1 1 1 --dopant Eu3+=2 --out runs/sr_demo

# YAG：Ce3+ 同价取代 Y3+，无补偿，1x1x1（24 个 Y 位）
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=1 --compensation none --out runs/yag_ce1

# YAG：2 个 Ce3+（1x1x1 枚举 276 种组合 → 8 个对称不等价轨道）
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=2 --compensation none --out runs/yag_ce2

# 强制指定插件
python run_enum.py --structure plugins/yag/host.cif --plugin yag --dopant Ce3+=1 ...
```

YAG 中若使用非等价的价态（如 Ba2+ 替 Y3+），默认 `none` 方案会报 `CHARGE_NONNEUTRAL`；这是如实反映电荷模型，不要静默改价态。需要该模型时可用 `--geometry-only` 明确标注为纯几何模型，或在插件 `compensations` 中扩展补偿方案。

## 5. 新增一个具体晶胞插件（步骤）

1. 准备未掺杂母体结构（`.cif`/`.xsd`），确认空间群与化学式。
2. 复制一个现有插件目录，改 `id`/`name`/`display_name`、`host.file`、`cell_formula`、`substitution.element`。
3. 用内核辅助命令查看真实位点分类与 CN（推荐先用 `--cn-cutoff` 试）：
   ```powershell
   python -c "from dopenum.model import read_structure; from dopenum.classify import coordination_table; c=read_structure('plugins/yag/host.cif'); cs,_,i=coordination_table(c, cutoff=2.8, element='Y'); print([(x.wyckoff,x.multiplicity,x.cn,round(x.mean_bond,3)) for x in cs], i['spglib_symbol'])"
   ```
4. 填写 `expected`、价态与补偿方案；用 `--dopant` 小规模试跑，检查 `HOST_CLASSES`/`DOPANT_ELEMENT`/`CHARGE_*` 错误是否符合化学预期。
5. 在 `host.reject` 中登记明确拒绝的杂相/错误计量比（可选）。
6. 设置报告文案（文献注释、边界声明）。
7. 便携版：把插件目录放入便携包 `plugins/`（打包脚本会自动复制），冻结 exe 会从 `<exe目录>/plugins` 与 `<exe目录>/../plugins` 扫描。

## 6. 当前限制（如实说明）

- 每个插件只开放一个可替代子晶格元素；多子晶格（如 YAG 的 Y 位 + Al 位）暂不做。
- 空位补偿只支持「母体子晶格空位」；阴离子空位（V_O）补偿尚未实现。
- 插件是本地可信文件；`plugin.toml` 为纯声明式数据，不执行代码。
- 代表集目前仍是 `class-skeleton`（按类占用向量，默认每向量最多 3 套）；不是全量枚举、也不是均匀随机抽样。
- 结构生成仍是未弛豫的替位结构；氧化态不写入结构文件；`.xsd` 未做 MS 真机验证。
