package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.databind.node.*;
import com.fasterxml.jackson.core.exc.StreamConstraintsException;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.sql.*;
import java.util.*;
import java.util.zip.GZIPInputStream;

/** Single writer for new web task indexes. The renderer only sees a closed, read-only staging database. */
final class TaskResultWriter {
    static final String STAGING = "results.v3.sqlite.building";
    static final String CONTRACT = "svevi-java-result-writer/v1";
    final ObjectMapper mapper;
    private final LocalResourceRepository repository;
    private final ReferenceRecordJson referenceJson;
    TaskResultWriter(ObjectMapper mapper) { this(mapper, null); }
    TaskResultWriter(ObjectMapper mapper, LocalResourceRepository repository) {
        this(mapper, repository, new ReferenceRecordJson(mapper, new SvlinkLimitsProperties()));
    }
    TaskResultWriter(ObjectMapper mapper, LocalResourceRepository repository, ReferenceRecordJson referenceJson) {
        this.mapper = mapper;
        this.repository = repository;
        this.referenceJson = referenceJson;
    }

    Path prepare(String taskId, Path input, Path dir, String assembly, Path resourceRoot,
                 Path catalog, String profile, boolean contextOnly) throws IOException {
        if (!Set.of("server", "portable").contains(profile)) throw new IOException("Unsupported report profile");
        Path target = dir.resolve(STAGING);
        if (Files.exists(target) || Files.exists(dir.resolve("results.sqlite")))
            throw new IOException("Task index already exists; preserve it and use a new task directory");
        boolean shared = Files.isRegularFile(dir.resolve("analysis.lock"));
        JsonNode lock = shared ? read(dir.resolve("analysis.lock")) : null;
        validateInputs(dir, input, lock, contextOnly);
        JsonNode runData = Files.isRegularFile(dir.resolve("resource-runs.json")) ? read(dir.resolve("resource-runs.json")) : mapper.createArrayNode();
        if (!contextOnly && !Files.isRegularFile(dir.resolve("resource-runs.json"))) throw new IOException("Missing resource execution states");
        JsonNode runs = runData.isArray() ? runData : runData.path("resources");
        if (!runs.isArray() || runs.isEmpty()) runs = runData.isArray() ? runData : runData.path("runs");
        if (!runs.isArray()) runs = mapper.createArrayNode();
        Map<String,JsonNode> runMap = new LinkedHashMap<>();
        for (JsonNode run : runs) {
            if (contextOnly && !run.path("status").asText().equals("NOT_SELECTED")) throw new IOException("Context-only cannot omit ordinary resources");
            runMap.put(run.hasNonNull("resourceId") ? run.path("resourceId").asText() : run.path("id").asText(), run);
        }
        ArrayNode resources = mapper.createArrayNode();
        JsonNode entries = contextOnly ? mapper.createArrayNode() : read(shared ? dir.resolve("local-resources.json") : catalog);
        int active = 0;
        for (JsonNode entry : entries) {
            JsonNode run = runMap.get(entry.path("id").asText());
            if (run == null || run.path("status").asText().equals("NOT_SELECTED")) continue;
            ObjectNode resource = entry.deepCopy(); resource.setAll((ObjectNode)run);
            resource.put("name", entry.path("label").asText()); resource.set("version", entry.path("release"));
            resource.put("path", shared ? "package:"+entry.path("packageDigest").asText() : resourceRoot.resolve(entry.path("path").asText()).toString());
            resources.add(resource);
            if (success(run)) active++;
        }
        if (active == 0 && !contextOnly) throw new IOException("No annotation resource completed successfully");
        validateResourceIdentities(resources, lock);
        Files.createFile(target); // Exclusive ownership: concurrent retries cannot write the same staging database.
        long started = System.nanoTime();
        try (Connection db = DriverManager.getConnection("jdbc:sqlite:"+target)) {
            schema(db); db.setAutoCommit(false);
            ObjectNode overview = importVariants(db, dir.resolve("input-variants.jsonl.gz"), taskId, assembly);
            ReferenceObjectWriter objects = new ReferenceObjectWriter(mapper, dir, referenceJson);
            for (JsonNode node : resources) {
                ObjectNode resource = (ObjectNode)node;
                long bytes = success(resource) ? importResource(db, dir, resource, shared, objects) : 0;
                resource.put("indexedDetailBytes", bytes);
                update(db,"INSERT INTO resources VALUES(?,?)",resource.path("id").asText(),json(resource)); db.commit();
            }
            validateRelations(db, resources, lock);
            ArrayNode genes = finishIndexes(db, overview, resources);
            metadata(db,"overview",overview); metadata(db,"resources",resources); metadata(db,"genes",genes);metadata(db,"resource-runs",runs);
            ObjectNode writer = mapper.createObjectNode().put("contract",CONTRACT).put("taskId",taskId)
                    .put("normalizedInputSha256",sha256(dir.resolve("input-variants.jsonl.gz"))).put("profile",profile)
                    .put("shared",shared).put("assembly",assembly).put("contextOnly",contextOnly)
                    .put("sourceInputSha256",sha256(input));
            if (lock != null) writer.set("analysisLock",lock);
            metadata(db,"resultWriter",writer); db.commit();
            if (shared && profile.equals("server")) {
                new CompactResultIndex(mapper).compact(db);
                db.setAutoCommit(true);execute(db,"VACUUM");db.setAutoCommit(false);
            }
            writer.put("prepareSeconds",Math.round((System.nanoTime()-started)/1e6)/1000.0);
            metadata(db,"resultWriter",writer);db.commit(); integrity(db);
            if(shared && profile.equals("server")) validateCompactIndex(db,resources);
        } catch (SQLException e) { throw new IOException("Java task result construction failed; staging index retained",e); }
        return target;
    }

