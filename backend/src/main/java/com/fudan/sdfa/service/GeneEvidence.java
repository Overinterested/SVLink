package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

final class GeneEvidence {
    static final String PROTEIN_CODING = "protein_coding";
    static final String OPEN_TARGETS = "open_targets_disease";
    static final String AVAILABILITY = "geneEvidenceAvailable";
    static final String SNAPSHOT = "openTargetsEvidence";
    private static final Pattern ENSEMBL = Pattern.compile("(ENSG[0-9]+)(?:\\.[0-9]+)?");
    private static final Pattern HGNC = Pattern.compile("(?:^|;)\\s*db_xref(?:\\s+\"|=)(?:HGNC:)+(\\d+)(?=\"|[,;\\s]|$)");
    private static final Pattern HGNC_ID = Pattern.compile("(?:HGNC:)+([0-9]+)");
    private record Index(JsonNode snapshot, Set<String> ensembl, Map<String,String> hgncToEnsembl) {}
    private static final Index INDEX = loadIndex();

    private GeneEvidence() {}

    private static Index loadIndex() {
        try (var stream = GeneEvidence.class.getResourceAsStream("/open-targets-genes.json")) {
            if (stream == null) return null;
            JsonNode data = new ObjectMapper().readTree(stream);
            if (data.path("snapshot").path("release").asText().isBlank()
                    || !data.path("snapshot").path("policy").asText().equals("germline-eva-pathogenic-reviewed-or-panelapp-green-v1")) {
                throw new IOException("Invalid Open Targets snapshot metadata");
            }
            Set<String> ensembl = readIds(data.path("ensembl"), "ENSG[0-9]+");
            Set<String> hgnc = readIds(data.path("hgnc"), "[0-9]+");
            Map<String,String> aliases = new HashMap<>();
            for (String id : hgnc) {
                String target = data.path("hgncToEnsembl").path(id).asText();
                if (!ensembl.contains(target)) throw new IOException("Invalid Open Targets HGNC mapping");
                aliases.put(id, target);
            }
            return new Index(data.get("snapshot"), ensembl, Map.copyOf(aliases));
        } catch (IOException e) {
            throw new IllegalStateException("Cannot load Open Targets gene index", e);
        }
    }

    private static Set<String> readIds(JsonNode ids, String regex) throws IOException {
        Set<String> result = new HashSet<>();
        Pattern pattern = Pattern.compile(regex);
        if (!ids.isArray() || ids.isEmpty()) throw new IOException("Missing Open Targets identifiers");
        for (JsonNode id : ids) {
            if (!id.isTextual() || !pattern.matcher(id.asText()).matches() || !result.add(id.asText())) {
                throw new IOException("Invalid or repeated Open Targets identifier");
            }
        }
        return Set.copyOf(result);
    }

    static JsonNode snapshot() {
        return INDEX == null ? null : INDEX.snapshot.deepCopy();
    }

    static List<String> sources(JsonNode resource) {
        if (!resource.path("category").asText().equals("gene")) return List.of();
        return INDEX == null ? List.of(PROTEIN_CODING) : List.of(PROTEIN_CODING, OPEN_TARGETS);
    }

    static boolean matches(String evidence, JsonNode record) {
        return switch (evidence) {
            case PROTEIN_CODING -> matchesAttribute(record, "gene_type", PROTEIN_CODING)
                    || matchesAttribute(record, "gene_biotype", PROTEIN_CODING);
            case OPEN_TARGETS -> openTargetsId(record) != null;
            default -> false;
        };
    }

    static String openTargetsId(JsonNode record) {
        String candidate = resolveTarget(record);
        return "ambiguous".equals(candidate) ? null : candidate;
    }

    static String resolveTarget(JsonNode record) {
        if (INDEX == null) return null;
        JsonNode attrs = record.path("parsedAttributes");
        Set<String> ensembl = new HashSet<>();
        for (JsonNode value : List.of(record.path("geneId"), attrs.path("gene_id"))) {
            var id = ENSEMBL.matcher(value.asText());
            if (id.matches()) ensembl.add(id.group(1));
        }
        Set<String> hgnc = new HashSet<>();
        var explicit = HGNC_ID.matcher(attrs.path("hgnc_id").asText().strip());
        if (explicit.matches()) hgnc.add(explicit.group(1));
        for (String value : attrs.path("db_xref").asText().split(",")) {
            var xref = HGNC_ID.matcher(value.strip());
            if (xref.matches()) hgnc.add(xref.group(1));
        }
        var xrefs = HGNC.matcher(record.path("rawAttributes").asText());
        while (xrefs.find()) hgnc.add(xrefs.group(1));
        if (hgnc.size() > 1 || ensembl.size() > 1) return "ambiguous";
        String mapped = hgnc.isEmpty() ? null : INDEX.hgncToEnsembl.get(hgnc.iterator().next());
        if (!ensembl.isEmpty()) {
            String id = ensembl.iterator().next();
            if (mapped != null && !id.equals(mapped)) return "ambiguous";
            return INDEX.ensembl.contains(id) ? id : null;
        }
        return mapped;
    }

    static void mergeTarget(com.fasterxml.jackson.databind.node.ObjectNode gene, JsonNode record) {
        if (gene.path("openTargetsGeneIdStatus").asText().equals("ambiguous")) return;
        String candidate = record.path("openTargetsGeneId").asText();
        boolean ambiguous = record.path("openTargetsGeneIdStatus").asText().equals("ambiguous");
        if (candidate.isEmpty() && !ambiguous) return;
        String previous = gene.path("openTargetsGeneId").asText();
        if (ambiguous || !previous.isEmpty() && !previous.equals(candidate)) {
            gene.remove("openTargetsGeneId");
            gene.put("openTargetsGeneIdStatus", "ambiguous");
        } else {
            gene.put("openTargetsGeneId", candidate);
        }
    }

    private static boolean matchesAttribute(JsonNode record, String field, String value) {
        if (record.path("parsedAttributes").path(field).asText().strip().equals(value)) return true;
        JsonNode fields = record.path("fields");
        if (fields.isObject()) return fields.path(field).asText().strip().equals(value);
        for (JsonNode item : fields) {
            if (item.path("field").asText().equals(field) && item.path("value").asText().strip().equals(value)) return true;
        }
        return false;
    }

    static String predicate(String variantKey, String evidence, List<Object> parameters) {
        if (!PROTEIN_CODING.equals(evidence) && !OPEN_TARGETS.equals(evidence)) {
            throw new IllegalArgumentException("Unsupported gene evidence filter");
        }
        parameters.add(evidence);
        return "EXISTS (SELECT 1 FROM variant_gene_evidence ge WHERE ge.variant_key=" + variantKey + " AND ge.evidence=?)";
    }

    static void requireAvailable(Connection db, ObjectMapper mapper, String evidence) throws SQLException, IOException {
        if (evidence == null) return;
        try (var query = db.createStatement(); var rows = query.executeQuery("SELECT json FROM metadata WHERE key='overview'")) {
            if (rows.next()) {
                for (JsonNode value : mapper.readTree(rows.getString(1)).path(AVAILABILITY)) {
                    if (value.asText().equals(evidence)) return;
                }
            }
        }
        throw new IllegalArgumentException("Gene evidence is unavailable for this task");
    }
}
