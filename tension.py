#!/usr/bin/env python3
"""
tension.py — automesure de la tension artérielle, « règle des 3 »
(3 mesures le matin, 3 le soir, 3 jours de suite = 18 mesures).

Lancé par tension.sh (lanceur). Chaque lancement enregistre UNE mesure
(systolique, diastolique, pouls) dans la série en cours.

Règles appliquées (hors simulation) :
  - séance du matin entre 07:00 et 08:59, séance du soir entre 19:00 et 21:59 ;
  - la série commence obligatoirement par une mesure du matin ;
  - ordre imposé : jour 1 matin (3 mesures), jour 1 soir (3), jour 2 matin…
  - séance manquée (fenêtre horaire passée sans ses 3 mesures) : la série est
    archivée comme abandonnée et recommence au prochain matin ;
  - moins d'une minute depuis la mesure précédente de la séance : avertissement.

Données : /var/lib/tension/ (700 ; fichiers 600). Série en cours :
serie-en-cours.json ; séries terminées ou abandonnées : archives/. Le mode
simulation utilise /var/lib/tension/simulation/, la démo un répertoire
temporaire : ils ne touchent jamais à la vraie série.

Variables pour les tests (non documentées dans -h) :
  TENSION_DIR=<rép>                 autre répertoire de données
  TENSION_MAINTENANT=AAAA-MM-JJTHH:MM  heure simulée (tests des fenêtres)
  TENSION_MAIL=<adresse>            autre destinataire

======================================================================
 CHANGELOG
======================================================================
1.6.0 (2026-12-07)
    - Configuration externe (publication possible) : fichier KEY=VALEUR lu
      dans $TENSION_CONF, /usr/local/etc/tension.conf ou /etc/tension.conf
      (MAIL_TO, MAIL_FROM, MAIL_NOM, DATA_DIR, SENDMAIL, NOM_SERVEUR) ; les variables
      d'environnement TENSION_DIR et TENSION_MAIL restent prioritaires.
      Plus aucune adresse ni nom de serveur dans le code.
    - PDF facultatif : sans reportlab, le mail part sans pièce jointe.

1.5.0 (2026-12-07)
    - -n demande aussi la date de naissance (JJ/MM/AAAA, contrôlée : date
      réelle, pas dans le futur, âge de 0 à 120 ans). Obligatoire comme le
      nom en exploitation.
    - Date de naissance et âge (calculé au début de la série pour un
      rapport de série, à la date du jour pour les statistiques) affichés
      après le nom : mails, PDF, -l.

1.4.2 (2026-12-07)
    - Nom placé sous le bandeau titre, dans un encadré bleu clair (mails et
      PDF, séries et statistiques).

1.4.1 (2026-12-07)
    - Nom ET prénom en majuscules : enregistrés en majuscules par -n et
      affichés en majuscules partout (y compris un fichier plus ancien).

1.4.0 (2026-12-07)
    - Option -n : saisie du nom et du prénom, enregistrés dans
      <données>/identite.json (600) et repris par défaut ensuite.
    - Le nom et le prénom sont obligatoires en exploitation (mesure, -m,
      -t) ; pas pour -l, -r, -s, -d.
    - « Nom : » en tête des mails et des PDF ; affiché par -l.
    - PDF joint aussi au mail de -t.

1.3.0 (2026-12-07)
    - PDF joint aux mails de -m, -d et -d -all (reportlab, paquet Debian
      python3-reportlab ; police DejaVu Sans) : même contenu que le mail,
      avec un graphique d'évolution pour les statistiques. Mail
      multipart/mixed (HTML + PDF).

1.2.0 (2026-12-07)
    - Option -r (et -s -r) : remise à zéro de la série en cours, effacée
      définitivement (ni archive, ni statistiques), après confirmation
      « oui ». Les séries archivées ne sont jamais touchées. Avant : -s -r
      archivait la série de simulation.

1.1.0 (2026-12-07)
    - Option -t : mail (et affichage) des statistiques de toutes les séries
      complètes archivées : par année, par mois, par série, évolution.
      Les séries abandonnées ne sont pas comptées.
    - Option -d -all : démonstration complète (séries inventées sur 18 mois,
      statistiques + détail de la dernière série), jamais enregistrée.

1.0.0 (2026-12-07)
    - Première version : saisie des 18 mesures avec
      contrôle des fenêtres horaires, -h, -V, -s (simulation sans contrôle
      horaire), -l (liste faites / à faire), -m (mail de fin de série),
      -d (démo : série complète simulée, mail et affichage).
"""

import argparse
import base64
import collections
import datetime as dt
import html
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

VERSION = "1.6.0"
SCRIPT_NAME = "tension.sh"


def lire_conf():
    """Fichier KEY=VALEUR (lignes # ignorées) : $TENSION_CONF, /usr/local/etc/tension.conf, /etc/tension.conf."""
    conf = {}
    for f in (os.environ.get("TENSION_CONF"), "/usr/local/etc/tension.conf", "/etc/tension.conf"):
        if f and os.path.isfile(f):
            with open(f) as h:
                for ligne in h:
                    ligne = ligne.strip()
                    if ligne and not ligne.startswith("#") and "=" in ligne:
                        k, v = ligne.split("=", 1)
                        conf[k.strip()] = v.strip().strip('"').strip("'")
            conf["_fichier"] = f
            break
    return conf


CONF = lire_conf()
DATA_DIR = os.environ.get("TENSION_DIR") or CONF.get("DATA_DIR", "/var/lib/tension")
MAIL_TO = os.environ.get("TENSION_MAIL") or CONF.get("MAIL_TO", "root@localhost")
MAIL_FROM = CONF.get("MAIL_FROM", "root@localhost")
SERVEUR = CONF.get("NOM_SERVEUR", os.uname().nodename.split(".")[0])   # nom affiché en pied de page
MAIL_NOM = CONF.get("MAIL_NOM", f"Tension ({SERVEUR})")
SENDMAIL = CONF.get("SENDMAIL", "/usr/sbin/sendmail")

FENETRES = {"matin": (7, 9), "soir": (19, 22)}     # heures [début, fin[
SEUIL_SYS, SEUIL_DIA = 135, 85                     # seuils de l'automesure (HAS)
JOURS, MESURES = 3, 3

# Couleurs du terminal (désactivées si la sortie n'est pas un terminal)
TTY = sys.stdout.isatty()
def c(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else s
VERT, JAUNE, ROUGE, BLEU, GRAS, GRIS = "32", "33", "31", "34", "1", "90"


# ----------------------------------------------------------------------
# Série : 18 créneaux dans l'ordre
# ----------------------------------------------------------------------
def creneaux():
    for j in range(1, JOURS + 1):
        for s in ("matin", "soir"):
            for n in range(1, MESURES + 1):
                yield (j, s, n)

CRENEAUX = list(creneaux())


def maintenant():
    v = os.environ.get("TENSION_MAINTENANT")
    return dt.datetime.fromisoformat(v) if v else dt.datetime.now().replace(microsecond=0)


JOURS_FR = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def jour_fr(d):
    return f"{JOURS_FR[d.weekday()]} {d.strftime('%d/%m')}"


def fenetre_txt(s):
    a, b = FENETRES[s]
    return f"entre {a:02d}h00 et {b - 1:02d}h59"


def libelle(cr):
    j, s, n = cr
    return f"jour {j}, {s}, mesure {n}/3"


class Stockage:
    def __init__(self, base):
        self.base = base
        self.fichier = os.path.join(base, "serie-en-cours.json")
        self.archives = os.path.join(base, "archives")

    def preparer(self):
        os.makedirs(self.archives, mode=0o700, exist_ok=True)
        os.chmod(self.base, 0o700)
        if os.path.isdir(DATA_DIR):
            os.chmod(DATA_DIR, 0o700)       # 1.1.0 : aussi le répertoire racine (créé en 755 par la simulation)

    def lire(self):
        if not os.path.exists(self.fichier):
            return None
        with open(self.fichier) as f:
            return json.load(f)

    def ecrire(self, serie):
        self.preparer()
        tmp = self.fichier + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(serie, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.fichier)

    def archiver(self, serie, etat):
        self.preparer()
        serie["etat"] = etat
        nom = f"serie-{serie['debut']}-{etat}-{maintenant().strftime('%Y%m%d-%H%M%S')}.json"
        dest = os.path.join(self.archives, nom)
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(serie, f, indent=1, ensure_ascii=False)
        os.remove(self.fichier)
        return dest


# ----------------------------------------------------------------------
# Identité (1.4.0) : <données>/identite.json, droits 600
# ----------------------------------------------------------------------
def fichier_identite():
    return os.path.join(DATA_DIR, "identite.json")


def lire_identite():
    try:
        with open(fichier_identite()) as f:
            i = json.load(f)
        if i.get("nom") and i.get("prenom"):
            return i
    except (OSError, ValueError):
        pass
    return None


def lire_naissance(txt):
    """JJ/MM/AAAA (ou - ou .) → date, ou message d'erreur (str)."""
    t = txt.strip().replace("-", "/").replace(".", "/")
    p = t.split("/")
    if len(p) != 3 or not all(x.isdigit() for x in p) or len(p[2]) != 4:
        return "format attendu JJ/MM/AAAA, par exemple 14/07/1960"
    try:
        d = dt.date(int(p[2]), int(p[1]), int(p[0]))
    except ValueError:
        return "cette date n'existe pas"
    auj = maintenant().date()
    if d > auj:
        return "la date est dans le futur"
    if age(d, auj) > 120:
        return "plus de 120 ans : date à vérifier"
    return d


def age(naissance, ref=None):
    ref = ref or maintenant().date()
    return ref.year - naissance.year - ((ref.month, ref.day) < (naissance.month, naissance.day))


def naissance_affiche(i=None, ref=None):
    """« Né(e) le JJ/MM/AAAA · NN ans » ou chaîne vide."""
    i = i or lire_identite()
    if not i or not i.get("naissance"):
        return ""
    n = dt.date.fromisoformat(i["naissance"])
    a = age(n, ref)
    return f"Date de naissance : {n.strftime('%d/%m/%Y')} · Âge : {a} an{'s' if a > 1 else ''}"


def nom_affiche(i=None):
    i = i or lire_identite()
    return f"{i['nom'].upper()} {i['prenom'].upper()}" if i else "(non renseigné)"


def demander_identite():
    actuelle = lire_identite() or {}
    if not sys.stdin.isatty():
        print("-n demande le nom et le prénom au clavier : lance-le depuis un terminal.", file=sys.stderr)
        return 1
    print("Nom et prénom de la personne mesurée" + (" (Entrée = garder la valeur entre crochets)" if actuelle else "") + " :")
    try:
        nom = input(f"  Nom{' [' + actuelle['nom'] + ']' if actuelle else ''} : ").strip() or actuelle.get("nom", "")
        prenom = input(f"  Prénom{' [' + actuelle['prenom'] + ']' if actuelle else ''} : ").strip() or actuelle.get("prenom", "")
        defaut = dt.date.fromisoformat(actuelle["naissance"]).strftime("%d/%m/%Y") if actuelle.get("naissance") else ""
        naissance = None
        for essai in range(3):
            t = input(f"  Date de naissance (JJ/MM/AAAA){' [' + defaut + ']' if defaut else ''} : ").strip() or defaut
            r = lire_naissance(t) if t else "date de naissance obligatoire"
            if isinstance(r, dt.date):
                naissance = r
                break
            print(c(ROUGE, f"    Saisie refusée : {r}."))
        if naissance is None:
            print(c(ROUGE, "Trois saisies refusées : rien n'a été enregistré."))
            return 1
    except EOFError:
        print()
        return 1
    if not nom or not prenom:
        print(c(ROUGE, "Nom et prénom obligatoires : rien n'a été enregistré."))
        return 1
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    tmp = fichier_identite() + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"nom": nom.upper(), "prenom": prenom.upper(), "naissance": naissance.isoformat(),
                   "date": maintenant().isoformat()}, f, ensure_ascii=False)
    os.replace(tmp, fichier_identite())
    print(c(VERT, f"Enregistré : Nom : {nom_affiche()} · {naissance_affiche()}"))
    return 0


