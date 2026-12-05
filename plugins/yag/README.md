# YAG (Y₃Al₅O₁₂) concrete-cell plugin

One concrete crystal cell: the ideal garnet YAG host plus the rules for substituting the Y
sublattice — the standard YAG:Ce³⁺ / YAG:Eu³⁺ phosphor case.

```
yag/
  plugin.toml   # manifest
  host.cif      # undoped ideal garnet Ia-3d
```

## Host

| Property | Value |
|---|---|
| Formula | Y₃Al₅O₁₂ |
| Space group | Ia-3d (#230) |
| Cell | Y₂₄Al₄₀O₉₆ (Z = 8), 160 atoms |
| Lattice | a ≈ 12.008 Å |
| Substituent | Y³⁺ (24c) |
| Y–O cutoff | 2.80 Å |

The host was generated from the standard garnet asymmetric coordinates and validated with spglib:
Y 24c (CN 8, Y–O ≈ 2.30–2.43 Å), Al 16a (CN 6, ≈ 1.94 Å), Al 24d (CN 4, ≈ 1.76 Å), O 96h.

## Site classes

| Class | Wyckoff | Multiplicity / cell | CN |
|---|---|---|---|
| 1 | 24c | 24 | 8 |

## Charge compensation

Formal valences: Y³⁺, Al³⁺, O²⁻.

| Scheme | Behaviour |
|---|---|
| `none` (default) | Ce³⁺/Eu³⁺ on Y³⁺ is isovalent; net charge 0 |
| aliovalent dopants | e.g. Ba²⁺ on Y³⁺ raises `CHARGE_NONNEUTRAL`; use `--geometry-only` only for explicitly non-neutral geometry models |

No vacancy or alkali compensation scheme is declared for this plugin.

## Examples

```powershell
# 1 Ce3+ on the 24 Y sites: 24 raw combinations -> 1 symmetry-unique configuration
python run_enum.py --structure plugins/yag/host.cif --plugin yag ^
  --dopant Ce3+=1 --compensation none --out runs/yag_ce1

# 2 Ce3+: 276 raw -> 8 symmetry-unique configurations
python run_enum.py --structure plugins/yag/host.cif --plugin yag ^
  --dopant Ce3+=2 --compensation none --out runs/yag_ce2

# Concentration-driven: 5 at% Ce3+ -> auto 1x1x5 (120 Y sites, Ce 6, exact 5.0 at%)
python run_enum.py --structure plugins/yag/host.cif --dopant Ce3+=5at% ^
  --compensation none --out runs/yag_auto
```

## Validated results

- 1 Ce³⁺: 24 raw combinations → 1 unique configuration.
- 2 Ce³⁺: 276 raw combinations → 8 unique configurations.
- 5 at% Ce³⁺ auto mode: 1×1×5, 120 Y sites, Ce 6, actual 5.0000 at%, error 0.
- 5 at% Ce³⁺ desktop end-to-end run verified.

## Limitations

- Only the Y sublattice is open; Al sites (16a/24d) are not enabled.
- Ideal (unrelaxed) garnet coordinates; no DFT relaxation.
- Aliovalent substitutions require an explicit geometry-only model or a future compensation scheme.
