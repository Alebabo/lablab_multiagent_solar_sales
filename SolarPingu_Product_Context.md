# SolarPingu Product Context

## Kurzfassung

SolarPingu ist ein autonomes AI-Agent-System fuer Solarvertrieb. Es findet lokale Solar-Leads, bewertet deren Dach- und Wirtschaftspotenzial, qualifiziert die besten Kandidaten und startet anschliessend Follow-up-Workflows wie Call, Video, E-Mail oder Webhook-Uebergabe. Das Produkt ist fuer Solarinstallateure gedacht, die weniger Zeit mit manueller Recherche verbringen und mehr verkaufsreife Leads bearbeiten wollen.

## One-Line Description

SolarPingu is an autonomous solar sales swarm that finds, scores, qualifies, and calls high-value solar leads.

## 500-Zeichen Description

SolarPingu is an autonomous AI agent system for solar installers: it discovers local B2B/B2C leads, checks roof potential with geocoding, solar and satellite data, scores profitability and ghosting risk, then routes qualified prospects into call, email and follow-up workflows. It turns solar lead generation from manual research into a measurable, agent-driven revenue pipeline.

## Problem

Solarinstallateure verlieren viel Zeit mit manueller Lead-Recherche, unklarer Dach-Eignung, falschen Ansprechpartnern und Leads, die nach der ersten Anfrage nicht mehr reagieren. Klassische CRMs zeigen Daten an, entscheiden aber nicht eigenstaendig, welche Leads technisch und wirtschaftlich sinnvoll sind. Dadurch gehen Sales-Ressourcen in schlechte Leads, waehrend gute Daechern nicht schnell genug kontaktiert werden.

## Zielgruppe

- Solarinstallateure und EPCs
- Kleine und mittlere Solarvertriebe
- Teams, die lokale B2B- oder B2C-Solarleads suchen
- Sales-Teams, die Priorisierung, Vorqualifizierung und Follow-up automatisieren wollen

## Produktversprechen

SolarPingu macht aus einer Stadt oder Adresse einen priorisierten Solar-Sales-Workflow. Der Agent sucht passende Gebaeude, bewertet Solarleistung und Wirtschaftlichkeit, prueft visuelle Dachsignale und entscheidet, welche Leads verfolgt, gepflegt oder verworfen werden sollen.

## Kern-Workflow

1. Nutzer startet einen Workflow, zum Beispiel fuer "Frankfurt am Main".
2. Finder Agent sucht oeffentliche Business-Kandidaten ueber Google Places.
3. Agent 2 bewertet jede Adresse mit Geocoding, Google Solar API, Maps Static Dachbild und Finanzlogik.
4. Featherless Vision analysiert Satellitenbilder auf Dachform, Blocker und visuelles Solarpotenzial.
5. Qualification Rules entscheiden, ob ein Lead qualifiziert ist.
6. Qualifizierte Leads werden an Agent 1 uebergeben.
7. Call Agent kann einen Cold oder Warm Call starten, Transkripte speichern und Follow-up vorbereiten.
8. Dashboard zeigt KPIs, Leads, Agentenstatus, Traces und Call-Artefakte.

## Agenten

### Orchestrator / Task Manager

Der Orchestrator interpretiert Voice- oder Text-Commands, plant den Workflow und routet Aufgaben an Finder, Agent 2, Qualification und Call Agent. Er kann Manager-Kommandos mit Featherless planen oder auf deterministische Fallback-Logik zurueckgreifen.

### Finder Agent

Der Finder Agent sucht Business-Leads in einer Stadt. Er nutzt Kategorien wie Autohaus, Logistik, Lagerhalle, Produktion, Grosshandel, Baumarkt, Supermarkt, Fitnessstudio, Moebelhaus und Gewerbepark. Diese Kategorien sind besonders geeignet, weil sie oft grosse Dachflaechen und relevanten Stromverbrauch haben.

### Agent 2: Feasibility Ops Agent

Agent 2 ist der Solar-Entscheidungsagent. Er nimmt eine Adresse, geocodiert sie, ruft Solar-Daten ab, berechnet kWp, Panelanzahl, Jahresertrag, Preisrange, Einsparung, Payback, Lead-Fit, Profitabilitaet und Ghosting-Risiko. Danach gibt er eine Entscheidung zurueck: `PURSUE`, `NURTURE` oder `REJECT`.

