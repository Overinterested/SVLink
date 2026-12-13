import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.container.intervaltree.inttree.IntIntervalTree;
import edu.sysu.pmglab.ecc.ECCInputOption;
import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** 批量计算保守性评分，同一命中块只解码一次，按查询输入顺序写出结果。 */
public final class ConservationEccBatch {
    /** 命令行与程序调用共用的评分用法提示。 */
    private static final String USAGE = "Usage: ConservationEccBatch ECC QUERY_TSV OUTPUT_TSV [ASSEMBLY=GRCh38]";

    /** 创建无实例状态的批量评分工具。 */
    public ConservationEccBatch() {}

    /** 单个一基闭区间及其在已处理块上的累计评分。 */
    static final class Query {
        /** 输入查询的唯一标识。 */
        String key;
        /** 按资源命名方式匹配的序列名。 */
        String chrom;
        /** 原样写回结果的查询规则。 */
        String rule;
        /** 查询起点，含该碱基。 */
        int start;
        /** 查询终点，含该碱基。 */
        int end;
        /** 有评分的碱基总数。 */
        long covered;
        /** 按覆盖碱基数加权的累计分数。 */
        double sum;
        /** 下一个块累加时使用的浮点误差补偿量。 */
        double correction;
        /** 已覆盖区间的最低分，无覆盖时为正无穷。 */
        double min = Double.POSITIVE_INFINITY;
        /** 已覆盖区间的最高分，无覆盖时为负无穷。 */
        double max = Double.NEGATIVE_INFINITY;

        /**
         * 从查询表的一行解析区间，保留输入标识和规则。
         * @param f 依次为查询标识、序列名、起点、终点和规则的五列。
         * @throws NumberFormatException 坐标无法解析为整数。
         */
        Query(String[] f) {
            key = f[0];
            chrom = f[1];
            start = Integer.parseInt(f[2]);
            end = Integer.parseInt(f[3]);
            rule = f[4];
        }

        /**
         * 合并一个块的覆盖长度、加权分数和极值，补偿跨块累加误差。
         * @param bp 该块内的覆盖碱基数。
         * @param weighted 裁剪至查询区间后的加权分数和。
         * @param low 相交记录的最低分。
         * @param high 相交记录的最高分。
         */
        void add(long bp, double weighted, double low, double high) {
            covered += bp;
            double term = weighted - correction, next = sum + term;
            correction = (next - sum) - term;
            sum = next;
            min = Math.min(min, low);
            max = Math.max(max, high);
        }
    }

    /**
     * 查找终点不小于给定坐标的第一条记录。
     * @param ends 按升序排列的区间终点缓冲。
     * @param count 当前块的有效记录数。
     * @param value 查询起点。
     * @return 首个符合条件的下标，不存在时返回 {@code count}。
     */
    static int lowerEnd(long[] ends, int count, long value) {
        int lo = 0, hi = count;
        while (lo < hi) {
            int m = (lo + hi) >>> 1;
            if (ends[m] < value)
                lo = m + 1;
            else
                hi = m;
        }
        return lo;
    }

    /**
     * 查找起点大于给定坐标的第一条记录。
     * @param starts 按升序排列的区间起点缓冲。
     * @param count 当前块的有效记录数。
     * @param value 查询终点。
     * @return 首个符合条件的下标，不存在时返回 {@code count}。
     */
    static int upperStart(long[] starts, int count, long value) {
        int lo = 0, hi = count;
        while (lo < hi) {
            int m = (lo + hi) >>> 1;
            if (starts[m] <= value)
                lo = m + 1;
            else
                hi = m;
        }
        return lo;
    }

    /**
     * 在当前块的极值树中查询左闭右开的记录范围。
     * @param tree 对应最小值或最大值的树。
     * @param size 当前块首个叶子的下标。
     * @param left 起始记录下标。
     * @param right 末条记录之后的下标。
     * @param minimum 为真时取最小值，否则取最大值。
     * @return 指定范围的极值，空范围分别返回正无穷或负无穷。
     */
    static double rmq(double[] tree, int size, int left, int right, boolean minimum) {
        double answer = minimum ? Double.POSITIVE_INFINITY : Double.NEGATIVE_INFINITY;
        for (left += size, right += size; left < right; left >>= 1, right >>= 1) {
            if ((left & 1) == 1) {
                answer = minimum ? Math.min(answer, tree[left]) : Math.max(answer, tree[left]);
                left++;
            }
            if ((right & 1) == 1) {
                --right;
                answer = minimum ? Math.min(answer, tree[right]) : Math.max(answer, tree[right]);
            }
        }
        return answer;
    }

