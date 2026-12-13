package edu.sysu.pmglab.sdfa.command;

import com.formdev.flatlaf.json.Json;
import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.commandparser.OptionValue;
import edu.sysu.pmglab.commandparser.OptionValues;
import edu.sysu.pmglab.commandparser.exception.CommandParserException;
import edu.sysu.pmglab.commandparser.exception.ParameterException;
import edu.sysu.pmglab.container.intervaltree.inttree.IntIntervalTree;
import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCInputOption;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.field.FieldCollection;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.gecc.genome.coordinate.Chromosome;
import edu.sysu.pmglab.sdfa.genome.SV;
import edu.sysu.pmglab.sdfa.genome.StandardDecompositionSV;
import edu.sysu.pmglab.sdfa.input.vcf.parser.SVParseContext;
import edu.sysu.pmglab.sdfa.input.vcf.parser.calling.ICallingParser;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.*;
import java.util.zip.*;

/** Streams selected ECCs against a shared input-SV interval index. */
public final class AnnotateEccProgram {
    static final String HIT_HEADER = "variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n";
    static final Set<String> INTERVAL_TYPES = new HashSet<>(Arrays.asList("DEL", "DUP", "INV", "CNV", "MCNV"));
    private static final Set<String> BED_SV_TYPES = new HashSet<>(Arrays.asList(
            "DEL", "DUP", "TDUP", "INV", "CNV", "MCNV", "INS", "MEI", "BND", "TRA"));
    static final Pattern GTF_ATTRIBUTE = Pattern.compile("(?:^|[;\\t])\\s*([A-Za-z_][A-Za-z0-9_.]*)\\s+\"([^\"]*)\"");
    static final Pattern GENE_ID_ATTRIBUTE = Pattern.compile("(?:^|[;\\t])\\s*gene_id\\s+\"([^\"]*)\"");
    static final Pattern SV_TYPE_ATTRIBUTE = Pattern.compile("(?:^|[;\\t ])SVTYPE=([^;\\t ]+)");
    static final char[] HEX = "0123456789abcdef".toCharArray();

    private AnnotateEccProgram() { }

    /**
     * 执行指定的基因特征导出、帮助显示或 ECC 注释。
     * @param args 导出命令及路径，或注释选项。
     * @throws Exception 参数校验、读取、注释或写出失败。
     */
    public static void main(String[] args) throws Exception {
        if (args.length == 2 && "--dump-gene-features".equals(args[0])) {
            String option = args[0];
            CommandParser parser = new CommandParser().addOption(CommandOption.named(option)
                    .converter(String.class).arity(1).greedy(true).build());
            dumpGeneFeatures(Paths.get(parser.parse(args).<String>value(option)));
            return;
        }
        if (Arrays.asList(args).contains("--help")) { usage(); return; }
        run(Options.parse(args));
    }

    static void usage() {
        System.out.println("annotate-ecc --input VCF[.gz]|BED --output DIR --resource-root DIR --catalog resources.json --resources commaIDs --assembly GRCh38 [--threads 4] [--caller NAME]");
        System.out.println("--threads 1..64: resource workers sharing one input index and JVM heap; default 4");
        System.out.println("Known-SV filters (disabled by default): --require-type-match --min-overlap-bp N --min-input-fraction F --min-reference-fraction F --min-reciprocal-overlap F");
        System.out.println("Gene-model context: --gene-upstream-bp 1000 --gene-downstream-bp 1000 (source feature hits stay unchanged)");
        System.out.println("--query-plan auto|scan|contig|coordinate: auto selects validated coordinate/contig ranges; scan reads all reference rows");
    }

    public static void run(Options options) throws Exception {
        long started = System.nanoTime();
        Files.createDirectories(options.output);
        List<Resource> resources = catalog(options);
        Set<String> ids = new HashSet<>();
        for (Resource resource : resources) ids.add(resource.id);
        if (!ids.containsAll(options.selected)) throw new IllegalArgumentException("Unknown resource IDs: " + difference(options.selected, ids));
        Path inputStage = options.output.resolve("input-variants.jsonl.gz.partial");
        InputIndex input;
        try { input = readInput(options, inputStage); }
        catch (Exception e) { Files.deleteIfExists(inputStage); throw e; }
        Files.move(inputStage, options.output.resolve("input-variants.jsonl.gz"), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        System.out.println("[annotate-ecc] indexed inputRecords=" + input.records + " subEvents=" + input.events + " contigs=" + input.trees.size());
        ExecutorService executor = Executors.newFixedThreadPool(options.threads);
        List<Future<Map<String, Object>>> futures = new ArrayList<>();
        try {
            // Identifier joins depend on completed gene annotations; ordinary workers run first.
            for (Resource resource : resources) if (!"lookup".equals(resource.kind)) futures.add(executor.submit(() -> annotate(resource, input, options)));
            List<Map<String, Object>> runs = new ArrayList<>();
            for (Future<Map<String, Object>> future : futures) {
                runs.add(future.get());
                writeJsonAtomic(options.output.resolve("resource-runs.json"), runs);
            }
            for (Resource resource : resources) if ("lookup".equals(resource.kind)) {
                runs.add(annotate(resource,input,options));
                writeJsonAtomic(options.output.resolve("resource-runs.json"),runs);
            }
            writeJsonAtomic(options.output.resolve("engine-manifest.json"), map("engine", "SDFA annotate-ecc", "schemaVersion", 2,
                    "input", options.input.toString(), "inputRecordCount", input.records, "inputSubEventCount", input.events,
                    "assembly", options.assembly, "threads", options.threads, "queryPlan", options.queryPlan, "coordinateSystem", "1-based-inclusive",
                    "geneUpstreamBp",options.geneUpstream,"geneDownstreamBp",options.geneDownstream,
                    "filters", options.filters(), "rawRecordScope", "overlapping_candidates_including_filtered",
                    "inputSha256", sha256(options.input), "catalogSha256", sha256(options.catalog),
                    "inputVariantsSha256", sha256(options.output.resolve("input-variants.jsonl.gz")),
                    "durationMillis", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started), "generatedAt", Instant.now().toString()));
        } finally { executor.shutdownNow(); }
    }

    static Set<String> difference(Set<String> left, Set<String> right) {
        Set<String> result = new LinkedHashSet<>(left); result.removeAll(right); return result;
    }

    @SuppressWarnings("unchecked")
    static List<Resource> catalog(Options options) throws Exception {
        Object parsed;
        try (Reader reader = Files.newBufferedReader(options.catalog, StandardCharsets.UTF_8)) { parsed = Json.parse(reader); }
        if (!(parsed instanceof List)) throw new IllegalArgumentException("Catalog must be a JSON array");
        List<Resource> result = new ArrayList<>();
        Set<String> ids = new HashSet<>();
        for (Object item : (List<?>) parsed) {
            if (!(item instanceof Map)) throw new IllegalArgumentException("Catalog entry must be an object");
            Resource resource = new Resource((Map<String, Object>) item, options.resourceRoot);
            if (!ids.add(resource.id)) throw new IllegalArgumentException("Duplicate catalog resource: " + resource.id);
            result.add(resource);
        }
        return result;
    }

    static InputIndex readInput(Options options, Path output) throws Exception {
        InputIndex index = new InputIndex();
        String detectedCaller = options.caller;
        boolean bed = options.input.toString().toLowerCase(Locale.ROOT).matches(".*\\.bed(?:\\.gz)?$");
        try (BufferedReader reader = openText(options.input); BufferedWriter writer = gzipWriter(output)) {
            String line; long physicalLine = 0;
            while ((line = reader.readLine()) != null) {
                physicalLine++;
                if (line.trim().isEmpty() || bed && bedDirective(line)) continue;
                if (line.startsWith("#")) {
                    if (!bed && detectedCaller == null && line.startsWith("##source=")) detectedCaller = detectCaller(line);
                    continue;
                }
                long ordinal = ++index.records;
                String key = String.format(Locale.ROOT, "v%09d", ordinal);
                List<Query> queries = bed ? bedQueries(line, key) : vcfQueries(line, key, detectedCaller);
                if (queries.isEmpty()) throw new IOException("Non-SV record cannot enter SV annotation: " + key);
                Map<String, Object> variant = normalizedVariant(line, bed, key, ordinal, physicalLine,
                        options.assembly, detectedCaller, queries);
                validateCoordinates((String) variant.get("chrom"),
                        (Integer) variant.get("start"), (Integer) variant.get("end"), physicalLine);
                if (bed && isPoint(queries.get(0).type)) {
                    String[] fields = line.split("\t", 4);
                    validateCoordinates(fields[0], (Integer) variant.get("start"),
                            Integer.parseInt(fields[2]), physicalLine);
                }
                for (Query query : queries) {
                    validateCoordinates(query.chrom, query.start, query.end, physicalLine);
                    index.queries.add(query);
                    index.events++;
                }
                writer.write(json(variant));
                writer.newLine();
            }
        }
        if (index.records == 0) throw new IOException("Input contains no variant records");
        return buildInputIndex(index);
    }

