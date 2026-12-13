package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.io.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;
import java.util.zip.*;
import static org.junit.jupiter.api.Assertions.*;

class LocalAnnotationServiceTest {
 @TempDir Path temp;
 final ObjectMapper mapper=new ObjectMapper();
 private ObjectNode record(String key,int start,int end,String type,String feature,String gene,String transcript){ObjectNode r=mapper.createObjectNode();r.put("recordKey",key);r.put("recordId",key);r.set("referenceCoordinates",mapper.valueToTree(Map.of("chrom","chr1","start",start,"end",end,"coordinateSystem","1-based-inclusive")));if(type==null)r.putNull("referenceType");else r.put("referenceType",type);r.put("feature",feature);r.put("geneId",gene);r.put("transcriptId",transcript);r.put("geneSymbol",gene);r.put("strand","-");r.set("parsedAttributes",mapper.valueToTree(Map.of("gene_id",gene,"transcript_id",transcript,"gene_name",gene)));r.put("rawAttributes","gene_id \""+gene+"\"; transcript_id \""+transcript+"\"; gene_name \""+gene+"\";");return r;}
 private String install(String id,String model,List<ObjectNode> rows)throws Exception {return install(id,model,rows,"GRCh38");}
 private String install(String id,String model,List<ObjectNode> rows,String assembly)throws Exception {
  Path stage=temp.resolve("stage-"+id);Files.createDirectories(stage);ObjectNode schema=mapper.createObjectNode();schema.put("id",id);schema.put("model",model);schema.put("assembly",assembly);schema.set("contigs",mapper.valueToTree(Map.of("chr1",1000000)));schema.set("aliases",mapper.valueToTree(Map.of("1","chr1")));Files.writeString(stage.resolve("schema.json"),canonical(schema));Files.writeString(stage.resolve("build-report.json"),"{}");
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+stage.resolve("index.sqlite"));Statement q=db.createStatement();OutputStream details=Files.newOutputStream(stage.resolve("details.bin"))){q.execute("CREATE TABLE records(row INTEGER PRIMARY KEY,key TEXT UNIQUE,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,gene_id TEXT,compact TEXT)");q.execute("CREATE TABLE contigs(id INTEGER PRIMARY KEY,name TEXT UNIQUE,length INTEGER)");q.execute("INSERT INTO contigs VALUES(1,'chr1',1000000)");q.execute("CREATE VIRTUAL TABLE intervals USING rtree_i32(row,contigMin,contigMax,start,end)");long offset=0;int index=0;
   try(PreparedStatement insert=db.prepareStatement("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?)")){for(ObjectNode record:rows){index++;byte[] raw=canonical(record).getBytes(StandardCharsets.UTF_8);ByteArrayOutputStream buffer=new ByteArrayOutputStream();try(GZIPOutputStream gzip=new GZIPOutputStream(buffer)){gzip.write(raw);}byte[] member=buffer.toByteArray();details.write(member);ObjectNode compact=record.deepCopy();compact.remove(List.of("rawAttributes","parsedAttributes"));compact.set("objectRef",mapper.valueToTree(Map.of("offset",offset,"size",member.length,"sha256",hash(raw))));offset+=member.length;insert.setInt(1,index);insert.setString(2,record.path("recordKey").asText());insert.setString(3,record.path("recordId").asText());insert.setString(4,"chr1");insert.setInt(5,record.path("referenceCoordinates").path("start").asInt());insert.setInt(6,record.path("referenceCoordinates").path("end").asInt());insert.setString(7,record.path("referenceType").asText(null));insert.setString(8,record.path("geneId").asText());insert.setString(9,canonical(compact));insert.executeUpdate();q.execute("INSERT INTO intervals VALUES("+index+",1,1,"+record.path("referenceCoordinates").path("start").asInt()+","+record.path("referenceCoordinates").path("end").asInt()+")");}}
  }
  ObjectNode files=mapper.createObjectNode();for(String name:List.of("schema.json","build-report.json","index.sqlite","details.bin"))files.set(name,mapper.valueToTree(Map.of("bytes",Files.size(stage.resolve(name)),"sha256",LocalInputParser.sha256(stage.resolve(name)))));
  ObjectNode manifest=mapper.createObjectNode();manifest.put("id",id);manifest.put("label",id);manifest.put("release","1");manifest.put("coordinate","test:"+id+":1");manifest.put("assembly",assembly);manifest.put("packageSchema","sdfa-resource-package/v1");manifest.put("recordModel",model);manifest.put("category",model.equals("gene_feature")?"gene":model.equals("sv_event")?"known_sv":"interval");manifest.put("recordCount",rows.size());manifest.put("referenceContigsDigest",hash(canonical(schema.path("contigs")).getBytes(StandardCharsets.UTF_8)));manifest.put("schemaDigest",hash(canonical(schema).getBytes(StandardCharsets.UTF_8)));manifest.put("indexDigest",files.path("index.sqlite").path("sha256").asText());manifest.put("dataDigest",hash("fixture".getBytes(StandardCharsets.UTF_8)));manifest.set("license",mapper.valueToTree(Map.of("redistribution","allowed")));manifest.set("files",files);String digest=hash(canonical(manifest).getBytes(StandardCharsets.UTF_8));Files.writeString(stage.resolve("manifest.json"),canonical(manifest));Files.createDirectories(temp.resolve("packages"));Files.move(stage,temp.resolve("packages").resolve(digest));
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));Statement q=db.createStatement()){q.execute("CREATE TABLE IF NOT EXISTS packages(digest TEXT PRIMARY KEY,coordinate TEXT,id TEXT,assembly TEXT,manifest TEXT,active INTEGER)");q.execute("CREATE TABLE IF NOT EXISTS pins(owner TEXT,digest TEXT REFERENCES packages(digest),PRIMARY KEY(owner,digest))");q.execute("CREATE TABLE IF NOT EXISTS deletions(digest TEXT PRIMARY KEY)");try(PreparedStatement insert=db.prepareStatement("INSERT INTO packages VALUES(?,?,?,?,?,1)")){insert.setString(1,digest);insert.setString(2,"test:"+id+":1");insert.setString(3,id);insert.setString(4,assembly);insert.setString(5,canonical(manifest));insert.executeUpdate();}}return digest;
 }
 private LocalAnnotationService service(String... digests){LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(temp,Arrays.asList(digests));LocalAnnotationService service=new LocalAnnotationService(mapper,null,repository);service.configure(temp,Path.of("libs").toAbsolutePath());return service;}
 private Path input(String name,String... rows)throws IOException {Path path=temp.resolve(name);Files.writeString(path,"##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"+String.join("\n",rows)+"\n");return path;}
 private List<String> lines(Path path)throws IOException {try(var reader=new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(path)),StandardCharsets.UTF_8))){return reader.lines().toList();}}
 private Map<String,Long> multiset(List<String> lines){Map<String,Long> result=new TreeMap<>();lines.forEach(v->result.merge(v,1L,Long::sum));return result;}
 @Test void indexesGeneEvidenceFromPinnedSharedDetails() throws Exception {
  var coding = record("gene:1", 100, 200, null, "gene", "g1", "");
  ((ObjectNode) coding.get("parsedAttributes")).put("gene_type", "protein_coding");
  String gene = install("gene", "gene_feature", List.of(coding));
  var dosage = record("clingen_gene:1", 110, 190, null, "", "", "");
  ((ObjectNode) dosage.get("parsedAttributes")).put("Haploinsufficiency Score", 3);
  String clingen = install("clingen_gene", "interval", List.of(dosage));
  Path source = input("gene-filter.vcf", "chr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200");
  Path out = temp.resolve("gene-filter");
  service(gene, clingen).annotate(source, out, new String[]{gene, clingen}, Map.of("task_id", "gene-filter"));
  var repository = new LocalResourceRepository(mapper);
  repository.configure(temp, List.of(gene, clingen));
  Path db = new TaskResultWriter(mapper, repository).prepare("gene-filter", source, out, "GRCh38", temp,
          out.resolve("local-resources.json"), "server", false);
  try (var connection = DriverManager.getConnection("jdbc:sqlite:" + db);
       var statement = connection.createStatement();
       var rows = statement.executeQuery("SELECT evidence FROM variant_gene_evidence ORDER BY evidence")) {
   assertTrue(rows.next());
   assertEquals("protein_coding", rows.getString(1));
   assertFalse(rows.next());
  }
 }
 @Test void publicProfileUsesMatchingAssemblyPackagesAndRejectsCrossAssemblyEvidence()throws Exception {
  Path source=input("assemblies.vcf","chr1\t100\tsv1\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200;AF=.;SVLEN=.");
  for(String assembly:List.of("GRCh37","GRCh38","T2T-CHM13v2.0")){
   String id=assembly.replaceAll("[^A-Za-z0-9]",""),digest=install(id,"interval",List.of(record(id+":1",100,200,null,"","","")),assembly);
   var engine=service(digest);Path out=temp.resolve("result-"+id);
   engine.annotate(source,out,new String[]{digest},Map.of("assembly",assembly,"engine_profile","web_public"));
   JsonNode lock=mapper.readTree(out.resolve("analysis.lock").toFile());
   assertEquals(assembly,lock.path("assembly").asText());assertEquals("web_public",lock.path("engineProfile").asText());
   assertEquals(assembly,mapper.readTree(lines(out.resolve("input-variants.jsonl.gz")).get(0)).path("assembly").asText());
   assertEquals(2,lines(out.resolve("raw/"+id+"/hits.tsv.gz")).size());
   String wrongAssembly=assembly.equals("GRCh37")?"GRCh38":"GRCh37";
   var mismatch=assertThrows(IOException.class,()->engine.annotate(source,temp.resolve("mismatch-"+id),new String[]{digest},Map.of("assembly",wrongAssembly,"engine_profile","web_public")));
   assertTrue(mismatch.getMessage().contains("assembly mismatch"),mismatch.getMessage());
   assertFalse(Files.exists(temp.resolve("mismatch-"+id+"/engine-manifest.json")));
   if(!assembly.equals("GRCh38"))assertThrows(IOException.class,()->engine.annotate(source,temp.resolve("legacy-"+id),new String[]{digest},Map.of("assembly",assembly,"engine_profile","web_public_grch38")));
  }
 }
 @Test void concurrentReadPinsDoNotUpgradeDeferredTransactions()throws Exception {
  String digest=install("interval","interval",List.of(record("r1",1,10,null,"","","")));
  LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(temp,List.of(digest));
  var workers=java.util.concurrent.Executors.newFixedThreadPool(8);
  try{
   var gate=new java.util.concurrent.CyclicBarrier(8);var tasks=new ArrayList<java.util.concurrent.Callable<Boolean>>();
   for(int i=0;i<8;i++)tasks.add(()->{gate.await();for(int j=0;j<10;j++)try(var session=repository.detailSession()){assertEquals("r1",session.detail(digest,"r1").path("recordKey").asText());}return true;});
   for(var result:workers.invokeAll(tasks))assertTrue(result.get());
  }finally{workers.shutdownNow();}
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));var q=db.createStatement();var rows=q.executeQuery("SELECT count(*) FROM pins")){rows.next();assertEquals(0,rows.getInt(1));}
 }
 @Test void managedReadPinsPreserveLivePythonAndReapKilledOwner()throws Exception {
  String digest=install("interval","interval",List.of(record("r1",1,10,null,"","","")));
  LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(temp,List.of(digest));
  String owner="read-v2-"+UUID.randomUUID();Files.createDirectories(temp.resolve("read-leases"));
  String script="import fcntl,sqlite3,sys,time\nf=open(sys.argv[1],'wb');fcntl.lockf(f,fcntl.LOCK_EX)\nc=sqlite3.connect(sys.argv[2]);c.execute('INSERT INTO pins VALUES(?,?)',(sys.argv[3],sys.argv[4]));c.commit();print('ready',flush=True);time.sleep(60)";
  Process process=new ProcessBuilder("python3","-c",script,temp.resolve("read-leases/"+owner+".lock").toString(),temp.resolve("registry.sqlite").toString(),owner,digest).redirectErrorStream(true).start();
  try{
   assertEquals("ready",new BufferedReader(new InputStreamReader(process.getInputStream())).readLine());
   repository.reapReadPins();assertEquals(Set.of(digest),repository.pins(owner));
   try(var first=repository.detailSession()){first.detail(digest,"r1");try(var second=repository.detailSession()){second.detail(digest,"r1");repository.reapReadPins();assertEquals(Set.of(digest),repository.pins(owner));
    try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));var q=db.createStatement();var rows=q.executeQuery("SELECT count(*) FROM pins")){rows.next();assertEquals(3,rows.getInt(1));}
   }}
   process.destroyForcibly();assertTrue(process.waitFor(5,java.util.concurrent.TimeUnit.SECONDS));
   repository.reapReadPins();assertTrue(repository.pins(owner).isEmpty());assertFalse(Files.exists(temp.resolve("read-leases/"+owner+".lock")));
  }finally{process.destroyForcibly();}
 }
 @Test void sharedDetailSessionKeepsOneLeaseAndReleasesOnException()throws Exception {
  String digest=install("interval","interval",List.of(record("r1",1,10,null,"","",""),record("r2",10,20,null,"","","")));
  LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(temp,List.of(digest));
  assertThrows(IOException.class,()->{try(var session=repository.detailSession()){
   assertEquals("r1",session.detail(digest,"r1").path("recordKey").asText());
   assertEquals("r2",session.detail(digest,"r2").path("recordKey").asText());
   try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));var q=db.createStatement();var rows=q.executeQuery("SELECT count(*) FROM pins")){rows.next();assertEquals(1,rows.getInt(1));}
   throw new IOException("cancelled");
  }});
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));var q=db.createStatement();var rows=q.executeQuery("SELECT count(*) FROM pins")){rows.next();assertEquals(0,rows.getInt(1));}
 }
 @Test void independentManualTruthPlanParityLongDuplicateZeroInsFiltering()throws Exception {
  String known=install("known","sv_event",List.of(record("known:1",100,200,"DEL","","",""),record("known:2",100,200,"DEL","","",""),record("known:3",1,900000,"DUP","","",""),record("known:4",99,201,null,"","","")));String interval=install("interval","interval",List.of(record("interval:1",99,201,null,"","","")));
  Path source=input("truth.vcf","1\t150\tdup\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=250","chr1\t150\tdup\tN\t<INS>\t.\tPASS\tSVTYPE=INS;END=999;SVLEN=50","chr1\t950000\tzero\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=950010");Map<String,Object> p=new HashMap<>();p.put("known_sv_filters",Map.of("require_type_match",true,"min_overlap_bp",51,"min_input_fraction",.5));Path indexed=temp.resolve("indexed"),scan=temp.resolve("scan");p.put("query_plan","indexed");service(known,interval).annotate(source,indexed,new String[]{known,interval},p);p.put("query_plan","scan");service(known,interval).annotate(source,scan,new String[]{known,interval},p);
  for(String id:List.of("known","interval"))assertEquals(multiset(lines(indexed.resolve("raw/"+id+"/hits.tsv.gz"))),multiset(lines(scan.resolve("raw/"+id+"/hits.tsv.gz"))));List<String> hits=lines(indexed.resolve("raw/known/hits.tsv.gz"));assertEquals(9,hits.size());assertTrue(hits.contains("v000000001\tknown:1\t1\t51\t0.504950495049505\t0.504950495049505\t0.504950495049505\tcalculated\t1\t1\t"));assertTrue(hits.contains("v000000002\tknown:1\t1\t\t\t\t\tpoint_event_not_applicable\t0\t0\ttype_mismatch"));JsonNode runs=mapper.readTree(indexed.resolve("resource-runs.json").toFile());assertEquals(8,runs.get(0).path("rawHitCount").asInt());assertEquals(2,runs.get(0).path("retainedHitCount").asInt());assertEquals(1,runs.get(0).path("retainedVariantCount").asInt());assertEquals(2,runs.get(1).path("retainedHitCount").asInt());JsonNode record=mapper.readTree(lines(indexed.resolve("raw/known/records.jsonl.gz")).get(0));assertTrue(record.has("sharedRef"));assertFalse(record.has("objectRef"));assertEquals(4,lines(indexed.resolve("raw/known/records.jsonl.gz")).size());assertEquals(3,lines(indexed.resolve("input-variants.jsonl.gz")).size());assertEquals(4,mapper.readTree(indexed.resolve("analysis.lock").toFile()).path("resultSchemaVersion").asInt());
  Path zero=input("zero.vcf","chr1\t950000\tz\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=950001");Path zeroOut=temp.resolve("zero");service(known).annotate(zero,zeroOut,new String[]{known},Map.of("query_plan","scan"));assertEquals("SUCCEEDED_ZERO_HITS",mapper.readTree(zeroOut.resolve("resource-runs.json").toFile()).get(0).path("status").asText());
 }
 @Test void pinnedCallerSubeventTruthAndCompleteHierarchy()throws Exception {
  String gene=install("gene","gene_feature",List.of(record("gene:1",100,900,null,"gene","g1",""),record("gene:2",100,900,null,"transcript","g1","t1"),record("gene:3",100,110,null,"exon","g1","t1"),record("gene:4",800,900,null,"exon","g1","t1"),record("gene:5",105,110,null,"CDS","g1","t1"),record("gene:6",100,900,null,"transcript","g1","t2"),record("gene:7",850,900,null,"UTR","g1","t2")));Path source=input("svision.vcf","chr1\t100\tcomplex\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL+INS;END=500;SVLEN=400;BKPS=INS:50-450-500,DEL:11-100-110");Path out=temp.resolve("complex");service(gene).annotate(source,out,new String[]{gene},Map.of("query_plan","scan","caller","Svision"));JsonNode variant=mapper.readTree(lines(out.resolve("input-variants.jsonl.gz")).get(0));assertEquals(2,variant.path("subEvents").size());assertEquals("DEL",variant.path("subEvents").get(0).path("type").asText());assertEquals(100,variant.path("subEvents").get(0).path("start").asInt());assertEquals("INS",variant.path("subEvents").get(1).path("type").asText());assertEquals(450,variant.path("subEvents").get(1).path("end").asInt());assertEquals(7,Files.readAllLines(out.resolve("raw/gene/complete-locus.gtf")).size());assertTrue(Files.readString(out.resolve("raw/gene/complete-locus.gtf")).contains("800\t900"));
  Path duplicate=input("duplicate-sub.vcf","chr1\t100\tcomplex\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL+DEL;END=110;SVLEN=11;BKPS=DEL:11-100-110,DEL:11-100-110");Path dupOut=temp.resolve("duplicate-sub");service(gene).annotate(duplicate,dupOut,new String[]{gene},Map.of("query_plan","scan","caller","Svision"));List<String> dupHits=lines(dupOut.resolve("raw/gene/hits.tsv.gz"));assertEquals(11,dupHits.size());assertEquals(2,mapper.readTree(lines(dupOut.resolve("input-variants.jsonl.gz")).get(0)).path("subEvents").size());
  for(String caller:List.of("standard","Sniffles","CuteSV","Svim")){Path vcf=input("caller-"+caller+".vcf","chr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=110;SVLEN=-11");Path result=temp.resolve("caller-"+caller);service(gene).annotate(vcf,result,new String[]{gene},Map.of("caller",caller,"query_plan","indexed"));assertEquals(100,mapper.readTree(lines(result.resolve("input-variants.jsonl.gz")).get(0)).path("subEvents").get(0).path("start").asInt());}
 }
 @Test void failClosedSelectionBoundaryPinCleanup()throws Exception {
  String known=install("known","sv_event",List.of(record("known:1",100,200,"DEL","","","")));for(String alt:List.of("<DEL>,<DUP>","N]chr1:200]","<BND>")){Path source=input("bad-"+UUID.randomUUID()+".vcf","chr1\t100\tx\tN\t"+alt+"\t.\tPASS\tSVTYPE="+(alt.equals("<BND>")?"BND":"DEL")+";END=200");Path out=temp.resolve("bad-"+UUID.randomUUID());assertThrows(IOException.class,()->service(known).annotate(source,out,new String[]{known},Map.of()));assertFalse(Files.exists(out.resolve("resource-runs.json")));}Path samples=temp.resolve("samples.vcf");Files.writeString(samples,"##fileformat=VCFv4.2\n##FORMAT=<ID=GT,Number=1,Type=String,Description=Genotype>\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\nchr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200\tGT\t0/1\n");assertThrows(IOException.class,()->service(known).annotate(samples,temp.resolve("samples"),new String[]{known},Map.of()));Path good=input("good.vcf","chr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200");assertThrows(IOException.class,()->service(known).annotate(good,temp.resolve("missing"),new String[]{known,"0".repeat(64)},Map.of()));assertThrows(IOException.class,()->service(known).annotate(good,temp.resolve("assembly"),new String[]{known},Map.of("assembly","GRCh37")));assertThrows(IOException.class,()->service(known).annotate(good,temp.resolve("caller"),new String[]{known},Map.of("caller","invented")));assertThrows(IOException.class,()->service(known).annotate(good,temp.resolve("nan"),new String[]{known},Map.of("known_sv_filters",Map.of("min_input_fraction",Double.NaN))));try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));ResultSet rows=db.createStatement().executeQuery("SELECT count(*) FROM pins")){assertTrue(rows.next());assertEquals(0,rows.getInt(1));}
 }
 @Test void queuedInactiveVersionBedConventionCacheAndTruncationLock()throws Exception {
  String digest=install("interval","interval",List.of(record("interval:1",100,200,null,"","","")));LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(temp,List.of(digest));LocalAnnotationService service=new LocalAnnotationService(mapper,null,repository);service.configure(temp,Path.of("libs").toAbsolutePath());service.reserve("queued",List.of(digest));
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));Statement q=db.createStatement()){q.execute("UPDATE packages SET active=0");}repository.configure(temp,List.of());
  Path bed=temp.resolve("standard.bed");Files.writeString(bed,"chr1\t99\t150\tbed_id\t960\t-\n");Path out=temp.resolve("bed-result");service.annotate(bed,out,new String[]{digest},Map.of("task_id","queued","query_plan","scan","input_truncated",true,"max_records",1,"original_records",100,"source_input_sha256","a".repeat(64)));JsonNode v=mapper.readTree(lines(out.resolve("input-variants.jsonl.gz")).get(0));assertEquals("UNKNOWN",v.path("type").asText());assertEquals(100,v.path("start").asInt());JsonNode lock=mapper.readTree(out.resolve("analysis.lock").toFile());assertTrue(lock.path("inputTruncated").asBoolean());assertEquals(100,lock.path("originalRecordCount").asInt());assertEquals(1,lock.path("maxRecords").asInt());assertEquals(LocalInputParser.MAX_LINE_CHARS,lock.path("inputLimits").path("maxLineChars").asInt());assertEquals(2,lock.path("runtimeArtifacts").size());
  assertEquals(".",v.path("filter").asText());
  assertEquals(hash(Files.readAllBytes(bed)),lock.path("inputSha256").asText());
  Path prepared=new TaskResultWriter(mapper).prepare("queued",bed,out,"GRCh38",temp,out.resolve("local-resources.json"),"server",false);
  try(Connection summaryDb=DriverManager.getConnection("jdbc:sqlite:"+prepared);var q=summaryDb.createStatement();var rows=q.executeQuery("SELECT json FROM metadata WHERE key='overview'")){
   assertTrue(rows.next());var summary=mapper.readTree(rows.getString(1));assertEquals(0,summary.path("passCount").asInt());assertEquals(1,summary.path("unassessedFilterCount").asInt());
  }
  service.annotate(bed,temp.resolve("bed-repeat"),new String[]{digest},Map.of("task_id","queued","query_plan","indexed"));assertEquals(1,mapper.readTree(temp.resolve("bed-repeat/engine-manifest.json").toFile()).path("verifiedPackagesReused").asInt());
  Path typed=temp.resolve("typed.bed");Files.writeString(typed,"chr1\t99\t150\tbed_id\t960\t-\tDEL\n");service.annotate(typed,temp.resolve("typed"),new String[]{digest},Map.of("task_id","queued","bed_type_column",6));assertEquals("DEL",mapper.readTree(lines(temp.resolve("typed/input-variants.jsonl.gz")).get(0)).path("type").asText());
  Path bed7=temp.resolve("standard7.bed");Files.writeString(bed7,"chr1\t99\t150\tbed_id\t960\t-\t99\n");service.annotate(bed7,temp.resolve("bed7"),new String[]{digest},Map.of("task_id","queued"));assertEquals("UNKNOWN",mapper.readTree(lines(temp.resolve("bed7/input-variants.jsonl.gz")).get(0)).path("type").asText());
  Path bed12=temp.resolve("standard12.bed");Files.writeString(bed12,"chr1\t99\t150\tbed_id\t960\t-\t99\t150\t0\t2\t10,10\t0,40\n");service.annotate(bed12,temp.resolve("bed12"),new String[]{digest},Map.of("task_id","queued"));assertEquals("UNKNOWN",mapper.readTree(lines(temp.resolve("bed12/input-variants.jsonl.gz")).get(0)).path("type").asText());
  Path bedExtended=temp.resolve("extended.bed");Files.writeString(bedExtended,Files.readString(bed12).stripTrailing()+"\tDEL\n");service.annotate(bedExtended,temp.resolve("extended"),new String[]{digest},Map.of("task_id","queued","bed_type_column",12));assertEquals("DEL",mapper.readTree(lines(temp.resolve("extended/input-variants.jsonl.gz")).get(0)).path("type").asText());
  Files.writeString(temp.resolve("packages").resolve(digest).resolve("build-report.json"),"corrupted");assertThrows(IOException.class,()->service.annotate(bed,temp.resolve("corrupted"),new String[]{digest},Map.of("task_id","queued")));assertFalse(Files.exists(temp.resolve("corrupted/resource-runs.json")));
 }
 @Test void failedPublicationPreservesExistingOwnerPins()throws Exception {
  String old=install("old","interval",List.of(record("old:1",100,200,null,"","",""))),added=install("added","interval",List.of(record("added:1",100,200,null,"","","")));LocalResourceRepository repository=org.mockito.Mockito.spy(new LocalResourceRepository(mapper));repository.configure(temp,List.of(old,added));repository.pin("owner",List.of(old));Path out=temp.resolve("publication");org.mockito.Mockito.doAnswer(call->{call.callRealMethod();Files.createDirectory(out.resolve("engine-manifest.json"));return null;}).when(repository).pin("owner",Arrays.asList(old,added));LocalAnnotationService service=new LocalAnnotationService(mapper,null,repository);service.configure(temp,Path.of("libs").toAbsolutePath());Path source=input("publication.vcf","chr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200");assertThrows(IOException.class,()->service.annotate(source,out,new String[]{old,added},Map.of("task_id","owner")));assertEquals(Set.of(old),repository.pins("owner"));assertFalse(Files.exists(out.resolve("resource-runs.json")));assertFalse(Files.exists(out.resolve("raw")));
 }
 @Test void nestedJarRuntimeIdentityHasExplicitLoadedBytecodeScope()throws Exception {
  java.net.URL nested=new java.net.URL(null,"nested:/application.jar/BOOT-INF/lib/sqlite.jar",new java.net.URLStreamHandler(){@Override protected java.net.URLConnection openConnection(java.net.URL url){throw new UnsupportedOperationException();}});JsonNode identity=LocalAnnotationService.runtimeArtifactIdentity(org.sqlite.JDBC.class,nested);assertEquals("loaded_class_bytecode",identity.path("digestScope").asText());assertTrue(identity.path("loadedClassSha256").asText().matches("[a-f0-9]{64}"));assertFalse(identity.has("artifactSha256"));JsonNode jar=LocalAnnotationService.runtimeArtifactIdentity(org.sqlite.JDBC.class,org.sqlite.JDBC.class.getProtectionDomain().getCodeSource().getLocation());assertEquals("artifact_and_loaded_class_bytecode",jar.path("digestScope").asText());assertTrue(jar.path("artifactSha256").asText().matches("[a-f0-9]{64}"));
 }
 @Test void initialVerificationRejectsRehashedManifestBindingErrors()throws Exception {
  Path source=input("binding.vcf","chr1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200");
  for(String field:List.of("files","schemaDigest","referenceContigsDigest","indexDigest","recordModel","recordCount")){
   String id="binding-"+field,old=install(id,"interval",List.of(record(id+":1",100,200,null,"","","")));Path folder=temp.resolve("packages").resolve(old);ObjectNode m=(ObjectNode)mapper.readTree(folder.resolve("manifest.json").toFile());if(field.equals("files"))((ObjectNode)m.path("files")).remove("details.bin");else if(field.equals("recordCount"))m.put(field,999);else if(field.equals("recordModel"))m.put(field,"gene_feature");else m.put(field,"0".repeat(64));String changed=hash(canonical(m).getBytes(StandardCharsets.UTF_8));Files.writeString(folder.resolve("manifest.json"),canonical(m));Files.move(folder,temp.resolve("packages").resolve(changed));try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+temp.resolve("registry.sqlite"));PreparedStatement q=db.prepareStatement("UPDATE packages SET digest=?,manifest=? WHERE digest=?")){q.setString(1,changed);q.setString(2,canonical(m));q.setString(3,old);q.executeUpdate();}assertThrows(IOException.class,()->service(changed).annotate(source,temp.resolve("bad-"+field),new String[]{changed},Map.of()));
  }
 }
 private String canonical(JsonNode value)throws Exception {return mapper.writeValueAsString(sorted(value));}
 private JsonNode sorted(JsonNode value){if(value.isObject()){ObjectNode r=mapper.createObjectNode();TreeSet<String> names=new TreeSet<>();value.fieldNames().forEachRemaining(names::add);for(String name:names)r.set(name,sorted(value.get(name)));return r;}if(value.isArray()){ArrayNode r=mapper.createArrayNode();for(JsonNode child:value)r.add(sorted(child));return r;}return value;}
 private String hash(byte[] bytes)throws Exception {return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));}
}
