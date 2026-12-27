"""Run only from the root-owned system service directory, using python3 -IB."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from component_updates.runtime import main

if __name__ == '__main__':
    main(sys.argv[1])
