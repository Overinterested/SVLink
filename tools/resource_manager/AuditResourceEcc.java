import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.util.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;

/** Full coordinate-column scan; memory grows with contigs, never with records. */
public final class AuditResourceEcc {
    static final Map<String,Object> result = new LinkedHashMap<>();
    static final Map<String,Long> issues = new LinkedHashMap<>();
    static final List<String> examples = new ArrayList<>();
    static void issue(String kind, String detail) {
        issues.put(kind, issues.getOrDefault(kind, 0L) + 1);
        if (examples.size() < 20) examples.add(kind + ": " + detail);
    }
    static FieldMeta field(ECCTable table, String name) {
        FieldMeta match = null;
        for (FieldMeta f : table.getFields()) if (f.simpleName().equalsIgnoreCase(name)) {
            if (match != null) throw new IllegalArgumentException("Ambiguous coordinate field: " + name);
            match = f;
        }
        return match;
    }
    static FieldMeta coordinate(ECCTable table, String first, String alias) {
        FieldMeta a=field(table,first), b=field(table,alias);
        if(a!=null && b!=null) throw new IllegalArgumentException("Ambiguous coordinate aliases: "+first+"/"+alias);
        return a==null ? b : a;
    }
    static String meta(ECCTable table, String key) {
        List<String> values = table.getMetas(key);
        return values == null || values.isEmpty() ? "" : values.get(0);
    }
    static long integer(Object value) {
        if (!(value instanceof Byte || value instanceof Short || value instanceof Integer || value instanceof Long))
            throw new IllegalArgumentException("Coordinate/count is not an integral field: " + value);
        return ((Number)value).longValue();
    }
    static String json(Object value) {
        if (value == null) return "null";
        if (value instanceof Number || value instanceof Boolean) return value.toString();
        if (value instanceof Map) {
            List<String> items = new ArrayList<>();
            for (Object entry : ((Map<?,?>)value).entrySet()) {
                Map.Entry<?,?> e = (Map.Entry<?,?>)entry;
                items.add(json(String.valueOf(e.getKey())) + ":" + json(e.getValue()));
            }
            return "{" + String.join(",", items) + "}";
        }
        if (value instanceof Iterable) {
            List<String> items = new ArrayList<>();
            for (Object item : (Iterable<?>)value) items.add(json(item));
            return "[" + String.join(",", items) + "]";
        }
        StringBuilder text = new StringBuilder("\"");
        for (char c : value.toString().toCharArray()) {
            if (c == '"' || c == '\\') text.append('\\').append(c);
            else if (c < 32) text.append(String.format("\\u%04x", (int)c));
            else text.append(c);
        }
        return text.append('"').toString();
    }
    static void audit(String path) throws Exception {
        ECCTable table = new ECCTable(path);
        result.put("expectedRecords", table.numOfRecords());
        result.put("assembly", meta(table, "resource.assembly"));
        FieldMeta chrom = field(table,"contig"), start = coordinate(table,"start","startPos"), end = coordinate(table,"end","endPos");
        FieldMeta rank = field(table,"contig_rank");
        boolean lookup = "lookup-source-json-v1".equals(meta(table,"resource.schema"));
        FieldMeta key = lookup ? field(table,"key") : null;
        if (!lookup && (chrom == null || start == null || end == null))
            throw new IllegalArgumentException("UNSUPPORTED_SCHEMA: requires unambiguous contig/start/end fields");
        if (lookup && key == null) throw new IllegalArgumentException("Missing lookup key");
        ECCInputOption input = new ECCInputOption(table).clearFields();
        if (lookup) input.addField(key);
        else {
            input.addFields(chrom,start,end);
            if (rank != null) input.addField(rank);
        }
        List<String> projected = new ArrayList<>();
        for (FieldMeta f : input.getFields()) projected.add(f.fullName());
        result.put("projectedFields", projected);
        result.put("kind", lookup ? "lookup" : "interval");
        Map<String,long[]> observed = new LinkedHashMap<>();
        Set<String> seen = new HashSet<>();
        long count=0, previousStart=0, previousEnd=0, previousRank=0;
        String previousContig=null;
        try (ECCReader reader = input.instance()) {
            BoxRecord row=reader.getRecord();
            while (reader.read(row)) {
                if (lookup) {
                    Object value = row.get(key);
                    if (value == null || value.toString().isEmpty()) issue("EMPTY_LOOKUP_KEY", "record="+count);
                } else {
                    Object rawChrom = row.get(chrom);
                    if (rawChrom == null || rawChrom.toString().isEmpty()) throw new IllegalArgumentException("Empty contig at record="+count);
                    String c = rawChrom.toString();
                    long s=integer(row.get(start)), e=integer(row.get(end));
                    long r=rank == null ? 0 : integer(row.get(rank));
                    if (s < 0 || e < s) issue("INVALID_COORDINATE", "record="+count+" "+c+":"+s+"-"+e);
                    if (!c.equals(previousContig)) {
                        if (!seen.add(c)) issue("CONTIG_REAPPEARED", "record="+count+" contig="+c);
                        if (previousContig != null && rank != null && (r < previousRank || r == previousRank && c.compareTo(previousContig) < 0))
                            issue("CONTIG_RANK_ORDER", "record="+count+" contig="+c);
                    } else {
                        if (s < previousStart || s == previousStart && e < previousEnd)
                            issue("POSITION_ORDER", "record="+count+" previous="+previousStart+"-"+previousEnd+" current="+s+"-"+e);
                        if (rank != null && r != previousRank) issue("CONTIG_RANK_CHANGED", "record="+count);
                    }
                    long[] range=observed.get(c);
                    if (range == null) observed.put(c,new long[]{count,count});
                    else range[1]=count;
                    previousContig=c;previousStart=s;previousEnd=e;previousRank=r;
                }
                count++;
                if (count % 10000000 == 0) System.err.println("[AUDIT_PROGRESS] records="+count);
            }
        }
        result.put("recordsRead", count);
        result.put("scanComplete", true);
        if (count != table.numOfRecords()) issue("RECORD_COUNT", count+" != "+table.numOfRecords());
        Object savedCount=table.getOptionValue("RESOURCE_RECORD_COUNT");
        result.put("recordCountOptionPresent", savedCount != null);
        if (savedCount != null && integer(savedCount) != count) issue("RECORD_COUNT_OPTION", String.valueOf(savedCount));
        result.put("contigSort", lookup ? "NOT_APPLICABLE" : issues.containsKey("CONTIG_REAPPEARED") ? "FAILED" : "PASSED");
        result.put("positionSort", lookup ? "NOT_APPLICABLE" : issues.containsKey("POSITION_ORDER") ? "FAILED" : "PASSED");
        result.put("contigRankCheck", lookup || rank == null ? "NOT_APPLICABLE" :
            issues.containsKey("CONTIG_RANK_ORDER") || issues.containsKey("CONTIG_RANK_CHANGED") ? "FAILED" : "PASSED");
        Map<String,String> ranges=new LinkedHashMap<>();
        for (Map.Entry<String,long[]> entry : observed.entrySet())
            ranges.put(entry.getKey(),entry.getValue()[0]+"-"+entry.getValue()[1]);
        result.put("observedRanges", ranges);
        result.put("rangeConvention", "0-based-inclusive record indices");
        Object embedded=table.getOptionValue("RESOURCE_RECORD_RANGES");
        result.put("rangeOptionPresent", embedded != null);
        if (!lookup) {
            if (embedded == null) issue("MISSING_RANGE_OPTION", "RESOURCE_RECORD_RANGES");
            else if (!ranges.equals(embedded)) issue("RANGE_OPTION_MISMATCH", "Embedded options differ from observed contig ranges");
            result.put("rangeCheck", embedded == null ? "MISSING" : ranges.equals(embedded) ? "PASSED" : "FAILED");
            if (count == 0) issue("EMPTY_INTERVAL_RESOURCE", path);
            if (ranges.equals(embedded)) {
                try (ECCReader reader=input.instance()) {
                    BoxRecord row=reader.getRecord();
                    for (Map.Entry<String,long[]> entry : observed.entrySet()) for (long index : entry.getValue()) {
                        reader.clearLimit().seek(index);
                        if (!reader.read(row) || !entry.getKey().equals(String.valueOf((Object)row.get(chrom))))
                            issue("CONTIG_BOUNDARY_SEEK", entry.getKey()+" record="+index);
                    }
                }
            }
        } else result.put("rangeCheck", "NOT_APPLICABLE");
    }
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("Usage: AuditResourceEcc FILE OUTPUT.json");
        result.put("schema","sdfa-ecc-stream-audit/v1");
        result.put("scanComplete", false);
        long started=System.nanoTime();
        try { audit(args[0]); }
        catch (Exception e) { issue("READ_OR_SCHEMA_ERROR",e.getClass().getName()+": "+e.getMessage()); }
        result.put("elapsedSeconds", (System.nanoTime()-started)/1e9);
        result.put("javaHeapMaxBytes",Runtime.getRuntime().maxMemory());
        result.put("javaVersion",System.getProperty("java.version"));
        result.put("issues",issues);result.put("examples",examples);
        result.put("status",issues.isEmpty() ? "PASSED" : "FAILED");
        Files.write(Paths.get(args[1]),(json(result)+"\n").getBytes(StandardCharsets.UTF_8));
        if (!issues.isEmpty()) System.exit(1);
    }
}
