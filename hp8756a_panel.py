import sys
import os
import ctypes
import re
from dataclasses import dataclass

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

import pyvisa


class LedIndicator(QtWidgets.QWidget):
    def __init__(self, diameter: int = 12, parent=None):
        super().__init__(parent)
        self._on = False
        self._diameter = diameter
        self._on_color = QtGui.QColor(224, 200, 54)
        self._off_color = QtGui.QColor(36, 36, 36)
        self.setFixedSize(diameter + 2, diameter + 2)

    def is_on(self) -> bool:
        return self._on

    def set_on(self, on: bool):
        if self._on != on:
            self._on = on
            self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        rect = QtCore.QRectF(1, 1, self._diameter, self._diameter)
        color = self._on_color if self._on else self._off_color
        painter.setBrush(QtGui.QBrush(color))
        painter.setPen(QtGui.QPen(QtGui.QColor(18, 18, 18), 1))
        painter.drawEllipse(rect)


class HpButton(QtWidgets.QPushButton):
    _tones = {
        "beige": ("#d5d0ba", "#b8b39e", "#282828"),
        "yellow": ("#d5a635", "#a77e22", "#1b1b1b"),
        "cyan": ("#69c4c1", "#45918f", "#1b1b1b"),
        "green": ("#4b9d31", "#367122", "#101010"),
        "olive": ("#b7b08a", "#8f8968", "#1b1b1b"),
    }

    def __init__(
        self,
        text: str,
        width: int = 72,
        height: int = 44,
        tone: str = "beige",
        parent=None,
    ):
        super().__init__(text, parent)
        bg, border, fg = self._tones.get(tone, self._tones["beige"])
        self.setFixedSize(width, height)
        self.setFont(QtGui.QFont("Arial", 9, QtGui.QFont.Weight.Bold))
        self.setStyleSheet(
            f"""
            QPushButton {{
                background: {bg};
                color: {fg};
                border: 2px solid {border};
                border-radius: 10px;
                padding: 2px 4px;
            }}
            QPushButton:pressed {{
                background: {border};
            }}
            QPushButton:checked {{
                background: {border};
                border-color: #2d2d2d;
            }}
            QPushButton:disabled {{
                color: #7a7a7a;
                background: #c2bead;
                border-color: #a4a08f;
            }}
            """
        )


