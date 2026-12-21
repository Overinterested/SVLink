"""Focused launcher checks; full website startup is exercised separately in QA."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_site


class LocalSiteTest(unittest.TestCase):
    def test_readiness_rejects_backend_without_feedback_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / 'logs').mkdir()
            def response(url):
                if url.endswith('/contact/config'):
                    raise OSError('missing contact controller')
                if url.endswith('/resources/annotation'):
                    return b'[]'
                return b'<html></html>' if url.endswith('/') else b'{}'
            with patch.object(local_site, 'fetch', side_effect=response):
                with self.assertRaisesRegex(OSError, 'missing contact controller'):
                    local_site.check(home, {'backend_port': 8091, 'frontend_port': 5182})

    def test_readiness_accepts_configured_feedback_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / 'logs').mkdir()
            def response(url):
                if url.endswith('/contact/config'):
                    return b'{"enabled":false,"retentionDays":90}'
                if url.endswith('/resources/annotation'):
                    return b'[]'
                return b'<html></html>' if url.endswith('/') else b'{}'
            with patch.object(local_site, 'fetch', side_effect=response):
                local_site.check(home, {'backend_port': 8091, 'frontend_port': 5182})
            self.assertFalse(json.loads((home / 'logs/check.json').read_text())['feedbackEnabled'])

    def test_annotation_child_uses_selected_jdk_despite_old_parent_environment(self):
        tools = local_site.jdk()
        with patch.dict(os.environ, {'JAVA_HOME': '/old-java', 'PATH': '/old-java/bin:/usr/bin',
                                     'JAVA_TOOL_OPTIONS': '-invalid-option', 'SDFA_LOCAL_REPOSITORY': '/foreign',
                                     'PYTHONPATH': '/foreign-python', 'PYTHONHOME': '/foreign-home',
                                     'JAVA_BIN': '/foreign-java'}):
            env = local_site.service_environment(Path('/tmp/local-site-test'), tools)
            child = subprocess.run(['java', '-version'], env=env, capture_output=True, text=True)
        self.assertEqual(0, child.returncode, child.stderr)
        self.assertIn('17.', child.stderr + child.stdout)
        self.assertEqual(str(Path(tools['java']).parent.parent), env['JAVA_HOME'])
        self.assertNotIn('JAVA_TOOL_OPTIONS', env)
        self.assertNotIn('SDFA_LOCAL_REPOSITORY', env)
        for key in ('PYTHONPATH', 'PYTHONHOME', 'JAVA_BIN'):
            self.assertNotIn(key, env)

    def test_conda_jdk_precedes_an_inherited_host_java_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp)
            actual = prefix / 'lib/jvm/bin'
            actual.mkdir(parents=True)
            (prefix / 'bin').mkdir()
            for name in ('java', 'javac', 'jar'):
                (actual / name).touch()
                (prefix / 'bin' / name).symlink_to(actual / name)
            with patch.dict(os.environ, {'CONDA_PREFIX': str(prefix), 'JAVA_HOME': '/host-java',
                                         'SVLINK_JAVA_HOME': ''}), patch('local_site.subprocess.run') as run:
                run.return_value = subprocess.CompletedProcess([], 0, '17.0.1', '')
                tools = local_site.jdk()
            self.assertEqual(str((actual / 'java').resolve()), tools['java'])
            self.assertEqual(str((actual / 'javac').resolve()), tools['javac'])

    def test_occupied_port_is_rejected_without_affecting_listener(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            with self.assertRaisesRegex(ValueError, 'occupied'):
                local_site.free_port(listener.getsockname()[1])
            self.assertGreater(listener.fileno(), -1)

    def test_conda_jdk_without_prefix_bin_links_precedes_host_java_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            actual = Path(tmp) / 'lib/jvm/bin'
            actual.mkdir(parents=True)
            for name in ('java', 'javac', 'jar'):
                (actual / name).touch()
            with patch.dict(os.environ, {'CONDA_PREFIX': tmp, 'JAVA_HOME': '/host-java',
                                         'SVLINK_JAVA_HOME': ''}), patch('local_site.subprocess.run') as run:
                run.return_value = subprocess.CompletedProcess([], 0, '17.0.1', '')
                tools = local_site.jdk()
            self.assertEqual(str(actual.resolve() / 'java'), tools['java'])

    def test_build_installs_frontend_in_generation_without_touching_source_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            (source / 'frontend/node_modules').mkdir(parents=True)
            (source / 'frontend/package-lock.json').write_text('{}')
            inherited = source / 'frontend/node_modules/keep'
            inherited.write_text('existing service dependency')
            (source / 'env').mkdir()
            (source / 'env/local_site.en.md').write_text('release help')
            home = root / 'home'
            (home / 'builds').mkdir(parents=True)
            (home / 'logs').mkdir()
            jar = root / 'existing.jar'
            jar.write_bytes(b'jar')
            tools = {name: '/jdk/bin/' + name for name in ('java', 'javac', 'jar')}
            config = {}
            with patch.object(local_site, 'SOURCE', source), patch.object(local_site, 'preflight', return_value=tools), \
                    patch.object(local_site, 'run') as run:
                local_site.build(home, config, jar)
            frontend = Path(config['frontend'])
            self.assertNotEqual(source / 'frontend', frontend)
            self.assertFalse((frontend / 'node_modules').exists())
            self.assertEqual('existing service dependency', inherited.read_text())
            self.assertEqual('release help', (frontend.parent / 'env/local_site.en.md').read_text())
            npm = [call for call in run.call_args_list if call.args[0][0] == 'npm']
            self.assertEqual([['npm', 'ci'], ['npm', 'run', 'build']], [call.args[0] for call in npm])
            self.assertTrue(all(call.kwargs['cwd'] == frontend for call in npm))
            runtime_env = next(call.kwargs['env'] for call in run.call_args_list if call.args[0][0] == 'bash')
            self.assertEqual('/jdk/bin/java', runtime_env['JAVA_BIN'])
            self.assertEqual(str(source / 'backend/libs'), runtime_env['SDFA_RUNTIME_LIBS'])

    def test_build_stages_open_targets_index_for_maven(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            for directory in ('backend', 'frontend', 'tools/result_export'):
                (source / directory).mkdir(parents=True)
            index_path = Path('tools/result_export/open-targets-genes.json')
            index_content = b'{"release":"test-release"}\n'
            (source / index_path).write_bytes(index_content)
            home = root / 'site'
            (home / 'logs').mkdir(parents=True)
            tools = {name: '/jdk/bin/' + name for name in ('java', 'javac', 'jar')}

            def run(command, log, cwd=None, env=None):
                if command[0] == 'mvn':
                    self.assertEqual(index_content, (cwd.parent / index_path).read_bytes())
                    jar = cwd / 'target/sdfa-web-server-1.0.0.jar'
                    jar.parent.mkdir()
                    jar.write_bytes(b'jar')

            with patch.object(local_site, 'SOURCE', source), patch.object(local_site, 'preflight', return_value=tools), \
                    patch.object(local_site, 'run', side_effect=run):
                local_site.build(home, {}, None)
            self.assertEqual(b'jar', (home / 'runtime/server.jar').read_bytes())

    def test_configuration_preserves_user_edits_and_space_paths(self):
        with tempfile.TemporaryDirectory(prefix='svlink site ') as tmp:
            home = Path(tmp)
            (home / 'resources').mkdir()
            local_site.configure(home, {})
            target = home / 'local.yml'
            original = target.read_text() + '\n# User limit change\n'
            target.write_text(original)
            local_site.configure(home, {})
            self.assertEqual(original, target.read_text())
            self.assertIn(str(home), original)
            self.assertEqual([], json.loads((home / 'resources/catalog.json').read_text()))

    def test_stop_never_signals_a_reused_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
            try:
                local_site.write_json(home / 'processes.json',
                    {'backend': {'pid': child.pid, 'identity': 'a different process'}})
                with self.assertRaisesRegex(ValueError, 'reused'):
                    local_site.stop(home)
                self.assertIsNone(child.poll())
            finally:
                child.terminate()
                child.wait()


if __name__ == '__main__':
    unittest.main()
