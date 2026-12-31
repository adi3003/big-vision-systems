"""Run the tests of the shared parts and of every system, each in its own folder. Fails if any test fails.

    python run_tests.py                 everything
    python run_tests.py shop-analytics  one system
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def main() -> int:
    wanted = sys.argv[1:]
    failed = []
    for folder in sorted({file.parent.parent for file in ROOT.glob("*/tests/test_*.py")}):
        if wanted and folder.name not in wanted:
            continue
        print(f"\n=== {folder.name} ===", flush=True)
        if subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=folder).returncode:
            failed.append(folder.name)
    print("\nFAILED: " + ", ".join(failed) if failed else "\nAll tests passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
