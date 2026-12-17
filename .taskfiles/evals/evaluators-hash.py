"""Content hash of the server-side evaluator files.

Usage: python evaluators-hash.py <evaluators-dir> <sdk-dir>

Runs both locally and inside the agentevals pod (stdlib only), so the two
hashes are comparable: name and bytes of every *.py, directories in order.
"""

import hashlib
import pathlib
import sys

h = hashlib.sha256()
for d in sys.argv[1:]:
    for f in sorted(pathlib.Path(d).glob("*.py")):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
print(h.hexdigest())
