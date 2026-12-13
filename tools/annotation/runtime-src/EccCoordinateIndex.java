package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.commandparser.OptionValues;
import edu.sysu.pmglab.commandparser.exception.ParameterException;
import edu.sysu.pmglab.commandparser.rule.CountRule;
import edu.sysu.pmglab.container.list.LongDList;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.*;
import edu.sysu.pmglab.ecc.header.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.toolkit.option.output.target.FileTarget;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;

/**
 * 为按染色体连续分组的 ECC 区间建立索引。各组可任意排序，组内按起点、终点升序排列。
 * 坐标从一开始且两端包含，记录偏移为全表零基下标，范围上界不包含。
 */
public final class EccCoordinateIndex {
    /** 存储区间起点索引表的 ECC 选项名。 */
    static final String START="Contig_Start_Index";
    /** 存储区间终点索引表的 ECC 选项名。 */
    static final String END="Contig_End_Index";
    /** 存储索引版本、步长、记录数和签名的 ECC 选项名。 */
    static final String META="COORDINATE_INDEX_META";
    /** 写入索引元数据并参与签名计算的格式标识。 */
    static final String VERSION="svevi-coordinate-index/v1";
    /** 每条染色体允许的偏移项上限，含两端哨兵。 */
    static final int MAX_BINS=1000000;
    /** 命令行入口的用法说明。 */
    private static final String USAGE = "Usage: EccCoordinateIndex inspect FILE | build INPUT OUTPUT STEP_BP"
            + " | verify SOURCE INDEXED | audit FILE";
    /** 相邻索引边界之间的碱基数。 */
    final long step;
    /** 已建立索引的全表记录数。 */
    final long records;
    /** 按原始记录出现顺序保存的染色体分区。 */
    final LinkedHashMap<String,Contig> contigs;

    /** 一条染色体的记录分区和两组索引偏移。 */
    static final class Contig {
        /** 源表中的染色体名称。 */
        final String name;
        /** 此分区第一条记录在全表中的零基下标。 */
        final long first;
        /** 此分区末尾之后的全表记录下标。 */
        final long limit;
        /** 首个起点严格大于各分箱边界的记录下标，若无则为分区上界。 */
        final long[] starts;
        /** 首个终点严格大于各分箱边界的记录下标，若无则为分区上界。 */
        final long[] ends;
        /**
         * 保存染色体分区，直接持有给定数组。
         * @param name 染色体名称。
         * @param first 分区首记录下标。
         * @param limit 分区上界，不包含。
         * @param starts 起点索引数组。
         * @param ends 终点索引数组。
         */
        Contig(String name,long first,long limit,long[] starts,long[] ends){this.name=name;this.first=first;this.limit=limit;this.starts=starts;this.ends=ends;}
    }
    /**
     * 保存步长、记录数和有序分区。
     * @param step 索引步长，单位为碱基。
     * @param records 已建立索引的记录数。
     * @param contigs 按源表记录顺序排列的分区。
     */
    EccCoordinateIndex(long step,long records,LinkedHashMap<String,Contig> contigs){this.step=step;this.records=records;this.contigs=contigs;}

