import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from plan_assembly_completion import plan, write_plan
from collection_pipeline import entries
from assembly_runtime import require_compute_host

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def resource(rid, assembly, category='interval', paths=None):
    return dict(resourceId=rid, assembly=assembly, category=category, files=[
        dict(kind='ecc', bytes=100, path=p, metadata=dict(release='test'), streamAudit=dict(status='PASSED'))
        for p in (paths or ['/r/'+rid+'/'+assembly+'/resource.ecc'])])


class CompletionPlanTest(unittest.TestCase):
    def test_login_nodes_refused_even_if_allowlisted(self):
        for host in ['web01','pogweb01','login01.example.org']:
            with self.assertRaisesRegex(RuntimeError,'login node'):
                require_compute_host(host,host.split('.')[0])
        self.assertEqual('compute01',require_compute_host('compute01.example.org','compute01'))
        with self.assertRaisesRegex(RuntimeError,'not in ASSEMBLY_COMPUTE_HOSTS'):
            require_compute_host('other-node','compute01')

    def test_missing_only_components_not_assemblies_or_versions_guessed(self):
        snapshot = dict(generatedAt='old', host='server', resources=[
            resource('cytoband', 'GRCh38'), resource('dbvar_studies', 'GRCh38', paths=['/r/dbVar_nstd102.ecc', '/r/dbVar_nstd186.ecc']),
            resource('dbnsfp', 'GRCh38'), resource('hgnc', 'Independent'), resource('refseq', 'CHM13'),
            resource('gencode', 'GRCh37', 'gene_model'), resource('gencode', 'GRCh38', 'gene_model')])
        value = plan(snapshot, entries(HERE/'collection-manifest.json'))
        by_key = {r['key']: r for r in value['resources']}
        self.assertEqual('OFFICIAL_DOWNLOAD', by_key['cytoband@GRCh37@main']['action'])
        self.assertEqual('PRESENT', by_key['gencode@GRCh37@main']['action'])
        self.assertIn('dbvar_studies@GRCh37@nstd102', by_key)
        self.assertIn('dbvar_studies@GRCh37@nstd186', by_key)
        self.assertFalse(any(r['resourceId'] in ('dbnsfp', 'refseq', 'hgnc') for r in value['resources']))
        self.assertTrue(all(not r['activationAllowed'] for r in value['resources']))
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)/'plan'
            write_plan(value, output)
            direct = entries(output/'native-targets.json')
            self.assertIn('cytoband@GRCh37@main', {r['key'] for r in direct})
            self.assertTrue(all(r['assembly']=='GRCh37' for r in direct))
            with self.assertRaises(FileExistsError): write_plan(value, output)

    def test_failed_existing_is_an_audit_need_not_a_missing_assembly(self):
        r = resource('phylop', 'GRCh37', 'conservation')
        r['files'][0]['streamAudit']['status'] = 'FAILED'
        result = plan(dict(resources=[r]), [])['resources']
        self.assertEqual(['AUDIT_EXISTING', 'SPECIALIZED_MAPPING_REQUIRED'], [r['action'] for r in result])


