"""Voice-over for the graph's Voice-over node. No LLM: TTS for the voice, Whisper for the word timings.

  voice_over        one TTS clip per beat + word timings (Whisper) cut into caption phrases
  concat_audio      joins the clips with each scene's pause
"""

import hashlib
import json
import os
import re
import wave
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from storysmith_agent import style
from storysmith_agent.models import Script

load_dotenv()
client = OpenAI()

SAMPLE_RATE = 24_000          # OpenAI "pcm" audio: 24 kHz, 16-bit, mono
PAUSE_S = 0.3                 # silence after each beat
VOICE_STYLE = "Calm, clear, neutral explainer. Medium pace."
# The closing is delivered differently from the rest (style_guide.md): it lands
ROLE_STYLES = {
    "outro": "Slower and warmer, reflective, like closing a conversation. Leave a short pause before the final "
             "question, and ask it as a genuine open question to the listener, with rising intonation.",
}
END_HOLD_S = 2.5              # silence after the last beat: the closing question stays on screen

Word = tuple[str, float, float]          # text, start, end (seconds from the start of the clip)
Voice = dict[int, tuple[Path, float, list[list[Word]]]]   # beat id -> (audio file, scene duration, caption phrases)


def word_count(script: Script) -> int:
    return sum(len(b.text.split()) for b in script.beats)


# ---------- voice-over + word timings ----------
def clip_path(text: str, audio_dir: Path, style: str = VOICE_STYLE) -> Path:
    """Where the clip of this text, said this way, is cached."""
    cache_key = text if style == VOICE_STYLE else f"{style}\n{text}"
    return audio_dir / f"{hashlib.sha1(cache_key.encode()).hexdigest()[:12]}.wav"


