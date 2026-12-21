package com.fudan.sdfa.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.AsyncSupportConfigurer;

@Configuration
public class WebConfig implements WebMvcConfigurer {
    private final TaskAccessInterceptor access;
    private final ResultReadBudgetInterceptor resultReads;
    @Value("${sdfa.cors.allowed-origins:http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000}")
    private String allowedOrigins;
    @Value("${svlink.limits.stream-export-timeout-sec:900}")
    private long streamExportTimeoutSeconds = 900;
    public WebConfig(TaskAccessInterceptor access,ResultReadBudgetInterceptor resultReads) { this.access = access;this.resultReads=resultReads; }
    @Override public void configureAsyncSupport(AsyncSupportConfigurer configurer) {
        // Let the export enforce its deadline and release resources before MVC closes the response.
        configurer.setDefaultTimeout(Math.addExact(Math.multiplyExact(streamExportTimeoutSeconds, 1000L), 10_000L));
    }
    @Override public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(resultReads).addPathPatterns("/api/v1/tasks/**");
        registry.addInterceptor(access).addPathPatterns("/api/v1/tasks/**");
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/api/**")
                .allowedOrigins(java.util.Arrays.stream(allowedOrigins.split(","))
                        .map(String::trim).filter(value -> !value.isBlank()).toArray(String[]::new))
                .allowedMethods("GET", "POST", "PUT", "DELETE", "OPTIONS")
                .allowedHeaders("*")
                .exposedHeaders("X-Request-ID")
                .allowCredentials(true);
    }
}
