import java.io.IOException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Writes how the tests went as Maven does: a file for each class. */
final class ZvReport {
  final List<String> classes;
  private final Path folder;
  private final boolean stop;
  private final Map<String, StringBuilder> cases = new TreeMap<>();
  private boolean failed;

  /** What the command line has: a folder, whether to stop, a file with the classes, a timeout. */
  ZvReport(String[] args) throws IOException {
    folder = Paths.get(args[0]);
    stop = args[1].equals("stop");
    classes = new ArrayList<>(Files.readAllLines(Paths.get(args[2]), StandardCharsets.UTF_8));
    for (String arg : args) {
      if (arg.startsWith("-Dsurefire.timeout=")) {
        endAfter(1000L * Long.parseLong(arg.substring(arg.indexOf('=') + 1)));
      }
    }
  }

  private void endAfter(long time) {
    Thread thread = new Thread(() -> {
      try {
        Thread.sleep(time);
      } catch (InterruptedException e) {
        return;
      }
      failed = true;
      end();
    });
    thread.setDaemon(true);
    thread.start();
  }

  static Class<?> load(String name) throws ClassNotFoundException {
    return Class.forName(name, false, ClassLoader.getSystemClassLoader());
  }

  /** What "a.Class#method" can be: more than one when the method has that name for more types. */
  static List<Method> methods(String name) {
    List<Method> found = new ArrayList<>();
    int at = name.indexOf('#');
    try {
      Class<?> type = load(name.substring(0, at));
      if (!Modifier.isAbstract(type.getModifiers())) {
        for (Method method : type.getDeclaredMethods()) {
          if (method.getName().equals(name.substring(at + 1)) && !method.isSynthetic()) {
            found.add(method);
          }
        }
      }
    } catch (ClassNotFoundException | LinkageError e) {
      return found; // the whole class will say it
    }
    return found;
  }

  /** `status` is "passed", "failed" or "skipped". */
  synchronized void add(String type, String name, String status, long started) {
    int inner = type.indexOf('$');
    StringBuilder mine = cases.computeIfAbsent(
        inner < 0 ? type : type.substring(0, inner), key -> new StringBuilder());
    double seconds = started == 0 ? 0 : (System.nanoTime() - started) / 1e9;
    mine.append("<testcase classname=\"").append(safe(type)).append("\" name=\"")
        .append(safe(name)).append("\" time=\"").append(seconds).append("\">")
        .append(status.equals("failed") ? "<failure/>" : "")
        .append(status.equals("skipped") ? "<skipped/>" : "").append("</testcase>\n");
    if (status.equals("failed")) {
      failed = true;
      if (stop) {
        end();
      }
    }
  }

  /** Nothing that a test has left behind can go on after this. */
  synchronized void end() {
    try {
      Files.createDirectories(folder);
      for (Map.Entry<String, StringBuilder> each : cases.entrySet()) {
        String text = "<testsuite name=\"" + safe(each.getKey()) + "\">\n" + each.getValue()
            + "</testsuite>\n";
        Files.write(folder.resolve("TEST-" + each.getKey() + ".xml"),
            text.getBytes(StandardCharsets.UTF_8));
      }
    } catch (IOException e) {
      e.printStackTrace();
      failed = true;
    }
    System.out.flush();
    System.err.flush();
    Runtime.getRuntime().halt(failed ? 1 : 0);
  }

  private static String safe(String text) {
    StringBuilder out = new StringBuilder();
    for (int i = 0; i < text.length(); i++) {
      char c = text.charAt(i);
      if (c == '<' || c == '&' || c == '"' || c == '>' || c == '\n' || c == '\t' || c == '\r') {
        out.append("&#").append((int) c).append(';');
      } else if (c < ' ' || Character.isSurrogate(c) || c > '\ufffd') {
        out.append('?');
      } else {
        out.append(c);
      }
    }
    return out.toString();
  }
}
