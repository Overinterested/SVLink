package com.fudan.sdfa.config;

import com.fudan.sdfa.controller.DbnsfpContextController;
import com.fudan.sdfa.controller.ExportController;
import org.springframework.core.MethodParameter;
import org.springframework.http.*;
import org.springframework.http.converter.HttpMessageConverter;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.method.annotation.RequestBodyAdviceAdapter;
import java.io.*;
import java.lang.reflect.Type;

/** Bound these small JSON commands before Jackson allocates their object trees, including chunked requests. */
@ControllerAdvice
public class BoundedContextRequestAdvice extends RequestBodyAdviceAdapter {
    static final int MAX_BYTES=32768;
    @Override public boolean supports(MethodParameter parameter,Type targetType,Class<? extends HttpMessageConverter<?>> converter) {
        return parameter.getContainingClass()==DbnsfpContextController.class||parameter.getContainingClass()==ExportController.class;
    }
    @Override public HttpInputMessage beforeBodyRead(HttpInputMessage message,MethodParameter parameter,Type targetType,Class<? extends HttpMessageConverter<?>> converter) throws IOException {
        if(message.getHeaders().getContentLength()>MAX_BYTES)throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE,"JSON command exceeds 32 KiB");
        byte[] body=message.getBody().readNBytes(MAX_BYTES+1);
        if(body.length>MAX_BYTES)throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE,"JSON command exceeds 32 KiB");
        return new HttpInputMessage(){public HttpHeaders getHeaders(){return message.getHeaders();}public InputStream getBody(){return new ByteArrayInputStream(body);}};
    }
}
