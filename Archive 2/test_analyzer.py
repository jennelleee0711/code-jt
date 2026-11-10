import os
import tempfile
import unittest

from music21 import chord, instrument, note, stream

from analyzer import analyze_midi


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
            result = analyze_midi(midi_path)

        note_names = {item["name"] for item in result["notes"]}
        self.assertTrue({"C4", "E4", "G4", "E3", "G3"}.issubset(note_names))
        self.assertEqual(result["keys"][0]["root_name"], "C")
        self.assertEqual(result["keys"][0]["mode"], "Ionian (major)")
        self.assertTrue(result["keys"])
        self.assertTrue(result["chords"])
        self.assertEqual(result["chords"][0]["name"], "C/E")
        self.assertGreaterEqual(result["chords"][0]["seconds"], 0)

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

    def test_rejects_midi_without_pitched_notes(self):
        score = stream.Score([stream.Part([note.Rest(quarterLength=1)])])
        with tempfile.TemporaryDirectory() as folder:
            midi_path = os.path.join(folder, "silence.mid")
            score.write("midi", fp=midi_path)
            with self.assertRaisesRegex(ValueError, "pitched notes"):
                analyze_midi(midi_path)


if __name__ == "__main__":
    unittest.main()
