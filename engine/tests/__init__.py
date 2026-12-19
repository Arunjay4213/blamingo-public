# The tests import their helpers (madeupkey, standin_runset, test_limits) by their own names, which works when this
# folder is on sys.path: `discover -s tests` puts it there, `python -m unittest tests.test_limits` does not.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
