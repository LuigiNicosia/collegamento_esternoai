import { Component, ElementRef, afterRenderEffect, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { Chat, Chats } from './chats';
import { Engine, Gateway, GatewayError } from './gateway';
import { Login } from './login';
import { MessageView } from './message';
import { clearAll, load, save } from './storage';

@Component({
  selector: 'app-root',
  imports: [Login, MessageView],
  templateUrl: './app.html',
})
export class App {
  protected readonly gateway = inject(Gateway);
  protected readonly chats = inject(Chats);

  protected readonly engines = signal<Engine[]>([]);
  protected readonly loading = signal(false);
  protected readonly problem = signal('');
  protected readonly drawer = signal(false);
  private readonly wanted = signal(load('model', ''));

  protected readonly modelGroups = computed(() =>
    this.engines()
      .map((e) => ({ ...e, models: e.models.filter((m) => !m.toLowerCase().includes('embed')) }))
      .filter((e) => e.models.length),
  );
  /** Il modello scelto, o il primo disponibile se quello non c'è. */
  protected readonly model = computed(() => {
    const all = this.modelGroups().flatMap((g) => g.models.map((m) => `${g.id}:${m}`));
    return all.includes(this.wanted()) ? this.wanted() : (all[0] ?? '');
  });

  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');
  private readonly input = viewChild<ElementRef<HTMLTextAreaElement>>('input');
  private following = true;

  constructor() {
    effect(() => {
      if (this.gateway.key()) untracked(() => this.refresh());
    });
    // segue il testo che arriva, a meno che l'utente non sia salito a rileggere
    afterRenderEffect(() => {
      this.chats.messages();
      const box = this.scroller()?.nativeElement;
      if (box && this.following) box.scrollTop = box.scrollHeight;
    });
  }

  protected async refresh(): Promise<void> {
    this.loading.set(true);
    this.problem.set('');
    try {
      this.engines.set(await this.gateway.engines());
    } catch (err) {
      this.engines.set([]);
      if (err instanceof GatewayError && err.status === 401) this.gateway.setKey('');
      else this.problem.set((err as Error).message);
    } finally {
      this.loading.set(false);
    }
  }

  protected pickModel(id: string): void {
    this.wanted.set(id);
    save('model', id);
  }

  protected open(id: string | null): void {
    this.following = true;
    this.chats.currentId.set(id);
    this.drawer.set(false);
    if (!id) this.input()?.nativeElement.focus();
  }

  protected remove(chat: Chat): void {
    if (confirm(`Eliminare "${chat.title}"?`)) this.chats.remove(chat.id);
  }

  protected send(): void {
    const input = this.input()!.nativeElement;
    const text = input.value.trim();
    if (!text || this.chats.runningId()) return;
    if (!this.model()) {
      this.problem.set('Nessun modello disponibile: avvia un motore e premi ↻.');
      return;
    }
    input.value = '';
    this.resize();
    this.following = true;
    this.chats.send(text, this.model());
  }

  protected regenerate(): void {
    if (this.model()) this.chats.regenerate(this.model());
  }

  protected onEnter(event: Event): void {
    // su telefono Invio va a capo, al computer invia
    if ((event as KeyboardEvent).isComposing || matchMedia('(pointer: coarse)').matches) return;
    event.preventDefault();
    this.send();
  }

  protected onScroll(): void {
    const box = this.scroller()!.nativeElement;
    this.following = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  }

  protected resize(): void {
    const input = this.input()!.nativeElement;
    input.style.height = 'auto';
    input.style.height = `${input.scrollHeight + 2}px`;
  }

  protected logout(): void {
    if (!confirm('Uscire? La chiave e le conversazioni verranno tolte da questo dispositivo.')) return;
    this.chats.stop();
    clearAll();
    location.reload();
  }
}
