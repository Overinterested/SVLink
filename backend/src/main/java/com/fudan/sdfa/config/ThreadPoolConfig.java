package com.fudan.sdfa.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import java.util.concurrent.Executor;
import org.springframework.beans.factory.annotation.Value;

@Configuration
public class ThreadPoolConfig {

    private final SvlinkLimitsProperties limits;
    public ThreadPoolConfig(SvlinkLimitsProperties limits) { this.limits=limits; }

    @Bean("taskExecutor")
    public Executor taskExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(Math.max(1, limits.getMaxParallelSlots()));
        executor.setMaxPoolSize(Math.max(1, limits.getMaxParallelSlots()));
        executor.setQueueCapacity(0);
        executor.setThreadNamePrefix("sdfa-task-");
        executor.initialize();
        return executor;
    }
}