    /** Import presentation metadata only after HTML succeeds, then atomically publish the closed index. */
    void publish(Path dir) throws IOException {
        Path staging=dir.resolve(STAGING), data=dir.resolve("export/data");
        if (!Files.isRegularFile(dir.resolve("export/index.html")) || Files.exists(dir.resolve("results.sqlite")))
            throw new IOException("Refusing to publish an unrendered or already published result");
        JsonNode overview=read(data.resolve("overview.json")), resources=read(data.resolve("resources.json")), manifest=read(data.resolve("manifest.json"));
        try (Connection db=DriverManager.getConnection("jdbc:sqlite:"+staging)) {
            db.setAutoCommit(false);
            JsonNode writer=meta(db,"resultWriter");
            if (!writer.path("contract").asText().equals(CONTRACT) || !sha256(dir.resolve("input-variants.jsonl.gz")).equals(writer.path("normalizedInputSha256").asText()))
                throw new IOException("Prepared input or writer contract changed");
            for (String name:List.of("overview","resources","genes","resource-runs"))
                if (!meta(db,name).equals(read(data.resolve(name+".json")))) throw new IOException("Renderer changed core metadata: "+name);
            if (!manifest.path("taskId").equals(writer.path("taskId")) || !manifest.path("normalizedInputSha256").equals(writer.path("normalizedInputSha256"))
                || !manifest.path("reportProfile").equals(writer.path("profile")) || !manifest.path("resultWriter").equals(writer)) throw new IOException("Renderer manifest differs from prepared index");
            if (writer.path("shared").asBoolean() && !manifest.path("analysisLock").equals(writer.path("analysisLock"))) throw new IOException("Rendered resource lock differs");
            validateRelations(db,resources,writer.get("analysisLock")); integrity(db);
            if(writer.path("shared").asBoolean() && writer.path("profile").asText().equals("server"))validateCompactIndex(db,resources);
            ObjectNode counts=mapper.createObjectNode().put("variantCount",count(db,"SELECT count(*) FROM variants"))
                    .put("referenceRecordCount",count(db,"SELECT count(*) FROM reference_records"))
                    .put("candidateAnnotationHitCount",count(db,"SELECT count(*) FROM hits"))
                    .put("annotationHitCount",count(db,"SELECT count(*) FROM hits WHERE retained=1"));
            for (String name:List.of("variantCount","candidateAnnotationHitCount","annotationHitCount"))
                if (counts.path(name).asLong()!=overview.path(name).asLong()) throw new IOException("Published count differs: "+name);
            for(var keys=counts.fieldNames();keys.hasNext();){String key=keys.next();if(!manifest.path("publishedIndexCounts").has(key)||counts.path(key).asLong()!=manifest.path("publishedIndexCounts").path(key).asLong())throw new IOException("Rendered index counts differ from Java index: "+key);}
            for (String name:List.of("overview","resources","genes","resource-runs","figures")) metadata(db,name,read(data.resolve(name+".json")));
            metadata(db,"manifest",manifest);db.commit();execute(db,"PRAGMA optimize");
        } catch (SQLException e) { throw new IOException("Result publication validation failed",e); }
        Files.move(staging,dir.resolve("results.sqlite"),StandardCopyOption.ATOMIC_MOVE);
    }

