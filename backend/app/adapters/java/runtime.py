"""Java sources Repo2Prod compiles: a tiny JSON codec, the golden harness and the service.

Generated code sticks to Java 8 APIs so it compiles against whatever release the project
already targets; it needs no dependencies at run time.
"""

JSON_JAVA = r"""/** Minimal JSON reader and writer used by the generated service and its tests. */
public final class Json {
    private final String s;
    private int i;

    private Json(String s) {
        this.s = s;
    }

    /** Parses objects (LinkedHashMap), arrays (ArrayList), strings, numbers, booleans, null. */
    public static Object parse(String text) {
        Json p = new Json(text);
        p.ws();
        Object v = p.value();
        p.ws();
        if (p.i != p.s.length()) {
            throw p.err();
        }
        return v;
    }

    private IllegalArgumentException err() {
        return new IllegalArgumentException("invalid JSON at position " + i);
    }

    private void ws() {
        while (i < s.length() && Character.isWhitespace(s.charAt(i))) {
            i++;
        }
    }

    private void expect(char c) {
        if (i >= s.length() || s.charAt(i) != c) {
            throw err();
        }
        i++;
    }

    private Object value() {
        if (i >= s.length()) {
            throw err();
        }
        char c = s.charAt(i);
        if (c == '{') {
            return object();
        }
        if (c == '[') {
            return array();
        }
        if (c == '"') {
            return string();
        }
        if (s.startsWith("true", i)) {
            i += 4;
            return Boolean.TRUE;
        }
        if (s.startsWith("false", i)) {
            i += 5;
            return Boolean.FALSE;
        }
        if (s.startsWith("null", i)) {
            i += 4;
            return null;
        }
        return number();
    }

    private java.util.Map<String, Object> object() {
        expect('{');
        java.util.Map<String, Object> map = new java.util.LinkedHashMap<String, Object>();
        ws();
        if (i < s.length() && s.charAt(i) == '}') {
            i++;
            return map;
        }
        while (true) {
            ws();
            String key = string();
            ws();
            expect(':');
            ws();
            map.put(key, value());
            ws();
            if (i < s.length() && s.charAt(i) == ',') {
                i++;
                continue;
            }
            expect('}');
            return map;
        }
    }

    private java.util.List<Object> array() {
        expect('[');
        java.util.List<Object> list = new java.util.ArrayList<Object>();
        ws();
        if (i < s.length() && s.charAt(i) == ']') {
            i++;
            return list;
        }
        while (true) {
            ws();
            list.add(value());
            ws();
            if (i < s.length() && s.charAt(i) == ',') {
                i++;
                continue;
            }
            expect(']');
            return list;
        }
    }

    private String string() {
        expect('"');
        StringBuilder b = new StringBuilder();
        while (true) {
            if (i >= s.length()) {
                throw err();
            }
            char c = s.charAt(i++);
            if (c == '"') {
                return b.toString();
            }
            if (c != '\\') {
                b.append(c);
                continue;
            }
            char e = s.charAt(i++);
            switch (e) {
                case 'n': b.append('\n'); break;
                case 't': b.append('\t'); break;
                case 'r': b.append('\r'); break;
                case 'b': b.append('\b'); break;
                case 'f': b.append('\f'); break;
                case 'u':
                    b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                    i += 4;
                    break;
                default: b.append(e);
            }
        }
    }

    private Number number() {
        int start = i;
        while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) {
            i++;
        }
        String t = s.substring(start, i);
        if (t.isEmpty()) {
            throw err();
        }
        if (t.matches("-?\\d+")) {
            try {
                return Long.parseLong(t);
            } catch (NumberFormatException e) {
                return Double.parseDouble(t);
            }
        }
        return Double.parseDouble(t);
    }

    /** Encodes maps, collections, arrays, records, enums, strings, numbers and booleans. */
    public static String write(Object v) {
        StringBuilder b = new StringBuilder();
        write(b, v, 0);
        return b.toString();
    }

    private static void write(StringBuilder b, Object v, int depth) {
        if (depth > 20) {
            throw new IllegalArgumentException("value is nested too deeply");
        }
        if (v == null) {
            b.append("null");
        } else if (v instanceof String || v instanceof Character) {
            quote(b, v.toString());
        } else if (v instanceof Enum) {
            quote(b, ((Enum<?>) v).name());
        } else if (v instanceof Boolean) {
            b.append(v);
        } else if (v instanceof Double || v instanceof Float) {
            double d = ((Number) v).doubleValue();
            if (Double.isNaN(d) || Double.isInfinite(d)) {
                throw new IllegalArgumentException("cannot encode a non-finite number");
            }
            b.append(d);
        } else if (v instanceof Number) {
            b.append(v);
        } else if (v.getClass().isArray()) {
            b.append('[');
            int n = java.lang.reflect.Array.getLength(v);
            for (int k = 0; k < n; k++) {
                if (k > 0) b.append(',');
                write(b, java.lang.reflect.Array.get(v, k), depth + 1);
            }
            b.append(']');
        } else if (v instanceof java.util.Collection) {
            b.append('[');
            boolean first = true;
            for (Object item : (java.util.Collection<?>) v) {
                if (!first) b.append(',');
                first = false;
                write(b, item, depth + 1);
            }
            b.append(']');
        } else if (v instanceof java.util.Map) {
            b.append('{');
            boolean first = true;
            for (java.util.Map.Entry<?, ?> e : ((java.util.Map<?, ?>) v).entrySet()) {
                if (!first) b.append(',');
                first = false;
                quote(b, String.valueOf(e.getKey()));
                b.append(':');
                write(b, e.getValue(), depth + 1);
            }
            b.append('}');
        } else if (v.getClass().getSuperclass() != null
                && v.getClass().getSuperclass().getName().equals("java.lang.Record")) {
            b.append('{');
            try {
                Object[] parts = (Object[]) Class.class.getMethod("getRecordComponents").invoke(v.getClass());
                for (int k = 0; k < parts.length; k++) {
                    if (k > 0) b.append(',');
                    quote(b, (String) parts[k].getClass().getMethod("getName").invoke(parts[k]));
                    b.append(':');
                    java.lang.reflect.Method accessor =
                            (java.lang.reflect.Method) parts[k].getClass().getMethod("getAccessor").invoke(parts[k]);
                    accessor.setAccessible(true);
                    write(b, accessor.invoke(v), depth + 1);
                }
            } catch (ReflectiveOperationException e) {
                throw new IllegalArgumentException("cannot encode record " + v.getClass().getSimpleName());
            }
            b.append('}');
        } else {
            throw new IllegalArgumentException("cannot encode a " + v.getClass().getSimpleName());
        }
    }

    private static void quote(StringBuilder b, String text) {
        b.append('"');
        for (int k = 0; k < text.length(); k++) {
            char c = text.charAt(k);
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        b.append(String.format("\\u%04x", (int) c));
                    } else {
                        b.append(c);
                    }
            }
        }
        b.append('"');
    }

    /** Deep equality of decoded JSON values, allowing floating-point noise in numbers. */
    public static boolean close(Object a, Object b) {
        if (a instanceof Number && b instanceof Number) {
            double x = ((Number) a).doubleValue();
            double y = ((Number) b).doubleValue();
            return Math.abs(x - y) <= 1e-9 * Math.max(1, Math.abs(y));
        }
        if (a instanceof java.util.List && b instanceof java.util.List) {
            java.util.List<?> x = (java.util.List<?>) a;
            java.util.List<?> y = (java.util.List<?>) b;
            if (x.size() != y.size()) return false;
            for (int k = 0; k < x.size(); k++) {
                if (!close(x.get(k), y.get(k))) return false;
            }
            return true;
        }
        if (a instanceof java.util.Map && b instanceof java.util.Map) {
            java.util.Map<?, ?> x = (java.util.Map<?, ?>) a;
            java.util.Map<?, ?> y = (java.util.Map<?, ?>) b;
            if (!x.keySet().equals(y.keySet())) return false;
            for (Object key : y.keySet()) {
                if (!close(x.get(key), y.get(key))) return false;
            }
            return true;
        }
        return a == null ? b == null : a.equals(b);
    }

    // ---- argument conversion for the generated routes and the harness ----
    public static Object arg(java.util.Map<String, Object> body, String name) {
        if (!body.containsKey(name)) {
            throw new IllegalArgumentException("missing field: " + name);
        }
        return body.get(name);
    }

    public static Object convert(Object v, Class<?> t) {
        if (t.isArray()) {
            if (!(v instanceof java.util.List)) {
                throw new IllegalArgumentException("expected an array");
            }
            java.util.List<?> items = (java.util.List<?>) v;
            Object out = java.lang.reflect.Array.newInstance(t.getComponentType(), items.size());
            for (int k = 0; k < items.size(); k++) {
                java.lang.reflect.Array.set(out, k, convert(items.get(k), t.getComponentType()));
            }
            return out;
        }
        if (t == String.class) {
            if (!(v instanceof String)) throw new IllegalArgumentException("expected a string");
            return v;
        }
        if (t == boolean.class || t == Boolean.class) {
            if (!(v instanceof Boolean)) throw new IllegalArgumentException("expected a boolean");
            return v;
        }
        if (!(v instanceof Number)) {
            throw new IllegalArgumentException("expected a number");
        }
        Number n = (Number) v;
        if (t == int.class || t == Integer.class) return n.intValue();
        if (t == long.class || t == Long.class) return n.longValue();
        if (t == short.class || t == Short.class) return n.shortValue();
        if (t == byte.class || t == Byte.class) return n.byteValue();
        if (t == float.class || t == Float.class) return n.floatValue();
        return n.doubleValue();
    }
}
"""

