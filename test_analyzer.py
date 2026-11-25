import os
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np
from music21 import (
    chord,
    converter,
    instrument,
    meter,
    note,
    percussion,
    pitch,
    stream,
    tempo,
)

from analyzer import (
    analyze_midi,
    _build_chord_playback_events,
    estimate_key_mode_with_selected_chords,
    recommend_progression,
    write_accompaniment_midi,
    write_playback_wav,
    write_selected_chords_musicxml,
    write_selected_chords_midi,
)


class AnalyzeMidiTests(unittest.TestCase):
    def test_analyzes_notes_key_and_chord_inversion(self):
        melody = stream.Part()
        melody.insert(0, instrument.Piano())
        melody.append(note.Note("C4", quarterLength=1))
        melody.append(note.Note("E4", quarterLength=1))
        melody.append(note.Note("G4", quarterLength=1))
        accompaniment = stream.Part()
        accompaniment.insert(0, instrument.Piano())
        accompaniment.append(chord.Chord(["E3", "G3", "C4"], quarterLength=3))
        score = stream.Score([melody, accompaniment])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "example.mid")
            score.write("midi", fp=midi_path)
            progress = []
            result = analyze_midi(midi_path, progress_callback=progress.append)

        note_names = {item["name"] for item in result["notes"]}
        self.assertTrue({"C4", "E4", "G4", "E3", "G3"}.issubset(note_names))
        self.assertEqual(result["keys"][0]["root_name"], "C")
        self.assertEqual(result["keys"][0]["mode"], "Ionian (major)")
        self.assertTrue(result["keys"])
        self.assertTrue(result["chords"])
        self.assertEqual(result["chords"][0]["name"], "C/E")
        self.assertGreaterEqual(result["chords"][0]["seconds"], 0)
        self.assertIn("Opening MIDI file…", progress)
        self.assertTrue(progress[-1].startswith("Analysis finished:"))

    def test_lists_dorian_as_a_candidate_for_ambiguous_modal_scale(self):
        melody = stream.Part()
        for name in ("D4", "E4", "F4", "G4", "A4", "B4", "C5"):
            melody.append(note.Note(name, quarterLength=1))
        score = stream.Score([melody])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "d_dorian.mid")
            score.write("midi", fp=midi_path)
            result = analyze_midi(midi_path)

        top_candidates = {
            (item["root_name"], item["mode"])
            for item in result["keys"][:4]
        }
        self.assertIn(("D", "Dorian"), top_candidates)

    def test_ignores_percussion_while_analyzing_pitched_tracks(self):
        drums = stream.Part()
        drums.insert(0, instrument.UnpitchedPercussion())
        drums.append(
            percussion.PercussionChord(
                [note.Unpitched(), note.Unpitched()], quarterLength=1
            )
        )
        drums.append(
            percussion.PercussionChord([note.Unpitched()], quarterLength=1)
        )

        piano = stream.Part()
        piano.insert(0, instrument.Piano())
        piano.append(chord.Chord(["C4", "E4", "G4"], quarterLength=2))
        score = stream.Score([drums, piano])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "with_percussion.mid")
            score.write("midi", fp=midi_path)
            result = analyze_midi(midi_path)

        self.assertEqual(result["keys"][0]["root_name"], "C")
        self.assertTrue(result["chords"])
        self.assertTrue(
            {item["name"] for item in result["notes"]}.issubset({"C4", "E4", "G4"})
        )

    def test_falls_back_when_music21_cannot_spell_a_chord_symbol(self):
        melody = stream.Part()
        melody.append(chord.Chord(["C4", "E4", "G4"], quarterLength=1))
        score = stream.Score([melody])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "chord.mid")
            score.write("midi", fp=midi_path)
            with patch(
                "analyzer.harmony.chordSymbolFromChord",
                side_effect=pitch.AccidentalException(
                    "-poweraddc# is not a supported accidental type"
                ),
            ):
                result = analyze_midi(midi_path)

        self.assertEqual(result["chords"][0]["name"], "C-E-G (unidentified chord)")

    def test_detects_chord_segments_from_overlapping_notes(self):
        part = stream.Part()
        part.append(note.Note("C4", quarterLength=2))
        part.insert(0, note.Note("E4", quarterLength=1))
        part.insert(0, note.Note("G4", quarterLength=2))
        score = stream.Score([part])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "overlap.mid")
            score.write("midi", fp=midi_path)
            result = analyze_midi(midi_path)

        self.assertTrue(result["chords"])
        self.assertEqual(result["chords"][0]["seconds"], 0)

    def test_suggests_scale_chords_for_each_melody_measure(self):
        melody = stream.Part()
        melody.insert(0, instrument.Piano())
        melody.append(note.Note("C4", quarterLength=1))
        melody.append(note.Note("E4", quarterLength=1))
        melody.append(note.Note("G4", quarterLength=1))
        melody.append(note.Note("C5", quarterLength=1))
        melody.append(note.Note("D5", quarterLength=1))
        melody.append(note.Note("F5", quarterLength=1))
        melody.append(note.Note("A5", quarterLength=1))
        melody.append(note.Note("G5", quarterLength=1))
        melody.insert(0, meter.TimeSignature("4/4"))
        score = stream.Score([melody])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "melody.mid")
            score.write("midi", fp=midi_path)
            result = analyze_midi(midi_path)

        self.assertEqual(result["keys"][0]["root_name"], "C")
        self.assertEqual(len(result["chord_suggestions"]), 2)
        first_bar = result["chord_suggestions"][0]
        self.assertEqual(first_bar["start_seconds"], 0)
        self.assertEqual(first_bar["end_seconds"], 2)
        self.assertEqual(first_bar["start_quarter"], 0)
        self.assertEqual(first_bar["end_quarter"], 4)
        self.assertEqual(first_bar["options"][0]["name"], "C major")
        self.assertEqual(first_bar["options"][0]["numeral"], "I")
        self.assertLessEqual(first_bar["options"][0]["fit"], 1.0)
        self.assertEqual(result["playback_duration"], 4)
        self.assertEqual(result["playback_events"][0]["midi_notes"], [60])
        self.assertEqual(result["playback_events"][0]["duration_seconds"], 0.5)

    def test_recommends_a_major_v_to_i_cadence(self):
        suggestions = [
            {
                "options": [
                    {"name": "C major", "numeral": "I", "notes": ("C", "E", "G"), "fit": 0.9},
                    {"name": "G major", "numeral": "V", "notes": ("G", "B", "D"), "fit": 0.9},
                ]
            },
            {
                "options": [
                    {"name": "G major", "numeral": "V", "notes": ("G", "B", "D"), "fit": 0.9},
                    {"name": "C major", "numeral": "I", "notes": ("C", "E", "G"), "fit": 0.9},
                ]
            },
        ]

        selected = recommend_progression(
            suggestions,
            {"root_name": "C", "mode": "Ionian (major)"},
        )

        self.assertEqual(selected, [1, 1])

    def test_writes_selected_chords_to_a_piano_track(self):
        melody = stream.Part()
        melody.append(note.Note("C5", quarterLength=8))
        second_track = stream.Part()
        second_track.append(note.Note("C2", quarterLength=8))
        score = stream.Score([melody, second_track])
        suggestions = [
            {
                "measure": 1,
                "start_quarter": 0,
                "end_quarter": 4,
                "options": [
                    {"name": "C major", "notes": ("C", "E", "G"), "fit": 0.9},
                    {"name": "G major", "notes": ("G", "B", "D"), "fit": 0.8},
                ],
            },
            {
                "measure": 2,
                "start_quarter": 4,
                "end_quarter": 8,
                "options": [
                    {"name": "G major", "notes": ("G", "B", "D"), "fit": 0.9},
                    {"name": "C major", "notes": ("C", "E", "G"), "fit": 0.8},
                ],
            },
        ]

        with tempfile.TemporaryDirectory() as folder:
            source_path = os.path.join(folder, "melody.mid")
            output_path = os.path.join(folder, "accompaniment.mid")
            score.write("midi", fp=source_path)
            write_accompaniment_midi(
                source_path,
                suggestions,
                {1: 1, 2: 1},
                output_path,
            )
            rendered = converter.parse(output_path).flatten()

        notes_by_offset = {}
        for event in rendered.notes:
            if isinstance(event, note.Note):
                names = {event.pitch.nameWithOctave}
            elif isinstance(event, chord.Chord):
                names = {item.nameWithOctave for item in event.pitches}
            else:
                continue
            notes_by_offset.setdefault(float(event.offset), set()).update(names)

        self.assertTrue({"G3", "B3", "D4"}.issubset(notes_by_offset[0.0]))
        self.assertTrue({"C3", "E3", "G3"}.issubset(notes_by_offset[4.0]))
        self.assertIn("C5", notes_by_offset[0.0])
        self.assertIn("C2", notes_by_offset[0.0])

    def test_exports_chords_only_with_patterns_and_timing_metadata(self):
        melody = stream.Part()
        melody.append(note.Note("C5", quarterLength=8))
        melody.insert(0, meter.TimeSignature("4/4"))
        melody.insert(0, tempo.MetronomeMark(number=96))
        score = stream.Score([melody])
        suggestions = [
            {
                "measure": 1,
                "start_seconds": 0.0,
                "end_seconds": 2.5,
                "start_quarter": 0.0,
                "end_quarter": 4.0,
                "options": [
                    {"notes": ("C", "E", "G"), "fit": 0.9},
                ],
            },
            {
                "measure": 2,
                "start_seconds": 2.5,
                "end_seconds": 5.0,
                "start_quarter": 4.0,
                "end_quarter": 8.0,
                "options": [
                    {"notes": ("F", "A", "C"), "fit": 0.9},
                ],
            },
        ]

        with tempfile.TemporaryDirectory() as folder:
            source_path = os.path.join(folder, "melody.mid")
            output_path = os.path.join(folder, "chords_only.mid")
            score.write("midi", fp=source_path)
            write_selected_chords_midi(
                source_path,
                suggestions,
                {1: 0, 2: 0},
                {1: True, 2: False},
                {1: "Two evenly spaced hits"},
                output_path,
                include_melody=False,
            )
            exported = converter.parse(output_path)
            flattened = exported.flatten()

        self.assertEqual(len(exported.parts), 1)
        chord_events = [
            event for event in flattened.notes if isinstance(event, chord.Chord)
        ]
        self.assertEqual(
            [(float(event.offset), float(event.duration.quarterLength)) for event in chord_events],
            [(0.0, 1.0), (2.0, 1.0)],
        )
        self.assertTrue(
            any(isinstance(event, meter.TimeSignature) for event in flattened)
        )
        self.assertTrue(
            any(isinstance(event, tempo.MetronomeMark) for event in flattened)
        )

    def test_exports_melody_and_selected_chords_in_separate_tracks(self):
        melody = stream.Part()
        melody.append(note.Note("C5", quarterLength=4))
        score = stream.Score([melody])
        suggestions = [{
            "measure": 1,
            "start_seconds": 0.0,
            "end_seconds": 2.0,
            "start_quarter": 0.0,
            "end_quarter": 4.0,
            "options": [{"notes": ("C", "E", "G"), "fit": 0.9}],
        }]

        with tempfile.TemporaryDirectory() as folder:
            source_path = os.path.join(folder, "melody.mid")
            output_path = os.path.join(folder, "combined.mid")
            score.write("midi", fp=source_path)
            with open(source_path, "rb") as source_file:
                source_bytes = source_file.read()
            write_selected_chords_midi(
                source_path,
                suggestions,
                {1: 0},
                {1: True},
                {1: "Opening half only"},
                output_path,
                include_melody=True,
            )
            with open(output_path, "rb") as output_file:
                output_bytes = output_file.read()
            exported = converter.parse(output_path)
            flattened = exported.flatten()

        self.assertIn(source_bytes[14:], output_bytes)
        self.assertEqual(len(exported.parts), 2)
        self.assertTrue(
            any(
                isinstance(event, note.Note) and event.pitch.nameWithOctave == "C5"
                for event in flattened.notes
            )
        )
        chord_event = next(
            event for event in flattened.notes if isinstance(event, chord.Chord)
        )
        self.assertEqual(float(chord_event.duration.quarterLength), 2.0)

    def test_midi_export_includes_selected_tempo_and_metronome_click(self):
        melody = stream.Part()
        melody.append(note.Note("C5", quarterLength=4))
        melody.insert(0, meter.TimeSignature("4/4"))
        melody.insert(0, tempo.MetronomeMark(number=120))
        score = stream.Score([melody])
        suggestions = [{
            "measure": 1,
            "start_quarter": 0.0,
            "end_quarter": 4.0,
            "start_seconds": 0.0,
            "end_seconds": 2.0,
            "options": [{"notes": ("C", "E", "G"), "fit": 0.9}],
        }]
        click_events = [
            {"start_quarter": quarter, "duration_quarters": 0.1}
            for quarter in range(4)
        ]

        with tempfile.TemporaryDirectory() as folder:
            source_path = os.path.join(folder, "melody.mid")
            output_path = os.path.join(folder, "with_click.mid")
            score.write("midi", fp=source_path)
            write_selected_chords_midi(
                source_path,
                suggestions,
                {1: 0},
                {1: True},
                {1: "Sustain whole measure"},
                output_path,
                tempo_scale=1.5,
                metronome_events=click_events,
                include_click=True,
            )
            exported = converter.parse(output_path)
            flattened = exported.flatten()

        self.assertEqual(len(exported.parts), 3)
        self.assertTrue(
            any(
                isinstance(event, tempo.MetronomeMark)
                and abs(event.getQuarterBPM() - 180) < 0.01
                for event in flattened
            )
        )
        self.assertTrue(
            any(
                isinstance(event, note.Unpitched)
                for event in flattened.notes
            )
        )

    def test_chord_hits_follow_tempo_changes_within_a_measure(self):
        melody = stream.Part()
        melody.append(note.Note("C4", quarterLength=8))
        melody.insert(0, meter.TimeSignature("4/4"))
        melody.insert(0, tempo.MetronomeMark(number=120))
        melody.insert(2, tempo.MetronomeMark(number=60))
        score = stream.Score([melody])

        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "tempo_change.mid")
            score.write("midi", fp=midi_path)
            result = analyze_midi(midi_path)

        events = _build_chord_playback_events(
            result["chord_suggestions"],
            {1: 0},
            chord_patterns={1: "Two evenly spaced hits"},
        )
        self.assertEqual(
            [
                (event["start_seconds"], event["duration_seconds"])
                for event in events
                if event["measure"] == 1
            ],
            [(0.0, 0.5), (1.0, 1.0)],
        )

    def test_exports_musicxml_with_melody_and_selected_chords(self):
        melody = stream.Part()
        melody.append(note.Note("C5", quarterLength=4))
        melody.insert(0, meter.TimeSignature("4/4"))
        melody.insert(0, tempo.MetronomeMark(number=96))
        score = stream.Score([melody])
        suggestions = [{
            "measure": 1,
            "start_quarter": 0.0,
            "end_quarter": 4.0,
            "start_seconds": 0.0,
            "end_seconds": 2.5,
            "options": [{"notes": ("C", "E", "G"), "fit": 0.9}],
        }]

        with tempfile.TemporaryDirectory() as folder:
            source_path = os.path.join(folder, "melody.mid")
            output_path = os.path.join(folder, "score.musicxml")
            score.write("midi", fp=source_path)
            write_selected_chords_musicxml(
                source_path,
                suggestions,
                {1: 0},
                {1: True},
                {1: "Opening half only"},
                output_path,
            )
            exported = converter.parse(output_path)
            flattened = exported.flatten()

        self.assertEqual(len(exported.parts), 2)
        self.assertTrue(
            any(
                isinstance(event, note.Note) and event.pitch.nameWithOctave == "C5"
                for event in flattened.notes
            )
        )
        chord_event = next(
            event for event in flattened.notes if isinstance(event, chord.Chord)
        )
        self.assertEqual(float(chord_event.duration.quarterLength), 2.0)
        self.assertEqual(float(chord_event.offset), 0.0)

    def test_estimates_key_from_melody_and_enabled_selected_chord_tones(self):
        melody_events = [
            {
                "duration_seconds": 1.0,
                "midi_notes": [60],
            }
        ]
        suggestions = [{
            "measure": 1,
            "start_seconds": 0.0,
            "end_seconds": 4.0,
            "start_quarter": 0.0,
            "end_quarter": 4.0,
            "options": [
                {"notes": ("C", "E", "G"), "fit": 0.9},
                {"notes": ("F#", "A", "C#"), "fit": 0.8},
            ],
        }]

        melody_only = estimate_key_mode_with_selected_chords(
            melody_events, suggestions, {1: 0}, {1: False}
        )
        with_chord = estimate_key_mode_with_selected_chords(
            melody_events, suggestions, {1: 1}, {1: True}
        )

        self.assertEqual(melody_only[0]["root_name"], "C")
        self.assertNotEqual(
            (with_chord[0]["root_name"], with_chord[0]["mode"]),
            (melody_only[0]["root_name"], melody_only[0]["mode"]),
        )

    def test_renders_non_silent_audio_with_selected_chords(self):
        suggestions = [
            {
                "measure": 1,
                "start_seconds": 0.0,
                "end_seconds": 1.0,
                "options": [
                    {
                        "name": "C major",
                        "notes": ("C", "E", "G"),
                        "fit": 0.9,
                    }
                ],
            }
        ]
        playback_events = [
            {
                "start_seconds": 0.0,
                "duration_seconds": 0.5,
                "midi_notes": [60],
            }
        ]

        with tempfile.TemporaryDirectory() as folder:
            wav_path = os.path.join(folder, "rendered.wav")
            write_playback_wav(
                playback_events,
                suggestions,
                {1: 0},
                wav_path,
                sample_rate=8000,
            )
            with wave.open(wav_path, "rb") as wav_file:
                self.assertEqual(wav_file.getnchannels(), 1)
                self.assertEqual(wav_file.getframerate(), 8000)
                self.assertEqual(wav_file.getnframes(), 8000)
                samples = struct.unpack(
                    "<" + "h" * wav_file.getnframes(),
                    wav_file.readframes(wav_file.getnframes()),
                )

        self.assertGreater(max(abs(sample) for sample in samples), 1000)
        self.assertNotEqual(samples[100], samples[200])
        spectrum = np.abs(np.fft.rfft(np.asarray(samples[:4000])))
        frequencies = np.fft.rfftfreq(4000, d=1 / 8000)
        for expected_frequency in (130.81, 164.81, 196.00, 261.63):
            nearby = np.abs(frequencies - expected_frequency) < 3
            self.assertGreater(float(spectrum[nearby].max()), 10000)

    def test_scales_playback_tempo_and_can_render_a_metronome_click(self):
        playback_events = [{
            "start_seconds": 0.0,
            "duration_seconds": 1.0,
            "midi_notes": [60],
        }]
        click_events = [{
            "start_seconds": 0.0,
            "duration_seconds": 0.05,
            "midi_notes": [],
            "is_click": True,
        }]

        with tempfile.TemporaryDirectory() as folder:
            faster_path = os.path.join(folder, "faster.wav")
            click_path = os.path.join(folder, "click.wav")
            write_playback_wav(
                playback_events,
                [],
                {},
                faster_path,
                sample_rate=8000,
                tempo_scale=2.0,
            )
            write_playback_wav(
                [],
                [],
                {},
                click_path,
                sample_rate=8000,
                metronome_events=click_events,
                include_click=True,
            )
            with wave.open(faster_path, "rb") as wav_file:
                self.assertEqual(wav_file.getnframes(), 4000)
            with wave.open(click_path, "rb") as wav_file:
                self.assertGreater(wav_file.getnframes(), 0)
                click_samples = np.frombuffer(
                    wav_file.readframes(wav_file.getnframes()), dtype="<i2"
                )

        self.assertGreater(int(np.abs(click_samples).max()), 0)

    def test_chord_placement_can_be_disabled_or_changed_per_measure(self):
        suggestions = [
            {
                "measure": 1,
                "start_seconds": 0.0,
                "end_seconds": 4.0,
                "options": [
                    {"notes": ("C", "E", "G"), "fit": 0.9},
                ],
            },
            {
                "measure": 2,
                "start_seconds": 4.0,
                "end_seconds": 8.0,
                "options": [
                    {"notes": ("F", "A", "C"), "fit": 0.9},
                ],
            },
        ]

        events = _build_chord_playback_events(
            suggestions,
            {1: 0, 2: 0},
            enabled_measures={1: False, 2: True},
            chord_patterns={2: "Two evenly spaced hits"},
        )

        self.assertEqual(len(events), 2)
        self.assertEqual(
            [(event["start_seconds"], event["duration_seconds"]) for event in events],
            [(4.0, 1.0), (6.0, 1.0)],
        )
        self.assertTrue(all(event["measure"] == 2 for event in events))

    def test_rejects_midi_without_pitched_notes(self):
        score = stream.Score([stream.Part([note.Rest(quarterLength=1)])])
        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "silence.mid")
            score.write("midi", fp=midi_path)
            with self.assertRaisesRegex(ValueError, "pitched notes"):
                analyze_midi(midi_path)


if __name__ == "__main__":
    unittest.main()
