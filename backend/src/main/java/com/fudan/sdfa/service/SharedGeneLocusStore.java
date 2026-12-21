package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.sqlite.SQLiteConfig;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.util.HexFormat;
import java.util.List;
import java.util.zip.GZIPInputStream;

/** Resource-owned immutable models. Each request reads one bounded model through an indexed key. */
@Service
public class SharedGeneLocusStore {
    @Value("${svlink.gene-locus-root:}") private String root = "";
    private final ObjectMapper mapper;
    public SharedGeneLocusStore(ObjectMapper mapper) { this.mapper = mapper; }
    public void configure(Path path) { root = path.toString(); }

    public JsonNode read(JsonNode reference, String gene, String chrom) throws IOException {
        if (root.isBlank()) throw new IOException("svlink.gene-locus-root is not configured");
        if (!reference.path("schema").asText().equals("svevi-gene-locus/v1")) throw new IOException("Unsupported shared gene model");
        String source = reference.path("sourceSha256").asText(), index = reference.path("indexSha256").asText();
        if (!source.matches("[a-f0-9]{64}") || !index.matches("[a-f0-9]{64}")) throw new IOException("Invalid locus identity");
        Path base = Path.of(root).toRealPath(), folder = base.resolve(source).resolve(index).toRealPath();
        if (!folder.startsWith(base)) throw new IOException("Gene model outside store");
        if (!mapper.readTree(folder.resolve("manifest.json").toFile()).equals(mapper.readTree(reference.toString()))) throw new IOException("Pinned gene model changed");
        Path database = folder.resolve("loci.sqlite").toRealPath();
        if (!database.startsWith(folder) || Files.size(database) != reference.path("indexBytes").asLong()) throw new IOException("Gene model index missing/changed");
        SQLiteConfig config = new SQLiteConfig(); config.setReadOnly(true); config.setCacheSize(-1024); config.setBusyTimeout(1000);
        try (Connection db = DriverManager.getConnection("jdbc:sqlite:" + database, config.toProperties())) {
            try (Statement q = db.createStatement(); ResultSet rows = q.executeQuery("SELECT json FROM metadata")) {
                if (!rows.next()) throw new IOException("Missing gene index identity");
                JsonNode identity = mapper.readTree(rows.getString(1));
                for (String key : List.of("schema", "sourceSha256", "source", "assembly", "release"))
                    if (!java.util.Objects.equals(reference.get(key), identity.get(key))) throw new IOException("Gene index identity mismatch");
            }
            String sql = "SELECT m.model,m.sha256 FROM aliases a JOIN models m ON m.gene_id=a.gene_id AND m.chrom=a.chrom WHERE a.key=?";
            if (chrom != null) sql += " AND m.chrom_key=?";
            try (PreparedStatement q = db.prepareStatement(sql + " LIMIT 2")) {
                q.setQueryTimeout(5); q.setString(1, gene.replaceFirst("\\.\\d+$", ""));
                if (chrom != null) {
                    q.setString(2, contigKey(chrom));
                }
                try (ResultSet rows = q.executeQuery()) {
                    if (!rows.next()) return null;
                    byte[] member = rows.getBytes(1); String expected = rows.getString(2);
                    if (rows.next()) throw new IOException("Ambiguous gene locus; select an SV on the required contig");
                    if (member.length > 16 * 1024 * 1024) throw new IOException("Gene model exceeds size limit");
                    byte[] raw;
                    try (GZIPInputStream decoded = new GZIPInputStream(new ByteArrayInputStream(member))) { raw = decoded.readNBytes(16 * 1024 * 1024 + 1); }
                    if (raw.length > 16 * 1024 * 1024) throw new IOException("Gene model exceeds size limit");
                    try {
                        if (!HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw)).equals(expected)) throw new IOException("Gene model checksum mismatch");
                    } catch (java.security.NoSuchAlgorithmException e) { throw new IOException(e); }
                    return mapper.readTree(new String(raw, StandardCharsets.UTF_8));
                }
            }
        } catch (SQLException e) { throw new IOException("Unable to read shared gene locus", e); }
    }
    static String contigKey(String chrom) {
        String key = chrom.toLowerCase(java.util.Locale.ROOT).replaceFirst("^chr", "");
        return key.equals("mt") ? "m" : key;
    }
}
