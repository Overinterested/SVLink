package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.sqlite.SQLiteConfig;
import java.nio.file.*;
import java.io.*;
import java.sql.*;
import java.util.*;
import java.security.*;
import java.nio.*;
import java.nio.channels.*;
import java.util.zip.GZIPInputStream;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

/** Reads trusted, immutable registry packages; clients provide logical identities only. */
@Service
public class LocalResourceRepository {
 @Value("${sdfa.local-repository:}") private String configuredRoot;
 @Value("${sdfa.public-resource-packages:}") private String publicPackages="";
 private final ObjectMapper mapper;
 private final java.util.concurrent.Semaphore details;
 private static final Set<String> liveReadOwners=java.util.concurrent.ConcurrentHashMap.newKeySet();
 @org.springframework.beans.factory.annotation.Autowired
 public LocalResourceRepository(ObjectMapper mapper, SvlinkLimitsProperties limits){this.mapper=mapper;this.details=new java.util.concurrent.Semaphore(Math.max(1, limits.getMaxReferenceDetailReads()), true);}
 public LocalResourceRepository(ObjectMapper mapper){this(mapper,new SvlinkLimitsProperties());}
 public boolean enabled(){return configuredRoot!=null&&!configuredRoot.isBlank();}
 public void configure(Path repository,List<String> allowed){configuredRoot=repository.toString();publicPackages=String.join(",",allowed);}
 public void pin(String owner,List<String> digests) throws IOException {
  SQLiteConfig writeConfig=new SQLiteConfig();writeConfig.setTransactionMode(SQLiteConfig.TransactionMode.IMMEDIATE);writeConfig.setBusyTimeout(30000);writeConfig.enforceForeignKeys(true);
  try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+root().resolve("registry.sqlite"),writeConfig.toProperties())) {
   try(Statement pragmas=db.createStatement()){pragmas.execute("PRAGMA foreign_keys=ON");pragmas.execute("PRAGMA busy_timeout=30000");}
   db.setAutoCommit(false);
   try(PreparedStatement q=db.prepareStatement("INSERT OR IGNORE INTO pins(owner,digest) SELECT ?,digest FROM packages WHERE digest=? AND digest NOT IN(SELECT digest FROM deletions)");
       PreparedStatement check=db.prepareStatement("SELECT 1 FROM packages WHERE digest=? AND digest NOT IN(SELECT digest FROM deletions)")) {
    for(String digest:digests){if(!digest.matches("[a-f0-9]{64}"))throw new IOException("Invalid package identity");
     check.setString(1,digest);try(ResultSet rows=check.executeQuery()){if(!rows.next())throw new IOException("Reference version unavailable for pin");}
     q.setString(1,owner);q.setString(2,digest);q.executeUpdate();
    }
    db.commit();
   }catch(Exception e){db.rollback();throw e;}
  }catch(SQLException e){throw new IOException("Unable to pin local resources",e);}
 }
 public Set<String> pins(String owner)throws IOException {Set<String> result=new HashSet<>();try(Connection db=database();PreparedStatement q=db.prepareStatement("SELECT digest FROM pins WHERE owner=?")){q.setString(1,owner);try(ResultSet rows=q.executeQuery()){while(rows.next())result.add(rows.getString(1));}}catch(SQLException e){throw new IOException("Unable to read task pins",e);}return result;}
 public void release(String owner,Collection<String> digests)throws IOException {try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+root().resolve("registry.sqlite"));PreparedStatement q=db.prepareStatement("DELETE FROM pins WHERE owner=? AND digest=?")){for(String digest:digests){q.setString(1,owner);q.setString(2,digest);q.addBatch();}q.executeBatch();}catch(SQLException e){throw new IOException("Unable to release new task pins",e);}}
 public void release(String owner) throws IOException {try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+root().resolve("registry.sqlite"));PreparedStatement q=db.prepareStatement("DELETE FROM pins WHERE owner=?")){q.setString(1,owner);q.executeUpdate();}catch(SQLException e){throw new IOException("Unable to release local resources",e);}}
 public Path root(){if(!enabled())throw new IllegalArgumentException("Local resource repository is not configured");return Path.of(configuredRoot).toAbsolutePath().normalize();}
 private Connection database() throws SQLException {SQLiteConfig config=new SQLiteConfig();config.setReadOnly(true);return DriverManager.getConnection("jdbc:sqlite:"+root().resolve("registry.sqlite"),config.toProperties());}
 public ArrayNode catalog() throws IOException {
  ArrayNode result=mapper.createArrayNode();
  try(Connection db=database();Statement q=db.createStatement();ResultSet rows=q.executeQuery("SELECT digest,manifest FROM packages WHERE active=1 AND digest NOT IN(SELECT digest FROM deletions) ORDER BY coordinate")) {
   while(rows.next()) {ObjectNode m=(ObjectNode)mapper.readTree(rows.getString(2));
    if(m.path("id").asText().toLowerCase(Locale.ROOT).contains("dbnsfp"))continue;
    if(!java.util.Arrays.asList(publicPackages.split(",")).contains(rows.getString(1)))continue;
    m.put("packageDigest",rows.getString(1));m.put("available",true);m.put("defaultSelected",true);result.add(m);
   }
  }catch(SQLException e){throw new IOException("Unable to read local resource registry",e);}return result;
 }
 public ObjectNode selected(String digest,String owner)throws IOException {
  if(!digest.matches("[a-f0-9]{64}"))throw new IOException("Invalid package identity");
  try(Connection db=database();PreparedStatement q=db.prepareStatement("SELECT p.manifest,EXISTS(SELECT 1 FROM pins x WHERE x.digest=p.digest AND x.owner=?) AS leased FROM packages p WHERE p.digest=? AND p.digest NOT IN(SELECT digest FROM deletions)")) {
   q.setString(1,owner);q.setString(2,digest);try(ResultSet rows=q.executeQuery()) {
    if(!rows.next()||!Arrays.asList(publicPackages.split(",")).contains(digest)&&!rows.getBoolean(2))throw new IOException("Selected version unavailable or not authorized");
    ObjectNode manifest=(ObjectNode)mapper.readTree(rows.getString(1));if(manifest.path("id").asText().toLowerCase(Locale.ROOT).contains("dbnsfp"))throw new IOException("dbNSFP is excluded");
    manifest.put("packageDigest",digest);manifest.put("available",true);return manifest;
   }
  }catch(SQLException e){throw new IOException("Unable to resolve selected package",e);}
 }
 public DetailSession detailSession() throws IOException {return new DetailSession(true);}
 // Annotation already holds a compute slot, independent of interactive detail requests.
 DetailSession annotationDetailSession() throws IOException {return new DetailSession(false);}
 public void requireExportPolicy(String digest,String scope)throws IOException {
  if(digest==null||!digest.matches("[a-f0-9]{64}"))throw new IOException("Resource export lacks immutable license identity");
  try(Connection db=database();PreparedStatement q=db.prepareStatement("SELECT manifest FROM packages WHERE digest=? AND digest NOT IN(SELECT digest FROM deletions)")) {
   q.setString(1,digest);try(ResultSet rows=q.executeQuery()) {
    if(!rows.next())throw new IOException("Installed resource version unavailable");
    JsonNode manifest=mapper.readTree(rows.getString(1)),policy=manifest.path("license");
    JsonNode permission=policy.path("scopes").get(scope);
    if(!policy.path("redistribution").asText().equals("allowed")||permission!=null&&(!permission.isBoolean()||!permission.asBoolean()))
     throw new IOException("Resource license forbids "+scope+": "+manifest.path("id").asText());
   }
  }catch(SQLException e){throw new IOException("Unable to check installed export policy",e);}
 }
 /** OS locks identify live readers across Java/Python and survive neither kill nor crash.
  * Legacy read-UUID pins lack trustworthy liveness metadata and are kept conservatively. */
 public void reapReadPins() throws IOException {
  Path directory=root().resolve("read-leases");if(!Files.isDirectory(directory,LinkOption.NOFOLLOW_LINKS))return;
  try(var files=Files.newDirectoryStream(directory,"read-v2-*.lock")){
   for(Path file:files){String name=file.getFileName().toString(),owner=name.substring(0,name.length()-5);
    if(!owner.matches("read-v2-[a-f0-9-]{36}")||liveReadOwners.contains(owner)||!Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS))continue;
    try(FileChannel channel=FileChannel.open(file,StandardOpenOption.WRITE)){
     try(FileLock lock=channel.tryLock()){if(lock==null)continue;release(owner);Files.deleteIfExists(file);}
     catch(OverlappingFileLockException active){} // Another request in this JVM.
    }catch(NoSuchFileException removed){}
   }
  }
 }
 public ObjectNode detail(String digest,String key) throws IOException {
  try(DetailSession session=detailSession()){return session.detail(digest,key);}
 }
 public ObjectNode locus(String digest,String key) throws IOException {
  try(DetailSession session=detailSession()){return session.locus(digest,key);}
 }
 /** Request-scoped lease and bounded handles, shared by paged details and exports. */
 public final class DetailSession implements AutoCloseable {
  private final String owner="read-v2-"+UUID.randomUUID();
  private FileChannel ownerChannel;private FileLock ownerLock;private Path ownerFile;
  private final Set<String> leased=new HashSet<>();
  private final LinkedHashMap<String,Handle> handles=new LinkedHashMap<>(8,.75f,true);
  private boolean closed;
  private final boolean usesDetailSlot;
  private DetailSession(boolean usesDetailSlot) throws IOException {
   this.usesDetailSlot=usesDetailSlot;
   if(usesDetailSlot&&!details.tryAcquire())throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.TOO_MANY_REQUESTS,"Reference detail budget is busy");
   try{reapReadPins();Path directory=root().resolve("read-leases");Files.createDirectories(directory);
    liveReadOwners.add(owner);ownerFile=directory.resolve(owner+".lock");Path staging=directory.resolve(owner+".partial");
    ownerChannel=FileChannel.open(staging,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);ownerLock=ownerChannel.lock();
    Files.move(staging,ownerFile,StandardCopyOption.ATOMIC_MOVE);
   }catch(IOException|RuntimeException e){liveReadOwners.remove(owner);try{if(ownerChannel!=null)ownerChannel.close();}finally{if(usesDetailSlot)details.release();}throw e;}
  }
  private Handle handle(String digest,boolean locus) throws IOException {
   if(closed||!digest.matches("[a-f0-9]{64}"))throw new IOException("Invalid or closed reference session");
   if(!leased.contains(digest)){
    if(leased.size()>=64)throw new IOException("Too many resource versions");
    pin(owner,List.of(digest));leased.add(digest);
   }
   String identity=digest+(locus?":locus":":detail");Handle cached=handles.get(identity);if(cached!=null)return cached;
   Path folder=root().resolve("packages").resolve(digest);
   if(!folder.toRealPath().startsWith(root().resolve("packages").toRealPath()))throw new IOException("Reference outside repository");
   JsonNode manifest;
   try(Connection registry=database();PreparedStatement q=registry.prepareStatement("SELECT manifest FROM packages WHERE digest=? AND digest NOT IN(SELECT digest FROM deletions)")){
    q.setString(1,digest);try(ResultSet rows=q.executeQuery()){if(!rows.next())throw new IOException("Reference version unavailable");manifest=mapper.readTree(rows.getString(1));}
   }catch(SQLException e){throw new IOException("Unable to read reference manifest",e);}
   if(!mapper.readTree(folder.resolve("manifest.json").toFile()).equals(manifest))throw new IOException("Reference manifest changed");
   String name=locus?"loci.sqlite":"index.sqlite";Path index=folder.resolve(name);
   if(!manifest.path("files").has(name)||!index.toRealPath().startsWith(folder.toRealPath()))throw new IOException("Reference index unavailable");
   if(handles.size()>=4){var iterator=handles.entrySet().iterator();Handle old=iterator.next().getValue();iterator.remove();old.close();}
   Connection db=null;SeekableByteChannel channel=null;
   try{
    SQLiteConfig config=new SQLiteConfig();config.setReadOnly(true);config.setCacheSize(-1024);
    db=DriverManager.getConnection("jdbc:sqlite:"+index,config.toProperties());
    if(!locus){Path file=folder.resolve("details.bin");if(!file.toRealPath().startsWith(folder.toRealPath()))throw new IOException("Reference payload outside package");channel=Files.newByteChannel(file);}
    Handle result=new Handle(db,channel,manifest);handles.put(identity,result);return result;
   }catch(SQLException|IOException e){if(db!=null)try{db.close();}catch(SQLException ignored){}if(channel!=null)channel.close();throw new IOException("Unable to open reference",e);}
  }
  public ObjectNode detail(String digest,String key) throws IOException {
   if(key==null||key.length()>256)throw new IOException("Invalid logical reference identity");
   Handle handle=handle(digest,false);JsonNode ref;
   try(PreparedStatement q=handle.db.prepareStatement("SELECT compact FROM records WHERE key=?")){
    q.setString(1,key);try(ResultSet rows=q.executeQuery()){if(!rows.next())throw new IOException("Reference record not found");ref=mapper.readTree(rows.getString(1)).path("objectRef");}
   }catch(SQLException e){throw new IOException("Unable to read reference index",e);}
   long offset=ref.path("offset").asLong(-1),size=ref.path("size").asLong(-1);int limit=1024*1024;
   if(offset<0||size<1||size>limit||offset>handle.channel.size()-size)throw new IOException("Invalid reference range");
   byte[] member=new byte[(int)size];handle.channel.position(offset);ByteBuffer bytes=ByteBuffer.wrap(member);
   while(bytes.hasRemaining())if(handle.channel.read(bytes)<0)throw new IOException("Truncated reference");
   ObjectNode result=decode(member,ref.path("sha256").asText(),limit);
   // Preserve source attribute types, including null release/assembly values.
   for(String field:List.of("assembly","release"))if(handle.manifest.has(field))result.set(field,handle.manifest.get(field));
   result.set("resourceId",handle.manifest.get("id"));result.set("resource",handle.manifest.get("label"));return ReferenceAttributes.present(result);
  }
  public ObjectNode locus(String digest,String key) throws IOException {
   if(key==null||key.length()>256)throw new IOException("Invalid locus identity");
   Handle handle=handle(digest,true);
   try(PreparedStatement q=handle.db.prepareStatement("SELECT model,sha256 FROM loci WHERE key=?")){
    q.setString(1,key);try(ResultSet rows=q.executeQuery()){if(!rows.next())throw new IOException("Locus model not found");return decode(rows.getBytes(1),rows.getString(2),16*1024*1024);}
   }catch(SQLException e){throw new IOException("Unable to read shared locus",e);}
  }
  @Override public void close() throws IOException {
   if(closed)return;closed=true;IOException failure=null;
   try{for(Handle handle:handles.values())try{handle.close();}catch(IOException e){failure=e;}handles.clear();}
   finally{try{if(!leased.isEmpty())release(owner);if(ownerFile!=null)Files.deleteIfExists(ownerFile);}
    finally{try{if(ownerLock!=null)ownerLock.release();}finally{try{if(ownerChannel!=null)ownerChannel.close();}finally{liveReadOwners.remove(owner);if(usesDetailSlot)details.release();}}}}
   if(failure!=null)throw failure;
  }
 }
 private record Handle(Connection db,SeekableByteChannel channel,JsonNode manifest) implements AutoCloseable {
  public void close() throws IOException {try{db.close();}catch(SQLException e){throw new IOException(e);}finally{if(channel!=null)channel.close();}}
 }
 private ObjectNode decode(byte[] member,String expected,int limit)throws IOException {
  byte[] raw;try(GZIPInputStream gz=new GZIPInputStream(new ByteArrayInputStream(member))){raw=gz.readNBytes(limit+1);}
  try{if(raw.length>limit||!HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw)).equals(expected))throw new IOException("Reference checksum/size failed");}
  catch(NoSuchAlgorithmException e){throw new IOException(e);}
  JsonNode result=mapper.readTree(raw);if(!(result instanceof ObjectNode object))throw new IOException("Reference must be a JSON object");return object;
 }
}
