"""Messreihen-Verwaltung für droplet_size_NEU.py: Ordner, Metadaten, Schuss-Tabelle, Kalibrierung, Eingabefenster.

Warum ein eigenes Modul: das Hauptskript kümmert sich um Kamera und Bildverarbeitung, dieses Modul um die
Buchführung (was wird wohin geschrieben). So bleibt jede Datei für sich lesbar, und die Buchführung lässt
sich ohne Kamera testen.

Ablage einer Messreihe (unter <Basisordner>/Messreihen/<Name>/):
    messreihe.json   Metadaten: eine "Sitzung" pro Programmstart (Bediener, Bedingungen, Software-Stand, Kalibrierung)
    schuesse.csv     eine Zeile pro Schuss bzw. manueller Messung
    bilder/          <Name>_S001_RAW.png (unverändertes Kamerabild) und <Name>_S001_auswertung.png
    verlauf/         <Name>_S001_verlauf.csv/.png (Tropfengröße über die Zeit vor dem Schuss)
    leerbilder/      Hintergrund-Referenzen (Levitator ohne Tropfen)
Die Kalibrierung gehört zum optischen Aufbau, nicht zu einer Reihe: <Basisordner>/kalibrierung.json (mit Historie),
die Bilder der Skala dazu in <Basisordner>/Kalibrierbilder/.
"""
import csv
import datetime
import hashlib
import json
import os
import re
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk

import cv2

SCHUSS_SPALTEN = [
    "Schuss_ID", "Zeitstempel", "Ausloeser", "Klebepad", "v_gemessen_m_s", "Kommentar",
    "D_eq_mm", "D_eq_std_mm", "D_vol_mm", "D_max_mm", "D_min_mm", "Achsenverhaeltnis", "Neigung_Grad",
    "Rundheit", "Flaeche_mm2", "x_mm_rechts", "y_mm_unten", "n_Bilder",
    "Hintergrund", "Helligkeitsfaktor", "Threshold", "Belichtung_us", "Licht_Modus",
    "mm_pro_px", "Kalibrierung", "Messfenster", "Hinweise",
    "Bild_RAW", "Bild_Auswertung", "Verlauf",
]
KALIBRIER_DATEI = "kalibrierung.json"
STABILE_ANGABEN = ("bediener", "wasser", "levitator", "pad_charge")  # werden beim nächsten Start vorgeschlagen


# --- Hilfsfunktionen ---

def jetzt_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def zahl_aus_text(text):
    """'93,5' oder '93.5' -> 93.5; leer oder keine Zahl -> None."""
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None

