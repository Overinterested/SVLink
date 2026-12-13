package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.commandparser.OptionValues;
import edu.sysu.pmglab.commandparser.exception.ParameterException;
import edu.sysu.pmglab.ecc.ECCDesigner;
import edu.sysu.pmglab.ecc.ECCInputOption;
import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.toolkit.option.output.target.FileTarget;
import java.io.BufferedReader;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.LinkedHashMap;
import java.util.Map;

/** 逐行校验外部块边界表，为保守性评分 ECC 重建块索引选项。 */
public final class RepairConservationBlocks {
    /** 命令接受的两个位置参数。 */
    private static final String USAGE = "INPUT_ECC NEW_OUTPUT_ECC";

    /** 创建无实例状态的块索引修复工具。 */
    public RepairConservationBlocks() { }

    /**
     * 校验源 ECC 和同名范围表，写出含块索引的 ECC 及原范围表副本。
     * @param args 源 ECC 路径和目标 ECC 路径，按此顺序提供。
     * @throws IllegalArgumentException 命令参数数量或格式不正确。
     * @throws Exception 源数据、范围表、读写或产物校验失败。
     */
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException(USAGE);
        CommandParser parser = new CommandParser().addOption(CommandOption.named("paths")
                .converter(String[].class).arity(2).greedy(true).required(true).build());
        // 内部选项名使两个位置参数始终作为路径读取，包括与帮助标志同名的路径。
        OptionValues options;
        try {
            options = parser.parse("paths", args[0], args[1]);
        } catch (ParameterException error) {
            throw new IllegalArgumentException(USAGE, error);
        }
        if (options.isHelp()) throw new IllegalArgumentException(USAGE);
        String[] paths = options.value("paths");
        Path source = Paths.get(paths[0]);
        Path target = Paths.get(paths[1]);
        Path sidecar = Paths.get(paths[0] + ".ranges.tsv");
        Path copy = Paths.get(paths[1] + ".ranges.tsv");
        if(Files.exists(target)||Files.exists(copy))throw new IOException("Refusing to overwrite output");
        ECCTable table=new ECCTable(source.toFile());
        if(!table.getMetas("resource.schema").contains("conservation-score-v1"))throw new IOException("Not a conservation score resource");
        Map<String, String> blocks = new LinkedHashMap<>();
        Map<String, String> contigs = new LinkedHashMap<>();
        long records = table.numOfRecords();
        long count = 0, contigFirst = 0, previousEnd = 0;
        String previousContig = null;
        try(ECCReader reader=new ECCInputOption(table).clearFields().addFields("contig","start","end").instance();
            BufferedReader text=Files.newBufferedReader(sidecar,StandardCharsets.UTF_8)) {
            if(!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(text.readLine()))throw new IOException("Invalid sidecar header");
            BoxRecord row = reader.getRecord();
            int contigIndex = row.indexOf("contig");
            int startIndex = row.indexOf("start");
            int endIndex = row.indexOf("end");
            String line;
            while((line=text.readLine())!=null) {
                String[] f = line.split("\t", -1);
                if (f.length != 5) throw new IOException("Invalid sidecar row");
                long first = Long.parseLong(f[3]), last = Long.parseLong(f[4]);
                long min = Long.MAX_VALUE, max = 0;
                if (first != count || last < first || last >= records || last - first >= 65536) {
                    throw new IOException("Sidecar partition/block budget mismatch at " + count);
                }
                String contig = f[0];
                boolean newContig = !contig.equals(previousContig);
                if (newContig) previousEnd = 0;
                for (long i = first; i <= last; i++) {
                    if (!reader.read(row) || !contig.equals(row.get(contigIndex))) {
                        throw new IOException("Sidecar contig mismatch at " + i);
                    }
                    long start = row.<Number>get(startIndex).longValue();
                    long end = row.<Number>get(endIndex).longValue();
                    if (start <= previousEnd || end < start) throw new IOException("Invalid/overlapping score at " + i);
                    if (newContig) {
                        if (contigs.containsKey(contig)) throw new IOException("Repeated contig");
                        contigFirst = first;
                        newContig = false;
                    }
                    previousEnd = end;
                    min = Math.min(min, start);
                    max = Math.max(max, end);
                    count++;
                }
                if(min!=Long.parseLong(f[1])||max!=Long.parseLong(f[2]))throw new IOException("Sidecar genomic bounds mismatch at "+first);
                previousContig = contig;
                contigs.put(contig,contigFirst+"-"+last);
                blocks.put(contig+"#"+first,first+"-"+last);
                if(blocks.size()>1000000)throw new IOException("Block count budget exceeded");
            }
            if(count==0||count!=records||reader.read(row))throw new IOException("Sidecar count mismatch");
        }
        if(!contigs.equals(table.getOptionValue("RESOURCE_RECORD_RANGES")))throw new IOException("Embedded contig partition mismatch");
        ECCDesigner designer=new ECCDesigner().addMetas(table.getMetas()).addDataBlocks(table.getHeaders());
        for(ECCOptionItem item:table.getOptions())if(!item.key().equals("RESOURCE_BLOCK_RANGES"))designer.addOption(item);
        designer.addOption(ECCOptionItem.of("RESOURCE_BLOCK_RANGES",blocks));
        designer.build().saveTo(new FileTarget(target.toFile()));
        ECCTable saved=new ECCTable(target.toFile());
        if(!blocks.equals(saved.getOptionValue("RESOURCE_BLOCK_RANGES"))||!EccCoordinateIndex.samePayload(source,target))throw new IOException("Saved Options/payload verification failed");
        Files.copy(sidecar,copy);
        System.out.println("[SCORE_BLOCK_OPTIONS_REPAIRED] records="+count+" blocks="+blocks.size()+" compressedPayloadIdentical=true");
    }
}
