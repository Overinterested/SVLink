package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.stereotype.Component;
import org.sqlite.SQLiteConfig;
import org.sqlite.ProgressHandler;
import org.springframework.beans.factory.annotation.Value;

import java.io.IOException;
import java.nio.file.Path;
import java.nio.file.Files;
import java.nio.ByteBuffer;
import java.nio.channels.SeekableByteChannel;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.zip.GZIPInputStream;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

@Component
public class SqliteResultReader {
    private final ObjectMapper mapper;
    private final ReferenceRecordJson referenceJson;
    @org.springframework.beans.factory.annotation.Autowired private LocalResourceRepository localRepository;
    @Value("${sdfa.max-page-size:100}") private int maxPageSize = 100;
    @Value("${sdfa.sqlite-query-timeout-sec:15}") private int queryTimeoutSeconds = 15;
    @Value("${sdfa.sqlite-cache-kib:4096}") private int cacheKib = 4096;
    private final Map<CountKey, CountEntry> countCache = new ConcurrentHashMap<>();
    public SqliteResultReader(ObjectMapper mapper) {
        this(mapper, new ReferenceRecordJson(mapper, new com.fudan.sdfa.config.SvlinkLimitsProperties()));
    }
    @org.springframework.beans.factory.annotation.Autowired
    SqliteResultReader(ObjectMapper mapper, ReferenceRecordJson referenceJson) {
        this.mapper = mapper;
        this.referenceJson = referenceJson;
    }

    private Connection connect(Path database) throws SQLException {
        SQLiteConfig config = new SQLiteConfig();
        config.setReadOnly(true);
        config.setCacheSize(-Math.max(256,Math.min(65536,cacheKib)));
        config.setBusyTimeout(1000);
        Connection connection=DriverManager.getConnection("jdbc:sqlite:" + database.toAbsolutePath(), config.toProperties());
        long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(Math.max(1,queryTimeoutSeconds));
        // JDBC's SQLite query timeout only controls lock waits. Cancel VM work
        // explicitly so a broad JSON/LIKE filter cannot occupy a read slot indefinitely.
        ProgressHandler.setHandler(connection,10000,new ProgressHandler(){
            protected int progress(){return Thread.currentThread().isInterrupted() || System.nanoTime()>deadline ? 1 : 0;}
        });
        return connection;
    }

    private PreparedStatement statement(Connection connection, String sql, List<?> values) throws SQLException {
        PreparedStatement query = connection.prepareStatement(sql);
        for (int i = 0; i < values.size(); i++) query.setObject(i + 1, values.get(i));
        return query;
    }

    public Map<String, Object> variants(Path database, int page, int pageSize, String chrom, String type,
            Long minLength, Long maxLength, String gene, String resource, boolean annotatedOnly,
            Double minAf, Double maxAf, boolean afMissing, String resourceQuery, Boolean requireTypeMatch,
            Long minOverlapBp, Double minInputFraction, Double minReferenceFraction, Double minReciprocalOverlap) throws IOException {
        return variants(database, page, pageSize, chrom, type, minLength, maxLength, gene, resource,
                annotatedOnly, minAf, maxAf, afMissing, resourceQuery, requireTypeMatch, minOverlapBp,
                minInputFraction, minReferenceFraction, minReciprocalOverlap, null);
    }

    public Map<String, Object> variants(Path database, int page, int pageSize, String chrom, String type,
            Long minLength, Long maxLength, String gene, String resource, boolean annotatedOnly,
            Double minAf, Double maxAf, boolean afMissing, String resourceQuery, Boolean requireTypeMatch,
            Long minOverlapBp, Double minInputFraction, Double minReferenceFraction, Double minReciprocalOverlap,
            String geneEvidence) throws IOException {
        int safePage = Math.max(1, page), size = Math.max(1, Math.min(maxPageSize, pageSize));
        List<Object> arguments = new ArrayList<>();
        List<String> where = new ArrayList<>();
        if (present(chrom)) { where.add("lower(v.chrom)=lower(?)"); arguments.add(chrom); }
        if (present(type)) { where.add("lower(v.type)=lower(?)"); arguments.add(type); }
        bound(where, arguments, "v.length", ">=", minLength);
        bound(where, arguments, "v.length", "<=", maxLength);
        bound(where, arguments, "v.af", ">=", minAf);
        bound(where, arguments, "v.af", "<=", maxAf);
        if (afMissing) where.add("v.af IS NULL");
        if (geneEvidence != null) where.add(GeneEvidence.predicate("v.variant_key", geneEvidence, arguments));
        if (present(gene)) {
            where.add("EXISTS (SELECT 1 FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id WHERE vg.variant_key=v.variant_key AND (lower(vg.gene_id) LIKE ? ESCAPE '\\' OR lower(coalesce(json_extract(g.json,'$.symbol'),'')) LIKE ? ESCAPE '\\'))");
            arguments.add(like(gene)); arguments.add(like(gene));
        }
        boolean overrides = requireTypeMatch != null || minOverlapBp != null || minInputFraction != null
                || minReferenceFraction != null || minReciprocalOverlap != null;
        List<Object> hitArguments = new ArrayList<>();
        String hitCondition = hitCondition(resource, resourceQuery, requireTypeMatch, minOverlapBp,
                minInputFraction, minReferenceFraction, minReciprocalOverlap, overrides, hitArguments);
        if (annotatedOnly && !present(resource) && !present(resourceQuery) && !overrides) {
            // Probe this variant's retained-hit index; never rebuild a global set of millions of hits.
            where.add("EXISTS (SELECT 1 FROM hits h WHERE h.variant_key=v.variant_key AND h.retained=1)");
        } else if (present(resource) || present(resourceQuery) || overrides) {
            where.add("EXISTS (SELECT 1 FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=v.variant_key AND " + hitCondition + ")");
            arguments.addAll(hitArguments);
        }
        String condition = where.isEmpty() ? "" : " WHERE " + String.join(" AND ", where);
        try (Connection connection = connect(database)) {
            GeneEvidence.requireAvailable(connection, mapper, geneEvidence);
            long total = cachedCount(database, connection, condition, arguments);
            List<Object> paged = new ArrayList<>(arguments);
            paged.add(size); paged.add((long) (safePage - 1) * size);
            ArrayNode items = mapper.createArrayNode();
            try (PreparedStatement query = statement(connection, "SELECT v.variant_key,v.json FROM variants v" + condition + " ORDER BY v.ordinal LIMIT ? OFFSET ?", paged);
                 ResultSet result = query.executeQuery()) {
                while (result.next()) items.add(preview(connection, result.getString(1), result.getString(2), hitCondition, hitArguments));
            }
            Map<String, Object> response = new LinkedHashMap<>();
            response.put("page", safePage); response.put("pageSize", size); response.put("total", total);
            response.put("hasNext", (long) safePage * size < total); response.put("items", items);
            return response;
        } catch (SQLException e) { throw new IOException("Unable to query indexed task results", e); }
    }

