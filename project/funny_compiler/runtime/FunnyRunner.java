import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.Arrays;

public final class FunnyRunner {
    private FunnyRunner() { }

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            throw new IllegalArgumentException("Usage: FunnyRunner <class> <function> [arguments...]");
        }
        Class<?> module = Class.forName(args[0]);
        String function = args[1];
        Method selected = null;
        int supplied = args.length - 2;
        for (Method method : module.getDeclaredMethods()) {
            if (method.getName().equals(function)
                    && Modifier.isPublic(method.getModifiers())
                    && Modifier.isStatic(method.getModifiers())
                    && method.getParameterTypes().length == supplied) {
                selected = method;
                break;
            }
        }
        if (selected == null) {
            throw new NoSuchMethodException("Function not found or wrong argument count: " + function);
        }

        Class<?>[] types = selected.getParameterTypes();
        Object[] values = new Object[types.length];
        for (int i = 0; i < types.length; i++) {
            String raw = args[i + 2];
            if (types[i] == int.class) {
                values[i] = Integer.valueOf(raw);
            } else if (types[i] == boolean.class) {
                if (!"true".equals(raw) && !"false".equals(raw)) {
                    throw new IllegalArgumentException("Boolean argument must be true or false: " + raw);
                }
                values[i] = Boolean.valueOf(raw);
            } else if (types[i] == ImmutableIntArray.class) {
                if (raw.isEmpty()) {
                    values[i] = ImmutableIntArray.of();
                } else {
                    String[] items = raw.split(",");
                    int[] ints = new int[items.length];
                    for (int j = 0; j < items.length; j++) ints[j] = Integer.parseInt(items[j].trim());
                    values[i] = ImmutableIntArray.copyOf(ints);
                }
            } else {
                throw new IllegalArgumentException("Unsupported CLI argument type: " + types[i]);
            }
        }

        try {
            Object result = selected.invoke(null, values);
            if (result instanceof int[]) {
                System.out.println(Arrays.toString((int[]) result));
            } else if (result != null) {
                System.out.println(result);
            }
        } catch (InvocationTargetException ex) {
            Throwable cause = ex.getCause();
            if (cause instanceof Exception) throw (Exception) cause;
            if (cause instanceof Error) throw (Error) cause;
            throw ex;
        }
    }
}
