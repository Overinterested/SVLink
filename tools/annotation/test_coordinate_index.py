"""Real ECC coordinate-index oracle and byte-for-byte annotation regression tests."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'tools/annotation/runtime-src'
PACKAGE = 'edu.sysu.pmglab.sdfa.command.'


class CoordinateIndexTest(unittest.TestCase):
    def test_real_ecc_index_and_annotation_oracle(self):
        implementation = SRC / 'EccCoordinateIndex.java'
        self.assertTrue(implementation.exists(), 'The interval-safe dual coordinate index is not implemented')
        with tempfile.TemporaryDirectory(prefix='svlink-coordinate-') as tmp:
            work = Path(tmp)
            cp = str(work) + os.pathsep + str(ROOT / 'backend/libs/*')
            sources = [SRC / name for name in ('EccCoordinateIndex.java', 'AnnotateEccProgram.java', 'SpecializedEccProgram.java', 'GeneFeatureEcc.java', 'TypedAttributeJson.java')]
            subprocess.run(['javac', '-source', '8', '-target', '8', '-cp', cp, '-d', tmp, *map(str, sources)], check=True, capture_output=True)
            fixture = work / 'CoordinateFixture.java'
            fixture.write_text('''package edu.sysu.pmglab.sdfa.command;
import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.*;import edu.sysu.pmglab.ecc.type.*;import edu.sysu.pmglab.ecc.meta.*;import edu.sysu.pmglab.ecc.field.*;import java.util.*;
public class CoordinateFixture {
 public static void main(String[] a)throws Exception {
 ECCOutputOption o=new ECCOutputOption(a[0]).addMeta("resource.assembly","GRCh38").addMeta("resource.release","fixture");
 if(a.length>1&&a[1].equals("gene"))o.addMeta("resource.schema","svevi-gene-rna/v2");
 if(a.length>1&&a[1].equals("lookup"))o.addMeta("resource.schema","lookup-source-json-v1");
 LiteTable other=new LiteTable(new FieldGroupMeta("other").addField("name",FieldType.string).addField("value",FieldType.int64));other.add("preserve",3000000000L);
 o.addOption(ECCOptionItem.of("ORIGINAL_TABLE",other));o.addOption(ECCOptionItem.of("ORIGINAL_LABEL","do-not-change"));
 o.addField("contig",FieldType.string).addField("contig_rank",FieldType.int32).addField("start",FieldType.int64).addField("end",FieldType.int64).addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
 long[][] coords={{1,100,2000000},{1,999999,1000000},{1,1000000,1000000},{1,1000000,1000100},{1,1100000,1100100},{1,1600000,1600100},{1,5000000,5000010},{2,1,1},{2,1000000,2000000}};
 if(a.length>1&&a[1].equals("extreme"))coords[0][2]=Long.MAX_VALUE;
 if(a.length>1&&a[1].equals("shift"))coords[0][2]=3000000;
 try(ECCWriter w=o.instance()){BoxRecord r=w.getRecord();for(int i=0;i<coords.length;i++){long[] v=coords[i];r.set(0,a.length>1&&a[1].equals("alias")&&v[0]==2?"1":"chr"+v[0]);r.set(1,(int)v[0]);r.set(2,v[1]);r.set(3,v[2]);r.set(4,"id"+i);r.set(5,"SVTYPE=DEL;AF=0.1");w.write(r);}}
 }
}
''')
            subprocess.run(['javac', '-cp', cp, '-d', tmp, str(fixture)], check=True, capture_output=True)

            def java(name, *args, ok=True):
                p = subprocess.run(['java', '-Xmx256m', '-cp', cp, PACKAGE + name, *map(str, args)], capture_output=True, text=True)
                if ok:
                    self.assertEqual(0, p.returncode, p.stdout + p.stderr)
                else:
                    self.assertNotEqual(0, p.returncode, p.stdout + p.stderr)
                return p

            flat, indexed = work / 'flat.ecc', work / 'indexed.ecc'
            java('CoordinateFixture', flat)
            java('EccCoordinateIndex', 'build', flat, indexed, 1000000)
            verification = json.loads(java('EccCoordinateIndex', 'verify', flat, indexed).stdout.splitlines()[-1])
            self.assertEqual(9, verification['records'])
            self.assertTrue(verification['compressedPayloadIdentical'])
            self.assertTrue(verification['coordinateIndexExact'])
            java('EccCoordinateIndex', 'build', flat, indexed, 1000000, ok=False)
            # Scan is an independent oracle for long intervals, equal boundaries,
            # decreasing ends, empty windows, aliases and BND subevent contigs.
            inp = work / 'input.vcf'
            inp.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                           '1\t1500000\tlong\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=1500100\n'
                           'chr1\t1000000\tboundary\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=1000000\n'
                           'chr1\t5000000\tlast\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=5000010\n'
                           'chr1\t9000000\tempty\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=9000100\n'
                           'chrUn\t1\tabsent\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=2\n'
                           'chr1\t1600000\tbnd\tN\tN]chr2:1]\t.\tPASS\tSVTYPE=BND\n')
            catalog = work / 'catalog.json'
            catalog.write_text(json.dumps([dict(id='reference', label='Reference', release='fixture', category='known_sv', assembly='GRCh38', path=str(indexed))]))
            outputs = []
            for plan in ('scan', 'coordinate', 'auto'):
                out = work / plan
                java('AnnotateEccProgram', '--input', inp, '--output', out, '--resource-root', work, '--catalog', catalog,
                     '--resources', 'reference', '--threads', 1, '--query-plan', plan)
                run = json.loads((out / 'resource-runs.json').read_text())[0]
                self.assertIn(run['status'], ('SUCCEEDED', 'SUCCEEDED_ZERO_HITS'), run)
                if plan == 'coordinate':
                    self.assertEqual('coordinate', run['queryPlan'])
                    self.assertLessEqual(run['recordsScanned'], 9)
                outputs.append({p.name: hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest() for p in (out / 'raw/reference').glob('*.gz')})
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], outputs[2])

            # Exercise real concurrent resource workers, each with private readers/writers.
            parallel_catalog=work/'parallel-catalog.json'
            entries=[dict(id='reference'+str(i),label='Reference '+str(i),release='fixture',category='known_sv',assembly='GRCh38',path=str(indexed)) for i in range(4)]
            parallel_catalog.write_text(json.dumps(entries))
            parallel_outputs=[]
            for workers in (1,4):
                out=work/('workers-'+str(workers))
                java('AnnotateEccProgram','--input',inp,'--output',out,'--resource-root',work,'--catalog',parallel_catalog,
                     '--resources',','.join(e['id'] for e in entries),'--threads',workers,'--query-plan','coordinate')
                runs=json.loads((out/'resource-runs.json').read_text())
                self.assertEqual(4,len(runs))
                self.assertTrue(all(r['status']=='SUCCEEDED' for r in runs))
                parallel_outputs.append({str(p.relative_to(out/'raw')):hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest() for p in (out/'raw').rglob('*.gz')})
            self.assertEqual(parallel_outputs[0],parallel_outputs[1])
            for workers in (0,-1,65):
                java('AnnotateEccProgram','--input',inp,'--output',work/('invalid-'+str(workers)),'--resource-root',work,
                     '--catalog',parallel_catalog,'--resources','reference0','--threads',workers,ok=False)

            # Check many windows against literal intervals independently of the engine.
            oracle = work / 'CoordinateOracle.java'
            oracle.write_text('''package edu.sysu.pmglab.sdfa.command;
import java.nio.file.*;import java.util.*;import edu.sysu.pmglab.ecc.*;
public class CoordinateOracle {public static void main(String[] a)throws Exception {
 EccCoordinateIndex x=EccCoordinateIndex.load(new ECCTable(a[0]));Random r=new Random(405);
 long[] starts={100,999999,1000000,1000000,1100000,1600000,5000000},ends={2000000,1000000,1000000,1000100,1100100,1600100,5000010};
 EccCoordinateIndex.Contig chr=x.contigs.get("chr1");for(int k=0;k<chr.starts.length;k++){
 long wantS=7,wantE=7;for(int j=0;j<starts.length;j++){if(starts[j]>(long)k*1000000&&wantS==7)wantS=j;if(ends[j]>(long)k*1000000&&wantE==7)wantE=j;}
 if(chr.starts[k]!=wantS||chr.ends[k]!=wantE)throw new AssertionError("Index is not the FIRST qualifying ordinal");}
 for(int i=0;i<10000;i++){long l=1+r.nextInt(9000000),h=l+r.nextInt(100000);long[] bounds=x.range("chr1",l,h);
 for(int j=0;j<starts.length;j++)if(starts[j]<=h&&ends[j]>=l&&(bounds==null||j<bounds[0]||j>=bounds[1]))throw new AssertionError("Missing overlap");}
 EccCoordinateIndex.Contig c=new EccCoordinateIndex.Contig("chrZ",3000000000L,3000000002L,new long[]{3000000000L,3000000002L},new long[]{3000000000L,3000000002L});
 LinkedHashMap<String,EccCoordinateIndex.Contig> large=new LinkedHashMap<>();large.put(c.name,c);
 long[] longBounds=new EccCoordinateIndex(1000000,3000000002L,large).range("chrZ",1,1);
 if(longBounds[0]!=3000000000L||longBounds[1]!=3000000002L)throw new AssertionError("32-bit truncation");
 System.out.println("10000 independent windows and long ordinals passed");}}
''')
            subprocess.run(['javac', '-cp', cp, '-d', tmp, str(oracle)], check=True, capture_output=True)
            self.assertIn('10000 independent windows', java('CoordinateOracle', indexed).stdout)
            damage = work / 'CoordinateDamage.java'
            damage.write_text('''package edu.sysu.pmglab.sdfa.command;
import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.meta.*;import edu.sysu.pmglab.ecc.toolkit.option.output.target.*;import java.io.*;import java.util.*;
public class CoordinateDamage {public static void main(String[] a)throws Exception {
 ECCTable t=new ECCTable(a[0]);ECCDesigner d=new ECCDesigner().addMetas(t.getMetas()).addDataBlocks(a.length>3?new ECCTable(a[3]).getHeaders():t.getHeaders());
 for(ECCOptionItem o:t.getOptions())if(!o.key().equals(a[2]))d.addOption(o);
 if(a[2].equals(EccCoordinateIndex.META)){Map<String,String> m=new LinkedHashMap<>((Map<String,String>)t.getOptionValue(a[2]));m.put("signature","invalid");d.addOption(ECCOptionItem.of(a[2],m));}
 d.build().saveTo(new FileTarget(new File(a[1])));
}}
''')
            subprocess.run(['javac', '-cp', cp, '-d', tmp, str(damage)], check=True, capture_output=True)
            self.assertFalse(json.loads(java('EccCoordinateIndex', 'inspect', flat).stdout)['indexed'])
            for option in ('Contig_End_Index', 'COORDINATE_INDEX_META'):
                damaged = work / (option + '.ecc')
                java('CoordinateDamage', indexed, damaged, option)
                java('EccCoordinateIndex', 'inspect', damaged, ok=False)
            shifted, stale = work / 'shifted.ecc', work / 'stale.ecc'
            java('CoordinateFixture', shifted, 'shift')
            java('CoordinateDamage', indexed, stale, 'not-an-option', shifted)
            self.assertTrue(json.loads(java('EccCoordinateIndex', 'inspect', stale).stdout)['indexed'])
            self.assertIn('differs from source records', java('EccCoordinateIndex', 'audit', stale, ok=False).stderr)
            for mode, expected in (('gene', 'NOT_APPLICABLE_GENE_MODEL'), ('lookup', 'NOT_APPLICABLE_LOOKUP')):
                special = work / (mode + '.ecc')
                java('CoordinateFixture', special, mode)
                self.assertEqual(expected, json.loads(java('EccCoordinateIndex', 'inspect', special).stdout)['status'])
            extreme = work / 'extreme.ecc'
            java('CoordinateFixture', extreme, 'extreme')
            self.assertIn('bin budget', java('EccCoordinateIndex', 'build', extreme, work / 'extreme-indexed.ecc', 1, ok=False).stderr)
            alias, alias_index = work / 'aliased.ecc', work / 'aliased-indexed.ecc'
            java('CoordinateFixture', alias, 'alias')
            java('EccCoordinateIndex', 'build', alias, alias_index, 1000000)
            alias_catalog = work / 'aliased-catalog.json'
            alias_catalog.write_text(catalog.read_text().replace(str(indexed), str(alias_index)))
            java('AnnotateEccProgram', '--input', inp, '--output', work / 'aliased-task', '--resource-root', work,
                 '--catalog', alias_catalog, '--resources', 'reference', '--threads', 1, '--query-plan', 'coordinate')
            self.assertEqual('FAILED', json.loads((work / 'aliased-task/resource-runs.json').read_text())[0]['status'])
            self.assertIn('Ambiguous coordinate index contig alias', (work / 'aliased-task/logs/reference.log').read_text())
            # Publication changes one directory entry; a different hard link and
            # historical bytes must survive, and an existing backup is never overwritten.
            managed, alias = work / 'managed.ecc', work / 'alias.ecc'
            managed.write_bytes(flat.read_bytes())
            os.link(managed, alias)
            original = flat.read_bytes()
            selection = work / 'selection.json'
            selection.write_text(json.dumps([dict(id='fixture', path=str(managed))]))
            migration = ROOT / 'tools/annotation/upgrade_ecc_coordinate_indexes.py'
            for number in (1, 2):
                dest = work / ('migration-' + str(number))
                subprocess.run(['python3', str(migration), '--files-json', str(selection), '--classpath', cp, '--output', str(dest), '--run'], check=True, capture_output=True)
                status = json.loads((dest / 'status.json').read_text())['resources'][0]
                self.assertEqual('SUCCEEDED' if number == 1 else 'ALREADY_INDEXED', status['status'])
                self.assertEqual(original, alias.read_bytes())
                self.assertEqual(original, Path(str(managed) + '.backup').read_bytes())
            self.assertNotEqual(managed.stat().st_ino, alias.stat().st_ino)


if __name__ == '__main__':
    unittest.main()
