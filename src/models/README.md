# src/models/

Python reference models (Python 3, no dependencies). Not RTL: nothing here is
synthesised or listed in a `.f` file.

| File | What it is |
|---|---|
| `sc11.py` | Sub-core model 1.1, clock by clock |
| `sc_eq.py` | The sub-core implementation spec's next-state equations, flop by flop |
| `mc11.py` | Main core, SRAM and CRC / bit-stream model 1.1 |
| `test_sc11.py` | Directed tests, and a lockstep run of `pe.py` against `sc11.py` |
| `cosim_sc.py` | Random co-simulation of `sc_eq.py` against `sc11.py` |
| `run_benches11.py` | The `pe.py` benches, run on `sc11.py` |
| `pe_arch1_model_1.1/` | Architecture 1.0 model (`pe.py`, `mc.py`), its benches and documents; see its [README](pe_arch1_model_1.1/README.md) |

`sc11.py` and `mc11.py` are also in `pe_arch1_model_1.1/`. Keep the two copies identical.

Run from this folder:

```bash
python3 test_sc11.py pe_arch1_model_1.1
python3 cosim_sc.py pe_arch1_model_1.1 200 3000 1      # runs, clocks, seed
python3 run_benches11.py "$PWD/pe_arch1_model_1.1"     # needs the absolute path
(cd pe_arch1_model_1.1 && python3 run_all.py)
```
