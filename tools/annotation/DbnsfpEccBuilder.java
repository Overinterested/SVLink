import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import edu.sysu.pmglab.container.array.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.math.BigDecimal;
import java.util.*;

/** Dedicated grouped dbNSFP writer. Input is externally sorted, never held in RAM. */
public final class DbnsfpEccBuilder {
    private static final int PREFIX = 6;
    private static long rows, halfUnderflows;
    private static boolean missing(String v) { return v.isEmpty() || v.equals("."); }
    private static long integral(String value) {
        return new BigDecimal(value).stripTrailingZeros().longValueExact();
    }

    private static Object convert(String value, FieldType type) {
        if (type == FieldType.string) return missing(value) ? "" : value;
        if (type == FieldType.int64) return missing(value) ? Long.MIN_VALUE : integral(value);
        String[] values = value.split(";", -1);
        if (type == FieldType.int64Array) {
            long[] out = new long[values.length];
            for (int i=0;i<out.length;i++) out[i]=missing(values[i])?Long.MIN_VALUE:integral(values[i]);
            return LongArray.wrap(out);
        }
        if (type == FieldType.int32Array) {
            int[] out = new int[values.length];
            for (int i=0;i<out.length;i++) {
                if (missing(values[i])) out[i]=Integer.MIN_VALUE;
                else {
                    long parsed=integral(values[i]);
                    if (parsed<Integer.MIN_VALUE || parsed>Integer.MAX_VALUE) throw new NumberFormatException("int32 overflow: "+values[i]);
                    out[i]=(int)parsed;
                }
            }
            return IntArray.wrap(out);
        }
        if (type == FieldType.float64Array) {
            double[] out = new double[values.length];
            for (int i=0;i<out.length;i++) {
                out[i]=missing(values[i])?Double.NaN:Double.parseDouble(values[i]);
                if (!missing(values[i]) && !Double.isFinite(out[i])) throw new IllegalArgumentException("Nonfinite numeric value: "+value);
            }
            return DoubleArray.wrap(out);
        }
        if (type == FieldType.float16Array) {
            float[] out = new float[values.length];
            for (int i=0;i<out.length;i++) {
                double exact=missing(values[i])?Double.NaN:Double.parseDouble(values[i]);
                if (!missing(values[i]) && (!Double.isFinite(exact) || Math.abs(exact)>65504))
                    throw new IllegalArgumentException("Value outside float16 range; update schema to float64Array: "+value);
                // Exact values are retained in the companion detail stream.
                if (exact!=0 && Math.abs(exact)<Math.pow(2,-25)) halfUnderflows++;
                out[i]=(float)exact;
            }
            return FloatArray.wrap(out);
        }
        throw new IllegalArgumentException("Unsupported type "+type);
    }

