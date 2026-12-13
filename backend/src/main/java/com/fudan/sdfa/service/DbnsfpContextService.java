package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.*;
import com.fudan.sdfa.util.ProcessBenchmark;
import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.ecc.ECCTable;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.zip.GZIPInputStream;
import java.util.zip.GZIPOutputStream;

/** Task-local finite summaries; all dense data remains in an installed immutable generation. */
@Service
public class DbnsfpContextService {
    private static final String CONTEXT_VERSION="dbnsfp-context/v2";
    private static final String GENERATION_VERSION="dbnsfp-context/v1";
    private static final String CONTEXT_META="DBNSFP_CONTEXT_META";
    private static final String CONTEXT_INDEX="DBNSFP_CONTEXT_INDEX";
    private static final int CONTEXT_INDEX_CAP=32*1024*1024;
    private static final List<String> SAFE_FIELDS=List.of("CADD_raw","CADD_phred","CADD_raw_rankscore");
    private final ObjectMapper mapper;
    private final FileService files;
    @org.springframework.beans.factory.annotation.Autowired private ProcessBenchmark benchmark = ProcessBenchmark.DISABLED;
    @Value("${sdfa.dbnsfp-context-ecc:}") private String contextPath="";
    @Value("${sdfa.dbnsfp-context-ecc-grch37:}") private String context37Path="";
    @Value("${sdfa.dbnsfp-release:}") private String release="";
    @Value("${sdfa.dbnsfp-runtime:../build/dbnsfp-context/dbnsfp-context.jar}") private String runtime;
    @Value("${sdfa.dbnsfp-libs:./libs}") private String libs;
    @Value("${sdfa.task-timeout-sec:3600}") private long timeout=3600;
    public DbnsfpContextService(ObjectMapper mapper,FileService files){this.mapper=mapper;this.files=files;}

