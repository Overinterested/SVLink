package com.fudan.sdfa.config;
import org.junit.jupiter.api.Test;
import org.springframework.http.*;
import org.springframework.web.server.ResponseStatusException;
import java.io.*;
import static org.junit.jupiter.api.Assertions.*;
class BoundedContextRequestAdviceTest {
    @Test void rejectsOversizedChunkedBodyBeforeParsing() throws Exception {
        var advice=new BoundedContextRequestAdvice();
        HttpInputMessage chunked=new HttpInputMessage(){public HttpHeaders getHeaders(){return new HttpHeaders();}public InputStream getBody(){return new ByteArrayInputStream(new byte[32769]);}};
        assertEquals(413,assertThrows(ResponseStatusException.class,()->advice.beforeBodyRead(chunked,null,null,null)).getStatusCode().value());
        HttpInputMessage small=new HttpInputMessage(){public HttpHeaders getHeaders(){return new HttpHeaders();}public InputStream getBody(){return new ByteArrayInputStream("{}".getBytes());}};
        assertEquals("{}",new String(advice.beforeBodyRead(small,null,null,null).getBody().readAllBytes()));
    }
}
