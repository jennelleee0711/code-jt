"""Music analysis helpers for MIDI Music Analyzer."""

from collections import Counter
import copy
import struct
import wave

import numpy as np

from music21 import (
    chord,
    converter,
    exceptions21,
    harmony,
    instrument,
    meter,
    note,
    pitch,
    stream,
    tempo,
)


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

ROMAN_DEGREES = ("I", "II", "III", "IV", "V", "VI", "VII")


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


def _measure_length(score):
    time_signatures = score.recurse().getElementsByClass(meter.TimeSignature)
    if not time_signatures:
        return 4.0
    time_signature = time_signatures[0]
    return float(time_signature.numerator * 4 / time_signature.denominator)


def _suggest_chords(spans, key, measure_length, tempo_boundaries):
    intervals = MODE_INTERVALS[key["mode"]]
    scale_offsets = [
        pitch.Pitch("C").transpose(interval_name).pitchClass
        for interval_name in intervals
    ]
    root_pitch = pitch.Pitch(key["root_name"])
    root_pc = root_pitch.pitchClass
    final_quarter = max(end for _, end, _ in spans)
    measure_count = max(1, int((final_quarter + measure_length - 1e-9) / measure_length))
    suggestions = []

    for measure_index in range(measure_count):
        start = measure_index * measure_length
        end = start + measure_length
        melody_weights = [0.0] * 12
        for note_start, note_end, note_pitches in spans:
            overlap = min(note_end, end) - max(note_start, start)
            if overlap <= 0:
                continue
            for event_pitch in note_pitches:
                melody_weights[event_pitch.pitchClass] += overlap

        total_weight = sum(melody_weights)
        if total_weight == 0:
            continue

        candidates = []
        for degree in range(7):
            chord_pcs = tuple(
                (root_pc + scale_offsets[(degree + interval_degree) % 7]) % 12
                for interval_degree in (0, 2, 4)
            )
            root, third, fifth = chord_pcs
            third_interval = (third - root) % 12
            fifth_interval = (fifth - root) % 12
            if third_interval == 4 and fifth_interval == 7:
                quality = "major"
                numeral = ROMAN_DEGREES[degree]
            elif third_interval == 3 and fifth_interval == 7:
                quality = "minor"
                numeral = ROMAN_DEGREES[degree].lower()
            elif third_interval == 3 and fifth_interval == 6:
                quality = "diminished"
                numeral = ROMAN_DEGREES[degree].lower() + "°"
            elif third_interval == 4 and fifth_interval == 8:
                quality = "augmented"
                numeral = ROMAN_DEGREES[degree] + "+"
            else:
                quality = "unusual"
                numeral = ROMAN_DEGREES[degree]

            chord_fit = sum(melody_weights[pc] for pc in chord_pcs) / total_weight
            root_support = melody_weights[root] / total_weight
            third_support = melody_weights[third] / total_weight
            score = chord_fit + 0.12 * root_support + 0.04 * third_support
            candidates.append(
                {
                    "name": f"{PITCH_CLASS_NAMES[root]} {quality}",
                    "numeral": numeral,
                    "notes": tuple(PITCH_CLASS_NAMES[pc] for pc in chord_pcs),
                    "fit": min(1.0, score),
                }
            )

        candidates.sort(key=lambda candidate: candidate["fit"], reverse=True)
        suggestions.append(
            {
                "measure": measure_index + 1,
                "start_quarter": start,
                "end_quarter": end,
                "start_seconds": _seconds_at(start, tempo_boundaries),
                "end_seconds": _seconds_at(end, tempo_boundaries),
                "timing_seconds": tuple(
                    _seconds_at(start + measure_length * fraction, tempo_boundaries)
                    for fraction in (0.0, 0.25, 0.5, 0.75, 1.0)
                ),
                "options": candidates[:3],
            }
        )
    return suggestions


def _degree_number(numeral):
    roman = numeral.rstrip("°+").upper()
    return {
        "I": 1,
        "II": 2,
        "III": 3,
        "IV": 4,
        "V": 5,
        "VI": 6,
        "VII": 7,
    }.get(roman, 0)


