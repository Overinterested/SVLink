package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.commandparser.OptionValues;
import edu.sysu.pmglab.commandparser.exception.ParameterException;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.header.*;
import edu.sysu.pmglab.ecc.record.*;
import edu.sysu.pmglab.ecc.field.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.container.array.DoubleArray;
import edu.sysu.pmglab.container.array.FloatArray;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;

/** 读取按字段分组的 dbNSFP 区域背景数据，只打开任务所需的 ECC 列，并对输入和输出施加上限。 */
public final class DbnsfpContextProgram {
    /** ECC 绑定格式标识。 */
    static final String VERSION="dbnsfp-context/v2";
    /** 保持既有数据代次标识的摘要域版本。 */
    static final String GENERATION_VERSION="dbnsfp-context/v1";
    /** 保存绑定元数据的 ECC Options 名称。 */
    static final String CONTEXT_META="DBNSFP_CONTEXT_META";
    /** 保存规范化 C/B 索引字节的 ECC Options 名称。 */
    static final String CONTEXT_INDEX="DBNSFP_CONTEXT_INDEX";
    /** 绑定 ECC 中索引载荷的最大字节数。 */
    static final int INDEX_CAP=32*1024*1024;
    /** 摘要和直方图使用的未经转换的 CADD 分数列名。 */
    static final String RAW="CADD_raw";
    /** 允许公开查询的预测字段，按安装元数据的发布顺序排列。 */
    static final Set<String> SAFE=new LinkedHashSet<>(Arrays.asList(RAW,"CADD_phred","CADD_raw_rankscore"));
    /** 文本值的原始 UTF-8 字节上限，也是数值数组编码为 JSON 后的 UTF-8 字节上限。 */
    static final int FIELD_CAP=256*1024;
    /** 单份查询 JSON 响应的 UTF-8 字节上限。 */
    static final int RESPONSE_CAP=512*1024;
    /** 单次输入可包含的区间数。 */
    static final int INPUT_CAP=1000000;

    /**
     * 将交替出现的键和值构造成 JSON 使用的映射。
     * @param pairs 交替排列的键和值。
     * @return 保留键插入顺序的映射。
     */
    static Map<String,Object> map(Object... pairs){return AnnotateEccProgram.map(pairs);}
    /**
     * 使用注释引擎的规则序列化 JSON。
     * @param x 待序列化的值。
     * @return JSON 文本。
     */
    static String json(Object x){return AnnotateEccProgram.json(x);}
    /**
     * 去除一个 {@code chr} 前缀并统一线粒体别名。
     * @param c 原染色体名称。
     * @return 归一化名称。
     */
    static String norm(String c){return AnnotateEccProgram.normalizeContig(c);}
    /**
     * 按投影下标读取数值，并兼容 32 位与 64 位坐标字段。
     * @param r 当前 ECC 记录。
     * @param i 记录内的投影下标。
     * @return 数值转换后的长整数。
     */
    static long num(BoxRecord r,int i){return ((Number)r.get(i)).longValue();}
    /**
     * 逐块读取文件并计算 SHA-256。
     * @param p 源文件路径。
     * @return 十六进制摘要。
     * @throws Exception 打开或读取文件失败，或摘要算法不可用。
     */
    static String hash(Path p)throws Exception{MessageDigest d=MessageDigest.getInstance("SHA-256");try(InputStream in=Files.newInputStream(p)){byte[] b=new byte[1024*1024];int n;while((n=in.read(b))!=-1)d.update(b,0,n);}return AnnotateEccProgram.hex(d.digest());}
    /**
     * 对文本的 UTF-8 字节计算 SHA-256。
     * @param s 待计算摘要的文本。
     * @return 十六进制摘要。
     * @throws Exception 摘要算法不可用。
     */
    static String hashText(String s)throws Exception{return AnnotateEccProgram.hex(MessageDigest.getInstance("SHA-256").digest(s.getBytes(StandardCharsets.UTF_8)));}
    /**
     * 对 ECC Options 中的字节视图计算 SHA-256。
     * @param bytes 待校验的 ECC 字节值。
     * @return 十六进制摘要。
     * @throws Exception 摘要算法不可用。
     */
    static String hash(Bytes bytes)throws Exception{MessageDigest digest=MessageDigest.getInstance("SHA-256");digest.update(bytes.bytes(),bytes.offset(),bytes.length());return AnnotateEccProgram.hex(digest.digest());}
    /**
     * 将字段文本解析为长整数。
     * @param o 提供数字文本的值。
     * @return 解析后的长整数。
     * @throws NumberFormatException 文本不是有效的长整数。
     */
    static long lng(Object o){return Long.parseLong(o.toString());}
    /**
     * 创建仅含所选字段的 ECC 读取器，由调用方关闭。
     * @param t 源 ECC 表。
     * @param fields 按投影请求顺序列出的字段全名。
     * @return 所选列的读取器。
     * @throws Exception 创建读取器失败。
     */
    static ECCReader reader(ECCTable t,String... fields)throws Exception{return new ECCInputOption(t).clearFields().addFields(fields).instance();}
    /**
     * 将同一文件系统中的临时文件原子发布到目标路径。
     * @param temp 已写完的临时路径。
     * @param out 目标路径。
     * @throws Exception 原子移动失败。
     */
    static void publish(Path temp,Path out)throws Exception{Files.move(temp,out,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);}
    /**
     * 在输出目录中创建临时文件，必要时创建父目录。
     * @param out 最终输出路径。
     * @return 新建临时文件的路径。
     * @throws Exception 创建目录或文件失败。
     */
    static Path temp(Path out)throws Exception{Path p=out.toAbsolutePath();Files.createDirectories(p.getParent());return Files.createTempFile(p.getParent(),p.getFileName()+".",".partial");}
    /**
     * 验证含末尾换行的 JSON 字节数并原子发布。
     * @param out 输出文件路径。
     * @param x 待序列化的值。
     * @param cap 最大 UTF-8 字节数。
     * @throws Exception 编码结果超限、写入或发布失败。
     */
    static void writeJson(Path out,Object x,int cap)throws Exception{byte[] bytes=(json(x)+"\n").getBytes(StandardCharsets.UTF_8);if(bytes.length>cap)throw new IOException("Response byte budget exceeded");Path p=temp(out);try{Files.write(p,bytes);publish(p,out);}finally{Files.deleteIfExists(p);}}
    /**
     * 读取必需且非空的选项文本。
     * @param a 参数映射。
     * @param k 无前缀选项名。
     * @return 选项值。
     * @throws IllegalArgumentException 选项缺失或为空。
     */
    static String req(Map<String,String>a,String k){String v=a.get(k);if(v==null||v.isEmpty())throw new IllegalArgumentException("Missing --"+k);return v;}
    /**
     * 读取必需的绑定元数据值。
     * @param metadata ECC Options 元数据映射。
     * @param key 元数据键。
     * @return 非空元数据值。
     * @throws IOException 缺少必需的元数据。
     */
    static String required(Map<String,String> metadata,String key)throws IOException{String value=metadata.get(key);if(value==null)throw new IOException("Missing dbNSFP context metadata: "+key);return value;}
    /**
     * 解析以一为下界的长整数预算。
     * @param a 参数映射。
     * @param k 无前缀选项名。
     * @param def 选项缺失时的默认值。
     * @param max 允许的最大值，包含。
     * @return 已验证的预算。
     * @throws IllegalArgumentException 选项不是长整数或超出范围。
     */
    static long opt(Map<String,String>a,String k,long def,long max){long n=Long.parseLong(a.getOrDefault(k,""+def));if(n<1||n>max)throw new IllegalArgumentException("Invalid --"+k);return n;}
    /**
     * 解析逗号分隔的预测字段，保留调用方的列顺序。
     * @param a 参数映射。
     * @return 去除字段组前缀的字段名序列。
     * @throws IllegalArgumentException 包含不支持或重复的字段。
     */
    static List<String> fields(Map<String,String>a){List<String> fs=new ArrayList<>();for(String f:a.getOrDefault("fields",RAW).split(",")){if(f.startsWith("Predictor_CADD@"))f=f.substring(15);if(!SAFE.contains(f)||fs.contains(f))throw new IllegalArgumentException("Unsupported/duplicate field: "+f);fs.add(f);}return fs;}
    /**
     * 构造坐标、可选等位基因和预测列的投影。
     * @param fs 预测字段的简称序列。
     * @param allele 是否包含参考和替代等位基因列。
     * @return ECC 投影的全限定字段名。
     */
    static String[] projection(List<String>fs,boolean allele){List<String> p=new ArrayList<>(Arrays.asList("Index@contig","Index@start"));if(allele)p.addAll(Arrays.asList("Allele@ref","Allele@alt"));for(String f:fs)p.add("Predictor_CADD@"+f);return p.toArray(new String[0]);}
    /** 一个物理块的行号范围以及首尾记录的坐标。 */
    static class Block {
        /** 块首记录的全表零基行号。 */
        long lo;
        /** 块尾记录的全表零基行号，包含。 */
        long hi;
        /** 块首记录的一基位置。 */
        long p;
        /** 块尾记录的一基位置。 */
        long q;
        /** 块首记录的源染色体秩。 */
        int cr;
        /** 块尾记录的源染色体秩。 */
        int dr;

