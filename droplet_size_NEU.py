import cv2
import numpy as np
from ids_peak import ids_peak
from ids_peak_ipl import ids_peak_ipl
import datetime
import sys
import csv
import os
import serial
import time # <-- NEU für das 2-Sekunden-Intervall
import tkinter as tk           # <-- NEU: Eingabefenster nach dem Schuss
from tkinter import ttk

# --- KONFIGURATION ---
pixel_to_mm =  0.0126259
ROI_WIDTH, ROI_HEIGHT = 960, 800
DISPLAY_SCALE = 1
MIN_AREA_PX = 300  # Ignoriert Staub
MAX_AREA_PX = 100000  # Ignoriert den Hintergrund (vorher 270000 für Referenzkugel 4mm)
# <-- NEU: Licht-Modi = Belichtungszeit (Mikrosekunden) + Kontrast-Threshold je Beleuchtung, umschaltbar mit Taste 'm'
LICHT_MODI = {
    "HIGH LIGHT": {"exposure_us": 50,    "threshold": 50},  # 0 = kürzeste Belichtung, die die Kamera kann (schärfstes Bild)
    "LOW LIGHT":  {"exposure_us": 1600, "threshold": 21},
}
# <-- NEU: False = EIN Hintergrundwert fürs ganze Bild (Median der Helligkeit). Faustregel: Threshold = halbe Helligkeit
#          des Hintergrunds (Anzeige "BG"). True = geglättete Hintergrund-Schätzung wie früher (für ungleichmäßiges Licht).
HINTERGRUND_SCHAETZEN = False
licht_modus = "HIGH LIGHT"  # Start-Modus
exposure_time = LICHT_MODI[licht_modus]["exposure_us"] # Startwert Belichtungszeit in Mikrosekunden
OUTPUT_DIR = r"G:\Geteilte Ablagen\DE10 TRA Promotion Hd Reinigungswirkung OPN OWN\Versuch\Messreihen"
# <-- NEU: Pro Messtag ein Ordner OUTPUT_DIR/<Datum> mit allen Bildern, Verläufen und der Tages-CSV.
# Alle Tages-CSVs haben dieselben Spalten -> sie lassen sich später einfach untereinander hängen.
CSV_KOPF = ["Datum", "Uhrzeit", "Pad_Nr", "Klebepad", "v_m_s", "Aufprallwinkel_deg", "Dateiname_RAW", "Flaeche_mm2", "D_max_mm", "D_min_mm", "D_eq_mm", "Rundheit", "Status"]
KLEBEPAD_TYPEN = ["AN869", "CQ778", "BW948"]  # <-- NEU: Auswahl im Fenster nach dem Schuss (anderes kann eingetippt werden)
ARDUINO_PORT = "COM7"  # <-- NEU: Hier musst du den COM-Port deines Arduinos eintragen
BAUD_RATE = 9600       # <-- NEU: Muss mit Serial.begin() im Arduino übereinstimmen
LOG_INTERVAL_S = 0.2   # <-- NEU: Abstand zwischen zwei Verlaufs-Punkten in Sekunden (0 = jedes Bild)
PLOT_WINDOW_S = 0      # <-- NEU: Sichtbares Zeitfenster im Live-Plot in Sekunden (0 = gesamter Verlauf)
PLOT_W, PLOT_H = 800, 400
MA_WINDOW_S = 5.0      # <-- NEU: Zeitfenster des gleitenden Mittelwerts im Live-Plot in Sekunden
TREND_WINDOW_S = 30.0  # <-- NEU: Zeitfenster, aus dem die Änderungsrate (mm/s) für die Prognose bestimmt wird
VORWARN_S = 30.0       # <-- NEU: Vorwarn-Linie = Tropfengröße, die so viele Sekunden VOR dem Ziel erreicht wird
ziel_d_eq_mm = None    # <-- NEU: Ziel-Tropfengröße D-Eq in mm (None = keine Linie), live setzbar mit Taste 'z'
# <-- NEU: Messfenster - gemessen wird nur darin. Maus: links ziehen = neues Fenster, rechts klicken = ganzes Bild.
#          Pfeil links/rechts = Fenster um seine Mitte verkleinern/vergrößern, 'r' = ganzes Bild.
messfenster = (120, 120, 840, 680)  # (x_links, y_oben, x_rechts, y_unten) in Bildpixeln, None = ganzes Bild. Den beim Ändern
                               # im Terminal ausgegebenen Wert hier eintragen, dann gilt er schon beim Start.
MESSFENSTER_SCHRITT_PX = 20    # Pfeil links/rechts: so viele Pixel je Seite
MESSFENSTER_MIN_PX = 40        # kleinste Fensterbreite/-höhe
GRUPPEN_ABSTAND_PX = 40        # Fragmente mit kleinerem Abstand gelten als EIN Objekt (z.B. vom Glanzpunkt zerteilter Rand)
maus_zug = {"start": None, "aktuell": None}  # Zustand, während mit der Maus ein Fenster aufgezogen wird

# neue Funktionen für die Zielgrößenüberwachung werden hier definiert

print("--- Schritt 1: Skript geladen, starte Initialisierung ---")

def start_verlauf_log():
    """Startet einen neuen Verlauf (t = 0). Die Daten liegen nur im Arbeitsspeicher,
    bis sie mit speichere_verlauf() geschrieben werden."""
    print("\n--- Verlauf GESTARTET (wird erst mit dem Arduino-Signal gespeichert) ---")
    return {"t0": time.time(), "letzte_zeit": 0.0, "t": [], "d_eq": [], "zeilen": []}

def tages_ordner(zeitpunkt):
    """NEU: Ordner des Messtags, z.B. Tropfen_Messdaten/2026-12-07 (wird angelegt, falls er fehlt)."""
    ordner = os.path.join(OUTPUT_DIR, zeitpunkt.strftime('%Y-%m-%d'))
    os.makedirs(ordner, exist_ok=True)
    return ordner