def _transition_bonus(previous, current, mode, tonic_name):
    common_tones = len(set(previous["notes"]) & set(current["notes"]))
    bonus = 0.12 * common_tones / 3
    previous_degree = _degree_number(previous["numeral"])
    current_degree = _degree_number(current["numeral"])

    if mode == "Ionian (major)":
        bonus += {
            (2, 5): 0.10,
            (4, 5): 0.08,
            (5, 1): 0.18,
            (7, 1): 0.10,
        }.get((previous_degree, current_degree), 0.0)
    elif mode == "Aeolian (natural minor)":
        bonus += {
            (2, 5): 0.08,
            (4, 5): 0.08,
            (5, 1): 0.16,
            (7, 1): 0.10,
        }.get((previous_degree, current_degree), 0.0)
    elif current["name"].startswith(tonic_name + " "):
        bonus += 0.08

    return bonus


def recommend_progression(suggestions, key):
    """Choose one melody-fitting chord per measure with a simple theory heuristic."""
    if not suggestions or any(not item["options"] for item in suggestions):
        return []

    mode = key["mode"]
    tonic_name = key["root_name"]
    score_rows = []
    parents = []

    for measure_index, item in enumerate(suggestions):
        options = item["options"]
        row_scores = []
        row_parents = []
        for option in options:
            root = option["name"].split(" ", 1)[0]
            score = 0.75 * option["fit"]
            if measure_index == 0 and root == tonic_name:
                score += 0.03
            if measure_index == len(suggestions) - 1 and root == tonic_name:
                score += 0.14

            if measure_index == 0:
                row_scores.append(score)
                row_parents.append(None)
                continue

            best_score = float("-inf")
            best_parent = 0
            for previous_index, previous in enumerate(
                suggestions[measure_index - 1]["options"]
            ):
                transition = _transition_bonus(
                    previous, option, mode, tonic_name
                )
                candidate_score = score_rows[-1][previous_index] + score + transition
                if candidate_score > best_score:
                    best_score = candidate_score
                    best_parent = previous_index
            row_scores.append(best_score)
            row_parents.append(best_parent)

        score_rows.append(row_scores)
        parents.append(row_parents)

    selected = [0] * len(suggestions)
    selected[-1] = max(range(len(score_rows[-1])), key=score_rows[-1].__getitem__)
    for index in range(len(suggestions) - 1, 0, -1):
        selected[index - 1] = parents[index][selected[index]]
    return selected


def write_accompaniment_midi(file_path, suggestions, selected_options, output_path):
    """Append selected chords as a piano track without re-encoding the source."""
    with open(file_path, "rb") as midi_file:
        midi_data = midi_file.read()

    fast_output = _append_piano_track(
        midi_data, suggestions, selected_options
    )
    if fast_output is not None:
        with open(output_path, "wb") as midi_file:
            midi_file.write(fast_output)
        return

    _write_accompaniment_with_music21(
        file_path, suggestions, selected_options, output_path
    )