    void validateInputs(Path dir, Path input, JsonNode lock, boolean contextOnly) throws IOException {
        if (!Files.isRegularFile(dir.resolve("input-variants.jsonl.gz"))) throw new IOException("Java normalized input is required");
        if (contextOnly) {
            JsonNode ctx=read(dir.resolve("dbnsfp.json"));
            if (lock!=null || !ctx.path("status").asText().equals("READY") || !ctx.path("generation").asText().matches("[a-f0-9]{64}")) throw new IOException("Invalid reference-context-only generation");
        }
        if (lock==null) return;
        if (lock.path("resultSchemaVersion").asInt()!=4 || lock.path("renderSchemaVersion").asInt()!=2) throw new IOException("Unsupported Java result/render contract");
        if (!sha256(dir.resolve("input-variants.jsonl.gz")).equals(lock.path("normalizedInputSha256").asText()) || !sha256(input).equals(lock.path("inputSha256").asText())) throw new IOException("Input checksum differs from analysis lock");
        if (!read(dir.resolve("engine-manifest.json")).path("analysisLock").equals(lock)) throw new IOException("Engine manifest differs from analysis lock");
    }

    private void validateResourceIdentities(ArrayNode resources, JsonNode lock) throws IOException {
        if (lock==null) return;
        Map<String,JsonNode> identities=new HashMap<>();for(JsonNode r:lock.path("resources"))identities.put(r.path("id").asText(),r);
        if (resources.size()!=identities.size()) throw new IOException("Resource selection differs from lock");
        for(JsonNode r:resources) {
            JsonNode pinned=identities.remove(r.path("id").asText());if(pinned==null)throw new IOException("Unpinned resource");
            for(String key:List.of("packageDigest","dataDigest","schemaDigest","indexDigest"))if(!r.path(key).equals(pinned.path(key)))throw new IOException("Resource version differs: "+key);
        }
    }

    private void schema(Connection db) throws SQLException {
        execute(db,"PRAGMA journal_mode=DELETE","PRAGMA cache_size=-65536","PRAGMA temp_store=FILE",
            "CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,row INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL,carrier_count INTEGER,json TEXT)",
            "CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT)",
            "CREATE TABLE hits(variant_key TEXT,record_key TEXT,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,metric_status TEXT,type_match INTEGER,retained INTEGER,filter_reasons TEXT)",
            "CREATE TABLE variant_genes(variant_key TEXT,gene_id TEXT,resource TEXT,PRIMARY KEY(variant_key,gene_id,resource))",
            "CREATE TABLE variant_gene_evidence(variant_key TEXT,evidence TEXT,PRIMARY KEY(variant_key,evidence))",
            "CREATE TEMP TABLE record_gene_evidence(record_key TEXT,evidence TEXT,PRIMARY KEY(record_key,evidence))",
            "CREATE TABLE genes(gene_id TEXT PRIMARY KEY,json TEXT)","CREATE TABLE resources(resource_id TEXT PRIMARY KEY,json TEXT)","CREATE TABLE metadata(key TEXT PRIMARY KEY,json TEXT)");
    }