def speichere_verlauf(log, ts_file, ordner):
    """Schreibt den aufgezeichneten Verlauf als CSV und den Plot als PNG in den Tages-Ordner.
    ts_file ist derselbe Zeitstempel wie bei den Tropfenbildern, damit die Dateien zusammengehören."""
    if not log["zeilen"]:
        print("\n--- Verlauf enthaelt keine Messpunkte - nichts gespeichert. ---")
        return
    path = os.path.join(ordner, f"tropfen_{ts_file}_verlauf.csv")
    try:
        with open(path, mode='w', newline='') as f:
            writer = csv.writer(f, delimiter=';')
            writer.writerow(["Zeitstempel", "t_s", "Flaeche_mm2", "D_max_mm", "D_min_mm", "D_eq_mm"])
            writer.writerows(log["zeilen"])
        cv2.imwrite(path.replace(".csv", ".png"), zeichne_verlauf(log["t"], log["d_eq"]))
        print(f"\n--- Verlauf GESPEICHERT ({len(log['zeilen'])} Messpunkte): {path} ---")
    except OSError as e:
        print(f"\n--- FEHLER: Verlauf konnte nicht gespeichert werden ({e}) ---")

def gleitender_mittelwert(t, d):
    """Gleitender Mittelwert von d über die jeweils letzten MA_WINDOW_S Sekunden.
    Lücken (NaN) werden beim Mitteln ignoriert und bleiben im Ergebnis Lücken."""
    ok = np.isfinite(d)
    summe = np.concatenate(([0.0], np.cumsum(np.where(ok, d, 0.0))))
    anzahl = np.concatenate(([0], np.cumsum(ok)))
    start = np.searchsorted(t, t - MA_WINDOW_S, side='left')
    ende = np.arange(len(t)) + 1
    with np.errstate(invalid='ignore', divide='ignore'):
        ma = (summe[ende] - summe[start]) / (anzahl[ende] - anzahl[start])
    ma[~ok] = np.nan
    return ma

def berechne_prognose(t, d):
    """Schätzt aus dem linearen Trend der letzten TREND_WINDOW_S Sekunden, wann das Ziel erreicht wird.
    Rückgabe: (Vorwarn-Niveau in mm, Restzeit bis zum Ziel in s) oder None, wenn kein Ziel gesetzt ist,
    noch zu wenig Daten vorliegen oder sich der Tropfen nicht auf das Ziel zubewegt."""
    if ziel_d_eq_mm is None or len(t) == 0:
        return None
    m = np.isfinite(d) & (t >= t[-1] - TREND_WINDOW_S)
    if m.sum() < 5 or t[m][-1] - t[m][0] < 0.25 * TREND_WINDOW_S:
        return None
    steigung, d_jetzt = np.polyfit(t[m] - t[-1], d[m], 1)  # mm/s und Trendwert zum aktuellen Zeitpunkt
    if steigung == 0:
        return None
    restzeit = (ziel_d_eq_mm - d_jetzt) / steigung
    if restzeit <= 0:
        return None
    return ziel_d_eq_mm - steigung * VORWARN_S, restzeit

def zeichne_verlauf(t_list, d_list):
    """Zeichnet D_eq über der Zeit als Bild (reines OpenCV, damit die Kamera-Schleife schnell bleibt).
    Zusätzlich: gleitender Mittelwert, Ziel-Linie und Vorwarn-Linie (VORWARN_S vor dem Ziel)."""
    canvas = np.full((PLOT_H, PLOT_W, 3), 255, np.uint8)
    li, re, ob, un = 70, 20, 35, 40  # Ränder um die Plotfläche
    font = cv2.FONT_HERSHEY_SIMPLEX
    t, d = np.asarray(t_list, dtype=float), np.asarray(d_list, dtype=float)
    ma = gleitender_mittelwert(t, d)
    prognose = berechne_prognose(t, d)
    # Ziel erreicht = der Mittelwert liegt inzwischen auf der anderen Seite des Ziels als der Startwert
    gueltig = ma[np.isfinite(ma)]
    erreicht = (ziel_d_eq_mm is not None and gueltig.size > 0
                and (gueltig[0] - ziel_d_eq_mm) * (gueltig[-1] - ziel_d_eq_mm) <= 0)
    if PLOT_WINDOW_S > 0:
        sichtbar = t >= t[-1] - PLOT_WINDOW_S
        t, d, ma = t[sichtbar], d[sichtbar], ma[sichtbar]
    ok = np.isfinite(d)

    if ok.any():
        t_min, t_max = t[0], max(t[-1], t[0] + 1.0)
        # Die waagerechten Linien sollen immer im sichtbaren Bereich liegen
        linien = [] if ziel_d_eq_mm is None else [ziel_d_eq_mm] + ([prognose[0]] if prognose else [])
        d_min, d_max = min([d[ok].min()] + linien), max([d[ok].max()] + linien)
        rand = max(0.05 * (d_max - d_min), 0.01)  # etwas Luft, auch bei konstantem Wert
        d_min, d_max = d_min - rand, d_max + rand

        # Gitter & Achsenbeschriftung
        for i in range(5):
            y = int(ob + i * (PLOT_H - ob - un) / 4)
            x = int(li + i * (PLOT_W - li - re) / 4)
            cv2.line(canvas, (li, y), (PLOT_W - re, y), (220, 220, 220), 1)
            cv2.line(canvas, (x, ob), (x, PLOT_H - un), (220, 220, 220), 1)
            cv2.putText(canvas, f"{d_max - i * (d_max - d_min) / 4:.3f}", (10, y + 4), font, 0.4, (0, 0, 0), 1)
            cv2.putText(canvas, f"{t_min + i * (t_max - t_min) / 4:.1f}", (x - 15, PLOT_H - un + 18), font, 0.4, (0, 0, 0), 1)

        px = li + (t - t_min) / (t_max - t_min) * (PLOT_W - li - re)
        y_von = lambda wert: (PLOT_H - un) - (wert - d_min) / (d_max - d_min) * (PLOT_H - ob - un)

        def hlinie(wert, farbe, text):
            y = int(y_von(wert))
            cv2.line(canvas, (li, y), (PLOT_W - re, y), farbe, 1, cv2.LINE_AA)
            cv2.putText(canvas, text, (li + 6, y - 5 if y - 5 > ob + 12 else y + 14), font, 0.4, farbe, 1, cv2.LINE_AA)

        def kurve(werte, farbe, dicke):
            # Bei Lücken (kein Tropfen erkannt = NaN) wird die Linie unterbrochen
            py = y_von(werte)
            for seg in np.split(np.arange(len(werte)), np.where(~ok)[0]):
                seg = seg[ok[seg]]
                if len(seg) >= 2:
                    pts = np.column_stack((px[seg], py[seg])).astype(np.int32)
                    cv2.polylines(canvas, [pts], False, farbe, dicke, cv2.LINE_AA)

        # Waagerechte Linien: Ziel (grün) und Vorwarn-Niveau (orange)
        if ziel_d_eq_mm is not None:
            hlinie(ziel_d_eq_mm, (0, 140, 0), f"Ziel {ziel_d_eq_mm:.3f} mm")
            if prognose:
                hlinie(prognose[0], (0, 110, 255), f"{VORWARN_S:g} s vor Ziel: {prognose[0]:.3f} mm")

        kurve(d, (235, 190, 140), 1)   # Rohwerte: hell und dünn
        kurve(ma, (180, 60, 0), 2)     # Gleitender Mittelwert: kräftig
        letzter = np.where(ok)[0][-1]
        cv2.circle(canvas, (int(px[letzter]), int(y_von(ma[letzter]))), 3, (0, 0, 255), -1)

    cv2.rectangle(canvas, (li, ob), (PLOT_W - re, PLOT_H - un), (0, 0, 0), 1)
    if ok.size and ok[-1]:
        status = f"aktuell: {d[-1]:.3f}  |  Mittel ({MA_WINDOW_S:g} s): {ma[-1]:.3f}"
    else:
        status = "Suche Tropfen..."
    farbe = (0, 0, 0)
    if ziel_d_eq_mm is not None:
        if erreicht:
            status += "  |  ZIEL ERREICHT"
            farbe = (0, 0, 255)
        elif prognose:
            status += f"  |  Ziel in ~{prognose[1]:.0f} s"
            if prognose[1] <= VORWARN_S: farbe = (0, 0, 255)  # Rot: weniger als VORWARN_S bis zum Ziel
        else:
            status += "  |  Ziel: kein Trend"
    cv2.putText(canvas, f"D-Eq [mm] ueber t [s]  |  {status}", (li, 22), font, 0.5, farbe, 1, cv2.LINE_AA)
    return canvas

