"""Read the authored TypeScript edit for sample-accurate synthesis and verification."""

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def bundled_binary(name):
    """Return the Remotion-bundled binary (e.g. ffmpeg/ffprobe) or fall back to PATH."""
    filename = name + (".exe" if os.name == "nt" else "")
    bundled = next(
        (ROOT / "node_modules/@remotion").glob("compositor-*/" + filename), None
    )
    return str(bundled or shutil.which(name) or name)


def read_edit():
    return json.loads(
        subprocess.check_output(
            [
                "node",
                "--no-warnings",
                "--experimental-strip-types",
                "--input-type=module",
                "-e",
                "import * as edit from './src/timeline.ts'; console.log(JSON.stringify(edit));",
            ],
            cwd=ROOT,
            text=True,
        )
    )
