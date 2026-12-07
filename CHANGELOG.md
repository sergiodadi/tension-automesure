# Historique des versions

Format : version (date), modifications.

## 1.6.0 (2026-12-07)

- Configuration externe (publication possible) : fichier KEY=VALEUR lu dans $TENSION_CONF, /usr/local/etc/tension.conf ou /etc/tension.conf (MAIL_TO, MAIL_FROM, MAIL_NOM, DATA_DIR, SENDMAIL, NOM_SERVEUR) ; les variables d'environnement TENSION_DIR et TENSION_MAIL restent prioritaires. Plus aucune adresse ni nom de serveur dans le code.
- PDF facultatif : sans reportlab, le mail part sans pièce jointe.

## 1.5.0 (2026-12-07)

- -n demande aussi la date de naissance (JJ/MM/AAAA, contrôlée : date réelle, pas dans le futur, âge de 0 à 120 ans). Obligatoire comme le nom en exploitation.
- Date de naissance et âge (calculé au début de la série pour un rapport de série, à la date du jour pour les statistiques) affichés après le nom : mails, PDF, -l.

## 1.4.2 (2026-12-07)

- Nom placé sous le bandeau titre, dans un encadré bleu clair (mails et PDF, séries et statistiques).

## 1.4.1 (2026-12-07)

- Nom ET prénom en majuscules : enregistrés en majuscules par -n et affichés en majuscules partout (y compris un fichier plus ancien).

## 1.4.0 (2026-12-07)

- Option -n : saisie du nom et du prénom, enregistrés dans <données>/identite.json (600) et repris par défaut ensuite.
- Le nom et le prénom sont obligatoires en exploitation (mesure, -m, -t) ; pas pour -l, -r, -s, -d.
- « Nom : » en tête des mails et des PDF ; affiché par -l.
- PDF joint aussi au mail de -t.

## 1.3.0 (2026-12-07)

- PDF joint aux mails de -m, -d et -d -all (reportlab, paquet Debian python3-reportlab ; police DejaVu Sans) : même contenu que le mail, avec un graphique d'évolution pour les statistiques. Mail multipart/mixed (HTML + PDF).

## 1.2.0 (2026-12-07)

- Option -r (et -s -r) : remise à zéro de la série en cours, effacée définitivement (ni archive, ni statistiques), après confirmation « oui ». Les séries archivées ne sont jamais touchées. Avant : -s -r archivait la série de simulation.

## 1.1.0 (2026-12-07)

- Option -t : mail (et affichage) des statistiques de toutes les séries complètes archivées : par année, par mois, par série, évolution. Les séries abandonnées ne sont pas comptées.
- Option -d -all : démonstration complète (séries inventées sur 18 mois, statistiques + détail de la dernière série), jamais enregistrée.

## 1.0.0 (2026-12-07)

- Première version : saisie des 18 mesures avec contrôle des fenêtres horaires, -h, -V, -s (simulation sans contrôle horaire), -l (liste faites / à faire), -m (mail de fin de série), -d (démo : série complète simulée, mail et affichage).
