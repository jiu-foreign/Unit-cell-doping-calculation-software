# Examples

These inputs are for testing the engine; all are **undoped** host structures.

| Path | Description |
|---|---|
| `input_synthetic/Sr3SiO5_synthetic.xsd` | Synthetic P4/ncc Sr₃SiO₅ cell (36 atoms) for quick tests |
| `input_asym/Sr3SiO5_asym.xsd` | Asymmetric-unit test input, expanded by the engine |
| `ICSD-18151-Sr3SiO5.cif` | Experimental Sr₃SiO₅ structure (ICSD-18151); check database terms before redistribution |
| `input_bad_extra/` | Host with an extra dopant-like element (should raise `EXTRA_ELEMENTS`) |
| `input_bad_ratio/` | Sr₂SiO₄ composition (plugin-rejected by default) |
| `input_bad_stoich/` | Non-stoichiometric host (should raise `STOICHIOMETRY`) |

YAG uses the plugin host directly: `plugins/yag/host.cif`.

```powershell
# Manual mode
python run_enum.py --structure examples/ICSD-18151-Sr3SiO5.cif ^
  --supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8 --out runs/manual

# Automatic concentration mode
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% --out runs/auto_sr
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=5at% ^
  --compensation none --out runs/auto_yag
```

Generated outputs are written to `runs/` and ignored by Git.
