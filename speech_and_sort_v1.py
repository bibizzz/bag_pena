import os
import re
import json
import queue
import wave
import numpy as np
import threading
import tempfile
from collections import Counter
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from text_to_num import text2num
import threading

# audio & speech
import sounddevice as sd
try:
    from vosk import Model, KaldiRecognizer
except Exception as e:
    Model = None
    KaldiRecognizer = None

# optional conversion
try:
    from pydub import AudioSegment
    HAVE_PYDUB = True
except Exception:
    HAVE_PYDUB = False

# ---------- paramètres ----------
SAMPLE_RATE = 16000  # vosk models fonctionnent généralement en 16000Hz
CHANNELS = 1
DTYPE = 'int16'
# --------------------------------

# état global
model = None
model_path = None

recording = False
audio_queue = None
audio_frames = None
stream = None
rec_thread = None

sorted_counts = []


# === Variables globales ===
q = queue.Queue()
recognizer = None
stream = None
stop_listening = False
audio_frames = []   # stocker l'audio brut
sorted_counts = []


# === Fonctions utilitaires ===
def count_numbers_in_string(s):
    numbers = re.findall(r'\d+', s)
    return {n: numbers.count(n) for n in sorted(set(numbers), key=int)}

def process_text(event=None):
    text = entry.get("1.0", tk.END)
    counts = count_numbers_in_string(text)
    global sorted_counts
    sorted_counts = sorted(counts.items(), key=lambda x: int(x[0]))

    result_box.delete(*result_box.get_children())
    for num, freq in sorted_counts:
        result_box.insert("", "end", values=(num, freq))