    /**
     * 执行范围表验收或批量评分，只有三参数的验收命令会进入验收流程。
     * @param args {@code --validate-ranges}、资源路径和组装名，或 {@link #run} 的评分参数。
     * @throws Exception 参数无效、校验失败或评分读写失败。
     */
    public static void main(String[] args) throws Exception {
        CommandParser parser = new CommandParser().addOptions(
                CommandOption.named("--validate-ranges").converter(String[].class).arity(2).greedy(true).build(),
                CommandOption.named("score").converter(String[].class).arity(3, 4).greedy(true).build());
        if (args.length == 3 && args[0].equals("--validate-ranges")) {
            String[] values = parser.parse(args).value("--validate-ranges");
            validateRanges(values[0], values[1]);
            return;
        }
        if (!parser.get("score").arity().contains(args.length)) throw new IllegalArgumentException(USAGE);
        String[] command = new String[args.length + 1];
        command[0] = "score";
        System.arraycopy(args, 0, command, 1, args.length);
        run(parser.parse(command).value("score"));
    }

    /**
     * 核对范围表分区、块选项和每块首尾记录的坐标，确认完整覆盖全部记录。
     * @param path 评分 ECC 路径，范围表路径追加 {@code .ranges.tsv}。
     * @param assembly 预期参考组装。
     * @throws Exception 组装、范围表或块选项不匹配，或读取失败。
     */
    static void validateRanges(String path, String assembly) throws Exception {
        ECCTable table = new ECCTable(path);
        if (!Collections.singletonList(assembly).equals(table.getMetas("resource.assembly")))
            throw new IOException("Score assembly mismatch");
        Map<String, String> blocks = table.getOptionValue("RESOURCE_BLOCK_RANGES");
        if (blocks == null) throw new IOException("Score block Options missing");
        Set<String> seen = new HashSet<>();
        long next = 0;
        ECCInputOption option = new ECCInputOption(table).clearFields().addFields("contig", "start", "end");
        if (option.numOfFields() != 3) option = new ECCInputOption(table);
        try (ECCReader reader = option.instance();
                BufferedReader input = Files.newBufferedReader(Paths.get(path + ".ranges.tsv"))) {
            if (!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(input.readLine()))
                throw new IOException("Bad ranges header");
            String line;
            BoxRecord row = reader.getRecord();
            int contigIndex = row.indexOf("contig"), startIndex = row.indexOf("start"), endIndex = row.indexOf("end");
            while ((line = input.readLine()) != null) {
                String[] f = line.split("\t", -1);
                if (f.length != 5) throw new IOException("Bad range row");
                long first = Long.parseLong(f[3]), last = Long.parseLong(f[4]);
                String key = f[0] + "#" + first;
                if (first != next || last < first || last >= table.numOfRecords() || !seen.add(key)
                        || !(first + "-" + last).equals(blocks.get(key)))
                    throw new IOException("Invalid block partition");
                reader.clearLimit().seek(first);
                if (!reader.read(row) || !f[0].equals(row.get(contigIndex))
                        || Long.parseLong(f[1]) != row.<Number>get(startIndex).longValue()) {
                    throw new IOException("Range start differs from ECC");
                }
                reader.clearLimit().seek(last);
                if (!reader.read(row) || !f[0].equals(row.get(contigIndex))
                        || Long.parseLong(f[2]) != row.<Number>get(endIndex).longValue()) {
                    throw new IOException("Range end differs from ECC");
                }
                next = last + 1;
            }
        }
        if (next != table.numOfRecords() || !seen.equals(blocks.keySet())) throw new IOException("Incomplete ranges");
        System.out.println("[SCORE_RANGES_VALIDATED] blocks=" + seen.size() + " records=" + next);
    }

