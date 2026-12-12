/**
 * Shares one in-flight attempt per key between every caller, and remembers it
 * while its result is final. Non-final results and errors are forgotten so the
 * next caller tries again.
 */
export function oncePerKey<T>(
  run: (key: string) => Promise<T>,
  isFinal: (result: T) => boolean,
): { get(key: string): Promise<T>; forget(key: string): void } {
  const attempts = new Map<string, Promise<T>>();

  function forget(key: string, attempt?: Promise<T>) {
    // Only drop the attempt we were asked about, never a newer one.
    if (!attempt || attempts.get(key) === attempt) attempts.delete(key);
  }

  return {
    get(key) {
      const existing = attempts.get(key);
      if (existing) return existing;

      const attempt = run(key);
      attempts.set(key, attempt);
      attempt.then(
        (result) => {
          if (!isFinal(result)) forget(key, attempt);
        },
        () => forget(key, attempt),
      );
      return attempt;
    },
    forget: (key) => forget(key),
  };
}
