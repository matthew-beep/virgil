// The one place that knows how to talk to the backend: base URL, JSON, errors.
//
// Plain TypeScript — no React, no Next, no `process.env`. Configuration is passed
// in, so a React Native app can create its own client (with Expo's streaming
// fetch) and reuse everything in lib/api. See docs/specs/"Frontend Architecture.md".

export type ApiClientOptions = {
  // Backend origin, e.g. "http://localhost:8000". Empty string = same origin.
  baseUrl: string;
  // Defaults to the global fetch. React Native passes one that can stream.
  fetch?: typeof fetch;
};

export type RequestOptions = {
  method?: string;
  // Sent as JSON, except FormData, which goes as multipart (a file upload).
  body?: unknown;
  signal?: AbortSignal;
  // Extra request headers (a job stream's Last-Event-ID).
  headers?: Record<string, string>;
  // Abort after this long. Implemented here rather than with AbortSignal.timeout,
  // which React Native doesn't have.
  timeoutMs?: number;
};

export type ApiClient = {
  // The raw Response, whatever its status — for callers that read non-2xx bodies
  // (health's 503) or stream the body (a job's events).
  request(path: string, options?: RequestOptions): Promise<Response>;
  // Parsed JSON from a 2xx response; anything else throws ApiError.
  json<T>(path: string, options?: RequestOptions): Promise<T>;
  // For 2xx responses with no body (204).
  send(path: string, options?: RequestOptions): Promise<void>;
  // The full URL of a path, for what the browser fetches itself (an <img src>).
  url(path: string): string;
};

// The backend answered with a non-2xx status. `detail` is FastAPI's error message.
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(`HTTP ${status}: ${detail}`);
    this.name = "ApiError";
  }
}

// The backend didn't answer at all.
export class NetworkError extends Error {
  constructor(readonly reason: "timeout" | "unreachable") {
    super(reason === "timeout" ? "Request timed out" : "Backend unreachable");
    this.name = "NetworkError";
  }
}

// Human-readable message for any API or network error.
export function errorText(error: Error): string {
  return error instanceof ApiError ? error.detail : error.message;
}

export function createApiClient({ baseUrl, fetch: fetchImpl = fetch }: ApiClientOptions): ApiClient {
  async function request(path: string, { method = "GET", body, signal, headers, timeoutMs }: RequestOptions = {}) {
    // Without a timeout the caller's signal goes to fetch as it is, so aborting
    // also stops a body that's still streaming (a job's events). With one, a
    // controller combines the two, and its listener on the caller's signal is
    // removed once the response arrives: one per request would otherwise pile
    // up on a signal that's reused (Bugs and Issues F3).
    const controller = timeoutMs === undefined ? undefined : new AbortController();
    const forward = () => controller?.abort();
    if (controller) {
      signal?.addEventListener("abort", forward, { once: true });
      if (signal?.aborted) controller.abort();
    }
    let timedOut = false;
    const timer =
      controller === undefined
        ? undefined
        : setTimeout(() => {
            timedOut = true;
            controller.abort();
          }, timeoutMs);
    // FormData sets its own Content-Type, with the multipart boundary in it.
    const form = typeof FormData !== "undefined" && body instanceof FormData;
    const json = body !== undefined && !form;
    try {
      return await fetchImpl(`${baseUrl}${path}`, {
        method,
        headers: { ...(json ? { "Content-Type": "application/json" } : {}), ...headers },
        body: form ? (body as FormData) : json ? JSON.stringify(body) : undefined,
        signal: controller ? controller.signal : signal,
        cache: "no-store",
      });
    } catch (err) {
      if (timedOut) throw new NetworkError("timeout");
      // The caller aborted (e.g. a stop button): let them see their own AbortError.
      if (signal?.aborted) throw err;
      throw new NetworkError("unreachable");
    } finally {
      // The timeout covers getting a response, not reading a long streamed body.
      clearTimeout(timer);
      signal?.removeEventListener("abort", forward);
    }
  }

  async function checked(path: string, options?: RequestOptions) {
    const res = await request(path, options);
    if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
    return res;
  }

  return {
    request,
    async json<T>(path: string, options?: RequestOptions) {
      return (await (await checked(path, options)).json()) as T;
    },
    async send(path: string, options?: RequestOptions) {
      await checked(path, options);
    },
    url(path: string) {
      return `${baseUrl}${path}`;
    },
  };
}

// Throws ApiError unless the response is 2xx. For callers of `request`.
export async function ensureOk(res: Response): Promise<Response> {
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
  return res;
}

// FastAPI errors are {"detail": "..."} — or, for 422, {"detail": [{msg, loc, ...}]}.
async function errorDetail(res: Response): Promise<string> {
  const text = await res.text();
  try {
    const { detail } = JSON.parse(text);
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg).join("; ");
  } catch {
    // Not JSON — fall through to the raw text.
  }
  return text || res.statusText;
}
