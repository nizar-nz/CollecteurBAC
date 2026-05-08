"""
╔══════════════════════════════════════════════════════════════════╗
║   BAC_COLLECTOR.py — Collecteur d'Épreuves Pratiques BAC         ║
║   Ministère de l'Éducation — Tunisie                             ║
╠══════════════════════════════════════════════════════════════════╣
║  INSTALLATION  : pip install PyQt5 pyzipper                      ║
║  COMPILATION   : pyinstaller --onefile --windowed                ║
║                   --name "CollecteurBAC" BAC_COLLECTOR.py        ║
║  DÉPLOIEMENT   : Placer CollecteurBAC.exe + bac_config.cfg       ║
║                   à la RACINE de la clé USB                      ║
╚══════════════════════════════════════════════════════════════════╝
"""

# ══════════════════════════════════════════════════════════════════
# IMPORTS
# ══════════════════════════════════════════════════════════════════
import os
import sys
import shutil
import hashlib
import subprocess
import configparser
import tempfile
import ctypes
import string
from datetime import datetime, date, time as dtime
from pathlib import Path

import pyzipper
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QListWidget, QTextEdit,
    QGroupBox, QMessageBox, QSplitter, QListWidgetItem, QFrame,
    QDialog, QDialogButtonBox, QProgressBar, QStatusBar
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QSize
from PyQt5.QtGui import QFont, QColor, QPalette, QIcon