def _append_piano_track(
    midi_data,
    suggestions,
    selected_options,
    enabled_measures=None,
    chord_patterns=None,
):
    if len(midi_data) < 14 or midi_data[:4] != b"MThd":
        return None

    header_length = struct.unpack_from(">I", midi_data, 4)[0]
    if header_length < 6 or len(midi_data) < 8 + header_length:
        return None
    midi_format, track_count, division = struct.unpack_from(">HHH", midi_data, 8)
    if midi_format not in (0, 1) or division & 0x8000:
        return None

    chunks = []
    tracks = 0
    offset = 8 + header_length
    while offset + 8 <= len(midi_data):
        chunk_type = midi_data[offset:offset + 4]
        chunk_length = struct.unpack_from(">I", midi_data, offset + 4)[0]
        chunk_end = offset + 8 + chunk_length
        if chunk_end > len(midi_data):
            return None
        chunk = midi_data[offset:chunk_end]
        if chunk_type == b"MTrk":
            tracks += 1
        chunks.append(chunk)
        offset = chunk_end
    if offset != len(midi_data) or tracks != track_count or not tracks:
        return None

    events = [(0, 0, bytes((0xC1, 0)))]
    for event in _build_chord_playback_events(
        suggestions,
        selected_options,
        enabled_measures,
        chord_patterns,
    ):
        start_tick = round(event["start_quarter"] * division)
        end_tick = round(
            (event["start_quarter"] + event["duration_quarters"]) * division
        )
        if start_tick < 0 or end_tick <= start_tick:
            raise ValueError("Chord suggestion has an invalid measure duration.")
        for midi_note in event["midi_notes"]:
            if not 0 <= midi_note <= 127:
                raise ValueError("A suggested chord contains an invalid MIDI pitch.")
            events.append((start_tick, 2, bytes((0x91, midi_note, 76))))
            events.append((end_tick, 1, bytes((0x81, midi_note, 0))))

    events.sort(key=lambda event: (event[0], event[1]))
    track_data = bytearray()
    previous_tick = 0
    for tick, _, event_data in events:
        track_data.extend(_encode_variable_length(tick - previous_tick))
        track_data.extend(event_data)
        previous_tick = tick
    track_data.extend(b"\x00\xFF\x2F\x00")
    piano_track = b"MTrk" + struct.pack(">I", len(track_data)) + track_data

    header = bytearray(midi_data[:8 + header_length])
    struct.pack_into(">H", header, 8, 1)
    struct.pack_into(">H", header, 10, track_count + 1)
    return bytes(header) + b"".join(chunks) + piano_track


def _encode_variable_length(value):
    if value < 0 or value > 0x0FFFFFFF:
        raise ValueError("MIDI event time is outside the supported range.")
    encoded = [value & 0x7F]
    value >>= 7
    while value:
        encoded.insert(0, (value & 0x7F) | 0x80)
        value >>= 7
    return bytes(encoded)


def write_playback_wav(
    playback_events,
    suggestions,
    selected_options,
    output_path,
    include_chords=True,
    enabled_measures=None,
    chord_patterns=None,
    sample_rate=22050,
    tempo_scale=1.0,
    metronome_events=(),
    include_click=False,
):
    """Render MIDI notes and optional chord choices to audible piano-like audio."""
    if not np.isfinite(tempo_scale) or tempo_scale <= 0:
        raise ValueError("Playback tempo scale must be a positive finite number.")
    events = list(playback_events)
    if include_chords:
        events.extend(
            _build_chord_playback_events(
                suggestions,
                selected_options,
                enabled_measures,
                chord_patterns,
            )
        )
    if include_click:
        events.extend(metronome_events)

    duration = max(
        (
            (event["start_seconds"] + event["duration_seconds"]) / tempo_scale
            for event in events
        ),
        default=0.0,
    )
    if duration <= 0:
        raise ValueError("No playable notes were found in this MIDI file.")
    if duration > 1800:
        raise ValueError("MIDI playback is limited to 30 minutes.")

    audio = np.zeros(int(np.ceil(duration * sample_rate)), dtype=np.float32)
    harmonic_weights = (1.0, 0.32, 0.16, 0.08)
    harmonic_total = sum(harmonic_weights)
    for event in events:
        event_start = max(0.0, float(event["start_seconds"]) / tempo_scale)
        event_duration = float(event["duration_seconds"]) / tempo_scale
        if event_duration <= 0:
            continue
        start_sample = int(round(event_start * sample_rate))
        end_sample = min(
            len(audio),
            max(start_sample + 1, int(round((event_start + event_duration) * sample_rate))),
        )
        sample_count = end_sample - start_sample
        times = np.arange(sample_count, dtype=np.float32) / sample_rate
        attack_seconds = min(0.012, event_duration * 0.2)
        attack = np.minimum(
            1.0,
            times / max(attack_seconds, 1.0 / sample_rate),
        )
        decay = 0.58 + 0.42 * np.exp(-times / 0.18)
        release_seconds = min(0.06, event_duration * 0.25)
        release = np.minimum(
            1.0,
            np.maximum(0.0, event_duration - times)
            / max(release_seconds, 1.0 / sample_rate),
        )
        envelope = attack * decay * release

        if event.get("is_click"):
            tone = np.sin(2.0 * np.pi * 1800.0 * times)
            tone *= np.exp(-times * 70.0)
            audio[start_sample:end_sample] += tone * envelope * 0.24
        else:
            for midi_number in event["midi_notes"]:
                frequency = 440.0 * 2.0 ** ((int(midi_number) - 69) / 12.0)
                tone = np.zeros(sample_count, dtype=np.float32)
                for harmonic, weight in enumerate(harmonic_weights, start=1):
                    tone += weight * np.sin(
                        2.0 * np.pi * frequency * harmonic * times
                    )
                audio[start_sample:end_sample] += (
                    tone * envelope * (0.16 / harmonic_total)
                )

    peak = float(np.max(np.abs(audio)))
    if peak == 0:
        raise ValueError("This MIDI file contains no audible note durations.")
    audio = np.clip(audio * (0.85 / peak), -1.0, 1.0)
    pcm = (audio * 32767).astype("<i2")
    with wave.open(output_path, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm.tobytes())