    private static void build(Path stage, String release, int threads, String assembly) throws Exception {
        // Wait for the producer before reading its schema files. The sort
        // process and Java consumer are launched concurrently by the shell.
        BufferedReader pipe=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8),1048576);
        String firstLine=pipe.readLine();
        if(firstLine==null) throw new IOException("No sorted records; inspect upstream normalization error");
        List<String[]> specs=new ArrayList<>();
        for(String s:Files.readAllLines(stage.resolve("schema.tsv"))) specs.add(s.split("\t",-1));
        String sourceHeader=Files.readAllLines(stage.resolve("header.tsv")).get(0);
        String[] names=sourceHeader.split("\t",-1);
        int chr=Arrays.asList(names).indexOf(assembly.equals("GRCh37")?"hg19_chr":"#chr"), pos=Arrays.asList(names).indexOf(assembly.equals("GRCh37")?"hg19_pos(1-based)":"pos(1-based)");
        int ref=Arrays.asList(names).indexOf("ref"), alt=Arrays.asList(names).indexOf("alt");
        ECCOutputOption option=new ECCOutputOption(stage.resolve("dbNSFP.ecc").toFile())
            .addMeta("resource.name","dbNSFP").addMeta("resource.release",release)
            .addMeta("resource.assembly",assembly).addMeta("resource.schema","dbnsfp-grouped-v4")
            .addMeta("resource.coordinate_system","1-based-inclusive")
            .addMeta("resource.missing_integer","type-specific MIN_VALUE")
            .addMeta("resource.missing_float","NaN")
            .addMeta("resource.exact_details","records.tsv.gz")
            .addField("Index","contig",FieldType.string)
            .addField("Index","contig_rank",FieldType.int32)
            .addField("Index","start",FieldType.int64)
            .addField("Index","end",FieldType.int64)
            .addField("Identity","source_row",FieldType.int64)
            .addField("Identity","record_id",FieldType.string);
        FieldType[] types=new FieldType[specs.size()];
        for(int i=0;i<types.length;i++) {
            String[] s=specs.get(i);
            types[i]=FieldType.valueOf(s[3]);
            option.addField(s[1],s[2],types[i]);
        }
        Process bgzip=new ProcessBuilder("bgzip","-@",String.valueOf(threads),"-c")
            .redirectOutput(stage.resolve("records.tsv.gz").toFile()).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        try (ECCWriter writer=option.instance();
             BufferedReader input=pipe;
             BufferedWriter detail=new BufferedWriter(new OutputStreamWriter(bgzip.getOutputStream(),StandardCharsets.UTF_8),1048576)) {
            detail.write("#chrom\tpos\tref\talt\tsource_row");
            for(int i=0;i<names.length;i++) if(i!=chr&&i!=pos&&i!=ref&&i!=alt) detail.write("\t"+names[i]);
            detail.newLine();
            BoxRecord record=writer.getRecord();
            int[] sourceIndices=new int[specs.size()], targetIndices=new int[specs.size()];
            for(int i=0;i<specs.size();i++) {
                sourceIndices[i]=PREFIX+Integer.parseInt(specs.get(i)[0]);
                targetIndices[i]=record.indexOf(specs.get(i)[1],specs.get(i)[2]);
            }
            String line=firstLine;
            while(line!=null) {
                String[] fields=line.split("\t",-1);
                if(fields.length!=PREFIX+names.length) throw new IOException("Sort stream column count mismatch");
                int rank=Integer.parseInt(fields[0]);
                long position=Long.parseLong(fields[2]), sourceRow=Long.parseLong(fields[5]);
                record.set("Index","contig",fields[1]);record.set("Index","contig_rank",rank);
                record.set("Index","start",position);record.set("Index","end",position);
                record.set("Identity","source_row",sourceRow);
                record.set("Identity","record_id",fields[1]+":"+position+":"+fields[3]+":"+fields[4]+":row"+sourceRow);
                for(int i=0;i<specs.size();i++) {
                    try { record.set(targetIndices[i],convert(fields[sourceIndices[i]],types[i])); }
                    catch(Exception e) { throw new IOException("source_row="+sourceRow+" field="+specs.get(i)[2]+" value="+fields[sourceIndices[i]]+": "+e.getMessage(),e); }
                }
                writer.write(record);
                detail.write(fields[PREFIX+chr]+"\t"+fields[PREFIX+pos]+"\t"+fields[PREFIX+ref]+"\t"+fields[PREFIX+alt]+"\t"+sourceRow);
                for(int i=0;i<names.length;i++) if(i!=chr&&i!=pos&&i!=ref&&i!=alt) detail.write("\t"+fields[PREFIX+i]);
                detail.newLine();
                rows++;
                if(rows%1000000==0) System.err.println("[dbNSFP ECC] "+rows+" records");
                line=input.readLine();
            }
        } catch(Throwable e) { bgzip.destroyForcibly();throw e; }
        if(bgzip.waitFor()!=0) throw new IOException("bgzip failed");
        if(rows==0) throw new IOException("Empty ECC build");
        Files.write(stage.resolve("ecc-stats.json"),
            ("{\"records\":"+rows+",\"float16UnderflowCandidates\":"+halfUnderflows+"}\n").getBytes(StandardCharsets.UTF_8));
        System.out.println("[ECC_WRITTEN] records="+rows+" float16UnderflowCandidates="+halfUnderflows);
    }

    private static void verify(Path stage, long expected, String assembly) throws Exception {
        ECCTable table=new ECCTable(stage.resolve("dbNSFP.ecc").toFile());
        if(!table.getMetas("resource.assembly").contains(assembly)) throw new IOException("Assembly metadata mismatch");
        long count=0,first=0,min=0,max=0,previousPos=-1;
        String chrom=null,previousChrom="";int previousRank=-1;
        try(ECCReader reader=new ECCInputOption(table).clearFields().addFields("Index@contig","Index@contig_rank","Index@start","Index@end").instance();
            BufferedWriter ranges=Files.newBufferedWriter(stage.resolve("dbNSFP.ecc.ranges.tsv"))) {
            ranges.write("contig\trange_start\trange_end\trecord_start\trecord_end\n");
            BoxRecord row=reader.getRecord();
            while(reader.read(row)) {
                String c=row.get("Index","contig");
                int rank=((Number)row.get("Index","contig_rank")).intValue();
                long p=((Number)row.get("Index","start")).longValue();
                if(p<1||((Number)row.get("Index","end")).longValue()!=p) throw new IOException("Invalid point coordinate at "+count);
                if(rank<previousRank||(rank==previousRank&&(c.compareTo(previousChrom)<0||c.equals(previousChrom)&&p<previousPos)))
                    throw new IOException("Unsorted ECC at "+count);
                if(chrom!=null&&(!chrom.equals(c)||count-first>=8192)) {
                    ranges.write(chrom+"\t"+min+"\t"+max+"\t"+first+"\t"+(count-1)+"\n");
                    chrom=null;
                }
                if(chrom==null){chrom=c;first=count;min=p;}
                max=p;previousChrom=c;previousPos=p;previousRank=rank;count++;
            }
            if(chrom!=null) ranges.write(chrom+"\t"+min+"\t"+max+"\t"+first+"\t"+(count-1)+"\n");
        }
        if(count==0||count!=expected||count!=table.numOfRecords()) throw new IOException("ECC count mismatch: "+count+" expected "+expected);
        try(ECCReader reader=new ECCReader(table)) {
            for(long p:new long[]{0,count/2,count-1}) {reader.seek(p);if(!reader.read(reader.getRecord()))throw new IOException("Seek failed "+p);}
        }
        System.out.println("[ECC_VERIFIED] records="+count+" groups="+table.getFields().numOfFieldGroups()+" fields="+table.getFields().numOfFields());
    }

    public static void main(String[] args) throws Exception {
        String assembly=args.length>1&&(args[args.length-1].equals("GRCh37")||args[args.length-1].equals("GRCh38"))?args[args.length-1]:"GRCh38";
        if((args.length==4||args.length==5)&&args[0].equals("build")) build(Paths.get(args[1]),args[2],Integer.parseInt(args[3]),assembly);
        else if((args.length==3||args.length==4)&&args[0].equals("verify")) verify(Paths.get(args[1]),Long.parseLong(args[2]),assembly);
        else throw new IllegalArgumentException("Usage: DbnsfpEccBuilder build STAGE RELEASE THREADS | verify STAGE EXPECTED_RECORDS");
    }
}
