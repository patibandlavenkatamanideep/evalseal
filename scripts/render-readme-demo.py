"""Run the README commands and render selected terminal lines into a ten-second GIF.

From the repository root, with the CLI installed: `python -m pip install Pillow`,
then `python scripts/render-readme-demo.py`. The renderer uses DejaVu Sans Mono.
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
RUN = ["run", "--suite", "examples/borderline_judge/suite.json", "--quiet", "--fail-on", "none"]
VERIFY = ["verify"]
GATE = ["gate", "--min-score", "0.85", "--max-flip-rate", "0.10"]


def capture() -> list[list[str]]:
    cli = shutil.which("evalseal")
    if cli is None:
        raise SystemExit("Install evalseal before rendering the demo.")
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


def render(stages: list[list[str]]) -> None:
    font = ImageFont.truetype("DejaVuSansMono.ttf", 18)
    small = ImageFont.truetype("DejaVuSansMono.ttf", 15)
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
    render(capture())