HARNESS_JAVA = r"""import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Repo2Prod golden harness: lists public static methods and records their outputs. */
public class R2PHarness {
    public static void main(String[] args) throws Exception {
        String text = new String(Files.readAllBytes(Paths.get(args[1])), StandardCharsets.UTF_8);
        String out = args[0].equals("list") ? list(text.split("\n")) : run(text);
        Files.write(Paths.get(args[2]), out.getBytes(StandardCharsets.UTF_8));
        System.exit(0);
    }

    static String type(Class<?> c) {
        return c.isArray() ? type(c.getComponentType()) + "[]" : c.getName();
    }

    static String list(String[] classes) {
        List<Object> out = new ArrayList<Object>();
        for (String name : classes) {
            name = name.trim();
            if (name.isEmpty()) continue;
            Class<?> c;
            try {
                c = Class.forName(name, false, R2PHarness.class.getClassLoader());
            } catch (Throwable t) {
                Map<String, Object> m = new LinkedHashMap<String, Object>();
                m.put("class", name);
                m.put("error", t.toString());
                out.add(m);
                continue;
            }
            if (!Modifier.isPublic(c.getModifiers()) || c.isInterface() || c.isAnnotation()) continue;
            Method[] methods = c.getDeclaredMethods();
            Arrays.sort(methods, new Comparator<Method>() {
                public int compare(Method a, Method b) { return a.getName().compareTo(b.getName()); }
            });
            Map<String, Integer> counts = new HashMap<String, Integer>();
            for (Method m : methods) {
                Integer n = counts.get(m.getName());
                counts.put(m.getName(), n == null ? 1 : n + 1);
            }
            for (Method m : methods) {
                int mod = m.getModifiers();
                if (!Modifier.isPublic(mod) || !Modifier.isStatic(mod) || m.isSynthetic() || m.isBridge()) continue;
                if (m.getName().equals("main")) continue;
                Map<String, Object> item = new LinkedHashMap<String, Object>();
                item.put("class", name);
                item.put("name", m.getName());
                item.put("overloaded", counts.get(m.getName()) > 1);
                item.put("returns", type(m.getReturnType()));
                List<Object> params = new ArrayList<Object>();
                Parameter[] ps = m.getParameters();
                for (int k = 0; k < ps.length; k++) {
                    Map<String, Object> p = new LinkedHashMap<String, Object>();
                    p.put("name", ps[k].isNamePresent() ? ps[k].getName() : "arg" + k);
                    p.put("type", type(ps[k].getType()));
                    params.add(p);
                }
                item.put("params", params);
                out.add(item);
            }
        }
        return Json.write(out);
    }

    @SuppressWarnings("unchecked")
    static String run(String text) {
        List<Object> out = new ArrayList<Object>();
        for (Object o : (List<Object>) Json.parse(text)) {
            Map<String, Object> c = (Map<String, Object>) o;
            Map<String, Object> rec = new LinkedHashMap<String, Object>();
            rec.put("i", c.get("i"));
            try {
                Class<?> cls = Class.forName((String) c.get("module"));
                Method method = null;
                for (Method m : cls.getMethods()) {
                    if (m.getName().equals(c.get("func")) && Modifier.isStatic(m.getModifiers())) method = m;
                }
                if (method == null) throw new NoSuchMethodException((String) c.get("func"));
                String first = Json.write(call(method, c));
                String second = Json.write(call(method, c));
                rec.put("ok", true);
                rec.put("result", Json.parse(first));
                rec.put("deterministic", first.equals(second));
            } catch (InvocationTargetException e) {
                Throwable cause = e.getCause();
                rec.put("ok", false);
                rec.put("error", cause.getClass().getSimpleName());
                rec.put("message", String.valueOf(cause.getMessage()));
                if (cause instanceof Error) rec.put("crashed", true);
            } catch (Throwable t) {
                rec.put("ok", false);
                rec.put("crashed", true);
                rec.put("error", t.getClass().getSimpleName());
                rec.put("message", String.valueOf(t.getMessage()));
            }
            out.add(rec);
        }
        return Json.write(out);
    }

    @SuppressWarnings("unchecked")
    static Object call(Method m, Map<String, Object> c) throws Exception {
        Map<String, Object> args = (Map<String, Object>) c.get("args");
        List<Object> order = (List<Object>) c.get("order");
        Class<?>[] types = m.getParameterTypes();
        Object[] values = new Object[types.length];
        for (int k = 0; k < types.length; k++) {
            values[k] = Json.convert(args.get((String) order.get(k)), types[k]);
        }
        return m.invoke(null, values);
    }
}
"""