    private ObjectNode importVariants(Connection db, Path input, String task, String assembly) throws IOException,SQLException {
        ObjectNode overview=mapper.createObjectNode().put("taskId",task).put("genomeBuild",assembly).put("sampleCount",0).put("datasetType","ANNOTATED_SV");overview.putArray("samples");
        ObjectNode types=overview.putObject("svTypeCounts"),chroms=overview.putObject("chromosomeCounts"),lengths=overview.putObject("lengthBins"),filters=overview.putObject("filterCounts"),bins=overview.putObject("alleleFrequencyBins"),statuses=overview.putObject("alleleFrequencyStatusCounts");
        ObjectNode qualities=overview.putObject("qualityCounts");
        long n=0,totalLength=0;
        try(var stream=textOpen(input);var insert=db.prepareStatement("INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)")) {
            for(String line;(line=stream.readLine())!=null;) {
                checkInterrupted();JsonNode v=mapper.readTree(line);n++;
                for(String key:List.of("variantKey","ordinal","assembly","id","chrom","start","end","type","length","subEvents"))if(!v.has(key))throw new IOException("Incomplete normalized variant: "+key);
                if(v.path("ordinal").asLong()!=n || !v.path("assembly").asText().equals(assembly) || !v.path("subEvents").isArray() || v.path("subEvents").isEmpty() || v.hasNonNull("format") || v.hasNonNull("genotypes"))throw new IOException("Invalid normalized input contract");
                ObjectNode freq=ReferenceObjectWriter.frequency(mapper,v.get("af"),"Saved input INFO/AF; not inferred from genotypes",0);
                Double af=freq.hasNonNull("value")?freq.path("value").asDouble():null;
                bind(insert,v.path("variantKey").asText(),n,v.path("row").asLong(n),v.path("id").asText(),v.path("chrom").asText(),v.path("start").asLong(),v.path("end").asLong(),v.path("type").asText(),v.path("length").asLong(),af,null,line);insert.addBatch();
                if(n%1000==0){insert.executeBatch();db.commit();}
                increment(types,v.path("type").asText());increment(chroms,v.path("chrom").asText());long length=v.path("length").asLong();totalLength+=length;
                increment(lengths,length<50?"<50 bp":length<1000?"50-999 bp":length<10000?"1-9.9 kb":length<100000?"10-99.9 kb":length<1000000?"100-999.9 kb":">=1 Mb");
                increment(filters,com.fudan.sdfa.result.FilterStatus.label(v.path("filter").asText(null)));String status=freq.path("status").asText();increment(statuses,status);
                String quality=v.path("quality").asText("");increment(qualities,quality.isBlank()||quality.equals(".")?"MISSING":"PRESENT");
                increment(bins,status.equals("missing")?"Missing":af==null?"Invalid/unavailable":af<.01?"<1%":af<.05?"1-5%":af<.5?"5-50%":">=50%");
            }
            insert.executeBatch();db.commit();
        }
        if(n==0)throw new IOException("Normalized input contains no SV records");
        overview.put("variantCount",n).put("totalLength",totalLength).put("meanLength",java.math.BigDecimal.valueOf(totalLength).divide(java.math.BigDecimal.valueOf(n),2,java.math.RoundingMode.HALF_EVEN).doubleValue()).put("passCount",filters.path("PASS").asLong());overview.putObject("carrierBins").put("Not calculable",n);
        long pass=0,failed=0,unassessed=0;
        for(var entries=filters.fields();entries.hasNext();) {
            var entry=entries.next();long count=entry.getValue().asLong();
            if(com.fudan.sdfa.result.FilterStatus.passed(entry.getKey()))pass+=count;
            else if(com.fudan.sdfa.result.FilterStatus.unassessed(entry.getKey()))unassessed+=count;
            else failed+=count;
        }
        overview.put("passCount",pass).put("filteredCount",failed).put("unassessedFilterCount",unassessed);
        return overview;
    }