    private long cachedCount(Path database, Connection connection, String condition, List<Object> arguments) throws SQLException {
        String identity;
        try{identity=database.toRealPath()+"|"+Files.size(database)+"|"+Files.getLastModifiedTime(database).toMillis();}
        catch(IOException e){throw new SQLException("Unable to identify immutable task database",e);}
        CountKey key = new CountKey(identity, condition, List.copyOf(arguments));
        long now = System.nanoTime();
        CountEntry cached = countCache.get(key);
        if (cached != null && now - cached.createdAt < 30_000_000_000L) return cached.value;
        long value;
        try (PreparedStatement query = statement(connection, "SELECT count(*) FROM variants v" + condition, arguments);
             ResultSet result = query.executeQuery()) { value = result.next() ? result.getLong(1) : 0; }
        if (countCache.size() > 512) countCache.clear();
        countCache.put(key, new CountEntry(value, now));
        return value;
    }

    private record CountKey(String databaseIdentity, String condition, List<Object> arguments) { }
    private record CountEntry(long value, long createdAt) { }

    private boolean pointResource(String id,JsonNode entry) {
        String kind=entry.path("annotationKind").asText(entry.path("recordKind").asText("")).toLowerCase(Locale.ROOT);
        if(!kind.isEmpty())return List.of("point","snp","snv").contains(kind);
        return List.of("gwas","snp","snv","point").contains(entry.path("category").asText("").toLowerCase(Locale.ROOT))
                || (id+" "+entry.path("label").asText("")).toLowerCase(Locale.ROOT).matches(".*(gwas|dbnsfp|dbsnp).*");
    }

    public JsonNode genomeLocus(Path database,String id,String resource,int page,int pageSize) throws IOException {
        int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        try(Connection connection=connect(database)) {
            String key=variantKey(connection,id);if(key==null)return null;
            ObjectNode selected=mapper.createObjectNode();
            try(PreparedStatement query=statement(connection,"SELECT id,chrom,start,end,type FROM variants WHERE variant_key=?",List.of(key));ResultSet row=query.executeQuery()){
                if(!row.next())return null;
                selected.put("variantKey",key);selected.put("id",row.getString("id"));selected.put("chrom",row.getString("chrom"));
                selected.put("start",row.getLong("start"));selected.put("end",row.getLong("end"));selected.put("type",row.getString("type"));
            }
            List<Object> values=new ArrayList<>(List.of(key));
            List<String> pointIds=new ArrayList<>();
            try(var q=connection.prepareStatement("SELECT resource_id,json FROM resources");var rows=q.executeQuery()) {
                while(rows.next())if(pointResource(rows.getString(1),mapper.readTree(rows.getString(2))))pointIds.add(rows.getString(1));
            }
            String pointExclusion=pointIds.isEmpty()?"":" AND r.resource_id NOT IN ("+String.join(",",java.util.Collections.nCopies(pointIds.size(),"?"))+")";
            String condition="h.variant_key=? AND h.retained=1 AND coalesce(json_extract(r.json,'$.associationKind'),'') NOT IN ('reference_background','identifier_join') AND json_type(r.json,'$.referenceCoordinates.start') IN ('integer','real') AND json_type(r.json,'$.referenceCoordinates.end') IN ('integer','real') AND json_extract(r.json,'$.referenceCoordinates.start')>=1 AND json_extract(r.json,'$.referenceCoordinates.end')>=json_extract(r.json,'$.referenceCoordinates.start') AND coalesce(json_extract(r.json,'$.referenceCoordinates.chrom'),'')<>''";
            if(present(resource)){condition+=" AND (r.resource_id=? OR r.resource=?)";values.add(resource);values.add(resource);}
            condition+=pointExclusion;values.addAll(pointIds);
            String joins=" FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE "+condition;
            long total;
            try(PreparedStatement query=statement(connection,"SELECT count(DISTINCT r.record_key)"+joins,values);ResultSet row=query.executeQuery()){row.next();total=row.getLong(1);}
            List<Object> paged=new ArrayList<>(values);paged.add(size);paged.add((long)(safePage-1)*size);
            ArrayNode tracks=mapper.createArrayNode();Map<String,ObjectNode> byResource=new LinkedHashMap<>();
            String sql="SELECT r.record_key,r.record_id,r.resource_id,r.resource,r.json FROM reference_records r WHERE r.record_key IN (SELECT h.record_key FROM hits h WHERE h.variant_key=? AND h.retained=1)"
                    +" AND coalesce(json_extract(r.json,'$.associationKind'),'') NOT IN ('reference_background','identifier_join') AND json_type(r.json,'$.referenceCoordinates.start') IN ('integer','real') AND json_type(r.json,'$.referenceCoordinates.end') IN ('integer','real') AND json_extract(r.json,'$.referenceCoordinates.start')>=1 AND json_extract(r.json,'$.referenceCoordinates.end')>=json_extract(r.json,'$.referenceCoordinates.start') AND coalesce(json_extract(r.json,'$.referenceCoordinates.chrom'),'')<>''"
                    +(present(resource)?" AND (r.resource_id=? OR r.resource=?)":"")
                    +pointExclusion
                    +" ORDER BY r.resource_id,CAST(json_extract(r.json,'$.sourceEccRow') AS INTEGER),r.record_key LIMIT ? OFFSET ?";
            try(PreparedStatement query=statement(connection,sql,paged);ResultSet rows=query.executeQuery()){
                while(rows.next()){
                    String rid=rows.getString("resource_id");ObjectNode track=byResource.get(rid);
                    if(track==null){track=tracks.addObject();track.put("resourceId",rid);track.put("label",rows.getString("resource"));track.putArray("intervals");byResource.put(rid,track);}
                    JsonNode compact=mapper.readTree(rows.getString("json")),coordinates=compact.path("referenceCoordinates");
                    ObjectNode interval=((ArrayNode)track.get("intervals")).addObject();
                    interval.put("recordKey",rows.getString("record_key"));interval.put("recordId",rows.getString("record_id"));interval.put("resourceId",rid);
                    interval.put("chrom",coordinates.path("chrom").asText());interval.put("start",coordinates.path("start").asLong());interval.put("end",coordinates.path("end").asLong());
                    if(compact.has("sourceEccRow"))interval.set("sourceEccRow",compact.get("sourceEccRow"));
                    if(compact.has("referenceType"))interval.set("type",compact.get("referenceType"));
                }
            }
            ObjectNode result=mapper.createObjectNode();result.set("selectedSv",selected);result.set("tracks",tracks);
            ObjectNode region=result.putObject("region");region.put("chrom",selected.path("chrom").asText());
            long start=selected.path("start").asLong(),end=selected.path("end").asLong(),padding=Math.max(100,Math.min(100000,(end-start+1)/10));
            region.put("start",Math.max(1,start-padding));region.put("end",end+padding);
            result.put("scope","task_retained_matches");result.put("coordinateSystem","1-based-inclusive");
            result.put("page",safePage);result.put("pageSize",size);result.put("total",total);result.put("hasNext",(long)safePage*size<total);result.put("truncated",total>size);
            return result;
        }catch(SQLException e){throw new IOException("Unable to read indexed Genome locus",e);}
    }

