"""
Auto-DAW desktop GUI.

Current focus:
1. Clean Chinese UI with no mojibake
2. DSL 2.1 default help text in editor
3. Fresh timestamped export filenames derived from DSL headers
4. Click lyric to jump editor and seek playback position
5. Multi-stem spectrum preview driven by rendered stem caches
"""

from __future__ import annotations

from datetime import datetime
import html
from pathlib import Path
import re
import sys

import pygame
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from midi_exporter import (
    CHORD_STYLE_MAP,
    DEFAULT_BPM,
    DEFAULT_FRAME_MS,
    INSTRUMENT_MAP,
    SOUNDFONT_PATH,
    STYLE_MAP,
    STEM_NAMES,
    build_stem_fft_cache,
    export_audio_mix,
    export_full_band_midi,
    get_soundfont_display_name,
    import_midi_project,
    import_midi_to_text,
    parse_score_dsl,
    render_stem_wavs,
)


ICON_PATH = Path("assets/app_icon.ico")
ANALYSIS_DIR = Path("analysis_cache")
EXPORTS_DIR = Path("exports")

STEM_LABELS = {
    "melody": "主旋律",
    "harmony": "和声",
    "texture": "副乐器",
    "bass": "贝斯",
    "drums": "鼓组",
    "mix": "总混",
}
STEM_COLORS = {
    "melody": QColor("#7dd3fc"),
    "harmony": QColor("#34d399"),
    "texture": QColor("#fbbf24"),
    "bass": QColor("#f87171"),
    "drums": QColor("#c084fc"),
    "mix": QColor("#f8fafc"),
}

DEFAULT_DSL = """// Auto-DAW DSL 2.1 快速说明
// 1. 头部支持：@key @mode @meter @tempo @style @main @validation
// 2. 默认 @validation=lenient，超拍/缺拍会自动续到下一小节
// 3. 如需严格乐谱校验，请写 @validation=strict
// 4. 章节头写法：# A1 主歌
// 5. | 只是阅读提示，不再是硬边界
// 6. 一音一字：A4:1[十]
// 7. 一音多字：F#5:2[生|死]
// 8. 多音一字：{D5:0.5 E5:0.5}[年]
// 9. 休止符：REST:1
// 10. 注释统一使用 //

@key=D
@mode=major
@meter=4/4
@tempo=76
@style=抒情古风 (Traditional)
@main=长笛
@validation=lenient

# Intro 自由发挥
| REST:4 |
| REST:4 |

# A1 十年生死两茫茫
| A4:1[十] {D5:0.5 E5:0.5}[年] F#5:2[生|死] |
| E5:1[两] D5:1[茫] D5:2[茫] |

# A2 不思量，自难忘
| E5:1[不] F#5:1[思] A5:1[量] B5:1[自] |
| A5:1[难] {F#5:1 E5:1}[忘] REST:1 |
"""


class MultiSpectrumWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(300)
        self._title = "多乐器频谱已激活"
        self._subtitle = "等待生成音频与 stem 分析缓存"
        self._selected_stem = "melody"
        self._frame_bundle = {name: [0.0] * 56 for name in list(STEM_NAMES) + ["mix"]}

    def set_messages(self, title: str, subtitle: str = ""):
        self._title = title
        self._subtitle = subtitle
        self.update()

    def reset(self):
        self._frame_bundle = {name: [0.0] * 56 for name in list(STEM_NAMES) + ["mix"]}
        self._title = "多乐器频谱已激活"
        self._subtitle = "等待生成音频与 stem 分析缓存"
        self.update()

    def set_frame_bundle(self, frame_bundle: dict[str, list[float]], selected_stem: str):
        self._frame_bundle = frame_bundle
        self._selected_stem = selected_stem
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        painter.fillRect(rect, QColor("#07110d"))

        painter.setPen(QPen(QColor("#12382a"), 1))
        for x in range(0, rect.width(), 36):
            painter.drawLine(x, 0, x, rect.height())
        for y in range(0, rect.height(), 36):
            painter.drawLine(0, y, rect.width(), y)

        painter.setPen(QColor("#dcfce7"))
        painter.setFont(QFont("Microsoft YaHei UI", 14, QFont.Weight.Bold))
        painter.drawText(18, 34, self._title)
        painter.setPen(QColor("#86efac"))
        painter.setFont(QFont("Microsoft YaHei UI", 10))
        painter.drawText(18, 60, self._subtitle)

        legend_x = rect.width() - 360
        legend_y = 18
        painter.setFont(QFont("Microsoft YaHei UI", 10))
        for index, stem in enumerate(["melody", "harmony", "texture", "bass", "drums", "mix"]):
            x = legend_x + (index % 3) * 112
            y = legend_y + (index // 3) * 24
            painter.fillRect(x, y + 5, 12, 12, STEM_COLORS[stem])
            painter.setPen(QColor("#e2fbe8"))
            painter.drawText(x + 20, y + 16, STEM_LABELS[stem])

        top_rect = rect.adjusted(18, 86, -18, -(rect.height() // 2) - 12)
        bottom_rect = rect.adjusted(18, rect.height() // 2 + 26, -18, -18)
        self._draw_bar_panel(painter, top_rect)
        self._draw_overlay_panel(painter, bottom_rect)
        painter.end()

    def _draw_bar_panel(self, painter: QPainter, rect):
        painter.setPen(QColor("#a7f3d0"))
        painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
        painter.drawText(rect.left(), rect.top() - 10, f"当前 stem：{STEM_LABELS.get(self._selected_stem, self._selected_stem)}")
        levels = self._frame_bundle.get(self._selected_stem, [])
        if not levels:
            return
        gap = 3
        count = len(levels)
        width = max(3, int((rect.width() - (count + 1) * gap) / max(1, count)))
        baseline = rect.bottom() - 6
        x = rect.left() + gap
        color = STEM_COLORS.get(self._selected_stem, QColor("#7dd3fc"))
        for level in levels:
            ratio = max(0.015, min(1.0, float(level)))
            height = int((rect.height() - 10) * ratio)
            painter.fillRect(x, baseline - height, width, height, color)
            x += width + gap

    def _draw_overlay_panel(self, painter: QPainter, rect):
        painter.setPen(QColor("#a7f3d0"))
        painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
        painter.drawText(rect.left(), rect.top() - 10, "总混叠加频谱")
        for stem in ["melody", "harmony", "texture", "bass", "drums"]:
            pen = QPen(STEM_COLORS[stem], 2 if stem == self._selected_stem else 1)
            painter.setPen(pen)
            self._draw_polyline(painter, rect, self._frame_bundle.get(stem, []))
        painter.setPen(QPen(STEM_COLORS["mix"], 2))
        self._draw_polyline(painter, rect, self._frame_bundle.get("mix", []))

    def _draw_polyline(self, painter: QPainter, rect, levels: list[float]):
        if len(levels) < 2:
            return
        span = len(levels) - 1
        points = []
        for index, level in enumerate(levels):
            x = rect.left() + int(rect.width() * index / span)
            y = rect.bottom() - int((rect.height() - 12) * max(0.0, min(1.0, float(level))))
            points.append((x, y))
        for index in range(1, len(points)):
            painter.drawLine(points[index - 1][0], points[index - 1][1], points[index][0], points[index][1])


class ClickableLabel(QLabel):
    def __init__(self, text: str = "", on_click=None, parent=None):
        super().__init__(text, parent)
        self.on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if callable(self.on_click):
            self.on_click()
        super().mousePressEvent(event)


class AutoDawMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("智能编曲工作站 V3")
        self.resize(1560, 960)
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))

        self.output_base: Path | None = None
        self.output_path: Path | None = None
        self.output_wav_path: Path | None = None
        self.output_mp3_path: Path | None = None
        self.playback_bpm = DEFAULT_BPM
        self.audio_available = True
        self.current_score = None
        self.section_ranges: list[dict] = []
        self.lyric_entries: list[dict] = []
        self.current_section_info: dict | None = None
        self.current_active_lyric: dict | None = None
        self.stem_fft_cache: dict[str, list[list[float]]] = {}
        self.stem_wav_map: dict[str, Path] = {}
        self.last_score_issues = []
        self.last_generated_paths: dict[str, Path] = {}
        self._syncing_splitters = False

        try:
            pygame.mixer.init()
        except pygame.error:
            self.audio_available = False

        self.analyzer_timer = QTimer(self)
        self.analyzer_timer.timeout.connect(self._update_playback_ui)
        self.analyzer_frame_ms = DEFAULT_FRAME_MS

        self._build_ui()
        self._connect_signals()
        self._apply_default_texts()
        self.refresh_score_overview()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        self.import_button = QPushButton("📂 导入外部 MIDI 提取代码谱")
        self.import_button.setMinimumHeight(42)
        root.addWidget(self.import_button)

        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(main_splitter, 1)

        self.left_splitter = QSplitter(Qt.Orientation.Vertical)
        self.right_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.addWidget(self.left_splitter)
        main_splitter.addWidget(self.right_splitter)
        main_splitter.setSizes([920, 620])

        self.editor_card = self._make_card("章节脚本 / 代码谱编辑器")
        editor_layout = self.editor_card.layout()
        self.score_input = QTextEdit()
        self.score_input.setFont(QFont("Consolas", 12))
        self.score_input.setMinimumHeight(420)
        editor_layout.addWidget(self.score_input)
        self.left_splitter.addWidget(self.editor_card)

        self.control_card = self._make_card("编曲控制台")
        control_layout = self.control_card.layout()
        form = QGridLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        control_layout.addLayout(form)

        self.style_combo = QComboBox()
        self.style_combo.addItems(list(STYLE_MAP.keys()))
        self.main_inst_combo = QComboBox()
        self.main_inst_combo.addItems(list(INSTRUMENT_MAP.keys()))
        self.accompaniment_combo = QComboBox()
        self.accompaniment_combo.addItems(["自动跟随曲风"] + list(INSTRUMENT_MAP.keys()))
        self.chord_style_combo = QComboBox()
        self.chord_style_combo.addItems(list(CHORD_STYLE_MAP.keys()))
        self.stem_combo = QComboBox()
        self.stem_combo.addItems([STEM_LABELS[name] for name in ["melody", "harmony", "texture", "bass", "drums", "mix"]])
        self.reverb_slider = QSlider(Qt.Orientation.Horizontal)
        self.reverb_slider.setRange(0, 127)
        self.reverb_slider.setValue(32)

        rows = [
            ("风格包", self.style_combo),
            ("主旋律乐器", self.main_inst_combo),
            ("副乐器", self.accompaniment_combo),
            ("和弦织体", self.chord_style_combo),
            ("频谱查看", self.stem_combo),
            ("混响发送", self.reverb_slider),
        ]
        for row, (label, widget) in enumerate(rows):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(widget, row, 1)

        self.player_status_label = QLabel("播放器待命。点击“生成并试听”将重新生成新的时间戳文件。")
        self.player_status_label.setWordWrap(True)
        self.soundfont_status_label = QLabel()
        self.export_format_label = QLabel("输出格式：MIDI / WAV / FLAC / MP3")
        self.analysis_mode_label = QLabel("分析模式：多 stem 频谱 + 总混")
        for label in [self.player_status_label, self.soundfont_status_label, self.export_format_label, self.analysis_mode_label]:
            control_layout.addWidget(label)

        button_row = QHBoxLayout()
        self.btn_generate = QPushButton("⬇️ 仅导出 MIDI")
        self.btn_export_audio = QPushButton("🎚 导出音频")
        self.btn_play = QPushButton("🎵 生成并试听")
        self.btn_stop = QPushButton("⏹ 停止播放")
        for button in [self.btn_generate, self.btn_export_audio, self.btn_play, self.btn_stop]:
            button.setMinimumHeight(48)
            button_row.addWidget(button)
        control_layout.addLayout(button_row)
        self.left_splitter.addWidget(self.control_card)

        self.spectrum_card = self._make_card("实时频谱分析器")
        spectrum_layout = self.spectrum_card.layout()
        self.spectrum_widget = MultiSpectrumWidget()
        spectrum_layout.addWidget(self.spectrum_widget)
        self.right_splitter.addWidget(self.spectrum_card)

        self.monitor_card = self._make_card("章节 / 歌词联动监视器")
        monitor_layout = self.monitor_card.layout()
        self.current_section_label = QLabel("当前章节：-")
        self.current_section_label.setFont(QFont("Microsoft YaHei UI", 12, QFont.Weight.Bold))
        self.current_lyric_label = ClickableLabel("当前歌词：等待播放", self.jump_to_current_lyric)
        self.current_lyric_label.setWordWrap(True)
        self.current_lyric_label.setStyleSheet("padding: 10px; background: #f8fbff; border-radius: 10px;")
        self.section_list = QListWidget()
        self.section_list.setMinimumHeight(220)
        self.import_summary_label = QLabel("导入摘要：等待导入 MIDI")
        self.import_summary_label.setWordWrap(True)
        self.track_summary_label = QLabel("轨道摘要：等待导入 MIDI")
        self.track_summary_label.setWordWrap(True)
        monitor_layout.addWidget(self.current_section_label)
        monitor_layout.addWidget(self.current_lyric_label)
        monitor_layout.addWidget(self.section_list, 1)
        monitor_layout.addWidget(self.import_summary_label)
        monitor_layout.addWidget(self.track_summary_label)
        self.right_splitter.addWidget(self.monitor_card)

        self.left_splitter.setSizes([500, 360])
        self.right_splitter.setSizes([500, 360])

    def _make_card(self, title: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        frame.setStyleSheet(
            "QFrame#card {background: white; border: 1px solid #dbe7f4; border-radius: 22px;}"
            "QLabel {color: #123456;}"
            "QPushButton {background: #0f766e; color: white; border: none; border-radius: 16px; padding: 10px 16px;}"
            "QPushButton:hover {background: #115e59;}"
            "QComboBox, QTextEdit, QListWidget {border: 1px solid #cdd9ea; border-radius: 12px; padding: 8px;}"
        )
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        title_label = QLabel(title)
        title_label.setFont(QFont("Microsoft YaHei UI", 15, QFont.Weight.Bold))
        layout.addWidget(title_label)
        return frame

    def _connect_signals(self):
        self.import_button.clicked.connect(self.on_import_midi_clicked)
        self.btn_generate.clicked.connect(self.on_generate_clicked)
        self.btn_export_audio.clicked.connect(self.on_export_audio_clicked)
        self.btn_play.clicked.connect(self.on_play_clicked)
        self.btn_stop.clicked.connect(self.on_stop_clicked)
        self.score_input.textChanged.connect(self.refresh_score_overview)
        self.stem_combo.currentIndexChanged.connect(self._update_playback_ui)
        self.section_list.itemClicked.connect(self._jump_to_selected_section)
        self.left_splitter.splitterMoved.connect(self._sync_splitters_from_left)
        self.right_splitter.splitterMoved.connect(self._sync_splitters_from_right)
        self.style_combo.currentTextChanged.connect(self._sync_style_into_editor)
        self.main_inst_combo.currentTextChanged.connect(self._sync_main_into_editor)

    def _apply_default_texts(self):
        self.score_input.setPlainText(DEFAULT_DSL)
        self.soundfont_status_label.setText(f"当前音源：{get_soundfont_display_name(SOUNDFONT_PATH)}")

    def _sync_splitters_from_left(self, pos: int, index: int):
        if self._syncing_splitters:
            return
        self._syncing_splitters = True
        self.right_splitter.setSizes(self.left_splitter.sizes())
        self._syncing_splitters = False

    def _sync_splitters_from_right(self, pos: int, index: int):
        if self._syncing_splitters:
            return
        self._syncing_splitters = True
        self.left_splitter.setSizes(self.right_splitter.sizes())
        self._syncing_splitters = False

    def _sync_header_field(self, key: str, value: str):
        text = self.score_input.toPlainText()
        pattern = re.compile(rf"^@{re.escape(key)}=.*$", re.MULTILINE)
        replacement = f"@{key}={value}"
        if pattern.search(text):
            text = pattern.sub(replacement, text, count=1)
        else:
            lines = text.splitlines()
            insert_at = 0
            while insert_at < len(lines) and lines[insert_at].startswith("@"):
                insert_at += 1
            lines.insert(insert_at, replacement)
            text = "\n".join(lines)
        cursor = self.score_input.textCursor()
        self.score_input.blockSignals(True)
        self.score_input.setPlainText(text)
        self.score_input.setTextCursor(cursor)
        self.score_input.blockSignals(False)
        self.refresh_score_overview()

    def _sync_style_into_editor(self, value: str):
        self._sync_header_field("style", value)

    def _sync_main_into_editor(self, value: str):
        self._sync_header_field("main", value)

    def _slugify_output_part(self, value: str) -> str:
        raw = str(value or "").strip()
        transliteration_map = {
            "流行摇滚": "pop-rock",
            "流行情歌": "pop-ballad",
            "民谣木吉他": "folk-acoustic",
            "电子流行": "electro-pop",
            "抒情古风": "traditional",
            "国风抒情": "chinese-ballad",
            "原声大钢琴": "acoustic-piano",
            "钢琴": "piano",
            "电钢琴": "electric-piano",
            "长笛": "flute",
            "合成器主音": "synth-lead",
            "合成器铺底": "synth-pad",
            "木吉他": "acoustic-guitar",
            "电吉他": "electric-guitar",
            "弦乐合奏": "strings",
            "古筝": "guzheng",
            "竖琴": "harp",
            "大提琴": "cello",
            "电贝斯": "electric-bass",
            "木贝斯": "acoustic-bass",
            "大调": "major",
            "小调": "minor",
        }
        for source, target in transliteration_map.items():
            raw = raw.replace(source, target)
        cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", raw)
        cleaned = re.sub(r"-{2,}", "-", cleaned)
        cleaned = cleaned.strip("._-")
        return cleaned.lower() or "untitled"

    def _derive_output_base(self, score_document) -> Path:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        parts = [
            self._slugify_output_part(score_document.meta.style),
            self._slugify_output_part(score_document.meta.key),
            self._slugify_output_part(score_document.meta.mode),
            self._slugify_output_part(score_document.meta.main),
            timestamp,
        ]
        return EXPORTS_DIR / "_".join(parts)

    def _assign_output_paths(self, score_document):
        self.output_base = self._derive_output_base(score_document)
        self.output_path = self.output_base.with_suffix(".mid")
        self.output_wav_path = self.output_base.with_suffix(".wav")
        self.output_mp3_path = self.output_base.with_suffix(".mp3")

    def _select_export_base(self, default_suffix: str = ".mid") -> bool:
        if not self.output_base:
            return False
        if default_suffix == ".mid":
            selected_path, _ = QFileDialog.getSaveFileName(
                self,
                "选择 MIDI 导出位置",
                str(self.output_path),
                "MIDI Files (*.mid)",
            )
            if not selected_path:
                return False
            selected = Path(selected_path)
            if selected.suffix.lower() != ".mid":
                selected = selected.with_suffix(".mid")
            self.output_base = selected.with_suffix("")
        else:
            selected_path, _ = QFileDialog.getSaveFileName(
                self,
                "选择音频导出基础路径",
                str(self.output_wav_path),
                "WAV Files (*.wav);;All Files (*.*)",
            )
            if not selected_path:
                return False
            selected = Path(selected_path)
            if selected.suffix.lower() == ".wav":
                self.output_base = selected.with_suffix("")
            elif selected.suffix:
                self.output_base = selected.with_suffix("")
            else:
                self.output_base = selected
        self.output_path = self.output_base.with_suffix(".mid")
        self.output_wav_path = self.output_base.with_suffix(".wav")
        self.output_mp3_path = self.output_base.with_suffix(".mp3")
        return True

    def _release_loaded_audio(self):
        if not pygame.mixer.get_init():
            return
        pygame.mixer.music.stop()
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass

    def _collect_generation_params(self) -> dict:
        score_text = self.score_input.toPlainText().strip()
        if not score_text:
            raise ValueError("请输入乐谱 DSL 内容。")
        score_document = parse_score_dsl(score_text)
        self.current_score = score_document
        self.last_score_issues = getattr(score_document, "issues", [])
        self._assign_output_paths(score_document)
        self.playback_bpm = int(float(score_document.meta.tempo or DEFAULT_BPM))
        style = score_document.meta.style or self.style_combo.currentText()
        main_instrument = score_document.meta.main or self.main_inst_combo.currentText()
        accompaniment = self.accompaniment_combo.currentText()
        if accompaniment == "自动跟随曲风":
            accompaniment = None
        return {
            "score_text": score_text,
            "score_document": score_document,
            "style": style,
            "main_instrument": main_instrument,
            "accompaniment_instrument": accompaniment,
            "chord_style": self.chord_style_combo.currentText(),
            "reverb_level": int(self.reverb_slider.value()),
        }

    def _export_current_midi(self, params: dict) -> Path:
        midi_path = export_full_band_midi(
            params["score_text"],
            style=params["style"],
            main_instrument=params["main_instrument"],
            filename=str(self.output_path),
            accompaniment_instrument=params["accompaniment_instrument"],
            chord_style=params["chord_style"],
            reverb_level=params["reverb_level"],
        )
        warnings = [issue for issue in self.last_score_issues if getattr(issue, "severity", "") == "warning"]
        if warnings:
            self.player_status_label.setText(f"已生成新工程：{Path(midi_path).name}。自动处理 {len(warnings)} 条节拍警告。")
        else:
            self.player_status_label.setText(f"已生成新工程：{Path(midi_path).name}")
        return Path(midi_path)

    def _render_analysis_assets(self, midi_path: Path):
        stem_dir = ANALYSIS_DIR / midi_path.stem
        stem_dir.mkdir(parents=True, exist_ok=True)
        self.stem_wav_map = render_stem_wavs(str(midi_path), str(stem_dir))
        self.stem_fft_cache = build_stem_fft_cache(self.stem_wav_map)

    def _safe_error(self, title: str, message: str):
        brief = str(message).strip()
        if "logs/render_errors.log" in brief or "音频渲染失败" in brief:
            brief = "音频渲染失败，请检查音源或外部渲染器配置。系统已记录详细日志。"
        elif "FluidSynth" in brief or "No midi file specified" in brief:
            brief = "外部音频渲染器执行失败。系统已自动尝试安全路径并记录日志。"
        QMessageBox.critical(self, title, brief)

    def _set_action_busy(self, active_button: QPushButton, busy_text: str, status_text: str):
        self._button_restore_state = {
            self.btn_generate: self.btn_generate.text(),
            self.btn_export_audio: self.btn_export_audio.text(),
            self.btn_play: self.btn_play.text(),
        }
        for button in self._button_restore_state:
            button.setEnabled(False)
        active_button.setText(busy_text)
        self.player_status_label.setText(status_text)
        QApplication.processEvents()

    def _restore_action_buttons(self):
        restore_state = getattr(self, "_button_restore_state", None)
        if not restore_state:
            return
        for button, text in restore_state.items():
            button.setText(text)
            button.setEnabled(True)
        self._button_restore_state = None
        QApplication.processEvents()

    def refresh_score_overview(self):
        text = self.score_input.toPlainText().strip()
        self.section_ranges = []
        self.lyric_entries = []
        self.current_section_info = None
        self.current_active_lyric = None
        self.section_list.clear()
        self.current_section_label.setText("当前章节：-")
        self.current_lyric_label.setText("当前歌词：等待播放")
        if not text:
            return
        try:
            score_document = parse_score_dsl(text)
        except Exception:
            return

        self.current_score = score_document
        self.style_combo.blockSignals(True)
        self.main_inst_combo.blockSignals(True)
        style_texts = [self.style_combo.itemText(i) for i in range(self.style_combo.count())]
        inst_texts = [self.main_inst_combo.itemText(i) for i in range(self.main_inst_combo.count())]
        if score_document.meta.style in style_texts:
            self.style_combo.setCurrentText(score_document.meta.style)
        if score_document.meta.main in inst_texts:
            self.main_inst_combo.setCurrentText(score_document.meta.main)
        self.style_combo.blockSignals(False)
        self.main_inst_combo.blockSignals(False)

        timeline_offset = 0.0
        for section_index, section in enumerate(score_document.sections):
            local_start = section.events[0].start_time if section.events else 0.0
            local_end = section.events[-1].end_time if section.events else 0.0
            section_duration = max(0.0, local_end - local_start)
            section_info = {
                "section_index": section_index,
                "label": section.label,
                "title": section.title,
                "header_line": section.header_line,
                "start": timeline_offset,
                "end": timeline_offset + section_duration,
                "bindings": [],
            }
            for binding_index, binding in enumerate(section.lyric_bindings):
                line_numbers = []
                if getattr(binding, "line_number", None):
                    line_numbers.append(binding.line_number)
                event_map = {event.id: event for event in section.events}
                events = [event_map[event_id] for event_id in binding.event_ids if event_id in event_map]
                if events:
                    entry = {
                        "section_index": section_index,
                        "binding_index": binding_index,
                        "tokens": list(binding.tokens),
                        "text": "".join(binding.tokens).strip() or " ",
                        "start": timeline_offset + events[0].start_time,
                        "end": timeline_offset + events[-1].end_time,
                        "line_numbers": line_numbers,
                    }
                    section_info["bindings"].append(entry)
                    self.lyric_entries.append(entry)
            self.section_ranges.append(section_info)
            beats = section_info["end"] - section_info["start"]
            title = f"{section.label} {section.title}".strip()
            self.section_list.addItem(f"{title}    {beats:.2f} 拍")
            timeline_offset += section_duration

        total_beats = sum((section["end"] - section["start"]) for section in self.section_ranges)
        lyric_count = len(self.lyric_entries)
        self.import_summary_label.setText(f"片段总览：{len(self.section_ranges)} 个章节，{total_beats:.2f} 拍，歌词对齐 {lyric_count} 处。")
        if self.section_ranges:
            self.current_section_info = self.section_ranges[0]
            self.current_section_label.setText(
                f"当前章节：{self.current_section_info['label']} {self.current_section_info['title']}".strip()
            )
            if self.current_section_info["bindings"]:
                self.current_lyric_label.setText(self._format_lyric_html(self.current_section_info, None))

    def _format_lyric_html(self, section_info: dict | None, active_lyric: dict | None) -> str:
        if not section_info or not section_info.get("bindings"):
            return "当前歌词：本段暂无歌词"
        spans = []
        active_index = active_lyric["binding_index"] if active_lyric and active_lyric.get("section_index") == section_info["section_index"] else -1
        for index, binding in enumerate(section_info["bindings"]):
            token_text = html.escape(binding["text"])
            if index == active_index:
                spans.append(f"<span style='background:#fde68a;color:#111827;padding:2px 6px;border-radius:8px;'>{token_text}</span>")
            else:
                spans.append(f"<span style='padding:2px 2px;'>{token_text}</span>")
        return "当前歌词：" + " ".join(spans)

    def _update_playback_ui(self):
        if not pygame.mixer.get_init() or not pygame.mixer.music.get_busy():
            self.analyzer_timer.stop()
            return
        position_ms = pygame.mixer.music.get_pos()
        if position_ms < 0:
            return
        beat = (position_ms / 1000.0) * max(1, self.playback_bpm) / 60.0

        section_info = None
        for section in self.section_ranges:
            if section["start"] <= beat < section["end"]:
                section_info = section
                break
        if section_info is None and self.section_ranges:
            section_info = self.section_ranges[-1]
        self.current_section_info = section_info

        active_lyric = None
        if section_info:
            for binding in section_info["bindings"]:
                if binding["start"] <= beat < binding["end"]:
                    active_lyric = binding
                    break
            if active_lyric is None and section_info["bindings"]:
                for binding in reversed(section_info["bindings"]):
                    if beat >= binding["start"]:
                        active_lyric = binding
                        break
        self.current_active_lyric = active_lyric

        if section_info:
            title = f"{section_info['label']} {section_info['title']}".strip()
            self.current_section_label.setText(f"当前章节：{title}")
        else:
            self.current_section_label.setText("当前章节：-")
        self.current_lyric_label.setTextFormat(Qt.TextFormat.RichText)
        self.current_lyric_label.setText(self._format_lyric_html(section_info, active_lyric))

        selected_key = ["melody", "harmony", "texture", "bass", "drums", "mix"][self.stem_combo.currentIndex()]
        frame_index = int(position_ms / max(1, self.analyzer_frame_ms))
        bundle = {}
        for stem in ["melody", "harmony", "texture", "bass", "drums", "mix"]:
            frames = self.stem_fft_cache.get(stem) or []
            if frames:
                bundle[stem] = frames[min(frame_index, len(frames) - 1)]
            else:
                bundle[stem] = [0.0] * 56
        subtitle = f"当前输出：{self.output_wav_path.name if self.output_wav_path else '-'}"
        self.spectrum_widget.set_messages("多乐器频谱已激活", subtitle)
        self.spectrum_widget.set_frame_bundle(bundle, selected_key)

    def _scroll_to_line(self, line_number: int | None):
        if not line_number or line_number < 1:
            return
        block = self.score_input.document().findBlockByLineNumber(line_number - 1)
        if not block.isValid():
            return
        cursor = QTextCursor(block)
        self.score_input.setTextCursor(cursor)
        self.score_input.ensureCursorVisible()
        self.score_input.setFocus()

    def _seek_to_beat(self, beat: float):
        if not self.audio_available or not self.output_wav_path or not self.output_wav_path.exists():
            return
        seconds = max(0.0, beat * 60.0 / max(1, self.playback_bpm))
        self._release_loaded_audio()
        pygame.mixer.music.load(str(self.output_wav_path))
        try:
            pygame.mixer.music.play(start=seconds)
        except Exception:
            pygame.mixer.music.play()
            try:
                pygame.mixer.music.set_pos(seconds)
            except Exception:
                pass
        self.analyzer_timer.start(self.analyzer_frame_ms)
        self.player_status_label.setText(f"已跳转到 {seconds:.2f} 秒并继续播放。")

    def jump_to_current_lyric(self):
        target = self.current_active_lyric
        if target:
            if target.get("line_numbers"):
                self._scroll_to_line(target["line_numbers"][0])
            self._seek_to_beat(target["start"])
            return
        section = self.current_section_info
        if section and section.get("bindings"):
            binding = section["bindings"][0]
            if binding.get("line_numbers"):
                self._scroll_to_line(binding["line_numbers"][0])
            self._seek_to_beat(binding["start"])
            return
        row = self.section_list.currentRow()
        if 0 <= row < len(self.section_ranges):
            section = self.section_ranges[row]
            if section.get("header_line"):
                self._scroll_to_line(section["header_line"])
            self._seek_to_beat(section["start"])
            return
        if self.lyric_entries:
            first = self.lyric_entries[0]
            if first.get("line_numbers"):
                self._scroll_to_line(first["line_numbers"][0])

    def _jump_to_selected_section(self):
        row = self.section_list.currentRow()
        if not (0 <= row < len(self.section_ranges)):
            return
        section = self.section_ranges[row]
        if section.get("header_line"):
            self._scroll_to_line(section["header_line"])
        self._seek_to_beat(section["start"])

    def _format_import_summary(self, project_data: dict) -> tuple[str, str]:
        summary = project_data.get("multi_track_summary") or "已完成 MIDI 分析。"
        track_lines = []
        for track in project_data.get("track_summaries", [])[:6]:
            track_lines.append(
                f"轨 {track['track_index']} | 音符 {track['notes_count']} | 通道 {track['channels']} | Program {track['programs']} | 音域 {track['range_text']}"
            )
        return summary, "\n".join(track_lines) if track_lines else "轨道摘要：未找到可分析轨道。"

    def on_import_midi_clicked(self):
        filepath, _ = QFileDialog.getOpenFileName(self, "选择 MIDI 文件", "", "MIDI Files (*.mid *.midi)")
        if not filepath:
            return
        try:
            project_data = import_midi_project(filepath)
            score_text = project_data["melody_code_text"]
            summary, track_text = self._format_import_summary(project_data)
        except Exception:
            score_text = import_midi_to_text(filepath)
            summary = "已导入 MIDI，并回填为可编辑 DSL。"
            track_text = "轨道摘要：当前后端摘要不可用，已回退到旋律提取模式。"
        self.score_input.setPlainText(score_text)
        self.import_summary_label.setText(summary)
        self.track_summary_label.setText(track_text)
        QMessageBox.information(self, "导入成功", "提取成功！已将旋律转化为可编辑代码谱。")

    def on_generate_clicked(self):
        self._set_action_busy(self.btn_generate, "生成中...", "正在生成 MIDI，请稍候...")
        try:
            params = self._collect_generation_params()
            if not self._select_export_base(".mid"):
                self.player_status_label.setText("已取消 MIDI 导出。")
                return
            midi_path = self._export_current_midi(params)
            QMessageBox.information(self, "导出成功", f"MIDI 已导出：\n{midi_path}")
        except Exception as exc:
            self._safe_error("导出失败", str(exc))
        finally:
            self._restore_action_buttons()

    def on_export_audio_clicked(self):
        self._set_action_busy(self.btn_export_audio, "导出中...", "正在导出音频，请稍候...")
        try:
            params = self._collect_generation_params()
            if not self._select_export_base(".wav"):
                self.player_status_label.setText("已取消音频导出。")
                return
            midi_path = self._export_current_midi(params)
            self._release_loaded_audio()
            audio_paths = export_audio_mix(str(midi_path), str(self.output_base), formats=("wav", "flac", "mp3"))
            self.last_generated_paths = audio_paths
            self.output_wav_path = audio_paths.get("wav", self.output_wav_path)
            self.output_mp3_path = audio_paths.get("mp3", self.output_mp3_path)
            self.player_status_label.setText(f"音频已导出：{', '.join(path.name for path in audio_paths.values())}")
            QMessageBox.information(self, "导出成功", "已导出 WAV / FLAC / MP3。")
        except Exception as exc:
            self.player_status_label.setText("MIDI 已生成，但音频导出失败。系统已记录日志，请检查渲染环境。")
            self._safe_error("音频导出失败", str(exc))
        finally:
            self._restore_action_buttons()

    def on_play_clicked(self):
        self._set_action_busy(self.btn_play, "生成中...", "正在生成并准备试听，请稍候...")
        try:
            if not self.audio_available:
                raise RuntimeError("当前环境无法初始化 pygame 音频引擎。")
            params = self._collect_generation_params()
            self._release_loaded_audio()
            midi_path = self._export_current_midi(params)
            audio_paths = export_audio_mix(str(midi_path), str(self.output_base), formats=("wav", "flac", "mp3"))
            self.last_generated_paths = audio_paths
            self.output_wav_path = audio_paths["wav"]
            self.output_mp3_path = audio_paths.get("mp3")
            self._render_analysis_assets(midi_path)
            pygame.mixer.music.load(str(self.output_wav_path))
            pygame.mixer.music.play()
            self.analyzer_timer.start(self.analyzer_frame_ms)
            self.player_status_label.setText(f"正在试听：{self.output_wav_path.name}")
            self._update_playback_ui()
        except Exception as exc:
            self.player_status_label.setText("试听失败，系统已自动尝试安全路径重试。详细原因已写入日志。")
            self._safe_error("试听失败", str(exc))
        finally:
            self._restore_action_buttons()

    def on_stop_clicked(self):
        self._release_loaded_audio()
        self.analyzer_timer.stop()
        self.player_status_label.setText("已停止播放。")

    def closeEvent(self, event):
        self._release_loaded_audio()
        if pygame.mixer.get_init():
            pygame.mixer.quit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    window = AutoDawMainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
