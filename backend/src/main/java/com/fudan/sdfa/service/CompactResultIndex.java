package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.sql.*;
import java.util.*;
import static com.fudan.sdfa.service.TaskResultWriter.*;

/** Integer physical storage with lossless logical views; applied only to unpublished shared indexes. */
final class CompactResultIndex {
    static final String SCHEMA="svevi-integer-relations/v2";
    final ObjectMapper mapper;
    CompactResultIndex(ObjectMapper mapper){this.mapper=mapper;}
    void compact(Connection db) throws SQLException,IOException {
        db.commit();
        execute(db,"CREATE TABLE _variant_keys(id INTEGER PRIMARY KEY,variant_key TEXT UNIQUE NOT NULL)","INSERT INTO _variant_keys SELECT rowid,variant_key FROM variants",
            "CREATE TABLE _resource_slots(id INTEGER PRIMARY KEY,resource_id TEXT UNIQUE NOT NULL,resource TEXT,defaults TEXT,digest TEXT)",
            "CREATE TABLE _record_payloads(id INTEGER PRIMARY KEY,sha256 TEXT UNIQUE NOT NULL,json TEXT NOT NULL)",
            "CREATE TABLE _reference_records(id INTEGER PRIMARY KEY,record_key TEXT UNIQUE NOT NULL,resource_slot INTEGER NOT NULL,record_id TEXT,payload_id INTEGER NOT NULL)");
        // Bounded cache; reference payloads are shared through SQLite, never accumulated per task in memory.
        LinkedHashMap<String,Long> payloads=new LinkedHashMap<>(8192,.75f,true);
        try(var resources=db.createStatement();var rs=resources.executeQuery("SELECT resource_id,json FROM resources ORDER BY resource_id")){
            int slot=0;
            while(rs.next()){
                checkInterrupted();slot++;String rid=rs.getString(1);JsonNode resource=mapper.readTree(rs.getString(2)),first=null;String label=resource.path("label").asText(rid);
                try(var s=db.prepareStatement("SELECT resource,json FROM reference_records WHERE resource_id=? LIMIT 1")){s.setString(1,rid);try(var r=s.executeQuery()){if(r.next()){label=r.getString(1);first=mapper.readTree(r.getString(2));}}}
                ObjectNode defaults=mapper.createObjectNode().put("resourceId",rid).put("resource",label);
                if(first!=null)for(String key:List.of("release","assembly","resourceLabel"))if(first.hasNonNull(key)){
                    try(var s=db.prepareStatement("SELECT 1 FROM reference_records WHERE resource_id=? AND (json_type(json,?) IS NULL OR json_extract(json,?) IS NOT ?) LIMIT 1")){
                        bind(s,rid,"$."+key,"$."+key,mapper.convertValue(first.get(key),Object.class));try(var r=s.executeQuery()){if(!r.next())defaults.set(key,first.get(key));}
                    }
                }
                String digest=first!=null&&first.hasNonNull("sharedRef")?first.path("sharedRef").path("packageDigest").asText():resource.hasNonNull("packageDigest")?resource.path("packageDigest").asText():null;
                update(db,"INSERT INTO _resource_slots VALUES(?,?,?,?,?)",slot,rid,label,mapper.writeValueAsString(defaults),digest);
                try(var s=db.prepareStatement("SELECT rowid,record_key,record_id,json FROM reference_records WHERE resource_id=?");var insert=db.prepareStatement("INSERT INTO _reference_records VALUES(?,?,?,?,?)");var find=db.prepareStatement("SELECT id,json FROM _record_payloads WHERE sha256=?")){
                    s.setString(1,rid);int batch=0;try(var rows=s.executeQuery()){
                        while(rows.next()){
                            checkInterrupted();ObjectNode meta=(ObjectNode)mapper.readTree(rows.getString(4));
                            for(var it=defaults.fields();it.hasNext();){var entry=it.next();if(!entry.getValue().equals(meta.remove(entry.getKey())))throw new IOException("Inconsistent reference metadata");}
                            String key=rows.getString(2),recordId=rows.getString(3);
                            if(!key.equals(meta.path("recordKey").asText())||!recordId.equals(meta.path("recordId").asText()))throw new IOException("Inconsistent reference identity");meta.remove(List.of("recordKey","recordId"));
                            if(digest!=null){ObjectNode expected=mapper.createObjectNode().put("packageDigest",digest).put("recordKey",key);if(!expected.equals(meta.remove("sharedRef")))throw new IOException("Inconsistent shared version");}
                            String text=mapper.writeValueAsString(meta),hash=ReferenceObjectWriter.hash(text.getBytes(java.nio.charset.StandardCharsets.UTF_8));Long id=payloads.get(hash);
                            if(id==null){find.setString(1,hash);try(var r=find.executeQuery()){if(r.next()){id=r.getLong(1);if(!text.equals(r.getString(2)))throw new IOException("Payload digest collision");}}
                                if(id==null){update(db,"INSERT INTO _record_payloads(sha256,json) VALUES(?,?)",hash,text);id=count(db,"SELECT last_insert_rowid()");}
                                payloads.put(hash,id);if(payloads.size()>8192)payloads.remove(payloads.keySet().iterator().next());
                            }
                            bind(insert,rows.getLong(1),key,slot,recordId,id);insert.addBatch();if(++batch%1000==0)insert.executeBatch();
                        }
                    }insert.executeBatch();
                }
            }
        }
        execute(db,"CREATE TABLE _hit_codes(id INTEGER PRIMARY KEY,metric_status TEXT,filter_reasons TEXT)",
            "INSERT INTO _hit_codes(metric_status,filter_reasons) SELECT DISTINCT metric_status,filter_reasons FROM hits",
            "CREATE TABLE _hits(variant_id INTEGER NOT NULL,record_id INTEGER NOT NULL,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,code_id INTEGER NOT NULL,type_match INTEGER,retained INTEGER)",
            "INSERT INTO _hits SELECT v.id,r.id,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,c.id,h.type_match,h.retained FROM hits h JOIN _variant_keys v ON v.variant_key=h.variant_key JOIN _reference_records r ON r.record_key=h.record_key JOIN _hit_codes c ON c.metric_status IS h.metric_status AND c.filter_reasons IS h.filter_reasons ORDER BY h.rowid");
        if(count(db,"SELECT count(*) FROM hits")!=count(db,"SELECT count(*) FROM _hits"))throw new IOException("Compact relation count mismatch");
        execute(db,"DROP TABLE hits","DROP TABLE reference_records","CREATE INDEX hits_variant ON _hits(variant_id,retained)","CREATE INDEX hits_record ON _hits(record_id,retained)","CREATE INDEX records_resource ON _reference_records(resource_slot,record_id)",
            "CREATE VIEW reference_records AS SELECT r.record_key,s.resource_id,s.resource,r.record_id, CASE WHEN s.digest IS NULL THEN json_set(json_patch(p.json,s.defaults),'$.recordKey',r.record_key,'$.recordId',r.record_id) ELSE json_set(json_patch(p.json,s.defaults),'$.recordKey',r.record_key,'$.recordId',r.record_id,'$.sharedRef',json_object('packageDigest',s.digest,'recordKey',r.record_key)) END AS json FROM _reference_records r JOIN _resource_slots s ON s.id=r.resource_slot JOIN _record_payloads p ON p.id=r.payload_id",
            "CREATE VIEW hits AS SELECT v.variant_key,r.record_key,h.sub_event,h.bp,h.input_fraction,h.reference_fraction,h.reciprocal_overlap,c.metric_status,h.type_match,h.retained,c.filter_reasons FROM _hits h JOIN _variant_keys v ON v.id=h.variant_id JOIN _reference_records r ON r.id=h.record_id JOIN _hit_codes c ON c.id=h.code_id");
        update(db,"INSERT OR REPLACE INTO metadata VALUES(?,?)","indexSchema",mapper.writeValueAsString(SCHEMA));integrity(db);db.commit();
    }
}