def log_und_plot_tropfengroesse(log, cnt, d1_px, d2_px):
    """Zeichnet die aktuelle Tropfengröße auf (im Arbeitsspeicher) und aktualisiert den Live-Plot.
    Wird in jedem Schleifendurchlauf aufgerufen, arbeitet aber nur alle LOG_INTERVAL_S."""
    jetzt = time.time()
    if jetzt - log["letzte_zeit"] < LOG_INTERVAL_S:
        return
    log["letzte_zeit"] = jetzt
    t = jetzt - log["t0"]

    if d1_px > 0 and cnt is not None:
        # Gleiche Definitionen wie beim Speichern mit 's'
        area = cv2.contourArea(cnt) * (pixel_to_mm ** 2)
        d_eq = 2 * np.sqrt(area / np.pi)
        d1_mm, d2_mm = d1_px * pixel_to_mm, d2_px * pixel_to_mm
        log["zeilen"].append([
            datetime.datetime.now().strftime('%d.%m.%Y %H:%M:%S.%f')[:-3],
            f"{t:.3f}",
            f"{area:.4f}",
            f"{max(d1_mm, d2_mm):.3f}",
            f"{min(d1_mm, d2_mm):.3f}",
            f"{d_eq:.3f}"
        ])
    else:
        d_eq = np.nan  # Kein Tropfen erkannt -> Lücke im Plot, keine CSV-Zeile

    log["t"].append(t)
    log["d_eq"].append(d_eq)
    cv2.imshow('Tropfengroesse Verlauf', zeichne_verlauf(log["t"], log["d_eq"]))

def setze_belichtung(nodemap, wunsch_us):
    """NEU: Setzt die Belichtungszeit, begrenzt auf den Bereich der Kamera (0 -> kürzeste mögliche), und gibt
    den Wert zurück, den die Kamera WIRKLICH hat. Früher wurde z.B. 0 angezeigt, obwohl die Kamera 0 ablehnt
    und still den alten Wert behält."""
    knoten = nodemap.FindNode("ExposureTime")
    try:
        knoten.SetValue(min(max(wunsch_us, knoten.Minimum()), knoten.Maximum()))
        return knoten.Value()
    except Exception as fehler:
        print(f"--- Info: Belichtung {wunsch_us:.0f} us konnte nicht gesetzt werden ({fehler}) ---")
        return wunsch_us

def frage_schuss_angaben():
    """NEU: Ein Fenster nach dem Schuss: Pad-Nummer, Klebepad, Geschwindigkeit, Aufprallwinkel, Status.
    Enter oder OK = übernehmen, Esc = leer lassen (die Messung wird trotzdem gespeichert).
    "Abbrechen" (Fehlauslösung) = Rückgabe None -> es wird gar nichts gespeichert."""
    fenster = tk.Tk()
    fenster.title("Angaben zum Schuss")
    fenster.attributes("-topmost", True)  # vor dem Kamerabild erscheinen
    feld_nummer = tk.Entry(fenster, width=20)
    feld_klebepad = ttk.Combobox(fenster, values=KLEBEPAD_TYPEN, width=18)
    feld_v = tk.Entry(fenster, width=20)
    feld_winkel = tk.Entry(fenster, width=20)
    feld_status = ttk.Combobox(fenster, values=["FAIL", "DOUBT", "GOOD"], state="readonly", width=18)  # NEU: nur diese drei
    for zeile, (text, feld) in enumerate([("Pad-Nr.", feld_nummer), ("Klebepad", feld_klebepad), ("v [m/s]", feld_v), ("Aufprallwinkel [°]", feld_winkel), ("Status", feld_status)]):
        tk.Label(fenster, text=text).grid(row=zeile, column=0, sticky="w", padx=10, pady=4)
        feld.grid(row=zeile, column=1, padx=10, pady=4)
    angaben = {"pad_nr": "", "klebepad": "", "v_m_s": "", "aufprallwinkel": "", "status": ""}

    def uebernehmen(event=None):
        angaben["pad_nr"] = feld_nummer.get().strip()
        angaben["klebepad"] = feld_klebepad.get().strip()
        angaben["v_m_s"] = feld_v.get().strip().replace(",", ".")  # 93,5 -> 93.5 wie die anderen Zahlen
        angaben["aufprallwinkel"] = feld_winkel.get().strip().replace(",", ".")
        angaben["status"] = feld_status.get()
        fenster.destroy()

    def abbrechen():
        nonlocal angaben
        angaben = None
        fenster.destroy()

    tk.Button(fenster, text="OK", width=12, command=uebernehmen).grid(row=5, column=0, pady=8)
    tk.Button(fenster, text="Abbrechen (nichts speichern)", command=abbrechen).grid(row=5, column=1, pady=8)
    fenster.bind("<Return>", uebernehmen)
    fenster.bind("<Escape>", lambda event: fenster.destroy())
    fenster.after(150, feld_nummer.focus_force)  # Cursor gleich ins erste Feld
    fenster.mainloop()
    return angaben