def bereinige_name(name):
    """Nur Buchstaben A-Z, Ziffern, '_', '-', '.': Umlaute und Leerzeichen in Pfaden machen unter Windows Ärger."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip()).strip("_") or "Test"

def schreibe_png(pfad, bild):
    """Wie cv2.imwrite, aber mit Fehlermeldung statt stillem Scheitern und auch für Pfade mit Umlauten."""
    erfolg, png_daten = cv2.imencode(".png", bild)
    if not erfolg:
        raise OSError(f"PNG konnte nicht erzeugt werden: {pfad}")
    with open(pfad, "wb") as datei:
        datei.write(png_daten.tobytes())

def erreichbarer_ordner(wunsch_ordner, ersatz_ordner):
    """Gibt wunsch_ordner zurück, oder ersatz_ordner (lokal), wenn z.B. das Google-Laufwerk nicht verbunden ist."""
    for ordner in (wunsch_ordner, ersatz_ordner):
        try:
            os.makedirs(ordner, exist_ok=True)
            if ordner != wunsch_ordner:
                print(f"\n!!! {wunsch_ordner} nicht erreichbar - es wird LOKAL gespeichert in: {ordner} !!!")
                print("!!! Dateien spaeter ins Laufwerk kopieren. !!!\n")
            return ordner
        except OSError:
            continue
    raise OSError(f"Weder {wunsch_ordner} noch {ersatz_ordner} beschreibbar.")

def software_stand(skript_pfade):
    """Git-Commit (falls verfügbar) und Prüfsummen der Skripte: so ist später klar, mit welchem Code gemessen wurde."""
    stand = {"git_commit": "unbekannt"}
    skript_ordner = os.path.dirname(os.path.abspath(skript_pfade[0]))
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=skript_ordner,
                                capture_output=True, text=True, timeout=5)
        aenderungen = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=skript_ordner,
                                     capture_output=True, text=True, timeout=5)
        if commit.returncode == 0:
            stand["git_commit"] = commit.stdout.strip() + (" + lokale Aenderungen" if aenderungen.stdout.strip() else "")
    except (OSError, subprocess.SubprocessError):
        pass  # git nicht installiert: die Prüfsummen reichen zur Identifikation
    for pfad in skript_pfade:
        with open(pfad, "rb") as datei:
            stand[f"sha256_{os.path.basename(pfad)}"] = hashlib.sha256(datei.read()).hexdigest()[:12]
    return stand


# --- Kalibrierung ---

def lade_kalibrierung(basis_ordner, standard_mm_pro_px):
    """Letzte gespeicherte Kalibrierung, sonst der Standardwert aus dem Skript (als unkalibriert markiert)."""
    try:
        with open(os.path.join(basis_ordner, KALIBRIER_DATEI), encoding="utf-8") as datei:
            return json.load(datei)[-1]
    except (OSError, ValueError, IndexError, KeyError):
        return {"datum": "", "mm_pro_px": standard_mm_pro_px, "methode": "UNKALIBRIERT (Standardwert im Skript)", "referenz": ""}

def speichere_kalibrierung(basis_ordner, eintrag):
    """Hängt eine Kalibrierung an die Historie an; frühere Einträge bleiben erhalten."""
    pfad = os.path.join(basis_ordner, KALIBRIER_DATEI)
    try:
        with open(pfad, encoding="utf-8") as datei:
            historie = json.load(datei)
    except (OSError, ValueError):
        historie = []
    historie.append(eintrag)
    with open(pfad, "w", encoding="utf-8") as datei:
        json.dump(historie, datei, indent=2, ensure_ascii=False)

def kalibrier_text(kalibrierung):
    """Kurzbeschreibung für Tabelle und Anzeige."""
    teile = [kalibrierung.get("datum", ""), kalibrierung.get("methode", ""), kalibrierung.get("referenz", "")]
    return ", ".join(teil for teil in teile if teil)

def ist_kalibriert(kalibrierung):
    return bool(kalibrierung.get("datum"))

def speichere_kalibrierbild(basis_ordner, bild):
    """Speichert das unveränderte Kamerabild (z.B. einer Skala) in <Basisordner>/Kalibrierbilder/.
    Darauf wird später der Maßstab gemessen - deshalb das Originalbild, kein Bildschirmfoto."""
    ordner = os.path.join(basis_ordner, "Kalibrierbilder")
    os.makedirs(ordner, exist_ok=True)
    dateiname = f"kalibrierbild_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    schreibe_png(os.path.join(ordner, dateiname), bild)
    return os.path.join(ordner, dateiname)

def neuestes_kalibrierbild(basis_ordner):
    """Dateiname des zuletzt gespeicherten Kalibrierbildes ("" wenn keins), als Vorschlag im Kalibrier-Fenster."""
    ordner = os.path.join(basis_ordner, "Kalibrierbilder")
    try:
        bilder = [name for name in os.listdir(ordner) if name.lower().endswith(".png")]
    except OSError:
        return ""
    return max(bilder, key=lambda name: os.path.getmtime(os.path.join(ordner, name)), default="")


# --- Eingabefenster (tkinter) ---

def formular(titel, felder, info_text="", pruefe=None, ok_text="OK", abbrechen_text="Abbrechen"):
    """Zeigt ein Eingabefenster und wartet, bis es geschlossen wird.
    felder: Liste von (schluessel, beschriftung, vorgabe) für ein Textfeld,
            oder (schluessel, beschriftung, vorgabe, auswahl_liste) für eine Auswahlliste (Dropdown).
    pruefe(werte, fenster) -> Fehlermeldung (Fenster bleibt offen) oder None.
    Rückgabe: {schluessel: eingabe} oder None, wenn abgebrochen wurde. Enter = OK, Esc = Abbrechen."""
    fenster = tk.Tk()
    fenster.title(titel)
    fenster.attributes("-topmost", True)  # vor dem Kamerabild erscheinen
    fenster.resizable(False, False)
    if info_text:
        tk.Label(fenster, text=info_text, justify="left", anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 6))

    eingabefelder = {}
    for zeile, feld in enumerate(felder, start=1):
        schluessel, beschriftung, vorgabe = feld[:3]
        auswahl_liste = feld[3] if len(feld) > 3 else None
        tk.Label(fenster, text=beschriftung, anchor="w").grid(row=zeile, column=0, sticky="w", padx=10, pady=2)
        if auswahl_liste is not None:
            # Dropdown: nur die vorgegebenen Werte sind möglich -> einheitliche Schreibweise in der Tabelle
            eingabefeld = ttk.Combobox(fenster, values=auswahl_liste, state="readonly", width=37)
            if vorgabe in auswahl_liste:
                eingabefeld.set(vorgabe)
        else:
            eingabefeld = tk.Entry(fenster, width=40)
            eingabefeld.insert(0, vorgabe)
        eingabefeld.grid(row=zeile, column=1, padx=10, pady=2)
        eingabefelder[schluessel] = eingabefeld

    fehler_anzeige = tk.Label(fenster, text="", fg="red", anchor="w", justify="left")
    fehler_anzeige.grid(row=len(felder) + 1, column=0, columnspan=2, sticky="w", padx=10)
    ergebnis = {"werte": None}

    def bestaetigen(event=None):
        werte = {schluessel: feld.get().strip() for schluessel, feld in eingabefelder.items()}
        fehler = pruefe(werte, fenster) if pruefe else None
        if fehler:
            fehler_anzeige.config(text=fehler)
            return
        ergebnis["werte"] = werte
        fenster.destroy()

    knopfleiste = tk.Frame(fenster)
    knopfleiste.grid(row=len(felder) + 2, column=0, columnspan=2, pady=10)
    tk.Button(knopfleiste, text=ok_text, width=16, command=bestaetigen).pack(side="left", padx=5)
    tk.Button(knopfleiste, text=abbrechen_text, width=16, command=fenster.destroy).pack(side="left", padx=5)
    fenster.bind("<Return>", bestaetigen)
    fenster.bind("<Escape>", lambda event: fenster.destroy())
    if eingabefelder:
        erstes_feld = next(iter(eingabefelder.values()))
        fenster.after(150, erstes_feld.focus_force)  # Cursor direkt ins erste Feld
    fenster.mainloop()
    return ergebnis["werte"]

def frage_wiederholen(titel, text):
    """Ja/Nein-Rückfrage 'Wiederholen?' ohne eigenes Formular."""
    fenster = tk.Tk()
    fenster.withdraw()
    fenster.attributes("-topmost", True)
    antwort = messagebox.askretrycancel(titel, text, parent=fenster)
    fenster.destroy()
    return antwort

def letzte_angaben(basis_ordner):
    """Name und stabile Angaben der zuletzt benutzten Messreihe, als Vorschlag für das Startfenster."""
    reihen_ordner = os.path.join(basis_ordner, "Messreihen")
    try:
        metadateien = [os.path.join(reihen_ordner, name, "messreihe.json") for name in os.listdir(reihen_ordner)]
        metadateien = [pfad for pfad in metadateien if os.path.isfile(pfad)]
        with open(max(metadateien, key=os.path.getmtime), encoding="utf-8") as datei:
            daten = json.load(datei)
    except (OSError, ValueError):  # max() einer leeren Liste ist auch ein ValueError
        return {}
    sitzung = daten["sitzungen"][-1] if daten.get("sitzungen") else {}
    return {"name": daten.get("messreihe", ""), **{schluessel: sitzung.get(schluessel, "") for schluessel in STABILE_ANGABEN}}

def frage_messreihen_angaben(basis_ordner):
    """Startfenster: Name der Messreihe und Versuchsbedingungen.
    Temperatur und Luftfeuchte werden bewusst NICHT vorgeschlagen - sie sollen jedes Mal frisch abgelesen werden."""
    vorschlag = letzte_angaben(basis_ordner)
    felder = [
        ("name", "Name der Messreihe", vorschlag.get("name", "")),
        ("bediener", "Bediener/in", vorschlag.get("bediener", "")),
        ("wasser", "Wasser (Art, Charge)", vorschlag.get("wasser", "VE-Wasser")),
        ("temperatur_C", "Raumtemperatur [°C] (optional)", ""),
        ("luftfeuchte_prozent", "rel. Luftfeuchte [%] (optional)", ""),
        ("levitator", "Levitator-Einstellung", vorschlag.get("levitator", "")),
        ("pad_charge", "Pad-/Bead-Charge", vorschlag.get("pad_charge", "")),
        ("bemerkung", "Bemerkung", ""),
    ]

    def pruefe(werte, fenster):
        if not werte["name"]:
            return "Bitte einen Namen fuer die Messreihe eingeben."
        for schluessel, beschriftung in (("temperatur_C", "Raumtemperatur"), ("luftfeuchte_prozent", "Luftfeuchte")):
            if werte[schluessel] and zahl_aus_text(werte[schluessel]) is None:
                return f"{beschriftung} ist keine Zahl."
        return None

    werte = formular("Messreihe", felder, pruefe=pruefe, ok_text="Start", abbrechen_text="Nur testen",
                     info_text="Nur der Name ist Pflicht, alle anderen Felder duerfen leer bleiben.\n"
                               "Gleicher Name wie eine bestehende Messreihe = die Reihe wird fortgesetzt.\n"
                               "'Nur testen' speichert in eine Reihe 'Test_<Datum>'.")
    if werte is None:
        return {"name": "Test_" + datetime.date.today().strftime("%Y%m%d")}
    for schluessel in ("temperatur_C", "luftfeuchte_prozent"):
        if werte[schluessel]:
            werte[schluessel] = zahl_aus_text(werte[schluessel])
    return werte

def frage_kalibrierung(aktueller_px_pro_mm, kalibrierbild):
    """Fenster für Taste 'k': Maßstab in Pixel pro mm eingeben, gemessen auf einem Bild der Skala (z.B. in Inkscape).
    Rückgabe: {"px_pro_mm": float, "kalibrierbild": str, "skala": str} oder None bei Abbruch."""
    def pruefe(werte, fenster):
        px_pro_mm = zahl_aus_text(werte["px_pro_mm"])
        if px_pro_mm is None or px_pro_mm <= 0:
            return "Bitte Pixel pro mm als Zahl > 0 eingeben."
        if px_pro_mm < 1:
            return "Das sieht nach mm pro Pixel aus - bitte PIXEL pro mm eingeben (z.B. 143.8)."
        abweichung = px_pro_mm / aktueller_px_pro_mm - 1
        if abs(abweichung) > 0.2 and not messagebox.askyesno(
                "Grosse Aenderung",
                f"{px_pro_mm:g} px/mm weicht {100 * abweichung:+.0f} % vom bisherigen Wert ({aktueller_px_pro_mm:.1f} px/mm) ab.\n"
                "Wurde an der Optik etwas veraendert? Trotzdem uebernehmen?", parent=fenster):
            return "Bitte den Wert pruefen."
        return None

    werte = formular("Kalibrieren: Pixel pro mm",
                     [("px_pro_mm", "Pixel pro mm [px/mm]", ""),
                      ("kalibrierbild", "Gemessen auf Bild", kalibrierbild),
                      ("skala", "Skala (z.B. Objektmikrometer 10 mm)", "")],
                     info_text=f"Bisher: {aktueller_px_pro_mm:.2f} px/mm\n"
                               "Wert = gemessene Pixel / bekannte Laenge in mm, z.B. 719 px / 5 mm = 143.8 px/mm.\n"
                               "Eine lange Strecke messen, von Strichmitte zu Strichmitte.",
                     pruefe=pruefe, ok_text="Uebernehmen")
    if werte is not None:
        werte["px_pro_mm"] = zahl_aus_text(werte["px_pro_mm"])
    return werte

def frage_schuss_angaben(reihe, schuss_id, tropfen_text, klebepad_typen, v_bereich_m_s):
    """Fenster nach jedem Schuss: Klebepad (Auswahlliste), extern gemessene Geschwindigkeit, Kommentar.
    Vorausgewählt ist das Klebepad des letzten Schusses. 'Leer lassen' speichert den Schuss trotzdem
    (Felder leer) - ein Schuss geht nie verloren."""
    def pruefe(werte, fenster):
        if not werte["klebepad"]:
            return "Bitte das Klebepad auswaehlen."
        if werte["v"]:
            geschwindigkeit = zahl_aus_text(werte["v"])
            if geschwindigkeit is None:
                return "Geschwindigkeit ist keine Zahl."
            if not v_bereich_m_s[0] <= geschwindigkeit <= v_bereich_m_s[1] and not messagebox.askyesno(
                    "Geschwindigkeit pruefen",
                    f"v = {geschwindigkeit:g} m/s liegt ausserhalb von {v_bereich_m_s[0]:g}-{v_bereich_m_s[1]:g} m/s.\n"
                    "Trotzdem so speichern?", parent=fenster):
                return "Bitte Geschwindigkeit pruefen."
        return None

    werte = formular(f"Schuss {schuss_id}",
                     [("klebepad", "Klebepad", reihe.letzter_klebepad, klebepad_typen),
                      ("v", "v gemessen [m/s]", ""),
                      ("kommentar", "Kommentar (optional)", "")],
                     info_text=f"Messreihe {reihe.name}  -  Schuss {schuss_id}\nTropfen: {tropfen_text}",
                     pruefe=pruefe, ok_text="Speichern", abbrechen_text="Leer lassen")
    if werte is None:
        return {"klebepad": "", "v": None, "kommentar": ""}
    werte["v"] = zahl_aus_text(werte["v"]) if werte["v"] else None
    return werte


# --- Messreihe ---

class Messreihe:
    """Ein Ordner pro Messreihe. Ein vorhandener Ordner gleichen Namens wird fortgesetzt (Nummerierung läuft weiter)."""

    def __init__(self, basis_ordner, name):
        self.name = bereinige_name(name)
        self.ordner = os.path.join(basis_ordner, "Messreihen", self.name)
        for unterordner in ("bilder", "verlauf", "leerbilder"):
            os.makedirs(os.path.join(self.ordner, unterordner), exist_ok=True)
        self.csv_pfad = os.path.join(self.ordner, "schuesse.csv")
        self.metadaten_pfad = os.path.join(self.ordner, "messreihe.json")

        bisherige_zeilen = self._lies_tabelle()
        nummern = []
        for zeile in bisherige_zeilen:
            treffer = re.fullmatch(r"S(\d+)", zeile.get("Schuss_ID", ""))
            if treffer:
                nummern.append(int(treffer.group(1)))
        self.naechste_nummer = max(nummern, default=0) + 1
        # Klebepad des letzten Schusses: wird im nächsten Schuss-Fenster vorausgewählt
        bisherige_klebepads = [zeile["Klebepad"] for zeile in bisherige_zeilen if zeile.get("Klebepad")]
        self.letzter_klebepad = bisherige_klebepads[-1] if bisherige_klebepads else ""
        if bisherige_zeilen:
            print(f"--- Messreihe '{self.name}' wird FORTGESETZT ({len(bisherige_zeilen)} Zeilen, naechster Schuss {self.vorschau_id()}) ---")
        else:
            print(f"--- Neue Messreihe '{self.name}': {self.ordner} ---")

    def _lies_tabelle(self):
        if not os.path.isfile(self.csv_pfad):
            return []
        with open(self.csv_pfad, newline="", encoding="utf-8-sig") as datei:
            leser = csv.DictReader(datei, delimiter=";")
            if leser.fieldnames and leser.fieldnames != SCHUSS_SPALTEN:
                raise RuntimeError(f"{self.csv_pfad} hat andere Spalten als diese Skriptversion. "
                                   "Bitte einen neuen Namen fuer die Messreihe waehlen.")
            return list(leser)

    def vorschau_id(self):
        """ID des nächsten Schusses, ohne sie zu vergeben."""
        return f"S{self.naechste_nummer:03d}"

    def neuer_schuss(self):
        """Vergibt die nächste Schuss-ID. Sie ist sofort verbraucht - auch wenn danach etwas schiefgeht,
        werden so nie Dateien eines früheren Schusses überschrieben."""
        schuss_id = self.vorschau_id()
        self.naechste_nummer += 1
        return schuss_id

    def pfad(self, unterordner, schuss_id, art, endung=""):
        """z.B. pfad('bilder', 'S007', 'RAW', '.png') -> .../bilder/<Name>_S007_RAW.png"""
        return os.path.join(self.ordner, unterordner, f"{self.name}_{schuss_id}_{art}{endung}")

    def speichere_bild(self, bild, schuss_id, art):
        pfad = self.pfad("bilder", schuss_id, art, ".png")
        schreibe_png(pfad, bild)
        return os.path.basename(pfad)

    def speichere_leerbild(self, bild):
        dateiname = f"{self.name}_leerbild_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        schreibe_png(os.path.join(self.ordner, "leerbilder", dateiname), bild)
        return dateiname

    def starte_sitzung(self, angaben, technik):
        """Hängt eine Sitzung (= dieser Programmstart) an messreihe.json an."""
        try:
            with open(self.metadaten_pfad, encoding="utf-8") as datei:
                metadaten = json.load(datei)
        except (OSError, ValueError):
            metadaten = {"messreihe": self.name, "angelegt": jetzt_text(), "sitzungen": []}
        metadaten["sitzungen"].append({"start": jetzt_text(), "erster_schuss": self.vorschau_id(), **angaben, **technik})
        with open(self.metadaten_pfad, "w", encoding="utf-8") as datei:
            json.dump(metadaten, datei, indent=2, ensure_ascii=False)

    def _haenge_zeile_an(self, pfad, zeile):
        neue_datei = not os.path.isfile(pfad) or os.path.getsize(pfad) == 0
        # utf-8-sig: Excel erkennt so Umlaute in Kommentaren richtig
        with open(pfad, "a", newline="", encoding="utf-8-sig") as datei:
            schreiber = csv.DictWriter(datei, fieldnames=SCHUSS_SPALTEN, delimiter=";", restval="")
            if neue_datei:
                schreiber.writeheader()
            schreiber.writerow(zeile)

    def schreibe_zeile(self, zeile):
        """Hängt eine Zeile an schuesse.csv an. Ist die Datei gesperrt (typisch: in Excel geöffnet), wird
        nachgefragt; bei Abbruch landet die Zeile in schuesse_ERSATZ.csv, damit sie nicht verloren geht."""
        gespeichert = False
        while not gespeichert:
            try:
                self._haenge_zeile_an(self.csv_pfad, zeile)
                gespeichert = True
            except OSError as fehler:
                if not frage_wiederholen("Tabelle gesperrt",
                                         f"schuesse.csv kann nicht geschrieben werden:\n{fehler}\n\n"
                                         "Ist die Datei in Excel geoeffnet? Bitte schliessen und 'Wiederholen' druecken.\n"
                                         "'Abbrechen' schreibt die Zeile in schuesse_ERSATZ.csv."):
                    break
        if not gespeichert:
            ersatz_pfad = os.path.join(self.ordner, "schuesse_ERSATZ.csv")
            self._haenge_zeile_an(ersatz_pfad, zeile)
            print(f"\n!!! {zeile['Schuss_ID']} steht in {ersatz_pfad} - spaeter in schuesse.csv uebernehmen !!!")
        if zeile.get("Klebepad"):
            self.letzter_klebepad = zeile["Klebepad"]
