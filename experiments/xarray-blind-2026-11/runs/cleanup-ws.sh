#!/bin/bash
# Removes the measurement workspaces of task 11900 and their shells, by absolute path.
set -euo pipefail
for p in /var/tmp/xarray226-ws /var/tmp/xarray226-ws.tools /var/tmp/xarray226-ws.calls.jsonl \
         /var/tmp/xarray226-ws2 /var/tmp/xarray226-ws2.tools /var/tmp/xarray226-ws2.calls.jsonl; do
  # The shell folder is written read-only, so it is made writable first.
  if [ -e "$p" ]; then chmod -R u+w -- "$p"; rm -rf -- "$p"; echo "removed $p"; fi
done
