"""PC35: original-architecture model CPU compatibility in the invoking Python environment (use a fresh venv for clean-install evidence)."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    source = ROOT / 'models/final_candidates/yolov8m_1280_full/weights/best.pt'
    expected = 'a60650a68cc7b179de19097085e5e25484ba262481f6b56282a6139c1275a946'
    assert digest(source) == expected
    executable = Path(sys.executable)
    output = ROOT / 'artifacts/P5-01' / ('cpu-original-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    output.mkdir(parents=True, exist_ok=False)
    candidate = output / 'model.pt'
    shutil.copyfile(source, candidate)
    for name in ('home', 'temp', 'ultralytics', 'matplotlib', 'gradio'):
        (output / name).mkdir()
    environment = dict(os.environ, HOME=str(output / 'home'), USERPROFILE=str(output / 'home'),
        LOCALAPPDATA=str(output / 'home/AppData/Local'), TEMP=str(output / 'temp'), TMP=str(output / 'temp'),
        YOLO_CONFIG_DIR=str(output / 'ultralytics'), MPLCONFIGDIR=str(output / 'matplotlib'),
        GRADIO_TEMP_DIR=str(output / 'gradio'), GRADIO_ANALYTICS_ENABLED='False',
        YOLO_OFFLINE='true', YOLO_AUTOINSTALL='false', CUDA_VISIBLE_DEVICES='-1', PYTHONIOENCODING='utf-8')
    result = dict(id='PC35', passed=False, python=str(executable), source=str(source),
                  weights_sha256=expected, scope='original model synthetic CPU trial; not clinical accuracy')
    try:
        start = time.monotonic()
        process = subprocess.run([str(executable), str(ROOT / 'scripts/probe_host_model.py'),
            str(candidate), expected, str(output / 'probe-result.json')], cwd=ROOT, env=environment,
            capture_output=True, timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
        result['elapsed_seconds'] = round(time.monotonic() - start, 3)
        (output / 'stdout.log').write_bytes(process.stdout)
        (output / 'stderr.log').write_bytes(process.stderr)
        assert process.returncode == 0
        probe = json.loads((output / 'probe-result.json').read_text(encoding='utf-8'))
        assert probe['status'] == 'succeeded', probe
        assert probe['result']['device'] == 'cpu'
        assert probe['result']['runtime']['executable'] == str(executable)
        assert digest(source) == digest(candidate) == expected
        result.update(passed=True, source_and_copy_unchanged=True,
                      runtime_sha256=probe['result']['runtime_sha256'])
    finally:
        (output / 'PC35.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(dict(output=str(output), **result)), flush=True)


if __name__ == '__main__':
    main()
