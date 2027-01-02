import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

/**
 * Compiles what each line asks for, and answers with the errors as Maven writes them, or with null
 * when it cannot say.
 */
public final class ZvJavac {
  public static void main(String[] args) throws IOException {
    PrintStream out = new PrintStream(new FileOutputStream(FileDescriptor.out), true, "UTF-8");
    System.setOut(System.err); // an annotation processor can write there
    JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
    Map<List<String>, StandardJavaFileManager> managers = new HashMap<>();
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
    String line;
    while ((line = in.readLine()) != null) {
      List<String> asked = Arrays.asList(line.split("\u001f", -1));
      int end = asked.indexOf("--");
      List<String> options = asked.subList(0, end);
      DiagnosticCollector<JavaFileObject> said = new DiagnosticCollector<>();
      StandardJavaFileManager files = managers.get(options);
      if (files == null) {
        files = compiler.getStandardFileManager(null, Locale.ROOT, null);
        if (options.stream().noneMatch(option -> option.startsWith("--patch-module"))) {
          managers.put(options, files); // one that has had that option does not take it again
        }
      }
      StringBuilder answer = new StringBuilder("[");
      boolean fine;
      try {
        fine = compiler.getTask(null, files, said, options, null,
            files.getJavaFileObjectsFromStrings(asked.subList(end + 1, asked.size()))).call();
      } catch (RuntimeException e) { // not about the code
        e.printStackTrace();
        out.println("null");
        continue;
      }
      for (Diagnostic<? extends JavaFileObject> each : said.getDiagnostics()) {
        if (each.getKind() == Diagnostic.Kind.ERROR) {
          String where = each.getSource() == null ? "" : each.getSource().getName()
              + ":[" + each.getLineNumber() + "," + each.getColumnNumber() + "] ";
          add(answer, "[ERROR] " + where + each.getMessage(Locale.ROOT));
          fine = false;
        }
      }
      if (!fine) {
        add(answer, "[ERROR] COMPILATION ERROR");
      }
      out.println(answer.append("]"));
    }
  }

  private static void add(StringBuilder answer, String text) {
    answer.append(answer.length() > 1 ? ",\"" : "\"");
    for (char c : text.toCharArray()) {
      if (c < ' ' || c > '~' || c == '"' || c == '\\') {
        answer.append(String.format("\\u%04x", (int) c));
      } else {
        answer.append(c);
      }
    }
    answer.append('"');
  }
}
