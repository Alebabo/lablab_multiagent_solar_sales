# Voice Page Export

Dieser Export enthaelt die aktuellen Dateien fuer Layout und Design der `/voice` Seite aus PinguSolarAI.

## Dateien

- `main.tsx`: React-Code. Die Voice-Seite steckt in `VoicePage()` ab ca. Zeile 450.
- `styles.css`: Design/CSS. Das aktuelle Voice-Swarm-Design beginnt bei `.voice-swarm-page` ab ca. Zeile 869.

## Wichtig beim Wiederverwenden

Die Komponente nutzt Icons aus `lucide-react` und mehrere lokale Helper/API-Funktionen aus dem Originalprojekt. Wenn du nur das Design uebernehmen willst, kopiere zuerst den JSX-Return aus `VoicePage()` und die CSS-Bloecke ab `.voice-swarm-page`.

Wenn du die Funktionalitaet komplett uebernehmen willst, brauchst du zusaetzlich die Helper-Funktionen unterhalb von `VoicePage()` sowie die API- und Type-Imports aus dem Originalprojekt.
