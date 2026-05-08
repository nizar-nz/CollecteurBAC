# 🎓 CollecteurBAC — Collecteur d'Épreuves Pratiques BAC Tunisie

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)](https://www.python.org/)
[![PyQt5](https://img.shields.io/badge/GUI-PyQt5-green)](https://pypi.org/project/PyQt5/)
[![Licence](https://img.shields.io/badge/Licence-MIT-yellow)](LICENSE)
[![Plateforme](https://img.shields.io/badge/Plateforme-Windows-blue?logo=windows)](https://www.microsoft.com/windows)

Application portable Windows (`.exe`) pour automatiser la collecte sécurisée des travaux pratiques lors des épreuves du Baccalauréat en Tunisie.

---

## 📋 Fonctionnalités

- **Détection automatique de la session** en cours via un calendrier configurable (date, heure, section)
- **Enregistrement des matricules pendant l'épreuve** — la collecte se lance d'un seul clic à la fin
- **Scan ciblé de `C:\`** : seuls les fichiers créés/modifiés dans la fenêtre horaire de l'épreuve sont collectés
- **Vérification d'intégrité SHA-256** pour chaque fichier copié
- **Double sauvegarde** : copie non compressée + archive ZIP chiffrée (AES-256) sur la clé USB, et copie ZIP sur `D:\` (dossier caché secours)
- **Rapport de collecte** horodaté par élève (`.log`) avec hashes et alertes
- **Suppression sécurisée** des originaux sur `C:\` après confirmation manuelle et validation des hashes
- **Interface responsive** grâce au multithreading (`QThread`)
- **Zéro installation** sur les PC d'examen — application 100 % portable

---

## 🗂️ Structure du projet

```
CollecteurBAC/
├── BAC_COLLECTOR.py       # Script principal (interface + logique)
├── bac_config.cfg         # Configuration : calendrier, mot de passe, extensions
├── GUIDE_DEPLOIEMENT.txt  # Guide complet pas-à-pas
├── requirements.txt       # Dépendances Python
└── README.md
```

---

## ⚙️ Configuration (`bac_config.cfg`)

Toute la configuration est centralisée dans un seul fichier texte, **sans recompilation nécessaire**.

### Calendrier

```ini
[CALENDRIER]
session_01 = 2025-06-10 | 08:00 | 10:00 | Informatique
session_02 = 2025-06-10 | 10:30 | 12:30 | Scientifiques
```

### Sécurité

```ini
[SECURITE]
zip_password = VotreMotDePasseSecret
```

### Extensions par section

```ini
[EXTENSIONS]
Lettres        = .xlsx  .docx  .pdf
Economie       = .accdb  .py
Scientifiques  = .py  .ui
Informatique   = .py  .ui  .txt  .csv
STI            = .html  .css  .js  .php  .sql
```

---

## 🚀 Installation et compilation

### 1. Prérequis

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Compilation en `.exe` portable

```bash
pyinstaller --onefile --windowed --name "CollecteurBAC" --clean BAC_COLLECTOR.py
```

Le fichier `dist\CollecteurBAC.exe` est généré.

### 3. Déploiement sur la clé USB

Copiez ces deux fichiers à la **racine** de la clé USB :

```
X:\
├── CollecteurBAC.exe
└── bac_config.cfg
```

---

## 🖥️ Utilisation

1. Branchez la clé USB sur le PC de la salle d'examen
2. Lancez `CollecteurBAC.exe` **en tant qu'Administrateur**
3. La section et les horaires s'affichent automatiquement
4. Saisissez le matricule de l'élève → cliquez **Enregistrer l'élève**
5. À la fin de l'épreuve → cliquez **Lancer la collecte**
6. Confirmez (ou non) la suppression des fichiers originaux

---

## 📁 Arborescence des archives générées

```
X:\Archives_BAC\
└── 2025-06-10\
    └── Informatique\
        ├── 12345678\
        │   ├── programme.py
        │   ├── interface.ui
        │   └── Rapport_12345678.log
        └── BAC_Informatique_12345678_20250610_095512.zip
```

---

## 🔐 Sécurité

| Mécanisme | Détail |
|---|---|
| Chiffrement ZIP | AES-256 via `pyzipper` |
| Intégrité | SHA-256 calculé avant et après chaque copie |
| Suppression | Hors corbeille, uniquement après confirmation manuelle et hashes conformes |
| Droits | Vérification des droits Administrateur au démarrage |

---

## 📦 Dépendances

| Bibliothèque | Usage |
|---|---|
| `PyQt5` | Interface graphique |
| `pyzipper` | Archives ZIP chiffrées AES-256 |
| `pyinstaller` | Compilation en `.exe` portable |
| Standard library | `os`, `shutil`, `hashlib`, `subprocess`, `configparser`, `ctypes`… |

---

## 🏫 Contexte

Développé pour les **centres d'examen du Baccalauréat tunisien** (épreuves pratiques d'informatique). Compatible avec les sections : Lettres, Économie, Scientifiques, Informatique (Algo & Prog), STI (avec export MySQL via `mysqldump`).

---

## 📄 Licence

MIT — Utilisation libre pour les établissements scolaires publics.
