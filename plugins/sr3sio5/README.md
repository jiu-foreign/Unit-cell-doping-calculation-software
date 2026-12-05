# Sr₃SiO₅ concrete-cell plugin

One concrete crystal cell: the undoped Sr₃SiO₅ host plus the rules for substituting the Sr
sublattice.

```
sr3sio5/
  plugin.toml   # manifest
  host.cif      # undoped host (ICSD-18151)
```

## Host

| Property | Value |
|---|---|
| Formula | Sr₃SiO₅ |
| Space group | P4/ncc (#130) |
| Cell | Sr₁₂Si₄O₂₀ (Z = 4), 36 atoms |
| Lattice | a = b ≈ 7.127 Å, c ≈ 10.838 Å |
| Substituent | Sr²⁺ |
| Sr–O cutoff | 3.05 Å |

## Site classes

| Class | Wyckoff | Multiplicity / cell | CN | Character |
|---|---|---|---|---|
| 1 | 8f | 8 | 8 | more distorted, larger site |
| 2 | 4c | 4 | 6 | more compact site |

The two Sr classes are chemically distinct; both must be sampled. The engine cross-checks spglib
Wyckoff classes against the Sr–O coordination fingerprint and warns if the CN differ from the
manifest (class count and multiplicity are enforced).

## Charge compensation

Formal valences: Sr²⁺, Si⁴⁺, O²⁻. Effective charge model: `z_dopant − z_Sr`.

| Scheme | Behaviour |
|---|---|
| `vacancy` (default) | Donor doping balanced by Sr vacancies (`2 Eu³⁺ : 1 V_Sr`); odd donor counts are promoted until charge-neutral |
| `Li` / `Na` / `K` | Alkali co-doping on the Sr sublattice, 1:1 with the excess positive charge |
| `none` | Requires net charge 0 unless `--geometry-only` is used |

## Examples

```powershell
# List and run
python run_enum.py --list-plugins
python run_enum.py --structure examples/ICSD-18151-Sr3SiO5.cif --plugin sr3sio5 ^
  --supercell 1 3 2 --dopant Eu3+=1 --dopant Ba2+=8 --out runs/sr_manual

# Concentration-driven automatic supercell: 6.25 at% Eu3+ with vacancy compensation
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% --out runs/sr_auto

# Li-neutral 6.25 at% Eu3+
python run_enum.py --structure examples/input_synthetic --dopant Eu3+=6.25at% ^
  --compensation Li --out runs/sr_li
```

## Validated results

- 1 Eu³⁺ + 8 Ba²⁺ on a 1×3×2 supercell: 18 geometry-only configurations and 36 Li-neutral
  configurations delivered.
- 6.25 at% Eu³⁺: auto mode selects 2×2×2 (96 Sr sites, Eu 6 + V_Sr 3) for vacancy compensation, and
  1×2×2 (48 Sr sites, Eu 3 + Li 3) for Li compensation; both are exactly 6.2500 at%.

## Limitations

- Only the Sr sublattice is open; Si/O substitutions, interstitials and antisites are not modelled.
- Vacancy compensation is a structural model, not a defect-thermodynamics result.
- The host CIF is derived from ICSD-18151; check the database terms before redistributing it.
