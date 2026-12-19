#!/bin/bash
X=~/blamingo-runs/zarr-exp
q() { echo "=== $(date -u +%FT%TZ) $*" >> $X/queue.log; }
while pgrep -f "driver.sh held_out heldout-diagnosed" >/dev/null; do sleep 20; done
q "queue2: heldout-none for the 6 tasks the chunk bug left out"
$X/rs.sh heldout-none --tasks zarr-developers__zarr-python-4270,zarr-developers__zarr-python-4342,zarr-developers__zarr-python-4376,zarr-developers__zarr-python-4387,zarr-developers__zarr-python-4506,zarr-developers__zarr-python-4595 --label heldout-none --variant none --attempts 3 --jobs 4 --max-cost 6.00
q "queue2: starts heldout-generic"
$X/driver.sh held_out heldout-generic zarr-generic 3 6.00 || { q "heldout-generic driver exit $?, queue stops"; exit 1; }
q "queue2: starts working-diagnosed"
$X/driver.sh working working-diagnosed zarr-diagnosed 2 6.00 || { q "working-diagnosed driver exit $?, queue stops"; exit 1; }
q "queue2 done"
