import { Component, DestroyRef, computed, inject, input, output, signal } from '@angular/core';
import { Engine, Gateway, LoadState } from './gateway';

const POLL_MS = 1000;

/** Scelta del motore e del modello da caricare. Le impostazioni restano quelle del motore. */
@Component({
  selector: 'app-picker',
  template: `
    <form id="picker" (submit)="$event.preventDefault(); confirm()">
      <h2>Quale IA vuoi usare?</h2>
      @if (current(); as model) {
        <button type="button" (click)="chosen.emit(model)">Continua con {{ label(model) }}</button>
      }
      <fieldset [disabled]="busy()">
        <legend>Motore</legend>
        @for (engine of engines(); track engine.id) {
          <label class="option" [class.off]="!usable(engine)">
            <input type="radio" name="engine" [value]="engine.id" [disabled]="!usable(engine)"
                   [checked]="engine.id === engineId()" (change)="pickEngine(engine.id)">
            <span>{{ engine.name }}<small>{{ describe(engine) }}</small></span>
          </label>
        } @empty {
          <p>{{ searching() ? 'Cerco i motori…' : 'Nessun motore trovato.' }}</p>
        }
      </fieldset>
      @if (engine(); as engine) {
        @if (engine.catalog.length) {
          <fieldset [disabled]="busy()">
            <legend>Modello</legend>
            @for (model of engine.catalog; track model.id) {
              <label class="option">
                <input type="radio" name="model" [value]="model.id" [checked]="model.id === modelId()"
                       (change)="modelId.set(model.id)">
                <span>{{ model.name }}@if (engine.loaded?.includes(model.id)) {<small>già caricato</small>}</span>
              </label>
            }
          </fieldset>
        } @else if (engine.online) {
          <p>{{ engine.name }} non ha modelli scaricati.</p>
        }
      }
      <p role="status">{{ busy() ? state()?.step || 'Un momento…' : '' }}</p>
      <p class="error" role="alert">{{ error() }}</p>
      <div class="actions">
        <button class="primary" type="submit" [disabled]="busy() || !action()">{{ action() || 'Carica' }}</button>
        <button type="button" [disabled]="busy() || searching()" (click)="refresh.emit()">Aggiorna</button>
      </div>
    </form>
  `,
})
export class Picker {
  private readonly gateway = inject(Gateway);

  readonly engines = input.required<Engine[]>();
  readonly searching = input(false);
  /** Modello già pronto, o vuoto. */
  readonly current = input('');
  /** "motore:modello" pronto per la chat. */
  readonly chosen = output<string>();
  /** Chiede di rileggere i motori. */
  readonly refresh = output<void>();

  private readonly wantedEngine = signal('');
  protected readonly modelId = signal('');
  protected readonly state = signal<LoadState | null>(null);
  protected readonly error = signal('');
  protected readonly busy = signal(false);
  private closed = false;

  protected readonly engineId = computed(() => {
    const usable = this.engines().filter((e) => this.usable(e));
    return usable.some((e) => e.id === this.wantedEngine()) ? this.wantedEngine() : (usable.length === 1 ? usable[0].id : '');
  });
  protected readonly engine = computed(() => this.engines().find((e) => e.id === this.engineId()));

  /** Testo del pulsante; vuoto se manca una scelta. */
  protected readonly action = computed(() => {
    const engine = this.engine();
    if (!engine) return '';
    if (engine.catalog.some((m) => m.id === this.modelId())) {
      return engine.loaded === null && engine.online || engine.loaded?.includes(this.modelId()) ? 'Usa questo' : 'Carica';
    }
    return !engine.online && !engine.catalog.length ? `Avvia ${engine.name}` : '';
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => (this.closed = true));
    void this.resume();
  }

  protected usable(engine: Engine): boolean {
    return engine.online || engine.can_start;
  }

  protected describe(engine: Engine): string {
    if (engine.online) return engine.loaded?.length ? 'acceso, modello caricato' : 'acceso';
    return engine.can_start ? 'spento, lo avvio io' : (engine.error ?? 'non disponibile');
  }

  protected label(id: string): string {
    const [engineId, model] = split(id);
    const engine = this.engines().find((e) => e.id === engineId);
    return `${engine?.catalog.find((m) => m.id === model)?.name ?? model} (${engine?.name ?? engineId})`;
  }

  protected pickEngine(id: string): void {
    this.wantedEngine.set(id);
    this.modelId.set('');
    this.error.set('');
  }

  protected async confirm(): Promise<void> {
    const engine = this.engine();
    if (!engine || !this.action() || this.busy()) return;
    const model = this.modelId() || null;
    if (model && engine.online && engine.loaded === null) {
      this.chosen.emit(`${engine.id}:${model}`);
      return;
    }
    await this.follow(() => this.gateway.load(engine.id, model));
  }

  /** Se un altro dispositivo sta già caricando, mostra lo stesso avanzamento. */
  private async resume(): Promise<void> {
    const state = await this.gateway.loadState().catch(() => null);
    if (state?.status === 'loading' && !this.busy()) {
      this.wantedEngine.set(state.engine ?? '');
      this.modelId.set(state.model ?? '');
      await this.follow(async () => state);
    }
  }

  private async follow(start: () => Promise<LoadState>): Promise<void> {
    this.busy.set(true);
    this.error.set('');
    try {
      let state = await start();
      while (state.status === 'loading' && !this.closed) {
        this.state.set(state);
        await new Promise((done) => setTimeout(done, POLL_MS));
        state = await this.gateway.loadState();
      }
      if (this.closed) return;
      if (state.status === 'error') this.error.set(state.error ?? 'Caricamento non riuscito.');
      if (state.status === 'ready' && state.model) this.chosen.emit(`${state.engine}:${state.model}`);
      else this.refresh.emit();
    } catch (err) {
      this.error.set((err as Error).message);
    } finally {
      this.busy.set(false);
      this.state.set(null);
    }
  }
}

/** "lmstudio:org/modello:q4" -> ["lmstudio", "org/modello:q4"] */
export function split(id: string): [string, string] {
  const at = id.indexOf(':');
  return [id.slice(0, at), id.slice(at + 1)];
}

/** Il modello da usare: quello scelto se è ancora pronto, altrimenti uno già in memoria. */
export function readyModel(engines: Engine[], wanted: string): string {
  const [engineId, model] = split(wanted);
  const engine = engines.find((e) => e.id === engineId);
  if (engine?.online && (engine.loaded ?? engine.models).includes(model)) return wanted;
  const loaded = engines.find((e) => e.loaded?.length);
  return loaded ? `${loaded.id}:${loaded.loaded![0]}` : '';
}