    private long importResource(Connection db, Path dir, ObjectNode resource, boolean shared, ReferenceObjectWriter objects) throws IOException,SQLException {
        String rid=resource.path("id").asText();if(!rid.matches("[A-Za-z0-9_-][A-Za-z0-9_.-]*"))throw new IOException("Invalid resource id");
        Path raw=dir.resolve("raw").resolve(rid);execute(db,"CREATE TEMP TABLE IF NOT EXISTS candidate_keys(key TEXT PRIMARY KEY)","DELETE FROM candidate_keys");
        try(var candidate=db.prepareStatement("INSERT OR IGNORE INTO candidate_keys VALUES(?)")) {
            final int[] batch={0};
            readHits(raw.resolve("hits.tsv.gz"),hit->{bind(candidate,hit.get("record_key"));candidate.addBatch();if(++batch[0]%1000==0)candidate.executeBatch();});
            candidate.executeBatch();
        }
        TreeSet<String> attributes=new TreeSet<>();long bytes=0;
        List<String> evidence = !shared || repository != null && repository.enabled() ? GeneEvidence.sources(resource) : List.of();
        try(var details=shared && !evidence.isEmpty() ? repository.annotationDetailSession() : null;
            var stream=textOpen(raw.resolve("records.jsonl.gz"));var parser=referenceJson.reader.getFactory().createParser(stream);var candidate=db.prepareStatement("DELETE FROM candidate_keys WHERE key=?");var insert=db.prepareStatement("INSERT OR IGNORE INTO reference_records VALUES(?,?,?,?,?)");
            var evidenceInsert=db.prepareStatement("INSERT OR IGNORE INTO record_gene_evidence VALUES(?,?)")) {
            int batch=0;
            int previousLine = 0;
            while (true) {
                JsonToken token;
                int line;
                try {
                    token = parser.nextToken();
                    line = parser.getCurrentLocation().getLineNr();
                } catch (StreamConstraintsException e) {
                    throw new IOException("Reference JSON constraint exceeded for resource " + rid
                            + " at records.jsonl.gz line " + parser.getCurrentLocation().getLineNr(), e);
                }
                if (token == null) break;
                checkInterrupted();
                if (previousLine != 0 && line != previousLine + 1)
                    throw new IOException("Expected one reference JSON object per line for resource " + rid
                            + " at records.jsonl.gz line " + line);
                if (token != JsonToken.START_OBJECT)
                    throw new IOException("Expected a reference JSON object for resource " + rid
                            + " at records.jsonl.gz line " + line);
                ObjectNode record;
                try {
                    JsonNode parsed = referenceJson.reader.readTree(parser);
                    if (parsed == null || !parsed.isObject())
                        throw new IOException("Expected a reference JSON object for resource " + rid
                                + " at records.jsonl.gz line " + line);
                    if (parser.getCurrentLocation().getLineNr() != line)
                        throw new IOException("Expected one reference JSON object per line for resource " + rid
                                + " at records.jsonl.gz line " + line);
                    record = (ObjectNode) parsed;
                } catch (StreamConstraintsException e) {
                    throw new IOException("Reference JSON constraint exceeded for resource " + rid
                            + " at records.jsonl.gz line " + line, e);
                } catch (IOException e) {
                    if (e.getMessage() != null && e.getMessage().contains("records.jsonl.gz line ")) throw e;
                    throw new IOException("Invalid reference JSON for resource " + rid
                            + " at records.jsonl.gz line " + line, e);
                }
                previousLine = line;
                String key=record.path("recordKey").asText();
                bind(candidate,key);if(candidate.executeUpdate()==0)continue;
                if(!record.path("resourceId").asText().equals(rid))throw new IOException("Reference resource differs from run");
                ObjectNode compact;
                if(shared){ObjectNode expected=mapper.createObjectNode().put("packageDigest",resource.path("packageDigest").asText()).put("recordKey",key);
                    if(!expected.equals(record.get("sharedRef")) || record.has("objectRef"))throw new IOException("Invalid shared reference contract");record.set("resource",resource.get("label"));compact=record;
                }else{objects.normalize(record);attributes.addAll(objects.attributes(record));compact=objects.put(record);bytes+=compact.path("objectRef").path("size").asLong();}
                if (!evidence.isEmpty()) {
                    JsonNode detail = details == null ? record : details.detail(resource.path("packageDigest").asText(), key);
                    for (String kind : evidence) {
                        if (kind.equals(GeneEvidence.OPEN_TARGETS)) {
                            String target = GeneEvidence.resolveTarget(detail);
                            if ("ambiguous".equals(target)) {
                                compact.put("openTargetsGeneIdStatus", "ambiguous");
                                continue;
                            }
                            if (target == null) continue;
                            compact.put("openTargetsGeneId", target);
                        } else if (!GeneEvidence.matches(kind, detail)) {
                            continue;
                        }
                        bind(evidenceInsert, key, kind);
                        evidenceInsert.addBatch();
                    }
                }
                bind(insert,key,rid,record.path("resource").asText(),record.path("recordId").asText(),json(compact));insert.addBatch();if(++batch%1000==0)insert.executeBatch();
                if(batch%1000==0)evidenceInsert.executeBatch();
            }
            insert.executeBatch();
            evidenceInsert.executeBatch();
        }
        resource.set("geneEvidenceIndexed", mapper.valueToTree(evidence));
        if(count(db,"SELECT count(*) FROM candidate_keys")!=0)throw new IOException("Candidate references missing from resource output");
        if(!shared){attributes.remove("attributes");resource.set("exportAttributes",mapper.valueToTree(attributes));}
        try(var insert=db.prepareStatement("INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)")) {
            final int[] batch={0};
            readHits(raw.resolve("hits.tsv.gz"),hit->{bind(insert,hit.get("variant_key"),hit.get("record_key"),hit.getOrDefault("sub_event","0"),number(hit.get("overlap_bp"),true),number(hit.get("input_fraction"),false),number(hit.get("reference_fraction"),false),number(hit.get("reciprocal_overlap"),false),hit.getOrDefault("metric_status","not_evaluated"),bool(hit.get("type_match"),null),bool(hit.get("retained"),1),hit.getOrDefault("filter_reasons",""));insert.addBatch();if(++batch[0]%1000==0)insert.executeBatch();});
            insert.executeBatch();
        }
        db.commit();return bytes;
    }