### Qualification Agent

Der Qualification Agent kombiniert die Entscheidung von Agent 2 mit Mindestschwellen. Ein Lead wird typischerweise qualifiziert, wenn er nicht rejected ist, mindestens 8 kWp Potenzial hat, Profitabilitaet mindestens 0.55 erreicht und der Vision-Score mindestens 0.60 ist. Wenn Vision nicht verfuegbar ist, kann ein Lead trotzdem ueber Agent 2 qualifiziert werden.

### Call Agent / Agent 1

Agent 1 startet Call-, Video-, E-Mail- oder Webhook-Follow-ups. Ueber Twilio koennen Testcalls gestartet werden. Speechmatics kann Real-time Speech-to-Text fuer Twilio Media Streams liefern. Transkripte und Call Recordings werden im Dashboard sichtbar.

## Wichtige Features

- Stadtbasierte B2B-Lead-Suche
- Adresse-zu-Solarbewertung
- Google Solar API `buildingInsights`
- Google Maps Static Satellitenbild als Dachbild
- Featherless Vision fuer Dachbildanalyse
- Gemini als optionaler strukturierter Decision Layer
- Fallback-Logik fuer stabile Hackathon-Demos
- Agent Trace Stream per Server-Sent Events
- Dashboard mit Leads, KPIs und Agentenstatus
- Manuelle Lead-Erfassung fuer Demo-Sicherheit
- Cold/Warm Call Start aus dem Dashboard
- Twilio Call-Integration mit Speechmatics-Transkripten
- API-first FastAPI Backend

## Technische Architektur

### Backend

- Framework: FastAPI
- Sprache: Python
- Zentrale Endpoints:
  - `GET /dashboard/summary`
  - `POST /orchestrator/workflow`
  - `GET /orchestrator/workflow/stream`
  - `POST /manager/plan`
  - `POST /agent2/evaluate`
  - `POST /finder/run`
  - `POST /twilio/outbound/default-call`
  - `GET /call-agent/transcripts`
  - `GET /call-agent/recordings`
- Das Backend ist demo-safe: Wenn externe APIs fehlen oder ausfallen, erzeugt es deterministische Fallback-Daten.

### Frontend

- Framework: React + Vite + TypeScript
- UI: Agent Control Dashboard
- Hauptansichten:
  - Dashboard mit KPIs und Leads
  - Lead Detail Panel mit Dachbild, Solarwerten und Call-Actions
  - Voice Page fuer Voice/Text Commands
  - Agent Log Page fuer technische Demo

## Sponsor- und Partner-Technologien

### Google AI Studio / Gemini

Gemini wird als optionaler strukturierter Decision Layer genutzt. Agent 2 kann anhand von Solar- und Lead-Scores eine JSON-Entscheidung erzeugen. Die deterministischen Hard Gates bleiben dabei die Source of Truth, damit Gemini keine riskanten Entscheidungen ueberstimmt.

### Google APIs

Google Geocoding, Google Solar API, Google Maps Static und Google Places bilden den Datenkern. Sie machen aus einer Stadt oder Adresse einen realen Solar-Lead mit Koordinaten, Dachbild und Solar-Potenzial.

### Featherless

Featherless wird fuer Vision und Manager Planning genutzt. Das Vision-Modell analysiert Dachbilder und liefert `visualSolarPotentialScore`, Dachtyp, Blocker und Confidence. Der Manager Planner kann deutsche Voice- oder Chat-Kommandos in Agent Tasks uebersetzen.

### Speechmatics

Speechmatics wird fuer Real-time Speech-to-Text in Twilio Media Streams genutzt. Es transkribiert Gespraeche und macht Call-Agent-Interaktionen im Dashboard nachvollziehbar.

### Vultr

Vultr ist der geplante Deployment-Partner fuer die oeffentliche Demo. Ziel ist ein stabiler Cloud-Deploy mit Backend, Frontend und HTTPS, damit Judges die Demo ohne lokale Umgebung testen koennen.

### Kraken

Kraken ist nicht Kernbestandteil des Produkts. Es sollte nur als Sponsor angegeben werden, wenn das Team aktiv den Building-in-Public- oder Social-Engagement-Track bespielt.

## Hackathon Track Empfehlung

Primaerer Track: **Enterprise Utility**

