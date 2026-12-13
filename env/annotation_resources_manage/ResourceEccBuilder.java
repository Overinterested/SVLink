import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Fixed, typed writer. Input is normalized and disk-sorted by the manager. */
public final class ResourceEccBuilder {
    static String decode(String s) {return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8);}
    public static void main(String[] args) throws Exception {
        if(args[0].equals("inspect")) {
            ECCTable t=new ECCTable(args[1]);
            System.out.println("records="+t.numOfRecords());
            Map<String,String> ranges=t.getOptionValue("RESOURCE_RECORD_RANGES");
            for(Map.Entry<String,String> e:ranges.entrySet())System.out.println(e.getKey()+"\t"+e.getValue());
            return;
        }
        List<String> fields=Files.readAllLines(Paths.get(args[1]),StandardCharsets.UTF_8);
        ECCOutputOption option=new ECCOutputOption(args[2])
            .addMeta("resource.name",args[3]).addMeta("resource.release",args[4]).addMeta("resource.assembly",args[5])
            .addMeta("resource.coordinate_system","1-based-inclusive").addMeta("resource.record_model",args[6])
            .addMeta("resource.sorted_by","contig_rank,start,end,source_line")
            .addMeta("resource.record_range_format","zero-based-inclusive")
            .addField("contig",FieldType.string).addField("contig_rank",FieldType.int32)
            .addField("start",FieldType.int32).addField("end",FieldType.int32)
            .addField("source_record_id",FieldType.string).addField("source_line",FieldType.int64);
        FieldType[] types=new FieldType[fields.size()];
        for(int i=0;i<types.length;i++) {
            String[] f=fields.get(i).split("\t",-1); types[i]=FieldType.valueOf(f[1]);
            option.addField("Data","f"+i,types[i]);option.addMeta("resource.field.f"+i,decode(f[0]));
        }
        Map<String,String> ranges=new LinkedHashMap<>();long count=0,first=0;String prev=null;
        int previousRank=-1,previousStart=-1,previousEnd=-1;
        try(BufferedReader input=Files.newBufferedReader(Paths.get(args[0]),StandardCharsets.UTF_8);ECCWriter writer=option.instance()) {
            BoxRecord row=writer.getRecord();String line;
            while((line=input.readLine())!=null) {
                String[] f=line.split("\t",-1);
                if(f.length!=6+types.length)throw new IOException("Invalid normalized field count");
                int rank=Integer.parseInt(f[0]),start=Integer.parseInt(f[2]),end=Integer.parseInt(f[3]);String chrom=decode(f[1]);
                if(start<1||end<start||rank<previousRank||rank==previousRank&&(start<previousStart||start==previousStart&&end<previousEnd))throw new IOException("Unsorted or invalid coordinates");
                if(!chrom.equals(prev)) {
                    if(ranges.containsKey(chrom))throw new IOException("Noncontiguous contig");
                    if(prev!=null)ranges.put(prev,first+"-"+(count-1));first=count;
                }
                row.set("contig",chrom);row.set("contig_rank",rank);row.set("start",start);row.set("end",end);
                row.set("source_record_id",decode(f[4]));row.set("source_line",Long.parseLong(f[5]));
                for(int i=0;i<types.length;i++) {
                    String v=decode(f[6+i]); Object value;
                    switch(types[i]) {
                        case int32: value=Integer.valueOf(v); break;
                        case int64: value=Long.valueOf(v); break;
                        case float64: value=Double.valueOf(v); break;
                        default: value=v;
                    }
                    row.set("Data","f"+i,value);
                }
                writer.write(row);count++;prev=chrom;previousRank=rank;previousStart=start;previousEnd=end;
            }
            if(count==0)throw new IOException("Empty resource");
            ranges.put(prev,first+"-"+(count-1));
            writer.addOption(new ECCOptionItem("RESOURCE_RECORD_RANGES",FieldType.stringMap,ranges));
            writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",count));
        }
        // Verify actual decoded ECC values, not just the writer's input count.
        ECCTable table=new ECCTable(args[2]);
        Map<String,String> stored=table.getOptionValue("RESOURCE_RECORD_RANGES");
        if(table.numOfRecords()!=count||!ranges.equals(stored))throw new IOException("ECC range/count roundtrip mismatch");
        try(BufferedReader input=Files.newBufferedReader(Paths.get(args[0]),StandardCharsets.UTF_8);ECCReader reader=new ECCReader(table)) {
            BoxRecord row=reader.getRecord();String line;
            while((line=input.readLine())!=null) {
                if(!reader.read(row))throw new IOException("Truncated ECC");
                String[] f=line.split("\t",-1);
                if(!decode(f[1]).equals((Object)row.get("contig"))||((Number)row.get("start")).intValue()!=Integer.parseInt(f[2])||((Number)row.get("end")).intValue()!=Integer.parseInt(f[3])||!decode(f[4]).equals((Object)row.get("source_record_id"))||((Number)row.get("source_line")).longValue()!=Long.parseLong(f[5]))throw new IOException("ECC coordinate/identity mismatch");
                for(int i=0;i<types.length;i++) {
                    String v=decode(f[6+i]);Object actual=row.get("Data","f"+i);boolean match;
                    switch(types[i]) {
                        case int32: match=((Number)actual).intValue()==Integer.parseInt(v);break;
                        case int64: match=((Number)actual).longValue()==Long.parseLong(v);break;
                        case float64: match=Double.compare(((Number)actual).doubleValue(),Double.parseDouble(v))==0;break;
                        default: match=v.equals(actual);
                    }
                    if(!match)throw new IOException("ECC attribute roundtrip mismatch at f"+i);
                }
            }
            if(reader.read(row))throw new IOException("Extra ECC records");
        }
    }
}
