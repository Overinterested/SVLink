import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.nio.file.*;
import java.util.*;
import java.io.*;

/** Full ECC read, coordinate/sort checks and sidecar coverage before publication. */
public class VerifyResourceEcc {
    static long number(BoxRecord record, String key) { return ((Number)record.get(key)).longValue(); }
    static String text(BoxRecord record, String key) { return String.valueOf((Object)record.get(key)); }
    static int compare(long[] a, String ac, long[] b, String bc) {
        int c=Long.compare(a[0],b[0]); if(c!=0)return c;
        c=ac.compareTo(bc); if(c!=0)return c;
        c=Long.compare(a[1],b[1]); return c!=0?c:Long.compare(a[2],b[2]);
    }
    public static void main(String[] args) throws Exception {
        if(args.length<2||args.length>3)throw new IllegalArgumentException("Usage: VerifyResourceEcc FILE ASSEMBLY [EXPECTED_RECORDS]");
        Path file=Paths.get(args[0]), ranges=Paths.get(args[0]+".ranges.tsv");
        ECCTable table=new ECCTable(file.toFile());
        boolean assemblyInMetadata=false;
        for(String key:Arrays.asList("annotation.assembly","resource.assembly")) {
            List<String> values=table.getMetas(key);
            if(values!=null&&!values.isEmpty()) {
                assemblyInMetadata=true;
                if(!values.get(0).equals(args[1]))throw new IOException("ECC assembly mismatch: "+values);
            }
        }
        long count=0, blockStart=0, blockEnd=-1, min=Long.MAX_VALUE,max=Long.MIN_VALUE;
        String blockChrom=null, prevChrom=null;
        long[] prev=null;
        Map<String,String> contigRanges=table.getOptionValue("RESOURCE_RECORD_RANGES");
        if(contigRanges==null)throw new IOException("Missing RESOURCE_RECORD_RANGES ECC Option");
        LinkedHashMap<String,String> observed=new LinkedHashMap<>();
        try(ECCReader reader=new ECCReader(table); BufferedReader sidecar=Files.newBufferedReader(ranges)) {
            if(!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(sidecar.readLine()))throw new IOException("Unexpected range header");
            String line=sidecar.readLine();
            if(line==null)throw new IOException("Empty range index");
            String[] block=line.split("\t");
            blockChrom=block[0]; blockStart=Long.parseLong(block[3]);blockEnd=Long.parseLong(block[4]);
            BoxRecord row=reader.getRecord();
            while(reader.read(row)) {
                String chrom=text(row,"contig"); long start=number(row,"start"), end=number(row,"end");
                if(start<1||end<start)throw new IOException("Invalid ECC coordinate at row "+count);
                long[] current={number(row,"contig_rank"),start,end};
                if(prev!=null&&compare(prev,prevChrom,current,chrom)>0)throw new IOException("Unsorted ECC at row "+count);
                prev=current;prevChrom=chrom;
                String first=observed.containsKey(chrom)?observed.get(chrom).split("-",2)[0]:Long.toString(count);
                observed.put(chrom,first+"-"+count);
                if(!chrom.equals(blockChrom)||count<blockStart||count>blockEnd)throw new IOException("Range membership mismatch at row "+count);
                min=Math.min(min,start);max=Math.max(max,end);
                if(count==blockEnd) {
                    if(min!=Long.parseLong(block[1])||max!=Long.parseLong(block[2]))throw new IOException("Range coordinate bounds mismatch");
                    line=sidecar.readLine();min=Long.MAX_VALUE;max=Long.MIN_VALUE;
                    if(line!=null){block=line.split("\t");blockChrom=block[0];blockStart=Long.parseLong(block[3]);blockEnd=Long.parseLong(block[4]);if(blockStart!=count+1)throw new IOException("Range gap");}
                }
                count++;
            }
            if(count==0||count!=table.numOfRecords()||line!=null||count-1!=blockEnd)throw new IOException("ECC record count or range coverage mismatch");
            if(args.length==3&&count!=Long.parseLong(args[2].trim()))throw new IOException("Normalized input / ECC record count mismatch");
            if(!contigRanges.equals(observed))throw new IOException("Embedded contig ranges differ from records");
            Number savedCount=table.getOptionValue("RESOURCE_RECORD_COUNT");
            if(savedCount==null||savedCount.longValue()!=count)throw new IOException("Embedded record count mismatch");
        }
        try(ECCReader reader=new ECCReader(table)) {
            for(long position:new long[]{0,count/2,count-1}){reader.seek(position);BoxRecord row=reader.getRecord();if(!reader.read(row))throw new IOException("Seek failed: "+position);}
            for(Map.Entry<String,String> entry:contigRanges.entrySet()) {
                String[] positions=entry.getValue().split("-",2);
                long start=Long.parseLong(positions[0]),end=Long.parseLong(positions[1]);
                reader.clearLimit().seek(start);
                BoxRecord row=reader.getRecord();
                if(!reader.read(row)||!text(row,"contig").equals(entry.getKey()))throw new IOException("Contig seek start failed");
                reader.clearLimit().seek(end);
                if(!reader.read(row)||!text(row,"contig").equals(entry.getKey()))throw new IOException("Contig seek end failed");
            }
        }
        System.out.println("[ECC_VERIFIED] records="+count+" configuredAssembly="+args[1]+" assemblyMetadata="+(assemblyInMetadata?"present":"absent; see provenance.json")+" file="+file);
    }
}
