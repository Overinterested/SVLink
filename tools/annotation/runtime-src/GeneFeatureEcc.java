package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import edu.sysu.pmglab.container.list.IntDList;
import edu.sysu.pmglab.container.list.ByteDList;
import edu.sysu.pmglab.container.list.DList;
import edu.sysu.pmglab.container.list.LongDList;
import edu.sysu.pmglab.container.intervaltree.inttree.IntIntervalTree;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.policy.DefaultBlockPolicy;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import static edu.sysu.pmglab.sdfa.command.AnnotateEccProgram.*;

/** 构建、校验和查询只读的基因与 RNA 模型。模型由多个任务共享，保留原始特征及其源行号。 */
public final class GeneFeatureEcc {
    /** 当前列式模型在 ECC 元数据中的格式标识。 */
    static final String SCHEMA="svevi-gene-rna/v2";
    /** 扁平源记录的列顺序，同时决定全字段校验摘要的顺序。 */
    static final String[] SOURCE={"contig","contig_rank","start","end","feature_type","source","record_id","name","parent_id","strand","ref","alt","attributes"};
    /** 按特征保存的附加字段在源记录中的下标。 */
    static final int[] PAYLOAD={5,6,7,8,9,10,11,12};
    /** 排序检查和索引构建所需的模型列，顺序与 {@link ModelKey} 读取的投影一致。 */
    private static final String[] HEADER_FIELDS = {
            "contig", "contig_rank", "gene_start", "gene_end", "lookup_start", "lookup_end", "gene_id",
            "row_kind", "start", "end", "strand", "record_id", "RNA_Count"
    };
    /** 还原源特征时使用的扁平记录结构。 */
    static final FieldCollection SOURCE_FIELDS=sourceFields();

    /** 禁止实例化命令入口。 */
    private GeneFeatureEcc(){}

