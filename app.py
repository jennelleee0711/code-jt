"""Qt desktop interface for MIDI Music Analyzer."""

import logging
import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from analyzer import (
    analyze_midi,
    estimate_key_mode_with_selected_chords,
    recommend_progression,
    write_playback_wav,
    write_selected_chords_musicxml,
    write_selected_chords_midi,
)


LOGGER = logging.getLogger(__name__)
LOG_PATH = Path(__file__).with_name("midi_analyzer.log")
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

PAGE_SIZE = 50
CHORD_PATTERNS = (
    "Sustain whole measure",
    "Opening half only",
    "Short opening hit",
    "Two evenly spaced hits",
)


class AnalysisWorker(QThread):
    progress = Signal(str)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, file_path):
        super().__init__()
        self.file_path = file_path

    def run(self):
        try:
            result = analyze_midi(self.file_path, progress_callback=self.progress.emit)
        except Exception as error:
            LOGGER.exception("Analysis failed for %s", self.file_path)
            self.failed.emit(str(error))
        else:
            self.completed.emit(result)


class AudioPreparationWorker(QThread):
    def __init__(
        self,
        file_path,
        generation,
        playback_events,
        suggestions,
        selected_options,
        add_chords,
        enabled_measures,
        chord_patterns,
        metronome_events,
        tempo_scale,
        include_click,
    ):
        super().__init__()
        self.file_path = file_path
        self.generation = generation
        self.playback_events = playback_events
        self.suggestions = suggestions
        self.selected_options = selected_options
        self.add_chords = add_chords
        self.enabled_measures = enabled_measures
        self.chord_patterns = chord_patterns
        self.metronome_events = metronome_events
        self.tempo_scale = tempo_scale
        self.include_click = include_click
        self.output_path = None
        self.error = None

    def run(self):
        temporary_path = None
        started_at = time.monotonic()
        try:
            file_descriptor, temporary_path = tempfile.mkstemp(
                prefix="midi-analyzer-", suffix=".wav"
            )
            os.close(file_descriptor)
            write_playback_wav(
                self.playback_events,
                self.suggestions,
                self.selected_options,
                temporary_path,
                include_chords=self.add_chords,
                enabled_measures=self.enabled_measures,
                chord_patterns=self.chord_patterns,
                tempo_scale=self.tempo_scale,
                metronome_events=self.metronome_events,
                include_click=self.include_click,
            )
            if self.isInterruptionRequested():
                self.remove_temporary_file(temporary_path)
                return
            self.output_path = temporary_path
            LOGGER.info(
                "Prepared playback audio in %.3f seconds",
                time.monotonic() - started_at,
            )
        except Exception as error:
            LOGGER.exception("Audio preparation failed for %s", self.file_path)
            self.error = str(error)
            self.remove_temporary_file(temporary_path)

    @staticmethod
    def remove_temporary_file(path):
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                LOGGER.exception("Could not remove temporary MIDI file %s", path)


class MidiAnalyzerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MIDI Music Analyzer")
        self.resize(1000, 700)
        self.file_path = None
        self.worker = None
        self.playback_active = False
        self.playback_started_at = None
        self.playback_duration = 0.0
        self.source_playback_duration = 0.0
        self.playback_events = []
        self.metronome_events = []
        self.base_tempo = 120.0
        self.playback_tempo = 120
        self.playback_click_enabled = False
        self.audio_render_worker = None
        self.audio_render_generation = 0
        self.audio_render_pending = False
        self.playback_temp_path = None
        self.playback_has_chords = True
        self.playback_output_device = "System default"
        self.audio_output_initialized = False
        self.suggestion_items = []
        self.chord_items = []
        self.key_info = None
        self.analysis_overview = ""
        self.selected_chords = {}
        self.chord_enabled = {}
        self.chord_patterns = {}
        self.suggestion_page = 0
        self.chord_page = 0

        self._build_ui()
        self._set_style()

        self.playback_timer = QTimer(self)
        self.playback_timer.setInterval(100)
        self.playback_timer.timeout.connect(self._update_playback_position)

    def _build_ui(self):
        central = QWidget(self)
        layout = QVBoxLayout(central)
        toolbar = QHBoxLayout()

        self.choose_button = QPushButton("Choose MIDI file...")
        self.choose_button.clicked.connect(self.choose_file)
        toolbar.addWidget(self.choose_button)

        self.file_label = QLabel("No file selected")
        self.file_label.setMinimumWidth(140)
        toolbar.addWidget(self.file_label, 1)

        self.analyze_button = QPushButton("Analyze")
        self.analyze_button.setEnabled(False)
        self.analyze_button.clicked.connect(self.start_analysis)
        toolbar.addWidget(self.analyze_button)

        self.play_button = QPushButton("Play melody")
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self.start_playback)
        toolbar.addWidget(self.play_button)

        self.add_chords_checkbox = QCheckBox("Add selected chords")
        self.add_chords_checkbox.setChecked(True)
        self.add_chords_checkbox.toggled.connect(self._set_add_chords)
        toolbar.addWidget(self.add_chords_checkbox)

        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_playback)
        toolbar.addWidget(self.stop_button)
        layout.addLayout(toolbar)

        playback_options = QHBoxLayout()
        playback_options.addWidget(QLabel("Playback tempo:"))
        self.tempo_spin = QSpinBox()
        self.tempo_spin.setRange(20, 300)
        self.tempo_spin.setValue(120)
        self.tempo_spin.setSuffix(" BPM")
        self.tempo_spin.setEnabled(False)
        self.tempo_spin.valueChanged.connect(self._set_playback_tempo)
        playback_options.addWidget(self.tempo_spin)
        self.metronome_checkbox = QCheckBox("Metronome click")
        self.metronome_checkbox.toggled.connect(self._set_metronome_enabled)
        self.metronome_checkbox.setEnabled(False)
        playback_options.addWidget(self.metronome_checkbox)
        playback_options.addStretch(1)
        layout.addLayout(playback_options)

        self.status = QLabel("Choose a .mid or .midi file to begin.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        self.overview = self._make_text_view()
        self.tabs.addTab(self.overview, "Overview")

        self.notes = self._make_text_view()
        self.tabs.addTab(self.notes, "Notes used")

        self.suggestion_tab = QWidget()
        suggestion_layout = QVBoxLayout(self.suggestion_tab)
        self.current_suggestion = QLabel(
            "Analyze a melody to see chord suggestions."
        )
        self.current_suggestion.setWordWrap(True)
        suggestion_layout.addWidget(self.current_suggestion)
        self.harmony_estimate = QLabel(
            "The key/mode estimate will include your selected chords."
        )
        self.harmony_estimate.setWordWrap(True)
        suggestion_layout.addWidget(self.harmony_estimate)
        self.suggestion_table = self._make_table(
            ("Measure", "Starts at", "Play chord", "Choose chord", "Pattern", "Fit")
        )
        suggestion_layout.addWidget(self.suggestion_table, 1)
        self.theory_pick_button = QPushButton("Choose a theory-based progression")
        self.theory_pick_button.clicked.connect(self._use_theory_pick)
        suggestion_layout.addWidget(self.theory_pick_button)
        self.theory_advice = QLabel(
            "Analyze a melody to see progression advice."
        )
        self.theory_advice.setWordWrap(True)
        suggestion_layout.addWidget(self.theory_advice)
        export_controls = QHBoxLayout()
        export_controls.addWidget(QLabel("Export as:"))
        self.export_mode = QComboBox()
        self.export_mode.addItem(
            "MIDI — melody + selected chords", "midi_with_melody"
        )
        self.export_mode.addItem("MIDI — selected chords only", "midi_chords_only")
        self.export_mode.addItem(
            "MIDI + WAV — melody + selected chords", "both_with_melody"
        )
        self.export_mode.addItem(
            "MIDI + WAV — selected chords only", "both_chords_only"
        )
        self.export_mode.addItem(
            "Music sheet — melody + selected chords (MusicXML)", "musicxml"
        )
        export_controls.addWidget(self.export_mode)
        self.export_button = QPushButton("Save...")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export_output)
        export_controls.addWidget(self.export_button)
        suggestion_layout.addLayout(export_controls)
        (
            self.suggestion_previous_button,
            self.suggestion_page_label,
            self.suggestion_next_button,
        ) = self._make_pagination_controls(
            suggestion_layout,
            self._previous_suggestion_page,
            self._next_suggestion_page,
        )
        self.tabs.addTab(self.suggestion_tab, "Chord suggestions")

        self.chord_tab = QWidget()
        chord_layout = QVBoxLayout(self.chord_tab)
        self.chord_table = self._make_table(
            ("Time", "Chord", "Duration", "Notes sounding")
        )
        chord_layout.addWidget(self.chord_table, 1)
        (
            self.chord_previous_button,
            self.chord_page_label,
            self.chord_next_button,
        ) = self._make_pagination_controls(
            chord_layout,
            self._previous_chord_page,
            self._next_chord_page,
        )
        self.tabs.addTab(self.chord_tab, "Chords")
        self.setCentralWidget(central)

    @staticmethod
    def _make_text_view():
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        return view

    @staticmethod
    def _make_table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    @staticmethod
    def _make_pagination_controls(parent_layout, previous, next_page):
        controls = QHBoxLayout()
        previous_button = QPushButton("Previous")
        previous_button.clicked.connect(previous)
        controls.addWidget(previous_button)
        page_label = QLabel("No results")
        page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        controls.addWidget(page_label, 1)
        next_button = QPushButton("Next")
        next_button.clicked.connect(next_page)
        controls.addWidget(next_button)
        parent_layout.addLayout(controls)
        return previous_button, page_label, next_button

    def _set_style(self):
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #f4f6f8; color: #17212b; }
            QPushButton {
                background: #dbeafe; color: #12345a; border: 1px solid #9bb9dc;
                border-radius: 4px; padding: 8px 12px; font-size: 13px;
            }
            QPushButton:hover { background: #bfdbfe; }
            QPushButton:disabled { background: #e5e7eb; color: #6b7280; }
            QTabWidget::pane { background: white; border: 1px solid #cbd5e1; }
            QTabBar::tab {
                background: #e2e8f0; color: #263445; padding: 9px 14px;
            }
            QTabBar::tab:selected { background: white; color: #12345a; }
            QPlainTextEdit, QTableWidget {
                background: white; color: #17212b; selection-background-color: #bfdbfe;
                border: 1px solid #cbd5e1; font-size: 13px;
            }
            QHeaderView::section {
                background: #e2e8f0; color: #17212b; padding: 6px;
                border: 1px solid #cbd5e1; font-weight: bold;
            }
            """
        )

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a MIDI file",
            "",
            "MIDI files (*.mid *.midi);;All files (*)",
        )
        if not path:
            return
        if self.playback_active:
            self.stop_playback()
        self.audio_render_generation += 1
        self.audio_render_pending = False
        self._remove_playback_file()
        self.file_path = path
        self.export_button.setEnabled(False)
        self.suggestion_items = []
        self.chord_items = []
        self.selected_chords = {}
        self.chord_enabled = {}
        self.chord_patterns = {}
        self.key_info = None
        self.playback_duration = 0.0
        self.source_playback_duration = 0.0
        self.playback_events = []
        self.metronome_events = []
        self.tempo_spin.setEnabled(False)
        self.metronome_checkbox.setEnabled(False)
        self.metronome_checkbox.setChecked(False)
        self.file_label.setText(Path(path).name)
        self.analyze_button.setEnabled(True)
        self.play_button.setEnabled(False)
        self.current_suggestion.setText("Analyze the melody to suggest chords.")
        self._show_suggestion_page(0)
        self._show_chord_page(0)
        self.status.setText("Ready to analyze.")

    def start_analysis(self):
        if not self.file_path or (self.worker is not None and self.worker.isRunning()):
            return
        if self.playback_active:
            self.stop_playback()
        self.choose_button.setEnabled(False)
        self.analyze_button.setEnabled(False)
        self.play_button.setEnabled(False)
        self.status.setText("Starting analysis…")
        LOGGER.info("Starting analysis for %s", self.file_path)
        self.worker = AnalysisWorker(self.file_path)
        self.worker.progress.connect(self.status.setText)
        self.worker.completed.connect(self._show_results)
        self.worker.failed.connect(self._show_error)
        self.worker.start()

    def _show_error(self, message):
        self.choose_button.setEnabled(True)
        self.analyze_button.setEnabled(True)
        self.status.setText(f"Analysis failed. Details saved to {LOG_PATH.name}.")
        QMessageBox.critical(
            self,
            "MIDI analysis error",
            f"Could not analyze this MIDI file.\n\n{message}\n\n"
            f"Details were written to:\n{LOG_PATH}",
        )

    def _show_results(self, result):
        best, *alternatives = result["keys"]
        alternatives_text = "\n".join(
            f"  {index}. {item['root_name']} {item['mode']} "
            f"(match score {item['score']:.3f})"
            for index, item in enumerate(alternatives[:4], start=2)
        )
        close = bool(alternatives) and best["score"] - alternatives[0]["score"] < 0.08
        self.overview.setPlainText(
            f"Most likely key and mode\n"
            f"{best['root_name']} {best['mode']}\n"
            f"Scale: {', '.join(best['scale'])}\n"
            f"Match score: {best['score']:.3f}\n\n"
            f"Other possible keys and modes\n{alternatives_text or 'None'}\n\n"
            f"Interpretation: {'The top results are close, so the key/mode is ambiguous.' if close else 'The top result scored higher than the alternatives, but this is an estimate.'}\n\n"
            f"Pitch classes used: {', '.join(result['pitch_classes'])}\n"
            f"Chord events found: {len(result['chords'])}\n\n"
            "Chord suggestions use the estimated scale and the melody notes in "
            "each measure. They are possibilities, not a uniquely correct answer."
        )
        self.notes.setPlainText(
            f"Distinct note pitches found: {len(result['notes'])}\n\n"
            "Note\tOccurrences\n"
            + "\n".join(
                f"{item['name']}\t{item['count']}"
                for item in result["notes"]
            )
        )

        self.suggestion_items = result["chord_suggestions"]
        self.chord_items = result["chords"]
        self.key_info = best
        self.selected_chords = {
            item["measure"]: 0 for item in self.suggestion_items
        }
        self.chord_enabled = {
            item["measure"]: True for item in self.suggestion_items
        }
        self.chord_patterns = {
            item["measure"]: CHORD_PATTERNS[0]
            for item in self.suggestion_items
        }
        self.playback_duration = result["playback_duration"]
        self.source_playback_duration = result["playback_duration"]
        self.playback_events = result["playback_events"]
        self.metronome_events = result["metronome_events"]
        self.base_tempo = result["base_tempo"]
        self.tempo_spin.blockSignals(True)
        self.tempo_spin.setValue(round(self.base_tempo))
        self.tempo_spin.blockSignals(False)
        self.playback_tempo = self.tempo_spin.value()
        self.playback_duration = (
            self.source_playback_duration / self._tempo_scale()
        )
        self.tempo_spin.setEnabled(True)
        self.metronome_checkbox.setEnabled(True)
        self.analysis_overview = self.overview.toPlainText()
        self._show_suggestion_page(0)
        self._show_chord_page(0)
        self._update_harmony_estimate()
        self._update_theory_advice()
        self.export_button.setEnabled(bool(self.suggestion_items))
        self.choose_button.setEnabled(True)
        self.analyze_button.setEnabled(True)
        self.play_button.setEnabled(False)
        self.status.setText(
            f"Analysis complete: {len(self.suggestion_items)} measures. "
            "Preparing playback audio…"
        )
        self.tabs.setCurrentWidget(self.suggestion_tab)
        self._schedule_audio_render()

    def _show_suggestion_page(self, page):
        page_count = (len(self.suggestion_items) + PAGE_SIZE - 1) // PAGE_SIZE
        self.suggestion_page = min(max(page, 0), max(page_count - 1, 0))
        start = self.suggestion_page * PAGE_SIZE
        items = self.suggestion_items[start:start + PAGE_SIZE]
        self.suggestion_table.setRowCount(len(items))

        for row, item in enumerate(items):
            options = item["options"]
            selected_index = self.selected_chords.get(item["measure"], 0)
            combo = QComboBox()
            for option in options:
                combo.addItem(
                    f"{option['name']} ({option['numeral']})",
                    option["fit"],
                )
            if options:
                combo.setCurrentIndex(
                    min(max(selected_index, 0), len(options) - 1)
                )
            play_chord = QCheckBox()
            play_chord.setChecked(
                self.chord_enabled.get(item["measure"], True)
            )
            play_chord.toggled.connect(
                lambda enabled, measure=item["measure"]: self._set_chord_enabled(
                    measure, enabled
                )
            )
            pattern_combo = QComboBox()
            pattern_combo.addItems(CHORD_PATTERNS)
            pattern = self.chord_patterns.get(
                item["measure"], CHORD_PATTERNS[0]
            )
            pattern_combo.setCurrentText(pattern)
            pattern_combo.currentTextChanged.connect(
                lambda value, measure=item["measure"]: self._set_chord_pattern(
                    measure, value
                )
            )
            combo.currentIndexChanged.connect(
                lambda index, measure=item["measure"]: self._select_chord(
                    measure, index
                )
            )
            self.suggestion_table.setItem(
                row, 0, QTableWidgetItem(str(item["measure"]))
            )
            self.suggestion_table.setItem(
                row, 1, QTableWidgetItem(f"{item['start_seconds']:.2f} s")
            )
            self.suggestion_table.setCellWidget(row, 2, play_chord)
            self.suggestion_table.setCellWidget(row, 3, combo)
            self.suggestion_table.setCellWidget(row, 4, pattern_combo)
            self.suggestion_table.setItem(
                row,
                5,
                QTableWidgetItem(
                    f"{options[selected_index]['fit']:.0%}" if options else "—"
                ),
            )

        self.suggestion_page_label.setText(
            f"Measures {start + 1}-{start + len(items)} of {len(self.suggestion_items)}"
            if items
            else "No suggestions"
        )
        self.suggestion_previous_button.setEnabled(self.suggestion_page > 0)
        self.suggestion_next_button.setEnabled(self.suggestion_page + 1 < page_count)
        self.theory_pick_button.setEnabled(bool(self.suggestion_items))

    def _select_chord(self, measure, option_index):
        if self.playback_active:
            self.stop_playback()
        self.selected_chords[measure] = option_index
        row = next(
            (
                row
                for row in range(self.suggestion_table.rowCount())
                if self.suggestion_table.item(row, 0).text() == str(measure)
            ),
            None,
        )
        if row is not None:
            item = next(
                suggestion
                for suggestion in self.suggestion_items
                if suggestion["measure"] == measure
            )
            self.suggestion_table.item(row, 5).setText(
                f"{item['options'][option_index]['fit']:.0%}"
            )
        self._update_harmony_estimate()
        self._update_theory_advice()
        self._schedule_audio_render()

    def _set_chord_enabled(self, measure, enabled):
        if self.playback_active:
            self.stop_playback()
        self.chord_enabled[measure] = enabled
        self._update_harmony_estimate()
        self._update_theory_advice()
        self._schedule_audio_render()

    def _set_chord_pattern(self, measure, pattern):
        if self.playback_active:
            self.stop_playback()
        self.chord_patterns[measure] = pattern
        self._update_harmony_estimate()
        self._update_theory_advice()
        self._schedule_audio_render()

    def _set_add_chords(self, enabled):
        self.playback_has_chords = enabled
        if self.playback_active:
            self.stop_playback()
        self._schedule_audio_render()

    def _tempo_scale(self):
        return self.playback_tempo / self.base_tempo

    def _set_playback_tempo(self, tempo_bpm):
        self.playback_tempo = tempo_bpm
        if self.playback_active:
            self.stop_playback()
        self.playback_duration = (
            self.source_playback_duration / self._tempo_scale()
        )
        self._schedule_audio_render()

    def _set_metronome_enabled(self, enabled):
        self.playback_click_enabled = enabled
        if self.playback_active:
            self.stop_playback()
        self._schedule_audio_render()

    def _use_theory_pick(self):
        if not self.suggestion_items or self.key_info is None:
            return
        recommendations = recommend_progression(
            self.suggestion_items, self.key_info
        )
        if len(recommendations) != len(self.suggestion_items):
            return
        self.selected_chords = {
            item["measure"]: recommendations[index]
            for index, item in enumerate(self.suggestion_items)
        }
        self._show_suggestion_page(self.suggestion_page)
        self._update_harmony_estimate()
        self._update_theory_advice()
        self._schedule_audio_render()

    def _update_harmony_estimate(self):
        if not self.playback_events:
            return
        selected_options = {
            item["measure"]: self.selected_chords.get(item["measure"], 0)
            for item in self.suggestion_items
        }
        candidates = estimate_key_mode_with_selected_chords(
            self.playback_events,
            self.suggestion_items,
            selected_options,
            self.chord_enabled,
            self.chord_patterns,
        )
        self.key_info = candidates[0]
        alternatives = ", ".join(
            f"{item['root_name']} {item['mode']}"
            for item in candidates[1:4]
        )
        self.harmony_estimate.setText(
            f"Melody + enabled selected chords: {self.key_info['root_name']} "
            f"{self.key_info['mode']} — {', '.join(self.key_info['scale'])}. "
            f"Other possibilities: {alternatives or 'none'}."
        )
        self.overview.setPlainText(
            f"With selected chords: {self.key_info['root_name']} "
            f"{self.key_info['mode']}\n"
            f"Scale: {', '.join(self.key_info['scale'])}\n\n"
            f"{self.analysis_overview}"
        )

    def _export_output(self):
        if not self.file_path or not self.suggestion_items:
            return
        export_format = self.export_mode.currentData()
        is_musicxml = export_format == "musicxml"
        is_pair = export_format.startswith("both_")
        include_melody = export_format.endswith("with_melody")
        export_suffix = {
            "midi_with_melody": "_with_chords",
            "midi_chords_only": "_chords_only",
            "both_with_melody": "_with_chords",
            "both_chords_only": "_chords_only",
            "musicxml": "_sheet",
        }[export_format]
        extension = ".musicxml" if is_musicxml else ".mid"
        file_filter = (
            "MusicXML files (*.musicxml *.xml)"
            if is_musicxml
            else "MIDI files (*.mid *.midi)"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            (
                "Export music sheet"
                if is_musicxml
                else "Export MIDI + WAV" if is_pair else "Export MIDI"
            ),
            str(Path(self.file_path).with_name(
                f"{Path(self.file_path).stem}{export_suffix}{extension}"
            )),
            file_filter,
        )
        if not path:
            return
        accepted_extensions = (
            (".musicxml", ".xml") if is_musicxml else (".mid", ".midi")
        )
        if is_pair and Path(path).suffix.lower() == ".wav":
            path = str(Path(path).with_suffix(".mid"))
        if Path(path).suffix.lower() not in accepted_extensions:
            path += extension
        selected_options = {
            item["measure"]: self.selected_chords.get(item["measure"], 0)
            for item in self.suggestion_items
        }
        tempo_scale = self._tempo_scale()
        include_click = self.metronome_checkbox.isChecked()
        exported_paths = []
        wav_path = str(Path(path).with_suffix(".wav")) if is_pair else None
        if wav_path and Path(wav_path).exists():
            overwrite = QMessageBox.question(
                self,
                "Replace existing WAV?",
                f"This file already exists:\n{wav_path}\n\nReplace it?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if overwrite != QMessageBox.StandardButton.Yes:
                return
        try:
            if is_musicxml:
                write_selected_chords_musicxml(
                    self.file_path,
                    self.suggestion_items,
                    selected_options,
                    dict(self.chord_enabled),
                    dict(self.chord_patterns),
                    path,
                    tempo_scale=tempo_scale,
                )
            else:
                write_selected_chords_midi(
                    self.file_path,
                    self.suggestion_items,
                    selected_options,
                    dict(self.chord_enabled),
                    dict(self.chord_patterns),
                    path,
                    include_melody=include_melody,
                    tempo_scale=tempo_scale,
                    metronome_events=self.metronome_events,
                    include_click=include_click,
                )
                exported_paths.append(path)
                if is_pair:
                    write_playback_wav(
                        self.playback_events if include_melody else [],
                        self.suggestion_items,
                        selected_options,
                        wav_path,
                        include_chords=True,
                        enabled_measures=dict(self.chord_enabled),
                        chord_patterns=dict(self.chord_patterns),
                        sample_rate=44100,
                        tempo_scale=tempo_scale,
                        metronome_events=self.metronome_events,
                        include_click=include_click,
                    )
                    exported_paths.append(wav_path)
        except Exception as error:
            LOGGER.exception("Score export failed for %s", self.file_path)
            self.status.setText("Export failed. See midi_analyzer.log.")
            partial_files = (
                "\n\nAlready exported:\n" + "\n".join(exported_paths)
                if exported_paths
                else ""
            )
            QMessageBox.critical(
                self,
                "Export error",
                f"Could not export this file.\n\n{error}\n\n"
                f"{partial_files}"
                f"Details were written to:\n{LOG_PATH}",
            )
            return
        file_type = (
            "Music sheet"
            if is_musicxml
            else "MIDI and WAV" if is_pair else "MIDI"
        )
        result_paths = [path] if is_musicxml else exported_paths
        self.status.setText(f"{file_type} exported.")
        QMessageBox.information(
            self,
            f"{file_type} exported",
            "Saved file(s):\n" + "\n".join(result_paths),
        )

    def _update_theory_advice(self):
        if not self.suggestion_items or self.key_info is None:
            self.theory_advice.setText(
                "Analyze a melody to see progression advice."
            )
            return

        selected = [
            item["options"][self.selected_chords.get(item["measure"], 0)]
            for item in self.suggestion_items
            if item["options"]
        ]
        if not selected:
            self.theory_advice.setText("No chord options are available.")
            return

        average_fit = sum(option["fit"] for option in selected) / len(selected)
        tonic = self.key_info["root_name"]
        ends_on_tonic = selected[-1]["name"].startswith(tonic + " ")
        common_tones = sum(
            len(set(left["notes"]) & set(right["notes"]))
            for left, right in zip(selected, selected[1:])
        )
        advice = [
            f"Selected progression average melody fit: {average_fit:.0%}.",
            (
                f"It ends on {tonic}, the estimated tonic, which gives a sense "
                "of resolution."
                if ends_on_tonic
                else f"It ends away from {tonic}; ending on the tonic can sound more settled."
            ),
        ]

        degrees = [
            option["numeral"].rstrip("°+").upper()
            for option in selected
        ]
        if self.key_info["mode"] == "Ionian (major)":
            if any(
                previous == "V" and current == "I"
                for previous, current in zip(degrees, degrees[1:])
            ):
                advice.append("A V–I motion gives a strong conventional major-key cadence.")
            else:
                advice.append(
                    "For a stronger conventional major-key cadence, try placing "
                    "V before a final I."
                )
        elif self.key_info["mode"] == "Aeolian (natural minor)":
            if any(
                previous in ("V", "VII") and current == "I"
                for previous, current in zip(degrees, degrees[1:])
            ):
                advice.append("The move into i supports a natural-minor resolution.")
            else:
                advice.append(
                    "In natural minor, a move from v or VII to i can help the "
                    "progression settle."
                )
        else:
            advice.append(
                "In modal music, returning to the tonic and keeping voice "
                "leading smooth are often more useful than major/minor cadence rules."
            )
        if len(selected) > 1:
            advice.append(
                f"Adjacent chords share {common_tones} chord-tone occurrences; "
                "shared tones can make transitions smoother."
            )
        advice.append(
            "Use the theory-pick button to balance melody fit, shared tones, "
            "tonic resolution, and conventional cadences. These are guidelines, "
            "not rules."
        )
        self.theory_advice.setText(" ".join(advice))

    def _previous_suggestion_page(self):
        self._show_suggestion_page(self.suggestion_page - 1)

    def _next_suggestion_page(self):
        self._show_suggestion_page(self.suggestion_page + 1)

    def _show_chord_page(self, page):
        page_count = (len(self.chord_items) + PAGE_SIZE - 1) // PAGE_SIZE
        self.chord_page = min(max(page, 0), max(page_count - 1, 0))
        start = self.chord_page * PAGE_SIZE
        items = self.chord_items[start:start + PAGE_SIZE]
        self.chord_table.setRowCount(len(items))

        for row, item in enumerate(items):
            values = (
                f"{item['seconds']:.2f} s",
                item["name"],
                f"{item['duration']:.2f} s",
                ", ".join(item["notes"]),
            )
            for column, value in enumerate(values):
                self.chord_table.setItem(row, column, QTableWidgetItem(value))

        self.chord_page_label.setText(
            f"Chords {start + 1}-{start + len(items)} of {len(self.chord_items)}"
            if items
            else "No chords detected"
        )
        self.chord_previous_button.setEnabled(self.chord_page > 0)
        self.chord_next_button.setEnabled(self.chord_page + 1 < page_count)

    def _previous_chord_page(self):
        self._show_chord_page(self.chord_page - 1)

    def _next_chord_page(self):
        self._show_chord_page(self.chord_page + 1)

    def _schedule_audio_render(self):
        if not self.file_path or not self.suggestion_items or not self.playback_events:
            return

        self.audio_render_generation += 1
        if self.audio_render_worker is not None:
            self.audio_render_pending = True
            self.play_button.setEnabled(False)
            self.status.setText("Updating playback audio…")
            return
        self._start_audio_render()

    def _start_audio_render(self):
        selected_options = {
            item["measure"]: self.selected_chords.get(item["measure"], 0)
            for item in self.suggestion_items
        }
        self.audio_render_pending = False
        worker = AudioPreparationWorker(
            self.file_path,
            self.audio_render_generation,
            self.playback_events,
            self.suggestion_items,
            selected_options,
            self.playback_has_chords,
            dict(self.chord_enabled),
            dict(self.chord_patterns),
            self.metronome_events,
            self._tempo_scale(),
            self.playback_click_enabled,
        )
        worker.finished.connect(
            lambda current_worker=worker: self._audio_render_finished(
                current_worker
            )
        )
        self.audio_render_worker = worker
        self.play_button.setEnabled(False)
        self.status.setText("Preparing audio for instant playback…")
        worker.start()

    def _audio_render_finished(self, worker):
        if self.audio_render_worker is not worker:
            AudioPreparationWorker.remove_temporary_file(worker.output_path)
            return
        self.audio_render_worker = None

        if worker.generation == self.audio_render_generation:
            if worker.error:
                self.play_button.setEnabled(False)
                self.status.setText("Audio preparation failed. See midi_analyzer.log.")
                QMessageBox.critical(
                    self,
                    "Audio preparation error",
                    f"Could not prepare playback audio.\n\n{worker.error}\n\n"
                    f"Details were written to:\n{LOG_PATH}",
                )
            elif worker.output_path and os.path.exists(worker.output_path):
                try:
                    self._initialize_audio_output()
                except pygame.error as error:
                    LOGGER.exception("Could not initialize audio output")
                    worker.error = str(error)
                    AudioPreparationWorker.remove_temporary_file(
                        worker.output_path
                    )
                    self.play_button.setEnabled(False)
                    self.status.setText(
                        "Audio output failed. See midi_analyzer.log."
                    )
                    QMessageBox.critical(
                        self,
                        "Audio output error",
                        f"Could not initialize audio output.\n\n{error}\n\n"
                        f"Details were written to:\n{LOG_PATH}",
                    )
                else:
                    old_path = self.playback_temp_path
                    self.playback_temp_path = worker.output_path
                    self.play_button.setEnabled(True)
                    self.status.setText(
                        f"Ready — click Play melody to play through "
                        f"{self.playback_output_device}."
                    )
                    if old_path != self.playback_temp_path:
                        AudioPreparationWorker.remove_temporary_file(old_path)
            else:
                self.play_button.setEnabled(False)
                self.status.setText("Audio preparation failed. See midi_analyzer.log.")
        else:
            AudioPreparationWorker.remove_temporary_file(worker.output_path)

        if self.audio_render_pending:
            self._start_audio_render()

    def start_playback(self):
        if (
            not self.file_path
            or not self.suggestion_items
            or self.playback_active
        ):
            return
        if not self.playback_temp_path:
            self.status.setText("Preparing audio; Play will enable when it's ready.")
            return
        self.playback_has_chords = self.add_chords_checkbox.isChecked()
        try:
            self._initialize_audio_output(refresh=True)
            pygame.mixer.music.load(self.playback_temp_path)
            pygame.mixer.music.set_volume(1.0)
            pygame.mixer.music.play()
        except pygame.error as error:
            LOGGER.exception("Could not start rendered audio playback")
            self._playback_failed(str(error))
            return

        self.playback_active = True
        self.playback_started_at = time.monotonic()
        self.stop_button.setEnabled(True)
        self.status.setText(
            f"Playing melody with selected piano chords through "
            f"{self.playback_output_device} at {self.playback_tempo} BPM."
            if self.playback_has_chords
            else f"Playing melody through {self.playback_output_device} "
            f"at {self.playback_tempo} BPM."
        )
        self._update_playback_position()
        self.playback_timer.start()

    def _initialize_audio_output(self, refresh=False):
        if (
            self.audio_output_initialized
            and pygame.mixer.get_init()
            and not refresh
        ):
            return

        if pygame.mixer.get_init():
            pygame.mixer.quit()
        pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
        self.playback_output_device = "System default (macOS output)"
        self.audio_output_initialized = True
        LOGGER.info("Using audio output device: %s", self.playback_output_device)

    def _playback_failed(self, message):
        self.playback_active = False
        self.playback_started_at = None
        self.choose_button.setEnabled(True)
        self.analyze_button.setEnabled(True)
        self.play_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.status.setText("Playback failed. See midi_analyzer.log.")
        QMessageBox.critical(
            self,
            "MIDI playback error",
            f"Could not play this MIDI file.\n\n{message}\n\n"
            f"Details were written to:\n{LOG_PATH}",
        )

    def _update_playback_position(self):
        if not self.playback_active or self.playback_started_at is None:
            return
        elapsed = time.monotonic() - self.playback_started_at
        if pygame.mixer.get_init():
            playback_ms = pygame.mixer.music.get_pos()
            if playback_ms >= 0:
                elapsed = playback_ms / 1000.0

        current = next(
            (
                item
                for item in self.suggestion_items
                if item["start_seconds"]
                <= elapsed * self._tempo_scale()
                < item["end_seconds"]
            ),
            None,
        )
        if current is None and self.suggestion_items:
            current = self.suggestion_items[-1]
        if current:
            options_text = "   |   ".join(
                f"{option['name']} ({option['numeral']})"
                for option in current["options"]
            )
            self.current_suggestion.setText(
                f"Measure {current['measure']} — Suggested: {options_text}"
            )
            target_page = (current["measure"] - 1) // PAGE_SIZE
            if target_page != self.suggestion_page:
                self._show_suggestion_page(target_page)
            row = (current["measure"] - 1) % PAGE_SIZE
            if row < self.suggestion_table.rowCount():
                self.suggestion_table.selectRow(row)
                self.suggestion_table.scrollToItem(
                    self.suggestion_table.item(row, 0)
                )

        if elapsed >= self.playback_duration:
            self.stop_playback(finished=True)

    def stop_playback(self, finished=False):
        self.playback_timer.stop()
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            pygame.mixer.music.unload()
        self.playback_active = False
        self.playback_started_at = None
        self.stop_button.setEnabled(False)
        self.play_button.setEnabled(bool(self.playback_temp_path))
        if finished:
            self.status.setText("Playback finished.")
        elif self.file_path:
            self.status.setText("Playback stopped. Click Play melody to replay.")

    def _remove_playback_file(self):
        if self.playback_temp_path and os.path.exists(self.playback_temp_path):
            try:
                os.remove(self.playback_temp_path)
            except OSError:
                LOGGER.exception(
                    "Could not remove temporary MIDI file %s",
                    self.playback_temp_path,
                )
        self.playback_temp_path = None

    def closeEvent(self, event):
        self.stop_playback()
        audio_render_worker = self.audio_render_worker
        if audio_render_worker is not None and audio_render_worker.isRunning():
            audio_render_worker.requestInterruption()
            audio_render_worker.wait()
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            pygame.mixer.music.unload()
        if audio_render_worker is not None:
            AudioPreparationWorker.remove_temporary_file(
                audio_render_worker.output_path
            )
        self._remove_playback_file()
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait()

        event.accept()


def main():
    app = QApplication([])
    window = MidiAnalyzerWindow()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