    public boolean enabled(){return List.of("GRCh38","GRCh37").stream().map(this::pathForAssembly).anyMatch(p->p!=null&&!p.isBlank()&&Files.isRegularFile(Path.of(p)));}
    public void requireGeneration(String expected) throws IOException {generationManifest(expected);}
    private String pathForAssembly(String assembly){return assembly.equals("GRCh37")?context37Path:contextPath;}
    private JsonNode generationManifest(String expected) throws IOException {
        for(String assembly:List.of("GRCh38","GRCh37")) {
            String path=pathForAssembly(assembly);
            if(path==null||path.isBlank()||!Files.isRegularFile(Path.of(path)))continue;
            JsonNode candidate;
            try{candidate=context(assembly);}catch(IOException e){continue;}
            if(expected.equals(candidate.path("generation").asText()))return candidate;
        }
        throw new IOException("The selected dbNSFP generation is unavailable; submit a new task");
    }
    private JsonNode context(String assembly) throws IOException {
        if(!Set.of("GRCh37","GRCh38").contains(assembly))throw new IOException("Unsupported dbNSFP assembly");
        String path=pathForAssembly(assembly);
        if(path==null||path.isBlank()||!Files.isRegularFile(Path.of(path)))throw new ResponseStatusException(HttpStatus.CONFLICT,"dbNSFP generation is not installed for "+assembly);
        ECCTable binding;
        try{binding=new ECCTable(Path.of(path).toFile());}catch(RuntimeException e){throw new IOException("Invalid dbNSFP context ECC",e);}
        if(binding.numOfRecords()!=0)throw new IOException("dbNSFP context ECC must contain Options only");
        Object raw=binding.getOptionValue(CONTEXT_META),rawIndex=binding.getOptionValue(CONTEXT_INDEX);
        if(!(raw instanceof Map)||!(rawIndex instanceof Bytes))throw new IOException("Incomplete dbNSFP context ECC Options");
        Map<?,?> metadata=(Map<?,?>)raw;ObjectNode value=mapper.createObjectNode();for(Map.Entry<?,?> entry:metadata.entrySet()){
            if(!(entry.getKey() instanceof String)||!(entry.getValue() instanceof String))throw new IOException("Malformed dbNSFP context metadata");
            value.put((String)entry.getKey(),(String)entry.getValue());
        }
        if(!value.path("version").asText().equals(CONTEXT_VERSION)||!value.path("assembly").asText().equals(assembly)||!value.path("generation").asText().matches("[a-f0-9]{64}"))throw new IOException("Invalid dbNSFP context ECC");
        Bytes index=(Bytes)rawIndex;if(index.length()>CONTEXT_INDEX_CAP||!sha256(index).equals(value.path("indexSha256").asText()))throw new IOException("dbNSFP context index has changed");
        Path ecc=Path.of(value.path("ecc").asText());
        var attrs=Files.readAttributes(ecc,java.nio.file.attribute.BasicFileAttributes.class);
        if(!ecc.toRealPath().toString().equals(value.path("ecc").asText())||attrs.size()!=value.path("size").asLong()||!attrs.lastModifiedTime().toString().equals(value.path("mtime").asText())||!String.valueOf(attrs.fileKey()).equals(value.path("fileKey").asText()))throw new IOException("dbNSFP source generation has changed");
        if(!TaskAccessService.digest(GENERATION_VERSION+"\n"+value.path("eccSha256").asText()+"\n"+value.path("indexSha256").asText()+"\n"+value.path("schemaSha256").asText()).equals(value.path("generation").asText()))throw new IOException("dbNSFP generation binding is invalid");
        return value;
    }
    private static String sha256(Bytes bytes) throws IOException {
        try{MessageDigest digest=MessageDigest.getInstance("SHA-256");digest.update(bytes.bytes(),bytes.offset(),bytes.length());return HexFormat.of().formatHex(digest.digest());}
        catch(java.security.NoSuchAlgorithmException e){throw new IOException("SHA-256 is unavailable",e);}
    }
    public ObjectNode catalogEntry() throws IOException {
        return catalogEntry("GRCh38");
    }
    public ArrayNode catalogEntries() throws IOException {
        ArrayNode items=mapper.createArrayNode();
        for(String assembly:List.of("GRCh38","GRCh37"))items.add(catalogEntry(assembly));
        return items;
    }
    private ObjectNode catalogEntry(String assembly) throws IOException {
        ObjectNode item=mapper.createObjectNode();item.put("id","dbnsfp");item.put("label","dbNSFP reference background");
        item.put("assembly",assembly);item.put("category","site_context");item.put("kind","site_context");item.put("defaultSelected",false);
        item.put("sourceUrl","https://www.dbnsfp.org/download/");
        item.putObject("license").put("name","Academic branch: CC BY-NC-ND 4.0 and component terms")
                .put("url","https://www.dbnsfp.org/license/").put("redistribution","restricted");
        if(!release.isBlank())item.put("release",release);
        String path=pathForAssembly(assembly);boolean installed=path!=null&&!path.isBlank()&&Files.isRegularFile(Path.of(path));
        item.put("available",installed);item.put("description","Reference-region SNV background; not sample SNV calls or an SV pathogenicity score.");
        if(installed){try{JsonNode m=context(assembly);if(m.hasNonNull("release")&&!m.path("release").asText().isBlank())item.put("release",m.path("release").asText());item.put("generation",m.path("generation").asText());}catch(IOException e){item.put("available",false);item.put("unavailableReason","The installed dbNSFP files could not be validated; contact the administrator.");}}
        else item.put("unavailableReason",path==null||path.isBlank()?"dbNSFP is not configured for this assembly.":"The configured dbNSFP context ECC is not accessible to this server.");
        return item;
    }
    public JsonNode fields(String taskId) throws IOException {
        ObjectNode out=mapper.createObjectNode();boolean available=false;JsonNode generation=null;String status=state(files.getTaskOutputDirectory(taskId)).path("status").asText();if(status.equals("READY"))try{JsonNode saved=ready(files.getTaskOutputDirectory(taskId));generation=generationManifest(saved.path("generation").asText());available=true;}catch(IOException|ResponseStatusException e){status="UNAVAILABLE";}
        out.put("available",available);out.put("status",available?"READY":status);
        out.put("numericSource","ecc_projection");if(available)out.put("generation",generation.path("generation").asText());
        ArrayNode fields=out.putArray("fields");
        for(String name:SAFE_FIELDS){ObjectNode f=fields.addObject();f.put("id",name);f.put("label",name);f.put("type",name.equals("CADD_raw")?"float64Array":"float16Array");f.put("exportable",available);f.put("statistical",available&&name.equals("CADD_raw"));if(!name.equals("CADD_raw"))f.put("reason","Lossy ECC projection; numeric distributions are not enabled for this field");}
        out.put("scope","Reference background only; all finite numeric elements, no transcript alignment inferred");
        return out;
    }
    private JsonNode state(Path root) throws IOException {
        Path file=root.resolve("dbnsfp.json");
        return Files.isRegularFile(file)?mapper.readTree(file.toFile()):mapper.createObjectNode().put("status","NOT_SELECTED");
    }
    private JsonNode ready(Path root) throws IOException {
        JsonNode saved=state(root);
        if(!saved.path("status").asText().equals("READY"))throw new ResponseStatusException(HttpStatus.CONFLICT,"dbNSFP summary is not ready");
        generationManifest(saved.path("generation").asText());
        return saved;
    }
    private void write(Path target,JsonNode value) throws IOException {
        Path part=target.resolveSibling(target.getFileName()+".partial");mapper.writeValue(part.toFile(),value);
        Files.move(part,target,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    private Connection connect(Path root) throws IOException {return connect(root,1);}
    private Connection connect(Path root,long seconds) throws IOException {
        Path db=root.resolve("dbnsfp.sqlite");if(!Files.isRegularFile(db))throw new ResponseStatusException(HttpStatus.CONFLICT,"dbNSFP summary index unavailable");
        try{org.sqlite.SQLiteConfig config=new org.sqlite.SQLiteConfig();config.setReadOnly(true);config.setCacheSize(-4096);Connection conn=DriverManager.getConnection("jdbc:sqlite:"+db,config.toProperties());long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(seconds);org.sqlite.ProgressHandler.setHandler(conn,10000,new org.sqlite.ProgressHandler(){protected int progress(){return Thread.currentThread().isInterrupted()||System.nanoTime()>until?1:0;}});return conn;}catch(SQLException e){throw new IOException("Unable to read dbNSFP summary",e);}
    }
    private static void validateKeys(List<String> keys){
        if(keys==null||keys.size()>100)throw new IllegalArgumentException("Select at most 100 SV keys");
        int bytes=0;for(String key:keys){if(key==null||key.isBlank()||key.length()>256||key.chars().anyMatch(c->c<32))throw new IllegalArgumentException("Invalid SV key");bytes+=key.getBytes(StandardCharsets.UTF_8).length;}if(bytes>32768)throw new IllegalArgumentException("SV key request is too large");
    }
    private ObjectNode row(ResultSet r) throws SQLException {
        ObjectNode out=mapper.createObjectNode();out.put("variantKey",r.getString("variant_key"));
        boolean hasSubEvent=false;ResultSetMetaData metadata=r.getMetaData();for(int i=1;i<=metadata.getColumnCount();i++)if(metadata.getColumnLabel(i).equalsIgnoreCase("sub_event")){hasSubEvent=true;break;}
        out.put("subEvent",hasSubEvent?r.getString("sub_event"):"");out.put("ordinal",r.getLong("ordinal"));
        for(String key:List.of("chrom","type"))out.put(key,r.getString(key));out.put("start",r.getLong("start"));out.put("end",r.getLong("end"));out.put("regionKind",r.getString("region_kind"));
        for(String[] k:List.of(new String[]{"source_records","sourceRecords"},new String[]{"unique_sites","uniqueSites"},new String[]{"scored_records","scoredRecords"},new String[]{"missing_records","missingRecords"},new String[]{"finite_elements","finiteElements"},new String[]{"nan_elements","nanElements"},new String[]{"infinite_elements","infiniteElements"}))out.put(k[1],r.getLong(k[0]));
        for(String[] k:List.of(new String[]{"element_min","elementMin"},new String[]{"element_mean","elementMean"},new String[]{"element_max","elementMax"})){double v=r.getDouble(k[0]);if(r.wasNull())out.putNull(k[1]);else out.put(k[1],v);}
        out.put("field","CADD_raw");out.put("numericSource","ecc_projection");return out;
    }
    public JsonNode summary(String taskId,List<String> keys) throws IOException {
        validateKeys(keys);Path root=files.getTaskOutputDirectory(taskId);JsonNode saved=state(root);ObjectNode out=((ObjectNode)saved).deepCopy();ArrayNode items=out.putArray("items");
        if(!saved.path("status").asText().equals("READY"))return out;
        ready(root);if(keys.isEmpty())return out;
        try(Connection conn=connect(root);PreparedStatement q=conn.prepareStatement("SELECT * FROM summary WHERE variant_key=? ORDER BY ordinal")){
            for(String key:new LinkedHashSet<>(keys)){q.setString(1,key);try(ResultSet r=q.executeQuery()){while(r.next())items.add(row(r));}}
        }catch(SQLException e){throw new IOException("Unable to query dbNSFP summary",e);}return out;
    }
    public JsonNode summaryPage(String taskId,int page,int pageSize) throws IOException {
        if(page<1||pageSize<1||pageSize>100)throw new IllegalArgumentException("Invalid summary page");
        Path root=files.getTaskOutputDirectory(taskId);JsonNode saved=state(root);ObjectNode out=((ObjectNode)saved).deepCopy();ArrayNode items=out.putArray("items");
        if(!saved.path("status").asText().equals("READY"))return out;ready(root);
        try(Connection conn=connect(root);PreparedStatement q=conn.prepareStatement("SELECT variant_key,MIN(ordinal) first_ordinal FROM summary GROUP BY variant_key ORDER BY first_ordinal LIMIT ? OFFSET ?")){q.setInt(1,pageSize);q.setLong(2,(long)(page-1)*pageSize);try(ResultSet r=q.executeQuery()){while(r.next()){String key=r.getString("variant_key");ArrayNode events=mapper.createArrayNode();try(PreparedStatement detail=conn.prepareStatement("SELECT * FROM summary WHERE variant_key=? ORDER BY ordinal")){detail.setString(1,key);try(ResultSet rows=detail.executeQuery()){while(rows.next())events.add(row(rows));}}if(events.size()==1)items.add(events.get(0));else items.addObject().put("variantKey",key).set("subEvents",events);}}}catch(SQLException e){throw new IOException(e);}return out;
    }
    private JsonNode variant(String taskId,String key) throws IOException {return variant(taskId,key,null);}
    private JsonNode variant(String taskId,String key,String subEvent) throws IOException {
        JsonNode all=summary(taskId,List.of(key));if(all.path("items").isEmpty())throw new ResponseStatusException(HttpStatus.NOT_FOUND,"SV not present in dbNSFP summary");
        for(JsonNode item:all.path("items"))if(subEvent==null||item.path("subEvent").asText().equals(subEvent))return item;
        throw new ResponseStatusException(HttpStatus.NOT_FOUND,"SV subevent not present in dbNSFP summary");
    }
    private List<String> selectedFields(JsonNode input){
        if(!input.isArray()||input.size()<1||input.size()>20)throw new IllegalArgumentException("Select 1–20 supported fields");
        Set<String> names=new LinkedHashSet<>();for(JsonNode field:input){if(!field.isTextual()||!SAFE_FIELDS.contains(field.asText()))throw new IllegalArgumentException("Field has not passed bounded decoding validation");if(!names.add(field.asText()))throw new IllegalArgumentException("Duplicate field");}return new ArrayList<>(names);
    }
    private String validatedSubEvent(String value){if(value!=null&&value.isEmpty())return null;if(value!=null&&(value.isBlank()||value.length()>128||value.chars().anyMatch(c->c<32||c==127)))throw new IllegalArgumentException("Invalid dbNSFP subevent");return value;}
    public JsonNode records(String taskId,String key,String cursor,int pageSize,String fieldNames) throws IOException {return records(taskId,key,null,cursor,pageSize,fieldNames);}
    public JsonNode records(String taskId,String key,String subEvent,String cursor,int pageSize,String fieldNames) throws IOException {
        if(pageSize<1||pageSize>100)throw new IllegalArgumentException("Record pages must contain 1–100 records");
        subEvent=validatedSubEvent(subEvent);List<String> selected=selectedFields(mapper.valueToTree(Arrays.asList(fieldNames.split(",",-1))));Path root=files.getTaskOutputDirectory(taskId);JsonNode saved=ready(root);JsonNode query=variant(taskId,key,subEvent);String event=query.path("subEvent").asText();long after=-1;
        if(cursor!=null&&!cursor.isBlank()){
            if(cursor.length()>2048)throw new IllegalArgumentException("Invalid record cursor");
            try{JsonNode value=mapper.readTree(Base64.getUrlDecoder().decode(cursor));if(!value.path("taskId").asText().equals(taskId)||!value.path("regionHash").asText().equals(TaskAccessService.digest(mapper.writeValueAsString(query)))||!value.path("generation").asText().equals(saved.path("generation").asText())||!value.path("key").asText().equals(key)||!value.path("subEvent").asText().equals(event)||!value.path("fields").asText().equals(String.join(",",selected)))throw new IllegalArgumentException("Cursor belongs to a different query snapshot");if(!value.path("after").isIntegralNumber()||!value.path("after").canConvertToLong())throw new IllegalArgumentException("Invalid cursor ordinal");after=value.path("after").asLong();if(after<0||after>=generationManifest(saved.path("generation").asText()).path("records").asLong())throw new IllegalArgumentException("Invalid cursor ordinal");}catch(IOException|IllegalArgumentException e){throw new IllegalArgumentException("Invalid record cursor",e);}
        }
        Path work=Files.createTempDirectory(root,".dbnsfp-read-");try{
            Path output=work.resolve("records.json");List<String> args=new ArrayList<>(List.of("records","--chrom",query.path("chrom").asText(),"--start",query.path("start").asText(),"--end",query.path("end").asText(),"--after",Long.toString(after),"--limit",Integer.toString(pageSize),"--fields",String.join(",",selected),"--output",output.toString()));
            run(args,work,()->false,15,saved.path("generation").asText());if(Files.size(output)>524288)throw new IOException("Record response budget exceeded");ObjectNode result=(ObjectNode)mapper.readTree(output.toFile());if(!result.path("generation").equals(saved.path("generation")))throw new IOException("Resource generation changed during query");result.put("status","READY");result.put("sourceRecords",query.path("sourceRecords").asLong());result.put("uniqueSites",query.path("uniqueSites").asLong());result.put("numericSource","ecc_projection");
            result.put("variantKey",key);result.put("subEvent",event);if(result.path("hasMore").asBoolean()){long next=result.path("nextAfter").asLong(-1);if(next<0)throw new IOException("Invalid reader cursor");ObjectNode token=mapper.createObjectNode().put("taskId",taskId).put("generation",saved.path("generation").asText()).put("key",key).put("subEvent",event).put("fields",String.join(",",selected)).put("after",next);token.put("regionHash",TaskAccessService.digest(mapper.writeValueAsString(query)));result.put("nextCursor",Base64.getUrlEncoder().withoutPadding().encodeToString(mapper.writeValueAsBytes(token)));}else result.putNull("nextCursor");return result;
        }finally{remove(work);}
    }
    public void normalizeInput(Path input,Path root,Map<String,Object> parameters) throws IOException {
        DbnsfpInputNormalizer.ensure(mapper,input,root,Path.of(libs).toAbsolutePath(),parameters);
    }
    public void annotate(Path input,Path root) throws IOException {
        annotate(input,root,"GRCh38");
    }
    public void annotate(Path input,Path root,String assembly) throws IOException {
        JsonNode generation=context(assembly);ObjectNode saved=mapper.createObjectNode().put("status","RUNNING").put("assembly",assembly).put("generation",generation.path("generation").asText()).put("numericSource","ecc_projection").put("field","CADD_raw");write(root.resolve("dbnsfp.json"),saved);
        Path work=Files.createTempDirectory(root,".dbnsfp-build-");try{
            Path normalized=work.resolve("queries.tsv");Path existing=root.resolve("input-variants.jsonl.gz");Path source=input;if(!Files.isRegularFile(existing))throw new IOException("Normalized input snapshot is required for dbNSFP context");
            if(Files.isRegularFile(existing)){
                try(BufferedReader reader=new BufferedReader(new InputStreamReader(new GZIPInputStream(Files.newInputStream(existing)),StandardCharsets.UTF_8));BufferedWriter writer=Files.newBufferedWriter(normalized)){
                    writer.write("query_key\tvariant_key\tsub_event\tchrom\tstart\tend\ttype\n");String line;while((line=reader.readLine())!=null){if(line.length()>1048576)throw new IOException("Normalized input line budget exceeded");JsonNode record=mapper.readTree(line);JsonNode events=record.path("subEvents");if(!events.isArray()||events.isEmpty())throw new IOException("Normalized input has no query subevents");for(JsonNode event:events){String parent=record.path("variantKey").asText(),sub=event.path("subEvent").asText();for(String name:List.of("chrom","type"))if(event.path(name).asText().contains("\t")||event.path(name).asText().contains("\n"))throw new IOException("Invalid normalized input");if(parent.isBlank()||sub.isBlank()||parent.contains("\t")||sub.contains("\t")||sub.contains("\n"))throw new IOException("Invalid normalized query identity");String queryKey=TaskAccessService.digest(parent+"\n"+sub);writer.write(queryKey+"\t"+parent+"\t"+sub+"\t"+event.path("chrom").asText()+"\t"+event.path("start").asText()+"\t"+event.path("end").asText()+"\t"+event.path("type").asText()+"\n");}}
                }source=normalized;
            }
            Path summary=work.resolve("summary.tsv.gz");run(List.of("summarize","--input",source.toString(),"--output",summary.toString()),work,()->false,timeout,generation.path("generation").asText());
            Path imported=work.resolve("dbnsfp.sqlite");DbnsfpSummaryWriter.build(summary,imported,generation.path("generation").asText(),256*1024*1024L);
            Files.move(imported,root.resolve("dbnsfp.sqlite"),StandardCopyOption.ATOMIC_MOVE);requireGeneration(generation.path("generation").asText());saved.put("status","READY");saved.put("completedAt",Instant.now().toString());write(root.resolve("dbnsfp.json"),saved);
        }catch(Exception e){saved.put("status","FAILED");saved.put("error",e.getMessage());write(root.resolve("dbnsfp.json"),saved);if(e instanceof IOException io)throw io;throw new IOException(e);}finally{remove(work);}
    }
    public JsonNode validateExport(String taskId,JsonNode request) throws IOException {
        Path root=files.getTaskOutputDirectory(taskId);JsonNode saved=ready(root);String mode=request.path("mode").asText();
        if(!Set.of("dbnsfp-summary","dbnsfp-records","dbnsfp-histogram").contains(mode))throw new IllegalArgumentException("Unsupported dbNSFP export mode");
        JsonNode raw=request.path("variantKeys");if(!raw.isArray())throw new IllegalArgumentException("variantKeys must be an array");List<String> keys=new ArrayList<>();for(JsonNode k:raw){if(!k.isTextual())throw new IllegalArgumentException("Invalid SV key");keys.add(k.asText());}validateKeys(keys);keys=new ArrayList<>(new TreeSet<>(keys));
        if(!mode.equals("dbnsfp-summary")&&keys.isEmpty())throw new IllegalArgumentException("Select SVs for a bounded records export");
        List<String> names=selectedFields(request.path("fields"));if((mode.equals("dbnsfp-summary")||mode.equals("dbnsfp-histogram"))&&!names.equals(List.of("CADD_raw")))throw new IllegalArgumentException("Summary and statistics support CADD_raw only");
        if(mode.equals("dbnsfp-histogram")&&keys.size()!=1)throw new IllegalArgumentException("Select exactly one reference region for a distribution");
        String subEvent=validatedSubEvent(request.path("subEvent").isTextual()?request.path("subEvent").asText():null);
        long rows=0;for(String key:keys){JsonNode queries=summary(taskId,List.of(key)).path("items");boolean matched=false;for(JsonNode query:queries){if(subEvent==null||mode.equals("dbnsfp-summary")||query.path("subEvent").asText().equals(subEvent)){rows=Math.addExact(rows,query.path("sourceRecords").asLong());matched=true;}}if(!matched)throw new ResponseStatusException(HttpStatus.NOT_FOUND,"Selected dbNSFP subevent is not available for every SV");if(mode.equals("dbnsfp-histogram")&&subEvent==null&&queries.size()!=1)throw new IllegalArgumentException("Select a BND/TRA endpoint for its histogram");}if(!mode.equals("dbnsfp-summary")&&rows>5000000)throw new IllegalArgumentException("This selection exceeds 5M source-record relationships; split the SV scope or export a summary");
        ObjectNode value=mapper.createObjectNode().put("format","tsv.gz").put("mode",mode).put("generation",saved.path("generation").asText());value.set("variantKeys",mapper.valueToTree(keys));value.set("fields",mapper.valueToTree(names));if(subEvent!=null)value.put("subEvent",subEvent);return value;
    }
    public Path export(String taskId,JsonNode request,Path directory,BooleanSupplier cancelled,long maxArtifactBytes) throws IOException {
        JsonNode checked=validateExport(taskId,request);if(request.has("generation")&&!request.path("generation").asText().equals(checked.path("generation").asText()))throw new IOException("Export generation has changed");
        String mode=checked.path("mode").asText();Path root=files.getTaskOutputDirectory(taskId);List<String> keys=new ArrayList<>();for(JsonNode key:checked.path("variantKeys"))keys.add(key.asText());Path artifact=directory.resolve(mode.equals("dbnsfp-histogram")?"histogram.json":"variants.tsv.gz");
        if(mode.equals("dbnsfp-summary")){summaryExport(root,keys,artifact,cancelled,maxArtifactBytes);requireGeneration(checked.path("generation").asText());exportManifest(directory,checked);return artifact;}
        String subEvent=checked.path("subEvent").asText("");Path intervals=directory.resolve("queries.tsv");try(BufferedWriter writer=Files.newBufferedWriter(intervals)){writer.write("query_key\tvariant_key\tsub_event\tchrom\tstart\tend\ttype\n");for(String key:keys){for(JsonNode query:summary(taskId,List.of(key)).path("items")){if(!subEvent.isBlank()&&!query.path("subEvent").asText().equals(subEvent))continue;String event=query.path("subEvent").asText();String queryKey=TaskAccessService.digest(key+"\n"+event);writer.write(queryKey+"\t"+key+"\t"+event+"\t"+query.path("chrom").asText()+"\t"+query.path("start").asText()+"\t"+query.path("end").asText()+"\t"+query.path("type").asText()+"\n");}}}
        try{
            List<String> args;
            if(mode.equals("dbnsfp-histogram")){JsonNode q=variant(taskId,keys.get(0),subEvent.isBlank()?null:subEvent);args=List.of("histogram","--chrom",q.path("chrom").asText(),"--start",q.path("start").asText(),"--end",q.path("end").asText(),"--field","CADD_raw","--bins","40","--min","-30","--max","30","--max-candidates","5000000","--output",artifact.toString());}
            else args=List.of("export","--input",intervals.toString(),"--fields",String.join(",",selectedFields(checked.path("fields"))),"--max-rows","5000000","--max-bytes","10737418240","--max-gzip-bytes",Long.toString(Math.min(maxArtifactBytes,2147483648L)),"--output",artifact.toString());
            run(args,directory,cancelled,timeout,checked.path("generation").asText());requireGeneration(checked.path("generation").asText());if(Files.size(artifact)>maxArtifactBytes)throw new IOException("Export storage budget exceeded");
            if(mode.equals("dbnsfp-histogram"))normalizeHistogram(artifact,variant(taskId,keys.get(0),subEvent.isBlank()?null:subEvent),checked.path("generation").asText());
            exportManifest(directory,checked);return artifact;
        }catch(Exception e){Files.deleteIfExists(artifact);if(e instanceof IOException io)throw io;throw new IOException(e);}finally{Files.deleteIfExists(intervals);}
    }
    private void exportManifest(Path directory,JsonNode checked) throws IOException {
        ObjectNode meta=mapper.createObjectNode().put("generation",checked.path("generation").asText()).put("numericSource","ecc_projection").put("mode",checked.path("mode").asText()).put("complete",true);meta.set("request",checked);write(directory.resolve("manifest.json"),meta);
    }
    private void normalizeHistogram(Path artifact,JsonNode query,String generation) throws IOException {
        ObjectNode value=(ObjectNode)mapper.readTree(artifact.toFile());if(!value.path("generation").asText().equals(generation))throw new IOException("Histogram generation differs from the requested snapshot");value.put("generation",generation);value.put("numericSource","ecc_projection");value.put("regionKind",query.path("regionKind").asText());for(String key:List.of("chrom","start","end"))value.set(key,query.path(key));
        if(value.path("statistics").isObject())value.setAll((ObjectNode)value.path("statistics"));
        value.put("field","CADD_raw");
        if(value.path("counts").isArray()&&value.path("edges").isArray()){
            JsonNode counts=value.path("counts"),edges=value.path("edges");ArrayNode bins=mapper.createArrayNode();
            if(value.path("underflow").asLong()>0){ObjectNode b=bins.addObject();b.putNull("lower");b.set("upper",edges.get(0));b.put("count",value.path("underflow").asLong());}
            for(int i=0;i<counts.size();i++){ObjectNode b=bins.addObject();b.set("lower",edges.get(i));b.set("upper",edges.get(i+1));b.put("count",counts.get(i).asLong());}
            if(value.path("overflow").asLong()>0){ObjectNode b=bins.addObject();b.set("lower",edges.get(edges.size()-1));b.putNull("upper");b.put("count",value.path("overflow").asLong());}value.set("bins",bins);
        }
        if(value.path("bins").isArray()&&!value.path("bins").isEmpty()&&value.path("bins").get(0).isNumber()&&value.path("edges").isArray()){
            JsonNode counts=value.path("bins"),edges=value.path("edges");ArrayNode bins=mapper.createArrayNode();for(int i=0;i<counts.size();i++){ObjectNode b=bins.addObject();b.put("count",counts.get(i).asLong());if(i==0)b.putNull("lower");else b.set("lower",edges.get(i-1));if(i>=edges.size())b.putNull("upper");else b.set("upper",edges.get(i));}value.set("bins",bins);
        }write(artifact,value);
    }
    private void summaryExport(Path root,List<String> keys,Path output,BooleanSupplier cancelled,long budget) throws IOException {
        Path part=output.resolveSibling(output.getFileName()+".partial");Set<String> selected=new HashSet<>(keys);long decoded=0;
        try(Connection conn=connect(root,timeout);Statement statement=conn.createStatement();ResultSet r=statement.executeQuery("SELECT * FROM summary ORDER BY ordinal");OutputStream raw=Files.newOutputStream(part);GZIPOutputStream gzip=new GZIPOutputStream(raw);BufferedWriter writer=new BufferedWriter(new OutputStreamWriter(gzip,StandardCharsets.UTF_8))){
            writer.write("variant_key\tsub_event\tchrom\tstart\tend\ttype\tregion_kind\tsource_records\tunique_sites\tscored_records\tmissing_records\tfinite_elements\tnan_elements\tinfinite_elements\telement_min\telement_mean\telement_max\tnumeric_source\n");
            while(r.next()){if(cancelled.getAsBoolean()||Thread.currentThread().isInterrupted())throw new IOException("Export cancelled");if(!selected.isEmpty()&&!selected.contains(r.getString("variant_key")))continue;JsonNode v=row(r);String line=v.path("variantKey").asText()+"\t"+v.path("subEvent").asText()+"\t"+v.path("chrom").asText()+"\t"+v.path("start").asText()+"\t"+v.path("end").asText()+"\t"+v.path("type").asText()+"\t"+v.path("regionKind").asText()+"\t"+v.path("sourceRecords").asText()+"\t"+v.path("uniqueSites").asText()+"\t"+v.path("scoredRecords").asText()+"\t"+v.path("missingRecords").asText()+"\t"+v.path("finiteElements").asText()+"\t"+v.path("nanElements").asText()+"\t"+v.path("infiniteElements").asText()+"\t"+v.path("elementMin").asText("NA")+"\t"+v.path("elementMean").asText("NA")+"\t"+v.path("elementMax").asText("NA")+"\tecc_projection\n";decoded+=line.getBytes(StandardCharsets.UTF_8).length;if(decoded>10737418240L)throw new IOException("Export decoded-byte budget exceeded");writer.write(line);writer.flush();if(Files.size(part)>budget)throw new IOException("Export compressed-byte budget exceeded");}
        }catch(Exception e){Files.deleteIfExists(part);if(e instanceof IOException io)throw io;throw new IOException(e);}if(Files.size(part)>budget){Files.delete(part);throw new IOException("Export storage budget exceeded");}Files.move(part,output,StandardCopyOption.ATOMIC_MOVE);
    }
    private void run(List<String> args,Path work,BooleanSupplier cancelled,long seconds,String expectedGeneration) throws IOException {
        JsonNode generation=generationManifest(expectedGeneration);
        String selectedPath=pathForAssembly(generation.path("assembly").asText());
        List<String> command=new ArrayList<>(List.of("java","-Xmx768m","-cp",Path.of(runtime).toAbsolutePath()+File.pathSeparator+Path.of(libs).toAbsolutePath()+File.separator+"*","edu.sysu.pmglab.sdfa.command.DbnsfpContextProgram"));command.add(args.get(0));command.addAll(List.of("--context",Path.of(selectedPath).toAbsolutePath().toString(),"--generation",expectedGeneration));command.addAll(args.subList(1,args.size()));
        process(command,work,cancelled,seconds,"summarize".equals(args.get(0)) ? "dbnsfp_summarize" : null);
    }
    private void process(List<String> command,Path work,BooleanSupplier cancelled,long seconds,String phase) throws IOException {
        Path log=work.resolve("dbnsfp-process.log");
        ProcessBuilder builder=new ProcessBuilder(command).redirectErrorStream(true).redirectOutput(log.toFile());
        try(var running=benchmark.start(builder,phase)){
            Process process=running.process();
            long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(seconds);
            while(!process.waitFor(100,TimeUnit.MILLISECONDS)){
                if(cancelled.getAsBoolean()||Thread.currentThread().isInterrupted())throw new IOException("Operation cancelled");
                if(System.nanoTime()>until)throw new IOException("dbNSFP operation timed out");
            }
            running.finished();
            if(process.exitValue()!=0){
                String detail="";
                if(Files.isRegularFile(log)){
                    try(RandomAccessFile tail=new RandomAccessFile(log.toFile(),"r")){
                        tail.seek(Math.max(0,tail.length()-2000));
                        byte[] bytes=new byte[(int)Math.min(2000,tail.length())];
                        tail.readFully(bytes);
                        detail=new String(bytes,StandardCharsets.UTF_8);
                    }
                }
                throw new IOException("dbNSFP reader failed: "+detail);
            }
        }catch(InterruptedException e){
            Thread.currentThread().interrupt();
            throw new IOException("Operation cancelled",e);
        }
    }
    private static void remove(Path directory) throws IOException {if(!Files.exists(directory))return;try(var paths=Files.walk(directory)){for(Path p:(Iterable<Path>)paths.sorted(Comparator.reverseOrder())::iterator)Files.deleteIfExists(p);}}
}
