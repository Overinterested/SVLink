import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** GWAS native columns; externally sorted input, bounded streaming writer. */
public final class GwasCatalogEccBuilder {
    private static boolean missing(String v) {
        return v.isEmpty() || v.equals(".") || v.equalsIgnoreCase("NA")
            || v.equalsIgnoreCase("NR") || v.equalsIgnoreCase("N/A");
    }
    private static Object convert(String v, String type) {
        switch(type) {
            case "string": return v;
            case "int8": return missing(v) ? Byte.MIN_VALUE : Byte.parseByte(v);
            case "int64": return missing(v) ? Long.MIN_VALUE : Long.parseLong(v);
            case "float64":
                if(missing(v))return Double.NaN;
                double d=Double.parseDouble(v);
                if(!Double.isFinite(d))throw new IllegalArgumentException("Nonfinite float64");
                return d;
            default: throw new IllegalArgumentException("Unsupported GWAS type: "+type);
        }
    }
    public static void main(String[] args) throws Exception {
        if(args.length<3||args.length>4)throw new IllegalArgumentException("Usage: GwasCatalogEccBuilder OUTPUT RELEASE SCHEMA.tsv [GRCh38|GRCh37]");
        String assembly=args.length==4?args[3]:"GRCh38";
        if(!assembly.equals("GRCh38")&&!assembly.equals("GRCh37"))throw new IllegalArgumentException("Unsupported assembly");
        List<String[]> schema=new ArrayList<>();
        for(String line:Files.readAllLines(Paths.get(args[2]),StandardCharsets.UTF_8)) {
            String[] f=line.split("\t",-1);
            if(f.length!=5)throw new IOException("Invalid GWAS schema");
            schema.add(f);
        }
        ECCOutputOption option=new ECCOutputOption(args[0])
            .addMeta("resource.name","GWAS_Catalog").addMeta("resource.release",args[1])
            .addMeta("resource.assembly",assembly).addMeta("resource.schema","gwas-catalog-columns-v2")
            .addMeta("resource.annotation_kind","point")
            .addMeta("resource.coordinate_system","1-based-inclusive")
            .addMeta("resource.sorted_by","contig_rank,contig,start,end,source_record_id")
            .addMeta("resource.contig_order","1,2,...,22,X,Y,MT")
            .addMeta("resource.missing_integer","type-specific MIN_VALUE; exact source token in SourceText")
            .addMeta("resource.missing_float","NaN; exact source token in SourceText")
            .addMeta("resource.float_precision","float64 numeric projection; exact source token in SourceText; P-VALUE stays string")
            .addField("Index","contig",FieldType.string).addField("Index","contig_rank",FieldType.int8)
            .addField("Index","start",FieldType.int32).addField("Index","end",FieldType.int32)
            .addField("Identity","source_record_id",FieldType.string)
            .addField("Identity","source_row",FieldType.int64).addField("Identity","association_id",FieldType.string)
            .addField("Identity","locus_index",FieldType.int32).addField("Identity","loci_count",FieldType.int32);
        LinkedHashMap<String,String> fieldMap=new LinkedHashMap<>();
        for(String[] f:schema) {
            option.addField(f[1],f[2],FieldType.valueOf(f[3]));
            if(!f[4].isEmpty())option.addField("SourceText",f[4],FieldType.string);
            fieldMap.put(f[0],f[1]+"."+f[2]+":"+f[3]+(f[4].isEmpty()?"":";raw=SourceText."+f[4]));
        }
        option.addOption(new ECCOptionItem("GWAS_FIELD_SCHEMA",FieldType.stringMap,fieldMap));
        if(assembly.equals("GRCh37"))option.addMeta("resource.source_assembly","GRCh38")
            .addMeta("resource.coordinate_projection","unique-reciprocal-one-base; GRCh38 to GRCh37; no allele equivalence")
            .addMeta("resource.source_coordinate_fields","SOURCE_GRCH38_ prefix; original gene mapping and risk alleles are not recomputed");
        long count=0;int prevRank=-1,prevPos=-1;String prevContig="";
        try(BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
            ECCWriter writer=option.instance()) {
            BoxRecord row=writer.getRecord();String line;
            while((line=input.readLine())!=null) {
                String[] f=line.split("\t",-1);
                if(f.length!=9+schema.size())throw new IOException("GWAS stream column count mismatch at "+count);
                byte rank=Byte.parseByte(f[0]);String contig=f[1];int pos=Integer.parseInt(f[2]);
                if(pos<1||Integer.parseInt(f[3])!=pos)throw new IOException("Invalid point coordinate");
                if(rank<prevRank || (rank==prevRank && (!contig.equals(prevContig)||pos<prevPos)))
                    throw new IOException("GWAS input not sorted by contig,start at "+count);
                row.set("Index","contig",contig);row.set("Index","contig_rank",rank);
                row.set("Index","start",pos);row.set("Index","end",pos);
                row.set("Identity","source_record_id",f[4]);row.set("Identity","source_row",Long.parseLong(f[5]));
                row.set("Identity","association_id",f[6]);row.set("Identity","locus_index",Integer.parseInt(f[7]));
                row.set("Identity","loci_count",Integer.parseInt(f[8]));
                for(int i=0;i<schema.size();i++) {
                    String[] spec=schema.get(i);String value=f[9+i];
                    try { row.set(spec[1],spec[2],convert(value,spec[3])); }
                    catch(Exception e) { throw new IOException("source_row="+f[5]+" field="+spec[0],e); }
                    if(!spec[4].isEmpty())row.set("SourceText",spec[4],value);
                }
                writer.write(row);count++;prevRank=rank;prevContig=contig;prevPos=pos;
            }
        }
        if(count==0)throw new IOException("Refusing empty GWAS ECC");
        System.out.println("[GWAS_ECC_WRITTEN] records="+count+" nativeSourceColumns="+schema.size());
    }
}
