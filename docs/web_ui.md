# 晶胞掺杂构型枚举 · 本地 Web UI 使用说明

本目录提供的 Web UI 是命令行枚举引擎 `run_enum.py` 的本地图形前端：

- 纯本地离线运行，仅监听 `127.0.0.1`，不会访问互联网，也不加载任何 CDN / 外部字体。
- 中文界面，单页操作，后台子进程调用引擎，页面轮询状态并显示实时日志。
- 整个项目文件夹可以直接拷贝到另一台 Windows 电脑使用（重新安装 Python 依赖即可）。

---

## 1. 文件清单

| 路径 | 作用 |
| --- | --- |
| `run_web.py` | Web 服务入口（命令行参数见下文） |
| `webapp/app.py` | Flask 应用（表单校验、任务调度、结果展示、下载） |
| `webapp/templates/` | Jinja2 页面模板（首页、任务页、错误页） |
| `webapp/static/` | 本地 CSS / JS（无外部资源） |
| `webapp/requirements-web.txt` | Web UI 额外依赖：`flask` |
| `webapp/_stub_engine.py` | 仅用于自动化测试的假引擎，不会用于真实计算 |
| `webapp/_fixtures/` | 测试用最小结构文件 |
| `webapp/test_webapp.py` | 端到端自动化测试（使用 stub 引擎） |
| `webapp/runs/` | 运行后自动生成的任务目录根路径（可整体删除） |
| `docs/web_ui.md` | 本文档 |

> 真实计算仍然由项目根目录的 `run_enum.py` / `dopenum/` 完成，Web UI 不修改这些文件。

---

## 2. 安装

要求：Windows + Python 3.10 以上（本项目使用 Python 3.14），且已经安装科学计算依赖（`requirements.txt`）。

```powershell
cd <repo-root>

# 1) 引擎依赖（若尚未安装）
python -m pip install -r requirements.txt

# 2) Web UI 依赖（Flask）
python -m pip install -r webapp/requirements-web.txt
```

若不确定 Flask 是否已安装，可先检查：

```powershell
python -c "import flask; print(flask.__version__)"
```

---

## 3. 启动

```powershell
cd <repo-root>
python run_web.py
```

看到如下输出后，用浏览器打开 <http://127.0.0.1:8765/>：

```
晶胞掺杂构型枚举 - 本地 Web UI
访问地址：http://127.0.0.1:8765/
引擎命令：<python.exe 路径> ...\run_enum.py
任务目录：...\webapp\runs
仅本机可用，不会访问互联网。按 Ctrl+C 停止服务器。
```

常用参数：

```powershell
python run_web.py --port 8766          # 端口被占用时换一个端口
python run_web.py --debug              # Flask 调试模式（仍只监听 127.0.0.1）
python run_web.py --engine-cmd "python D:\other\run_enum.py"   # 指定其他引擎脚本
python run_web.py --runs-dir D:\Sr3SiO5_runs                  # 自定义任务目录
```

安全限制：`--host` 只接受 `127.0.0.1`、`localhost`、`::1`；填写其他地址会被直接拒绝，避免把工具意外暴露到局域网。

停止服务：在运行窗口按 `Ctrl+C`。后台正在运行的任务会随页面服务器一起停止，建议等任务完成后再关闭窗口。

---

## 4. 功能说明

### 4.1 新建任务

1. **结构输入**（二选一，不能同时填写）
   - 上传 `.xsd` / `.cif` 文件（上限 64 MB，保存为随机 ASCII 文件名，原始文件名记录在任务元数据中）；
   - 或填写本机上已存在的结构文件 / 包含结构文件的目录路径（引擎支持目录输入）。
2. **超胞大小**：`a / b / c` 三个方向倍数，默认 `1 1 1`，范围 1–20。
3. **掺杂元素**（动态行，最多 8 行）：
   - 每行：元素符号、价态（1–8）、数量、单位；
   - 默认预填 `Eu3+ = 2` 和 `Ba2+ = 2` 两行，可修改或删除；
   - “个数”表示超胞中该元素的原子个数；
   - “at%（相对 Sr 位）”会先解析结构得到母胞 Sr 位点数，乘以超胞倍数得到超胞 Sr 位点数 `N`，再按 `四舍五入(at% / 100 × N)` 换算成原子个数。换算结果显示在任务参数里；如果换算结果为 0 或超过 Sr 位点数会直接报错。
   - 同一元素不能重复出现；掺杂原子总数超过 Sr 位点数会报错。
