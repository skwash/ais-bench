"""Command line entry point."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile


def _generate(args: argparse.Namespace) -> None:
    profile_path = Path(args.profile)
    profile = load_profile(profile_path)
    digest = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    sidecar = generate(profile, args.seed, args.messages, Path(args.out), args.id, digest)
    print(f"{sidecar['id']}: {sidecar['lines']} lines, sha256 {sidecar['sha256']}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ais-bench")
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate", help="Generate a synthetic dataset.")
    gen.add_argument("--profile", required=True, help="Path to a traffic profile TOML file.")
    gen.add_argument("--seed", type=int, required=True)
    gen.add_argument("--messages", type=int, required=True, help="Number of messages, not lines.")
    gen.add_argument("--id", required=True, help="Dataset ID, for example synthetic-v1.")
    gen.add_argument("--out", default="data", help="Output directory.")
    gen.set_defaults(handler=_generate)
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