class KnobWidget(QtWidgets.QWidget):
    def __init__(self, size: int = 142, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
            rect = QtCore.QRectF(self.rect()).adjusted(4.0, 4.0, -4.0, -4.0)

            outer = QtGui.QRadialGradient(rect.center(), rect.width() * 0.52)
            outer.setColorAt(0.0, QtGui.QColor(245, 245, 245))
            outer.setColorAt(0.85, QtGui.QColor(208, 208, 208))
            outer.setColorAt(1.0, QtGui.QColor(145, 145, 145))
            painter.setBrush(outer)
            painter.setPen(QtGui.QPen(QtGui.QColor(94, 94, 94), 2))
            painter.drawEllipse(rect)

            inner = rect.adjusted(12.0, 12.0, -12.0, -12.0)
            inner_grad = QtGui.QRadialGradient(inner.center(), inner.width() * 0.5)
            inner_grad.setColorAt(0.0, QtGui.QColor(248, 248, 248))
            inner_grad.setColorAt(1.0, QtGui.QColor(198, 198, 198))
            painter.setBrush(inner_grad)
            painter.setPen(QtGui.QPen(QtGui.QColor(118, 118, 118), 1))
            painter.drawEllipse(inner)

            marker = QtCore.QPointF(inner.center().x(), inner.top() + 6.0)
            painter.setBrush(QtGui.QBrush(QtGui.QColor(46, 46, 46)))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(marker, 3.5, 3.5)
        finally:
            painter.end()


class Hp8756A:
    def __init__(self, rm: pyvisa.ResourceManager):
        self.rm = rm
        self.inst = None
        self.resource = None
        self._trace_format_initialized = False

    def connect(self, resource: str, timeout_ms: int = 3000):
        self.close()
        self.resource = resource
        self.inst = self.rm.open_resource(resource)
        configure_instrument_session(self.inst, timeout_ms)
        self._trace_format_initialized = False

    def close(self):
        if self.inst is not None:
            try:
                self.inst.close()
            except Exception:
                pass
        self.inst = None
        self._trace_format_initialized = False

    def is_connected(self) -> bool:
        return self.inst is not None

    def write(self, cmd: str):
        if not self.inst:
            raise RuntimeError("Not connected")
        self.inst.write(cmd)

    def query(self, cmd: str) -> str:
        if not self.inst:
            raise RuntimeError("Not connected")
        return self.inst.query(cmd)

    def test_id(self) -> str:
        return self.query("OI")

    def _ensure_trace_output_format(self):
        if self._trace_format_initialized:
            return
        self.write("FD0")
        self._trace_format_initialized = True

    @staticmethod
    def _parse_od_ascii(raw: str) -> list[float]:
        text = (raw or "").strip()
        if not text:
            raise ValueError("Empty OD response")

        values: list[float] = []
        for part in text.replace("\r", "").replace("\n", "").split(","):
            token = part.strip()
            if not token:
                continue
            # Some firmware versions insert spaces between sign and digit: "+ 1.842"
            token = re.sub(r"\s+", "", token)
            values.append(float(token))

        if len(values) != 401:
            # Robust fallback for unusual separators/formatting.
            regex_values = re.findall(r"[+-]?\s*\d+\.\d+", text)
            if len(regex_values) >= len(values):
                values = [float(re.sub(r"\s+", "", item)) for item in regex_values]

        if len(values) != 401:
            raise ValueError(f"Unexpected OD points count: {len(values)} (expected 401)")
        return values

    def fetch_trace(self):
        if not self.inst:
            raise RuntimeError("Not connected")

        self._ensure_trace_output_format()
        old_timeout = getattr(self.inst, "timeout", None)
        try:
            if isinstance(old_timeout, (int, float)) and old_timeout < 10000:
                self.inst.timeout = 10000
            raw = self.query("OD")
        finally:
            if old_timeout is not None:
                self.inst.timeout = old_timeout

        ys = self._parse_od_ascii(raw)
        xs = list(range(len(ys)))
        return xs, ys

    def fetch_trace_dual(self):
        if not self.inst:
            raise RuntimeError("Not connected")

        self._ensure_trace_output_format()
        old_timeout = getattr(self.inst, "timeout", None)
        try:
            if isinstance(old_timeout, (int, float)) and old_timeout < 10000:
                self.inst.timeout = 10000
            self.write("C1")
            raw_ch1 = self.query("OD")
            self.write("C2")
            raw_ch2 = self.query("OD")
        finally:
            if old_timeout is not None:
                self.inst.timeout = old_timeout

        y1 = self._parse_od_ascii(raw_ch1)
        y2 = self._parse_od_ascii(raw_ch2)
        xs = list(range(len(y1)))
        return xs, y1, y2

    def fetch_trace_and_memory_dual(self):
        if not self.inst:
            raise RuntimeError("Not connected")

        self._ensure_trace_output_format()
        old_timeout = getattr(self.inst, "timeout", None)
        try:
            if isinstance(old_timeout, (int, float)) and old_timeout < 12000:
                self.inst.timeout = 12000

            self.write("C1")
            raw_meas_ch1 = self.query("OD")
            raw_mem_ch1 = self.query("OM")

            self.write("C2")
            raw_meas_ch2 = self.query("OD")
            raw_mem_ch2 = self.query("OM")
        finally:
            if old_timeout is not None:
                self.inst.timeout = old_timeout

        meas_ch1 = self._parse_od_ascii(raw_meas_ch1)
        mem_ch1 = self._parse_od_ascii(raw_mem_ch1)
        meas_ch2 = self._parse_od_ascii(raw_meas_ch2)
        mem_ch2 = self._parse_od_ascii(raw_mem_ch2)
        xs = list(range(len(meas_ch1)))
        return xs, meas_ch1, mem_ch1, meas_ch2, mem_ch2


@dataclass
class VisaConfig:
    backend: str
    resource: str


_VISA_DLL_DIR_HANDLES = []


def _is_64bit_python() -> bool:
    return sys.maxsize > 2**32


def _visa_dependency_dirs() -> list[str]:
    if not sys.platform.startswith("win"):
        return []
    if _is_64bit_python():
        dirs = [
            r"C:\Program Files\IVI Foundation\VISA\Win64\Bin",
            r"C:\Program Files\IVI Foundation\VISA\Win64\ktvisa\ktbin",
            r"C:\Program Files\Keysight\IO Libraries Suite\bin",
            r"C:\Windows\System32",
        ]
    else:
        dirs = [
            r"C:\Program Files (x86)\IVI Foundation\VISA\WinNT\Bin",
            r"C:\Program Files (x86)\IVI Foundation\VISA\WinNT\ktvisa\ktbin",
            r"C:\Program Files (x86)\Keysight\IO Libraries Suite\bin",
            r"C:\Windows\SysWOW64",
        ]
    return [item for item in dirs if os.path.isdir(item)]


def _prepare_windows_dll_search_path():
    if not sys.platform.startswith("win"):
        return
    existing_path = os.environ.get("PATH", "")
    for folder in _visa_dependency_dirs():
        try:
            handle = os.add_dll_directory(folder)
            _VISA_DLL_DIR_HANDLES.append(handle)
        except Exception:
            pass
        if folder.lower() not in existing_path.lower():
            existing_path = f"{folder};{existing_path}"
    os.environ["PATH"] = existing_path


def _system_visa_dll_candidates() -> list[str]:
    if _is_64bit_python():
        return [
            r"C:\Windows\System32\visa64.dll",
            r"C:\Program Files\IVI Foundation\VISA\Win64\Bin\visa64.dll",
            r"C:\Program Files\Keysight\IO Libraries Suite\bin\visa64.dll",
        ]
    return [
        r"C:\Windows\SysWOW64\visa32.dll",
        r"C:\Program Files (x86)\IVI Foundation\VISA\WinNT\Bin\visa32.dll",
        r"C:\Program Files (x86)\Keysight\IO Libraries Suite\bin\visa32.dll",
    ]


def configure_instrument_session(inst, timeout_ms: int):
    inst.timeout = timeout_ms
    resource_name = str(getattr(inst, "resource_name", "")).upper()
    # For GPIB we keep VISA default termination (EOI) to avoid unnecessary timeouts.
    if resource_name.startswith("GPIB"):
        return
    try:
        inst.read_termination = "\n"
        inst.write_termination = "\n"
    except Exception:
        pass


def _existing_visa_library_paths() -> list[str]:
    paths: list[str] = []
    for dll_path in _system_visa_dll_candidates():
        if os.path.exists(dll_path):
            paths.append(dll_path)
    return paths


def _open_system_resource_manager() -> pyvisa.ResourceManager:
    _prepare_windows_dll_search_path()
    errors = []
    for selector in ("", "@ivi", *_existing_visa_library_paths()):
        try:
            if selector:
                return pyvisa.ResourceManager(selector)
            return pyvisa.ResourceManager()
        except Exception as exc:
            label = selector or "default"
            errors.append(f"{label}: {exc!r}")
    detail = " | ".join(errors[:4]) if errors else "no details available"
    raise RuntimeError(
        "Unable to initialize the system VISA library (Keysight/NI). "
        f"Details: {detail}"
    )


def create_resource_manager(backend: str) -> pyvisa.ResourceManager:
    normalized = (backend or "").strip().lower()
    if normalized in ("", "default", "@ivi", "@ni"):
        return _open_system_resource_manager()
    if normalized == "@py":
        raise RuntimeError(
            "Backend '@py' is disabled in this app: use the system VISA backend "
            "(default/@ivi) with Keysight IO Libraries or NI-VISA."
        )
    if normalized:
        return pyvisa.ResourceManager(normalized)
    return _open_system_resource_manager()


def is_visa_library_missing_error(exc: Exception) -> bool:
    text = f"{exc!r}"
    return "VI_ERROR_LIBRARY_NFOUND" in text or "-1073807202" in text


def is_visa_wrapper_missing_error(exc: Exception) -> bool:
    text = f"{exc!r}"
    return "Wrapper not found" in text and "pyvisa_" in text


def _probe_visa_runtime() -> str:
    if not sys.platform.startswith("win"):
        return ""
    _prepare_windows_dll_search_path()
    candidates = _existing_visa_library_paths()
    if not candidates:
        return "No VISA DLL found in standard paths."
    dll_path = candidates[0]
    try:
        visa = ctypes.WinDLL(dll_path)
        vi_open_default_rm = visa.viOpenDefaultRM
        vi_open_default_rm.argtypes = [ctypes.POINTER(ctypes.c_uint32)]
        vi_open_default_rm.restype = ctypes.c_int32
        rm = ctypes.c_uint32()
        status = int(vi_open_default_rm(ctypes.byref(rm)))
    except Exception as exc:
        return f"VISA runtime diagnostic failed on {dll_path}: {exc!r}"

    if status == 0:
        return f"VISA runtime is responding correctly ({dll_path})."
    if status == -1073807202:
        return (
            f"{dll_path} loads but viOpenDefaultRM returns VI_ERROR_LIBRARY_NFOUND: "
            "VISA runtime appears incomplete or has a 32/64-bit mismatch."
        )
    return f"viOpenDefaultRM on {dll_path} returned status {status}."


def visa_library_missing_hint(backend: str) -> str:
    backend_label = backend or "default"
    runtime_diag = _probe_visa_runtime()
    runtime_note = f" Diagnostics: {runtime_diag}" if runtime_diag else ""
    return (
        f"Missing VISA library for backend '{backend_label}'. "
        "Install/restart Keysight IO Libraries Suite (or NI-VISA) and use backend 'default' or '@ivi'. "
        "Also verify Python and VISA architectures match (both 64-bit or both 32-bit)."
        + runtime_note
    )


def visa_wrapper_missing_hint(backend: str) -> str:
    return (
        f"Backend '{backend}' is not available in this environment. "
        "For Keysight/NI use 'default' or '@ivi' (system VISA). "
        "Do not use '@ni': it is not a standard PyVISA backend."
    )


class VisaConfigDialog(QtWidgets.QDialog):
    def __init__(self, parent=None, initial: VisaConfig | None = None):
        super().__init__(parent)
        self.setWindowTitle("Configure VISA")
        self.setModal(True)

        self.backend_combo = QtWidgets.QComboBox()
        self.backend_combo.addItem("System VISA (Keysight/NI) - recommended", "")
        self.backend_combo.addItem("Force @ivi backend", "@ivi")

        self.refresh_btn = QtWidgets.QPushButton("Refresh list")
        self.resource_list = QtWidgets.QListWidget()
        self.manual_edit = QtWidgets.QLineEdit()
        self.manual_edit.setPlaceholderText("Example: GPIB0::17::INSTR or TCPIP::192.168.1.50::INSTR")

        self.test_btn = QtWidgets.QPushButton("Connection test")
        self.test_out = QtWidgets.QPlainTextEdit()
        self.test_out.setReadOnly(True)
        self.test_out.setMaximumBlockCount(200)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )

        form = QtWidgets.QFormLayout()
        form.addRow("Backend VISA:", self.backend_combo)

        top_row = QtWidgets.QHBoxLayout()
        top_row.addWidget(self.refresh_btn)
        top_row.addStretch(1)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(top_row)
        layout.addWidget(QtWidgets.QLabel("Detected resources:"))
        layout.addWidget(self.resource_list)
        layout.addWidget(QtWidgets.QLabel("Or enter resource manually:"))
        layout.addWidget(self.manual_edit)

        test_row = QtWidgets.QHBoxLayout()
        test_row.addWidget(self.test_btn)
        test_row.addStretch(1)

        layout.addLayout(test_row)
        layout.addWidget(self.test_out)
        layout.addWidget(buttons)

        self.refresh_btn.clicked.connect(self.refresh_resources)
        self.resource_list.itemSelectionChanged.connect(self.on_select_resource)
        self.test_btn.clicked.connect(self.test_connection)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        if initial:
            initial_backend = "@ivi" if initial.backend in {"@ni", "@py"} else initial.backend
            idx = self.backend_combo.findData(initial_backend)
            if idx >= 0:
                self.backend_combo.setCurrentIndex(idx)
            self.manual_edit.setText(initial.resource or "")

        self.refresh_resources()

    def log(self, msg: str):
        self.test_out.appendPlainText(msg)

    def refresh_resources(self):
        self.resource_list.clear()
        backend = self.backend_combo.currentData()
        try:
            rm = create_resource_manager(backend)
            resources = list(rm.list_resources())
            resources.sort(key=lambda item: (0 if item.upper().startswith("GPIB") else 1, item))
            if not resources:
                self.resource_list.addItem("(no resource found)")
            else:
                for resource in resources:
                    self.resource_list.addItem(resource)
            try:
                rm.close()
            except Exception:
                pass
        except Exception as exc:
            self.resource_list.addItem("(error while listing resources)")
            self.log(f"Error list_resources: {exc!r}")
            if is_visa_library_missing_error(exc):
                self.log(visa_library_missing_hint(backend))
            elif is_visa_wrapper_missing_error(exc):
                self.log(visa_wrapper_missing_hint(backend or "default"))

    def on_select_resource(self):
        items = self.resource_list.selectedItems()
        if not items:
            return
        text = items[0].text()
        if not text.startswith("("):
            self.manual_edit.setText(text)

    def test_connection(self):
        backend = self.backend_combo.currentData()
        resource = self.manual_edit.text().strip()

        if not resource:
            self.log("Enter a VISA resource before running the test.")
            return

        self.log(f"Test: backend={backend or 'default'} resource={resource}")
        try:
            rm = create_resource_manager(backend)
            inst = rm.open_resource(resource)
            configure_instrument_session(inst, 2000)
            self.log("VISA session opened successfully.")

            try:
                hp_id = inst.query("OI")
                self.log(f"OI response: {hp_id.strip()}")
            except Exception as exc:
                self.log(f"OI query failed: {exc!r}")

            try:
                idn = inst.query("OI")
                self.log(f"OI response: {idn.strip()}")
            except Exception as exc:
                self.log(f"OI query failed (can be normal on HP8756A): {exc!r}")
                self.log(
                    "VISA/GPIB link is valid: if the session opens but queries time out, "
                    "check command syntax, GPIB address, and instrument state."
                )

            inst.close()
            try:
                rm.close()
            except Exception:
                pass
            self.log("Test completed.")
        except Exception as exc:
            self.log(f"ERROR connection test: {exc!r}")
            if is_visa_library_missing_error(exc):
                self.log(visa_library_missing_hint(backend))
            elif is_visa_wrapper_missing_error(exc):
                self.log(visa_wrapper_missing_hint(backend or "default"))

    def get_config(self) -> VisaConfig:
        return VisaConfig(
            backend=self.backend_combo.currentData(),
            resource=self.manual_edit.text().strip(),
        )


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HP 8756A - Virtual Front Panel")

        self.visa_cfg = VisaConfig(backend="", resource="")
        self.rm = None
        self.hp = None
        self.last_x = []
        self.last_y = []
        self.last_y_ch1 = []
        self.last_y_ch2 = []
        self.last_meas_ch1 = []
        self.last_meas_ch2 = []
        self.last_mem_ch1 = []
        self.last_mem_ch2 = []
        self.last_plot_x = []
        self.channel_ratio_idx = {1: 0, 2: 0}
        self.channel_ratio_cmds = ["AR", "BR", "AB"]
        self.channel_pwr_idx = {1: -1, 2: -1}
        self.channel_pwr_cmds = ["IA", "IB", "IR"]
        self.channel_display_idx = {1: 0, 2: 0}
        self.channel_display_cmds = ["ME", "MY", "M-"]
        self.channel_measure_mode = {1: "ratio", 2: "ratio"}
        self.ref_mode_target = {1: "level", 2: "level"}
        self.shift_active = False
        self.btn_meas_ratio = {}
        self.btn_meas_pwr = {}
        self.btn_display = {}
        self.btn_scale = {}
        self.btn_ref = {}
        self.channel_ratio_leds = {1: [], 2: []}
        self.channel_pwr_leds = {1: [], 2: []}
        self.channel_display_leds = {1: [], 2: []}
        self.channel_ref_leds = {1: {}, 2: {}}
        self.channel_dbdiv_leds = {1: None, 2: None}
        self.entry_target_channel = None
        self.entry_target_mode = None
        self.entry_buffer = ""
        self.entry_keypad_buttons = {}
        self.valid_dbdiv_values = [20.0, 10.0, 5.0, 2.0, 1.0, 0.5, 0.2, 0.1]
        self.mouse_move_proxy = None
        self.last_tooltip_index = None

        self._build_ui()
        self._wire_signals()
        self.update_ui_connected(False)
        self.set_shift_active(False)
        self._update_entry_status()

    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        header = QtWidgets.QFrame()
        header.setStyleSheet(
            "QFrame { background: #d0d2d6; border: 1px solid #aaadb2; } QLabel { color: #111111; }"
        )
        header_layout = QtWidgets.QHBoxLayout(header)
        header_layout.setContentsMargins(12, 5, 12, 5)
        header_layout.addWidget(QtWidgets.QLabel("HP 8756A SCALAR NETWORK ANALYZER"))
        header_layout.addStretch(1)
        header_layout.addWidget(QtWidgets.QLabel("HEWLETT PACKARD"))
        root.addWidget(header)

        panel = QtWidgets.QFrame()
        panel.setStyleSheet("QFrame { background: #dcdde0; border: 1px solid #afb1b6; }")
        panel_layout = QtWidgets.QHBoxLayout(panel)
        panel_layout.setContentsMargins(10, 10, 10, 10)
        panel_layout.setSpacing(10)

        panel_layout.addWidget(self._build_display_section(), 3)
        panel_layout.addWidget(self._build_channel_section(), 2)
        panel_layout.addWidget(self._build_right_section(), 2)
        root.addWidget(panel, 2)

        tools = QtWidgets.QGroupBox("Utility (VISA / Trace)")
        tool_layout = QtWidgets.QVBoxLayout(tools)

        button_row = QtWidgets.QHBoxLayout()
        self.btn_cfg = QtWidgets.QPushButton("Configure VISA...")
        self.btn_connect = QtWidgets.QPushButton("Connect")
        self.btn_disconnect = QtWidgets.QPushButton("Disconnect")
        self.btn_trace = QtWidgets.QPushButton("Read Trace (demo)")
        self.btn_export_csv = QtWidgets.QPushButton("Export CSV...")
        self.btn_export_png = QtWidgets.QPushButton("Export PNG...")
        self.btn_disconnect.setEnabled(False)

        for widget in (
            self.btn_cfg,
            self.btn_connect,
            self.btn_disconnect,
            self.btn_trace,
            self.btn_export_csv,
            self.btn_export_png,
        ):
            button_row.addWidget(widget)

        button_row.addSpacing(12)
        button_row.addWidget(QtWidgets.QLabel("Start:"))
        self.edit_start_freq = QtWidgets.QLineEdit("2 GHz")
        self.edit_start_freq.setMaximumWidth(90)
        button_row.addWidget(self.edit_start_freq)

        button_row.addWidget(QtWidgets.QLabel("Stop:"))
        self.edit_stop_freq = QtWidgets.QLineEdit("18 GHz")
        self.edit_stop_freq.setMaximumWidth(90)
        button_row.addWidget(self.edit_stop_freq)

        button_row.addSpacing(10)
        button_row.addWidget(QtWidgets.QLabel("Conn:"))
        self.led_conn = LedIndicator(diameter=10)
        self.led_conn._on_color = QtGui.QColor(32, 186, 84)
        button_row.addWidget(self.led_conn)
        self.lbl_status = QtWidgets.QLabel("Disconnected")
        button_row.addWidget(self.lbl_status, 1)

        scale_row = QtWidgets.QHBoxLayout()
        scale_row.addWidget(QtWidgets.QLabel("CH1 POSN:"))
        self.edit_ch1_posn = QtWidgets.QLineEdit("4")
        self.edit_ch1_posn.setMaximumWidth(45)
        scale_row.addWidget(self.edit_ch1_posn)
        scale_row.addWidget(QtWidgets.QLabel("CH1 REF:"))
        self.edit_ch1_ref = QtWidgets.QLineEdit("0")
        self.edit_ch1_ref.setMaximumWidth(65)
        scale_row.addWidget(self.edit_ch1_ref)
        scale_row.addWidget(QtWidgets.QLabel("CH1 dB/div:"))
        self.edit_ch1_dbdiv = QtWidgets.QLineEdit("10")
        self.edit_ch1_dbdiv.setMaximumWidth(55)
        scale_row.addWidget(self.edit_ch1_dbdiv)

        scale_row.addSpacing(12)
        scale_row.addWidget(QtWidgets.QLabel("CH2 POSN:"))
        self.edit_ch2_posn = QtWidgets.QLineEdit("4")
        self.edit_ch2_posn.setMaximumWidth(45)
        scale_row.addWidget(self.edit_ch2_posn)
        scale_row.addWidget(QtWidgets.QLabel("CH2 REF:"))
        self.edit_ch2_ref = QtWidgets.QLineEdit("0")
        self.edit_ch2_ref.setMaximumWidth(65)
        scale_row.addWidget(self.edit_ch2_ref)
        scale_row.addWidget(QtWidgets.QLabel("CH2 dB/div:"))
        self.edit_ch2_dbdiv = QtWidgets.QLineEdit("10")
        self.edit_ch2_dbdiv.setMaximumWidth(55)
        scale_row.addWidget(self.edit_ch2_dbdiv)
        scale_row.addStretch(1)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(600)
        self.log.setMaximumHeight(130)

        tool_layout.addLayout(button_row)
        tool_layout.addLayout(scale_row)
        tool_layout.addWidget(self.log)
        root.addWidget(tools, 1)

    def _build_display_section(self) -> QtWidgets.QWidget:
        wrap = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        monitor = QtWidgets.QFrame()
        monitor.setMinimumSize(620, 475)
        monitor.setStyleSheet(
            """
            QFrame {
                background: #e3e3e3;
                border: 1px solid #9e9e9e;
            }
            QLabel {
                color: #111111;
            }
            """
        )
        m = QtWidgets.QVBoxLayout(monitor)
        m.setContentsMargins(16, 18, 16, 16)

        bezel = QtWidgets.QFrame()
        bezel.setStyleSheet(
            """
            QFrame {
                background: #cacabb;
                border: 2px solid #a3a593;
                border-radius: 8px;
            }
            """
        )
        b = QtWidgets.QVBoxLayout(bezel)
        b.setContentsMargins(12, 12, 12, 12)

        self.plot = pg.PlotWidget()
        self.plot.setMinimumSize(560, 390)
        self.plot.setBackground("#082015")
        self.plot.showGrid(x=False, y=False)
        self.plot.hideAxis("bottom")
        self.plot.hideAxis("left")
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.setXRange(0, 10, padding=0)
        self.plot.setYRange(0, 8, padding=0)
        self.plot.setLimits(xMin=0, xMax=10, yMin=0, yMax=8)
        self.curve_ch1 = self.plot.plot([], [], pen=pg.mkPen(color=(26, 255, 128), width=2))
        self.curve_ch2 = self.plot.plot([], [], pen=pg.mkPen(color=(255, 214, 68), width=2))
        self._build_plot_graticule()
        self.ref_marker_ch1 = pg.TextItem("REF1", color=(26, 255, 128), anchor=(0, 0.5))
        self.ref_marker_ch2 = pg.TextItem("REF2", color=(255, 214, 68), anchor=(0, 0.5))
        self.plot.addItem(self.ref_marker_ch1)
        self.plot.addItem(self.ref_marker_ch2)
        self._update_reference_markers(4, 4)
        b.addWidget(self.plot)
        m.addWidget(bezel, 1)

        display_bottom = QtWidgets.QHBoxLayout()
        display_bottom.addWidget(QtWidgets.QLabel("LINE"))
        display_bottom.addStretch(1)
        display_bottom.addWidget(QtWidgets.QLabel("FOCUS"))
        display_bottom.addSpacing(30)
        display_bottom.addWidget(QtWidgets.QLabel("INTENSITY"))
        m.addLayout(display_bottom)

        layout.addWidget(monitor, 1)

        softkeys = QtWidgets.QFrame()
        softkeys.setStyleSheet("QFrame { background: #d7d8dc; border: 1px solid #adafb3; }")
        s = QtWidgets.QVBoxLayout(softkeys)
        s.setContentsMargins(10, 16, 10, 16)
        s.setSpacing(10)

        self.softkey_buttons = []
        softkey_labels = ["MAIN\nMENU", "", "", "", "", "", ""]
        for index, text in enumerate(softkey_labels):
            tone = "yellow" if index == 0 else "olive"
            btn = HpButton(text, width=82, height=48, tone=tone)
            self.softkey_buttons.append(btn)
            s.addWidget(btn)
        s.addStretch(1)
        layout.addWidget(softkeys)

        return wrap

    def _build_channel_section(self) -> QtWidgets.QWidget:
        block = QtWidgets.QFrame()
        block.setStyleSheet(
            "QFrame { background: #e2e3e6; border: 1px solid #b1b3b8; } QLabel { color: #111111; }"
        )
        layout = QtWidgets.QVBoxLayout(block)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(6)

        title = QtWidgets.QLabel("CHANNEL")
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        title.setFont(QtGui.QFont("Arial", 11, QtGui.QFont.Weight.Bold))
        layout.addWidget(title)

        body = QtWidgets.QGridLayout()
        body.setHorizontalSpacing(4)
        body.setVerticalSpacing(7)
        body.setColumnStretch(0, 1)
        body.setColumnStretch(1, 1)
        body.setColumnStretch(2, 1)

        body.addLayout(self._build_channel_column(1), 0, 0)
        body.addLayout(self._build_channel_indicators(), 0, 1)
        body.addLayout(self._build_channel_column(2), 0, 2)

        layout.addLayout(body, 1)
        return block

    def _build_channel_column(self, channel: int) -> QtWidgets.QVBoxLayout:
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(7)

        header = QtWidgets.QLabel(f"{channel}\nCHAN OFF")
        header.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        header.setFont(QtGui.QFont("Arial", 9, QtGui.QFont.Weight.Bold))
        col.addWidget(header)

        btn_meas_ratio = HpButton("MEAS\nRATIO")
        self.btn_meas_ratio[channel] = btn_meas_ratio
        col.addWidget(btn_meas_ratio)
        btn_meas_pwr = HpButton("MEAS\nPWR.")
        self.btn_meas_pwr[channel] = btn_meas_pwr
        col.addWidget(btn_meas_pwr)
        col.addWidget(QtWidgets.QLabel("DISPLAY->MEM", alignment=QtCore.Qt.AlignmentFlag.AlignCenter))
        btn_display = HpButton("DISPLAY")
        self.btn_display[channel] = btn_display
        col.addWidget(btn_display)
        col.addWidget(QtWidgets.QLabel("AUTO", alignment=QtCore.Qt.AlignmentFlag.AlignCenter))
        btn_scale = HpButton("SCALE")
        self.btn_scale[channel] = btn_scale
        col.addWidget(btn_scale)
        col.addWidget(QtWidgets.QLabel("MKR->REF", alignment=QtCore.Qt.AlignmentFlag.AlignCenter))
        btn_ref = HpButton("REF")
        self.btn_ref[channel] = btn_ref
        col.addWidget(btn_ref)
        col.addStretch(1)
        return col

    def _build_channel_indicators(self) -> QtWidgets.QVBoxLayout:
        center = QtWidgets.QVBoxLayout()
        center.setSpacing(8)
        center.addSpacing(30)
        self.channel_ratio_leds = {1: [], 2: []}
        self.channel_pwr_leds = {1: [], 2: []}
        self.channel_display_leds = {1: [], 2: []}
        self.channel_ref_leds = {1: {}, 2: {}}
        self.channel_dbdiv_leds = {1: None, 2: None}

        indicator_rows = [
            ("A/R", False),
            ("B/R", False),
            ("A/B", False),
            ("A", True),
            ("B", False),
            ("R", True),
            ("MEAS", True),
            ("MEM", False),
            ("M-MEM", False),
            ("dB/DIV", False),
            ("LEVEL", False),
            ("POSN", False),
        ]

        for row_index, (text, on) in enumerate(indicator_rows):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(2)
            left = LedIndicator(diameter=8)
            right = LedIndicator(diameter=8)
            if row_index < 3:
                left.set_on(False)
                right.set_on(False)
                self.channel_ratio_leds[1].append(left)
                self.channel_ratio_leds[2].append(right)
            elif row_index < 6:
                left.set_on(False)
                right.set_on(False)
                self.channel_pwr_leds[1].append(left)
                self.channel_pwr_leds[2].append(right)
            elif row_index < 9:
                left.set_on(False)
                right.set_on(False)
                self.channel_display_leds[1].append(left)
                self.channel_display_leds[2].append(right)
            elif row_index == 9:
                self.channel_dbdiv_leds[1] = left
                self.channel_dbdiv_leds[2] = right
                left.set_on(False)
                right.set_on(False)
            elif row_index == 10:
                self.channel_ref_leds[1]["level"] = left
                self.channel_ref_leds[2]["level"] = right
                left.set_on(self.ref_mode_target.get(1) == "level")
                right.set_on(self.ref_mode_target.get(2) == "level")
            elif row_index == 11:
                self.channel_ref_leds[1]["posn"] = left
                self.channel_ref_leds[2]["posn"] = right
                left.set_on(self.ref_mode_target.get(1) == "posn")
                right.set_on(self.ref_mode_target.get(2) == "posn")
            else:
                left.set_on(on)
                right.set_on(on and text in {"MEAS"})
            label = QtWidgets.QLabel(text)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            label.setMinimumWidth(40)
            row.addWidget(left)
            row.addWidget(label)
            row.addWidget(right)
            center.addLayout(row)

        self._refresh_channel_measure_leds(1)
        self._refresh_channel_measure_leds(2)
        self._refresh_channel_display_leds(1)
        self._refresh_channel_display_leds(2)
        self._refresh_channel_ref_leds(1)
        self._refresh_channel_ref_leds(2)
        self._refresh_channel_dbdiv_leds()
        center.addStretch(1)
        return center

    def _build_right_section(self) -> QtWidgets.QWidget:
        wrap = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self._build_entry_block(), 2)
        layout.addWidget(self._build_instr_state_block(), 1)
        return wrap

    def _build_entry_block(self) -> QtWidgets.QWidget:
        block = QtWidgets.QFrame()
        block.setStyleSheet(
            "QFrame { background: #e2e3e6; border: 1px solid #b1b3b8; } QLabel { color: #111111; }"
        )
        outer = QtWidgets.QVBoxLayout(block)
        outer.setContentsMargins(8, 6, 8, 8)
        outer.setSpacing(4)

        title = QtWidgets.QLabel("ENTRY")
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        title.setFont(QtGui.QFont("Arial", 11, QtGui.QFont.Weight.Bold))
        outer.addWidget(title)
        self.lbl_entry_status = QtWidgets.QLabel("ENTRY: -")
        self.lbl_entry_status.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_entry_status.setStyleSheet("QLabel { font-family: Consolas, monospace; }")
        outer.addWidget(self.lbl_entry_status)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        knob_col = QtWidgets.QVBoxLayout()
        knob_col.setSpacing(6)
        knob_col.addWidget(KnobWidget(size=138), alignment=QtCore.Qt.AlignmentFlag.AlignHCenter)

        ref_step_labels = QtWidgets.QHBoxLayout()
        ref_step_labels.addWidget(QtWidgets.QLabel("REF"), alignment=QtCore.Qt.AlignmentFlag.AlignCenter)
        ref_step_labels.addWidget(QtWidgets.QLabel("STEP"), alignment=QtCore.Qt.AlignmentFlag.AlignCenter)
        knob_col.addLayout(ref_step_labels)

        ref_step_buttons = QtWidgets.QHBoxLayout()
        ref_step_buttons.addWidget(HpButton("v", width=70, height=40))
        ref_step_buttons.addWidget(HpButton("^", width=70, height=40))
        knob_col.addLayout(ref_step_buttons)
        knob_col.addStretch(1)

        grid.addLayout(knob_col, 0, 0, 4, 2)

        keypad = [
            ("7", "8", "9", "ENT\nOFF"),
            ("4", "5", "6", "ENT"),
            ("1", "2", "3", "dBm\ndB"),
            ("0", ".", "-", "BK\nSP"),
        ]
        self.entry_keypad_buttons = {}
        for r, row in enumerate(keypad):
            for c, text in enumerate(row):
                btn = HpButton(text, width=58, height=40)
                self.entry_keypad_buttons[text] = btn
                grid.addWidget(btn, r, c + 2)

        outer.addLayout(grid, 1)
        return block

    def _build_instr_state_block(self) -> QtWidgets.QWidget:
        block = QtWidgets.QFrame()
        block.setStyleSheet(
            "QFrame { background: #e2e3e6; border: 1px solid #b1b3b8; } QLabel { color: #111111; }"
        )
        layout = QtWidgets.QVBoxLayout(block)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        title = QtWidgets.QLabel("INSTRUMENT STATE")
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        title.setFont(QtGui.QFont("Arial", 11, QtGui.QFont.Weight.Bold))
        layout.addWidget(title)

        top_row = QtWidgets.QHBoxLayout()
        self.btn_shift = HpButton("SHIFT", tone="cyan")
        self.btn_shift.setCheckable(True)
        self.led_shift = LedIndicator(diameter=8)
        self.led_shift._on_color = QtGui.QColor(236, 196, 46)
        self.btn_save = HpButton("SAVE")
        self.btn_recall = HpButton("RECALL")
        self.btn_preset = HpButton("PRESET", tone="green")
        top_row.addWidget(self.btn_shift)
        top_row.addWidget(self.led_shift, alignment=QtCore.Qt.AlignmentFlag.AlignVCenter)
        top_row.addWidget(self.btn_save)
        top_row.addWidget(self.btn_recall)
        top_row.addWidget(self.btn_preset)
        layout.addLayout(top_row)
        layout.addStretch(1)
        return block

    def _wire_signals(self):
        self.btn_cfg.clicked.connect(self.open_visa_dialog)
        self.btn_connect.clicked.connect(self.connect_instrument)
        self.btn_disconnect.clicked.connect(self.disconnect_instrument)
        self.btn_trace.clicked.connect(self.read_trace)
        self.btn_export_csv.clicked.connect(self.export_csv)
        self.btn_export_png.clicked.connect(self.export_png)
        self.softkey_buttons[0].clicked.connect(self.read_trace)
        self.btn_shift.clicked.connect(self.on_shift_toggled)
        self.btn_preset.clicked.connect(self.on_preset)
        self.btn_meas_ratio[1].clicked.connect(lambda: self.on_meas_ratio_pressed(1))
        self.btn_meas_ratio[2].clicked.connect(lambda: self.on_meas_ratio_pressed(2))
        self.btn_meas_pwr[1].clicked.connect(lambda: self.on_meas_pwr_pressed(1))
        self.btn_meas_pwr[2].clicked.connect(lambda: self.on_meas_pwr_pressed(2))
        self.btn_display[1].clicked.connect(lambda: self.on_display_pressed(1))
        self.btn_display[2].clicked.connect(lambda: self.on_display_pressed(2))
        self.btn_scale[1].clicked.connect(lambda: self.on_scale_pressed(1))
        self.btn_scale[2].clicked.connect(lambda: self.on_scale_pressed(2))
        self.btn_ref[1].clicked.connect(lambda: self.on_ref_pressed(1))
        self.btn_ref[2].clicked.connect(lambda: self.on_ref_pressed(2))
        for char in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "-"):
            self.entry_keypad_buttons[char].clicked.connect(lambda _, c=char: self.on_keypad_char(c))
        self.entry_keypad_buttons["BK\nSP"].clicked.connect(self.on_keypad_backspace)
        self.entry_keypad_buttons["ENT\nOFF"].clicked.connect(self.on_keypad_cancel)
        self.entry_keypad_buttons["ENT"].clicked.connect(self.on_keypad_confirm_posn)
        self.entry_keypad_buttons["dBm\ndB"].clicked.connect(self.on_keypad_confirm_level)
        self.mouse_move_proxy = pg.SignalProxy(
            self.plot.scene().sigMouseMoved, rateLimit=30, slot=self.on_plot_mouse_moved
        )

    def _build_plot_graticule(self):
        pen = pg.mkPen(color=(32, 128, 80), width=1)
        self.grid_lines = []
        for x in range(11):
            line = pg.InfiniteLine(pos=float(x), angle=90, pen=pen, movable=False)
            self.plot.addItem(line)
            self.grid_lines.append(line)
        for y in range(9):
            line = pg.InfiniteLine(pos=float(y), angle=0, pen=pen, movable=False)
            self.plot.addItem(line)
            self.grid_lines.append(line)

    def on_preset(self):
        self.curve_ch1.setData([], [])
        self.curve_ch2.setData([], [])
        self.last_x = []
        self.last_y = []
        self.last_y_ch1 = []
        self.last_y_ch2 = []
        self.last_meas_ch1 = []
        self.last_meas_ch2 = []
        self.last_mem_ch1 = []
        self.last_mem_ch2 = []
        self.last_plot_x = []
        self._update_reference_markers(4, 4)
        self.log_line("Virtual preset applied.")

    def on_shift_toggled(self, checked: bool):
        self.set_shift_active(checked)
        self.log_line("SHIFT ON" if checked else "SHIFT OFF")

    def set_shift_active(self, active: bool):
        self.shift_active = active
        self.btn_shift.setChecked(active)
        self.led_shift.set_on(active)

    def _consume_shift(self):
        if self.shift_active:
            self.set_shift_active(False)
            self.log_line("SHIFT OFF")

    def _refresh_channel_ref_leds(self, channel: int):
        mode = self.ref_mode_target.get(channel, "level")
        leds = self.channel_ref_leds.get(channel, {})
        level_led = leds.get("level")
        posn_led = leds.get("posn")
        if level_led:
            level_led.set_on(mode == "level")
        if posn_led:
            posn_led.set_on(mode == "posn")

    def _refresh_channel_dbdiv_leds(self):
        active_channel = self.entry_target_channel if self.entry_target_mode == "dbdiv" else None
        for channel in (1, 2):
            led = self.channel_dbdiv_leds.get(channel)
            if led:
                led.set_on(channel == active_channel)

    def _set_ref_mode(self, channel: int, mode: str):
        self.ref_mode_target[channel] = mode
        self._refresh_channel_ref_leds(channel)

    def _update_entry_status(self):
        if not hasattr(self, "lbl_entry_status"):
            return
        if self.entry_target_channel is None or self.entry_target_mode is None:
            self.lbl_entry_status.setText("ENTRY: -")
            return
        buffer_text = self.entry_buffer if self.entry_buffer else "_"
        mode_txt = self.entry_target_mode.upper()
        self.lbl_entry_status.setText(f"ENTRY CH{self.entry_target_channel} {mode_txt}: {buffer_text}")

    def _begin_entry(self, channel: int, mode: str):
        self.entry_target_channel = channel
        self.entry_target_mode = mode
        self.entry_buffer = ""
        self._update_entry_status()
        self._refresh_channel_dbdiv_leds()

    def _begin_ref_entry(self, channel: int, mode: str):
        self._begin_entry(channel, mode)

    def _end_entry(self):
        self.entry_target_channel = None
        self.entry_target_mode = None
        self.entry_buffer = ""
        self._update_entry_status()
        self._refresh_channel_dbdiv_leds()

    def on_keypad_char(self, char: str):
        if self.entry_target_channel is None or self.entry_target_mode is None:
            self.log_line("Select a target first with REF (LEVEL/POSN) or SCALE (dB/DIV).")
            return
        if char == ".":
            if "." in self.entry_buffer:
                return
            if not self.entry_buffer or self.entry_buffer == "-":
                self.entry_buffer += "0"
            self.entry_buffer += "."
        elif char == "-":
            if self.entry_buffer.startswith("-"):
                self.entry_buffer = self.entry_buffer[1:]
            else:
                self.entry_buffer = "-" + self.entry_buffer
        else:
            self.entry_buffer += char
        self._update_entry_status()

    def on_keypad_backspace(self):
        if self.entry_target_channel is None:
            return
        self.entry_buffer = self.entry_buffer[:-1]
        self._update_entry_status()

    def on_keypad_cancel(self):
        if self.entry_target_channel is not None:
            self.log_line("ENTRY canceled.")
        self._end_entry()

    @staticmethod
    def _format_level_for_command(value: float) -> str:
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        if text in ("", "-"):
            text = "0"
        return text

    def _apply_ref_level(self, channel: int, level_value: float):
        cmd_value = self._format_level_for_command(level_value)
        self._send_channel_command(channel, f"RL{cmd_value}", "REF LEVEL")
        if channel == 1:
            self.edit_ch1_ref.setText(cmd_value)
        else:
            self.edit_ch2_ref.setText(cmd_value)
        if self.last_x and self.last_meas_ch1 and self.last_mem_ch1:
            self._update_plot_from_cached_traces()

    def _apply_ref_posn(self, channel: int, posn_value: int):
        self._send_channel_command(channel, f"RP{posn_value}", "REF POSN")
        if channel == 1:
            self.edit_ch1_posn.setText(str(posn_value))
        else:
            self.edit_ch2_posn.setText(str(posn_value))
        if self.last_x and self.last_meas_ch1 and self.last_mem_ch1:
            self._update_plot_from_cached_traces()
        else:
            ch1_pos = self._parse_posn(self.edit_ch1_posn.text(), 1)
            ch2_pos = self._parse_posn(self.edit_ch2_posn.text(), 2)
            self._update_reference_markers(ch1_pos, ch2_pos)

    @staticmethod
    def _format_dbdiv_for_command(value: float) -> str:
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        if text in ("", "-"):
            text = "0.1"
        return text

    def _nearest_valid_dbdiv(self, value: float) -> float:
        return min(self.valid_dbdiv_values, key=lambda item: abs(item - value))

    def _apply_scale_dbdiv(self, channel: int, dbdiv_value: float):
        nearest = self._nearest_valid_dbdiv(dbdiv_value)
        cmd_value = self._format_dbdiv_for_command(nearest)
        if abs(nearest - dbdiv_value) > 1e-9:
            self.log_line(
                f"CH{channel} dB/div {dbdiv_value:g} invalid: using nearest valid value {cmd_value}."
            )
        self._send_channel_command(channel, f"SD{cmd_value}", "SCALE dB/DIV")
        if channel == 1:
            self.edit_ch1_dbdiv.setText(cmd_value)
        else:
            self.edit_ch2_dbdiv.setText(cmd_value)
        if self.last_x and self.last_meas_ch1 and self.last_mem_ch1:
            self._update_plot_from_cached_traces()

    def on_keypad_confirm_level(self):
        if self.entry_target_channel is None or self.entry_target_mode is None:
            self.log_line("No entry target selected.")
            return
        if self.entry_target_mode == "dbdiv":
            try:
                raw_value = self.entry_buffer if self.entry_buffer else "10"
                dbdiv_value = self._parse_level(raw_value, f"CH{self.entry_target_channel} dB/div")
                self._apply_scale_dbdiv(self.entry_target_channel, dbdiv_value)
                self._end_entry()
            except Exception as exc:
                self.log_line(f"ERROR confirming dB/div: {exc!r}")
            return
        if self.entry_target_mode != "level":
            self.log_line("LEVEL confirmation is only available when REF is set to LEVEL (use dBm dB key).")
            return
        try:
            raw_value = self.entry_buffer if self.entry_buffer else "0"
            level_value = self._parse_level(raw_value, f"CH{self.entry_target_channel} LEVEL")
            self._apply_ref_level(self.entry_target_channel, level_value)
            self._end_entry()
        except Exception as exc:
            self.log_line(f"ERROR confirming LEVEL: {exc!r}")

    def on_keypad_confirm_posn(self):
        if self.entry_target_channel is None or self.entry_target_mode is None:
            self.log_line("No entry target selected.")
            return
        if self.entry_target_mode == "dbdiv":
            try:
                raw_value = self.entry_buffer if self.entry_buffer else "10"
                dbdiv_value = self._parse_level(raw_value, f"CH{self.entry_target_channel} dB/div")
                self._apply_scale_dbdiv(self.entry_target_channel, dbdiv_value)
                self._end_entry()
            except Exception as exc:
                self.log_line(f"ERROR confirming dB/div: {exc!r}")
            return
        if self.entry_target_mode != "posn":
            self.log_line("POSN confirmation is only available when REF is set to POSN (use ENT key).")
            return
        try:
            raw_value = self.entry_buffer if self.entry_buffer else "0"
            posn_value = self._parse_posn(raw_value, self.entry_target_channel)
            self._apply_ref_posn(self.entry_target_channel, posn_value)
            self._end_entry()
        except Exception as exc:
            self.log_line(f"ERROR confirming POSN: {exc!r}")

    def _send_channel_command(self, channel: int, cmd: str, action_label: str):
        chan_cmd = f"C{channel}"
        if self.hp and self.hp.is_connected():
            try:
                self.hp.write(chan_cmd)
                self.hp.write(cmd)
                self.log_line(f"CH{channel} {action_label} -> {cmd} (cmd: {chan_cmd}, {cmd})")
            except Exception as exc:
                self.log_line(f"ERROR command {action_label} CH{channel}: {exc!r}")
        else:
            self.log_line(
                f"CH{channel} {action_label} -> {cmd} (not connected: expected commands {chan_cmd}, {cmd})"
            )

    def on_meas_ratio_pressed(self, channel: int):
        if self.shift_active:
            self._send_channel_command(channel, "C0", "SHIFT MEAS RATIO")
            self._consume_shift()
            return

        self.channel_measure_mode[channel] = "ratio"
        next_index = (self.channel_ratio_idx[channel] + 1) % 3
        self.channel_ratio_idx[channel] = next_index
        self._refresh_channel_measure_leds(channel)

        ratio_cmd = self.channel_ratio_cmds[next_index]
        self._send_channel_command(channel, ratio_cmd, "MEAS RATIO")

    def on_meas_pwr_pressed(self, channel: int):
        self.channel_measure_mode[channel] = "pwr"
        next_index = (self.channel_pwr_idx[channel] + 1) % 3
        self.channel_pwr_idx[channel] = next_index
        self._refresh_channel_measure_leds(channel)

        pwr_cmd = self.channel_pwr_cmds[next_index]
        self._send_channel_command(channel, pwr_cmd, "MEAS PWR")

    def _refresh_channel_measure_leds(self, channel: int):
        mode = self.channel_measure_mode.get(channel, "ratio")
        ratio_idx = self.channel_ratio_idx.get(channel, -1)
        pwr_idx = self.channel_pwr_idx.get(channel, -1)

        for idx, led in enumerate(self.channel_ratio_leds.get(channel, [])):
            led.set_on(mode == "ratio" and idx == ratio_idx)
        for idx, led in enumerate(self.channel_pwr_leds.get(channel, [])):
            led.set_on(mode == "pwr" and idx == pwr_idx)

    def on_display_pressed(self, channel: int):
        if self.shift_active:
            self._send_channel_command(channel, "SM", "SHIFT DISPLAY")
            self._consume_shift()
            return

        next_index = (self.channel_display_idx[channel] + 1) % 3
        self.channel_display_idx[channel] = next_index
        self._refresh_channel_display_leds(channel)

        display_cmd = self.channel_display_cmds[next_index]
        self._send_channel_command(channel, display_cmd, "DISPLAY")
        if self.last_x and self.last_meas_ch1 and self.last_mem_ch1:
            try:
                self._update_plot_from_cached_traces()
            except Exception as exc:
                self.log_line(f"ERROR updating display: {exc!r}")

    def on_scale_pressed(self, channel: int):
        if self.shift_active:
            self._send_channel_command(channel, "AS", "SHIFT SCALE")
            self._consume_shift()
            return
        self._begin_entry(channel, "dbdiv")
        self.log_line(
            f"CH{channel} SCALE -> dB/DIV: enter value and confirm with ENT (or dBm dB). "
            "Valid values: 20, 10, 5, 2, 1, 0.5, 0.2, 0.1."
        )

    def on_ref_pressed(self, channel: int):
        if self.shift_active:
            self._send_channel_command(channel, "MR", "SHIFT REF")
            self._consume_shift()
            return
        current = self.ref_mode_target.get(channel, "level")
        next_mode = "posn" if current == "level" else "level"
        self._set_ref_mode(channel, next_mode)
        self._begin_ref_entry(channel, next_mode)
        if next_mode == "level":
            self.log_line(f"CH{channel} REF -> LEVEL: enter value and confirm with dBm dB.")
        else:
            self.log_line(f"CH{channel} REF -> POSN: enter integer 0..8 and confirm with ENT.")

    def _refresh_channel_display_leds(self, channel: int):
        display_idx = self.channel_display_idx.get(channel, 0)
        for idx, led in enumerate(self.channel_display_leds.get(channel, [])):
            led.set_on(idx == display_idx)

    @staticmethod
    def _parse_posn(value: str, channel: int) -> int:
        try:
            posn = int(str(value).strip())
        except ValueError as exc:
            raise ValueError(f"CH{channel} POSN invalid: '{value}'") from exc
        if posn < 0 or posn > 8:
            raise ValueError(f"CH{channel} POSN must be between 0 and 8.")
        return posn

    @staticmethod
    def _parse_level(value: str, label: str) -> float:
        text = str(value).strip().replace(",", ".")
        try:
            return float(text)
        except ValueError as exc:
            raise ValueError(f"{label} invalid: '{value}'") from exc

    def _read_channel_plot_params(self):
        ch1_posn = self._parse_posn(self.edit_ch1_posn.text(), 1)
        ch2_posn = self._parse_posn(self.edit_ch2_posn.text(), 2)
        ch1_ref = self._parse_level(self.edit_ch1_ref.text(), "CH1 REF")
        ch2_ref = self._parse_level(self.edit_ch2_ref.text(), "CH2 REF")
        ch1_dbdiv = self._parse_level(self.edit_ch1_dbdiv.text(), "CH1 dB/div")
        ch2_dbdiv = self._parse_level(self.edit_ch2_dbdiv.text(), "CH2 dB/div")
        if ch1_dbdiv <= 0 or ch2_dbdiv <= 0:
            raise ValueError("dB/div must be greater than 0 for both channels.")
        return (ch1_posn, ch1_ref, ch1_dbdiv), (ch2_posn, ch2_ref, ch2_dbdiv)

    @staticmethod
    def _compute_plot_x_axis(points: int) -> list[float]:
        if points <= 0:
            return []
        if points == 1:
            return [0.0]
        step = 10.0 / float(points - 1)
        return [i * step for i in range(points)]

    @staticmethod
    def _map_trace_to_grid(y_values: list[float], posn: int, ref_level: float, dbdiv: float) -> list[float]:
        return [posn + ((y - ref_level) / dbdiv) for y in y_values]

    def _update_plot_from_cached_traces(self):
        if not self.last_x:
            return
        ch1_cfg, ch2_cfg = self._read_channel_plot_params()
        mode_idx_ch1 = self.channel_display_idx.get(1, 0)
        mode_idx_ch2 = self.channel_display_idx.get(2, 0)
        y1_display = self._select_display_trace(self.last_meas_ch1, self.last_mem_ch1, mode_idx_ch1)
        y2_display = self._select_display_trace(self.last_meas_ch2, self.last_mem_ch2, mode_idx_ch2)
        if len(self.last_plot_x) != len(self.last_x):
            self.last_plot_x = self._compute_plot_x_axis(len(self.last_x))
        y_plot_ch1 = self._map_trace_to_grid(y1_display, ch1_cfg[0], ch1_cfg[1], ch1_cfg[2])
        y_plot_ch2 = self._map_trace_to_grid(y2_display, ch2_cfg[0], ch2_cfg[1], ch2_cfg[2])

        self.last_y = y1_display
        self.last_y_ch1 = y1_display
        self.last_y_ch2 = y2_display
        self.curve_ch1.setData(self.last_plot_x, y_plot_ch1)
        self.curve_ch2.setData(self.last_plot_x, y_plot_ch2)
        self._update_reference_markers(ch1_cfg[0], ch2_cfg[0])

    def _update_reference_markers(self, posn_ch1: int, posn_ch2: int):
        self.ref_marker_ch1.setPos(0.12, float(posn_ch1))
        self.ref_marker_ch2.setPos(0.12, float(posn_ch2))

    @staticmethod
    def _format_frequency_hz(hz: float) -> str:
        value = abs(hz)
        if value >= 1e9:
            return f"{hz / 1e9:.6f} GHz"
        if value >= 1e6:
            return f"{hz / 1e6:.6f} MHz"
        if value >= 1e3:
            return f"{hz / 1e3:.3f} kHz"
        return f"{hz:.1f} Hz"

    def _channel_unit(self, channel: int) -> str:
        return "dBm" if self.channel_measure_mode.get(channel) == "pwr" else "dB"

    @staticmethod
    def _display_mode_label(display_idx: int) -> str:
        return {0: "MEAS", 1: "MEM", 2: "M-MEM"}.get(display_idx, "MEAS")

    @staticmethod
    def _select_display_trace(meas: list[float], mem: list[float], display_idx: int) -> list[float]:
        if display_idx == 1:
            return list(mem)
        if display_idx == 2:
            return [m - mm for m, mm in zip(meas, mem)]
        return list(meas)

    def _nearest_x_index(self, x_value: float) -> int:
        if not self.last_x:
            return -1
        span = 10.0
        idx = int(round((x_value / span) * float(len(self.last_x) - 1)))
        if idx < 0:
            return 0
        if idx >= len(self.last_x):
            return len(self.last_x) - 1
        return idx

    def on_plot_mouse_moved(self, evt):
        if not self.last_x:
            QtWidgets.QToolTip.hideText()
            self.last_tooltip_index = None
            return

        scene_pos = evt[0]
        if not self.plot.sceneBoundingRect().contains(scene_pos):
            QtWidgets.QToolTip.hideText()
            self.last_tooltip_index = None
            return

        mouse_point = self.plot.plotItem.vb.mapSceneToView(scene_pos)
        index = self._nearest_x_index(mouse_point.x())
        if index < 0 or index >= len(self.last_x):
            QtWidgets.QToolTip.hideText()
            self.last_tooltip_index = None
            return
        if self.last_tooltip_index == index:
            return
        self.last_tooltip_index = index

        f_hz = self.last_x[index]
        y1 = self.last_y_ch1[index] if index < len(self.last_y_ch1) else float("nan")
        y2 = self.last_y_ch2[index] if index < len(self.last_y_ch2) else float("nan")
        unit_ch1 = self._channel_unit(1)
        unit_ch2 = self._channel_unit(2)
        mode_ch1 = self._display_mode_label(self.channel_display_idx.get(1, 0))
        mode_ch2 = self._display_mode_label(self.channel_display_idx.get(2, 0))
        tip = (
            f"f: {self._format_frequency_hz(f_hz)}\n"
            f"CH1 [{mode_ch1}]: {y1:+.3f} {unit_ch1}\n"
            f"CH2 [{mode_ch2}]: {y2:+.3f} {unit_ch2}"
        )
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), tip, self.plot)

    @staticmethod
    def _parse_frequency_hz(value: str) -> float:
        text = (value or "").strip().lower().replace(",", ".")
        match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*([kmg]?hz)?", text)
        if not match:
            raise ValueError(f"Invalid frequency format: '{value}'")
        number = float(match.group(1))
        if number <= 0:
            raise ValueError(f"Frequency must be positive: '{value}'")
        unit = match.group(2) or "hz"
        scale = {
            "hz": 1.0,
            "khz": 1e3,
            "mhz": 1e6,
            "ghz": 1e9,
        }
        return number * scale[unit]

    def _compute_frequency_axis(self, points: int) -> list[float]:
        if points <= 0:
            return []
        start_hz = self._parse_frequency_hz(self.edit_start_freq.text())
        stop_hz = self._parse_frequency_hz(self.edit_stop_freq.text())
        if stop_hz <= start_hz:
            raise ValueError("Stop frequency must be greater than start frequency.")
        if points == 1:
            return [start_hz]
        step = (stop_hz - start_hz) / float(points - 1)
        return [start_hz + i * step for i in range(points)]

    def log_line(self, msg: str):
        self.log.appendPlainText(msg)

    def open_visa_dialog(self):
        dlg = VisaConfigDialog(self, initial=self.visa_cfg)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.visa_cfg = dlg.get_config()
            self.log_line(
                f"VISA set: backend={self.visa_cfg.backend or 'default'} resource='{self.visa_cfg.resource}'"
            )

    def connect_instrument(self):
        if not self.visa_cfg.resource:
            self.log_line("Set the VISA resource first (Configure VISA...).")
            return

        try:
            backend = self.visa_cfg.backend
            self.rm = create_resource_manager(backend)
            self.hp = Hp8756A(self.rm)
            self.hp.connect(self.visa_cfg.resource, timeout_ms=3000)
            self.update_ui_connected(True)
            self.log_line(f"Connected to: {self.visa_cfg.resource}")
            try:
                idn = self.hp.test_id().strip()
                self.log_line(f"ID query: {idn}")
            except Exception as exc:
                self.log_line(f"ID query not available (ok): {exc!r}")
        except Exception as exc:
            self.log_line(f"ERROR connection: {exc!r}")
            if is_visa_library_missing_error(exc):
                self.log_line(visa_library_missing_hint(self.visa_cfg.backend))
            elif is_visa_wrapper_missing_error(exc):
                self.log_line(visa_wrapper_missing_hint(self.visa_cfg.backend or "default"))
            self.disconnect_instrument()

    def disconnect_instrument(self):
        try:
            if self.hp:
                self.hp.close()
            if self.rm:
                try:
                    self.rm.close()
                except Exception:
                    pass
        finally:
            self.hp = None
            self.rm = None
            self.update_ui_connected(False)
            self.log_line("Disconnected.")

    def update_ui_connected(self, connected: bool):
        self.led_conn.set_on(connected)
        self.lbl_status.setText("Connected" if connected else "Disconnected")
        self.btn_connect.setEnabled(not connected)
        self.btn_disconnect.setEnabled(connected)
        self.btn_trace.setEnabled(connected)

    def read_trace(self):
        if not self.hp or not self.hp.is_connected():
            self.log_line("Not connected.")
            return
        try:
            ch1_cfg, ch2_cfg = self._read_channel_plot_params()
            x_idx, meas1, mem1, meas2, mem2 = self.hp.fetch_trace_and_memory_dual()
            x = self._compute_frequency_axis(len(x_idx))
            self.last_x = x
            self.last_meas_ch1 = meas1
            self.last_meas_ch2 = meas2
            self.last_mem_ch1 = mem1
            self.last_mem_ch2 = mem2
            self.last_plot_x = self._compute_plot_x_axis(len(x_idx))
            self._update_plot_from_cached_traces()
            mode_idx_ch1 = self.channel_display_idx.get(1, 0)
            mode_idx_ch2 = self.channel_display_idx.get(2, 0)
            mode_ch1 = self._display_mode_label(mode_idx_ch1)
            mode_ch2 = self._display_mode_label(mode_idx_ch2)
            self.log_line(
                f"Traces updated CH1[{mode_ch1}] CH2[{mode_ch2}]: {len(x)} points per channel."
            )
        except Exception as exc:
            self.log_line(f"ERROR reading trace: {exc!r}")

    def export_csv(self):
        if not self.last_x:
            self.log_line("No trace data to export.")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save CSV", "trace.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            import csv

            with open(path, "w", newline="", encoding="utf-8") as out:
                writer = csv.writer(out)
                writer.writerow(["x", "y_ch1", "y_ch2"])
                for index, xi in enumerate(self.last_x):
                    yi1 = self.last_y_ch1[index] if index < len(self.last_y_ch1) else ""
                    yi2 = self.last_y_ch2[index] if index < len(self.last_y_ch2) else ""
                    writer.writerow([xi, yi1, yi2])
            self.log_line(f"CSV saved: {path}")
        except Exception as exc:
            self.log_line(f"ERROR exporting CSV: {exc!r}")

    def export_png(self):
        if not self.last_x:
            self.log_line("No trace data to export.")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save PNG", "trace.png", "PNG (*.png)")
        if not path:
            return
        try:
            exporter = pg.exporters.ImageExporter(self.plot.plotItem)
            exporter.export(path)
            self.log_line(f"PNG saved: {path}")
        except Exception as exc:
            self.log_line(f"ERROR exporting PNG: {exc!r}")


def main():
    app = QtWidgets.QApplication(sys.argv)
    import pyqtgraph.exporters  # noqa: F401

    win = MainWindow()
    win.resize(1860, 1030)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

