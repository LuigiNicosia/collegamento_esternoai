import { Engine } from './gateway';
import { readyModel, split } from './picker';

const engine = (id: string, loaded: string[] | null, models: string[], online = true): Engine => ({
  id, name: id, online, reachable: online, can_start: false, error: null, models, loaded,
  catalog: models.map((m) => ({ id: m, name: m })),
});

describe('split', () => {
  it('divide solo al primo due punti', () => {
    expect(split('casa:lmstudio:a')).toEqual(['casa', 'lmstudio:a']);
  });
});

describe('readyModel', () => {
  const lm = engine('lm', ['a'], ['a', 'b']);
  const casa = engine('casa', null, ['x:y']);

  it('tiene la scelta se è in memoria', () => expect(readyModel([lm], 'lm:a')).toBe('lm:a'));
  it('passa a quello in memoria se un altro dispositivo ha cambiato', () =>
    expect(readyModel([lm], 'lm:b')).toBe('lm:a'));
  it('accetta i motori che gestiscono da sé i modelli', () =>
    expect(readyModel([lm, casa], 'casa:x:y')).toBe('casa:x:y'));
  it('è vuoto se non c\'è nulla di pronto', () => {
    expect(readyModel([engine('lm', [], ['a'])], 'lm:a')).toBe('');
    expect(readyModel([casa], '')).toBe('');
  });
});