def _build_chord_playback_events(
    suggestions, selected_options, enabled_measures=None, chord_patterns=None
):
    events = []
    enabled_measures = enabled_measures or {}
    chord_patterns = chord_patterns or {}

    for item in suggestions:
        measure = item["measure"]
        if not enabled_measures.get(measure, True):
            continue
        options = item["options"]
        if not options:
            continue
        option_index = selected_options.get(measure, 0)
        option_index = min(max(option_index, 0), len(options) - 1)
        selected = options[option_index]
        root = pitch.Pitch(selected["notes"][0]).pitchClass
        root_midi = 48 + root
        if root_midi > 55:
            root_midi -= 12
        midi_notes = [root_midi]
        for name in selected["notes"][1:]:
            pitch_class = pitch.Pitch(name).pitchClass
            midi_notes.append(
                midi_notes[-1] + (pitch_class - midi_notes[-1] % 12) % 12
            )

        start_quarter = float(item.get("start_quarter", 0.0))
        end_quarter = float(item.get("end_quarter", start_quarter))
        quarter_duration = end_quarter - start_quarter
        if quarter_duration <= 0:
            start_seconds = float(item.get("start_seconds", start_quarter * 0.5))
            end_seconds = float(
                item.get("end_seconds", start_seconds + quarter_duration * 0.5)
            )
            quarter_duration = max(0.0, end_seconds - start_seconds) * 2.0
        timing_seconds = item.get("timing_seconds")
        if timing_seconds is None:
            start = float(item.get("start_seconds", start_quarter * 0.5))
            end = float(
                item.get(
                    "end_seconds",
                    start + quarter_duration * 0.5,
                )
            )
            timing_seconds = tuple(
                start + (end - start) * fraction
                for fraction in (0.0, 0.25, 0.5, 0.75, 1.0)
            )
        if quarter_duration <= 0:
            continue
        pattern = chord_patterns.get(measure, "Sustain whole measure")
        if pattern == "Two evenly spaced hits":
            placements = ((0, 1), (2, 3))
        elif pattern == "Short opening hit":
            placements = ((0, 1),)
        elif pattern == "Opening half only":
            placements = ((0, 2),)
        else:
            placements = ((0, 4),)

        for start_index, end_index in placements:
            start_fraction = start_index / 4
            end_fraction = end_index / 4
            event_start = float(timing_seconds[start_index])
            event_end = float(timing_seconds[end_index])
            duration_quarters = quarter_duration * (
                end_fraction - start_fraction
            )
            if event_end <= event_start:
                continue
            events.append(
                {
                    "start_seconds": event_start,
                    "duration_seconds": event_end - event_start,
                    "start_quarter": start_quarter
                    + quarter_duration * start_fraction,
                    "duration_quarters": duration_quarters,
                    "midi_notes": midi_notes,
                    "measure": measure,
                }
            )
    return events


def estimate_key_mode_with_selected_chords(
    playback_events,
    suggestions,
    selected_options,
    enabled_measures=None,
    chord_patterns=None,
):
    """Estimate key and mode from melody plus the currently selected chords."""
    pitch_weights = [0.0] * 12
    for event in playback_events:
        duration = max(0.0, float(event["duration_seconds"]))
        for midi_number in event["midi_notes"]:
            pitch_weights[int(midi_number) % 12] += duration

    chord_events = _build_chord_playback_events(
        suggestions,
        selected_options,
        enabled_measures,
        chord_patterns,
    )
    for event in chord_events:
        note_weight = event["duration_seconds"] / len(event["midi_notes"])
        for midi_number in event["midi_notes"]:
            pitch_weights[int(midi_number) % 12] += note_weight

    if not any(pitch_weights):
        raise ValueError("No melody or selected chord notes are available.")
    return _rank_keys(pitch_weights)


