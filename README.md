# Bot interpelli Matematica / Fisica

Controlla ogni 30 minuti gli interpelli pubblicati e ti avvisa su Telegram (e/o email)
quando esce qualcosa per **A020 Fisica, A026 Matematica, A027 Matematica e Fisica**.
Gira gratis su GitHub Actions, quindi funziona anche col PC spento.

## 1. Crea il bot Telegram (5 minuti)

1. Su Telegram cerca **@BotFather**, scrivi `/newbot`, scegli un nome.
   Ti dà un **token** tipo `123456789:AAH...` → è il tuo `TELEGRAM_TOKEN`.
2. Apri la chat col tuo nuovo bot e scrivigli un messaggio qualsiasi (es. "ciao").
3. Apri nel browser `https://api.telegram.org/bot<TOKEN>/getUpdates`
   e cerca `"chat":{"id":123456789` → quel numero è il tuo `TELEGRAM_CHAT_ID`.

## 2. Mettilo su GitHub

1. Crea un account su github.com (se non ce l'hai) e un **nuovo repository privato**.
2. Carica questi file: `interpelli_bot.py`, `README.md` e la cartella `.github/workflows/check.yml`
   (con "Add file → Upload files" puoi trascinare la cartella).
3. Nel repository: **Settings → Secrets and variables → Actions → New repository secret**,
   aggiungi `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`.
4. Vai su **Actions → Controllo interpelli → Run workflow** per la prima prova.
   Al primo giro ti arriva subito l'interpello A027 già presente sul sito: è il segnale che funziona.

## Email (facoltativo, al posto o insieme a Telegram)

Con Gmail: attiva la verifica in due passaggi, crea una **password per le app**
(myaccount.google.com → Sicurezza → Password per le app), poi aggiungi questi secret:

| Secret | Valore |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `465` |
| `SMTP_USER` | il tuo indirizzo Gmail |
| `SMTP_PASSWORD` | la password per le app (16 lettere) |
| `EMAIL_TO` | dove ricevere gli avvisi |

## Personalizzare

In cima a `interpelli_bot.py`:

- **`SITES`**: per aggiungere un altro Ufficio Scolastico basta copiare il blocco e cambiare gli URL
  (sui siti WordPress il feed è l'URL della categoria + `feed/`).
- **`WANTED_CODES`**: aggiungi `"A028"` se ti interessa anche Matematica e Scienze alle medie.

Prova locale senza inviare nulla: `py interpelli_bot.py --dry-run`

## Note

- Il cron di GitHub può ritardare di qualche minuto: normale.
- GitHub sospende i workflow programmati dopo 60 giorni senza attività nel repository;
  qui il bot fa un commit ogni volta che escono nuovi post, quindi in pratica resta attivo.
  Se ti arriva una mail da GitHub che lo ha disattivato, basta riattivarlo da Actions.