Begruendung: SolarPingu loest ein konkretes Business-Problem, erzeugt messbaren Wert fuer Solarvertriebe und automatisiert einen realen Enterprise-Workflow von Lead Discovery bis Follow-up.

Sekundaere passende Tracks:

- Agentic Workflows, weil mehrere spezialisierte Agents zusammenarbeiten
- Multimodal Intelligence, wenn die Dachbildanalyse mit Featherless Vision in der Demo klar gezeigt wird
- Collaborative Systems, wenn Orchestrator, Finder, Agent 2, Qualification und Call Agent als sichtbares Swarm-System praesentiert werden

## Warum SolarPingu gewinnen kann

SolarPingu passt gut zu lablab.ai, weil es kein generischer Chatbot ist. Es ist ein agentisches Entscheidungssystem mit realem Business Value. Die Agenten handeln auf Basis von Daten, priorisieren Ressourcen und starten Folgeaktionen. Die Demo kann sichtbare Metriken zeigen: gefundene Leads, qualifizierte Leads, kWp, Jahresertrag, Profitabilitaet, Payback, Scheduled Calls und Closing Rate.

## Staerken

- Klarer Pain im Solarvertrieb
- Agenten treffen echte Entscheidungen statt nur Empfehlungen zu geben
- Messbare KPIs und finanzielle Kennzahlen
- Gute Sponsor-Tech-Nutzung mit Gemini, Featherless, Speechmatics, Google APIs und Vultr
- End-to-End-Workflow statt isoliertem Feature
- Demo bleibt durch Fallbacks robust
- Visuelle Dachbilder machen die Demo verstaendlich

## Risiken

- Wenn nur das Dashboard gezeigt wird, kann es wie ein normales Sales-Tool wirken.
- Wenn externe APIs im Mock-Modus laufen, muss das transparent erklaert werden.
- Wenn Speechmatics/Twilio nicht live funktionieren, sollte zumindest ein Call-Simulationspfad gezeigt werden.
- Sponsor-Technologien muessen als Kernmechanik praesentiert werden, nicht als Checkbox.

## Beste Demo-Story

1. "Solarinstallateure verschwenden Zeit auf schlechte Leads."
2. "Ich gebe SolarPingu nur eine Stadt."
3. Finder Agent sucht passende Gewerbeobjekte.
4. Agent 2 bewertet Dach, kWp, Ertrag, Einsparung und Profitabilitaet.
5. Featherless Vision prueft das Satellitenbild.
6. Qualification filtert schlechte Leads aus.
7. Das Dashboard zeigt nur priorisierte Leads.
8. Mit einem Klick startet der Call Agent einen Cold oder Warm Call.
9. Speechmatics transkribiert das Gespraech.
10. Ergebnis: weniger manuelle Recherche, schnellere Kontaktaufnahme, besserer Ressourceneinsatz.

## Submission Positioning

SolarPingu should be positioned as an autonomous revenue operations system for solar companies, not as a CRM or chatbot. The key phrase is: "from city to qualified solar sales action." The jury should understand that the system makes decisions, controls resources, and produces measurable business outcomes.

## Suggested Submission Fields

### Project Name

SolarPingu

### Tagline

Autonomous solar lead discovery, feasibility scoring, and follow-up.

### One-Line Description

SolarPingu is an autonomous solar sales swarm that finds, scores, qualifies, and calls high-value solar leads.

### Track

Enterprise Utility

### Tech Sponsors To Mention

- Google AI Studio / Gemini
- Featherless
- Speechmatics
- Vultr
- Google APIs if allowed as separate technology

Mention Kraken only if there is a real public-building/social engagement campaign.

## Technical Differentiation

SolarPingu differs from a normal lead dashboard because the workflow is autonomous and decision-oriented. It does not only display leads. It discovers candidates, evaluates feasibility, applies business rules, chooses next actions, and triggers outreach. The system also explains its agent steps through trace events, making the AI workflow auditable for judges and operators.

## Current Implementation Notes

- Backend and frontend are local in the repository.
- Backend has deterministic mocks for geocoding, solar, places and decision fallbacks.
- Real deployment should set `USE_MOCK_GEOCODING=false`, `USE_MOCK_SOLAR=false`, and `USE_MOCK_PLACES=false` when API keys are available.
- Real public demo should be hosted on Vultr for sponsor relevance.
- The application should be presented as an end-to-end prototype, not just code.