    private ArrayNode finishIndexes(Connection db, ObjectNode overview, ArrayNode resources) throws SQLException,IOException {
        execute(db,"CREATE INDEX hits_variant ON hits(variant_key,retained)","CREATE INDEX hits_record ON hits(record_key,retained)","CREATE INDEX records_resource ON reference_records(resource_id,record_id)","CREATE INDEX records_label ON reference_records(resource,record_id)","CREATE INDEX variants_type_length ON variants(type,length)","CREATE INDEX variants_chrom_start ON variants(chrom,start)","CREATE INDEX variants_id ON variants(id)","CREATE TEMP TABLE record_genes(record_key TEXT,gene_id TEXT,resource TEXT)");
        Set<String> available = new TreeSet<>();
        for (JsonNode resource : resources) {
            for (JsonNode kind : resource.path("geneEvidenceIndexed")) available.add(kind.asText());
        }
        overview.set(GeneEvidence.AVAILABILITY, mapper.valueToTree(available));
        if (available.contains(GeneEvidence.OPEN_TARGETS)) overview.set(GeneEvidence.SNAPSHOT, GeneEvidence.snapshot());
        LinkedHashMap<String,ObjectNode> genes=new LinkedHashMap<>();
        for(JsonNode resource:resources)if(resource.path("category").asText().equals("gene")) {
            try(var stmt=db.prepareStatement("SELECT json FROM reference_records WHERE resource_id=?")) {
                stmt.setString(1,resource.path("id").asText());try(var rows=stmt.executeQuery()) {
                    while(rows.next()) {JsonNode r=mapper.readTree(rows.getString(1));String[] pair=ReferenceObjectWriter.gene(r);if(pair==null)continue;
                        ObjectNode gene=genes.computeIfAbsent(pair[0],key->{ObjectNode g=mapper.createObjectNode().put("id",key).put("symbol",pair[1]).put("variantCount",0);for(String field:List.of("variants","evidence","features","resources"))g.putArray(field);return g;});
                        if(gene.path("symbol").asText().equals(pair[0]))gene.put("symbol",pair[1]);
                        GeneEvidence.mergeTarget(gene, r);
                        ArrayNode source=(ArrayNode)gene.get("resources");boolean present=false;for(JsonNode value:source)if(value.equals(r.get("resource")))present=true;if(!present)source.add(r.get("resource"));
                        update(db,"INSERT INTO record_genes VALUES(?,?,?)",r.path("recordKey").asText(),pair[0],r.path("resource").asText());
                    }
                }
            }
        }
        execute(db,"CREATE INDEX record_genes_key ON record_genes(record_key)","INSERT OR IGNORE INTO variant_genes SELECT h.variant_key,g.gene_id,g.resource FROM hits h JOIN record_genes g ON g.record_key=h.record_key WHERE h.retained=1","CREATE INDEX gene_variants ON variant_genes(gene_id,variant_key)");
        try(var stmt=db.createStatement();var rows=stmt.executeQuery("SELECT DISTINCT gene_id,variant_key FROM variant_genes ORDER BY gene_id,variant_key")){while(rows.next())((ArrayNode)genes.get(rows.getString(1)).get("variants")).add(rows.getString(2));}
        for(var entry:genes.entrySet()){entry.getValue().put("variantCount",entry.getValue().path("variants").size());update(db,"INSERT INTO genes VALUES(?,?)",entry.getKey(),json(entry.getValue()));}
        execute(db, """
            INSERT OR IGNORE INTO variant_gene_evidence
            SELECT h.variant_key, e.evidence FROM record_gene_evidence e
            JOIN hits h ON h.record_key=e.record_key
            WHERE h.retained=1 AND (e.evidence<>'open_targets_disease' OR EXISTS (
                SELECT 1 FROM record_genes rg JOIN genes g ON g.gene_id=rg.gene_id
                WHERE rg.record_key=e.record_key AND json_extract(g.json,'$.openTargetsGeneId') IS NOT NULL
            ))
            """);
        overview.put("geneCount",genes.size()).put("annotationHitCount",count(db,"SELECT count(*) FROM hits WHERE retained=1")).put("candidateAnnotationHitCount",count(db,"SELECT count(*) FROM hits")).put("annotatedVariantCount",count(db,"SELECT count(DISTINCT variant_key) FROM hits WHERE retained=1"));
        ArrayNode coverage=overview.putArray("resourceCoverage"),labels=overview.putArray("annotationResources");ObjectNode matrix=overview.putObject("resourceVariantTypeCounts"),rawMatrix=overview.putObject("resourceTypeCounts");List<String> known=new ArrayList<>();
        for(JsonNode resource:resources){String name=resource.path("label").asText(),rid=resource.path("id").asText();
            long[] counts=counts(db,"SELECT count(*),count(DISTINCT h.record_key),count(DISTINCT h.variant_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.retained=1 AND r.resource_id=?",rid);
            coverage.addObject().put("resource",name).put("resourceId",rid).put("hitCount",counts[0]).put("uniqueRecordCount",counts[1]).put("overlappingVariantCount",counts[2]);labels.add(name);
            matrix.set(name,typeCounts(db,rid,true));rawMatrix.set(name,typeCounts(db,rid,false));if(resource.path("category").asText().equals("known_sv"))known.add(name);
        }
        String marks=known.isEmpty()?"NULL":String.join(",",Collections.nCopies(known.size(),"?"));long[] k=counts(db,"SELECT count(*),count(DISTINCT h.record_key),count(DISTINCT h.variant_key) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.retained=1 AND r.resource IN ("+marks+")",known.toArray());
        overview.put("knownSvCount",k[1]).put("knownSvUniqueRecordCount",k[1]).put("knownSvHitCount",k[0]).put("knownSvOverlappingVariantCount",k[2]);
        overview.putObject("countDefinitions").put("annotationHitCount","Retained input sub-event / reference record relations").put("annotatedVariantCount","Distinct input records with retained annotation").put("resourceVariantTypeCounts","Distinct input records per resource and input SV type").put("knownSvCount","Distinct resource records, not input SVs; sources are not independent confirmations");
        db.commit();return mapper.valueToTree(genes.values());
    }

