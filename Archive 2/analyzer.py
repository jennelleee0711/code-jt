
"""Music analysis helpers for MIDI Music Analyzer."""

from collections import Counter

from music21 import chord, converter, harmony, pitch


MODE_INTERVALS = {
    "Ionian (major)": ("P1", "M2", "M3", "P4", "P5", "M6", "M7"),
    "Dorian": ("P1", "M2", "m3", "P4", "P5", "M6", "m7"),
    "Phrygian": ("P1", "m2", "m3", "P4", "P5", "m6", "m7"),
    "Lydian": ("P1", "M2", "M3", "A4", "P5", "M6", "M7"),
    "Mixolydian": ("P1", "M2", "M3", "P4", "P5", "M6", "m7"),
    "Aeolian (natural minor)": ("P1", "M2", "m3", "P4", "P5", "m6", "m7"),
    "Locrian": ("P1", "m2", "m3", "P4", "d5", "m6", "m7"),
}

PITCH_CLASS_NAMES = (
    "C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"
)

MODE_CHARACTERISTIC_INTERVALS = {
    "Ionian (major)": ("M7",),
    "Dorian": ("M6",),
    "Phrygian": ("m2",),
    "Lydian": ("A4",),
    "Mixolydian": ("m7",),
    "Aeolian (natural minor)": ("m6", "m7"),
    "Locrian": ("m2", "d5"),
}


def _rank_keys(pitch_class_weights):
    candidates = []
    total_weight = sum(pitch_class_weights)
    for root in range(12):
        for mode_name, intervals in MODE_INTERVALS.items():
            scale_offsets = {
                pitch.Pitch("C").transpose(interval_name).pitchClass
                for interval_name in intervals
            }
            characteristic_offsets = {
                pitch.Pitch("C").transpose(interval_name).pitchClass
                for interval_name in MODE_CHARACTERISTIC_INTERVALS[mode_name]
            }
            third = pitch.Pitch("C").transpose(intervals[2]).pitchClass
            weighted_score = 0.0
            for pitch_class, weight in enumerate(pitch_class_weights):
                if weight == 0:
                    continue
                relative_pitch = (pitch_class - root) % 12
                if relative_pitch not in scale_offsets:
                    note_score = -1.5
                elif relative_pitch == 0:
                    note_score = 5.0
                elif relative_pitch == 7:
                    note_score = 3.5
                elif relative_pitch == third:
                    note_score = 2.5
                elif relative_pitch in characteristic_offsets:
                    note_score = 2.0
                else:
                    note_score = 1.0
                weighted_score += weight * note_score
            score = weighted_score / total_weight / 5.0
            candidates.append(
                {
                    "root_name": PITCH_CLASS_NAMES[root],
                    "mode": mode_name,
                    "score": score,
                    "scale": _scale_notes(root, intervals),
                }
            )
    return sorted(candidates, key=lambda candidate: candidate["score"], reverse=True)


def _scale_notes(root, intervals):
    tonic = pitch.Pitch(midi=60 + root)
    return [
        tonic.transpose(interval_name).name
        for interval_name in intervals
    ]


def _tempo_boundaries(score):
    try:
        boundaries = score.metronomeMarkBoundaries()
    except (AttributeError, TypeError, ValueError):
        return []
    return boundaries or []


def _seconds_at(quarter_offset, boundaries):
    seconds = 0.0
    current_offset = 0.0
    for start, end, mark in boundaries:
        start = float(start)
        end = float(end)
        if start > current_offset:
            gap_end = min(start, quarter_offset)
            seconds += max(0.0, gap_end - current_offset) * 0.5
            current_offset = start
        if quarter_offset <= start:
            break
        segment_end = min(end, quarter_offset)
        bpm = mark.getQuarterBPM() if mark is not None else None
        seconds_per_quarter = 60.0 / bpm if bpm else 0.5
        seconds += max(0.0, segment_end - max(start, current_offset)) * seconds_per_quarter
        current_offset = segment_end
        if quarter_offset <= end:
            break
    if quarter_offset > current_offset:
        seconds += (quarter_offset - current_offset) * 0.5
    return seconds


def _chord_name(chord_event):
    if len(set(p.pitchClass for p in chord_event.pitches)) < 2:
        return None
    try:
        symbol = harmony.chordSymbolFromChord(chord_event)
        return symbol.figure
    except (ValueError, TypeError, AttributeError):
        root = chord_event.root()
        if root is None:
            return "Unidentified chord"
        return f"{root.name} {chord_event.pitchedCommonName}"


def analyze_midi(file_path):
    """Analyze a MIDI file and return key, note, and chord information."""
    score = converter.parse(file_path)
    flattened = score.flatten()
    events = list(flattened.notes)
    if not events:
        raise ValueError("This MIDI file does not contain any pitched notes.")

    pitch_counts = Counter()
    pitch_weights = [0.0] * 12
    for event in events:
        duration = float(event.duration.quarterLength)
        if duration <= 0:
            duration = 1.0
        for event_pitch in event.pitches:
            pitch_counts[event_pitch.midi] += 1
            pitch_weights[event_pitch.pitchClass] += duration

    if not any(pitch_weights):
        raise ValueError("No pitched notes could be read from this MIDI file.")

    keys = _rank_keys(pitch_weights)
    chordified = score.chordify().flatten()
    boundaries = _tempo_boundaries(score)
    chords = []
    for event in chordified.notes:
        if not isinstance(event, chord.Chord):
            continue
        name = _chord_name(event)
        if name is None:
            continue
        offset = float(event.offset)
        duration = float(event.duration.quarterLength)
        timestamp = _seconds_at(offset, boundaries)
        note_names = tuple(sorted({p.nameWithOctave for p in event.pitches}))
        if (
            chords
            and chords[-1]["name"] == name
            and abs(chords[-1]["end_quarter"] - offset) < 0.0001
        ):
            chords[-1]["end_quarter"] = offset + duration
            chords[-1]["duration"] += _seconds_at(offset + duration, boundaries) - timestamp
        else:
            chords.append(
                {
                    "name": name,
                    "seconds": timestamp,
                    "duration": _seconds_at(offset + duration, boundaries) - timestamp,
                    "notes": note_names,
                    "end_quarter": offset + duration,
                }
            )

    for item in chords:
        item.pop("end_quarter")

    pitch_summary = [
        {
            "midi": midi_number,
            "name": pitch.Pitch(midi=midi_number).nameWithOctave,
            "count": count,
        }
        for midi_number, count in sorted(pitch_counts.items())
    ]

    return {
        "keys": keys,
        "chords": chords,
        "notes": pitch_summary,
        "pitch_classes": [
            PITCH_CLASS_NAMES[index]
            for index, weight in enumerate(pitch_weights)
            if weight > 0
        ],
    }