        /**
         * 保存块的物理边界与首尾坐标。
         * @param lo 块首物理行号。
         * @param hi 块尾物理行号，包含。
         * @param cr 首记录的染色体秩。
         * @param p 首记录的位置。
         * @param dr 尾记录的染色体秩。
         * @param q 尾记录的位置。
         */
        Block(long lo,long hi,int cr,long p,int dr,long q){this.lo=lo;this.hi=hi;this.cr=cr;this.p=p;this.dr=dr;this.q=q;}
        /**
         * 判断查询是否与块首尾界定的范围相交。
         * @param r 查询染色体秩。
         * @param s 含左端的起点。
         * @param e 含右端的终点。
         * @return 相交时为真，块内仍须逐条判断命中。
         */
        boolean intersects(int r,long s,long e){return r>=cr&&r<=dr&&(r!=cr||e>=p)&&(r!=dr||s<=q);}
    }

    /** 不打开源数据即可读取和验证的绑定内容。 */
    static final class Binding {
        /** ECC Options 中的源文件身份和摘要。 */
        final Map<String,String> metadata = new LinkedHashMap<>();
        /** 经过摘要校验的坐标索引字节。 */
        final Bytes index;
        /** 绑定记录中的绝对源路径。 */
        final Path source;
        /** 安装时记录的源表行数。 */
        final long records;

        /**
         * 读取绑定并校验格式、索引摘要及代次摘要。
         * @param context 绑定 ECC 路径。
         * @throws Exception 无法读取绑定或绑定内容不一致。
         */
        Binding(Path context) throws Exception {
            ECCTable table = new ECCTable(context.toFile());
            if (table.numOfRecords() != 0) throw new IOException("dbNSFP context ECC must contain Options only");
            Object raw = table.getOptionValue(CONTEXT_META);
            Object rawIndex = table.getOptionValue(CONTEXT_INDEX);
            if (!(raw instanceof Map) || !(rawIndex instanceof Bytes)) {
                throw new IOException("Incomplete dbNSFP context ECC Options");
            }
            for (Map.Entry<?,?> entry : ((Map<?,?>)raw).entrySet()) {
                if (!(entry.getKey() instanceof String) || !(entry.getValue() instanceof String)) {
                    throw new IOException("Malformed dbNSFP context metadata");
                }
                metadata.put((String)entry.getKey(), (String)entry.getValue());
            }
            if (!VERSION.equals(metadata.get("version"))
                    || !Arrays.asList("GRCh37", "GRCh38").contains(metadata.get("assembly"))) {
                throw new IOException("Unsupported dbNSFP context ECC");
            }
            source = Paths.get(required(metadata, "ecc"));
            records = lng(required(metadata, "records"));
            if (!source.isAbsolute() || records < 0) {
                throw new IOException("Invalid dbNSFP context source path or record count");
            }
            index = (Bytes)rawIndex;
            if (index.length() > INDEX_CAP) throw new IOException("Index too large");
            String indexSha = required(metadata, "indexSha256");
            if (!hash(index).equals(indexSha)) throw new IOException("Generation index changed");
            String generation = hashText(GENERATION_VERSION+"\n"+required(metadata,"eccSha256")+"\n"+indexSha
                    +"\n"+required(metadata,"schemaSha256"));
            if (!generation.equals(required(metadata, "generation"))) throw new IOException("Generation binding invalid");
        }
    }

