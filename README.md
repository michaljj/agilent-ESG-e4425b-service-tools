# HP / Agilent E4425B Service Software Port & Reverse Engineering

Modern Python/PyVISA port of the **E4425B** portion of **Agilent ESG_AP/DP Service Support Software 7.00**, bundled with a spectrum-analyzer-assisted YO Pretune Calibration script, the original unmodified 16-bit service software, Ghidra reverse-engineering databases, firmware `B.03.86` analysis notes, and reference memory dumps.

Built while diagnosing and fixing a real **HP E4425B** (FW `B.03.86`) throwing **`+521,"YO Loop unlocked"`** caused by YIG pretune offset drift (`record 190`).

## Why this exists

The original 2002 Agilent Service Support Software (`HP_SVC/`) is a 16-bit Windows app tied to a genuine **HP 82341C/D HP-IB card and SICL**, so it will not run with modern USB/LAN/PCIe GPIB adapters or current OSes.

`esg_svc` replaces it with plain Python + PyVISA, traces every emitted SCPI command to its exact address in the shipped DLLs, and prompts you for manual readings when you do not own the specified Agilent test equipment (e.g. using a spectrum analyzer instead of an HP 53131A/53132A counter for `APRETUNE`).

## What is what

| Path | Contents |
|---|---|
| [`esg_svc/`](esg_svc/) | Standalone Python port (18 performance tests + 28 adjustments, datapack parser, audit tools, 1,200+ unit tests). See [`esg_svc/README.md`](esg_svc/README.md). |
| [`esg_svc/tools/apretune_sa.py`](esg_svc/tools/apretune_sa.py) | Standalone **Pretune Calibration** (`APRETUNE`) helper using manual spectrum-analyzer readouts instead of an HP 53131A/53132A counter. Preview-only by default; requires `--store` **and** `y/N` confirmation before touching EEPROM, and auto-saves a JSON backup of calibration record `190`. |
| `HP_SVC/` | Unmodified **Agilent ESG_AP/DP Service Support Software 7.00** (March 2002, Test Executive B.07.00). `esg_svc` reads its `.ini` files and `ESG_APDP/DP/*` datapacks read-only. |
| `HP_SVC.gpr` + `HP_SVC.rep/` | Ghidra project with **14 analyzed service-software binaries** (`drv4400B.dll`, `test_lib.dll`, `testexec.exe`, `apretune.dll`, `PSAMYO.DLL`, `pfracn.dll`, `PHAR.DLL`, etc.). |
| [`firmware_re/`](firmware_re/) | Curated **E4425B firmware `B.03.86`** reverse-engineering archive: flash/DSP/FPGA images, reference EEPROM/ROM dumps (`U106`, `U107`, `FM93C66`, `OTP_BOOT_U121`), Ghidra project `E4425B.gpr`, Musashi 68k C harnesses, and firmware-only notes. See [`firmware_re/README.md`](firmware_re/README.md). |

**Not included:** No Agilent CLIPs, schematics, service/calibration manuals, or user guides.

## Verification status

| Procedure(s) | Disassembly fidelity | Tested on real E4425B? |
|---|---|---|
| `PSAMYO` (Sampler/YO Driver Check) | **1-to-1** vs `PSAMYO.DLL` | **Yes** — 34/34 passed |
| `PFRACN` (Frac-N Check) | **1-to-1** vs `pfracn.dll` | **Yes** — 13/13 passed |
| `APRETUNE` / `tools/apretune_sa.py` | **1-to-1** vs `apretune.dll` | **Yes** (`apretune_sa.py` cleared `+521` lock error) |
| Other 43 procedures (16 tests, 27 adj.) | Recovered from DLLs, offline-tested only | **No** — audit before running adjustments on hardware |

> **Hardware safety warnings — read [`firmware_re/docs/safety.md`](firmware_re/docs/safety.md) before connecting:**
> - **Back up EEPROMs first** (and keep the automatic `apretune_rec190_backup_*.json` created by `apretune_sa.py`).
> - **`PFRACN`** can write a **non-volatile Xicor E-pot** if corrected `SYNTH_F_2` falls outside window (`3.0–4.5 V` rev `A0110`, `2.6–4.0 V` others).
> - **Do not send `DIAG:BLOC:*`, `DIAG:INFO:*`, `DIAG:SAMP:*`, `DIAG:FRACN:*`, `DIAG:YO:*`, or `DIAG:FLEX:*` over RS-232** — they wedge the serial console until power-cycled. Use GPIB.
> - **Do not hold `PRESET` at power-up** — that triggers a destructive fail-safe reset (no dump menu, no undo).

