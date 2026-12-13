package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import edu.sysu.pmglab.container.intervaltree.inttree.IntIntervalTree;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.time.Instant;
import java.util.*;
import java.util.zip.GZIPOutputStream;

/** Immutable package annotation, with the same scientific contract for both query plans. */
@Service
public class LocalAnnotationService {
    private static final Set<String> BOUNDS=Set.of("require_type_match","min_overlap_bp","min_input_fraction","min_reference_fraction","min_reciprocal_overlap");
    private final Map<String,String> verified=new LinkedHashMap<>(32,.75f,true);
    private final ObjectMapper mapper;
    private final LocalResourceRepository registry;
    @Value("${sdfa.local-repository:}") private String repositoryRoot;
    @Value("${sdfa.jar-directory:libs}") private String jarDirectory="libs";
    public LocalAnnotationService(ObjectMapper mapper,AnnotationResourceService catalog,LocalResourceRepository registry){this.mapper=mapper;this.registry=registry;}
    // Explicit operator configuration for the standalone, service-free runner.
    public void configure(Path repository,Path jars){repositoryRoot=repository.toString();jarDirectory=jars.toString();}

    public void reserve(String owner,List<String> digests)throws IOException {registry.pin(owner,digests);}
    public void release(String owner)throws IOException {registry.release(owner);}

