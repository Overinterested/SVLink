import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.gecc.genome.coordinate.*;
import edu.sysu.pmglab.gecc.toolkit.liftover.*;
import edu.sysu.pmglab.container.entry.TIntObjectEntry;
import edu.sysu.pmglab.container.intervaltree.inttree.*;
import edu.sysu.pmglab.io.livefile.LiveFile;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Conservative projection: one complete, unambiguous alignment block in both directions. */
public final class LiftIntervalEcc {
    static final class Mapper {
        final Map<Chromosome, IntIntervalTree<TIntObjectEntry<Chain>>> blocks;
        final LiftOver lift;
        Mapper(String chain) throws IOException {
            blocks = new UCSCChainProvider(LiveFile.of(chain)).load();
            lift = new UCSCChainLiftOver(() -> blocks);
        }
        CoordinateInterval map(String contig, int start, int end) {
            Chromosome c = Chromosome.get(contig);
            IntIntervalTree<TIntObjectEntry<Chain>> tree = blocks.get(c);
            if (tree == null || tree.getNodeOverlaps(start, end).size() != 1 || tree.getNodeContains(start, end).size() != 1) return null;
            CoordinateInterval input = new CoordinateInterval(new Coordinate(c, start, PositionType.ONE_BASED), new Coordinate(c, end, PositionType.ONE_BASED));
            CoordinateInterval result = lift.convert(input);
            return result != null && result.length() == input.length() ? result : null;
        }
    }
    static FieldMeta field(ECCTable t, String name) {
        FieldMeta found = null;
        for (FieldMeta f : t.getFields()) if (f.simpleName().equals(name)) {
            if (found != null) throw new IllegalArgumentException("Ambiguous field: " + name);
            found = f;
        }
        if (found == null) throw new IllegalArgumentException("Missing field: " + name);
        return found;
    }
    static String assembly(String name) {
        if (name.equals("hg19") || name.equals("GRCh37")) return "GRCh37";
        if (name.equals("hg38") || name.equals("GRCh38")) return "GRCh38";
        if (name.equals("hs1") || name.equals("CHM13v2.0") || name.equals("T2T-CHM13v2.0")) return "T2T-CHM13v2.0";
        throw new IllegalArgumentException("Only GRCh37/hg19, GRCh38/hg38 and explicitly versioned T2T-CHM13v2.0/hs1 are supported");
    }
    public static void main(String[] args) throws Exception {
        if (args.length != 8) throw new IllegalArgumentException("Usage: LiftIntervalEcc SOURCE FORWARD_CHAIN REVERSE_CHAIN SOURCE_ASSEMBLY TARGET_ASSEMBLY ROWS_JSONL REJECTED_JSONL STATS_JSON");
        String sourceAssembly = assembly(args[3]), targetAssembly = assembly(args[4]);
        if (sourceAssembly.equals(targetAssembly)) throw new IllegalArgumentException("Assemblies must differ");
        ECCTable table = new ECCTable(args[0]);
        if (table.getMetas("resource.assembly") == null || table.getMetas("resource.assembly").size() != 1 || !assembly(table.getMetas("resource.assembly").get(0)).equals(sourceAssembly))
            throw new IllegalArgumentException("Source ECC assembly metadata does not match request");
        boolean explicitCoordinates = table.getMetas("resource.coordinate_system") != null && table.getMetas("resource.coordinate_system").contains("1-based-inclusive");
        if (!explicitCoordinates)
            throw new IllegalArgumentException("Explicit 1-based-inclusive source metadata required");
        if (table.getMetas("resource.schema") != null) for (String schema : table.getMetas("resource.schema"))
            if (schema.contains("gene-rna") || schema.contains("dbnsfp") || schema.contains("lookup")) throw new IllegalArgumentException("Specialized schema is not a flat interval");
        FieldMeta c = field(table, "contig"), s = field(table, "start"), e = field(table, "end"), a = field(table, "attributes");
        FieldMeta id = null;
        for (String name : Arrays.asList("source_record_id", "record_id")) try { id = field(table, name); break; } catch (IllegalArgumentException ignored) {}
        if (id == null) throw new IllegalArgumentException("Missing source record identity");
        Mapper forward = new Mapper(args[1]), reverse = new Mapper(args[2]);
        long read = 0, accepted = 0;
        Map<String, Long> reasons = new LinkedHashMap<>();
        for (int i = 5; i < 8; i++) if (Files.exists(Paths.get(args[i]))) throw new IOException("Output exists: " + args[i]);
        try (ECCReader reader = new ECCReader(table);
             BufferedWriter out = Files.newBufferedWriter(Paths.get(args[5]), StandardCharsets.UTF_8, StandardOpenOption.CREATE_NEW);
             BufferedWriter rejected = Files.newBufferedWriter(Paths.get(args[6]), StandardCharsets.UTF_8, StandardOpenOption.CREATE_NEW)) {
            BoxRecord row = reader.getRecord();
            while (reader.read(row)) {
                String name = String.valueOf((Object)row.get(c));
                int start = Math.toIntExact(AuditResourceEcc.integer(row.get(s))), end = Math.toIntExact(AuditResourceEcc.integer(row.get(e)));
                if (start < 1 || end < start) throw new IOException("Invalid source coordinate at row " + read);
                String attributes = String.valueOf((Object)row.get(a));
                Map<String, Object> record = new LinkedHashMap<>();
                record.put("sourceRow", read++); record.put("id", String.valueOf((Object)row.get(id)));
                record.put("sourceContig", name); record.put("sourceStart", start); record.put("sourceEnd", end);
                CoordinateInterval mapped = forward.map(name, start, end);
                String reason = "NON_UNIQUE_OR_NONCONTIGUOUS_FORWARD";
                if (mapped != null) {
                    String target = mapped.getChromosome().getName();
                    int left = mapped.getStartPosition().getPosition(PositionType.ONE_BASED), right = mapped.getEndPosition().getPosition(PositionType.ONE_BASED);
                    CoordinateInterval back = reverse.map(target, left, right);
                    reason = "NON_RECIPROCAL_OR_AMBIGUOUS_REVERSE";
                    if (back != null && back.getChromosome().equals(Chromosome.get(name)) && back.getStartPosition().getPosition(PositionType.ONE_BASED) == start && back.getEndPosition().getPosition(PositionType.ONE_BASED) == end) {
                        record.put("contig", target); record.put("start", left); record.put("end", right);
                        record.put("sourceAttributes", attributes);
                        // Endpoint direction distinguishes reverse-strand mappings even for one-base intervals.
                        Coordinate p = forward.lift.convert(new Coordinate(Chromosome.get(name), start, PositionType.ONE_BASED));
                        Coordinate q = forward.lift.convert(new Coordinate(Chromosome.get(name), end, PositionType.ONE_BASED));
                        record.put("orientation", start == end ? "unknown-single-base" : p.getPosition(PositionType.ONE_BASED) <= q.getPosition(PositionType.ONE_BASED) ? "+" : "-");
                        out.write(AuditResourceEcc.json(record)); out.newLine(); accepted++; continue;
                    }
                }
                reasons.put(reason, reasons.getOrDefault(reason, 0L) + 1);
                record.put("reason", reason); rejected.write(AuditResourceEcc.json(record)); rejected.newLine();
            }
        }
        if (read != table.numOfRecords()) throw new IOException("Source record count mismatch");
        Map<String, Object> stats = new LinkedHashMap<>();
        stats.put("inputRecords", read); stats.put("records", accepted); stats.put("rejectedRecords", read - accepted); stats.put("reasons", reasons);
        stats.put("policy", "unique-complete-single-block; exact-length; unique-reciprocal-coordinate-roundtrip");
        stats.put("coordinateEvidence", "explicit-ecc-coordinate-system-metadata");
        Files.write(Paths.get(args[7]), (AuditResourceEcc.json(stats) + "\n").getBytes(StandardCharsets.UTF_8), StandardOpenOption.CREATE_NEW);
        if (accepted == 0) throw new IOException("No accepted mappings; see rejected records");
        System.out.println("[LIFTED] input=" + read + " accepted=" + accepted + " rejected=" + (read - accepted));
    }
}
