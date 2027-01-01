# sutur · سطور

**Captions that fit, in any script. Arabic first.**

[![PyPI](https://img.shields.io/pypi/v/sutur)](https://pypi.org/project/sutur/)
[![Python versions](https://img.shields.io/pypi/pyversions/sutur)](https://pypi.org/project/sutur/)
[![Downloads](https://img.shields.io/pypi/dm/sutur)](https://pypi.org/project/sutur/)
[![ci](https://github.com/yehiasakr/sutur/actions/workflows/ci.yml/badge.svg)](https://github.com/yehiasakr/sutur/actions/workflows/ci.yml)

sutur is the name this library ships under from 2.0.0. It was called satar
(سطر) up to 0.1.7; the command, the package and the import are all `sutur`
now, and nothing else about the tool changed with the name.

`sutur` (سطور, "lines") breaks text into lines that actually fit the frame,
writes an ASS subtitle file that ffmpeg can shape and burn, and runs the burn
for you. One command takes a text file and a video to a captioned video, with
the letters joined, the direction right, and the text inside the safe area.

2.0.0 sets captions in any script the machine has a font for. Each caption is
measured in a face chosen from its own characters and carries its own base
direction, so one subtitle file can hold an Arabic caption, a Hebrew caption
and an English one and every one of them reads correctly. Verified here, with
the width libass draws checked against the width sutur measured: **Arabic,
Hebrew, Cyrillic, Greek, Devanagari, Chinese and Japanese**, and in Latin
script **English, French, German and Spanish**, each against the rules its own
typography needs. Thai is not supported: it has no spaces between words, so
breaking it needs a dictionary. See [Scripts](#scripts) and
[Known limits](#known-limits).

The Arabic is still the headline, because it is the hardest case and the one
this library was written for: joined letters measured as they are drawn, a `%`
that comes out the same size as the digits beside it, and a caption that opens
with a number still reading right to left.

```bash
sutur burn clip.mp4 -o captioned.mp4 --text script.txt --preset reels
```

Three things it handles that a plain character count does not:

- **Breaks on words, by width.** Every line is measured with the real font at
  the size it will be drawn, so `12.5%` and `BNP Paribas` take the room they
  take, not the room their letter count suggests. Arabic letters join, so a
  word is roughly half as wide as the same letters drawn separately; counting
  characters gets this wrong twice.
- **Keeps the safe area.** Presets for the four frames that matter
  (1080x1920, 1080x1350, 1080x1080, 1920x1080) with margins that clear the
  platform's own interface, scaled to any other frame size.
- **Writes ASS that renders.** `WrapStyle: 2` so libass keeps our breaks,
  logical-order text so fribidi and HarfBuzz do the bidi and the shaping, and
  braces escaped. No pre-shaping, no reversing strings by hand.

| The usual recipe: `textwrap` on a character count | With `sutur` |
|---|---|
| ![before](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/before-small.png) | ![after](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/after-small.png) |
| Runs off both edges, and the `%` is drawn twice the size of the digits around it. | Inside the safe area, one size for the whole line. |

![a 3.5 second loop of the demo clip](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/demo.gif)

The loop above is `docs/demo.mp4`, fifteen seconds at 1080x1920 burned with
`sutur burn` from [`examples/demo.txt`](https://raw.githubusercontent.com/yehiasakr/sutur/main/examples/demo.txt). The subtitle file
it used is [`docs/demo.ass`](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/demo.ass), and
[`docs/make_assets.sh`](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/make_assets.sh) regenerates all of it.

The pictures and the loop are set in Noto Sans Arabic, the face sutur falls
back to when none of Cairo, Almarai, IBM Plex Sans Arabic or Tajawal is
installed. Noto Sans Arabic has no `%` and no Latin, so the `%` in these
pictures is a borrowed glyph; the "before" picture shows it at the size libass
chose for the borrowed face, and the "after" picture shows it pinned to the
caption's size, which is what sutur does by default from 2.0.0.

## Scripts

A caption is set by its own characters, not by the file's.

| script | face sutur picks | measured / drawn |
|---|---|---|
| Arabic | Noto Sans Arabic, Cairo, Almarai, IBM Plex Sans Arabic, Tajawal | 1.002 |
| Hebrew | Noto Sans Hebrew, Noto Serif Hebrew, David CLM | 0.992 |
| Devanagari | Noto Sans Devanagari, Noto Serif Devanagari, Mukta | 1.003 |
| Cyrillic | Noto Sans, PT Sans, Roboto, DejaVu Sans | 0.985 |
| Greek | Noto Sans, Noto Serif, DejaVu Sans | 0.988 |
| Latin | Noto Sans, Noto Serif, DejaVu Sans, Liberation Sans | 0.986 |
| Chinese, Japanese | Noto Sans CJK, Source Han Sans, Droid Sans Fallback | 0.997 |

The last column is the width ffmpeg's libass drew divided by the width sutur
measured, at 64 px, on one Linux box with ffmpeg 8.1.3 and those faces. The
tests assert 0.93 to 1.04.

Three rules make it work:

- **The direction is the caption's, not the line's.** Each caption's direction
  comes from its own first strong character, and every line of that caption
  carries it: U+202B ... U+202C for a caption that reads right to left,
  U+202A ... U+202C for one that reads left to right. A wrapped Arabic caption
  whose last line is a Latin name is still an Arabic caption; a Latin caption
  whose second line opens with Arabic stays left to right, where libass on its
  own would flip that line under it.
- **The face is chosen from the caption's script.** Tier one is type drawn for
  that script, tier two a general face that happens to carry it, tier three
  whatever fontconfig lists for the language. Within the first tier that has
  an installed face, the face that borrows the fewest glyphs wins. A mixed
  Arabic and Latin caption stays on one Arabic-designed face when that face
  has the Latin, because one face at one size is the point.
- **One em size across faces.** A face drawn for Arabic is sized differently
  by libass than a Latin one, so the ASS `Fontsize` differs per face; the em
  drawn is the same. A caption in another face names it on its own event with
  `\fn` and `\fs`.

```bash
$ sutur build mixed.srt -o mixed.ass --preset wide
mixed.ass: 7 captions, 1920x1080, Noto Sans 52px
faces used: Droid Sans Fallback, Noto Sans, Noto Sans Arabic, Noto Sans
Devanagari, Noto Sans Hebrew
```

### The Latin-script languages

English, French, German and Spanish share a script and not much else, so each
is checked against the rule that matters to it:

| language | what is checked |
|---|---|
| German | `ß` and the umlauts survive the wrap, and a compound longer than the frame (`Geschwindigkeitsbegrenzung`, `Rechtsschutzversicherung`) is split across lines without overflowing the safe area and without leaving a single-character line. Every other word stays whole. |
| French | a line never ends before `! ? : ;` or `»`, never starts with `»`, and never breaks inside a guillemet pair or inside `l'économie`. The narrow no-break space (U+202F) French puts before `! ? : ;` and inside `« »` is kept as a character, not flattened to a space, so the line breaks where the writer meant. |
| Spanish | `ñ`, `¿` and `¡`, and no line ever ends on `¿` or `¡`: the opener stays with the word it opens, even when the writer left a space after it. |
| English | a long URL breaks at its own slashes and hyphens rather than mid-word, and a quoted phrase keeps its words. |

A Latin name inside an Arabic or Hebrew caption is the exception, and stays in
one piece: `BNP Paribas` is a name, and a caption in Arabic does not break
between its two words. That is the only case where consecutive Latin words are
glued together; in a Latin, Cyrillic or Greek caption the words break on their
spaces like any other script.

Chinese, Japanese and Thai have no spaces between words, so they cannot be
broken on spaces. Han and kana captions are broken between characters, which
is how a CJK caption is set, and the line still fits the frame. Thai is
reported and left out of 2.0.0: its words end inside a run of characters, and
finding those ends needs a dictionary or ICU.

## Install

```bash
pip install sutur
```

That is the whole install: the library, the `sutur` command, the line breaker
and the ASS writer. Nothing else is needed to caption a video from a text file,
an SRT or a VTT.

Transcription and translation are optional extras, because they pull in an
engine and models that the rest of the library never touches:

```bash
pip install "sutur[transcribe]"   # audio or video to subtitles
pip install "sutur[translate]"    # a subtitle file into another language
pip install "sutur[ui]"           # all of it, plus the local page
```

To work from a checkout instead of the release:

```bash
git clone https://github.com/yehiasakr/sutur.git
cd sutur
pip install -e .
```

Requirements:

- Python 3.10 or newer.
- Pillow (`pip` brings it in). It needs the Raqm layout engine, which every
  recent Pillow wheel includes; without it sutur falls back to estimated
  widths and says so.
- `ffmpeg` with `libass`, `libfribidi` and `libharfbuzz` for burning. Any
  distro build has them; `ffmpeg -version | head -1` shows the configuration.
- A font for the script you are captioning. `sutur fonts` lists what
  fontconfig can see for Arabic. Noto Sans Arabic, Cairo, Almarai and IBM Plex
  Sans Arabic all work; Noto Sans Hebrew, Noto Sans Devanagari, Noto Sans (for
  Cyrillic and Greek) and any CJK face cover the other scripts sutur verifies.
  `fonts-noto-core` on Debian or Ubuntu brings most of them.

## Three worked examples

### 1. A text file and a vertical video

```bash
sutur burn clip.mp4 -o captioned.mp4 --text script.txt --preset reels
```

```
captioned.mp4: 5 captions burned, 1080x1920
subtitle file kept at captioned.ass
```

The text is split into sentences, grouped into captions that fit three lines,
and spread across the video's duration in proportion to how much each one
says. The generated `.ass` is kept next to the output so you can look at it,
edit it, or burn it again without redoing the work.

Before and after, same text, same font, same frame: see the two pictures
above. The "before" one is `docs/naive_wrap.py`, which wraps on 40 characters
the way most people start out.

### 2. An SRT that already exists

```bash
sutur build subtitles.srt -o captions.ass --preset feed
sutur burn clip.mp4 -o captioned.mp4 --ass captions.ass
```

Timings are kept; the line breaks are redone for a 1080x1350 frame. A cue
whose text needs more than three lines is split into consecutive cues
with the time divided by how much text each one carries, instead of showing
four lines at once. Inline `<i>` and `{\an8}` markup from the source file is
dropped rather than printed.

A cue sutur cannot read stops the run instead of disappearing: a timestamp it
cannot parse, a minute or second field past 59, or an end before its start
exits 2 and names the cue and the line, for SRT and VTT alike. 0.1.6 skipped
the block and exited 0, which put the loss somewhere nobody looks.

### 3. Just the lines, in Python

```python
from sutur import Measurer, wrap

measurer = Measurer.from_family("Noto Sans Arabic", em_px=64)
for line in wrap("في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس.",
                 measurer, max_width=848):
    print(f"{measurer.width(line):6.0f}  {line}")
```

```
   738  في الشهر الأول من الحرب،
   794  فقد الاقتصاد المصري 12.5%
   710  من عائدات قناة السويس.
```

Or from the shell:

```bash
sutur break "في الشهر الأول من الحرب، فقد الاقتصاد المصري 12.5% من عائدات قناة السويس." --preset reels
```

## Transcription

`sutur transcribe` writes subtitles from a video or audio file, with Whisper
running locally on your own CPU. No account, no key, no service:

```bash
pip install "sutur[transcribe]"
sutur transcribe interview.mp4 -o interview.srt
```

The first run downloads the model once and nothing else leaves the machine
after that. The default is `small`, because `base` is not usable on real
Arabic audio: measured, `base` got 100% of the words wrong on one clean
recording and 92% on another, where `small` got 38% and 55%. `--model` takes
another one when the clip is worth it:

| `--model` | download | roughly |
|---|---|---|
| `tiny` | 75 MB | quick, rough |
| `base` | 145 MB | fast, and wrong on real Arabic audio: see the accuracy table |
| `small` (default) | 484 MB | the first thing that produces usable text |
| `medium` | 1.5 GB | the fallback when `small` hears nothing; slow on a CPU |
| `large-v3` | 3.1 GB | slower still |
| `large-v3-turbo` | 1.6 GB | the accuracy choice for dialectal footage; see the measured table below |

Measured here, on one CPU core, with the Arabic voice `ar_JO-kareem-medium`
reading "في الشهر الأول من الحرب، فقد الاقتصاد المصري اثني عشر بالمئة من
عائدات قناة السويس": 9.64 seconds of speech, `base`, 2.4 seconds to load the
model and **1.5 seconds to transcribe it**, language detected as `ar` at 0.99.
That is about six times faster than real time on a single core, so a ten-minute
clip is a couple of minutes of CPU. The words came back right except one:
"اثني عشر" was heard as "وثنين عشر". Arabic numbers are where a small model
shows its limits; `--model small` is the first thing to try.

```bash
sutur transcribe interview.mp4 -o interview.srt --lang ar      # force Arabic
sutur transcribe interview.mp4 -o interview.srt --model small  # a bigger model
sutur transcribe interview.mp4 -o interview.srt --docx interview.docx
```

**What this gives you is a draft to correct against the audio, not a finished
transcript.** Read it beside the recording before it goes anywhere.

The first run downloads the `small` model once, 484 MB, and after that the
machine works offline. If `small` finds nothing in a file that clearly has
sound, sutur says so, gets the `medium` model once (about 1.5 GB) and tries
again, without you passing a flag. It is the difference between an empty subtitle file and a usable one on
real footage; on a clean recording it never triggers.

The language is detected unless `--lang` names one. `--docx` writes the speech
as a Word file: a heading with the file name, the language and the date, then a
table with the timecode of each line and the line itself, so a producer can
read it, mark it up and send it on.

Whisper's timings are kept as they come out of the engine; sutur does not
re-spread them. What it does is re-break the lines with the same engine that
wraps every other caption: the face is chosen from each line's own characters,
a right-to-left line carries its own direction, and the width is measured the
way libass draws it. A segment that needs more lines than the frame allows is
cut only at the start of a word Whisper timed. When there are no word times to
cut on, the segment stays one cue: a long caption is better than a made-up
timecode.

The whole thing is an optional extra. Without it `sutur` works exactly as
before, and `sutur transcribe` says so and names the command to run:

```
sutur: transcription needs the optional engine, which is not installed: pip install "sutur[transcribe]"
```

### Who is speaking

An interview has two voices, and a transcript that does not say which one is
talking is half a transcript. `--diarize` puts a name on every line, with a
second optional extra:

```bash
pip install "sutur[diarize]"
sutur transcribe interview.mp4 -o interview.srt --docx interview.docx --ass interview.ass --diarize
```

The name goes on its own line above the text, so it never takes width from the
caption, and it appears where the voice changes rather than on every caption of
the same speech. `--speaker-name 1=نورة --speaker-name 2=كريم` replaces
`Speaker 1` and `Speaker 2` with the real names, numbered in the order the
voices are first heard. `--speakers 2` says how many voices to expect, which is
steadier on a short recording than letting the engine decide.

The labels are in the SRT, in the ASS written by `--ass` or by `sutur build`,
and in the Word file as a bold prefix. Whisper's timings are untouched: the
diarization decides the name, never the cut.

Measured here on one CPU core, with two Egyptian voices joined into a four-turn
conversation of 19.9 seconds: exactly two speakers found, four turns, boundaries
0.15 s, 0.02 s and 0.24 s from the real joins, in 2.3 seconds. Five of six
single-voice clips came back as one speaker. The sixth, a four-second drama
scene with what sounds like two voices at once, came back as two.

The guards are there because a caption is read, not analysed. A segment is
never split between speakers, however the diarization cuts it. A segment
shorter than five seconds keeps the previous speaker unless the overlap is
decisive, so an interjection does not flip the name and flip it back. A run of
one voice between two runs of another, shorter than five seconds, is absorbed
by its neighbours. A segment with no speech under it takes the speaker of the
nearest segment that has one.

The two models are 6.9 MB and 39.6 MB, from the sherpa-onnx releases, and are
downloaded once to `~/.local/share/sutur/models/diarize` (or under
`$XDG_DATA_HOME`), with the download named before it starts. The engine is
Apache-2.0 and needs no account. Without the extra, `--diarize` stops in the
first second and says what to install, rather than after a long file has been
transcribed.

## Translation

`sutur translate` translates a subtitle file with CTranslate2, on your own
machine. No account, no key, nothing sent anywhere:

```bash
pip install "sutur[translate]"
sutur translate interview.srt --to en -o interview-en.srt
```

The language packages download once (about 94 MB for Arabic to English, 81 MB
for English to French, 159 MB for English to German) into
`~/.local/share/sutur/models`, and after that the machine is offline as far as
translation goes. The packages are the ones published in the Argos package
index, which is what the models are; a direct package is used when the index
has one, and otherwise the path goes through English, which is how Arabic
reaches French, Spanish and German.

**The timing never moves.** Each translated cue keeps the original's start and
end to the millisecond. What changes is the wrapping: a translated line is a
different length, so it is broken again by the same engine as every other
caption, in the face its own characters need, and never squeezed into the
original's line breaks. When a translation needs more lines than the frame
allows, every line is kept and the command says how many cues that happened to,
because a translation with a line missing is worse than a line too many.

`--docx` writes the original and the translation in adjacent columns, one row
per cue, so the translation can be checked against what was actually said
before it goes anywhere.

### What is proven

These pairs were run here, on this machine, with the sentence

> لم يبق في القرية سوى عشرة بيوت، وثلاثة منها بلا سقف.

| to | output |
|---|---|
| `en` | There are only ten houses left in the village, three without roof. |
| `fr` | Il ne reste que dix maisons dans le village, trois sans toit. |
| `es` | Sólo quedan diez casas en el pueblo, tres sin techo. |
| `de` | Es gibt nur noch zehn Häuser im Dorf, drei ohne Dach. |
| `en` to `ar` | هناك عشرة منازل فقط في القرية، ثلاثة بدون سقف. |

All four read naturally. The English drops an article, which is the kind of
thing this size of model does and a reader fixes in the Word file.

### Accuracy on real audio, measured

Two Quran recitations from Wikimedia Commons, CC BY-SA 4.0, clean recordings of
a single male voice, with the text published and exact: Surah Al-Qadr (39 s,
34 words) and Surah At-Tin (52 s, 38 words). Word error rate against the
published text, diacritics and punctuation stripped, one core, int8:

| model | Al-Qadr | At-Tin |
|---|---|---|
| `base` | **100%** | **92%** |
| `small` | **38%** | **55%** |

What that looks like. Al-Qadr with `base`: "بس اللي يرح من الرحيم إن ما أنصلنا
وصلي لي لتنزققة" for "بسم الله الرحمن الرحيم إنا أنزلناه في ليلة القدر". With
`small` the same verse comes back as "بسم الله الرحمن الرحيم إن أنزلناه في ليلة
قدر", which is one preposition away from right.

So: **`base` is not usable on real Arabic audio, and `small` is a rough draft,
not a transcript.** The clean studio voice in the example above is a text to
speech voice, and that is the one case where `base` is nearly perfect. Recited
Arabic is the hardest end of the range (elongation, a melodic line, room
reverb), and ordinary speech will land somewhere between the two, but nobody
should read a `base` transcript of real footage as finished work.

That is why the fallback to `small` exists, and why the Word file puts the
original beside the translation: a person has to read it against the audio
before it goes anywhere.

### Dialectal Arabic, measured

Recited Quran is the hardest end of the range. Ordinary Egyptian dialect is
what a documentary actually sounds like, so it was measured too: nine clips of
spontaneous Egyptian speech from the Egypt test split of
[Casablanca](https://huggingface.co/datasets/UBC-NLP/Casablanca) (UBC-NLP,
CC BY-NC-ND 4.0), 4 to 7 seconds each, 50.7 seconds in all, each with a human
transcript, one CPU core, int8, the same settings sutur uses:

| model | WER | CER | time for 50.7 s | faster than real time |
|---|---|---|---|---|
| `small` | **59.6%** | 28.7% | 38.2 s | 1.3x |
| `large-v3-turbo` | **42.4%** | 17.6% | 62.0 s | 0.8x |

Turbo is better on all nine clips, 17.2 points of word error, which is 29%
fewer errors, and character error nearly halved, for 1.6 times the compute. On
a dialectal interview that is the difference between a draft you rewrite and a
draft you correct. The public
[Open Universal Arabic ASR Leaderboard](https://arxiv.org/abs/2412.13788) puts
the same two models 52% and 33% apart across five multi-dialect test sets,
which is the same gap in the other direction.

`small` stays the default because it is what a laptop finishes a ten-minute
clip with. Reach for `large-v3-turbo` when the footage is dialectal, which is
most footage:

```bash
sutur transcribe interview.mp4 -o interview.srt --model large-v3-turbo
```

`--model` also takes any CTranslate2 Whisper repository on the Hugging Face
hub, which is how a machine with little memory can run turbo at int8:
`--model Zoont/faster-whisper-large-v3-turbo-int8-ct2` is 814 MB and needs
about a gigabyte of RAM, where the 1.6 GB float16 conversion needs two.

### A glossary, for names and places

The engine guesses at names. A glossary overrides the guess: a plain text file of
`source = target` pairs, applied to every cue.

```
# names and places that must not be guessed at
قناة السويس = Suez Canal
```

```bash
sutur translate interview.srt --to en -o interview-en.srt --terms names.tsv
```

The source term is taken out of the sentence before the engine sees it and the
target term is written in afterwards, so the engine cannot guess at it at all.
Matching is whole-term and case-sensitive: "قناة السويس" is replaced, "قناة" on
its own is not. The timing does not move, and the Word file shows the corrected
line beside the original.

Same sentence, with and without the glossary:

| | |
|---|---|
| no glossary | In the first month of the war, the Egyptian economy lost 12 percent of the Soyce Channel revenues. |
| with `قناة السويس = Suez Canal` | In the first month of the war, the Egyptian economy lost twelve percent of the proceeds of Suez Canal. |

Keep the list to names, places and set phrases. A long clause masked out of a
sentence can pull the grammar with it, because the engine is translating
around a hole; a noun phrase it cannot see is exactly what it is there for.

### Known limitation: names and places

The translation models carry no dictionary of proper nouns, so a name they
have not seen comes out wrong, and because the French, Spanish and German paths pivot through
English, one English mistake reaches all of them. Found here with "قناة
السويس", which should be "Suez Canal" and came back as "Soyce Channel" in
English, French and German and "Canal de la Soya" in Spanish. The rest of that
sentence, numbers included, was right.

That is the one thing to check before a translation goes anywhere. A glossary
is the fix for the names you know are coming; for the rest, read it against the
original in the Word file.

## A page instead of a command

```bash
pip install "sutur[ui]"
sutur ui
```

That starts a server on this computer and opens a page at
http://127.0.0.1:8765/. Drag in a video or a subtitle file, choose a language,
press start, and download the subtitles and the Word file when it finishes. It
is the same chain as the commands above, with the same defaults, and the page
tells you which step it is on and roughly how long is left.

The page is in Arabic and in English. An Arabic browser gets the Arabic page,
laid out right to left, and the switch at the top of the page changes it either
way; the errors are written in the same language as the page, not machine
translated from English.

The page lets you pick the speech model: `small` is the default with its 484 MB
download, `medium` is about 1.5 GB and wants several GB of memory, `large-v3`
is about 3.1 GB and wants more. Bigger is slower; on a machine without the
memory the model fails with a message that says so and names the smaller one,
rather than falling back on its own.

Nothing is uploaded anywhere: the server listens on 127.0.0.1 only, the files
never leave the machine, and once the model and language packs are on disk it
works with the network off. `--port` changes the port, `--no-browser` starts it
without opening a window.

The `ui` extra is the two engines together: **461 MB** in a fresh virtual
environment, measured, which is faster-whisper's dependencies plus CTranslate2
and numpy. The page itself is standard library, so it adds nothing of its own.

![the Arabic page after a run](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/ui-arabic.png)

*The Arabic page after a run: the original transcript, the translation and the Word file.*

![the English page](https://raw.githubusercontent.com/yehiasakr/sutur/main/docs/ui-english.png)

*The English page, before a file is dropped.*

## In Claude Desktop and Claude Code

```bash
pip install "sutur-mcp[all]"
```

`sutur-mcp` is a separate package: a Model Context Protocol server that runs on
this computer and gives Claude Desktop and Claude Code the four things above as
tools - transcribe, build a measured subtitle file, burn it in, translate -
plus a list of the frame presets. It depends on sutur rather than the other way
round, so installing sutur stays as light as it was, and nothing is hosted and
nothing needs a key.

```json
{
  "mcpServers": {
    "sutur": {
      "command": "sutur-mcp",
      "args": []
    }
  }
}
```

That block goes in Claude Desktop's `claude_desktop_config.json` (Settings →
Developer → Edit Config). In Claude Code, one command adds it:

```bash
claude mcp add --transport stdio sutur -- sutur-mcp
```

The tools write only the paths a call names and will not replace an existing
file unless told to. The [sutur-mcp page](https://yehiasakr.github.io/sutur/mcp.html)
and the [package README](https://pypi.org/project/sutur-mcp/) carry the rest.

## Frame presets

| preset | frame | margins L / R / T / B | text | lines |
|---|---|---|---|---|
| `reels` | 1080x1920 | 84 / 148 / 200 / 380 | 64 px | 3 |
| `feed` | 1080x1350 | 72 / 72 / 140 / 220 | 56 px | 3 |
| `square` | 1080x1080 | 72 / 72 / 120 / 150 | 54 px | 2 |
| `wide` | 1920x1080 | 120 / 120 / 60 / 96 | 52 px | 2 |

The text size is the size on screen: 64 px means the font's em square is 64
pixels tall, whatever font you pick. sutur converts that to the ASS
`Fontsize` the font actually needs (see below).

The margins clear the interface these platforms draw over the picture: the
caption bar and buttons at the bottom of Reels and TikTok, the action rail on
the right (which is why the right margin on `reels` is wider than the left),
the progress bar on a YouTube player. They are pragmatic defaults, not
published platform specs, and every one can be overridden with
`--margin-bottom`, `--margin-left`, `--margin-right`, `--font-size` or
`--max-lines`.

Any other frame size works too: `--size 720x1280` with `--preset reels` lays
the captions out for that frame, margins and text scaled to match. On `burn`
the video is scaled to `--size` as well.

## Command line

```
sutur burn VIDEO -o OUT.mp4 (--text FILE | --subs FILE | --ass FILE) [--karaoke {word,fill}] [options]
sutur build INPUT -o OUT.ass [--duration SECONDS] [--karaoke {word,fill}] [options]
sutur break TEXT [--file FILE] [options]
sutur transcribe VIDEO -o OUT.srt [--lang CODE] [--model NAME] [--docx OUT.docx]
                 [--ass OUT.ass] [--diarize [--speakers N] [--speaker-name N=NAME]]
sutur translate IN.srt --to LANG -o OUT.srt [--from CODE] [--terms FILE] [--docx OUT.docx]
sutur ui [--port 8765] [--no-browser]
sutur presets
sutur fonts
```

`burn` reads the video's real frame size and lays the captions out for it.
Pass `--size 1080x1920` to scale the video to that size as well.

Useful flags on `burn`:

- `--dry-run` prints the ffmpeg command and runs nothing.
- `--crf` (default 20) and `--speed` (default `medium`) go straight to x264.
- `--no-audio` drops the audio track.
- `--ass-out PATH` chooses where the generated subtitle file goes.

Frame and style flags, on `break`, `build` and `burn`:

| flag | what it does |
|---|---|
| `-p, --preset` | `reels`, `feed`, `square`, `wide` (aliases: `tiktok`, `shorts`, `instagram`, `youtube`, `vertical`, `landscape`) |
| `-s, --size` | frame size, `1080x1920` |
| `--font-size` | text size in pixels, as drawn |
| `--max-lines` | most lines one caption may use |
| `--align` | `bottom-center` (default), `bottom-right`, `top-center`, ... |
| `-f, --font` | font family name |
| `--font-file` | a `.ttf`/`.otf` path instead of a family name |
| `--color`, `--outline-color`, `--outline`, `--shadow` | look of the text |
| `--backend` | `auto` (default), `pil` (exact), `estimate` |
| `--fallback-size` | `match` (default) or `raw`, see below |
| `--justify` / `--no-justify` | stretch Arabic lines to the block width with kashida (default on) |
| `--json` | machine-readable output |

### Word by word

```bash
sutur burn clip.mp4 -o lit.mp4 --subs talk.srt --preset reels --karaoke word
```

`--karaoke word` lights the word being spoken and leaves the rest of the line
alone; `--karaoke fill` keeps every word spoken so far lit. `--karaoke-color`
sets the colour (default `#FF4D4D`). Both work on `build` and on `burn`.

libass runs the bidi algorithm over the text *between* override blocks, so a
colour block inside an Arabic line reverses the order of the words after it -
measured on ffmpeg 8.1.3 with both `\c` and `\k`. So the line is drawn twice:
once in the caption colour, once in the lit colour with a `\clip` over the one
word being spoken, on a higher layer. The text is identical both times, so the
line cannot move, re-break or change width when the highlight travels; only the
colour of the pixels inside the rectangle changes. The rectangle comes from the
same measured widths the line breaker used.

Two consequences worth knowing:

- **One line per caption.** A clip can only be trusted on one line, because the
  same x range turns up on every line. A cue that wraps to two lines becomes
  two captions, each timed from its own words.
- **Timing is measured, not detected.** Each caption's own span is split
  between its words in proportion to the width each word is drawn at, so a long
  word stays lit longer than a short one. For timing that follows the speech,
  pass `--words timings.json`: a list of `{"word", "start", "end"}`, whisper's
  `words` list, or whisper's segmented output. Words that do not line up with
  the caption are reported and that caption is timed from its widths instead of
  lighting the wrong word.

### Timing from the audio

```bash
pip install "sutur[align]"
sutur burn clip.mp4 -o lit.mp4 --subs talk.srt --karaoke word --align-words
```

Measured widths are a good guess at when a word is spoken, and a guess all the
same. `--align-words` finds it in the audio instead: a CTC forced aligner over
the caption text, run once for the whole recording, and each caption then takes
the next words in order.

On the same nine Egyptian clips, word starts against an acoustic onset
detector: **15 ms median with `--align-words`, 35 ms from the measured widths**.
It is closer than whisper's own word times as well, which come from attention
rather than from the audio: 10 ms against 30 ms.

What it costs:

- **317 MB, downloaded once** the first time it is used, into
  `~/.local/share/sutur/models/align` (or `$XDG_DATA_HOME`). It is an int8 ONNX
  export of an Egyptian Arabic wav2vec2 model, Apache-2.0, and it needs no
  account.
- **The extra**: `pip install "sutur[align]"` adds `onnxruntime` and `numpy`.
- **Off by default.** Without the flag nothing changes and nothing is
  downloaded.
- **Two of the nine clips are only partly helped**: where the caption text and
  the words in the audio diverge enough, those captions keep their measured
  widths, so fewer words are lit than the clip has. It falls back one caption
  at a time rather than failing the run.

`burn` aligns against the video it is already reading. `build` has no video of
its own, so it needs `--align-audio FILE`.

## How it works

### Widths are measured the way libass draws them

The one thing that has to be right is the width of a line. It is measured
with Pillow's Raqm engine, which runs HarfBuzz, so joined letters, lam-alef
ligatures and bidi runs are measured as they are drawn.

The number that goes into the ASS file is not that size, though. libass does
not treat `Fontsize` as an em size: it scales each face so that the font's own
ascender-to-descender box equals `Fontsize`. Noto Sans Arabic's box is 2112
units against a 1000-unit em, so glyphs are drawn at 0.47 of the number you
write:

```
Fontsize: 135  ->  em drawn at 135 x (1000 / 2112) = 64 px
```

Measure a line at 135 px instead of 64 and every line comes out about twice
as wide as it really is, so the wrapper puts half as many words on it as it
should. sutur reads `head` and `hhea` out of the font file and does that
division, which is why `--font-size 64` gives 64 pixels with any font. The
render tests check this against ffmpeg's own output.

### The direction is stated in the text, and the face follows the script

libass decides the paragraph direction of a line from what the line starts
with. A caption that opens with a number was laid out left to right, so
`12.5% من عائدات` came out with the number at the far end of the line and the
words in the wrong order. sutur states the direction in the text, where it is
read:

```
‫12.5% من عائدات قناة السويس.‬        right to left
‪Hello world, 2026‬                 left to right
```

Zero width, so nothing measured changes. 2.0.0 takes the direction from the
*caption* rather than from each line, so a line that happens to open in the
other script does not flip under the caption it belongs to; and it writes the
marker for a left-to-right caption too, which is what stops that flip. A
caption that opens in Arabic but is aligned left is also aligned right: for a
right-to-left caption "left" is the end of the line, so an `\an` override on
the event moves it where it belongs. A file of Arabic captions is written
exactly as 0.1.7 wrote it, byte for byte.

The second half is the font. Noto Sans Arabic has no Latin letters and no `%`,
so libass borrows those glyphs from another face and sizes that face by its
own metrics: a `%` inside an Arabic caption comes out bigger than the digits
beside it. That is the oversized `%` in the "before" picture.

sutur picks a face per caption, from the caption's own script: every installed
face drawn for that script is scored on how many of the caption's characters
it has no glyph for, and the lowest score wins. The face most captions use is
the one the style names; a caption in another face names its own on the event. Ties go to the
earlier family, so Cairo, Almarai, IBM Plex Sans Arabic and Tajawal come
before the Noto Arabic families. A general face that happens to carry Arabic
(DejaVu, Liberation) is only considered when no Arabic-designed face is
installed at all: it draws the whole line at one size, but it sets the Arabic
like an afterthought, and the Arabic is the caption.

Scoring the file is what stops one line from deciding the font for all of
them. 0.1.6 asked whether a face covered *every* character, so a single emoji
sent a 320-cue file from IBM Plex Sans Arabic to Noto Sans Arabic, which has no
Latin - and every Latin run in the file, URLs included, was then a borrowed
glyph at roughly twice the caption size. One emoji now costs one borrowed
glyph on the one line that carries it, and the warning names that cue:

```
sutur: cue 17 at 0:01:00.00 borrows 1 character(s) from another font: '😀'
sutur: IBM Plex Sans Arabic has no glyph for those characters, so they are
drawn from another face at a size sutur does not control: 1 of 17 cue(s)
carry at least one.
```

`--json` carries the same list under `borrowed`, one entry per cue.

The run is pinned with `\fn` and `\fs` to the em the line was measured at, so
a borrowed `%` or a Latin name comes out the size of the Arabic around it.
That is the default from 2.0.0 (`--fallback-size match`); 0.1.7 left it off
because an early libass laid a pinned line out backwards. On the build this
release was verified on, ffmpeg 8.1.3 with libass 0.17.5, FriBidi 1.0.8 and
HarfBuzz 2.7.4, the direction marker and the pinning work together and the
line is not reordered. `--fallback-size raw` restores the old behaviour for
anyone whose libass does reorder a pinned line.

`python3 docs/check_order.py --text "12.5% من عائدات"` prints where each word
of a line lands.

### Breaking

- Words are measured once, then a minimum-raggedness search picks the break
  points for the whole block, so a two-line caption comes out 55/45 rather
  than full-then-orphan.
- Closing punctuation (`،` `؛` `؟` `.` `!` `%` `»`) is glued to the word
  before it and opening marks (`«` `(` `"`) to the word after, so a line can
  never begin with `،` or end with `«`.
- A single word wider than the frame is split at character level as a last
  resort, and the CLI tells you it happened.
- Text goes into the ASS file in logical order, one `\N` per line.
  `WrapStyle: 2` stops libass from re-wrapping it.

### Justification

A wrapped caption leaves a ragged edge on the side the reader starts from,
and in Arabic that is the right-hand edge of every line. `2.7.0` closes it
with the kashida (كشيدة): the tatweel `ـ` is drawn inside a word, between two
letters that already connect, until the line reaches the measure of its own
block. No word, space or letter order changes; strip the tatweels and the
line is the original text.

The points are ranked, not chosen at random. A tatweel can only go after a
letter that joins forward, so `ا د ذ ر ز و ة` never carry one, and it cannot
go in front of a letter that takes no connection, so nothing is placed before
`ا` or `ء`. The middle of a word outranks its edge, and the stretch is spent
one point per word before any word takes a second, because a line stretched
twice in the same word and not at all in its neighbour reads as a mistake.

Two lines of a caption reach the same edge; the last line is left short, the
way a paragraph's last line is set. A line more than a fifth short of the
measure is left alone rather than deformed: that line was wrapped for a
narrower frame, and stretching it would put four tatweels in one word.

It is on by default from `2.7.0`. `--no-justify` keeps the ragged edge, and
`sutur.justify.justify_block` is there for callers who want to choose the
measure themselves.

### The marks between the letters

Recognition and hand-typed scripts arrive with the punctuation of the
keyboard, not the language: `,` where Arabic wants `،`, `?` where it wants
`؟`, a space before the comma, a bracket pair retyped right to left as `)نص(`.
Every cue is cleaned before it is measured, and only what the characters
decide is changed:

- `,` `;` `?` become `،` `؛` `؟` when either neighbour is Arabic. Inside a
  Latin run, or between digits as in `3,5`, they are left alone.
- A space in front of a closing mark is removed, and Arabic punctuation is
  followed by one space. A full stop keeps its place, so `3.5` stays `3.5`.
- A bracket pair that came out reversed is put back. The rule fires only when
  the counts match and the closing mark comes first; an unbalanced line is
  left for a human.
- A Latin run inside an Arabic line can be isolated with direction marks
  (`sutur.rtlfix.isolate_latin`), off by default because the marks change the
  string that has to be measured.

### Timing

An SRT or VTT keeps its timings. Plain text is split on sentence ends
(`.` `!` `?` `؟`), grouped into captions that fit, and given a share of the
duration proportional to its length, with a floor of 0.9 s per caption so a
short one is not flashed on screen.

## Python

```python
from sutur import AssDocument, Measurer, Style, build_events, text_to_cues

measurer = Measurer.from_family("Noto Sans Arabic", em_px=64)
cues = text_to_cues(script, duration=30, measurer=measurer,
                    max_width=848, max_lines=3)
events = build_events(cues, measurer, max_width=848, max_lines=3)

doc = AssDocument(
    width=1080, height=1920,
    style=Style(font_name=measurer.face.family, font_size=measurer.ass_font_size,
                margin_l=84, margin_r=148, margin_v=380),
)
for start, end, lines in events:
    doc.add_lines(start, end, lines, formatter=measurer.ass_text)
doc.write("captions.ass")
```

The pieces are usable on their own: `sutur.fonts.load_face`,
`sutur.widths.Measurer`, `sutur.breaks.wrap`, `sutur.ass.AssDocument`,
`sutur.subtitles.parse_subtitles`.

Word by word is the same pieces with one more step. `sutur.karaoke.events`
takes one caption and one `Word(text, start, end)` per word, and returns
`(start, end, text)` for each word boundary: the caption in its own colour,
then the same caption again with a `\clip` over the word being spoken. Draw
both, the clipped copy on a higher layer, and the line cannot move.

```python
from sutur.karaoke import Geometry, events as karaoke_events, proportional, single_line
from sutur.subtitles import CaptionEvent

caption = CaptionEvent(0.0, 3.0, ["وقفت على بعد عشرين متر من بيتي"],
                       direction="rtl", measurer=measurer)
piece = single_line(caption, max_width=848)[0]
words = proportional(piece.text.split(), measurer, piece.start, piece.end)
geometry = Geometry(width=1080, height=1920, margin_l=84, margin_r=148,
                    alignment=2, padding=6)

doc.add_lines(piece.start, piece.end, piece.ass_lines(), formatter=lambda line: line)
for start, end, text in karaoke_events(piece, words, style="word", geometry=geometry):
    doc.add_lines(start, end, [text], formatter=lambda line: line, layer=1)
```

`sutur.karaoke.proportional` splits a caption's span between its words by
measured width, the same rule the plain-text timing uses.
`sutur.karaoke.load_words` reads a JSON file of real word timings, in any of the
shapes tools write them. `sutur.karaoke.single_line` cuts a caption that wraps
into one caption per line, which is what the clip needs.

## Known limits

- One style for the whole file, and no per-cue colours. `--karaoke` lights one
  word at a time, but it does it by drawing the line twice and clipping the
  second copy, so it draws one line per caption and needs a frame size and a
  preset to place the clip.
- Timing for plain text is proportional to text length, not detected from
  speech. If the narration pauses, the captions will not follow it. Use an
  SRT from a transcription tool when that matters.
- Each word is measured on its own and the line is the sum plus the spaces.
  Arabic does not kern across a space, so the error is well under 1%, but a
  tight Latin line could drift slightly from the sum of its words.
- Without Pillow or Raqm the widths come from a table of per-character
  averages, about ±15% on Arabic. The CLI says so when it happens.
- Font sizes are derived from `hhea`. A font whose OS/2 metrics differ
  sharply from `hhea` could be a few percent off. The render test would catch
  it for that font, not for yours; `sutur burn --dry-run` plus a single frame
  is the quick way to check a new font.
- The `\fs` fix assumes the libass behaviour verified on ffmpeg 8.1.3 with
  libass 0.17.5. A build that reorders a pinned line has `--fallback-size raw`
  as its way out.
- Inline markup in SRT/VTT (`<i>`, `<b>`, `{\an8}`) is dropped, not carried
  over.
- **Thai is not supported.** It is written without spaces between words, so
  the line breaks fall inside words, and where they fall needs a dictionary or
  ICU. 2.0.0 breaks Thai between characters and says so on every run rather
  than claiming a word break it cannot make; the measurement is also 21% off
  with the Thai faces on the machine this was tested on (0.79 drawn over
  measured), so it is left out rather than half-supported. Chinese and
  Japanese are supported: they are broken between characters, which is how a
  CJK caption is set, and the frame is respected. A Chinese or Japanese
  caption is not word-wrapped in the linguistic sense, and a line can end
  after a particle.
- The presets are sized for Arabic script and carry over to every script
  unchanged; a script with taller or wider glyphs (Devanagari with its matras)
  fills the same em and can look slightly larger.
- A face drawn for one script rarely draws another. A mixed Arabic and Latin
  caption stays on one Arabic-designed face when that face has the Latin; when
  it does not, the Latin run is borrowed from another face, which is reported
  per caption. `--font` with a family that covers both scripts avoids it.
- A font that covers the most characters of the file is preferred over
  substitution, so the common case is one font and one size. When nothing
  installed covers a character it is borrowed from another face and pinned to
  the caption's size, and sutur warns per cue and says how many cues carry
  one. `--fallback-size raw` leaves the borrowed run to libass instead.
- A font that cannot set a caption's script is refused rather than used.
  libass would quietly substitute another font for every letter and draw it at
  a size nothing here can predict, so `sutur` stops and says so. That is the
  `--font` case; without `--font` the face is chosen from the caption and
  always covers it. When no installed font can draw the caption's script at
  all, sutur says which script and stops.
- No fontconfig on the machine (a bare Windows install, for example) means
  `--font-file path/to/font.ttf` rather than a family name.

## Tests

```bash
python -m unittest discover -s tests -t .
python docs/check_calibration.py     # measured vs drawn, per font
```

Standard library `unittest`, no test dependencies. Tests that need a font or
ffmpeg skip themselves when those are missing. The ones that matter most are
in `tests/test_render.py`: they burn a line with ffmpeg and compare the ink
on screen with the width sutur measured, which is the check that keeps
line breaking honest.

CI runs the suite on Python 3.10 to 3.13 with ffmpeg and Noto fonts installed,
plus a job with no Pillow at all to keep the estimated path working. Before the
tests run it checks that a font which can actually set Arabic resolves, because
a Latin-only font would make the calibration numbers meaningless.

## Licence

MIT. See [LICENSE](https://github.com/yehiasakr/sutur/blob/main/LICENSE).

Yehia Sakr, 2026.
