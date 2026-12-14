import { Component, computed, input, output, signal } from '@angular/core';
import { Message } from './chats';
import { renderMarkdown, splitThinking } from './text';

@Component({
  selector: 'app-message',
  template: `
    @if (message().role === 'user') {
      <article class="user"><div class="body">{{ message().content }}</div></article>
    } @else {
      <article class="assistant">
        @if (parts().thinking; as thinking) {
          <details>
            <summary>{{ live() && !parts().text ? 'Sta ragionando…' : 'Ragionamento' }}</summary>
            <div>{{ thinking }}</div>
          </details>
        }
        @if (parts().text) {
          <div class="body" [innerHTML]="html()"></div>
        } @else if (live() && !parts().thinking) {
          <p class="waiting">In attesa del modello. Il primo avvio può richiedere qualche minuto.</p>
        }
        @if (message().error; as error) { <p class="error">{{ error }}</p> }
        @if (message().note; as note) { <p class="waiting">{{ note }}</p> }
        @if (!live()) {
          <div class="meta">
            @if (parts().text) { <button type="button" (click)="copy()">{{ copyLabel() }}</button> }
            @if (last()) { <button type="button" (click)="regenerate.emit()">Rigenera</button> }
            <span>{{ message().model }}</span>
          </div>
        }
      </article>
    }
  `,
})
export class MessageView {
  readonly message = input.required<Message>();
  readonly live = input(false);
  readonly last = input(false);
  readonly regenerate = output();

  protected readonly parts = computed(() =>
    splitThinking(this.message().content, this.message().reasoning),
  );
  protected readonly html = computed(() => renderMarkdown(this.parts().text));
  protected readonly copyLabel = signal('Copia');

  protected async copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.parts().text);
      this.copyLabel.set('Copiato');
    } catch {
      this.copyLabel.set('Copia non riuscita');
    }
    setTimeout(() => this.copyLabel.set('Copia'), 2000);
  }
}
