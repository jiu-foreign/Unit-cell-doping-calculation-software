"""Cell-plugin framework: one concrete crystal cell = one plugin directory.

A plugin is a directory containing ``plugin.toml`` + a host structure file
(``host.cif`` by default).  The TOML declares the material identity, the
substitutable sublattice, site-classification parameters, formal valences,
allowed charge-compensation schemes and report metadata.  The kernel
(``dopenum``) never contains element names; every material-specific constant
comes from the plugin.

Two built-in plugins ship in ``<project>/plugins``:

* ``sr3sio5`` — Sr3SiO5 (P4/ncc, ICSD-18151), substitution on Sr.
* ``yag``     — Y3Al5O12 garnet (Ia-3d), substitution on Y.

No optional third-party dependencies are required (manifest is TOML, parsed
with the standard library ``tomllib``).
"""

from __future__ import annotations

import hashlib
import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .model import formula_string, read_structure, reduced_ratio


class PluginError(ValueError):
    """Raised for a missing/invalid cell plugin."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class CellPlugin:
    """One concrete host cell + the chemical rules that apply to it."""

    id: str
    name: str
    display_name: str
    version: str
    path: Path
    host: object                       # dopenum.model.Crystal
    ratio: dict[str, int]              # reduced cell ratio, e.g. Sr3SiO5
    cell_formula: str                  # full cell formula, e.g. Sr12Si4O20
    element: str                       # substitutable sublattice element
    label: str                         # user-facing label for that sublattice
    cutoff: float                      # host-O coordination cutoff (A)
    expected_classes: list[dict] = field(default_factory=list)
    valences: dict[str, int] = field(default_factory=dict)
    compensations: list[str] = field(default_factory=list)
    default_compensation: str = "vacancy"
    rejects: list[dict] = field(default_factory=list)
    literature_note: str = ""
    boundary_statements: list[str] = field(default_factory=list)
    selection: dict = field(default_factory=dict)

    @property
    def host_elements(self) -> set[str]:
        return set(self.ratio)

    @property
    def coefficient(self) -> int:
        """Number of substitution sites per formula unit."""
        return int(self.ratio[self.element])

    @property
    def host_valence(self) -> int:
        return int(self.valences[self.element])

    @property
    def sha256(self) -> str:
        payload = (self.path / "host.cif").read_bytes()
        return hashlib.sha256(payload).hexdigest()

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "version": self.version,
            "element": self.element,
            "label": self.label,
            "cell_formula": self.cell_formula,
            "spacegroup": str(getattr(self.host, "spacegroup_name", None) or ""),
            "path": str(self.path),
        }


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------
def plugin_search_dirs() -> list[Path]:
    """Directories scanned for ``*/plugin.toml``, highest priority first."""
    dirs: list[Path] = []
    env = os.environ.get("DOPENUM_PLUGIN_PATH")
    if env:
        dirs.extend(Path(p) for p in env.split(os.pathsep) if p.strip())
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs.extend([
            exe_dir / "plugins",
            exe_dir.parent / "plugins",
            exe_dir / "_internal" / "plugins",
        ])
    dirs.append(Path(__file__).resolve().parent.parent / "plugins")
    dirs.append(Path.cwd() / "plugins")
    seen: set[Path] = set()
    unique: list[Path] = []
    for d in dirs:
        try:
            d = d.resolve()
        except OSError:
            continue
        if d in seen or not d.is_dir():
            continue
        seen.add(d)
        unique.append(d)
    return unique


def load_plugin(plugin_dir: Path | str) -> CellPlugin:
    plugin_dir = Path(plugin_dir).resolve()
    manifest_path = plugin_dir / "plugin.toml"
    if not manifest_path.is_file():
        raise PluginError("PLUGIN_MANIFEST", f"缺少 plugin.toml: {plugin_dir}")
    try:
        data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise PluginError("PLUGIN_MANIFEST", f"{manifest_path}: TOML 解析失败: {exc}") from exc

    def require(section: str, key: str):
        if section not in data or key not in data[section]:
            raise PluginError("PLUGIN_FIELD", f"{manifest_path}: [{section}] {key} 缺失")
        return data[section][key]

    plugin_id = str(require("plugin", "id") if "plugin" in data else require("host", "id") if False else data.get("id", ""))
    if not plugin_id:
        # allow either top-level or [plugin] table
        plugin_id = str(data.get("plugin", {}).get("id", ""))
    if not plugin_id:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: id 缺失")

    top = data.get("plugin", data)
    plugin_id = str(top.get("id", plugin_id))
    name = str(top.get("name", plugin_id))
    display_name = str(top.get("display_name", name))
    version = str(top.get("version", "1.0"))

    host_cfg = data.get("host", {})
    host_file = plugin_dir / str(host_cfg.get("file", "host.cif"))
    if not host_file.is_file():
        raise PluginError("PLUGIN_HOST", f"{manifest_path}: 母体结构文件不存在 {host_file}")
    host = read_structure(str(host_file))
    counts = dict(host.counts())
    ratio = reduced_ratio(counts)
    cell_formula = formula_string(counts)

    sub = data.get("substitution", {})
    element = str(sub.get("element", ""))
    if not element:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: [substitution] element 缺失")
    if element not in ratio:
        raise PluginError(
            "PLUGIN_FIELD",
            f"{manifest_path}: 子晶格元素 {element} 不在母体组成 {cell_formula} 中",
        )
    label = str(sub.get("label", element))

    site_cfg = data.get("site_classes", {})
    cutoff = float(site_cfg.get("cutoff_A", 3.05))
    if cutoff <= 0:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: cutoff_A 必须为正值")
    expected_classes = [dict(x) for x in site_cfg.get("expected", [])]

    charge = data.get("charge", {})
    valences = {str(k): int(v) for k, v in (charge.get("valences") or {}).items()}
    for el in ratio:
        if el not in valences:
            raise PluginError("PLUGIN_FIELD", f"{manifest_path}: [charge.valences] 缺少母体元素 {el}")
    if element not in valences:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: [charge.valences] 缺少子晶格元素 {element}")
    compensations = [str(x) for x in (charge.get("compensations") or ["vacancy", "none"])]
    default_comp = str(charge.get("default", compensations[0]))
    if default_comp.lower() not in {c.lower() for c in compensations}:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: [charge] default 不在 compensations 中")

    rejects = []
    for item in host_cfg.get("reject", []) or []:
        if isinstance(item, list):
            rejects.extend(dict(x) for x in item)
        else:
            rejects.append(dict(item))
    # host.reject may be declared as [[host.reject]] (list) or [host.reject] table
    host_reject = host_cfg.get("reject")
    if isinstance(host_reject, dict):
        rejects.append(dict(host_reject))

    report = data.get("report", {})
    literature = str(report.get("literature_note", ""))
    boundary = [str(x) for x in (report.get("boundary_statements") or [])]
    selection = dict(data.get("selection", {}))

    if not valences:
        raise PluginError("PLUGIN_FIELD", f"{manifest_path}: 缺少价态模型")

    return CellPlugin(
        id=plugin_id,
        name=name,
        display_name=display_name,
        version=version,
        path=plugin_dir,
        host=host,
        ratio=ratio,
        cell_formula=cell_formula,
        element=element,
        label=label,
        cutoff=cutoff,
        expected_classes=expected_classes,
        valences=valences,
        compensations=compensations,
        default_compensation=default_comp,
        rejects=rejects,
        literature_note=literature,
        boundary_statements=boundary,
        selection=selection,
    )


_PLUGIN_CACHE: dict[str, CellPlugin] | None = None


def discover_plugins(refresh: bool = False) -> dict[str, CellPlugin]:
    """Return ``{id: plugin}`` from all search dirs (first definition wins)."""
    global _PLUGIN_CACHE
    if _PLUGIN_CACHE is not None and not refresh:
        return dict(_PLUGIN_CACHE)
    found: dict[str, CellPlugin] = {}
    errors: list[str] = []
    for directory in plugin_search_dirs():
        for entry in sorted(directory.iterdir()):
            if not entry.is_dir() or not (entry / "plugin.toml").is_file():
                continue
            try:
                plugin = load_plugin(entry)
            except PluginError as exc:
                errors.append(f"{entry}: {exc.code}: {exc.message}")
                continue
            found.setdefault(plugin.id, plugin)
    if not found:
        raise PluginError(
            "NO_PLUGINS",
            "未找到任何晶胞插件。请确认 `plugins/<id>/plugin.toml` 存在；"
            "扫描目录: " + ", ".join(str(d) for d in plugin_search_dirs()) +
            (("；加载错误: " + "; ".join(errors)) if errors else ""),
        )
    _PLUGIN_CACHE = found
    return dict(found)


def get_plugin(plugin_id: str) -> CellPlugin:
    plugins = discover_plugins()
    if plugin_id not in plugins:
        raise PluginError(
            "PLUGIN_NOT_FOUND",
            f"未知晶胞插件 {plugin_id!r}；可用: {', '.join(sorted(plugins))}",
        )
    return plugins[plugin_id]


def default_plugin() -> CellPlugin:
    """Backward-compatible default used by legacy helper calls."""
    plugins = discover_plugins()
    if "sr3sio5" in plugins:
        return plugins["sr3sio5"]
    return next(iter(plugins.values()))


def _spglib_number(crystal, symprec: float) -> int | None:
    try:
        from .classify import spglib_dataset

        dataset = spglib_dataset(crystal, symprec)
        return int(dataset.number) if dataset is not None else None
    except Exception:  # noqa: BLE001
        return None


def match_plugin(crystal, plugins: dict[str, CellPlugin] | None = None, symprec: float = 1e-2) -> CellPlugin:
    """Pick the concrete-cell plugin whose host best matches ``crystal``.

    The kernel never assumes a material: matching uses element-set overlap,
    reduced composition ratio (ignoring extra elements, which are reported later
    as EXTRA_ELEMENTS) and the detected space-group number.
    """
    plugins = plugins or discover_plugins()
    counts = dict(crystal.counts())
    elements = set(counts)
    sg_number = _spglib_number(crystal, symprec)
    best: tuple[float, str, CellPlugin] | None = None
    for plugin in plugins.values():
        host_el = plugin.host_elements
        jaccard = len(elements & host_el) / max(1, len(elements | host_el))
        restricted = {el: n for el, n in counts.items() if el in host_el}
        ratio_match = bool(restricted) and reduced_ratio(restricted) == plugin.ratio
        try:
            host_sg = _spglib_number(plugin.host, symprec)
        except Exception:  # noqa: BLE001
            host_sg = None
        sg_match = sg_number is not None and host_sg is not None and sg_number == host_sg
        score = 0.55 * float(ratio_match) + 0.35 * jaccard + 0.10 * float(sg_match)
        candidate = (score, plugin.id, plugin)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    if best is None:
        raise PluginError("NO_PLUGINS", "没有可用的晶胞插件")
    return best[2]
