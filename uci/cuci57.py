#!/usr/bin/env python3
"""uci/cuci57.py -- cuci.py's UCI layer driving the FROZEN v57 engine.

    python3 uci/cuci57.py

v57 is the last pure-HCE release. Plain `cuci.py` is the live engine, which
since v58 arms the NNUE net, so it cannot stand in for v57 in a match that
is specifically about where the hand-crafted eval finished.

The work is done by uci/cuci_old.py, which fills in what cuci.py expects and a
snapshot does not have. This file used to import the snapshot bare and died at
startup on the first such attribute (RFP_MARGIN). To check that the right
engine runs: v57's bench is 1,145,629 nodes.
"""
import os
import runpy
import sys

sys.argv = [sys.argv[0], "57"] + sys.argv[1:]
runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "cuci_old.py"), run_name="__main__")