def exiger_identite():
    i = lire_identite()
    if i and i.get("naissance"):
        return True
    manque = "Date de naissance non renseignée" if i else "Nom, prénom et date de naissance non renseignés"
    print(c(ROUGE, f"{manque} : lance d'abord « tension.sh -n »."), file=sys.stderr)
    return False


NOM_FOND, NOM_BORD = "#e8f0fe", "#1a56b0"     # encadré bleu clair du nom (1.4.2)


def ligne_nom_html(ref=None):
    nais = naissance_affiche(ref=ref)
    return (f'<div style="background:{NOM_FOND};border:1px solid {NOM_BORD};border-radius:8px;padding:10px 14px;'
            f'margin-bottom:12px;font-size:16px;color:{NOM_BORD}"><b>Nom : {html.escape(nom_affiche())}</b>'
            + (f'<div style="font-size:13px;margin-top:3px">{html.escape(nais)}</div>' if nais else "") + '</div>')


def nouvelle_serie(debut, simulation=False):
    return {"version": VERSION, "debut": debut.isoformat(), "simulation": simulation, "etat": "en cours",
            "mesures": []}


def faits(serie):
    return {(m["jour"], m["seance"], m["n"]) for m in serie["mesures"]}


def prochain(serie):
    f = faits(serie)
    for cr in CRENEAUX:
        if cr not in f:
            return cr
    return None


def date_creneau(serie, cr):
    return dt.date.fromisoformat(serie["debut"]) + dt.timedelta(days=cr[0] - 1)


def bornes(serie, cr):
    d = date_creneau(serie, cr)
    a, b = FENETRES[cr[1]]
    return dt.datetime.combine(d, dt.time(a)), dt.datetime.combine(d, dt.time(b))


def seance_de(heure):
    for s, (a, b) in FENETRES.items():
        if a <= heure.hour < b:
            return s
    return None


# ----------------------------------------------------------------------
# Saisie
# ----------------------------------------------------------------------
def valider(sys_, dia, pouls):
    err = []
    if not 60 <= sys_ <= 260:
        err.append("systolique hors de 60-260")
    if not 30 <= dia <= 160:
        err.append("diastolique hors de 30-160")
    if dia >= sys_:
        err.append("la diastolique doit être inférieure à la systolique")
    if pouls is not None and not 30 <= pouls <= 220:
        err.append("pouls hors de 30-220")
    return err


def saisir(valeurs):
    """valeurs = liste d'arguments (sys dia [pouls]) ou vide → saisie interactive."""
    while True:
        if valeurs:
            brut = " ".join(valeurs)
        else:
            try:
                brut = input("  Saisir systolique diastolique pouls (ex. 128 82 70, pouls facultatif) : ")
            except EOFError:
                print()
                sys.exit(1)
        p = brut.replace("/", " ").replace(",", " ").split()
        try:
            nums = [int(x) for x in p]
        except ValueError:
            nums = []
        if len(nums) not in (2, 3):
            msg = ["saisir 2 ou 3 nombres entiers"]
        else:
            msg = valider(nums[0], nums[1], nums[2] if len(nums) == 3 else None)
        if not msg:
            return nums[0], nums[1], (nums[2] if len(nums) == 3 else None)
        print(c(ROUGE, "  Saisie refusée : " + " ; ".join(msg)))
        if valeurs:
            sys.exit(2)


# ----------------------------------------------------------------------
# Calculs
# ----------------------------------------------------------------------
def moyenne(ms, cle):
    v = [m[cle] for m in ms if m.get(cle) is not None]
    return round(sum(v) / len(v), 1) if v else None


def moyennes(serie):
    ms = serie["mesures"]
    r = {"total": ms, "matin": [m for m in ms if m["seance"] == "matin"],
         "soir": [m for m in ms if m["seance"] == "soir"]}
    for j in range(1, JOURS + 1):
        r[f"jour{j}"] = [m for m in ms if m["jour"] == j]
        for s in ("matin", "soir"):
            r[f"jour{j}-{s}"] = [m for m in ms if m["jour"] == j and m["seance"] == s]
    return {k: (moyenne(v, "sys"), moyenne(v, "dia"), moyenne(v, "pouls"), len(v)) for k, v in r.items()}


def niveau(s, d):
    """vert : sous les seuils ; jaune : à moins de 5 mmHg du seuil ; rouge : seuil atteint."""
    if s is None or d is None:
        return "gris"
    if s >= SEUIL_SYS or d >= SEUIL_DIA:
        return "rouge"
    if s >= SEUIL_SYS - 5 or d >= SEUIL_DIA - 5:
        return "jaune"
    return "vert"


def fmt(v):
    if v is None:
        return "—"
    return f"{v:.1f}".replace(".", ",") if isinstance(v, float) and v != int(v) else f"{int(v)}"


# ----------------------------------------------------------------------
# Affichage CLI
# ----------------------------------------------------------------------
COUL_CLI = {"vert": VERT, "jaune": JAUNE, "rouge": ROUGE, "gris": GRIS}


def afficher_liste(serie, simulation, demo=False):
    if not demo:
        nais = naissance_affiche()
        print(c(GRAS, f"Nom : {nom_affiche()}") + (f" · {nais}" if nais else ""))
    if not serie:
        print("Aucune série en cours. La première mesure se fait le matin, " + fenetre_txt("matin") + ".")
        return
    f = {(m["jour"], m["seance"], m["n"]): m for m in serie["mesures"]}
    debut = dt.date.fromisoformat(serie["debut"])
    print(c(GRAS, f"Série commencée le {debut.strftime('%d/%m/%Y')}"
            + (" (DÉMO)" if demo else " (SIMULATION)" if simulation else "") + f" : {len(f)}/18 mesures faites"))
    print(f"  {'Jour':<14} {'Séance':<7} {'N°':<3} {'Heure':<17} {'Sys':>4} {'Dia':>4} {'Pouls':>5}")
    nxt = prochain(serie)
    for cr in CRENEAUX:
        j, s, n = cr
        jour = f"{j} ({jour_fr(debut + dt.timedelta(days=j - 1))})"
        if cr in f:
            m = f[cr]
            h = dt.datetime.fromisoformat(m["date"]).strftime("%d/%m %H:%M:%S")
            col = COUL_CLI[niveau(m["sys"], m["dia"])]
            print(f"  {jour:<14} {s:<7} {n:<3} {h:<17} " + c(col, f"{m['sys']:>4} {m['dia']:>4}") + f" {fmt(m.get('pouls')):>5}")
        else:
            mark = c(BLEU, "← prochaine") if cr == nxt else ""
            print(c(GRIS, f"  {jour:<14} {s:<7} {n:<3} à faire, {fenetre_txt(s)}") + " " + mark)