# --- NEU: MESSFENSTER ---

def aktives_messfenster(breite, hoehe):
    """Messfenster als (x_links, y_oben, x_rechts, y_unten), auf das Bild begrenzt. Ohne Fenster: ganzes Bild."""
    if messfenster is None:
        return 0, 0, breite, hoehe
    x_links, y_oben = max(0, messfenster[0]), max(0, messfenster[1])
    x_rechts, y_unten = min(breite, messfenster[2]), min(hoehe, messfenster[3])
    if x_rechts - x_links < MESSFENSTER_MIN_PX or y_unten - y_oben < MESSFENSTER_MIN_PX:
        return 0, 0, breite, hoehe  # Fenster liegt (fast) ausserhalb des Bildes -> ganzes Bild
    return x_links, y_oben, x_rechts, y_unten

def skaliere_messfenster(schritt_px, breite, hoehe):
    """Verkleinert (schritt_px < 0) oder vergrößert (> 0) das Messfenster je Seite um schritt_px; die Mitte bleibt.
    Ohne Fenster wird vom ganzen Bild ausgegangen, also schrumpft es dann auf das Fadenkreuz zu."""
    global messfenster
    x_links, y_oben, x_rechts, y_unten = aktives_messfenster(breite, hoehe)
    if min(x_rechts - x_links, y_unten - y_oben) + 2 * schritt_px < MESSFENSTER_MIN_PX:
        return
    messfenster = (x_links - schritt_px, y_oben - schritt_px, x_rechts + schritt_px, y_unten + schritt_px)

def maus_messfenster(event, maus_x, maus_y, flags, param):
    """Maus im Fenster 'Mess-System': links ziehen = neues Messfenster, rechts klicken = ganzes Bild."""
    global messfenster
    punkt = (int(maus_x / DISPLAY_SCALE), int(maus_y / DISPLAY_SCALE))  # Anzeige-Pixel -> Bild-Pixel
    if event == cv2.EVENT_LBUTTONDOWN:
        maus_zug["start"] = maus_zug["aktuell"] = punkt
    elif event == cv2.EVENT_MOUSEMOVE and maus_zug["start"] is not None:
        maus_zug["aktuell"] = punkt
    elif event == cv2.EVENT_LBUTTONUP and maus_zug["start"] is not None:
        (start_x, start_y), (ende_x, ende_y) = maus_zug["start"], punkt
        maus_zug["start"] = None
        # Ein versehentlicher Klick (kein echtes Ziehen) ändert nichts
        if abs(ende_x - start_x) >= MESSFENSTER_MIN_PX and abs(ende_y - start_y) >= MESSFENSTER_MIN_PX:
            messfenster = (min(start_x, ende_x), min(start_y, ende_y), max(start_x, ende_x), max(start_y, ende_y))
    elif event == cv2.EVENT_RBUTTONDOWN:
        messfenster = None

def finde_objekte_im_fenster(maske, fenster):
    """Sucht Objekte im Messfenster der Binärmaske. Fragmente, die nach Aufblähen um GRUPPEN_ABSTAND_PX
    zusammenhängen, bilden EIN Objekt (z.B. ein vom Glanzpunkt zerteilter Tropfenrand).
    Rückgabe: Liste von (konvexe Hülle in Vollbild-Koordinaten, beruehrt_fensterrand)."""
    x_links, y_oben, x_rechts, y_unten = fenster
    ausschnitt = maske[y_oben:y_unten, x_links:x_rechts]
    # offset: Konturen kommen direkt in Vollbild-Koordinaten zurück -> Zeichnen und Speichern bleiben wie bisher
    konturen, _ = cv2.findContours(ausschnitt, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(x_links, y_oben))
    fragmente = [kontur for kontur in konturen if cv2.contourArea(kontur) > 30]  # Staub/Rauschen raus
    if not fragmente:
        return []

    # Gruppieren: nur die echten Fragmente aufblähen, zusammenhängende Gebiete nummerieren,
    # dann jedes Fragment der Nummer zuordnen, auf der es liegt
    gruppen_maske = np.zeros_like(ausschnitt)
    cv2.drawContours(gruppen_maske, fragmente, -1, 255, -1, offset=(-x_links, -y_oben))
    pinsel = cv2.getStructuringElement(cv2.MORPH_RECT, (GRUPPEN_ABSTAND_PX + 1, GRUPPEN_ABSTAND_PX + 1))
    _, gruppen_nummer = cv2.connectedComponents(cv2.dilate(gruppen_maske, pinsel))
    fragmente_je_objekt = {}
    for fragment in fragmente:
        punkt_x, punkt_y = fragment[0][0]
        fragmente_je_objekt.setdefault(gruppen_nummer[punkt_y - y_oben, punkt_x - x_links], []).append(fragment)

    objekte = []
    for teile in fragmente_je_objekt.values():
        punkte = np.vstack(teile)
        # Ein Objekt am Fensterrand ist abgeschnitten - seine wahre Größe ist unbekannt
        beruehrt_rand = (punkte[:, 0, 0].min() <= x_links or punkte[:, 0, 1].min() <= y_oben
                         or punkte[:, 0, 0].max() >= x_rechts - 1 or punkte[:, 0, 1].max() >= y_unten - 1)
        objekte.append((cv2.convexHull(punkte), beruehrt_rand))
    return objekte