    /**
     * 按候选名称的优先顺序查找第一个存在的未限定字段名。
     * @param table 待查找的 ECC 表。
     * @param names 按优先顺序排列的候选字段名。
     * @return 唯一匹配的字段，全部缺失则返回 {@code null}。
     * @throws IOException 首个匹配的字段名在表中出现多次。
     */
    static FieldMeta field(ECCTable table,String... names)throws IOException{
        for(String name:names){FieldMeta found=null;
            for(FieldMeta f:table.getFields())if(f.simpleName().equals(name)){
                if(found!=null)throw new IOException("Ambiguous coordinate field: "+name);found=f;
            }if(found!=null)return found;
        }return null;
    }
    /**
     * 根据资源元数据、区间字段和记录数初筛可索引的表。此处不读取区间记录。
     * @param table 待判定的 ECC 表。
     * @return {@code INTERVAL} 或说明不适用原因的状态。
     * @throws IOException 存在歧义的坐标字段。
     */
    static String applicability(ECCTable table)throws IOException{
        List<String> schemas=table.getMetas("resource.schema");
        if(schemas!=null)for(String schema:schemas){
            if(schema.startsWith("svevi-gene-rna/"))return "NOT_APPLICABLE_GENE_MODEL";
            if(schema.equals("lookup-source-json-v1"))return "NOT_APPLICABLE_LOOKUP";
        }
        if(field(table,"contig")==null||field(table,"start","startPos")==null||field(table,"end","endPos")==null)return "NOT_APPLICABLE_NO_INTERVAL";
        if(table.numOfRecords()==0)return "NOT_APPLICABLE_EMPTY";
        return "INTERVAL";
    }

    /**
     * 顺序扫描染色体、起点和终点三列，为每个分区生成独立的偏移数组。
     * @param table 按染色体连续分组，且组内按起点、终点升序排列的 ECC 表。
     * @param step 每个分箱的碱基数，必须为正。
     * @return 根据源记录生成的坐标索引。
     * @throws Exception 不适用的资源、无效的记录或读取失败。
     */
    static EccCoordinateIndex scan(ECCTable table,long step)throws Exception{
        if(step<1)throw new IOException("Coordinate step must be positive");
        String status=applicability(table);
        if(!status.equals("INTERVAL"))throw new IOException(status);
        FieldMeta c=field(table,"contig"),s=field(table,"start","startPos"),e=field(table,"end","endPos");
        LinkedHashMap<String,Contig> out=new LinkedHashMap<>();
        LongDList starts=LongDList.init(),ends=LongDList.init();
        String previous=null;long ordinal=0,first=0,prevStart=-1,prevEnd=-1,maxEnd=0;
        try(ECCReader reader=new ECCInputOption(table).clearFields().addFields(c,s,e).instance()){
            BoxRecord row=reader.getRecord();
            // ECC 按字段组组织投影，跨组时下标可能与 addFields 的参数顺序不同。
            int contigIndex = row.indexOf(c);
            int startIndex = row.indexOf(s);
            int endIndex = row.indexOf(e);
            while(reader.read(row)){
                String name = String.valueOf(row.<Object>get(contigIndex));
                long start = row.<Number>get(startIndex).longValue();
                long end = row.<Number>get(endIndex).longValue();
                if(name.isEmpty()||start<1||end<start)throw new IOException("Invalid 1-based inclusive interval at row "+ordinal);
                if(!name.equals(previous)){
                    if(previous!=null)finish(out,previous,first,ordinal,maxEnd,step,starts,ends);
                    if(out.containsKey(name))throw new IOException("Noncontiguous contig at row "+ordinal);
                    starts.clear();
                    ends.clear();
                    first=ordinal;prevStart=-1;prevEnd=-1;maxEnd=0;
                }
                if(start<prevStart||start==prevStart&&end<prevEnd)throw new IOException("Unsorted start/end at row "+ordinal);
                long quotient=end/step;
                if(quotient>=MAX_BINS||quotient+(end%step==0?0:1)>=MAX_BINS)throw new IOException("Coordinate index exceeds bin budget");
                while((long)starts.size()*step<start)starts.add(ordinal);
                while((long)ends.size()*step<end)ends.add(ordinal);
                maxEnd=Math.max(maxEnd,end);prevStart=start;prevEnd=end;previous=name;ordinal++;
                if(ordinal%100000000==0)System.out.println("[COORDINATE_SCAN] records="+ordinal);
            }
        }
        if(previous!=null)finish(out,previous,first,ordinal,maxEnd,step,starts,ends);
        if(ordinal!=table.numOfRecords())throw new IOException("Coordinate record count mismatch");
        return new EccCoordinateIndex(step,ordinal,out);
    }
    /**
     * 用分区上界补齐两个偏移列表，将独立的数组快照保存到索引。
     * @param out 接收分区的映射。
     * @param name 染色体名称。
     * @param first 分区首记录下标。
     * @param limit 分区上界，不包含。
     * @param maxEnd 此分区最大的终点坐标。
     * @param step 索引步长，单位为碱基。
     * @param starts 已收集的起点索引偏移。
     * @param ends 已收集的终点索引偏移。
     */
    static void finish(Map<String,Contig> out,String name,long first,long limit,long maxEnd,long step,LongDList starts,LongDList ends){
        int size=Math.toIntExact(maxEnd/step+(maxEnd%step==0?0:1)+1);
        while(starts.size()<size)starts.add(limit);
        while(ends.size()<size)ends.add(limit);
        out.put(name,new Contig(name,first,limit,starts.toArray(),ends.toArray()));
    }