    private ObjectNode typeCounts(Connection db,String rid,boolean distinct) throws SQLException {
        ObjectNode result=mapper.createObjectNode();try(var stmt=db.prepareStatement("SELECT v.type,count("+(distinct?"DISTINCT h.variant_key":"*")+") FROM hits h JOIN reference_records r ON r.record_key=h.record_key JOIN variants v ON v.variant_key=h.variant_key WHERE h.retained=1 AND r.resource_id=? GROUP BY v.type")){stmt.setString(1,rid);try(var rows=stmt.executeQuery()){while(rows.next())result.put(rows.getString(1),rows.getLong(2));}}return result;
    }
    private void validateRelations(Connection db,JsonNode resources,JsonNode lock) throws SQLException,IOException {
        // Check closure before any join-based compaction can hide a broken relationship.
        if(count(db,"SELECT count(*) FROM hits h LEFT JOIN variants v ON v.variant_key=h.variant_key LEFT JOIN reference_records r ON r.record_key=h.record_key WHERE v.variant_key IS NULL OR r.record_key IS NULL OR NOT EXISTS(SELECT 1 FROM json_each(v.json,'$.subEvents') s WHERE CAST(json_extract(s.value,'$.subEvent') AS TEXT)=h.sub_event)")!=0)throw new IOException("Result relation/sub-event closure violation");
        if(lock!=null && count(db,"SELECT count(*) FROM variants")!=lock.path("inputRecordCount").asLong())throw new IOException("Normalized input count differs from lock");
        for(JsonNode r:resources) {
            long[] actual=counts(db,"SELECT count(*),coalesce(sum(h.retained),0),count(DISTINCT h.record_key),count(DISTINCT h.variant_key),count(DISTINCT CASE WHEN h.retained=1 THEN h.variant_key END) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE r.resource_id=?",r.path("id").asText());
            if(!success(r)) {
                if(actual[0]!=0)throw new IOException("Failed resource has published relations");
                continue; // Failed runs may have diagnostic counters from an incomplete scan, never publish those rows.
            }
            int i=0;
            for(String key:List.of("rawHitCount","retainedHitCount","matchedRecordCount","overlappingVariantCount","retainedVariantCount")) {
                if(r.has(key) && r.path(key).asLong()!=actual[i])throw new IOException("Declared resource counter differs: "+r.path("id").asText()+"/"+key);
                i++;
            }
        }
    }

    private void validateCompactIndex(Connection db,JsonNode resources) throws SQLException,IOException {
        if(!meta(db,"indexSchema").asText().equals(CompactResultIndex.SCHEMA))throw new IOException("Unexpected compact index schema");
        if(count(db,"SELECT count(*) FROM _resource_slots")!=resources.size())throw new IOException("Compact resource slots differ from selected resources");
        for(JsonNode resource:resources)try(var stmt=db.prepareStatement("SELECT digest FROM _resource_slots WHERE resource_id=?")) {
            stmt.setString(1,resource.path("id").asText());try(var rows=stmt.executeQuery()) {
                if(!rows.next() || !resource.path("packageDigest").asText().equals(rows.getString(1)))throw new IOException("Compact package version differs from pinned resource");
            }
        }
    }

