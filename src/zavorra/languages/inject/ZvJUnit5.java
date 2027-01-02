import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import org.junit.platform.engine.DiscoverySelector;
import org.junit.platform.engine.TestExecutionResult;
import org.junit.platform.engine.TestSource;
import org.junit.platform.engine.discovery.DiscoverySelectors;
import org.junit.platform.engine.support.descriptor.ClassSource;
import org.junit.platform.engine.support.descriptor.MethodSource;
import org.junit.platform.launcher.LauncherDiscoveryRequest;
import org.junit.platform.launcher.TestExecutionListener;
import org.junit.platform.launcher.TestIdentifier;
import org.junit.platform.launcher.TestPlan;
import org.junit.platform.launcher.core.LauncherDiscoveryRequestBuilder;
import org.junit.platform.launcher.core.LauncherFactory;

/** Runs some classes with the platform of JUnit 5 and later, which has engines for others too. */
public final class ZvJUnit5 implements TestExecutionListener {
  private final ZvReport report;
  private final Map<String, Long> started = new ConcurrentHashMap<>();
  private TestPlan plan;

  private ZvJUnit5(ZvReport report) {
    this.report = report;
  }

  public static void main(String[] args) throws Exception {
    ZvReport report = new ZvReport(args);
    List<DiscoverySelector> classes = new ArrayList<>();
    List<DiscoverySelector> methods = new ArrayList<>();
    for (String name : report.classes) {
      if (name.contains("#")) {
        for (Method method : ZvReport.methods(name)) {
          methods.add(DiscoverySelectors.selectMethod(method.getDeclaringClass(), method));
        }
      } else {
        classes.add(DiscoverySelectors.selectClass(name));
      }
    }
    if (!methods.isEmpty()) {
      execute(methods, report);
    }
    execute(classes, report);
    report.end();
  }

  private static void execute(List<DiscoverySelector> some, ZvReport report) {
    LauncherDiscoveryRequest request =
        LauncherDiscoveryRequestBuilder.request().selectors(some).build();
    LauncherFactory.create().execute(request, new ZvJUnit5(report));
  }

  @Override
  public void testPlanExecutionStarted(TestPlan plan) {
    this.plan = plan;
  }

  @Override
  public void executionStarted(TestIdentifier test) {
    started.put(test.getUniqueId(), System.nanoTime());
  }

  @Override
  public void executionSkipped(TestIdentifier test, String reason) {
    add(test, "skipped");
  }

  @Override
  public void executionFinished(TestIdentifier test, TestExecutionResult result) {
    boolean failed = result.getStatus() == TestExecutionResult.Status.FAILED;
    if (test.isTest() || failed) {
      boolean passed = result.getStatus() == TestExecutionResult.Status.SUCCESSFUL;
      add(test, failed ? "failed" : passed ? "passed" : "skipped");
    }
  }

  private void add(TestIdentifier test, String status) {
    Long since = started.get(test.getUniqueId());
    report.add(type(test), test.isTest() ? name(test) : "", status, since == null ? 0 : since);
  }

  private String type(TestIdentifier test) {
    Optional<TestIdentifier> each = Optional.of(test);
    while (each.isPresent()) {
      TestSource source = each.get().getSource().orElse(null);
      if (source instanceof ClassSource) {
        return ((ClassSource) source).getClassName();
      }
      each = plan.getParent(each.get());
    }
    TestSource source = test.getSource().orElse(null);
    return source instanceof MethodSource ? ((MethodSource) source).getClassName() : "unknown";
  }

  /** The same names as those of Maven's plugin. */
  private static String name(TestIdentifier test) {
    TestSource source = test.getSource().orElse(null);
    if (!(source instanceof MethodSource)) {
      return test.getDisplayName();
    }
    MethodSource method = (MethodSource) source;
    String given = method.getMethodParameterTypes();
    if (given == null || given.trim().isEmpty()) {
      return method.getMethodName();
    }
    StringBuilder types = new StringBuilder();
    for (String type : given.split(",")) {
      types.append(types.length() > 0 ? "," : "").append(type.substring(type.lastIndexOf('.') + 1));
    }
    String said = test.getLegacyReportingName();
    return test.getDisplayName().equals(said) ? method.getMethodName() + "(" + types + ")" : said;
  }
}
