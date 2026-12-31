import java.io.*;
import java.security.Permission;
import java.util.HashSet;

public final class ReadProbe extends SecurityManager {
    private final HashSet<String> seen = new HashSet<>();
    private final PrintStream log;

    private ReadProbe(String dir) throws IOException {
        log = new PrintStream(new FileOutputStream(
            new File(dir, "reads-" +
                java.lang.management.ManagementFactory.getRuntimeMXBean().getName().split("@")[0] + ".txt")), true, "UTF-8");
    }

    public static void premain(String args) throws IOException {
        if (System.getSecurityManager() != null) throw new IllegalStateException();
        System.setSecurityManager(new ReadProbe(args));
    }

    @Override public void checkPermission(Permission permission) {}

    @Override public synchronized void checkRead(String path) {
        if (seen.contains(path)) return;
        for (StackTraceElement frame : Thread.currentThread().getStackTrace()) {
            if (frame.getClassName().equals("java.nio.file.Files") &&
                (frame.getMethodName().equals("newInputStream") ||
                 frame.getMethodName().equals("newByteChannel"))) {
                if (seen.add(path)) log.println(new File(path).getAbsolutePath());
                return;
            }
        }
        for (Class<?> caller : getClassContext()) {
            if (caller == FileInputStream.class || caller == RandomAccessFile.class ||
                caller == java.util.zip.ZipFile.class) {
                if (seen.add(path)) log.println(new File(path).getAbsolutePath());
                return;
            }
        }
    }
}

