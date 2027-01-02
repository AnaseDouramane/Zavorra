import org.junit.runner.Description;
import org.junit.runner.JUnitCore;
import org.junit.runner.Request;
import org.junit.runner.manipulation.Filter;
import org.junit.runner.notification.Failure;
import org.junit.runner.notification.RunListener;

/** Runs some classes with JUnit 4. */
public final class ZvJUnit4 extends RunListener {
  private final ZvReport report;
  private final String type;
  private String status = "passed";
  private long started;

  private ZvJUnit4(ZvReport report, String type) {
    this.report = report;
    this.type = type;
  }

  public static void main(String[] args) throws Exception {
    ZvReport report = new ZvReport(args);
    for (String name : report.classes) {
      int method = name.indexOf('#');
      String type = method < 0 ? name : name.substring(0, method);
      Request request = Request.aClass(ZvReport.load(type));
      JUnitCore core = new JUnitCore();
      core.addListener(new ZvJUnit4(report, type.replaceAll("\\$.*", "")));
      core.run(method < 0 ? request : request.filterWith(new Named(name.substring(method + 1))));
    }
    report.end();
  }

  @Override
  public void testStarted(Description test) {
    status = "passed";
    started = System.nanoTime();
  }

  @Override
  public void testFailure(Failure failure) {
    Description test = failure.getDescription();
    if (test.isTest()) {
      status = "failed";
    }
    if (!test.isTest() || started == 0) { // of a class, before any of its tests
      add(test, "failed");
    }
  }

  @Override
  public void testAssumptionFailure(Failure failure) {
    status = "skipped";
  }

  @Override
  public void testIgnored(Description test) {
    add(test, "skipped");
  }

  @Override
  public void testFinished(Description test) {
    add(test, status);
  }

  private void add(Description test, String status) {
    String name = test.getMethodName();
    String from = test.getClassName();
    boolean nested = from != null && from.startsWith(type + "$");
    report.add(nested ? from : type, name == null ? "" : name, status, started);
  }

  /** Only the tests of a method. */
  private static final class Named extends Filter {
    private final String name;

    Named(String name) {
      this.name = name;
    }

    @Override
    public boolean shouldRun(Description test) {
      String method = test.getMethodName();
      if (test.isTest() && method != null) {
        return method.equals(name) || method.startsWith(name + "[");
      }
      return test.getChildren().stream().anyMatch(this::shouldRun);
    }

    @Override
    public String describe() {
      return name;
    }
  }
}