    private static boolean bedDirective(String line) {
        return line.equals("track") || line.startsWith("track ") || line.startsWith("track\t")
                || line.startsWith("browser ") || line.startsWith("browser\t");
    }

    private static void validateCoordinates(String chrom, int start, int end, long line) {
        if (start < 1 || end < start)
            throw new IllegalArgumentException("Invalid input interval " + chrom + ":" + start + "-" + end
                    + " at line " + line);
    }

    static InputIndex buildInputIndex(InputIndex index) {
        for(Query query:index.queries)index.trees.computeIfAbsent(index.contigKey(query.chrom),c->new IntIntervalTree<>()).add(query.start,query.end,query);
        for (IntIntervalTree<Query> tree : index.trees.values()) tree.build();
        Map<String,List<long[]>> windows=new HashMap<>();
        for(Query query:index.queries)windows.computeIfAbsent(index.contigKey(query.chrom),c->new ArrayList<>()).add(new long[]{query.start,query.end});
        for(Map.Entry<String,List<long[]>> entry:windows.entrySet()){
            entry.getValue().sort(Comparator.comparingLong(w->w[0]));List<long[]> merged=new ArrayList<>();
            for(long[] window:entry.getValue()){
                if(!merged.isEmpty()&&window[0]<=merged.get(merged.size()-1)[1]+1)merged.get(merged.size()-1)[1]=Math.max(merged.get(merged.size()-1)[1],window[1]);
                else merged.add(window.clone());
            }index.windows.put(entry.getKey(),merged);
        }
        return index;
    }

    /** One report contract derived from the same events used for matching, without sample data. */
    static Map<String, Object> normalizedVariant(String line, boolean bed, String key, long ordinal,
                                                long physicalLine, String assembly, String caller, List<Query> queries) {
        String[] fields = line.split("\t", bed ? 7 : 9);
        Map<String, String> info = bed ? Collections.emptyMap() : parseInfo(fields[7]);
        Query first = queries.get(0);
        String chrom = first.chrom, type = first.type;
        int start = first.start, end = first.end;
        if (queries.size() > 1) {
            chrom = fields[0]; start = Integer.parseInt(fields[1]); end = start;
            type = info.getOrDefault("SVTYPE", first.type);
            if (!isPoint(baseType(type)) && !isDebreakTranslocation(caller, fields[4])) {
                // Only same-contig subevents can contribute to a parent span.
                for (Query query : queries) if (normalizeContig(query.chrom).equals(normalizeContig(chrom))) end = Math.max(end, query.end);
                String declaredEnd = info.get("END");
                if (declaredEnd != null && !declaredEnd.equals("."))
                    end = Math.max(start, Integer.parseInt(declaredEnd.split(",", 2)[0]));
            }
        }
        long length = (long) end - start + 1;
        String lengthSource = "reference_interval_span";
        String declaredLength = info.get("SVLEN");
        if (declaredLength != null && !declaredLength.equals(".")) {
            String firstLength = declaredLength.split(",", 2)[0];
            long parsed = firstLength.indexOf('.') >= 0 ? roundedLength(firstLength) : Long.parseLong(firstLength);
            if (parsed == Long.MIN_VALUE) throw new IllegalArgumentException("SVLEN out of range: " + key);
            if (parsed != 0) { length = Math.abs(parsed); lengthSource = "INFO/SVLEN"; }
        } else if (!bed && "INS".equals(type) && fields[4].matches("[ACGTNacgtn]+")) {
            length = Math.abs((long) fields[4].length() - fields[3].length()); lengthSource = "allele_length_difference";
        }
        String id = fields.length > (bed ? 3 : 2) ? fields[bed ? 3 : 2] : ".";
        if (id == null || id.isEmpty() || id.equals(".")) id = key;
        Object af = null;
        if (info.containsKey("AF")) {
            String value = info.get("AF").split(",", 2)[0];
            try { double numeric = Double.parseDouble(value); af = Double.isFinite(numeric) && numeric >= 0 && numeric <= 1 ? numeric : value; }
            catch (NumberFormatException ignored) { af = value; }
        }
        Map<String, String> retainedInfo = new LinkedHashMap<>();
        for (String name : Arrays.asList("SVTYPE", "SVLEN", "END", "CHR2", "POS2", "BKPS", "CIPOS", "CIEND", "MATEID", "EVENT", "AF"))
            if (info.containsKey(name)) retainedInfo.put(name, info.get(name));
        List<Map<String, Object>> events = new ArrayList<>();
        for (Query query : queries) events.add(map("subEvent", query.subEvent, "chrom", query.chrom, "start", query.start, "end", query.end, "type", query.type));
        return map("inputSchemaVersion", 1, "variantKey", key, "ordinal", ordinal, "row", physicalLine, "sourceLine", physicalLine,
                "id", id, "originalId", fields.length > (bed ? 3 : 2) ? fields[bed ? 3 : 2] : null,
                "assembly", assembly, "chrom", chrom, "start", start, "end", end, "type", type, "length", length,
                "lengthSource", lengthSource, "quality", bed || fields[5].equals(".") ? null : fields[5],
                "filter", bed ? "." : fields[6], "af", af, "info", retainedInfo,
                "caller", info.containsKey("BKPS") ? "Svision" : caller == null ? "standard" : caller,
                "subEvents", events, "coordinateSystem", "1-based-inclusive", "carrierCount", null,
                "format", null, "genotypes", null, "genotypeSummary", map("status", "GT_unavailable", "sampleCount", 0));
    }

    static List<Query> bedQueries(String line, String key) {
        String[] fields = line.split("\t", -1);
        if (fields.length < 3) throw new IllegalArgumentException("BED requires three columns");
        int start = Math.addExact(Integer.parseInt(fields[1]), 1), end = Integer.parseInt(fields[2]);
        // A standard BED fifth column is a numeric score. Retain recognized textual types in extended inputs.
        String type = fields.length > 4 ? baseType(fields[4]) : "UNKNOWN";
        if (!BED_SV_TYPES.contains(type) && !type.startsWith("INS:")) type = "UNKNOWN";
        return Collections.singletonList(new Query(key, "1", fields[0], start, isPoint(type) ? start : end, type));
    }

    static List<Query> vcfQueries(String line, String key, String caller) {
        String[] fields = line.split("\t", 9);
        if (fields.length < 8) throw new IllegalArgumentException("VCF requires eight columns for " + key);
        if (fields[4].contains(",")) throw new IllegalArgumentException("VCF requires one ALT allele per record: " + key);
        int pos = Integer.parseInt(fields[1]);
        Map<String, Bytes> info = new HashMap<>();
        for (Map.Entry<String, String> entry : parseInfo(fields[7]).entrySet()) info.put(entry.getKey(), new Bytes(entry.getValue()));
        Bytes estimatedLength = info.get("SVLEN");
        if (estimatedLength != null) {
            String value = estimatedLength.toString().split(",", 2)[0];
            if (!value.equals(".") && value.indexOf('.') >= 0)
                info.put("SVLEN", new Bytes(Long.toString(roundedLength(value))));
        }
        if (!info.containsKey("SVTYPE")) {
            String alt = fields[4];
            String type = alt.startsWith("<") && alt.endsWith(">") ? alt.substring(1, alt.length() - 1) : alt.contains("[") || alt.contains("]") ? "BND" : null;
            if (type != null) info.put("SVTYPE", new Bytes(type));
        }
        if (isDebreakTranslocation(caller, fields[4])) {
            // DeBreak stores the remote breakpoint in CHR2 and END; END2 is a haplotype field.
            Bytes mateContig = info.get("CHR2"), matePosition = info.get("END");
            if (mateContig == null || mateContig.toString().trim().isEmpty() || mateContig.toString().equals(".")
                    || matePosition == null || matePosition.toString().equals("."))
                throw new IllegalArgumentException("DeBreak TRA requires CHR2 and END: " + key);
            int remote = Integer.parseInt(matePosition.toString());
            return Arrays.asList(new Query(key, "local", fields[0], pos, pos, "TRA"),
                    new Query(key, "remote", mateContig.toString(), remote, remote, "TRA"));
        }
        ICallingParser parser = ICallingParser.getCallingParser(info.containsKey("BKPS") ? "Svision" : caller);
        SV sv = parser.extractSV(new SVParseContext(Chromosome.get(fields[0]), pos, new Bytes(fields[3]), new Bytes(fields[4]), info));
        if (sv == null) return Collections.emptyList();
        List<Query> result = new ArrayList<>();
        boolean localSeen = false, remoteSeen = false;
        for (int i = 0; i < sv.size(); i++) {
            StandardDecompositionSV event = sv.get(i);
            String type = baseType(event.getType().getName());
            int start = event.getCoordinate().getPos();
            int end = event.getCoordinate().getEnd();
            if (isPoint(type)) end = start;
            else if (end < start) {
                long length = Math.abs((long) event.length());
                if (length == 0 || length > Integer.MAX_VALUE) throw new IllegalArgumentException("Interval END unavailable for " + key);
                end = Math.toIntExact((long) start + length - 1);
            }
            String chrom = event.getCoordinate().getChromosomeName();
            String marker = String.valueOf(i + 1);
            if ("BND".equals(type)) {
                if (!localSeen && normalizeContig(chrom).equals(normalizeContig(fields[0])) && start == pos) {
                    marker = "local";
                    localSeen = true;
                } else if (!remoteSeen) {
                    marker = "remote";
                    remoteSeen = true;
                }
            }
            result.add(new Query(key, marker, chrom, start, end, type));
        }
        return result;
    }

