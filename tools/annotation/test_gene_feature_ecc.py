"""Real ECC round-trip and query oracle. Run: python3 -m unittest tools.annotation.test_gene_feature_ecc -v."""
import gzip,json,os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
MAIN='edu.sysu.pmglab.sdfa.command.'

class GeneFeatureEccTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='svlink-gene-test-');cls.work=Path(cls.tmp.name)
        cls.cp=str(cls.work)+os.pathsep+str(ROOT/'backend/libs/*')
        sources=[ROOT/'tools/annotation/runtime-src'/n for n in ('AnnotateEccProgram.java','SpecializedEccProgram.java','GeneFeatureEcc.java','EccCoordinateIndex.java','TypedAttributeJson.java')]
        # Missing implementation is an explicit feature failure, not a compiler-error oracle.
        if not sources[1].exists():return
        subprocess.run(['javac','-source','8','-target','8','-cp',cls.cp,'-d',str(cls.work),*map(str,sources)],check=True,capture_output=True)
        source=cls.work/'Fixture.java'
        source.write_text('''import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.BoxRecord;import edu.sysu.pmglab.ecc.type.FieldType;
public class Fixture{public static void main(String[]a)throws Exception{
 ECCOutputOption o=new ECCOutputOption(a[0]).addMeta("resource.assembly",a.length>1?a[1]:"GRCh38");
 String[]names={"contig","contig_rank","start","end","feature_type","source","record_id","name","parent_id","strand","ref","alt","attributes"};
 for(int i=0;i<names.length;i++)o.addField(names[i],i==1||i==9?FieldType.int32:i==2||i==3?FieldType.int64:FieldType.string);
 // Gene L encloses the smaller genes; declared bounds exceed its exon hull.
 String[][]g={{"L","Tlong","100","10000","200","9000","1"},{"P","Tp","2000","2010","2000","2010","1"},{"N","Tn","2100","2110","2100","2110","-1"},{"Z","Tz","12000","12100","0","0","0"},{"C","Tc","2","20","2","20","-1"},{"P","TpOther","2000","2010","2000","2010","1"}};
 try(ECCWriter w=o.instance()){BoxRecord r=w.getRecord();for(String[]v:g){String c=v[1].equals("TpOther")?"chr3":v[0].equals("C")?"chr2":"chr1";
 for(int k=0;k<(v[4].equals("0")?2:4);k++){String type=k==0?"gene":k==1?"transcript":k==2?"exon":"CDS";long s=Long.parseLong(k<2?v[2]:v[4]),e=Long.parseLong(k<2?v[3]:v[5]);
 if(a.length>2&&k==3)e=s-1;
 String attr="gene_id \\""+v[0]+"\\"; gene_name \\"G"+v[0]+"\\";"+(k==0?"":" transcript_id \\""+v[1]+"\\"; custom \\"preserved\\";");
 Object[]x={c,c.equals("chr1")?1:c.equals("chr2")?2:3,s,e,type,"fixture",k==0?v[0]:v[1],k==3?null:"G"+v[0],v[0],Integer.parseInt(v[6]),"",".",attr};for(int i=0;i<x.length;i++)r.set(i,x[i]);w.write(r);
 }}}}}
'''.replace('\\"','\\"'))
        subprocess.run(['javac','-cp',cls.cp,'-d',str(cls.work),str(source)],check=True,capture_output=True)
        cls.flat=cls.work/'flat.ecc';cls.new=cls.work/'gene.ecc'
        subprocess.run(['java','-cp',cls.cp,'Fixture',str(cls.flat)],check=True,capture_output=True)
        cls.run_java('GeneFeatureEcc','convert',cls.flat,cls.new)

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    @classmethod
    def run_java(cls,name,*args,ok=True):
        p=subprocess.run(['java','-Xmx512m','-cp',cls.cp,MAIN+name,*map(str,args)],capture_output=True,text=True)
        if ok and p.returncode:raise AssertionError(p.stdout+p.stderr)
        if not ok and not p.returncode:raise AssertionError('Expected rejection')
        return p
    def test_roundtrip_and_indexed_query_preserve_features(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        report=json.loads(self.run_java('GeneFeatureEcc','verify',self.flat,self.new).stdout.strip().splitlines()[-1])
        self.assertEqual(22,report['sourceFeatures']);self.assertEqual(6,report['genes']);self.assertEqual(6,report['rnas']);self.assertTrue(report['exactFeatures'])
        self.assertEqual('1',report['buildQa']['genesWithoutExons'])
        self.assertEqual('1',report['buildQa']['transcriptsWithoutExons'])
        # Query before P: only N is near with U=100,D=1000; L overlaps directly.
        near=json.loads(self.run_java('GeneFeatureEcc','query',self.new,'chr1','1400','1500','100','1000').stdout.strip().splitlines()[-1])
        self.assertEqual({'L','N'},{x['geneId']for x in near['genes']})
        long=json.loads(self.run_java('GeneFeatureEcc','query',self.new,'1','9999','10000','0','0').stdout.strip().splitlines()[-1])
        self.assertEqual(['L'],[x['geneId']for x in long['genes']]) # original gene bounds preserved beyond exon hull
        none=json.loads(self.run_java('GeneFeatureEcc','query',self.new,'chrUn','1','100','1000','1000').stdout.strip().splitlines()[-1]);self.assertEqual([],none['genes'])
        self.run_java('GeneFeatureEcc','query',self.new,'1','1','2','-1','1000',ok=False)
        before=self.new.read_bytes();self.run_java('GeneFeatureEcc','convert',self.flat,self.new,ok=False);self.assertEqual(before,self.new.read_bytes())

    def test_resource_locus_install_preserves_duplicate_contig_identity(self):
        from tools.result_export.gene_locus_store import install,LocusReader
        entry=dict(id='gene',label='GENCODE',assembly='GRCh38',release='fixture')
        command=['java','-Xmx512m','-cp',self.cp,MAIN+'AnnotateEccProgram']
        store=self.work/'locus-store'
        folder,ref=install(self.new,entry,store,command)
        self.assertEqual(22,ref['sourceFeatures'])
        self.assertEqual(6,ref['models'])
        with LocusReader(store,ref) as reader:
            self.assertEqual('chr1',reader.get('P','1')['chrom'])
            self.assertEqual('chr3',reader.get('P','chr3')['chrom'])
            with self.assertRaisesRegex(ValueError,'Ambiguous'):
                reader.get('P')
            self.assertEqual(10000,reader.get('L','1')['end'])
        catalog=self.work/'shared-v2.json'
        catalog.write_text(json.dumps([{**entry,'category':'gene','path':str(self.new),'locusIndex':str(folder)}]))
        inp=self.work/'shared-v2.bed';inp.write_text('chr1\t2000\t2005\n')
        out=self.work/'shared-v2-task'
        self.run_java('AnnotateEccProgram','--input',inp,'--output',out,'--catalog',catalog,
                      '--resource-root',self.work,'--resources','gene')
        run=json.loads((out/'resource-runs.json').read_text())[0]
        self.assertEqual('SUCCEEDED',run['status'],run)
        self.assertEqual(ref,run['sharedGeneLocus'])
        self.assertFalse(list(out.rglob('*.gtf')))
    def test_source_assembly_cannot_disappear_during_conversion(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        flat=self.work/'grch37.ecc';model=self.work/'grch37-model.ecc'
        subprocess.run(['java','-cp',self.cp,'Fixture',str(flat),'GRCh37'],check=True,capture_output=True)
        self.run_java('GeneFeatureEcc','convert',flat,model)
        catalog=self.work/'grch37.json';catalog.write_text(json.dumps([dict(id='gene',label='GENCODE',assembly='GRCh38',release='test',category='gene',path=str(model))]))
        inp=self.work/'assembly.bed';inp.write_text('chr1\t100\t300\n');dest=self.work/'assembly-reject'
        self.run_java('AnnotateEccProgram','--input',inp,'--output',dest,'--catalog',catalog,'--resource-root',self.work,'--resources','gene')
        run=json.loads((dest/'resource-runs.json').read_text())[0]
        self.assertEqual('FAILED',run['status']);self.assertIn('assembly mismatch',run['error'])
        self.assertFalse((dest/'raw/gene').exists())
        self.run_java('GeneFeatureEcc','verify',flat,self.new,ok=False)
    def test_invalid_feature_interval_is_rejected_without_publishing(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        flat=self.work/'invalid.ecc';model=self.work/'invalid-model.ecc'
        subprocess.run(['java','-cp',self.cp,'Fixture',str(flat),'GRCh38','bad'],check=True,capture_output=True)
        self.run_java('GeneFeatureEcc','convert',flat,model,ok=False)
        self.assertFalse(model.exists())

    def test_legacy_strand_cannot_be_silently_truncated(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        harness=self.work/'StrandGuard.java'
        harness.write_text('''package edu.sysu.pmglab.sdfa.command;
import java.util.*;import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.BoxRecord;
public class StrandGuard{public static void main(String[] a)throws Exception{
 BoxRecord target=new BoxRecord(new ECCTable(a[0]).getFields()),source=new BoxRecord(GeneFeatureEcc.SOURCE_FIELDS);
 source.set("start",1L);source.set("end",1L);source.set("feature_type","exon");source.set("strand",256);
 try{GeneFeatureEcc.setFeatures(target,Collections.singletonList(source),new long[]{0});}catch(IllegalArgumentException expected){System.out.println("unsupported strand rejected");return;}
 throw new AssertionError("Legacy int32 strand was silently narrowed to byte");}}
''')
        subprocess.run(['javac','-cp',self.cp,'-d',str(self.work),str(harness)],check=True,capture_output=True)
        self.assertIn('unsupported strand rejected',self.run_java('StrandGuard',self.new).stdout)

    def test_index_candidates_match_independent_interval_oracle(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        harness=self.work/'Oracle.java'
        harness.write_text('''package edu.sysu.pmglab.sdfa.command;
import java.util.*;import java.nio.file.*;
public class Oracle{public static void main(String[] a)throws Exception{
 // Literal fixture envelopes; source gene L is wider than its exon hull.
 String[] ids={"L","P","N","Z"};int[] starts={200,2000,2100,12000},ends={9000,2010,2110,12100},strands={1,1,-1,0},rawStarts={100,2000,2100,12000},rawEnds={10000,2010,2110,12100};
 Random random=new Random(405);try(GeneFeatureEcc.Store store=new GeneFeatureEcc.Store(Paths.get(a[0]))){
 for(int i=0;i<10000;i++){int s=1+random.nextInt(15000),e=s+random.nextInt(1000),u=random.nextInt(2001),d=random.nextInt(2001);
 Set<String> want=new TreeSet<>(),got=new TreeSet<>();for(int j=0;j<ids.length;j++){
 int l=starts[j]-(strands[j]>0?u:strands[j]<0?d:Math.max(u,d)),r=ends[j]+(strands[j]>0?d:strands[j]<0?u:Math.max(u,d));
 if(l<=e&&r>=s||rawStarts[j]<=e&&rawEnds[j]>=s)want.add(ids[j]);}
 AnnotateEccProgram.Query q=new AnnotateEccProgram.Query("q","1","chr1",s,e,"DEL");
 for(GeneFeatureEcc.Gene g:store.candidates(q,u,d))if(g.overlaps(q,u,d)||g.lookupStart<=e&&g.lookupEnd>=s)got.add(g.id);
 if(!want.equals(got))throw new AssertionError(want+" != "+got);
 }}System.out.println("10000 oracle queries passed");}}
''')
        subprocess.run(['javac','-cp',self.cp,'-d',str(self.work),str(harness)],check=True,capture_output=True)
        self.assertIn('10000 oracle queries passed',self.run_java('Oracle',self.new).stdout)

    def test_runtime_matches_baseline_and_keeps_flanks_separate(self):
        self.assertTrue((ROOT/'tools/annotation/runtime-src/GeneFeatureEcc.java').is_file(),'Gene feature ECC implementation is required')
        inp=self.work/'input.vcf';inp.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t1400\td\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=1500\nchr1\t2000\ti\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=80\nchr1\t12010\tb\tN\tN]chr2:10]\t.\tPASS\tSVTYPE=BND\n')
        outputs=[]
        for label,path in [('flat',self.flat),('new',self.new)]:
            catalog=self.work/(label+'.json');catalog.write_text(json.dumps([dict(id='gene',label='GENCODE',assembly='GRCh38',release='test',category='gene',path=str(path))]))
            dest=self.work/label;self.run_java('AnnotateEccProgram','--input',inp,'--output',dest,'--catalog',catalog,'--resource-root',self.work,'--resources','gene','--threads','1')
            run=json.loads((dest/'resource-runs.json').read_text())[0];self.assertEqual('SUCCEEDED',run['status'],run)
            with gzip.open(dest/'raw/gene/hits.tsv.gz','rt')as f:hits=sorted(f.read().splitlines()[1:])
            with gzip.open(dest/'raw/gene/records.jsonl.gz','rt')as f:records={r['recordKey']:r for r in map(json.loads,f)}
            locus=sorted((dest/'raw/gene/locus-inputs/GENCODE.from-ecc.gtf').read_text().splitlines())
            outputs.append((hits,records,locus))
        self.assertEqual(outputs[0],outputs[1])
        with gzip.open(self.work/'new/raw/gene/gene-context.tsv.gz','rt')as f:lines=f.read().splitlines()
        self.assertGreater(len(lines),1)

if __name__=='__main__':unittest.main()