# ══════════════════════════════════════════════════════════════════
# RÉSOLUTION DU CHEMIN DE BASE (.exe ou .py)
# ══════════════════════════════════════════════════════════════════
def base_path() -> Path:
    """Retourne le répertoire contenant l'exécutable ou le script."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).parent


CONFIG_FILE = base_path() / "bac_config.cfg"


# ══════════════════════════════════════════════════════════════════
# CHARGEMENT DE LA CONFIGURATION
# ══════════════════════════════════════════════════════════════════
def load_config():
    """
    Charge bac_config.cfg et retourne :
      - sessions     : liste de dicts {date, heure_debut, heure_fin, section}
      - zip_password : str
      - extensions   : dict {section_name: ['.ext', ...]}
    """
    cfg = configparser.ConfigParser(comment_prefixes=(';', '#'), inline_comment_prefixes=(';',))
    cfg.read(str(CONFIG_FILE), encoding='utf-8')

    # ── Calendrier ──────────────────────────────────────────────
    sessions = []
    if cfg.has_section('CALENDRIER'):
        for key, val in cfg.items('CALENDRIER'):
            if key.startswith('session_'):
                parts = [p.strip() for p in val.split('|')]
                if len(parts) == 4:
                    sessions.append({
                        'date':        parts[0],
                        'heure_debut': parts[1],
                        'heure_fin':   parts[2],
                        'section':     parts[3],
                    })

    # ── Sécurité ────────────────────────────────────────────────
    zip_password = cfg.get('SECURITE', 'zip_password', fallback='BacTunisie2025!')

    # ── Extensions ──────────────────────────────────────────────
    extensions = {}
    if cfg.has_section('EXTENSIONS'):
        for sec_name, exts_str in cfg.items('EXTENSIONS'):
            ext_list = [
                e.strip() if e.strip().startswith('.') else f'.{e.strip()}'
                for e in exts_str.replace(',', ' ').split()
                if e.strip()
            ]
            extensions[sec_name.strip().title()] = ext_list

    return sessions, zip_password, extensions


# ══════════════════════════════════════════════════════════════════
# DÉTECTION SESSION EN COURS
# ══════════════════════════════════════════════════════════════════
def detect_current_session(sessions: list):
    """
    Compare l'heure système au calendrier chargé.
    Retourne (session_dict, debut_datetime, fin_datetime) ou (None, None, None).
    """
    now = datetime.now()
    for s in sessions:
        try:
            session_date = date.fromisoformat(s['date'])
            h_debut = dtime.fromisoformat(s['heure_debut'])
            h_fin   = dtime.fromisoformat(s['heure_fin'])
            debut_dt = datetime.combine(session_date, h_debut)
            fin_dt   = datetime.combine(session_date, h_fin)
            if debut_dt <= now <= fin_dt:
                return s, debut_dt, fin_dt
        except (ValueError, KeyError):
            continue
    return None, None, None


# ══════════════════════════════════════════════════════════════════
# DÉTECTION CLÉ USB
# ══════════════════════════════════════════════════════════════════
def detect_usb_drives() -> list:
    """Retourne la liste des lecteurs amovibles (type DRIVE_REMOVABLE = 2)."""
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for letter in string.ascii_uppercase:
        if bitmask & 1:
            drive = f"{letter}:\\"
            try:
                if ctypes.windll.kernel32.GetDriveTypeW(drive) == 2:
                    drives.append(drive)
            except Exception:
                pass
        bitmask >>= 1
    return drives


# ══════════════════════════════════════════════════════════════════
# HACHAGE SHA-256 (fonction isolée)
# ══════════════════════════════════════════════════════════════════
def sha256_file(filepath: Path) -> str | None:
    """
    Calcule le hash SHA-256 d'un fichier.
    Retourne l'hexdigest ou None en cas d'erreur.
    Utilise des blocs de 64 Ko pour les fichiers volumineux.
    """
    hasher = hashlib.sha256()
    try:
        with open(filepath, 'rb') as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()
    except (OSError, PermissionError):
        return None


# ══════════════════════════════════════════════════════════════════
# DROITS ADMINISTRATEUR
# ══════════════════════════════════════════════════════════════════
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_to_admin():
    """Relance le processus avec des droits élevés via ShellExecuteW."""
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, " ".join(f'"{a}"' for a in sys.argv), None, 1
    )


# ══════════════════════════════════════════════════════════════════
# THREAD DE COLLECTE
# ══════════════════════════════════════════════════════════════════
class CollecteWorker(QThread):
    """
    QThread gérant toute la phase lourde : scan, hash, copie, ZIP, rapport.
    Émet des signaux pour la mise à jour de l'interface.
    """
    log_signal      = pyqtSignal(str, str)           # (message, niveau)
    progress_signal = pyqtSignal(int, int)            # (actuel, total)
    finished_signal = pyqtSignal(bool, list)          # (succès_global, fichiers_originaux)

    # Dossiers système à exclure lors du scan C:\
    EXCLUDED_DIRS = {
        'Windows', '$Recycle.Bin', 'System Volume Information',
        'Program Files', 'Program Files (x86)', 'ProgramData',
        'MSOCache', 'Recovery', 'Config.Msi',
        'exam_bac_temp',
    }

    def __init__(self, matricules, session, debut_dt, fin_dt,
                 extensions, zip_password, usb_drive):
        super().__init__()
        self.matricules    = matricules
        self.session       = session
        self.debut_dt      = debut_dt
        self.fin_dt        = fin_dt
        self.extensions    = extensions
        self.zip_password  = zip_password
        self.usb_drive     = usb_drive
        self.files_to_delete: list[Path] = []
        self._aborted = False

    # ── Émission d'un message de log ────────────────────────────
    def _log(self, msg: str, level: str = 'info'):
        ts = datetime.now().strftime('%H:%M:%S')
        self.log_signal.emit(f"[{ts}]  {msg}", level)

    def abort(self):
        self._aborted = True

    # ── Point d'entrée du thread ─────────────────────────────────
    def run(self):
        try:
            self._run_inner()
        except Exception as e:
            import traceback
            self._log(f"ERREUR CRITIQUE : {e}", 'error')
            self._log(traceback.format_exc(), 'error')
            self.finished_signal.emit(False, [])

    def _run_inner(self):
        section  = self.session['section']
        date_str = datetime.now().strftime('%Y-%m-%d')

        # ── 1. Résolution des extensions pour la section ────────
        target_exts = self._resolve_extensions(section)
        self._log(f"Extensions ciblées pour [{section}] : {', '.join(sorted(target_exts))}")

        is_sti = section.lower() == 'sti'

        # ── 2. Dossier temporaire ────────────────────────────────
        temp_root = Path(tempfile.gettempdir()) / "exam_bac_temp"
        if temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)
        temp_root.mkdir(parents=True)
        self._log(f"Dossier temporaire : {temp_root}")

        # ── 3. Préparation dossiers de destination ───────────────
        usb_archives = Path(self.usb_drive) / "Archives_BAC"
        usb_archives.mkdir(exist_ok=True)

        secours_dir, has_secours = self._prepare_secours()

        # ── 4. Boucle par élève ──────────────────────────────────
        global_success  = True
        all_originals   = []

        for idx, matricule in enumerate(self.matricules, 1):
            if self._aborted:
                self._log("Collecte interrompue par l'utilisateur.", 'warning')
                break

            self._log(f"{'═'*55}", 'separator')
            self._log(f"Élève {idx}/{len(self.matricules)} — Matricule : {matricule}", 'section')
            self._log(f"{'─'*55}", 'separator')

            success, originals = self._process_student(
                matricule, section, date_str,
                target_exts, is_sti, temp_root,
                usb_archives, secours_dir, has_secours
            )
            if not success:
                global_success = False
            all_originals.extend(originals)

        # ── 5. Nettoyage temporaire ──────────────────────────────
        try:
            shutil.rmtree(temp_root, ignore_errors=True)
            self._log("Dossier temporaire nettoyé.")
        except Exception as e:
            self._log(f"Nettoyage temp échoué : {e}", 'warning')

        self._log(f"{'═'*55}", 'separator')
        self._log("COLLECTE TERMINÉE", 'success')

        self.finished_signal.emit(global_success, [str(f) for f in all_originals])

    # ── Traitement d'un élève ───────────────────────────────────
    def _process_student(self, matricule, section, date_str,
                          target_exts, is_sti, temp_root,
                          usb_archives, secours_dir, has_secours):
        originals = []
        success   = True

        # Dossier temporaire pour cet élève
        temp_eleve = temp_root / matricule
        temp_eleve.mkdir(parents=True, exist_ok=True)

        # ── a. mysqldump si STI ──────────────────────────────────
        if is_sti:
            self._log("Section STI — lancement mysqldump...")
            self._mysqldump(temp_eleve)

        # ── b. Scan C:\ ──────────────────────────────────────────
        self._log(f"Scan de C:\\ en cours (créés/modifiés depuis {self.debut_dt.strftime('%H:%M')})…")
        found_files = self._scan_c_drive(target_exts)

        if not found_files:
            self._log(f"Aucun fichier trouvé pour {matricule}.", 'warning')
            return True, []

        self._log(f"{len(found_files)} fichier(s) trouvé(s).")

        # ── c. Copie avec vérification d'intégrité ───────────────
        rapport_lines = self._init_rapport(matricule, section)
        copied_files  = []
        hash_errors   = []

        self.progress_signal.emit(0, len(found_files))

        for i, fpath in enumerate(found_files, 1):
            if self._aborted:
                break
            ok, orig = self._copy_and_verify(fpath, temp_eleve, rapport_lines, hash_errors)
            if ok:
                copied_files.append(temp_eleve / self._safe_filename(fpath, temp_eleve))
                originals.append(fpath)
            self.progress_signal.emit(i, len(found_files))

        if hash_errors:
            rapport_lines.append(f"\n⚠  {len(hash_errors)} ERREUR(S) DE HASH DÉTECTÉE(S) :")
            for e in hash_errors:
                rapport_lines.append(f"   • {e}")
            success = False

        # Résumé rapport
        rapport_lines.append("─" * 65)
        rapport_lines.append(f"TOTAL : {len(copied_files)} fichier(s) collecté(s) sur {len(found_files)} trouvé(s)")
        rapport_lines.append(f"Fin de collecte : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

        # ── d. Écriture rapport ──────────────────────────────────
        rapport_path = temp_eleve / f"Rapport_{matricule}.log"
        rapport_path.write_text('\n'.join(rapport_lines), encoding='utf-8')
        self._log(f"Rapport généré : {rapport_path.name}")

        # ── e. Copie non compressée sur USB ──────────────────────
        usb_dest = usb_archives / date_str / section / matricule
        usb_dest.mkdir(parents=True, exist_ok=True)

        usb_ok = self._copy_files_to_usb(copied_files, rapport_path, usb_dest)
        if not usb_ok:
            success = False

        # ── f. Création archive ZIP chiffrée ─────────────────────
        zip_name = (
            f"BAC_{section}_{matricule}"
            f"_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        )
        zip_path = temp_root / zip_name

        zip_ok = self._create_zip(zip_path, copied_files, rapport_path)
        if not zip_ok:
            success = False
        else:
            # Copie ZIP sur USB
            self._copy_zip(zip_path, usb_archives / date_str / section / zip_name, "USB")
            # Copie ZIP sur D:\ secours
            if has_secours:
                self._copy_zip(zip_path, secours_dir / zip_name, "D:\\ secours")
            # Nettoyage ZIP temporaire
            try:
                zip_path.unlink()
            except Exception:
                pass

        # Si des erreurs de hash, on ne propose pas la suppression
        if hash_errors:
            originals = []

        return success, originals

    # ── Résolution des extensions ────────────────────────────────
    def _resolve_extensions(self, section: str) -> set:
        """
        Cherche la section dans le dictionnaire (insensible à la casse).
        Retourne un set d'extensions normalisées (avec point).
        """
        for key, val in self.extensions.items():
            if key.lower() == section.lower():
                return set(val)
        # Fallback : toutes les extensions connues
        self._log(f"Section '{section}' non trouvée dans la config, fallback toutes extensions.", 'warning')
        return {ext for exts in self.extensions.values() for ext in exts}

    # ── Préparation du dossier secours D:\ ───────────────────────
    def _prepare_secours(self):
        secours_dir = Path("D:\\") / ".Exam_Bac_Secours"
        if not Path("D:\\").exists():
            self._log("Partition D:\\ absente — sauvegarde locale désactivée.", 'warning')
            return secours_dir, False
        try:
            secours_dir.mkdir(exist_ok=True)
            subprocess.run(
                ['attrib', '+H', '+S', str(secours_dir)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            self._log(f"Dossier secours D:\\ : {secours_dir}")
            return secours_dir, True
        except Exception as e:
            self._log(f"Impossible de créer le dossier secours D:\\ : {e}", 'warning')
            return secours_dir, False

    # ── Scan C:\ ─────────────────────────────────────────────────
    def _scan_c_drive(self, target_exts: set) -> list:
        found = []
        scan_errors = 0
        now = datetime.now()

        for root, dirs, files in os.walk("C:\\"):
            # Élagage des dossiers système
            dirs[:] = [
                d for d in dirs
                if d not in self.EXCLUDED_DIRS and not d.startswith('$')
            ]
            for fname in files:
                fpath = Path(root) / fname
                if fpath.suffix.lower() not in target_exts:
                    continue
                try:
                    st    = fpath.stat()
                    mtime = datetime.fromtimestamp(st.st_mtime)
                    ctime = datetime.fromtimestamp(st.st_ctime)
                    # Créé OU modifié strictement dans la fenêtre de l'épreuve
                    if (self.debut_dt <= mtime <= now or
                            self.debut_dt <= ctime <= now):
                        found.append(fpath)
                except (PermissionError, OSError):
                    scan_errors += 1

        if scan_errors:
            self._log(f"{scan_errors} fichier(s) inaccessible(s) ignoré(s).", 'warning')
        return found

    # ── Copie d'un fichier + vérification hash ───────────────────
    def _copy_and_verify(self, fpath: Path, dest_dir: Path,
                          rapport_lines: list, hash_errors: list) -> tuple:
        """
        Copie fpath dans dest_dir, compare les hash SHA-256.
        Retourne (succès: bool, fpath_original: Path | None).
        """
        try:
            size = fpath.stat().st_size
        except OSError as e:
            self._log(f"Inaccessible : {fpath.name} — {e}", 'error')
            return False, None

        if size == 0:
            self._log(f"⚠ Fichier vide (0 octet) ignoré : {fpath.name}", 'warning')
            rapport_lines.append(f"[ALERTE 0-OCTET]  {fpath}")
            return False, None

        hash_orig = sha256_file(fpath)
        if not hash_orig:
            self._log(f"Impossible de hacher : {fpath.name}", 'error')
            return False, None

        # Nom de destination unique
        dest = dest_dir / self._safe_filename(fpath, dest_dir)

        try:
            shutil.copy2(fpath, dest)
        except Exception as e:
            self._log(f"Erreur copie {fpath.name} : {e}", 'error')
            return False, None

        hash_copy = sha256_file(dest)

        if hash_orig == hash_copy:
            self._log(f"✓  {fpath.name}  ({size:,} o)")
            rapport_lines.append(
                f"  {dest.name:<45} {size:>10,} o   {hash_orig}"
            )
            return True, fpath
        else:
            self._log(f"✗  ERREUR HASH : {fpath.name}", 'error')
            rapport_lines.append(
                f"  [ERREUR HASH] {fpath.name}\n"
                f"    ORIG : {hash_orig}\n"
                f"    COPY : {hash_copy}"
            )
            hash_errors.append(fpath.name)
            return False, None

    # ── Nom de fichier sans collision ────────────────────────────
    @staticmethod
    def _safe_filename(fpath: Path, dest_dir: Path) -> str:
        dest = dest_dir / fpath.name
        if not dest.exists():
            return fpath.name
        counter = 1
        while True:
            new_name = f"{fpath.stem}_{counter}{fpath.suffix}"
            if not (dest_dir / new_name).exists():
                return new_name
            counter += 1

    # ── Initialisation du rapport ────────────────────────────────
    def _init_rapport(self, matricule: str, section: str) -> list:
        lines = [
            "═" * 65,
            f"  RAPPORT DE COLLECTE — ÉPREUVE PRATIQUE BAC",
            "═" * 65,
            f"  Matricule  : {matricule}",
            f"  Section    : {section}",
            f"  Créneau    : {self.debut_dt.strftime('%Y-%m-%d')}  "
            f"{self.debut_dt.strftime('%H:%M')} → {self.fin_dt.strftime('%H:%M')}",
            f"  Collecte   : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "─" * 65,
            f"  {'FICHIER':<45} {'TAILLE':>10}   SHA-256",
            "─" * 65,
        ]
        return lines

    # ── Copie non compressée sur USB ──────────────────────────────
    def _copy_files_to_usb(self, files: list, rapport: Path, usb_dest: Path) -> bool:
        ok = True
        for f in files:
            try:
                shutil.copy2(f, usb_dest / f.name)
            except Exception as e:
                self._log(f"Erreur copie USB {f.name} : {e}", 'error')
                ok = False
        try:
            shutil.copy2(rapport, usb_dest / rapport.name)
        except Exception as e:
            self._log(f"Erreur copie rapport USB : {e}", 'warning')

        if ok:
            self._log(f"Copie USB complète → {usb_dest}")
        else:
            self._log("Copie USB incomplète !", 'error')
        return ok

    # ── Création ZIP chiffré AES-256 ─────────────────────────────
    def _create_zip(self, zip_path: Path, files: list, rapport: Path) -> bool:
        self._log(f"Création archive ZIP chiffrée : {zip_path.name}")
        try:
            with pyzipper.AESZipFile(
                zip_path, 'w',
                compression=pyzipper.ZIP_DEFLATED,
                encryption=pyzipper.WZ_AES
            ) as zf:
                zf.setpassword(self.zip_password.encode('utf-8'))
                for f in files:
                    if f.exists():
                        zf.write(f, f.name)
                if rapport.exists():
                    zf.write(rapport, rapport.name)
            self._log(f"ZIP créé ({zip_path.stat().st_size:,} o)", 'success')
            return True
        except Exception as e:
            self._log(f"Erreur création ZIP : {e}", 'error')
            return False

    # ── Copie d'un ZIP vers une destination ──────────────────────
    def _copy_zip(self, src: Path, dest: Path, label: str):
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            self._log(f"ZIP copié vers {label} : {dest.name}", 'success')
        except Exception as e:
            self._log(f"Erreur copie ZIP vers {label} : {e}", 'error')

    # ── Export MySQL (section STI) ────────────────────────────────
    def _mysqldump(self, dest_dir: Path):
        dest_dir.mkdir(parents=True, exist_ok=True)
        candidates = [
            Path("C:/xampp/mysql/bin/mysqldump.exe"),
            Path("C:/wamp64/bin/mysql/mysql8.0.31/bin/mysqldump.exe"),
            Path("C:/wamp/bin/mysql/mysql5.7.36/bin/mysqldump.exe"),
        ]
        mysqldump = next((p for p in candidates if p.exists()), None)
        if not mysqldump:
            self._log("mysqldump introuvable (XAMPP/WAMP non détecté).", 'warning')
            return

        dump_file = dest_dir / "mysql_dump_all.sql"
        try:
            result = subprocess.run(
                [str(mysqldump), '--all-databases', '-u', 'root', '--no-tablespaces'],
                capture_output=True, text=True, encoding='utf-8',
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=60
            )
            dump_file.write_text(result.stdout, encoding='utf-8')
            size = dump_file.stat().st_size
            self._log(f"MySQL dump : {dump_file.name} ({size:,} o)")
            if result.stderr:
                self._log(f"mysqldump stderr : {result.stderr[:200]}", 'warning')
        except subprocess.TimeoutExpired:
            self._log("Timeout mysqldump (>60s).", 'error')
        except Exception as e:
            self._log(f"Erreur mysqldump : {e}", 'error')


# ══════════════════════════════════════════════════════════════════
# FENÊTRE PRINCIPALE
# ══════════════════════════════════════════════════════════════════
class MainWindow(QMainWindow):

    # Palette de couleurs
    CLR_BG_DARK  = "#1e1e2e"
    CLR_LOG_INFO = "#cdd6f4"
    CLR_SUCCESS  = "#a6e3a1"
    CLR_WARNING  = "#f9e2af"
    CLR_ERROR    = "#f38ba8"
    CLR_SECTION  = "#89b4fa"
    CLR_SEP      = "#585b70"

    def __init__(self, sessions, zip_password, extensions):
        super().__init__()
        self.sessions      = sessions
        self.zip_password  = zip_password
        self.extensions    = extensions
        self.session_active = None
        self.debut_dt       = None
        self.fin_dt         = None
        self.usb_drive      = None
        self.worker         = None

        self.setWindowTitle("Collecteur BAC — Épreuves Pratiques Informatique")
        self.setMinimumSize(860, 720)
        self._build_ui()
        self._check_environment()

        # Rafraîchissement session toutes les 60 secondes
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_session)
        self._timer.start(60_000)

    # ── Construction de l'interface ──────────────────────────────
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(8)
        root.setContentsMargins(12, 12, 12, 8)

        # ─ Bandeau titre ─────────────────────────────────────────
        title = QLabel("🎓  COLLECTEUR D'ÉPREUVES PRATIQUES — BAC TUNISIE")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(
            "font-size: 15px; font-weight: bold; color: #1a237e;"
            "background: #e8eaf6; border-radius: 6px; padding: 8px 0;"
        )
        root.addWidget(title)

        # ─ Session détectée ──────────────────────────────────────
        grp_sess = QGroupBox("📅  Session en cours (détection automatique)")
        grp_sess.setStyleSheet("QGroupBox { font-weight: bold; font-size: 12px; }")
        row_sess = QHBoxLayout()
        row_sess.setSpacing(16)

        self._fld_section, lbl_s = self._make_field("Section")
        self._fld_debut,   lbl_d = self._make_field("Heure début")
        self._fld_fin,     lbl_f = self._make_field("Heure fin")
        self._fld_usb,     lbl_u = self._make_field("Clé USB")

        for box in (lbl_s, lbl_d, lbl_f, lbl_u):
            row_sess.addLayout(box)
        grp_sess.setLayout(row_sess)
        root.addWidget(grp_sess)

        # ─ Séparateur ────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #bdbdbd;")
        root.addWidget(sep)

        # ─ Enregistrement des élèves ─────────────────────────────
        grp_el = QGroupBox("👤  Enregistrement des candidats")
        grp_el.setStyleSheet("QGroupBox { font-weight: bold; font-size: 12px; }")
        lay_el = QVBoxLayout()
        lay_el.setSpacing(6)

        row_in = QHBoxLayout()
        self.edit_mat = QLineEdit()
        self.edit_mat.setPlaceholderText("Matricule de l'élève  (saisie clavier ou code-barres)")
        self.edit_mat.setFixedHeight(40)
        self.edit_mat.setStyleSheet(
            "font-size: 14px; padding: 4px 8px; border: 2px solid #1565c0;"
            "border-radius: 5px;"
        )
        self.edit_mat.returnPressed.connect(self._enregistrer)

        self.btn_add = QPushButton("➕  ENREGISTRER L'ÉLÈVE")
        self.btn_add.setFixedHeight(40)
        self.btn_add.setStyleSheet(self._btn_style("#1565c0", "#1976d2"))
        self.btn_add.clicked.connect(self._enregistrer)

        row_in.addWidget(self.edit_mat, stretch=3)
        row_in.addWidget(self.btn_add, stretch=1)

        row_list = QHBoxLayout()
        self.list_mat = QListWidget()
        self.list_mat.setMaximumHeight(110)
        self.list_mat.setStyleSheet(
            "font-size: 13px; border: 1px solid #ccc; border-radius: 4px;"
        )
        self.list_mat.itemSelectionChanged.connect(self._update_btn_collecte)

        btn_del = QPushButton("🗑  Retirer")
        btn_del.setFixedWidth(90)
        btn_del.setFixedHeight(32)
        btn_del.setStyleSheet(self._btn_style("#c62828", "#d32f2f"))
        btn_del.clicked.connect(self._retirer)

        row_list.addWidget(self.list_mat, stretch=1)
        row_list.addWidget(btn_del, alignment=Qt.AlignTop)

        lay_el.addLayout(row_in)
        lay_el.addWidget(QLabel("Candidats enregistrés :"))
        lay_el.addLayout(row_list)
        grp_el.setLayout(lay_el)
        root.addWidget(grp_el)

        # ─ Bouton principal ───────────────────────────────────────
        self.btn_collect = QPushButton("🚀  LANCER LA COLLECTE")
        self.btn_collect.setFixedHeight(52)
        self.btn_collect.setEnabled(False)
        self.btn_collect.setStyleSheet(
            "QPushButton { background: #2e7d32; color: white; font-size: 15px;"
            "  font-weight: bold; border-radius: 7px; letter-spacing: 1px; }"
            "QPushButton:hover { background: #388e3c; }"
            "QPushButton:disabled { background: #9e9e9e; color: #e0e0e0; }"
        )
        self.btn_collect.clicked.connect(self._lancer_collecte)
        root.addWidget(self.btn_collect)

        # ─ Barre de progression ───────────────────────────────────
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setFixedHeight(18)
        root.addWidget(self.progress)

        # ─ Journal ────────────────────────────────────────────────
        grp_log = QGroupBox("📋  Journal des opérations")
        grp_log.setStyleSheet("QGroupBox { font-weight: bold; font-size: 12px; }")
        lay_log = QVBoxLayout()
        lay_log.setSpacing(4)

        self.log_area = QTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setFont(QFont("Consolas", 9))
        self.log_area.setStyleSheet(
            f"background: {self.CLR_BG_DARK}; color: {self.CLR_LOG_INFO};"
            "border-radius: 5px; padding: 4px;"
        )
        self.log_area.setMinimumHeight(170)

        row_log_btns = QHBoxLayout()
        btn_clear = QPushButton("🧹 Effacer")
        btn_clear.setFixedHeight(26)
        btn_clear.clicked.connect(self.log_area.clear)
        btn_refresh = QPushButton("🔄 Actualiser USB")
        btn_refresh.setFixedHeight(26)
        btn_refresh.clicked.connect(self._check_environment)
        row_log_btns.addWidget(btn_clear)
        row_log_btns.addWidget(btn_refresh)
        row_log_btns.addStretch()

        lay_log.addWidget(self.log_area)
        lay_log.addLayout(row_log_btns)
        grp_log.setLayout(lay_log)
        root.addWidget(grp_log)

        # ─ Barre de statut ────────────────────────────────────────
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Prêt.")

    # ── Création d'un champ d'affichage info (lecture seule) ─────
    def _make_field(self, label_text: str):
        lay  = QVBoxLayout()
        lbl  = QLabel(label_text)
        lbl.setStyleSheet("font-size: 11px; color: #555; font-weight: normal;")
        val  = QLabel("—")
        val.setAlignment(Qt.AlignCenter)
        val.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #1a237e;"
            "border: 1px solid #bdbdbd; padding: 5px 8px; border-radius: 4px;"
            "background: #f5f5f5; min-width: 100px;"
        )
        lay.addWidget(lbl)
        lay.addWidget(val)
        return val, lay

    @staticmethod
    def _btn_style(color: str, hover: str) -> str:
        return (
            f"QPushButton {{ background: {color}; color: white; font-weight: bold;"
            f"  border-radius: 5px; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
            f"QPushButton:disabled {{ background: #9e9e9e; color: #e0e0e0; }}"
        )

    # ── Vérification initiale de l'environnement ─────────────────
    def _check_environment(self):
        # Détection USB
        drives = detect_usb_drives()
        if drives:
            self.usb_drive = drives[0]
            self._fld_usb.setText(self.usb_drive)
            self._fld_usb.setStyleSheet(
                self._fld_usb.styleSheet().replace("#1a237e", "#2e7d32")
            )
            self._log(f"Clé USB détectée : {self.usb_drive}", 'success')
            if len(drives) > 1:
                self._log(f"Plusieurs lecteurs amovibles ({', '.join(drives)}) — utilisation de {drives[0]}", 'warning')
        else:
            self.usb_drive = None
            self._fld_usb.setText("⚠ Non détectée")
            self._fld_usb.setStyleSheet(
                self._fld_usb.styleSheet().replace("#1a237e", "#c62828")
            )
            self._log("Aucune clé USB détectée ! Branchez la clé et actualisez.", 'error')

        self._refresh_session()

    # ── Rafraîchissement session ──────────────────────────────────
    def _refresh_session(self):
        session, debut, fin = detect_current_session(self.sessions)
        self.session_active = session
        self.debut_dt       = debut
        self.fin_dt         = fin

        if session:
            self._fld_section.setText(session['section'])
            self._fld_debut.setText(session['heure_debut'])
            self._fld_fin.setText(session['heure_fin'])
            self.status_bar.showMessage(
                f"Épreuve en cours : {session['section']}  "
                f"{session['heure_debut']} → {session['heure_fin']}"
            )
        else:
            for fld in (self._fld_section, self._fld_debut, self._fld_fin):
                fld.setText("—")
            self.status_bar.showMessage("Aucune épreuve programmée à cette heure.")
            self._log("Aucune épreuve programmée à cette heure système.", 'warning')

        self._update_btn_collecte()

    # ── Mise à jour état bouton LANCER ───────────────────────────
    def _update_btn_collecte(self):
        can = (
            self.session_active is not None
            and self.list_mat.count() > 0
            and self.usb_drive is not None
            and (self.worker is None or not self.worker.isRunning())
        )
        self.btn_collect.setEnabled(can)

    # ── Enregistrement d'un matricule ────────────────────────────
    def _enregistrer(self):
        mat = self.edit_mat.text().strip()
        if not mat:
            return
        # Anti-doublon
        for i in range(self.list_mat.count()):
            if self.list_mat.item(i).text() == mat:
                self._log(f"Matricule déjà enregistré : {mat}", 'warning')
                self.edit_mat.clear()
                return
        item = QListWidgetItem(f"  {mat}")
        item.setData(Qt.UserRole, mat)
        self.list_mat.addItem(item)
        self.edit_mat.clear()
        self.edit_mat.setFocus()
        self._log(f"Élève enregistré : {mat}", 'success')
        self._update_btn_collecte()

    # ── Retrait d'un matricule ────────────────────────────────────
    def _retirer(self):
        row = self.list_mat.currentRow()
        if row >= 0:
            item = self.list_mat.takeItem(row)
            self._log(f"Matricule retiré : {item.data(Qt.UserRole)}")
            self._update_btn_collecte()

    # ── Lancement de la collecte ──────────────────────────────────
    def _lancer_collecte(self):
        if not self.session_active or not self.usb_drive:
            return

        matricules = [
            self.list_mat.item(i).data(Qt.UserRole)
            for i in range(self.list_mat.count())
        ]

        confirm = QMessageBox.question(
            self, "Confirmer la collecte",
            f"<b>Lancer la collecte pour {len(matricules)} candidat(s) ?</b><br><br>"
            f"Section : <b>{self.session_active['section']}</b><br>"
            f"Créneau : <b>{self.session_active['heure_debut']} → {self.session_active['heure_fin']}</b><br>"
            f"USB : <b>{self.usb_drive}</b>",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes
        )
        if confirm != QMessageBox.Yes:
            return

        self.btn_collect.setEnabled(False)
        self.btn_add.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)  # Mode indéterminé

        self.worker = CollecteWorker(
            matricules, self.session_active, self.debut_dt, self.fin_dt,
            self.extensions, self.zip_password, self.usb_drive
        )
        self.worker.log_signal.connect(self._on_log)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.start()

    # ── Slots signaux du worker ──────────────────────────────────
    def _on_log(self, msg: str, level: str):
        self._log(msg, level)

    def _on_progress(self, current: int, total: int):
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(current)

    def _on_finished(self, success: bool, files_to_delete: list):
        self.progress.setVisible(False)
        self.btn_add.setEnabled(True)
        self._update_btn_collecte()

        # ── Proposition de suppression des originaux ─────────────
        if files_to_delete:
            details = "\n".join(f"  • {Path(f).name}" for f in files_to_delete[:20])
            if len(files_to_delete) > 20:
                details += f"\n  … et {len(files_to_delete) - 20} autre(s)"

            reply = QMessageBox.question(
                self,
                "⚠  Suppression définitive des fichiers originaux",
                f"<b>La collecte est terminée. Les hashes sont conformes.</b><br><br>"
                f"<b>{len(files_to_delete)} fichier(s)</b> seront supprimés "
                f"<b>définitivement</b> de C:\\ (sans Corbeille) :<br><pre>{details}</pre>"
                f"<br>Confirmer la suppression ?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No  # Valeur par défaut : Non (sécurité)
            )
            if reply == QMessageBox.Yes:
                deleted = 0
                errors  = 0
                for fpath_str in files_to_delete:
                    try:
                        Path(fpath_str).unlink(missing_ok=True)
                        deleted += 1
                    except Exception as e:
                        self._log(f"Erreur suppression {Path(fpath_str).name} : {e}", 'error')
                        errors += 1
                self._log(
                    f"Suppression : {deleted} fichier(s) supprimé(s)"
                    + (f", {errors} erreur(s)." if errors else "."),
                    'success' if not errors else 'warning'
                )
            else:
                self._log("Suppression annulée par le surveillant.", 'warning')

        # ── Message de fin ───────────────────────────────────────
        if success:
            QMessageBox.information(
                self, "✅  Collecte terminée",
                "La collecte s'est terminée <b>avec succès</b>.<br>"
                "Vérifiez le journal pour le détail des opérations."
            )
            self.status_bar.showMessage("Collecte terminée avec succès.")
        else:
            QMessageBox.warning(
                self, "⚠  Collecte avec erreurs",
                "La collecte s'est terminée avec <b>des erreurs</b>.<br>"
                "Consultez le journal — les fichiers concernés <b>n'ont pas été supprimés</b>."
            )
            self.status_bar.showMessage("Collecte terminée avec erreurs — voir journal.")

    # ── Ajout d'une ligne au journal coloré ──────────────────────
    def _log(self, msg: str, level: str = 'info'):
        color_map = {
            'info':      self.CLR_LOG_INFO,
            'success':   self.CLR_SUCCESS,
            'warning':   self.CLR_WARNING,
            'error':     self.CLR_ERROR,
            'section':   self.CLR_SECTION,
            'separator': self.CLR_SEP,
        }
        color = color_map.get(level, self.CLR_LOG_INFO)
        self.log_area.append(f'<span style="color:{color};">{msg}</span>')
        sb = self.log_area.verticalScrollBar()
        sb.setValue(sb.maximum())


# ══════════════════════════════════════════════════════════════════
# POINT D'ENTRÉE
# ══════════════════════════════════════════════════════════════════
def main():
    # QApplication doit exister avant tout QMessageBox
    app = QApplication(sys.argv)
    app.setStyle('Fusion')

    # ── Vérification droits admin ────────────────────────────────
    if not is_admin():
        reply = QMessageBox.warning(
            None,
            "Droits insuffisants",
            "Cette application nécessite des <b>droits Administrateur</b> "
            "pour scanner C:\\ et supprimer des fichiers.<br><br>"
            "Relancer maintenant en tant qu'Administrateur ?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            elevate_to_admin()
        sys.exit(0)

    # ── Chargement configuration ─────────────────────────────────
    if not CONFIG_FILE.exists():
        QMessageBox.critical(
            None, "Fichier de configuration manquant",
            f"Le fichier <b>bac_config.cfg</b> est introuvable :<br>{CONFIG_FILE}<br><br>"
            "Placez-le dans le même dossier que l'exécutable."
        )
        sys.exit(1)

    try:
        sessions, zip_password, extensions = load_config()
    except Exception as e:
        QMessageBox.critical(
            None, "Erreur de configuration",
            f"Erreur lors du chargement de bac_config.cfg :<br><b>{e}</b>"
        )
        sys.exit(1)

    if not sessions:
        QMessageBox.critical(
            None, "Calendrier vide",
            "Aucune session n'est définie dans <b>bac_config.cfg</b>.<br>"
            "Ajoutez au moins une entrée dans la section [CALENDRIER]."
        )
        sys.exit(1)

    window = MainWindow(sessions, zip_password, extensions)
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