    /** 绑定到单个资源代次的 ECC、位置块和文件身份。 */
    static class Resource {
        /** 安装绑定中的资源身份和摘要。 */
        Map<String,String> m;
        /** 绑定给出的源 ECC 文件路径。 */
        Path ecc;
        /** 资源代次的 SHA-256 标识。 */
        String generation;
        /** 源 ECC 表及其标头。 */
        ECCTable table;
        /** 按源记录顺序排列的坐标数据块。 */
        List<Block> blocks=new ArrayList<>();
        /** 归一化染色体名到源秩的映射。 */
        Map<String,Integer> ranks=new HashMap<>();
        /** 源索引的染色体键非空，且再次归一化时保持原值。 */
        boolean stableContigKeys = true;
        /**
         * 读取 ECC Options 绑定，验证资源和索引身份，然后加载块边界。
         * @param context 资源绑定 ECC 文件路径。
         * @throws Exception 读取失败，或索引、表结构、组装和文件身份不符。
         */
        Resource(Path context)throws Exception{
            Binding binding = new Binding(context);
            m = binding.metadata;
            ecc=binding.source;generation=required(m,"generation");validate();
            Bytes index = binding.index;
            try(BufferedReader lines=new BufferedReader(new InputStreamReader(new ByteArrayInputStream(index.bytes(),index.offset(),index.length()),StandardCharsets.UTF_8))){String line;while((line=lines.readLine())!=null){
                String[] values = line.split("\t");
                if (values[0].equals("C")) {
                    String name = values[1];
                    String canonical = norm(name);
                    stableContigKeys &= !name.isEmpty() && name.equals(canonical);
                    int rank = Integer.parseInt(values[2]);
                    if (ranks.put(canonical, rank) != null) throw new IOException("Ambiguous contig alias");
                } else if (values[0].equals("B")) {
                    blocks.add(new Block(lng(values[1]), lng(values[2]), Integer.parseInt(values[3]), lng(values[4]),
                            Integer.parseInt(values[5]), lng(values[6])));
                } else {
                    throw new IOException("Malformed index");
                }
            }}
            table=new ECCTable(ecc.toString());if(table.numOfRecords()!=binding.records||!hashText(schema(table)).equals(m.get("schemaSha256")))throw new IOException("Resource schema changed");
            if(!table.getMetas("resource.assembly").contains(m.get("assembly")))throw new IOException("Resource assembly changed");
        }
        /**
         * 核对当前 ECC 的真实路径、大小、修改时间和文件键。
         * @throws Exception 读取文件属性失败，或资源身份与绑定记录不符。
         */
        void validate()throws Exception{BasicFileAttributes at=Files.readAttributes(ecc,BasicFileAttributes.class);if(!ecc.toRealPath().toString().equals(m.get("ecc"))||at.size()!=lng(m.get("size"))||!at.lastModifiedTime().toString().equals(m.get("mtime"))||!String.valueOf(at.fileKey()).equals(m.get("fileKey")))throw new IOException("Resource generation unavailable: file identity changed");}
    }
    /**
     * 按源表字段顺序拼接字段全名与类型名。
     * @param t 源 ECC 表。
     * @return 使用制表符分列的字段布局文本。
     */
    static String schema(ECCTable t){StringBuilder b=new StringBuilder();for(FieldMeta f:t.getFields())b.append(f.fullName()).append('\t').append(f.type().getName()).append('\n');return b.toString();}
    /**
     * 校验源坐标次序并发布位置块索引与资源绑定。
     * @param a 包含源文件、组装和绑定路径的选项。
     * @throws Exception 源表或路径校验失败，或读取和发布失败。
     */
    static void install(Map<String,String>a)throws Exception{
        String assembly=req(a,"assembly");if(!Arrays.asList("GRCh37","GRCh38").contains(assembly))throw new IOException("Only GRCh37/GRCh38 supported");Path context=Paths.get(req(a,"context")).toAbsolutePath(),ecc=Paths.get(req(a,"ecc")).toRealPath();
        if(Files.exists(context))throw new IOException("Context ECC exists; choose a new output path");
        BasicFileAttributes before=Files.readAttributes(ecc,BasicFileAttributes.class);String sha=hash(ecc);ECCTable tab=new ECCTable(ecc.toString());
        if(!tab.getMetas("resource.assembly").contains(assembly)||!tab.getMetas("resource.schema").contains("dbnsfp-grouped-v4"))throw new IOException("Requires matching assembly and dbnsfp-grouped-v4 metadata");
        for(String f:projection(new ArrayList<>(SAFE),true))if(tab.getFields().indexOfField(f)<0)throw new IOException("Missing field "+f);
        for(String f:SAFE)if(!(f.equals(RAW)?"float64Array":"float16Array").equals(tab.getFields().getField(tab.getFields().indexOfField("Predictor_CADD@"+f)).type().getName()))throw new IOException("Unapproved numeric storage type for "+f);
        List<Block> bs=new ArrayList<>();for(ECCHeader h:tab.getHeaders("Index"))bs.add(new Block(h.minRecordIndex(),h.maxRecordIndex(),0,0,0,0));
        Map<String,Integer> cs=new LinkedHashMap<>();Map<Integer,String> ranks=new HashMap<>();long ordinal=0,prevP=-1;int prevRank=Integer.MIN_VALUE,bi=0;String prevC=null;
        try(ECCReader r=reader(tab,"Index@contig","Index@contig_rank","Index@start","Index@end")){BoxRecord row=r.getRecord();while(r.read(row)){
            String c=norm(row.get(0));int rank=((Number)row.get(1)).intValue();long p=num(row,2);
            if(p<1||p>Integer.MAX_VALUE||p!=num(row,3)||rank<prevRank||(rank==prevRank&&p<prevP))throw new IOException("Unsorted/non-point Index at "+ordinal);
            if(cs.containsKey(c)&&cs.get(c)!=rank||ranks.containsKey(rank)&&!ranks.get(rank).equals(c)||prevC!=null&&!prevC.equals(c)&&rank==prevRank)throw new IOException("Ambiguous contig/rank/alias");
            cs.put(c,rank);ranks.put(rank,c);if(bi>=bs.size())throw new IOException("Bad Index block coverage");Block b=bs.get(bi);
            if(ordinal==b.lo){if(ordinal!=0&&b.lo!=bs.get(bi-1).hi+1)throw new IOException("Noncontiguous Index");b.cr=rank;b.p=p;}if(ordinal==b.hi){b.dr=rank;b.q=p;bi++;}
            prevC=c;prevRank=rank;prevP=p;ordinal++;
        }}
        if(ordinal!=tab.numOfRecords()||bi!=bs.size())throw new IOException("Index count mismatch");
        BasicFileAttributes after=Files.readAttributes(ecc,BasicFileAttributes.class);if(before.size()!=after.size()||!before.lastModifiedTime().equals(after.lastModifiedTime())||!Objects.equals(before.fileKey(),after.fileKey()))throw new IOException("Resource changed during install");
        StringBuilder encodedIndex=new StringBuilder();for(Map.Entry<String,Integer> c:cs.entrySet())encodedIndex.append("C\t").append(c.getKey()).append('\t').append(c.getValue()).append('\n');for(Block b:bs)encodedIndex.append("B\t").append(b.lo).append('\t').append(b.hi).append('\t').append(b.cr).append('\t').append(b.p).append('\t').append(b.dr).append('\t').append(b.q).append('\n');
        Bytes index=new Bytes(encodedIndex.toString().getBytes(StandardCharsets.UTF_8));if(index.length()>INDEX_CAP)throw new IOException("Index too large");String ih=hash(index),sh=hashText(schema(tab)),gen=hashText(GENERATION_VERSION+"\n"+sha+"\n"+ih+"\n"+sh);
        Map<String,String> metadata=new LinkedHashMap<>();metadata.put("version",VERSION);metadata.put("assembly",assembly);metadata.put("generation",gen);metadata.put("ecc",ecc.toString());metadata.put("size",Long.toString(after.size()));metadata.put("mtime",after.lastModifiedTime().toString());metadata.put("fileKey",String.valueOf(after.fileKey()));metadata.put("eccSha256",sha);metadata.put("schemaSha256",sh);metadata.put("indexSha256",ih);metadata.put("records",Long.toString(ordinal));metadata.put("fields",String.join(",",SAFE));metadata.put("fieldTypes",RAW+"=float64Array,CADD_phred=float16Array,CADD_raw_rankscore=float16Array");metadata.put("lossyFields","CADD_phred,CADD_raw_rankscore");metadata.put("numericPolicy","all finite elements; NaN missing; infinity excluded; no transcript collapse");metadata.put("release",a.getOrDefault("release",""));
        Path stage=temp(context);try{ECCOutputOption output=new ECCOutputOption(stage.toFile());output.addOption(ECCOptionItem.of(CONTEXT_META,metadata));output.addOption(ECCOptionItem.of(CONTEXT_INDEX,index));try(ECCWriter writer=output.instance()){}Resource verified=new Resource(stage);if(!verified.generation.equals(gen))throw new IOException("Staged context ECC failed validation");publish(stage,context);}
        finally{Files.deleteIfExists(stage);}System.out.println(json(map("context",context.toString(),"assembly",assembly,"generation",gen,"eccSha256",sha,"schemaSha256",sh,"indexSha256",ih,"records",ordinal,"release",metadata.get("release"))));
    }
    /** 一个待查询的闭区间和对应的统计累积器。 */
    static class Q {
        /** 输入中唯一的变异标识。 */
        String key;
        /** 同一 SV 下的独立查询事件。 */
        String subEvent;
        /** 输入查询唯一键；旧式输入中等于 key。 */
        String queryKey;
        /** 归一化染色体名称。 */
        String chrom;
        /** 输入变异类型。 */
        String type;
        /** 包含的一基起点。 */
        long start;
        /** 包含的一基终点。 */
        long end;
        /** 查询在输入中的一基行序号。 */
        long ordinal;
        /** 此查询命中的数值统计。 */
        Stats stats=new Stats();

