#!/usr/bin/env bash
# Self-contained: Python stdlib + GNU sort + Java JDK + existing ECC runtime JAR.
set -Eeuo pipefail
if [[ $# -gt 0 ]]; then
  cat <<'HELP'
Usage: bash convert_gwas_catalog_ecc.sh
  RESOURCE_ROOT=/srv/svlink/resources
  GWAS_RELEASE=2026-10-22
  ECC_JAR=$RESOURCE_ROOT/runtime/ecc-alpha-5.1.jar
  JAVA_BIN=java JAVAC_BIN=javac PYTHON_BIN=python3
Output: $RESOURCE_ROOT/releases/$GWAS_RELEASE/GRCh38/ecc/GWAS_Catalog/
Java heap 2 GiB; external sort buffer 256 MiB, one sort thread.
Every source column is an independent typed ECC field; numeric source text is also retained.
Missing/ambiguous coordinates are archived separately, not guessed.
Does not register resources or enable a website feature.
HELP
  [[ "$1" == --help || "$1" == -h ]]; exit
fi
exec "${PYTHON_BIN:-python3}" - <<'PY'
import collections, datetime, decimal, fcntl, gzip, hashlib, io, json, math, os, re, shutil, signal, subprocess, tempfile, zipfile
from pathlib import Path

release = os.environ.get('GWAS_RELEASE', '2026-10-22')
if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', release):
    raise SystemExit('GWAS_RELEASE must be YYYY-MM-DD')
datetime.date.fromisoformat(release)
root = Path(os.environ.get('RESOURCE_ROOT', '/srv/svlink/resources')).expanduser().resolve()
raw = root/'releases'/release/'GRCh38/raw/gwas_catalog'
manifest = json.loads((raw/'manifest.json').read_text())
archive = raw/'gwas-catalog-associations_ontology-annotated-full.zip'
if manifest['release'] != release or manifest['assembly'] != 'GRCh38' or manifest['sourceFile'] != archive.name:
    raise SystemExit('Source manifest identity mismatch')
# Linux NFS shared flock requires a readable descriptor; append-only may return EBADF.
source_lock = (raw/'.download.lock').open('a+')
fcntl.flock(source_lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
parent = root/'releases'/release/'GRCh38/ecc'
parent.mkdir(parents=True, exist_ok=True)
lock = (parent/'.gwas-build.lock').open('a')
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
output = parent/'GWAS_Catalog'
jar = Path(os.environ.get('ECC_JAR', str(root/'runtime/ecc-alpha-5.1.jar'))).expanduser().resolve()
java, javac = os.environ.get('JAVA_BIN','java'), os.environ.get('JAVAC_BIN','javac')
for tool in (java, javac, 'sort'):
    if not shutil.which(tool):
        raise SystemExit('Required tool missing: '+tool)
if not jar.is_file():
    raise SystemExit('ECC runtime JAR missing: '+str(jar)+'; set ECC_JAR explicitly')

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024), b''):
            h.update(b)
    return h.hexdigest()

if digest(archive) != manifest['sha256']:
    raise SystemExit('Source ZIP SHA-256 mismatch; refusing conversion')
# GRCh38 primary chromosome lengths, only used to reject impossible coordinates.
lengths = dict(zip([str(i) for i in range(1,23)]+['X','Y','MT'],
    [248956422,242193529,198295559,190214555,181538259,170805979,159345973,
     145138636,138394717,133797422,135086622,133275309,114364328,107043718,
     101991189,90338345,83257441,80373285,58617616,64444167,46709983,50818468,
     156040895,57227415,16569]))
rank = {c:i+1 for i,c in enumerate(lengths)}
schema_version = 'gwas-catalog-columns-v2'

def coordinates(row):
    chroms, positions = row['CHR_ID'].strip(), row['CHR_POS'].strip()
    if not chroms or not positions:
        return [], 'missing_coordinate'
    cs, ps = [x.strip() for x in chroms.split(';')], [x.strip() for x in positions.split(';')]
    if len(cs) != len(ps):
        return [], 'ambiguous_coordinate_pairing'
    result = []
    for c,p in zip(cs,ps):
        c = re.sub(r'^chr', '', c, flags=re.I).upper()
        if c == 'M': c = 'MT'
        if c not in lengths:
            return [], 'unsupported_contig'
        if not re.fullmatch(r'[0-9]+',p) or not 1 <= int(p) <= lengths[c]:
            return [], 'invalid_position'
        result.append((c,int(p)))
    return result, None

# Dedicated native-column writer and existing generic indexer/verifier, embedded for delivery.
JAVA_SOURCES = {}
JAVA_SOURCES['GwasCatalogEccBuilder.java'] = r'''import edu.sysu.pmglab.ecc.*;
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
        if(args.length!=3)throw new IllegalArgumentException("Usage: GwasCatalogEccBuilder OUTPUT RELEASE SCHEMA.tsv");
        List<String[]> schema=new ArrayList<>();
        for(String line:Files.readAllLines(Paths.get(args[2]),StandardCharsets.UTF_8)) {
            String[] f=line.split("\t",-1);
            if(f.length!=5)throw new IOException("Invalid GWAS schema");
            schema.add(f);
        }
        ECCOutputOption option=new ECCOutputOption(args[0])
            .addMeta("resource.name","GWAS_Catalog").addMeta("resource.release",args[1])
            .addMeta("resource.assembly","GRCh38").addMeta("resource.schema","gwas-catalog-columns-v2")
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
'''

JAVA_SOURCES['AddEccRangeOptions.java'] = r'''import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Rewrites an ECC with contig record ranges embedded in its ECC Options. */
public final class AddEccRangeOptions {
    private static long number(BoxRecord row, String group, String field) {
        Object value = row.get(group, field);
        if (!(value instanceof Number)) throw new IllegalArgumentException("Field is not numeric: " + group + "." + field);
        return ((Number)value).longValue();
    }
    private static String text(BoxRecord row, String group, String field) {
        return String.valueOf((Object)row.get(group, field));
    }
    private static String lookupGroup(ECCTable table, String field) {
        for (edu.sysu.pmglab.ecc.field.FieldMeta meta : table.getFields()) {
            if (meta.simpleName().equals(field)) return meta.groupName();
        }
        return null;
    }
    private static int compare(int rank, String chrom, long start, long end, int prevRank, String prevChrom, long prevStart, long prevEnd) {
        int result = Integer.compare(rank, prevRank); if (result != 0) return result;
        result = chrom.compareTo(prevChrom); if (result != 0) return result;
        result = Long.compare(start, prevStart); if (result != 0) return result;
        return Long.compare(end, prevEnd);
    }
    private static void copyRecord(BoxRecord source, BoxRecord target) { target.setFrom(source, true); }

    public static void main(String[] args) throws Exception {
        if(args.length==2&&args[0].equals("inspect")) {
            ECCTable table=new ECCTable(args[1]);
            System.out.println("records="+table.numOfRecords());
            Map<String,String> map=table.getOptionValue("RESOURCE_RECORD_RANGES");
            if(map==null)throw new IOException("Missing RESOURCE_RECORD_RANGES");
            for(Map.Entry<String,String> entry:map.entrySet())System.out.println(entry.getKey()+"\t"+entry.getValue());
            return;
        }
        if (args.length != 3) throw new IllegalArgumentException("Usage: AddEccRangeOptions INPUT OUTPUT BLOCK_SIZE");
        Path input=Paths.get(args[0]), output=Paths.get(args[1]);
        int blockSize=Integer.parseInt(args[2]);
        if(blockSize<1)throw new IllegalArgumentException("BLOCK_SIZE must be positive");
        if (Files.exists(output)) throw new IOException("Output already exists: " + output);
        ECCTable table=new ECCTable(input.toFile());
        String contigGroup=lookupGroup(table,"contig"), rankGroup=lookupGroup(table,"contig_rank");
        String startGroup=lookupGroup(table,"start"), endGroup=lookupGroup(table,"end");
        if (contigGroup==null||rankGroup==null||startGroup==null||endGroup==null)
            throw new IOException("ECC must contain contig, contig_rank, start and end fields");
        LinkedHashMap<String,String> ranges=new LinkedHashMap<>(), contigRanges=new LinkedHashMap<>();
        Path sidecar=Paths.get(output.toString()+".ranges.tsv");
        Files.createDirectories(output.toAbsolutePath().getParent());
        ECCOutputOption option=new ECCOutputOption(output.toFile());
        try (ECCReader reader=new ECCReader(table);
             BufferedWriter rangeWriter=Files.newBufferedWriter(sidecar, StandardCharsets.UTF_8)) {
            option.addFields(table.getFields()).addMetas(table.getMetas());
            for(ECCOptionItem item:table.getOptions()) {
                if(!Arrays.asList("RESOURCE_RECORD_RANGES","RESOURCE_BLOCK_RANGES","RESOURCE_RECORD_COUNT").contains(item.key()))option.addOption(item);
            }
            option.addMeta("resource.record_range_option", "RESOURCE_RECORD_RANGES");
            option.addMeta("resource.record_range_format", "record_start-record_end; zero-based inclusive");
            option.addMeta("resource.sorted_by", "contig_rank,contig,start,end");
            BoxRecord row=reader.getRecord();
            rangeWriter.write("contig\trange_start\trange_end\trecord_start\trecord_end\n");
            long position=0, blockStart=-1, blockEnd=-1, minStart=Long.MAX_VALUE, maxEnd=Long.MIN_VALUE;
            String current=null; int blockCount=0;
            long contigStart=0;
            String previousChrom=""; int previousRank=-1; long previousStart=-1, previousEnd=-1;
            while(reader.read(row)) {
                String chrom=text(row,contigGroup,"contig"); int rank=(int)number(row,rankGroup,"contig_rank");
                long start=number(row,startGroup,"start"), end=number(row,endGroup,"end");
                if (start<1 || end<start) throw new IOException("Invalid coordinate at record " + position);
                if (position>0 && compare(rank,chrom,start,end,previousRank,previousChrom,previousStart,previousEnd)<0)
                    throw new IOException("ECC records are not sorted at record " + position + "; expected contig_rank,contig,start,end");
                if(position==0||!chrom.equals(previousChrom)) {
                    if(contigRanges.containsKey(chrom)) throw new IOException("Noncontiguous contig: "+chrom);
                    contigStart=position;
                    contigRanges.put(chrom, position+"-"+position);
                } else {
                    contigRanges.put(chrom,contigStart+"-"+position);
                }
                if (current==null || !current.equals(chrom) || blockCount>=blockSize) {
                    if (current!=null) {
                        ranges.put(current + "#" + blockStart, blockStart + "-" + blockEnd);
                        rangeWriter.write(current+"\t"+minStart+"\t"+maxEnd+"\t"+blockStart+"\t"+blockEnd+"\n");
                    }
                    current=chrom; blockStart=position; blockCount=0;
                    minStart=Long.MAX_VALUE; maxEnd=Long.MIN_VALUE;
                }
                minStart=Math.min(minStart,start); maxEnd=Math.max(maxEnd,end); blockEnd=position; blockCount++;
                previousRank=rank; previousChrom=chrom; previousStart=start; previousEnd=end; position++;
            }
            if (current!=null) {
                ranges.put(current+"#"+blockStart, blockStart+"-"+blockEnd);
                rangeWriter.write(current+"\t"+minStart+"\t"+maxEnd+"\t"+blockStart+"\t"+blockEnd+"\n");
            }
            if (position==0) throw new IOException("Cannot add range options to empty ECC");
            option.addOption(new ECCOptionItem("RESOURCE_RECORD_RANGES", FieldType.stringMap, contigRanges));
            option.addOption(new ECCOptionItem("RESOURCE_BLOCK_RANGES", FieldType.stringMap, ranges));
            option.addOption(ECCOptionItem.of("RESOURCE_RECORD_COUNT", position));
            ECCWriter writer=option.instance();
            try (ECCReader copyReader=new ECCReader(table)) {
                BoxRecord source=copyReader.getRecord(), target=writer.getRecord();
                while(copyReader.read(source)) { copyRecord(source,target); writer.write(target); }
            } finally { writer.close(); }
        }
        System.out.println("[ECC_RANGE_OPTIONS] records="+table.numOfRecords()+" blocks="+ranges.size()+" output="+output);
    }
}
'''

JAVA_SOURCES['VerifyResourceEcc.java'] = r'''import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.nio.file.*;
import java.util.*;
import java.io.*;

/** Full ECC read, coordinate/sort checks and sidecar coverage before publication. */
public class VerifyResourceEcc {
    static long number(BoxRecord record, String key) { return ((Number)record.get("Index",key)).longValue(); }
    static String text(BoxRecord record, String key) { return String.valueOf((Object)record.get("Index",key)); }
    static int compare(long[] a, String ac, long[] b, String bc) {
        int c=Long.compare(a[0],b[0]); if(c!=0)return c;
        c=ac.compareTo(bc); if(c!=0)return c;
        c=Long.compare(a[1],b[1]); return c!=0?c:Long.compare(a[2],b[2]);
    }
    public static void main(String[] args) throws Exception {
        if(args.length<2||args.length>3)throw new IllegalArgumentException("Usage: VerifyResourceEcc FILE ASSEMBLY [EXPECTED_RECORDS]");
        Path file=Paths.get(args[0]), ranges=Paths.get(args[0]+".ranges.tsv");
        ECCTable table=new ECCTable(file.toFile());
        boolean assemblyInMetadata=false;
        for(String key:Arrays.asList("annotation.assembly","resource.assembly")) {
            List<String> values=table.getMetas(key);
            if(values!=null&&!values.isEmpty()) {
                assemblyInMetadata=true;
                if(!values.get(0).equals(args[1]))throw new IOException("ECC assembly mismatch: "+values);
            }
        }
        long count=0, blockStart=0, blockEnd=-1, min=Long.MAX_VALUE,max=Long.MIN_VALUE;
        String blockChrom=null, prevChrom=null;
        long[] prev=null;
        Map<String,String> contigRanges=table.getOptionValue("RESOURCE_RECORD_RANGES");
        if(contigRanges==null)throw new IOException("Missing RESOURCE_RECORD_RANGES ECC Option");
        LinkedHashMap<String,String> observed=new LinkedHashMap<>();
        try(ECCReader reader=new ECCReader(table); BufferedReader sidecar=Files.newBufferedReader(ranges)) {
            if(!"contig\trange_start\trange_end\trecord_start\trecord_end".equals(sidecar.readLine()))throw new IOException("Unexpected range header");
            String line=sidecar.readLine();
            if(line==null)throw new IOException("Empty range index");
            String[] block=line.split("\t");
            blockChrom=block[0]; blockStart=Long.parseLong(block[3]);blockEnd=Long.parseLong(block[4]);
            BoxRecord row=reader.getRecord();
            while(reader.read(row)) {
                String chrom=text(row,"contig"); long start=number(row,"start"), end=number(row,"end");
                if(start<1||end<start)throw new IOException("Invalid ECC coordinate at row "+count);
                long[] current={number(row,"contig_rank"),start,end};
                if(prev!=null&&compare(prev,prevChrom,current,chrom)>0)throw new IOException("Unsorted ECC at row "+count);
                prev=current;prevChrom=chrom;
                String first=observed.containsKey(chrom)?observed.get(chrom).split("-",2)[0]:Long.toString(count);
                observed.put(chrom,first+"-"+count);
                if(!chrom.equals(blockChrom)||count<blockStart||count>blockEnd)throw new IOException("Range membership mismatch at row "+count);
                min=Math.min(min,start);max=Math.max(max,end);
                if(count==blockEnd) {
                    if(min!=Long.parseLong(block[1])||max!=Long.parseLong(block[2]))throw new IOException("Range coordinate bounds mismatch");
                    line=sidecar.readLine();min=Long.MAX_VALUE;max=Long.MIN_VALUE;
                    if(line!=null){block=line.split("\t");blockChrom=block[0];blockStart=Long.parseLong(block[3]);blockEnd=Long.parseLong(block[4]);if(blockStart!=count+1)throw new IOException("Range gap");}
                }
                count++;
            }
            if(count==0||count!=table.numOfRecords()||line!=null||count-1!=blockEnd)throw new IOException("ECC record count or range coverage mismatch");
            if(args.length==3&&count!=Long.parseLong(args[2].trim()))throw new IOException("Normalized input / ECC record count mismatch");
            if(!contigRanges.equals(observed))throw new IOException("Embedded contig ranges differ from records");
            Number savedCount=table.getOptionValue("RESOURCE_RECORD_COUNT");
            if(savedCount==null||savedCount.longValue()!=count)throw new IOException("Embedded record count mismatch");
        }
        try(ECCReader reader=new ECCReader(table)) {
            for(long position:new long[]{0,count/2,count-1}){reader.seek(position);BoxRecord row=reader.getRecord();if(!reader.read(row))throw new IOException("Seek failed: "+position);}
            for(Map.Entry<String,String> entry:contigRanges.entrySet()) {
                String[] positions=entry.getValue().split("-",2);
                long start=Long.parseLong(positions[0]),end=Long.parseLong(positions[1]);
                reader.clearLimit().seek(start);
                BoxRecord row=reader.getRecord();
                if(!reader.read(row)||!text(row,"contig").equals(entry.getKey()))throw new IOException("Contig seek start failed");
                reader.clearLimit().seek(end);
                if(!reader.read(row)||!text(row,"contig").equals(entry.getKey()))throw new IOException("Contig seek end failed");
            }
        }
        System.out.println("[ECC_VERIFIED] records="+count+" configuredAssembly="+args[1]+" assemblyMetadata="+(assemblyInMetadata?"present":"absent; see provenance.json")+" file="+file);
    }
}
'''


stage = Path(tempfile.mkdtemp(prefix='.GWAS_Catalog.building-', dir=parent))
classes = stage/'classes'
classes.mkdir()
for name, source in JAVA_SOURCES.items():
    (classes/name).write_text(source)
subprocess.run([javac,'-J-Xmx256m','-source','8','-target','8','-cp',str(jar),'-d',str(classes),
                *map(str,classes.glob('*.java'))],check=True)
cp = str(classes)+os.pathsep+str(jar)

def run(cls, *args):
    subprocess.run([java,'-Xmx2g','-XX:ActiveProcessorCount=2','-cp',cp,cls,*map(str,args)],check=True)

if output.exists():
    old = json.loads((output/'provenance.json').read_text())
    if old.get('schemaVersion') != schema_version:
        raise SystemExit('Existing output uses an older schema; preserve/rename that directory before building v2')
    if old['sourceSha256'] != manifest['sha256'] or old['eccRuntimeSha256'] != digest(jar):
        raise SystemExit('Existing output identity mismatch; refusing overwrite')
    for name, expected in old['outputSha256'].items():
        if digest(output/name) != expected:
            raise SystemExit('Existing output changed: '+name)
    run('VerifyResourceEcc',output/'GWAS_Catalog.ecc','GRCh38',old['indexedLoci'])
    shutil.rmtree(stage)
    print('[VERIFIED_EXISTING]',output)
    raise SystemExit(0)
if shutil.disk_usage(parent).free < max(5*1024**3,manifest['sourceTsvBytes']*8):
    raise SystemExit('Insufficient build disk: need max(5 GiB, 8 x source TSV bytes) free')

def source_rows():
    with zipfile.ZipFile(archive) as z:
        entries = [e for e in z.infolist() if not e.is_dir()]
        if len(entries)!=1 or entries[0].filename != manifest['sourceEntry']:
            raise ValueError('ZIP member differs from downloaded manifest')
        with z.open(entries[0]) as stream:
            text = io.TextIOWrapper(stream,encoding='utf-8-sig',newline='')
            header = text.readline().rstrip('\r\n').split('\t')
            if header != manifest['fields']:
                raise ValueError('Source schema differs from manifest')
            for n,line in enumerate(text,1):
                values = line.rstrip('\r\n').split('\t')
                if len(values)!=len(header): raise ValueError('Invalid source row '+str(n))
                yield n,dict(zip(header,values)),values

# Validate every source value before committing a numeric FieldType. A mixed
# representation downgrades the entire column to string, never silently to zero.
candidates = {'PUBMEDID':'int64','UPSTREAM_GENE_DISTANCE':'int64','DOWNSTREAM_GENE_DISTANCE':'int64',
              'MERGED':'int8','INTERGENIC':'int8','PVALUE_MLOG':'float64','OR or BETA':'float64'}
types = {name:candidates.get(name,'string') for name in manifest['fields']}
downgrades = {}
profile_rows = 0
for n,fields,_ in source_rows():
    profile_rows += 1
    for name in candidates.keys() & fields.keys():
        kind,value = types[name],fields[name]
        if kind=='string' or value.upper() in ('','.','NA','NR','N/A'): continue
        valid = True
        if kind in ('int8','int64'):
            bounds = (-127,127) if kind=='int8' else (-2**63+1,2**63-1)
            valid = bool(re.fullmatch(r'[+-]?[0-9]+',value))
            if valid: valid = bounds[0] <= int(value) <= bounds[1]
        else:
            try:
                x = float(value)
                valid = math.isfinite(x) and not (x==0 and decimal.Decimal(value)!=0)
            except (ValueError,decimal.InvalidOperation): valid = False
        if not valid:
            types[name] = 'string'
            downgrades[name] = dict(sourceRow=n,reason='Mixed/non-numeric, sentinel collision, overflow or underflow; entire column kept as source text')
if profile_rows!=manifest['sourceRows']:
    raise ValueError('Profile/source row count mismatch')

def field_group(name):
    if name in ('P-VALUE','PVALUE_MLOG','P-VALUE (TEXT)','OR or BETA','95% CI (TEXT)','RISK ALLELE FREQUENCY'):
        return 'Statistics'
    if name in ('DISEASE/TRAIT','MAPPED_TRAIT','MAPPED_TRAIT_URI'): return 'Trait'
    if name in ('DATE ADDED TO CATALOG','PUBMEDID','FIRST AUTHOR','DATE','JOURNAL','LINK','STUDY',
                'INITIAL SAMPLE SIZE','REPLICATION SAMPLE SIZE','STUDY ACCESSION'): return 'Study'
    return 'ReportedLocus'

field_schema,used = [],set()
for name in manifest['fields']:
    field = re.sub(r'[^a-z0-9]+','_',name.lower()).strip('_') or 'source_field'
    if field[0].isdigit(): field='f_'+field
    original_field,i = field,2
    while field in used:
        field=original_field+'_'+str(i); i+=1
    used.add(field)
    field_schema.append(dict(sourceColumn=name,group=field_group(name),field=field,type=types[name],
                             rawField=field if types[name]!='string' else ''))
with (stage/'schema.tsv').open('w') as f:
    for spec in field_schema:
        f.write('\t'.join(spec[k] for k in ('sourceColumn','group','field','type','rawField'))+'\n')
(stage/'field-schema.json').write_text(json.dumps(dict(schemaVersion=schema_version,columns=field_schema,
    numericDowngrades=downgrades),ensure_ascii=False,indent=2)+'\n')
print('[BUILD]',stage,flush=True)
env = dict(os.environ, LC_ALL='C')
sort_args = ['sort','-S','256M','-T',str(stage),'-t','\t','-k1,1n','-k2,2','-k3,3n','-k4,4n','-k5,5']
if os.uname().sysname == 'Linux': sort_args += ['--parallel=1']
children = []
signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
try:
    with (stage/'build.log').open('w') as log:
        sorter = subprocess.Popen(sort_args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,env=env)
        children.append(sorter)
        writer = subprocess.Popen([java,'-Xmx2g','-XX:ActiveProcessorCount=2','-cp',cp,'GwasCatalogEccBuilder',
                                   str(stage/'unindexed.ecc'),release,str(stage/'schema.tsv')],
                                  stdin=sorter.stdout,stdout=log,stderr=log,env=env)
        children.append(writer)
        sorter.stdout.close()
        counts = collections.Counter()
        with gzip.open(stage/'excluded-associations.jsonl.gz','wt',encoding='utf-8') as rejected:
                for n,fields,values in source_rows():
                    counts['sourceRows']+=1
                    points,reason = coordinates(fields)
                    association_id = 'GWAS_Catalog:'+release+':'+str(n)
                    if reason:
                        counts['excludedAssociations']+=1
                        counts['excluded:'+reason]+=1
                        rejected.write(json.dumps(dict(association_id=association_id,reason=reason,fields=fields),ensure_ascii=False)+'\n')
                        continue
                    counts['indexedAssociations']+=1
                    for k,(chrom,pos) in enumerate(points,1):
                        record_id = association_id+':'+str(k)
                        prefix = [str(rank[chrom]),chrom,str(pos),str(pos),record_id,str(n),association_id,str(k),str(len(points))]
                        sorter.stdin.write(('\t'.join(prefix+values)+'\n').encode('utf-8'))
                        counts['indexedLoci']+=1
        sorter.stdin.close()
        a,b = sorter.wait(),writer.wait()
        if a or b: raise RuntimeError('Sort/ECC writer failed; inspect '+str(stage/'build.log'))
    if counts['sourceRows'] != manifest['sourceRows'] or counts['indexedLoci']==0:
        raise ValueError('Source count mismatch or no indexable coordinates')
    run('AddEccRangeOptions',stage/'unindexed.ecc',stage/'GWAS_Catalog.ecc',65536)
    run('VerifyResourceEcc',stage/'GWAS_Catalog.ecc','GRCh38',counts['indexedLoci'])
    if digest(archive)!=manifest['sha256']:
        raise ValueError('Source changed during conversion')
    (stage/'unindexed.ecc').unlink()
    shutil.rmtree(classes)
    files = ['GWAS_Catalog.ecc','GWAS_Catalog.ecc.ranges.tsv','excluded-associations.jsonl.gz','schema.tsv','field-schema.json']
    report = dict(resource='GWAS_Catalog',release=release,assembly='GRCh38',coordinateSystem='1-based-inclusive',
                  scope='curated association locus background, not SV pathogenicity or sample genotypes',
                  sourceUrl=manifest['sourceUrl'],sourceSha256=manifest['sha256'],sourceManifest=manifest,
                  eccRuntimeSha256=digest(jar),javaHeap='2 GiB',sortBuffer='256 MiB',sortThreads=1,
                  indexedAssociations=counts['indexedAssociations'],indexedLoci=counts['indexedLoci'],
                  sourceRows=counts['sourceRows'],excludedAssociations=counts['excludedAssociations'],
                  excludedReasons={k.split(':',1)[1]:v for k,v in counts.items() if k.startswith('excluded:')},
                  schemaVersion=schema_version,fieldSchema=field_schema,numericDowngrades=downgrades,
                  sortOrder='natural contig (1..22,X,Y,MT), start ascending; end and source_record_id break ties',
                  contigRecordRangeOption='RESOURCE_RECORD_RANGES: stringMap, zero-based inclusive record_start-record_end',
                  attributeSemantics='Independent native ECC source columns; numeric columns have exact source tokens in SourceText; P-VALUE and mixed/multivalue source columns remain strings',
                  multivalueSemantics='Semicolon-delimited CHR_ID/CHR_POS zipped only when counts agree; same association_id, one physical record per locus; no association deduplication',
                  outputSha256={f:digest(stage/f) for f in files},
                  generatedAt=datetime.datetime.now(datetime.timezone.utc).isoformat())
    (stage/'provenance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    stage.rename(output)
    print('[SUCCEEDED]',output)
    print(json.dumps(dict(counts),ensure_ascii=False,indent=2))
except BaseException:
    for p in children:
        if p.poll() is None: p.terminate()
    for p in children:
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
    print('[FAILED] Unpublished partial build retained for inspection:',stage,flush=True)
    raise
PY
