export class SubmissionUnknownError extends Error {}

/** Only read back an uncertain submission. Never repeat a request that charges credits. */
export async function submitWithRecovery<T>(options: {
  submit: () => Promise<T>;
  read: () => Promise<T>;
  accepted: (result: T) => boolean;
  wait?: () => Promise<void>;
}): Promise<T> {
  try {
    return await options.submit();
  } catch (error) {
    if (!isConnectionError(error)) throw error;
    const wait = options.wait ?? (() => new Promise<void>(resolve => setTimeout(resolve, 1500)));
    for (let attempt = 0; attempt < 5; attempt++) {
      await wait();
      try {
        const result = await options.read();
        if (options.accepted(result)) return result;
      } catch (readError) {
        if (!isConnectionError(readError)) throw readError;
      }
    }
    throw new SubmissionUnknownError("Mất kết nối với máy chủ sáng tác. Yêu cầu có thể đã được tiếp nhận; hãy chờ kết nối trở lại để kiểm tra tác phẩm trước khi thử lại.");
  }
}

export function isConnectionError(error: unknown): boolean {
  if (error instanceof TypeError) return true;
  if (typeof error !== "object" || error === null || !("status" in error)) return false;
  return [502, 503, 504, 520, 521, 522, 523, 524, 530].includes(Number(error.status));
}