    private static long roundedLength(String value) {
        return new java.math.BigDecimal(value).setScale(0, java.math.RoundingMode.HALF_UP).longValueExact();
    }

    static String detectCaller(String header) {
        String lower = header.toLowerCase(Locale.ROOT);
        String[] names = {"CuteSV", "Debreak", "Delly", "NanoSV", "NanoVar", "Pbsv", "Sniffles", "Svim", "Svision"};
        for (String name : names) if (lower.contains(name.toLowerCase(Locale.ROOT))) return name;
        return null;
    }

    private static boolean isDebreakTranslocation(String caller, String alt) {
        return "Debreak".equalsIgnoreCase(caller) && "<TRA>".equals(alt);
    }

    static Map<String, Object> annotate(Resource resource, InputIndex input, Options options) {
        Map<String, Object> run = map("id", resource.id, "resourceId", resource.id, "label", resource.label,
                "release", resource.release, "assembly", resource.assembly, "category", resource.category,
                "path", resource.path == null ? null : resource.path.toString(), "inputRecordCount", input.records,
                "recordsScanned", 0L, "rawHitCount", 0L, "retainedHitCount", 0L, "matchedRecordCount", 0L,
                "overlappingVariantCount", 0, "retainedVariantCount", 0, "startedAt", Instant.now().toString());
        long startTime = System.nanoTime();
        if (!options.selected.contains(resource.id)) { run.put("status", "NOT_SELECTED"); return finish(run, startTime); }
        if (!resource.available || resource.path == null || !Files.isRegularFile(resource.path)) {
            run.put("status", "UNAVAILABLE"); run.put("error", "Catalog unavailable or ECC file missing"); return finish(run, startTime);
        }
        Path rawRoot = options.output.resolve("raw");
        Path stage = rawRoot.resolve("." + resource.id + ".partial-" + UUID.randomUUID());
        Path target = rawRoot.resolve(resource.id);
        Path log = options.output.resolve("logs").resolve(resource.id + ".log");
        long scanned = 0, hitCount = 0, retainedCount = 0, matchedRecords = 0, missingTypes = 0;
        Set<String> variants = new HashSet<>(), retainedVariants = new HashSet<>(), contigs = new TreeSet<>();
        Set<String> matchedGenes = new HashSet<>();
        Map<String, Long> excluded = new TreeMap<>();
        try {
            Files.createDirectories(log.getParent()); Files.createDirectories(stage);
            if (!options.assembly.equals(resource.assembly) && !("lookup".equals(resource.kind)&&"Independent".equals(resource.assembly))) throw new IOException("Resource assembly differs from input: " + resource.assembly);
            if (Files.exists(target)) throw new IOException("Resource output already exists; use a new output directory: " + target);
            if ("score".equals(resource.kind)||"lookup".equals(resource.kind))
                return SpecializedEccProgram.annotate(resource,input,options,run,stage,target,log,startTime);
            ECCTable table = new ECCTable(resource.path.toFile());
            if(GeneFeatureEcc.isModel(table)) {
                if(!"gene".equals(resource.category))throw new IOException("Gene model requires gene category");
                return GeneFeatureEcc.annotate(table,resource,input,options,run,stage,target,log,startTime);
            }
            validateSchema(table);
            Map<String,String> sourceContigs=table.getOptionValue("RESOURCE_RECORD_RANGES");
            if(sourceContigs!=null&&(sourceContigs.containsKey("chrM")||sourceContigs.containsKey("M"))
                &&(sourceContigs.containsKey("chrMT")||sourceContigs.containsKey("MT"))) {
                // These are distinct source contigs, not interchangeable mitochondrial aliases.
                InputIndex distinct=new InputIndex();distinct.distinctMito=true;
                distinct.records=input.records;distinct.events=input.events;distinct.queries.addAll(input.queries);
                input=buildInputIndex(distinct);
                run.put("contigAliasPolicy","chr-prefix-only-for-distinct-M-and-MT");
            }
            Map<String,String> nativeSourceFields = gwasSourceFields(table);
            run.put("sourceRecordCount", table.numOfRecords());
            validateMetadata(table, resource);
            long phase=System.nanoTime();
            run.put("resourceSha256", sha256(resource.path));
            Map<String,Object> sharedLocus = sharedGeneLocus(resource, text(run.get("resourceSha256")));
            if (sharedLocus != null) run.put("sharedGeneLocus", sharedLocus);
            run.put("resourceHashMillis",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-phase));phase=System.nanoTime();
            run.put("resourceSizeBytes", Files.size(resource.path));
            run.put("rawRecordScope", "overlapping_candidates_including_filtered");
            List<RecordRange> ranges="scan".equals(options.queryPlan)?null:recordRanges(table,false);
            if(ranges==null&&"contig".equals(options.queryPlan))throw new IOException("Contig query plan requires RESOURCE_RECORD_RANGES and RESOURCE_RECORD_COUNT");
            run.put("queryPlan",ranges==null?"scan":"contig");
            run.put("rangeIndexValidation",ranges==null?"not_used":"complete_partition");
            List<RecordRange> selectedRanges=new ArrayList<>();
            if(ranges==null)selectedRanges.add(new RecordRange(null,0,table.numOfRecords()-1));
            else for(RecordRange range:ranges){
                contigs.add(input.contigKey(range.contig));
                if(input.trees.containsKey(input.contigKey(range.contig)))selectedRanges.add(range);
            }
            long selectedRecords=0;for(RecordRange range:selectedRanges)selectedRecords+=range.end-range.start+1;
            run.put("indexedContigCoverageFraction",table.numOfRecords()==0?0.0:(double)selectedRecords/table.numOfRecords());
            // Sequential decompression wins once the query touches a substantial part of this resource.
            if(ranges!=null&&"auto".equals(options.queryPlan)&&selectedRecords>table.numOfRecords()/4){
                selectedRanges=Collections.singletonList(new RecordRange(null,0,table.numOfRecords()-1));
                contigs.clear(); // Full scan observes its own contig dictionary rather than trusting unused index labels.
                run.put("queryPlan","scan");run.put("queryPlanReason","selected_contigs_exceed_quarter_of_reference_rows");
            }
            if("auto".equals(options.queryPlan)||"coordinate".equals(options.queryPlan)){
                EccCoordinateIndex coordinate=EccCoordinateIndex.load(table);
                if(coordinate==null&&"coordinate".equals(options.queryPlan))throw new IOException("Coordinate plan requires validated dual index Options");
                if(coordinate!=null){
                    List<RecordRange> planned=coordinateRanges(coordinate,input,"gene".equals(resource.category)?Math.max(options.geneUpstream,options.geneDownstream):0);
                    long rows=0;for(RecordRange range:planned)rows+=range.end-range.start+1;
                    run.put("coordinateCandidateRows",rows);run.put("coordinateCandidateRanges",planned.size());run.put("coordinateIndexStepBp",coordinate.step);
                    // Dense CN405 trials show that fewer rows can still cost more block seeks.
                    // Keep auto as conservative as the existing contig selection policy.
                    if("coordinate".equals(options.queryPlan)||rows<table.numOfRecords()/4){
                        selectedRanges=planned;run.put("queryPlan","coordinate");run.put("queryPlanReason","merged_interval_safe_coordinate_ranges");run.put("rangeIndexValidation","dual_options_signature_and_partition");
                        contigs.clear();for(String c:coordinate.contigs.keySet())contigs.add(input.contigKey(c));
                    }else run.put("queryPlanReason","coordinate_ranges_cover_at_least_25_percent_of_reference_rows");
                }
            }
            if("contig".equals(run.get("queryPlan"))){
                validateRangeBoundaries(table,ranges);run.put("rangeIndexValidation","complete_partition_and_boundary_contigs");
            }
            long plannedRows=0;for(RecordRange range:selectedRanges)plannedRows+=range.end-range.start+1;
            run.put("plannedReferenceRows",plannedRows);run.put("selectedRecordRanges",selectedRanges.size());
            run.put("queryPlanningMillis",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-phase));phase=System.nanoTime();
            try (ECCReader reader = new ECCReader(table); BufferedWriter records = gzipWriter(stage.resolve("records.jsonl.gz"));
                 BufferedWriter hits = gzipWriter(stage.resolve("hits.tsv.gz"))) {
                hits.write(HIT_HEADER);
                BoxRecord record = reader.getRecord();
                ArrayList<Query> matches = new ArrayList<>();
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                for(RecordRange range:selectedRanges){
                  if(range.end<range.start)continue;
                  reader.clearLimit().limit(range.start,range.end+1).seek(range.start);
                  while (reader.read(record)) {
                    scanned++;
                    long ordinal=reader.tell();
                    String chrom = value(record, "contig"), normalized = input.contigKey(chrom);
                    contigs.add(normalized);
                    int start = coordinate(record, "start"), end = coordinate(record, "end");
                    if (end < start) throw new IOException("Reference interval END precedes START at ECC row " + scanned);
                    if (scanned % 1000000 == 0) System.out.println("[annotate-ecc] " + resource.id + " scanned=" + scanned + " candidates=" + hitCount);
                    IntIntervalTree<Query> tree = input.trees.get(normalized);
                    if (tree == null) continue;
                    // Query the conservative ECC span before parsing attributes or serializing data.
                    matches.clear(); tree.getOverlapsTo(start, end, matches);
                    if (matches.isEmpty()) continue;
                    String raw = nativeSourceFields == null ? sitesOnlyAttributes(value(record, "attributes"))
                            : json(nativeSourceAttributes(record, nativeSourceFields));
                    Map<String, String> parsed = parseAttributes(raw);
                    String referenceType = referenceType(record, parsed, raw);
                    int queryEnd = isPoint(referenceType) ? start : end;
                    if (queryEnd != end) { matches.clear(); tree.getOverlapsTo(start, queryEnd, matches); }
                    if (matches.isEmpty()) continue;
                    String recordKey = recordKey(record, resource, digest);
                    Map<String, Object> detail = referenceRecord(record, resource, ordinal, recordKey, chrom, start, end, referenceType, raw, parsed);
                    records.write(json(detail)); records.newLine();
                    if ("gene".equals(resource.category) && detail.get("geneId") != null) matchedGenes.add(text(detail.get("geneId")));
                    matchedRecords++;
                    if ("known_sv".equals(resource.category) && referenceType == null) missingTypes++;
                    for (Query query : matches) {
                        Metric metric = Metric.of(query, start, queryEnd, referenceType);
                        List<String> reasons = filterReasons(metric, resource, options);
                        boolean retained = reasons.isEmpty();
                        for (String reason : reasons) excluded.put(reason, excluded.getOrDefault(reason, 0L) + 1L);
                        hits.write(query.key + "\t" + recordKey + "\t" + query.subEvent + "\t" + number(metric.bp) + "\t"
                                + number(metric.inputFraction) + "\t" + number(metric.referenceFraction) + "\t" + number(metric.reciprocal) + "\t"
                                + metric.status + "\t" + number(metric.typeMatch) + "\t" + retained + "\t" + String.join(",", reasons) + "\n");
                        hitCount++; variants.add(query.key);
                        if (retained) { retainedCount++; retainedVariants.add(query.key); }
                    }
                  }
                }
            }
            run.put("readMatchWriteMillis",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-phase));phase=System.nanoTime();
            if ("gene".equals(resource.category)) {
                run.put("matchedGeneCount", matchedGenes.size());
                if (sharedLocus != null) {
                    run.put("locusPreparation", "shared_index_on_demand");
                    run.put("locusRecordsScanned", 0L);
                } else {
                String name = "refseq".equalsIgnoreCase(resource.id) || resource.label.toLowerCase(Locale.ROOT).contains("refseq") ? "RefSeq" : "GENCODE";
                String locus = "locus-inputs/" + name + ".from-ecc.gtf";
                long features = writeGeneLocus(table, stage.resolve(locus), matchedGenes);
                run.put("locusInputFile", "raw/" + resource.id + "/" + locus);
                run.put("locusFeatureCount", features); run.put("matchedGeneCount", matchedGenes.size());
                run.put("locusRecordsScanned", matchedGenes.isEmpty() ? 0L : table.numOfRecords());
                }
            }
            run.put("locusMillis",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-phase));phase=System.nanoTime();
            Map<String, Object> checksums = new TreeMap<>();
            try (java.util.stream.Stream<Path> files = Files.walk(stage)) {
                for (Path file : (Iterable<Path>) files.filter(Files::isRegularFile)::iterator)
                    checksums.put(stage.relativize(file).toString().replace(File.separatorChar, '/'), sha256(file));
            }
            run.put("outputHashMillis",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-phase));
            run.put("outputSha256", checksums);
            Files.write(log, Collections.singletonList("Completed ECC stream; records=" + scanned + " candidates=" + hitCount + " retained=" + retainedCount), StandardCharsets.UTF_8);
            Files.move(stage, target, StandardCopyOption.ATOMIC_MOVE);
            run.put("status", hitCount == 0 ? "SUCCEEDED_ZERO_HITS" : "SUCCEEDED");
        } catch (Exception e) {
            run.put("status", "FAILED"); run.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
            run.remove("locusInputFile"); run.remove("outputSha256");
            try { deleteStage(stage); } catch (IOException cleanup) { e.addSuppressed(cleanup); }
            try { Files.createDirectories(log.getParent()); try (PrintWriter writer = new PrintWriter(Files.newBufferedWriter(log, StandardCharsets.UTF_8))) { e.printStackTrace(writer); } }
            catch (IOException ignored) { }
        }
        run.put("recordsScanned", scanned); run.put("rawHitCount", hitCount); run.put("retainedHitCount", retainedCount);
        run.put("recordsScannedScope","coordinate".equals(run.get("queryPlan"))?"merged_coordinate_candidate_rows":"contig".equals(run.get("queryPlan"))?"selected_contig_rows":"all_reference_rows");
        run.put("matchedRecordCount", matchedRecords); run.put("overlappingVariantCount", variants.size()); run.put("retainedVariantCount", retainedVariants.size());
        run.put("filterExcludedCounts", excluded); run.put("filteredHitCount", hitCount - retainedCount);
        run.put("missingTypeCount", missingTypes); run.put("missingTypeCountScope", "matched_reference_records");
        run.put("sourceContigs", new ArrayList<>(contigs)); run.put("inputContigsWithoutReference", new ArrayList<>(difference(input.trees.keySet(), contigs)));
        run.put("unknownContigs", new ArrayList<>(new TreeSet<>(difference(input.trees.keySet(), contigs))));
        run.put("log", options.output.relativize(log).toString());
        if (!"FAILED".equals(run.get("status"))) {
            run.put("recordsFile", "raw/" + resource.id + "/records.jsonl.gz"); run.put("hitsFile", "raw/" + resource.id + "/hits.tsv.gz");
        }
        return finish(run, startTime);
    }

    static Map<String, Object> finish(Map<String, Object> run, long start) {
        run.put("durationMillis", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start)); run.put("finishedAt", Instant.now().toString());
        System.out.println("[annotate-ecc] " + run.get("id") + " " + run.get("status") + " candidates=" + run.get("rawHitCount")); return run;
    }

    /** Options are the admission-audited coordinate index, not a replacement for source identity verification. */
    static List<RecordRange> recordRanges(ECCTable table) throws IOException {
        return recordRanges(table,true);
    }

    static List<RecordRange> recordRanges(ECCTable table,boolean boundaries) throws IOException {
        Object raw=table.getOptionValue("RESOURCE_RECORD_RANGES"), savedCount=table.getOptionValue("RESOURCE_RECORD_COUNT");
        if(raw==null||savedCount==null)return null;
        if(!(raw instanceof Map)||!(savedCount instanceof Number)||((Number)savedCount).longValue()!=table.numOfRecords())
            throw new IOException("Invalid ECC contig range option/count");
        List<RecordRange> ranges=new ArrayList<>();
        for(Map.Entry<?,?> entry:((Map<?,?>)raw).entrySet()){
            String key=text(entry.getKey()), encoded=text(entry.getValue());String[] bounds=encoded.split("-",-1);
            if(key.isEmpty()||bounds.length!=2)throw new IOException("Invalid ECC contig range");
            try{ranges.add(new RecordRange(key,Long.parseLong(bounds[0]),Long.parseLong(bounds[1])));}
            catch(NumberFormatException error){throw new IOException("Invalid ECC range integer",error);}
        }
        ranges.sort(Comparator.comparingLong(r->r.start));
        long expected=0;
        for(RecordRange range:ranges){
            if(range.start!=expected||range.end<range.start||range.end>=table.numOfRecords())throw new IOException("ECC contig ranges must partition all records exactly");
            expected=range.end+1;
        }
        if(expected!=table.numOfRecords())throw new IOException("Incomplete ECC contig range partition");
        if(boundaries)validateRangeBoundaries(table,ranges);
        return ranges;
    }

    static void validateRangeBoundaries(ECCTable table,List<RecordRange> ranges) throws IOException {
        // Projection keeps this admission sanity check independent of large attributes and other field groups.
        try(ECCReader reader=new ECCInputOption(table).clearFields().addField(table.getFields().getField(fieldIndex(table.getFields(),"contig"))).instance()){
            BoxRecord row=reader.getRecord();
            for(RecordRange range:ranges)for(long ordinal:new long[]{range.start,range.end}){
                reader.clearLimit().seek(ordinal);
                if(!reader.read(row)||!range.contig.equals(value(row,"contig")))throw new IOException("ECC contig range boundary mismatch");
            }
        }
    }

    static final class RecordRange {
        final String contig;final long start,end;
        RecordRange(String contig,long start,long end){this.contig=contig;this.start=start;this.end=end;}
    }

    static List<RecordRange> coordinateRanges(EccCoordinateIndex index,InputIndex input,int padding)throws IOException{
        List<RecordRange> ranges=new ArrayList<>();Set<String> aliases=new HashSet<>();
        for(EccCoordinateIndex.Contig c:index.contigs.values()){
            String normalized=input.contigKey(c.name);
            if(!aliases.add(normalized))throw new IOException("Ambiguous coordinate index contig alias: "+c.name);
            List<long[]> windows=input.windows.get(normalized);if(windows==null)continue;
            for(long[] window:windows){
                long[] bounds=index.range(c.name,Math.max(1,window[0]-padding),Math.min(Integer.MAX_VALUE,window[1]+padding));
                if(bounds==null)continue;
                if(!ranges.isEmpty()){
                    RecordRange previous=ranges.get(ranges.size()-1);
                    if(c.name.equals(previous.contig)&&bounds[0]<=previous.end+1){ranges.set(ranges.size()-1,new RecordRange(c.name,previous.start,Math.max(previous.end,bounds[1]-1)));continue;}
                }ranges.add(new RecordRange(c.name,bounds[0],bounds[1]-1));
            }
        }return ranges;
    }

    static String recordKey(BoxRecord record, Resource resource, MessageDigest digest) {
        Map<String, Object> fields = new TreeMap<>();
        for (int i = 0; i < record.numOfFields(); i++)
            fields.put(record.getField(i).fullName(), map("type", record.getField(i).type().getName(), "value", canonical(record.get(i))));
        return resource.id + ":" + hex(digest.digest(json(map("resourceId", resource.id, "release", resource.release,
                "assembly", resource.assembly, "fields", fields)).getBytes(StandardCharsets.UTF_8)));
    }

    static Object canonical(Object value) {
        if (value instanceof Double && !Double.isFinite((Double)value) || value instanceof Float && !Float.isFinite((Float)value))
            return String.valueOf(value);
        if (value instanceof Map) {
            Map<String, Object> result = new TreeMap<>();
            for (Map.Entry<?, ?> entry : ((Map<?, ?>) value).entrySet()) result.put(text(entry.getKey()), canonical(entry.getValue()));
            return result;
        }
        if (value instanceof Iterable || value != null && value.getClass().isArray()) {
            List<Object> result = new ArrayList<>();
            if (value instanceof Iterable) for (Object item : (Iterable<?>) value) result.add(canonical(item));
            else for (int i = 0; i < java.lang.reflect.Array.getLength(value); i++) result.add(canonical(java.lang.reflect.Array.get(value, i)));
            if (value instanceof Set) result.sort(Comparator.comparing(AnnotateEccProgram::json));
            return result;
        }
        return value;
    }

    static long writeGeneLocus(ECCTable table, Path output, Set<String> genes) throws IOException {
        Files.createDirectories(output.getParent());
        long written = 0;
        Set<String> recovered = new HashSet<>();
        try (BufferedWriter writer = Files.newBufferedWriter(output, StandardCharsets.UTF_8)) {
            if (genes.isEmpty()) return 0;
            try (ECCReader reader = new ECCReader(table)) {
                BoxRecord record = reader.getRecord();
                while (reader.read(record)) {
                    String raw = value(record, "attributes");
                    String gene = optional(value(record, "gene_id"));
                    Map<String, String> parsed = raw.trim().startsWith("{") ? parseAttributes(raw) : Collections.emptyMap();
                    if (gene == null) gene = optional(parsed.get("gene_id"));
                    if (gene == null && parsed.isEmpty() && raw.indexOf('"') >= 0) {
                        Matcher match = GENE_ID_ATTRIBUTE.matcher(raw);
                        if (match.find()) gene = match.group(1);
                    }
                    if (gene == null && "gene".equals(value(record, "feature_type"))) gene = optional(value(record, "record_id"));
                    if (!genes.contains(gene)) continue;
                    String line = gtfLine(record, raw, parsed);
                    if (line == null) throw new IOException("Cannot reconstruct true GTF feature for matched gene: " + gene);
                    writer.write(line); writer.newLine(); written++; recovered.add(gene);
                }
            }
        }
        if (!recovered.containsAll(genes))
            throw new IOException("Incomplete locus features for matched genes: " + difference(genes, recovered));
        return written;
    }

    static void dumpGeneFeatures(Path source) throws Exception {
        ECCTable table = new ECCTable(source.toFile());
        try (BufferedWriter out = new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8), 65536)) {
            if (GeneFeatureEcc.isModel(table)) {
                try (GeneFeatureEcc.Store store = new GeneFeatureEcc.Store(source)) {
                    store.read(new ArrayList<>(store.genes), (row,gene,ordinal) ->
                        GeneFeatureEcc.features(row, (feature,sourceOrdinal) -> dumpGeneFeature(feature,out)));
                }
            } else {
                validateSchema(table);
                try (ECCReader reader = new ECCReader(table)) {
                    BoxRecord row = reader.getRecord();
                    while (reader.read(row)) dumpGeneFeature(row, out);
                }
            }
        }
    }

    static void dumpGeneFeature(BoxRecord row, BufferedWriter out) throws IOException {
        String raw=value(row,"attributes"); Map<String,String> parsed=parseAttributes(raw);
        String gid=optional(parsed.get("gene_id")), gtf=gtfLine(row,raw,parsed);
        if(gid==null||gtf==null||gid.indexOf('\t')>=0||gid.indexOf('\n')>=0)
            throw new IOException("Cannot install incomplete gene feature");
        out.write(gid);out.write('\t');out.write(value(row,"contig"));out.write('\t');out.write(gtf);out.newLine();
    }

    @SuppressWarnings("unchecked")
    static Map<String,Object> sharedGeneLocus(Resource resource, String sourceHash) throws IOException {
        if(resource.locusIndex==null)return null;
        if(!"gene".equals(resource.category))throw new IOException("Locus index requires gene category");
        Object decoded;
        try(Reader in=Files.newBufferedReader(resource.locusIndex.resolve("manifest.json"),StandardCharsets.UTF_8)){decoded=Json.parse(in);}
        if(!(decoded instanceof Map))throw new IOException("Invalid locus index manifest");
        Map<String,Object> manifest=(Map<String,Object>)decoded;
        for(String key:Arrays.asList("indexBytes","models","sourceFeatures")) {
            try { manifest.put(key,Long.parseLong(text(manifest.get(key)))); }
            catch(NumberFormatException e) { throw new IOException("Invalid locus index number: "+key,e); }
        }
        if(!"svevi-gene-locus/v1".equals(manifest.get("schema"))||!sourceHash.equals(manifest.get("sourceSha256"))
                ||!resource.assembly.equals(manifest.get("assembly"))||!Objects.equals(resource.release,manifest.get("release"))
                ||!text(manifest.get("indexSha256")).matches("[a-f0-9]{64}")
                ||Files.size(resource.locusIndex.resolve("loci.sqlite"))!=((Number)manifest.get("indexBytes")).longValue())
            throw new IOException("Locus index differs from selected ECC/version");
        return manifest;
    }

    static String gtfLine(BoxRecord record, String raw) {
        return gtfLine(record, raw, raw.trim().startsWith("{") ? parseAttributes(raw) : Collections.emptyMap());
    }

    static String gtfLine(BoxRecord record, String raw, Map<String, String> parsed) {
        if (raw.trim().startsWith("{")) {
            String original = parsed.get("originalRecord");
            if (original == null) return null;
            String[] columns = original.split("\t", -1);
            if (columns.length != 9 || !columns[3].matches("\\d+") || !columns[4].matches("\\d+")) return null;
            if (Long.parseLong(columns[3]) != coordinate(record, "start")
                    || Long.parseLong(columns[4]) != coordinate(record, "end")) return null;
            // RefSeq source accessions are mapped to the ECC assembly's contig names.
            columns[0] = value(record, "contig");
            return String.join("\t", columns);
        }
        String[] original = raw.split("\t", 9);
        if (original.length == 9 && original[3].matches("\\d+") && original[4].matches("\\d+")) return raw;
        String feature = optional(value(record, "feature_type"));
        if (feature == null || raw.indexOf('"') < 0) return null;
        String strand = value(record, "strand");
        if ("1".equals(strand)) strand = "+";
        else if ("-1".equals(strand)) strand = "-";
        else if (!"+".equals(strand) && !"-".equals(strand)) strand = ".";
        String source = optional(value(record, "source")), score = optional(value(record, "score")), frame = optional(value(record, "frame"));
        return value(record, "contig") + "\t" + (source == null ? "." : source) + "\t" + feature + "\t"
                + coordinate(record, "start") + "\t" + coordinate(record, "end") + "\t" + (score == null ? "." : score)
                + "\t" + strand + "\t" + (frame == null ? "." : frame) + "\t" + raw;
    }

    static String sha256(Path path) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (InputStream stream = Files.newInputStream(path)) {
            byte[] buffer = new byte[1024 * 1024]; int size;
            while ((size = stream.read(buffer)) >= 0) if (size > 0) digest.update(buffer, 0, size);
        }
        return hex(digest.digest());
    }

    static void deleteStage(Path stage) throws IOException {
        if (!Files.exists(stage)) return;
        try (java.util.stream.Stream<Path> files = Files.walk(stage)) {
            for (Path file : (Iterable<Path>) files.sorted(Comparator.reverseOrder())::iterator) Files.deleteIfExists(file);
        }
    }

    static void validateSchema(ECCTable table) throws IOException {
        for (String key : Arrays.asList("contig", "start", "end"))
            if (fieldIndex(table.getFields(),key) < 0) throw new IOException("Missing ECC field: " + key);
        if (fieldIndex(table.getFields(),"attributes") < 0 && gwasSourceFields(table)==null)
            throw new IOException("Missing ECC attributes or supported native source schema");
        if (fieldIndex(table.getFields(),"record_id") < 0 && fieldIndex(table.getFields(),"source_record_id") < 0) throw new IOException("Missing ECC record identity field");
    }

    static Map<String,String> gwasSourceFields(ECCTable table) throws IOException {
        List<String> schema=table.getMetas("resource.schema");
        if(schema==null || !schema.contains("gwas-catalog-columns-v2"))return null;
        Map<String,String> fields=table.getOptionValue("GWAS_FIELD_SCHEMA");
        if(fields==null || fields.isEmpty())throw new IOException("Missing GWAS_FIELD_SCHEMA");
        return fields;
    }

    static Map<String,String> nativeSourceAttributes(BoxRecord record,Map<String,String> schema) {
        Map<String,String> result=new LinkedHashMap<>();
        for(Map.Entry<String,String> entry:schema.entrySet()) {
            String spec=entry.getValue(),qualified=spec.split(":",2)[0];
            int raw=spec.indexOf(";raw=");
            if(raw>=0)qualified=spec.substring(raw+5);
            int dot=qualified.indexOf('.');
            if(dot<=0||record.indexOf(qualified.substring(0,dot),qualified.substring(dot+1))<0)
                throw new IllegalArgumentException("Invalid native source mapping: "+entry.getKey());
            result.put(entry.getKey(),text(record.get(qualified.substring(0,dot),qualified.substring(dot+1))));
        }
        return result;
    }

    static void validateMetadata(ECCTable table, Resource resource) throws IOException {
        for (String key : Arrays.asList("resource.assembly", "annotation.assembly")) {
            List<String> values = table.getMetas(key);
            if (values != null && !values.isEmpty() && !resource.assembly.equals(values.get(0))) throw new IOException("ECC assembly mismatch: " + values.get(0));
        }
    }

    static Map<String, Object> referenceRecord(BoxRecord record, Resource resource, long ordinal, String key, String chrom,
                                               int start, int end, String type, String raw, Map<String, String> parsed) {
        List<Map<String, Object>> fields = new ArrayList<>();
        boolean groupedIndex=record.indexOf("Index","contig")>=0;
        for (int i = 0; i < record.numOfFields(); i++) {
            String field=record.getField(i).simpleName();
            fields.add(map("field", groupedIndex?record.getField(i).fullName():field,
                    "type",record.getField(i).type().getName(),"value", "attributes".equals(field)?raw:text(record.get(i))));
        }
        String id = optional(value(record, "source_record_id"));
        if (id == null) id = value(record, "record_id");
        Map<?,?> sourceObject=attributeObject(raw);
        Object displayAttributes=sourceObject==null?parsed:sourceAttributeValues(sourceObject);
        Map<String, Object> result = map("recordKey", key, "recordId", id, "sourceEccRow", ordinal, "resource", resource.label,
                "resourceId", resource.id, "release", resource.release, "assembly", resource.assembly,
                "referenceCoordinates", map("chrom", chrom, "start", start, "end", end, "coordinateSystem", "1-based-inclusive"),
                "referenceType", type, "fields", fields, "rawAttributes", raw, "parsedAttributes", displayAttributes,
                "feature", optional(value(record, "feature_type")), "geneId", optional(parsed.get("gene_id")),
                "geneSymbol", optional(parsed.get("gene_name")));
        if ("gene".equals(resource.category)) {
            if (result.get("feature") == null) result.put("feature", optional(parsed.get("feature")));
            if (result.get("geneId") == null && "gene".equals(result.get("feature"))) result.put("geneId", id);
            if (result.get("geneSymbol") == null) result.put("geneSymbol", optional(parsed.get("gene")));
            if (result.get("geneSymbol") == null) result.put("geneSymbol", optional(value(record, "name")));
        }
        return result;
    }

    static String referenceType(BoxRecord record, Map<String, String> attributes, String raw) {
        String type = attributes.get("SVTYPE");
        if (type == null) {
            Matcher match = SV_TYPE_ATTRIBUTE.matcher(raw);
            if (match.find()) type = match.group(1);
        }
        if (type == null && record.containsKey("alt")) {
            String alt = value(record, "alt");
            if (alt.startsWith("<") && alt.endsWith(">")) type = alt.substring(1, alt.length() - 1);
            else if (alt.contains("[") || alt.contains("]")) type = "BND";
        }
        type = optional(type);
        return type == null || "UNKNOWN".equalsIgnoreCase(type) ? null : baseType(type.split(",", 2)[0]);
    }

    static Map<String, String> parseAttributes(String raw) {
        Map<String, String> result = new LinkedHashMap<>();
        if (raw.trim().startsWith("{")) {
            try {
                Object parsed = com.formdev.flatlaf.json.TypedAttributeJson.parse(new StringReader(raw));
                if (!(parsed instanceof Map)) throw new IllegalArgumentException("Resource attributes must be a JSON object");
                return sourceAttributes((Map<?, ?>) parsed);
            } catch (IOException error) {
                throw new IllegalArgumentException("Malformed JSON resource attributes", error);
            }
        }
        String[] embedded=embeddedColumns(raw);
        if(embedded!=null) {
            if(isCcre(embedded)) {
                String[] names={"bedName","score","strand","thickStart","thickEnd","itemRgb","cCREClass"};
                for(int i=0;i<names.length;i++)result.put(names[i],embedded[i+7]);
                return result;
            }
            if(isEmbeddedVcf(embedded))
                return parseInfo(embedded[11]);
            return result;
        }
        if (raw.indexOf('"') >= 0) {
            Matcher match = GTF_ATTRIBUTE.matcher(raw);
            while (match.find()) result.put(match.group(1), match.group(2));
            if (!result.isEmpty()) return result;
        }
        String infoText = raw;
        String[] tabs = raw.split("\t", -1);
        if (tabs.length >= 12 && tabs[1].matches("\\d+") && tabs[5].matches("\\d+")) infoText = tabs[11];
        else if (tabs.length >= 8 && tabs[1].matches("\\d+")) infoText = tabs[7];
        else {
            String[] words = raw.split("\\s+", 12);
            if (words.length == 12 && words[1].matches("\\d+") && words[5].matches("\\d+")) infoText = words[11];
        }
        return parseInfo(infoText);
    }

    static Map<?, ?> attributeObject(Object value) {
        if (value instanceof String && ((String)value).trim().startsWith("{")) {
            try { value=com.formdev.flatlaf.json.TypedAttributeJson.parse(new StringReader((String)value)); }
            catch (IOException | IllegalArgumentException error) { return null; }
        }
        return value instanceof Map ? (Map<?, ?>)value : null;
    }

    static Map<String, String> sourceAttributes(Map<?, ?> attributes) {
        Map<String,String> result=new LinkedHashMap<>();
        for(Map.Entry<String,Object> entry:sourceAttributeValues(attributes).entrySet()) {
            Object value=entry.getValue();
            result.put(entry.getKey(),value instanceof Map||value instanceof List?json(value):text(value));
        }
        return result;
    }

    static Map<String, Object> sourceAttributeValues(Map<?, ?> attributes) {
        Map<?, ?> source=attributeObject(attributes.get("sourceAttributes"));
        Map<String,Object> result=source==null ? new LinkedHashMap<>() : sourceAttributeValues(source);
        Map<?, ?> provenance=attributeObject(attributes.get("liftover"));
        if(provenance!=null)for(Map.Entry<?,?> entry:provenance.entrySet()) {
            Object value=entry.getValue();
            result.put("liftover."+text(entry.getKey()),value);
        }
        for(Map.Entry<?,?> entry:attributes.entrySet()) {
            String key=text(entry.getKey());Object value=entry.getValue();
            if(source!=null&&"sourceAttributes".equals(key)||provenance!=null&&"liftover".equals(key))continue;
            result.put(key,value);
        }
        return result;
    }

    static String[] embeddedColumns(String raw) {
        if(raw.trim().startsWith("{"))return null;
        String[] prefix=raw.trim().split("\\s+",5);
        if(prefix.length!=5||!prefix[1].matches("\\d+")||!prefix[2].matches("\\d+"))return null;
        String[] source=prefix[4].split("\\s+",9);
        String[] all=new String[4+source.length];System.arraycopy(prefix,0,all,0,4);System.arraycopy(source,0,all,4,source.length);
        // BED9+1 needs all ten source columns, unlike bounded VCF parsing.
        if(source.length>=4&&source[3].matches("EH38E\\d+")&&source[2].matches("\\d+")) {
            source=prefix[4].split("\\s+");all=new String[4+source.length];
            System.arraycopy(prefix,0,all,0,4);System.arraycopy(source,0,all,4,source.length);
        }
        return all;
    }

    static boolean isCcre(String[] c) {
        return c.length==14&&c[7].matches("EH38E\\d+")&&c[3].equals(c[7])
            &&c[5].matches("\\d+")&&c[6].matches("\\d+")&&normalizeContig(c[0]).equals(normalizeContig(c[4]))
            &&Long.parseLong(c[1])==Long.parseLong(c[5])+1&&Long.parseLong(c[2])==Long.parseLong(c[6]);
    }

    static String sitesOnlyAttributes(String raw) {
        String[] c=embeddedColumns(raw);
        if(c!=null&&isEmbeddedVcf(c)&&c.length>12)
            return String.join("\t",Arrays.copyOf(c,12));
        return raw;
    }

    static boolean isEmbeddedVcf(String[] c) {
        return c.length>=12&&c[5].matches("\\d+")&&normalizeContig(c[0]).equals(normalizeContig(c[4]))
            &&c[7].matches("[ACGTNacgtn]+")&&(c[8].startsWith("<")||c[8].contains("[")||c[8].contains("]")||c[8].matches("[ACGTNacgtn*,.]+"));
    }

    static Map<String, String> parseInfo(String text) {
        Map<String, String> result = new LinkedHashMap<>();
        for (String token : text.split(";")) {
            int equals = token.indexOf('=');
            String key = equals < 0 ? token : token.substring(0, equals);
            if (key.matches("[A-Za-z_][A-Za-z0-9_.]*")) result.put(key, equals < 0 ? "true" : token.substring(equals + 1));
        }
        return result;
    }

    static List<String> filterReasons(Metric metric, Resource resource, Options options) {
        List<String> reasons = new ArrayList<>();
        if (!"known_sv".equals(resource.category)) return reasons;
        if (options.requireTypeMatch && !Boolean.TRUE.equals(metric.typeMatch)) reasons.add(metric.typeMatch == null ? "type_unknown" : "type_mismatch");
        if (metric.bp != null && metric.bp < options.minOverlap) reasons.add("min_overlap_bp");
        if (metric.inputFraction != null && metric.inputFraction < options.minInput) reasons.add("min_input_fraction");
        if (metric.referenceFraction != null && metric.referenceFraction < options.minReference) reasons.add("min_reference_fraction");
        if (metric.reciprocal != null && metric.reciprocal < options.minReciprocal) reasons.add("min_reciprocal_overlap");
        return reasons;
    }

    static String normalizeContig(String value) { String name = value.startsWith("chr") ? value.substring(3) : value; return "M".equals(name) ? "MT" : name; }
    static String baseType(String value) { String name = value.toUpperCase(Locale.ROOT); return name.startsWith("DUP:") ? "DUP" : name; }
    static boolean isPoint(String type) { return type != null && (type.startsWith("INS") || "MEI".equals(type) || "BND".equals(type) || "TRA".equals(type)); }
    static int fieldIndex(FieldCollection fields,String key) {
        int index=fields.indexOfField(key);
        if(index<0)index=fields.indexOfField("Index",key);
        if(index<0)index=fields.indexOfField("Identity",key);
        return index;
    }
    static int coordinate(BoxRecord record, String key) { long value = ((Number) record.get(fieldIndex(record.getFields(),key))).longValue(); if (value < 1 || value > Integer.MAX_VALUE) throw new IllegalArgumentException("Invalid ECC " + key + ": " + value); return (int) value; }
    static String value(BoxRecord record, String key) { int index=fieldIndex(record.getFields(),key);return index>=0 ? text(record.get(index)) : ""; }
    static String text(Object value) { return value == null ? "" : String.valueOf(value); }
    static String optional(String value) { return value == null || value.isEmpty() || ".".equals(value) ? null : value; }
    static String number(Object value) { return value == null ? "" : String.valueOf(value); }
    static String hex(byte[] value) { char[] result = new char[value.length * 2]; for (int i = 0; i < value.length; i++) { int b = value[i] & 255; result[i * 2] = HEX[b >>> 4]; result[i * 2 + 1] = HEX[b & 15]; } return new String(result); }
    static BufferedReader openText(Path path) throws IOException { InputStream stream = Files.newInputStream(path); if (path.toString().endsWith(".gz") || path.toString().endsWith(".bgz")) stream = new GZIPInputStream(stream, 65536); return new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8), 65536); }
    static BufferedWriter gzipWriter(Path path) throws IOException { return new BufferedWriter(new OutputStreamWriter(new GZIPOutputStream(Files.newOutputStream(path), 65536), StandardCharsets.UTF_8), 65536); }
    static Map<String, Object> map(Object... pairs) { Map<String, Object> result = new LinkedHashMap<>(); for (int i = 0; i < pairs.length; i += 2) result.put((String) pairs[i], pairs[i + 1]); return result; }

    static void writeJsonAtomic(Path path, Object value) throws IOException {
        Path stage = path.resolveSibling(path.getFileName() + ".partial");
        Files.write(stage, (json(value) + "\n").getBytes(StandardCharsets.UTF_8));
        Files.move(stage, path, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
    }

    static String json(Object value) {
        StringBuilder result=new StringBuilder();appendJson(result,value);return result.toString();
    }

    static void appendJson(StringBuilder result,Object value){
        if(value==null){result.append("null");return;}
        if(value instanceof Number||value instanceof Boolean){result.append(value);return;}
        if(value instanceof Map){
            result.append('{');boolean comma=false;
            for(Map.Entry<?,?> entry:((Map<?,?>)value).entrySet()){
                if(comma)result.append(',');comma=true;
                appendJson(result,String.valueOf(entry.getKey()));result.append(':');appendJson(result,entry.getValue());
            }
            result.append('}');return;
        }
        if(value instanceof Iterable){
            result.append('[');boolean comma=false;
            for(Object item:(Iterable<?>)value){if(comma)result.append(',');comma=true;appendJson(result,item);}
            result.append(']');return;
        }
        result.append('"');String text=String.valueOf(value);
        for(int i=0;i<text.length();i++){
            char c=text.charAt(i);
            if (c == '"' || c == '\\') result.append('\\').append(c);
            else if (c < 32) result.append("\\u00").append(HEX[c >>> 4]).append(HEX[c & 15]);
            else result.append(c);
        }
        result.append('"');
    }

    static final class Query {
        final String key, subEvent, chrom, type; final int start, end;
        Query(String key, String subEvent, String chrom, int start, int end, String type) {
            if (start < 1 || end < start) throw new IllegalArgumentException("Invalid input interval " + key + ":" + start + "-" + end);
            this.key = key; this.subEvent = subEvent; this.chrom = chrom; this.start = start; this.end = end; this.type = type;
        }
    }

    static final class InputIndex {
        final List<Query> queries = new ArrayList<>(); final Map<String, IntIntervalTree<Query>> trees = new HashMap<>();
        Map<String,Set<String>> identifierJoins;
        int ambiguousIdentifierSymbols;
        final Map<String,List<long[]>> windows=new HashMap<>(); long records, events; boolean distinctMito;
        String contigKey(String name){return distinctMito?(name.startsWith("chr")?name.substring(3):name):normalizeContig(name);}
    }

    static final class Metric {
        Long bp; Double inputFraction, referenceFraction, reciprocal; Boolean typeMatch; String status;
        static Metric of(Query input, int start, int end, String referenceType) {
            Metric result = new Metric();
            result.typeMatch = referenceType == null ? null : input.type.equals(referenceType);
            if (isPoint(input.type) || isPoint(referenceType)) { result.status = "point_event_not_applicable"; return result; }
            result.bp = Math.max(0L, (long) Math.min(input.end, end) - Math.max(input.start, start) + 1);
            result.inputFraction = result.bp / ((double) input.end - input.start + 1);
            result.referenceFraction = result.bp / ((double) end - start + 1);
            result.reciprocal = Math.min(result.inputFraction, result.referenceFraction); result.status = "calculated"; return result;
        }
    }

    static final class Resource {
        final String id, label, release, assembly, category, kind, lookupPolicy, rangesSha256; final Path path, locusIndex; final boolean available;
        Resource(Map<String, Object> item, Path root) {
            id = text(item.get("id"));
            if (!id.matches("[A-Za-z0-9_.-]+") || id.equals(".") || id.equals("..")) throw new IllegalArgumentException("Invalid resource ID");
            label = text(item.get("label")); release = optional(text(item.get("release"))); assembly = text(item.get("assembly")); category = text(item.get("category"));
            kind=text(item.get("kind"));lookupPolicy=text(item.get("lookupPolicy"));
            rangesSha256=text(item.get("rangesSha256"));
            String configured = optional(text(item.get("path"))); path = configured == null ? null : root.resolve(configured).normalize();
            available = !Boolean.FALSE.equals(item.get("available"));
            String locus=optional(text(item.get("locusIndex")));locusIndex=locus==null?null:root.resolve(locus).normalize();
        }
    }

    /** 一次注释执行使用的输入、资源、调度及过滤参数。 */
    public static final class Options {
        /** 接收一个字符串值并允许按顺序重复传入的注释选项。 */
        private static final String[] VALUE_OPTIONS = {
                "--input", "--output", "--resource-root", "--catalog", "--resources", "--assembly", "--caller",
                "--gene-upstream-bp", "--gene-downstream-bp", "--query-plan", "--threads", "--min-overlap-bp",
                "--min-input-fraction", "--min-reference-fraction", "--min-reciprocal-overlap"
        };
        /** 要求已知结构变异类型匹配的开关。 */
        private static final String TYPE_MATCH = "--require-type-match";

        /** 输入变异文件路径。 */
        Path input;
        /** 注释产物目录路径。 */
        Path output;
        /** 解析 catalog 相对资源路径时使用的根目录。 */
        Path resourceRoot;
        /** 资源清单路径。 */
        Path catalog;
        /** 输入参考组装，默认为 GRCh38。 */
        String assembly = "GRCh38";
        /** 指定的变异调用器，空引用表示使用输入自动识别。 */
        String caller;
        /** 参考记录查询计划，默认为自动选择。 */
        String queryPlan = "auto";
        /** 共享输入索引的资源工作线程数。 */
        int threads = 4;
        /** 相对基因链方向的上游窗口长度，单位为 bp。 */
        int geneUpstream = 1000;
        /** 相对基因链方向的下游窗口长度，单位为 bp。 */
        int geneDownstream = 1000;
        /** 按首次出现顺序去重的选中资源 ID。 */
        Set<String> selected = new LinkedHashSet<>();
        /** 是否要求已知结构变异类型匹配。 */
        boolean requireTypeMatch;
        /** 已知结构变异匹配所需的最小重叠长度，单位为 bp。 */
        long minOverlap;
        /** 重叠长度占输入变异长度的最小比例。 */
        double minInput;
        /** 重叠长度占参考记录长度的最小比例。 */
        double minReference;
        /** 输入重叠比例和参考重叠比例的较小值所需达到的阈值。 */
        double minReciprocal;

        /** 创建带默认调度、基因窗口和过滤参数的选项。 */
        public Options() { }

        /**
         * 解析注释选项，累计资源 ID 并使用各标量的末次值。
         * @param args 注释入口的命令行参数。
         * @return 已通过文件路径和业务值域校验的选项。
         * @throws IllegalArgumentException 选项格式或值无效，或必需的输入缺失。
         */
        public static Options parse(String[] args) {
            CommandParser parser = new CommandParser();
            for (String name : VALUE_OPTIONS) {
                parser.addOption(CommandOption.named(name).converter(String.class).arity(1)
                        .greedy(true).repeated(true).build());
            }
            parser.addOption(CommandOption.named(TYPE_MATCH).converter(String[].class).arity(0).repeated(true).build());
            OptionValues parsed;
            try {
                parsed = parser.parse(args);
            } catch (ParameterException | CommandParserException error) {
                throw new IllegalArgumentException(error.getMessage(), error);
            }
            if (parsed.isHelp()) throw new IllegalArgumentException("Unexpected help option");

            Options result = new Options();
            result.requireTypeMatch = parsed.passed(TYPE_MATCH);
            for (OptionValue option : parsed) {
                if (!option.passed() || TYPE_MATCH.equals(option.name())) continue;
                String key = option.name();
                String value = option.rawInputs()[0];
                switch (key) {
                    case "--input": result.input = Paths.get(value).toAbsolutePath().normalize(); break;
                    case "--output": result.output = Paths.get(value).toAbsolutePath().normalize(); break;
                    case "--resource-root": result.resourceRoot = Paths.get(value).toAbsolutePath().normalize(); break;
                    case "--catalog": result.catalog = Paths.get(value).toAbsolutePath().normalize(); break;
                    case "--resources": result.selected.addAll(Arrays.asList(value.split(","))); break;
                    case "--assembly": result.assembly = value; break;
                    case "--caller": result.caller = value; break;
                    case "--gene-upstream-bp": result.geneUpstream=GeneFeatureEcc.distance(value); break;
                    case "--gene-downstream-bp": result.geneDownstream=GeneFeatureEcc.distance(value); break;
                    case "--query-plan": result.queryPlan=value; break;
                    case "--threads": result.threads = Integer.parseInt(value); break;
                    case "--min-overlap-bp": result.minOverlap = Long.parseLong(value); break;
                    case "--min-input-fraction": result.minInput = fraction(value); break;
                    case "--min-reference-fraction": result.minReference = fraction(value); break;
                    case "--min-reciprocal-overlap": result.minReciprocal = fraction(value); break;
                    default: throw new IllegalArgumentException("Unknown option: " + key);
                }
            }
            if (result.input == null || !Files.isRegularFile(result.input) || result.output == null || result.resourceRoot == null || result.catalog == null || !Files.isRegularFile(result.catalog)) throw new IllegalArgumentException("Existing input/catalog and output/resource-root are required");
            if (result.selected.isEmpty() || result.threads < 1 || result.threads > 64 || result.minOverlap < 0) throw new IllegalArgumentException("Resources and positive threads (1-64) required; overlap must be nonnegative");
            if(!Arrays.asList("auto","scan","contig","coordinate").contains(result.queryPlan))throw new IllegalArgumentException("Query plan must be auto, scan, contig or coordinate");
            return result;
        }
        /**
         * 解析有限且在零至一之间的重叠比例。
         * @param value 比例的文本值。
         * @return 合法的重叠比例。
         * @throws IllegalArgumentException 文本无法解析为合法比例。
         */
        static double fraction(String value) { double parsed = Double.parseDouble(value); if (!Double.isFinite(parsed) || parsed < 0 || parsed > 1) throw new IllegalArgumentException("Fraction must be in [0,1]"); return parsed; }

        /**
         * 提取写入结果的已知结构变异过滤参数与缺失值策略。
         * @return 按约定字段顺序排列的过滤参数。
         */
        Map<String, Object> filters() { return map("requireTypeMatch", requireTypeMatch, "minOverlapBp", minOverlap, "minInputFraction", minInput, "minReferenceFraction", minReference, "minReciprocalOverlap", minReciprocal, "scope", "known_sv", "missingMetricPolicy", "retain", "missingTypePolicy", "exclude_when_type_match_required"); }
    }
}
