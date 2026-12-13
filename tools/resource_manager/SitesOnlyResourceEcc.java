import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.lang.reflect.Method;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.*;

/** Immutable sequential derived resource; no coordinate changes or sorting. */
public final class SitesOnlyResourceEcc {
    static Method clean,parse;
    static String transform(String raw,String mode) throws Exception {
        if(mode.equals("vcf")) {
            String safe=(String)clean.invoke(null,raw);
            String[] p=safe.trim().split("\\s+",4+8+1);
            if(p.length!=12||!p[1].matches("\\d+")||!p[2].matches("\\d+")||!p[5].matches("\\d+"))
                throw new IllegalArgumentException("Expected wrapper and exactly eight source VCF columns");
            return safe;
        }
        if(!mode.equals("ccre"))throw new IllegalArgumentException("Mode must be vcf or ccre");
        Map<?,?> attrs=(Map<?,?>)parse.invoke(null,raw);
        if(!attrs.containsKey("cCREClass"))throw new IllegalArgumentException("Expected verified cCRE BED9+1");
        return AuditResourceEcc.json(attrs);
    }
    public static void main(String[] args) throws Exception {
        if(args.length!=4)throw new IllegalArgumentException("Usage: SitesOnlyResourceEcc write|verify INPUT OUTPUT vcf|ccre");
        Class<?> parser=Class.forName("edu.sysu.pmglab.sdfa.command.AnnotateEccProgram");
        clean=parser.getDeclaredMethod("sitesOnlyAttributes",String.class);clean.setAccessible(true);
        parse=parser.getDeclaredMethod("parseAttributes",String.class);parse.setAccessible(true);
        ECCTable table=new ECCTable(args[1]);Path target=Paths.get(args[2]);
        FieldMeta attrs=AuditResourceEcc.field(table,"attributes"),c=AuditResourceEcc.field(table,"contig"),
            s=AuditResourceEcc.field(table,"start"),e=AuditResourceEcc.field(table,"end");
        if(attrs==null||c==null||s==null||e==null)throw new IllegalArgumentException("Unsupported schema");
        if(args[0].equals("verify")) {
            ECCTable derived=new ECCTable(target.toFile());
            if(derived.numOfRecords()!=table.numOfRecords())throw new IllegalStateException("Count mismatch");
            long count=0;
            try(ECCReader a=new ECCReader(table);ECCReader b=new ECCReader(derived)) {
                BoxRecord x=a.getRecord(),y=b.getRecord();
                while(a.read(x)) {
                    if(!b.read(y))throw new IllegalStateException("Truncated output");
                    for(FieldMeta f:table.getFields()) {
                        Object expected=f.equals(attrs)?transform(String.valueOf((Object)x.get(f)),args[3]):x.get(f);
                        if(!Objects.equals(expected,y.get(f)))throw new IllegalStateException("Field mismatch at record "+count+" field="+f.fullName());
                    }
                    count++;
                }
                if(b.read(y))throw new IllegalStateException("Extra output record");
            }
            System.out.println("[DERIVED_CONTENT_VERIFIED] records="+count);return;
        }
        if(!args[0].equals("write")||Files.exists(target))throw new IllegalArgumentException("Invalid mode or output exists");
        ECCOutputOption option=new ECCOutputOption(target.toFile()).addFields(table.getFields()).addMetas(table.getMetas());
        for(ECCOptionItem item:table.getOptions())if(!Arrays.asList("RESOURCE_RECORD_RANGES","RESOURCE_BLOCK_RANGES","RESOURCE_RECORD_COUNT").contains(item.key()))option.addOption(item);
        option.addMeta("resource.derived_attributes",args[3].equals("vcf")?"embedded-vcf-fixed-eight-columns-v1":"ccre-bed9plus1-json-v1");
        Map<String,String> ranges=new LinkedHashMap<>(),blocks=new LinkedHashMap<>();Set<String> seen=new HashSet<>();
        long count=0,first=0,blockFirst=0,prevStart=0,prevEnd=0,removed=0,originalChars=0,derivedChars=0;
        String previous=null;
        try(ECCReader reader=new ECCReader(table);ECCWriter writer=option.instance()) {
            BoxRecord row=reader.getRecord(),out=writer.getRecord();
            while(reader.read(row)) {
                String chrom=String.valueOf((Object)row.get(c));long start=AuditResourceEcc.integer(row.get(s)),end=AuditResourceEcc.integer(row.get(e));
                if(start<0||end<start)throw new IllegalStateException("Invalid coordinate");
                if(!chrom.equals(previous)) {
                    if(!seen.add(chrom))throw new IllegalStateException("Contig reappeared");
                    if(previous!=null)blocks.put(previous+"#"+blockFirst,blockFirst+"-"+(count-1));
                    first=count;blockFirst=count;
                }else {
                    if(start<prevStart||start==prevStart&&end<prevEnd)throw new IllegalStateException("Unsorted source");
                    if(count-blockFirst==8192){blocks.put(chrom+"#"+blockFirst,blockFirst+"-"+(count-1));blockFirst=count;}
                }
                String raw=String.valueOf((Object)row.get(attrs)),safe=transform(raw,args[3]);
                originalChars+=raw.length();derivedChars+=safe.length();if(!raw.equals(safe))removed++;
                out.setFrom(row,true);out.set(attrs,safe);writer.write(out);
                ranges.put(chrom,first+"-"+count);previous=chrom;prevStart=start;prevEnd=end;count++;
                if(count%100000==0)System.out.println("[DERIVED_PROGRESS] records="+count);
            }
            if(count==0||count!=table.numOfRecords())throw new IllegalStateException("Invalid count");
            blocks.put(previous+"#"+blockFirst,blockFirst+"-"+(count-1));
            writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_RANGES",ranges));
            writer.addOption(ECCOptionItem.of("RESOURCE_BLOCK_RANGES",blocks));
            writer.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",count));
        }
        Map<String,Object> stats=new LinkedHashMap<>();stats.put("records",count);stats.put("changedAttributes",removed);
        stats.put("sourceAttributeChars",originalChars);stats.put("derivedAttributeChars",derivedChars);
        stats.put("coordinateChanges",0);stats.put("genotypeColumnsIncluded",false);
        Files.write(Paths.get(args[2]+".stats.json"),(AuditResourceEcc.json(stats)+"\n").getBytes(StandardCharsets.UTF_8));
        System.out.println("[DERIVED_WRITTEN] records="+count+" output="+target);
    }
}
