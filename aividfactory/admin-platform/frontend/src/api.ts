// REST 客户端 + SSE 订阅。仅访问 127.0.0.1。

export interface ApiResponse<T = unknown> {
  ok: boolean;
  data?: T;
  error?: { code: string; message: string; detail: Record<string, unknown> };
  request_id: string;
}

const API_BASE = (import.meta.env?.VITE_API_URL ?? 'http://127.0.0.1:9011') as string;

export async function api<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<ApiResponse<T>> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> | undefined),
  };
  try {
    const res = await fetch(`${API_BASE}/api${path}`, { ...options, headers });
    if (!res.ok) {
      return { ok: false, error: { code: `HTTP_${res.status}`, message: res.statusText, detail: {} }, request_id: '' };
    }
    return (await res.json()) as ApiResponse<T>;
  } catch (e) {
    return {
      ok: false,
      error: { code: 'NETWORK', message: e instanceof Error ? e.message : String(e), detail: {} },
      request_id: '',
    };
  }
}

export interface SseHandlers {
  onEvent: (type: string, data: unknown) => void;
  onStatus?: (connected: boolean) => void;
}

// 断线重连 + Last-Event-ID 续传（NFR-02）
export function subscribeEvents(projectId: string | null, handlers: SseHandlers): () => void {
  let source: EventSource | null = null;
  let stopped = false;
  let lastId = 0;

  const connect = (): void => {
    if (stopped) return;
    // projectId 为 null 时必须省略参数（让后端按 None 全局组订阅），传空串会收不到事件
    const url = projectId
      ? `${API_BASE}/api/events?project_id=${encodeURIComponent(projectId)}&Last-Event-ID=${lastId}`
      : `${API_BASE}/api/events?Last-Event-ID=${lastId}`;
    source = new EventSource(url);
    source.onopen = () => handlers.onStatus?.(true);
    source.onerror = () => {
      handlers.onStatus?.(false);
      source?.close();
      if (!stopped) setTimeout(connect, 3000);
    };
    const types = [
      'queue.progress', 'shot.done', 'shot.failed', 'shot.retried',
      'stage.changed', 'gate.blocked', 'gate.passed', 'snapshot.created',
      'output.archived', 'ops.health', 'ops.purge',
      'rerun.started', 'rerun.progress', 'rerun.completed', 'rerun.failed',
    ];
    types.forEach((type) => {
      source?.addEventListener(type, (e: MessageEvent) => {
        const id = Number((e as MessageEvent & { lastEventId?: string }).lastEventId);
        if (!Number.isNaN(id)) lastId = id;
        handlers.onEvent(type, JSON.parse(e.data));
      });
    });
  };
  connect();
  return () => {
    stopped = true;
    source?.close();
  };
}
