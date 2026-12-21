package com.fudan.sdfa.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import static org.junit.jupiter.api.Assertions.*;

class ProductionConfigurationTest {
    private final ApplicationContextRunner runner=new ApplicationContextRunner()
            .withInitializer(new ConfigDataApplicationContextInitializer())
            .withPropertyValues("spring.profiles.active=prod","SVLINK_DB_URL=jdbc:postgresql://app01:5432/svlink",
                    "SVLINK_DB_USER=svlink","SVLINK_DB_PASSWORD=test-only");

    @Test void prodOverridesInheritedH2AndUsesConfiguredPostgresAddress() {
        runner.run(context->{
            var env=context.getEnvironment();
            assertEquals("jdbc:postgresql://app01:5432/svlink",env.getProperty("spring.datasource.url"));
            assertEquals("org.postgresql.Driver",env.getProperty("spring.datasource.driver-class-name"));
            assertEquals("org.hibernate.dialect.PostgreSQLDialect",env.getProperty("spring.jpa.properties.hibernate.dialect"));
            assertEquals("svlink",env.getProperty("spring.datasource.username"));
            assertEquals("test-only",env.getProperty("spring.datasource.password"));
        });
    }

    @Test void prodRejectsH2OrMissingCredentialsBeforeConnecting() {
        for(String invalid:new String[]{"spring.datasource.url=jdbc:h2:mem:wrong",
                "spring.datasource.driver-class-name=org.h2.Driver",
                "spring.jpa.properties.hibernate.dialect=org.hibernate.dialect.H2Dialect",
                "spring.datasource.password="}){
            runner.withUserConfiguration(ProductionDatabaseConfiguration.class).withPropertyValues(invalid).run(context->{
                assertNotNull(context.getStartupFailure());
                assertTrue(context.getStartupFailure().toString().contains("Production database configuration invalid"));
                assertFalse(context.getStartupFailure().toString().contains("test-only"));
            });
        }
    }
}