    private String hitCondition(String resource, String query, Boolean typeMatch, Long bp, Double input,
            Double reference, Double reciprocal, boolean overrides, List<Object> arguments) {
        List<String> conditions = new ArrayList<>();
        if (!overrides) conditions.add("h.retained=1");
        if (present(resource)) {
            conditions.add("(lower(r.resource_id)=lower(?) OR lower(r.resource)=lower(?))");
            arguments.add(resource); arguments.add(resource);
        }
        if (present(query)) {
            conditions.add("(lower(r.record_id) LIKE ? ESCAPE '\\' OR lower(r.json) LIKE ? ESCAPE '\\')");
            arguments.add(like(query)); arguments.add(like(query));
        }
        if (overrides) {
            List<String> metrics = new ArrayList<>();
            if (Boolean.TRUE.equals(typeMatch)) metrics.add("h.type_match=1");
            bound(metrics, arguments, "h.bp", ">=", bp);
            nullableBound(metrics, arguments, "h.input_fraction",input);
            nullableBound(metrics, arguments, "h.reference_fraction",reference);
            nullableBound(metrics, arguments, "h.reciprocal_overlap",reciprocal);
            // Known-SV thresholds do not discard gene, regulatory, or interval evidence.
            if (!metrics.isEmpty()) conditions.add("(r.resource_id NOT IN (SELECT resource_id FROM resources WHERE json_extract(json,'$.category')='known_sv') OR (" + String.join(" AND ", metrics) + "))");
        }
        return conditions.isEmpty() ? "1=1" : String.join(" AND ", conditions);
    }