def write_selected_chords_midi(
    file_path,
    suggestions,
    selected_options,
    enabled_measures,
    chord_patterns,
    output_path,
    include_melody=True,
    tempo_scale=1.0,
    metronome_events=(),
    include_click=False,
):
    """Export the chosen chord rhythm with or without the source melody."""
    if not np.isfinite(tempo_scale) or tempo_scale <= 0:
        raise ValueError("Export tempo scale must be a positive finite number.")
    chord_events = _build_chord_playback_events(
        suggestions,
        selected_options,
        enabled_measures,
        chord_patterns,
    )
    if not chord_events and not include_melody and not include_click:
        raise ValueError("Enable at least one measure with a suggested chord.")

    if include_melody and tempo_scale == 1.0 and not include_click:
        with open(file_path, "rb") as midi_file:
            midi_data = midi_file.read()
        fast_output = _append_piano_track(
            midi_data,
            suggestions,
            selected_options,
            enabled_measures,
            chord_patterns,
        )
        if fast_output is not None:
            with open(output_path, "wb") as midi_file:
                midi_file.write(fast_output)
            return

    source_score = converter.parse(file_path)
    if include_melody:
        score = source_score
    else:
        score = stream.Score()
        flattened = source_score.flatten()
        for element in flattened:
            if isinstance(element, (meter.TimeSignature, tempo.MetronomeMark)):
                score.insert(
                    float(element.offset),
                    copy.deepcopy(element),
                )

    _scale_score_tempo(score, tempo_scale)
    chord_track = stream.Part()
    chord_track.insert(0, instrument.Piano())
    for event in chord_events:
        chord_event = chord.Chord(event["midi_notes"])
        chord_event.duration.quarterLength = event["duration_quarters"]
        chord_track.insert(event["start_quarter"], chord_event)

    score.insert(0, chord_track)
    if include_click:
        click_track = _make_metronome_track(metronome_events)
        if click_track is not None:
            score.insert(0, click_track)
    score.makeMeasures(inPlace=True)
    score.write("midi", fp=output_path)


def _scale_score_tempo(score, tempo_scale):
    if tempo_scale == 1.0:
        return
    for mark in score.recurse().getElementsByClass(tempo.MetronomeMark):
        quarter_bpm = mark.getQuarterBPM()
        if quarter_bpm:
            mark.number = quarter_bpm * tempo_scale
            mark.referent = note.Note(quarterLength=1).duration


def _make_metronome_track(metronome_events):
    metronome_events = [
        event for event in metronome_events
        if "start_quarter" in event and event.get("duration_quarters", 0) > 0
    ]
    if not metronome_events:
        return None

    click_track = stream.Part()
    click_track.insert(0, instrument.Woodblock())
    for event in metronome_events:
        click = note.Note(76, quarterLength=event["duration_quarters"])
        click_track.insert(event["start_quarter"], click)
    return click_track


def write_selected_chords_musicxml(
    file_path,
    suggestions,
    selected_options,
    enabled_measures,
    chord_patterns,
    output_path,
    tempo_scale=1.0,
):
    """Export the source melody and selected chord accompaniment as a score."""
    if not np.isfinite(tempo_scale) or tempo_scale <= 0:
        raise ValueError("Export tempo scale must be a positive finite number.")
    chord_events = _build_chord_playback_events(
        suggestions,
        selected_options,
        enabled_measures,
        chord_patterns,
    )
    if not chord_events:
        raise ValueError("Enable at least one measure with a suggested chord.")

    score = converter.parse(file_path)
    _scale_score_tempo(score, tempo_scale)
    chord_track = stream.Part()
    chord_track.insert(0, instrument.Piano())
    for event in chord_events:
        chord_event = chord.Chord(event["midi_notes"])
        chord_event.duration.quarterLength = event["duration_quarters"]
        chord_track.insert(event["start_quarter"], chord_event)

    score.insert(0, chord_track)
    score.write("musicxml", fp=output_path)


