import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;

/** Write strict normalized intervals sorted externally; needs only ecc-alpha. */
public final class SortedIntervalEccBuilder {
    public static void main(String[] args) throws Exception {
        if(args.length!=4) throw new IllegalArgumentException("Usage: SortedIntervalEccBuilder OUTPUT NAME RELEASE ASSEMBLY (sorted rank-prefixed stdin)");
        ECCOutputOption option=new ECCOutputOption(args[0])
            .addMeta("resource.name",args[1]).addMeta("resource.release",args[2]).addMeta("resource.assembly",args[3])
            .addMeta("resource.coordinate_system","1-based-inclusive")
            .addMeta("resource.sorted_by","contig_rank,contig,start,end,source_record_id")
            .addField("contig",FieldType.string).addField("contig_rank",FieldType.int32)
            .addField("start",FieldType.int64).addField("end",FieldType.int64)
            .addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
        long count=0;
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8)); ECCWriter writer=option.instance()) {
            BoxRecord row=writer.getRecord();
            String line;
            while((line=reader.readLine())!=null) {
                String[] fields=line.split("\t",-1);
                if(fields.length!=6) throw new IOException("Expected rank + five normalized columns at row "+count);
                long start=Long.parseLong(fields[2]),end=Long.parseLong(fields[3]);
                if(start<1||end<start)throw new IOException("Invalid coordinate at "+count);
                row.set("contig",fields[1]);row.set("contig_rank",Integer.parseInt(fields[0]));
                row.set("start",start);row.set("end",end);row.set("source_record_id",fields[4]);row.set("attributes",fields[5]);
                writer.write(row);count++;
            }
        }
        if(count==0)throw new IOException("No records; refusing empty ECC");
        System.out.println("[INTERVAL_ECC_WRITTEN] records="+count);
    }
}
