package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import org.sqlite.SQLiteConfig;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.HashSet;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.zip.GZIPOutputStream;

/** Bounded, read-only TSV export that never creates a task artifact. */
@Service
public class TaskStreamExportService {
    private static final org.slf4j.Logger log = org.slf4j.LoggerFactory.getLogger(TaskStreamExportService.class);
    private static final Set<String> KINDS = Set.of("variants", "associations", "references");
    private static final Set<String> FILTERS = Set.of("chrom", "svType", "minLength", "maxLength", "minAf", "maxAf",
            "resource", "annotatedOnly", "query", "gene", "geneEvidence", "resourceQuery", "variantKey");
    private static final List<String> VARIANT_COLUMNS = List.of("variantKey", "id", "chrom", "start", "end", "type", "length");
    private static final List<String> ASSOCIATION_COLUMNS = List.of("variantKey", "recordKey", "resource", "recordId", "subEvent", "bp",
            "inputFraction", "referenceFraction", "reciprocalOverlap", "metricStatus", "typeMatch", "retained");
    private static final List<String> REFERENCE_COLUMNS = List.of("variantKey", "recordKey", "resource", "recordId");

    @Value("${svlink.limits.stream-export-concurrency:10}") private int configuredConcurrency = 10;
    @Value("${svlink.limits.stream-export-max-rows:1000000}") private long maxRows = 1_000_000L;
    @Value("${svlink.limits.stream-export-max-uncompressed-bytes:2147483648}") private long maxBytes = 2_147_483_648L;
    @Value("${svlink.limits.stream-export-timeout-sec:900}") private long timeoutSeconds = 900L;

    private volatile Semaphore slots;
    private volatile int slotCount = -1;
    @Autowired private ObjectMapper mapper = new ObjectMapper();
    @Autowired private LocalResourceRepository localRepository;
    @Autowired private SqliteResultReader resultReader;

    public TaskStreamExportService() { }

    public boolean tryAcquire() {
        Semaphore semaphore = slots();
        boolean acquired=semaphore.tryAcquire();
        if(!acquired)log.warn("event=capacity_rejected budget=stream_exports");
        return acquired;
    }

    public void release() {
        slots().release();
    }

    public void validateRequest(String kind, Map<String, String> filters, Set<String> columns) {
        validateRequest(kind, filters, columns, List.of());
    }

    public void validateRequest(String kind, Map<String, String> filters, Set<String> columns,
                                List<AnnotationColumn> annotationColumns) {
        validate(kind, filters, columns);
        query(kind, filters == null ? Map.of() : filters);
        validateBounds(filters == null ? Map.of() : filters, "minLength", "maxLength");
        validateBounds(filters == null ? Map.of() : filters, "minAf", "maxAf");
        validateAnnotationColumns(kind, annotationColumns);
    }

    public void validateRequest(Path database, String kind, Map<String, String> filters, Set<String> columns,
                                List<AnnotationColumn> annotationColumns) throws IOException {
        validateRequest(kind, filters, columns, annotationColumns);
        validateAnnotationColumns(kind, annotationColumns, database);
        // Match the existing file exporter: installed immutable policy governs shared results.
        try (Connection c=connect(database); var tables=c.createStatement(); var found=tables.executeQuery("SELECT 1 FROM sqlite_master WHERE name='resources'")) {
            GeneEvidence.requireAvailable(c, mapper, filters == null ? null : filters.get("geneEvidence"));
            if (found.next()) try (var q=c.createStatement(); var resources=q.executeQuery("SELECT json FROM resources")) {
                while(resources.next()) {
                    JsonNode resource=mapper.readTree(resources.getString(1));
                    if(!resource.hasNonNull("packageDigest")) continue;
                    if(localRepository==null||!localRepository.enabled()) throw new IOException("Installed resource registry required for export");
                    localRepository.requireExportPolicy(resource.path("packageDigest").asText(),annotationColumns.isEmpty()&&!kind.equals("references")?"summary":"detail");
                }
            }
        } catch(SQLException e) { throw new IOException("Unable to validate export policy",e); }
    }