def afficher_moyennes(serie):
    mo = moyennes(serie)
    print(c(GRAS, "\nMoyennes (sys / dia / pouls) — seuil de l'automesure : 135/85 mmHg"))
    lignes = []
    for j in range(1, JOURS + 1):
        for k, lab in ((f"jour{j}-matin", f"Jour {j} matin"), (f"jour{j}-soir", f"Jour {j} soir"), (f"jour{j}", f"Jour {j}")):
            lignes.append((lab, mo[k]))
    lignes += [("Tous les matins", mo["matin"]), ("Tous les soirs", mo["soir"]), ("MOYENNE TOTALE", mo["total"])]
    for lab, (s, d, p, n) in lignes:
        col = COUL_CLI[niveau(s, d)]
        txt = f"  {lab:<16} " + c(col, f"{fmt(s):>6} / {fmt(d):<6}") + f" pouls {fmt(p):>5}   ({n} mesures)"
        print(c(GRAS, txt) if lab.startswith("MOYENNE") else txt)
    s, d, _, n = mo["total"]
    if n:
        niv = niveau(s, d)
        msg = {"vert": "sous le seuil de 135/85", "jaune": "proche du seuil de 135/85",
               "rouge": "au-dessus du seuil de 135/85"}[niv]
        print(c(COUL_CLI[niv], f"\n  Moyenne totale {fmt(s)}/{fmt(d)} : {msg}. À montrer au médecin avec le relevé complet."))


# ----------------------------------------------------------------------
# Mail HTML
# ----------------------------------------------------------------------
COUL = {"vert": ("#e6f4ea", "#1e7e34"), "jaune": ("#fff8e1", "#8a6d00"), "rouge": ("#fdecea", "#b3261e"),
        "gris": ("#f1f3f4", "#5f6368")}
TD = 'style="padding:5px 8px;border-bottom:1px solid #e0e0e0;text-align:center"'
TDL = 'style="padding:5px 8px;border-bottom:1px solid #e0e0e0;text-align:left"'
TH = 'style="padding:6px 8px;background:#eef2f7;color:#1f3a5f;border-bottom:2px solid #c5d0de;text-align:center"'


def cell_tension(s, d, gras=False):
    bg, fg = COUL[niveau(s, d)]
    w = "bold" if gras else "normal"
    return (f'<td style="padding:5px 8px;border-bottom:1px solid #e0e0e0;text-align:center;background:{bg};'
            f'color:{fg};font-weight:{w}">{fmt(s)} / {fmt(d)}</td>')


def html_rapport(serie, demo=False, simulation=False):
    mo = moyennes(serie)
    debut = dt.date.fromisoformat(serie["debut"])
    fin = debut + dt.timedelta(days=JOURS - 1)
    s, d, p, n = mo["total"]
    niv = niveau(s, d)
    bg, fg = COUL[niv]
    verdict = {"vert": "Moyenne sous le seuil de 135/85 mmHg", "jaune": "Moyenne proche du seuil de 135/85 mmHg",
               "rouge": "Moyenne au-dessus du seuil de 135/85 mmHg", "gris": "Pas de mesure"}[niv]
    tag = " — DÉMONSTRATION (valeurs inventées)" if demo else (" — SIMULATION" if simulation else "")
    H = ['<div style="font-family:Arial,Helvetica,sans-serif;background:#f4f6f9;padding:16px">',
         '<div style="max-width:760px;margin:auto;background:#ffffff;border:1px solid #d6dbe3;border-radius:8px;overflow:hidden">',
         '<div style="background:#2f5d8a;color:#ffffff;padding:14px 18px">'
         f'<div style="font-size:20px;font-weight:bold">Automesure de la tension{html.escape(tag)}</div>'
         f'<div style="font-size:12px;opacity:.9">Du {debut.strftime("%d/%m/%Y")} au {fin.strftime("%d/%m/%Y")} · '
         f'règle des 3 : 3 mesures matin et soir pendant 3 jours · {n}/18 mesures</div></div>',
         '<div style="padding:14px 18px;color:#202124;font-size:13px">' + ligne_nom_html(debut)]
    if demo:
        H.append('<div style="background:#fff8e1;border:1px solid #8a6d00;color:#8a6d00;border-radius:6px;padding:8px 12px;'
                 'margin-bottom:12px"><b>Démonstration :</b> les valeurs sont tirées au hasard pour montrer le rendu. '
                 'Aucune vraie série n\'a été modifiée.</div>')
    # Bandeau résultat
    H.append(f'<div style="background:{bg};border:1px solid {fg};border-radius:8px;padding:12px 14px;margin-bottom:14px">'
             f'<div style="font-size:13px;color:{fg}">Moyenne totale (systolique / diastolique)</div>'
             f'<div style="font-size:30px;font-weight:bold;color:{fg}">{fmt(s)} / {fmt(d)} <span style="font-size:14px">mmHg</span></div>'
             f'<div style="font-size:13px;color:{fg}"><b>{verdict}</b> · pouls moyen {fmt(p)} /min</div></div>')
    # Moyennes matin / soir / jour
    H.append('<h2 style="color:#1f3a5f;font-size:16px;margin:8px 0 6px">Moyennes</h2>')
    H.append('<table style="border-collapse:collapse;width:100%;font-size:13px;margin-bottom:14px">'
             f'<tr><th {TH} style="text-align:left"></th><th {TH}>Matin</th><th {TH}>Soir</th><th {TH}>Journée</th><th {TH}>Pouls (jour)</th></tr>')
    for j in range(1, JOURS + 1):
        dj = (debut + dt.timedelta(days=j - 1)).strftime("%d/%m")
        a, b, cc = mo[f"jour{j}-matin"], mo[f"jour{j}-soir"], mo[f"jour{j}"]
        H.append(f'<tr><td {TDL}><b>Jour {j}</b> <span style="color:#5f6368">({dj})</span></td>'
                 + cell_tension(a[0], a[1]) + cell_tension(b[0], b[1]) + cell_tension(cc[0], cc[1], True)
                 + f'<td {TD}>{fmt(cc[2])}</td></tr>')
    a, b = mo["matin"], mo["soir"]
    H.append(f'<tr style="border-top:2px solid #c5d0de"><td {TDL}><b>3 jours</b></td>' + cell_tension(a[0], a[1], True)
             + cell_tension(b[0], b[1], True) + cell_tension(s, d, True) + f'<td {TD}><b>{fmt(p)}</b></td></tr></table>')
    # Toutes les mesures
    H.append('<h2 style="color:#1f3a5f;font-size:16px;margin:8px 0 6px">Toutes les mesures</h2>')
    H.append('<table style="border-collapse:collapse;width:100%;font-size:12px;margin-bottom:14px">'
             f'<tr><th {TH}>Jour</th><th {TH}>Séance</th><th {TH}>N°</th><th {TH}>Heure</th><th {TH}>Sys / Dia</th><th {TH}>Pouls</th></tr>')
    f = {(m["jour"], m["seance"], m["n"]): m for m in serie["mesures"]}
    for cr in CRENEAUX:
        j, se, k = cr
        fond = "#ffffff" if se == "matin" else "#f8f9fb"
        if cr in f:
            m = f[cr]
            h = dt.datetime.fromisoformat(m["date"]).strftime("%d/%m %H:%M")
            H.append(f'<tr style="background:{fond}"><td {TD}>{j}</td><td {TD}>{se}</td><td {TD}>{k}</td><td {TD}>{h}</td>'
                     + cell_tension(m["sys"], m["dia"]) + f'<td {TD}>{fmt(m.get("pouls"))}</td></tr>')
        else:
            H.append(f'<tr style="background:{fond};color:#80868b"><td {TD}>{j}</td><td {TD}>{se}</td><td {TD}>{k}</td>'
                     f'<td {TD} colspan="3">non faite</td></tr>')
    H.append("</table>")
    # Légende
    H.append('<div style="font-size:12px;color:#3c4043;line-height:1.6">'
             + " &nbsp; ".join(
                 f'<span style="background:{COUL[k][0]};color:{COUL[k][1]};border:1px solid {COUL[k][1]};border-radius:10px;padding:1px 8px">{t}</span>'
                 for k, t in (("vert", "sous 130/80"), ("jaune", "130-134 / 80-84"), ("rouge", "135/85 et plus")))
             + '<br>Seuil de l\'automesure (HAS, SFHTA) : moyenne ≥ 135/85 mmHg. Ce relevé n\'est pas un diagnostic : '
               'il est à montrer au médecin, avec toutes les mesures.</div>')
    H.append(f'<div style="font-size:11px;color:#80868b;border-top:1px solid #e0e0e0;margin-top:12px;padding-top:6px">'
             f'Généré par {SCRIPT_NAME} version {VERSION} sur {SERVEUR}, le '
             f'{dt.datetime.now().strftime("%d/%m/%Y à %H:%M")}.</div>')
    H.append("</div></div></div>")
    return "\n".join(H)


