# 🎮 GameHub — catalogo e community di videogiochi

Applicazione web realizzata con **Python, Flask, MySQL, HTML, CSS e JavaScript**. Permette di consultare un catalogo di videogiochi, registrarsi, confermare l'indirizzo email e consultare le valutazioni. Gli amministratori hanno una dashboard protetta per gestire utenti, giochi e voti.

## Funzionalità implementate

- Registrazione con username, indirizzo email e password (minimo 8 caratteri).
- Password salvate con `werkzeug.security` (`pbkdf2:sha256`), mai in chiaro. I vecchi hash scrypt restano verificabili.
- Conferma email tramite token firmato, valido 24 ore.
- Login e logout con sessione; due ruoli: `user` (sola lettura) e `admin` (gestione completa).
- Dashboard `/dashboard` protetta lato server: il ruolo viene riletto dal database a ogni richiesta.
- CRUD dei videogiochi e gestione utenti (cambio ruolo, eliminazione); non ci si può eliminare da soli né rimuovere l'ultimo admin.
- Voti da 1 a 10, al massimo uno per coppia utente/gioco. Gli utenti base possono solo leggere.
- Ricerca dei giochi, prezzo e media voti.
- Immagini JPG, PNG, GIF e WEBP salvate come BLOB in MySQL (max 5 MB), rilevate dai byte del file e mostrate come anteprima immediata nelle finestre modali.
- Relazioni: `votes` collega utenti e giochi (N:M); `games.user_id` collega ogni gioco a chi lo ha caricato.
- Query parametrizzate (`%s`), token CSRF su tutti i POST, cookie HttpOnly/SameSite e intestazioni di sicurezza.
- Interfaccia responsive: card uniformi, finestre modali per aggiunta e modifica, conferma di eliminazione con modale e pannello valutazioni aggiornato automaticamente ogni 5 secondi.

Non è presente una suite di test automatica: la verifica è manuale (vedi fondo del file).

## Struttura

```text
GameHub/
├── app.py
├── requirements.txt
├── .env.example
├── .gitignore
├── AGENTS.md
├── database/
│   ├── README.md
│   ├── migrate.py
│   └── schema.sql
├── static/
│   ├── css/style.css
│   └── js/app.js
└── templates/
    ├── index.html
    ├── login.html
    ├── register.html
    └── dashboard.html
```

## Requisiti

- Python 3.10 o superiore
- MySQL 8 (o compatibile) con un account che abbia accesso al database
- Account SMTP per inviare realmente le email di conferma (facoltativo in sviluppo)

## Installazione locale

Apri il terminale nella cartella che contiene `app.py`.

### 1. Ambiente virtuale e dipendenze

**Windows (PowerShell):**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS/Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configurazione

Copia `.env.example` in `.env`:

```bash
cp .env.example .env          # macOS/Linux
Copy-Item .env.example .env   # Windows PowerShell
```

Genera una chiave con `python -c "import secrets; print(secrets.token_hex(32))"` e incollala in `SECRET_KEY`.

```dotenv
SECRET_KEY=
DB_HOST=localhost
DB_PORT=3306
DB_USER=
DB_PASSWORD=
DB_NAME=glamontagna
ADMIN_EMAIL=
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
FLASK_DEBUG=0
COOKIE_SECURE=0
```

`ADMIN_EMAIL` è l'indirizzo che ottiene il ruolo admin all'avvio: se l'account esiste viene promosso, se si registra viene creato come admin ma deve comunque confermare l'email. `FLASK_DEBUG=1` abilita il debug solo in sviluppo; `COOKIE_SECURE=1` serve solo su HTTPS.

### 3. Database

Non serve importare nulla a mano. All'avvio `python app.py` esegue `database/migrate.py`, che crea il database e le tabelle se mancano, adatta le colonne di un database esistente e rimuove la vecchia tabella di tracciamento delle migrazioni. Senza cancellare dati. Puoi eseguire anche `python database/migrate.py` da solo.

Struttura finale:

