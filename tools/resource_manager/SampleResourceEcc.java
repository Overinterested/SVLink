import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.*;

/** Bounded exact reference payload examples, not a full attribute or query audit. */
public final class SampleResourceEcc {
    public static void main(String[] args) throws Exception {
        if(args.length!=2)throw new IllegalArgumentException("Usage: SampleResourceEcc INPUT OUTPUT_JSONL");
        Path target=Paths.get(args[1]);
        ECCTable table=new ECCTable(args[0]);
        if(table.numOfRecords()==0)throw new IllegalArgumentException("Empty ECC");
        SortedSet<Long> indices=new TreeSet<>();
        for(int i=0;i<Math.min(3L,table.numOfRecords());i++)indices.add((long)i);
        indices.add(table.numOfRecords()/2);indices.add(table.numOfRecords()-1);
        Map<String,String> ranges=table.getOptionValue("RESOURCE_RECORD_RANGES");
        if(ranges!=null)for(String range:ranges.values()){
            if(indices.size()>=12)break;
            indices.add(Long.parseLong(range.split("-")[0]));
        }
        List<String> names=new ArrayList<>();
        for(FieldMeta field:table.getFields())names.add(field.fullName());
        try(ECCReader reader=new ECCReader(table);BufferedWriter out=Files.newBufferedWriter(target,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW)){
            BoxRecord row=reader.getRecord();
            for(long index:indices){
                reader.clearLimit().seek(index);
                if(!reader.read(row))throw new IOException("Unreadable record: "+index);
                Map<String,Object> values=new LinkedHashMap<>();
                for(FieldMeta field:table.getFields()){
                    Object value=row.get(field);
                    values.put(field.fullName(),value instanceof Number||value instanceof Boolean?value:value==null?null:value.toString());
                }
                Map<String,Object> record=new LinkedHashMap<>();
                record.put("sourcePath",args[0]);record.put("recordIndex",index);record.put("fields",values);
                out.write(AuditResourceEcc.json(record));out.newLine();
            }
        }
        System.out.println("[SAMPLED] records="+indices.size()+" output="+target);
    }
}
