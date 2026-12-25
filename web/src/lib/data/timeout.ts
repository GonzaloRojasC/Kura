/** Rejects when `work` takes longer than `ms`. The work itself is not cancelled. */
export function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Timed out")), ms);
    work.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}
