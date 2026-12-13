package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import org.springframework.test.util.ReflectionTestUtils;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/** Measured offline burst workload using actual production read/annotation classes; no HTTP claims. */
public final class OfflineQueueBenchmark {
    record Reference(String variant,String resource,String key){}
    static final class Samples {
        final List<Double> wait=new ArrayList<>(),service=new ArrayList<>();final AtomicInteger active=new AtomicInteger(),peak=new AtomicInteger(),completed=new AtomicInteger();
        synchronized void add(double queued,double elapsed){wait.add(queued);service.add(elapsed);}
        Map<String,Object> report(){return Map.of("completed",completed.get(),"maxActive",peak.get(),"queueWaitMillis",quantiles(wait),"serviceMillis",quantiles(service));}
    }
    public static void main(String[] args)throws Exception {
        if(args.length!=7)throw new IllegalArgumentException("Usage: OfflineQueueBenchmark RESULT_ROOT REPOSITORY LIBS SUBSET_INPUT DIGESTS_CSV OUTPUT_DIR METRICS_JSON");
        ObjectMapper mapper=new ObjectMapper();Path result=Path.of(args[0]).toAbsolutePath(),database=result.resolve("results.sqlite"),output=Path.of(args[5]);Files.createDirectories(output);
        if(!Files.isRegularFile(database))throw new IllegalArgumentException("Actual built result required");
        String[] digests=args[4].split(",");LocalResourceRepository registry=new LocalResourceRepository(mapper);registry.configure(Path.of(args[1]),Arrays.asList(digests));LocalAnnotationService annotator=new LocalAnnotationService(mapper,null,registry);annotator.configure(Path.of(args[1]),Path.of(args[2]));SqliteResultReader reader=new SqliteResultReader(mapper);ReflectionTestUtils.setField(reader,"localRepository",registry);
        List<String> variants=new ArrayList<>();List<Reference> refs=new ArrayList<>();
        try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+database);Statement statement=db.createStatement()){
            try(ResultSet rows=statement.executeQuery("SELECT variant_key FROM variants ORDER BY ordinal LIMIT 2000")){while(rows.next())variants.add(rows.getString(1));}
            try(ResultSet rows=statement.executeQuery("SELECT h.variant_key,r.resource_id,r.record_key FROM hits h JOIN reference_records r ON r.record_key=h.record_key ORDER BY h.rowid LIMIT 500")){while(rows.next())refs.add(new Reference(rows.getString(1),rows.getString(2),rows.getString(3)));}
        }
        if(variants.isEmpty()||refs.isEmpty())throw new IllegalArgumentException("Nonempty actual variants and annotation relations required");
        ThreadPoolExecutor browse=new ThreadPoolExecutor(2,2,0,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(2000),new ThreadPoolExecutor.AbortPolicy()),annotation=new ThreadPoolExecutor(1,1,0,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(4),new ThreadPoolExecutor.AbortPolicy());
        Samples browseSamples=new Samples(),annotationSamples=new Samples();AtomicLong responseBytes=new AtomicLong();AtomicInteger failures=new AtomicInteger();ConcurrentLinkedQueue<String> errors=new ConcurrentLinkedQueue<>();CountDownLatch finished=new CountDownLatch(2004);List<Future<?>> futures=new ArrayList<>();long begin=System.nanoTime();
        try {
            for(int i=0;i<2000;i++){int index=i;long submitted=System.nanoTime();futures.add(browse.submit(()->run(submitted,browseSamples,finished,failures,errors,()->{
                Object response;
                switch(index%4){case 0->response=reader.variants(database,index%Math.max(1,(variants.size()+24)/25)+1,25,null,null,null,null,null,null,false,null,null,false,null,null,null,null,null,null);case 1->response=reader.variant(database,variants.get(index%variants.size()));case 2->response=reader.annotations(database,variants.get(index%variants.size()),1,25);default->{Reference ref=refs.get(index%refs.size());response=reader.annotation(database,ref.variant,ref.resource,ref.key);}}
                if(response==null)throw new IllegalStateException("Missing production browse result");responseBytes.addAndGet(mapper.writeValueAsBytes(response).length);
            })));}
            for(int i=0;i<4;i++){int index=i;long submitted=System.nanoTime();futures.add(annotation.submit(()->run(submitted,annotationSamples,finished,failures,errors,()->annotator.annotate(Path.of(args[3]),output.resolve("annotation-"+index),digests,Map.of("task_id","queue-"+UUID.randomUUID(),"query_plan",index%2==0?"indexed":"scan")))));}
            browse.shutdown();annotation.shutdown();if(!finished.await(20,TimeUnit.MINUTES))throw new IllegalStateException("Queue benchmark budget exceeded");for(Future<?> future:futures)future.get();
        }finally{browse.shutdownNow();annotation.shutdownNow();}
        Map<String,Object> metrics=new LinkedHashMap<>();metrics.put("schema","sdfa-offline-queue-measurement/v1");metrics.put("status",failures.get()==0?"PASSED":"FAILED");metrics.put("wallMillis",(System.nanoTime()-begin)/1e6);metrics.put("browse",browseSamples.report());metrics.put("annotation",annotationSamples.report());metrics.put("failed",failures.get());metrics.put("errors",List.copyOf(errors));metrics.put("responseBytes",responseBytes.get());metrics.put("workload",Map.of("browseJobs",2000,"actualAnnotationJobs",4,"annotationScope","explicit supplied subset input","browseRoutes",List.of("variants-page","variant","annotations-page","annotation-shared-detail"),"annotationWorkers",1,"browseWorkers",2,"browseQueueCapacity",2000,"annotationQueueCapacity",4,"arrival","one observed burst","networkAndCache","no network; unknown observed filesystem cache"));
        Path target=Path.of(args[6]);Files.createDirectories(target.toAbsolutePath().getParent());Files.writeString(target,mapper.writerWithDefaultPrettyPrinter().writeValueAsString(metrics));System.out.println(mapper.writeValueAsString(metrics));if(failures.get()!=0)throw new IllegalStateException("Queue operations failed");if(browseSamples.peak.get()>2||annotationSamples.peak.get()>1)throw new IllegalStateException("Concurrency budget exceeded");
    }
    interface Work {void execute()throws Exception;}
    static void run(long submitted,Samples samples,CountDownLatch finished,AtomicInteger failures,Queue<String> errors,Work work){long started=System.nanoTime();int active=samples.active.incrementAndGet();samples.peak.accumulateAndGet(active,Math::max);try{work.execute();samples.completed.incrementAndGet();}catch(Exception error){failures.incrementAndGet();errors.add(error.getClass().getSimpleName()+": "+error.getMessage());}finally{samples.add((started-submitted)/1e6,(System.nanoTime()-started)/1e6);samples.active.decrementAndGet();finished.countDown();}}
    static Map<String,Double> quantiles(List<Double> values){List<Double> ordered=new ArrayList<>(values);Collections.sort(ordered);if(ordered.isEmpty())return Map.of();return Map.of("p50",ordered.get((int)Math.ceil(ordered.size()*.50)-1),"p95",ordered.get((int)Math.ceil(ordered.size()*.95)-1),"p99",ordered.get((int)Math.ceil(ordered.size()*.99)-1),"max",ordered.get(ordered.size()-1),"mean",ordered.stream().mapToDouble(Double::doubleValue).average().orElseThrow());}
}
