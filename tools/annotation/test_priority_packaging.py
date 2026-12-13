import hashlib
import json
import os
from pathlib import Path
import tempfile
import tarfile
import subprocess
import shutil
import unittest

from package_priority_ecc import RESOURCES, collect, sha256
from import_priority_ecc_bundle import import_bundle


class PriorityPackagingTest(unittest.TestCase):
    def setup_sources(self,root):
        main=root/'main';enhancer=root/'enhancer';gene=root/'gene'
        states={'main':[],'enhancer':[]}
        for name,assembly,category,rid,label,origin in RESOURCES:
            source=gene if origin=='gene' else (main if origin=='main' else enhancer)/assembly/name
            source.mkdir(parents=True)
            (source/(name+'.ecc')).write_bytes(('fixture '+name).encode())
            (source/(name+'.ecc.ranges.tsv')).write_text('contig\trange_start\trange_end\trecord_start\trecord_end\nchr1\t1\t10\t0\t0\n')
            provenance=dict(assembly=assembly,release='fixture',sourceUrl='https://example.org/test')
            if origin=='gene':provenance=dict(assembly=assembly,exportHeaderDate='2026-10-10')
            (source/'provenance.json').write_text(json.dumps(provenance))
            # A huge/unwanted source file and intermediate must never enter a package.
            (source/'normalized.tsv').write_text('not packaged')
            if origin!='gene':
                log=source/'build.log';log.write_text('SUCCEEDED')
                states[origin].append('\t'.join([name,assembly,'SUCCEEDED',str(source),str(log)]))
        for origin,run in [('main',main),('enhancer',enhancer)]:
            (run/'metadata').mkdir()
            (run/'metadata/build-status.tsv').write_text('resource\tassembly\tstatus\toutput\tlog\n'+'\n'.join(states[origin])+'\n')
        return main,gene,enhancer

    def test_collect_and_import_keeps_assemblies_and_merges_reference_genes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);main,gene,enhancer=self.setup_sources(root)
            bundle=root/'sdfa-priority-ecc-20261012'
            inputs=collect(main,gene,enhancer,bundle)
            self.assertEqual(8,len(inputs))
            self.assertFalse(list(bundle.rglob('normalized.tsv')))
            manifest=json.loads((bundle/'manifest.json').read_text())
            self.assertEqual((5,3),(manifest['grch38Count'],manifest['chm13Count']))
            catalog=json.loads((bundle/'resources-grch38.json').read_text())
            self.assertEqual(5,len(catalog))
            self.assertEqual('dosage',next(r for r in catalog if r['id']=='clingen_gene')['category'])
            archive=root/'bundle.tar.gz'
            with tarfile.open(str(archive),'w:gz') as stream:stream.add(str(bundle),arcname=bundle.name)
            Path(str(archive)+'.sha256').write_text(sha256(archive)+'  /server/path/bundle.tar.gz\n')
            old=root/'old';old.mkdir()
            (old/'gene.ecc').write_bytes(b'old gene ECC')
            (old/'gene.ecc.ranges.tsv').write_text('old ranges')
            old_catalog=root/'old.json'
            old_catalog.write_text(json.dumps([dict(id='gene',path='gene.ecc',assembly='GRCh38',category='gene',available=True),
                                                dict(id='clinvar',path='absent.ecc',available=False)]))
            result=import_bundle(archive,root/'imported',old,old_catalog)
            merged=json.loads((result/'resources-combined.json').read_text())
            self.assertEqual(9,len(merged))
            self.assertEqual(1,sum(r['id']=='clinvar' for r in merged))
            gene_resource=next(r for r in merged if r['id']=='gene')
            self.assertEqual(b'old gene ECC',(result/'ecc'/gene_resource['path']).read_bytes())
            self.assertEqual('export-2026-10-10',next(r for r in merged if r['id']=='clingen_gene')['release'])

    def test_failed_resource_cannot_be_packaged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);main,gene,enhancer=self.setup_sources(root)
            state=enhancer/'metadata/build-status.tsv'
            state.write_text(state.read_text().replace('SUCCEEDED','FAILED'))
            with self.assertRaises(ValueError):collect(main,gene,enhancer,root/'bundle')

    def test_transfer_checksum_failure_never_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/'bad.tar.gz'
            archive.write_bytes(b'corrupt transfer')
            Path(str(archive)+'.sha256').write_text('0'*64+'  bad.tar.gz\n')
            with self.assertRaises(ValueError):import_bundle(archive,root/'output')
            self.assertFalse((root/'output').exists())

    def test_archive_traversal_is_rejected(self):
        import io
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/'bad.tar.gz'
            with tarfile.open(str(archive),'w:gz') as stream:
                item=tarfile.TarInfo('bundle/../../outside');item.size=4
                stream.addfile(item,io.BytesIO(b'nope'))
            Path(str(archive)+'.sha256').write_text(sha256(archive)+'  bad.tar.gz\n')
            with self.assertRaises(ValueError):import_bundle(archive,root/'output')
            self.assertFalse((root/'output').exists())
            self.assertFalse((root/'outside').exists())

    def test_terminal_entry_selects_only_available_matching_assembly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);bin_dir=root/'bin';bin_dir.mkdir()
            fake_java=bin_dir/'java'
            fake_java.write_text('#!/usr/bin/env python3\nimport sys\nprint("\\n".join(sys.argv[1:]))\n')
            fake_java.chmod(0o755)
            catalog=root/'resources.json'
            catalog.write_text(json.dumps([dict(id='grch38',available=True,assembly='GRCh38'),
                dict(id='chm13',available=True,assembly='T2T-CHM13v2.0'),dict(id='disabled',available=False,assembly='GRCh38')]))
            jar=root/'fixture.jar';jar.write_bytes(b'fixture')
            source=root/'input.vcf';source.write_text('fixture')
            result=subprocess.run(['bash',str(Path(__file__).with_name('run_full_annotation.sh')),str(source),str(root/'output')],
                env=dict(os.environ,PATH=str(bin_dir)+':'+os.environ['PATH'],SDFA_ASSEMBLY='GRCh38',
                         SDFA_ECC_ROOT=str(root),SDFA_ECC_CATALOG=str(catalog),SDFA_ANNOTATE_ECC_JAR=str(jar)),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertEqual(0,result.returncode,result.stderr)
            self.assertIn('--resources\ngrch38\n',result.stdout)
            self.assertNotIn('\nchm13\n',result.stdout)
            self.assertNotIn('\ndisabled\n',result.stdout)

    @unittest.skipUnless(os.environ.get('ECC_JAR') and shutil.which('javac'), 'ECC_JAR and JDK required')
    def test_server_shell_packages_eight_real_ecc_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);main,gene,enhancer=self.setup_sources(root)
            script_dir=Path(__file__).parent.resolve()
            classes=root/'classes';classes.mkdir()
            jar=os.environ['ECC_JAR']
            subprocess.run(['javac','-cp',jar,'-d',str(classes),str(script_dir/'SortedIntervalEccBuilder.java'),
                            str(script_dir/'AddEccRangeOptions.java')],check=True)
            for assembly in ('GRCh38','T2T-CHM13v2.0'):
                raw=root/(assembly+'.raw.ecc');indexed=root/(assembly+'.ecc')
                subprocess.run(['java','-cp',str(classes)+':'+jar,'SortedIntervalEccBuilder',str(raw),'fixture','test',assembly],
                    input='1\tchr1\t1\t10\tid\t{}\n',universal_newlines=True,check=True,stdout=subprocess.PIPE)
                subprocess.run(['java','-cp',str(classes)+':'+jar,'AddEccRangeOptions',str(raw),str(indexed),'1'],check=True,stdout=subprocess.PIPE)
                for name,asm,category,rid,label,origin in RESOURCES:
                    if asm!=assembly:continue
                    source=gene if origin=='gene' else (main if origin=='main' else enhancer)/assembly/name
                    shutil.copy2(str(indexed),str(source/(name+'.ecc')))
                    shutil.copy2(str(indexed)+'.ranges.tsv',str(source/(name+'.ecc.ranges.tsv')))
            archive=root/'result.tar.gz'
            proc=subprocess.run(['bash',str(script_dir/'package_priority_ecc.sh')],
                env=dict(os.environ,PRIORITY_MAIN_RUN=str(main),CLINGEN_GENE_DIR=str(gene),ENHANCER_RUN=str(enhancer),PRIORITY_ARCHIVE=str(archive)),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
            self.assertEqual(0,proc.returncode,proc.stdout+proc.stderr)
            self.assertEqual(8,proc.stdout.count('[ECC_VERIFIED]'))
            self.assertTrue(archive.is_file())
            self.assertEqual(sha256(archive),Path(str(archive)+'.sha256').read_text().split()[0])
            result=import_bundle(archive,root/'imported')
            self.assertEqual(8,len(list(result.rglob('*.ecc'))))
            manifest=json.loads((result/'manifest.json').read_text())
            self.assertTrue(all(entry['records']==1 for entry in manifest['resources']))


if __name__=='__main__':unittest.main()
