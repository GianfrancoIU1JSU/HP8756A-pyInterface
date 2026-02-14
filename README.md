# HP 8756A Virtual Front Panel (PyQt + PyVISA)

![HP 8756A Virtual Front Panel](screenshots/frontPanel.png)

A desktop application that emulates the front panel workflow of the **HP 8756A Scalar Network Analyzer** and controls the instrument over VISA/GPIB.

This project is intended for practical remote operation and data capture, while keeping the UI close to the original instrument panel.

## Disclaimer

- This project is **not** affiliated with HP / Agilent / Keysight.
- Primary author of this software/codebase: **ChatGPT (OpenAI)**, developed through direct pair-programming sessions with the repository owner.
- The author and repository owner assume **no responsibility or liability** for any damage, data loss, incorrect measurements, downtime, or safety/financial impact resulting from use of this software.
- This software is provided **"as is"**, without any warranty of correctness, fitness for a particular purpose, or future compatibility.
- Always validate settings and results on your instrument before using this tool in critical measurements.

## Current Features

- Virtual front panel layout inspired by the HP 8756A hardware.
- VISA configuration dialog with resource discovery and connection testing.
- Channel command support with per-channel prefixing (`C1` / `C2`).
- Implemented panel logic:
  - `MEAS RATIO` cycle: `AR` / `BR` / `AB`
  - `MEAS PWR` cycle: `IA` / `IB` / `IR`
  - `DISPLAY` cycle: `ME` / `MY` / `M-`
  - `REF` entry workflow:
    - `LEVEL` -> `RLd` (confirm with `dBm dB`)
    - `POSN` -> `RPq` (confirm with `ENT`)
  - `SCALE` entry workflow:
    - `dB/div` -> `SDd` with quantization to valid values: `20, 10, 5, 2, 1, 0.5, 0.2, 0.1`
- SHIFT mode with implemented shifted functions:
  - `SHIFT + MEAS RATIO` -> `C0`
  - `SHIFT + DISPLAY` -> `SM`
  - `SHIFT + SCALE` -> `AS`
  - `SHIFT + REF` -> `MR`
- Trace acquisition:
  - Sets output format with `FD0` (once per session)
  - Reads measurement trace with `OD`
  - Reads memory trace with `OM`
  - Supports both channels (`C1` and `C2`)
- Plotting:
  - 10 x 8 graticule
  - Dual trace rendering
  - Display mode rendering (`MEAS`, `MEM`, `M-MEM`)
  - Channel reference markers
- Frequency axis from user-provided start/stop values (401 points).
- Cursor tooltip with frequency and CH1/CH2 values in `dB` or `dBm` depending on mode.
- Export to CSV and PNG.

## Requirements

- Python 3.10+ (recommended)
- Windows environment (current setup/runtime focus)
- Instrument I/O stack:
  - Keysight IO Libraries Suite **or** NI-VISA
  - Matching architecture with Python (both 64-bit or both 32-bit)
- Python packages:
  - `PyQt6`
  - `pyqtgraph`
  - `pyvisa`

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install PyQt6 pyqtgraph pyvisa
```

## Running

```bash
python hp8756a_panel.py
```

## VISA / GPIB Notes

- In this app, `@py` backend is intentionally disabled.
- Use system VISA (`default`) or force `@ivi` from the UI.
- Typical resource string:
  - `GPIB0::nn::INSTR`
- If VISA cannot load:
  - verify IO Libraries installation
  - verify Python and VISA architecture match
  - reboot after VISA installation if needed

## Typical Workflow

1. Open **Configure VISA...** and select backend/resource.
2. Click **Connect**.
3. Set **Start** / **Stop** frequencies.
4. Use front-panel controls (`MEAS`, `DISPLAY`, `REF`, `SCALE`) as needed.
5. Click **Read Trace (demo)** to acquire and plot both channels.
6. Export results to CSV/PNG.

## Known Limitations

- Not all physical panel keys/functions are implemented yet.
- State synchronization with instrument is partial in some areas.
- Some commands are write-only from the UI perspective.
- Behavior may differ across firmware revisions.

