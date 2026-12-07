# tension.sh — automesure de la tension artérielle (règle des 3)

Petit outil en ligne de commande pour suivre l'**automesure tensionnelle à domicile** selon la
« règle des 3 » recommandée en France (HAS, Société française d'hypertension artérielle) :

- **3 mesures le matin** (avant le petit-déjeuner et les médicaments),
- **3 mesures le soir** (avant le coucher),
- **pendant 3 jours de suite**, soit **18 mesures**.

Le script guide chaque mesure, contrôle les horaires et l'ordre des séances, calcule les moyennes
(matin, soir, par jour, totale), les compare au seuil de l'automesure (**135/85 mmHg**) et envoie un
**rapport par mail, avec un PDF joint**. Les séries complètes sont archivées pour des **statistiques**
par mois, par année et par série.

> ⚠️ **Ce n'est pas un dispositif médical.** Le rapport aide à préparer une consultation ; il ne
> remplace ni l'avis d'un médecin ni un diagnostic.

| Rapport d'une série (PDF) | Statistiques (PDF) |
|---|---|
| ![Rapport d'une série](docs/apercu-serie.png) | ![Statistiques](docs/apercu-statistiques.png) |

Exemples complets (données inventées) : [docs/exemple-serie.pdf](docs/exemple-serie.pdf),
[docs/exemple-statistiques.pdf](docs/exemple-statistiques.pdf).

## Aperçu dans le terminal

Toutes les copies d'écran utilisent des données inventées.

**Utilisation courante** : saisie d'une mesure, puis liste de la série en cours (`tension.sh -l`) :

![Saisie d'une mesure et liste de la série](docs/terminal-utilisation.png)

**Statistiques complètes** (`tension.sh -t`) : par année, par mois et par série, avec l'évolution
d'une série à l'autre ; le même contenu part par mail avec le PDF :

![Statistiques de toutes les séries](docs/terminal-statistiques.png)

## Fonctionnement

- Chaque lancement enregistre **une** mesure : systolique, diastolique et pouls (facultatif).
- Séance du **matin entre 07h00 et 08h59**, du **soir entre 19h00 et 21h59**.
- Une série commence toujours par un matin ; les séances se suivent (jour 1 matin, jour 1 soir, jour 2 matin…).
- **Séance manquée = la série recommence** : l'ancienne est archivée comme « abandonnée » et n'entre pas
  dans les statistiques.
- Moins d'une minute entre deux mesures d'une même séance : simple avertissement (il est conseillé
  d'attendre 1 à 2 minutes).
- Code couleur : vert sous 130/80, jaune de 130/80 à 134/84, rouge à partir de 135/85.

## Prérequis

- Linux (testé sur Ubuntu 26.04), **Python 3** (bibliothèque standard ; testé avec Python 3.14).
- Un **`sendmail`** fonctionnel (Postfix, msmtp, exim…) pour les mails.
- Facultatif : **reportlab** pour les PDF (`apt install python3-reportlab`) et les polices DejaVu
  (`fonts-dejavu-core`). Sans reportlab, les mails partent sans PDF.

## Installation

```bash
sudo install -d -m 755 /usr/local/lib/tension
sudo install -m 755 tension.py /usr/local/lib/tension/tension.py
sudo install -m 755 tension.sh /usr/local/bin/tension.sh
sudo install -m 644 tension.conf.example /usr/local/etc/tension.conf
sudo editor /usr/local/etc/tension.conf      # adresses mail
tension.sh -n                                # nom, prénom, date de naissance
```

## Configuration

Fichier `KEY=VALEUR`, cherché dans `$TENSION_CONF`, puis `/usr/local/etc/tension.conf`, puis
`/etc/tension.conf` (voir [tension.conf.example](tension.conf.example)) :

| Clé | Rôle | Défaut |
|---|---|---|
| `MAIL_TO` | destinataire des rapports | `root@localhost` |
| `MAIL_FROM` | expéditeur | `root@localhost` |
| `MAIL_NOM` | nom affiché de l'expéditeur | `Tension (<machine>)` |
| `DATA_DIR` | répertoire des données | `/var/lib/tension` |
| `SENDMAIL` | programme d'envoi | `/usr/sbin/sendmail` |
| `NOM_SERVEUR` | nom affiché en pied de page | nom court de la machine |

## Utilisation

| Commande | Effet |
|---|---|
| `tension.sh` | saisie interactive de la mesure suivante |
| `tension.sh 128 82 70` | mesure donnée en arguments (systolique diastolique [pouls]) |
| `tension.sh -n` | nom, prénom et date de naissance (obligatoires pour mesurer, `-m` et `-t`) |
| `tension.sh -l` | mesures faites et restantes de la série en cours |
| `tension.sh -m` | mail de la série terminée (HTML + PDF) |
| `tension.sh -m 128 82 70` | dernière mesure et mail dans la foulée |
| `tension.sh -t` | statistiques de toutes les séries complètes (affichage, mail + PDF) |
| `tension.sh -r` | remise à zéro : efface définitivement la série en cours (confirmation « oui ») |
| `tension.sh -s …` | simulation sans contrôle horaire, dans une série séparée (`-s -l`, `-s -m`, `-s -t`, `-s -r`) |
| `tension.sh -d` | démonstration : 18 mesures inventées, affichage et mail (rien n'est enregistré) |
| `tension.sh -d -all` | démonstration complète : ~18 mois de séries inventées, statistiques et dernière série |
| `tension.sh -h` / `-V` | aide / version |

Codes de sortie : 0 succès, 1 erreur d'usage, 2 saisie invalide, 3 action refusée (horaire, série
incomplète…), 4 échec du mail, 5 identité non renseignée.

## Données et confidentialité

Tout reste sur la machine, dans `DATA_DIR` (répertoire en 700, fichiers en 600) :

- `identite.json` : nom, prénom, date de naissance ;
- `serie-en-cours.json` : la série en cours ;
- `archives/` : séries terminées (comptées dans les statistiques) et abandonnées (non comptées) ;
- `simulation/` : séries de simulation.

Aucune donnée n'est envoyée ailleurs qu'à l'adresse `MAIL_TO`. **Ne publiez jamais** `DATA_DIR` ni
votre `tension.conf` (le [.gitignore](.gitignore) les exclut).

## Tests sans toucher aux vraies données

```bash
export TENSION_DIR=$(mktemp -d)                     # autre répertoire de données
export TENSION_MAIL=moi@example.org                 # autre destinataire
TENSION_MAINTENANT=2026-12-08T07:10 tension.sh 128 82 70   # heure simulée (fenêtres horaires)
tension.sh -s 128 82 70                             # ou simulation sans contrôle horaire
```

## Licence

Voir [LICENSE](LICENSE).

## Historique

Voir [CHANGELOG.md](CHANGELOG.md).
