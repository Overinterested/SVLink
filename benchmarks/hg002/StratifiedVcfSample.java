import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.container.list.IntDList;
import edu.sysu.pmglab.io.reader.GZIPReaderStream;
import edu.sysu.pmglab.io.reader.ReaderStream;

import java.io.BufferedWriter;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;
import java.util.zip.GZIPOutputStream;

/** Two-pass, proportional record sampling for the HG002 benchmark. */
public final class StratifiedVcfSample {
    private static final long SEED = 20261207L;
    private static final int[] SIZES = {1000, 3000, 5000, 10000, 20000};
    private static final Bytes SVTYPE = new Bytes("SVTYPE=");

    private record Stratum(String contig, String type, IntDList rows) {}

    public static void main(String[] args) throws IOException {
        if (args.length != 2) {
            throw new IllegalArgumentException("Usage: StratifiedVcfSample.java INPUT.vcf.gz NEW_OUTPUT_DIRECTORY");
        }
        Path source = Path.of(args[0]);
        Path output = Path.of(args[1]).toAbsolutePath();
        if (Files.exists(output)) {
            throw new IOException("Output directory already exists: " + output);
        }
        Map<String, Map<String, IntDList>> index = new LinkedHashMap<>();
        for (int i = 1; i <= 22; i++) {
            index.put("chr" + i, new TreeMap<>());
        }
        for (String contig : List.of("chrX", "chrY")) {
            index.put(contig, new TreeMap<>());
        }

        int recordCount = 0;
        int eligible = 0;
        boolean sawHeader = false;
        try (ReaderStream reader = open(source)) {
            for (Bytes line; (line = reader.readline()) != null; ) {
                if (line.startsWith((byte) '#')) {
                    if (recordCount != 0) {
                        throw new IOException("VCF header after first record");
                    }
                    sawHeader |= line.startsWith(new byte[]{'#', 'C', 'H', 'R', 'O', 'M', '\t'});
                    continue;
                }
                if (!sawHeader) {
                    throw new IOException("Missing #CHROM header");
                }
                int firstTab = line.indexOf((byte) '\t');
                if (firstTab < 1) {
                    throw new IOException("Invalid VCF record at index " + recordCount);
                }
                String chrom = line.subBytes(0, firstTab).toString(StandardCharsets.US_ASCII);
                Map<String, IntDList> types = index.get(chrom);
                if (types != null) {
                    types.computeIfAbsent(readType(line, firstTab, recordCount), unused -> IntDList.init())
                            .add(recordCount);
                    eligible++;
                }
                recordCount++;
            }
        }
        if (eligible < SIZES[SIZES.length - 1]) {
            throw new IOException("Insufficient eligible records: " + eligible);
        }

        List<List<Stratum>> contigs = new ArrayList<>();
        for (var entry : index.entrySet()) {
            List<Stratum> strata = new ArrayList<>();
            entry.getValue().forEach((type, rows) -> strata.add(new Stratum(entry.getKey(), type, rows)));
            contigs.add(strata);
        }
        int[] contigCounts = contigs.stream().mapToInt(strata -> strata.stream()
                .mapToInt(stratum -> stratum.rows.size()).sum()).toArray();
        Path stage = Files.createTempDirectory(output.getParent(), "." + output.getFileName() + "-");
        BitSet[] masks = sample(contigs, contigCounts, stage);
        writeVcfs(source, stage, masks, recordCount);
        Files.move(stage, output);
        System.out.printf("source=%s records=%d eligible=%d excluded=%d seed=%d output=%s%n",
                source.getFileName(), recordCount, eligible, recordCount - eligible, SEED, output);
    }

    private static ReaderStream open(Path source) throws IOException {
        return new ReaderStream(new GZIPReaderStream(source.toFile()));
    }

    private static String readType(Bytes line, int tab, int row) throws IOException {
        for (int column = 1; column < 7 && tab >= 0; column++) {
            tab = line.indexOf((byte) '\t', tab + 1);
        }
        if (tab >= 0) {
            int end = line.indexOf((byte) '\t', tab + 1);
            Bytes info = line.subBytes(tab + 1, end < 0 ? line.length() : end);
            var fields = info.split((byte) ';');
            while (fields.hasNext()) {
                Bytes field = fields.next();
                if (field.length() > SVTYPE.length() && field.subBytes(0, SVTYPE.length()).equals(SVTYPE)) {
                    return field.subBytes(SVTYPE.length()).toString(StandardCharsets.US_ASCII);
                }
            }
        }
        throw new IOException("Missing INFO/SVTYPE at record index " + row);
    }

