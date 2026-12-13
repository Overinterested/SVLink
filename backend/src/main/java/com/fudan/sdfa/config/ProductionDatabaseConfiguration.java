package com.fudan.sdfa.config;

import javax.sql.DataSource;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.config.BeanFactoryPostProcessor;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.core.env.Environment;

@Configuration(proxyBeanMethods=false)
@Profile("prod")
public class ProductionDatabaseConfiguration {
    private static final Logger log=LoggerFactory.getLogger(ProductionDatabaseConfiguration.class);

    @Bean static BeanFactoryPostProcessor validateProductionDatabase(Environment environment) {
        return factory->{
            require(environment,"spring.datasource.url","jdbc:postgresql:");
            require(environment,"spring.datasource.driver-class-name","org.postgresql.Driver");
            require(environment,"spring.jpa.properties.hibernate.dialect","org.hibernate.dialect.PostgreSQLDialect");
            require(environment,"spring.datasource.username",null);
            require(environment,"spring.datasource.password",null);
        };
    }

    private static void require(Environment environment,String key,String expected) {
        String value=environment.getProperty(key,"");
        boolean valid=!value.isBlank() && !value.contains("${") && !value.startsWith("?Set ");
        if(expected!=null)valid&=key.endsWith(".url")?value.startsWith(expected):value.equals(expected);
        if(!valid)throw new IllegalStateException("Production database configuration invalid: "+key+"; configure PostgreSQL explicitly");
    }

    @Bean ApplicationRunner verifyProductionDatabase(DataSource dataSource) {
        return args->{
            long started=System.nanoTime();
            try(var connection=dataSource.getConnection();var statement=connection.createStatement()){
                if(!connection.getMetaData().getDatabaseProductName().equals("PostgreSQL") || connection.isReadOnly())
                    throw new IllegalStateException("Production requires a writable PostgreSQL connection");
                statement.setQueryTimeout(5);
                try(var result=statement.executeQuery("SHOW transaction_read_only")){
                    if(!result.next() || !result.getString(1).equals("off"))
                        throw new IllegalStateException("Production requires writable PostgreSQL transactions");
                }
                try(var permissions=connection.prepareStatement("SELECT has_table_privilege(current_user, ?, 'SELECT') "
                        +"AND has_table_privilege(current_user, ?, 'INSERT') AND has_table_privilege(current_user, ?, 'UPDATE') "
                        +"AND has_table_privilege(current_user, ?, 'DELETE')")){
                    permissions.setQueryTimeout(5);
                    for(String table:new String[]{"tasks","files","merged_sv_sources"}){
                        for(int index=1;index<=4;index++)permissions.setString(index,table);
                        try(var result=permissions.executeQuery()){
                            if(!result.next() || !result.getBoolean(1))
                                throw new IllegalStateException("Production PostgreSQL business-table permissions missing: "+table);
                        }
                    }
                }
                try(var result=statement.executeQuery("SELECT 1")){
                    if(!result.next() || result.getInt(1)!=1)throw new IllegalStateException("Production database query verification failed");
                }
                log.info("event=database_connection_verified product=PostgreSQL majorVersion={} businessTablePrivileges=SELECT,INSERT,UPDATE,DELETE elapsedMs={}",
                        connection.getMetaData().getDatabaseMajorVersion(),com.fudan.sdfa.util.LogContext.elapsedMs(started));
            }catch(java.sql.SQLException error){
                log.error("event=database_connection_failed sqlState={} errorCode={}",error.getSQLState(),error.getErrorCode());
                throw new IllegalStateException("Production PostgreSQL verification failed; SQLState="+error.getSQLState());
            }
        };
    }
}
