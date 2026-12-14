import { Marked } from 'marked';

const escapeHtml = (text: string) => text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

// L'HTML scritto dal modello viene mostrato come testo. Il risultato passa
// comunque dal filtro di sicurezza di Angular quando finisce in [innerHTML].
const marked = new Marked({
  gfm: true,
  breaks: true,
  renderer: {
    html: ({ text }) => escapeHtml(text),
    image: ({ text, href }) => escapeHtml(text || href),
  },
});

export const renderMarkdown = (text: string): string => marked.parse(text, { async: false });

/** Alcuni motori mettono il ragionamento nel testo, tra <think> e </think>. */
export function splitThinking(content: string, reasoning = ''): { thinking: string; text: string } {
  let thinking = reasoning;
  let text = content;
  const open = /^\s*<think>/.exec(text)?.[0].length ?? 0;
  const end = text.indexOf('</think>');
  if (end >= 0) {
    thinking += text.slice(open, end);
    text = text.slice(end + '</think>'.length);
  } else if (open) {
    thinking += text.slice(open);
    text = '';
  }
  return { thinking: thinking.trim(), text: text.trim() };
}
