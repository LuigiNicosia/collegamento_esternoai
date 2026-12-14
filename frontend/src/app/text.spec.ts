import { parseLine } from './gateway';
import { renderMarkdown, splitThinking } from './text';

describe('splitThinking', () => {
  it('separa il ragionamento dalla risposta', () => {
    expect(splitThinking('<think>mm</think>\nciao')).toEqual({ thinking: 'mm', text: 'ciao' });
    expect(splitThinking('mm</think>ciao')).toEqual({ thinking: 'mm', text: 'ciao' });
    expect(splitThinking('<think>ancora')).toEqual({ thinking: 'ancora', text: '' });
    expect(splitThinking('ciao', 'mm')).toEqual({ thinking: 'mm', text: 'ciao' });
  });
});

describe('renderMarkdown', () => {
  it("non lascia passare l'HTML del modello", () => {
    const html = renderMarkdown('<img src=x onerror=alert(1)> ![x](https://esempio.it/a.png) **ok**');
    expect(html).not.toContain('<img');
    expect(html).toContain('<strong>ok</strong>');
  });
});

describe('parseLine', () => {
  it('legge i frammenti e ignora il resto', () => {
    expect(parseLine('data: {"choices":[{"delta":{"content":"a"}}]}')?.content).toBe('a');
    expect(parseLine('data: {"choices":[{"delta":{"reasoning_content":"r"}}]}')?.reasoning).toBe('r');
    expect(parseLine('data: {"choices":[],"usage":{}}')).toBeNull();
    expect(parseLine('data: [DONE]')).toBeNull();
    expect(parseLine(': ping')).toBeNull();
  });
  it('segnala gli errori del motore', () => {
    expect(() => parseLine('data: {"error":{"message":"memoria finita"}}')).toThrow('memoria finita');
  });
});
