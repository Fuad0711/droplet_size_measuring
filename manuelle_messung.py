import cv2
import numpy as np
import os
import csv

# --- CONFIGURATION ---
pixel_to_mm = 0.00695269 
OUTPUT_DIR = r"G:\Geteilte Ablagen\DE10 TRA Promotion Hd Reinigungswirkung OPN OWN\Masterarbeit_Kamberovic\Tropfen_Messdaten"
CSV_FILENAME = "Tropfenmessungen_Versuche.csv"

# Welches RAW-Bild willst du nachmessen?
IMAGE_TO_MEASURE = "tropfen_20260618_152336_RAW.png" 

punkte = []

def mouse_callback(event, x, y, flags, param):
    global punkte
    if event == cv2.EVENT_LBUTTONDOWN:
        if len(punkte) < 5: # Jetzt bis zu 5 Punkte!
            punkte.append((x, y))
            print(f"Punkt {len(punkte)} gesetzt bei: ({x}, {y})")

def main():
    global punkte
    full_path = os.path.join(OUTPUT_DIR, IMAGE_TO_MEASURE)
    img = cv2.imread(full_path)
    
    if img is None:
        print(f"Fehler: Bild {IMAGE_TO_MEASURE} nicht gefunden!")
        return
        
    cv2.namedWindow("Manuelle Ellipsen-Messung")
    cv2.setMouseCallback("Manuelle Ellipsen-Messung", mouse_callback)
    
    print("\n--- ANLEITUNG (ELLIPSEN-FIT) ---")
    print("1. Klicke nacheinander 5 Punkte auf den deformierten Tropfenrand.")
    print("2. Druecke 'ENTER' um die Ellipse zu berechnen und in die CSV zu schreiben.")
    print("3. Druecke 'r' zum Zurücksetzen | 'q' zum Beenden.\n")
    
    while True:
        display_img = img.copy()
        
        # Punkte zeichnen
        for p in punkte:
            cv2.circle(display_img, p, 3, (0, 0, 255), -1)
            
        # Wenn alle 5 Punkte gesetzt sind, Ellipse berechnen und vorschauen
        if len(punkte) == 5:
            # OpenCV erwartet die Punkte als NumPy-Array
            pts_array = np.array(punkte, dtype=np.int32)
            
            # fitEllipse berechnet Mittelpunkt, (Achse_1, Achse_2) und den Winkel
            ellipse = cv2.fitEllipse(pts_array)
            (center, axes, angle) = ellipse
            
            # OpenCV gibt hier direkt die vollen Achsenlängen (Durchmesser) in Pixeln aus
            d1_px, d2_px = axes
            
            # Umrechnung in mm
            d1_mm = d1_px * pixel_to_mm
            d2_mm = d2_px * pixel_to_mm
            
            d_max_manuell = max(d1_mm, d2_mm)
            d_min_manuell = min(d1_mm, d2_mm)
            # Geometrischer Äquivalenzdurchmesser für Ellipsen
            d_eq_manuell = np.sqrt(d_max_manuell * d_min_manuell)
            
            # Ellipse in Grün einzeichnen
            cv2.ellipse(display_img, ellipse, (0, 255, 0), 1)
            
            # Werte im Bild einblenden
            cv2.putText(display_img, f"D-Max: {d_max_manuell:.3f} mm", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
            cv2.putText(display_img, f"D-Min: {min(d1_mm, d2_mm):.3f} mm", (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
            cv2.putText(display_img, f"D-Eq: {d_eq_manuell:.3f} mm", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        
        cv2.imshow("Manuelle Ellipsen-Messung", display_img)
        key = cv2.waitKey(1) & 0xFF
        
        if key == ord('q'): break
        elif key == ord('r'):
            punkte = []
            print("Punkte zurueckgesetzt.")
            
        elif key == 13: # ENTER
            if len(punkte) == 5:
                full_csv_path = os.path.join(OUTPUT_DIR, CSV_FILENAME)
                rows = []
                
                if os.path.exists(full_csv_path):
                    with open(full_csv_path, mode='r', newline='') as f:
                        reader = csv.reader(f, delimiter=';')
                        header = next(reader)
                        
                        # Neue Spalten definieren, falls sie in der Excel noch fehlen
                        neue_spalten = ["D_Max_manuell_mm", "D_Min_manuell_mm", "D_Eq_manuell_mm"]
                        for spalte in neue_spalten:
                            if spalte not in header:
                                header.append(spalte)
                        rows.append(header)
                        
                        for row in reader:
                            if row[1] == IMAGE_TO_MEASURE:
                                # Zeile bis zur Header-Länge mit leeren Feldern auffüllen, falls nötig
                                while len(row) < len(header) - 3:
                                    row.append("")
                                    
                                # Die manuellen Werte präzise am Ende eintragen
                                row_dict = dict(zip(header[:len(row)], row))
                                row_dict["D_Max_manuell_mm"] = f"{d_max_manuell:.3f}"
                                row_dict["D_Min_manuell_mm"] = f"{d_min_manuell:.3f}"
                                row_dict["D_Eq_manuell_mm"] = f"{d_eq_manuell:.3f}"
                                
                                # Zeile aus dem Dictionary neu aufbauen
                                row = [row_dict.get(h, "") for h in header]
                                
                            rows.append(row)
                    
                    with open(full_csv_path, mode='w', newline='') as f:
                        writer = csv.writer(f, delimiter=';')
                        writer.writerows(rows)
                    
                    print(f"\n========================================================")
                    print(f"ERFOLG für {IMAGE_TO_MEASURE}:")
                    print(f"D-Max: {d_max_manuell:.3f} mm | D-Min: {d_min_manuell:.3f} mm | D-Eq: {d_eq_manuell:.3f} mm")
                    print(f"Ergebnisse erfolgreich in die CSV eingetragen!")
                    print(f"========================================================\n")
                    break
            else:
                print("Bitte setze exakt 5 Punkte auf den Rand!")

    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()