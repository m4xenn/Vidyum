"""Explicitly start the offline fixture on the previous release, resume on current code."""
from pathlib import Path
import json
import sys
import unittest

from test_recovery_transfer_local import RecoveryTransferTests, ROOT


class UpgradeTransfer(RecoveryTransferTests):
    start_source = ROOT/'source-sync/src'


if __name__=='__main__':
    release = UpgradeTransfer.start_source.parent
    if json.loads((release/'version.json').read_bytes())['version']!='1.4.11':
        raise RuntimeError('Requires the previous 1.4.11 release source')
    print('Start on 1.4.11, resume on working source',flush=True)
    result=unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(UpgradeTransfer))
    sys.exit(not result.wasSuccessful())
