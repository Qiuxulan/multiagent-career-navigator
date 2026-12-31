"""Run a registered experiment with the original role and policy sources after updates."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
from dotenv import dotenv_values


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    frozen = root / "runs" / "comparison_v2"
    source = frozen / "runtime"
    manifest = json.loads((frozen / "runtime.json").read_text("utf8"))
    for k, h in manifest.items():
        path = (source / k).resolve()
        if (
            not path.is_relative_to(source)
            or hashlib.sha256(path.read_bytes()).hexdigest() != h
        ):
            raise ValueError("试验快照校验未通过")
    for k, v in dotenv_values(root / ".env").items():
        if v and k.startswith("JNIT_"):
            os.environ.setdefault(k, v)
    sys.path.insert(0, str(source))
    if "--offline" in sys.argv:
        runpy.run_path(str(source / "replay_agenda.py"), run_name="__main__")
    else:
        # Source check is relative to the original snapshot, not the live app.
        import benchmark_agenda as bench

        def frozen_hash(p):
            return hashlib.sha256(
                ((source / p) if str(p) in manifest else p).read_bytes()
            ).hexdigest()

        bench.filehash = frozen_hash
        if len(sys.argv) == 1:
            sys.argv.extend(["S2C", "S1A", "S1B", "S2A", "S2B", "S3C", "S3A", "S3B"])
        if sorted(sys.argv[1:]) == ["--dry"]:
            sys.argv.extend(["S2C", "S1A", "S1B", "S2A", "S2B", "S3C", "S3A", "S3B"])
        runpy.run_path(str(source / "resume_agenda.py"), run_name="__main__")


if __name__ == "__main__":
    main()