        /**
         * 创建闭区间，并归一化染色体名称。
         * @param k 变异键。
         * @param c 源染色体名。
         * @param s 一基起点。
         * @param e 包含的终点。
         * @param t 变异类型。
         * @param o 输入中的一基序号。
         * @throws IllegalArgumentException 坐标范围无效。
         */
        Q(String k,String c,long s,long e,String t,long o){this(k,k,"",c,s,e,t,o);}
        Q(String qk,String k,String event,String c,long s,long e,String t,long o){if(s<1||e<s||e>Integer.MAX_VALUE)throw new IllegalArgumentException("Invalid interval");queryKey=qk;key=k;subEvent=event;chrom=norm(c);start=s;end=e;type=t;ordinal=o;}

        /**
         * 根据变异类型标识断点或闭区间。
         * @return 写入摘要的区间类别。
         */
        String region(){return AnnotateEccProgram.isPoint(type)?"breakpoint_point":"parser_interval_inclusive";}
    }
    /**
     * 解析 VCF、BED 或 TSV 中的查询，保留原输入顺序。
     * @param p 查询输入路径，可使用 gzip 压缩。
     * @return 输入行对应的区间。
     * @throws Exception 无法读取、超出区间上限、键重复或区间无效。
     */
    static List<Q> input(Path p)throws Exception{List<Q> qs=new ArrayList<>();Set<String> keys=new HashSet<>();String kind=p.toString().toLowerCase(Locale.ROOT);boolean bed=kind.matches(".*\\.bed(?:\\.gz)?$"),tsv=kind.matches(".*\\.tsv(?:\\.gz)?$");String caller=null;long n=0;
        try(BufferedReader r=AnnotateEccProgram.openText(p)){String l;while((l=r.readLine())!=null){if(l.isEmpty())continue;if(l.startsWith("#")){if(l.startsWith("##source="))caller=AnnotateEccProgram.detectCaller(l);continue;}if(tsv&&(l.startsWith("variant_key\t")||l.startsWith("query_key\t")))continue;if(++n>INPUT_CAP)throw new IOException("Input interval limit exceeded");String key=String.format(Locale.ROOT,"v%09d",n);
            if (tsv) {
                String[] f = l.split("\t", -1);
                if (f.length >= 7) addInput(qs, keys, new Q(f[0], f[1], f[2], f[3], lng(f[4]), lng(f[5]), f[6], n));
                else if (f.length >= 5) addInput(qs, keys, new Q(f[0], f[1], lng(f[2]), lng(f[3]), f[4], n));
                else throw new IOException("TSV requires variant_key chrom start end type");
            } else {
                List<AnnotateEccProgram.Query> events = bed ? AnnotateEccProgram.bedQueries(l, key) : AnnotateEccProgram.vcfQueries(l, key, caller);
                if (events.isEmpty()) throw new IOException("No SV event at ordinal " + n);
                for (AnnotateEccProgram.Query event : events)
                    addInput(qs, keys, new Q(key + ":" + event.subEvent, key, event.subEvent, event.chrom, event.start, event.end, event.type, n));
            }
        }}return qs;
    }

    private static void addInput(List<Q> queries, Set<String> keys, Q q) throws IOException {
        if (queries.size() >= INPUT_CAP) throw new IOException("Input interval limit exceeded");
        if (q.queryKey == null || q.queryKey.isBlank() || q.queryKey.length() > 512 || q.key == null ||
                q.key.length() > 256 || q.subEvent == null || q.subEvent.length() > 128 ||
                q.queryKey.chars().anyMatch(c -> c < 32) || !keys.add(q.queryKey))
            throw new IOException("Duplicate/invalid query identity");
        queries.add(q);
    }
    /** 按源位置顺序统计出现次数、位点和分数元素。 */
    static class Stats {
        /** 命中的物理记录数。 */
        long records;
        /** 命中的不同位置数。 */
        long sites;
        /** 至少有一个有限元素的记录数。 */
        long scored;
        /** 有限元素数。 */
        long finite;
        /** NaN 元素数。 */
        long nan;
        /** 正负无穷元素总数。 */
        long infinite;
        /** 上次累计的坐标，初始为负一。 */
        long last=-1;
        /** 已累计有限元素的最小值。 */
        double min=Double.POSITIVE_INFINITY;
        /** 已累计有限元素的最大值。 */
        double max=Double.NEGATIVE_INFINITY;
        /** 有限元素的在线算术平均值。 */
        double mean;