4. **电荷补偿方式**：`vacancy`（空位补偿，2 个三价掺杂 : 1 个 Sr 空位）、`Li`、`Na`、`K`、`none`。
5. **高级选项**（可折叠，一般保持默认）：
   - 最大输出构型数 `max-output`、最大组合数 `max-combinations`；
   - 对称性容差 `symprec`、配位数截断 `cn-cutoff`；
   - 输出格式 `formats`（默认 `cif,xsd,poscar`，英文逗号分隔）；
   - 开关：`geometry-only`、`allow-sr2sio4`、`allow-extra`。

点击“开始枚举”后跳到任务页。

### 4.2 任务页

- 顶部显示任务编号、状态（排队中 / 运行中 / 已完成 / 出错）、当前阶段、创建/开始/结束时间和退出码。
- 运行中每 1.5 秒自动刷新状态与日志末尾；完成后自动加载结果。
- 日志区优先显示引擎写入的 `run.log`，否则显示引擎 stdout；stderr 单独折叠显示。
- 出错时显示中文错误信息、引擎错误代码和 stderr 末尾输出。

### 4.3 结果展示

- **统计卡片**：原始组合数、去重后构型数、已枚举构型数、是否截断、最大输出、最小/最大简并度、枚举简并度总和。
- **输入结构信息**：结构、超胞、母体 host、空间群与编号、母胞 Sr 位点数。
- **掺杂与补偿**：补偿方式、请求值、实际计数、空位数、净电荷、引擎说明信息。
- **Sr 位点分类表**：编号、Wyckoff、多重度、配位数、平均/最短/最长键长。
- **构型表**：ID、签名、简并度、化学式、空间群（含编号）、净电荷、各位点占据、结构文件下载链接（超过 300 条时页面只显示前 300 条，完整数据请用 CSV/ZIP）。
- **警告**：引擎返回的 warnings 列表。

### 4.4 下载

- 整个运行目录的 ZIP（包含 `meta.json`、上传的结构、`out/` 全部输出）。
- `configurations.csv`、`report.md`、`run.log`（按 summary.json 中的路径，同时兜底常见文件名）。
- 单个结构文件（页面底部的运行目录文件列表，以及构型表中的结构链接）。

所有下载路径都会先解析并检查必须位于该任务的 `out/` 目录内，任何 `..`、绝对路径、反斜杠穿越请求都会返回 404，无法读取任务目录以外的文件。

---

## 5. 任务目录结构

默认保存在 `webapp/runs/`（可用 `--runs-dir` 修改）。每个任务一个目录：

```
webapp/runs/<12位任务编号>/
├─ meta.json            # 任务元数据：状态、参数、命令、退出码、错误信息
├─ upload/
│  └─ structure_<随机>.xsd|cif   # 上传的结构（原始文件名记录在 meta.json）
├─ out/                 # 引擎输出目录（--out / --json-summary 指向这里）
│  ├─ summary.json
│  ├─ run.log
│  ├─ configurations.csv
│  ├─ report.md
│  └─ structures/...    # 各构型结构文件（具体布局由引擎决定）
├─ engine_stdout.log    # 引擎 stdout
└─ engine_stderr.log    # 引擎 stderr
```

页面底部的文件列表来自 `out/` 目录实际文件，即使引擎输出的文件名与默认约定不同也能下载。

`webapp/runs/` 只增不减，可随时整体删除；删除前请先停掉正在运行的任务。

---

## 6. 与引擎的命令行契约

Web UI 调用方式（子进程，不使用 `shell=True`，UTF-8 编码）：

```
<python> run_enum.py --structure <路径> --supercell NA NB NC \
  --dopant Eu3+=2 [--dopant Ba2+=2] --compensation {vacancy,Li,Na,K,none} \
  --out <任务目录>/out --json-summary <任务目录>/out/summary.json \
  [--max-output N] [--max-combinations X] [--symprec X] \
  [--formats cif,xsd,poscar] [--cn-cutoff 3.05] \
  [--geometry-only] [--allow-sr2sio4] [--allow-extra]
```

- 退出码 `0` = 成功；`2` = 用户/输入错误；其他 = 异常。
- `summary.json` 应尽量总是生成，字段按项目约定读取；**缺少字段或个别字段为 `null` 不会导致页面崩溃**（会显示 “—”）。
- 页面从 `summary.json` 读取：`status`、`error{code,message}`、`input{...}`、`doping{...}`、`stats{...}`、`classes[]`、`configs[]`、`warnings[]`、`report`、`csv`、`log`。
- 若 `summary.json` 缺失或不是合法 JSON，任务页会显示退出码、stderr 末尾和 `summary.json` 相关的中文提示，不会出现空白页面。
- `--engine-cmd` 可替换引擎命令，便于用 `webapp/_stub_engine.py` 做无计算测试。

