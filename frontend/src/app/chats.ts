import { Injectable, computed, inject, signal } from '@angular/core';
import { Gateway, GatewayError } from './gateway';
import { load, save } from './storage';
import { splitThinking } from './text';

export interface Message {
  role: 'user' | 'assistant';
  content: string;
  reasoning?: string;
  model?: string;
  note?: string;
  error?: string;
}

export interface Chat {
  id: string;
  title: string;
  messages: Message[];
}

export interface Settings {
  system: string;
  temperature: string;
}

/** Conversazioni (salvate nel browser) e generazione delle risposte. */
@Injectable({ providedIn: 'root' })
export class Chats {
  private readonly gateway = inject(Gateway);

  readonly list = signal<Chat[]>(load('chats', []));
  readonly currentId = signal<string | null>(this.list()[0]?.id ?? null);
  readonly messages = computed(
    () => this.list().find((c) => c.id === this.currentId())?.messages ?? [],
  );
  readonly settings = signal<Settings>(load('settings', { system: '', temperature: '' }));
  /** Conversazione in cui il modello sta scrivendo. */
  readonly runningId = signal<string | null>(null);

  private abort?: AbortController;

  send(text: string, model: string): Promise<void> {
    const id = this.currentId() ?? Date.now().toString(36);
    const chat = this.list().find((c) => c.id === id) ?? { id, title: text.slice(0, 60), messages: [] };
    const updated = { ...chat, messages: [...chat.messages, { role: 'user' as const, content: text }] };
    this.list.update((list) => [updated, ...list.filter((c) => c.id !== id)]);
    this.currentId.set(id);
    return this.generate(id, model);
  }

  regenerate(model: string): Promise<void> {
    const id = this.currentId();
    if (!id || this.runningId()) return Promise.resolve();
    this.setMessages(id, (messages) => messages.slice(0, -1));
    return this.generate(id, model);
  }

  stop(): void {
    this.abort?.abort();
  }

  remove(id: string): void {
    if (this.runningId() === id) this.stop();
    this.list.update((list) => list.filter((c) => c.id !== id));
    if (this.currentId() === id) this.currentId.set(null);
    save('chats', this.list());
  }

  saveSettings(settings: Settings): void {
    this.settings.set(settings);
    save('settings', settings);
  }

  private async generate(id: string, model: string): Promise<void> {
    const { system, temperature } = this.settings();
    const history = (this.list().find((c) => c.id === id)?.messages ?? [])
      .map((m) => ({
        role: m.role as string,
        content: m.role === 'assistant' ? splitThinking(m.content).text : m.content,
      }))
      .filter((m) => m.content);
    if (system.trim()) history.unshift({ role: 'system', content: system.trim() });

    let answer: Message = {
      role: 'assistant', content: '', reasoning: '', model: model.slice(model.indexOf(':') + 1),
    };
    const update = (change: Partial<Message>) => {
      answer = { ...answer, ...change };
      this.setMessages(id, (messages) => [...messages.slice(0, -1), answer]);
    };
    this.setMessages(id, (messages) => [...messages, answer]);
    save('chats', this.list());

    this.abort = new AbortController();
    this.runningId.set(id);
    try {
      const body = {
        model,
        messages: history,
        ...(temperature === '' ? {} : { temperature: Number(temperature) }),
      };
      for await (const part of this.gateway.chat(body, this.abort.signal)) {
        update({
          content: answer.content + part.content,
          reasoning: answer.reasoning + part.reasoning,
          ...(part.truncated ? { note: 'Risposta troncata: raggiunto il limite di lunghezza.' } : {}),
        });
      }
      if (!answer.content.trim() && !answer.reasoning?.trim()) {
        update({ error: 'Il modello non ha scritto nulla.' });
      }
    } catch (err) {
      if ((err as Error).name === 'AbortError') update({ note: 'Interrotta.' });
      else if (err instanceof GatewayError) update({ error: err.message });
      else update({ error: 'Connessione interrotta: la risposta è incompleta.' });
    } finally {
      this.runningId.set(null);
      save('chats', this.list());
    }
  }

  private setMessages(id: string, change: (messages: Message[]) => Message[]): void {
    this.list.update((list) =>
      list.map((c) => (c.id === id ? { ...c, messages: change(c.messages) } : c)),
    );
  }
}
