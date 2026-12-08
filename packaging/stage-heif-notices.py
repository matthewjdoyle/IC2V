"""Carry decoder licenses and corresponding sources in every desktop app."""

from pathlib import Path
import sys

from heif_bundle import stage_heif_notices


if __name__ == "__main__":
    stage_heif_notices(Path(sys.argv[1]),
                       Path(__file__).resolve().parent.parent / "build/heif/IC2V-heif-source.zip")