---

## 7. 测试

无需真实引擎，使用仓库内的 stub 引擎即可跑完整端到端测试：

```powershell
cd <repo-root>
python webapp/test_webapp.py -v
```

覆盖内容：

- 首页表单渲染（中文、默认 Eu/Ba 行、动态行模板、无外网资源）；
- 上传结构 → 后台运行 → 状态变为 `done` → 结果页 / 统计 / 构型 / 警告；
- 下载 CSV、单个结构文件、ZIP（内容含 `out/summary.json`）；
- at% 换算（测试结构含 3 个 Sr 位点，66.6667 at% → 2 个原子）；
- 引擎返回错误（退出码 2，带 summary.json）和引擎崩溃（无 summary.json）两种失败路径；
- 引擎脚本缺失；
- 表单校验错误（超胞为 0、同时填写两种结构来源、无掺杂行、非法 formats、目录 + at%）；
- 路径穿越（`..%2F`、`..%5C`、绝对路径、跨目录文件）全部被拒绝；
- 未知 / 非法任务编号返回 404。

---

## 8. 常见问题与排查

| 现象 | 原因与处理 |
| --- | --- |
| 首页提示“未找到引擎脚本” | 项目根目录缺少 `run_enum.py`，或启动时 `--engine-cmd` 指向了不存在的路径。确认文件存在后重启。 |
| 任务页提示“没有生成 summary.json” | 引擎异常退出。查看任务页 stderr 末尾；常见原因：结构文件无法解析、掺杂/补偿组合不被接受、Python 依赖缺失。 |
| 提示“无法解析结构以换算 at%” | 使用 at% 时需要用 `dopenum` 读取结构。确认结构文件是合法的 `.xsd` / `.cif`，或改用“个数”单位。 |
| 启动时报端口被占用 | 换端口：`python run_web.py --port 8766`。 |
| 浏览器打不开页面 | 确认服务窗口仍在运行，地址为 `http://127.0.0.1:8765/`；页面只在本机可访问。 |
| 中文显示乱码 | 引擎与 Web 服务均强制 UTF-8 输出；若终端仍乱码，可先执行 `$env:PYTHONUTF8=1` 后再启动。 |
| 任务长时间“运行中” | 枚举可能确实较慢；可先调小超胞或设置 `max-output` / `max-combinations`。日志会持续刷新。 |
| 想清空历史 | 停止服务后删除 `webapp/runs/` 整个目录即可。 |

### 防火墙与网络

- Flask 服务只绑定 `127.0.0.1`，Windows 防火墙不会弹出“允许访问网络”的提示，也不需要放行任何端口。
- 其他电脑无法通过局域网访问本工具；这是有意的安全设计。
- 页面、CSS、JS、字体全部本地提供，运行过程中不产生任何外部网络请求。

### 拷贝到另一台电脑

1. 复制整个 `<repo-root>` 文件夹到新电脑（路径保持纯 ASCII 更稳妥）。
2. 安装 Python 3.10+，执行 `python -m pip install -r requirements.txt` 和 `python -m pip install -r webapp/requirements-web.txt`。
3. 运行 `python run_web.py`，浏览器打开 <http://127.0.0.1:8765/>。
4. 如新电脑有多个 Python 解释器，请使用同一个解释器安装依赖并启动；`--engine-cmd` 也可显式指定该解释器路径。

---

## 9. 实现约定与注意事项

- 运行目录选择：`webapp/runs/`（默认；可用 `--runs-dir` 更改）。上传文件保存到每个任务自己的 `upload/` 子目录，文件名为 ASCII 随机串。
- 子进程使用 `sys.executable`（可用 `--engine-cmd` 覆盖），`encoding="utf-8", errors="replace"` 写入 stdout/stderr 文件，不依赖 Windows 本地代码页。
- 上传体积限制 64 MB；任务数不做自动清理。
- 页面不依赖任何 JavaScript 框架；动态掺杂行在禁用 JS 时也可手动填写（仅“添加/删除行”按钮需要 JS）。
- 所有模板与静态资源均为 UTF-8，文件路径保持 ASCII。
