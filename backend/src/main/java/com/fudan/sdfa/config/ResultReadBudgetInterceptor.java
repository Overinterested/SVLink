package com.fudan.sdfa.config;

import jakarta.servlet.AsyncEvent;
import jakarta.servlet.AsyncListener;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.AsyncHandlerInterceptor;
import java.io.IOException;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/** Separate interactive result work from the durable annotation/export queues. */
@Component
public class ResultReadBudgetInterceptor implements AsyncHandlerInterceptor {
    private static final String LEASE=ResultReadBudgetInterceptor.class.getName()+".lease";
    private final Semaphore slots;
    private final long waitMillis;

    @org.springframework.beans.factory.annotation.Autowired
    public ResultReadBudgetInterceptor(SvlinkLimitsProperties limits) {
        int concurrency=limits.getMaxConcurrentResultReads(); long waitMillis=limits.getResultReadWaitMs();
        if(concurrency<1 || waitMillis<0 || waitMillis>1000)throw new IllegalArgumentException("Invalid result read budget");
        slots=new Semaphore(concurrency,true);this.waitMillis=waitMillis;
    }

    public ResultReadBudgetInterceptor(int concurrency, long waitMillis) {
        if(concurrency<1 || waitMillis<0 || waitMillis>1000) throw new IllegalArgumentException("Invalid result read budget");
        slots=new Semaphore(concurrency,true); this.waitMillis=waitMillis;
    }

    public boolean preHandle(HttpServletRequest request,HttpServletResponse response,Object handler) throws IOException {
        if(request.getAttribute(LEASE)!=null)return true;
        String path=request.getRequestURI().substring(request.getContextPath().length());
        boolean batch=request.getMethod().equals("POST")&&path.matches("/api/v1/tasks/[^/]+/(dbnsfp/summary|exports)");
        if(!request.getMethod().equals("GET")&&!request.getMethod().equals("HEAD")&&!batch)return true;
        // Polls and static assets must remain responsive even when indexed reads are busy.
        if(!path.matches("/api/v1/tasks/[^/]+/(variants|genes|known-svs)(?:/.*)?")
                && !path.matches("/api/v1/tasks/[^/]+/summary")
                && !path.matches("/api/v1/tasks/[^/]+/exports/(fields|[^/]+/data)")
                && !path.matches("/api/v1/tasks/[^/]+/exports/stream")
                && !path.matches("/api/v1/tasks/[^/]+/(download|export/html/download)")
                && !batch
                && !path.matches("/api/v1/tasks/[^/]+/dbnsfp/(summary|fields)"))return true;
        boolean acquired;
        try{acquired=slots.tryAcquire(waitMillis,TimeUnit.MILLISECONDS);}
        catch(InterruptedException e){Thread.currentThread().interrupt();acquired=false;}
        if(!acquired){
            org.slf4j.LoggerFactory.getLogger(getClass()).warn("event=capacity_rejected budget=result_reads waitMs={}",waitMillis);
            response.setStatus(429);response.setHeader("Retry-After","1");response.setContentType("application/json");
            response.getWriter().write("{\"status\":\"BUSY\",\"message\":\"Result queries are busy; retry shortly\"}");
            return false;
        }
        request.setAttribute(LEASE,new AtomicBoolean());return true;
    }

    public void afterCompletion(HttpServletRequest request,HttpServletResponse response,Object handler,Exception error){release(request);}
    public void afterConcurrentHandlingStarted(HttpServletRequest request,HttpServletResponse response,Object handler){
        request.getAsyncContext().addListener(new AsyncListener(){
            public void onComplete(AsyncEvent event){release(request);}
            public void onTimeout(AsyncEvent event){release(request);}
            public void onError(AsyncEvent event){release(request);}
            public void onStartAsync(AsyncEvent event){event.getAsyncContext().addListener(this);}
        });
    }
    private void release(HttpServletRequest request){
        Object lease=request.getAttribute(LEASE);
        if(lease instanceof AtomicBoolean closed && closed.compareAndSet(false,true))slots.release();
    }
}