    public void annotate(Path input,Path output,String[] packageDigests,Map<String,Object> parameters)throws IOException {
        if(repositoryRoot==null||repositoryRoot.isBlank())throw new IOException("Local repository is not configured");
        String assembly=String.valueOf(parameters.getOrDefault("assembly","GRCh38"));
        String owner=String.valueOf(parameters.getOrDefault("task_id",output.getFileName().toString()));
        if(!owner.matches("[A-Za-z0-9_.-]{1,128}")||owner.equals(".")||owner.equals(".."))throw new IOException("Invalid task owner");
        String plan=String.valueOf(parameters.getOrDefault("query_plan","auto"));
        if(!Set.of("auto","indexed","scan").contains(plan))throw new IOException("Invalid query plan");
        String profile=String.valueOf(parameters.getOrDefault("engine_profile","local_custom"));
        if(!Set.of("local_custom","web_public","web_public_grch38").contains(profile)
                ||profile.equals("web_public_grch38")&&!assembly.equals("GRCh38")
                ||profile.equals("web_public")&&!Set.of("GRCh37","GRCh38","T2T-CHM13v2.0").contains(assembly))
            throw new IOException("Unsupported assembly/engine profile");
        Map<String,Object> filters=filters(parameters);Integer bedTypeColumn=null;if(parameters.get("bed_type_column")!=null){Object column=parameters.get("bed_type_column");if(!(column instanceof Number n)||n.doubleValue()!=n.intValue()||n.intValue()<0)throw new IOException("BED type column must be an explicit nonnegative zero-based index");bedTypeColumn=((Number)column).intValue();}
        if(packageDigests.length==0||new HashSet<>(Arrays.asList(packageDigests)).size()!=packageDigests.length)throw new IOException("Select unique resource package versions");
        for(String digest:packageDigests)if(!digest.matches("[a-f0-9]{64}"))throw new IOException("Invalid package identity");
        Files.createDirectories(output);
        for(String name:List.of("raw","input-variants.jsonl.gz","analysis.lock","engine-manifest.json","resource-runs.json","local-resources.json","results.sqlite"))if(Files.exists(output.resolve(name)))throw new IOException("Annotation output already exists: "+name);
        Set<String> previousPins=registry.pins(owner);Path stage=Files.createTempDirectory(output,".local-annotation-");
        String work="work-"+UUID.randomUUID();boolean transferred=false;Set<String> newlyPinned=new HashSet<>(Arrays.asList(packageDigests));newlyPinned.removeAll(previousPins);List<Path> published=new ArrayList<>();long started=System.nanoTime();
        try {
            // Read allowlisted catalog once; every requested digest must resolve, no partial selection.
            List<JsonNode> packages=new ArrayList<>();Set<String> ids=new HashSet<>();String contigs=null;
            for(String digest:packageDigests){JsonNode m=registry.selected(digest,owner);
                if(m.path("coverage").asText().equals("observed_records_only"))throw new IOException("Observed snapshots cannot be used for annotation");
                if(!assembly.equals(m.path("assembly").asText()))throw new IOException("Resource assembly mismatch");
                if(!ids.add(m.path("id").asText()))throw new IOException("Two versions of one resource cannot be selected");
                if(contigs!=null&&!contigs.equals(m.path("referenceContigsDigest").asText()))throw new IOException("Resource contig dictionaries differ");
                contigs=m.path("referenceContigsDigest").asText();packages.add(m);
            }
            registry.pin(work,Arrays.asList(packageDigests));
            long verifyStart=System.nanoTime();int reused=0;for(JsonNode resource:packages)if(verifyCached(resource))reused++;long verificationMillis=(System.nanoTime()-verifyStart)/1_000_000;
            JsonNode schema=mapper.readTree(packageDir(packages.get(0)).resolve("schema.json").toFile());
            String inputHash=LocalInputParser.sha256(input);LocalInputParser.Input normalized;
            try(LocalInputParser parser=new LocalInputParser(mapper,Path.of(jarDirectory));BufferedWriter writer=gzip(stage.resolve("input-variants.jsonl.gz"))){
                Object requested=parameters.get("caller");normalized=parser.read(input,assembly,schema,requested==null?null:String.valueOf(requested),bedTypeColumn,writer);
            }
            if(!LocalInputParser.sha256(input).equals(inputHash))throw new IOException("Input changed during normalization");
            double coverage=coverage(normalized.events(),schema);String selectedPlan=plan.equals("auto")?(coverage>.15?"scan":"indexed"):plan;
            Map<String,IntIntervalTree<LocalInputParser.Event>> trees=new HashMap<>();
            if(selectedPlan.equals("scan")){for(var e:normalized.events())trees.computeIfAbsent(e.chrom(),c->new IntIntervalTree<>()).add(e.start(),e.end(),e);for(var tree:trees.values())tree.build();}
            ObjectNode lock=mapper.createObjectNode();lock.put("schema","sdfa-analysis-lock/v1");lock.put("engine","sdfa-local-java/2");lock.put("engineDigest",engineDigest());lock.put("resultSchemaVersion",4);lock.put("parserVersion",1);lock.put("renderSchemaVersion",2);if(parameters.get("max_records") instanceof Number limit)lock.put("maxRecords",limit.longValue());else lock.putNull("maxRecords");if(bedTypeColumn==null)lock.putNull("bedTypeColumn");else lock.put("bedTypeColumn",bedTypeColumn);lock.put("inputTruncated",Boolean.TRUE.equals(parameters.get("input_truncated")));if(parameters.get("source_input_sha256")!=null)lock.put("sourceInputSha256",String.valueOf(parameters.get("source_input_sha256")));if(parameters.get("original_records") instanceof Number count)lock.put("originalRecordCount",count.longValue());lock.put("inputRecordCount",normalized.records());lock.set("inputLimits",mapper.valueToTree(Map.of("maxDecodedBytes",LocalInputParser.MAX_DECODED_BYTES,"maxLineChars",LocalInputParser.MAX_LINE_CHARS,"maxSubEvents",LocalInputParser.MAX_EVENTS)));lock.put("queryPlan",selectedPlan);lock.put("requestedQueryPlan",plan);lock.put("engineProfile",profile);lock.put("assembly",assembly);lock.put("inputSha256",inputHash);lock.put("normalizedInputSha256",LocalInputParser.sha256(stage.resolve("input-variants.jsonl.gz")));lock.put("referenceContigsDigest",contigs);lock.put("parserSharedWithLegacy",true);lock.set("parserArtifacts",mapper.valueToTree(LocalInputParser.ARTIFACTS));lock.set("callerProfiles",mapper.valueToTree(normalized.callers()));lock.set("runtimeArtifacts",runtimeArtifacts());lock.set("filters",mapper.valueToTree(filters));
            ArrayNode identities=mapper.createArrayNode();for(JsonNode m:packages){ObjectNode item=mapper.createObjectNode();for(String name:List.of("id","packageDigest","dataDigest","schemaDigest","indexDigest","license"))item.set(name,m.path(name));identities.add(item);}lock.set("resources",identities);
            ArrayNode runs=mapper.createArrayNode(),resources=mapper.createArrayNode();
            for(JsonNode resource:packages){ObjectNode run=annotateResource(stage,resource,normalized,trees,selectedPlan,assembly,filters);runs.add(run);ObjectNode snapshot=resource.deepCopy();snapshot.put("path","local-package:"+resource.path("packageDigest").asText());snapshot.put("available",true);resources.add(snapshot);}
            write(stage.resolve("analysis.lock"),lock);write(stage.resolve("resource-runs.json"),runs);write(stage.resolve("local-resources.json"),resources);
            ObjectNode manifest=mapper.createObjectNode();manifest.put("engine","sdfa-local-java/2");manifest.put("engineVersion",2);manifest.put("engineProfile",profile);manifest.put("storageSchemaVersion",4);manifest.put("reportSchemaVersion",2);manifest.put("detailStorage","shared_package");manifest.put("assembly",assembly);manifest.put("inputRecordCount",normalized.records());manifest.put("subEventCount",normalized.events().size());manifest.put("coordinateSystem","1-based-inclusive");manifest.put("queryPlan",selectedPlan);manifest.put("verificationMillis",verificationMillis);manifest.put("verifiedPackagesReused",reused);manifest.put("queryCoverageFraction",coverage);manifest.put("generatedAt",Instant.now().toString());manifest.put("durationMillis",(System.nanoTime()-started)/1_000_000);manifest.set("analysisLock",lock);manifest.set("resources",resources);manifest.set("resourceRuns",runs);manifest.set("knownSvFilters",mapper.valueToTree(filters));write(stage.resolve("engine-manifest.json"),manifest);
            // Publish manifest last; no completed marker survives a failed annotation.
            registry.pin(owner,Arrays.asList(packageDigests));transferred=true;
            for(String name:List.of("raw","input-variants.jsonl.gz","analysis.lock","local-resources.json","resource-runs.json","engine-manifest.json")){Path dest=output.resolve(name);Files.move(stage.resolve(name),dest,StandardCopyOption.ATOMIC_MOVE);published.add(dest);}
        } catch(SQLException e){throw new IOException("Unable to read immutable package",e);
        } catch(Exception e){for(Path path:published)delete(path);if(transferred)registry.release(owner,newlyPinned);if(e instanceof IOException io)throw io;throw new IOException("Java annotation failed",e);
        } finally {registry.release(work);delete(stage);}
    }

