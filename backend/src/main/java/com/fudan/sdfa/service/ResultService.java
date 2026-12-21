package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import com.fudan.sdfa.exception.SdfaException;
import com.fudan.sdfa.util.ProcessBenchmark;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.HashSet;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.BufferedReader;
import java.io.FilterInputStream;
import java.util.zip.GZIPInputStream;
import java.sql.DriverManager;
import java.sql.SQLException;

@Service
public class ResultService {
    private static final org.slf4j.Logger log = org.slf4j.LoggerFactory.getLogger(ResultService.class);

    private final ObjectMapper objectMapper;
    private final ReferenceRecordJson referenceJson;
    private final FileService fileService;

    @Value("${sdfa.report-python:python3}")
    private String pythonCommand;

    @Value("${sdfa.report-script:../tools/result_export/build_report.py}")
    private String reportScript;

    @Value("${sdfa.report-profile:portable}")
    private String reportProfile = "portable";

    @Value("${sdfa.gencode-gtf:}")
    private String gencodeGtf;

    @Value("${sdfa.refseq-gtf:}")
    private String refseqGtf;

    @Value("${sdfa.resource-root:}")
    private String resourceRoot;
    @Value("${sdfa.task-timeout-sec:3600}") private long timeoutSeconds=3600;
    @Value("${sdfa.max-page-size:100}") private int maxPageSize=100;
    @Value("${sdfa.max-decompressed-bytes:2147483648}") private long maxDecompressedBytes=2147483648L;

    private final AnnotationResourceService annotationResources;
    private final SqliteResultReader sqlite;
    @org.springframework.beans.factory.annotation.Autowired private SharedGeneLocusStore sharedGeneLocus;
    @org.springframework.beans.factory.annotation.Autowired private LocalResourceRepository localRepository;
    @org.springframework.beans.factory.annotation.Autowired private ProcessBenchmark benchmark = ProcessBenchmark.DISABLED;
    @Value("${svlink.gene-locus-root:}") private String geneLocusRoot="";

    public ResultService(ObjectMapper objectMapper, FileService fileService,
                         AnnotationResourceService annotationResources, SqliteResultReader sqlite) {
        this(objectMapper, fileService, annotationResources, sqlite,
                new ReferenceRecordJson(objectMapper, new SvlinkLimitsProperties()));
    }

    @org.springframework.beans.factory.annotation.Autowired
    ResultService(ObjectMapper objectMapper, FileService fileService,
                  AnnotationResourceService annotationResources, SqliteResultReader sqlite, ReferenceRecordJson referenceJson) {
        this.objectMapper = objectMapper;
        this.referenceJson = referenceJson;
        this.fileService = fileService;
        this.annotationResources = annotationResources;
        this.sqlite = sqlite;
    }

    public void generateReport(String taskId, Path vcf, Path annotation, Path resultDirectory) throws IOException {
        generateReport(taskId, vcf, annotation, resultDirectory, null);
    }