    /**
     * 批量处理一基闭区间，写出十列评分表。每次调用独占块缓冲，首参数始终是路径。
     * @param args 评分 ECC、查询表、待创建的输出表和可选参考组装，默认 {@code GRCh38}。
     * @return 依次为查询数、选中块数和解码记录数的映射。
     * @throws IllegalArgumentException 参数个数、参考组装或数字格式不合法。
     * @throws InterruptedIOException 扫描范围表时检测到线程中断。
     * @throws Exception 资源或查询校验失败、输出已存在或读写失败。
     */
    public static Map<String, Long> run(String[] args) throws Exception {
        if (args.length < 3 || args.length > 4) throw new IllegalArgumentException(USAGE);
        ECCTable table = new ECCTable(args[0]);
        String assembly = args.length == 4 ? args[3] : "GRCh38";
        if (!Arrays.asList("GRCh37", "GRCh38", "T2T-CHM13v2.0").contains(assembly))
            throw new IllegalArgumentException("Unsupported assembly: " + assembly);
        if (!Collections.singletonList(assembly).equals(table.getMetas("resource.assembly"))
                || !table.getMetas("resource.schema").contains("conservation-score-v1"))
            throw new IOException("Wrong score schema/assembly; expected " + assembly
                    + ", assembly metadata=" + table.getMetas("resource.assembly"));
        Map<String, String> contigs = table.getOptionValue("RESOURCE_RECORD_RANGES"),
                            blocks = table.getOptionValue("RESOURCE_BLOCK_RANGES");
        if (contigs == null || blocks == null) throw new IOException("Missing ECC range Options");
        List<Query> queries = new ArrayList<>();
        Map<String, IntIntervalTree<Query>> trees = new HashMap<>();
        Set<String> keys = new HashSet<>();
        try (BufferedReader input = Files.newBufferedReader(Paths.get(args[1]))) {
            String line;
            while ((line = input.readLine()) != null) {
                String[] f = line.split("\t", -1);
                if (f.length != 5) throw new IOException("Expected five query columns");
                Query q = new Query(f);
                if (q.start < 1 || q.end < q.start || !keys.add(q.key))
                    throw new IOException("Invalid/duplicate query");
                String c = q.chrom;
                if (!contigs.containsKey(c)) c = c.startsWith("chr") ? c.substring(3) : "chr" + c;
                q.chrom = c;
                queries.add(q);
                if (contigs.containsKey(c))
                    trees.computeIfAbsent(c, k -> new IntIntervalTree<>()).add(q.start, q.end, q);
            }
        }
        long scanned = 0, selected = 0;
        ArrayList<Query> matches = new ArrayList<>();
        ECCInputOption option = new ECCInputOption(table).clearFields().addFields("contig", "start", "end", "score");
        // 缺列时保留原记录布局，仍在实际访问缺失字段时报告错误。
        if (option.numOfFields() != 4) option = new ECCInputOption(table);
        try (ECCReader reader = option.instance();
                BufferedReader ranges = Files.newBufferedReader(Paths.get(args[0] + ".ranges.tsv"))) {
            if (!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(ranges.readLine()))
                throw new IOException("Bad ranges header");
            String line;
            BoxRecord row = reader.getRecord();
            int contigIndex = row.indexOf("contig"), startIndex = row.indexOf("start");
            int endIndex = row.indexOf("end"), scoreIndex = row.indexOf("score");
            long[] starts = null, ends = null, prefixBases = null;
            double[] prefixSum = null, mins = null, maxs = null;
            while ((line = ranges.readLine()) != null) {
                if (Thread.currentThread().isInterrupted())
                    throw new InterruptedIOException("Score annotation cancelled");
                String[] f = line.split("\t");
                if (f.length != 5) throw new IOException("Bad range row");
                IntIntervalTree<Query> tree = trees.get(f[0]);
                if (tree == null) continue;
                matches.clear();
                tree.getOverlapsTo(Integer.parseInt(f[1]), Integer.parseInt(f[2]), matches);
                if (matches.isEmpty()) continue;
                long first = Long.parseLong(f[3]), last = Long.parseLong(f[4]);
                if (first < 0 || last < first || last >= table.numOfRecords()
                        || !(first + "-" + last).equals(blocks.get(f[0] + "#" + first)))
                    throw new IOException("Range Option mismatch");
                int n = Math.toIntExact(last - first + 1), size = 1;
                while (size < n) size <<= 1;
                // 容量可大于当前树。前缀的第零项始终为零，其余有效项逐块覆盖。
                if (starts == null || starts.length < n) {
                    starts = new long[size];
                    ends = new long[size];
                    prefixBases = new long[size + 1];
                    prefixSum = new double[size + 1];
                    mins = new double[size * 2];
                    maxs = new double[size * 2];
                }
                Arrays.fill(mins, size + n, size * 2, Double.POSITIVE_INFINITY);
                Arrays.fill(maxs, size + n, size * 2, Double.NEGATIVE_INFINITY);
                reader.seek(first);
                for (int i = 0; i < n; i++) {
                    if (!reader.read(row) || !f[0].equals(row.get(contigIndex)))
                        throw new IOException("Invalid score block");
                    starts[i] = row.<Number>get(startIndex).longValue();
                    ends[i] = row.<Number>get(endIndex).longValue();
                    double score = row.<Number>get(scoreIndex).doubleValue();
                    if (ends[i] < starts[i] || i > 0 && starts[i] <= ends[i - 1] || !Double.isFinite(score)) {
                        throw new IOException("Invalid/overlapping score interval");
                    }
                    long bp = ends[i] - starts[i] + 1;
                    prefixBases[i + 1] = prefixBases[i] + bp;
                    prefixSum[i + 1] = prefixSum[i] + bp * score;
                    mins[size + i] = score;
                    maxs[size + i] = score;
                }
                for (int i = size - 1; i > 0; i--) {
                    mins[i] = Math.min(mins[i * 2], mins[i * 2 + 1]);
                    maxs[i] = Math.max(maxs[i * 2], maxs[i * 2 + 1]);
                }
                for (Query q : matches) {
                    int left = lowerEnd(ends, n, q.start), right = upperStart(starts, n, q.end);
                    if (left >= right) continue;
                    long clipLeft = Math.max(0, q.start - starts[left]),
                         clipRight = Math.max(0, ends[right - 1] - q.end);
                    long bp = prefixBases[right] - prefixBases[left] - clipLeft - clipRight;
                    // 叶子保留原始分数，直接用于两端裁剪，避免另存一份或由前缀和反推。
                    double sum = prefixSum[right] - prefixSum[left] - clipLeft * mins[size + left]
                            - clipRight * mins[size + right - 1];
                    q.add(bp, sum, rmq(mins, size, left, right, true), rmq(maxs, size, left, right, false));
                }
                scanned += n;
                selected++;
                if (selected % 250 == 0)
                    System.out.println("[score batch] blocks=" + selected + " decodedRecords=" + scanned);
            }
        }
        Path output = Paths.get(args[2]);
        if (Files.exists(output)) throw new IOException("Output exists");
        try (BufferedWriter out = Files.newBufferedWriter(output, StandardCharsets.UTF_8)) {
            out.write(
                    "variant_key\tstatus\tquery_start\tquery_end\tquery_rule\tcovered_bases\tcoverage_fraction\tmean\tmin\tmax\n");
            for (Query q : queries) {
                long length = (long) q.end - q.start + 1;
                if (q.covered > length) throw new IOException("Coverage exceeds query length");
                String status = !contigs.containsKey(q.chrom) ? "CONTIG_NOT_INDEXED"
                        : q.covered == 0 ? "NO_COVERAGE" : "SCORED";
                out.write(q.key + "\t" + status + "\t" + q.start + "\t" + q.end + "\t" + q.rule + "\t" + q.covered
                        + "\t" + ((double) q.covered / length) + "\t"
                        + (q.covered > 0 ? Double.toString(q.sum / q.covered) : "") + "\t"
                        + (q.covered > 0 ? Double.toString(q.min) : "") + "\t"
                        + (q.covered > 0 ? Double.toString(q.max) : "") + "\n");
            }
        }
        System.out.println("[SCORE_BATCH_COMPLETE] queries=" + queries.size() + " blocks=" + selected
                + " decodedRecords=" + scanned);
        Map<String, Long> metrics = new LinkedHashMap<>();
        metrics.put("queries", (long) queries.size());
        metrics.put("blocks", selected);
        metrics.put("decodedRecords", scanned);
        return metrics;
    }
}