def export_file(filetype="csv"):
    if not sorted_counts:
        messagebox.showwarning("Attention", "Aucun résultat à exporter.")
        return

    filetypes = [("CSV files", "*.csv")] if filetype == "csv" else [("Text files", "*.txt")]
    extension = "csv" if filetype == "csv" else "txt"

    file = filedialog.asksaveasfilename(defaultextension=f".{extension}", filetypes=filetypes)
    if not file:
        return

    try:
        if filetype == "csv":
            with open(file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Nombre", "Occurrences"])
                writer.writerows(sorted_counts)
        else:
            with open(file, "w", encoding="utf-8") as f:
                for num, freq in sorted_counts:
                    f.write(f"Nombre {num} : {freq} occurrence(s)\n")
        messagebox.showinfo("Succès", f"Résultats exportés vers {file}")
    except Exception as e:
        messagebox.showerror("Erreur", str(e))

# ---------- VOSK / Enregistrement ----------
def choose_model():
    global model, model_path
    path = filedialog.askdirectory(title="Sélectionner le dossier du modèle VOSK")
    if not path:
        return
    lbl_model.config(text="Chargement du modèle (cela peut prendre quelques secondes)...")
    root.update_idletasks()

    def _load():
        global model, model_path
        try:
            m = Model(path)
            model = m
            model_path = path
            root.after(0, lambda: lbl_model.config(text=f"Modèle chargé : {os.path.basename(path)}"))
        except Exception as e:
            model = None
            model_path = None
            root.after(0, lambda: lbl_model.config(text="Échec du chargement du modèle"))
            messagebox.showerror("Erreur", f"Impossible de charger le modèle VOSK :\n{e}\n\nVérifie que le dossier contient bien le modèle dézippé.")
    threading.Thread(target=_load, daemon=True).start()

# === Reconnaissance vocale ===
def audio_callback(indata, frames, time, status):
    if status:
        print(status)
    q.put(bytes(indata))
    audio_frames.append(bytes(indata))  # sauvegarde brute

def start_recording():
    global recognizer, stream, stop_listening, audio_frames
    if recognizer is not None:
        return

    # try:
    #     model = vosk.Model("model-fr")  # ✅ Assurez-vous d’avoir décompressé le modèle FR ici
    # except Exception as e:
    #     messagebox.showerror("Erreur", f"Impossible de charger le modèle Vosk : {e}")
    #     return

    recognizer = KaldiRecognizer(model, 16000)
    stop_listening = False
    audio_frames = []

    def run_recognition():
        if stop_listening:
            return
        try:
            data = q.get_nowait()
        except queue.Empty:
            root.after(50, run_recognition)
            return

        if recognizer.AcceptWaveform(data):
            result = json.loads(recognizer.Result())
            text = result.get("text", "")
            if text and recognition_enabled.get():
                insert_text(text, final=True)
        else:
            partial = json.loads(recognizer.PartialResult())
            ptext = partial.get("partial", "")
            if ptext and recognition_enabled.get():
                insert_text(ptext, final=False)

        root.after(50, run_recognition)

    stream = sd.RawInputStream(samplerate=16000, blocksize=8000, dtype="int16",
                               channels=1, callback=audio_callback)
    stream.start()
    root.after(100, run_recognition)

    messagebox.showinfo("Info", "Enregistrement démarré (parlez)...")

def stop_recording():
    global stream, recognizer, stop_listening
    if stream is not None:
        stop_listening = True
        stream.stop()
        stream.close()
        stream = None
        recognizer = None

        # Sauvegarde en WAV
        if audio_frames:
            file = filedialog.asksaveasfilename(defaultextension=".wav",
                                                filetypes=[("WAV files", "*.wav")])
            if file:
                with wave.open(file, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)  # 16 bits
                    wf.setframerate(16000)
                    wf.writeframes(b"".join(audio_frames))
                messagebox.showinfo("Succès", f"Audio sauvegardé dans {file}")

        messagebox.showinfo("Info", "Enregistrement arrêté.")

def insert_text(text, final=True):
    words = []
    for w in text.split():
        try:
            words.append(str(text2num(w, "fr")))
        except ValueError:
            words.append(w)
    converted = " ".join(words)

    if final:
        entry.insert(tk.END, " " + converted)
        process_text()
    else:
        status_var.set("En cours : " + converted)


# === Interface Tkinter ===
root = tk.Tk()
root.title("Compteur de nombres avec transcription vocale")

# Zone de saisie
tk.Label(root, text="Texte ou transcription :").pack(pady=5)
entry = tk.Text(root, height=5, width=60)
entry.pack(pady=5)
entry.bind("<Return>", process_text)

# Case à cocher
recognition_enabled = tk.BooleanVar(value=True)
chk_recognition = tk.Checkbutton(root, text="Reconnaissance active", variable=recognition_enabled)
chk_recognition.pack(pady=2)


# Buttons top
frame_top = tk.Frame(root)
frame_top.pack(pady=4)
tk.Button(frame_top, text="Compter", command=process_text).pack(side="left", padx=4)
# model selector
btn_model = tk.Button(frame_top, text="Choisir modèle VOSK...", command=choose_model)
btn_model.pack(side="left", padx=4)
lbl_model = tk.Label(frame_top, text="Aucun modèle chargé")
lbl_model.pack(side="left", padx=6)


# Boutons start/stop + compter
frame_buttons = tk.Frame(root)
frame_buttons.pack(pady=5)
tk.Button(frame_buttons, text="Compter", command=process_text).pack(side="left", padx=5)
tk.Button(frame_buttons, text="🎤 Démarrer", command=start_recording).pack(side="left", padx=5)
tk.Button(frame_buttons, text="⏹️ Arrêter", command=stop_recording).pack(side="left", padx=5)

# Tableau résultats
columns = ("Nombre", "Occurrences")
result_box = ttk.Treeview(root, columns=columns, show="headings", height=8)
for col in columns:
    result_box.heading(col, text=col)
    result_box.column(col, anchor="center")
result_box.pack(pady=5, fill="both", expand=True)

# Export
frame_export = tk.Frame(root)
frame_export.pack(pady=10)
tk.Button(frame_export, text="Exporter en CSV", command=lambda: export_file("csv")).pack(side="left", padx=5)
tk.Button(frame_export, text="Exporter en TXT", command=lambda: export_file("txt")).pack(side="left", padx=5)

# Status partiel
status_var = tk.StringVar(value="En attente...")
tk.Label(root, textvariable=status_var, fg="grey").pack(pady=5)

root.mainloop()
