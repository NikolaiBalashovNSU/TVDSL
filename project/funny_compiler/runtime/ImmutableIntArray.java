import java.util.Arrays;

/** Immutable one-dimensional Funny integer array. */
public final class ImmutableIntArray {
    private final int[] data;

    private ImmutableIntArray(int[] data) {
        this.data = data;
    }

    public int length() {
        return data.length;
    }

    public int get(int idx) {
        if (idx < 0 || idx >= data.length) {
            throw new ArrayIndexOutOfBoundsException(idx);
        }
        return data[idx];
    }

    public ImmutableIntArray with(int idx, int value) {
        if (idx < 0) {
            throw new ArrayIndexOutOfBoundsException(idx);
        }
        int newLength = Math.max(data.length, idx + 1);
        int[] copy = Arrays.copyOf(data, newLength);
        copy[idx] = value;
        return new ImmutableIntArray(copy);
    }

    public static ImmutableIntArray of(int... elems) {
        return new ImmutableIntArray(Arrays.copyOf(elems, elems.length));
    }

    public static ImmutableIntArray copyOf(int[] src) {
        return new ImmutableIntArray(Arrays.copyOf(src, src.length));
    }

    @Override
    public String toString() {
        return Arrays.toString(data);
    }
}