def _write_accompaniment_with_music21(
    file_path, suggestions, selected_options, output_path
):
    """Fallback for unusual MIDI formats unsupported by the fast writer."""
    score = converter.parse(file_path)
    accompaniment = stream.Part()
    accompaniment.insert(0, instrument.Piano())

    for item in suggestions:
        options = item["options"]
        if not options:
            continue
        option_index = selected_options.get(item["measure"], 0)
        option_index = min(max(option_index, 0), len(options) - 1)
        selected = options[option_index]
        root_pitch_class = pitch.Pitch(selected["notes"][0]).pitchClass
        root_midi = 48 + root_pitch_class
        if root_midi > 55:
            root_midi -= 12
        midi_notes = [root_midi]
        for note_name in selected["notes"][1:]:
            note_pitch_class = pitch.Pitch(note_name).pitchClass
            midi_notes.append(
                midi_notes[-1] + (note_pitch_class - midi_notes[-1] % 12) % 12
            )
        chord_event = chord.Chord(midi_notes)
        chord_event.duration.quarterLength = (
            item["end_quarter"] - item["start_quarter"]
        )
        accompaniment.insert(item["start_quarter"], chord_event)

    score.insert(0, accompaniment)
    score.makeMeasures(inPlace=True)
    score.write("midi", fp=output_path)


def _chord_name(chord_event):
    if len(set(p.pitchClass for p in chord_event.pitches)) < 2:
        return None
    try:
        symbol = harmony.chordSymbolFromChord(chord_event)
        return symbol.figure
    except (exceptions21.Music21Exception, ValueError, TypeError, AttributeError):
        pitch_classes = sorted({p.pitchClass for p in chord_event.pitches})
        note_names = "-".join(PITCH_CLASS_NAMES[pitch_class] for pitch_class in pitch_classes)
        return f"{note_names} (unidentified chord)"


def _detect_chords(spans, tempo_boundaries, progress_callback=None):
    changes = {}
    for span_id, (start, end, _) in enumerate(spans):
        changes.setdefault(start, [[], []])[1].append(span_id)
        changes.setdefault(end, [[], []])[0].append(span_id)

    active = {}
    chord_cache = {}
    chords = []
    times = sorted(changes)
    for index, offset in enumerate(times[:-1]):
        if progress_callback and index and index % 500 == 0:
            progress_callback(
                f"Detecting chords: {index:,} of {len(times) - 1:,} time points…"
            )
        ending, starting = changes[offset]
        for span_id in ending:
            for event_pitch in spans[span_id][2]:
                midi_number = event_pitch.midi
                count, active_pitch = active[midi_number]
                if count == 1:
                    del active[midi_number]
                else:
                    active[midi_number] = (count - 1, active_pitch)
        for span_id in starting:
            for event_pitch in spans[span_id][2]:
                midi_number = event_pitch.midi
                count, active_pitch = active.get(midi_number, (0, event_pitch))
                active[midi_number] = (count + 1, active_pitch)

        next_offset = times[index + 1]
        if next_offset <= offset or not active:
            continue

        midi_notes = tuple(sorted(active))
        if midi_notes not in chord_cache:
            chord_event = chord.Chord(
                [active[midi_number][1] for midi_number in midi_notes]
            )
            name = _chord_name(chord_event)
            note_names = tuple(
                sorted({p.nameWithOctave for p in chord_event.pitches})
            )
            chord_cache[midi_notes] = (name, note_names)

        name, note_names = chord_cache[midi_notes]
        if name is None:
            continue
        timestamp = _seconds_at(offset, tempo_boundaries)
        end_seconds = _seconds_at(next_offset, tempo_boundaries)
        if (
            chords
            and chords[-1]["name"] == name
            and chords[-1]["notes"] == note_names
            and abs(chords[-1]["end_quarter"] - offset) < 0.0001
        ):
            chords[-1]["end_quarter"] = next_offset
            chords[-1]["duration"] += end_seconds - timestamp
        else:
            chords.append(
                {
                    "name": name,
                    "seconds": timestamp,
                    "duration": end_seconds - timestamp,
                    "notes": note_names,
                    "end_quarter": next_offset,
                }
            )

    for item in chords:
        item.pop("end_quarter")
    return chords


