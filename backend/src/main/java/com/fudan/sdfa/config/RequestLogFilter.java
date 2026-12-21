package com.fudan.sdfa.config;

import com.fudan.sdfa.util.LogContext;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.servlet.HandlerMapping;

/** Log route templates, never query strings, bodies, cookies or authorization headers. */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class RequestLogFilter extends OncePerRequestFilter {
    private static final Logger log = LoggerFactory.getLogger(RequestLogFilter.class);
    private static final String STATE = RequestLogFilter.class.getName() + ".state";
    private static final Pattern TASK = Pattern.compile("/api/v1/tasks/([A-Za-z0-9-]{1,64})(?:/|$)");
    @Value("${svlink.logging.slow-request-ms:2000}") private long slowRequestMs = 2000;
    @Value("${svlink.logging.log-successful-requests:false}") private boolean successfulRequests;

    private static final class State {
        final String requestId = UUID.randomUUID().toString();
        final long started = System.nanoTime();
        final AtomicBoolean logged = new AtomicBoolean();
        volatile String failure = "none";
        volatile boolean async;
    }
    @Override protected boolean shouldNotFilterAsyncDispatch() { return false; }

    @Override protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                             FilterChain chain) throws ServletException, IOException {
        State state = (State) request.getAttribute(STATE);
        if (state == null) { state = new State(); request.setAttribute(STATE, state); }
        State current = state;
        try (var scope = LogContext.restore(Map.of("requestId", current.requestId))) {
            var match = TASK.matcher(request.getRequestURI());
            if (match.find() && !java.util.Set.of("standardize","merge","annotate","gwas","stats").contains(match.group(1)))
                MDC.put("taskId", match.group(1));
            response.setHeader("X-Request-ID", current.requestId);
            try { chain.doFilter(request, response); }
            catch (IOException | ServletException | RuntimeException | Error error) {
                current.failure = error.getClass().getSimpleName();
                throw error;
            } finally {
                if (request.isAsyncStarted()) {
                    current.async = true;
                    Map<String,String> context = MDC.getCopyOfContextMap();
                    try {
                        request.getAsyncContext().addListener(new AsyncListener() {
                            @Override public void onComplete(AsyncEvent event) {
                                try (var ignored = LogContext.restore(context)) { finish(request, response, current); }
                            }
                            @Override public void onError(AsyncEvent event) {
                                current.failure = event.getThrowable() == null ? "AsyncError" : event.getThrowable().getClass().getSimpleName();
                            }
                            @Override public void onTimeout(AsyncEvent event) { current.failure = "AsyncTimeout"; }
                            @Override public void onStartAsync(AsyncEvent event) { event.getAsyncContext().addListener(this); }
                        });
                    } catch (IllegalStateException completed) { finish(request, response, current); }
                } else finish(request, response, current);
            }
        }
    }

    private void finish(HttpServletRequest request, HttpServletResponse response, State state) {
        if (!state.logged.compareAndSet(false, true)) return;
        Object mapped = request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE);
        String route = mapped == null ? "unmapped" : mapped.toString();
        long elapsed = LogContext.elapsedMs(state.started);
        int responseStatus=response.getStatus();
        int status=!state.failure.equals("none") && !response.isCommitted() && responseStatus<400?500:responseStatus;
        String outcome=state.failure.equals("none") && responseStatus<400?"COMPLETED":"FAILED";
        String message = "event=http_request method={} route={} status={} elapsedMs={} async={} errorType={} outcome={} responseStatus={} committed={}";
        if (response.getStatus() >= 400 || !state.failure.equals("none") || elapsed >= slowRequestMs)
            log.warn(message, request.getMethod(), route, status, elapsed, state.async, state.failure,outcome,responseStatus,response.isCommitted());
        else if (successfulRequests)
            log.info(message, request.getMethod(), route, status, elapsed, state.async, state.failure,outcome,responseStatus,response.isCommitted());
        else log.debug(message, request.getMethod(), route, status, elapsed, state.async, state.failure,outcome,responseStatus,response.isCommitted());
    }
}