def speak(text: str, audio_dir: Path, style: str = VOICE_STYLE) -> Path:
    """TTS for one beat. Cached by text (and delivery), so a re-run doesn't pay for the same audio twice."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    path = clip_path(text, audio_dir, style)
    if not path.exists():
        with client.audio.speech.with_streaming_response.create(
            model=os.environ["TTS_MODEL"],
            voice=os.environ["TTS_VOICE"],
            input=text,
            response_format="pcm",
            instructions=style,
        ) as response:
            pcm = response.read()
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
    return path


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def word_timings(path: Path) -> list[Word]:
    """When each word is spoken, from Whisper. Cached next to the audio file. Empty list if it fails."""
    cache = path.with_suffix(".words.json")
    if cache.exists():
        return [tuple(w) for w in json.loads(cache.read_text())]
    try:
        with open(path, "rb") as f:
            result = client.audio.transcriptions.create(
                model="whisper-1", file=f, response_format="verbose_json", timestamp_granularities=["word"],
            )
        words = [(w.word, w.start, w.end) for w in result.words]
    except Exception as e:  # captions then fall back to an even split of the clip
        print(f"  [captions] word timings failed for {path.name}: {e}")
        return []
    cache.write_text(json.dumps(words))
    return words


def make_phrases(text: str, timed: list[Word], duration: float) -> list[list[Word]]:
    """Gives each word of the script a time, then cuts the beat into short phrases for the captions."""
    original = text.split()
    if timed and len(timed) == len(original):
        words = [(o, s, e) for o, (_, s, e) in zip(original, timed)]
    elif timed:  # counts differ (numbers, hyphens): map by position
        n = len(timed) - 1
        words = []
        for i, o in enumerate(original):
            _, s, e = timed[round(i * n / max(1, len(original) - 1))]
            words.append((o, s, e))
    else:        # no timings: split the clip in proportion to word length
        total = sum(len(o) + 1 for o in original)
        t, words = 0.0, []
        for o in original:
            d = duration * (len(o) + 1) / total
            words.append((o, t, t + d))
            t += d

    return caption_phrases(words)


# Captions break only at the end of a sentence or a full clause (style_guide.md): a screenshot of one caption must
# not mean something else. A clause too long for the caption box is split at a comma or before a linking word,
# never right after a word that needs the next one ("not", "a", "the", "of"...).
MAX_WORDS = 12                     # three caption lines
LINKS = {"while", "but", "because", "which", "that", "where", "when", "with", "as", "so", "citing",
         "although", "though", "after", "before", "since", "until", "including", "who", "except", "unlike",
         "whereas", "despite", "instead", "followed", "compared", "rather"}
NEEDS_NEXT = {"not", "no", "never", "a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "from", "is", "are",
              "was", "were", "its", "their", "his", "her", "and", "or", "but", "with", "between", "under", "than",
              "very", "more", "most", "less", "this", "that", "these", "those", "it", "it’s", "it's",
              "every", "each", "all", "any", "some", "both", "many", "much", "few", "about", "nearly", "almost",
              "around", "over", "under", "only", "single", "own", "such", "per",
              # a subject needs its verb, and a source what it says: "they / cite", "says / the resolution"
              "they", "we", "he", "she", "i", "you", "says", "say", "said", "argues", "claims", "states", "calls",
              "insists", "denies", "warns", "according"}


NEGATIONS = {"not", "no", "never", "nor", "neither", "without"}   # never the first word of a caption


def bare(word: str) -> str:
    return word.lower().strip(".,;:!?\"“”()")


def split_long(part: list[Word]) -> list[list[Word]]:
    if len(part) <= MAX_WORDS:
        return [part]
    middle = len(part) / 2

    def score(i):   # break before part[i]: prefer a comma, then a linking word, near the middle
        prev, nxt = part[i - 1][0], bare(part[i][0])
        if bare(prev) in NEEDS_NEXT or nxt in NEGATIONS:
            return None
        bonus = 0 if prev.endswith(",") else 4 if nxt in LINKS else 9
        return bonus + abs(i - middle) / 2
    options = [(score(i), i) for i in range(3, len(part) - 2) if score(i) is not None]
    cut = min(options)[1] if options else round(middle)
    return split_long(part[:cut]) + split_long(part[cut:])


def caption_phrases(words: list[Word]) -> list[list[Word]]:
    split = []   # "met—then" is two words: an em dash between words ends a clause. An en dash joins a name or a
    for text, start, end in words:   # range ("Middle East–North Africa", "1914–1918"): one word, no break
        m = re.match(r"(.*?\w)(—)(\w.*)", text)
        head, dash, tail = m.groups() if m else (text, "", "")
        if tail and bare(tail.split()[0]) not in NEGATIONS:   # "Front—not" stays one word: no break before "not"
            middle = start + (end - start) * len(head) / max(1, len(head) + len(tail))
            split += [(head + dash, start, middle), (tail, middle, end)]
        else:
            split.append((text, start, end))
    words = split
    clauses, current = [], []
    for word in words:
        current.append(word)
        if word[0][-1] in ".;:!?" or word[0].endswith("—") or word[0] in ("–", "-"):   # a spaced dash: a clause end
            clauses.append(current)
            current = []
    if current:
        clauses.append(current)
    phrases = []
    for clause in clauses:
        phrases += split_long(clause)
    merged = []   # a very short phrase joins its neighbour when they fit together
    for ph in phrases:
        if merged and (len(ph) <= 2 or len(merged[-1]) <= 2) and len(merged[-1]) + len(ph) <= MAX_WORDS:
            merged[-1] = merged[-1] + ph
        else:
            merged.append(ph)
    return merged


def delivery(beat, style_name: str = style.DEFAULT) -> str:
    """How this beat is said: a style may set its own voice; otherwise the defaults above."""
    s = style.settings(style_name)
    roles = {**ROLE_STYLES, **({"outro": s["outro_voice"]} if "outro_voice" in s else {})}
    return roles.get(beat.role, s.get("voice", VOICE_STYLE))


def caption_report(script: Script, audio_dir: Path, style_name: str = style.DEFAULT) -> tuple[int, int]:
    """(beats with no word timings, beats whose timings don't count the same words as the script), read from the
    cache only: no TTS or Whisper call. No timings -> captions split evenly; other count -> mapped by position."""
    missing = mismatched = 0
    for beat in script.beats:
        cache = clip_path(beat.text, audio_dir, delivery(beat, style_name)).with_suffix(".words.json")
        if not cache.exists():
            missing += 1
        elif len(json.loads(cache.read_text())) != len(beat.text.split()):
            mismatched += 1
    return missing, mismatched


def voice_over(script: Script, audio_dir: Path, style_name: str = style.DEFAULT) -> Voice:
    voice = {}
    for beat in script.beats:
        path = speak(beat.text, audio_dir, delivery(beat, style_name))
        seconds = wav_seconds(path)
        hold = END_HOLD_S if beat is script.beats[-1] else PAUSE_S
        voice[beat.id] = (path, seconds + hold, make_phrases(beat.text, word_timings(path), seconds))
    return voice


# ---------- audio assembly ----------
def concat_audio(clips: list[tuple[Path, float]], out_path: Path) -> Path:
    """Joins the clips, padding each with silence so it lasts exactly its scene's duration."""
    with wave.open(str(out_path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        for path, duration in clips:
            with wave.open(str(path)) as w:
                frames = w.readframes(w.getnframes())
            pad = max(0, round(duration * SAMPLE_RATE) - len(frames) // 2)
            out.writeframes(frames + b"\x00\x00" * pad)
    return out_path
