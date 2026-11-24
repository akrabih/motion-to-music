"""Launch the two-stick hand performance with the managed environment."""
from pathlib import Path
import subprocess
import sys


def main():
    launcher = Path(__file__).resolve().parents[1] / 'run-sticks.command'
    return subprocess.call(['bash', str(launcher), *sys.argv[1:]])


if __name__ == '__main__':
    raise SystemExit(main())
