#!/usr/bin/env python3
"""Independent enumeration oracle for the bounded dbNSFP Java runtime."""
import csv,gzip,json,math,os,random,subprocess,sys
from pathlib import Path
REPO=Path(__file__).resolve().parents[2]
OUT=Path(os.environ.get('DBNSFP_TEST_OUTPUT',str(REPO/'data/perf/dbnsfp-implementation-20261023/runtime'))).resolve()
BUILD=OUT/'build'
LIB=REPO/'backend/libs'
CP=os.pathsep.join(map(str,[BUILD/'dbnsfp-context.jar',LIB/'ecc-alpha-5.1.jar',LIB/'SDFA5.0.jar',LIB/'annotate-ecc.jar']))
MAIN='edu.sysu.pmglab.sdfa.command.DbnsfpContextProgram'

def run(*args,ok=True):
 p=subprocess.run(['java','-Xmx768m','-cp',CP,MAIN,*map(str,args)],text=True,capture_output=True)
 if (p.returncode==0)!=ok:raise AssertionError((args,p.stdout,p.stderr))
 return p

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 subprocess.run(['bash',str(REPO/'tools/annotation/build_dbnsfp_context_runtime.sh'),str(BUILD)],check=True)
 fixture=OUT/'Fixture.java'
 fixture.write_text('''import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.type.FieldType;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.policy.ECCBlockPolicy;
import edu.sysu.pmglab.ecc.field.IFieldGroupMeta;
import edu.sysu.pmglab.ecc.compressor.*;
import edu.sysu.pmglab.container.array.DoubleArray;
import edu.sysu.pmglab.container.array.FloatArray;
public class Fixture {
 public static void main(String[]a)throws Exception {
  ECCOutputOption o=new ECCOutputOption(a[0]);
  o.addField("Index","contig",FieldType.string).addField("Index","contig_rank",FieldType.int32).addField("Index","start",FieldType.int32).addField("Index","end",FieldType.int32);
  o.addField("Allele","ref",FieldType.string).addField("Allele","alt",FieldType.string);
  o.addField("Predictor_CADD","CADD_raw",FieldType.float64Array);
  for(String f:new String[]{"CADD_phred","CADD_raw_rankscore"})o.addField("Predictor_CADD",f,FieldType.float16Array);
  o.addMeta("resource.assembly",a.length>2?a[2]:"GRCh38").addMeta("resource.schema","dbnsfp-grouped-v4");
  o.setBlockPolicy(new ECCBlockPolicy(){
   public int getMaxCachedFileHandlesPerThread(){return ECCBlockPolicy.DEFAULT.getMaxCachedFileHandlesPerThread();}
   public ICompressor getCompressor(){return ECCBlockPolicy.DEFAULT.getCompressor();}
   public IDecompressor getDecompressor(){return ECCBlockPolicy.DEFAULT.getDecompressor();}
   public java.io.File getCache(){return ECCBlockPolicy.DEFAULT.getCache();}
   public boolean shouldSealBlock(IFieldGroupMeta g,int n,int bytes){return n>=3;}
  });
  String[]cs={"1","1","1","1","2","MT","MT"};int[]ps={2,4,4,4,1,1,2};
  double[][]xs={{0,-2,4,Double.NaN},{Double.NaN},{2,Double.POSITIVE_INFINITY},{2,Double.POSITIVE_INFINITY},{-1},{Double.NEGATIVE_INFINITY},{}};
  try(ECCWriter w=o.instance()) {BoxRecord r=w.getRecord();for(int i=0;i<cs.length;i++){
   r.set(0,cs[i]);r.set(1,cs[i].equals("1")?0:cs[i].equals("2")?1:2);r.set(2,a.length>1&&a[1].equals("bad")&&i==1?1:ps[i]);r.set(3,a.length>1&&a[1].equals("bad")&&i==1?1:ps[i]);r.set(4,"A");r.set(5,i==1?"G":"C");
   r.set(6,DoubleArray.wrap(xs[i]));for(int j=7;j<9;j++)r.set(j,FloatArray.wrap(new float[]{0.5f}));w.write(r);
  }}
 }
}''')
 subprocess.run(['javac','-cp',CP,'-d',str(OUT),str(fixture)],check=True)
 tamper=OUT/'ContextTamper.java'
 tamper.write_text('''import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import java.util.Map;
public class ContextTamper {
 public static void main(String[] a)throws Exception {
  ECCTable source=new ECCTable(a[0]);
  Map<String,String> metadata=source.getOptionValue("DBNSFP_CONTEXT_META");
  ECCOutputOption output=new ECCOutputOption(a[1]);
  output.addOption(ECCOptionItem.of("DBNSFP_CONTEXT_META",metadata));
  output.addOption(ECCOptionItem.of("DBNSFP_CONTEXT_INDEX",new Bytes("changed-index")));
  try(ECCWriter writer=output.instance()){}
 }
}''')
 subprocess.run(['javac','-cp',CP,'-d',str(OUT),str(tamper)],check=True)
 ecc=OUT/'fixture.ecc';mf=OUT/'fixture.context.ecc'
 for p in [ecc,mf]:p.unlink(missing_ok=True)
 subprocess.run(['java','-cp',str(OUT)+os.pathsep+CP,'Fixture',str(ecc)],check=True)
 run('install','--ecc',ecc,'--context',mf,'--assembly','GRCh38')
 moved=OUT/'relocated.ecc';ecc.rename(moved)
 try:
  metadata=json.loads(run('describe','--context',mf).stdout)
  assert metadata['assembly']=='GRCh38' and metadata['ecc']==str(ecc) and metadata['records']==7
  run('validate','--context',mf,ok=False)
 finally:
  moved.rename(ecc)
 verified=json.loads(run('validate','--context',mf).stdout)
 assert verified['generation']==metadata['generation'] and verified['ecc']==metadata['ecc']
 e37=OUT/'fixture37.ecc';m37=OUT/'fixture37.context.ecc'
 for p in [e37,m37]:p.unlink(missing_ok=True)
 subprocess.run(['java','-cp',str(OUT)+os.pathsep+CP,'Fixture',str(e37),'ok','GRCh37'],check=True)
 run('install','--ecc',e37,'--context',m37,'--assembly','GRCh37')
 assert json.loads(run('validate','--context',m37).stdout)['assembly']=='GRCh37'
 tampered=OUT/'tampered.context.ecc';subprocess.run(['java','-cp',str(OUT)+os.pathsep+CP,'ContextTamper',str(mf),str(tampered)],check=True)
 run('validate','--context',tampered,ok=False)
 run('install','--ecc',ecc,'--context',OUT/'wrong-assembly.ecc','--assembly','GRCh37',ok=False)
 data=[('1',2,[0,-2,4,float('nan')]),('1',4,[float('nan')]),('1',4,[2,float('inf')]),('1',4,[2,float('inf')]),('2',1,[-1]),('MT',1,[float('-inf')]),('MT',2,[])]
 qs=[('one','1',2,4,'DEL'),('point','1',4,4,'INS'),('zero','1',8,9,'DEL'),('mt','chrM',1,2,'DEL'),('cross','2',1,1,'INS')]
 random.seed(43)
 for i in range(80):
  s=random.randint(1,9);e=random.randint(s,10);qs.append((f'r{i}','1',s,e,'DEL'))
 for i in range(20):
  qs.append((f'sparse{i}','1',100+i*100,100+i*100,'INS'))
 tsv=OUT/'intervals.tsv';tsv.write_text('variant_key\tchrom\tstart\tend\ttype\n'+''.join('\t'.join(map(str,q))+'\n' for q in qs))
 summary=OUT/'summary.tsv.gz';run('summarize','--context',mf,'--input',tsv,'--output',summary)
 with gzip.open(summary,'rt')as f: rows=list(csv.DictReader(f,delimiter='\t'))
 assert len(rows)==len(qs)
 for q,row in zip(qs,rows):
  c='MT'if q[1]=='chrM'else q[1];hit=[r for r in data if r[0]==c and q[2]<=r[1]<=q[3]];finite=[v for r in hit for v in r[2]if math.isfinite(v)]
  expect={'source_records':len(hit),'unique_sites':len({r[1]for r in hit}),'scored_records':sum(any(map(math.isfinite,r[2]))for r in hit),'missing_records':sum(not any(map(math.isfinite,r[2]))for r in hit),'finite_elements':len(finite),'nan_elements':sum(math.isnan(v)for r in hit for v in r[2]),'infinite_elements':sum(math.isinf(v)for r in hit for v in r[2])}
  assert row['variant_key']==q[0]
  for k,v in expect.items():assert int(row[k])==v,(q,k,row[k],v)
  for k,v in zip(['element_min','element_mean','element_max'],[min(finite)if finite else None,sum(finite)/len(finite)if finite else None,max(finite)if finite else None]):assert row[k]=='NA'if v is None else math.isclose(float(row[k]),v,rel_tol=1e-12,abs_tol=1e-12)
 empty=OUT/'empty.tsv';empty.write_text('variant_key\tchrom\tstart\tend\ttype\n')
 run('summarize','--context',mf,'--input',empty,'--output',OUT/'empty.tsv.gz')
 with gzip.open(OUT/'empty.tsv.gz','rt')as f:assert len(list(csv.DictReader(f,delimiter='\t')))==0
 page=OUT/'page.json';ids=[];after=-1
 while True:
  run('records','--context',mf,'--chrom','1','--start',2,'--end',4,'--limit',1,'--after',after,'--output',page)
  j=json.loads(page.read_text());ids.extend(x['ordinal']for x in j['items'])
  if not j['hasMore']:break
  after=j['nextAfter']
 assert ids==[0,1,2,3],ids
 hist=OUT/'histogram.json';run('histogram','--context',mf,'--chrom','1','--start',2,'--end',4,'--bins',3,'--min',-2,'--max',4,'--output',hist)
 h=json.loads(hist.read_text());assert h['counts']==[1,1,3]and h['statistics']['finiteElements']==5,h
 exported=OUT/'records.tsv.gz';run('export','--context',mf,'--input',tsv,'--output',exported)
 with gzip.open(exported,'rt')as f: er=list(csv.DictReader(f,delimiter='\t'))
 oracle=[(q[0],i)for i,r in enumerate(data)for q in qs if ('MT'if q[1]=='chrM'else q[1])==r[0]and q[2]<=r[1]<=q[3]]
 assert sorted((r['variant_key'],int(r['physical_ordinal']))for r in er)==sorted(oracle)
 for cap,value in [('max-rows',1),('max-bytes',20),('max-gzip-bytes',10)]:
  dest=OUT/f'failed-{cap}.gz';dest.unlink(missing_ok=True);run('export','--context',mf,'--input',tsv,'--output',dest,'--'+cap,value,ok=False);assert not dest.exists()and not list(OUT.glob(dest.name+'.*.partial'))
 run('histogram','--context',mf,'--chrom','1','--start',2,'--end',4,'--min',-2,'--max',4,'--max-candidates',1,'--output',OUT/'bad-hist.json',ok=False)
 context_bytes=mf.read_bytes();mf.write_bytes(context_bytes+b'corrupt');run('records','--context',mf,'--chrom',1,'--start',1,'--end',5,'--output',page,ok=False);mf.write_bytes(context_bytes)
 st=ecc.stat();os.utime(ecc,ns=(st.st_atime_ns,st.st_mtime_ns+1000000));run('records','--context',mf,'--chrom',1,'--start',1,'--end',5,'--output',page,ok=False);os.utime(ecc,ns=(st.st_atime_ns,st.st_mtime_ns))
 bad=OUT/'unsorted.ecc';bad.unlink(missing_ok=True);subprocess.run(['java','-cp',str(OUT)+os.pathsep+CP,'Fixture',str(bad),'bad'],check=True)
 run('install','--ecc',bad,'--context',OUT/'bad.context.ecc','--assembly','GRCh38',ok=False)
 unsupported=OUT/'unsupported.tsv';unsupported.write_text('variant_key\tchrom\tstart\tend\ttype\nx\tchrUn\t1\t2\tDEL\n')
 run('summarize','--context',mf,'--input',unsupported,'--output',OUT/'unsupported.tsv.gz',ok=False)
 bed=OUT/'boundary.bed';bed.write_text('chr1\t1\t4\tbed\tDEL\nchr1\t3\t8\tpoint\tINS\n')
 run('summarize','--context',mf,'--input',bed,'--output',OUT/'bed.tsv.gz')
 with gzip.open(OUT/'bed.tsv.gz','rt')as f:br=list(csv.DictReader(f,delimiter='\t'))
 assert [(r['start'],r['end'],r['source_records'])for r in br]==[('2','4','4'),('4','4','3')]
 vcf=OUT/'boundary.vcf';vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t2\td\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=4;SVLEN=-2\n1\t4\ti\tN\t<INS>\t.\tPASS\tSVTYPE=INS;END=8;SVLEN=4\n')
 run('summarize','--context',mf,'--input',vcf,'--output',OUT/'vcf.tsv.gz')
 with gzip.open(OUT/'vcf.tsv.gz','rt')as f:vr=list(csv.DictReader(f,delimiter='\t'))
 assert [(r['variant_key'],r['start'],r['end'],r['source_records'])for r in vr]==[('v000000001','2','4','4'),('v000000002','4','4','3')]
 vcf=OUT/'breakends.vcf';vcf.write_text('##fileformat=VCFv4.2\n##source=CuteSV\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t2\tb\tN\t]2:1]N\t.\tPASS\tSVTYPE=BND\n1\t4\tsame\tN\t]1:4]N\t.\tPASS\tSVTYPE=BND\n')
 run('summarize','--context',mf,'--input',vcf,'--output',OUT/'breakends.tsv.gz')
 with gzip.open(OUT/'breakends.tsv.gz','rt')as f:br=list(csv.DictReader(f,delimiter='\t'))
 assert [(r['variant_key'],r['sub_event'],r['chrom'],r['source_records'])for r in br]==[('v000000001','local','1','1'),('v000000001','remote','2','1'),('v000000002','local','1','3'),('v000000002','remote','1','3')],br
 multi=OUT/'multi-event.tsv';multi.write_text('query_key\tvariant_key\tsub_event\tchrom\tstart\tend\ttype\nq-local\tbnd-1\tlocal\t1\t2\t2\tBND\nq-remote\tbnd-1\tremote\t2\t1\t1\tBND\nq-same-coordinate\tbnd-1\tsecond-local\t1\t4\t4\tBND\nq-no-hit\tbnd-1\tno-hit\t1\t9\t9\tBND\n')
 multi_summary=OUT/'multi-event-summary.tsv.gz';run('summarize','--context',mf,'--input',multi,'--output',multi_summary)
 with gzip.open(multi_summary,'rt')as f:mr=list(csv.DictReader(f,delimiter='\t'))
 assert [(r['variant_key'],r['sub_event'],int(r['source_records']))for r in mr]==[('bnd-1','local',1),('bnd-1','remote',1),('bnd-1','second-local',3),('bnd-1','no-hit',0)],mr
 multi_export=OUT/'multi-event-export.tsv.gz';run('export','--context',mf,'--input',multi,'--output',multi_export)
 with gzip.open(multi_export,'rt')as f:me=list(csv.DictReader(f,delimiter='\t'))
 assert {(r['variant_key'],r['sub_event'],r['start'],r['end'])for r in me}=={('bnd-1','local','2','2'),('bnd-1','remote','1','1'),('bnd-1','second-local','4','4')},me
 run('validate','--context',mf)
 run('validate','--context',mf,'--generation','wrong',ok=False)
 run('records','--context',mf,'--chrom','chrUn','--start',1,'--end',4,'--output',page,ok=False)
 run('records','--context',mf,'--chrom','1','--start',2,'--end',4,'--fields','CADD_phred,CADD_raw_rankscore','--output',page)
 assert math.isclose(json.loads(page.read_text())['items'][0]['values']['CADD_phred'][0],0.5,abs_tol=0.001)
 report={'status':'passed','oracleIntervals':len(qs),'physicalRows':len(data),'pageSize':1,'duplicateOccurrenceOrdinals':[2,3],'exportRelations':len(er),'multiEventQueries':len(mr),'checks':['all finite numeric elements','NaN/infinity/empty missingness','zero intervals preserved','overlap oracle','M/MT alias','cross-contig physical block','exclusive ordinal duplicate pages','entire-region histogram','all three export caps with partial cleanup','candidate cap','context ECC index-option tamper','source mtime change','unsorted install rejection','multiple query events per SV, including identical coordinates and zero-hit event']}
 (OUT/'test-results.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