    private static BitSet[] sample(List<List<Stratum>> contigs, int[] weights, Path stage) throws IOException {
        Random random = new Random(SEED);
        BitSet[] masks = new BitSet[SIZES.length];
        int[][] contigQuotas = new int[SIZES.length][];
        for (int i = 0; i < SIZES.length; i++) {
            masks[i] = new BitSet();
            contigQuotas[i] = apportion(SIZES[i], weights);
        }
        try (BufferedWriter counts = Files.newBufferedWriter(stage.resolve("sampling-counts.tsv"));
             BufferedWriter rows = Files.newBufferedWriter(stage.resolve("source-row-index.tsv"))) {
            counts.write("contig\tSVTYPE\tsource_count");
            for (int size : SIZES) {
                counts.write("\tsample_" + size);
            }
            counts.newLine();
            rows.write("contig\tSVTYPE\trecord_indices_zero_based\n");
            for (int c = 0; c < contigs.size(); c++) {
                List<Stratum> strata = contigs.get(c);
                int[] typeWeights = strata.stream().mapToInt(s -> s.rows.size()).toArray();
                int[][] typeQuotas = new int[SIZES.length][];
                for (int i = 0; i < SIZES.length; i++) {
                    typeQuotas[i] = apportion(contigQuotas[i][c], typeWeights);
                }
                for (int t = 0; t < strata.size(); t++) {
                    Stratum stratum = strata.get(t);
                    String key = stratum.contig + "\t" + stratum.type + "\t";
                    rows.write(key);
                    IntDList indices = stratum.rows;
                    for (int j = 0; j < indices.size(); j++) {
                        if (j > 0) {
                            rows.write(',');
                        }
                        rows.write(Integer.toString(indices.get(j)));
                    }
                    rows.newLine();
                    indices.shuffle(random);
                    counts.write(key + indices.size());
                    for (int i = 0; i < SIZES.length; i++) {
                        int quota = typeQuotas[i][t];
                        for (int j = 0; j < quota; j++) {
                            masks[i].set(indices.get(j));
                        }
                        counts.write("\t" + quota);
                    }
                    counts.newLine();
                }
            }
        }
        return masks;
    }

    // Largest remainder, with ties resolved in chromosome or SVTYPE order.
    private static int[] apportion(int total, int[] weights) {
        int[] quotas = new int[weights.length];
        if (total == 0) {
            return quotas;
        }
        long weightSum = java.util.Arrays.stream(weights).asLongStream().sum();
        long[] remainders = new long[weights.length];
        List<Integer> order = new ArrayList<>(weights.length);
        int assigned = 0;
        for (int i = 0; i < weights.length; i++) {
            long numerator = (long) total * weights[i];
            quotas[i] = (int) (numerator / weightSum);
            remainders[i] = numerator % weightSum;
            assigned += quotas[i];
            order.add(i);
        }
        order.sort(Comparator.comparingLong((Integer i) -> remainders[i]).reversed().thenComparingInt(i -> i));
        for (int i = 0; i < total - assigned; i++) {
            quotas[order.get(i)]++;
        }
        return quotas;
    }

    private static void writeVcfs(Path source, Path stage, BitSet[] masks, int expectedRecords) throws IOException {
        int row = 0;
        try (var writers = new VcfOutputs(stage); ReaderStream reader = open(source)) {
            for (Bytes line; (line = reader.readline()) != null; ) {
                boolean header = line.startsWith((byte) '#');
                for (int i = 0; i < masks.length; i++) {
                    if (header || masks[i].get(row)) {
                        writers.streams.get(i).write(line.bytes(), line.offset(), line.length());
                        writers.streams.get(i).write('\n');
                    }
                }
                if (!header) {
                    row++;
                }
            }
        }
        if (row != expectedRecords) {
            throw new IOException("Source record count changed between passes");
        }
        for (int i = 0; i < masks.length; i++) {
            if (masks[i].cardinality() != SIZES[i]) {
                throw new IOException("Incorrect sample cardinality for " + SIZES[i]);
            }
        }
    }

    private static final class VcfOutputs implements AutoCloseable {
        private final List<OutputStream> streams = new ArrayList<>();

        VcfOutputs(Path stage) throws IOException {
            try {
                for (int size : SIZES) {
                    streams.add(new GZIPOutputStream(Files.newOutputStream(
                            stage.resolve("HG002_" + size + "_SV_test.vcf.gz")), 64 * 1024));
                }
            } catch (IOException failure) {
                try {
                    close();
                } catch (IOException closeError) {
                    failure.addSuppressed(closeError);
                }
                throw failure;
            }
        }

        @Override
        public void close() throws IOException {
            IOException failure = null;
            for (OutputStream stream : streams) {
                try {
                    stream.close();
                } catch (IOException error) {
                    if (failure == null) {
                        failure = error;
                    } else {
                        failure.addSuppressed(error);
                    }
                }
            }
            if (failure != null) {
                throw failure;
            }
        }
    }
}
