import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.toolkit.processor.ECCSorter;
import java.nio.file.*;
import java.util.*;

/** Full-field ECCSorter, then a projected range scan and a streaming full-field copy. */
public final class RepairResourceEcc {
    static final Set<String> INDEX_OPTIONS=new HashSet<>(Arrays.asList(
        "RESOURCE_RECORD_RANGES","RESOURCE_BLOCK_RANGES","RESOURCE_RECORD_COUNT"));
    static final class Key implements Comparable<Key> {
        final long rank,start,end; final String contig;
        Key(BoxRecord row, FieldMeta c, FieldMeta s, FieldMeta e, FieldMeta r) {
            rank=r==null?0:AuditResourceEcc.integer(row.get(r));
            contig=String.valueOf((Object)row.get(c));
            start=AuditResourceEcc.integer(row.get(s)); end=AuditResourceEcc.integer(row.get(e));
        }
        public int compareTo(Key b) {
            int n=Long.compare(rank,b.rank); if(n!=0)return n;
            n=contig.compareTo(b.contig); if(n!=0)return n;
            n=Long.compare(start,b.start); return n!=0?n:Long.compare(end,b.end);
        }
    }
    static ECCOutputOption output(ECCTable table, Path path) {
        ECCOutputOption out=new ECCOutputOption(path.toFile()).addFields(table.getFields()).addMetas(table.getMetas());
        for(ECCOptionItem item:table.getOptions()) if(!INDEX_OPTIONS.contains(item.key()))out.addOption(item);
        return out;
    }
    public static void main(String[] args) throws Exception {
        if(args.length!=4)throw new IllegalArgumentException("Usage: RepairResourceEcc INPUT OUTPUT sort|options THREADS");
        Path input=Paths.get(args[0]), target=Paths.get(args[1]);
        if(Files.exists(target))throw new IllegalArgumentException("Output exists");
        ECCTable table=new ECCTable(input.toFile());
        FieldMeta c=AuditResourceEcc.field(table,"contig"),s=AuditResourceEcc.coordinate(table,"start","startPos"),
            e=AuditResourceEcc.coordinate(table,"end","endPos"),r=AuditResourceEcc.field(table,"contig_rank");
        if(c==null||s==null||e==null||table.numOfRecords()==0)throw new IllegalArgumentException("Nonempty interval ECC required");
        Path sorted=target.resolveSibling("sorted.unindexed.ecc");
        boolean sort=args[2].equals("sort");
        if(!sort&&!args[2].equals("options"))throw new IllegalArgumentException("Unknown repair mode");
        if(sort) {
            List<FieldMeta> keys=new ArrayList<>(Arrays.asList(c,s,e)); if(r!=null)keys.add(r);
            System.out.println("[ECCSORT] contig order="+(r==null?"lexical":"stored contig_rank, then lexical")+"; startPos,endPos ascending; heap="+Runtime.getRuntime().maxMemory());
            // One projection bucket keeps full-key ordering; sort keys can grow with record count.
            ECCSorter.setInput(new ECCInputOption(table)).compareWiths(keys)
                .setOutput(output(table,sorted)).tagBy(row->0)
                .valueBy(row->new Key(row,c,s,e,r),key->0).submit(Integer.parseInt(args[3]));
            table=new ECCTable(sorted.toFile());
        }
        Map<String,String> ranges=new LinkedHashMap<>(),blocks=new LinkedHashMap<>();
        Map<String,Long> ranks=new HashMap<>(); Set<String> seen=new HashSet<>();
        ECCInputOption projected=new ECCInputOption(table).clearFields().addFields(c,s,e);
        if(r!=null)projected.addField(r);
        long count=0,first=0,blockStart=0; String prev=null; Key previous=null;
        try(ECCReader reader=projected.instance()) {
            BoxRecord row=reader.getRecord();
            while(reader.read(row)) {
                Key key=new Key(row,c,s,e,r);
                if(key.start<0||key.end<key.start)throw new IllegalStateException("Invalid coordinate at "+count);
                boolean changed=!key.contig.equals(prev);
                if(changed) {
                    if(!seen.add(key.contig))throw new IllegalStateException("Repeated contig at "+count);
                    if(prev!=null)blocks.put(prev+"#"+blockStart,blockStart+"-"+(count-1));
                    if(r!=null&&previous!=null&&key.compareTo(previous)<0)throw new IllegalStateException("Contig order at "+count);
                    first=count; blockStart=count;
                } else {
                    if(key.start<previous.start||key.start==previous.start&&key.end<previous.end)throw new IllegalStateException("Position order at "+count);
                    if(count-blockStart==8192){blocks.put(prev+"#"+blockStart,blockStart+"-"+(count-1));blockStart=count;}
                }
                if(r!=null&&ranks.putIfAbsent(key.contig,key.rank)!=null&&ranks.get(key.contig)!=key.rank)
                    throw new IllegalStateException("Inconsistent contig rank");
                ranges.put(key.contig,first+"-"+count); previous=key;prev=key.contig;count++;
            }
        }
        if(count==0||count!=table.numOfRecords())throw new IllegalStateException("Count mismatch");
        blocks.put(prev+"#"+blockStart,blockStart+"-"+(count-1));
        ECCOutputOption option=output(table,target);
        option.addOption(ECCOptionItem.of("RESOURCE_RECORD_RANGES",ranges))
            .addOption(ECCOptionItem.of("RESOURCE_BLOCK_RANGES",blocks))
            .addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",count));
        option.addMeta("resource.record_range_format","0-based-inclusive record indices");
        try(ECCReader reader=new ECCReader(table);ECCWriter writer=option.instance()) {
            BoxRecord row=reader.getRecord(),out=writer.getRecord(); long copied=0;
            while(reader.read(row)){out.setFrom(row,true);writer.write(out);copied++;}
            if(copied!=count)throw new IllegalStateException("Copied count mismatch");
        }
        if(sort)Files.delete(sorted);
        System.out.println("[REPAIRED] records="+count+" contigs="+ranges.size()+" mode="+args[2]);
    }
}
