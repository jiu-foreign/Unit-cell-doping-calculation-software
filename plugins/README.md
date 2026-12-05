# Concrete-cell plugins

A plugin describes **one concrete crystal cell**: the undoped host structure plus all rules needed to
generate and report doping configurations for it.

```
plugins/<id>/
  plugin.toml    # host identity, substitutable sublattice, site classes, valences, compensation, report text
  host.cif       # undoped host structure
```

Built-in plugins:

| id | Host | Space group | Substituted site | Default compensation |
|---|---|---|---|---|
| [`sr3sio5`](sr3sio5/) | Sr₃SiO₅ | P4/ncc (#130) | Sr (8f / 4c) | host-site vacancy |
| [`yag`](yag/) | Y₃Al₅O₁₂ | Ia-3d (#230) | Y (24c) | none (isovalent Ce³⁺/Eu³⁺) |

```powershell
python run_enum.py --list-plugins
python run_enum.py --structure plugins/yag/host.cif --plugin yag --dopant Ce3+=2 --out runs/yag
```

The kernel contains no material names or thresholds. To add a new cell, copy a plugin directory,
update `plugin.toml`, and validate the site classes with spglib. Full schema and step-by-step
instructions: **[docs/plugins.md](../docs/plugins.md)**.
