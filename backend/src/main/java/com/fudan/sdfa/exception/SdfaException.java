package com.fudan.sdfa.exception;

public class SdfaException extends RuntimeException {
    public SdfaException(String message) {
        super(message);
    }

    public SdfaException(String message, Throwable cause) {
        super(message, cause);
    }
}
