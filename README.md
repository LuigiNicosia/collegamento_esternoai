# IA di casa

Chat web e API unica per usare da fuori casa i modelli che girano sul tuo PC con LM Studio, Strata o Unsloth.

```
telefono / Mac ──Tailscale──> gateway FastAPI (8787) ──┬─> LM Studio  (1234)
                 chiave sk-casa-…                      ├─> Strata     (8080)
                                                       └─> Unsloth    (8888)
```

## 1. Avvio sul PC di casa (Windows)

1. Avvia almeno un motore:
   - **LM Studio**: scheda Developer, attiva il server (oppure `lms server start`).
   - **Strata**: `START-HERE.bat`.
   - **Unsloth**: apri l'app, carica un modello e crea una chiave in Settings > API.
2. Doppio clic su `avvia.bat`. Serve Python 3.10+; le librerie si installano da sole la prima volta.
3. Copia la chiave `sk-casa-…` che appare: viene mostrata **una volta sola**.
4. Apri <http://127.0.0.1:8787> e incolla la chiave.

Se un motore richiede una sua API key (Unsloth sempre, gli altri solo se l'hai attivata):

```
avvia.bat chiave-motore unsloth
```

## 2. Uso da fuori casa

Con [Tailscale](https://tailscale.com/download) non apri porte sul router e solo i tuoi dispositivi vedono il gateway.

1. Installa Tailscale sul PC di casa e sul Mac o telefono, con lo stesso account.
2. Sul PC di casa, in un terminale aperto come amministratore:

   ```
   tailscale serve --bg 8787
   ```

   La prima volta può chiederti di abilitare HTTPS. Poi mostra un indirizzo tipo `https://nome-pc.xxxx.ts.net`.
3. Apri quell'indirizzo dal Mac o dal telefono e incolla la chiave.

Il PC deve restare acceso e non andare in sospensione. Non usare `tailscale funnel`: renderebbe il gateway raggiungibile da chiunque su internet.

## 3. Mac

**Per usare l'IA del PC di casa non devi avviare nulla sul Mac**: basta Tailscale e il browser (punto 2).

Avvia il gateway anche sul Mac se vuoi usare modelli che girano sul Mac stesso. Copia la cartella, poi nel Terminale:

```
cd percorso/della/cartella
bash avvia.command
```

Per il doppio clic dal Finder esegui una volta `chmod +x avvia.command`. Serve Python 3.10+ da [python.org](https://www.python.org/downloads/macos/); Node non serve.

Per vedere nella stessa chat i modelli del Mac e quelli di casa, aggiungi il gateway del PC come motore. Ti chiederà la chiave `sk-casa-…` del PC:

```
bash avvia.command aggiungi-motore casa https://nome-pc.xxxx.ts.net --nome "PC di casa"
```

## 4. API

Funziona con qualsiasi programma compatibile OpenAI: indirizzo `https://nome-pc.xxxx.ts.net/v1`, chiave `sk-casa-…`.

```python
from openai import OpenAI

client = OpenAI(base_url="https://nome-pc.xxxx.ts.net/v1", api_key="sk-casa-...")
risposta = client.chat.completions.create(
    model="auto",  # oppure "lmstudio:nome-modello", "strata:...", "unsloth:..."
    messages=[{"role": "user", "content": "Ciao!"}],
)
print(risposta.choices[0].message.content)
```

| Indirizzo | Cosa fa |
|---|---|
| `GET /v1/models` | modelli di tutti i motori accesi |
| `POST /v1/chat/completions` | chat OpenAI, anche in streaming |
| `POST /v1/responses`, `/v1/completions`, `/v1/embeddings` | altre API OpenAI, se il motore le supporta |
| `POST /v1/messages` | API Anthropic, se il motore la supporta |

## Comandi

Su Windows `avvia.bat`, su Mac `bash avvia.command`, seguito da:

| Comando | Cosa fa |
|---|---|
| `nuova-chiave telefono` | crea una chiave, meglio una per dispositivo |
| `elenca-chiavi` | mostra i nomi delle chiavi |
| `revoca-chiave telefono` | la disattiva subito, senza riavviare |
| `chiave-motore unsloth` | salva la API key di un motore |
| `aggiungi-motore ID URL` | aggiunge o sostituisce un motore |

Porte e indirizzi sono in `backend/config.json`, creato al primo avvio. Contiene le API key dei motori: non condividerlo.

## Sviluppo

- `backend/`: FastAPI. Test, da quella cartella: `.venv-win\Scripts\python -m unittest discover tests`
- `frontend/`: Angular. `npm install`, poi `npm start` (con il gateway acceso) oppure `npm test`.
- `npm run build` aggiorna `backend/web`, cioè la versione servita dal gateway.
