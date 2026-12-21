"""Build the selected split with the pinned runtime's sealed preflight staging."""

import argparse
import importlib.util
from pathlib import Path
import sys

from .plan import load_split


STAGE = "cp -a /opt/sweclar/sealed_support/. /public_tests/ && chmod -R a+rX /public_tests"


def preflight_spec(spec):
    command = spec["preflight_command"]
    if spec.get("phase_sealed_support") and "/public_tests/preflight.py" in command:
        # Only the disposable build-time check sees this staging operation.
        # Runtime.prepare performs it independently, using the original catalog.
        return dict(spec, preflight_command=STAGE + " && " + command)
    return spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=["pilot", "formal", "holdout"], default="pilot")
    parser.add_argument("--port", type=int, default=5500, help="Existing loopback registry")
    args = parser.parse_args()
    tasks = load_split(args.split)
    root = args.release.resolve() / "SWE-Clar/environments"
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location("sweclar_builder", root / "build.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    verify = builder.verify_task
    builder.verify_task = lambda record: verify(preflight_spec(record))
    sys.argv = [str(root / "build.py"), "--output", str(args.output.resolve()),
                "--registry", f"127.0.0.1:{args.port}/swe-clar"]
    for task in tasks:
        sys.argv.extend(["--task", task])
    builder.main()


if __name__ == "__main__":
    main()