def envoyer_mail(serie, demo=False, simulation=False):
    corps = html_rapport(serie, demo, simulation)
    s, d, _, _ = moyennes(serie)["total"]
    debut = dt.date.fromisoformat(serie["debut"]).strftime("%d/%m/%Y")
    pre = "[DÉMO] " if demo else ("[SIMULATION] " if simulation else "")
    nom = f"{'demo-' if demo else ''}tension-serie-{serie['debut']}.pdf"
    return envoyer(corps, f"{pre}Tension : moyenne {fmt(s)}/{fmt(d)} sur 3 jours (série du {debut})",
                   pdf=pdf_document([lambda: pdf_serie(serie, demo, simulation)]), nom_pdf=nom)


def envoyer(corps, sujet, pdf=None, nom_pdf=None):
    sujet_enc = "=?UTF-8?B?" + base64.b64encode(sujet.encode()).decode() + "?="
    b64 = base64.encodebytes(corps.encode()).decode()
    if pdf is None:
        msg = (f"From: {MAIL_NOM} <{MAIL_FROM}>\nTo: {MAIL_TO}\nSubject: {sujet_enc}\nMIME-Version: 1.0\n"
               f"Content-Type: text/html; charset=UTF-8\nContent-Transfer-Encoding: base64\n\n{b64}")
    else:
        fr_ = "=_tension_" + base64.b16encode(os.urandom(8)).decode()
        msg = (f"From: {MAIL_NOM} <{MAIL_FROM}>\nTo: {MAIL_TO}\nSubject: {sujet_enc}\nMIME-Version: 1.0\n"
               f'Content-Type: multipart/mixed; boundary="{fr_}"\n\nCeci est un message MIME.\n\n'
               f"--{fr_}\nContent-Type: text/html; charset=UTF-8\nContent-Transfer-Encoding: base64\n\n{b64}\n"
               f'--{fr_}\nContent-Type: application/pdf; name="{nom_pdf}"\nContent-Transfer-Encoding: base64\n'
               f'Content-Disposition: attachment; filename="{nom_pdf}"\n\n'
               f"{base64.encodebytes(pdf).decode()}\n--{fr_}--\n")
    r = subprocess.run([SENDMAIL, "-t", "-f", MAIL_FROM], input=msg.encode(), capture_output=True)
    if r.returncode == 0:
        print(c(VERT, f"Mail envoyé à {MAIL_TO} : {sujet}") + (f" (PDF joint : {nom_pdf}, {len(pdf) // 1024} Ko)" if pdf else ""))
    else:
        print(c(ROUGE, f"Échec de l'envoi du mail (code {r.returncode}) : {r.stderr.decode().strip()}"))
    return r.returncode == 0


# ----------------------------------------------------------------------
# PDF (1.3.0) : reportlab (paquet python3-reportlab), police DejaVu Sans
# ----------------------------------------------------------------------
def _pdf_env():
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak,
                                    KeepTogether)
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
        f, fb = "DejaVu", "DejaVu-Bold"
    except Exception:
        f, fb = "Helvetica", "Helvetica-Bold"
    E = dict(colors=colors, A4=A4, mm=mm, Paragraph=Paragraph, Spacer=Spacer, Table=Table, TableStyle=TableStyle,
             PageBreak=PageBreak, KeepTogether=KeepTogether, F=f, FB=fb)
    E["st"] = {
        "titre": ParagraphStyle("t", fontName=fb, fontSize=17, textColor=colors.white, leading=21),
        "sous": ParagraphStyle("s", fontName=f, fontSize=9, textColor=colors.white, leading=12),
        "h2": ParagraphStyle("h", fontName=fb, fontSize=12, textColor=colors.HexColor("#1f3a5f"), spaceBefore=8, spaceAfter=4),
        "txt": ParagraphStyle("x", fontName=f, fontSize=9, leading=12, textColor=colors.HexColor("#202124")),
        "pied": ParagraphStyle("p", fontName=f, fontSize=7.5, textColor=colors.HexColor("#80868b")),
    }
    return E


