"""Configuration lifecycle checks; actual containers are exercised in QA."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from env import local_docker


class LocalDockerTest(unittest.TestCase):
    def test_demo_requires_init_before_resolving_tools(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(local_docker, 'tools') as tools:
            with self.assertRaisesRegex(ValueError, 'init'):
                local_docker.demo(Path(folder))
            tools.assert_not_called()

    def test_demo_uses_image_runtime_and_fixed_store_and_preserves_previous_catalog(self):
        with tempfile.TemporaryDirectory(prefix='svlink docker ') as folder:
            home = Path(folder)
            local_docker.configure(home)
            previous = (home / 'resources.yml').read_bytes()
            deployment = dict(resourceRoot=str(home / 'private-demo/resources'),
                              catalog=str(home / 'private-demo/catalog.json'),
                              geneLocusRoot=str(home / 'gene-locus-store'),
                              inputVcf=str(home / 'private-demo/sources/input.vcf'))

            def built(command, **kwargs):
                output = home / 'private-demo'
                output.mkdir()
                (output / 'deployment.json').write_text(json.dumps(deployment))

            image_tools = {'java': '/jdk/bin/java', 'javac': '/jdk/bin/javac', 'jar': '/jdk/bin/jar'}
            with patch.object(local_docker, 'tools', return_value=image_tools), \
                    patch.object(local_docker.subprocess, 'run', side_effect=built) as run:
                local_docker.demo(home)
            command = list(map(str, run.call_args.args[0]))
            self.assertEqual(local_docker.sys.executable, command[0])
            self.assertEqual(str(local_docker.SOURCE / 'env/local_site_private_resources.py'), command[1])
            self.assertEqual('demo', command[2])
            self.assertEqual(str(local_docker.SOURCE / 'runtime/annotation'), command[command.index('--runtime') + 1])
            self.assertEqual(str(home / 'gene-locus-store'), command[command.index('--locus-store') + 1])
            self.assertTrue(run.call_args.kwargs['check'])
            for name, tool in image_tools.items():
                self.assertEqual(tool, run.call_args.kwargs['env'][name.upper() + '_BIN'])
            resources = json.loads((home / 'resources.yml').read_text())
            self.assertEqual(deployment['geneLocusRoot'], resources['svlink']['gene-locus-root'])
            self.assertEqual(deployment['resourceRoot'], resources['sdfa']['annotation-resource-root'])
            self.assertEqual(deployment['catalog'], resources['sdfa']['annotation-catalog'])
            self.assertEqual('', resources['sdfa']['local-repository'])
            self.assertEqual('', resources['sdfa']['dbnsfp-context-ecc'])
            self.assertEqual('', resources['sdfa']['dbnsfp-context-ecc-grch37'])
            backups = list(home.glob('resources-before-demo-*.yml'))
            self.assertEqual(1, len(backups))
            self.assertEqual(previous, backups[0].read_bytes())
            self.assertFalse((home / 'resources.yml.partial').exists())

    def test_failed_demo_does_not_replace_configuration_or_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            local_docker.configure(home)
            previous = (home / 'resources.yml').read_bytes()
            with patch.object(local_docker, 'tools', return_value={'java': '/jdk/bin/java'}), \
                    patch.object(local_docker.subprocess, 'run',
                                 side_effect=subprocess.CalledProcessError(1, ['private-builder'])) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    local_docker.demo(home)
            self.assertEqual(1, run.call_count)
            self.assertEqual(previous, (home / 'resources.yml').read_bytes())
            self.assertEqual([], list(home.glob('resources-before-demo-*.yml')))

    def test_missing_image_tool_is_error_not_fallback(self):
        with patch.object(local_docker.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'Missing image tool: java'):
                local_docker.tools()

    def test_init_preserves_user_limits_and_configures_stable_store(self):
        with tempfile.TemporaryDirectory(prefix='svlink docker ') as folder:
            home = Path(folder)
            local_docker.configure(home)
            target = home / 'local.yml'
            value = json.loads(target.read_text())
            self.assertEqual(str(home / 'feedback'), value['svlink']['feedback']['directory'])
            self.assertEqual(.80, value['svlink']['limits']['disk-high-watermark'])
            self.assertEqual(2, value['svlink']['limits']['max-parallel-slots'])
            self.assertEqual(1, value['svlink']['limits']['max-active-jobs'])
            value['svlink']['limits']['java-max-heap'] = '768m'
            target.write_text(json.dumps(value))
            before = target.read_bytes()
            local_docker.configure(home)
            self.assertEqual(before, target.read_bytes())
            resources = json.loads((home / 'resources.yml').read_text())
            self.assertEqual(str(home / 'gene-locus-store'), resources['svlink']['gene-locus-root'])
            self.assertEqual([], json.loads((home / 'resources/catalog.json').read_text()))

    def test_configure_uses_image_scripts_and_preserves_pinned_models(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with patch.object(local_docker, 'SOURCE', Path('/app')), \
                    patch.object(local_docker.sys, 'executable', '/usr/local/bin/python'):
                local_docker.configure(home)
            local = json.loads((home / 'local.yml').read_text())['sdfa']
            self.assertEqual('/usr/local/bin/python', local['report-python'])
            self.assertEqual('/app/tools/result_export/build_report.py', local['report-script'])
            self.assertEqual('/app/tools/result_export/export_results.py', local['export-script'])
            self.assertEqual('/app/runtime/annotation/annotate-ecc-svlink.jar', local['annotate-ecc-jar-path'])
            model = home / 'gene-locus-store' / ('a' * 64) / ('b' * 64) / 'manifest.json'
            model.parent.mkdir(parents=True)
            model.write_text('{"test":"retained"}')
            before = model.read_bytes()
            local_docker.configure(home)
            self.assertEqual(before, model.read_bytes())

    def test_serve_requires_configuration_and_executes_java_with_existing_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with self.assertRaisesRegex(ValueError, 'init'):
                local_docker.serve(home)
            local_docker.configure(home)
            with patch.object(local_docker, 'tools', return_value={'java': '/jdk/bin/java'}), \
                    patch.object(local_docker.os, 'execv') as execute:
                local_docker.serve(home)
            command = execute.call_args.args[1]
            self.assertIn('--spring.profiles.active=server', command)
            self.assertIn('--server.address=0.0.0.0', command)
            self.assertTrue(any(str(home / 'resources.yml') in part for part in command))


if __name__ == '__main__':
    unittest.main()
