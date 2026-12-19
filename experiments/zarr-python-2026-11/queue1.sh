#!/bin/bash
X=~/blamingo-runs/zarr-exp
q() { echo "=== $(date -u +%FT%TZ) $*" >> $X/queue.log; }
q "rerun of the baseline attempts that ended AgentTimeout"
$X/rs.sh baseline --tasks zarr-developers__zarr-python-4218,zarr-developers__zarr-python-4377,zarr-developers__zarr-python-4581 --label baseline --variant none --attempts 2 --jobs 3 --max-cost 3.00
q "starts heldout-none"
$X/driver.sh held_out heldout-none none 3 3.00 || { q "heldout-none driver exit $?, queue stops"; exit 1; }
while [ ! -f ~/blamingo/engine/variants/zarr-diagnosed.patch ]; do sleep 30; done
q "starts heldout-diagnosed"
$X/driver.sh held_out heldout-diagnosed zarr-diagnosed 3 3.00 || { q "heldout-diagnosed driver exit $?, queue stops"; exit 1; }
q "starts heldout-generic"
$X/driver.sh held_out heldout-generic zarr-generic 3 3.00 || { q "heldout-generic driver exit $?, queue stops"; exit 1; }
q "starts working-diagnosed"
$X/driver.sh working working-diagnosed zarr-diagnosed 2 3.00 || { q "working-diagnosed driver exit $?, queue stops"; exit 1; }
q "queue done"
