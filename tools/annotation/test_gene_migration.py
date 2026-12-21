"""Exercise the transferable bundle with real ECC fixtures, without SSH."""
import ctypes
import errno
import fcntl
import gzip
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools.annotation import test_gene_feature_ecc as fixture

ROOT = Path(__file__).resolve().parents[2]


class PublicationCompatibilityTest(unittest.TestCase):
    def test_old_python_has_actionable_startup_error(self):
        runner = (ROOT / 'tools/annotation/migrate_genome_annotation_resources.sh').read_text()
        prefix = runner.split("<<'PY'\n", 1)[1].split('\ndef main():', 1)[0]
        with patch.object(sys, 'version_info', (3, 5, 10)):
            with self.assertRaisesRegex(SystemExit, 'Python >=3.6.*PYTHON_BIN'):
                exec(prefix, {})

    def test_unsupported_rename_flags_publish_without_overwriting(self):
        runner = (ROOT / 'tools/annotation/migrate_genome_annotation_resources.sh').read_text()
        namespace = {}
        exec(runner.split("<<'PY'\n", 1)[1].split('\ndef main():', 1)[0], namespace)
        publish = namespace['publish_without_replacing']
        # Replay Linux filesystems that reject RENAME_NOREPLACE, with real
        # directory/symlink operations for the probe and final publication.
        for error in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, errno.EACCES):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / 'left'; target = Path(tmp) / 'right'
                source.mkdir(); target.mkdir()
                (source / 'model.ecc').write_bytes(b'verified model')
                def unsupported(*args):
                    ctypes.set_errno(error)
                    return -1
                with patch.object(namespace['platform'], 'system', return_value='Linux'), \
                     patch.object(namespace['ctypes'], 'CDLL', return_value=SimpleNamespace(renameat2=unsupported)):
                    if error == errno.EACCES:
                        with self.assertRaises(PermissionError):publish(source, target)
                        self.assertFalse(target.is_symlink())
                        continue
                    with self.assertRaises(FileExistsError):publish(source, target)
                    self.assertEqual([], list(target.iterdir()))
                    target.rmdir()
                    # A dangling symlink is also an existing protected target.
                    target.symlink_to('missing')
                    with self.assertRaises(FileExistsError):publish(source, target)
                    self.assertEqual('missing', os.readlink(target))
                    target.unlink()
                    self.assertEqual('symlink-noreplace', publish(source, target))
                    self.assertTrue(source.is_dir())
                    self.assertTrue(target.is_symlink())
                    self.assertFalse(os.path.isabs(os.readlink(target)))
                    self.assertEqual(b'verified model', (target / 'model.ecc').read_bytes())


