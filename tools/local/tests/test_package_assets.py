import unittest
from pathlib import Path

import svlink_local


class PackageAssetTests(unittest.TestCase):
 def test_runtime_assets_are_installed_with_package(self):
    package=Path(svlink_local.__file__).parent
    for name in ('EccResourceExport.java','manager.html','catalog.html'):
        self.assertTrue((package/name).is_file(),name)
