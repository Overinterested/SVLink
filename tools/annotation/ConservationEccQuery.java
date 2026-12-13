import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.ecc.ECCInputOption;
import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** 按一基闭区间查询保守性评分，只解码与查询相交的块。 */
public final class ConservationEccQuery {
    /** 创建无实例状态的单区间查询工具。 */
    public ConservationEccQuery() {}

    /**
     * 根据范围表定位候选块，核对 ECC 选项后按覆盖碱基数加权，输出 JSON 摘要。
     * @param args ECC 路径、序列名、一基起点和终点，以及可选的参考组装，默认 {@code GRCh38}。
     * @throws IllegalArgumentException 参数个数、坐标或参考组装无效。
     * @throws Exception 资源或范围表读取、校验失败，或覆盖长度溢出。
     */
    public static void main(String[] args) throws Exception {
        if (args.length < 4 || args.length > 5)
            throw new IllegalArgumentException(
                    "Usage: ConservationEccQuery FILE CHROM START END [ASSEMBLY=GRCh38] (1-based inclusive)");
        CommandParser parser = new CommandParser().addOption(
                CommandOption.named("query").converter(String[].class).arity(4, 5).greedy(true).required(true).build());
        // 显式指定内部命令，避免把同名文件或帮助标志解释为选项。
        String[] command = new String[args.length + 1];
        command[0] = "query";
        System.arraycopy(args, 0, command, 1, args.length);
        String[] values = parser.parse(command).value("query");
        long start = Long.parseLong(values[2]), end = Long.parseLong(values[3]);
        if (start < 1 || end < start || end == Long.MAX_VALUE) throw new IllegalArgumentException("Invalid interval");
        ECCTable table = new ECCTable(values[0]);
        String assembly = values.length == 5 ? values[4] : "GRCh38";
        if (!Arrays.asList("GRCh37", "GRCh38", "T2T-CHM13v2.0").contains(assembly))
            throw new IllegalArgumentException("Unsupported assembly: " + assembly);
        if (!Collections.singletonList(assembly).equals(table.getMetas("resource.assembly"))
                || !table.getMetas("resource.schema").contains("conservation-score-v1"))
            throw new IOException("Expected " + assembly
                    + " conservation-score-v1 ECC; assembly metadata=" + table.getMetas("resource.assembly"));
        Map<String, String> contigs = table.getOptionValue("RESOURCE_RECORD_RANGES");
        if (contigs == null) throw new IOException("Contig range Options missing");
        String requested = values[1], chrom = requested;
        if (!contigs.containsKey(chrom))
            chrom = requested.startsWith("chr") ? requested.substring(3) : "chr" + requested;
        if (!contigs.containsKey(chrom)) {
            System.out.println("{\"assembly\":\"" + assembly
                    + "\",\"status\":\"CONTIG_NOT_INDEXED\",\"coveredBases\":0,\"mean\":null}");
            return;
        }
        long covered = 0, scanned = 0, selectedBlocks = 0;
        double weighted = 0, correction = 0, min = Double.POSITIVE_INFINITY, max = Double.NEGATIVE_INFINITY;
        ECCInputOption input = new ECCInputOption(table).clearFields().addFields("contig", "start", "end", "score");
        // 缺列时保留原记录布局，仍在实际访问缺失字段时报告错误。
        if (input.numOfFields() != 4) input = new ECCInputOption(table);
        try (ECCReader reader = input.instance();
                BufferedReader sidecar =
                        Files.newBufferedReader(Paths.get(values[0] + ".ranges.tsv"), StandardCharsets.UTF_8)) {
            if (!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(sidecar.readLine()))
                throw new IOException("Wrong range header");
            Map<String, String> blocks = table.getOptionValue("RESOURCE_BLOCK_RANGES");
            String line;
            BoxRecord row = reader.getRecord();
            long previousLast = -1;
            int contigIndex = row.indexOf("contig"), startIndex = row.indexOf("start");
            int endIndex = row.indexOf("end"), scoreIndex = row.indexOf("score");
            while ((line = sidecar.readLine()) != null) {
                String[] f = line.split("\t");
                if (f.length != 5) throw new IOException("Invalid range row");
                if (!f[0].equals(chrom) || Long.parseLong(f[1]) > end || Long.parseLong(f[2]) < start) continue;
                long first = Long.parseLong(f[3]), last = Long.parseLong(f[4]);
                if (first < 0 || last < first || first <= previousLast || last >= table.numOfRecords() || blocks == null
                        || !(first + "-" + last).equals(blocks.get(chrom + "#" + first)))
                    throw new IOException("Sidecar / Options block mismatch");
                previousLast = last;
                selectedBlocks++;
                reader.seek(first);
                for (long i = first; i <= last; i++) {
                    if (!reader.read(row) || !chrom.equals(row.get(contigIndex)))
                        throw new IOException("Unreadable/mixed contig score block");
                    scanned++;
                    long a = row.<Number>get(startIndex).longValue(), b = row.<Number>get(endIndex).longValue();
                    long bp = Math.max(0, Math.min(end, b) - Math.max(start, a) + 1);
                    if (bp == 0) continue;
                    double score = row.<Number>get(scoreIndex).doubleValue();
                    covered = Math.addExact(covered, bp);
                    min = Math.min(min, score);
                    max = Math.max(max, score);
                    double term = score * bp - correction, next = weighted + term;
                    correction = (next - weighted) - term;
                    weighted = next;
                }
            }
        }
        long length = end - start + 1;
        if (covered > length) throw new IOException("Overlapping score intervals or duplicate blocks");
        System.out.println("{\"assembly\":\"" + assembly + "\",\"status\":\"" + (covered > 0 ? "SCORED" : "NO_COVERAGE")
                + "\",\"queryBases\":" + length + ",\"coveredBases\":" + covered
                + ",\"coverageFraction\":" + ((double) covered / length)
                + ",\"mean\":" + (covered > 0 ? Double.toString(weighted / covered) : "null")
                + ",\"min\":" + (covered > 0 ? Double.toString(min) : "null")
                + ",\"max\":" + (covered > 0 ? Double.toString(max) : "null") + ",\"selectedBlocks\":" + selectedBlocks
                + ",\"scannedScoreRecords\":" + scanned + "}");
    }
}
