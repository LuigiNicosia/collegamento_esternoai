import { Injectable, signal } from '@angular/core';
import { load, save } from './storage';

export interface Engine {
  id: string;
  name: string;
  online: boolean;
  error: string | null;
  models: string[];
  /** Risponde, anche se rifiuta la chiave. */
  reachable: boolean;
  /** Spento, ma il gateway può accenderlo. */
  can_start: boolean;
  catalog: { id: string; name: string }[];
  /** Modelli in memoria; null se il motore li gestisce da sé. */
  loaded: string[] | null;
}

export interface LoadState {
  status: 'idle' | 'loading' | 'ready' | 'error';
  engine: string | null;
  model: string | null;
  step: string;
  error: string | null;
}

export interface StreamPart {
  content: string;
  reasoning: string;
  truncated: boolean;
}

export class GatewayError extends Error {
  constructor(message: string, readonly status = 0) {
    super(message);
  }
}

/** Chiamate al gateway FastAPI. */
@Injectable({ providedIn: 'root' })
export class Gateway {
  readonly key = signal(load('key', ''));

  setKey(key: string): void {
    this.key.set(key);
    save('key', key);
  }

  async engines(key = this.key()): Promise<Engine[]> {
    const res = await this.request('/api/engines', key);
    const data = (await res.json()) as { default_engine: string; engines: Engine[] };
    // il motore predefinito per primo
    return data.engines.sort(
      (a, b) => Number(b.id === data.default_engine) - Number(a.id === data.default_engine),
    );
  }

  async loadState(): Promise<LoadState> {
    return (await this.request('/api/load', this.key())).json();
  }

  /** Con model null accende solo il motore. Risponde subito: seguire con loadState(). */
  async load(engine: string, model: string | null): Promise<LoadState> {
    const body = JSON.stringify({ engine, model });
    return (await this.request('/api/load', this.key(), { method: 'POST', body })).json();
  }

  async *chat(body: object, signal: AbortSignal): AsyncGenerator<StreamPart> {
    const res = await this.request('/v1/chat/completions', this.key(), {
      method: 'POST',
      body: JSON.stringify({ ...body, stream: true }),
      signal,
    });
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      buffer += done ? decoder.decode() + '\n' : decoder.decode(value, { stream: true });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop()!;
      for (const line of lines) {
        const part = parseLine(line);
        if (part) yield part;
      }
      if (done) return;
    }
  }

  private async request(path: string, key: string, init: RequestInit = {}): Promise<Response> {
    let res: Response;
    try {
      res = await fetch(path, {
        ...init,
        headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
      });
    } catch (err) {
      if ((err as Error).name === 'AbortError') throw err;
      throw new GatewayError('Il gateway non risponde. Controlla che il PC di casa sia acceso e che Tailscale sia attivo.');
    }
    if (res.ok) return res;
    const data = await res.json().catch(() => null);
    const detail = data?.error?.message ?? data?.error ?? data?.detail;
    throw new GatewayError(typeof detail === 'string' ? detail : `Errore ${res.status}`, res.status);
  }
}

/** Una riga dello stream SSE; null se non contiene testo da mostrare. */
export function parseLine(line: string): StreamPart | null {
  if (!line.startsWith('data:')) return null;
  let data;
  try {
    data = JSON.parse(line.slice(5));
  } catch {
    return null; // [DONE] o riga non JSON
  }
  if (data?.error) throw new GatewayError(data.error.message ?? String(data.error), 502);
  const choice = data?.choices?.[0];
  if (!choice) return null;
  return {
    content: choice.delta?.content ?? '',
    reasoning: choice.delta?.reasoning_content ?? choice.delta?.reasoning ?? '',
    truncated: choice.finish_reason === 'length',
  };
}
