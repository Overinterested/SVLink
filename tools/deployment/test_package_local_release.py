import hashlib
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import package_local_release


class LocalReleaseTest(unittest.TestCase):
    def test_archive_and_manifest_exclude_local_manager_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            included = (
                'backend/libs/SDFA5.0.jar',
                'backend/libs/ecc-alpha-5.1.jar',
                'backend/libs/ecc-alpha-5.1-web.jar',
                'env/annotation_resources_manage/run.sh',
                'tools/result_export/open-targets-genes.json',
                'docs/dbnsfp-reenable-20261107.md',
            )
            excluded = (
                'env/annotation_resources_manage/_state/registry.sqlite',
                'env/annotation_resources_manage/_state/log/service.log.previous',
                'env/.DS_Store',
            )
            for name in included + excluded:
                member = root / name
                member.parent.mkdir(parents=True, exist_ok=True)
                member.write_text(name, encoding='utf-8')
            output = root / 'release.tar.gz'
            with patch.object(package_local_release, 'ROOT', root):
                package_local_release.package(output)

            with tarfile.open(output, 'r:gz') as archive:
                prefix = f'svevi-local-site-{package_local_release.VERSION}/'
                self.assertCountEqual(
                    archive.getnames(), [prefix + name for name in (*included, 'manifest.sha256')],
                )
                with archive.extractfile(prefix + 'manifest.sha256') as manifest:
                    self.assertCountEqual(
                        manifest.read().decode().splitlines(),
                        [f'{hashlib.sha256(name.encode()).hexdigest()}  {name}' for name in included],
                    )


if __name__ == '__main__':
    unittest.main()