    static boolean success(JsonNode run){return Set.of("SUCCEEDED","SUCCEEDED_ZERO_HITS").contains(run.path("status").asText());}
    JsonNode read(Path path) throws IOException {return mapper.readTree(path.toFile());}
    String json(JsonNode node) throws IOException {return mapper.writeValueAsString(node);}
    void metadata(Connection db,String key,JsonNode node) throws SQLException,IOException {update(db,"INSERT OR REPLACE INTO metadata VALUES(?,?)",key,json(node));}
    JsonNode meta(Connection db,String key) throws SQLException,IOException {try(var stmt=db.prepareStatement("SELECT json FROM metadata WHERE key=?")){stmt.setString(1,key);try(var rows=stmt.executeQuery()){if(!rows.next())throw new IOException("Missing metadata: "+key);return mapper.readTree(rows.getString(1));}}}
    static void increment(ObjectNode node,String key){node.put(key,node.path(key).asLong()+1);}
    static void execute(Connection db,String...sql) throws SQLException {try(var s=db.createStatement()){for(String text:sql)s.execute(text);}}
    static void bind(PreparedStatement stmt,Object...values) throws SQLException {for(int i=0;i<values.length;i++)stmt.setObject(i+1,values[i]);}
    static int update(Connection db,String sql,Object...values) throws SQLException {try(var stmt=db.prepareStatement(sql)){bind(stmt,values);return stmt.executeUpdate();}}
    static long count(Connection db,String sql) throws SQLException {return counts(db,sql)[0];}
    static long[] counts(Connection db,String sql,Object...values) throws SQLException {try(var stmt=db.prepareStatement(sql)){bind(stmt,values);try(var rows=stmt.executeQuery()){rows.next();long[] result=new long[rows.getMetaData().getColumnCount()];for(int i=0;i<result.length;i++)result[i]=rows.getLong(i+1);return result;}}}
    static void integrity(Connection db) throws SQLException,IOException {try(var stmt=db.createStatement();var rows=stmt.executeQuery("PRAGMA integrity_check")){if(!rows.next()||!rows.getString(1).equals("ok"))throw new IOException("SQLite integrity check failed");}}
    static BufferedReader textOpen(Path path) throws IOException {InputStream in=Files.newInputStream(path);try{return new BufferedReader(new InputStreamReader(path.toString().endsWith(".gz")?new GZIPInputStream(in):in,StandardCharsets.UTF_8),65536);}catch(IOException e){in.close();throw e;}}
    static String sha256(Path path) throws IOException {try{MessageDigest d=MessageDigest.getInstance("SHA-256");try(var in=Files.newInputStream(path)){byte[] block=new byte[1024*1024];for(int n;(n=in.read(block))!=-1;)d.update(block,0,n);}return HexFormat.of().formatHex(d.digest());}catch(NoSuchAlgorithmException e){throw new AssertionError(e);}}
    static void checkInterrupted() throws IOException {if(Thread.currentThread().isInterrupted())throw new IOException("Result construction interrupted");}
    static boolean missing(String value){return value==null||Set.of("",".","null","NA").contains(value);}
    static Number number(String value,boolean integer) throws IOException {if(missing(value))return null;try{if(integer)return Long.parseLong(value);double n=Double.parseDouble(value);if(!Double.isFinite(n))throw new NumberFormatException();return n;}catch(NumberFormatException e){throw new IOException("Invalid hit metric",e);}}
    static Integer bool(String value,Integer fallback){if(missing(value))return fallback;return Set.of("1","true","yes","y").contains(value.strip().toLowerCase(Locale.ROOT))?1:0;}
    @FunctionalInterface interface HitConsumer {void accept(Map<String,String> hit) throws SQLException,IOException;}
    static void readHits(Path path,HitConsumer consumer) throws IOException,SQLException {
        readTsv(path,row->{
            if(!row.containsKey("variant_key")||!row.containsKey("record_key"))throw new IOException("Incomplete hit row");
            consumer.accept(row);
        });
    }
    static void readTsv(Path path,HitConsumer consumer) throws IOException,SQLException {
        try(var in=textOpen(path)) {
            String header=in.readLine();if(header==null)throw new IOException("Missing TSV header");
            String[] names=header.split("\t",-1);
            if(new HashSet<>(Arrays.asList(names)).size()!=names.length)throw new IOException("Duplicate TSV header");
            for(String line;(line=in.readLine())!=null;) {
                checkInterrupted();String[] values=line.split("\t",-1);
                if(values.length!=names.length)throw new IOException("Incomplete TSV row");
                Map<String,String> row=new HashMap<>();for(int i=0;i<names.length;i++)row.put(names[i],values[i]);
                consumer.accept(row);
            }
        }
    }
}
