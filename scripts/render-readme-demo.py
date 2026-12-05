"""Run the README commands and render selected terminal lines into a ten-second GIF.

From the repository root, with the CLI installed: `python -m pip install Pillow`,
then `python scripts/render-readme-demo.py`.

Render with the build the README tells a reader to install - `pip install evalseal` -
and not with a development checkout, or the GIF shows output no reader can reproduce.
The script prints the CLI it captured with for that reason.

The text is reproducible; the bytes are not. Every line drawn here is captured from a
real run and checked against the transcript in README.md, so two renders of the same
CLI draw the same characters. The GIF they encode differs between machines, because
the glyphs are rasterized by whatever FreeType and DejaVu Sans Mono the renderer finds.
Compare captures, not digests.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
#: The committed GIF was drawn with this font. Another monospace font would redraw every
#: glyph, so the script asks for this one rather than silently substituting.
FONT = "DejaVuSansMono.ttf"
RUN = ["run", "--suite", "examples/borderline_judge/suite.json", "--quiet", "--fail-on", "none"]
VERIFY = ["verify"]
GATE = ["gate", "--min-score", "0.85", "--max-flip-rate", "0.10"]


def capture() -> list[list[str]]:
    cli = shutil.which("evalseal")
    if cli is None:
        raise SystemExit("Install evalseal before rendering the demo.")
    banner = subprocess.run([cli, "--version"], capture_output=True, text=True).stdout
    print(f"capturing with {cli}\n{banner.strip()}")
    env = dict(os.environ, EVALSEAL_RECORD="0", NO_COLOR="1", COLUMNS="120")
    for name in ("EVALSEAL_API_KEY", "ANTHROPIC_API_KEY", "FORCE_COLOR"):
        env.pop(name, None)
    with tempfile.TemporaryDirectory(prefix="evalseal-demo-") as temp:
        cwd = Path(temp)
        shutil.copytree(ROOT / "examples/borderline_judge", cwd / "examples/borderline_judge")
        cassette = cwd / "tests/cassettes/run.json"
        cassette.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "tests/cassettes/run.json", cassette)

        def command(args: list[str], expected: int) -> list[str]:
            result = subprocess.run(
                [cli, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=30,
            )
            if result.returncode != expected:
                raise RuntimeError(
                    f"{shlex.join(args)} exited {result.returncode}\n{result.stderr}"
                )
            return result.stdout.splitlines()

        run, verify, gate = command(RUN, 0), command(VERIFY, 0), command(GATE, 3)

    def line(lines: list[str], prefix: str) -> str:
        return next(text.strip() for text in lines if text.lstrip().startswith(prefix))

    return [
        [
            "$ " + shlex.join(["evalseal", *RUN[:3]]) + " \\",
            "    " + shlex.join(RUN[3:]),
            line(run, "Aggregate:"),
            line(run, "case  verdicts"),
            line(run, "b01 "),
        ],
        ["$ " + shlex.join(["evalseal", *VERIFY]), line(verify, "Chain intact:")],
        ["$ " + shlex.join(["evalseal", *GATE]), line(gate, "FAIL "), "exit 3"],
    ]


def font_at(size: int) -> ImageFont.FreeTypeFont:
    """DejaVu Sans Mono at `size`, or an explanation of where to get it.

    Pillow resolves a bare font name through the system font path, which has DejaVu on
    the CI runners and on most Linux desktops and not on a stock macOS. Left alone it
    raises `OSError: cannot open resource`, naming neither the font that is missing nor
    anything to do about it - on the one script whose job is to keep the GIF in step
    with the CLI's real output.
    """
    candidates = [FONT]
    try:  # matplotlib ships DejaVu; its copy saves asking for a system font install.
        import matplotlib
    except ImportError:
        pass
    else:
        candidates.append(
            str(Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf" / FONT))
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    raise SystemExit(
        f"{FONT} was not found. Install it, then run this again:\n"
        "  macOS          brew install --cask font-dejavu\n"
        "  Debian/Ubuntu  apt-get install fonts-dejavu-core\n"
        "  anywhere       python -m pip install matplotlib  (ships a copy)"
    )


def check_readme(stages: list[list[str]]) -> None:
    """Every output line the GIF will show must already be in README.md's transcript.

    The GIF and the console block under "Two minutes, no API key" are two renderings of
    one capture, and they drift the moment the CLI's output changes and only one of them
    is updated. Nothing else can catch that drift: the GIF is an image, so no document
    check can read what it claims. Typed command lines are exempt - the GIF wraps them
    and the README does not.
    """
    readme = {line.strip() for line in
              (ROOT / "README.md").read_text(encoding="utf-8").splitlines()}
    missing = [line for stage in stages for line in stage
               if not line.startswith(("$ ", "    ", "exit ")) and line not in readme]
    if missing:
        raise SystemExit(
            "These captured lines are not in README.md:\n  "
            + "\n  ".join(missing)
            + "\n\nThe CLI's output changed. Update the transcript in README.md, the"
              "\nsentence that quotes its numbers and the alt text, then render again."
        )


def render(stages: list[list[str]]) -> None:
    font = font_at(18)
    small = font_at(15)
    frames: list[Image.Image] = []
    for shown in range(1, 4):
        img = Image.new("RGB", (900, 402), "#eef2ff")
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((12, 12, 888, 390), radius=14, fill="#10182c")
        draw.rounded_rectangle((28, 27, 291, 56), radius=7, fill="#233354")
        draw.text((39, 33), "EVALSEAL  /  OFFLINE REPLAY", font=small, fill="#dbe7fc")
        draw.text((797, 34), f"{shown} / 3", font=small, fill="#9baece")
        for n, (title, y, lines) in enumerate(zip(
            ("REPLAY THE EVALUATION", "VERIFY THE LEDGER", "APPLY THE CI GATE"),
            (75, 216, 294), stages, strict=True,
        )):
            draw.text((32, y), title, font=small, fill="#92b8ff" if n < shown else "#7890b6")
            if n >= shown:
                continue
            for i, text in enumerate(lines):
                color = "#e7edfa"
                if text.startswith(("$ ", "    ")):
                    color = "#a8c8ff"
                elif text.startswith("Chain intact"):
                    color = "#9be1bc"
                elif text.startswith(("FAIL ", "exit ")):
                    color = "#ffadab"
                elif text.startswith("b01 "):
                    color = "#ffcc9c"
                if draw.textlength(text, font=font) > 830:
                    raise ValueError(f"Line exceeds terminal width: {text}")
                draw.text((32, y + 21 + i * 23), text, font=font, fill=color)
        frames.append(img)

    output = ROOT / "docs/assets/terminal-demo.gif"
    output.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(output, save_all=True, append_images=frames[1:], duration=[2300, 2700, 5000])


if __name__ == "__main__":
    captured = capture()
    check_readme(captured)
    render(captured)