class LiftIntervalTest(unittest.TestCase):
    def test_real_ecc_forward_reverse_ambiguity_gaps_and_boundaries(self):
        jar = REPO/'backend/libs/ecc-alpha-5.1.jar'
        with tempfile.TemporaryDirectory(prefix='svlink-lift-') as d:
            work = Path(d)
            fixture = work/'LiftFixture.java'
            fixture.write_text('''import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.*;import edu.sysu.pmglab.ecc.type.*;
public class LiftFixture {public static void main(String[] a)throws Exception {
ECCOutputOption o=new ECCOutputOption(a[0]).addMeta("resource.assembly","GRCh37")
.addField("contig",FieldType.string).addField("start",FieldType.int64).addField("end",FieldType.int64).addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
if(a.length==1)o.addMeta("resource.coordinate_system","1-based-inclusive");
else o.addMeta("resource.derived_attributes","embedded-vcf-fixed-eight-columns-v1");
long[][] rows={{1,101,200},{1,101,101},{1,100,101},{1,200,200},{2,101,200},{3,101,120},{4,140,180},{5,1,2}};
try(ECCWriter w=o.instance()){BoxRecord r=w.getRecord();for(int i=0;i<rows.length;i++){r.set(0,"chr"+rows[i][0]);r.set(1,rows[i][1]);r.set(2,rows[i][2]);r.set(3,"id"+i);r.set(4,"{\\"AF\\":0.1}");w.write(r);}}}}
''')
            cp = str(work)+os.pathsep+str(jar)
            compilation = subprocess.run(['javac', '--release', '8', '-cp', cp, '-d', str(work),
                str(HERE/'AuditResourceEcc.java'), str(HERE/'LiftIntervalEcc.java'), str(fixture)], capture_output=True, text=True)
            self.assertEqual(0, compilation.returncode, compilation.stderr)
            forward = work/'forward.chain'; reverse = work/'reverse.chain'
            forward.write_text('chain 100 chr1 1000 + 100 200 chr1 2000 + 500 600 1\n100\n\n'
                'chain 100 chr2 1000 + 100 200 chr2 2000 - 500 600 2\n100\n\n'
                'chain 100 chr3 1000 + 100 200 chr3 2000 + 500 600 3\n100\n\n'
                'chain 90 chr3 1000 + 100 200 chr3 2000 + 700 800 4\n100\n\n'
                'chain 100 chr4 1000 + 100 210 chr4 2000 + 500 610 5\n50\t10\t10\n50\n\n')
            reverse.write_text('chain 100 chr1 2000 + 500 600 chr1 1000 + 100 200 1\n100\n\n'
                'chain 100 chr2 2000 + 1400 1500 chr2 1000 - 800 900 2\n100\n\n')
            source = work/'source.ecc'
            subprocess.run(['java', '-cp', cp, 'LiftFixture', str(source)], check=True, capture_output=True)
            command = ['java', '-Xmx256m', '-cp', cp, 'LiftIntervalEcc', str(source), str(forward), str(reverse),
                'GRCh37', 'GRCh38', str(work/'mapped.jsonl'), str(work/'rejected.jsonl'), str(work/'stats.json')]
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(0, run.returncode, run.stdout+run.stderr)
            mapped = [json.loads(line) for line in (work/'mapped.jsonl').read_text().splitlines()]
            self.assertEqual(['id0','id1','id3','id4'], [r['id'] for r in mapped])
            self.assertEqual([(501,600),(501,501),(600,600),(1401,1500)], [(r['start'],r['end']) for r in mapped])
            self.assertEqual('-', mapped[-1]['orientation'])
            self.assertEqual(dict(AF=0.1), json.loads(mapped[0]['sourceAttributes']))
            stats = json.loads((work/'stats.json').read_text())
            self.assertEqual((8,4,4), (stats['inputRecords'],stats['records'],stats['rejectedRecords']))
            before = source.read_bytes()
            repeated = subprocess.run(command, capture_output=True)
            self.assertNotEqual(0, repeated.returncode)
            self.assertEqual(before, source.read_bytes())
            # A sites-only marker proves removal of genotypes, not a coordinate convention.
            unknown = work/'legacy.ecc'
            subprocess.run(['java','-cp',cp,'LiftFixture',str(unknown),'legacy'],check=True,capture_output=True)
            guarded = list(command)
            guarded[5] = str(unknown)
            refused = subprocess.run(guarded,capture_output=True,text=True)
            self.assertNotEqual(0,refused.returncode)
            self.assertIn('Explicit 1-based-inclusive source metadata required',refused.stderr)
            (work/'source.sizes').write_text(''.join('chr{}\t1000\n'.format(i) for i in range(1,6)))
            (work/'target.sizes').write_text(''.join('chr{}\t2000\n'.format(i) for i in range(1,6)))
            published=work/'candidate'
            build=subprocess.run([sys.executable,str(HERE/'lift_interval_resource.py'),
                '--source',str(source),'--source-assembly','GRCh37','--target-assembly','GRCh38',
                '--source-sizes',str(work/'source.sizes'),'--target-sizes',str(work/'target.sizes'),
                '--forward-chain',str(forward),'--reverse-chain',str(reverse),'--id','fixture','--release','v1',
                '--java','java','--javac','javac','--heap','256m','--eccsort-batch-records','2',
                '--jar',str(jar),'--output',str(published),'--run'],capture_output=True,text=True)
            self.assertEqual(0,build.returncode,build.stdout+build.stderr)
            manifest=json.loads((published/'manifest.json').read_text())
            self.assertEqual('CANDIDATE_VALIDATED',manifest['status'])
            self.assertEqual(4,manifest['records'])
            self.assertEqual('ECCSorter',manifest['eccSort']['implementation'])
            operation_logs='\n'.join(p.read_text() for p in (published/'operations').glob('*.log'))
            self.assertIn('[ECCSORT_VERIFIED] records=4 batches=2',operation_logs)
            unsorted_output=work/'must-not-publish.ecc'
            invalid=subprocess.run(['java','-Xmx256m','-cp',str(published/'classes')+os.pathsep+str(jar),
                'EccSortIntervals',str(source),str(unsorted_output),'2','2'],capture_output=True,text=True)
            self.assertNotEqual(0,invalid.returncode)
            self.assertIn('globally preordered',invalid.stderr)
            self.assertFalse(unsorted_output.exists())
            self.assertEqual('PASSED',json.loads((published/'audit.json').read_text())['status'])
            self.assertFalse(json.loads((published/'catalog.candidate.json').read_text())[0]['available'])
            self.assertEqual(before,source.read_bytes())

            # CHM13 uses the identical mapping/sorting/indexing/audit path, with an explicit target version.
            chm13 = work/'chm13-candidate'
            command = [sys.executable,str(HERE/'lift_interval_resource.py'),
                '--source',str(source),'--source-assembly','GRCh37','--target-assembly','hs1',
                '--source-sizes',str(work/'source.sizes'),'--target-sizes',str(work/'target.sizes'),
                '--forward-chain',str(forward),'--reverse-chain',str(reverse),'--id','fixture','--release','v1',
                '--java','java','--javac','javac','--heap','256m','--eccsort-batch-records','2',
                '--jar',str(jar),'--output',str(chm13),'--run']
            build=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(0,build.returncode,build.stdout+build.stderr)
            manifest=json.loads((chm13/'manifest.json').read_text())
            self.assertEqual('T2T-CHM13v2.0',manifest['assembly'])
            self.assertEqual(4,manifest['records'])
            self.assertEqual(4,manifest['stats']['rejectedRecords'])
            self.assertEqual('PASSED',json.loads((chm13/'audit.json').read_text())['status'])
            options=manifest['coordinateIndex']['options']
            self.assertEqual(['Contig_Start_Index','Contig_End_Index','RESOURCE_RECORD_RANGES'],options)
            self.assertFalse(json.loads((chm13/'catalog.candidate.json').read_text())[0]['available'])
            self.assertEqual(before,source.read_bytes())

            # Exercise the staged server entry point, not just the single-resource worker.
            from chm13_liftover import dependency_sources
            from resource_inventory import hashes
            import socket
            deps = work/'dependencies'; deps.mkdir()
            for name in dependency_sources():
                text = (work/'source.sizes').read_text() if name=='hg19.chrom.sizes' else (work/'target.sizes').read_text()
                if name.endswith('.chain'):
                    text = (reverse if name.startswith('chm13') else forward).read_text()
                (deps/name).write_text(text)
            (deps/'manifest.json').write_text(json.dumps(dict(status='SUCCEEDED',files={
                name:hashes(deps/name,{},'all') for name in dependency_sources()})))
            root = work/'resources'; (root/'runtime').mkdir(parents=True)
            (root/'runtime/ecc-alpha-5.1.jar').symlink_to(jar)
            plan_file = work/'plan.json'
            plan_file.write_text(json.dumps(dict(schema='svlink-chm13-plan/v1',resources=[dict(
                key='enhancerdb2@main',resourceId='enhancerdb2',component='main',phase='02-regulatory',
                action='PROJECT_COORDINATES',reason='test',sourceAssembly='GRCh37',sourcePath=str(source),sourceRelease='v1')])) )
            staged = subprocess.run(['bash',str(HERE/'chm13_resources.sh'),'run','--plan',str(plan_file),
                '--phase','02-regulatory','--dependencies',str(deps),'--output',str(work/'batch'),
                '--root',str(root),'--java','java','--javac','javac','--heap','256m','--run'],
                env=dict(os.environ,PYTHON_BIN=sys.executable,ASSEMBLY_COMPUTE_HOSTS=socket.gethostname().split('.')[0]),
                capture_output=True,text=True)
            self.assertEqual(0,staged.returncode,staged.stdout+staged.stderr)
            batch = json.loads((work/'batch/batch.json').read_text())
            self.assertEqual('CANDIDATES_VALIDATED',batch['status'])
            self.assertEqual(4,batch['resources'][0]['records'])
            self.assertEqual(before,source.read_bytes())

    def test_native_build_has_verified_indexes_and_stable_manifest_hashes(self):
        with tempfile.TemporaryDirectory(prefix='svlink-native-') as d:
            work=Path(d); root=work/'resources'
            source=work/'source.bed'; source.write_text('chr1\t19\t20\tlater\nchr1\t0\t10\tearlier\n')
            sizes=work/'chrom.sizes'; sizes.write_text('chr1\t2000\n')
            report=work/'assembly-report.txt'; report.write_text('# fixture chromosome aliases\n')
            manifest=work/'sources.json'
            manifest.write_text(json.dumps(dict(schema='sdfa-collection-plan/v1',entries=[dict(id='fixture',assemblies=['GRCh38'],
                release='v1',adapter='bed',format='text',coordinates='0-based-half-open',url='https://example.org/test.bed',license='fixture')])))
            jar=REPO/'backend/libs/ecc-alpha-5.1.jar'
            env=dict(os.environ,JAVA_BIN='java',JAVAC_BIN='javac',ECC_JAR=str(jar),COLLECTION_HEAP='256m',COLLECTION_ECCSORT_CHUNK_RECORDS='1')
            base=[sys.executable,str(HERE/'collection_pipeline.py')]
            common=['--manifest',str(manifest),'--root',str(root),'--only','fixture','--run']
            adopt=subprocess.run(base+['adopt',*common,'--existing',str(source),'--dictionary',str(sizes),'--assembly-report',str(report)],env=env,capture_output=True,text=True)
            self.assertEqual(0,adopt.returncode,adopt.stdout+adopt.stderr)
            build=subprocess.run(base+['convert',*common],env=env,capture_output=True,text=True)
            self.assertEqual(0,build.returncode,build.stdout+build.stderr)
            pointer=root/'managed/fixture/GRCh38/v1/latest-build.json'
            built=json.loads(Path(json.loads(pointer.read_text())['manifest']).read_text())
            self.assertEqual(1000000,built['stats']['coordinateIndex']['stepBp'])
            self.assertEqual('ECCSorter',built['stats']['eccSort']['implementation'])
            self.assertEqual(1,built['stats']['eccSort']['maxBatchRecords'])
            self.assertEqual(2,built['records'])
            rerun=subprocess.run(base+['convert',*common],env=env,capture_output=True,text=True)
            self.assertEqual(0,rerun.returncode,rerun.stdout+rerun.stderr)
            self.assertIn('[SKIPPED_EXISTING]',rerun.stdout)


if __name__ == '__main__':
    unittest.main()
