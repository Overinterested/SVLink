import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.toolkit.processor.ECCSorter;
import java.nio.file.*;
import java.util.*;

/** Final ECCSorter pass over globally preordered input, with bounded record batches. */
public final class EccSortIntervals {
    static final Set<String> STALE = new HashSet<>(Arrays.asList(
        "RESOURCE_RECORD_RANGES", "RESOURCE_BLOCK_RANGES", "RESOURCE_RECORD_COUNT",
        "Contig_Start_Index", "Contig_End_Index", "COORDINATE_INDEX_META"));
    static final class Key implements Comparable<Key> {
        final long rank, start, end;
        final String contig, id;
        Key(BoxRecord row, FieldMeta c, FieldMeta s, FieldMeta e, FieldMeta rankField, FieldMeta identity) {
            rank = rankField == null ? 0 : AuditResourceEcc.integer(row.get(rankField));
            contig = String.valueOf((Object) row.get(c));
            start = AuditResourceEcc.integer(row.get(s));
            end = AuditResourceEcc.integer(row.get(e));
            id = identity == null ? "" : String.valueOf((Object) row.get(identity));
        }
        public int compareTo(Key other) {
            int n = Long.compare(rank, other.rank);
            if (n == 0) n = contig.compareTo(other.contig);
            if (n == 0) n = Long.compare(start, other.start);
            if (n == 0) n = Long.compare(end, other.end);
            return n == 0 ? id.compareTo(other.id) : n;
        }
    }
    static ECCOutputOption output(ECCTable table, Path path) {
        ECCOutputOption option = new ECCOutputOption(path.toFile()).addFields(table.getFields()).addMetas(table.getMetas());
        for (ECCOptionItem item : table.getOptions()) if (!STALE.contains(item.key())) option.addOption(item);
        return option;
    }
    public static void main(String[] args) throws Exception {
        if (args.length != 4) throw new IllegalArgumentException("Usage: EccSortIntervals PREORDERED_INPUT OUTPUT THREADS MAX_BATCH_RECORDS");
        Path source = Paths.get(args[0]), target = Paths.get(args[1]);
        int threads = Integer.parseInt(args[2]), batchSize = Integer.parseInt(args[3]);
        if (threads < 1 || batchSize < 1 || Files.exists(target)) throw new IllegalArgumentException("Invalid limits or existing output");
        ECCTable table = new ECCTable(source.toFile());
        FieldMeta c = AuditResourceEcc.field(table, "contig"), s = AuditResourceEcc.coordinate(table, "start", "startPos"),
            e = AuditResourceEcc.coordinate(table, "end", "endPos"), rank = AuditResourceEcc.field(table, "contig_rank"),
            identity = AuditResourceEcc.field(table, "source_record_id");
        if (c == null || s == null || e == null || table.numOfRecords() == 0) throw new IllegalArgumentException("Nonempty interval ECC required");
        List<FieldMeta> keys = new ArrayList<>(Arrays.asList(c, s, e));
        if (rank != null) keys.add(rank);
        if (identity != null) keys.add(identity);
        // External preprocessing establishes global order; check it before sorting independent batches.
        Key previous = null;
        long inspected = 0;
        try (ECCReader reader = new ECCInputOption(table).clearFields().addFields(keys).instance()) {
            BoxRecord row = reader.getRecord();
            while (reader.read(row)) {
                Key key = new Key(row, c, s, e, rank, identity);
                if (key.start < 1 || key.end < key.start || previous != null && previous.compareTo(key) > 0)
                    throw new IllegalArgumentException("Input must be globally preordered before bounded ECCSort; row=" + inspected);
                previous = key; inspected++;
            }
        }
        if (inspected != table.numOfRecords()) throw new IllegalStateException("Input count mismatch");
        Path temporary = Files.createTempDirectory(target.toAbsolutePath().getParent(), ".eccsort-");
        long copied = 0, batches = 0;
        previous = null;
        try (ECCWriter writer = output(table, target).instance()) {
            BoxRecord out = writer.getRecord();
            for (long first = 0; first < inspected; first += batchSize) {
                long limit = Math.min(inspected, first + batchSize);
                Path part = temporary.resolve("batch.ecc");
                ECCSorter.setInput(new ECCInputOption(table).limit(first, limit)).compareWiths(keys)
                    .setOutput(output(table, part)).tagBy(row -> 0)
                    .valueBy(row -> new Key(row, c, s, e, rank, identity), key -> 0)
                    .setMaxBucketSize(Math.min(batchSize, 65536)).setBufferSize(4096).submit(threads);
                long rows = 0;
                try (ECCReader reader = new ECCReader(new ECCTable(part.toFile()))) {
                    BoxRecord row = reader.getRecord();
                    while (reader.read(row)) {
                        Key key = new Key(row, c, s, e, rank, identity);
                        if (previous != null && previous.compareTo(key) > 0) throw new IllegalStateException("ECCSort output order at " + copied);
                        out.setFrom(row, true); writer.write(out);
                        previous = key; copied++; rows++;
                    }
                }
                if (rows != limit - first) throw new IllegalStateException("ECCSort batch count mismatch");
                Files.delete(part); batches++;
            }
            if (copied != inspected) throw new IllegalStateException("ECCSort output count mismatch");
        }
        Files.delete(temporary);
        System.out.println("[ECCSORT_VERIFIED] records=" + copied + " batches=" + batches + " maxBatchRecords=" + batchSize);
    }
}