- `users`: `id`, `username`, `gmail`, `password`, `role`, `is_verified`
- `games`: `id`, `name`, `description`, `price`, `image`, `image_type`, `user_id` → `users.id`
- `votes`: `id`, `user_id` → `users.id`, `game_id` → `games.id`, `vote` (1–10, unico per coppia)

`users.email` dei vecchi database viene rinominata automaticamente in `gmail`.

### 4. Email di conferma

Per inviare email reali compila `SMTP_HOST` (hostname del server, es. `smtp.tuo-provider.it`), `SMTP_PORT`, `SMTP_USER` e `SMTP_PASSWORD` (per Gmail usa una app password).

Se SMTP non è configurato — o se l'invio fallisce — il link di verifica viene stampato nel terminale: copialo nel browser per attivare l'account.

### 5. Avvio

```bash
python app.py
```

Apri <http://127.0.0.1:5000>. Se la configurazione del database non è corretta, l'app si ferma con un messaggio di errore e codice di uscita 1.

## Rotte principali

| Metodo | Endpoint | Accesso | Funzione |
|---|---|---|---|
| GET | `/` | Tutti | Catalogo e ricerca giochi |
| GET/POST | `/register` | Ospiti | Registrazione |
| GET/POST | `/login` | Ospiti | Accesso |
| GET | `/verify/<token>` | Tutti | Conferma email |
| POST | `/logout` | Autenticati | Uscita |
| POST | `/vote/<game_id>` | Solo admin | Inserisce/aggiorna un voto |
| GET | `/game-image/<game_id>` | Tutti | Recupera l'immagine dal BLOB |
| GET | `/dashboard` | Solo admin | Dashboard |
| GET | `/admin/live-data` | Solo admin | JSON per l'aggiornamento del pannello valutazioni |
| POST | `/admin/add-game` | Solo admin | Crea un gioco |
| POST | `/admin/edit-game/<game_id>` | Solo admin | Modifica un gioco |
| POST | `/admin/delete-game/<game_id>` | Solo admin | Elimina un gioco |
| POST | `/admin/delete-vote/<vote_id>` | Solo admin | Elimina una valutazione |
| POST | `/admin/change-role/<user_id>` | Solo admin | Cambia il ruolo di un utente |
| POST | `/admin/delete-user/<user_id>` | Solo admin | Elimina un utente |

## Verifiche manuali prima della consegna

1. Registra un utente normale: non deve poter accedere a `/dashboard`.
2. Conferma l'email con il link ricevuto o stampato nel terminale.
3. Accedi come utente base: catalogo leggibile, nessuna modifica e nessuna dashboard.
4. Accedi con l'indirizzo configurato in `ADMIN_EMAIL` e verifica la dashboard.
5. Crea, modifica ed elimina un gioco; carica un'immagine e controlla l'anteprima e la homepage.
6. Inserisci/aggiorna un voto come admin ed eliminalo dalla dashboard.
7. Cambia il ruolo di un utente e verifica che i permessi cambino immediatamente.
8. Verifica che un POST senza token CSRF venga rifiutato (HTTP 400).

## GitHub: pubblicazione senza segreti

`.gitignore` esclude `.env`, ambienti virtuali, cache Python e database locali. Prima di ogni push:

```bash
git status
git add .
git status
git commit -m "Completa applicazione GameHub"
git push
```

Controlla il secondo `git status`: **`.env` non deve comparire**. Pubblica solo `.env.example`, che contiene segnaposto e nessun valore reale. Se una credenziale è stata caricata per errore, revocala immediatamente: rimuoverla in un commit successivo non basta.

## Nota per la presentazione

Sii in grado di spiegare il flusso registrazione → verifica → login, la differenza tra `login_required` e `admin_required`, l'hash delle password, i placeholder `%s` nelle query, le relazioni tra le tabelle, il salvataggio delle immagini BLOB e il funzionamento del token CSRF. La dashboard è protetta lato server: nascondere un link nel frontend non basta.
