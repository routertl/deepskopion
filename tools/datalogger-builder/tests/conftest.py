# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""Import roots for the datalogger-builder tests.

The tests import the builder's modules (``configurator``, ``datalogger_gather_gen``)
and sibling test modules (``test_cli_configurator``) by bare name. Several test files
put tools/datalogger-builder on sys.path themselves at import time;
test_cli_configurator_fit_reports.py does not, so it collected only when a sibling had
already run or when pytest started in this directory. Run from the repository root,
alone, it failed collection with "ModuleNotFoundError: No module named
'configurator'". Putting both directories on sys.path here, before any test module of
this directory is collected, makes every file collect on its own from any cwd.
"""
import sys
from pathlib import Path

_TESTS = Path(__file__).resolve().parent            # tools/datalogger-builder/tests
_BUILDER = _TESTS.parent                            # tools/datalogger-builder

for _p in (_BUILDER, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