    /**
     * 每次执行一个转换、校验或查询命令，按位置接收路径及查询参数。
     * @param args 命令名及其参数，路径可以与命令名或帮助选项同名。
     * @throws IllegalArgumentException 命令、参数个数、坐标或距离不合法。
     * @throws Exception 读取、转换或校验模型失败。
     */
    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            throw new IllegalArgumentException("GeneFeatureEcc convert SOURCE OUTPUT | verify SOURCE MODEL | query MODEL CHROM START END UP DOWN");
        }
        CommandParser parser = new CommandParser();
        for (String name : new String[]{"convert", "verify", "query"}) {
            parser.addOption(CommandOption.named(name).converter(String[].class)
                    .arity("query".equals(name) ? 6 : 2).greedy(true).build());
        }
        String command = args[0];
        if (command.isEmpty() || !parser.contains(command) || "--help".equals(command) || "-h".equals(command)) {
            throw new IllegalArgumentException("Unknown gene command: " + command);
        }
        // ECC 允许连续选项，此入口只接受一条命令，额外的选项也按参数过多处理。
        if (!parser.get(command).arity().contains(args.length - 1)) {
            throw new IllegalArgumentException("query".equals(command) ? "query MODEL CHROM START END UP DOWN"
                    : "convert".equals(command) ? "convert SOURCE OUTPUT" : "verify SOURCE MODEL");
        }
        String[] values = parser.parse(args).value(command);
        switch (command) {
            case "convert":
                convert(Paths.get(values[0]), Paths.get(values[1]));
                break;
            case "verify":
                verify(Paths.get(values[0]), Paths.get(values[1]));
                break;
            case "query":
                int start = Integer.parseInt(values[2]), end = Integer.parseInt(values[3]);
                int up = distance(values[4]), down = distance(values[5]);
                query(Paths.get(values[0]), values[1], start, end, up, down);
                break;
        }
    }

    /**
     * 解析上游或下游的扩展距离。
     * @param token 十进制碱基数。
     * @return 介于零与一百万之间的距离，包含两端。
     * @throws IllegalArgumentException 距离不是整数或超出允许范围。
     */
    static int distance(String token){int n=Integer.parseInt(token);if(n<0||n>1000000)throw new IllegalArgumentException("Gene distance must be 0..1000000 bp");return n;}
    /**
     * 判定资源是否声明了当前基因模型格式。
     * @param table 待检查的资源表。
     * @return 格式标识包含 {@link #SCHEMA} 时为真。
     */
    static boolean isModel(ECCTable table){List<String> v=table.getMetas("resource.schema");return v!=null&&v.contains(SCHEMA);}
    /**
     * 按名称读取模型和源表中位宽不同的整数字段。
     * @param r 当前记录。
     * @param f 字段名。
     * @return 扩展为长整数的值。
     */
    static long n(BoxRecord r,String f){return r.<Number>get(f).longValue();}
    /**
     * 按注释程序的约定读取文本，缺失值表示为空串。
     * @param r 当前记录。
     * @param f 字段名。
     * @return 对应字段的文本。
     */
    static String s(BoxRecord r,String f){return text(r.get(f));}
    /**
     * 从属性提取基因标识，只有基因声明行可以回退到记录标识。
     * @param r 扁平源记录。
     * @return 所属基因的标识。
     * @throws IOException 无法确定所属基因。
     */
    static String geneId(BoxRecord r)throws IOException{
        String id=parseAttributes(s(r,"attributes")).get("gene_id");
        if(optional(id)==null&&"gene".equals(s(r,"feature_type")))id=s(r,"record_id");
        if(optional(id)==null)throw new IOException("Feature without gene_id; refusing silent loss");return id;
    }
    /**
     * 提取特征所属的转录本。
     * @param r 扁平源记录。
     * @return 转录本标识，未指定时返回空串并归入基因头行。
     */
    static String transcriptId(BoxRecord r){String id=parseAttributes(s(r,"attributes")).get("transcript_id");return optional(id)==null?"":id;}
    /**
     * 转换模型头行使用的链方向编码。
     * @param strand 原始链方向。
     * @return 正链为零，负链为一，其他值为二。
     */
    static int strandCode(long strand){return strand==1?0:strand==-1?1:2;}
    /**
     * 将模型链方向编码转换为扁平记录的链方向值。
     * @param code 基因模型的链方向编码。
     * @return 编码为零时返回一，编码为一时返回负一，其他编码返回零。
     */
    static int strandValue(int code){return code==0?1:code==1?-1:0;}
    /**
     * 校验扁平 GTF 表的列数、字段顺序及类型。
     * @param t 待转换或验证的源表。
     * @throws IOException 源表不符合固定列结构。
     */
    static void checkSource(ECCTable t)throws IOException{
        if(t.getFields().numOfFields()!=SOURCE.length)throw new IOException("Only audited flat GTF schema supported");
        for(int i=0;i<SOURCE.length;i++){
            String type=i==1||i==9?"int32":i==2||i==3?"int64":"string";
            if(!t.getFields().getField(i).fullName().equals(SOURCE[i])||!t.getFields().getField(i).type().getName().equals(type))
                throw new IOException("Unexpected source schema at "+SOURCE[i]);
        }
    }
    /**
     * 汇总注释和资源元数据中的组装声明。
     * @param source 源表或模型表。
     * @return 组装名称，未声明时返回 {@code null}。
     * @throws IOException 同一表中存在不同的组装声明。
     */
    static String sourceAssembly(ECCTable source)throws IOException{
        String assembly=null;for(String key:Arrays.asList("annotation.assembly","resource.assembly")){
            List<String> values=source.getMetas(key);if(values!=null)for(String value:values){if(assembly!=null&&!assembly.equals(value))throw new IOException("Conflicting source assembly metadata");assembly=value;}
        }return assembly;
    }
    /**
     * 创建列式基因模型的写出配置，绑定源文件摘要与来源信息。
     * @param file 模型输出路径。
     * @param source 扁平源表。
     * @param sourcePath 计算摘要的源文件路径。
     * @return 包含字段、元数据和分块策略的写出配置。
     * @throws Exception 源文件摘要计算或组装校验失败。
     */
    static ECCOutputOption modelOption(Path file,ECCTable source,Path sourcePath)throws Exception{
        ECCOutputOption o=new ECCOutputOption(file.toFile()).addMeta("resource.schema",SCHEMA)
            .addMeta("resource.coordinate_system","1-based-inclusive")
            .addMeta("resource.feature_encoding","paired typed columns; exact source attributes")
            .addMeta("resource.order","gene headers: contig_rank,contig,gene_start,gene_end,gene_id; RNA: start,end,record_id within gene")
            .addMeta("resource.boundary_policy","gene_start/end=exon hull; lookup_start/end include ALL original features; no-exon fallback=all features")
            .addMeta("resource.strand_encoding","0=positive,1=negative,2=unknown")
            .addMeta("resource.source_sha256",sha256(sourcePath));
        String assembly=sourceAssembly(source);if(assembly!=null)o.addMeta("resource.assembly",assembly);
        for(String key:Arrays.asList("annotation.source","annotation.release","annotation.schema_version","resource.name","resource.release")){
            List<String> values=source.getMetas(key);if(values!=null)for(String value:values)o.addMeta("source."+key,value);
        }
        o.addField("contig",FieldType.string).addField("contig_rank",FieldType.int32)
         .addField("gene_start",FieldType.int32).addField("gene_end",FieldType.int32)
         .addField("lookup_start",FieldType.int32).addField("lookup_end",FieldType.int32)
         .addField("gene_id",FieldType.string).addField("row_kind",FieldType.int8)
         .addField("start",FieldType.int32).addField("end",FieldType.int32).addField("strand",FieldType.int8)
         .addField("record_id",FieldType.string).addField("RNA_Count",FieldType.int32)
         .addField("feature_starts",FieldType.int32List).addField("feature_ends",FieldType.int32List)
         .addField("feature_types",FieldType.stringList);
        for(int field:PAYLOAD)o.addField("feature_"+SOURCE[field],field==9?FieldType.int8List:FieldType.stringList);
        o.addField("feature_source_ordinals",FieldType.int64List).addField("has_exons",FieldType.bool);
        o.setBlockPolicy(modelPolicy());
        return o;
    }
    /**
     * 为中间模型和带索引的模型创建相同的分块策略。
     * @return 期望每块包含 128 行的独立策略实例。
     */
    static DefaultBlockPolicy modelPolicy(){return new DefaultBlockPolicy().setPreferredRecordsPerBlock(128).setMaxMemoryPerBlock(1048576).setPreferredFlushMemory(65536);}
    /**
     * 将扁平源特征分组为基因头行和 RNA 行，通过索引校验后原子移动到输出路径。
     * @param input 扁平 GTF 文件。
     * @param output 尚不存在的模型路径。
     * @throws Exception 输入不合法、输出已存在、排序、校验或文件操作失败。
     */
    static void convert(Path input,Path output)throws Exception{
        input=input.toAbsolutePath();output=output.toAbsolutePath();
        if(Files.exists(output))throw new IOException("Output already exists: "+output);
        ECCTable source=new ECCTable(input.toFile());checkSource(source);sourceAssembly(source);Files.createDirectories(output.getParent());
        Path work=Files.createTempDirectory(output.getParent(),".gene-build-");
        try{
            Path tagged=work.resolve("tagged.ecc"),grouped=work.resolve("grouped.ecc"),raw=work.resolve("model.ecc"),ready=work.resolve("ready.ecc");
            Map<String,int[]> bounds=new HashMap<>();Map<String,Long> qa=new LinkedHashMap<>();
            for(String key:Arrays.asList("genesWithoutExons","transcriptsWithoutExons","geneDeclarationsNotContainingExons","transcriptDeclarationsNotContainingExons"))qa.put(key,0L);
            ECCOutputOption taggedOption=new ECCOutputOption(tagged.toFile()).addFields(source.getFields())
                .addField("model_gene_id",FieldType.string).addField("model_source_ordinal",FieldType.int64);
            try(ECCReader reader=new ECCReader(source);ECCWriter writer=taggedOption.instance()){
                BoxRecord r=reader.getRecord(),target=writer.getRecord();long ordinal=0;
                while(reader.read(r)){
                    if(coordinate(r,"end")<coordinate(r,"start"))throw new IOException("Feature END precedes START at source ordinal "+ordinal);
                    long sourceStrand=n(r,"strand");if(sourceStrand!=1&&sourceStrand!=-1&&sourceStrand!=0)throw new IOException("Invalid source strand at ordinal "+ordinal);
                    for(int i=0;i<SOURCE.length;i++)target.set(i,r.get(i));String gid=geneId(r);target.set(13,gid);target.set(14,ordinal++);writer.write(target);
                    String key=s(r,"contig")+'\t'+gid;int[] b=bounds.computeIfAbsent(key,k->new int[]{Integer.MAX_VALUE,0,Integer.MAX_VALUE,0});
                    int a=coordinate(r,"start"),e=coordinate(r,"end");b[2]=Math.min(b[2],a);b[3]=Math.max(b[3],e);if("exon".equals(s(r,"feature_type"))){b[0]=Math.min(b[0],a);b[1]=Math.max(b[1],e);}}
            }
            System.out.println("[gene-convert] grouping source features");
            externalSort(tagged,grouped,bounds,work);
            bounds.clear();
            Files.delete(tagged);
            ECCOutputOption rawOption=modelOption(raw,source,input);long genes=0,rnas=0;
            try(ECCReader reader=new ECCReader(new ECCTable(grouped.toFile()));ECCWriter writer=rawOption.instance()){
                BoxRecord r=reader.getRecord();String last=null;List<BoxRecord> group=new ArrayList<>();
                while(reader.read(r)){
                    String key=s(r,"contig")+'\t'+s(r,"model_gene_id");
                    if(last!=null&&!last.equals(key)){rnas+=writeGene(group,writer,qa);genes++;group.clear();}
                    group.add(r.clone());last=key;
                }
                if(!group.isEmpty()){rnas+=writeGene(group,writer,qa);genes++;}
            }
            Files.delete(grouped);
            System.out.println("[gene-convert] indexing headers genes="+genes+" rnas="+rnas);
            indexAndCopy(raw,ready,qa);
            try(Store store=new Store(ready)){if(store.genes.size()!=genes)throw new IOException("Gene index count differs");}
            Files.move(ready,output,StandardCopyOption.ATOMIC_MOVE);
            System.out.println(json(map("schema",SCHEMA,"sourceFeatures",source.numOfRecords(),"genes",genes,"rnas",rnas,"outputBytes",Files.size(output),"buildQa",qa)));
        }finally{deleteStage(work);}
    }
    /**
     * 生成外部字节排序用的固定宽度数值键。
     * @param n 染色体编号或坐标。
     * @return 前补零后最右侧的十个字符。
     */
    static String padded(long n){String value="0000000000"+n;return value.substring(value.length()-10);}
    /**
     * 以染色体、基因范围和标识为键进行外部排序，按原字段编码往返传递特征。
     * @param source 带基因标识及源行号的中间表。
     * @param target 排序后的中间表。
     * @param bounds 每个基因的外显子范围及全部特征范围。
     * @param work 排序临时文件目录。
     * @throws Exception 分组键、排序进程或记录读写异常。
     */
    static void externalSort(Path source,Path target,Map<String,int[]> bounds,Path work)throws Exception{
        ECCTable table=new ECCTable(source.toFile());Path sorted=Files.createTempFile(work,"sort-",".tsv");
        ProcessBuilder builder=new ProcessBuilder("sort","-S","64M","-T",work.toString());builder.environment().put("LC_ALL","C");
        builder.redirectOutput(sorted.toFile()).redirectError(ProcessBuilder.Redirect.INHERIT);Process process=builder.start();
        try{
            try(BufferedWriter stream=new BufferedWriter(new OutputStreamWriter(process.getOutputStream(),StandardCharsets.UTF_8),65536);ECCReader reader=new ECCReader(table)){
                BoxRecord row=reader.getRecord();while(reader.read(row)){
                    String contig=s(row,"contig"),gene=s(row,"model_gene_id");
                    if(contig.indexOf('\t')>=0||gene.indexOf('\t')>=0||contig.indexOf('\n')>=0||gene.indexOf('\n')>=0)throw new IOException("Control character in identity");
                    String key=padded(n(row,"contig_rank"))+"\t"+contig+"\t";
                    int[] b=bounds.get(contig+'\t'+gene);if(b==null)throw new IOException("Missing gene bounds");
                    key+=padded(b[1]>0?b[0]:b[2])+"\t"+padded(b[1]>0?b[1]:b[3])+"\t"+gene;
                    ByteArrayOutputStream bytes=new ByteArrayOutputStream();DataOutputStream data=new DataOutputStream(bytes);
                    for(int i=0;i<row.numOfFields();i++){Object raw=row.get(i);if(raw==null){data.writeInt(-1);continue;}Bytes value=row.getField(i).type().encode(raw);data.writeInt(value.length());data.write(value.bytes(),value.offset(),value.length());}
                    stream.write(key);stream.write('\t');stream.write(Base64.getEncoder().encodeToString(bytes.toByteArray()));stream.newLine();
                }
            }
            if(process.waitFor()!=0)throw new IOException("External sort failed");
            ECCOutputOption option=new ECCOutputOption(target.toFile()).addFields(table.getFields()).addMetas(table.getMetas());
            try(BufferedReader stream=Files.newBufferedReader(sorted,StandardCharsets.UTF_8);ECCWriter writer=option.instance()){
                BoxRecord row=writer.getRecord();String line;
                while((line=stream.readLine())!=null){byte[] bytes=Base64.getDecoder().decode(line.substring(line.lastIndexOf('\t')+1));DataInputStream data=new DataInputStream(new ByteArrayInputStream(bytes));
                    for(int i=0;i<row.numOfFields();i++){int length=data.readInt();if(length==-1){row.set(i,null);continue;}if(length<0||length>bytes.length)throw new IOException("Invalid sorted field");byte[] value=new byte[length];data.readFully(value);row.set(i,row.getField(i).type().decode(new Bytes(value)));}writer.write(row);
                }
            }
        }finally{if(process.isAlive()){process.destroyForcibly();process.waitFor();}Files.deleteIfExists(sorted);}
    }
    /** 从可复用的模型行中保存排序键，以便与下一行比较。 */
    static final class ModelKey implements Comparable<ModelKey>{
        /** 染色体排序编号。 */
        final int rank;
        /** 基因范围起点。 */
        final int gs;
        /** 基因范围终点。 */
        final int ge;
        /** 基因头行为零，RNA 行为一。 */
        final int kind;
        /** 当前记录起点。 */
        final int start;
        /** 当前记录终点。 */
        final int end;
        /** 源染色体名。 */
        final String contig;
        /** 基因标识。 */
        final String gene;
        /** 基因或转录本的记录标识。 */
        final String id;

        /**
         * 读取排序键，不保存记录本身。
         * @param r 按 {@link #HEADER_FIELDS} 投影的行。
         */
        ModelKey(BoxRecord r) {
            contig = text(r.get(0));
            rank = r.get(1);
            gs = r.get(2);
            ge = r.get(3);
            gene = text(r.get(6));
            kind = r.<Byte>get(7);
            start = r.get(8);
            end = r.get(9);
            id = text(r.get(11));
        }

        /**
         * 先比较染色体和基因，再按行种类、记录区间及标识排序。
         * @param o 另一条模型记录的排序键。
         * @return 当前键在前、相等或在后时分别返回负数、零或正数。
         */
        public int compareTo(ModelKey o){int c=Integer.compare(rank,o.rank);if(c==0)c=contig.compareTo(o.contig);if(c==0)c=Integer.compare(gs,o.gs);if(c==0)c=Integer.compare(ge,o.ge);if(c==0)c=gene.compareTo(o.gene);if(c==0)c=Integer.compare(kind,o.kind);if(c==0)c=Integer.compare(start,o.start);if(c==0)c=Integer.compare(end,o.end);if(c==0)c=id.compareTo(o.id);return c;}
    }
    /**
     * 按转录本归组同一基因的特征，先写基因头行，再按区间和标识写 RNA 行。
     * @param records 同一染色体和基因的非空记录组。
     * @param writer 当前模型写入器。
     * @param qa 累加外显子缺失和声明范围异常次数的统计表。
     * @return 写出的 RNA 行数。
     * @throws Exception 链方向冲突、坐标不合法或写入失败。
     */
    static int writeGene(List<BoxRecord> records,ECCWriter writer,Map<String,Long> qa)throws Exception{
        TreeMap<String,List<BoxRecord>> transcripts=new TreeMap<>();List<BoxRecord> header=new ArrayList<>();
        int gs=Integer.MAX_VALUE,ge=0,ls=Integer.MAX_VALUE,le=0,strand=2;boolean hasExons=false;
        String gid=s(records.get(0),"model_gene_id");
        for(BoxRecord r:records){int a=coordinate(r,"start"),b=coordinate(r,"end");ls=Math.min(ls,a);le=Math.max(le,b);
            if("exon".equals(s(r,"feature_type"))){hasExons=true;gs=Math.min(gs,a);ge=Math.max(ge,b);}
            int code=strandCode(n(r,"strand"));if(code!=2){if(strand!=2&&strand!=code)throw new IOException("Conflicting gene strands: "+gid);strand=code;}
            String tid=transcriptId(r);if(tid.isEmpty())header.add(r);else transcripts.computeIfAbsent(tid,k->new ArrayList<>()).add(r);
        }
        if(!hasExons){gs=ls;ge=le;qa.merge("genesWithoutExons",1L,Long::sum);}
        else for(BoxRecord r:header)if("gene".equals(s(r,"feature_type"))&&(coordinate(r,"start")>gs||coordinate(r,"end")<ge)){qa.merge("geneDeclarationsNotContainingExons",1L,Long::sum);break;}
        for(List<BoxRecord> transcript:transcripts.values()){
            int exonStart=Integer.MAX_VALUE,exonEnd=0;for(BoxRecord r:transcript)if("exon".equals(s(r,"feature_type"))){exonStart=Math.min(exonStart,coordinate(r,"start"));exonEnd=Math.max(exonEnd,coordinate(r,"end"));}
            if(exonEnd==0)qa.merge("transcriptsWithoutExons",1L,Long::sum);
            else for(BoxRecord r:transcript)if("transcript".equals(s(r,"feature_type"))&&(coordinate(r,"start")>exonStart||coordinate(r,"end")<exonEnd)){qa.merge("transcriptDeclarationsNotContainingExons",1L,Long::sum);break;}
        }
        // Header payload also retains original gene boundaries and any transcript-free feature.
        writeModelRow(records.get(0),header,writer,gs,ge,ls,le,strand,gid,0,gid,transcripts.size(),hasExons);
        List<Map.Entry<String,List<BoxRecord>>> ordered=new ArrayList<>(transcripts.entrySet());
        ordered.sort(Comparator.<Map.Entry<String,List<BoxRecord>>>comparingInt(e->minStart(e.getValue())).thenComparingInt(e->maxEnd(e.getValue())).thenComparing(Map.Entry::getKey));
        for(Map.Entry<String,List<BoxRecord>> entry:ordered)writeModelRow(records.get(0),entry.getValue(),writer,gs,ge,ls,le,strand,gid,1,entry.getKey(),0,hasExons);
        return transcripts.size();
    }
    /**
     * 计算一组特征的最小起点。
     * @param rows 同一转录本的源记录。
     * @return 最小起点，空组返回 {@link Integer#MAX_VALUE}。
     */
    static int minStart(List<BoxRecord> rows){int a=Integer.MAX_VALUE;for(BoxRecord r:rows)a=Math.min(a,coordinate(r,"start"));return a;}
    /**
     * 计算一组特征的最大终点。
     * @param rows 同一转录本的源记录。
     * @return 最大终点，空组返回零。
     */
    static int maxEnd(List<BoxRecord> rows){int a=0;for(BoxRecord r:rows)a=Math.max(a,coordinate(r,"end"));return a;}
    /**
     * 按区间、类型、源行号就地排序特征，再将各列按同一顺序写入一条模型记录。
     * @param seed 提供染色体名称和编号的源记录。
     * @param rows 当前记录包含的特征，基因头行允许没有特征。
     * @param writer 当前模型写入器。
     * @param gs 基因起点。
     * @param ge 基因终点。
     * @param ls 包含全部源特征的查找范围起点。
     * @param le 查找范围终点。
     * @param strand 模型链方向编码。
     * @param gid 基因标识。
     * @param kind 头行为零，RNA 行为一。
     * @param id 当前基因或转录本标识。
     * @param rnaCount 头行之后的 RNA 行数，RNA 行自身填零。
     * @param hasExons 当前基因是否有外显子。
     * @throws IOException 写出模型记录失败。
     */
    static void writeModelRow(BoxRecord seed,List<BoxRecord> rows,ECCWriter writer,int gs,int ge,int ls,int le,int strand,String gid,int kind,String id,int rnaCount,boolean hasExons)throws IOException{
        rows.sort(Comparator.comparingInt((BoxRecord r)->coordinate(r,"start")).thenComparingInt(r->coordinate(r,"end")).thenComparing(r->s(r,"feature_type")).thenComparingLong(r->n(r,"model_source_ordinal")));
        long[] ordinals=new long[rows.size()];for(int i=0;i<rows.size();i++)ordinals[i]=n(rows.get(i),"model_source_ordinal");
        BoxRecord target=writer.getRecord();target.clear();
        target.set(0, s(seed, "contig"));
        target.set(1, seed.get("contig_rank"));
        target.set(2, gs);
        target.set(3, ge);
        target.set(4, ls);
        target.set(5, le);
        target.set(6, gid);
        target.set(7, (byte) kind);
        target.set(8, kind == 0 ? gs : minStart(rows));
        target.set(9, kind == 0 ? ge : maxEnd(rows));
        target.set(10, (byte) strand);
        target.set(11, id);
        target.set(12, rnaCount);
        setFeatures(target, rows, ordinals);
        target.set("has_exons", hasExons);
        writer.write(target);
    }
    /**
     * 按特征原有顺序填充配对的坐标、类型、附加字段和源行号列。
     * @param target 待写入的模型记录。
     * @param rows 已排序的扁平特征。
     * @param ordinals 与特征一一对应的零基源行号。
     * @throws IllegalArgumentException 原始链方向不是负一、零或一，或坐标不合法。
     */
    static void setFeatures(BoxRecord target,List<BoxRecord> rows,long[] ordinals){
        int[] starts=new int[rows.size()],ends=new int[rows.size()];DList<String> types=DList.init(rows.size());
        for(int i=0;i<rows.size();i++){starts[i]=coordinate(rows.get(i),"start");ends[i]=coordinate(rows.get(i),"end");types.add(s(rows.get(i),"feature_type"));}
        target.set("feature_starts",IntDList.wrap(starts));target.set("feature_ends",IntDList.wrap(ends));target.set("feature_types",types);
        for(int field:PAYLOAD){
            if(field==9){byte[] strands=new byte[rows.size()];for(int i=0;i<rows.size();i++){long strand=n(rows.get(i),"strand");if(strand!=-1&&strand!=0&&strand!=1)throw new IllegalArgumentException("Unsupported source strand: "+strand);strands[i]=(byte)strand;}target.set("feature_strand",ByteDList.wrap(strands));}
            else {
                DList<String> values = DList.init(rows.size());
                for (BoxRecord row : rows) values.add(row.get(field));
                target.set("feature_" + SOURCE[field], values);
            }
        }target.set("feature_source_ordinals",LongDList.wrap(ordinals));
    }
    /**
     * 先投影模型头部字段校验顺序并生成索引，再完整复制记录和元数据。
     * @param source 按当前模型结构生成的中间文件。
     * @param target 包含索引选项的输出文件。
     * @param qa 转换期间累计的质量统计。
     * @throws Exception 模型顺序、分区、基因唯一性校验或文件读写失败。
     */
    static void indexAndCopy(Path source,Path target,Map<String,Long> qa)throws Exception{
        ECCTable table = new ECCTable(source.toFile());
        Map<String,String> contigs = new LinkedHashMap<>(), genes = new LinkedHashMap<>();
        long ordinal = 0, contigStart = 0;
        ModelKey previous = null;
        try (ECCReader reader = new ECCInputOption(table).clearFields().addFields(HEADER_FIELDS).instance()) {
            BoxRecord r = reader.getRecord();
            for (int i = 0; i < HEADER_FIELDS.length; i++) {
                if (r.indexOf(HEADER_FIELDS[i]) != i) throw new IOException("Unexpected model field: " + HEADER_FIELDS[i]);
            }
            while (reader.read(r)) {
                ModelKey key = new ModelKey(r);
                if (previous != null && previous.compareTo(key) > 0) throw new IOException("Unsorted model");
                if (previous == null || !key.contig.equals(previous.contig)) {
                    if (previous != null) contigs.put(previous.contig, contigStart + "-" + (ordinal - 1));
                    if (contigs.containsKey(key.contig)) throw new IOException("Noncontiguous contig");
                    contigStart = ordinal;
                }
                if (key.kind == 0) {
                    String id = key.contig + '\t' + key.gene;
                    if (genes.containsKey(id)) throw new IOException("Duplicate gene header");
                    int lookupStart = r.get(4), lookupEnd = r.get(5), rnaCount = r.get(12);
                    byte strand = r.get(10);
                    genes.put(id, key.rank + "\t" + key.gs + "\t" + key.ge + "\t" + lookupStart + "\t" + lookupEnd
                            + "\t" + strand + "\t" + ordinal + "\t" + rnaCount);
                }
                previous = key;
                ordinal++;
            }
            if (previous != null) contigs.put(previous.contig, contigStart + "-" + (ordinal - 1));
        }
        ECCOutputOption o=new ECCOutputOption(target.toFile()).setBlockPolicy(modelPolicy()).addFields(table.getFields()).addMetas(table.getMetas())
            .addOption(new ECCOptionItem("RESOURCE_RECORD_RANGES",FieldType.stringMap,contigs))
            .addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT",ordinal))
            .addOption(new ECCOptionItem("GENE_RECORD_INDEX",FieldType.stringMap,genes));
        Map<String,String> qaText=new LinkedHashMap<>();for(Map.Entry<String,Long> entry:qa.entrySet())qaText.put(entry.getKey(),entry.getValue().toString());o.addOption(new ECCOptionItem("GENE_BUILD_QA",FieldType.stringMap,qaText));
        try(ECCReader reader=new ECCReader(table);ECCWriter writer=o.instance()){
            BoxRecord r=reader.getRecord(),out=writer.getRecord();while(reader.read(r)){out.setFrom(r,true);writer.write(out);}
        }
    }
    /**
     * 构造还原特征所需的字段定义，不创建文件或写入器。
     * @return 与扁平源表一致的字段集合。
     */
    static FieldCollection sourceFields(){ECCOutputOption o=new ECCOutputOption(new File("unused-gene-schema.ecc"));for(int i=0;i<SOURCE.length;i++)o.addField(SOURCE[i],i==1||i==9?FieldType.int32:i==2||i==3?FieldType.int64:FieldType.string);return o.getFields();}

    /** 同步处理从模型中还原的源特征。 */
    interface FeatureVisitor {
        /**
         * 消费一条特征，跨调用保留时需要复制记录。
         * @param feature 可被下一条特征复用的扁平记录。
         * @param ordinal 零基源行号。
         * @throws Exception 特征处理失败。
         */
        void accept(BoxRecord feature,long ordinal)throws Exception;
    }
    /**
     * 按配对列逐条还原源特征，在同一模型行内复用扁平记录。
     * @param model 基因头行或 RNA 行。
     * @param visitor 同步消费源特征及零基源行号的访问者。
     * @return 本行还原的特征数。
     * @throws Exception 数组长度或坐标无效，或访问者处理失败。
     */
    static long features(BoxRecord model,FeatureVisitor visitor)throws Exception{
        IntDList starts = model.get("feature_starts"), ends = model.get("feature_ends");
        LongDList ordinals = model.get("feature_source_ordinals");
        List<String> types = model.get("feature_types");
        int count = starts.size();
        if (count != ends.size() || count != ordinals.size() || count != types.size()) {
            throw new IOException("Mismatched feature arrays");
        }
        ByteDList strands = model.get("feature_strand");
        if (strands.size() != count) throw new IOException("Mismatched strand array");
        List<?>[] columns = new List<?>[PAYLOAD.length];
        for (int j = 0; j < PAYLOAD.length; j++) {
            int field = PAYLOAD[j];
            if (field == 9) continue;
            columns[j] = model.get("feature_" + SOURCE[field]);
            if (columns[j].size() != count) throw new IOException("Mismatched source array");
        }
        BoxRecord r = new BoxRecord(SOURCE_FIELDS);
        for (int i = 0; i < count; i++) {
            int start = starts.get(i), end = ends.get(i);
            if (start < 1 || end < start) throw new IOException("Invalid model feature coordinate at source ordinal " + ordinals.get(i));
            r.set(0, s(model, "contig"));
            r.set(1, model.get("contig_rank"));
            r.set(2, (long) start);
            r.set(3, (long) end);
            r.set(4, types.get(i));
            for (int j = 0; j < PAYLOAD.length; j++) {
                int field = PAYLOAD[j];
                r.set(field, field == 9 ? (int) strands.get(i) : columns[j].get(i));
            }
            visitor.accept(r, ordinals.get(i));
        }
        return count;
    }
    /** 一个基因的索引项，包含闭区间坐标和模型文件内的连续行范围。 */
    static final class Gene{
        /** 原始染色体名称。 */
        final String contig;
        /** 染色体内的基因标识。 */
        final String id;
        /** 染色体排序编号。 */
        final int rank;
        /** 外显子包络的起点，无外显子时使用所有特征的最小起点。 */
        final int start;
        /** 外显子包络的终点，无外显子时使用所有特征的最大终点。 */
        final int end;
        /** 覆盖全部原始特征的起点。 */
        final int lookupStart;
        /** 覆盖全部原始特征的终点。 */
        final int lookupEnd;
        /** 模型链方向编码，用于确定上下游方向。 */
        final int strand;
        /** 基因头行之后的 RNA 行数。 */
        final int rnaCount;
        /** 基因头行的零基行号。 */
        final long first;
        /** 该基因最后一条记录的零基行号，包含该行。 */
        final long last;

        /**
         * 解析基因索引选项中的键值对并校验范围。
         * @param key 由制表符分隔的染色体名和基因标识。
         * @param value 按顺序保存编号、范围、链方向、行号和 RNA 行数的八个字段。
         * @throws IOException 字段数量、坐标范围、链方向或 RNA 行数不合法。
         * @throws NumberFormatException 数值字段无法解析。
         */
        Gene(String key,String value)throws IOException{String[] ids=key.split("\t",-1),v=value.split("\t",-1);if(ids.length!=2||v.length!=8)throw new IOException("Invalid gene index");
            contig=ids[0];id=ids[1];rank=Integer.parseInt(v[0]);start=Integer.parseInt(v[1]);end=Integer.parseInt(v[2]);lookupStart=Integer.parseInt(v[3]);lookupEnd=Integer.parseInt(v[4]);strand=Integer.parseInt(v[5]);first=Long.parseLong(v[6]);rnaCount=Integer.parseInt(v[7]);last=first+rnaCount;
            if(start<1||end<start||lookupStart<1||lookupStart>start||lookupEnd<end||rnaCount<0||strand<0||strand>2)throw new IOException("Invalid gene index bounds");}
        /**
         * 根据链方向扩展基因区间，未知方向时两侧均取较大的距离。
         * @param q 同一染色体的查询。
         * @param up 上游距离，单位为碱基。
         * @param down 下游距离，单位为碱基。
         * @return 扩展后的闭区间与查询相交时为真。
         */
        boolean overlaps(Query q,int up,int down){long left=(long)start-(strand==1?down:strand==0?up:Math.max(up,down)),right=(long)end+(strand==1?up:strand==0?down:Math.max(up,down));return left<=q.end&&right>=q.start;}
    }
    /** 装载单份模型的索引，按候选基因的连续行范围复用一个读取器。 */
    static final class Store implements AutoCloseable{
        /** 带有染色体范围和基因索引选项的模型表。 */
        final ECCTable table;
        /** 由本对象关闭的模型行读取器。 */
        final ECCReader reader;
        /** 按基因头行号递增排列的索引项。 */
        final List<Gene> genes=new ArrayList<>();
        /** 按规范化染色体名组织的全特征范围树。 */
        final Map<String,IntIntervalTree<Gene>> trees=new HashMap<>();
        /** 已校验并交给访问者的模型行数。 */
        long rowsRead;
        /** 注释过程累计还原的源特征数。 */
        long featuresDecoded;
        /** 合并相邻候选范围后发起的区间读取次数。 */
        long rangeReads;

        /**
         * 打开模型文件并装载基因索引。
         * @param file 模型文件路径。
         * @throws Exception 无法打开文件或装载索引。
         */
        Store(Path file)throws Exception{this(new ECCTable(file.toFile()));}
        /**
         * 复用已打开的表，校验行号分区及排列顺序并构建区间树。
         * @param t 包含索引选项的模型表。
         * @throws Exception 模型结构、索引或分区不合法，或初始化读取器失败。
         */
        Store(ECCTable t)throws Exception{
            table=t;if(!isModel(t))throw new IOException("Unsupported gene model schema");
            List<RecordRange> ranges=recordRanges(t,false);if(ranges==null)throw new IOException("Missing contig record ranges");
            Map<String,RecordRange> byContig=new HashMap<>();for(RecordRange range:ranges)byContig.put(range.contig,range);
            Map<String,String> index=t.getOptionValue("GENE_RECORD_INDEX");if(index==null||index.isEmpty())throw new IOException("Missing gene record index");
            for(Map.Entry<String,String> item:index.entrySet())genes.add(new Gene(item.getKey(),item.getValue()));genes.sort(Comparator.comparingLong(g->g.first));long expected=0;
            int previousRank=-1,previousStart=-1,previousEnd=-1;String previousContig="";
            for(Gene gene:genes){RecordRange range=byContig.get(gene.contig);
                if(range==null||gene.first!=expected||gene.first<range.start||gene.last>range.end)throw new IOException("Gene ranges must partition contig rows");expected=gene.last+1;
                int order=Integer.compare(gene.rank,previousRank);if(order==0)order=gene.contig.compareTo(previousContig);if(order==0)order=Integer.compare(gene.start,previousStart);if(order==0)order=Integer.compare(gene.end,previousEnd);if(order<0)throw new IOException("Gene headers not sorted");
                previousRank=gene.rank;previousContig=gene.contig;previousStart=gene.start;previousEnd=gene.end;
                trees.computeIfAbsent(normalizeContig(gene.contig),c->new IntIntervalTree<>()).add(gene.lookupStart,gene.lookupEnd,gene);
            }
            if(expected!=table.numOfRecords())throw new IOException("Incomplete gene index");for(IntIntervalTree<Gene> tree:trees.values())tree.build();reader=new ECCReader(t);
        }
        /**
         * 以两侧较大的扩展距离筛选候选项，具体链方向由调用方继续判定。
         * @param query 查询区间。
         * @param up 上游距离，单位为碱基。
         * @param down 下游距离，单位为碱基。
         * @return 可由调用方排序的候选列表。
         */
        List<Gene> candidates(Query query,int up,int down){List<Gene> out=new ArrayList<>();IntIntervalTree<Gene> tree=trees.get(normalizeContig(query.chrom));if(tree!=null){int margin=Math.max(up,down);tree.getOverlapsTo((int)Math.max(1L,(long)query.start-margin),(int)Math.min(Integer.MAX_VALUE,(long)query.end+margin),out);}return out;}
        /**
         * 就地排序候选项，合并相邻范围并逐行核对索引与记录。
         * @param selected 待访问的基因列表。
         * @param visitor 同步消费模型行的访问者。
         * @throws Exception 模型行与索引不符、读取或访问失败。
         */
        void read(List<Gene> selected,ModelVisitor visitor)throws Exception{
            if(selected.isEmpty())return;selected.sort(Comparator.comparingLong(g->g.first));BoxRecord row=reader.getRecord();
            int i=0;while(i<selected.size()){long start=selected.get(i).first,end=selected.get(i).last;int j=i+1;
                while(j<selected.size()&&selected.get(j).first==end+1){end=selected.get(j).last;j++;}
                rangeReads++;reader.clearLimit().limit(start,end+1).seek(start);long ordinal=start;
                for(int k=i;k<j;k++){Gene gene=selected.get(k);for(long pos=gene.first;pos<=gene.last;pos++){
                    if(!reader.read(row)||ordinal++!=pos||!s(row,"contig").equals(gene.contig)||!s(row,"gene_id").equals(gene.id)||n(row,"row_kind")!=(pos==gene.first?0:1)||pos==gene.first&&(n(row,"RNA_Count")!=gene.rnaCount||n(row,"gene_start")!=gene.start||n(row,"gene_end")!=gene.end||n(row,"lookup_start")!=gene.lookupStart||n(row,"lookup_end")!=gene.lookupEnd||n(row,"strand")!=gene.strand))throw new IOException("Gene range/header mismatch");
                    rowsRead++;visitor.accept(row,gene,pos);
                }}i=j;
            }
        }
        /**
         * 关闭本次模型访问使用的读取器。
         * @throws IOException 关闭读取器失败。
         */
        @Override
        public void close()throws IOException{reader.close();}
    }
    /** 消费与基因索引核对过的模型行。 */
    interface ModelVisitor {
        /**
         * 访问一条模型记录，需要跨调用保留时应先复制。
         * @param row 读取器复用的当前行。
         * @param gene 所属基因的索引项。
         * @param ordinal 零基模型行号。
         * @throws Exception 当前行处理失败。
         */
        void accept(BoxRecord row,Gene gene,long ordinal)throws Exception;
    }

    /**
     * 在模型索引中筛选目标基因，按头行顺序输出位置和 RNA 行范围。
     * @param path 模型文件路径。
     * @param contig 查询染色体名称。
     * @param start 查询起点，从一开始。
     * @param end 查询终点，包含该碱基。
     * @param up 上游扩展的碱基数。
     * @param down 下游扩展的碱基数。
     * @throws Exception 查询区间无效或模型访问失败。
     */
    static void query(Path path,String contig,int start,int end,int up,int down)throws Exception{
        Query q=new Query("query","1",contig,start,end,"DEL");List<Object> result=new ArrayList<>();
        try(Store store=new Store(path)){
            List<Gene> candidates=store.candidates(q,up,down);candidates.sort(Comparator.comparingLong(g->g.first));
            for(Gene g:candidates)if(g.overlaps(q,up,down)||(g.lookupStart<=q.end&&g.lookupEnd>=q.start))result.add(map("geneId",g.id,"start",g.start,"end",g.end,"rnaStart",g.first+1,"rnaEndExclusive",g.last+1,"RNA_Count",g.rnaCount));
        }System.out.println(json(map("genes",result)));
    }
    /**
     * 检查来源身份，再按零基源行号核对所有特征的摘要及唯一性。
     * 摘要暂存于磁盘，内存中仅按源行数维护访问位图和一个期望摘要缓冲。
     * @param flat 扁平源文件路径。
     * @param model 要验证的模型文件路径。
     * @throws Exception 文件读写失败，或组装、摘要、模型及特征覆盖校验未通过。
     */
    static void verify(Path flat,Path model)throws Exception{
        ECCTable source=new ECCTable(flat.toFile());checkSource(source);ECCTable savedModel=new ECCTable(model.toFile());
        if(!Objects.equals(sourceAssembly(source),sourceAssembly(savedModel)))throw new IOException("Source/model assembly mismatch");
        List<String> expectedSha=savedModel.getMetas("resource.source_sha256");if(expectedSha==null||expectedSha.size()!=1||!sha256(flat).equals(expectedSha.get(0)))throw new IOException("Source version/SHA256 mismatch");
        Path digests=Files.createTempFile(model.toAbsolutePath().getParent(),".gene-verify-",".bin");
        MessageDigest digest=MessageDigest.getInstance("SHA-256");long[] count={0};long rnas=0;
        try(RandomAccessFile hashes=new RandomAccessFile(digests.toFile(),"rw")){
            try(ECCReader reader=new ECCReader(source)){BoxRecord row=reader.getRecord();while(reader.read(row)){hashes.write(featureDigest(row,digest));count[0]++;}}
            long total=count[0];count[0]=0;BitSet visited=new BitSet(Math.toIntExact(total));
            byte[] expected = new byte[32];
            try(Store store=new Store(savedModel)){
                for(Gene gene:store.genes)rnas+=gene.rnaCount;
                store.read(new ArrayList<>(store.genes),(row,gene,ordinal)->features(row,(feature,sourceOrdinal)->{
                    if(sourceOrdinal<0||sourceOrdinal>=total||visited.get((int)sourceOrdinal))throw new IOException("Duplicated or invalid source ordinal");
                    hashes.seek(sourceOrdinal * expected.length);
                    hashes.readFully(expected);
                    if(!Arrays.equals(expected,featureDigest(feature,digest)))throw new IOException("Feature/attribute mismatch at "+sourceOrdinal);
                    visited.set((int)sourceOrdinal);count[0]++;
                }));
                if(count[0]!=total)throw new IOException("Lost source features");
                System.out.println(json(map("exactFeatures",true,"sourceFeatures",total,"genes",store.genes.size(),"rnas",rnas,"modelRowsRead",store.rowsRead,"buildQa",store.table.getOptionValue("GENE_BUILD_QA"))));
            }
        }finally{Files.deleteIfExists(digests);}
    }
    /**
     * 按基因索引读取候选记录，分别输出特征命中和上下游关系。
     * 已绑定共享位点索引时只记录引用，否则为命中基因写出 GTF。
     * @param table 当前基因模型表。
     * @param resource 资源身份和路径配置。
     * @param input 已按染色体建立索引的输入区间。
     * @param options 注释任务选项。
     * @param run 接收统计、校验值和产物路径的运行记录。
     * @param stage 本次资源的临时输出目录。
     * @param target 完成后原子移入的目标目录。
     * @param log 当前资源的日志文件。
     * @param started 由 {@link System#nanoTime()} 记录的开始时刻。
     * @return 填入完成状态和耗时的运行记录。
     * @throws Exception 资源校验、模型读取或结果写出失败。
     */
    static Map<String,Object> annotate(ECCTable table,Resource resource,InputIndex input,Options options,Map<String,Object> run,Path stage,Path target,Path log,long started)throws Exception{
        validateMetadata(table,resource);
        run.put("sourceRecordCount",table.numOfRecords());run.put("resourceSha256",sha256(resource.path));run.put("resourceSizeBytes",Files.size(resource.path));
        Map<String,Object> sharedLocus=sharedGeneLocus(resource,text(run.get("resourceSha256")));
        if(sharedLocus!=null)run.put("sharedGeneLocus",sharedLocus);
        run.put("queryPlan","gene_index");run.put("geneModelSchema",table.getMetas("resource.schema").get(0));run.put("geneUpstreamBp",options.geneUpstream);run.put("geneDownstreamBp",options.geneDownstream);
        run.put("rawRecordScope","overlapping_candidates_including_filtered");
        String name="refseq".equalsIgnoreCase(resource.id)||resource.label.toLowerCase(Locale.ROOT).contains("refseq")?"RefSeq":"GENCODE";
        String locus="locus-inputs/"+name+".from-ecc.gtf";if(sharedLocus==null)Files.createDirectories(stage.resolve(locus).getParent());
        try(Store store=new Store(table);BufferedWriter records=gzipWriter(stage.resolve("records.jsonl.gz"));BufferedWriter hits=gzipWriter(stage.resolve("hits.tsv.gz"));
            BufferedWriter context=gzipWriter(stage.resolve("gene-context.tsv.gz"));BufferedWriter locusWriter=sharedLocus==null?Files.newBufferedWriter(stage.resolve(locus),StandardCharsets.UTF_8):null){
            hits.write(HIT_HEADER);context.write("variant_key\tsub_event\tcontig\tgene_id\tgene_start\tgene_end\tregion\n");
            Set<Gene> selected=new HashSet<>();long contextCount=0;
            for(Query query:input.queries)for(Gene gene:store.candidates(query,options.geneUpstream,options.geneDownstream)){
                boolean related=gene.overlaps(query,options.geneUpstream,options.geneDownstream);
                if(related||gene.lookupStart<=query.end&&gene.lookupEnd>=query.start)selected.add(gene);
                if(related){String region=query.end<gene.start?(gene.strand==0?"upstream":gene.strand==1?"downstream":"left_flank"):query.start>gene.end?(gene.strand==0?"downstream":gene.strand==1?"upstream":"right_flank"):"gene_envelope_overlap";
                    context.write(query.key+"\t"+query.subEvent+"\t"+gene.contig+"\t"+gene.id+"\t"+gene.start+"\t"+gene.end+"\t"+region+"\n");contextCount++;}
            }
            final Output output=new Output(resource,input,records,hits,locusWriter);
            store.read(new ArrayList<>(selected),(row,gene,ordinal)->{
                if(n(row,"row_kind")==0)output.beginGene();
                store.featuresDecoded+=features(row,output::feature);
                if(ordinal==gene.last)output.endGene(gene);
            });
            long rowsAfterMatching=store.rowsRead;List<Gene> compatibility=new ArrayList<>();
            for(Gene gene:store.genes)if(sharedLocus==null&&output.matchedIds.contains(gene.id)&&!output.locusGenes.contains(gene))compatibility.add(gene);
            store.read(compatibility,(row,gene,ordinal)->store.featuresDecoded+=features(row,(feature,sourceOrdinal)->{
                String line=gtfLine(feature,value(feature,"attributes"));if(line==null)throw new IOException("Invalid sibling gene feature");locusWriter.write(line);locusWriter.newLine();output.locusFeatures++;
            }));
            run.put("locusCompatibilityGeneCount",compatibility.size());run.put("locusRecordsScanned",store.rowsRead-rowsAfterMatching);
            run.put("recordsScanned",store.rowsRead);run.put("recordsScannedScope","selected_gene_header_and_rna_rows");run.put("decodedSourceFeatures",store.featuresDecoded);
            run.put("geneRangeReads",store.rangeReads);run.put("selectedGeneCount",selected.size());run.put("sourceGeneCount",store.genes.size());
            run.put("rawHitCount",output.hitCount);run.put("retainedHitCount",output.hitCount);run.put("matchedRecordCount",output.matchedRecords);
            run.put("overlappingVariantCount",output.variants.size());run.put("retainedVariantCount",output.variants.size());
            if(sharedLocus==null){run.put("locusInputFile","raw/"+resource.id+"/"+locus);run.put("locusFeatureCount",output.locusFeatures);}
            else run.put("locusPreparation","shared_index_on_demand");
            run.put("matchedGeneCount",output.matchedIds.size());run.put("matchedGeneIdentityCount",output.locusGenes.size());
            run.put("geneContextFile","raw/"+resource.id+"/gene-context.tsv.gz");run.put("geneContextRelationCount",contextCount);
            run.put("filteredHitCount",0L);run.put("filterExcludedCounts",new TreeMap<>());run.put("missingTypeCount",0L);run.put("missingTypeCountScope","matched_reference_records");
            Set<String> contigs=new TreeSet<>(store.trees.keySet());run.put("sourceContigs",new ArrayList<>(contigs));run.put("inputContigsWithoutReference",new ArrayList<>(difference(input.trees.keySet(),contigs)));run.put("unknownContigs",run.get("inputContigsWithoutReference"));
            run.put("status",output.hitCount==0?"SUCCEEDED_ZERO_HITS":"SUCCEEDED");
        }
        Map<String,Object> checksums=new TreeMap<>();try(java.util.stream.Stream<Path> files=Files.walk(stage)){
            for(Path file:(Iterable<Path>)files.filter(Files::isRegularFile)::iterator)checksums.put(stage.relativize(file).toString().replace(File.separatorChar,'/'),sha256(file));
        }run.put("outputSha256",checksums);Files.write(log,Collections.singletonList("Completed gene-index query; model rows="+run.get("recordsScanned")+" hits="+run.get("rawHitCount")),StandardCharsets.UTF_8);
        Files.move(stage,target,StandardCopyOption.ATOMIC_MOVE);run.put("recordsFile","raw/"+resource.id+"/records.jsonl.gz");run.put("hitsFile","raw/"+resource.id+"/hits.tsv.gz");run.put("log",options.output.relativize(log).toString());return finish(run,started);
    }
    /** 汇总单个资源的命中，按基因复用特征行和查询匹配缓冲。写入器由调用者关闭。 */
    static final class Output{
        /** 当前注释资源。 */
        final Resource resource;
        /** 按染色体查询输入区间的索引。 */
        final InputIndex input;
        /** 命中参考记录的 JSON 行输出。 */
        final BufferedWriter records;
        /** 输入与参考记录的命中关系输出。 */
        final BufferedWriter hits;
        /** 任务专用 GTF 输出，使用共享索引时为 {@code null}。 */
        final BufferedWriter locus;
        /** 计算参考记录键时复用的摘要计算器。 */
        final MessageDigest digest;
        /** 至少有一次命中的输入变异键。 */
        final Set<String> variants=new HashSet<>();
        /** 已命中的基因标识，供补充同名基因的位点信息使用。 */
        final Set<String> matchedIds=new HashSet<>();
        /** 以索引项区分不同染色体上的同名命中基因。 */
        final Set<Gene> locusGenes=new HashSet<>();
        /** 暂存当前基因的 GTF 行，仅命中时写出。 */
        final List<String> geneLines=new ArrayList<>();
        /** 当前特征重叠的查询，逐特征清空后复用。 */
        final ArrayList<Query> matches=new ArrayList<>();
        /** 已写出的命中关系数。 */
        long hitCount;
        /** 已写出的参考记录数。 */
        long matchedRecords;
        /** 已写出的 GTF 特征行数。 */
        long locusFeatures;
        /** 当前基因是否已有特征命中。 */
        boolean geneMatched;

        /**
         * 绑定当前资源及其输出流。
         * @param resource 资源声明。
         * @param input 输入区间索引。
         * @param records 参考记录写入器。
         * @param hits 命中关系写入器。
         * @param locus GTF 写入器，共享索引模式下为 {@code null}。
         * @throws Exception 无法初始化摘要计算器。
         */
        Output(Resource resource,InputIndex input,BufferedWriter records,BufferedWriter hits,BufferedWriter locus)throws Exception{this.resource=resource;this.input=input;this.records=records;this.hits=hits;this.locus=locus;digest=MessageDigest.getInstance("SHA-256");}
        /** 在处理基因头行前重置位点行和命中标记。 */
        void beginGene(){geneLines.clear();geneMatched=false;}
        /**
         * 暂存所需的位点信息，并为匹配输入的特征写出记录和命中关系。
         * @param row 当前还原的源特征。
         * @param ordinal 零基源行号，写入参考记录时转为从一开始的行号。
         * @throws Exception 特征无法还原、区间无效或写出失败。
         */
        void feature(BoxRecord row,long ordinal)throws Exception{
            String chrom=value(row,"contig"),raw=sitesOnlyAttributes(value(row,"attributes"));int start=coordinate(row,"start"),end=coordinate(row,"end");
            if(locus!=null){String gtf=gtfLine(row,value(row,"attributes"));if(gtf==null)throw new IOException("Invalid gene source feature");geneLines.add(gtf);}
            IntIntervalTree<Query> tree=input.trees.get(normalizeContig(chrom));if(tree==null)return;
            matches.clear();tree.getOverlapsTo(start,end,matches);if(matches.isEmpty())return;
            Map<String,String> parsed=parseAttributes(raw);String type=referenceType(row,parsed,raw);int queryEnd=isPoint(type)?start:end;
            if(queryEnd!=end){matches.clear();tree.getOverlapsTo(start,queryEnd,matches);}if(matches.isEmpty())return;
            String key=recordKey(row,resource,digest);records.write(json(referenceRecord(row,resource,ordinal+1,key,chrom,start,end,type,raw,parsed)));records.newLine();matchedRecords++;geneMatched=true;
            for(Query query:matches){Metric metric=Metric.of(query,start,queryEnd,type);
                hits.write(query.key+"\t"+key+"\t"+query.subEvent+"\t"+number(metric.bp)+"\t"+number(metric.inputFraction)+"\t"+number(metric.referenceFraction)+"\t"+number(metric.reciprocal)+"\t"+metric.status+"\t"+number(metric.typeMatch)+"\ttrue\t\n");
                hitCount++;variants.add(query.key);
            }
        }
        /**
         * 登记已命中的基因并写出其所有暂存位点行，随后清空缓冲。
         * @param gene 当前处理完毕的基因。
         * @throws IOException 位点行写出失败。
         */
        void endGene(Gene gene)throws IOException{if(geneMatched){matchedIds.add(gene.id);locusGenes.add(gene);for(String line:geneLines){locus.write(line);locus.newLine();locusFeatures++;}}geneLines.clear();}
    }
    /**
     * 按源列顺序对 JSON 数组的 UTF-8 字节计算摘要，保留空串和缺失值的区别。
     * @param row 扁平源记录或还原后的特征。
     * @param digest 可重复使用的摘要计算器，计算完成后自动复位。
     * @return 当前特征的全字段摘要。
     */
    static byte[] featureDigest(BoxRecord row, MessageDigest digest) {
        StringBuilder values = new StringBuilder();
        values.append('[');
        for (int i = 0; i < SOURCE.length; i++) {
            if (i != 0) values.append(',');
            appendJson(values, row.get(i));
        }
        values.append(']');
        return digest.digest(values.toString().getBytes(StandardCharsets.UTF_8));
    }
}