    /**
     * 返回可能与查询区间重叠的全表记录范围，涵盖起点早于查询左端的重叠区间。
     * @param contig 待查的染色体名称。
     * @param left 查询左端，从一开始且包含。
     * @param right 查询右端，包含。
     * @return 两元素数组，依次为零基起始下标和不包含的上界。范围为空时返回 {@code null}。
     * @throws IOException 查询左端无效或右端小于左端。
     */
    long[] range(String contig,long left,long right)throws IOException{
        if(left<1||right<left)throw new IOException("Invalid query interval");
        Contig c=contigs.get(contig);if(c==null)return null;
        long l=(left-1)/step,r=right/step+(right%step==0?0:1);
        long first=l>=c.ends.length?c.limit:c.ends[(int)l];
        long limit=r>=c.starts.length?c.limit:c.starts[(int)r];
        return first<limit?new long[]{first,limit}:null;
    }
    /**
     * 按表的字段顺序拼接完整字段名和类型名，用于签名和一致性比较。
     * @param table 待描述的 ECC 表。
     * @return 逐行拼接的字段布局。
     */
    static String schema(ECCTable table){StringBuilder s=new StringBuilder();for(FieldMeta f:table.getFields())s.append(f.fullName()).append(':').append(f.type().getName()).append('\n');return s.toString();}
    /**
     * 计算索引版本、字段布局、步长、记录数、分区和偏移的 SHA-256 签名。
     * @param table 提供源字段布局的 ECC 表。
     * @return 小写十六进制签名。
     * @throws Exception 签名算法初始化或数据编码失败。
     */
    String signature(ECCTable table)throws Exception{
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        try(DataOutputStream out=new DataOutputStream(new DigestOutputStream(new OutputStream() {
            /**
             * 丢弃传入的字节。
             * @param b 待丢弃的字节。
             */
            @Override
            public void write(int b) {}
        },digest))){
            out.writeUTF(VERSION);out.writeUTF(schema(table));out.writeLong(step);out.writeLong(records);
            for(Contig c:contigs.values()){
                out.writeUTF(c.name);out.writeLong(c.first);out.writeLong(c.limit);out.writeInt(c.starts.length);
                for(long x:c.starts)out.writeLong(x);for(long x:c.ends)out.writeLong(x);
            }
        }StringBuilder s=new StringBuilder();for(byte b:digest.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));return s.toString();
    }
    /**
     * 将指定的偏移数组和分区范围包装为 ECC 选项表。
     * @param name 选项表的字段组名。
     * @param start 为真时取起点索引，否则取终点索引。
     * @return 每个分区一行的 ECC 选项表。
     */
    LiteTable asTable(String name,boolean start){
        FieldGroupMeta fields=new FieldGroupMeta(name).addField("contig",FieldType.string).addField("record_start",FieldType.int64)
            .addField("end_exclusive",FieldType.int64).addField("offsets",FieldType.int64List);
        LiteTable table=new LiteTable(fields);
        for(Contig c:contigs.values())table.add(c.name,c.first,c.limit,LongDList.wrap(start?c.starts:c.ends));return table;
    }
    /**
     * 从 ECC 选项读取索引并验证格式、分区和签名。
     * @param table 提供索引选项和字段布局的 ECC 表。
     * @return 索引实例，三个索引选项均缺失时返回 {@code null}。
     * @throws Exception 选项损坏或索引验证失败。
     */
    static EccCoordinateIndex load(ECCTable table)throws Exception{
        Object raw=table.getOptionValue(META),a=table.getOptionValue(START),b=table.getOptionValue(END);
        if(raw==null&&a==null&&b==null)return null;
        if(!(raw instanceof Map)||!(a instanceof LiteTable)||!(b instanceof LiteTable))throw new IOException("Incomplete coordinate index Options");
        Map<?,?> meta=(Map<?,?>)raw;
        if(!VERSION.equals(meta.get("version"))||!"1-based-inclusive".equals(meta.get("coordinates")))throw new IOException("Unsupported coordinate index version/coordinates");
        long step=Long.parseLong(String.valueOf(meta.get("stepBp"))),count=Long.parseLong(String.valueOf(meta.get("records")));
        if(step<1||count!=table.numOfRecords())throw new IOException("Coordinate index step/count mismatch");
        LiteTable starts=(LiteTable)a,ends=(LiteTable)b;
        if(starts.numOfRecords()!=ends.numOfRecords())throw new IOException("Coordinate index contig count mismatch");
        LinkedHashMap<String,Contig> cs=new LinkedHashMap<>();long expected=0;
        for(int i=0;i<starts.numOfRecords();i++){
            String name=starts.get(i,"contig");long first=((Number)starts.get(i,"record_start")).longValue(),limit=((Number)starts.get(i,"end_exclusive")).longValue();
            if(!name.equals(ends.get(i,"contig"))||first!=((Number)ends.get(i,"record_start")).longValue()||limit!=((Number)ends.get(i,"end_exclusive")).longValue())throw new IOException("Coordinate index partitions disagree");
            long[] s=((LongDList)starts.get(i,"offsets")).toArray(),e=((LongDList)ends.get(i,"offsets")).toArray();
            if(first!=expected||limit<=first||limit>count||s.length!=e.length||s.length<2||s.length>MAX_BINS||cs.containsKey(name))throw new IOException("Invalid coordinate index partition");
            for(int j=0;j<s.length;j++)if(s[j]<first||s[j]>limit||e[j]<first||e[j]>s[j]||j>0&&(s[j]<s[j-1]||e[j]<e[j-1]))throw new IOException("Invalid coordinate index offsets");
            if(s[0]!=first||e[0]!=first||s[s.length-1]!=limit||e[e.length-1]!=limit)throw new IOException("Missing coordinate index sentinels");
            cs.put(name,new Contig(name,first,limit,s,e));expected=limit;
        }
        if(expected!=count)throw new IOException("Incomplete coordinate index partition");
        EccCoordinateIndex result=new EccCoordinateIndex(step,count,cs);
        if(!result.signature(table).equals(meta.get("signature")))throw new IOException("Coordinate index signature mismatch");
        return result;
    }

    /**
     * 生成带索引选项的新 ECC，原样复制压缩数据块，重读索引验证后输出 JSON。
     * @param input 源 ECC 文件路径。
     * @param output 新 ECC 文件路径，必须尚不存在。
     * @param step 索引步长，单位为碱基。
     * @throws Exception 输入、索引生成、文件保存或重读验证失败。
     */
    static void build(Path input,Path output,long step)throws Exception{
        if(Files.exists(output))throw new IOException("Output exists: "+output);
        ECCTable source=new ECCTable(input.toFile());EccCoordinateIndex index=scan(source,step);
        ECCDesigner designer=new ECCDesigner().addMetas(source.getMetas()).addDataBlocks(source.getHeaders());
        Set<String> replaced=new HashSet<>(Arrays.asList(START,END,META,"RESOURCE_RECORD_RANGES","RESOURCE_RECORD_COUNT"));
        for(ECCOptionItem option:source.getOptions())if(!replaced.contains(option.key()))designer.addOption(option);
        Map<String,String> meta=new LinkedHashMap<>();meta.put("version",VERSION);meta.put("stepBp",""+step);meta.put("records",""+index.records);
        meta.put("coordinates","1-based-inclusive");meta.put("recordOffsets","zero-based; end-exclusive sentinel");meta.put("signature",index.signature(source));
        designer.addOption(ECCOptionItem.of(START,index.asTable(START,true))).addOption(ECCOptionItem.of(END,index.asTable(END,false))).addOption(ECCOptionItem.of(META,meta));
        Map<String,String> ranges=new LinkedHashMap<>();for(Contig c:index.contigs.values())ranges.put(c.name,c.first+"-"+(c.limit-1));
        designer.addOption(ECCOptionItem.of("RESOURCE_RECORD_RANGES",ranges)).addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",index.records));
        // Public ECC API copies compressed field blocks verbatim; no lossy decode/re-encode.
        ECCTable designed=designer.build();
        designed.saveTo(new FileTarget(output.toFile()));
        ECCTable persisted=new ECCTable(output.toFile());
        EccCoordinateIndex saved=load(persisted);
        if(saved==null)throw new IOException("Options lost on save: designed="+designed.getOptions().keys()+" persisted="+persisted.getOptions().keys());
        if(!saved.signature(source).equals(index.signature(source)))throw new IOException("Saved coordinate index mismatch");
        System.out.println("{\"status\":\"BUILT\",\"records\":"+index.records+",\"contigs\":"+index.contigs.size()+"}");
    }
    /**
     * 按字段组名和最小记录下标排序数据块标头。
     * @param table 提供数据块标头的 ECC 表。
     * @return 排序后的数据块标头列表。
     */
    static List<ECCHeader> headers(ECCTable table){
        List<ECCHeader> out=new ArrayList<>();for(ECCHeaders group:table.getHeaders())for(ECCHeader header:group)out.add(header);
        out.sort(Comparator.comparing((ECCHeader h)->h.getFields().groupName()).thenComparingLong(ECCHeader::minRecordIndex));return out;
    }
    /**
     * 比较两份 ECC 的字段布局、块边界及对应压缩字节。
     * @param left 第一个 ECC 文件路径。
     * @param right 第二个 ECC 文件路径。
     * @return 所有比较项一致时为真。
     * @throws Exception 读取表、标头或数据块失败。
     */
    static boolean samePayload(Path left,Path right)throws Exception{
        ECCTable a=new ECCTable(left.toFile()),b=new ECCTable(right.toFile());
        if(a.numOfRecords()!=b.numOfRecords()||!schema(a).equals(schema(b)))return false;
        List<ECCHeader> ah=headers(a),bh=headers(b);if(ah.size()!=bh.size())return false;
        byte[] x=new byte[1048576],y=new byte[1048576];
        try(RandomAccessFile ar=new RandomAccessFile(left.toFile(),"r");RandomAccessFile br=new RandomAccessFile(right.toFile(),"r")){
            for(int i=0;i<ah.size();i++){
                ECCHeader u=ah.get(i),v=bh.get(i);
                if(!u.getFields().groupName().equals(v.getFields().groupName())||u.length()!=v.length()||u.numOfRecords()!=v.numOfRecords()||u.minRecordIndex()!=v.minRecordIndex()||u.maxRecordIndex()!=v.maxRecordIndex())return false;
                ar.seek(u.pointer());br.seek(v.pointer());int remaining=u.length();
                while(remaining>0){int n=Math.min(x.length,remaining);ar.readFully(x,0,n);br.readFully(y,0,n);for(int j=0;j<n;j++)if(x[j]!=y[j])return false;remaining-=n;}
            }
        }return true;
    }
    /**
     * 对照逐记录扫描、源压缩数据块、元数据和源表选项验证新文件，并输出 JSON。
     * 与源表逐项比较时跳过构建时替换的五个选项，允许目标表包含额外选项。三个坐标索引选项仍由 {@link #load(ECCTable)} 校验。
     * @param source 源 ECC 文件路径。
     * @param indexed 待验证的索引 ECC 文件路径。
     * @throws Exception 读取或一致性校验失败。
     */
    static void verify(Path source,Path indexed)throws Exception{
        ECCTable table=new ECCTable(indexed.toFile());EccCoordinateIndex saved=load(table);
        if(saved==null)throw new IOException("Missing coordinate index");
        EccCoordinateIndex actual=scan(table,saved.step);
        if(!actual.signature(table).equals(saved.signature(table)))throw new IOException("Coordinate index differs from every-record oracle");
        if(!samePayload(source,indexed))throw new IOException("Compressed field blocks changed");
        ECCTable original=new ECCTable(source.toFile());
        if(!original.getMetas().toString().equals(table.getMetas().toString()))throw new IOException("Resource metadata changed");
        Set<String> changed=new HashSet<>(Arrays.asList(START,END,META,"RESOURCE_RECORD_RANGES","RESOURCE_RECORD_COUNT"));
        for(ECCOptionItem option:original.getOptions())if(!changed.contains(option.key())&&!option.equals(table.getOption(option.key())))throw new IOException("Original Option changed: "+option.key());
        System.out.println("{\"status\":\"PASSED\",\"records\":"+saved.records+",\"coordinateIndexExact\":true,\"compressedPayloadIdentical\":true}");
    }
    /**
     * 解析单个子命令，检查、建立、验证或审计坐标索引。
     * @param args 子命令及其位置参数，单独传入 {@code --help} 或 {@code -h} 可查看用法。
     * @throws Exception 参数无效、读写失败或索引校验失败。
     */
    public static void main(String[] args)throws Exception{
        CommandParser parser = new CommandParser()
                .addOptions(
                        CommandOption.named("inspect").converter(String.class).arity(1).greedy(true).build(),
                        CommandOption.named("build").converter(String[].class).arity(3).greedy(true).build(),
                        CommandOption.named("verify").converter(String[].class).arity(2).greedy(true).build(),
                        CommandOption.named("audit").converter(String.class).arity(1).greedy(true).build())
                .addRule(CountRule.exactly(1, "inspect", "build", "verify", "audit"));
        OptionValues options;
        try {
            options = parser.parse(args);
        } catch (ParameterException error) {
            throw new IllegalArgumentException(USAGE, error);
        }
        if (options.isHelp()) {
            if (args.length != 1) {
                throw new IllegalArgumentException(USAGE);
            }
            System.out.println(USAGE);
            return;
        }
        if (options.passed("inspect")) {
            ECCTable table = new ECCTable(options.<String>value("inspect"));
            String status = applicability(table);
            System.out.println("{\"status\":\"" + status + "\",\"records\":" + table.numOfRecords()
                    + ",\"indexed\":" + (load(table) != null) + "}");
            return;
        }
        if (options.passed("build")) {
            String[] values = options.value("build");
            build(Paths.get(values[0]), Paths.get(values[1]), Long.parseLong(values[2]));
            return;
        }
        if (options.passed("verify")) {
            String[] values = options.value("verify");
            verify(Paths.get(values[0]), Paths.get(values[1]));
            return;
        }
        ECCTable table = new ECCTable(options.<String>value("audit"));
        EccCoordinateIndex saved = load(table);
        if (saved == null) throw new IOException("Missing coordinate index");
        if (!saved.signature(table).equals(scan(table, saved.step).signature(table))) {
            throw new IOException("Coordinate index differs from source records");
        }
        System.out.println("{\"status\":\"PASSED\",\"records\":" + saved.records + ",\"stepBp\":" + saved.step
                + ",\"coordinateIndexExact\":true}");
    }
}