## How to use

### 1. Requirements

* Python 3.11+
* `pytest` (to run tests)
* `pyvisa` + a VISA backend (NI-VISA, Keysight IO Libraries, or `pyvisa-py`), only needed when talking to hardware

```bash
pip install pyvisa pytest
cd esg_svc
```

### 2. Explore offline (no instrument needed)

```bash
python -m esg_svc.cli tests                    # list the 18 performance tests
python -m esg_svc.cli adjustments              # list the 28 adjustments
python -m esg_svc.cli datapoints PSAMYO        # inspect a datapack
python -m esg_svc.cli trace APRETUNE           # print emitted SCPI + DLL addresses
python tools/apretune_sa.py                    # offline simulated Pretune run
```

### 3. Run diagnostics on an instrument (GPIB)

Default GPIB address from `HP_SVC/devices.ini` is `19`:

```bash
python -m esg_svc.cli run tests --only PSAMYO --resource GPIB0::19::INSTR \
    --model-number E4425B --serial MY12345678 --log run_psamyo.txt

python -m esg_svc.cli run tests --only PFRACN --resource GPIB0::19::INSTR \
    --model-number E4425B --serial MY12345678 --log run_pfracn.txt
```

*(Both `PSAMYO` and `PFRACN` measure voltages through the instrument's internal ABUS — no external DVM needed.)*

### 4. Run Pretune Calibration (`record 190`)

Warm up the generator for **45–60 minutes with covers installed**, and lock your counter or spectrum analyzer to the generator's **10 MHz reference**.

* **With a spectrum analyzer (manual frequency entry):**
  ```bash
  # Preview only — compares against current EEPROM record 190, NEVER writes:
  python tools/apretune_sa.py --resource GPIB0::19::INSTR --timeout-ms 20000 --trace pretune_preview.log

  # Write new cal (requires BOTH --store and typing 'y' at the prompt; auto-backs up JSON first):
  python tools/apretune_sa.py --resource GPIB0::19::INSTR --timeout-ms 20000 --store --trace pretune_store.log

  # Restore a previous JSON backup if ever needed:
  python tools/apretune_sa.py --resource GPIB0::19::INSTR --restore apretune_rec190_backup_YYYYMMDD_HHMMSS.json --store
  ```

* **With an HP 53131A / 53132A Universal Counter (automated):**
  ```bash
  python -m esg_svc.cli run adjustments --only APRETUNE \
      --resource GPIB0::19::INSTR --counter-resource GPIB0::3::INSTR
  ```

### 5. Run the test suite & provenance audits

```bash
cd esg_svc
python -m pytest tests/ -q          # unit, trace-diff, doc & SCPI-tree tests
python tools/audit.py               # resolve every trace citation against HP_SVC DLLs
python tools/audit_source.py        # resolve every source= citation against HP_SVC DLLs
python tools/gen_docs.py --check    # verify docs/procedure-reference.md is up to date
```

### 6. Open the Ghidra projects

In Ghidra (`File -> Open Project...`):
* **Service software (16-bit NE):** open `HP_SVC.gpr`
* **Instrument firmware (MC68332, `B.03.86`):** open `firmware_re/ghidra/E4425B.gpr` (`main_b0386.bin` base `0x7FFFE4`)

*(Note: Ghidra's binary `.gbf` databases inside `firmware_re/ghidra/E4425B.rep/` include three 84–87 MB files, kept uncompressed so the project opens immediately after cloning.)*

## License

Original code (`esg_svc/`, `firmware_re/emu/`) and documentation are released under the **MIT License** — see [`LICENSE`](LICENSE).

Unmodified Agilent/HP binaries under `HP_SVC/`, `firmware_re/firmware/`, and chip images under `firmware_re/memory/` remain the property of Hewlett-Packard / Agilent Technologies / Keysight Technologies and are included for legacy repair and preservation.