        /**
         * 累计一条命中记录，只有有限元素参与最值与平均值。
         * @param p 记录的一基位置。
         * @param arr 分数字段，可为 {@code null}。
         */
        void add(long p,DoubleArray arr){records++;if(p!=last){sites++;last=p;}boolean valid=false;if(arr!=null)for(int i=0;i<arr.length();i++){double x=arr.get(i);if(Double.isNaN(x)){nan++;continue;}if(!Double.isFinite(x)){infinite++;continue;}valid=true;finite++;mean=mean*((finite-1.0)/finite)+x/finite;min=Math.min(min,x);max=Math.max(max,x);}if(valid)scored++;}
        /**
         * 生成直方图响应中的数值统计。
         * @return 计数及最值和均值，无有限元素时最值和均值为 {@code null}。
         */
        Map<String,Object> data(){return map("sourceRecords",records,"uniqueSites",sites,"scoredRecords",scored,"missingRecords",records-scored,"finiteElements",finite,"nanElements",nan,"infiniteElements",infinite,"elementMin",finite==0?null:min,"elementMean",finite==0?null:mean,"elementMax",finite==0?null:max);}
    }

    /** 在某个坐标激活或移除一个查询。 */
    static class Event {
        /** 触发事件的一基位置。 */
        long p;
        /** 对应的查询。 */
        Q q;
        /** 为真时激活查询，为假时移除。 */
        boolean add;

        /**
         * 创建查询的边界事件。
         * @param p 触发位置。
         * @param q 对应查询。
         * @param add 是否为激活事件。
         */
        Event(long p,Q q,boolean add){this.p=p;this.q=q;this.add=add;}
    }

    /** 沿染色体位置顺序推进，并维护按激活顺序排列的查询。 */
    static class Sweep {
        /** 各染色体按触发位置稳定排序的事件。 */
        Map<String,List<Event>> events=new HashMap<>();
        /** 当前坐标上活动的查询集合。 */
        Set<Q> active=new LinkedHashSet<>();
        /** 当前染色体，初始值为空字符串。 */
        String chrom="";
        /** 当前染色体的事件列表，无对应事件时为 {@code null}。 */
        List<Event> es;
        /** 当前事件列表中下一条未处理事件的下标。 */
        int i;

        /**
         * 从每个查询的一基起点和终点后一位生成事件。
         * @param qs 待遍历查询。
         */
        Sweep(List<Q> qs){for(Q q:qs){List<Event> e=events.computeIfAbsent(q.chrom,c->new ArrayList<>());e.add(new Event(q.start,q,true));e.add(new Event(q.end+1,q,false));}for(List<Event> e:events.values())e.sort(Comparator.comparingLong(x->x.p));}
        /**
         * 推进到指定坐标。同一染色体上的位置须按非降序访问。
         * @param c 已归一化的染色体名称。
         * @param p 当前一基位置。
         * @return 复用的活动查询集合，其内容随下一次调用变化。
         */
        Set<Q> at(String c,long p){if(!c.equals(chrom)){active.clear();chrom=c;es=events.get(c);i=0;}if(es!=null)while(i<es.size()&&es.get(i).p<=p){Event e=es.get(i++);if(e.add)active.add(e.q);else active.remove(e.q);}return active;}
    }

