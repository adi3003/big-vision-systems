"""Test the five systems with public data in a Kaggle notebook. Needs internet and a GPU, but no key.

    python kaggle/run_on_kaggle.py --weights /kaggle/input/trained-weights      everything, about 20 minutes
    python kaggle/run_on_kaggle.py --only shop-analytics --skip-install         one system (can be used more than once)
    python kaggle/run_on_kaggle.py --quick                                      a short trial with less data

--weights is the unpacked trained-weights.zip of the repository trained-yolo-models. traffic-analytics uses its model for
number plates and worksite-safety its model for helmets and vests. Without them these two parts are switched off.

Order: install the packages, run the light tests, check the systems (two at the same time, one per GPU), and run the tests
with the real models. Every line starts with the name of its system. Every wrong answer is printed as: input, expected, got.

Everything that belongs in the repository (samples, screenshots, weights, limit.json) is in the folder "repository" of
big_vision_output.zip. The numbers are in kaggle_results.json.

The last line is ALL DONE or FINISHED WITH ERRORS. A wrong answer of a model is not an error, it is part of the
numbers. An error is a crash, a failed test or a broken page.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

ROOT = Path(__file__).resolve().parent.parent
if not os.access(ROOT, os.W_OK):     # Kaggle datasets are read-only, and the samples are written next to main.py
    copy = Path("/kaggle/working") / ROOT.name
    shutil.copytree(ROOT, copy, dirs_exist_ok=True)      # copy again each time, so new code is used
    ROOT = copy
OUTPUT = ROOT / "kaggle_output"
# The longest ones first, so the two GPUs finish at about the same time.
PROJECTS = ["cross-camera-tracking", "worksite-safety", "traffic-analytics", "shop-analytics", "factory-inspection"]
WEIGHTS = {"number-plates": "traffic-analytics/weights/plates", "helmet-vest": "worksite-safety/weights/gear"}
FOR_THE_REPOSITORY = ("samples", "screenshots", "weights", "limit.json")
results, problems = {}, []


def shell(command: str):
    print("$", command, flush=True)
    subprocess.run(command, shell=True, check=True, stdout=subprocess.DEVNULL)


def install():
    shell(f'"{sys.executable}" -m pip install -q -r "{ROOT / "requirements.txt"}" "pytest>=8" "httpx>=0.27" playwright')
    if not shutil.which("ffmpeg"):
        shell("apt-get update -qq && apt-get install -y -qq ffmpeg")
    if not arguments.skip_screenshots:
        try:
            shell(f'"{sys.executable}" -m playwright install --with-deps chromium')
        except subprocess.CalledProcessError as error:
            problems.append(f"Chromium could not be installed, so there are no screenshots: {error}")
            arguments.skip_screenshots = True


def copy_weights():
    """Put the two trained models next to the systems that use them."""
    for project, target in WEIGHTS.items():
        found = next(arguments.weights.rglob(f"{project}/weights/best.pt"), None) if arguments.weights else None
        if found:
            (ROOT / target).parent.mkdir(exist_ok=True)
            shutil.copyfile(found, ROOT / f"{target}.pt")
            if (found.parent / "results.json").exists():
                shutil.copyfile(found.parent / "results.json", ROOT / f"{target}.json")
        if not (ROOT / f"{target}.pt").exists() and target.split("/")[0] in chosen():
            problems.append(f"{target}.pt is missing, so this part was switched off. Give the folder with --weights.")


def chosen() -> list[str]:
    return [project for project in PROJECTS if not arguments.only or project in arguments.only]


def machine() -> dict:
    code = "import json,torch,ultralytics;print(json.dumps({'gpus':[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],'torch':torch.__version__,'ultralytics':ultralytics.__version__}))"
    found = json.loads(subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout.strip().splitlines()[-1])
    return {**found, "cpu_cores": os.cpu_count(), "python": sys.version.split()[0]}


def run_tests(name: str, projects: list[str], **env):
    """Run the tests, keep the full output in a file and print the end of it."""
    done = subprocess.run(
        [sys.executable, str(ROOT / "run_tests.py"), *projects], env={**os.environ, **env},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
    )
    (OUTPUT / f"{name}.txt").write_text(done.stdout, encoding="utf-8")
    print(done.stdout[-6000:], flush=True)
    counts, project = {}, ""
    for line in done.stdout.splitlines():
        if line.startswith("=== "):      # run_tests.py prints the name of the system like this
            project = line.strip("= ")
        elif re.match(r"\d+ (passed|failed|skipped|error)", line):
            counts[project] = line
    results[name] = {"result": "passed" if done.returncode == 0 else "FAILED", "systems": counts}
    if done.returncode:
        problems.append(f"{name}: a test failed, see kaggle_output/{name}.txt")


def check(project: str, gpus: Queue):
    """Check one system in its own process, and show its lines while it works."""
    gpu, options = gpus.get(), [option for option, on in (("--quick", arguments.quick), ("--skip-screenshots", arguments.skip_screenshots)) if on]
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": gpu, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        with open(OUTPUT / f"{project}.txt", "w", encoding="utf-8") as log:
            running = subprocess.Popen([sys.executable, str(ROOT / "kaggle/check_system.py"), project, *options], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            for line in running.stdout:
                log.write(line)
                print(f"[{project}] {line}", end="", flush=True)
            running.wait()
    finally:
        gpus.put(gpu)
    report = OUTPUT / f"{project}.json"
    if not report.exists():
        problems.append(f"{project}: it stopped with code {running.returncode} and wrote no numbers")
        return
    found = json.loads(report.read_text(encoding="utf-8"))
    results[project] = found["result"]
    problems.extend(f"{project}: {problem}" for problem in found["problems"])


def main():
    started = time.time()
    projects = chosen()
    shutil.rmtree(OUTPUT, ignore_errors=True)
    OUTPUT.mkdir(parents=True)
    if not arguments.skip_install:
        install()
    copy_weights()

    print("\n##### 1. Light tests, no model", flush=True)
    run_tests("light_tests", ["shared", *projects], RUN_MODEL_TESTS="0")
    results["machine"] = machine()

    print("##### 2. Real data through each system", flush=True)
    count = max(1, len(results["machine"]["gpus"]))
    gpus = Queue()
    for number in range(min(2, count)):
        gpus.put(str(number) if results["machine"]["gpus"] else "")
    # Load the common model once before the systems start, or two of them would write the same file.
    subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,sys.argv[1]);from shared.models import load_yolo;load_yolo('yolo26s.pt')", str(ROOT)], check=True)
    with ThreadPoolExecutor(gpus.qsize()) as pool:
        for _ in pool.map(lambda project: check(project, gpus), projects):
            pass

    print("\n##### 3. Tests with the real models", flush=True)       # last, because the samples are made in step 2
    run_tests("model_tests", projects, RUN_MODEL_TESTS="1", PYTEST_ADDOPTS="-m model")

    for project in projects:
        for name in FOR_THE_REPOSITORY:
            source, target = ROOT / project / name, OUTPUT / "repository" / project / name
            if source.is_dir():
                shutil.copytree(source, target, dirs_exist_ok=True)
            elif source.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
    results["quick_trial"] = arguments.quick
    results["problems"] = problems
    results["total_minutes"] = round((time.time() - started) / 60, 1)
    (OUTPUT / "kaggle_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n##### 4. Results")
    for name, value in results.items():
        print(f"{name}: {json.dumps(value, ensure_ascii=False)}")
    folder = Path("/kaggle/working") if Path("/kaggle/working").exists() else ROOT
    print("Saved:", shutil.make_archive(str(folder / "big_vision_output"), "zip", OUTPUT))
    for problem in problems:
        print("PROBLEM:", problem)
    print("FINISHED WITH ERRORS" if problems else "ALL DONE")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", action="append", choices=PROJECTS, help="check only this system")
    parser.add_argument("--weights", type=Path, help="folder of the unpacked trained-weights.zip")
    parser.add_argument("--quick", action="store_true", help="a short trial with less data")
    parser.add_argument("--skip-install", action="store_true")
    parser.add_argument("--skip-screenshots", action="store_true")
    arguments = parser.parse_args()
    main()