class GeneMigrationTest(unittest.TestCase):
    @staticmethod
    def write_gtf(path, source):
        with gzip.open(path, 'wt') as out:
            out.write('chr1\t%s\tgene\t100\t900\t.\t+\t.\tgene_id "g1"; gene_name "Gene1";\n' % source)
            out.write('chr1\t%s\ttranscript\t100\t900\t.\t+\t.\tgene_id "g1"; transcript_id "t1"; gene_name "Gene1";\n' % source)
            out.write('chr1\t%s\texon\t100\t200\t.\t+\t.\tgene_id "g1"; transcript_id "t1"; gene_name "Gene1";\n' % source)
            out.write('chr1\t%s\texon\t800\t900\t.\t+\t.\tgene_id "g1"; transcript_id "t1"; gene_name "Gene1";\n' % source)

    @staticmethod
    def write_assembly_report(path):
        path.write_text('# Sequence-Name\tSequence-Role\tAssigned-Molecule\tAssigned-Molecule-Location/Type\tGenBank-Accn\tRelationship\tRefSeq-Accn\tAssembly-Unit\tSequence-Length\tUCSC-style-name\n'
                        '1\tassembled-molecule\t1\tChromosome\tCM000663.1\t=\tNC_000001.10\tPrimary Assembly\t249250621\tchr1\n')

    def test_verified_bundle_migration_and_failure_boundaries(self):
        pack = ROOT / 'tools/annotation/package_gene_ecc_migration.sh'
        self.assertTrue(pack.is_file(), 'Transferable migration packager is missing')
        fixture.GeneFeatureEccTest.setUpClass()
        try:
            with tempfile.TemporaryDirectory(prefix='gene migration ') as tmp:
                tmp = Path(tmp)
                archive = tmp / 'migration.tar.gz'
                subprocess.run(['bash', str(pack), str(archive)], check=True, capture_output=True)
                old_archive=archive.read_bytes()
                checksum=Path(str(archive)+'.sha256');old_checksum=checksum.read_bytes()
                duplicate=subprocess.run(['bash',str(pack),str(archive)],capture_output=True,text=True)
                self.assertNotEqual(0,duplicate.returncode)
                self.assertIn('Use a new archive filename',duplicate.stderr)
                self.assertEqual(old_archive,archive.read_bytes())
                self.assertEqual(old_checksum,checksum.read_bytes())
                with tarfile.open(archive) as bundle:
                    bundle.extractall(tmp, filter='data')
                runner = tmp / 'svlink-gene-rna-v2/migrate_genome_annotation_resources.sh'
                output = tmp / 'resources/release v2'
                source = fixture.GeneFeatureEccTest.flat
                second_source=tmp/'refseq-flat.ecc'
                subprocess.run(['java','-cp',fixture.GeneFeatureEccTest.cp,'Fixture',str(second_source)],check=True,capture_output=True)
                chm13_source=tmp/'refseq-chm13-flat.ecc'
                subprocess.run(['java','-cp',fixture.GeneFeatureEccTest.cp,'Fixture',str(chm13_source),'T2T-CHM13v2.0'],check=True,capture_output=True)
                gencode37=tmp/'gencode37.gtf.gz';refseq37=tmp/'refseq37.gtf.gz';assembly=tmp/'assembly-report.txt'
                self.write_gtf(gencode37,'GENCODE');self.write_gtf(refseq37,'RefSeq');self.write_assembly_report(assembly)
                before = source.read_bytes()
                def run(*args, env=None):
                    return subprocess.run(['bash', str(runner), '--gencode', str(source),
                                           '--refseq',str(second_source),
                                           '--gencode-grch37-gtf',str(gencode37),'--gencode-grch37-assembly-report',str(assembly),
                                           '--refseq-grch37-gtf',str(refseq37),'--refseq-grch37-assembly-report',str(assembly),
                                           '--refseq-chm13',str(chm13_source),
                                           '--output', str(output), *args], capture_output=True, text=True,
                                          env=env if env is not None else dict(os.environ, PYTHON_BIN=sys.executable))
                result = run()
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                manifest = json.loads((output / 'migration.json').read_text())
                self.assertEqual('PASSED', manifest['status'])
                self.assertEqual(shutil.which(os.environ.get('JAVA_BIN','java')),manifest['javaExecutable'])
                self.assertTrue(manifest['javaVersion'])
                self.assertEqual(sys.executable,manifest['pythonExecutable'])
                self.assertTrue(manifest['pythonVersion'])
                self.assertIn('Python executable: '+sys.executable,result.stdout)
                self.assertIn('Java executable: '+manifest['javaExecutable'],result.stdout)
                self.assertTrue(manifest['resources'][0]['verification']['exactFeatures'])
                self.assertEqual(22, manifest['resources'][0]['source']['recordCount'])
                self.assertEqual(before, source.read_bytes())
                self.assertTrue((output / 'gene.gene-rna.ecc').is_file())
                self.assertTrue((output / 'refseq.gene-rna.ecc').is_file())
                self.assertTrue((output / 'gene-grch37.gene-rna.ecc').is_file())
                self.assertTrue((output / 'refseq-grch37.gene-rna.ecc').is_file())
                self.assertTrue((output / 'refseq-chm13.gene-rna.ecc').is_file())
                self.assertEqual(5,len(manifest['resources']))
                entries=json.loads((output / 'catalog.entries.json').read_text())
                self.assertEqual({'gene':'GRCh38','refseq':'GRCh38','gene_grch37':'GRCh37',
                                  'refseq_grch37':'GRCh37','refseq_chm13':'T2T-CHM13v2.0'},
                                 {entry['id']:entry['assembly'] for entry in entries})
                self.assertTrue(all(entry['geneModelSchema']=='svevi-gene-rna/v2' for entry in entries))
                self.assertFalse(any((output / resource['id']).exists() for resource in manifest['resources']))
                self.assertNotEqual(0, run().returncode, 'Existing output must never be replaced')
                # Exercise the full bundle with both server failure modes:
                # unsupported rename flags and Python 3.6 subprocess keywords.
                python_wrapper=tmp/'unsupported-rename-python'
                python_wrapper.write_text('#!'+sys.executable+'\n'
                    'import ctypes, errno, subprocess, sys\nfrom types import SimpleNamespace\n'
                    'real_popen=subprocess.Popen\nreal_run=subprocess.run\n'
                    'def python36_run(*args,**kwargs):\n'
                    '    if "capture_output" in kwargs:\n'
                    '        raise TypeError("__init__() got an unexpected keyword argument \'capture_output\'")\n'
                    '    return real_run(*args,**kwargs)\n'
                    'def python36_popen(*args,**kwargs):\n'
                    '    for name in ("capture_output","text"):\n'
                    '        if name in kwargs:\n'
                    '            raise TypeError("__init__() got an unexpected keyword argument %r" % name)\n'
                    '    return real_popen(*args,**kwargs)\n'
                    'subprocess.Popen=python36_popen\nsubprocess.run=python36_run\n'
                    'def unsupported(*args):\n    ctypes.set_errno(errno.EINVAL)\n    return -1\n'
                    'ctypes.CDLL=lambda *a,**kw:SimpleNamespace(renameat2=unsupported,renamex_np=unsupported)\n'
                    'sys.argv=sys.argv[1:]\n'
                    'exec(compile(sys.stdin.read(),"<migration>","exec"))\n')
                python_wrapper.chmod(0o755)
                output=tmp/'resources/shared-filesystem'
                result=run(env=dict(os.environ,PYTHON_BIN=str(python_wrapper)))
                self.assertEqual(0,result.returncode,result.stdout+result.stderr)
                self.assertTrue(output.is_symlink())
                shared_manifest=json.loads((output/'migration.json').read_text())
                self.assertEqual('PASSED',shared_manifest['status'])
                self.assertEqual('symlink-noreplace',shared_manifest['publicationMode'])
                self.assertEqual(output.resolve(),Path(shared_manifest['backingDirectory']).resolve())
                self.assertTrue(all(r['verification']['exactFeatures'] for r in shared_manifest['resources']))
                self.assertNotEqual(0,run(env=dict(os.environ,PYTHON_BIN=str(python_wrapper))).returncode)
                output = tmp / 'resources/locked'
                with (output.parent / '.gene-rna-v2-migration.lock').open('a+b') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertNotEqual(0, run().returncode)
                self.assertFalse(output.exists())
                # A destination created during conversion must not be replaced.
                real_java=shutil.which('java');wrapper=tmp/'race-java'
                wrapper.write_text('#!/usr/bin/env bash\nfor token in "$@"; do\n'
                                   '  if [[ "$token" == convert ]]; then mkdir '+shlex.quote(str(output))+'; fi\ndone\n'
                                   'exec '+shlex.quote(real_java)+' "$@"\n')
                wrapper.chmod(0o755)
                result=run(env=dict(os.environ,JAVA_BIN=str(wrapper)))
                self.assertNotEqual(0,result.returncode)
                self.assertIn('Java executable: '+str(wrapper),result.stdout)
                self.assertTrue(output.is_dir());self.assertEqual([],list(output.iterdir()))
                output.rmdir()
                result=run(env=dict(os.environ,JAVA_BIN=str(wrapper),PYTHON_BIN=str(python_wrapper)))
                self.assertNotEqual(0,result.returncode)
                self.assertFalse(output.is_symlink())
                self.assertTrue(output.is_dir());self.assertEqual([],list(output.iterdir()))
                output.rmdir()
                # TERM the supervisor while a converter and child are active.
                marker=tmp/'sleep.pid';wrapper=tmp/'sleep-java'
                wrapper.write_text('#!/usr/bin/env bash\nfor token in "$@"; do\n'
                                   '  if [[ "$token" == convert ]]; then\n'
                                   '    sleep 120 &\n    echo "$!" > '+shlex.quote(str(marker))+'\n    wait\n    exit 0\n  fi\ndone\n'
                                   'exec '+shlex.quote(real_java)+' "$@"\n')
                wrapper.chmod(0o755)
                process=subprocess.Popen(['bash',str(runner),'--gencode',str(source),'--output',str(output)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=dict(os.environ,JAVA_BIN=str(wrapper)))
                try:
                    deadline=time.monotonic()+15
                    while not marker.exists()and process.poll()is None and time.monotonic()<deadline:time.sleep(.05)
                    self.assertTrue(marker.exists(),'Converter did not start')
                    process.terminate();stdout,stderr=process.communicate(timeout=10)
                    self.assertEqual(130,process.returncode,stdout+stderr)
                    child=subprocess.run(['ps','-p',marker.read_text().strip(),'-o','stat='],capture_output=True,text=True)
                    self.assertTrue(child.returncode!=0 or 'Z'in child.stdout,child.stdout)
                    self.assertFalse(output.exists())
                finally:
                    if process.poll()is None:process.terminate();process.communicate(timeout=10)
                bad = tmp / 'grch37.ecc'
                subprocess.run(['java', '-cp', fixture.GeneFeatureEccTest.cp, 'Fixture', str(bad), 'GRCh37'], check=True, capture_output=True)
                result = subprocess.run(['bash', str(runner), '--gencode', str(bad), '--output', str(output)], capture_output=True, text=True)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(output.exists(), 'Failed validation must not publish a release')
                jar = runner.parent / 'runtime/annotate-ecc-svlink.jar'
                with jar.open('ab') as stream:
                    stream.write(b'tampered')
                result = run()
                self.assertNotEqual(0, result.returncode)
                self.assertIn('SHA256', result.stderr)
                self.assertFalse(output.exists())
        finally:
            fixture.GeneFeatureEccTest.tearDownClass()


if __name__ == '__main__':
    unittest.main()
