package com.fudan.sdfa.service;

import jakarta.annotation.PreDestroy;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import org.springframework.http.HttpRange;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

/** Bounded servlet streaming; one worker owns the output stream for its entire response. */
@Service
public class DownloadBudget {
    private static final org.slf4j.Logger log=org.slf4j.LoggerFactory.getLogger(DownloadBudget.class);
    private static final long RATE=20L*1024*1024;
    private final Semaphore slots;
    private final ScheduledExecutorService ticker=Executors.newSingleThreadScheduledExecutor(r->{Thread t=new Thread(r,"export-download");t.setDaemon(true);return t;});
    private final ThreadPoolExecutor writers;
    private double tokens=65536;
    private long refilled=System.nanoTime();
    @org.springframework.beans.factory.annotation.Autowired
    public DownloadBudget(SvlinkLimitsProperties limits) {
        int count=Math.max(1, limits.getDownloadConcurrency());
        slots=new Semaphore(count,true);
        writers=new ThreadPoolExecutor(count,count,0,TimeUnit.MILLISECONDS,new SynchronousQueue<>(),r->{Thread t=new Thread(r,"export-stream");t.setDaemon(true);return t;},new ThreadPoolExecutor.AbortPolicy());
    }
    public DownloadBudget() { this(new SvlinkLimitsProperties()); }
    private synchronized int allowance(int requested) {
        long now=System.nanoTime();tokens=Math.min(65536,tokens+(now-refilled)*(double)RATE/1_000_000_000);refilled=now;
        int count=Math.min(requested,(int)tokens);tokens-=count;return count;
    }
    public void send(Path path,HttpServletRequest request,HttpServletResponse response) throws IOException {send(path,request,response,()->{});}
    public void send(Path path,HttpServletRequest request,HttpServletResponse response,Runnable onComplete) throws IOException {
        if(!slots.tryAcquire()){log.warn("event=capacity_rejected budget=downloads");onComplete.run();response.setHeader("Retry-After","2");throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,"Download capacity is full");}
        FileChannel file=null;AsyncContext context=null;Transfer transfer=null;
        try {
            file=FileChannel.open(path,StandardOpenOption.READ);long size=file.size(),start=0,end=size-1;
            String range=request.getHeader("Range");
            if(range!=null){try{var ranges=HttpRange.parseRanges(range);if(ranges.size()!=1||size==0)throw new IllegalArgumentException();start=ranges.get(0).getRangeStart(size);end=ranges.get(0).getRangeEnd(size);if(start>=size||end<start)throw new IllegalArgumentException();response.setStatus(206);response.setHeader("Content-Range","bytes "+start+"-"+end+"/"+size);}catch(IllegalArgumentException e){response.setHeader("Content-Range","bytes */"+size);throw new ResponseStatusException(HttpStatus.REQUESTED_RANGE_NOT_SATISFIABLE);}}
            file.position(start);response.setHeader("Accept-Ranges","bytes");response.setContentLengthLong(end-start+1);
            response.setContentType(path.getFileName().toString().endsWith(".gz")?"application/gzip":"application/octet-stream");
            response.setHeader("Content-Disposition","attachment; filename=\""+path.getFileName()+"\"");
            context=request.startAsync();context.setTimeout(30*60*1000L);
            transfer=new Transfer(file,context,response.getOutputStream(),end-start+1,onComplete);
            context.addListener(transfer);
            Transfer streaming=transfer;
            transfer.timer=ticker.scheduleAtFixedRate(transfer::tick,25,25,TimeUnit.MILLISECONDS);
            try{transfer.writer=writers.submit(streaming::stream);}
            catch(RejectedExecutionException busy){
                transfer.errorType="RejectedExecutionException";
                log.warn("event=capacity_rejected budget=download_writers");
                java.util.Map<String,java.util.List<String>> preserved=new java.util.LinkedHashMap<>();
                for(String header:response.getHeaderNames()){
                    if(java.util.Set.of("content-length","content-type","content-disposition","content-range","accept-ranges")
                            .contains(header.toLowerCase(java.util.Locale.ROOT)))continue;
                    preserved.put(header,new java.util.ArrayList<>(response.getHeaders(header)));
                }
                response.reset();
                preserved.forEach((header,values)->values.forEach(value->response.addHeader(header,value)));
                response.setContentType("application/json");
                response.setStatus(429);response.setHeader("Retry-After","2");
                transfer.finish();return;
            }
            if(transfer.closed.get()){transfer.timer.cancel(false);transfer.writer.cancel(true);}
        }catch(Exception e){if(transfer!=null)transfer.finish();else{try{if(file!=null)file.close();}finally{slots.release();onComplete.run();if(context!=null)context.complete();}}throw e;}
    }
    private final class Transfer implements AsyncListener {
        private final FileChannel file;private final AsyncContext context;private final ServletOutputStream output;private final Runnable onComplete;
        private final AtomicBoolean closed=new AtomicBoolean();private volatile ScheduledFuture<?> timer;private volatile Future<?> writer;
        private long remaining;private volatile long progress=System.nanoTime();private final long started=progress;
        private final long total;
        private final java.util.Map<String,String> logContext=org.slf4j.MDC.getCopyOfContextMap();
        private volatile String errorType="none";
        Transfer(FileChannel file,AsyncContext context,ServletOutputStream output,long remaining,Runnable onComplete){this.file=file;this.context=context;this.output=output;this.remaining=remaining;this.total=remaining;this.onComplete=onComplete;}
        private void tick(){if(closed.get())return;long now=System.nanoTime();if(now-progress>TimeUnit.SECONDS.toNanos(30)||now-started>TimeUnit.MINUTES.toNanos(30)){errorType="DownloadTimeout";finish();}}
        private void stream(){
            try {
                byte[] bytes=new byte[65536];
                while(remaining>0&&!closed.get()){
                    if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Download cancelled");
                    int count=allowance((int)Math.min(bytes.length,remaining));if(count==0){TimeUnit.MILLISECONDS.sleep(5);continue;}
                    int read=file.read(ByteBuffer.wrap(bytes,0,count));if(read<0)throw new IOException("Artifact truncated during download");
                    // Blocking servlet writes and flushes complete before this buffer is reused.
                    output.write(bytes,0,read);output.flush();remaining-=read;progress=System.nanoTime();
                }
            }catch(IOException e){errorType=e.getClass().getSimpleName();}
            catch(InterruptedException e){errorType="InterruptedException";Thread.currentThread().interrupt();}
            finally{finish();}
        }
        private void finish(){
            if(!closed.compareAndSet(false,true))return;
            try(var scope=com.fudan.sdfa.util.LogContext.restore(logContext)) {
                log.info("event=artifact_download_finished outcome={} bytesWritten={} requestedBytes={} elapsedMs={} errorType={}",
                        remaining==0&&errorType.equals("none")?"COMPLETED":"INCOMPLETE",total-remaining,total,com.fudan.sdfa.util.LogContext.elapsedMs(started),errorType);
            }
            if(timer!=null)timer.cancel(false);if(writer!=null)writer.cancel(true);
            try{file.close();}catch(IOException ignored){}
            slots.release();onComplete.run();try{context.complete();}catch(IllegalStateException ignored){}
        }
        public void onComplete(AsyncEvent e){finish();}public void onTimeout(AsyncEvent e){errorType="AsyncTimeout";finish();}public void onError(AsyncEvent e){errorType="AsyncError";finish();}public void onStartAsync(AsyncEvent e){e.getAsyncContext().addListener(this);}
    }
    @PreDestroy public void stop(){ticker.shutdownNow();writers.shutdownNow();}
}
