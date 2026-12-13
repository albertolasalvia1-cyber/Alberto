---
name: monta-video
description: Monta i video social (reel verticali) dei clienti di Alberto nel suo stile CapCut - taglio pause e intercalari, titolo animato, sottotitoli karaoke, sticker 3D, effetti sonori. Usala quando Alberto chiede di montare/editare un video, quando carica video grezzi nella release di un repo clienti, o quando vuole cambiare lo stile o il tipo di editing di un cliente.
---

# Agente montaggio video

Tutto il kit è in `video-editing/` (repo `albertolasalvia1-cyber/alberto`):

| File | Cosa fa |
|---|---|
| `monta.py` | Pipeline completa: silenzi → tagli → 1080×1920 30fps con zoom alternato → titolo → sottotitoli → sticker → effetti → loudnorm |
| `clienti/<cliente>/stile.json` | Impostazioni dello stile (font, colori, dimensioni, tagli, effetti) |
| `clienti/<cliente>/STILE.md` | Descrizione dello stile ricavata dai video di riferimento + regole di editing |
| `trova_eee.py` | Trova vocali tenute a lungo (candidati "eee") |
| `setup.sh` | Installa faster-whisper e il modello Whisper small (da npm, perché huggingface è bloccato) |
| `stickers/*.png` | Emoji 3D Microsoft Fluent (MIT) per le sovrimpressioni |
| `fonts/` | Montserrat (sostituto di Resolve, il font CapCut di Alberto) |

Lavora in `video-editing/lavori/<nome>/` (ignorata da git). Alberto lavora dal telefono e scrive in italiano: rispondi in italiano semplice, senza gergo tecnico.

## 1. Preparazione
- Se `video-editing/wmodel/small/model.bin` non esiste: `bash video-editing/setup.sh`.
- I video grezzi arrivano come asset di una release del repo del cliente (pescheria: `albertolasalvia1-cyber/pescheria-video`). Elenca con
  `gh api repos/<owner>/<repo>/releases --jq '.[] | .tag_name, (.assets[] | "\(.id) \(.name) \(.size)")'`
  e scarica con `curl -sSL -H "Accept: application/octet-stream" -o grezzo.mov https://api.github.com/repos/<owner>/<repo>/releases/assets/<id>`.
  Se il repo non è nella sessione, aggiungilo con `add_repo`.
- Guarda il video (contact sheet con ffmpeg `fps=1/2,tile`) per capire: è già tagliato? C'è la schermata finale nera di CapCut? (`blackdetect` → passala a `--fine`).

## 2. Trascrizione e correzione
- `python3 monta.py grezzo.mov --solo-trascrivi` crea `grezzo_parole.json` (parole con tempi del grezzo).
- Correggi a mano nel JSON (copia in `parole_corrette.json`): nomi propri e marchi (es. "DALLA CIOSOTA", come sull'insegna), parole fraintese (riascolta i pezzi dubbi con Whisper `beam_size=8` e `initial_prompt` con i nomi del contesto), apostrofi spezzati ("c" + "'è" → "C'È"). Mai inventare parole non dette.

## 3. Pulizia del parlato (tagli)
- Le pause > `silenzio_minimo` le toglie `monta.py` da solo.
- **Inciampi e ripetizioni** (frase ricominciata, "questo dipende… questo dipende"): taglia la prima versione con `--taglia "inizio-fine,..."` (secondi del grezzo). Scegli i confini con `silencedetect` (-35 dB, d=0.2) attorno alle parole.
- **Intercalari ("eee", "ehm")**: Whisper spesso li omette o li scambia per "e". Usa `trova_eee.py grezzo.mov 0.35`, confronta con le parole vicine e taglia solo se sei sicuro. Se Alberto indica un secondo preciso del montato, convertilo nel tempo del grezzo e taglia.
- Togli dal JSON le parole che cadono nei tagli.

## 4. Titolo, sticker, montaggio
- **Titolo** (`--titolo`, `--titolo2`): formula [ARGOMENTO] / [PROMESSA], max ~20 caratteri a riga. Es. "SCAMPI PULITI / IN POCHI SECONDI".
- **Sticker** (`--sticker sticker.json`): JSON `[{"t": sec_grezzo, "img": "pesce", "pos": "left|right|center", "dur": 2.2, "label": "testo opzionale"}]`. Con `label` diventa una pillola bianca con icona (luoghi, indirizzi, numeri).
  - Solo "certe volte, non sempre": circa 1 ogni 8-10 secondi, sulle parole concrete (prodotti, luoghi, telefono, saluto finale).
  - Stanno in basso (y 0.75) ai lati del soggetto: mai sopra i sottotitoli né sul viso.
  - Icone disponibili: `ls video-editing/stickers`. Altre emoji Fluent 3D: `https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets/<Nome>/3D/<nome>_3d.png`.
  - Foto o clip vere fornite da Alberto vanno in sovrimpressione nello stesso modo (riquadro arrotondato nella metà bassa, durante la frase che ne parla).
- **Montaggio**:
  `python3 monta.py grezzo.mov --stile ../../clienti/<cliente>/stile.json --parole parole_corrette.json --sticker sticker.json --titolo "..." --titolo2 "..." --taglia "..." --fine <sec> --out finale.mp4`
  (~4-5 min per un video di 2 min).

## 5. Controllo e consegna
- Controlla un contact sheet a 2 fps del montato: sottotitoli giusti e sincronizzati, nessuna parola rimasta da un taglio, sticker al posto giusto, titolo leggibile. Controlla il volume (`ebur128`, circa -14 LUFS).
- Comprimi per l'invio: `ffmpeg -i finale.mp4 -c:v libx264 -preset slow -crf 22 -maxrate 8M -bufsize 16M -c:a copy -movflags +faststart <Cliente>_<tema>_v1.mp4` e mandalo con `SendUserFile`.
- Nel messaggio: cosa hai tagliato, il titolo scelto, cosa hai corretto nei sottotitoli, cosa deve ricontrollare lui (non puoi ascoltare l'audio).

## Cambiare stile o editing
Quando Alberto chiede modifiche ("titolo più grande", "blu più scuro", "niente zoom", "più sticker", "suono diverso"):
1. Se è un'impostazione: cambia `clienti/<cliente>/stile.json`. Se è una regola di editing: aggiorna `STILE.md` e, se serve, questa skill.
2. Se manca l'impostazione, aggiungila in `apply_style()` di `monta.py` (leggi dal JSON, con il valore attuale come default).
3. Rifai il montaggio e mostra il risultato. Poi fai commit e push sul branch corrente, così vale per tutti i video successivi.

Nuovo cliente: crea `clienti/<nome>/` copiando `stile.json`, analizza 3-4 suoi video di riferimento (contact sheet, crop di titolo e sottotitoli, colori campionati, spettrogramma per musica/effetti) e scrivi lo `STILE.md`.

## Limiti noti dell'ambiente
- Rete limitata: niente Google Drive, Wikimedia, siti di foto o suoni. GitHub (raw + API) e npm/PyPI funzionano.
- Gli effetti sonori sono sintetizzati in `monta.py` (whoosh sul titolo, pop sugli sticker): Alberto deve ancora indicare il suono che usa in CapCut.
- Il font Resolve di CapCut non è scaricabile: si usa Montserrat.
