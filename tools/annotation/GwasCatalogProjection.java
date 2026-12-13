import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.gecc.genome.coordinate.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Preserve association identities/source tokens while projecting one-base loci. */
public final class GwasCatalogProjection {
    static final Set<String> SOURCE_SCOPED = new HashSet<>(Arrays.asList(
        "REGION", "CHR_ID", "CHR_POS", "MAPPED_GENE", "UPSTREAM_GENE_ID", "DOWNSTREAM_GENE_ID",
        "SNP_GENE_IDS", "UPSTREAM_GENE_DISTANCE", "DOWNSTREAM_GENE_DISTANCE", "CONTEXT", "INTERGENIC", "STRONGEST SNP-RISK ALLELE"));
    static String cell(BoxRecord row, String group, String name) {
        return String.valueOf((Object) row.get(group, name));
    }
    static String qualified(BoxRecord row, String spec) {
        String key = spec.contains(";raw=") ? spec.substring(spec.indexOf(";raw=") + 5) : spec.split(":", 2)[0];
        int dot = key.indexOf('.');
        return cell(row, key.substring(0, dot), key.substring(dot + 1));
    }
    static String targetName(String value) {
        String name = value.replaceFirst("(?i)^chr", "");
        return name.equals("M") ? "MT" : name;
    }
    static int rank(String c) {
        if (c.equals("X")) return 23;
        if (c.equals("Y")) return 24;
        if (c.equals("MT")) return 25;
        if (!c.matches("[0-9]+")) return -1;
        int n = Integer.parseInt(c);
        if (n < 1 || n > 22) return -1;
        return n;
    }
    static void verify(String[] args) throws Exception {
        ECCTable table = new ECCTable(args[1]);
        Map<String, String> fields = table.getOptionValue("GWAS_FIELD_SCHEMA");
        long count = 0;
        try (ECCReader reader = new ECCReader(table); BufferedReader source = Files.newBufferedReader(Paths.get(args[2]), StandardCharsets.UTF_8)) {
            BoxRecord row = reader.getRecord(); String line;
            while ((line = source.readLine()) != null) {
                if (!reader.read(row)) throw new IOException("Target ended before source row " + count);
                String[] expected = line.split("\t", -1);
                List<String> actual = new ArrayList<>(Arrays.asList(cell(row,"Index","contig_rank"), cell(row,"Index","contig"), cell(row,"Index","start"), cell(row,"Index","end"),
                    cell(row,"Identity","source_record_id"), cell(row,"Identity","source_row"), cell(row,"Identity","association_id"), cell(row,"Identity","locus_index"), cell(row,"Identity","loci_count")));
                for (String spec : fields.values()) actual.add(qualified(row, spec));
                if (!Arrays.equals(expected, actual.toArray(new String[0]))) throw new IOException("Source token or identity mismatch at " + count);
                count++;
            }
            if (reader.read(row) || count != table.numOfRecords()) throw new IOException("Target count mismatch");
        }
        System.out.println("[GWAS_SOURCE_TOKENS_VERIFIED] records=" + count);
    }
    public static void main(String[] args) throws Exception {
        if (args.length == 3 && args[0].equals("verify")) { verify(args); return; }
        if (args.length != 7) throw new IllegalArgumentException("SOURCE FORWARD_CHAIN REVERSE_CHAIN SCHEMA ROWS REJECTED STATS");
        ECCTable table = new ECCTable(args[0]);
        if (!table.getMetas("resource.assembly").contains("GRCh38") || !table.getMetas("resource.coordinate_system").contains("1-based-inclusive"))
            throw new IllegalArgumentException("Explicit native GRCh38 1-based source required");
        Map<String, String> fields = table.getOptionValue("GWAS_FIELD_SCHEMA");
        if (fields == null || fields.isEmpty()) throw new IllegalArgumentException("Native GWAS source schema required");
        for (int i = 3; i < 7; i++) if (Files.exists(Paths.get(args[i]))) throw new IOException("Output exists: " + args[i]);
        try (BufferedWriter schema = Files.newBufferedWriter(Paths.get(args[3]), StandardCharsets.UTF_8)) {
            for (Map.Entry<String, String> field : fields.entrySet()) {
                String[] type = field.getValue().split(":", 2), qualified = type[0].split("\\.", 2);
                String name = SOURCE_SCOPED.contains(field.getKey()) ? "SOURCE_GRCH38_" + field.getKey() : field.getKey();
                String raw = type[1].contains(";raw=") ? type[1].substring(type[1].indexOf(";raw=") + 5).split("\\.", 2)[1] : "";
                schema.write(String.join("\t", name, qualified[0], qualified[1], type[1].split(";", 2)[0], raw)); schema.newLine();
            }
            for (String key : Arrays.asList("source_assembly", "source_contig", "source_position", "mapping_policy"))
                schema.write(key.toUpperCase(Locale.ROOT) + "\tProjection\t" + key + "\tstring\t\n");
        }
        LiftIntervalEcc.Mapper forward = new LiftIntervalEcc.Mapper(args[1]), reverse = new LiftIntervalEcc.Mapper(args[2]);
        long count = 0, mappedCount = 0;
        Map<String, Long> reasons = new LinkedHashMap<>();
        try (ECCReader reader = new ECCReader(table);
             BufferedWriter out = Files.newBufferedWriter(Paths.get(args[4]), StandardCharsets.UTF_8);
             BufferedWriter rejected = Files.newBufferedWriter(Paths.get(args[5]), StandardCharsets.UTF_8)) {
            BoxRecord row = reader.getRecord();
            while (reader.read(row)) {
                String sourceContig = cell(row, "Index", "contig");
                int start = ((Number) row.get("Index", "start")).intValue(), end = ((Number) row.get("Index", "end")).intValue();
                if (start < 1 || start != end) throw new IOException("GWAS reference is not a one-base locus at " + count);
                String id = cell(row, "Identity", "source_record_id");
                CoordinateInterval mapped = forward.map(sourceContig, start, end);
                String reason = "FORWARD_UNMAPPED_OR_NONUNIQUE";
                boolean accepted = false;
                if (mapped != null) {
                    String target = mapped.getChromosome().getName();
                    int pos = mapped.getStartPosition().getPosition(PositionType.ONE_BASED);
                    CoordinateInterval back = reverse.map(target, pos, pos);
                    reason = "REVERSE_NONRECIPROCAL_OR_NONUNIQUE";
                    if (back != null && back.getChromosome().equals(Chromosome.get(sourceContig)) && back.getStartPosition().getPosition(PositionType.ONE_BASED) == start) {
                        String contig = targetName(target);
                        if (rank(contig) < 0) reason = "NON_PRIMARY_TARGET_CONTIG";
                        else {
                        List<String> values = new ArrayList<>(Arrays.asList(Integer.toString(rank(contig)), contig, Integer.toString(pos), Integer.toString(pos), id,
                            cell(row, "Identity", "source_row"), cell(row, "Identity", "association_id"), cell(row, "Identity", "locus_index"), cell(row, "Identity", "loci_count")));
                        for (String spec : fields.values()) values.add(qualified(row, spec));
                        values.addAll(Arrays.asList("GRCh38", sourceContig, Integer.toString(start), "unique-reciprocal-one-base-coordinate-only"));
                        for (String value : values) if (value.contains("\t") || value.contains("\n") || value.contains("\r")) throw new IOException("Invalid source TSV token at " + count);
                        out.write(String.join("\t", values)); out.newLine(); mappedCount++; accepted = true;
                        }
                    }
                }
                if (!accepted) {
                    reasons.put(reason, reasons.getOrDefault(reason, 0L) + 1);
                    Map<String, Object> record = new LinkedHashMap<>();
                    record.put("sourceOrdinal", count); record.put("recordId", id); record.put("sourceContig", sourceContig); record.put("sourcePosition", start); record.put("reason", reason);
                    rejected.write(AuditResourceEcc.json(record)); rejected.newLine();
                }
                count++;
                if (count % 100000 == 0) System.out.println("[GWAS_PROJECTION] source=" + count + " accepted=" + mappedCount);
            }
        }
        if (count != table.numOfRecords() || mappedCount == 0) throw new IOException("GWAS projection count mismatch/empty");
        Map<String, Object> stats = new LinkedHashMap<>();
        stats.put("inputRecords", count); stats.put("records", mappedCount); stats.put("rejectedRecords", count - mappedCount); stats.put("reasons", reasons);
        stats.put("policy", "unique forward/reverse one-base exact coordinate roundtrip; no allele equivalence inferred");
        stats.put("sourceAttributes", "Exact source tokens preserved; source-coordinate and gene-mapping fields explicitly prefixed SOURCE_GRCH38_");
        Files.write(Paths.get(args[6]), (AuditResourceEcc.json(stats) + "\n").getBytes(StandardCharsets.UTF_8));
    }
}
