# Braise

A software groovebox for macOS (Apple Silicon Only), written in Python. Eight modelled drum voices, two acid bass lines, two dual-oscillator
synths and sixteen sample pads, computed live, with a view made for playing on stage.

*Braise* is French for *embers*. The interface comes in English, French and German.

**Braise is vibecoded:** an AI wrote the code. [How it was made and reviewed](#how-it-was-made-and-reviewed) says what that means and
what was checked.

![The Live view](images/live.png)

## What it does

- **Live view.** A 16 × 16 grid played from the computer keyboard, next to every control of the selected instrument. Loop steps,
  hold stage effects, launch each track's pattern on its own, or move the chord under a held note.
- **The partner.** A second 303-style line listens to yours and answers it: call and response, duel, echo, mirror, or only in the gaps.
- **Keep the jam.** What you just played live becomes a song you can still edit, not just a recording.
- **Sampling.** Grab what just played, record an input, slice, reverse, or stretch to tempo without changing the pitch.
- **Song view.** Chain patterns, mute tracks and draw the movement of any knob, over up to 256 bars.
- **Imaginary synths.** Five extra sound engines beside the analogue-style one, with free modulation and macros.
- **MIDI.** Keyboards, controllers, external machines, and clock in or out.
- **Export.** 24-bit WAV with loudness targets, separate stems with a MIDI file, or a FLAC ready for SoundCloud.

| Pattern | Song | Mix |
| --- | --- | --- |
| ![Pattern view](images/pattern.png) | ![Song view](images/song.png) | ![Mix view](images/mixer.png) |

## Run it

You need a Mac with Apple silicon (M1 or later) and [uv](https://docs.astral.sh/uv/), which installs the right Python (3.13) and the libraries by itself.
From the project folder:

```bash
uv run python -m braise
```

The first launch compiles the audio engine, which takes a few minutes. After that, the sound is ready in about a second.

To hear it straight away: File > Load « Premières braises », then the space bar.

To build a standalone app in `dist/`:

```bash
bash scripts/build_app.sh
```

The app is not signed by Apple, so it is meant for the Mac that built it. Before you give a build to someone else, know that the
compiled engine inside it contains the path of your home folder, and so your account name.

## What to expect

- Developed and tested on one Apple silicon Mac. Intel Macs are untested, and Linux is not supported.
- `scripts/build_windows.py` assembles a Windows installer, which has never been tried on a real PC.
- MIDI has been tested with virtual ports, not with physical gear. Microphone and line input have not been tested with a real source.
- The code, its comments and the full manual are in French. Issues are welcome in English or French.

## How it was made and reviewed

Braise is vibecoded. Its author described what they wanted, played it and judged the sound by ear; Claude, Anthropic's AI, wrote
the code, the tests and the documentation.

In December 2026, the code went through two reviews. **Both were done by the same AI that wrote it.** They are not independent audits,
and Braise claims no certification or conformity.

**Code quality**, reviewed against:

- [PEP 8](https://peps.python.org/pep-0008/) for style, [PEP 257](https://peps.python.org/pep-0257/) for docstrings (their presence,
  not their layout) and [PEP 484](https://peps.python.org/pep-0484/) for types;
- [Google's code review guide](https://google.github.io/eng-practices/review/reviewer/looking-for.html) for design, behaviour,
  complexity, tests, names and comments;
- the [Scientific Python development guide](https://learn.scientific-python.org/development/guides/style/) for the numerical code.

The compiled audio engine is exempt from the type, length and complexity limits: splitting it could change the sound.

**Security**, reviewed against:

- the [OpenSSF Secure Coding Guide for Python](https://best.openssf.org/Secure-Coding-Guide-for-Python/) for the code;
- the [NIST SSDF 1.1 (SP 800-218)](https://csrc.nist.gov/pubs/sp/800/218/final) as a reading grid for the way it is built and maintained.

There has been no penetration test. The [security notes](SECURITY.md) list the known risks, the protections and what remains.

The automated part of both reviews (ruff, mypy, bandit, vulture, the tests, and a search for known flaws in the libraries) runs again
with one command, given under [Contributing](#contributing).

## Documentation

- [Full manual, in French](docs/mode-d-emploi.md): every view, every key, and a map of the code.
- [Security notes](SECURITY.md): how to report a problem, and what protects your files.
- **Another language:** in the app, Language menu, "Add or fix a translation...". No code needed.

## Contributing

```bash
uv run python scripts/verify.py
```

It runs the whole review: style, types, security, dead code, tests and known flaws in the libraries. It must pass before a change goes in.
Changes to the audio engine should leave existing projects sounding exactly the same.

## Licence

Copyright © 2026 Niemand.

The code is under the [GNU General Public License, version 3](LICENSE): use it, change it and share it, as long as what you
distribute stays under the same licence. The song « Premières braises » and its script are in the
[public domain (CC0)](demos/LICENSE.md). Music you make with Braise is yours.

Braise is an independent project. Names of instruments, software and services belong to their owners, who have no part in it.
