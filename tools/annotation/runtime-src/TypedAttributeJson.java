package com.formdev.flatlaf.json;

import java.io.IOException;
import java.io.Reader;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Retain JSON scalar types using the bundled parser's existing grammar. */
public final class TypedAttributeJson {
    private TypedAttributeJson() {}

    public static Object parse(Reader reader) throws IOException {
        Handler handler = new Handler();
        new JsonParser(handler).parse(reader);
        return handler.value;
    }

    private static final class Handler extends JsonHandler<List<Object>, Map<String, Object>> {
        Object value;
        public List<Object> startArray() { return new ArrayList<>(); }
        public Map<String, Object> startObject() { return new LinkedHashMap<>(); }
        public void endNull() { value = null; }
        public void endBoolean(boolean literal) { value = literal; }
        public void endString(String literal) { value = literal; }
        public void endNumber(String literal) { value = new BigDecimal(literal); }
        public void endArray(List<Object> array) { value = array; }
        public void endObject(Map<String, Object> object) { value = object; }
        public void endArrayValue(List<Object> array) { array.add(value); }
        public void endObjectValue(Map<String, Object> object, String name) { object.put(name, value); }
    }
}