    private static void bound(List<String> conditions, List<Object> values, String column, String comparison, Number number) {
        if (number != null) { conditions.add(column + comparison + "?"); values.add(number); }
    }
    private static void nullableBound(List<String> conditions,List<Object> values,String column,Number number){if(number!=null){conditions.add("("+column+" IS NULL OR "+column+">=?)");values.add(number);}}
    private static boolean present(String value) { return value != null && !value.isBlank(); }
    private static String like(String text) { return "%" + text.toLowerCase(Locale.ROOT).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"; }

    private String variantKey(Connection connection, String id) throws SQLException {
        try (PreparedStatement query = statement(connection,
                "SELECT variant_key FROM variants WHERE variant_key=? OR id=? ORDER BY CASE WHEN variant_key=? THEN 0 ELSE 1 END,ordinal LIMIT 1", List.of(id,id,id));
             ResultSet result = query.executeQuery()) { return result.next() ? result.getString(1) : null; }
    }

    public JsonNode variant(Path database, String id) throws IOException {
        try (Connection connection = connect(database)) {
            String key = variantKey(connection, id);
            if (key == null) return null;
            try (PreparedStatement query = statement(connection, "SELECT json FROM variants WHERE variant_key=?", List.of(key));
                 ResultSet result = query.executeQuery()) { return result.next() ? hydrate(connection, key, result.getString(1), "h.retained=1", List.of()) : null; }
        } catch (SQLException e) { throw new IOException("Unable to read indexed SV", e); }
    }

    public JsonNode variantForLocus(Path database, String id) throws IOException {
        try (Connection connection = connect(database)) {
            String key = variantKey(connection, id);
            if (key == null) return null;
            try (PreparedStatement query = statement(connection,
                    "SELECT id,chrom,start,end,type,length FROM variants WHERE variant_key=?", List.of(key));
                 ResultSet row = query.executeQuery()) {
                if (!row.next()) return null;
                return mapper.createObjectNode().put("variantKey", key).put("id", row.getString("id"))
                        .put("chrom", row.getString("chrom")).put("type", row.getString("type"))
                        .put("start", row.getLong("start")).put("end", row.getLong("end"))
                        .put("length", row.getLong("length"));
            }
        } catch (SQLException e) { throw new IOException("Unable to read indexed SV coordinates", e); }
    }

    private ObjectNode preview(Connection connection, String key, String json, String condition, List<Object> arguments) throws SQLException, IOException {
        ObjectNode variant = (ObjectNode) mapper.readTree(json);
        variant.put("variantKey", key);
        variant.remove("info"); // Full input INFO remains available from the clicked SV detail.
        ArrayNode hits = mapper.createArrayNode();
        ObjectNode summaries = mapper.createObjectNode();
        List<Object> parameters = new ArrayList<>(List.of(key)); parameters.addAll(arguments);
        long count = 0;
        String sql = "SELECT r.json,r.resource,r.record_id,p.* FROM (SELECT r.resource_id,r.record_key,"
                + "count(*) OVER (PARTITION BY r.resource_id) AS resource_count,"
                + "sum(count(*)) OVER (PARTITION BY r.resource_id) AS hit_count,"
                + "row_number() OVER (PARTITION BY r.resource_id ORDER BY r.record_key) AS preview_row "
                + "FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND "
                + condition + " GROUP BY r.resource_id,r.record_key) p JOIN reference_records r ON r.record_key=p.record_key "
                + "WHERE p.preview_row<=3 ORDER BY p.resource_id,p.record_key";
        try (PreparedStatement query = statement(connection, sql, parameters); ResultSet rows = query.executeQuery()) {
            while (rows.next()) {
                String resource = rows.getString("resource");
                if (!summaries.has(resource)) {
                    long resourceCount = rows.getLong("resource_count");
                    summaries.putObject(resource).put("count", resourceCount).put("previewCount", 0);
                    count += rows.getLong("hit_count");
                }
                ObjectNode summary = (ObjectNode) summaries.get(resource);
                summary.put("previewCount", summary.path("previewCount").asInt() + 1);
                ObjectNode link=mapper.createObjectNode();JsonNode record=mapper.readTree(rows.getString("json"));
                for(String field:List.of("recordKey","recordId","resourceId","resource","geneId","geneSymbol","associationKind","identifierPolicy"))if(record.hasNonNull(field))link.set(field,record.get(field));
                link.put("recordKey",rows.getString("record_key"));link.put("recordId",rows.getString("record_id"));link.put("resourceId",rows.getString("resource_id"));link.put("resource",resource);
                hits.add(link);
            }
        }
        variant.set("annotations", hits); variant.set("resourceSummaries", summaries);
        variant.put("annotationCount", count); variant.put("annotationsComplete", count == hits.size());
        variant.put("annotationPageSize", 100);
        ArrayNode genes = variant.putArray("geneRefs");
        try (PreparedStatement query = statement(connection,
                "SELECT vg.gene_id,vg.resource,coalesce(json_extract(g.json,'$.symbol'),vg.gene_id) AS symbol "
                + "FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id WHERE vg.variant_key=? "
                + "ORDER BY symbol,vg.resource,vg.gene_id", List.of(key));
             ResultSet rows = query.executeQuery()) {
            while (rows.next()) {
                genes.addObject().put("id", rows.getString("gene_id"))
                        .put("symbol", rows.getString("symbol")).put("resource", rows.getString("resource"));
            }
        }
        return variant;
    }

    private ObjectNode hydrate(Connection connection, String key, String json, String condition, List<Object> arguments) throws SQLException, IOException {
        ObjectNode variant = (ObjectNode) mapper.readTree(json);
        variant.put("variantKey", key);
        ArrayNode hits = mapper.createArrayNode();
        List<Object> parameters = new ArrayList<>(List.of(key)); parameters.addAll(arguments);
        long count;
        try(PreparedStatement query=statement(connection,"SELECT count(*) FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND "+condition,parameters);ResultSet rows=query.executeQuery()){rows.next();count=rows.getLong(1);}
        try (PreparedStatement query = statement(connection,
                "SELECT r.json,r.record_key,r.resource_id,r.resource,r.record_id,h.* FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND " + condition + " ORDER BY r.resource_id,r.record_key,h.sub_event LIMIT 100", parameters);
             ResultSet rows = query.executeQuery()) { while (rows.next()) hits.add(hit(rows, key, variant)); }
        variant.set("annotations", hits); variant.put("annotationCount", count);
        variant.put("annotationsComplete",count==hits.size());variant.put("annotationPageSize",100);
        return variant;
    }

    private ObjectNode hit(ResultSet row, String key, JsonNode variant) throws SQLException, IOException {
        ObjectNode hit = compact(mapper.readTree(row.getString("json")));
        hit.put("recordKey", row.getString("record_key")); hit.put("resourceId", row.getString("resource_id"));
        hit.put("resource", row.getString("resource")); hit.put("recordId", row.getString("record_id"));
        hit.put("variantKey", key); hit.put("variantId", variant.path("id").asText());
        String subEvent = row.getString("sub_event");
        boolean identifierJoin = hit.path("associationKind").asText().equals("identifier_join");
        hit.set("inputCoordinates", inputCoordinates(variant, identifierJoin ? null : subEvent));
        hit.set("overlap", overlap(row));
        Object match = row.getObject("type_match");
        if (match == null) hit.putNull("typeMatch"); else hit.put("typeMatch", row.getInt("type_match") == 1);
        hit.put("retained", row.getInt("retained") == 1); hit.put("subEvent", subEvent);
        String reasons = row.getString("filter_reasons");
        ArrayNode filterReasons=mapper.createArrayNode();
        if(reasons!=null&&!reasons.isBlank()) {
            if(reasons.stripLeading().startsWith("[")) {JsonNode parsed=mapper.readTree(reasons);if(parsed.isArray())filterReasons=(ArrayNode)parsed;}
            else for(String reason:reasons.split(","))if(!reason.isBlank())filterReasons.add(reason.trim());
        }
        hit.set("filterReasons",filterReasons);
        return hit;
    }

    private ObjectNode inputCoordinates(JsonNode variant, String subEvent) {
        JsonNode input = variant;
        if (subEvent != null) {
            for (JsonNode event : variant.path("subEvents")) {
                if (event.path("subEvent").asText().equals(subEvent)) {
                    input = event;
                    break;
                }
            }
        }
        return mapper.createObjectNode().put("chrom", input.path("chrom").asText())
                .put("start", input.path("start").asLong()).put("end", input.path("end").asLong())
                .put("type", input.path("type").asText());
    }

    private ObjectNode overlap(ResultSet row) throws SQLException {
        ObjectNode overlap = mapper.createObjectNode();
        overlap.set("bp", mapper.valueToTree(row.getObject("bp")));
        overlap.set("inputFraction", mapper.valueToTree(row.getObject("input_fraction")));
        overlap.set("referenceFraction", mapper.valueToTree(row.getObject("reference_fraction")));
        overlap.set("reciprocal", mapper.valueToTree(row.getObject("reciprocal_overlap")));
        return overlap.put("status", row.getString("metric_status"));
    }

    private void addMatchedSubEvents(Connection connection, ObjectNode record, JsonNode variant) throws SQLException {
        if (variant.path("subEvents").size() < 2 || record.path("associationKind").asText().equals("identifier_join")) return;
        ArrayNode matches = mapper.createArrayNode();
        try (var query = statement(connection,
                "SELECT sub_event,bp,input_fraction,reference_fraction,reciprocal_overlap,metric_status FROM hits WHERE variant_key=? AND record_key=? AND retained=1 ORDER BY sub_event",
                List.of(record.path("variantKey").asText(), record.path("recordKey").asText()));
             var rows = query.executeQuery()) {
            while (rows.next()) {
                String event = rows.getString("sub_event");
                ObjectNode match = matches.addObject().put("subEvent", event);
                match.set("inputCoordinates", inputCoordinates(variant, event));
                match.set("overlap", overlap(rows));
            }
        }
        if (!matches.isEmpty()) record.set("matchedSubEvents", matches);
    }

    public JsonNode annotation(Path database, String id, String resource, String record) throws IOException {
        try (Connection connection = connect(database)) {
            String key = variantKey(connection, id);
            if (key == null) return null;
            JsonNode variant;
            try (PreparedStatement q = statement(connection,"SELECT json FROM variants WHERE variant_key=?",List.of(key)); ResultSet r=q.executeQuery()) {
                if (!r.next()) return null; variant=mapper.readTree(r.getString(1));
            }
            try (PreparedStatement q=statement(connection,
                    "SELECT r.json,r.record_key,r.resource_id,r.resource,r.record_id,h.* FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND (lower(r.resource)=lower(?) OR lower(r.resource_id)=lower(?)) AND (r.record_key=? OR r.record_id=?) ORDER BY (r.record_key=?) DESC,h.retained DESC,r.record_key,h.sub_event LIMIT 1",List.of(key,resource,resource,record,record,record)); ResultSet r=q.executeQuery()) {
                if(!r.next())return null;
                ObjectNode hit=hit(r,key,variant);
                addMatchedSubEvents(connection, hit, variant);
                if(hit.has("sharedRef")){
                    if(localRepository==null||!localRepository.enabled())throw new IOException("Original reference version unavailable");
                    JsonNode ref=hit.path("sharedRef");ObjectNode full=localRepository.detail(ref.path("packageDigest").asText(),ref.path("recordKey").asText());full.setAll(hit);return ReferenceAttributes.present(full);
                }
                if(!hit.has("objectRef")){ObjectNode full=(ObjectNode)mapper.readTree(r.getString("json"));full.setAll(hit);return ReferenceAttributes.present(full);}
                return hydrateObject(database.getParent(),hit);
            }
        } catch (SQLException e) { throw new IOException("Unable to read annotation evidence",e); }
    }

    private String sharedLocusDigest(Path database,String source) throws IOException {
        try(Connection db=connect(database);var q=db.createStatement();var rows=q.executeQuery("SELECT json FROM metadata WHERE key='manifest'")){
            if(!rows.next())return "";
            JsonNode digest=mapper.readTree(rows.getString(1)).path("sharedLoci").get(source);
            return digest!=null&&digest.isTextual()&&digest.asText().matches("[a-f0-9]{64}")?digest.asText():"";
        }catch(SQLException e){throw new IOException("Unable to read shared gene model",e);}
    }

    public boolean hasSharedLocusSource(Path database,String source) throws IOException {
        return !sharedLocusDigest(database,source).isEmpty();
    }

    public JsonNode sharedLocus(Path database,String source,String gene) throws IOException {
        if(localRepository==null||!localRepository.enabled())return null;
        String digest=sharedLocusDigest(database,source);
        return digest.isEmpty()?null:localRepository.locus(digest,gene);
    }

    private ObjectNode compact(JsonNode record) {
        ObjectNode result=mapper.createObjectNode();
        for(String name:List.of("recordKey","recordId","recordIdType","resourceId","resource","resourceLabel","release","assembly","referenceCoordinates","referenceType","geneId","geneSymbol","feature","sourceEccRow","frequency","detailKey","detailAsset","objectRef","sharedRef","associationKind","identifierPolicy","summaryQueryOrdinal"))
            if(record.has(name)) result.set(name,record.get(name));
        return result;
    }

    public JsonNode exportFields(Path database) throws IOException {
        return exportFields(database, null);
    }

    public JsonNode exportFields(Path database, String selectedResource) throws IOException {
        ArrayNode result=mapper.createArrayNode();
        String sql = "SELECT resource_id,json FROM resources" + (selectedResource == null ? "" : " WHERE lower(resource_id)=lower(?) OR lower(coalesce(json_extract(json,'$.label'),json_extract(json,'$.name')))=lower(?)") + " ORDER BY resource_id";
        try(var session=localRepository!=null&&localRepository.enabled()?localRepository.detailSession():null;Connection connection=connect(database);var query=statement(connection, sql, selectedResource == null ? List.of() : List.of(selectedResource, selectedResource));var resources=query.executeQuery()) {
            while(resources.next()) {
                String id=resources.getString(1);JsonNode resource=mapper.readTree(resources.getString(2));
                var names=new java.util.LinkedHashSet<String>(List.of("ID","CHROM","START","END","SVTYPE"));
                resource.path("exportAttributes").forEach(name->names.add(name.asText()));
                boolean complete=resource.has("exportAttributes");
                boolean legacyDups = (names.contains("originalRecord") || names.contains("sourceColumns") || resource.path("exportAttributes").isEmpty()) && (id.toLowerCase(Locale.ROOT).contains("segdup")
                        || resource.path("label").asText().toLowerCase(Locale.ROOT).contains("genomicsuperdups"));
                boolean legacyWrapped = names.contains("sourceAttributes") || names.contains("liftover");
                complete=complete && !legacyDups && !legacyWrapped;
                if(!complete)try(var q=statement(connection,"SELECT json FROM reference_records WHERE resource_id=? LIMIT 16",List.of(id));var rows=q.executeQuery()) {
                    while(rows.next()) {
                        ObjectNode record=(ObjectNode)mapper.readTree(rows.getString(1));
                        if(record.has("sharedRef")) {
                            if(localRepository==null||!localRepository.enabled())throw new IOException("Original reference version unavailable");
                            JsonNode ref=record.path("sharedRef");record=session.detail(ref.path("packageDigest").asText(),ref.path("recordKey").asText());
                        }else if(record.has("objectRef"))record=hydrateObject(database.getParent(),record);
                        record=ReferenceAttributes.present(record);
                        if(legacyDups && !record.path("parsedAttributes").has("originalRecord")) names.remove("originalRecord");
                        if(legacyDups && !record.path("parsedAttributes").has("sourceColumns")) names.remove("sourceColumns");
                        if(legacyWrapped)for(String wrapper:List.of("sourceAttributes","liftover"))
                            if(!record.path("parsedAttributes").has(wrapper))names.remove(wrapper);
                        record.path("parsedAttributes").fieldNames().forEachRemaining(names::add);
                        JsonNode fields=record.path("fields");
                        if(fields.isObject())fields.fieldNames().forEachRemaining(names::add);
                        else fields.forEach(field->names.add(field.path("field").asText()));
                    }
                }
                names.removeAll(ReferenceAttributes.INTERNAL);names.remove("");
                ObjectNode item=result.addObject();item.put("resourceId",id);item.put("label",resource.path("label").asText(resource.path("name").asText(id)));item.put("complete",complete);
                ArrayNode fields=item.putArray("attributes");names.forEach(fields::add);
            }
            return result;
        }catch(SQLException e){throw new IOException("Unable to read export attributes",e);}
    }

    private ObjectNode hydrateObject(Path root,ObjectNode hit) throws IOException {
        JsonNode reference=hit.get("objectRef");
        if(reference==null)return ReferenceAttributes.present(hit);
        Path relative=Path.of(reference.path("path").asText());
        Path path=root.resolve(relative).normalize();
        long offset=reference.path("offset").asLong(-1),size=reference.path("size").asLong(-1);
        long limit=referenceJson.maxObjectBytes;
        if(relative.isAbsolute() || !path.startsWith(root.toAbsolutePath().normalize().resolve("objects")) || !Files.isRegularFile(path)
                || !path.toRealPath().startsWith(root.toRealPath()) || offset<0 || size<=0 || size>limit
                || offset>Files.size(path)-size) throw new IOException("Invalid or unavailable annotation object reference");
        byte[] compressed=new byte[(int)size];
        try(SeekableByteChannel channel=Files.newByteChannel(path)) {
            channel.position(offset);ByteBuffer buffer=ByteBuffer.wrap(compressed);
            while(buffer.hasRemaining()) if(channel.read(buffer)<0) throw new IOException("Truncated annotation object");
        }
        ByteArrayOutputStream output=new ByteArrayOutputStream();
        try(GZIPInputStream gzip=new GZIPInputStream(new ByteArrayInputStream(compressed))) {
            byte[] chunk=new byte[8192];int count;
            while((count=gzip.read(chunk))!=-1) {
                if(output.size()+(long)count>limit) throw new IOException("Annotation object exceeds the size limit");
                output.write(chunk,0,count);
            }
        }
        byte[] bytes=output.toByteArray();
        try {
            String digest=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
            if(!digest.equalsIgnoreCase(reference.path("sha256").asText())) throw new IOException("Annotation object checksum mismatch");
        }catch(java.security.NoSuchAlgorithmException e){throw new IllegalStateException(e);}
        JsonNode full=referenceJson.reader.readTree(bytes);
        if(!(full instanceof ObjectNode object)) throw new IOException("Annotation object must contain a JSON record");
        object.setAll(hit);return ReferenceAttributes.present(object);
    }

    /** Safely resolve a legacy task-local object reference for bounded exports. */
    public ObjectNode hydrateForExport(Path root, ObjectNode hit) throws IOException {
        return hydrateObject(root, hit);
    }

    /** A bounded page of distinct source associations, not one row per SV sub-event. */
    public Map<String,Object> referenceRecords(Path database,String id,String resource,int page,int pageSize) throws IOException {
        if(!present(resource))throw new IllegalArgumentException("Annotation resource is required");
        int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        try(var session=localRepository!=null&&localRepository.enabled()?localRepository.detailSession():null;Connection c=connect(database)) {
            String key=variantKey(c,id);if(key==null)return null;
            JsonNode variant;
            try(PreparedStatement q=statement(c,"SELECT json FROM variants WHERE variant_key=?",List.of(key));ResultSet r=q.executeQuery()){
                if(!r.next())return null;variant=mapper.readTree(r.getString(1));
            }
            String from=" FROM reference_records r WHERE (r.resource_id=? OR r.resource=?) AND r.record_key IN (SELECT h.record_key FROM hits h WHERE h.variant_key=? AND h.retained=1)";
            List<Object> values=new ArrayList<>(List.of(resource,resource,key));long total;
            try(PreparedStatement q=statement(c,"SELECT count(*)"+from,values);ResultSet r=q.executeQuery()){r.next();total=r.getLong(1);}
            values.add(size);values.add((long)(safePage-1)*size);ArrayNode items=mapper.createArrayNode();
            try(PreparedStatement q=statement(c,"SELECT r.json,r.record_key,r.resource_id,r.resource,r.record_id"+from+" ORDER BY CAST(json_extract(r.json,'$.sourceEccRow') AS INTEGER),r.record_key LIMIT ? OFFSET ?",values);ResultSet r=q.executeQuery()) {
                while(r.next()) {
                    ObjectNode compact=(ObjectNode)mapper.readTree(r.getString("json")),full=compact;
                    if(compact.has("sharedRef")) {
                        if(localRepository==null||!localRepository.enabled())throw new IOException("Original reference version unavailable");
                        JsonNode ref=compact.path("sharedRef");full=session.detail(ref.path("packageDigest").asText(),ref.path("recordKey").asText());
                    }else if(compact.has("objectRef"))full=hydrateObject(database.getParent(),compact.deepCopy());
                    full=ReferenceAttributes.present(full);
                    ObjectNode row=mapper.createObjectNode();
                    for(String name:List.of("referenceCoordinates","sourceEccRow","parsedAttributes","fields"))if(full.has(name))row.set(name,full.get(name));
                    row.put("recordKey",r.getString("record_key"));row.put("recordId",r.getString("record_id"));row.put("resourceId",r.getString("resource_id"));row.put("resource",r.getString("resource"));
                    row.put("variantKey",key);
                    if (!compact.path("associationKind").asText().equals("identifier_join")) {
                        addMatchedSubEvents(c, row, variant);
                    }
                    items.add(row);
                }
            }
            return Map.of("page",safePage,"pageSize",size,"total",total,"hasNext",(long)safePage*size<total,"items",items);
        }catch(SQLException e){throw new IOException("Unable to page source associations",e);}
    }

    public Map<String,Object> annotations(Path database,String id,int page,int pageSize) throws IOException {
        int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        try(Connection c=connect(database)) {
            String key=variantKey(c,id);if(key==null) return null;
            JsonNode variant;
            try(PreparedStatement q=statement(c,"SELECT json FROM variants WHERE variant_key=?",List.of(key));ResultSet r=q.executeQuery()){r.next();variant=mapper.readTree(r.getString(1));}
            long total;
            try(PreparedStatement q=statement(c,"SELECT count(*) FROM hits WHERE variant_key=? AND retained=1",List.of(key));ResultSet r=q.executeQuery()){r.next();total=r.getLong(1);}
            ArrayNode items=mapper.createArrayNode();
            try(PreparedStatement q=statement(c,"SELECT r.json,r.record_key,r.resource_id,r.resource,r.record_id,h.* FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=? AND h.retained=1 ORDER BY r.resource_id,r.record_key,h.sub_event LIMIT ? OFFSET ?",List.of(key,size,(long)(safePage-1)*size));ResultSet r=q.executeQuery()){while(r.next())items.add(hit(r,key,variant));}
            return Map.of("page",safePage,"pageSize",size,"total",total,"hasNext",(long)safePage*size<total,"items",items);
        }catch(SQLException e){throw new IOException("Unable to page annotation hits",e);}
    }

    public ArrayNode entities(Path database, String table, int page, int size) throws IOException {
        if (!List.of("genes","reference_records").contains(table)) throw new IllegalArgumentException("Unsupported entity table");
        if(table.equals("reference_records"))return (ArrayNode)knownSvPage(database,page,size).get("items");
        ArrayNode result=mapper.createArrayNode();
        String key=table.equals("genes")?"gene_id":"record_key";
        try (Connection connection=connect(database);PreparedStatement q=statement(connection,"SELECT json FROM "+table+" ORDER BY "+key+" LIMIT ? OFFSET ?",List.of(Math.max(1,Math.min(500,size)),(long)(Math.max(1,page)-1)*Math.max(1,Math.min(500,size))));ResultSet rows=q.executeQuery()) {
            while(rows.next()){JsonNode record=mapper.readTree(rows.getString(1));result.add(table.equals("reference_records")?compact(record):record);}return result;
        } catch(SQLException e){throw new IOException("Unable to read indexed entities",e);}
    }

    public Map<String,Object> entitiesPage(Path database,String table,int page,int pageSize) throws IOException {
        if(!List.of("genes","reference_records").contains(table))throw new IllegalArgumentException("Unsupported entity table");
        if(table.equals("reference_records"))return knownSvPage(database,page,pageSize);
        long total;
        try(Connection c=connect(database);PreparedStatement q=c.prepareStatement("SELECT count(*) FROM "+table);ResultSet rows=q.executeQuery()){rows.next();total=rows.getLong(1);}
        catch(SQLException e){throw new IOException("Unable to count indexed entities",e);}
        int size=Math.max(1,Math.min(maxPageSize,pageSize)),safePage=Math.max(1,page);
        return Map.of("page",safePage,"pageSize",size,"total",total,"items",entities(database,table,safePage,size));
    }

    public JsonNode entity(Path database,String table,String id) throws IOException {
        if (!List.of("genes","reference_records").contains(table)) throw new IllegalArgumentException("Unsupported entity table");
        if(table.equals("reference_records"))return knownSv(database,id);
        try(Connection c=connect(database)) {
            JsonNode match=null;
            try (PreparedStatement q=statement(c,"SELECT json FROM genes WHERE gene_id=?",List.of(id));
                 ResultSet r=q.executeQuery()) {
                if (r.next()) match=mapper.readTree(r.getString(1));
            }
            if(match!=null)return withOpenTargetsGeneId(c,database,match);
            try (PreparedStatement q=statement(c,"SELECT json FROM genes WHERE json_extract(json,'$.symbol')=? LIMIT 2",List.of(id));
                 ResultSet r=q.executeQuery()) {
                if (!r.next()) return null;
                match = mapper.readTree(r.getString(1));
                if(r.next())return null;
            }
            return withOpenTargetsGeneId(c,database,match);
        }catch(SQLException e){throw new IOException("Unable to read indexed entity",e);}
    }

    private JsonNode withOpenTargetsGeneId(Connection connection, Path database, JsonNode gene) throws SQLException {
        if (gene.path("openTargetsGeneIdStatus").asText().equals("ambiguous")) {
            ObjectNode result=gene.deepCopy();result.remove("openTargetsGeneId");return result;
        }
        String id=gene.path("id").asText();
        if(id.matches("ENSG[0-9]+(?:\\.[0-9]+)?")) {
            ObjectNode result=gene.deepCopy();result.put("openTargetsGeneId",id.replaceFirst("\\.[0-9]+$",""));return result;
        }
        if (gene.has("openTargetsGeneId") || gene.has("openTargetsGeneIdStatus")) return gene;
        if (GeneEvidence.snapshot() == null) return gene;
        try {
            JsonNode recovered = recoverOpenTargetsGeneId(connection, database, gene, id);
            return recovered == null ? gene : recovered;
        } catch (IOException | SQLException unavailable) {
            return gene;
        }
    }

    private JsonNode recoverOpenTargetsGeneId(Connection connection, Path database, JsonNode gene, String id)
            throws SQLException, IOException {
        try (var query = connection.createStatement();
             var indexes = query.executeQuery("""
                 SELECT count(*) FROM sqlite_master
                 WHERE type='index' AND name IN ('gene_variants','hits_variant')
                 """)) {
            if (!indexes.next() || indexes.getInt(1) != 2) return null;
        }
        String sql = """
            SELECT r.json FROM reference_records r JOIN resources s ON s.resource_id=r.resource_id
            WHERE json_extract(s.json,'$.category')='gene'
              AND json_extract(r.json,'$.geneId')=?
              AND r.record_key IN (
                SELECT h.record_key FROM variant_genes vg
                CROSS JOIN hits h ON h.variant_key=vg.variant_key AND h.retained=1
                WHERE vg.gene_id=?
              )
            LIMIT 129
            """;
        try (var query = statement(connection, sql, List.of(id, id)); var rows = query.executeQuery()) {
            var records = new ArrayList<ObjectNode>();
            while (rows.next()) {
                if (records.size() == 128) return gene;
                records.add((ObjectNode) mapper.readTree(rows.getString(1)));
            }
            if (records.isEmpty()) return null;
            ObjectNode result = gene.deepCopy();
            try (var session = localRepository != null && localRepository.enabled() ? localRepository.detailSession() : null) {
                for (ObjectNode compact : records) {
                    JsonNode record;
                    if (compact.has("sharedRef")) {
                        if (session == null) return gene;
                        JsonNode ref = compact.path("sharedRef");
                        record = session.detail(ref.path("packageDigest").asText(), ref.path("recordKey").asText());
                    } else {
                        record = hydrateObject(database.toAbsolutePath().getParent(), compact);
                    }
                    String target = GeneEvidence.resolveTarget(record);
                    if (target == null) continue;
                    var mapping = mapper.createObjectNode();
                    if ("ambiguous".equals(target)) mapping.put("openTargetsGeneIdStatus", target);
                    else mapping.put("openTargetsGeneId", target);
                    GeneEvidence.mergeTarget(result, mapping);
                    if (result.has("openTargetsGeneIdStatus")) return result;
                }
            }
            return result.has("openTargetsGeneId") ? result : null;
        }
    }

    private static final String KNOWN_SV_SCOPE = " FROM reference_records r WHERE r.resource_id IN "
            + "(SELECT resource_id FROM resources WHERE json_extract(json,'$.category')='known_sv') "
            + "AND EXISTS (SELECT 1 FROM hits h WHERE h.record_key=r.record_key AND h.retained=1)";
    private static final String KNOWN_SV_COLUMNS = "SELECT r.*,"
            + "(SELECT count(DISTINCT h.variant_key) FROM hits h WHERE h.record_key=r.record_key AND h.retained=1) AS variant_count";

    private Map<String,Object> knownSvPage(Path database,int page,int pageSize) throws IOException {
        int safePage=Math.max(1,page),size=Math.max(1,Math.min(maxPageSize,pageSize));
        try(Connection connection=connect(database)) {
            long total;
            try(var query=connection.prepareStatement("SELECT count(*)"+KNOWN_SV_SCOPE);var rows=query.executeQuery()) {
                rows.next();total=rows.getLong(1);
            }
            ArrayNode items=mapper.createArrayNode();
            try(var query=statement(connection,KNOWN_SV_COLUMNS+KNOWN_SV_SCOPE+" ORDER BY r.record_key LIMIT ? OFFSET ?",List.of(size,(long)(safePage-1)*size));var rows=query.executeQuery()) {
                while(rows.next())items.add(knownSvSummary(rows,mapper.readTree(rows.getString("json"))));
            }
            return Map.of("page",safePage,"pageSize",size,"total",total,"hasNext",(long)safePage*size<total,"items",items);
        }catch(SQLException e){throw new IOException("Unable to read known SVs",e);}
    }

    private ObjectNode knownSvSummary(ResultSet row,JsonNode record) throws SQLException {
        ObjectNode result=mapper.createObjectNode();
        result.put("id",row.getString("record_key"));result.put("recordId",row.getString("record_id"));
        result.put("resourceId",row.getString("resource_id"));result.put("resource",row.getString("resource"));
        result.put("variantCount",row.getLong("variant_count"));
        JsonNode coordinates=record.path("referenceCoordinates");
        result.set("referenceCoordinates",coordinates);result.put("chrom",coordinates.path("chrom").asText(""));
        result.set("start",coordinates.path("start").isMissingNode()?mapper.nullNode():coordinates.path("start"));
        result.set("end",coordinates.path("end").isMissingNode()?mapper.nullNode():coordinates.path("end"));
        result.put("type",record.path("referenceType").asText("Not reported"));
        result.put("clinicalSignificance",record.path("parsedAttributes").path("CLNSIG").asText("Not reported"));
        result.put("reviewStatus",record.path("parsedAttributes").path("CLNREVSTAT").asText("Not reported"));
        result.put("release",record.path("release").asText(""));result.put("assembly",record.path("assembly").asText(""));
        return result;
    }

    private JsonNode knownSv(Path database,String id) throws IOException {
        try(Connection connection=connect(database);var query=statement(connection,KNOWN_SV_COLUMNS+KNOWN_SV_SCOPE
                +" AND (r.record_key=? OR r.record_id=?) ORDER BY CASE WHEN r.record_key=? THEN 0 ELSE 1 END,r.record_key LIMIT 1",List.of(id,id,id));var rows=query.executeQuery()) {
            if(!rows.next())return null;
            ObjectNode record=(ObjectNode)mapper.readTree(rows.getString("json"));
            if(record.has("sharedRef")) {
                if(localRepository==null||!localRepository.enabled())throw new IOException("Original reference version unavailable");
                JsonNode ref=record.path("sharedRef");
                ObjectNode full=localRepository.detail(ref.path("packageDigest").asText(),ref.path("recordKey").asText());
                full.setAll(record);record=full;
            }else if(record.has("objectRef"))record=hydrateObject(database.getParent(),record);
            ObjectNode result=knownSvSummary(rows,record),attributes=mapper.createObjectNode();
            if(record.path("parsedAttributes").isObject())attributes.setAll((ObjectNode)record.path("parsedAttributes"));
            JsonNode fields=record.path("fields");
            if(fields.isObject())fields.fields().forEachRemaining(field->{if(!attributes.has(field.getKey()))attributes.set(field.getKey(),field.getValue());});
            else for(JsonNode field:fields) {
                String name=field.path("field").asText();
                if(!name.isBlank()&&!List.of("attributes","raw").contains(name)&&!attributes.has(name))attributes.set(name,field.path("value"));
            }
            result.set("attributes",attributes);
            for(String[] field:List.of(new String[]{"CLNSIG","clinicalSignificance"},new String[]{"CLNREVSTAT","reviewStatus"}))
                if(attributes.has(field[0]))result.put(field[1],attributes.path(field[0]).asText("Not reported"));
            result.set("externalLinks",record.path("externalLinks").isArray()?record.path("externalLinks"):mapper.createArrayNode());
            ArrayNode variants=result.putArray("variantIds");
            try(var linked=statement(connection,"SELECT v.id FROM variants v WHERE v.variant_key IN (SELECT h.variant_key FROM hits h WHERE h.record_key=? AND h.retained=1) ORDER BY v.ordinal LIMIT ?",List.of(result.path("id").asText(),maxPageSize));var inputs=linked.executeQuery()) {
                while(inputs.next())variants.add(inputs.getString(1));
            }
            result.put("variantsTruncated",result.path("variantCount").asLong()>variants.size());
            return result;
        }catch(SQLException e){throw new IOException("Unable to read known SV evidence",e);}
    }
}
