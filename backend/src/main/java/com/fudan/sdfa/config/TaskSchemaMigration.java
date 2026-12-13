package com.fudan.sdfa.config;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.util.List;

/** Removes enum check constraints created by older Hibernate schemas so new task types can be added. */
@Component
public class TaskSchemaMigration {
    private static final org.slf4j.Logger log=org.slf4j.LoggerFactory.getLogger(TaskSchemaMigration.class);
    private final JdbcTemplate jdbcTemplate;

    public TaskSchemaMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @PostConstruct
    public void dropLegacyTaskChecks() {
        try {
            List<String> names = jdbcTemplate.queryForList(
                    "select constraint_name from information_schema.table_constraints where table_name='TASKS' and constraint_type='CHECK'",
                    String.class);
            for (String name : names) {
                jdbcTemplate.execute("alter table tasks drop constraint " + name);
            }
        } catch (Exception error) {
            log.warn("event=legacy_task_check_migration_failed errorType={}",error.getClass().getSimpleName(),error);
        }
    }
}
