import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Rewrites an ECC with contig record ranges embedded in its ECC Options. */
public final class AddEccRangeOptions {
    private static long number(BoxRecord row, String group, String field) {
        Object value = row.get(group, field);
        if (!(value instanceof Number)) throw new IllegalArgumentException("Field is not numeric: " + group + "." + field);
        return ((Number)value).longValue();
    }
    private static String text(BoxRecord row, String group, String field) {
        return String.valueOf((Object)row.get(group, field));
    }
    private static String lookupGroup(ECCTable table, String field) {
        for (edu.sysu.pmglab.ecc.field.FieldMeta meta : table.getFields()) {
            if (meta.simpleName().equals(field)) return meta.groupName();
        }
        return null;
    }
    private static int compare(int rank, String chrom, long start, long end, int prevRank, String prevChrom, long prevStart, long prevEnd) {
        int result = Integer.compare(rank, prevRank); if (result != 0) return result;
        result = chrom.compareTo(prevChrom); if (result != 0) return result;
        result = Long.compare(start, prevStart); if (result != 0) return result;
        return Long.compare(end, prevEnd);
    }
    private static void copyRecord(BoxRecord source, BoxRecord target) { target.setFrom(source, true); }

    public static void main(String[] args) throws Exception {
        if(args.length==2&&args[0].equals("inspect")) {
            ECCTable table=new ECCTable(args[1]);
            System.out.println("records="+table.numOfRecords());
            Map<String,String> map=table.getOptionValue("RESOURCE_RECORD_RANGES");
            if(map==null)throw new IOException("Missing RESOURCE_RECORD_RANGES");
            for(Map.Entry<String,String> entry:map.entrySet())System.out.println(entry.getKey()+"\t"+entry.getValue());
            return;
        }
        if (args.length != 3) throw new IllegalArgumentException("Usage: AddEccRangeOptions INPUT OUTPUT BLOCK_SIZE");
        Path input=Paths.get(args[0]), output=Paths.get(args[1]);
        int blockSize=Integer.parseInt(args[2]);
        if(blockSize<1)throw new IllegalArgumentException("BLOCK_SIZE must be positive");
        if (Files.exists(output)) throw new IOException("Output already exists: " + output);
        ECCTable table=new ECCTable(input.toFile());
        String contigGroup=lookupGroup(table,"contig"), rankGroup=lookupGroup(table,"contig_rank");
        String startGroup=lookupGroup(table,"start"), endGroup=lookupGroup(table,"end");
        if (contigGroup==null||rankGroup==null||startGroup==null||endGroup==null)
            throw new IOException("ECC must contain contig, contig_rank, start and end fields");
        LinkedHashMap<String,String> ranges=new LinkedHashMap<>(), contigRanges=new LinkedHashMap<>();
        Path sidecar=Paths.get(output.toString()+".ranges.tsv");
        Files.createDirectories(output.toAbsolutePath().getParent());
        ECCOutputOption option=new ECCOutputOption(output.toFile());
        try (ECCReader reader=new ECCReader(table);
             BufferedWriter rangeWriter=Files.newBufferedWriter(sidecar, StandardCharsets.UTF_8)) {
            option.addFields(table.getFields()).addMetas(table.getMetas());
            for(ECCOptionItem item:table.getOptions()) {
                if(!Arrays.asList("RESOURCE_RECORD_RANGES","RESOURCE_BLOCK_RANGES","RESOURCE_RECORD_COUNT").contains(item.key()))option.addOption(item);
            }
            option.addMeta("resource.record_range_option", "RESOURCE_RECORD_RANGES");
            option.addMeta("resource.record_range_format", "record_start-record_end; zero-based inclusive");
            option.addMeta("resource.sorted_by", "contig_rank,contig,start,end");
            BoxRecord row=reader.getRecord();
            rangeWriter.write("contig\trange_start\trange_end\trecord_start\trecord_end\n");
            long position=0, blockStart=-1, blockEnd=-1, minStart=Long.MAX_VALUE, maxEnd=Long.MIN_VALUE;
            String current=null; int blockCount=0;
            long contigStart=0;
            String previousChrom=""; int previousRank=-1; long previousStart=-1, previousEnd=-1;
            while(reader.read(row)) {
                String chrom=text(row,contigGroup,"contig"); int rank=(int)number(row,rankGroup,"contig_rank");
                long start=number(row,startGroup,"start"), end=number(row,endGroup,"end");
                if (start<1 || end<start) throw new IOException("Invalid coordinate at record " + position);
                if (position>0 && compare(rank,chrom,start,end,previousRank,previousChrom,previousStart,previousEnd)<0)
                    throw new IOException("ECC records are not sorted at record " + position + "; expected contig_rank,contig,start,end");
                if(position==0||!chrom.equals(previousChrom)) {
                    if(contigRanges.containsKey(chrom)) throw new IOException("Noncontiguous contig: "+chrom);
                    contigStart=position;
                    contigRanges.put(chrom, position+"-"+position);
                } else {
                    contigRanges.put(chrom,contigStart+"-"+position);
                }
                if (current==null || !current.equals(chrom) || blockCount>=blockSize) {
                    if (current!=null) {
                        ranges.put(current + "#" + blockStart, blockStart + "-" + blockEnd);
                        rangeWriter.write(current+"\t"+minStart+"\t"+maxEnd+"\t"+blockStart+"\t"+blockEnd+"\n");
                    }
                    current=chrom; blockStart=position; blockCount=0;
                    minStart=Long.MAX_VALUE; maxEnd=Long.MIN_VALUE;
                }
                minStart=Math.min(minStart,start); maxEnd=Math.max(maxEnd,end); blockEnd=position; blockCount++;
                previousRank=rank; previousChrom=chrom; previousStart=start; previousEnd=end; position++;
            }
            if (current!=null) {
                ranges.put(current+"#"+blockStart, blockStart+"-"+blockEnd);
                rangeWriter.write(current+"\t"+minStart+"\t"+maxEnd+"\t"+blockStart+"\t"+blockEnd+"\n");
            }
            if (position==0) throw new IOException("Cannot add range options to empty ECC");
            option.addOption(new ECCOptionItem("RESOURCE_RECORD_RANGES", FieldType.stringMap, contigRanges));
            option.addOption(new ECCOptionItem("RESOURCE_BLOCK_RANGES", FieldType.stringMap, ranges));
            option.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT", position));
            ECCWriter writer=option.instance();
            try (ECCReader copyReader=new ECCReader(table)) {
                BoxRecord source=copyReader.getRecord(), target=writer.getRecord();
                while(copyReader.read(source)) { copyRecord(source,target); writer.write(target); }
            } finally { writer.close(); }
        }
        System.out.println("[ECC_RANGE_OPTIONS] records="+table.numOfRecords()+" blocks="+ranges.size()+" output="+output);
    }
}
