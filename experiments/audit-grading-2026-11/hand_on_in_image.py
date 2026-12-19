"""The line `hooks._hand_on` adds to a lint image, run in a throwaway container of a real lint image (no network,
removed after), then the tool by its bare name and by `python -m` with the prepared environment's python
(issue #255, item G). Engine interpreter. Usage: hand_on_in_image.py <lint image> <tool>"""
import json
import subprocess
import sys

from blamingo_engine import hooks

image, tool = sys.argv[1], sys.argv[2]
script = json.loads(hooks._hand_on([tool]).removeprefix("RUN "))[2]
check = ("set -e; echo before:; /opt/venv/bin/python -m $TOOL --version 2>&1 | head -1 || true; "
         "/opt/venv/bin/python -c \"$HAND_ON\" >/dev/null 2>&1; echo after:; "
         "$TOOL --version 2>&1 | head -1; /opt/venv/bin/python -m $TOOL --version 2>&1 | head -1; "
         "/opt/lint/bin/$TOOL --version 2>&1 | head -1; readlink /opt/venv/bin/$TOOL")
done = subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", "0", "-e", f"HAND_ON={script}",
                       "-e", f"TOOL={tool}", "--entrypoint", "sh", image, "-c", check], capture_output=True, text=True)
print(done.stdout + done.stderr)
print("exit", done.returncode)