    private ObjectNode annotateResource(Path output,JsonNode resource,LocalInputParser.Input input,Map<String,IntIntervalTree<LocalInputParser.Event>> trees,String plan,String assembly,Map<String,Object> filters)throws IOException,SQLException {
        long started=System.nanoTime();String id=resource.path("id").asText(),digest=resource.path("packageDigest").asText();Path dir=output.resolve("raw").resolve(id);Files.createDirectories(dir);Counts counts=new Counts();
        Set<String> resourceContigs=new TreeSet<>();
        try(Connection db=readOnly(packageDir(resource).resolve("index.sqlite"));Statement contigQuery=db.createStatement();ResultSet contigRows=contigQuery.executeQuery("SELECT name FROM contigs")){while(contigRows.next())resourceContigs.add(contigRows.getString(1));}
        try(Connection db=readOnly(packageDir(resource).resolve("index.sqlite"));BufferedWriter records=gzip(dir.resolve("records.jsonl.gz"));BufferedWriter hits=gzip(dir.resolve("hits.tsv.gz"))){
            hits.write("variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n");
            if(plan.equals("scan")){
                // One resource pass; input events alone occupy the interval trees, regardless of resource size.
                ArrayList<LocalInputParser.Event> matches=new ArrayList<>();
                try(Statement query=db.createStatement();ResultSet rows=query.executeQuery("SELECT chrom,start,end,compact FROM records ORDER BY row")){
                    while(rows.next()){counts.scanned++;var tree=trees.get(rows.getString(1));if(tree==null)continue;matches.clear();tree.getOverlapsTo(rows.getInt(2),rows.getInt(3),matches);if(matches.isEmpty())continue;ObjectNode record=(ObjectNode)mapper.readTree(rows.getString(4));for(var event:matches)pair(event,record.deepCopy(),resource,assembly,filters,records,hits,counts);}
                }
            } else {
                try(PreparedStatement query=db.prepareStatement("SELECT r.compact FROM intervals i JOIN records r ON r.row=i.row JOIN contigs c ON c.id=i.contigMin WHERE c.name=? AND i.start<=? AND i.end>=? ORDER BY r.row")){
                    for(var event:input.events()){query.setString(1,event.chrom());query.setInt(2,event.end());query.setInt(3,event.start());try(ResultSet rows=query.executeQuery()){while(rows.next()){counts.scanned++;pair(event,(ObjectNode)mapper.readTree(rows.getString(1)),resource,assembly,filters,records,hits,counts);}}}
                }
            }
            if(!counts.genes.isEmpty())writeGeneLocus(db,dir.resolve("complete-locus.gtf"),digest,counts);
        }
        ObjectNode run=mapper.createObjectNode();run.put("id",id);run.put("resourceId",id);run.put("label",resource.path("label").asText(id));run.put("release",resource.path("release").asText());run.put("assembly",assembly);run.put("category",resource.path("category").asText());run.put("status",counts.hits==0?"SUCCEEDED_ZERO_HITS":"SUCCEEDED");run.put("inputRecordCount",input.records());run.put("subEventCount",input.events().size());run.put("sourceRecordCount",resource.path("recordCount").asLong());run.put("recordsScanned",counts.scanned);run.put("recordsScannedScope",plan.equals("scan")?"all_reference_rows_once":"candidate_relations_decoded");run.put("rawHitCount",counts.hits);run.put("retainedHitCount",counts.retained);run.put("filteredHitCount",counts.hits-counts.retained);run.put("matchedRecordCount",counts.seen.size());run.put("overlappingVariantCount",counts.variants.size());run.put("retainedVariantCount",counts.retainedVariants.size());run.put("missingTypeCount",counts.missingTypes);run.put("missingTypeCountScope","matched_reference_records");run.set("filterExcludedCounts",mapper.valueToTree(counts.excluded));run.put("recordsFile","raw/"+id+"/records.jsonl.gz");run.put("hitsFile","raw/"+id+"/hits.tsv.gz");run.put("packageDigest",digest);run.put("queryPlan",plan);run.put("durationMillis",(System.nanoTime()-started)/1_000_000);
        Set<String> unknown=new TreeSet<>();for(var event:input.events())if(!resourceContigs.contains(event.chrom()))unknown.add(event.chrom());run.set("unknownContigs",mapper.valueToTree(unknown));
        if(!counts.genes.isEmpty()){run.put("locusInputFile","raw/"+id+"/complete-locus.gtf");run.put("locusFeatureCount",counts.locusFeatures);run.put("matchedGeneCount",counts.genes.size());}
        return run;
    }
    private void pair(LocalInputParser.Event event,ObjectNode record,JsonNode resource,String assembly,Map<String,Object> filters,BufferedWriter records,BufferedWriter hits,Counts counts)throws IOException {
        String key=record.path("recordKey").asText();if(key.isBlank()||key.indexOf('\t')>=0||key.indexOf('\n')>=0)throw new IOException("Invalid reference identity");
        String id=resource.path("id").asText();record.put("resourceId",id);record.put("resource",resource.path("label").asText(id));record.put("resourceLabel",resource.path("label").asText(id));record.put("release",resource.path("release").asText());record.put("assembly",assembly);record.set("sharedRef",mapper.valueToTree(Map.of("packageDigest",resource.path("packageDigest").asText(),"recordKey",key)));record.remove("objectRef");
        if(counts.seen.add(key)){records.write(mapper.writeValueAsString(record));records.newLine();if(record.path("referenceType").isNull()||record.path("referenceType").asText().isBlank())counts.missingTypes++;}
        Metric metric=metric(event,record,filters,resource.path("recordModel").asText().equals("sv_event"));
        hits.write(String.join("\t",event.key(),key,event.subEvent(),nullable(metric.bp),nullable(metric.inputFraction),nullable(metric.referenceFraction),nullable(metric.reciprocal),metric.status,metric.typeMatch==null?"":metric.typeMatch?"1":"0",metric.reasons.isEmpty()?"1":"0",String.join(",",metric.reasons)));hits.newLine();
        counts.hits++;counts.variants.add(event.key());if(metric.reasons.isEmpty()){counts.retained++;counts.retainedVariants.add(event.key());}for(String reason:metric.reasons)counts.excluded.merge(reason,1L,Long::sum);
        String gene=record.path("geneId").asText("");if(!gene.isBlank())counts.genes.add(gene);
    }
    record Metric(Long bp,Double inputFraction,Double referenceFraction,Double reciprocal,String status,Boolean typeMatch,List<String> reasons) {}
    static Metric metric(LocalInputParser.Event event,JsonNode record,Map<String,Object> settings,boolean known){
        JsonNode coord=record.path("referenceCoordinates");long rs=coord.path("start").asLong(),re=coord.path("end").asLong();String type=record.path("referenceType").asText("");Boolean match=type.isBlank()||type.equals("UNKNOWN")?null:type.equals(event.type());
        boolean point=event.type().startsWith("INS")||type.startsWith("INS");Long bp=point?null:Math.max(0,Math.min(event.end(),re)-Math.max(event.start(),rs)+1);Double inp=point?null:(double)bp/(event.end()-event.start()+1),ref=point?null:(double)bp/(re-rs+1),rec=point?null:Math.min(inp,ref);List<String> reasons=new ArrayList<>();
        if(known){if(Boolean.TRUE.equals(settings.get("require_type_match"))&&!Boolean.TRUE.equals(match))reasons.add(match==null?"type_unknown":"type_mismatch");
            Map<String,Number> values=new LinkedHashMap<>();values.put("min_overlap_bp",bp);values.put("min_input_fraction",inp);values.put("min_reference_fraction",ref);values.put("min_reciprocal_overlap",rec);for(var value:values.entrySet())if(value.getValue()!=null&&settings.get(value.getKey()) instanceof Number threshold&&value.getValue().doubleValue()<threshold.doubleValue())reasons.add(value.getKey());}
        return new Metric(bp,inp,ref,rec,point?"point_event_not_applicable":"calculated",match,reasons);
    }
    private void writeGeneLocus(Connection db,Path file,String digest,Counts counts)throws SQLException,IOException {
        try(BufferedWriter writer=Files.newBufferedWriter(file,StandardCharsets.UTF_8);PreparedStatement query=db.prepareStatement("SELECT key FROM records WHERE gene_id=? ORDER BY row")){
            for(String gene:counts.genes){query.setString(1,gene);try(ResultSet rows=query.executeQuery()){while(rows.next()){ObjectNode detail=registry.detail(digest,rows.getString(1));JsonNode coord=detail.path("referenceCoordinates");String raw=detail.path("rawAttributes").asText("");
                // Recover the full hierarchy, including non-overlapping children, from pinned details.
                if(!raw.contains("gene_id")||raw.contains("\t")){JsonNode attrs=detail.path("parsedAttributes");StringBuilder text=new StringBuilder();for(String attr:List.of("gene_id","transcript_id","gene_name")){String value=attrs.path(attr).asText("");if(value.isBlank())value=detail.path(attr.equals("gene_id")?"geneId":attr.equals("transcript_id")?"transcriptId":"geneSymbol").asText("");if(!value.isBlank()){if(value.matches(".*[\\t\\r\\n\"].*"))throw new IOException("Unsafe GTF attribute");text.append(attr).append(" \"").append(value).append("\"; ");}}raw=text.toString();}
                if(raw.indexOf('\n')>=0||raw.indexOf('\r')>=0)throw new IOException("Invalid GTF attribute");String strand=detail.path("strand").asText();if(!Set.of("+","-").contains(strand))throw new IOException("Gene strand unavailable");writer.write(String.join("\t",coord.path("chrom").asText(),"SDFA",detail.path("feature").asText(),coord.path("start").asText(),coord.path("end").asText(),".",strand,".",raw));writer.newLine();counts.locusFeatures++;}}}
        }
    }
    private synchronized boolean verifyCached(JsonNode resource)throws IOException {
        String digest=resource.path("packageDigest").asText(),before=fingerprint(resource)+"|"+jsonDigest(resource);
        if(before.equals(verified.get(digest)))return true;
        verify(resource);String after=fingerprint(resource)+"|"+jsonDigest(resource);if(!before.equals(after))throw new IOException("Resource changed during verification");
        verified.put(digest,after);while(verified.size()>32)verified.remove(verified.keySet().iterator().next());return false;
    }
    private String fingerprint(JsonNode resource)throws IOException {Path folder=packageDir(resource);StringBuilder result=new StringBuilder(folder.toString());
        for(String name:List.of("manifest.json","schema.json","index.sqlite","details.bin","build-report.json")){Path path=folder.resolve(name);if(!path.toRealPath().startsWith(folder))throw new IOException("Package payload outside immutable root");var attrs=Files.readAttributes(path,java.nio.file.attribute.BasicFileAttributes.class);result.append('|').append(name).append(':').append(attrs.fileKey()).append(':').append(attrs.size()).append(':').append(attrs.lastModifiedTime());}return result.toString();
    }
    private void verify(JsonNode resource)throws IOException {
        Path folder=packageDir(resource);JsonNode stored=mapper.readTree(folder.resolve("manifest.json").toFile());ObjectNode manifest=resource.deepCopy();for(String field:List.of("packageDigest","available","defaultSelected"))manifest.remove(field);
        if(!stored.equals(manifest)||!jsonDigest(stored).equals(resource.path("packageDigest").asText())||!Set.of("sdfa-resource-package/v1","svevi-local-package/v1").contains(stored.path("packageSchema").asText()))throw new IOException("Package manifest identity/schema mismatch");
        Set<String> required=Set.of("index.sqlite","details.bin","schema.json","build-report.json"),actual=new HashSet<>();stored.path("files").fieldNames().forEachRemaining(actual::add);if(!actual.equals(required))throw new IOException("Package payload file set mismatch");
        for(String name:required){JsonNode entry=stored.path("files").path(name);Path file=folder.resolve(name);if(!file.toRealPath().startsWith(folder)||Files.size(file)!=entry.path("bytes").asLong(-1)||!LocalInputParser.sha256(file).equals(entry.path("sha256").asText()))throw new IOException("Package payload checksum mismatch: "+name);}
        JsonNode schema=mapper.readTree(folder.resolve("schema.json").toFile());
        if(!jsonDigest(schema).equals(stored.path("schemaDigest").asText())||!jsonDigest(schema.path("contigs")).equals(stored.path("referenceContigsDigest").asText())||!stored.path("indexDigest").equals(stored.path("files").path("index.sqlite").path("sha256"))||!schema.path("id").equals(stored.path("id"))||!schema.path("assembly").equals(stored.path("assembly"))||!schema.path("model").equals(stored.path("recordModel")))throw new IOException("Package schema/index/assembly binding mismatch");
        if(!schema.path("contigs").isObject()||schema.path("contigs").isEmpty())throw new IOException("Reference contig dictionary required");
        for(JsonNode length:schema.path("contigs"))if(!length.isIntegralNumber()||length.asLong()<1||length.asLong()>Integer.MAX_VALUE)throw new IOException("Invalid reference contig length");
        for(var aliases=schema.path("aliases").fields();aliases.hasNext();){var alias=aliases.next();if(!schema.path("contigs").has(alias.getValue().asText())||schema.path("contigs").has(alias.getKey())&&!alias.getKey().equals(alias.getValue().asText()))throw new IOException("Ambiguous reference contig alias");}
        try(Connection db=readOnly(folder.resolve("index.sqlite"));Statement q=db.createStatement()){
            ObjectNode contigs=mapper.createObjectNode();try(ResultSet rows=q.executeQuery("SELECT name,length FROM contigs")){while(rows.next())contigs.put(rows.getString(1),rows.getLong(2));}if(!jsonDigest(contigs).equals(jsonDigest(schema.path("contigs"))))throw new IOException("Index contigs differ from locked schema");
            try(ResultSet rows=q.executeQuery("SELECT count(*) FROM records")){if(!rows.next()||rows.getLong(1)!=stored.path("recordCount").asLong(-1))throw new IOException("Package record count mismatch");}
        }catch(SQLException error){throw new IOException("Invalid package index binding",error);}
    }
    private Path packageDir(JsonNode resource)throws IOException {Path root=Path.of(repositoryRoot).toAbsolutePath().normalize().resolve("packages").toRealPath();Path folder=root.resolve(resource.path("packageDigest").asText()).toRealPath();if(!folder.startsWith(root))throw new IOException("Package outside repository");return folder;}
    private String jsonDigest(JsonNode node)throws IOException {try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(mapper.writeValueAsBytes(sorted(node))));}catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}}
    private JsonNode sorted(JsonNode node){if(node.isObject()){ObjectNode result=mapper.createObjectNode();TreeSet<String> names=new TreeSet<>();node.fieldNames().forEachRemaining(names::add);for(String name:names)result.set(name,sorted(node.get(name)));return result;}if(node.isArray()){ArrayNode result=mapper.createArrayNode();for(JsonNode item:node)result.add(sorted(item));return result;}return node;}
    private String engineDigest()throws IOException {try{MessageDigest digest=MessageDigest.getInstance("SHA-256");for(Class<?> type:engineClasses()){try(InputStream stream=type.getResourceAsStream("/"+type.getName().replace('.','/')+".class")){if(stream==null)throw new IOException("Engine bytecode unavailable");byte[] bytes=new byte[65536];int size;while((size=stream.read(bytes))!=-1)digest.update(bytes,0,size);}}return HexFormat.of().formatHex(digest.digest());}catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}}
    private ObjectNode runtimeArtifacts()throws IOException {ObjectNode artifacts=mapper.createObjectNode();for(Class<?> dependency:List.of(org.sqlite.JDBC.class,IntIntervalTree.class)){java.security.CodeSource source=dependency.getProtectionDomain().getCodeSource();artifacts.set(dependency.getName(),runtimeArtifactIdentity(dependency,source==null?null:source.getLocation()));}return artifacts;}
    static ObjectNode runtimeArtifactIdentity(Class<?> dependency,java.net.URL location)throws IOException {
        ObjectNode identity=new ObjectMapper().createObjectNode();
        try {MessageDigest digest=MessageDigest.getInstance("SHA-256");try(InputStream stream=dependency.getResourceAsStream("/"+dependency.getName().replace('.','/')+".class")){if(stream==null)throw new IOException("Runtime dependency bytecode unavailable");byte[] buffer=new byte[65536];int n;while((n=stream.read(buffer))!=-1)digest.update(buffer,0,n);}identity.put("loadedClassSha256",HexFormat.of().formatHex(digest.digest()));}catch(java.security.NoSuchAlgorithmException error){throw new AssertionError(error);}
        identity.put("digestScope","loaded_class_bytecode");
        // Spring Boot nested JAR URLs are not filesystem paths; retain explicit bytecode scope.
        if(location!=null&&location.getProtocol().equals("file")){try {Path file=Path.of(location.toURI());if(Files.isRegularFile(file)){identity.put("artifactSha256",LocalInputParser.sha256(file));identity.put("digestScope","artifact_and_loaded_class_bytecode");}}catch(java.net.URISyntaxException error){throw new IOException("Invalid runtime artifact file URL",error);}}
        return identity;
    }
    private static List<Class<?>> engineClasses(){List<Class<?>> result=new ArrayList<>();for(Class<?> type:List.of(LocalAnnotationService.class,LocalInputParser.class,LocalResourceRepository.class)){result.add(type);result.addAll(Arrays.asList(type.getDeclaredClasses()));}result.sort(Comparator.comparing(Class::getName));return result;}
    private static Map<String,Object> filters(Map<String,Object> parameters)throws IOException {Object supplied=parameters.get("known_sv_filters");if(supplied!=null&&!(supplied instanceof Map<?,?>))throw new IOException("Matching parameters must be a mapping");Map<?,?> raw=supplied instanceof Map<?,?> map?map:parameters;Map<String,Object> result=new LinkedHashMap<>();for(var item:raw.entrySet()){String key=String.valueOf(item.getKey());if(!BOUNDS.contains(key)){if(supplied instanceof Map<?,?>)throw new IOException("Unknown matching parameter: "+key);continue;}Object value=item.getValue();if(key.equals("require_type_match")){if(!(value instanceof Boolean))throw new IOException("Type-match must be boolean");}else if(!(value instanceof Number number)||!Double.isFinite(number.doubleValue())||number.doubleValue()<0||!key.equals("min_overlap_bp")&&number.doubleValue()>1)throw new IOException("Invalid matching bound: "+key);result.put(key,value);}return result;}
    private static double coverage(List<LocalInputParser.Event> events,JsonNode schema){List<LocalInputParser.Event> spans=new ArrayList<>(events);spans.sort(Comparator.comparing(LocalInputParser.Event::chrom).thenComparingInt(LocalInputParser.Event::start));long covered=0,left=0,right=-1;String chrom=null;for(var e:spans){if(!e.chrom().equals(chrom)||e.start()>right+1){covered+=Math.max(0,right-left+1);chrom=e.chrom();left=e.start();right=e.end();}else right=Math.max(right,e.end());}covered+=Math.max(0,right-left+1);long total=0;for(JsonNode length:schema.path("contigs"))total+=length.asLong();return (double)covered/Math.max(1,total);}
    private Connection readOnly(Path file)throws SQLException {org.sqlite.SQLiteConfig config=new org.sqlite.SQLiteConfig();config.setReadOnly(true);config.setCacheSize(-8192);return DriverManager.getConnection("jdbc:sqlite:"+file.toAbsolutePath(),config.toProperties());}
    private BufferedWriter gzip(Path file)throws IOException {return new BufferedWriter(new OutputStreamWriter(new GZIPOutputStream(Files.newOutputStream(file)),StandardCharsets.UTF_8));}
    private void write(Path file,JsonNode value)throws IOException {Files.writeString(file,mapper.writerWithDefaultPrettyPrinter().writeValueAsString(value),StandardCharsets.UTF_8);}
    private static String nullable(Object value){return value==null?"":value.toString();}
    private static void delete(Path path)throws IOException {if(Files.isDirectory(path)){try(var files=Files.walk(path)){for(Path file:files.sorted(Comparator.reverseOrder()).toList())Files.deleteIfExists(file);}}else Files.deleteIfExists(path);}
    private static final class Counts {long scanned,hits,retained,missingTypes,locusFeatures;final Set<String> seen=new HashSet<>(),variants=new HashSet<>(),retainedVariants=new HashSet<>(),genes=new TreeSet<>();final Map<String,Long> excluded=new TreeMap<>();}
}
