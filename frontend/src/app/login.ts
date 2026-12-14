import { Component, inject, signal } from '@angular/core';
import { Gateway } from './gateway';

@Component({
  selector: 'app-login',
  template: `
    <main id="login">
      <form (submit)="$event.preventDefault(); enter(key.value.trim())">
        <h1>IA di casa</h1>
        <p>Incolla la chiave di accesso creata dal gateway.</p>
        <label for="key">Chiave di accesso</label>
        <input #key id="key" type="password" autocomplete="current-password" placeholder="sk-casa-…" required>
        <p class="error" role="alert">{{ error() }}</p>
        <button class="primary" type="submit" [disabled]="busy()">Entra</button>
      </form>
    </main>
  `,
})
export class Login {
  private readonly gateway = inject(Gateway);
  protected readonly error = signal('');
  protected readonly busy = signal(false);

  protected async enter(key: string): Promise<void> {
    this.busy.set(true);
    try {
      await this.gateway.engines(key);
      this.gateway.setKey(key);
    } catch (err) {
      this.error.set((err as Error).message);
    } finally {
      this.busy.set(false);
    }
  }
}
