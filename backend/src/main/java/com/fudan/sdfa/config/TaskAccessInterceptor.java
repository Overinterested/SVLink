package com.fudan.sdfa.config;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.service.TaskAccessService;
import jakarta.servlet.AsyncEvent;
import jakarta.servlet.AsyncListener;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.AsyncHandlerInterceptor;
import org.springframework.web.servlet.HandlerMapping;
import java.util.Map;

@Component
public class TaskAccessInterceptor implements AsyncHandlerInterceptor {
    private static final String LEASE = TaskAccessInterceptor.class.getName()+".lease";
    private static final String COMPLETION = TaskAccessInterceptor.class.getName()+".completion";
    private final TaskAccessService access;
    public TaskAccessInterceptor(TaskAccessService access) { this.access=access; }
    public boolean preHandle(HttpServletRequest request,HttpServletResponse response,Object handler) {
        if (request.getMethod().equals("OPTIONS")) return true;
        String path = request.getRequestURI().substring(request.getContextPath().length());
        if (path.equals("/api/v1/tasks/stats")) throw new ResponseStatusException(HttpStatus.FORBIDDEN,"Global task statistics are private");
        Object variables=request.getAttribute(HandlerMapping.URI_TEMPLATE_VARIABLES_ATTRIBUTE);
        String taskId=variables instanceof Map<?,?> values?(String)values.get("taskId"):null;
        if(taskId==null)return true;
        boolean read = request.getMethod().equals("GET") || request.getMethod().equals("HEAD");
        boolean exportOrQuery = request.getMethod().equals("POST") &&
                (path.equals("/api/v1/tasks/"+taskId+"/exports")
                || path.equals("/api/v1/tasks/"+taskId+"/exports/stream")
                || path.equals("/api/v1/tasks/"+taskId+"/dbnsfp/summary"));
        if (!read && !exportOrQuery) throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                "Task cancellation, retention changes and deletion are disabled");
        synchronized(access) {
            Task task=access.findTask(taskId);
            if(task.getStatus()==Task.TaskStatus.EXPIRED && !path.equals("/api/v1/tasks/"+task.getId()))
                throw new ResponseStatusException(HttpStatus.GONE,"Task results have expired");
            if((read||path.matches("/api/v1/tasks/[^/]+/dbnsfp/summary")) && request.getAttribute(LEASE)==null) request.setAttribute(LEASE,access.lease(task.getId()));
        }
        return true;
    }
    public void afterCompletion(HttpServletRequest request,HttpServletResponse response,Object handler,Exception exception) { close(request); }
    public void afterConcurrentHandlingStarted(HttpServletRequest request,HttpServletResponse response,Object handler) {
        request.getAsyncContext().addListener(new AsyncListener() {
            public void onComplete(AsyncEvent event){close(request);}
            public void onTimeout(AsyncEvent event){close(request);}
            public void onError(AsyncEvent event){close(request);}
            public void onStartAsync(AsyncEvent event){event.getAsyncContext().addListener(this);}
        });
    }
    public static void onRequestCompletion(HttpServletRequest request,Runnable completion) {
        request.setAttribute(COMPLETION,completion);
    }
    private void close(HttpServletRequest request) {
        Object value=request.getAttribute(LEASE);
        if(value instanceof TaskAccessService.Lease lease) lease.close();
        Object completion=request.getAttribute(COMPLETION);
        if(completion instanceof Runnable callback) callback.run();
    }
}