API_SERVER_JAVA = """__PACKAGE__import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.Executors;

/**
 * HTTP API generated by Repo2Prod. JDK only (com.sun.net.httpserver), no dependencies.
 * Each route calls one method from the original code with the JSON body as arguments.
 */
public final class ApiServer {
    interface Route {
        Object call(Map<String, Object> body) throws Exception;
    }

    static final Map<String, Route> ROUTES = new LinkedHashMap<String, Route>();
    private static final int MAX_BODY = 1_000_000;

    static {
__ROUTES__
    }

    private ApiServer() {
    }

    @SuppressWarnings("unchecked")
    static void handle(HttpExchange ex) throws IOException {
        try {
            String path = ex.getRequestURI().getPath();
            if (path.equals("/health")) {
                send(ex, 200, "{\\"status\\":\\"ok\\"}");
                return;
            }
            Route route = ROUTES.get(path);
            if (route == null) {
                send(ex, 404, error("not found"));
                return;
            }
            if (!ex.getRequestMethod().equals("POST")) {
                send(ex, 405, error("use POST with a JSON body"));
                return;
            }
            Object body;
            try {
                String text = read(ex.getRequestBody());
                body = Json.parse(text.trim().isEmpty() ? "{}" : text);
            } catch (RuntimeException e) {
                body = null;
            }
            if (!(body instanceof Map)) {
                send(ex, 400, error("the body must be a JSON object"));
                return;
            }
            try {
                Map<String, Object> out = new LinkedHashMap<String, Object>();
                out.put("result", route.call((Map<String, Object>) body));
                send(ex, 200, Json.write(out));
            } catch (Exception e) {
                send(ex, 400, error(e.getMessage() != null ? e.getMessage() : e.toString()));
            }
        } finally {
            ex.close();
        }
    }

    static String error(String message) {
        Map<String, Object> m = new LinkedHashMap<String, Object>();
        m.put("error", message);
        return Json.write(m);
    }

    static String read(InputStream in) throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        int n;
        while ((n = in.read(chunk)) > 0) {
            buf.write(chunk, 0, n);
            if (buf.size() > MAX_BODY) {
                throw new IllegalArgumentException("body too large");
            }
        }
        return new String(buf.toByteArray(), StandardCharsets.UTF_8);
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        OutputStream os = ex.getResponseBody();
        os.write(bytes);
        os.close();
    }

    /** Starts the server; port 0 picks a free port (used by the tests). */
    public static HttpServer start(int port) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress(port), 0);
        server.createContext("/", ApiServer::handle);
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
        return server;
    }

    public static void main(String[] args) throws IOException {
        String port = System.getenv("PORT");
        HttpServer server = start(port == null || port.isEmpty() ? 8080 : Integer.parseInt(port));
        System.out.println("listening on :" + server.getAddress().getPort());
    }
}
"""

