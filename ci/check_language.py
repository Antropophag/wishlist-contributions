"""Reject new Cyrillic text, adapting homelab's tracked-file language check."""

import hashlib
import os
import re
import subprocess
from collections import Counter
from pathlib import Path


# Temporary, content-specific allowances for pre-policy documentation and fixtures.
# Editing or duplicating a grandfathered line requires translating it.
baseline = Counter(Path('ci/language-baseline.txt').read_text().splitlines())
failed = False
for raw in subprocess.check_output(['git', 'ls-files', '-z']).split(b'\0'):
    if not raw:
        continue
    path = Path(os.fsdecode(raw))
    if path.is_symlink() or not path.is_file():
        continue
    data = path.read_bytes()
    if b'\0' in data:
        continue
    for number, line in enumerate(data.splitlines(), 1):
        if re.search(r'[\u0400-\u04ff]', line.decode('utf-8', 'replace')):
            key = hashlib.sha256(raw + b'\0' + line).hexdigest()
            baseline[key] -= 1
            if baseline[key] < 0:
                print(f'{path}:{number}: Use English for published text.')
                failed = True
raise SystemExit(int(failed))