    public void generateReport(String taskId, Path vcf, Path annotation, Path resultDirectory, Map<String, Object> parameters) throws IOException {
        if(Files.isRegularFile(resultDirectory.resolve("analysis.lock"))&&Files.isRegularFile(resultDirectory.resolve("results.sqlite"))&&Files.isRegularFile(resultDirectory.resolve("export/index.html"))){cleanupSharedRawIntermediates(resultDirectory);return;}
        if (vcf == null || !Files.isRegularFile(vcf)) return;
        Object selectedResources=parameters==null?null:parameters.get("annotation_resources");
        boolean contextOnly=selectedResources instanceof List<?> selected && !selected.isEmpty() && selected.stream().allMatch("dbnsfp"::equals);
        if(contextOnly) {
            Path context=resultDirectory.resolve("dbnsfp.json");
            if(!Files.isRegularFile(context)||!objectMapper.readTree(context.toFile()).path("status").asText().equals("READY"))
                throw new SdfaException("Reference-context-only report requires READY dbNSFP summary");
        }
        if (contextOnly || Files.isRegularFile(resultDirectory.resolve("resource-runs.json"))) {
            TaskResultWriter writer = new TaskResultWriter(objectMapper, localRepository, referenceJson);
            Path prepared = writer.prepare(taskId, vcf, resultDirectory,
                    String.valueOf(parameters == null ? "GRCh38" : parameters.getOrDefault("assembly", "GRCh38")),
                    contextOnly ? resultDirectory.toAbsolutePath() : annotationResources.resourceRoot(),
                    contextOnly ? resultDirectory.resolve("unused-context-catalog.json") : annotationResources.catalogPath(),
                    reportProfile, contextOnly);
            List<String> command = new ArrayList<>(List.of(resolvePythonCommand(),
                    "-m", "svlink_report_export.build_full_report",
                    "--task-id", taskId, "--vcf", vcf.toAbsolutePath().normalize().toString(),
                    "--annotation-dir", resultDirectory.toAbsolutePath().normalize().toString(),
                    "--output", resultDirectory.resolve("export").toAbsolutePath().normalize().toString(),
                    "--assembly", String.valueOf(parameters == null ? "GRCh38" : parameters.getOrDefault("assembly", "GRCh38")),
                    "--resource-root", (contextOnly?resultDirectory.toAbsolutePath():annotationResources.resourceRoot()).toString(),
                    "--catalog", (contextOnly?resultDirectory.resolve("unused-context-catalog.json").toAbsolutePath():annotationResources.catalogPath()).toString(),
                    "--prepared-index", prepared.toAbsolutePath().normalize().toString()));
            if(contextOnly)command.add("--reference-context-only");
            if (!List.of("server", "portable").contains(reportProfile)) throw new SdfaException("Unsupported report profile");
            command.add("--profile");command.add(reportProfile);
            addFileParameter(command,gencodeGtf,"--gencode-gtf");
            addFileParameter(command,refseqGtf,"--refseq-gtf");
            runReportProcess(command, resultDirectory, "Full annotation report generation failed", "report_build");
            if (!Files.isRegularFile(resultDirectory.resolve("export/index.html"))
                    || !Files.isRegularFile(prepared))
                throw new SdfaException("Full annotation report did not render the prepared Java index");
            Path truncation=resultDirectory.resolve("input-truncation.json");
            if(Files.isRegularFile(truncation)) {
                Path manifest=resultDirectory.resolve("export/data/manifest.json");
                JsonNode current=objectMapper.readTree(manifest.toFile());
                com.fasterxml.jackson.databind.node.ObjectNode updated=current.deepCopy();
                updated.set("inputTruncation",objectMapper.readTree(truncation.toFile()));
                Files.writeString(manifest,objectMapper.writerWithDefaultPrettyPrinter().writeValueAsString(updated),StandardCharsets.UTF_8);
                runReportProcess(List.of(resolvePythonCommand(),resolveScript().getParent().resolve("refresh_report_assets.py").toString(),resultDirectory.resolve("export").toString()),
                        resultDirectory,"Report HTML refresh failed", "report_refresh");
            }
            writer.publish(resultDirectory);
            cleanupSharedRawIntermediates(resultDirectory);
            return;
        }
        if(Files.isRegularFile(resultDirectory.resolve("results.sqlite"))&&Files.isRegularFile(resultDirectory.resolve("export/index.html"))){cleanupSharedRawIntermediates(resultDirectory);return;}
        Path script = resolveScript();
        if (!Files.isRegularFile(script)) {
            throw new SdfaException("Result report script not found: " + script.toAbsolutePath());
        }
        List<String> command = new ArrayList<>();
        command.add(resolvePythonCommand());
        command.add(script.toAbsolutePath().normalize().toString());
        command.add("--task-id");
        command.add(taskId);
        command.add("--vcf");
        command.add(vcf.toAbsolutePath().normalize().toString());
        if (annotation != null && Files.isRegularFile(annotation)) {
            command.add("--annotation");
            command.add(annotation.toAbsolutePath().normalize().toString());
            Files.copy(annotation, resultDirectory.resolve("annotation.tsv"), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        }
        addFileParameter(command, gencodeGtf, "--gencode-gtf");
        addFileParameter(command, refseqGtf, "--refseq-gtf");
        if (resourceRoot != null && !resourceRoot.isBlank()) {
            command.add("--resource-root");
            command.add(Paths.get(resourceRoot).toAbsolutePath().normalize().toString());
        }
        Object selected = parameters == null ? null : parameters.get("selected_columns");
        if (selected instanceof List<?>) {
            command.add("--selected-columns");
            StringBuilder selectedText = new StringBuilder();
            List<?> values = (List<?>) selected;
            for (int i = 0; i < values.size(); i++) {
                if (i > 0) selectedText.append(',');
                selectedText.append(String.valueOf(values.get(i)));
            }
            command.add(selectedText.toString());
        }
        command.add("--output");
        command.add(resultDirectory.resolve("export").toAbsolutePath().normalize().toString());
        runReportProcess(command, resultDirectory, "HTML report generation failed", "report_legacy");
        cleanupSharedRawIntermediates(resultDirectory);
    }

    /** Removes reconstructible annotation intermediates only when every indexed record is shared. */
    boolean cleanupSharedRawIntermediates(Path directory) {
        Path raw=directory.resolve("raw"),database=directory.resolve("results.sqlite");
        if(!Files.isDirectory(raw,java.nio.file.LinkOption.NOFOLLOW_LINKS)||!Files.isRegularFile(database))return false;
        try {
            long total=0,shared=0,legacy=0;
            try(var connection=DriverManager.getConnection("jdbc:sqlite:"+database);var statement=connection.createStatement();var rows=statement.executeQuery("SELECT json FROM reference_records")) {
                while(rows.next()) {
                    total++;JsonNode record=objectMapper.readTree(rows.getString(1));
                    if(record.hasNonNull("sharedRef"))shared++;
                    if(record.hasNonNull("objectRef"))legacy++;
                }
            }
            if(total==0||shared!=total||legacy!=0)return false;
            try(var paths=Files.walk(raw)) {
                for(Path path:paths.sorted(Comparator.reverseOrder()).toList())Files.deleteIfExists(path);
            }
            markIntermediatesRemoved(directory.resolve("resource-runs.json"),false);
            markIntermediatesRemoved(directory.resolve("engine-manifest.json"),true);
            markIntermediatesRemoved(directory.resolve("export/data/resource-runs.json"),false);
            return true;
        } catch(Exception ignored) {
            return false;
        }
    }

    private void markIntermediatesRemoved(Path file,boolean nestedRuns) throws IOException {
        if(!Files.isRegularFile(file))return;
        JsonNode parsed=objectMapper.readTree(file.toFile());
        com.fasterxml.jackson.databind.node.ObjectNode root=parsed.isObject()?(com.fasterxml.jackson.databind.node.ObjectNode)parsed:null;
        JsonNode runs=root==null?parsed:root.path(nestedRuns?"resourceRuns":"resources");
        if(!runs.isArray()&&root!=null)runs=root.path("resourceRuns");
        if(runs.isArray())for(JsonNode item:runs)if(item instanceof com.fasterxml.jackson.databind.node.ObjectNode run) {
            for(String field:List.of("recordsFile","hitsFile","locusInputFile"))if(run.has(field))run.putNull(field);
            run.put("intermediateFilesRetained",false);
        }
        Files.writeString(file,objectMapper.writerWithDefaultPrettyPrinter().writeValueAsString(parsed),StandardCharsets.UTF_8);
    }

    public void generateGwasReport(String taskId, Path vcf, Map<String, Object> parameters, Path resultDirectory) throws IOException {
        Path script = resolveScript().getParent().resolve("build_gwas.py").normalize();
        if (!Files.isRegularFile(script)) throw new SdfaException("GWAS report script not found: " + script);
        List<String> command = new ArrayList<>();
        command.add(resolvePythonCommand()); command.add(script.toString());
        command.add("--task-id"); command.add(taskId);
        command.add("--vcf"); command.add(vcf.toAbsolutePath().normalize().toString());
        command.add("--output"); command.add(resultDirectory.resolve("export").toAbsolutePath().normalize().toString());
        addParameter(command, parameters, "min_sv_length", "--min-sv-length");
        addParameter(command, parameters, "max_sv_length", "--max-sv-length");
        addParameter(command, parameters, "min_gq", "--min-gq");
        addParameter(command, parameters, "min_genotype_quality", "--min-genotype-quality");
        addParameter(command, parameters, "min_dp", "--min-dp");
        addParameter(command, parameters, "min_af", "--min-af");
        addParameter(command, parameters, "max_af", "--max-af");
        addParameter(command, parameters, "min_qual", "--min-qual");
        addParameter(command, parameters, "min_carriers", "--min-carriers");
        addParameter(command, parameters, "max_carriers", "--max-carriers");
        addParameter(command, parameters, "max_missing_rate", "--max-missing-rate");
        addParameter(command, parameters, "min_allele_balance", "--min-allele-balance");
        addParameter(command, parameters, "max_allele_balance_deviation", "--max-allele-balance-deviation");
        addParameter(command, parameters, "phenotype_column", "--phenotype-column");
        addParameter(command, parameters, "threads", "--threads");
        addParameter(command, parameters, "phenotype_type", "--phenotype-type");
        addListParameter(command, parameters, "sv_types", "--sv-types");
        addListParameter(command, parameters, "contigs", "--contigs");
        if (Boolean.TRUE.equals(parameters == null ? null : parameters.get("pass_only"))) command.add("--pass-only");
        if (Boolean.TRUE.equals(parameters == null ? null : parameters.get("require_alt_allele"))) command.add("--require-alt-allele");
        if (Boolean.TRUE.equals(parameters == null ? null : parameters.get("association"))) command.add("--association");
        Object ped = parameters == null ? null : parameters.get("pedigree_path");
        if (ped instanceof String && !((String) ped).isBlank()) { command.add("--pedigree"); command.add((String) ped); }
        runReportProcess(command, resultDirectory, "GWAS report generation failed", null);
    }

    public Path convertBedToVcf(Path bed, Path output) throws IOException {
        Files.createDirectories(output.getParent());
        InputStream raw = Files.newInputStream(bed);
        InputStream decoded = bed.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".gz")
                ? new GZIPInputStream(raw) : raw;
        InputStream input = new FilterInputStream(decoded) {
            private long count;
            @Override public int read(byte[] buffer, int offset, int length) throws IOException {
                int read = super.read(buffer, offset, length);
                if (read > 0 && (count += read) > maxDecompressedBytes) throw new IOException("Decompressed input exceeds configured byte limit");
                return read;
            }
            @Override public int read() throws IOException {
                int value = super.read();
                if (value >= 0 && ++count > maxDecompressedBytes) throw new IOException("Decompressed input exceeds configured byte limit");
                return value;
            }
        };
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8));
             java.io.BufferedWriter writer = Files.newBufferedWriter(output, StandardCharsets.UTF_8)) {
            writer.write("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n");
            String line; int row = 0;
            while ((line = reader.readLine()) != null) {
                if (line.isBlank() || line.startsWith("#")) continue;
                String[] fields = line.split("\\t", -1);
                if (fields.length < 3) continue;
                long start = Long.parseLong(fields[1]) + 1L;
                long end = Long.parseLong(fields[2]);
                String id = fields.length > 3 && !fields[3].isBlank() ? fields[3] : "BED_" + (++row);
                String type = fields.length > 4 && !fields[4].isBlank() ? fields[4] : "DEL";
                writer.write(fields[0] + "\t" + start + "\t" + id + "\tN\t<" + type.toUpperCase() + ">\t.\t.\tEND=" + end + ";SVTYPE=" + type.toUpperCase() + "\n");
            }
        }
        return output;
    }

    public JsonNode read(String taskId, String fileName) throws IOException {
        Path database = database(taskId);
        if (Files.isRegularFile(database) && fileName.equals("genes.json")) return sqlite.entities(database, "genes", 1, 500);
        if (Files.isRegularFile(database) && fileName.equals("known-svs.json")) return sqlite.entities(database, "reference_records", 1, maxPageSize);
        Path root = fileService.getTaskOutputDirectory(taskId).resolve("export").resolve("data").normalize();
        Path file = root.resolve(fileName).normalize();
        if (fileName.equals("filtering.json") && !Files.isRegularFile(file)) {
            file = root.resolve("input-filtering.json").normalize();
            if (!Files.isRegularFile(file)) {
                root = root.getParent().getParent();
                file = root.resolve("input-filtering.json").normalize();
            }
        }
        if (!safeResultFile(root, file)) throw new SdfaException("Result file not found: " + fileName);
        return objectMapper.readTree(Files.readString(file, StandardCharsets.UTF_8));
    }

    public Map<String,Object> entities(String taskId,String fileName,int page,int pageSize) throws IOException {
        if(Files.isRegularFile(database(taskId)))return sqlite.entitiesPage(database(taskId),fileName.equals("genes.json")?"genes":"reference_records",page,pageSize);
        JsonNode items=read(taskId,fileName);
        int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        long offset=(long)(safePage-1)*size;
        var result=objectMapper.createArrayNode();
        for(long i=offset;i<Math.min(items.size(),offset+size);i++)result.add(items.get((int)i));
        return Map.of("page",safePage,"pageSize",size,"total",items.size(),"hasNext",(long)safePage*size<items.size(),"items",result);
    }

    public Map<String,Object> referenceRecords(String taskId,String variantId,String resource,int page,int pageSize) throws IOException {
        if(!Files.isRegularFile(database(taskId)))throw new IOException("Indexed annotation results are required for the association table");
        return sqlite.referenceRecords(database(taskId),variantId,resource,page,pageSize);
    }

    public Map<String,Object> filteredInputRecords(String taskId, String reason, int page, int pageSize) throws IOException {
        if (!List.of("length", "invalid_interval").contains(reason)) throw new IllegalArgumentException("Unsupported input filter reason");
        Path root = fileService.getTaskOutputDirectory(taskId).toAbsolutePath().normalize();
        Path file = root.resolve("filtered-vcf-records.tsv.gz");
        if (!safeResultFile(root, file)) return null;
        int safePage = Math.max(1, page), safeSize = Math.max(1, Math.min(maxPageSize, pageSize));
        long offset = (long) (safePage - 1) * safeSize;
        long total = 0;
        List<Map<String,String>> items = new ArrayList<>(safeSize);
        try (var input = new GZIPInputStream(Files.newInputStream(file));
             var reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
            for (String line; (line = reader.readLine()) != null;) {
                String[] fields = line.split("\t", -1);
                if ((fields.length != 5 && fields.length != 6) || !List.of("length", "invalid_interval").contains(fields[0]))
                    throw new IOException("Invalid filtered VCF record index");
                if (!reason.equals(fields[0])) continue;
                if (total >= offset && total < offset + safeSize) {
                    var row = new LinkedHashMap<>(Map.of("chrom", fields[1], "pos", fields[2], "id", fields[3], "ref", fields[4]));
                    if (fields.length == 6) row.put("alt", fields[5]);
                    items.add(row);
                }
                total++;
            }
        }
        return Map.of("page", safePage, "pageSize", safeSize, "total", total,
                "hasNext", offset + items.size() < total, "items", items);
    }

    public Map<String,Object> annotations(String taskId,String variantId,int page,int pageSize) throws IOException {
        if(Files.isRegularFile(database(taskId)))return sqlite.annotations(database(taskId),variantId,page,pageSize);
        JsonNode variant=findById(taskId,"variants.json",variantId);if(variant==null)return null;
        JsonNode hits=variant.path("annotations");int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        long offset=(long)(safePage-1)*size;var items=objectMapper.createArrayNode();
        for(long i=offset;i<Math.min(hits.size(),offset+size);i++)items.add(hits.get((int)i));
        return Map.of("page",safePage,"pageSize",size,"total",hits.size(),"hasNext",(long)safePage*size<hits.size(),"items",items);
    }

    public boolean safeResultFile(Path root, Path file) throws IOException {
        return file.startsWith(root) && Files.isRegularFile(file) && file.toRealPath().startsWith(root.toRealPath());
    }

    public Map<String, Object> variants(String taskId, int page, int pageSize, String chrom,
                                         String svType, Long minLength, Long maxLength,
                                         String gene, String resource, boolean annotatedOnly) throws IOException {
        return variants(taskId, page, pageSize, chrom, svType, minLength, maxLength, gene, resource, annotatedOnly, null, null, false, null);
    }

    public Map<String, Object> variants(String taskId, int page, int pageSize, String chrom,
                                         String svType, Long minLength, Long maxLength,
                                         String gene, String resource, boolean annotatedOnly,
                                         Double minAf, Double maxAf, boolean afMissing, String resourceQuery) throws IOException {
        return variants(taskId, page, pageSize, chrom, svType, minLength, maxLength, gene, resource,
                annotatedOnly, minAf, maxAf, afMissing, resourceQuery, null, null, null, null, null);
    }

    public Map<String, Object> variants(String taskId, int page, int pageSize, String chrom,
                                        String svType, Long minLength, Long maxLength, String gene, String resource,
                                        boolean annotatedOnly, Double minAf, Double maxAf, boolean afMissing,
                                        String resourceQuery, Boolean requireTypeMatch, Long minOverlapBp,
                                        Double minInputFraction, Double minReferenceFraction, Double minReciprocalOverlap) throws IOException {
        return variants(taskId, page, pageSize, chrom, svType, minLength, maxLength, gene, resource,
                annotatedOnly, minAf, maxAf, afMissing, resourceQuery, requireTypeMatch, minOverlapBp,
                minInputFraction, minReferenceFraction, minReciprocalOverlap, null);
    }

    public Map<String, Object> variants(String taskId, int page, int pageSize, String chrom,
                                        String svType, Long minLength, Long maxLength, String gene, String resource,
                                        boolean annotatedOnly, Double minAf, Double maxAf, boolean afMissing,
                                        String resourceQuery, Boolean requireTypeMatch, Long minOverlapBp,
                                        Double minInputFraction, Double minReferenceFraction, Double minReciprocalOverlap,
                                        String geneEvidence) throws IOException {
        if (Files.isRegularFile(database(taskId))) return sqlite.variants(database(taskId), page, pageSize,
                chrom, svType, minLength, maxLength, gene, resource, annotatedOnly, minAf, maxAf, afMissing,
                resourceQuery, requireTypeMatch, minOverlapBp, minInputFraction, minReferenceFraction, minReciprocalOverlap, geneEvidence);
        if (geneEvidence != null) throw new IllegalArgumentException("Gene evidence is unavailable for this task");
        JsonNode root = read(taskId, "variants.json");
        List<JsonNode> filtered = new ArrayList<>();
        for (JsonNode item : root) {
            if (chrom != null && !chrom.isBlank() && !chrom.equalsIgnoreCase(item.path("chrom").asText())) continue;
            if (svType != null && !svType.isBlank() && !svType.equalsIgnoreCase(item.path("type").asText())) continue;
            long length = item.path("length").asLong(0L);
            if (minLength != null && length < minLength) continue;
            if (maxLength != null && length > maxLength) continue;
            if (annotatedOnly && !hasAnnotation(item)) continue;
            Double af = reportedAf(item);
            if (afMissing && af != null) continue;
            if (minAf != null && (af == null || af < minAf)) continue;
            if (maxAf != null && (af == null || af > maxAf)) continue;
            if (gene != null && !gene.isBlank() && !matchesGene(item, gene)) continue;
            if (!matchesResource(item, resource, resourceQuery)) continue;
            filtered.add(item);
        }
        filtered.sort(Comparator.comparingLong(item -> item.path("row").asLong(0L)));
        int safePage = Math.max(page, 1);
        int safeSize = Math.max(1, Math.min(pageSize, maxPageSize));
        int from = (int) Math.min((long) (safePage - 1) * safeSize, filtered.size());
        int to = Math.min(from + safeSize, filtered.size());
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("page", safePage);
        response.put("pageSize", safeSize);
        response.put("total", filtered.size());
        response.put("hasNext", (long) safePage * safeSize < filtered.size());
        response.put("items", filtered.subList(from, to));
        return response;
    }

    private Double reportedAf(JsonNode item) {
        String text = item.path("af").asText("").split(",", -1)[0];
        try {
            double value = Double.parseDouble(text);
            return Double.isFinite(value) && value >= 0 && value <= 1 ? value : null;
        } catch (NumberFormatException e) { return null; }
    }

    private boolean matchesGene(JsonNode item, String query) {
        String text = query.toLowerCase(Locale.ROOT);
        for (JsonNode hit : item.path("annotations")) {
            for (JsonNode field : hit.path("fields")) {
                String name = field.path("field").asText().toLowerCase(Locale.ROOT);
                if (List.of("gene", "gene_id", "gene_name", "gene_symbol", "symbol").contains(name)
                        && field.path("value").asText().toLowerCase(Locale.ROOT).contains(text)) return true;
            }
        }
        return false;
    }

    private boolean matchesResource(JsonNode item, String resource, String query) {
        boolean hasResource = resource != null && !resource.isBlank();
        boolean hasQuery = query != null && !query.isBlank();
        if (!hasResource && !hasQuery) return true;
        String text = hasQuery ? query.toLowerCase(Locale.ROOT) : "";
        for (JsonNode hit : item.path("annotations")) {
            if (hasResource && !resource.equalsIgnoreCase(hit.path("resource").asText())) continue;
            if (!hasQuery || hit.path("recordId").asText().toLowerCase(Locale.ROOT).contains(text)
                    || hit.path("parsedAttributes").toString().toLowerCase(Locale.ROOT).contains(text)) return true;
            for (JsonNode field : hit.path("fields")) {
                if (!List.of("resource", "source").contains(field.path("field").asText().toLowerCase(Locale.ROOT))
                        && field.path("value").asText().toLowerCase(Locale.ROOT).contains(text)) return true;
            }
        }
        return false;
    }

    private boolean hasAnnotation(JsonNode item) {
        JsonNode annotations = item.path("annotations");
        if (annotations.isArray()) {
            for (JsonNode annotation : annotations) {
                JsonNode fields = annotation.path("fields");
                if ((fields.isArray() && fields.size() > 0) || annotation.has("resource")) return true;
            }
        }
        JsonNode annotationCount = item.get("annotationCount");
        return annotationCount != null && annotationCount.asInt(0) > 0;
    }

    public JsonNode findById(String taskId, String fileName, String id) throws IOException {
        if (Files.isRegularFile(database(taskId))) {
            if (fileName.equals("variants.json")) return sqlite.variant(database(taskId), id);
            if (fileName.equals("genes.json")) return sqlite.entity(database(taskId), "genes", id);
            if (fileName.equals("known-svs.json")) return sqlite.entity(database(taskId), "reference_records", id);
        }
        JsonNode root = read(taskId, fileName);
        if (fileName.equals("genes.json")) {
            JsonNode symbolMatch = null;
            boolean ambiguous = false;
            for (JsonNode item : root) {
                if (id.equals(item.path("id").asText())) return item;
                if (id.equals(item.path("symbol").asText())) {
                    ambiguous |= symbolMatch != null;
                    symbolMatch = item;
                }
            }
            return ambiguous ? null : symbolMatch;
        }
        for (JsonNode item : root) {
            if (id.equals(item.path("id").asText()) || id.equals(item.path("symbol").asText())) return item;
        }
        return null;
    }

    public JsonNode annotation(String taskId, String variantId, String resource, String recordId) throws IOException {
        if (variantId == null || resource == null || recordId == null) return null;
        if (Files.isRegularFile(database(taskId))) return sqlite.annotation(database(taskId), variantId, resource, recordId);
        JsonNode variant = findById(taskId, "variants.json", variantId);
        if (variant == null) return null;
        for (JsonNode hit : variant.path("annotations")) {
            if (resource.equalsIgnoreCase(hit.path("resource").asText()) && recordId.equals(hit.path("recordId").asText())) {
                com.fasterxml.jackson.databind.node.ObjectNode result = hit.deepCopy();
                result.put("variantId", variantId);
                return result;
            }
        }
        return null;
    }

    public JsonNode locus(String taskId, String geneId, String source, String variantId) throws IOException {
        String sourceKey = source == null || source.isBlank() ? "gencode" : source.toLowerCase(Locale.ROOT);
        if (!sourceKey.matches("[a-z0-9][a-z0-9_.-]{0,127}")) {
            throw new SdfaException("Unsupported gene annotation source: " + source);
        }
        String normalizedId = geneId == null ? "" : geneId.replaceFirst("\\.\\d+$", "");
        String safeId = normalizedId.replaceAll("[^A-Za-z0-9_.-]", "_");
        Path root = fileService.getTaskOutputDirectory(taskId).resolve("export").resolve("data").normalize();
        Path manifestPath = root.resolve("manifest.json");
        JsonNode manifest = safeResultFile(root, manifestPath) ? objectMapper.readTree(manifestPath.toFile()) : null;
        JsonNode reference = manifest == null ? null : manifest.path("sharedGeneLoci").get(sourceKey);
        // Older reports mapped every non-RefSeq model to gencode. Accept the
        // resource ID only when its task snapshot references that same pinned model.
        if (reference == null && manifest != null) {
            for (JsonNode run : manifest.path("resourceRuns")) {
                if (!sourceKey.equals(run.path("id").asText().toLowerCase(Locale.ROOT))) continue;
                JsonNode candidate = run.get("sharedGeneLocus");
                if (candidate != null && candidate.isObject()) {
                    for (JsonNode pinned : manifest.path("sharedGeneLoci")) {
                        if (candidate.equals(pinned)) { reference = pinned; break; }
                    }
                }
            }
        }
        boolean legacySource = sourceKey.equals("gencode") || sourceKey.equals("refseq");
        boolean registrySource = reference == null && !legacySource && Files.isRegularFile(database(taskId))
                && sqlite.hasSharedLocusSource(database(taskId), sourceKey);
        boolean localSource = false;
        if (manifest != null && manifest.path("locusSources").isObject()) {
            var sources = manifest.path("locusSources").fields();
            while (sources.hasNext()) {
                var entry = sources.next();
                String key = entry.getKey().toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9_.-]+", "_");
                if (key.equals(sourceKey) && entry.getValue().asLong(0) > 0) { localSource = true; break; }
            }
        }
        if (reference == null && !legacySource && !registrySource && !localSource) {
            throw new SdfaException("Unsupported gene annotation source: " + source);
        }
        Path path = root.resolve("loci").resolve(sourceKey).resolve(safeId + ".json").normalize();
        if (!path.startsWith(root)) return null;
        Path db = database(taskId);
        JsonNode variant = variantId == null || variantId.isBlank() ? null : Files.isRegularFile(db)
                ? sqlite.variantForLocus(db, variantId) : findVariantForLocus(taskId, variantId, root);
        JsonNode result;
        if (!Files.isRegularFile(path)) {
            if(reference!=null){
                String chrom = variant == null ? null : variant.path("chrom").asText(null);
                result=sharedGeneLocus.read(reference,normalizedId,chrom);
                if(result==null){
                    JsonNode gene=findById(taskId,"genes.json",normalizedId);
                    String symbol=gene==null?null:gene.path("symbol").asText(null);
                    if(symbol!=null&&!symbol.equals(normalizedId))result=sharedGeneLocus.read(reference,symbol,chrom);
                }
            } else result=Files.isRegularFile(db) ? sqlite.sharedLocus(db,sourceKey,safeId) : fallbackLocus(root,normalizedId,sourceKey);
        }
        else {if(!safeResultFile(root,path))return null;result=objectMapper.readTree(Files.readString(path,StandardCharsets.UTF_8));}
        if(result==null)return null;
        if (result instanceof com.fasterxml.jackson.databind.node.ObjectNode model) {
            model.remove("selectedSv");
            if (variant != null && variant.path("start").asLong() > 0) {
                String chrom = SharedGeneLocusStore.contigKey(model.path("chrom").asText());
                if (chrom.isBlank() || !chrom.equals(SharedGeneLocusStore.contigKey(variant.path("chrom").asText()))) {
                    model.put("selectedSvOutsideContig", true);
                } else {
                    long start = variant.path("start").asLong();
                    boolean anchor = variant.path("type").asText().toUpperCase(Locale.ROOT).matches(".*(INS|BND|TRA).*");
                    long end = anchor ? start : variant.path("end").asLong(start);
                    model.set("selectedSv", variant);
                    long left = Math.min(model.path("start").asLong(), start);
                    long right = Math.max(model.path("end").asLong(), end);
                    long pad = Math.max(1, Math.round((right - left + 1) * 0.05));
                    model.putObject("region").put("chrom", model.path("chrom").asText())
                            .put("start", Math.max(1, left - pad)).put("end", right + pad);
                }
            }
        }
        return result;
    }

    public JsonNode genomeLocus(String taskId,String variantId,String resource,int page,int pageSize) throws IOException {
        if(!Files.isRegularFile(database(taskId)))throw new SdfaException("Genome locus requires indexed task results");
        return sqlite.genomeLocus(database(taskId),variantId,resource,page,pageSize);
    }

    private JsonNode fallbackLocus(Path exportDataRoot, String geneId, String source) throws IOException {
        Path genesPath = exportDataRoot.resolve("genes.json").normalize();
        if (!safeResultFile(exportDataRoot, genesPath)) return null;
        JsonNode genes = objectMapper.readTree(Files.readString(genesPath, StandardCharsets.UTF_8));
        for (JsonNode gene : genes) {
            String id = gene.path("id").asText();
            String symbol = gene.path("symbol").asText();
            if (!geneId.equals(id) && !geneId.equals(symbol)) continue;
            com.fasterxml.jackson.databind.node.ObjectNode result = objectMapper.createObjectNode();
            result.put("geneId", id); result.put("symbol", symbol); result.put("source", source.toUpperCase(Locale.ROOT)); result.putNull("assembly");
            ArrayNode features = objectMapper.createArrayNode();
            long min = Long.MAX_VALUE, max = 0; String chrom = "";
            for (JsonNode feature : gene.path("features")) {
                if (!source.equalsIgnoreCase(feature.path("resource").asText())) continue;
                if (!"reference_reported".equals(feature.path("coordinateStatus").asText())) continue;
                long start = feature.path("start").asLong(0), end = feature.path("end").asLong(start);
                if (start < 1) continue; min = Math.min(min, start); max = Math.max(max, end); chrom = feature.path("chrom").asText(chrom);
                com.fasterxml.jackson.databind.node.ObjectNode segment = objectMapper.createObjectNode();
                segment.put("kind", feature.path("label").asText("UNKNOWN").toUpperCase(Locale.ROOT));
                segment.put("start", start); segment.put("end", end); segment.put("length", Math.max(1, end - start + 1));
                features.add(segment);
            }
            if (min == Long.MAX_VALUE) return null;
            result.put("chrom", chrom); result.put("start", min); result.put("end", max); result.put("strand", ".");
            com.fasterxml.jackson.databind.node.ObjectNode region = result.putObject("region"); region.put("chrom", chrom); region.put("start", min); region.put("end", max);
            result.putArray("transcripts");
            result.set("overlapFeatures", features);
            result.put("status", "reference_overlap_features_only");
            result.put("modelAvailable", false);
            result.put("fallback", true); return result;
        }
        return null;
    }

    private JsonNode findVariantForLocus(String taskId, String key, Path exportDataRoot) throws IOException {
        Path variants = exportDataRoot.resolve("variants.json");
        if (!safeResultFile(exportDataRoot, variants)) return null;
        for (JsonNode item : objectMapper.readTree(Files.readString(variants, StandardCharsets.UTF_8))) {
            if (key.equals(item.path("variantKey").asText()) || key.equals(item.path("id").asText())) return item;
        }
        return null;
    }

    private JsonNode findById(String id, Path file) throws IOException {
        if (!safeResultFile(file.getParent(), file)) return null;
        for (JsonNode item : objectMapper.readTree(Files.readString(file, StandardCharsets.UTF_8))) if (id.equals(item.path("id").asText())) return item;
        return null;
    }

    public Path htmlReport(String taskId) {
        return fileService.getTaskOutputDirectory(taskId).resolve("export").resolve("index.html").normalize();
    }

    private Path database(String taskId) { return fileService.getTaskOutputDirectory(taskId).resolve("results.sqlite"); }

    public JsonNode resourceRuns(String taskId) throws IOException {
        Path root = fileService.getTaskOutputDirectory(taskId);
        Path path = root.resolve("resource-runs.json");
        return safeResultFile(root, path) ? objectMapper.readTree(path.toFile()) : objectMapper.createArrayNode();
    }

    public void requireSuccessfulResources(Path directory) throws IOException {
        Path file = directory.resolve("resource-runs.json");
        if (!Files.isRegularFile(file)) return;
        boolean success = false;
        for (JsonNode run : runArray(objectMapper.readTree(file.toFile()))) {
            if (!run.path("status").asText().equals("NOT_SELECTED"))
                log.info("event=resource_finished resourceId={} status={} elapsedMs={} recordsScanned={} retainedHits={} queryPlan={}",
                        run.path("id").asText(), run.path("status").asText(), run.path("durationMillis").asLong(-1),
                        run.path("recordsScanned").asLong(-1), run.path("retainedHitCount").asLong(-1), run.path("queryPlan").asText("unknown"));
            if (run.path("status").asText().startsWith("SUCCEEDED")) success = true;
        }
        if (!success) throw new SdfaException("All selected annotation resources failed or were unavailable; see resource-runs.json");
    }

    public boolean hasResourceErrors(Path directory) throws IOException {
        Path file = directory.resolve("resource-runs.json");
        if (!Files.isRegularFile(file)) return false;
        for (JsonNode run : runArray(objectMapper.readTree(file.toFile()))) {
            String status = run.path("status").asText();
            if (status.equals("FAILED") || (status.equals("UNAVAILABLE") && run.path("selected").asBoolean(true))) return true;
        }
        return false;
    }

    private JsonNode runArray(JsonNode node) { return node.isArray() ? node : node.path("resources"); }

    private Path resolveScript() {
        Path configured = Paths.get(reportScript);
        if (configured.isAbsolute()) return configured;
        Path cwd = Paths.get(System.getProperty("user.dir")).toAbsolutePath().normalize();
        Path direct = cwd.resolve(configured).normalize();
        if (Files.isRegularFile(direct)) return direct;
        Path projectRoot = cwd.resolve("..").normalize();
        Path fromProject = projectRoot.resolve("tools/result_export/build_report.py").normalize();
        if (Files.isRegularFile(fromProject)) return fromProject;
        return direct;
    }

    private String resolvePythonCommand() {
        Path configured = Paths.get(pythonCommand);
        if (configured.isAbsolute()) return configured.toString();
        Path cwd = Paths.get(System.getProperty("user.dir")).toAbsolutePath().normalize();
        Path direct = cwd.resolve(configured).normalize();
        if (Files.isExecutable(direct)) return direct.toString();
        return configured.toString();
    }

    private void addParameter(List<String> command, Map<String, Object> parameters, String key, String option) {
        Object value = parameters == null ? null : parameters.get(key);
        if (value != null && !String.valueOf(value).isBlank()) { command.add(option); command.add(String.valueOf(value)); }
    }

    private void addFileParameter(List<String> command, String value, String option) {
        if (value == null || value.isBlank()) return;
        Path path = Paths.get(value).toAbsolutePath().normalize();
        if (Files.isRegularFile(path)) {
            command.add(option);
            command.add(path.toString());
        }
    }

    private void addListParameter(List<String> command, Map<String, Object> parameters, String key, String option) {
        Object value = parameters == null ? null : parameters.get(key);
        if (!(value instanceof List<?>)) return;
        List<?> values = (List<?>) value;
        if (values.isEmpty()) return;
        command.add(option);
        for (Object item : values) command.add(String.valueOf(item));
    }

    private void runReportProcess(List<String> command, Path resultDirectory, String failureMessage, String phase) throws IOException {
        Process process = null;
        long started = System.nanoTime();
        String outcome = "FAILED";
        ProcessBuilder builder = new ProcessBuilder(command);
        if(!geneLocusRoot.isBlank())builder.environment().put("SVLINK_GENE_LOCUS_ROOT",geneLocusRoot);
        builder.directory(resultDirectory.toFile());
        builder.redirectErrorStream(true);
        builder.redirectOutput(ProcessBuilder.Redirect.appendTo(resultDirectory.resolve("report.log").toFile()));
        try (var running = benchmark.start(builder, phase)) {
            process = running.process();
            log.info("event=report_process_started pid={} logFile={}", process.pid(), resultDirectory.resolve("report.log"));
            if(!process.waitFor(timeoutSeconds,java.util.concurrent.TimeUnit.SECONDS)){outcome="TIMEOUT";throw new SdfaException(failureMessage+": timed out");}
            running.finished();
            int exit = process.exitValue();
            if (exit != 0) throw new SdfaException(failureMessage + ", exit code: " + exit);
            outcome = "SUCCEEDED";
        } catch (InterruptedException e) {
            outcome = "INTERRUPTED";
            Thread.currentThread().interrupt();
            throw new SdfaException(failureMessage + ": interrupted", e);
        } finally {
            log.info("event=report_process_finished outcome={} pid={} exitCode={} elapsedMs={} logFile={}",
                    outcome, process == null ? -1 : process.pid(), process == null || process.isAlive() ? "unknown" : process.exitValue(),
                    com.fudan.sdfa.util.LogContext.elapsedMs(started), resultDirectory.resolve("report.log"));
        }
    }
}
