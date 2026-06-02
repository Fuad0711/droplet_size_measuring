import cv2
import numpy as np
import os
import csv

# --- CONFIGURATION ---
# Dein aktueller Faktor (wird bei Kalibrierung neu berechnet)
pixel_to_mm = 0.00707176 
OUTPUT_DIR = r"G:\Geteilte Ablagen\DE10 TRA Promotion Hd Reinigungswirkung OPN OWN\Masterarbeit_Kamberovic\Tropfen_Messdaten"
CSV_FILENAME = "Tropfenmessungen_Versuche.csv"

# Welches Bild willst du laden? (Egal ob Tropfen oder Referenzobjekt)
IMAGE_TO_LOAD = "tropfen_20260602_154720_RAW.png" 

# GLOBALE VARIABLEN
punkte = []

def mouse_callback(event, x, y, flags, param):
    global punkte
    if event == cv2.EVENT_LBUTTONDOWN:
        if len(punkte) < 3:
            punkte.append((x, y))
            print(f"Punkt {len(punkte)} gesetzt bei: ({x}, {y})")

def fit_circle_3_points(p1, p2, p3):
    temp = p2[0] * p2[0] + p2[1] * p2[1]
    bc = (p1[0] * p1[0] + p1[1] * p1[1] - temp) / 2
    cd = (temp - p3[0] * p3[0] - p3[1] * p3[1]) / 2
    det = (p1[0] - p2[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p2[1])
    if abs(det) < 1e-6: return None
    cx = (bc * (p2[1] - p3[1]) - cd * (p1[1] - p2[1])) / det
    cy = ((p1[0] - p2[0]) * cd - (p2[0] - p3[0]) * bc) / det
    radius = np.sqrt((cx - p1[0])**2 + (cy - p1[1])**2)
    return (int(cx), int(cy)), radius

def main():
    global punkte, pixel_to_mm
    full_path = os.path.join(OUTPUT_DIR, IMAGE_TO_LOAD)
    img = cv2.imread(full_path)
    
    if img is None:
        print(f"Fehler: Bild {IMAGE_TO_LOAD} nicht gefunden!")
        return
        
    cv2.namedWindow("Manuelle Analyse")
    cv2.setMouseCallback("Manuelle Analyse", mouse_callback)
    
    print("\n--- MODUS-AUSWAHL ---")
    print("Setze zuerst 3 Punkte auf den Rand des Objekts.")
    print("Danach hast du folgende Optionen:")
    print("Taste [ENTER] : Tropfen ausmessen & Wert in CSV eintragen")
    print("Taste [k]     : KALIBRIER-MODUS (Berechnet neuen mm/px Faktor)")
    print("Taste [r]     : Punkte zuruecksetzen | [q] : Beenden\n")
    
    while True:
        display_img = img.copy()
        
        for p in punkte:
            cv2.circle(display_img, p, 3, (0, 0, 255), -1)
            
        if len(punkte) == 3:
            res = fit_circle_3_points(punkte[0], punkte[1], punkte[2])
            if res:
                center, radius = res
                cv2.circle(display_img, center, int(radius), (0, 255, 0), 1)
                
                # Durchmesser in Pixeln
                diameter_px = radius * 2
                # Temporäre Anzeige mit aktuellem Faktor
                d_mm = diameter_px * pixel_to_mm
                
                cv2.putText(display_img, f"Px-Durchmesser: {diameter_px:.2f} px", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                cv2.putText(display_img, f"Vorschau-Groesse: {d_mm:.3f} mm", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        
        cv2.imshow("Manuelle Analyse", display_img)
        key = cv2.waitKey(1) & 0xFF
        
        if key == ord('q'): break
        elif key == ord('r'):
            punkte = []
            print("Punkte zurueckgesetzt.")
            
        # --- OPTION 1: KALIBRIEREN (Taste 'k') ---
        elif key == ord('k'):
            if len(punkte) == 3 and res:
                center, radius = res
                diameter_px = radius * 2
                
                print(f"\n--- KALIBRIERUNG ---")
                print(f"Gemessener Durchmesser im Bild: {diameter_px:.2f} Pixel")
                
                # User nach der echten physikalischen Größe fragen
                wahrer_wert_input = input("Gib die ECHTE Groesse des Objekts in mm ein (z.B. 4.0): ")
                try:
                    wahrer_wert_mm = float(wahrer_wert_input)
                    # Der magische Schritt: Neuer Faktor berechnen
                    neuer_faktor = wahrer_wert_mm / diameter_px
                    
                    print("\n==============================================")
                    print(f"NEUER KALIBRIERFAKTOR BERECHNET:")
                    print(f"pixel_to_mm = {neuer_faktor:.8f}")
                    print("==============================================")
                    print("Kopiere diesen Wert oben in die KONFIGURATION")
                    print("deines Hauptprogramms!\n")
                    break
                except ValueError:
                    print("Ungueltige Zahl eingegeben. Kalibrierung abgebrochen.")
            else:
                print("Bitte erst 3 Punkte auf der Referenz setzen!")
                
        # --- OPTION 2: IN CSV SPEICHERN (Taste ENTER) ---
        elif key == 13:
            if len(punkte) == 3 and res:
                center, radius = res
                d_manuell_mm = (radius * 2) * pixel_to_mm
                # ... (Hier folgt exakt deine bestehende Logik zum Schreiben in die CSV) ...
                print(f"Wert {d_manuell_mm:.3f} mm in CSV eingetragen.")
                break

    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()