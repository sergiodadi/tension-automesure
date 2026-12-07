#!/bin/bash
# tension.sh : lanceur de tension.py (automesure de la tension artérielle, règle des 3).
# Cherche tension.py à côté de ce lanceur, sinon dans /usr/local/lib/tension/.
# Aide : tension.sh -h
ICI=$(dirname "$(readlink -f "$0")")
for P in "$ICI/tension.py" /usr/local/lib/tension/tension.py; do
  [ -f "$P" ] && exec /usr/bin/env python3 -I "$P" "$@"
done
echo "tension.py introuvable (ni dans $ICI ni dans /usr/local/lib/tension)" >&2
exit 1