    /**
     * 将源染色体秩和一基位置打包为可排序的长整数。
     * @param rank 安装时验证的染色体秩。
     * @param pos 位于低 32 位的一基位置。
     * @return 先按秩、再按位置比较的键。
     */
    static long genomicKey(int rank,long pos){return ((long)rank<<32)|pos;}
    /**
     * 将相交或相邻的查询合并，再找出可能命中的物理数据块。
     * @param res 提供块首尾边界和染色体秩的资源。
     * @param qs 已确认属于资源染色体的查询。
     * @return 按物理顺序排列的范围。每项依次存起始行号、包含的末行号和合并块数。
     */
    static List<long[]> candidateRanges(Resource res,List<Q> qs){
        List<long[]> intervals=new ArrayList<>();
        for(Q q:qs)intervals.add(new long[]{genomicKey(res.ranks.get(q.chrom),q.start),genomicKey(res.ranks.get(q.chrom),q.end)});
        intervals.sort(Comparator.comparingLong(x->x[0]));
        List<long[]> merged=new ArrayList<>();
        for(long[] interval:intervals){
            if(!merged.isEmpty()&&interval[0]<=merged.get(merged.size()-1)[1]+1)merged.get(merged.size()-1)[1]=Math.max(merged.get(merged.size()-1)[1],interval[1]);
            else merged.add(interval);
        }
        List<long[]> ranges=new ArrayList<>();int i=0;
        for(Block b:res.blocks){
            long first=genomicKey(b.cr,b.p),last=genomicKey(b.dr,b.q);
            while(i<merged.size()&&merged.get(i)[1]<first)i++;
            if(i==merged.size())break;
            if(merged.get(i)[0]>last)continue;
            // Preserve physical source order and decode each selected row only once.
            if(!ranges.isEmpty()&&ranges.get(ranges.size()-1)[1]+1==b.lo){long[] previous=ranges.get(ranges.size()-1);previous[1]=b.hi;previous[2]++;}
            else ranges.add(new long[]{b.lo,b.hi,1});
        }
        return ranges;
    }
    /**
     * 按输入顺序写出每个区间的背景统计，并输出候选扫描计数。
     * @param res 提供坐标和分数投影的资源。
     * @param a 包含区间输入和 gzip 输出路径的选项。
     * @throws Exception 查询、资源或输出校验失败，或读取和写入失败。
     */
    static void summarize(Resource res,Map<String,String>a)throws Exception{List<Q> qs=input(Paths.get(req(a,"input")));for(Q q:qs)if(!res.ranks.containsKey(q.chrom))throw new IOException("Unsupported contig: "+q.chrom);Sweep s=new Sweep(qs);
        List<long[]> ranges=candidateRanges(res,qs);long decoded=0,selectedBlocks=0,selectedRows=0;
        for(long[] range:ranges){selectedBlocks+=range[2];selectedRows+=range[1]-range[0]+1;}
        try(ECCReader r=reader(res.table,projection(Collections.singletonList(RAW),false))){BoxRecord row=r.getRecord();for(long[] range:ranges){r.clearLimit().limit(range[0],range[1]+1).seek(range[0]);while(r.read(row)){decoded++;String c=norm(row.get(0));long p=num(row,1);for(Q q:s.at(c,p))q.stats.add(p,row.get(2));}}}
        res.validate();Path out=Paths.get(req(a,"output")),stage=temp(out);try{try(BufferedWriter w=AnnotateEccProgram.gzipWriter(stage)){w.write("variant_key\tsub_event\tordinal\tchrom\tstart\tend\ttype\tregion_kind\tsource_records\tunique_sites\tscored_records\tmissing_records\tfinite_elements\tnan_elements\tinfinite_elements\telement_min\telement_mean\telement_max\n");for(Q q:qs){Stats z=q.stats;w.write(q.key+"\t"+q.subEvent+"\t"+q.ordinal+"\t"+q.chrom+"\t"+q.start+"\t"+q.end+"\t"+q.type+"\t"+q.region()+"\t"+z.records+"\t"+z.sites+"\t"+z.scored+"\t"+(z.records-z.scored)+"\t"+z.finite+"\t"+z.nan+"\t"+z.infinite+"\t"+(z.finite==0?"NA\tNA\tNA":z.min+"\t"+z.mean+"\t"+z.max)+"\n");}}if(Files.size(stage)>256L*1024*1024)throw new IOException("Summary budget exceeded");publish(stage,out);}finally{Files.deleteIfExists(stage);}
        System.out.println(json(map("queryPlan","merged_candidate_blocks","sourceRows",res.table.numOfRecords(),"totalBlocks",res.blocks.size(),"selectedBlocks",selectedBlocks,"selectedRanges",ranges.size(),"selectedRows",selectedRows,"decodedRows",decoded)));
    }
    /** 按物理顺序接收扫描命中记录的回调。 */
    interface Visit {
        /**
         * 处理一条命中的源记录。
         * @param ordinal 全表零基物理行号。
         * @param position 一基位置。
         * @param row 读取器复用的记录，下一次读取会改写其内容。
         * @return 继续扫描时为真，提前结束时为假。
         * @throws Exception 回调处理失败。
         */
        boolean row(long ordinal, long position, BoxRecord row)throws Exception;
    }
    /**
     * 在游标之后扫描候选块，并将实际命中交给回调。
     * @param res 待查询的资源。
     * @param q 单染色体闭区间。
     * @param after 排除的最末行号，负一表示从头扫描。
     * @param fs 按调用方顺序排列的预测字段。
     * @param alleles 是否连同等位基因列读取。
     * @param maxCandidates 最多允许处理的候选记录数，读到下一条时判定超限。
     * @param v 命中记录回调。
     * @throws Exception 染色体不支持、候选超限或读取和回调失败。
     */
    static void scan(Resource res,Q q,long after,List<String>fs,boolean alleles,long maxCandidates,Visit v)throws Exception{Integer rank=res.ranks.get(q.chrom);if(rank==null)throw new IOException("Unsupported contig: "+q.chrom);long candidates=0;
        try (ECCReader reader = reader(res.table, projection(fs, alleles))) {
            BoxRecord row = reader.getRecord();
            for (Block block : res.blocks) {
                if (block.hi <= after || !block.intersects(rank, q.start, q.end)) continue;
                long first = Math.max(block.lo, after + 1);
                reader.clearLimit().limit(first, block.hi + 1).seek(first);
                long ordinal = first;
                while (reader.read(row)) {
                    if (++candidates > maxCandidates) throw new IOException("Candidate scan budget exceeded");
                    long id = ordinal++;
                    if (q.chrom.equals(norm(row.get(0)))) {
                        long position = num(row, 1);
                        if (position >= q.start && position <= q.end && !v.row(id, position, row)) return;
                    }
                }
            }
        }
    }
    /**
     * 解析命令行给出的单个闭区间。
     * @param a 包含染色体和起止坐标的选项。
     * @return 单个查询。
     * @throws IllegalArgumentException 必需选项缺失或区间无效。
     */
    static Q query(Map<String,String>a){return new Q("query",req(a,"chrom"),lng(req(a,"start")),lng(req(a,"end")),"REGION",1);}
    /**
     * 将 ECC 字段转换为响应支持的值并检查编码体积。
     * @param raw 投影字段值。
     * @return 数值数组的元素列表、文本或空值，特殊浮点值使用文字标签。
     * @throws Exception 字段元素数或编码字节数超限。
     */
    static Object value(Object raw)throws Exception{if(raw==null)return null;if(raw instanceof DoubleArray||raw instanceof FloatArray){int length=raw instanceof DoubleArray?((DoubleArray)raw).length():((FloatArray)raw).length();if(length>FIELD_CAP/5)throw new IOException("Field element budget exceeded");List<Object> a=new ArrayList<>();for(int i=0;i<length;i++){double x=raw instanceof DoubleArray?((DoubleArray)raw).get(i):((FloatArray)raw).get(i);a.add(Double.isFinite(x)?x:Double.isNaN(x)?"NaN":x>0?"Infinity":"-Infinity");}if(json(a).getBytes(StandardCharsets.UTF_8).length>FIELD_CAP)throw new IOException("Field byte budget exceeded");return a;}String s=String.valueOf(raw);if(s.getBytes(StandardCharsets.UTF_8).length>FIELD_CAP)throw new IOException("Field byte budget exceeded");return s;}
    /**
     * 将一条命中记录转换为分页响应中的对象。
     * @param res 提供资源代次标识的资源。
     * @param id 源记录的零基行号。
     * @param chrom 已匹配的归一化染色体。
     * @param position 已匹配的一基位置。
     * @param row 包含等位基因和预测字段的投影记录。
     * @param fs 按投影顺序排列的预测字段。
     * @return 带稳定记录标识的响应对象。
     * @throws Exception 字段超过编码预算。
     */
    static Map<String,Object> record(Resource res,long id,String chrom,long position,BoxRecord row,List<String>fs)throws Exception{Map<String,Object> vals=new LinkedHashMap<>();for(int i=0;i<fs.size();i++)vals.put(fs.get(i),value(row.get(i+4)));return map("ordinal",id,"sourceRecordId",res.generation+":"+id,"chrom",chrom,"pos",position,"ref",value(row.get(2)),"alt",value(row.get(3)),"values",vals);}
    /**
     * 按物理行号返回一页命中记录，并在有下一页时生成游标。
     * @param res 区域背景资源。
     * @param a 包含查询、分页、预算及输出路径的选项。
     * @throws Exception 扫描、预算、资源身份或响应发布失败。
     */
    static void records(Resource res,Map<String,String>a)throws Exception{Q q=query(a);int limit=(int)opt(a,"limit",50,100);long after=Long.parseLong(a.getOrDefault("after","-1"));if(after< -1||after>=res.table.numOfRecords()&&after!=-1)throw new IOException("Invalid physical ordinal cursor");List<String> fs=fields(a);List<Object> items=new ArrayList<>();long[] last={after};boolean[] more={false};int[] bytes={256};
        scan(res,q,after,fs,true,opt(a,"max-candidates",2000000,10000000),(id,position,row)->{if(items.size()==limit){more[0]=true;return false;}Map<String,Object> item=record(res,id,q.chrom,position,row,fs);int len=json(item).getBytes(StandardCharsets.UTF_8).length;if(bytes[0]+len>RESPONSE_CAP-1024){if(items.isEmpty())throw new IOException("Record exceeds response budget");more[0]=true;return false;}bytes[0]+=len+1;items.add(item);last[0]=id;return true;});res.validate();writeJson(Paths.get(req(a,"output")),map("generation",res.generation,"items",items,"nextAfter",more[0]?last[0]:null,"hasMore",more[0]),RESPONSE_CAP);
    }
    /**
     * 为整个区间内的有限 CADD 元素计算直方图和边界外计数。
     * @param res 区域背景资源。
     * @param a 包含查询、分箱边界、预算和输出路径的选项。
     * @throws Exception 字段、区间或分箱无效，或扫描和写出失败。
     */
    static void histogram(Resource res,Map<String,String>a)throws Exception{Q q=query(a);String field=a.getOrDefault("field",RAW);if(!RAW.equals(field))throw new IOException("Only CADD_raw statistics approved");int bins=(int)opt(a,"bins",20,200);double lo=Double.parseDouble(req(a,"min")),hi=Double.parseDouble(req(a,"max"));if(!Double.isFinite(lo)||!Double.isFinite(hi)||!(lo<hi)||!Double.isFinite(hi-lo))throw new IOException("Invalid histogram boundaries");long[] counts=new long[bins],outside=new long[2];Stats z=new Stats();
        scan(res,q,-1,Collections.singletonList(field),false,opt(a,"max-candidates",2000000,10000000),(id,position,row)->{DoubleArray arr=row.get(2);z.add(position,arr);if(arr!=null)for(int i=0;i<arr.length();i++){double x=arr.get(i);if(!Double.isFinite(x))continue;if(x<lo)outside[0]++;else if(x>hi)outside[1]++;else counts[Math.min(bins-1,(int)((x-lo)/(hi-lo)*bins))]++;}return true;});List<Long> cs=new ArrayList<>();List<Double> edges=new ArrayList<>();for(long c:counts)cs.add(c);for(int i=0;i<=bins;i++)edges.add(lo+(hi-lo)*i/bins);res.validate();writeJson(Paths.get(req(a,"output")),map("generation",res.generation,"chrom",q.chrom,"start",q.start,"end",q.end,"field",field,"scope","entire_interval","elementPolicy","all_finite","edges",edges,"counts",cs,"underflow",outside[0],"overflow",outside[1],"statistics",z.data()),RESPONSE_CAP);
    }
    /** 写出 gzip 压缩字节时强制执行累计大小上限。 */
    static class Capped extends FilterOutputStream {
        /** 已计入的字节数。 */
        long n;
        /** 最大累计字节数。 */
        long max;

