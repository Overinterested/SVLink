import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.util.*;

/** Deliberate invalid ECCs for the independent audit's regression tests. */
public final class EccAuditFixture {
    public static void main(String[] args) throws Exception {
        if(args[1].equals("multiset")) {
            Map<String,Integer> values=new HashMap<>();
            for(int i:new int[]{0,2})try(ECCReader reader=new ECCReader(new ECCTable(args[i]))) {
                BoxRecord row=reader.getRecord();
                while(reader.read(row)) {
                    String text=row.toMap().toString();values.put(text,values.getOrDefault(text,0)+(i==0?1:-1));
                }
            }
            for(int count:values.values())if(count!=0)throw new IllegalStateException("Records or duplicate counts changed");
            return;
        }
        if (args[1].equals("compare")) {
            try (ECCReader a=new ECCReader(new ECCTable(args[0])); ECCReader b=new ECCReader(new ECCTable(args[2]))) {
                BoxRecord x=a.getRecord(), y=b.getRecord();
                while(a.read(x)) if(!b.read(y)||!x.toMap().equals(y.toMap())) throw new IllegalStateException("Copied fields differ");
                if(b.read(y)) throw new IllegalStateException("Copied record count differs");
            }
            return;
        }
        String mode=args[1];
        boolean lookup=mode.equals("lookup");
        ECCOutputOption option=new ECCOutputOption(args[0]).addMeta("resource.release", "fixture-v1")
            .addMeta("resource.published_at", "2026-10-01");
        if (lookup) {
            option.addMeta("resource.schema","lookup-source-json-v1")
                .addField("Identity","key",FieldType.string).addField("Source","attributes",FieldType.string);
        } else option.addField("Index","contig",FieldType.string).addField("Index","contig_rank",FieldType.int32)
            .addField("Index",mode.equals("aliases")?"startPos":"start",FieldType.int64).addField("Index",mode.equals("aliases")?"endPos":"end",FieldType.int64)
            .addField("Source","attributes",FieldType.string);
        Map<String,String> ranges=new LinkedHashMap<>();
        ranges.put("chr1","0-2");ranges.put("chr2","3-3");
        if (mode.equals("wrong-range")) ranges.put("chr1","0-1");
        try (ECCWriter writer=option.instance()) {
            BoxRecord row=writer.getRecord();
            for (int i=0;i<4;i++) {
                if (lookup) row.set("Identity","key","gene"+i);
                else {
                    row.set("Index","contig",i==3 ? (mode.equals("reappear") ? "chr1" : "chr2") : i==2 && mode.equals("reappear") ? "chr2" : "chr1");
                    row.set("Index","contig_rank",mode.equals("reappear")?(i==2?1:0):i==3 ? (mode.equals("rank") ? -1 : mode.equals("same-rank") ? 0 : 1) : 0);
                    row.set("Index",mode.equals("aliases")?"startPos":"start",i==2 && mode.equals("start") ? 0L : 1L);
                    row.set("Index",mode.equals("aliases")?"endPos":"end",i==2 && mode.equals("end") ? 1L : 2L);
                }
                row.set("Source","attributes","{\"largeUnselectedPayload\":true}");
                writer.write(row);
            }
            if (!mode.equals("missing-range") && !lookup) writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_RANGES",ranges));
            writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT", mode.equals("count") ? 3L : 4L));
        }
    }
}