    /** Acquire an export slot, stream a gzip TSV, and release all JDBC resources. */
    public StreamStats stream(Path database, String kind, Map<String, String> filters,
                              Set<String> columns, OutputStream output) throws IOException {
        return stream(database, kind, filters, columns, List.of(), output);
    }

    public StreamStats stream(Path database, String kind, Map<String, String> filters,
                              Set<String> columns, List<AnnotationColumn> annotationColumns,
                              OutputStream output) throws IOException {
        if (!tryAcquire()) {
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,
                    "Stream export capacity is full; retry shortly");
        }
        try {
            return streamAcquired(database, kind, filters, columns, annotationColumns, output);
        } finally {
            release();
        }
    }

    /** Stream after the HTTP layer has acquired a slot, so admission errors remain HTTP 429. */
    public StreamStats streamAcquired(Path database, String kind, Map<String, String> filters,
                                      Set<String> columns, OutputStream output) throws IOException {
        return streamAcquired(database, kind, filters, columns, List.of(), output);
    }

    public StreamStats streamAcquired(Path database, String kind, Map<String, String> filters,
                                      Set<String> columns, List<AnnotationColumn> annotationColumns,
                                      OutputStream output) throws IOException {
        return streamAcquired(database, kind, filters, columns, annotationColumns, ",", output);
    }

    public StreamStats streamAcquired(Path database, String kind, Map<String, String> filters,
                                      Set<String> columns, List<AnnotationColumn> annotationColumns,
                                      String separator, OutputStream output) throws IOException {
        validateRequest(database, kind, filters, columns, annotationColumns);
        validateSeparator(separator);
        if (!Files.isRegularFile(database)) throw new IOException("Indexed task results are unavailable");
        if (kind.equals("references")) {
            List<AnnotationColumn> all = new ArrayList<>();
            SqliteResultReader reader = resultReader == null ? new SqliteResultReader(mapper) : resultReader;
            for (JsonNode resource : reader.exportFields(database, filters.get("resource")))
                for (JsonNode attribute : resource.path("attributes")) all.add(new AnnotationColumn(resource.path("resourceId").asText(), attribute.asText()));
            annotationColumns = all;
        }
        long started = System.nanoTime();
        long rows = 0;
        long bytes = 0;
        String outcome = "FAILED";
        String errorType = "none";
        log.info("event=stream_export_started kind={} baseColumns={} annotationColumns={}", kind, columns == null ? 0 : columns.size(), annotationColumns.size());
        AtomicBoolean interrupted = new AtomicBoolean();
        try (var detailSession = annotationColumns.isEmpty() && !kind.equals("references") || localRepository == null || !localRepository.enabled()
                ? null : localRepository.detailSession(); Connection connection = connect(database)) {
            Query query = query(kind, filters);
            try (PreparedStatement statement = connection.prepareStatement(query.sql(), ResultSet.TYPE_FORWARD_ONLY, ResultSet.CONCUR_READ_ONLY)) {
                int index = 1;
                for (Object parameter : query.parameters()) statement.setObject(index++, parameter);
                statement.setFetchSize(256);
                try (ResultSet result = statement.executeQuery()) {
                    String header = header(kind, columns, annotationColumns, connection);
                    long headerBytes = lineBytes(header);
                    if (headerBytes > maxBytes) throw new StreamBudgetExceededException("Stream export byte budget exceeded");
                    AbortableGzipOutputStream gzip = new AbortableGzipOutputStream(output);
                    boolean complete = false;
                    try {
                        writeLine(gzip, header);
                        bytes = headerBytes;
                        while (result.next()) {
                            if (Thread.currentThread().isInterrupted()) {
                                interrupted.set(true);
                                throw new StreamBudgetExceededException("Stream export interrupted");
                            }
                            if (rows >= maxRows) throw new StreamBudgetExceededException("Stream export row budget exceeded");
                            String line = row(kind, result, columns, annotationColumns, detailSession, database, connection, separator);
                            long lineBytes = lineBytes(line);
                            if (bytes + lineBytes > maxBytes) throw new StreamBudgetExceededException("Stream export byte budget exceeded");
                            writeLine(gzip, line);
                            rows++;
                            bytes += lineBytes;
                            if (System.nanoTime() - started > TimeUnit.SECONDS.toNanos(timeoutSeconds))
                                throw new StreamBudgetExceededException("Stream export time budget exceeded");
                            if ((rows & 127) == 0) gzip.flush();
                        }
                        gzip.finish();
                        output.flush();
                        complete = true;
                    } finally {
                        if (complete) gzip.release(); else gzip.abort();
                    }
                }
            }
            outcome = "COMPLETED";
        } catch (StreamBudgetExceededException e) {
            errorType = e.getClass().getSimpleName();
            throw e;
        } catch (SQLException e) {
            errorType = e.getClass().getSimpleName();
            throw new IOException("Unable to stream indexed results", e);
        } catch (IOException | RuntimeException e) {
            errorType = e.getClass().getSimpleName();
            throw e;
        } finally {
            String event = "event=stream_export_finished kind={} outcome={} rowsWritten={} uncompressedBytes={} elapsedMs={} errorType={}";
            long elapsed = com.fudan.sdfa.util.LogContext.elapsedMs(started);
            if (outcome.equals("COMPLETED")) log.info(event, kind, outcome, rows, bytes, elapsed, errorType);
            else log.warn(event, kind, outcome, rows, bytes, elapsed, errorType);
            if (interrupted.get()) Thread.currentThread().interrupt();
        }
        return new StreamStats(rows, bytes, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
    }

    private Semaphore slots() {
        int count = Math.max(1, configuredConcurrency);
        if (slots == null || slotCount != count) synchronized (this) {
            if (slots == null || slotCount != count) {
                slots = new Semaphore(count, true);
                slotCount = count;
            }
        }
        return slots;
    }

    private Connection connect(Path database) throws SQLException {
        SQLiteConfig config = new SQLiteConfig();
        config.setReadOnly(true);
        config.setBusyTimeout(5_000);
        config.setCacheSize(-4_096);
        Connection connection = java.sql.DriverManager.getConnection("jdbc:sqlite:" + database.toAbsolutePath(), config.toProperties());
        try (var statement = connection.createStatement()) { statement.execute("PRAGMA query_only=ON"); }
        return connection;
    }

    private Query query(String kind, Map<String, String> filters) {
        List<Object> parameters = new ArrayList<>();
        if (kind.equals("variants")) {
            StringBuilder sql = new StringBuilder("SELECT v.variant_key,v.id,v.chrom,v.start,v.end,v.type,v.length FROM variants v WHERE 1=1");
            addVariantFilters(sql, parameters, filters, "v.");
            if (filters.containsKey("resource") || filters.containsKey("resourceQuery") || "true".equalsIgnoreCase(filters.get("annotatedOnly"))) {
                sql.append(" AND EXISTS (SELECT 1 FROM hits h JOIN reference_records r ON r.record_key=h.record_key WHERE h.variant_key=v.variant_key AND h.retained=1");
                if (filters.containsKey("resource")) { sql.append(" AND (lower(r.resource)=lower(?) OR lower(r.resource_id)=lower(?))"); parameters.add(filters.get("resource")); parameters.add(filters.get("resource")); }
                addResourceQuery(sql, parameters, filters.get("resourceQuery"));
                sql.append(')');
            }
            sql.append(" ORDER BY ordinal,variant_key");
            return new Query(sql.toString(), parameters);
        }
        if (kind.equals("references")) {
            StringBuilder sql = new StringBuilder("SELECT v.variant_key,r.record_key,r.resource,r.resource_id,r.record_id,r.json AS record_json FROM variants v JOIN reference_records r ON r.record_key IN (SELECT h.record_key FROM hits h WHERE h.variant_key=v.variant_key AND h.retained=1) WHERE 1=1");
            addVariantFilters(sql, parameters, filters, "v.");
            sql.append(" AND (lower(r.resource_id)=lower(?) OR lower(r.resource)=lower(?))");
            parameters.add(filters.get("resource")); parameters.add(filters.get("resource"));
            sql.append(" ORDER BY v.ordinal,CAST(json_extract(r.json,'$.sourceEccRow') AS INTEGER),r.record_key");
            return new Query(sql.toString(), parameters);
        }
        StringBuilder sql = new StringBuilder("SELECT v.variant_key,h.record_key,r.resource,r.resource_id,r.json AS record_json,r.record_id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,h.metric_status,h.type_match,h.retained FROM hits h JOIN variants v ON v.variant_key=h.variant_key JOIN reference_records r ON r.record_key=h.record_key WHERE 1=1");
        addVariantFilters(sql, parameters, filters, "v.");
        if (filters.containsKey("resource")) { sql.append(" AND (lower(r.resource)=lower(?) OR lower(r.resource_id)=lower(?))"); parameters.add(filters.get("resource")); parameters.add(filters.get("resource")); }
        if (filters.containsKey("query")) { sql.append(" AND (lower(r.record_id) LIKE ? OR lower(r.json) LIKE ?)"); String q = "%" + filters.get("query").toLowerCase() + "%"; parameters.add(q); parameters.add(q); }
        if ("true".equalsIgnoreCase(filters.get("annotatedOnly"))) sql.append(" AND h.retained=1");
        sql.append(" ORDER BY v.ordinal,h.variant_key,h.record_key,h.sub_event,COALESCE(h.bp,-1),COALESCE(h.metric_status,'')");
        return new Query(sql.toString(), parameters);
    }

    private void addVariantFilters(StringBuilder sql, List<Object> parameters, Map<String, String> filters, String prefix) {
        if (filters.containsKey("geneEvidence")) sql.append(" AND ").append(GeneEvidence.predicate(prefix + "variant_key", filters.get("geneEvidence"), parameters));
        if (filters.containsKey("variantKey")) { sql.append(" AND ").append(prefix).append("variant_key=?"); parameters.add(filters.get("variantKey")); }
        if (filters.containsKey("chrom")) { sql.append(" AND lower(").append(prefix).append("chrom)=lower(?)"); parameters.add(filters.get("chrom")); }
        if (filters.containsKey("svType")) { sql.append(" AND lower(").append(prefix).append("type)=lower(?)"); parameters.add(filters.get("svType")); }
        if (filters.containsKey("gene")) {
            sql.append(" AND EXISTS (SELECT 1 FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id WHERE vg.variant_key=").append(prefix).append("variant_key AND (lower(vg.gene_id) LIKE ? ESCAPE '\\' OR lower(coalesce(json_extract(g.json,'$.symbol'),'')) LIKE ? ESCAPE '\\'))");
            parameters.add(like(filters.get("gene"))); parameters.add(like(filters.get("gene")));
        }
        addNumber(sql, parameters, filters, "minLength", prefix + "length>=?");
        addNumber(sql, parameters, filters, "maxLength", prefix + "length<=?");
        addNumber(sql, parameters, filters, "minAf", prefix + "af>=?");
        addNumber(sql, parameters, filters, "maxAf", prefix + "af<=?");
    }

    private String like(String value) { return "%" + value.toLowerCase(java.util.Locale.ROOT).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"; }

    private void addResourceQuery(StringBuilder sql, List<Object> parameters, String value) {
        if (value == null) return;
        sql.append(" AND (lower(r.record_id) LIKE ? ESCAPE '\\' OR lower(r.json) LIKE ? ESCAPE '\\')");
        parameters.add(like(value)); parameters.add(like(value));
    }

    private void addNumber(StringBuilder sql, List<Object> parameters, Map<String, String> filters, String key, String clause) {
        if (!filters.containsKey(key)) return;
        try {
            double value = Double.parseDouble(filters.get(key));
            if (!Double.isFinite(value)) throw new NumberFormatException("non-finite number");
            if ((key.equals("minAf") || key.equals("maxAf")) && (value < 0 || value > 1))
                throw new IllegalArgumentException("Invalid stream filter: " + key);
            if ((key.equals("minLength") || key.equals("maxLength")) && value < 0)
                throw new IllegalArgumentException("Invalid stream filter: " + key);
            parameters.add(value);
        }
        catch (NumberFormatException e) { throw new IllegalArgumentException("Invalid stream filter: " + key, e); }
        sql.append(" AND ").append(clause);
    }

    private void validateBounds(Map<String, String> filters, String minimum, String maximum) {
        if (!filters.containsKey(minimum) || !filters.containsKey(maximum)) return;
        double lower = Double.parseDouble(filters.get(minimum));
        double upper = Double.parseDouble(filters.get(maximum));
        if (lower > upper) throw new IllegalArgumentException("Stream filter bounds are reversed");
    }

    private String header(String kind, Set<String> columns, List<AnnotationColumn> annotationColumns,
                          Connection connection) throws SQLException {
        List<String> selected = new ArrayList<>(selected(kind, columns));
        for (AnnotationColumn column : annotationColumns)
            selected.add(annotationLabel(connection, column) + "@" + column.attribute());
        return String.join("\t", selected);
    }

    private String row(String kind, ResultSet result, Set<String> columns,
                       List<AnnotationColumn> annotationColumns, LocalResourceRepository.DetailSession session,
                       Path database, Connection connection, String separator) throws SQLException, IOException {
        List<String> selected = selected(kind, columns);
        List<String> values = new ArrayList<>();
        ObjectNode reference = kind.equals("references") ? hydrate(result.getString("record_json"), session, database) : null;
        for (String column : selected) {
            Object value;
            if (kind.equals("variants") && column.equals("genes")) {
                List<String> genes = new ArrayList<>();
                try (PreparedStatement q = connection.prepareStatement("SELECT DISTINCT coalesce(json_extract(g.json,'$.symbol'),vg.gene_id) AS symbol FROM variant_genes vg LEFT JOIN genes g ON g.gene_id=vg.gene_id WHERE vg.variant_key=? ORDER BY symbol")) {
                    q.setString(1, result.getString("variant_key"));
                    try (ResultSet r = q.executeQuery()) { while (r.next()) genes.add(listValue(r.getString(1), separator)); }
                }
                value = String.join(separator, genes);
            } else value = result.getObject(columnName(kind, column));
            values.add(kind.equals("variants") && column.equals("genes") ? spreadsheetCell(String.valueOf(value)) : escape(value));
        }
        if (kind.equals("variants")) {
            Map<AnnotationColumn,List<String>> projected = new java.util.LinkedHashMap<>();
            for (AnnotationColumn column : annotationColumns) projected.put(column, new ArrayList<>());
            // One source identity per SV, ordered by source row; repeated attribute values remain distinct.
            long projectedCharacters=0, deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(timeoutSeconds);
            for (String resource : annotationColumns.stream().map(AnnotationColumn::resourceId).distinct().toList()) {
                // Start with this SV's indexed hits; do not scan millions of records in a resource.
                try (PreparedStatement q = connection.prepareStatement("SELECT r.json,r.record_id FROM (SELECT DISTINCT record_key FROM hits WHERE variant_key=? AND retained=1) h CROSS JOIN reference_records r ON r.record_key=h.record_key WHERE r.resource_id=? ORDER BY CAST(json_extract(r.json,'$.sourceEccRow') AS INTEGER),r.record_key")) {
                    q.setString(1, result.getString("variant_key")); q.setString(2, resource);
                    try (ResultSet r = q.executeQuery()) { while (r.next()) {
                        if(Thread.currentThread().isInterrupted() || System.nanoTime()>deadline) throw new StreamBudgetExceededException("Stream export interrupted or timed out");
                        ObjectNode full = hydrate(r.getString(1), session, database);
                        for (AnnotationColumn column : annotationColumns) if (column.resourceId().equals(resource)) {
                            Object value = column.attribute().equals("ID") ? r.getString(2) : attribute(full, column.attribute());
                            String text=listValue(value == null ? "." : String.valueOf(value), separator);
                            projectedCharacters+=text.length()+separator.length();
                            if(projectedCharacters>Math.min(maxBytes/4,16_777_216L)) throw new StreamBudgetExceededException("One exported SV exceeds the bounded row budget; export its resource records separately");
                            projected.get(column).add(text);
                        }
                    } }
                }
            }
            for (AnnotationColumn column : annotationColumns) values.add(projected.get(column).isEmpty() ? "." : spreadsheetCell(String.join(separator, projected.get(column))));
        }
        if (!kind.equals("variants")) {
            ObjectNode record = reference;
            for (AnnotationColumn column : annotationColumns) {
                if (!column.resourceId().equals(result.getString("resource_id"))) { values.add(""); continue; }
                if (record == null) record = hydrate(result.getString("record_json"), session, database);
                values.add(escape(attribute(record, column.attribute())));
            }
        }
        return String.join("\t", values);
    }

    private ObjectNode hydrate(String json, LocalResourceRepository.DetailSession session, Path database) throws IOException {
        ObjectNode record = (ObjectNode) mapper.readTree(json);
        if (record.has("sharedRef")) {
            if (session == null) throw new IOException("Shared reference details are unavailable");
            JsonNode ref = record.path("sharedRef");
            record = session.detail(ref.path("packageDigest").asText(), ref.path("recordKey").asText());
        }
        if (record.has("objectRef")) {
            if (resultReader == null) throw new IOException("Legacy reference detail reader is unavailable");
            record = resultReader.hydrateForExport(database.getParent(), record);
        }
        record.remove(List.of("objectRef", "sharedRef", "detailAsset"));
        return ReferenceAttributes.present(record);
    }

    public void validateSeparator(String separator) {
        if (separator == null || separator.isEmpty() || separator.codePointCount(0,separator.length()) > 8 || separator.chars().anyMatch(c -> c < 32 || c == 127 || c == '\\'))
            throw new IllegalArgumentException("Invalid matched record separator");
    }

    private String listValue(String value, String separator) {
        StringBuilder escaped = new StringBuilder();
        for (int i=0; i<value.length(); i++) {
            char c=value.charAt(i);
            if (c=='\t') escaped.append("\\t");
            else if (c=='\r') escaped.append("\\r");
            else if (c=='\n') escaped.append("\\n");
            else { if (c=='\\' || separator.indexOf(c)>=0) escaped.append('\\'); escaped.append(c); }
        }
        return escaped.toString();
    }

    private void validateAnnotationColumns(String kind, List<AnnotationColumn> columns) {
        if (columns == null || columns.isEmpty()) return;
        if (kind.equals("references")) throw new IllegalArgumentException("Reference record export always includes all attributes");
        if (columns.size() > 10000) throw new IllegalArgumentException("Annotation attributes are limited to 10000 columns");
        Set<String> seen = new HashSet<>();
        for (AnnotationColumn column : columns) {
            if (column == null || !safeIdentity(column.resourceId()) || !safeIdentity(column.attribute())
                    || !seen.add(column.resourceId() + "\t" + column.attribute()))
                throw new IllegalArgumentException("Invalid or duplicate annotation column");
        }
    }

    private boolean safeIdentity(String value) {
        return value != null && !value.isBlank() && value.length() <= 256 && value.chars().noneMatch(c -> c < 32 || c == 127);
    }

    private void validateAnnotationColumns(String kind, List<AnnotationColumn> columns, Connection connection, Path database) throws SQLException, IOException {
        validateAnnotationColumns(kind, columns);
        if (columns == null || columns.isEmpty()) return;
        for (AnnotationColumn column : columns) {
            try (PreparedStatement query = connection.prepareStatement("SELECT json FROM resources WHERE resource_id=?")) {
                query.setString(1, column.resourceId());
                try (ResultSet rows = query.executeQuery()) {
                    if (!rows.next()) throw new IllegalArgumentException("Unknown annotation resource: " + column.resourceId());
                    JsonNode resource = mapper.readTree(rows.getString(1));
                    JsonNode attributes = resource.path("exportAttributes");
                    if (ReferenceAttributes.INTERNAL.contains(column.attribute()))
                        throw new IllegalArgumentException("Internal annotation attribute: " + column.resourceId() + "/" + column.attribute());
                    boolean known = Set.of("ID", "CHROM", "START", "END", "SVTYPE").contains(column.attribute());
                    if (attributes.isArray()) for (JsonNode item : attributes) known |= column.attribute().equals(item.asText());
                    String identity = (column.resourceId() + " " + resource.path("label").asText()).toLowerCase(java.util.Locale.ROOT);
                    boolean legacyDups = attributes.isArray() && (attributes.isEmpty() || java.util.stream.StreamSupport.stream(attributes.spliterator(), false)
                            .anyMatch(item -> item.asText().equals("originalRecord") || item.asText().equals("sourceColumns")))
                            && (identity.contains("segdup") || identity.contains("genomicsuperdups"));
                    if ((!attributes.isArray() || legacyDups) && !known) {
                        try (PreparedStatement sample = connection.prepareStatement("SELECT json FROM reference_records WHERE resource_id=? LIMIT 16")) {
                            sample.setString(1, column.resourceId());
                            try (ResultSet records = sample.executeQuery()) {
                                while (!known && records.next()) {
                                    ObjectNode record = (ObjectNode) mapper.readTree(records.getString(1));
                                    if (record.has("sharedRef")) {
                                        if (localRepository == null || !localRepository.enabled())
                                            throw new IOException("Original reference version unavailable");
                                        JsonNode ref = record.path("sharedRef");
                                        record = localRepository.detail(ref.path("packageDigest").asText(), ref.path("recordKey").asText());
                                    } else if (record.has("objectRef")) {
                                        if (resultReader == null) throw new IOException("Legacy reference detail reader is unavailable");
                                        record = resultReader.hydrateForExport(database.getParent(), record);
                                    }
                                    known |= attributeExists(ReferenceAttributes.present(record), column.attribute());
                                }
                            }
                        }
                    }
                    if (!known) throw new IllegalArgumentException("Unknown annotation attribute: " + column.resourceId() + "/" + column.attribute());
                }
            }
        }
    }

    private void validateAnnotationColumns(String kind, List<AnnotationColumn> columns, Path database) throws IOException {
        if (columns == null || columns.isEmpty()) { validateAnnotationColumns(kind, columns); return; }
        try (Connection connection = connect(database)) { validateAnnotationColumns(kind, columns, connection, database); }
        catch (SQLException e) { throw new IOException("Unable to validate annotation columns", e); }
    }

    private boolean attributeExists(JsonNode record, String name) {
        return record.path("parsedAttributes").has(name) || record.path("fields").has(name)
                || record.path("fields").isArray() && java.util.stream.StreamSupport.stream(record.path("fields").spliterator(), false).anyMatch(field -> name.equals(field.path("field").asText()));
    }

    private Object attribute(ObjectNode record, String name) {
        JsonNode value = record.path("parsedAttributes").get(name);
        if (value == null) value = record.path("fields").get(name);
        if (value == null && record.path("fields").isArray()) for (JsonNode field : record.path("fields"))
            if (name.equals(field.path("field").asText())) { value = field.get("value"); break; }
        if (value == null || value.isNull()) value = switch (name) {
            case "ID" -> record.get("recordId");
            case "CHROM" -> record.path("referenceCoordinates").get("chrom");
            case "START" -> record.path("referenceCoordinates").get("start");
            case "END" -> record.path("referenceCoordinates").get("end");
            case "SVTYPE" -> record.get("referenceType");
            default -> null;
        };
        return value == null || value.isNull() ? null : value.isValueNode() ? value.asText() : value.toString();
    }

    private String annotationLabel(Connection connection, AnnotationColumn column) throws SQLException {
        try (PreparedStatement query = connection.prepareStatement("SELECT json FROM resources WHERE resource_id=?")) {
            query.setString(1, column.resourceId());
            try (ResultSet rows = query.executeQuery()) {
                if (!rows.next()) return column.resourceId();
                JsonNode resource = mapper.readTree(rows.getString(1));
                return resource.path("label").asText(resource.path("name").asText(column.resourceId()));
            } catch (IOException e) { return column.resourceId(); }
        }
    }

    private String columnName(String kind, String column) {
        return switch (column) {
            case "variantKey" -> "variant_key";
            case "recordKey" -> "record_key";
            case "recordId" -> "record_id";
            case "subEvent" -> "sub_event";
            case "inputFraction" -> "input_fraction";
            case "referenceFraction" -> "reference_fraction";
            case "reciprocalOverlap" -> "reciprocal_overlap";
            case "metricStatus" -> "metric_status";
            case "typeMatch" -> "type_match";
            default -> kind.equals("variants") && column.equals("id") ? "id" : column;
        };
    }

    private List<String> selected(String kind, Set<String> columns) {
        List<String> defaults = kind.equals("variants") ? VARIANT_COLUMNS : kind.equals("references") ? REFERENCE_COLUMNS : ASSOCIATION_COLUMNS;
        if (columns == null || columns.isEmpty()) return defaults;
        return new ArrayList<>(columns);
    }

    private void validate(String kind, Map<String, String> filters, Set<String> columns) {
        if (!KINDS.contains(kind)) throw new IllegalArgumentException("Unsupported stream export kind: " + kind);
        if (filters != null) for (String key : filters.keySet()) if (!FILTERS.contains(key)) throw new IllegalArgumentException("Unsupported stream filter: " + key);
        if (filters != null && filters.containsKey("query") && !kind.equals("associations"))
            throw new IllegalArgumentException("query is supported only for association exports; use variantKey or resourceQuery for variant exports");
        if (filters != null && filters.containsKey("resourceQuery") && !kind.equals("variants"))
            throw new IllegalArgumentException("resourceQuery is supported only for variant exports");
        List<String> selected = selected(kind, columns);
        List<String> allowed = kind.equals("variants") ? new ArrayList<>(VARIANT_COLUMNS) : kind.equals("references") ? REFERENCE_COLUMNS : ASSOCIATION_COLUMNS;
        if (kind.equals("variants")) allowed.add("genes");
        if (kind.equals("references") && (filters == null || !safeIdentity(filters.get("resource")) || !safeIdentity(filters.get("variantKey")) || columns != null && !columns.isEmpty())) throw new IllegalArgumentException("Resource record export requires one SV and resource, and all columns");
        if (selected.isEmpty() || selected.size() > 100 || columns != null && !allowed.containsAll(columns)) throw new IllegalArgumentException("Unsupported stream export column");
    }

    public record AnnotationColumn(String resourceId, String attribute) { }

    private long lineBytes(String line) {
        return line.getBytes(StandardCharsets.UTF_8).length + 1L;
    }

    private void writeLine(OutputStream output, String line) throws IOException {
        String value = line + "\n";
        output.write(value.getBytes(StandardCharsets.UTF_8));
    }

    private static final class AbortableGzipOutputStream extends GZIPOutputStream {
        private boolean ended;

        private AbortableGzipOutputStream(OutputStream output) throws IOException {
            super(output, 32 * 1024, true);
        }

        private void abort() {
            if (!ended) { def.end(); ended = true; }
        }

        private void release() {
            if (!ended) { def.end(); ended = true; }
        }
    }

    private String escape(Object value) {
        if (value == null) return "";
        return spreadsheetCell(String.valueOf(value).replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n"));
    }

    private String spreadsheetCell(String value) {
        return value.startsWith("=") || value.startsWith("+") || value.startsWith("@") ? "'"+value : value;
    }

    public record StreamStats(long rows, long uncompressedBytes, long elapsedMillis) { }
    private record Query(String sql, List<Object> parameters) { }
    public static final class StreamBudgetExceededException extends IOException {
        public StreamBudgetExceededException(String message) { super(message); }
    }
}