def _pdf_nom(E, ref=None):
    from reportlab.lib.styles import ParagraphStyle
    st = ParagraphStyle("n", fontName=E["FB"], fontSize=13, leading=17, textColor=E["colors"].HexColor(NOM_BORD))
    st2 = ParagraphStyle("n2", fontName=E["F"], fontSize=10, leading=13, textColor=E["colors"].HexColor(NOM_BORD))
    lignes = [[E["Paragraph"](f"Nom : {html.escape(nom_affiche())}", st)]]
    nais = naissance_affiche(ref=ref)
    if nais:
        lignes.append([E["Paragraph"](html.escape(nais), st2)])
    T = E["Table"](lignes, colWidths=[180 * E["mm"]])
    T.setStyle(E["TableStyle"]([("BACKGROUND", (0, 0), (-1, -1), E["colors"].HexColor(NOM_FOND)),
                                ("BOX", (0, 0), (-1, -1), 0.8, E["colors"].HexColor(NOM_BORD)),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return T


def _pdf_bandeau(E, titre, sous):
    T = E["Table"]([[E["Paragraph"](html.escape(titre), E["st"]["titre"])], [E["Paragraph"](html.escape(sous), E["st"]["sous"])]],
                   colWidths=[180 * E["mm"]])
    T.setStyle(E["TableStyle"]([("BACKGROUND", (0, 0), (-1, -1), E["colors"].HexColor("#2f5d8a")),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, 0), 9),
                                ("BOTTOMPADDING", (0, -1), (-1, -1), 9)]))
    return T


def _pdf_encadre(E, niv, lignes):
    bg, fg = COUL[niv]
    P = [E["Paragraph"](f'<font color="{fg}">{t}</font>',
                        E["st"]["txt"] if i else ParagraphStyle_big(E)) for i, t in enumerate(lignes)]
    T = E["Table"]([[p] for p in P], colWidths=[180 * E["mm"]])
    T.setStyle(E["TableStyle"]([("BACKGROUND", (0, 0), (-1, -1), E["colors"].HexColor(bg)),
                                ("BOX", (0, 0), (-1, -1), 0.8, E["colors"].HexColor(fg)),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return T


def ParagraphStyle_big(E):
    from reportlab.lib.styles import ParagraphStyle
    return ParagraphStyle("b", fontName=E["FB"], fontSize=15, leading=19)


def _pdf_tableau(E, entete, lignes, largeurs, couleurs=None, gras_derniere=False):
    """couleurs : liste (ligne, colonne, niveau) pour colorer des cellules de tension."""
    data = [entete] + lignes
    T = E["Table"](data, colWidths=[w * E["mm"] for w in largeurs], repeatRows=1)
    sty = [("FONTNAME", (0, 0), (-1, -1), E["F"]), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
           ("FONTNAME", (0, 0), (-1, 0), E["FB"]), ("TEXTCOLOR", (0, 0), (-1, 0), E["colors"].HexColor("#1f3a5f")),
           ("BACKGROUND", (0, 0), (-1, 0), E["colors"].HexColor("#eef2f7")),
           ("LINEBELOW", (0, 0), (-1, 0), 1, E["colors"].HexColor("#c5d0de")),
           ("LINEBELOW", (0, 1), (-1, -1), 0.3, E["colors"].HexColor("#e0e0e0")),
           ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if gras_derniere:
        sty += [("FONTNAME", (0, -1), (-1, -1), E["FB"]), ("LINEABOVE", (0, -1), (-1, -1), 1, E["colors"].HexColor("#c5d0de"))]
    for (l, col, niv) in couleurs or []:
        bg, fg = COUL[niv]
        sty += [("BACKGROUND", (col, l + 1), (col, l + 1), E["colors"].HexColor(bg)),
                ("TEXTCOLOR", (col, l + 1), (col, l + 1), E["colors"].HexColor(fg))]
    T.setStyle(E["TableStyle"](sty))
    return T


def _pdf_legende(E):
    return E["Paragraph"]('<font color="#1e7e34">■ sous 130/80</font> &nbsp; <font color="#8a6d00">■ 130-134 / 80-84</font> &nbsp; '
                          '<font color="#b3261e">■ 135/85 et plus</font><br/>Seuil de l\'automesure (HAS, SFHTA) : moyenne ≥ 135/85 mmHg. '
                          'Ce relevé n\'est pas un diagnostic : à montrer au médecin, avec toutes les mesures.', E["st"]["txt"])


def pdf_serie(serie, demo=False, simulation=False):
    E = _pdf_env()
    mo = moyennes(serie)
    debut = dt.date.fromisoformat(serie["debut"])
    fin = debut + dt.timedelta(days=JOURS - 1)
    s, d, p, n = mo["total"]
    niv = niveau(s, d)
    tag = " — DÉMONSTRATION" if demo else (" — SIMULATION" if simulation else "")
    out = [_pdf_bandeau(E, f"Automesure de la tension{tag}",
                        f"Du {debut.strftime('%d/%m/%Y')} au {fin.strftime('%d/%m/%Y')} · règle des 3 : 3 mesures matin et soir pendant 3 jours · {n}/18 mesures"),
           E["Spacer"](1, 8), _pdf_nom(E, debut), E["Spacer"](1, 8)]
    if demo:
        out += [E["Paragraph"]('<font color="#8a6d00"><b>Démonstration :</b> valeurs inventées, jamais enregistrées.</font>', E["st"]["txt"]), E["Spacer"](1, 6)]
    verdict = {"vert": "Moyenne sous le seuil de 135/85 mmHg", "jaune": "Moyenne proche du seuil de 135/85 mmHg",
               "rouge": "Moyenne au-dessus du seuil de 135/85 mmHg", "gris": "Pas de mesure"}[niv]
    out += [_pdf_encadre(E, niv, [f"Moyenne totale : {fmt(s)} / {fmt(d)} mmHg", f"<b>{verdict}</b> · pouls moyen {fmt(p)} /min"]),
            E["Paragraph"]("Moyennes", E["st"]["h2"])]
    lignes, cols = [], []
    for j in range(1, JOURS + 1):
        a, b, cc = mo[f"jour{j}-matin"], mo[f"jour{j}-soir"], mo[f"jour{j}"]
        i = len(lignes)
        lignes.append([f"Jour {j} ({jour_fr(debut + dt.timedelta(days=j - 1))})", f"{fmt(a[0])} / {fmt(a[1])}",
                       f"{fmt(b[0])} / {fmt(b[1])}", f"{fmt(cc[0])} / {fmt(cc[1])}", fmt(cc[2])])
        cols += [(i, 1, niveau(a[0], a[1])), (i, 2, niveau(b[0], b[1])), (i, 3, niveau(cc[0], cc[1]))]
    a, b = mo["matin"], mo["soir"]
    i = len(lignes)
    lignes.append(["3 jours", f"{fmt(a[0])} / {fmt(a[1])}", f"{fmt(b[0])} / {fmt(b[1])}", f"{fmt(s)} / {fmt(d)}", fmt(p)])
    cols += [(i, 1, niveau(a[0], a[1])), (i, 2, niveau(b[0], b[1])), (i, 3, niv)]
    out.append(_pdf_tableau(E, ["", "Matin", "Soir", "Journée", "Pouls"], lignes, [44, 34, 34, 34, 24], cols, True))
    out.append(E["Paragraph"]("Toutes les mesures", E["st"]["h2"]))
    f = {(m["jour"], m["seance"], m["n"]): m for m in serie["mesures"]}
    lignes, cols = [], []
    for cr in CRENEAUX:
        j, se, k = cr
        if cr in f:
            m = f[cr]
            cols.append((len(lignes), 4, niveau(m["sys"], m["dia"])))
            lignes.append([str(j), se, str(k), dt.datetime.fromisoformat(m["date"]).strftime("%d/%m %H:%M"),
                           f"{m['sys']} / {m['dia']}", fmt(m.get("pouls"))])
        else:
            lignes.append([str(j), se, str(k), "non faite", "", ""])
    out += [_pdf_tableau(E, ["Jour", "Séance", "N°", "Heure", "Sys / Dia", "Pouls"], lignes, [18, 24, 14, 40, 40, 24], cols),
            E["Spacer"](1, 8), _pdf_legende(E)]
    return out


def _pdf_graphique(E, series_stats):
    from reportlab.graphics.shapes import Drawing, Line, String
    from reportlab.graphics.charts.lineplots import LinePlot
    from reportlab.graphics.widgets.markers import makeMarker
    col = E["colors"]
    D = Drawing(180 * E["mm"], 62 * E["mm"])
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 30, 20, 180 * E["mm"] - 45, 62 * E["mm"] - 35
    pts_s = [(i, a["sys"]) for i, (_, a) in enumerate(series_stats)]
    pts_d = [(i, a["dia"]) for i, (_, a) in enumerate(series_stats)]
    lp.data = [pts_s, pts_d]
    lp.lines[0].strokeColor, lp.lines[1].strokeColor = col.HexColor("#2f5d8a"), col.HexColor("#7a9cc6")
    for k in (0, 1):
        lp.lines[k].strokeWidth = 1.5
        lp.lines[k].symbol = makeMarker("FilledCircle", size=3)
    lo = min(min(v for _, v in pts_d) - 5, 70)
    hi = max(max(v for _, v in pts_s) + 5, 145)
    lp.yValueAxis.valueMin, lp.yValueAxis.valueMax = lo, hi
    lp.yValueAxis.labels.fontName = lp.xValueAxis.labels.fontName = E["F"]
    lp.yValueAxis.labels.fontSize = lp.xValueAxis.labels.fontSize = 7
    lp.xValueAxis.valueMin, lp.xValueAxis.valueMax = -0.5, len(pts_s) - 0.5
    lp.xValueAxis.valueSteps = list(range(len(pts_s)))
    labels = [dt.date.fromisoformat(s["debut"]).strftime("%m/%y") for s, _ in series_stats]
    lp.xValueAxis.labelTextFormat = lambda v: labels[int(v)] if 0 <= int(v) < len(labels) else ""
    D.add(lp)
    for seuil, lab in ((SEUIL_SYS, "135"), (SEUIL_DIA, "85")):
        y = lp.y + (seuil - lo) * lp.height / (hi - lo)
        D.add(Line(lp.x, y, lp.x + lp.width, y, strokeColor=col.HexColor("#b3261e"), strokeDashArray=[3, 2], strokeWidth=0.8))
        D.add(String(lp.x + lp.width + 2, y - 3, lab, fontName=E["F"], fontSize=7, fillColor=col.HexColor("#b3261e")))
    D.add(String(lp.x, 62 * E["mm"] - 10, "Systolique (foncé) et diastolique (clair) moyennes par série — seuils en rouge",
                 fontName=E["F"], fontSize=7.5, fillColor=col.HexColor("#5f6368")))
    return D


def pdf_stats(series, demo=False, simulation=False):
    E = _pdf_env()
    st_ = statistiques(series)
    g = st_["global"]
    d0, d1 = (dt.date.fromisoformat(series[i]["debut"]).strftime("%d/%m/%Y") for i in (0, -1))
    tag = " — DÉMONSTRATION" if demo else (" — SIMULATION" if simulation else "")
    niv = niveau(g["sys"], g["dia"])
    out = [_pdf_bandeau(E, f"Tension : statistiques{tag}",
                        f"{len(series)} série(s) complète(s) de 18 mesures · {g['n']} mesures · du {d0} au {d1}"), E["Spacer"](1, 8),
           _pdf_nom(E), E["Spacer"](1, 8)]
    if demo:
        out += [E["Paragraph"]('<font color="#8a6d00"><b>Démonstration :</b> séries et mesures inventées, jamais enregistrées.</font>', E["st"]["txt"]), E["Spacer"](1, 6)]
    der = st_["series"][-1][1]
    out.append(_pdf_encadre(E, niv, [f"Moyenne générale : {fmt(g['sys'])} / {fmt(g['dia'])} mmHg",
               f"Dernière série {fmt(der['sys'])}/{fmt(der['dia'])} · séries ≥ 135/85 : {st_['au_dessus']}/{len(series)} · "
               f"pouls moyen {fmt(g['pouls'])} · matins {fmt(g['matin'][0])}/{fmt(g['matin'][1])} · soirs {fmt(g['soir'][0])}/{fmt(g['soir'][1])}"]))
    if len(series) > 1:
        out += [E["Paragraph"]("Évolution", E["st"]["h2"]), _pdf_graphique(E, st_["series"])]

    def tab(titre, lignes_, lab):
        L, C = [], []
        for k, n_, a in lignes_:
            i = len(L)
            L.append([lab(k), str(n_), f"{fmt(a['matin'][0])} / {fmt(a['matin'][1])}", f"{fmt(a['soir'][0])} / {fmt(a['soir'][1])}",
                      f"{fmt(a['sys'])} / {fmt(a['dia'])}", fmt(a["pouls"]), f"{a['min'][0]} – {a['max'][0]}"])
            C += [(i, 2, niveau(*a["matin"])), (i, 3, niveau(*a["soir"])), (i, 4, niveau(a["sys"], a["dia"]))]
        return [E["Paragraph"](titre, E["st"]["h2"]),
                _pdf_tableau(E, ["", "Séries", "Matin", "Soir", "Moyenne", "Pouls", "Min – max sys"], L, [34, 14, 28, 28, 28, 16, 28], C)]
    out += tab("Par année", st_["an"], str)
    out += tab("Par mois", st_["mois"], lambda k: f"{MOIS_FR[k[1] - 1].capitalize()} {k[0]}")
    L, C = [], []
    for s_, a in st_["series"]:
        i = len(L)
        L.append([dt.date.fromisoformat(s_["debut"]).strftime("%d/%m/%Y"), f"{fmt(a['matin'][0])} / {fmt(a['matin'][1])}",
                  f"{fmt(a['soir'][0])} / {fmt(a['soir'][1])}", f"{fmt(a['sys'])} / {fmt(a['dia'])}", fmt(a["pouls"])])
        C += [(i, 1, niveau(*a["matin"])), (i, 2, niveau(*a["soir"])), (i, 3, niveau(a["sys"], a["dia"]))]
    out += [E["Paragraph"]("Par série", E["st"]["h2"]),
            _pdf_tableau(E, ["Début", "Matin", "Soir", "Moyenne", "Pouls"], L, [34, 34, 34, 34, 24], C),
            E["Spacer"](1, 8), _pdf_legende(E)]
    return out


def pdf_document(parties):
    """parties : fonctions renvoyant des listes de flowables ; une page par partie. Renvoie les octets du PDF,
    ou None si reportlab n'est pas installé (le mail part alors sans pièce jointe)."""
    try:
        import reportlab  # noqa: F401
    except ImportError:
        print(c(JAUNE, "reportlab absent (paquet python3-reportlab) : mail envoyé sans PDF."))
        return None
    import io
    E = _pdf_env()
    buf = io.BytesIO()

    def pied(canvas, doc):
        canvas.saveState()
        canvas.setFont(E["F"], 7)
        canvas.setFillColor(E["colors"].HexColor("#80868b"))
        canvas.drawString(15 * E["mm"], 10 * E["mm"], f"{SCRIPT_NAME} {VERSION} · {SERVEUR} · "
                          f"{dt.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(195 * E["mm"], 10 * E["mm"], f"page {doc.page}")
        canvas.restoreState()

    doc = E["A4"]
    from reportlab.platypus import SimpleDocTemplate
    d = SimpleDocTemplate(buf, pagesize=doc, leftMargin=15 * E["mm"], rightMargin=15 * E["mm"],
                          topMargin=14 * E["mm"], bottomMargin=16 * E["mm"], title="Automesure de la tension",
                          author=SCRIPT_NAME)
    flow = []
    for i, f in enumerate(parties):
        if i:
            flow.append(E["PageBreak"]())
        flow += f()
    d.build(flow, onFirstPage=pied, onLaterPages=pied)
    return buf.getvalue()


# ----------------------------------------------------------------------
# Actions
# ----------------------------------------------------------------------
def rappel_restant(serie):
    reste = [cr for cr in CRENEAUX if cr not in faits(serie)]
    if not reste:
        print(c(VERT, "Série complète : les 18 mesures sont faites."))
        return
    seances = []
    for cr in reste:
        k = (cr[0], cr[1])
        if k not in seances:
            seances.append(k)
    debut = dt.date.fromisoformat(serie["debut"])
    txt = ", ".join(f"jour {j} {s} ({(debut + dt.timedelta(days=j - 1)).strftime('%d/%m')}, "
                    f"{sum(1 for r in reste if (r[0], r[1]) == (j, s))} mesure(s))" for j, s in seances)
    print(f"Reste {len(reste)} mesure(s) : {txt}.")


def enregistrer(st, valeurs, simulation):
    now = maintenant()
    serie = st.lire()
    a_archiver = []     # archivage fait seulement après une saisie valide
    if serie is not None and prochain(serie) is None:
        print("La série précédente est complète : elle sera archivée et une nouvelle série commence.")
        a_archiver.append((serie, "terminee"))
        serie = None
    if serie is None:
        if not simulation and seance_de(now) != "matin":
            print(c(ROUGE, f"La première mesure de la série doit être faite le matin, {fenetre_txt('matin')}.")
                  + f"\nIl est {now.strftime('%H:%M')} : relance le script demain matin.")
            return 3
        serie = nouvelle_serie(now.date(), simulation)
        print(c(GRAS, f"Nouvelle série : jour 1 = {now.strftime('%d/%m/%Y')}" + (" (SIMULATION)" if simulation else "")))
    cr = prochain(serie)
    if not simulation:
        a, b = bornes(serie, cr)
        if now >= b:
            # Séance manquée : la série recommence
            print(c(ROUGE, f"Séance manquée : {libelle(cr)} devait être faite le {a.strftime('%d/%m')} {fenetre_txt(cr[1])}."))
            print("La série est abandonnée (archivée) et recommence.")
            if seance_de(now) == "matin":
                a_archiver.append((serie, "abandonnee"))
                serie = nouvelle_serie(now.date())
                cr = prochain(serie)
                print(c(GRAS, f"Nouvelle série : jour 1 = {now.strftime('%d/%m/%Y')}"))
            else:
                st.archiver(serie, "abandonnee")
                print(f"La nouvelle série commencera par une mesure du matin, {fenetre_txt('matin')}.")
                return 3
        elif now < a:
            print(c(JAUNE, f"Trop tôt : la prochaine mesure ({libelle(cr)}) se fait le {a.strftime('%d/%m')} {fenetre_txt(cr[1])}."))
            print(f"Il est {now.strftime('%d/%m %H:%M')}.")
            return 3
    # Avertissement d'intervalle
    prec = [m for m in serie["mesures"] if m["jour"] == cr[0] and m["seance"] == cr[1]]
    if prec and not simulation:
        ecart = (now - dt.datetime.fromisoformat(prec[-1]["date"])).total_seconds()
        if ecart < 60:
            print(c(JAUNE, f"Attention : {int(ecart)} s depuis la mesure précédente ; il est conseillé d'attendre 1 à 2 minutes."))
    print(c(BLEU, f"Mesure du {cr[1].upper()} — {libelle(cr)}"))
    sy, di, po = saisir(valeurs)
    for ancienne, etat in a_archiver:
        print(f"Archivée : {st.archiver(ancienne, etat)}")
    serie["mesures"].append({"jour": cr[0], "seance": cr[1], "n": cr[2], "date": now.isoformat(),
                             "sys": sy, "dia": di, "pouls": po})
    st.ecrire(serie)
    col = COUL_CLI[niveau(sy, di)]
    print("Enregistré : " + c(col, f"{sy}/{di}") + (f", pouls {po}" if po else "") + f" ({libelle(cr)}).")
    rappel_restant(serie)
    if prochain(serie) is None:
        print(c(GRAS, "\nSérie terminée."))
        afficher_moyennes(serie)
        print("\nLance « tension.sh -m » pour recevoir le mail avec toutes les mesures et les moyennes.")
    return 0


def remise_a_zero(st, simulation=False):
    """1.2.0 : efface DÉFINITIVEMENT la série en cours (ni archive, ni statistiques), après confirmation."""
    nom = "de simulation " if simulation else ""
    serie = st.lire()
    if not serie:
        print(f"Pas de série {nom}en cours : rien à effacer (les séries archivées ne sont jamais touchées).")
        return 0
    n = len(serie["mesures"])
    debut = dt.date.fromisoformat(serie["debut"]).strftime("%d/%m/%Y")
    print(c(ROUGE, f"Remise à zéro de la série {nom}commencée le {debut} : {n} mesure(s) seront effacées définitivement."))
    if prochain(serie) is None:
        print(c(JAUNE, "Attention : cette série est COMPLÈTE (18 mesures) ; effacée, elle ne comptera pas dans les statistiques."))
    print("Les séries déjà archivées ne sont pas touchées.")
    if not sys.stdin.isatty():
        print("Confirmation impossible (pas de terminal) : rien n'a été effacé.")
        return 1
    try:
        rep_ = input("Taper « oui » pour effacer : ").strip().lower()
    except EOFError:
        rep_ = ""
    if rep_ != "oui":
        print("Abandon : rien n'a été effacé.")
        return 1
    os.remove(st.fichier)
    print(c(VERT, f"Série {nom}du {debut} effacée ({n} mesure(s)). La prochaine mesure commencera une nouvelle série le matin."))
    return 0


def derniere_complete(st):
    serie = st.lire()
    if serie and prochain(serie) is None:
        return serie
    if serie:
        return None
    arch = sorted(f for f in os.listdir(st.archives) if "-terminee-" in f) if os.path.isdir(st.archives) else []
    if arch:
        with open(os.path.join(st.archives, arch[-1])) as f:
            return json.load(f)
    return None


def serie_inventee(debut, rnd, base_s, base_d):
    serie = nouvelle_serie(debut, simulation=True)
    t = None
    for cr in CRENEAUX:
        j, s, n = cr
        a, _ = bornes(serie, cr)
        if n == 1:
            t = a + dt.timedelta(minutes=rnd.randint(5, 30), seconds=rnd.randint(0, 59))
        else:
            t = t + dt.timedelta(seconds=rnd.randint(70, 150))
        serie["mesures"].append({"jour": j, "seance": s, "n": n, "date": t.isoformat(),
                                 "sys": base_s + rnd.randint(-7, 7) + (3 if s == "matin" else 0) - (2 if n > 1 else 0),
                                 "dia": base_d + rnd.randint(-5, 5), "pouls": rnd.randint(58, 80)})
    serie["etat"] = "terminee"
    return serie


def demo():
    tmp = tempfile.mkdtemp(prefix="tension-demo-")
    try:
        st = Stockage(tmp)
        debut = dt.date.today() - dt.timedelta(days=2)
        serie = nouvelle_serie(debut, simulation=True)
        rnd = random.Random()
        base_s, base_d = rnd.randint(120, 138), rnd.randint(74, 88)
        t = None
        for cr in CRENEAUX:
            j, s, n = cr
            a, _ = bornes(serie, cr)
            if n == 1:
                t = a + dt.timedelta(minutes=rnd.randint(5, 30), seconds=rnd.randint(0, 59))
            else:
                t = t + dt.timedelta(seconds=rnd.randint(70, 150))
            sy = base_s + rnd.randint(-7, 7) + (3 if s == "matin" else 0) - (2 if n > 1 else 0)
            di = base_d + rnd.randint(-5, 5)
            serie["mesures"].append({"jour": j, "seance": s, "n": n, "date": t.isoformat(),
                                     "sys": sy, "dia": di, "pouls": rnd.randint(58, 80)})
        st.ecrire(serie)
        print(c(GRAS, "DÉMONSTRATION : série de 18 mesures inventées (aucune vraie donnée modifiée)\n"))
        afficher_liste(serie, True, demo=True)
        afficher_moyennes(serie)
        print()
        envoyer_mail(serie, demo=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


# ----------------------------------------------------------------------
# Statistiques (séries complètes uniquement)
# ----------------------------------------------------------------------
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
           "novembre", "décembre"]


def charger_series(st):
    """Toutes les séries complètes : archives « terminee » + série en cours si elle est complète."""
    series = {}
    if os.path.isdir(st.archives):
        for f in sorted(os.listdir(st.archives)):
            if "-terminee-" in f and f.endswith(".json"):
                with open(os.path.join(st.archives, f)) as h:
                    s = json.load(h)
                if prochain(s) is None:
                    series[(s["debut"], f)] = s      # clé = début + fichier (deux séries simulées le même jour)
    cour = st.lire()
    if cour and prochain(cour) is None:
        series[(cour["debut"], "~en-cours")] = cour
    return [series[k] for k in sorted(series)]


def agreger(ms):
    sy = [m["sys"] for m in ms]
    di = [m["dia"] for m in ms]
    po = [m["pouls"] for m in ms if m.get("pouls") is not None]
    mat = [m for m in ms if m["seance"] == "matin"]
    soi = [m for m in ms if m["seance"] == "soir"]
    moy = lambda v: round(sum(v) / len(v), 1) if v else None
    return {"n": len(ms), "sys": moy(sy), "dia": moy(di), "pouls": moy(po),
            "matin": (moy([m["sys"] for m in mat]), moy([m["dia"] for m in mat])),
            "soir": (moy([m["sys"] for m in soi]), moy([m["dia"] for m in soi])),
            "min": (min(sy), min(di)) if sy else (None, None), "max": (max(sy), max(di)) if sy else (None, None)}


def statistiques(series):
    tout = [m for s in series for m in s["mesures"]]
    par_mois, par_an = collections.OrderedDict(), collections.OrderedDict()
    for s in series:
        d = dt.date.fromisoformat(s["debut"])
        par_mois.setdefault((d.year, d.month), []).append(s)
        par_an.setdefault(d.year, []).append(s)
    lignes = lambda groupe: [(k, len(v), agreger([m for s in v for m in s["mesures"]])) for k, v in groupe.items()]
    par_serie = [(s, agreger(s["mesures"])) for s in series]
    au_dessus = sum(1 for _, a in par_serie if niveau(a["sys"], a["dia"]) == "rouge")
    return {"global": agreger(tout), "mois": lignes(par_mois), "an": lignes(par_an), "series": par_serie,
            "au_dessus": au_dessus}


def afficher_stats(series, titre=""):
    st_ = statistiques(series)
    g = st_["global"]
    d0 = dt.date.fromisoformat(series[0]["debut"]).strftime("%d/%m/%Y")
    d1 = dt.date.fromisoformat(series[-1]["debut"]).strftime("%d/%m/%Y")
    print(c(GRAS, f"Statistiques{titre} : {len(series)} série(s) complète(s), {g['n']} mesures, du {d0} au {d1}"))
    col = COUL_CLI[niveau(g["sys"], g["dia"])]
    print("  Moyenne générale : " + c(col, f"{fmt(g['sys'])}/{fmt(g['dia'])}") + f", pouls {fmt(g['pouls'])}"
          + f" · matins {fmt(g['matin'][0])}/{fmt(g['matin'][1])} · soirs {fmt(g['soir'][0])}/{fmt(g['soir'][1])}"
          + f" · séries ≥ 135/85 : {st_['au_dessus']}/{len(series)}")
    for titre_, cle, lab in (("Par année", "an", lambda k: str(k)),
                             ("Par mois", "mois", lambda k: f"{MOIS_FR[k[1] - 1]} {k[0]}")):
        print(c(GRAS, f"\n{titre_}") + f"  {'':<16}{'séries':>7} {'matin':>13} {'soir':>13} {'moyenne':>13} {'pouls':>6}")
        for k, n, a in st_[cle]:
            col = COUL_CLI[niveau(a["sys"], a["dia"])]
            print(f"  {lab(k):<25}{n:>4} {fmt(a['matin'][0]):>7}/{fmt(a['matin'][1]):<5} {fmt(a['soir'][0]):>7}/{fmt(a['soir'][1]):<5} "
                  + c(col, f"{fmt(a['sys']):>7}/{fmt(a['dia']):<5}") + f" {fmt(a['pouls']):>6}")
    print(c(GRAS, "\nPar série"))
    prec = None
    for s, a in st_["series"]:
        col = COUL_CLI[niveau(a["sys"], a["dia"])]
        ev = ""
        if prec:
            ds = a["sys"] - prec["sys"]
            ev = f"  ({'+' if ds >= 0 else ''}{fmt(round(ds, 1))} sys)"
        print(f"  {dt.date.fromisoformat(s['debut']).strftime('%d/%m/%Y')}  " + c(col, f"{fmt(a['sys']):>6}/{fmt(a['dia']):<5}")
              + f" pouls {fmt(a['pouls']):>5}{ev}")
        prec = a


def barre(v, lo=100, hi=160, couleur="#1a56b0"):
    w = max(2, min(100, int((v - lo) * 100 / (hi - lo)))) if v is not None else 0
    return (f'<div style="background:#eef2f7;width:120px;height:10px;border-radius:5px;display:inline-block">'
            f'<div style="background:{couleur};width:{w}%;height:10px;border-radius:5px"></div></div>')


def html_stats(series, demo=False, simulation=False):
    st_ = statistiques(series)
    g = st_["global"]
    d0 = dt.date.fromisoformat(series[0]["debut"])
    d1 = dt.date.fromisoformat(series[-1]["debut"])
    tag = " — DÉMONSTRATION (valeurs inventées)" if demo else (" — SIMULATION" if simulation else "")
    niv = niveau(g["sys"], g["dia"])
    bg, fg = COUL[niv]
    H = ['<div style="font-family:Arial,Helvetica,sans-serif;background:#f4f6f9;padding:16px">',
         '<div style="max-width:760px;margin:auto;background:#ffffff;border:1px solid #d6dbe3;border-radius:8px;overflow:hidden">',
         '<div style="background:#2f5d8a;color:#ffffff;padding:14px 18px">'
         f'<div style="font-size:20px;font-weight:bold">Tension : statistiques{html.escape(tag)}</div>'
         f'<div style="font-size:12px;opacity:.9">{len(series)} série(s) complète(s) de 18 mesures · {g["n"]} mesures · '
         f'du {d0.strftime("%d/%m/%Y")} au {d1.strftime("%d/%m/%Y")}</div></div>',
         '<div style="padding:14px 18px;color:#202124;font-size:13px">' + ligne_nom_html()]
    if demo:
        H.append('<div style="background:#fff8e1;border:1px solid #8a6d00;color:#8a6d00;border-radius:6px;padding:8px 12px;'
                 'margin-bottom:12px"><b>Démonstration :</b> séries et mesures inventées, jamais enregistrées.</div>')
    # Tuiles
    derniere = st_["series"][-1][1]
    prec = st_["series"][-2][1] if len(st_["series"]) > 1 else None
    evol = "—"
    if prec:
        ds, dd = round(derniere["sys"] - prec["sys"], 1), round(derniere["dia"] - prec["dia"], 1)
        evol = f"{'+' if ds >= 0 else ''}{fmt(ds)} / {'+' if dd >= 0 else ''}{fmt(dd)}"
    tuiles = [(niv, f"{fmt(g['sys'])} / {fmt(g['dia'])}", "moyenne générale"),
              (niveau(derniere["sys"], derniere["dia"]), f"{fmt(derniere['sys'])} / {fmt(derniere['dia'])}", "dernière série"),
              ("gris", evol, "écart avec la série précédente"),
              ("rouge" if st_["au_dessus"] else "vert", f"{st_['au_dessus']} / {len(series)}", "séries ≥ 135/85")]
    H.append('<table style="border-collapse:separate;border-spacing:6px 0;margin:0 -6px 14px"><tr>')
    for n_, v, t in tuiles:
        b_, f_ = COUL[n_]
        H.append(f'<td style="background:{b_};border:1px solid {f_};border-radius:6px;padding:8px 10px;text-align:center">'
                 f'<div style="font-size:18px;font-weight:bold;color:{f_}">{v}</div><div style="font-size:11px;color:{f_}">{t}</div></td>')
    H.append("</tr></table>")
    H.append(f'<div style="font-size:12px;color:#3c4043;margin-bottom:10px">Pouls moyen {fmt(g["pouls"])} /min · matins '
             f'{fmt(g["matin"][0])}/{fmt(g["matin"][1])} · soirs {fmt(g["soir"][0])}/{fmt(g["soir"][1])} · '
             f'extrêmes mesurés : {g["min"][0]}/{g["min"][1]} à {g["max"][0]}/{g["max"][1]} (sys/dia)</div>')

    def tableau(titre, lignes, lab):
        H.append(f'<h2 style="color:#1f3a5f;font-size:16px;margin:10px 0 6px">{titre}</h2>')
        H.append('<table style="border-collapse:collapse;width:100%;font-size:12px;margin-bottom:12px">'
                 f'<tr><th {TH} style="text-align:left"></th><th {TH}>Séries</th><th {TH}>Matin</th><th {TH}>Soir</th>'
                 f'<th {TH}>Moyenne</th><th {TH}>Pouls</th><th {TH}>Min – max (sys)</th></tr>')
        for k, n_, a in lignes:
            H.append(f'<tr><td {TDL}><b>{lab(k)}</b></td><td {TD}>{n_}</td>' + cell_tension(*a["matin"])
                     + cell_tension(*a["soir"]) + cell_tension(a["sys"], a["dia"], True)
                     + f'<td {TD}>{fmt(a["pouls"])}</td><td {TD}>{a["min"][0]} – {a["max"][0]}</td></tr>')
        H.append("</table>")

    tableau("Par année", st_["an"], lambda k: str(k))
    tableau("Par mois", st_["mois"], lambda k: f"{MOIS_FR[k[1] - 1].capitalize()} {k[0]}")
    # Par série, avec barre d'évolution
    H.append('<h2 style="color:#1f3a5f;font-size:16px;margin:10px 0 6px">Par série (évolution)</h2>')
    H.append('<table style="border-collapse:collapse;width:100%;font-size:12px;margin-bottom:12px">'
             f'<tr><th {TH}>Début</th><th {TH}>Matin</th><th {TH}>Soir</th><th {TH}>Moyenne</th><th {TH}>Pouls</th>'
             f'<th {TH}>Systolique (100 → 160)</th></tr>')
    for s, a in st_["series"]:
        H.append(f'<tr><td {TD}>{dt.date.fromisoformat(s["debut"]).strftime("%d/%m/%Y")}</td>' + cell_tension(*a["matin"])
                 + cell_tension(*a["soir"]) + cell_tension(a["sys"], a["dia"], True) + f'<td {TD}>{fmt(a["pouls"])}</td>'
                 + f'<td {TD}>{barre(a["sys"], couleur=COUL[niveau(a["sys"], a["dia"])][1])}</td></tr>')
    H.append("</table>")
    H.append('<div style="font-size:12px;color:#3c4043;line-height:1.6">Moyennes calculées sur toutes les mesures des '
             'séries complètes (les séries abandonnées sont exclues). Seuil de l\'automesure : 135/85 mmHg. '
             'Ce relevé n\'est pas un diagnostic : à montrer au médecin.</div>')
    H.append(f'<div style="font-size:11px;color:#80868b;border-top:1px solid #e0e0e0;margin-top:12px;padding-top:6px">'
             f'Généré par {SCRIPT_NAME} version {VERSION} sur {SERVEUR}, le '
             f'{dt.datetime.now().strftime("%d/%m/%Y à %H:%M")}.</div></div></div></div>')
    return "\n".join(H)


def stats(st, simulation=False):
    series = charger_series(st)
    if not series:
        print(c(JAUNE, "Aucune série complète enregistrée : pas encore de statistiques."))
        return 3
    afficher_stats(series, " (SIMULATION)" if simulation else "")
    print()
    g = statistiques(series)["global"]
    pre = "[SIMULATION] " if simulation else ""
    ok = envoyer(html_stats(series, simulation=simulation),
                 f"{pre}Tension : statistiques, {len(series)} série(s), moyenne {fmt(g['sys'])}/{fmt(g['dia'])}",
                 pdf=pdf_document([lambda: pdf_stats(series, simulation=simulation)]),
                 nom_pdf=f"{'simulation-' if simulation else ''}tension-statistiques-{dt.date.today().isoformat()}.pdf")
    return 0 if ok else 4


def demo_all():
    rnd = random.Random()
    aujourd = dt.date.today()
    series = []
    base_s, base_d = rnd.randint(128, 140), rnd.randint(80, 88)
    for k in range(18, 0, -1):          # environ une série par mois sur 18 mois, parfois deux, parfois aucune
        mois = (aujourd.replace(day=1) - dt.timedelta(days=30 * k))
        nb = rnd.choice([0, 1, 1, 1, 2])
        for i in range(nb):
            d = mois.replace(day=min(25, 3 + i * 12 + rnd.randint(0, 6)))
            base_s += rnd.randint(-2, 1)     # lente amélioration
            base_d += rnd.choice([-1, 0, 0, 1])
            series.append(serie_inventee(d, rnd, base_s, base_d))
    series.append(serie_inventee(aujourd - dt.timedelta(days=2), rnd, base_s, base_d))
    print(c(GRAS, f"DÉMONSTRATION COMPLÈTE : {len(series)} séries inventées sur 18 mois (rien n'est enregistré)\n"))
    afficher_stats(series, " (DÉMO)")
    print(c(GRAS, "\nDernière série"))
    afficher_moyennes(series[-1])
    print()
    g = statistiques(series)["global"]
    corps = html_stats(series, demo=True) + html_rapport(series[-1], demo=True)
    pdf = pdf_document([lambda: pdf_stats(series, demo=True), lambda: pdf_serie(series[-1], demo=True)])
    envoyer(corps, f"[DÉMO] Tension : statistiques, {len(series)} séries, moyenne {fmt(g['sys'])}/{fmt(g['dia'])}",
            pdf=pdf, nom_pdf=f"demo-tension-statistiques-{dt.date.today().isoformat()}.pdf")
    return 0


AIDE = f"""\
{SCRIPT_NAME} {VERSION} — automesure de la tension artérielle (règle des 3)

Principe : 3 mesures le matin ({fenetre_txt('matin')}) et 3 le soir ({fenetre_txt('soir')}),
pendant 3 jours de suite, soit 18 mesures. Chaque lancement enregistre UNE mesure.
Assis, au calme depuis 5 minutes, 1 à 2 minutes entre deux mesures.

Usage :
  tension.sh                 saisie interactive de la mesure suivante
  tension.sh 128 82 70       mesure donnée en arguments (systolique diastolique [pouls])
  tension.sh -l              liste des mesures faites et des mesures restantes
  tension.sh -m              mail de la série terminée (toutes les mesures et les moyennes)
  tension.sh -s [valeurs]    SIMULATION : sans contrôle des heures, dans une série séparée
  tension.sh -s -l | -s -m   liste ou mail de la série de simulation
  tension.sh -r              REMISE À ZÉRO : efface définitivement la série en cours (confirmation « oui »)
  tension.sh -s -r           idem pour la série de simulation
  tension.sh -t              STATISTIQUES : toutes les séries complètes (année, mois, série), affichage et mail
  tension.sh -s -t           statistiques des séries de simulation
  tension.sh -d              DÉMO : 18 mesures inventées, affichage et mail (rien n'est enregistré)
  tension.sh -d -all         DÉMO complète : 18 mois de séries inventées, statistiques et dernière série (rien n'est enregistré)
  tension.sh -n              NOM : nom, prénom et date de naissance (obligatoires pour les mesures, -m et -t)
  tension.sh -h | -V         aide | version

Règles : la série commence par une mesure du matin ; les séances se suivent
(jour 1 matin, jour 1 soir, jour 2 matin…) ; une séance manquée fait recommencer la série.
Seuil de l'automesure : moyenne ≥ 135/85 mmHg (à montrer au médecin).

Chaque série complète est archivée ({DATA_DIR}/archives) pour les statistiques ; une série
abandonnée (séance manquée) est archivée à part et n'est pas comptée.
Données : {DATA_DIR} (droits 600) · mail : {MAIL_TO}
Configuration : {CONF.get('_fichier', 'aucun fichier (valeurs par défaut)')}
"""


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("-h", "--help", action="store_true")
    ap.add_argument("-V", "--version", action="store_true")
    ap.add_argument("-s", "--simulate", action="store_true")
    ap.add_argument("-l", "--liste", action="store_true")
    ap.add_argument("-m", "--mail", action="store_true")
    ap.add_argument("-d", "--demo", action="store_true")
    ap.add_argument("-r", "--raz", action="store_true")
    ap.add_argument("-t", "--stats", action="store_true")
    ap.add_argument("-n", "--nom", action="store_true")
    ap.add_argument("-all", "--all", dest="tout", action="store_true")
    ap.add_argument("valeurs", nargs="*")
    try:
        a = ap.parse_args()
    except SystemExit:
        print("Option inconnue. Voir tension.sh -h", file=sys.stderr)
        return 1
    if a.help:
        print(AIDE)
        return 0
    if a.version:
        print(f"{SCRIPT_NAME} {VERSION}")
        return 0
    if a.nom:
        return demander_identite()
    if a.demo:
        return demo_all() if a.tout else demo()
    if a.tout:
        print("-all n'existe qu'avec -d (démonstration complète).", file=sys.stderr)
        return 1
    base = os.path.join(DATA_DIR, "simulation") if a.simulate else DATA_DIR
    st = Stockage(base)
    if a.raz:
        return remise_a_zero(st, a.simulate)
    if not a.simulate and not a.liste and not exiger_identite():   # exploitation : mesure, -m, -t
        return 5
    if a.stats:
        return stats(st, a.simulate)
    if a.liste:
        afficher_liste(st.lire(), a.simulate)
        s = st.lire()
        if s:
            print()
            rappel_restant(s)
        return 0
    if a.mail and not a.valeurs:
        serie = derniere_complete(st)
        if serie is None:
            s = st.lire()
            print(c(JAUNE, "La série n'est pas terminée : le mail est envoyé à la fin des 3 jours (18 mesures)."))
            if s:
                rappel_restant(s)
            return 3
        afficher_moyennes(serie)
        print()
        return 0 if envoyer_mail(serie, simulation=a.simulate) else 4
    rc = enregistrer(st, a.valeurs, a.simulate)
    if rc == 0 and a.mail:
        serie = st.lire()
        if serie and prochain(serie) is None:
            envoyer_mail(serie, simulation=a.simulate)
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompu, rien n'a été enregistré.")
        sys.exit(130)