GOLDEN_TEST_JAVA = """__PACKAGE__import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/**
 * Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL code.
 * Do not edit these to make them pass; fix the code instead.
 */
class Repo2ProdGoldenTest {
    static void assertClose(Object actual, String expected) {
        String got = Json.write(actual);
        assertTrue(Json.close(Json.parse(got), Json.parse(expected)), "got " + got + ", want " + expected);
    }

__TESTS__}
"""

API_TEST_JAVA = """__PACKAGE__import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** API tests generated by Repo2Prod. */
class ApiServerTest {
    static HttpServer server;
    static String base;

    static final class Response {
        final int status;
        final String body;

        Response(int status, String body) {
            this.status = status;
            this.body = body;
        }
    }

    @BeforeAll
    static void start() throws IOException {
        server = ApiServer.start(0);
        base = "http://127.0.0.1:" + server.getAddress().getPort();
    }

    @AfterAll
    static void stop() {
        server.stop(0);
    }

    static Response call(String method, String path, String body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection(Proxy.NO_PROXY);
        c.setRequestMethod(method);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            OutputStream os = c.getOutputStream();
            os.write(body.getBytes(StandardCharsets.UTF_8));
            os.close();
        }
        int status = c.getResponseCode();
        InputStream in = status < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        if (in != null) {
            byte[] chunk = new byte[4096];
            int n;
            while ((n = in.read(chunk)) > 0) {
                buf.write(chunk, 0, n);
            }
        }
        return new Response(status, new String(buf.toByteArray(), StandardCharsets.UTF_8));
    }

    @Test
    void healthAnswersOk() throws IOException {
        Response r = call("GET", "/health", null);
        assertEquals(200, r.status);
        assertEquals("ok", ((Map<?, ?>) Json.parse(r.body)).get("status"));
    }

    @Test
    void unknownRouteIs404() throws IOException {
        assertEquals(404, call("POST", "/run/does-not-exist", "{}").status);
    }

__TESTS__}
"""