def waehle_tropfen(objekte, fenster):
    """Wählt das zu messende Objekt: vollständig im Fenster, groß genug, und von diesen
    das mit dem Schwerpunkt am nächsten zur Fenstermitte. Rückgabe: dessen Hülle oder None."""
    mitte_x, mitte_y = (fenster[0] + fenster[2]) / 2, (fenster[1] + fenster[3]) / 2
    kandidaten = [huelle for huelle, beruehrt_rand in objekte
                  if not beruehrt_rand and cv2.contourArea(huelle) > MIN_AREA_PX and len(huelle) >= 5]
    if not kandidaten:
        return None

    def abstand_zur_mitte(huelle):
        momente = cv2.moments(huelle)  # Schwerpunkt = (m10/m00, m01/m00)
        return np.hypot(momente["m10"] / momente["m00"] - mitte_x, momente["m01"] / momente["m00"] - mitte_y)

    return min(kandidaten, key=abstand_zur_mitte)

def main():
    global pixel_to_mm, exposure_time, ziel_d_eq_mm, licht_modus, messfenster
    print("--- Schritt 2: main() wurde aufgerufen ---")
    verlauf_log = None  # NEU: Zustand des kontinuierlichen Loggings (None = aus)

    try:
        ids_peak.Library.Initialize()
        print("--- Schritt 3: IDS Library initialisiert ---")
        
        device_manager = ids_peak.DeviceManager.Instance()
        device_manager.Update()
        print("--- Schritt 4: Device Manager Update fertig ---")

        if device_manager.Devices().empty():
            print("--- FEHLER: Keine Kamera in der Liste gefunden! ---")
            return

        device = device_manager.Devices()[0].OpenDevice(ids_peak.DeviceAccessType_Control)
        nodemap = device.RemoteDevice().NodeMaps()[0]
        print(f"--- Schritt 5: Kamera {device.ModelName()} erfolgreich geoeffnet ---")

        # 1. ROI ZENTRIEREN
        try:
            nodemap.FindNode("OffsetX").SetValue(0)
            nodemap.FindNode("OffsetY").SetValue(0)
            max_w = nodemap.FindNode("Width").Maximum()
            max_h = nodemap.FindNode("Height").Maximum()
            off_x = (max_w - ROI_WIDTH) // 2
            off_y = (max_h - ROI_HEIGHT) // 2
            nodemap.FindNode("Width").SetValue(ROI_WIDTH)
            nodemap.FindNode("Height").SetValue(ROI_HEIGHT)
            nodemap.FindNode("OffsetX").SetValue(int(off_x / 2) * 2)
            nodemap.FindNode("OffsetY").SetValue(int(off_y / 2) * 2)
            print("--- ROI erfolgreich zentriert ---")
        except: print("--- Info: ROI konnte nicht vollstaendig gesetzt werden ---")

        # 2. AUTOMATIKEN AUS & BELICHTUNG SETZEN
        try:
            nodemap.FindNode("ExposureAuto").SetCurrentEntry("Off")
            nodemap.FindNode("GainAuto").SetCurrentEntry("Off")
        except: print("--- Info: Belichtungseinstellungen manuell nicht moeglich ---")
        exposure_time = setze_belichtung(nodemap, exposure_time)
        print(f"--- Belichtung: {exposure_time:.0f} us ---")

        # 3. DATENSTROM STARTEN
        datastream = device.DataStreams()[0].OpenDataStream()
        payload_size = nodemap.FindNode("PayloadSize").Value()
        for i in range(datastream.NumBuffersAnnouncedMinRequired()):
            datastream.QueueBuffer(datastream.AllocAndAnnounceBuffer(payload_size))
        
        datastream.StartAcquisition()
        nodemap.FindNode("AcquisitionStart").Execute()
        print("--- Schritt 6: Kamera-Stream laeuft. Warte auf Bilder... ---")

        # --- NEU: VORBEREITUNG FÜR DEN KONTRAST-FILTER ---
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)) # NEU: Ein viel größerer Pinsel! Teste Werte wie (15, 15), (21, 21) oder sogar (31, 31)
        MIN_CONTRAST_THRESHOLD = LICHT_MODI[licht_modus]["threshold"]  # Startwert aus dem Licht-Modus

        show_binary = False

        # --- ARDUINO VERBINDUNG ---
        try:
            arduino = serial.Serial(ARDUINO_PORT, BAUD_RATE, timeout=0.01)
            print(f"--- Arduino erfolgreich auf {ARDUINO_PORT} verbunden ---")
        except Exception as e:
            print(f"--- Info: Kein Arduino gefunden auf {ARDUINO_PORT}. Nur Tastatursteuerung aktiv. ---")
            arduino = None

        print("\n--- STEUERUNG ---")
        print("LEERTASTE : Terminal-Monitoring (2-Sek-Intervall) an/aus")
        print("'l' : Live-Plot der Tropfengroesse starten / stoppen OHNE Speichern")
        print("Arduino-Signal : Messen & Speichern + laufenden Verlauf stoppen UND speichern (CSV + Plot-Bild)")
        print("'s' : Manuell Messen & Speichern (Bild + CSV)")
        print("PFEIL AUF/AB : Kontrast-Threshold anpassen")
        print("'b' : Binaer-Modus an/aus (Diagnose)")
        print("'+' / '-' : Belichtung heller/dunkler")
        print("'m' : Licht-Modus HIGH LIGHT <-> LOW LIGHT umschalten (setzt Belichtung + Threshold)")
        print("'z' : Ziel-Tropfengroesse fuer den Live-Plot eingeben (Ziel-Linie + 30-s-Vorwarn-Linie)")
        print("MAUS im Bild : links ziehen = Messfenster setzen | rechts klicken = ganzes Bild")
        print("PFEIL LINKS/RECHTS : Messfenster verkleinern/vergroessern | 'r' : ganzes Bild")
        print("'c' : Kalibrieren | 'q' : Beenden\n")

        monitoring_aktiv = False  # Speichert, ob das Terminal-Printing an ist
        letzte_print_zeit = 0     # Speichert, wann das letzte Mal gedruckt wurde
        letztes_fenster = None    # NEU: um Änderungen am Messfenster einmal im Terminal auszugeben

        # NEU: Fenster vorab anlegen, damit die Maus darauf reagiert
        cv2.namedWindow('Mess-System')
        cv2.setMouseCallback('Mess-System', maus_messfenster)

        while True:
            # Bild holen
            buffer = datastream.WaitForFinishedBuffer(5000)
            raw_image = ids_peak_ipl.Image.CreateFromSizeAndBuffer(
                buffer.PixelFormat(), buffer.BasePtr(), buffer.Size(), buffer.Width(), buffer.Height()
            )
            converted = raw_image.ConvertTo(ids_peak_ipl.PixelFormatName_BGR8)
            img = converted.get_numpy_1D().reshape(buffer.Height(), buffer.Width(), 3).copy()
            datastream.QueueBuffer(buffer)

           # --- BILDVERARBEITUNG NEU (Fremdlicht-Robust + Fusion + Gummiband) ---
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            bild_hoehe, bild_breite = gray.shape

            # 1. Kontrast isolieren via Hintergrund-Modellierung (RECHEN-OPTIMIERT)
            # Kleiner Filter für den Tropfen bleibt auf voller Auflösung
            droplet_blurred = cv2.GaussianBlur(gray, (7, 7), 0) 
            
            if HINTERGRUND_SCHAETZEN:
                # TRICK: Bild für den Hintergrund um Faktor 4 verkleinern (960x800 -> 240x200)
                small_gray = cv2.resize(gray, (0, 0), fx=0.25, fy=0.25, interpolation=cv2.INTER_LINEAR)

                # Auf dem kleinen Bild reicht jetzt ein viel kleinerer Filter (401 / 4 = ca. 101)
                small_bg_blurred = cv2.GaussianBlur(small_gray, (101, 101), 0)

                # Das kleine, unscharfe Bild wieder blitzschnell auf Originalgröße (960x800) aufblasen
                background_blurred = cv2.resize(small_bg_blurred, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
            else:
                # NEU: Ein Wert fürs ganze Bild = typische Helligkeit (Median; jedes 4. Pixel reicht und ist schnell).
                # Der Tropfen bedeckt nur einen kleinen Teil des Bildes und verschiebt den Median daher kaum.
                hintergrund_wert = int(np.median(gray[::4, ::4]))
                background_blurred = np.full_like(droplet_blurred, hintergrund_wert)

            # Differenz: NUR was dunkler ist als der Hintergrund zählt (der Tropfen ist ein Schatten).
            # NEU statt absdiff: der Tropfen dunkelt die Hintergrund-Schätzung um sich herum ab; mit absdiff
            # zählte der helle Rand daneben dann auch als "Objekt" -> Ring weit um den Tropfen.
            diff = cv2.subtract(background_blurred, droplet_blurred)  # negativ wird 0

                    
            # 2. Binarisierung & morphologische Verschmelzung (Closing)
            ret, thresh = cv2.threshold(diff, MIN_CONTRAST_THRESHOLD, 255, cv2.THRESH_BINARY)
            thresh_closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
            
            # 3. Objekte NUR im Messfenster suchen (NEU). Der Hintergrund oben wird bewusst weiter auf dem
            #    GANZEN Bild geschätzt: in einem engen Fenster würde der Tropfen selbst den Hintergrund abdunkeln.
            fenster = aktives_messfenster(bild_breite, bild_hoehe)
            if fenster != letztes_fenster:
                print(f"\n--- Messfenster: {fenster if messfenster is not None else 'ganzes Bild'} ---")
                letztes_fenster = fenster
            objekte = finde_objekte_im_fenster(thresh_closed, fenster)

            # Live-Anzeigebild wählen (entweder die geschlossene Maske oder das Kamerabild)
            display_img = cv2.cvtColor(thresh_closed, cv2.COLOR_GRAY2BGR) if show_binary else img.copy()

            current_d1, current_d2 = 0, 0
            found_ellipse = None
            cnt = waehle_tropfen(objekte, fenster)  # Gummiband (Hülle) des gemessenen Tropfens oder None

            # Nicht gemessene Objekte zeigen: orange = vom Fensterrand abgeschnitten, grau = anderes Objekt
            for huelle, beruehrt_rand in objekte:
                if huelle is not cnt:
                    cv2.drawContours(display_img, [huelle], -1, (0, 165, 255) if beruehrt_rand else (150, 150, 150), 1)

            if cnt is not None:
                found_ellipse = cv2.fitEllipse(cnt)
                (center, axes, angle) = found_ellipse
                current_d1, current_d2 = axes
                cv2.ellipse(display_img, found_ellipse, (0, 255, 0), 1)   # grün: Ellipse
                cv2.drawContours(display_img, [cnt], -1, (0, 0, 255), 1)  # rot: gemessenes Gummiband

            # Messfenster (blau) und das gerade mit der Maus aufgezogene Fenster (cyan)
            if messfenster is not None:
                cv2.rectangle(display_img, fenster[:2], (fenster[2] - 1, fenster[3] - 1), (255, 120, 0), 1)
            if maus_zug["start"] is not None:
                cv2.rectangle(display_img, maus_zug["start"], maus_zug["aktuell"], (255, 255, 0), 1)

           # Fadenkreuz
            ch, cw = img.shape[:2]
            cv2.line(display_img, (cw//2, 0), (cw//2, ch), (100, 100, 100), 1)
            cv2.line(display_img, (0, ch//2), (cw, ch//2), (100, 100, 100), 1)

            # Live-Anzeige
            small_img = cv2.resize(display_img, (int(img.shape[1]*DISPLAY_SCALE), int(img.shape[0]*DISPLAY_SCALE)))
            mode_text = "BINAER" if show_binary else "NORMAL"
            
            # NEU: Threshold-Wert live im Bild anzeigen
            fenster_text = f"{fenster[2] - fenster[0]}x{fenster[3] - fenster[1]}" if messfenster is not None else "ganzes Bild"
            bg_text = "" if HINTERGRUND_SCHAETZEN else f" | BG: {hintergrund_wert}"
            cv2.putText(small_img, f"{licht_modus} | {mode_text} | Exp: {exposure_time:.0f}us | Thresh: {MIN_CONTRAST_THRESHOLD}{bg_text} | Fenster: {fenster_text}", (10, 25), 1, 1, (0, 255, 255), 1)
            cv2.imshow('Mess-System', small_img)

            # NEU: waitKeyEx fängt erweiterte Tasten (wie Pfeile) ab
            key_ex = cv2.waitKeyEx(1)
            key = key_ex & 0xFF

            # --- Arduino-Signal abfragen (Full Save) ---
            arduino_trigger = False
            if arduino is not None and arduino.in_waiting > 0:
                signal = arduino.readline().decode('utf-8').strip()
                if signal == "MESSUNG":
                    arduino_trigger = True

            # --- TASTEN-LOGIK ---
            if key == ord('q'): break
            elif key == ord('b'): show_binary = not show_binary
            
            # NEU: Schwellenwert anpassen (Pfeiltasten)
            # 2490368 ist Pfeil-Hoch unter Windows (82 unter Linux)
            elif key_ex in (2490368, 82): 
                MIN_CONTRAST_THRESHOLD += 1
            # 2621440 ist Pfeil-Runter unter Windows (84 unter Linux)
            elif key_ex in (2621440, 84): 
                MIN_CONTRAST_THRESHOLD = max(1, MIN_CONTRAST_THRESHOLD - 1)
            
            # Belichtung
            elif key == ord('+'):
                exposure_time = setze_belichtung(nodemap, exposure_time + 50)
            elif key == ord('-'):
                exposure_time = setze_belichtung(nodemap, exposure_time - 50)

            # NEU: Licht-Modus umschalten - setzt Belichtung UND Threshold auf die Werte aus LICHT_MODI
            elif key == ord('m'):
                licht_modus = "LOW LIGHT" if licht_modus == "HIGH LIGHT" else "HIGH LIGHT"
                exposure_time = setze_belichtung(nodemap, LICHT_MODI[licht_modus]["exposure_us"])
                MIN_CONTRAST_THRESHOLD = LICHT_MODI[licht_modus]["threshold"]
                print(f"\n--- Licht-Modus: {licht_modus} (Exp: {exposure_time:.0f} us, Thresh: {MIN_CONTRAST_THRESHOLD}) ---")

            # LEERTASTE: Schaltet das Terminal-Monitoring an oder aus
            elif key == ord(' '):
                monitoring_aktiv = not monitoring_aktiv
                status = "GESTARTET" if monitoring_aktiv else "GESTOPPT"
                print(f"\n--- Terminal-Monitoring {status} ---")

            # NEU: Messfenster per Tastatur - Pfeil links = kleiner, Pfeil rechts = größer, 'r' = ganzes Bild
            # 2424832 / 2555904 sind Pfeil links/rechts unter Windows (81 / 83 unter Linux)
            elif key_ex in (2424832, 81):
                skaliere_messfenster(-MESSFENSTER_SCHRITT_PX, bild_breite, bild_hoehe)
            elif key_ex in (2555904, 83):
                skaliere_messfenster(+MESSFENSTER_SCHRITT_PX, bild_breite, bild_hoehe)
            elif key == ord('r'):
                messfenster = None

            # 'l': Startet den Live-Plot (t = 0) bzw. stoppt ihn und VERWIRFT die Daten
            elif key == ord('l'):
                if verlauf_log is None:
                    verlauf_log = start_verlauf_log()
                else:
                    verlauf_log = None
                    print("\n--- Verlauf GESTOPPT - Daten verworfen (nicht gespeichert) ---")

           # --- MESSEN & SPEICHERN ---
            # NEU: Löst aus bei Arduino ODER wenn die Taste 's' gedrückt wurde
            manual_save = (key == ord('s'))
            
            if arduino_trigger or manual_save:
                # Gemeinsamer Zeitstempel für Bilder, CSV-Eintrag und Verlauf
                now = datetime.datetime.now()
                ts_display = now.strftime('%d.%m.%Y %H:%M:%S')
                ts_file = now.strftime('%Y%m%d_%H%M%S')
                ordner = tages_ordner(now)  # NEU: alles dieses Tages landet in einem Ordner
                abgebrochen = False  # NEU: True = im Fenster "Abbrechen" gedrückt (Fehlauslösung)

                if current_d1 > 0 and found_ellipse:
                    
                   # --- 1. BERECHNUNGEN (Optik vs. Rohdaten) ---
                    
                    # D-Max und D-Min (Länge und Breite)
                    # Hier nutzen wir weiterhin die Ellipsen-Achsen, da sie die beste Näherung 
                    # für die maximale vertikale/horizontale Ausdehnung des Objekts sind.
                    d1_mm = current_d1 * pixel_to_mm
                    d2_mm = current_d2 * pixel_to_mm
                    
                    # WAHRE FLÄCHE (aus den rohen Pixel-Grenzen!)
                    # 1 Pixel Fläche * (Umrechnungsfaktor ins Quadrat) = Fläche in mm^2
                    contour_area_px = cv2.contourArea(cnt)
                    area = contour_area_px * (pixel_to_mm ** 2)
                    
                    # WAHRE ZIRKULARITÄT (Rundheit)
                    perimeter_px = cv2.arcLength(cnt, True)
                    if perimeter_px > 0:
                        circularity = (4 * np.pi * contour_area_px) / (perimeter_px ** 2)
                    else:
                        circularity = 0.0

                    # WÄHRER ÄQUIVALENZDURCHMESSER (basierend auf der rohen Fläche)
                    d_eq_mm = 2 * np.sqrt(area / np.pi)

                   # Kopie für das Foto erstellen (abhängig vom aktuellen Modus)
                    if show_binary:
                        # ANPASSUNG: Wir nehmen hier thresh_closed (das fusionierte Bild!)
                        save_img = cv2.cvtColor(thresh_closed, cv2.COLOR_GRAY2BGR)
                    else:
                        save_img = img.copy()
                    
                    # Kontur einzeichnen: Wir behalten die GLATTE Ellipse für die Optik
                    cv2.ellipse(save_img, found_ellipse, (0, 255, 0), 1)
                    # NEU: Messfenster mit ins Auswertungsbild, damit nachvollziehbar ist, wo gemessen wurde
                    if messfenster is not None:
                        cv2.rectangle(save_img, fenster[:2], (fenster[2] - 1, fenster[3] - 1), (255, 120, 0), 1)

                    # --- 2. INFOBLOCK EINBRENNEN ---
                    # Die Box wird etwas höher gemacht (Höhe 150), damit alles reinpasst
                    cv2.rectangle(save_img, (10, 10), (260, 150), (0, 0, 0), -1)
                    
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    color = (255, 255, 255) # Weißer Text
                    
                    # Standard-Werte
                    cv2.putText(save_img, f"Zeit: {ts_display}", (15, 30), font, 0.5, color, 1)
                    cv2.putText(save_img, f"Flaeche: {area:.4f} mm2", (15, 50), font, 0.5, (0, 255, 0), 1)
                    cv2.putText(save_img, f"D-Max: {max(d1_mm, d2_mm):.3f} mm", (15, 70), font, 0.5, color, 1)
                    cv2.putText(save_img, f"D-Min: {min(d1_mm, d2_mm):.3f} mm", (15, 90), font, 0.5, color, 1)
                    
                    # Neue Werte (in Gelb hervorgehoben)
                    cv2.putText(save_img, f"D-Eq (Mittel): {d_eq_mm:.3f} mm", (15, 115), font, 0.5, (0, 255, 255), 1)
                    cv2.putText(save_img, f"Rundheit: {circularity:.3f} (1=Kreis)", (15, 135), font, 0.5, (0, 255, 255), 1)

                    # --- NEU: Fenster nach dem Schuss (Pad-Nr., Klebepad, Geschwindigkeit, Aufprallwinkel) ---
                    # Kommt VOR dem Speichern, damit "Abbrechen" bei einer Fehlauslösung keine Dateien hinterlässt
                    angaben = frage_schuss_angaben()
                    if angaben is None:
                        abgebrochen = True
                        print("ABGEBROCHEN (Fehlausloesung): nichts gespeichert.")
                    else:
                        # --- 3. Dateien schreiben (RAW und Overlay) ---
                        # Namen für beide Dateien generieren
                        filename_overlay = f"tropfen_{ts_file}_auswertung.png"
                        filename_raw = f"tropfen_{ts_file}_RAW.png"
                    
                        full_overlay_path = os.path.join(ordner, filename_overlay)
                        full_raw_path = os.path.join(ordner, filename_raw)
                    
                        # 1. Das Bild mit den eingebrannten Linien und Texten speichern
                        cv2.imwrite(full_overlay_path, save_img) 
                    
                        # 2. NEU: Das völlig unberührte Originalbild speichern!
                        cv2.imwrite(full_raw_path, img)                   
                    
                        # --- Daten in CSV schreiben ---
                        full_csv_path = os.path.join(ordner, f"Tropfenmessungen_{now.strftime('%Y-%m-%d')}.csv")

                        file_exists = os.path.isfile(full_csv_path)

                        # Zeitstempel aufteilen in Datum und Uhrzeit
                        datum = now.strftime('%d.%m.%Y')
                        uhrzeit = now.strftime('%H:%M:%S')

                        with open(full_csv_path, mode='a', newline='') as f:
                            writer = csv.writer(f, delimiter=';')
                            if not file_exists:
                                writer.writerow(CSV_KOPF)

                            writer.writerow([
                                datum,
                                uhrzeit,
                                angaben["pad_nr"],
                                angaben["klebepad"],
                                angaben["v_m_s"],
                                angaben["aufprallwinkel"],
                                filename_raw, # Wir referenzieren das RAW-Bild in der Tabelle
                                f"{area:.4f}",
                                f"{max(d1_mm, d2_mm):.3f}",
                                f"{min(d1_mm, d2_mm):.3f}",
                                f"{d_eq_mm:.3f}",
                                f"{circularity:.3f}",
                                angaben["status"]  # NEU: als letzte Spalte, damit ältere Tages-CSVs dazupassen
                            ])

                        print(f"GESPEICHERT: D-Eq {d_eq_mm:.3f} mm | Pad {angaben['pad_nr']} {angaben['klebepad']} | v {angaben['v_m_s']} m/s | ∠ {angaben['aufprallwinkel']}° | {angaben['status']}")
                else: 
                    print("Kein Objekt erkannt - Speichern abgebrochen.")

                # NEU: Das Arduino-Signal stoppt und speichert auch den laufenden Verlauf (auch ohne erkannten
                # Tropfen). Nach "Abbrechen" läuft der Verlauf einfach weiter.
                if arduino_trigger and verlauf_log is not None and not abgebrochen:
                    speichere_verlauf(verlauf_log, ts_file, ordner)
                    verlauf_log = None
            

            elif key == ord('c'): # Kalibrieren
                if current_d1 > 0:
                    avg_px = (current_d1 + current_d2) / 2
                    val = input("Wahrer Durchmesser/Breite der Referenz (mm): ")
                    try:
                        pixel_to_mm = float(val) / avg_px
                        print(f"KALIBRIERT: {pixel_to_mm:.8f} mm/px")
                    except: print("Ungueltige Eingabe.")

            elif key == ord('z'): # NEU: Ziel-Tropfengröße für den Live-Plot eingeben
                val = input("Ziel-Tropfengroesse D-Eq in mm (leer = Ziel-Linien entfernen): ").strip()
                try:
                    ziel_d_eq_mm = float(val.replace(',', '.')) if val else None
                    if ziel_d_eq_mm is None: print("Ziel-Linien entfernt.")
                    else: print(f"ZIEL GESETZT: D-Eq = {ziel_d_eq_mm:.3f} mm")
                except ValueError: print("Ungueltige Eingabe.")

            if monitoring_aktiv:
                aktuell = time.time()
                # Prüfen, ob seit dem letzten Print mehr als 2 Sekunden vergangen sind
                if aktuell - letzte_print_zeit > 2.0:
                    if current_d1 > 0:
                        # Schnelle Berechnung nur für den Terminal-Output
                        c_area_px = cv2.contourArea(cnt)
                        area_mm2 = c_area_px * (pixel_to_mm ** 2)
                        d_eq_terminal = 2 * np.sqrt(area_mm2 / np.pi)
                        print(f"[Monitoring] D-Eq: {d_eq_terminal:.3f} mm")
                    else:
                        print("[Monitoring] Suche Tropfen...")
                    
                    letzte_print_zeit = aktuell # Zeitstempel aktualisieren

            # NEU: Kontinuierliches Logging + Live-Plot der Tropfengröße
            if verlauf_log is not None:
                log_und_plot_tropfengroesse(verlauf_log, cnt, current_d1, current_d2)

    except Exception as e:
        print(f"\nFEHLER aufgetreten: {e}")
    finally:
        print("\n--- Cleanup: System wird geschlossen ---")
        if verlauf_log is not None and verlauf_log["zeilen"]:
            print("--- Hinweis: Laufender Verlauf wurde NICHT gespeichert (kein Arduino-Signal) ---")
        ids_peak.Library.Close()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