def analyze_midi(file_path, progress_callback=None):
    """Analyze a MIDI file and return key, note, and chord information."""
    if progress_callback:
        progress_callback("Opening MIDI file…")
    score = converter.parse(file_path)
    if progress_callback:
        progress_callback("Reading notes from all tracks…")
    flattened = score.flatten()
    events = []
    for event in flattened.notes:
        if isinstance(event, note.Note):
            events.append((event, (event.pitch,)))
        elif isinstance(event, chord.Chord):
            events.append((event, tuple(event.pitches)))
    events = [entry for entry in events if entry[1]]
    if not events:
        raise ValueError("This MIDI file does not contain any pitched notes.")

    if progress_callback:
        progress_callback(f"Counting {len(events):,} pitched events…")
    pitch_counts = Counter()
    pitch_weights = [0.0] * 12
    spans = []
    for event, event_pitches in events:
        duration = float(event.duration.quarterLength)
        if duration <= 0:
            duration = 1.0
        for event_pitch in event_pitches:
            pitch_counts[event_pitch.midi] += 1
            pitch_weights[event_pitch.pitchClass] += duration
        start = float(event.offset)
        spans.append((start, start + duration, event_pitches))

    if not any(pitch_weights):
        raise ValueError("No pitched notes could be read from this MIDI file.")

    if progress_callback:
        progress_callback("Estimating key and mode…")
    keys = _rank_keys(pitch_weights)
    boundaries = _tempo_boundaries(score)
    if progress_callback:
        progress_callback("Finding melody notes that fit diatonic chords…")
    chord_suggestions = _suggest_chords(
        spans,
        keys[0],
        _measure_length(score),
        boundaries,
    )
    if progress_callback:
        progress_callback(f"Detecting chords from {len(spans):,} note events…")
    chords = _detect_chords(spans, boundaries, progress_callback)
    playback_duration = _seconds_at(
        max(end for _, end, _ in spans), boundaries
    )
    final_quarter = max(end for _, end, _ in spans)
    metronome_events = []
    for quarter in range(int(np.ceil(final_quarter))):
        click_start = _seconds_at(quarter, boundaries)
        click_duration = min(0.05, playback_duration - click_start)
        if click_duration > 0:
            metronome_events.append(
                {
                    "start_seconds": click_start,
                    "duration_seconds": click_duration,
                    "start_quarter": quarter,
                    "duration_quarters": 0.1,
                    "midi_notes": [],
                    "is_click": True,
                }
            )
    base_tempo = next(
        (
            float(mark.getQuarterBPM())
            for _, _, mark in boundaries
            if mark is not None and mark.getQuarterBPM()
        ),
        120.0,
    )
    playback_events = [
        {
            "start_seconds": _seconds_at(start, boundaries),
            "duration_seconds": (
                _seconds_at(end, boundaries) - _seconds_at(start, boundaries)
            ),
            "midi_notes": [event_pitch.midi for event_pitch in event_pitches],
        }
        for start, end, event_pitches in spans
    ]

    pitch_summary = [
        {
            "midi": midi_number,
            "name": pitch.Pitch(midi=midi_number).nameWithOctave,
            "count": count,
        }
        for midi_number, count in sorted(pitch_counts.items())
    ]

    result = {
        "keys": keys,
        "chords": chords,
        "chord_suggestions": chord_suggestions,
        "playback_duration": playback_duration,
        "playback_events": playback_events,
        "metronome_events": metronome_events,
        "base_tempo": base_tempo,
        "notes": pitch_summary,
        "pitch_classes": [
            PITCH_CLASS_NAMES[index]
            for index, weight in enumerate(pitch_weights)
            if weight > 0
        ],
    }
    if progress_callback:
        progress_callback(
            f"Analysis finished: {len(pitch_summary):,} distinct pitches, "
            f"{len(chords):,} chord events, "
            f"{len(chord_suggestions):,} chord suggestion measures."
        )
    return result