        /**
         * 创建带累计预算的输出包装，关闭时也关闭下游流。
         * @param o 下游输出流。
         * @param max 最大允许字节数。
         */
        Capped(OutputStream o,long max){super(o);this.max=max;}
        /**
         * 检查预算后写出一个字节。
         * @param b 低八位为待写字节。
         * @throws IOException 超出预算或下游写入失败。
         */
        @Override
        public void write(int b)throws IOException{if(++n>max)throw new IOException("Compressed byte budget exceeded");out.write(b);}
        /**
         * 检查预算后写出给定数组中的一段字节。
         * @param b 源字节数组。
         * @param off 起始下标。
         * @param len 写入字节数。
         * @throws IOException 超出预算或下游写入失败。
         */
        @Override
        public void write(byte[]b,int off,int len)throws IOException{if(n+len>max)throw new IOException("Compressed byte budget exceeded");out.write(b,off,len);n+=len;}
    }
    /**
     * 按物理记录和活动查询顺序写出关系 TSV，并在验证资源身份后原子发布。
     * @param res 提供坐标、等位基因和所选分数列的资源。
     * @param options 包含查询输入、字段、输出路径和预算的选项。
     * @throws Exception 输入、候选数据读取、预算或发布失败。
     */
    static void export(Resource res, Map<String,String> options) throws Exception {
        List<Q> queries = input(Paths.get(req(options, "input")));
        for (Q query : queries) {
            if (!res.ranks.containsKey(query.chrom)) throw new IOException("Unsupported contig: " + query.chrom);
        }
        List<String> fields = fields(options);
        long maxRows = opt(options, "max-rows", 5000000, 5000000);
        long maxBytes = opt(options, "max-bytes", 10L*1024*1024*1024, 10L*1024*1024*1024);
        long maxGzip = opt(options, "max-gzip-bytes", 2L*1024*1024*1024, 2L*1024*1024*1024);
        // 空键或多重前缀会影响旧索引的查询映射，此时沿用全表顺序读取。
        List<long[]> ranges = res.stableContigKeys ? candidateRanges(res, queries)
                : Collections.singletonList(new long[]{0, res.table.numOfRecords() - 1});
        Sweep sweep = new Sweep(queries);
        Path output = Paths.get(req(options, "output"));
        Path stage = temp(output);
        long rows = 0, bytes = 0;
        try {
            try (Capped capped = new Capped(Files.newOutputStream(stage), maxGzip);
                 GZIPOutputStream gzip = new GZIPOutputStream(capped, 65536);
                 ECCReader reader = reader(res.table, projection(fields, true))) {
                String header = "variant_key\tsub_event\tchrom\tstart\tend\ttype\tgeneration\tphysical_ordinal\trecord_chrom\tpos\tref\talt\t"
                        + String.join("\t", fields) + "\n";
                byte[] headerBytes = header.getBytes(StandardCharsets.UTF_8);
                if (headerBytes.length > maxBytes) throw new IOException("Uncompressed byte budget exceeded");
                gzip.write(headerBytes);
                bytes += headerBytes.length;
                BoxRecord row = reader.getRecord();
                StringBuilder values = new StringBuilder();
                for (long[] range : ranges) {
                    long ordinal = range[0];
                    reader.clearLimit().limit(ordinal, range[1] + 1).seek(ordinal);
                    while (reader.read(row)) {
                        long id = ordinal++;
                        String chrom = norm(row.get(0));
                        long position = num(row, 1);
                        Set<Q> active = sweep.at(chrom, position);
                        if (active.isEmpty()) continue;
                        values.setLength(0);
                        values.append(json(value(row.get(2)))).append('\t').append(json(value(row.get(3))));
                        for (int i = 0; i < fields.size(); i++) values.append('\t').append(json(value(row.get(i + 4))));
                        for (Q query : active) {
                            if (++rows > maxRows) throw new IOException("Export row budget exceeded");
                            String line = query.key + "\t" + query.subEvent + "\t" + query.chrom + "\t" + query.start + "\t" + query.end + "\t"
                                    + query.type + "\t" + res.generation + "\t" + id + "\t" + chrom + "\t" + position
                                    + "\t" + values + "\n";
                            byte[] data = line.getBytes(StandardCharsets.UTF_8);
                            if (data.length > 1024*1024 || bytes + data.length > maxBytes) {
                                throw new IOException("Export byte budget exceeded");
                            }
                            gzip.write(data);
                            bytes += data.length;
                        }
                    }
                }
            }
            res.validate();
            publish(stage, output);
            System.out.println(json(map("generation", res.generation, "rows", rows, "uncompressedBytes", bytes,
                    "gzipBytes", Files.size(output), "relationshipUnit", "SV x physical occurrence")));
        } finally {
            Files.deleteIfExists(stage);
        }
    }
    /**
     * 解析子命令允许的旗标，保留原值后检查字段、坐标及执行预算。
     * @param action 子命令。
     * @param args 含子命令及旗标值的原始参数。
     * @return 以无前缀旗标名为键的参数映射。
     * @throws IllegalArgumentException 命令或参数无效。
     */
    static Map<String,String> options(String action, String[] args) {
        String required;
        String optional;
        switch (action) {
            case "install": required = "context ecc assembly"; optional = "release"; break;
            case "describe": required = "context"; optional = ""; break;
            case "validate": required = "context"; optional = "generation"; break;
            case "summarize": required = "context input output"; optional = "generation"; break;
            case "export":
                required = "context input output";
                optional = "generation fields max-rows max-bytes max-gzip-bytes";
                break;
            case "records":
                required = "context chrom start end output";
                optional = "generation fields limit after max-candidates";
                break;
            case "histogram":
                required = "context chrom start end output min max";
                optional = "generation field bins max-candidates";
                break;
            default: throw new IllegalArgumentException("Unknown command");
        }
        CommandParser parser = new CommandParser();
        Set<String> requiredNames = new HashSet<>(Arrays.asList(required.split(" ")));
        for (String key : (required + " " + optional).trim().split(" ")) {
            parser.addOption(CommandOption.named("--" + key).converter(String.class).arity(1)
                    .required(requiredNames.contains(key)).build());
        }
        OptionValues parsed;
        try {
            parsed = parser.parse(Arrays.copyOfRange(args, 1, args.length));
        } catch (ParameterException error) {
            throw new IllegalArgumentException(error.getMessage(), error);
        }
        if (parsed.isHelp()) throw new IllegalArgumentException("Expected --flag value");
        Map<String,String> values = new HashMap<>();
        for (CommandOption option : parsed.passedOptions()) {
            String name = option.name();
            values.put(name.substring(2), parsed.value(name));
        }
        for (String key : requiredNames) req(values, key);
        switch (action) {
            case "export":
                fields(values);
                opt(values, "max-rows", 5000000, 5000000);
                opt(values, "max-bytes", 10L*1024*1024*1024, 10L*1024*1024*1024);
                opt(values, "max-gzip-bytes", 2L*1024*1024*1024, 2L*1024*1024*1024);
                break;
            case "records":
                query(values);
                fields(values);
                opt(values, "limit", 50, 100);
                opt(values, "max-candidates", 2000000, 10000000);
                if (Long.parseLong(values.getOrDefault("after", "-1")) < -1) {
                    throw new IllegalArgumentException("Invalid cursor");
                }
                break;
            case "histogram":
                query(values);
                opt(values, "bins", 20, 200);
                opt(values, "max-candidates", 2000000, 10000000);
                break;
            default:
                break;
        }
        return values;
    }
    /**
     * 安装、验证或查询 dbNSFP 区域资源。
     * @param args 子命令及其参数。无参数或首参数为 {@code --help} 时打印用法。
     * @throws Exception 参数、资源、读取或写出校验失败。
     */
    public static void main(String[] args) throws Exception {
        if (args.length == 0 || args[0].equals("--help")) {
            System.out.println("DbnsfpContextProgram install|describe|validate|summarize|records|export|histogram --context ECC [--output PATH]."
                    + " install: --ecc PATH --assembly GRCh38; summarize/export: --input VCF/BED/TSV;"
                    + " records/histogram: --chrom C --start S --end E");
            return;
        }
        String action = args[0];
        Map<String,String> options = options(action, args);
        if (action.equals("install")) {
            install(options);
            return;
        }
        Path context = Paths.get(req(options, "context"));
        if (action.equals("describe")) {
            Binding binding = new Binding(context);
            Map<String,String> metadata = binding.metadata;
            System.out.println(json(map("assembly", required(metadata, "assembly"), "ecc", binding.source.toString(),
                    "generation", required(metadata, "generation"), "eccSha256", required(metadata, "eccSha256"),
                    "schemaSha256", required(metadata, "schemaSha256"), "records", binding.records)));
            return;
        }
        Resource resource = new Resource(context);
        if (options.containsKey("generation") && !resource.generation.equals(options.get("generation"))) {
            throw new IOException("Requested generation unavailable");
        }
        switch (action) {
            case "validate":
                resource.validate();
                Map<String,Object> validation=map("generation",resource.generation,"assembly",resource.m.get("assembly"),"valid",true,"ecc",resource.ecc.toString(),
                        "eccSha256",resource.m.get("eccSha256"),"schemaSha256",resource.m.get("schemaSha256"),"indexSha256",resource.m.get("indexSha256"),
                        "release",resource.m.get("release"),"records",resource.table.numOfRecords());
                if(!resource.blocks.isEmpty()){Block first=resource.blocks.get(0);for(Map.Entry<String,Integer> rank:resource.ranks.entrySet())if(rank.getValue()==first.cr){validation.put("firstContig",rank.getKey());break;}validation.put("firstPosition",first.p);}
                System.out.println(json(validation));
                break;
            case "summarize": summarize(resource, options); break;
            case "records": records(resource, options); break;
            case "export": export(resource, options); break;
            case "histogram": histogram(resource, options); break;
            default: throw new IllegalArgumentException("Unknown command");
        }
    }
}
