import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;

/** Source-keyed tables, without invented genomic coordinates. */
public final class LookupEccBuilder {
    public static void main(String[] args) throws Exception {
        if(args.length==4 && args[0].equals("build")) {
            ECCOutputOption option=new ECCOutputOption(args[1])
                .addMeta("resource.name",args[2]).addMeta("resource.release",args[3])
                .addMeta("resource.assembly","Independent").addMeta("resource.schema","lookup-source-json-v1")
                .addField("Identity","key",FieldType.string).addField("Identity","source_row",FieldType.int64)
                .addField("Source","attributes",FieldType.string);
            long count=0;
            try(BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));ECCWriter writer=option.instance()) {
                BoxRecord row=writer.getRecord();String line;
                while((line=input.readLine())!=null) {
                    String[] f=line.split("\t",-1);
                    if(f.length!=3||f[0].isEmpty())throw new IOException("Invalid lookup source row");
                    row.set("Identity","key",f[0]);row.set("Identity","source_row",Long.parseLong(f[1]));row.set("Source","attributes",f[2]);
                    writer.write(row);count++;
                }
                if(count==0)throw new IOException("Empty lookup source");
                writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",count));
            }
            System.out.println("[LOOKUP_ECC_WRITTEN] records="+count);
        }else if(args.length==3 && args[0].equals("verify")) {
            ECCTable table=new ECCTable(args[1]);long expected=Long.parseLong(args[2]),count=0;
            try(ECCReader reader=new ECCReader(table)) {
                BoxRecord row=reader.getRecord();while(reader.read(row)) {
                    if(String.valueOf((Object)row.get("Identity","key")).isEmpty())throw new IOException("Empty lookup key");
                    count++;
                }
                if(count!=expected||count!=table.numOfRecords())throw new IOException("Lookup count mismatch");
                for(long index:new long[]{0,count/2,count-1}) {
                    reader.clearLimit().seek(index);if(!reader.read(row))throw new IOException("Lookup seek failed");
                }
            }
            System.out.println("[LOOKUP_ECC_VERIFIED] records="+count);
        }else throw new IllegalArgumentException("Usage: LookupEccBuilder build FILE NAME RELEASE | verify FILE COUNT");
    }
}
